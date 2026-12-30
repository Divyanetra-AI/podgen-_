"""
WhatsApp Workflow DB — ORM model and CRUD helpers for the workflows table.

Follows the established pattern of topic_db.py / linkedin_db.py:
importing Base from database.py registers WorkflowModel with the shared
metadata so Base.metadata.create_all() in init_db() creates the table
automatically when whatsapp_workflow_routes.py is imported by main.py.

Phone numbers are stored as +NNNNNNNNNN (plain E.164, no "whatsapp:" prefix).
The whatsapp: prefix is only added at send time via _normalize_wa() in
twilio_utils.py.

Status state machine:
  submitted → session_pending → waiting_selection → generating
  → preview_sent → waiting_approval → approved | rejected | error
"""
from __future__ import annotations

import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db, get_read_db

logger = logging.getLogger("contentai.whatsapp_workflow_db")

# "published" is legacy — an earlier version of the pipeline used it as the
# post-approval end state, and no code writes it any more. It must still be
# listed here: wf_find_active_by_phone() treats every non-terminal status as
# an in-progress conversation, so leaving it out permanently blocked each
# phone number attached to one of those rows from starting a new pipeline
# (the number could never reach a terminal status, since nothing transitions
# it). Keep it even after the rows are migrated, in case any survive.
TERMINAL_STATUSES = {"approved", "rejected", "error", "published"}

# How long a workflow may sit un-answered before it stops counting as active.
#
# Tied to WhatsApp's 24-hour customer-service window, not picked arbitrarily:
# once that window closes Twilio can no longer deliver free-form messages to
# the client, so a workflow still waiting on a reply past this point cannot be
# completed — the topic list it is waiting on is no longer answerable.
#
# Without this, a client who simply didn't reply left a workflow parked at
# waiting_selection permanently. wf_find_active_by_phone() would keep finding
# it, every later /api/workflow/start returned 409, and the scheduler skipped
# that client every morning from then on. Observed in production with
# workflows stuck for 27h, 72h, and one for 609h (25 days).
WORKFLOW_TTL_HOURS = 24

# The one exception: a draft waiting on APPROVE / REJECT. When the approved
# draft-reminder template is configured (TWILIO_TEMPLATE_DRAFT_REMINDER_SID),
# a template can reach the client after the 24h window closes, so the draft
# stays answerable: the reminder goes out DRAFT_REMINDER_AFTER_HOURS after the
# run started, and the client has until APPROVAL_TTL_HOURS to tap it. Without
# the template nothing can reach them after 24h, so the draft expires with
# everything else, as before.
DRAFT_REMINDER_AFTER_HOURS = 24
APPROVAL_TTL_HOURS = 48 if os.getenv("TWILIO_TEMPLATE_DRAFT_REMINDER_SID") else WORKFLOW_TTL_HOURS

