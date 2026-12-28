"""
Scheduler Service — automated per-client pipeline runs on their plan's
cadence (weekly/daily), triggered at their onboarded local time (default
8am Asia/Kolkata).

Started from main.py's startup_event() via a thread-based APScheduler
BackgroundScheduler (matches the existing sync-SQLAlchemy / plain-daemon-
thread style already used elsewhere in this codebase, e.g.
whatsapp_workflow_routes.py's _wa_poll_delivery() — no asyncio).

The scheduler triggers content GENERATION and the WhatsApp preview only —
it reuses research_and_send_topics() exactly as the manual "Analyse & Start
Pipeline" button does, so the existing APPROVE/REJECT gate in the webhook
state machine (main.py) still applies before anything publishes. No blind
auto-publish: run_due_publishes() below only ever fires for workflows a
client has ALREADY approved over WhatsApp — it exists purely to honor a
client-chosen deferred publish TIME (business_profiles.publish_hour_local),
not to skip the approval gate itself.

No imports from main.py — main.py imports this module, not the reverse.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ad_campaigns_db import db_list_all_live_campaigns, db_update_ad_campaign
from ads_agent_service import summarize_campaign_performance
from business_profiles_db import db_find_due_profiles, db_get_business_profile, db_upsert_business_profile
from gbp_reviews_db import db_create_gbp_review, db_review_exists
from review_response_service import generate_review_reply
from web_utils import _clean_brand_name, _scrape_url
from whatsapp_workflow_db import (
    wf_claim_draft_reminders, wf_create, wf_find_active_by_phone, wf_find_due_for_publish, wf_update,
)
from whatsapp_workflow_routes import (
    _TMPL_DRAFT_REMINDER, _topic_picker_v2, _wa_send_free_form, notify_publish_results, research_and_send_topics,
    send_draft_reminder,
)
from zernio_db import db_get_zernio_profile, db_list_googlebusiness_connected_profiles
from zernio_service import list_ads, list_reviews

logger = logging.getLogger("contentai.scheduler_service")


def compute_next_run(profile: dict, after: datetime) -> datetime:
    """
    Timezone-aware cadence math: next run is `run_hour_local` on the client's
    timezone, advanced to tomorrow if today's slot has passed, then further
    advanced per cadence:
      "weekly"   — to the client's anchor_weekday, so the day-of-week stays
                   stable rather than drifting (4 runs/month, Starter plan).
      "3_days"   — a flat 3-day interval from `after` (~10 runs/month,
                   Growth plan) — no weekday anchor, 3 doesn't divide evenly
                   into 7 so anchoring would just drift anyway.
      "weekdays" — skips Saturday/Sunday, landing on the next business day
                   (~20-22 runs/month, Pro plan).
      "daily" / anything else — no further advancement beyond tomorrow's
                   slot (legacy value, still honored for existing profiles).
    """
    tz = ZoneInfo(profile.get("timezone") or "Asia/Kolkata")
    after_local = after.astimezone(tz)
    target = after_local.replace(
        hour=profile.get("run_hour_local", 8), minute=0, second=0, microsecond=0,
    )
    if target <= after_local:
        target += timedelta(days=1)

    cadence = profile.get("cadence")
    if cadence == "weekly":
        anchor = profile.get("anchor_weekday", target.weekday())
        while target.weekday() != anchor:
            target += timedelta(days=1)
    elif cadence == "3_days":
        target = after_local + timedelta(days=3)
        target = target.replace(
            hour=profile.get("run_hour_local", 8), minute=0, second=0, microsecond=0,
        )
    elif cadence == "weekdays":
        while target.weekday() >= 5:  # 5=Saturday, 6=Sunday
            target += timedelta(days=1)

    return target.astimezone(timezone.utc)


_STUCK_STATUS_NUDGE = {
    "waiting_selection": "you still have topic options waiting for your reply — reply with a number to pick one",
    # Phase 3 (two-page list + Change focus).
    "waiting_focus":     "we're still waiting for the new focus you asked for — reply with it in a few words, or CANCEL to keep your current topics",
    "waiting_custom":    "we're still waiting for the topic you wanted to write about — type it in a sentence or paste a news link, or CANCEL to go back to the list",
    "loading_more":      "your last topic list was still loading — reply with a number to pick one of your topics",
    "researching_focus": "we were still finding topics on your new focus",
    "preview_sent":      "your last blog draft is still waiting on your reply — reply APPROVE to publish it or REJECT to discard it",
    "waiting_approval":  "your last blog draft is still waiting on your reply — reply APPROVE to publish it or REJECT to discard it",
}


def _nudge_stuck_workflow(phone: str, existing: dict) -> None:
    """
    Tell the client why today's scheduled content didn't arrive, instead of
    silently skipping (see _trigger_pipeline_for_profile). Best-effort —
    _wa_send_free_form() already swallows its own errors (e.g. no active 24h
    WhatsApp session) and returns None rather than raising, same as every
    other proactive send in this codebase (send_performance_digest).
    """
    if existing["status"] == "waiting_approval" and _TMPL_DRAFT_REMINDER:
        # send_draft_reminders() already reminds the client with the approved
        # template, which (unlike this free-form nudge) still arrives after the
        # 24h window, so don't send them two reminders.
        return
    reason = _STUCK_STATUS_NUDGE.get(
        existing["status"], "your last pipeline run is still waiting on a reply from you",
    )
    if existing["status"] == "waiting_selection" and _topic_picker_v2(phone) and int(existing.get("topic_page") or 1) == 1:
        reason += " (or MORE for 5 more ideas)"
    _wa_send_free_form(
        phone,
        f"👋 Today's scheduled content run didn't go out because {reason}. "
        f"Reply now to clear it — your next scheduled run will go through normally, "
        f"or start a fresh one anytime from your dashboard.",
    )


def _trigger_pipeline_for_profile(profile: dict) -> None:
    """
    Reuses the exact same building blocks the manual "Analyse & Start
    Pipeline" button uses (wf_create/wf_update/research_and_send_topics) —
    both already take plain arguments, no FastAPI Request/Depends coupling,
    so no adaptation is needed beyond supplying the onboarded profile's data
    instead of a request body.
    """
    # Skip if this number already has an active conversation — incoming
    # WhatsApp replies resolve to a workflow by phone number alone, so
    # starting a second one mid-conversation would hijack the user's replies
    # away from whatever they're already talking to the bot about. next_run_at
    # still advances to the following scheduled slot regardless (see the
    # `finally` block in run_due_pipelines()), so without the nudge below this
    # was a SILENT skip — a client who never replied to yesterday's approval
    # would just never notice today's run never happened at all.
    existing = wf_find_active_by_phone(profile["whatsapp_phone"])
    if existing:
        logger.info(
            "scheduled run skipped — %s already has an active workflow (#%s, %s)",
            profile["clerk_user_id"][:14], existing["id"], existing["status"],
        )
        _nudge_stuck_workflow(profile["whatsapp_phone"], existing)
        return

    import os
    api_key      = os.getenv("GEMINI_API_KEY", "")
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")

    url = profile.get("website_url", "")
    page = _scrape_url(url) if url else {"title": "", "summary": "", "headings": [], "body_text": ""}
    website_name = profile.get("business_name") or _clean_brand_name("", page.get("title", ""), url)

    workflow_id = wf_create(
        user_phone    = profile["whatsapp_phone"],
        url           = url,
        website_name  = website_name,
        clerk_user_id = profile["clerk_user_id"],
    )
    if not workflow_id:
        logger.error("scheduled run: wf_create failed for %s", profile["clerk_user_id"])
        return

    wf_update(
        workflow_id,
        page_title   = page.get("title", ""),
        page_summary = page.get("summary", ""),
        status       = "researching_topics",
    )
    research_and_send_topics(
        workflow_id, website_name, profile["whatsapp_phone"], api_key, gemini_model,
        page.get("summary", ""), profile["clerk_user_id"],
    )
    db_upsert_business_profile(profile["clerk_user_id"], last_run_at=datetime.now(timezone.utc))
    logger.info("Scheduled pipeline run started — WF %s, client %s", workflow_id, profile["clerk_user_id"][:14])


def run_due_pipelines() -> None:
    """
    Poll job (every 15 min, see main.py's scheduler.add_job): find every
    onboarded business profile whose next_run_at has passed, trigger their
    pipeline, and always advance next_run_at afterward — even on failure, to
    avoid retry storms. One tenant's failure must not block the others.
    """
    # Close out un-answered workflows before looking for due profiles. A
    # client who never replied leaves one parked at waiting_selection, and
    # _trigger_pipeline_for_profile skips any number that still has an active
    # workflow — so without this sweep a single missed reply silently opts
    # that client out of every future scheduled run.
    from whatsapp_workflow_db import wf_expire_stale

    expired = wf_expire_stale()
    if expired:
        logger.info("run_due_pipelines: expired %d stale workflow(s)", expired)

    now = datetime.now(timezone.utc)
    due = db_find_due_profiles(now)
    if not due:
        return
    logger.info("run_due_pipelines: %d profile(s) due", len(due))
    for profile in due:
        try:
            _trigger_pipeline_for_profile(profile)
        except Exception:
            logger.exception("scheduled pipeline failed for %s", profile.get("clerk_user_id", "?"))
        finally:
            update_fields = {"next_run_at": compute_next_run(profile, datetime.now(timezone.utc))}
            # The actual cap on a demo — decremented on every attempt this
            # profile reaches here, same "always advance, even on failure"
            # rule as next_run_at above (business_profiles_db.
            # db_find_due_profiles() only re-includes it while this is > 0).
            if profile.get("plan") == "demo":
                remaining = profile.get("demo_runs_remaining")
                if remaining is not None:
                    update_fields["demo_runs_remaining"] = max(0, remaining - 1)
            db_upsert_business_profile(profile["clerk_user_id"], **update_fields)


def run_due_publishes() -> None:
    """
    Poll job (every 15 min): find every APPROVED workflow whose client-chosen
    publish time has arrived and actually publish it. Only ever finds
    anything for clients who set business_profiles.publish_hour_local
    separately from their topic-send time (main.py's APPROVE handler stamps
    scheduled_publish_at only in that case) — every other client still
    publishes immediately on APPROVE, same as before this existed, and this
    job stays a no-op for them.
    """
    now = datetime.now(timezone.utc)
    due = wf_find_due_for_publish(now)
    if not due:
        return
    logger.info("run_due_publishes: %d workflow(s) due", len(due))
    for wf in due:
        workflow_id = wf["id"]
        try:
            notify_publish_results(workflow_id, wf.get("user_phone", ""))
        except Exception:
            logger.exception("scheduled publish failed for workflow %s", workflow_id)
        finally:
            # Clear regardless of success/failure — a repeatedly-failing
            # publish should surface in logs, not silently retry every 15
            # minutes forever the way a due pipeline run does (that retry
            # is safe because it's idempotent-ish topic generation; retrying
            # a partially-completed multi-platform publish is not).
            wf_update(workflow_id, scheduled_publish_at=None)


def refresh_ad_metrics() -> None:
    """
    Poll job (every 6 hours): refresh cached performance metrics for every
    live ad campaign. Read-only — never changes budget, targeting, or status
    (v1 has no autonomous optimization, see the ads-agent plan). One
    client's Zernio lookup failing must not block the others.
    """
    import os
    campaigns = db_list_all_live_campaigns()
    if not campaigns:
        return
    api_key = os.getenv("ZERNIO_API_KEY", "")
    if not api_key:
        return

    by_client: dict = {}
    for c in campaigns:
        by_client.setdefault(c["clerk_user_id"], []).append(c)

    for clerk_user_id, client_campaigns in by_client.items():
        try:
            zr_profile = db_get_zernio_profile(clerk_user_id) or {}
            ads = list_ads(api_key, profile_id=zr_profile.get("zernio_profile_id", ""))
            ads_by_id = {a.get("_id"): a for a in ads if a.get("_id")}
            ads_by_platform_id = {a.get("platformAdId"): a for a in ads if a.get("platformAdId")}
            for c in client_campaigns:
                ad = ads_by_id.get(c["zernio_ad_id"]) or ads_by_platform_id.get(c["zernio_ad_id"])
                if ad and ad.get("metrics"):
                    db_update_ad_campaign(c["id"], metrics=ad["metrics"])
        except Exception:
            logger.exception("refresh_ad_metrics failed for %s", clerk_user_id[:14])


def send_ad_performance_digests() -> None:
    """
    Poll job (once daily): for every client with at least one live campaign,
    send a plain performance summary over WhatsApp. Report-only — this is
    what closes the loop for the client ("here's what your ad spend is
    actually doing"), not an optimization step.
    """
    campaigns = db_list_all_live_campaigns()
    if not campaigns:
        return
    by_client: dict = {}
    for c in campaigns:
        by_client.setdefault(c["clerk_user_id"], []).append(c)

    for clerk_user_id, client_campaigns in by_client.items():
        try:
            digest = summarize_campaign_performance(client_campaigns)
            if not digest:
                continue
            phone = client_campaigns[0].get("phone", "")
            if phone:
                _wa_send_free_form(phone, digest)
        except Exception:
            logger.exception("send_ad_performance_digests failed for %s", clerk_user_id[:14])


def check_new_reviews() -> None:
    """
    Poll job (every hour): for every client with a connected Google Business
    Profile location, fetch unreplied reviews from Zernio's inbox, draft a
    reply for any not already tracked, and ping the client on WhatsApp for
    approval. Never posts anything itself — gbp_reviews_routes.py's
    post_review_reply() is the only place a reply actually goes out, exactly
    the same proposal-then-approve shape as the ads flow above. One client's
    Zernio lookup failing must not block the others.
    """
    import os

    api_key      = os.getenv("ZERNIO_API_KEY", "")
    gemini_key   = os.getenv("GEMINI_API_KEY", "")
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
    if not api_key or not gemini_key:
        return

    connected = db_list_googlebusiness_connected_profiles()
    if not connected:
        return

    for zr in connected:
        clerk_user_id = zr["clerk_user_id"]
        try:
            profile = db_get_business_profile(clerk_user_id) or {}
            phone = profile.get("whatsapp_phone", "")
            if not phone:
                continue

            result = list_reviews(
                api_key, zr["zernio_profile_id"], platform="googlebusiness",
                account_id=zr["googlebusiness_account_id"], has_reply=False, limit=10,
            )
            for review in result.get("reviews", []):
                review_id = review.get("id", "")
                if not review_id or db_review_exists(review_id):
                    continue

                rating = int(review.get("rating") or 0)
                text = review.get("text", "")
                reply = generate_review_reply(
                    gemini_key, profile.get("business_name", ""), text, rating, gemini_model,
                )
                if not reply:
                    continue

                review_created_at = None
                created = review.get("created", "")
                if created:
                    try:
                        review_created_at = datetime.fromisoformat(created.replace("Z", "+00:00"))
                    except ValueError:
                        pass

                row = db_create_gbp_review(
                    clerk_user_id=clerk_user_id, phone=phone, platform="googlebusiness",
                    account_id=zr["googlebusiness_account_id"], zernio_review_id=review_id,
                    rating=rating, review_text=text, drafted_reply=reply,
                    review_created_at=review_created_at,
                )
                if not row:
                    continue

                stars = "⭐" * max(rating, 1)
                _wa_send_free_form(
                    phone,
                    f"{stars} New Google review ({rating}/5):\n\"{text[:300] or '(no comment)'}\"\n\n"
                    f"Suggested reply:\n\"{reply}\"\n\n"
                    f"Reply APPROVE REVIEW {row['id']} to post it, or REJECT REVIEW {row['id']} to skip.",
                )
        except Exception:
            logger.exception("check_new_reviews failed for %s", clerk_user_id[:14])


def send_draft_reminders() -> None:
    """
    Poll job (every 15 min): remind clients about a draft still waiting on
    APPROVE / REJECT, once, DRAFT_REMINDER_AFTER_HOURS after the run started,
    using the Meta-approved draft-reminder template (its Approve / Reject
    buttons work after the 24h window). No-op until
    TWILIO_TEMPLATE_DRAFT_REMINDER_SID is set.
    """
    if not _TMPL_DRAFT_REMINDER:
        return
    for wf in wf_claim_draft_reminders():
        try:
            sid = send_draft_reminder(wf["user_phone"], wf)
            if sid:
                logger.info("Draft reminder sent — WF %s", wf["id"])
            else:
                logger.warning("Draft reminder send failed — WF %s", wf["id"])
        except Exception:
            logger.exception("send_draft_reminders failed for WF %s", wf.get("id", "?"))


def start_scheduler() -> None:
    """Call once from main.py's startup_event()."""
    from apscheduler.schedulers.background import BackgroundScheduler
    now = datetime.now(timezone.utc)
    scheduler = BackgroundScheduler(timezone="UTC")
    # next_run_time=now makes each job check immediately on startup instead of
    # waiting a full interval for its first tick — otherwise every server
    # restart adds up to a full interval of extra delay on top of however
    # long the process was down, compounding drift on any due job (e.g. a
    # daily 8am run restarted at 8:05 would otherwise not even check until
    # 8:20, then still have to wait out the remaining schedule).
    scheduler.add_job(run_due_pipelines, "interval", minutes=15, id="pipeline_scheduler", max_instances=1, next_run_time=now)
    scheduler.add_job(run_due_publishes, "interval", minutes=15, id="publish_scheduler", max_instances=1, next_run_time=now)
    scheduler.add_job(send_draft_reminders, "interval", minutes=15, id="draft_reminders", max_instances=1, next_run_time=now)
    scheduler.add_job(refresh_ad_metrics, "interval", hours=6, id="ad_metrics_refresh", max_instances=1, next_run_time=now)
    scheduler.add_job(send_ad_performance_digests, "interval", hours=24, id="ad_performance_digest", max_instances=1, next_run_time=now)
    scheduler.add_job(check_new_reviews, "interval", hours=1, id="gbp_review_scheduler", max_instances=1, next_run_time=now)
    scheduler.start()
    logger.info(
        "Pipeline scheduler started — polling every 15 minutes; ad metrics every 6h; "
        "ad digest daily; GBP reviews hourly."
    )
