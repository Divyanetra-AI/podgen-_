"""
Admin Routes — isolated FastAPI router for super-admin controls.

Plan-based feature gating is disabled for now (every client gets full
access once approved) — this router's main job is the plan-approval queue:
every client's chosen plan sits at approval_status="pending" until a super
admin reviews it here, and business_routes.py's /api/business/onboard
refuses to run until that review happens (see business_routes.py's
docstring for the full flow).

Routes:
  GET  /api/admin/status   — {"is_admin": bool} for the current user
  GET  /api/admin/clients  — list every client's business profile (+ email)
  POST /api/admin/clients/{clerk_user_id}/review — approve or reject a
                                                     client's pending plan

Every route except /status is hard-gated server-side by is_super_admin() —
the frontend hiding the Admin tab is a UX nicety, not the security boundary.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel

from admin_utils import is_super_admin
from business_profiles_db import (
    PLAN_CADENCE,
    db_claim_demo_run,
    db_get_business_profile,
    db_list_all_business_profiles,
    db_upsert_business_profile,
)
from business_routes import _compute_first_next_run
from database import db_get_user_email, db_get_user_emails
from demo_leads_db import db_list_leads
from internal_cms_routes import library_posts, library_post_detail
from whatsapp_workflow_db import wf_admin_history, wf_status_counts
from zernio_db import db_get_zernio_profile

logger = logging.getLogger("contentai.admin_routes")


class ReviewRequest(BaseModel):
    approval_status: str  # "approved" | "rejected"
    # Optional — the client already requested a plan via the dashboard's
    # plan-selection screen before ever reaching this queue, so approving
    # normally needs no plan override at all. Set only when the admin wants
    # to grant a DIFFERENT plan than what was requested.
    plan: Optional[str] = None


class AdminScheduleRequest(BaseModel):
    """
    Ongoing schedule/plan control — unlike ReviewRequest above (one-time,
    at approval), this lets an admin adjust an already-approved client's
    plan or timing at any point, e.g. to fix a client stuck on the wrong
    cadence or timezone without needing them to change it themselves.
    Same field semantics as business_routes.py's ProfileUpdateRequest
    (-1 on publish_hour_local clears it back to publish-immediately).
    """
    plan:               Optional[str] = None
    timezone:           Optional[str] = None
    run_hour_local:     Optional[int] = None
    publish_hour_local: Optional[int] = None
    anchor_weekday:     Optional[int] = None


def _require_admin(session: dict) -> str:
    clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
    if not is_super_admin(clerk_user_id):
        raise HTTPException(status_code=403, detail="Admin access required.")
    return clerk_user_id


def _next_calendar_day_at_run_hour(profile: dict) -> datetime:
    """
    Tomorrow's date (relative to right now, in the client's own timezone) at
    their run_hour_local — unconditionally +1 day, unlike
    business_routes._compute_first_next_run()'s "today if the slot hasn't
    passed yet, else tomorrow". A demo's first run must never land same-day:
    approve today -> first run tomorrow, second run the day after. Reads
    run_hour_local off the profile (defaults to 8, same default onboarding
    uses), so it stays on 8am unless the client has changed it themselves
    from the dashboard's schedule card.
    """
    tz = ZoneInfo(profile.get("timezone") or "Asia/Kolkata")
    now_local = datetime.now(timezone.utc).astimezone(tz)
    target_local = (now_local + timedelta(days=1)).replace(
        hour=profile.get("run_hour_local", 8), minute=0, second=0, microsecond=0,
    )
    return target_local.astimezone(timezone.utc)


def _stamp_demo_grant(fields: dict, effective_plan: str, profile: dict) -> None:
    """
    Start (or restart) a demo whenever an admin is granting plan == "demo"
    — called from both review_client() and update_schedule() so the two
    can't drift on how a demo grant is set up. effective_plan is passed in
    explicitly rather than read off `fields` because review_client() must
    also stamp a demo the CLIENT already requested (no plan override in
    that call, so "plan" was never added to `fields`) whenever it's being
    approved.

    A demo is exactly 2 automatic runs, never manual (there is no manual
    path for demo at all — see whatsapp_workflow_routes.py's workflow_start,
    admin-only now) and never open-ended: demo_runs_remaining is the actual
    cap, decremented by scheduler_service.py each time it reaches this
    profile, and business_profiles_db.db_find_due_profiles() stops
    returning the row once it hits 0 — no time window to exploit by
    stalling a reply. demo_expires_at is kept only as a rough "done by"
    estimate for the admin UI, not something anything actually gates on.

    The first run is tomorrow at their run_hour_local (default 8am), not
    minutes after approval — approve today, run tomorrow and the day after.
    """
    if effective_plan == "demo":
        fields["demo_runs_remaining"] = 2
        fields["demo_expires_at"] = datetime.now(timezone.utc) + timedelta(days=3)
        fields["next_run_at"] = _next_calendar_day_at_run_hour({**profile, **fields})


def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    # The GET handlers here are plain `def`, not `async def`: they do blocking
    # database I/O, so FastAPI must run them in a worker thread or they stall
    # every other request.

    @router.get("/api/admin/status")
    def admin_status(session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        return {"is_admin": is_super_admin(clerk_user_id)}

    @router.get("/api/admin/leads")
    def list_leads(session: dict = Depends(verify_session)):
        """Contacts left on static/demo.html's low-commitment lead form."""
        _require_admin(session)
        return {"leads": db_list_leads()}

    @router.get("/api/admin/clients")
    def list_clients(session: dict = Depends(verify_session)):
        _require_admin(session)
        profiles = db_list_all_business_profiles()
        emails = db_get_user_emails([p["clerk_user_id"] for p in profiles])
        for p in profiles:
            p["email"] = emails.get(p["clerk_user_id"], "")
            # One-glance brand kit health for the queue: "no_logo_found" means
            # images will show the name as a wordmark until a logo is uploaded.
            kit = p.get("brand_kit") or {}
            p["brand_kit_flags"] = {
                "status": kit.get("status") or "none",
                "issues": kit.get("issues") or [],
                "has_logo": bool(kit.get("logo") or (kit.get("overrides") or {}).get("logo")),
            }
        return {"clients": profiles}

    @router.get("/api/admin/content")
    def list_content(session: dict = Depends(verify_session)):
        """Every client's blogs and podcasts in one list, newest first."""
        _require_admin(session)
        posts = library_posts(None)
        emails = db_get_user_emails(list({p["clerk_user_id"] for p in posts if p["clerk_user_id"]}))
        for p in posts:
            p["owner_email"] = emails.get(p["clerk_user_id"], "")
        return {"posts": posts}

    @router.get("/api/admin/content/{post_id}")
    def content_detail(post_id: str, session: dict = Depends(verify_session)):
        _require_admin(session)
        post = library_post_detail(post_id, None)
        if not post:
            raise HTTPException(status_code=404, detail="Post not found.")
        return post

    @router.post("/api/admin/clients/{clerk_user_id}/review")
    def review_client(clerk_user_id: str, req: ReviewRequest, session: dict = Depends(verify_session)):
        _require_admin(session)
        status = (req.approval_status or "").strip().lower()
        if status not in ("approved", "rejected"):
            raise HTTPException(status_code=400, detail="approval_status must be 'approved' or 'rejected'.")

        # db_upsert_business_profile() CREATES a row when the ID doesn't exist,
        # so reviewing an ID that isn't a real client silently manufactured a
        # blank profile — approved, no business name, no phone, belonging to
        # nobody — which then showed up in this very list. Two such phantom
        # rows (with truncated clerk_user_ids) were found in production. Reject
        # unknown IDs instead of upserting them into existence.
        existing = db_get_business_profile(clerk_user_id)
        if not existing:
            raise HTTPException(status_code=404, detail="No such client.")

        fields: dict = {"approval_status": status}
        granted_plan = (req.plan or "").strip().lower()
        if granted_plan:
            if granted_plan not in PLAN_CADENCE:
                raise HTTPException(status_code=400, detail="plan must be 'starter', 'growth', 'pro', or 'demo'.")
            fields["plan"]    = granted_plan
            fields["cadence"] = PLAN_CADENCE[granted_plan]

        if status == "approved":
            # Covers both an admin overriding the plan to "demo" here AND
            # approving a client who already requested "demo" themselves
            # (no override in this request, so "plan" was never added above).
            _stamp_demo_grant(fields, granted_plan or existing.get("plan", ""), existing)

        ok = db_upsert_business_profile(clerk_user_id, **fields)
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to update approval status.")
        logger.info(
            "Client %s: approval_status -> %s%s",
            clerk_user_id[:14], status, f" (plan -> {granted_plan})" if granted_plan else "",
        )
        return {"success": True, "clerk_user_id": clerk_user_id, "approval_status": status, "plan": granted_plan or None}

    @router.get("/api/admin/clients/{clerk_user_id}")
    def client_detail(clerk_user_id: str, session: dict = Depends(verify_session)):
        """
        Everything an admin needs to diagnose one client without leaving the
        page: their profile, which platforms are actually connected (not
        just what they claim), and a breakdown of their workflow history by
        status — a client stuck with several non-terminal rows is exactly
        the "why didn't my content go out" pattern this exists to surface.
        """
        _require_admin(session)
        profile = db_get_business_profile(clerk_user_id)
        if not profile:
            raise HTTPException(status_code=404, detail="No such client.")
        profile["email"] = db_get_user_email(clerk_user_id)

        zernio = db_get_zernio_profile(clerk_user_id) or {}
        connections = {
            "linkedin":       bool(zernio.get("account_id")),
            "linkedin_org":   zernio.get("organization_name", ""),
            "twitter":        bool(zernio.get("twitter_account_id")),
            "instagram":      bool(zernio.get("instagram_account_id")),
            "googlebusiness": bool(zernio.get("googlebusiness_account_id")),
            "facebook":       bool(zernio.get("facebook_account_id")),
        }

        status_counts = wf_status_counts(clerk_user_id)

        return {
            "profile":         profile,
            "connections":     connections,
            "workflow_counts": status_counts,
            "workflow_total":  sum(status_counts.values()),
        }

    @router.get("/api/admin/clients/{clerk_user_id}/workflows")
    def client_workflows(clerk_user_id: str, session: dict = Depends(verify_session)):
        """
        Lightweight workflow list for the admin detail page — the full
        per-workflow record (blog/podcast/social content, ~10-30KB each)
        isn't needed to see status/timing at a glance, so only the fields
        the list view actually renders are returned.
        """
        _require_admin(session)
        workflows = wf_admin_history(clerk_user_id, limit=100)
        return {
            "workflows": [
                {
                    "id":                   w["id"],
                    "status":               w["status"],
                    "url":                  w["url"],
                    "website_name":         w["website_name"],
                    "selected_topic":       w["selected_topic"],
                    "user_phone":           w["user_phone"],
                    "created_at":           w["created_at"],
                    "updated_at":           w["updated_at"],
                    "scheduled_publish_at": w["scheduled_publish_at"],
                    "error_detail":         w.get("error_detail") or "",
                    "status_history":       w.get("status_history") or [],
                    # Phase 3: which page of the topic list the client is
                    # on, how many topics they've been shown, and any
                    # Change focus for this run.
                    "topic_page":           w.get("topic_page") or 1,
                    "topics_shown":         len([t for t in (w.get("topics") or [])
                                                 if not (isinstance(t, dict) and t.get("custom"))]),
                    "focus_override":       w.get("focus_override") or "",
                }
                for w in workflows
            ]
        }

    @router.post("/api/admin/clients/{clerk_user_id}/trigger-run")
    async def trigger_run(
        clerk_user_id: str,
        background_tasks: BackgroundTasks,
        session: dict = Depends(verify_session),
    ):
        """
        Force this client's pipeline to run right now, bypassing next_run_at
        entirely — the direct fix for "why didn't my content go out today"
        instead of waiting on/debugging the scheduler. Reuses
        scheduler_service._trigger_pipeline_for_profile(), which already
        guards against a second run starting while one is active on the same
        number, so this is safe to click even if unsure whether one's
        already in flight.
        """
        _require_admin(session)
        profile = db_get_business_profile(clerk_user_id)
        if not profile:
            raise HTTPException(status_code=404, detail="No such client.")
        if not profile.get("whatsapp_phone"):
            raise HTTPException(status_code=400, detail="Client has no WhatsApp number on file.")
        # A demo is capped at demo_runs_remaining, same as the scheduler —
        # consume one atomically before dispatching, or refuse.
        if profile.get("plan") == "demo" and db_claim_demo_run(clerk_user_id) is None:
            raise HTTPException(status_code=403, detail="Demo client has 0 runs remaining.")

        from scheduler_service import _trigger_pipeline_for_profile
        background_tasks.add_task(_trigger_pipeline_for_profile, profile)
        logger.info("Admin-triggered pipeline run — client %s", clerk_user_id[:14])
        return {"success": True}

    @router.post("/api/admin/clients/{clerk_user_id}/deactivate")
    def deactivate_client(clerk_user_id: str, session: dict = Depends(verify_session)):
        """
        Soft-delete: stamps deactivated_at, which excludes this client from
        db_find_due_profiles() (no more automatic runs) and makes
        business_routes.get_me() short-circuit (no more dashboard access).
        Deliberately does NOT touch workflows, social connections, or
        already-published content — reactivate_client() below fully
        restores this client by clearing the one field.
        """
        _require_admin(session)
        if not db_get_business_profile(clerk_user_id):
            raise HTTPException(status_code=404, detail="No such client.")
        ok = db_upsert_business_profile(clerk_user_id, deactivated_at=datetime.now(timezone.utc))
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to deactivate client.")
        logger.info("Client %s: deactivated", clerk_user_id[:14])
        return {"success": True, "profile": db_get_business_profile(clerk_user_id)}

    @router.post("/api/admin/clients/{clerk_user_id}/reactivate")
    def reactivate_client(clerk_user_id: str, session: dict = Depends(verify_session)):
        _require_admin(session)
        if not db_get_business_profile(clerk_user_id):
            raise HTTPException(status_code=404, detail="No such client.")
        ok = db_upsert_business_profile(clerk_user_id, deactivated_at=None)
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to reactivate client.")
        logger.info("Client %s: reactivated", clerk_user_id[:14])
        return {"success": True, "profile": db_get_business_profile(clerk_user_id)}

    @router.post("/api/admin/clients/{clerk_user_id}/schedule")
    def update_schedule(
        clerk_user_id: str,
        req: AdminScheduleRequest,
        session: dict = Depends(verify_session),
    ):
        _require_admin(session)
        current = db_get_business_profile(clerk_user_id)
        if not current:
            raise HTTPException(status_code=404, detail="No such client.")

        fields: dict = {}
        if req.plan is not None:
            plan = req.plan.strip().lower()
            if plan not in PLAN_CADENCE:
                raise HTTPException(status_code=400, detail="plan must be 'starter', 'growth', 'pro', or 'demo'.")
            fields["plan"] = plan
            fields["cadence"] = PLAN_CADENCE[plan]
        if req.timezone is not None:
            from zoneinfo import ZoneInfo
            try:
                ZoneInfo(req.timezone)
            except Exception:
                raise HTTPException(status_code=400, detail=f"Unknown timezone: {req.timezone}")
            fields["timezone"] = req.timezone
        if req.run_hour_local is not None:
            if not 0 <= req.run_hour_local <= 23:
                raise HTTPException(status_code=400, detail="run_hour_local must be 0-23.")
            fields["run_hour_local"] = req.run_hour_local
        if req.publish_hour_local is not None:
            if req.publish_hour_local == -1:
                fields["publish_hour_local"] = None
            elif 0 <= req.publish_hour_local <= 23:
                fields["publish_hour_local"] = req.publish_hour_local
            else:
                raise HTTPException(status_code=400, detail="publish_hour_local must be 0-23, or -1 to clear it.")
        if req.anchor_weekday is not None:
            if not 0 <= req.anchor_weekday <= 6:
                raise HTTPException(status_code=400, detail="anchor_weekday must be 0-6 (0=Monday).")
            fields["anchor_weekday"] = req.anchor_weekday

        if not fields:
            return {"success": True, "profile": current}

        # Same re-anchor rule as the client's own self-service edit
        # (business_routes.py) — otherwise a changed run_hour_local/timezone
        # doesn't take effect until whatever run was already queued fires.
        if {"run_hour_local", "anchor_weekday", "timezone"} & fields.keys():
            run_hour_local = fields.get("run_hour_local", current.get("run_hour_local", 8))
            tz_name = fields.get("timezone", current.get("timezone", "Asia/Kolkata"))
            fields["next_run_at"] = _compute_first_next_run(run_hour_local, tz_name)

        # Must run LAST — after every other field above, including a
        # timezone/run_hour_local changed in this same request — since a
        # demo grant's own "tomorrow, not today" next_run_at has to win over
        # the generic re-anchor rule just above, not the other way around.
        if req.plan is not None and plan == "demo":
            _stamp_demo_grant(fields, plan, {**current, **fields})

        ok = db_upsert_business_profile(clerk_user_id, **fields)
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to update schedule.")
        logger.info("Admin schedule update — client %s: %s", clerk_user_id[:14], list(fields.keys()))
        return {"success": True, "profile": db_get_business_profile(clerk_user_id)}

    return router