# ── ORM model ─────────────────────────────────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, Integer, String, Text
    from sqlalchemy.dialects.postgresql import JSONB
    from database import Base  # type: ignore[attr-defined]

    class WorkflowModel(Base):
        """WhatsApp automation pipeline — one row per URL→blog→approval session."""
        __tablename__ = "workflows"

        id             = Column(String(20), primary_key=True)            # WF-XXXXXX
        user_phone     = Column(String(30), nullable=False, index=True)  # +NNNNNNNNNN
        url            = Column(Text, nullable=False)
        website_name   = Column(Text, default="")
        page_title     = Column(Text, default="")
        page_summary   = Column(Text, default="")
        topics         = Column(JSONB, default=list)  # [{title, description}, ...]
        selected_index = Column(Integer, default=-1)
        selected_topic = Column(Text, default="")
        blog_json      = Column(JSONB, default=dict)  # full blog generation response
        status         = Column(String(30), default="submitted", index=True)
        clerk_user_id  = Column(Text, default="")   # who started this pipeline run
        linkedin_post  = Column(Text, default="")   # LinkedIn-adapted post text for this blog
        linkedin_urn   = Column(Text, default="")   # post id/urn once published via Zernio
        # Legacy — carousel posts were replaced by a single shared hero image
        # (see linkedin_post's image_url at publish time); no longer written,
        # kept only so old rows still read back cleanly.
        linkedin_carousel_url   = Column(Text, default="")
        linkedin_carousel_title = Column(Text, default="")
        podcast_script             = Column(Text, default="")        # JSON-serialised episode script
        podcast_audio_path         = Column(Text, default="")        # temp public URL (Zernio-hosted)
        podcast_audio_mime         = Column(Text, default="")
        podcast_generation_status  = Column(String(20), default="pending")  # pending|ready|error|skipped
        podcast_audio_strapi_id    = Column(Integer, nullable=True)  # Strapi media file id, reused at publish
        podcast_cover_strapi_id    = Column(Integer, nullable=True)  # Strapi cover image file id
        strapi_blog_id             = Column(Text, default="")        # Strapi blog-post documentId once published
        strapi_podcast_id          = Column(Text, default="")        # Strapi podcast documentId once published
        blog_cover_url             = Column(Text, default="")        # temp public URL (Zernio-hosted)
        twitter_post               = Column(Text, default="")        # single tweet text
        instagram_post             = Column(Text, default="")        # Instagram caption text
        instagram_image_url        = Column(Text, default="")        # dedicated square post graphic (Zernio-hosted), not the blog cover
        google_business_post       = Column(Text, default="")        # GBP "What's New" post text
        google_business_cta        = Column(String(20), default="")  # LEARN_MORE|CALL|BOOK|ORDER_ONLINE|SIGN_UP
        google_business_image_url  = Column(Text, default="")        # dedicated 4:3 photo-style graphic (Zernio-hosted)
        google_business_post_id    = Column(Text, default="")        # post id once published via Zernio
        facebook_post               = Column(Text, default="")        # Facebook feed post text
        facebook_image_url          = Column(Text, default="")        # dedicated headline-baked graphic (Zernio-hosted)
        facebook_post_id            = Column(Text, default="")        # post id once published via Zernio
        # NULL = publish immediately on APPROVE (legacy/default behavior).
        # Set only when the client has configured a separate publish_hour_local
        # on their business profile — main.py's APPROVE handler stamps this
        # instead of publishing right away, and scheduler_service.py's
        # run_due_publishes() clears it back to NULL once actually published,
        # so a workflow is only ever picked up once.
        scheduled_publish_at       = Column(DateTime(timezone=True), nullable=True)
        # Why a run failed, in operator-readable form ("WhatsApp undelivered
        # (Twilio 63049)", "topic generation failed: ..."). Without this a
        # failed workflow shows only 'error' in Admin, which says nothing about
        # whether it was a delivery block, an API outage or bad input.
        error_detail               = Column(Text, default="")
        # Append-only record of every status this workflow has actually
        # passed through: [{"status": "waiting_selection", "at": "2026-...-T..."}, ...].
        # Written centrally by _append_status_history() from wf_update() and
        # wf_expire_stale() — the two places status ever changes — rather
        # than at each of the many call sites that trigger a transition.
        # Rows that transitioned before this column existed have no entries
        # for that earlier history; only transitions from here on are logged.
        status_history             = Column(JSONB, default=list)
        # When the approved draft-reminder template was sent for this
        # workflow (scheduler_service.send_draft_reminders) — at most once.
        draft_reminder_sent_at     = Column(DateTime(timezone=True), nullable=True)
        # Topic Engine v2: the checked evidence pack for the picked topic
        # (evidence_service.verify_topic_evidence) — {facts, sources,
        # checked_at, note}. Empty when TOPIC_ENGINE_V2 is off.
        topic_evidence             = Column(JSONB, default=dict)
        # Topic Engine v2 (Phase 2): the full checked pool of up to 10 topics in
        # page order, each with an embedding for the 90-day repeat check.
        # `topics` still holds only what was shown (page 1 while the 2-page
        # list is off). topic_batch_id identifies the pool.
        topic_pool                 = Column(JSONB, default=list)
        topic_batch_id             = Column(Text, default="")
        # Phase 3 (two-page list + Change focus; see topic_picker.py):
        # `topics` grows as pages are shown and never reorders, so a row tap
        # always resolves to the topic it displayed. topic_batch_offset is
        # where the current batch starts in `topics`, topic_page its page.
        # topic_pool keeps every batch of the run (for the repeat check).
        # topic_run_context = {"brief": <audience brief used>, "is_demo": bool}
        # so a Change focus re-run uses the same brief and demo scoping.
        topic_page                 = Column(Integer, default=1)
        topic_batch_offset         = Column(Integer, default=0)
        focus_override             = Column(Text, default="")
        focus_resets               = Column(Integer, default=0)
        topic_run_context          = Column(JSONB, default=dict)
        # Image engine v2 (IMAGE_ENGINE_V2): the text-free cover's headline-band
        # variant used for LinkedIn/Twitter, and what the run's images were made
        # of (layout variation, references, fallbacks) — also the per-client
        # rotation history the next run reads.
        social_image_url           = Column(Text, default="")
        image_meta                 = Column(JSONB, default=dict)
        created_at     = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )
        updated_at     = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )


# ── Internal helper ───────────────────────────────────────────────────────────

def _wf_to_dict(rec) -> dict:
    """Convert a WorkflowModel row to a JSON-serialisable dict."""
    return {
        "id":             rec.id,
        "user_phone":     rec.user_phone,
        "url":            rec.url,
        "website_name":   rec.website_name,
        "page_title":     rec.page_title,
        "page_summary":   rec.page_summary,
        "topics":         rec.topics or [],
        "selected_index": rec.selected_index,
        "selected_topic": rec.selected_topic,
        "blog_json":      rec.blog_json or {},
        "status":         rec.status,
        "clerk_user_id":  rec.clerk_user_id or "",
        "linkedin_post":  rec.linkedin_post or "",
        "linkedin_urn":   rec.linkedin_urn  or "",
        "linkedin_carousel_url":   rec.linkedin_carousel_url   or "",
        "linkedin_carousel_title": rec.linkedin_carousel_title or "",
        "podcast_script":              rec.podcast_script             or "",
        "podcast_audio_path":          rec.podcast_audio_path         or "",
        "podcast_audio_mime":          rec.podcast_audio_mime         or "",
        "podcast_generation_status":   rec.podcast_generation_status  or "pending",
        "podcast_audio_strapi_id":     rec.podcast_audio_strapi_id,
        "podcast_cover_strapi_id":     rec.podcast_cover_strapi_id,
        "strapi_blog_id":              rec.strapi_blog_id             or "",
        "strapi_podcast_id":           rec.strapi_podcast_id          or "",
        "blog_cover_url":              rec.blog_cover_url             or "",
        "twitter_post":                rec.twitter_post               or "",
        "instagram_post":              rec.instagram_post             or "",
        "instagram_image_url":         rec.instagram_image_url        or "",
        "google_business_post":        rec.google_business_post       or "",
        "google_business_cta":         rec.google_business_cta        or "",
        "google_business_image_url":   rec.google_business_image_url  or "",
        "google_business_post_id":     rec.google_business_post_id    or "",
        "facebook_post":               rec.facebook_post              or "",
        "facebook_image_url":          rec.facebook_image_url         or "",
        "facebook_post_id":            rec.facebook_post_id           or "",
        "scheduled_publish_at": rec.scheduled_publish_at.isoformat() if rec.scheduled_publish_at else "",
        "error_detail":   rec.error_detail or "",
        "status_history": rec.status_history or [],
        "draft_reminder_sent_at": rec.draft_reminder_sent_at.isoformat() if rec.draft_reminder_sent_at else "",
        "topic_evidence": rec.topic_evidence or {},
        # Embeddings stay in the database: 10 x 256 numbers per run would bloat
        # every API response that returns a workflow (admin lists, dashboard).
        "topic_pool":     [{k: v for k, v in t.items() if k != "embedding"}
                           for t in (rec.topic_pool or []) if isinstance(t, dict)],
        "topic_batch_id": rec.topic_batch_id or "",
        "topic_page":         rec.topic_page or 1,
        "topic_batch_offset": rec.topic_batch_offset or 0,
        "focus_override":     rec.focus_override or "",
        "focus_resets":       rec.focus_resets or 0,
        "topic_run_context":  rec.topic_run_context or {},
        "social_image_url":   rec.social_image_url or "",
        "image_meta":         rec.image_meta or {},
        "created_at":     rec.created_at.isoformat() if rec.created_at else "",
        "updated_at":     rec.updated_at.isoformat() if rec.updated_at else "",
    }


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def wf_create(
    user_phone: str,
    url: str,
    website_name: str = "",
    clerk_user_id: str = "",
) -> Optional[str]:
    """Insert a new workflow row. Returns the new workflow_id or None."""
    if not DB_AVAILABLE:
        return None
    workflow_id = "WF-" + secrets.token_hex(3).upper()
    try:
        with get_db() as db:
            if db is None:
                return None
            db.add(WorkflowModel(
                id=workflow_id,
                user_phone=user_phone,
                url=url,
                website_name=website_name,
                clerk_user_id=clerk_user_id,
                status="submitted",
            ))
        return workflow_id
    except Exception as exc:
        logger.error("wf_create: %s", exc)
        return None


def wf_get(workflow_id: str) -> Optional[dict]:
    """Fetch a workflow by ID. Returns dict or None."""
    if not DB_AVAILABLE:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = db.query(WorkflowModel).filter_by(id=workflow_id).first()
            return _wf_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("wf_get(%s): %s", workflow_id, exc)
        return None


def _append_status_history(rec, new_status: str) -> None:
    """
    Record a status transition on a workflow's append-only timeline —
    called from wf_update() and wf_expire_stale(), the only two places a
    workflow's status ever changes. No-ops if new_status isn't actually a
    change, so re-saving the same status doesn't pad the timeline with
    duplicate entries.
    """
    if new_status == rec.status:
        return
    history = list(rec.status_history or [])
    history.append({"status": new_status, "at": datetime.now(timezone.utc).isoformat()})
    rec.status_history = history


def wf_update(workflow_id: str, **kwargs) -> None:
    """
    Update any subset of workflow fields by keyword argument.

    Pass topics as a Python list and blog_json as a Python dict —
    the underlying columns are JSONB, so no manual serialisation is needed.
    """
    if not DB_AVAILABLE:
        return
    try:
        with get_db() as db:
            if db is None:
                return
            rec = db.query(WorkflowModel).filter_by(id=workflow_id).first()
            if not rec:
                logger.warning("wf_update: workflow %s not found", workflow_id)
                return
            if "status" in kwargs:
                _append_status_history(rec, kwargs["status"])
            for field, value in kwargs.items():
                if hasattr(rec, field):
                    setattr(rec, field, value)
            rec.updated_at = datetime.now(timezone.utc)
    except Exception as exc:
        logger.error("wf_update(%s): %s", workflow_id, exc)


def wf_claim_status(workflow_id: str, from_status: str, to_status: str, **kwargs) -> bool:
    """
    Atomically transition a workflow from from_status to to_status (and set
    any extra fields), returning True only for the caller that won.

    SELECT ... FOR UPDATE filtered on the expected current status: a second
    concurrent transaction blocks on the row lock, then re-evaluates the
    WHERE against the committed row and finds nothing — so duplicate WhatsApp
    replies can't both start the same generation run. Status history is
    recorded the same way wf_update() does it.
    """
    if not DB_AVAILABLE:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            rec = (
                db.query(WorkflowModel)
                .filter(WorkflowModel.id == workflow_id, WorkflowModel.status == from_status)
                .with_for_update()
                .first()
            )
            if not rec:
                return False
            _append_status_history(rec, to_status)
            rec.status = to_status
            for field, value in kwargs.items():
                if hasattr(rec, field):
                    setattr(rec, field, value)
            rec.updated_at = datetime.now(timezone.utc)
            return True
    except Exception as exc:
        logger.error("wf_claim_status(%s, %s -> %s): %s", workflow_id, from_status, to_status, exc)
        return False


def _live_filter(now: datetime):
    """
    SQL condition for "still answerable": created within WORKFLOW_TTL_HOURS,
    or a draft at waiting_approval created within APPROVAL_TTL_HOURS. Shared
    by the active lookup and the expiry sweep so the two can never disagree.
    """
    from sqlalchemy import and_, or_
    return or_(
        WorkflowModel.created_at >= now - timedelta(hours=WORKFLOW_TTL_HOURS),
        and_(
            WorkflowModel.status == "waiting_approval",
            WorkflowModel.created_at >= now - timedelta(hours=APPROVAL_TTL_HOURS),
        ),
    )


def wf_claim_draft_reminders(now: Optional[datetime] = None, limit: int = 50) -> list:
    """
    Atomically pick drafts due a reminder — at waiting_approval, started more
    than DRAFT_REMINDER_AFTER_HOURS ago, still answerable, no reminder sent
    yet — and stamp draft_reminder_sent_at so each gets at most one.
    Returns them as dicts. Locked rows are skipped, so an overlapping call
    can't claim the same draft twice.
    """
    if not DB_AVAILABLE:
        return []
    now = now or datetime.now(timezone.utc)
    try:
        with get_db() as db:
            if db is None:
                return []
            recs = (
                db.query(WorkflowModel)
                .filter(
                    WorkflowModel.status == "waiting_approval",
                    WorkflowModel.draft_reminder_sent_at.is_(None),
                    WorkflowModel.created_at < now - timedelta(hours=DRAFT_REMINDER_AFTER_HOURS),
                    _live_filter(now),
                )
                .order_by(WorkflowModel.created_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
                .all()
            )
            for rec in recs:
                rec.draft_reminder_sent_at = now
            return [_wf_to_dict(rec) for rec in recs]
    except Exception as exc:
        logger.error("wf_claim_draft_reminders: %s", exc)
        return []


def wf_find_active_by_phone(phone: str) -> Optional[dict]:
    """
    Return the most recent LIVE non-terminal workflow for a phone number.

    'phone' must be in +NNNNNNNNNN format (no whatsapp: prefix) — the same
    format used by sender_plain in the webhook handler.

    Workflows older than WORKFLOW_TTL_HOURS are ignored even though their
    status is non-terminal: they can no longer be answered (see the constant),
    so treating them as active only blocks the number forever.
    """
    if not DB_AVAILABLE:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = (
                db.query(WorkflowModel)
                .filter(
                    WorkflowModel.user_phone == phone,
                    ~WorkflowModel.status.in_(TERMINAL_STATUSES),
                    _live_filter(datetime.now(timezone.utc)),
                )
                .order_by(WorkflowModel.created_at.desc())
                .first()
            )
            return _wf_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("wf_find_active_by_phone(%s): %s", phone, exc)
        return None


def wf_get_most_recent_by_clerk_user(clerk_user_id: str) -> Optional[dict]:
    """
    Return the single most recent workflow for a Clerk user (any status) —
    used one-off to backfill the primary client's business_profiles row with
    a real phone number from their pipeline history.
    """
    if not DB_AVAILABLE or not clerk_user_id:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = (
                db.query(WorkflowModel)
                .filter(WorkflowModel.clerk_user_id == clerk_user_id)
                .order_by(WorkflowModel.created_at.desc())
                .first()
            )
            return _wf_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("wf_get_most_recent_by_clerk_user(%s): %s", clerk_user_id, exc)
        return None


def wf_get_recent_by_phone(phone: str, limit: int = 10) -> list:
    """
    Return the last `limit` full workflow records for this phone (most recent
    first) — used by the Analytics/Results Agent to summarise what's been
    published recently. Unlike wf_find_active_by_phone, this includes
    terminal (approved/rejected/error) workflows.
    """
    if not DB_AVAILABLE:
        return []
    try:
        with get_read_db() as db:
            if db is None:
                return []
            recs = (
                db.query(WorkflowModel)
                .filter(WorkflowModel.user_phone == phone)
                .order_by(WorkflowModel.created_at.desc())
                .limit(limit)
                .all()
            )
            return [_wf_to_dict(r) for r in recs]
    except Exception as exc:
        logger.error("wf_get_recent_by_phone(%s): %s", phone, exc)
        return []


def wf_expire_stale() -> int:
    """
    Mark every non-terminal workflow older than WORKFLOW_TTL_HOURS as 'error'.
    Returns how many were closed.

    wf_find_active_by_phone() already ignores these, so this is not what
    unblocks a number — it exists so the stored status matches reality.
    Otherwise the workflows table accumulates rows that read as in-progress
    forever, which makes the admin view, the performance digest and any
    manual debugging lie about what the pipeline is actually doing.

    'error' rather than a new 'expired' status deliberately: it is already in
    TERMINAL_STATUSES and already handled everywhere (the dashboard's polling
    stop-list, its step indicator, the digest's counts). Introducing a status
    that those places don't know about is exactly how the legacy 'published'
    rows ended up blocking numbers in the first place.
    """
    if not DB_AVAILABLE:
        return 0
    try:
        with get_db() as db:
            if db is None:
                return 0
            from sqlalchemy import not_
            stale = (
                db.query(WorkflowModel)
                .filter(
                    ~WorkflowModel.status.in_(TERMINAL_STATUSES),
                    not_(_live_filter(datetime.now(timezone.utc))),
                )
                .all()
            )
            for rec in stale:
                logger.info(
                    "Expiring workflow %s (%s, %s) — no reply within %sh",
                    rec.id, rec.user_phone, rec.status, WORKFLOW_TTL_HOURS,
                )
                _append_status_history(rec, "error")
                rec.status = "error"
                rec.updated_at = datetime.now(timezone.utc)
            return len(stale)
    except Exception as exc:
        logger.error("wf_expire_stale: %s", exc)
        return 0


def wf_find_due_for_publish(now_utc: datetime) -> list:
    """
    Return approved workflows whose deferred publish time has arrived —
    scheduler_service.py's run_due_publishes() poll query. Only ever
    non-empty for clients who set a publish_hour_local separate from their
    topic-send time; everyone else publishes immediately on APPROVE and
    never sets scheduled_publish_at at all, so this stays empty for them.
    """
    if not DB_AVAILABLE:
        return []
    try:
        with get_read_db() as db:
            if db is None:
                return []
            recs = (
                db.query(WorkflowModel)
                .filter(
                    WorkflowModel.status == "approved",
                    WorkflowModel.scheduled_publish_at.isnot(None),
                    WorkflowModel.scheduled_publish_at <= now_utc,
                )
                .all()
            )
            return [_wf_to_dict(r) for r in recs]
    except Exception as exc:
        logger.error("wf_find_due_for_publish: %s", exc)
        return []


def wf_list_library_rows(clerk_user_id: Optional[str], statuses: list, limit: int = 200) -> list:
    """
    Only what the Content Library list shows, for this user's workflows that
    are in one of `statuses` and have an article, most recent first. The word
    count is computed in Postgres so the article text itself is never sent.
    clerk_user_id=None means every client's, for the admin screen only.
    """
    if not DB_AVAILABLE or clerk_user_id == "":
        return []
    from sqlalchemy import func
    blog = WorkflowModel.blog_json
    article = blog["article_content"].astext
    try:
        with get_read_db() as db:
            if db is None:
                return []
            owner = [] if clerk_user_id is None else [WorkflowModel.clerk_user_id == clerk_user_id]
            recs = (
                db.query(
                    WorkflowModel.id, WorkflowModel.status, WorkflowModel.clerk_user_id,
                    WorkflowModel.selected_topic, WorkflowModel.page_title,
                    WorkflowModel.website_name,
                    WorkflowModel.created_at, WorkflowModel.updated_at,
                    blog["seo_title"].astext.label("seo_title"),
                    blog["meta_description"].astext.label("meta_description"),
                    blog["primary_keyword"].astext.label("primary_keyword"),
                    blog["hashtags"].label("hashtags"),
                    func.regexp_count(article, r"\S+").label("word_count"),
                )
                .filter(
                    *owner,
                    WorkflowModel.status.in_(statuses),
                    article != "",
                )
                .order_by(WorkflowModel.created_at.desc())
                .limit(limit)
                .all()
            )
            return [
                {
                    **r._asdict(),
                    "created_at": r.created_at.isoformat() if r.created_at else "",
                    "updated_at": r.updated_at.isoformat() if r.updated_at else "",
                }
                for r in recs
            ]
    except Exception as exc:
        logger.error("wf_list_library_rows(%s): %s", clerk_user_id, exc)
        return []


def wf_admin_history(clerk_user_id: str, limit: int = 100) -> list:
    """The columns the admin's workflow history shows, most recent first —
    not the generated blog, podcast and social text, which is most of a row."""
    if not DB_AVAILABLE or not clerk_user_id:
        return []
    W = WorkflowModel
    try:
        with get_read_db() as db:
            if db is None:
                return []
            recs = (
                db.query(
                    W.id, W.status, W.url, W.website_name, W.selected_topic, W.user_phone,
                    W.created_at, W.updated_at, W.scheduled_publish_at, W.error_detail,
                    W.status_history, W.topic_page, W.topics, W.focus_override,
                )
                .filter(W.clerk_user_id == clerk_user_id)
                .order_by(W.created_at.desc())
                .limit(limit)
                .all()
            )
            rows = []
            for r in recs:
                row = r._asdict()
                for name in ("created_at", "updated_at", "scheduled_publish_at"):
                    row[name] = row[name].isoformat() if row[name] else ""
                rows.append(row)
            return rows
    except Exception as exc:
        logger.error("wf_admin_history(%s): %s", clerk_user_id, exc)
        return []


def wf_status_counts(clerk_user_id: str) -> dict:
    """{status: how many of this client's workflows are in it}."""
    if not DB_AVAILABLE or not clerk_user_id:
        return {}
    from sqlalchemy import func
    try:
        with get_read_db() as db:
            if db is None:
                return {}
            rows = (
                db.query(WorkflowModel.status, func.count())
                .filter(WorkflowModel.clerk_user_id == clerk_user_id)
                .group_by(WorkflowModel.status)
                .all()
            )
            return {status: n for status, n in rows}
    except Exception as exc:
        logger.error("wf_status_counts(%s): %s", clerk_user_id, exc)
        return {}


def wf_list_by_clerk_user(clerk_user_id: str, limit: int = 200) -> list:
    """
    Return every workflow (any status) started by this Clerk user, most
    recent first, with full article content. For lists on screen use
    wf_list_library_rows(), which leaves the heavy columns out.
    """
    if not DB_AVAILABLE or not clerk_user_id:
        return []
    try:
        with get_read_db() as db:
            if db is None:
                return []
            recs = (
                db.query(WorkflowModel)
                .filter(WorkflowModel.clerk_user_id == clerk_user_id)
                .order_by(WorkflowModel.created_at.desc())
                .limit(limit)
                .all()
            )
            return [_wf_to_dict(r) for r in recs]
    except Exception as exc:
        logger.error("wf_list_by_clerk_user(%s): %s", clerk_user_id, exc)
        return []


def wf_get_recent_topic_history(clerk_user_id: str, limit: int = 10) -> list:
    """
    Return topic dicts ({title, based_on, topic_type, selected, answered})
    suggested across this CLIENT's last `limit` workflow runs (most recent
    first) — used by the Topic Research Agent to avoid repeating the same
    angles run over run, and to learn which kinds of topic this client
    actually picks (see `selected`).

    Carries based_on/topic_type, not just title, deliberately: a title-only
    avoid list only catches near-identical sentences ("EU AI Act
    Transparency Rules" vs "EU AI Act Article 50 Enforcement" read as
    unrelated strings even though they're the same underlying story reworded
    two days apart — confirmed happening in production). based_on is the
    real story/concept each title was anchored to, so the avoid-list prompt
    can say "this STORY was already covered" instead of just "this SENTENCE
    was already used," which is what the model actually needs to steer away
    from a still-current news story rather than just rephrasing it.

    Scoped by clerk_user_id, not phone number: a phone number is not a
    reliable proxy for "which client" — the WA Pipeline's optional "send to a
    different WhatsApp number" override means one real phone can legitimately
    receive workflows for multiple different clients. Scoping this by phone
    previously let one client's recent topics leak into another entirely
    unrelated client's "avoid repeating" list, which measurably biased the
    model toward blending both businesses' topics together in its output.
    """
    if not DB_AVAILABLE or not clerk_user_id:
        return []
    try:
        with get_read_db() as db:
            if db is None:
                return []
            recs = (
                db.query(WorkflowModel)
                .filter(WorkflowModel.clerk_user_id == clerk_user_id)
                .order_by(WorkflowModel.created_at.desc())
                .limit(limit)
                .all()
            )
            history = []
            for run_no, r in enumerate(recs):
                # selected_index defaults to -1 (nothing picked yet / never
                # answered), so an unanswered run contributes no positive
                # signal — but its topics still count as "already shown", which
                # is what the avoid-list needs.
                sel = r.selected_index if r.selected_index is not None else -1
                for i, t in enumerate(r.topics or []):
                    if isinstance(t, dict) and t.get("title"):
                        history.append({
                            "title":      t["title"],
                            "based_on":   t.get("based_on", ""),
                            "topic_type": t.get("topic_type", ""),
                            # Every send is an implicit A/B test the client
                            # already ran for us: picking #3 rejected 1,2,4,5.
                            # That signal was previously thrown away entirely
                            # even though selected_index was being stored.
                            # `answered` distinguishes a real rejection from a
                            # run nobody ever replied to.
                            "selected":   (i == sel),
                            "answered":   (sel >= 0),
                            # Which run it came from: with the 2-page list one
                            # run can show 10 topics, so "ignored" signals are
                            # counted per run (ai_research_service).
                            "run":        run_no,
                        })
            return history
    except Exception as exc:
        logger.error("wf_get_recent_topic_history(%s): %s", clerk_user_id, exc)
        return []


def wf_append_topic_batch(workflow_id: str, new_pool: list, batch_id: str, first_page: list) -> bool:
    """
    Phase 3 Change focus: add a new batch to this run without losing the old
    one. Appends `new_pool` to topic_pool (kept raw here — _wf_to_dict strips
    embeddings, so a read-modify-write through wf_get would drop the earlier
    batches' embeddings the repeat check needs), appends `first_page` to
    `topics`, and points topic_batch_offset at where the new batch starts.
    Row-locked so it can't interleave with a webhook claim.
    """
    if not DB_AVAILABLE:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            rec = (db.query(WorkflowModel).filter(WorkflowModel.id == workflow_id)
                   .with_for_update().first())
            if not rec:
                return False
            shown = list(rec.topics or [])
            rec.topic_pool = list(rec.topic_pool or []) + list(new_pool or [])
            rec.topic_batch_offset = len(shown)
            rec.topics = shown + list(first_page or [])
            rec.topic_batch_id = batch_id
            rec.topic_page = 1
            rec.updated_at = datetime.now(timezone.utc)
            return True
    except Exception as exc:
        logger.error("wf_append_topic_batch(%s): %s", workflow_id, exc)
        return False


def wf_get_topic_history_window(clerk_user_id: str, days: int = 90, max_runs: int = 80) -> list:
    """
    Topic Engine v2: every topic actually SHOWN to this client in the last
    `days` days (most recent first), for the 90-day repeat check. Same dict
    shape as wf_get_recent_topic_history plus `embedding` — taken from the
    run's topic_pool when that run was made by the v2 engine, so it is never
    computed twice; older runs have none and the engine embeds them on the fly.

    Only `topics` (what was shown) counts, never the rest of `topic_pool`:
    page-2 topics a client never saw are not "already covered".
    """
    if not DB_AVAILABLE or not clerk_user_id:
        return []
    try:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        with get_read_db() as db:
            if db is None:
                return []
            recs = (
                db.query(WorkflowModel.topics, WorkflowModel.topic_pool, WorkflowModel.selected_index)
                .filter(WorkflowModel.clerk_user_id == clerk_user_id,
                        WorkflowModel.created_at >= since)
                .order_by(WorkflowModel.created_at.desc())
                .limit(max_runs)
                .all()
            )
            history = []
            for topics, pool, sel in recs:
                sel = sel if sel is not None else -1
                vec_by_title = {
                    p.get("title"): p.get("embedding")
                    for p in (pool or []) if isinstance(p, dict) and p.get("embedding")
                }
                for i, t in enumerate(topics or []):
                    if isinstance(t, dict) and t.get("title"):
                        history.append({
                            "title":      t["title"],
                            "based_on":   t.get("based_on", ""),
                            "topic_type": t.get("topic_type", ""),
                            "selected":   (i == sel),
                            "answered":   (sel >= 0),
                            "embedding":  vec_by_title.get(t["title"]),
                        })
            return history
    except Exception as exc:
        logger.error("wf_get_topic_history_window(%s): %s", clerk_user_id, exc)
        return []


# ── Table initialisation (safety net) ────────────────────────────────────────

def init_workflow_tables() -> None:
    """
    Ensure the workflows table exists.
    Called from startup_event in main.py as a safety net alongside the
    other init_xxx_tables() calls — create_all() already handles this if
    this module is imported before startup, but an explicit call is safer.
    """
    if not DB_AVAILABLE:
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        WorkflowModel.__table__.create(bind=engine, checkfirst=True)
        logger.info("workflows table verified / created.")
    except Exception as exc:
        logger.error("init_workflow_tables: %s", exc)
