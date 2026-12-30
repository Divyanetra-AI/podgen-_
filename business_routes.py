"""
Business Routes — isolated FastAPI router for plan selection and onboarding.

Routes:
  POST /api/business/plan     — set the client's chosen plan (starter/growth/pro)
  POST /api/business/onboard  — capture business profile: the contact's name,
                                 the WhatsApp number the scheduler will
                                 message, and either a website to scrape
                                 (reusing the Topic Research Agent's
                                 niche/audience agents) or manually-typed
                                 business details.
  GET  /api/business/me       — current profile + plan, for frontend routing

Signup flow:  sign up → /onboard (collect details) → admin review → dashboard

No payment integration — the plan just sets posting cadence (see
business_profiles_db.PLAN_CADENCE; the PLAN_FEATURES gate in
whatsapp_workflow_routes.py is currently disabled, every approved client
gets everything). New profiles default to "starter"/weekly because the
frontend no longer has a plan picker.

A super admin (admin_routes.py's /api/admin/clients/{id}/review) reviews
each client AFTER they submit their details — that review is the real
security boundary, the frontend's pendingScreen is UX only. Review
deliberately does not gate the onboarding form itself: doing so meant a
brand-new user, who by definition has no profile row and therefore no
approval_status, could never submit the form they'd just been routed to.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Callable, List, Optional
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import google.generativeai as genai
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from business_profiles_db import (
    PLAN_CADENCE,
    db_generate_unique_public_slug,
    db_get_business_profile,
    db_get_business_profile_by_phone,
    db_save_business_profile,
    db_upsert_business_profile,
)
import business_profiles_db  # noqa: F401 — registers BusinessProfile with Base.metadata
from admin_utils import is_super_admin
from research_agent import AudienceProfilerAgent, NicheAnalyzerAgent

from web_utils import _clean_brand_name, _normalize_phone, _scrape_url

logger = logging.getLogger("contentai.business_routes")

_GEMINI_KEY   = os.getenv("GEMINI_API_KEY", "")
_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")


class PlanRequest(BaseModel):
    plan: str  # "starter" | "growth" | "pro"


class OnboardRequest(BaseModel):
    mode:           str  # "scraped" | "manual"
    contact_name:   str
    website_url:    Optional[str] = None
    business_name:  Optional[str] = None
    niche_summary:  Optional[str] = None
    whatsapp_phone: str 
    api_key:        Optional[str] = None


class ProfileUpdateRequest(BaseModel):
    """Partial update for the dashboard's Settings/WhatsApp Flow sections —
    unlike /api/business/onboard, this never re-scrapes or calls Gemini, so
    it's safe to call as often as a user tweaks a field. Only an explicit
    allow-list of client-editable columns; plan/approval_status/public_slug
    etc. are deliberately not settable here."""
    contact_name:    Optional[str] = None
    business_name:   Optional[str] = None
    website_url:     Optional[str] = None
    # Where this client's site serves blog posts (e.g. "/blog", "/blogs",
    # "/insights") — used to build canonical URLs in structured data, so a
    # wrong value points search engines at 404s.
    blog_path_prefix: Optional[str] = None
    niche_summary:   Optional[str] = None
    service_area:    Optional[str] = None
    custom_topics:   Optional[List[str]] = None
    whatsapp_phone:  Optional[str] = None
    timezone:        Optional[str] = None
    run_hour_local:  Optional[int] = None
    # -1 means "clear it" (revert to publish-immediately) — a plain Optional
    # field can't distinguish "omitted, don't touch" from "explicitly set
    # back to null" over JSON, and this needs both: None here means "field
    # not sent," -1 sent explicitly means "turn deferred publishing off."
    publish_hour_local: Optional[int] = None
    anchor_weekday:  Optional[int] = None


class WebsiteRequest(BaseModel):
    business_name:    str
    website_url:      str = ""
    blog_path_prefix: str = "/blog"


def _clean_blog_path(raw: str) -> str:
    """Normalise to a leading-slash, no-trailing-slash segment so the canonical
    URL builder can concatenate it blindly."""
    prefix = (raw or "").strip()
    if prefix:
        prefix = ("/" + prefix.lstrip("/")).rstrip("/")
        if len(prefix) > 60 or " " in prefix:
            raise HTTPException(status_code=400, detail="The blog path must be a short URL path like /blog.")
    return prefix or "/blog"


def _clerk_id(session: dict) -> str:
    cid = session.get("_clerk_user_id") or session.get("_token", "")
    if not cid:
        raise HTTPException(status_code=401, detail="Could not identify user.")
    return cid


def _require_unclaimed_phone(phone: str, clerk_user_id: str) -> None:
    """
    Refuse a WhatsApp number that already belongs to a different client.

    Inbound replies are matched to a workflow by phone number alone
    (wf_find_active_by_phone), and to a pending ad campaign the same way
    (db_find_pending_by_phone) — neither carries a client identity. If two
    accounts shared a number, a bare "2" or "APPROVE" would resolve to
    whichever row the query returned first, so one client's approval could
    publish the other client's content to the other client's channels. The
    one-active-workflow-per-number rule in whatsapp_workflow_routes.py
    already assumes a number maps to exactly one client; this enforces it.

    Passing clerk_user_id lets a client re-save their own unchanged number.
    """
    owner = db_get_business_profile_by_phone(phone, exclude_clerk_user_id=clerk_user_id)
    if owner:
        raise HTTPException(
            status_code=409,
            detail=(
                "That WhatsApp number is already linked to another account"
                + (f" ({owner['business_name']})" if owner.get("business_name") else "")
                + ". Each account needs its own number, because WhatsApp replies "
                "are matched by number alone. Use a different number."
            ),
        )


def _compute_first_next_run(run_hour_local: int, tz_name: str) -> datetime:
    """First scheduled run: today at run_hour_local if still ahead, else tomorrow."""
    now = datetime.now(timezone.utc)
    local = now.astimezone(ZoneInfo(tz_name)).replace(
        hour=run_hour_local, minute=0, second=0, microsecond=0,
    )
    if local <= now.astimezone(ZoneInfo(tz_name)):
        local += timedelta(days=1)
    return local.astimezone(timezone.utc)


def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    # Handlers are plain `def`, not `async def`: they do blocking database I/O,
    # so FastAPI must run them in a worker thread or they stall every other
    # request.
    @router.post("/api/business/plan")
    def set_plan(req: PlanRequest, session: dict = Depends(verify_session)):
        plan = (req.plan or "").strip().lower()
        if plan not in PLAN_CADENCE:
            raise HTTPException(status_code=400, detail="plan must be 'starter', 'growth', or 'pro'.")
        clerk_user_id = _clerk_id(session)
        fields = {"plan": plan, "cadence": PLAN_CADENCE[plan]}
        # Admins skip the review queue entirely — there's no one else to approve them.
        if is_super_admin(clerk_user_id):
            fields["approval_status"] = "approved"
        if not db_upsert_business_profile(clerk_user_id, **fields):
            raise HTTPException(status_code=500, detail="Failed to save your plan. Please try again.")
        logger.info("Plan set — user %s: %s", clerk_user_id[:14], plan)
        return {"success": True, "plan": plan, "cadence": PLAN_CADENCE[plan]}

    @router.post("/api/business/onboard")
    def onboard(req: OnboardRequest, session: dict = Depends(verify_session)):
        clerk_user_id = _clerk_id(session)
        current = db_get_business_profile(clerk_user_id) or {}

        # Onboarding itself is deliberately NOT gated on approval — the review
        # happens *after* these details are submitted, not before. Gating it
        # up front (as this used to) made every new signup a dead end: a
        # brand-new user has no business_profiles row at all, so
        # current.get("approval_status") was None, never "approved", and the
        # form they'd just been routed to could only ever 403. Nothing else
        # created that row either, since the plan-picker that used to call
        # /api/business/plan no longer exists in the frontend. The real gate
        # is now approval_status below, enforced on the way *out* of this
        # endpoint and re-checked by every /api/business/me fetch.
        # Re-onboarding an already-rejected account stays blocked, though —
        # otherwise resubmitting the form would silently reset it to pending.
        if current.get("approval_status") == "rejected":
            raise HTTPException(
                status_code=403,
                detail="This account was not approved. Contact support if you think that's a mistake.",
            )

        mode = (req.mode or "").strip().lower()
        if mode not in ("scraped", "manual"):
            raise HTTPException(status_code=400, detail="mode must be 'scraped' or 'manual'.")

        contact_name = (req.contact_name or "").strip()
        if len(contact_name) < 2:
            raise HTTPException(status_code=400, detail="Your name is required.")

        phone = _normalize_phone((req.whatsapp_phone or "").strip())
        if len(phone) < 8:
            raise HTTPException(status_code=400, detail="A valid WhatsApp number is required.")
        _require_unclaimed_phone(phone, clerk_user_id)

        # Onboarding niche/audience analysis runs on the platform's own
        # Gemini key only — the req.api_key/session api_key per-tenant
        # override was dropped during the OpenAI migration elsewhere in the
        # app and not restored here since it was never re-verified end to end.
        api_key = _GEMINI_KEY
        if mode == "scraped" and not api_key:
            raise HTTPException(status_code=400, detail="An AI API key is required to auto-detect a business profile.")

        fields: dict = {
            "onboarding_mode": mode,
            "whatsapp_phone":  phone,
            "contact_name":    contact_name,
        }

        if mode == "scraped":
            url = (req.website_url or "").strip()
            if not url:
                raise HTTPException(status_code=400, detail="website_url is required for scraped onboarding.")
            page = _scrape_url(url)
            brand = _clean_brand_name(req.business_name or "", page.get("title", ""), url)

            genai.configure(api_key=api_key)
            model = genai.GenerativeModel(_GEMINI_MODEL)
            niche_context = f"{brand} ({url}) — page title: {page.get('title','')}. Summary: {page.get('summary','')[:500]}"
            niche_data    = NicheAnalyzerAgent(model).run(niche_context)
            audience_data = AudienceProfilerAgent(model).run(niche_context, niche_data)
            niche_summary = (
                f"{niche_data.get('niche', brand)} — audience: {audience_data.get('primary_audience', '')}"
            )

            fields.update(
                website_url   = url,
                business_name = brand,
                niche_json    = niche_data,
                audience_json = audience_data,
                niche_summary = niche_summary,
            )
        else:
            business_name = (req.business_name or "").strip()
            if not business_name:
                raise HTTPException(status_code=400, detail="business_name is required for manual onboarding.")
            url            = (req.website_url or "").strip()
            manual_summary = (req.niche_summary or "").strip()

            # Manual mode skips the scrape (no URL, or the client opted out
            # of auto-detection) but that's no reason to also skip niche/
            # audience research — there's still a business name, and often a
            # URL and a client-typed summary, to ground the same agents the
            # scraped path runs. Without this, every manually-onboarded
            # client's topic generation ran with zero niche/audience
            # grounding indefinitely (found while debugging repetitive
            # topics for a real client on this mode). Best-effort: a failure
            # here degrades to empty profiles, same as onboarding behaved
            # before this existed, rather than blocking onboarding.
            niche_data, audience_data = {}, {}
            if api_key:
                try:
                    genai.configure(api_key=api_key)
                    model = genai.GenerativeModel(_GEMINI_MODEL)
                    niche_context = business_name
                    if url:
                        niche_context += f" ({url})"
                    if manual_summary:
                        niche_context += f". {manual_summary}"
                    niche_data    = NicheAnalyzerAgent(model).run(niche_context)
                    audience_data = AudienceProfilerAgent(model).run(niche_context, niche_data)
                except Exception as exc:
                    logger.warning(
                        "manual onboarding niche/audience research failed for %s: %s",
                        clerk_user_id[:14], exc,
                    )
                    niche_data, audience_data = {}, {}

            fields.update(
                website_url   = url,
                business_name = business_name,
                niche_summary = manual_summary or (
                    f"{niche_data.get('niche', business_name)} — audience: {audience_data.get('primary_audience', '')}"
                    if niche_data else ""
                ),
                niche_json    = niche_data,
                audience_json = audience_data,
            )

        run_hour_local = current.get("run_hour_local", 8)
        tz_name        = current.get("timezone", "Asia/Kolkata")
        fields.update(
            onboarding_complete = True,
            timezone            = tz_name,
            run_hour_local      = run_hour_local,
            anchor_weekday      = datetime.now(timezone.utc).weekday(),
            next_run_at         = _compute_first_next_run(run_hour_local, tz_name),
            public_slug         = db_generate_unique_public_slug(clerk_user_id, fields.get("business_name", "")),
        )

        # Plan is deliberately NOT defaulted here — the dashboard shows a
        # dedicated plan-selection screen right after onboarding completes
        # (static/index.html's #planScreen), which calls POST
        # /api/business/plan once the user actually picks one. Leaving plan
        # unset ("") until then is the signal that screen's gate checks for.
        # This used to auto-default to "starter" here because the pricing
        # screen that called /api/business/plan had been removed from the
        # frontend entirely, leaving nothing to ever set a plan — that
        # picker now exists again, so the silent default was removed with
        # it. An existing plan is never touched by re-onboarding either way.

        # The review gate, moved to the way out. Admins have no one above
        # them to approve them, so they skip it — same rule set_plan() used.
        if is_super_admin(clerk_user_id):
            fields["approval_status"] = "approved"
        elif not current.get("approval_status") or current.get("approval_status") == "pending":
            fields["approval_status"] = "pending"

        ok = db_upsert_business_profile(clerk_user_id, **fields)
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to save business profile.")

        # Brand kit (colours, fonts, logo from the website) builds in the
        # background; onboarding never waits on it.
        if fields.get("website_url"):
            from brand_kit_jobs import refresh_brand_kit_async
            refresh_brand_kit_async(clerk_user_id, force=True)

        saved = db_get_business_profile(clerk_user_id)
        logger.info(
            "Onboarding complete — user %s (%s mode, approval=%s)",
            clerk_user_id[:14], mode, saved.get("approval_status") if saved else "?",
        )
        return {"success": True, "profile": saved}

    @router.get("/api/business/me")
    def get_me(session: dict = Depends(verify_session)):
        clerk_user_id = _clerk_id(session)
        profile = db_get_business_profile(clerk_user_id)
        # Lets the frontend route super admins straight to the dashboard
        # (Admin tab) instead of the onboarding / review screens.
        is_admin = is_super_admin(clerk_user_id)
        if not profile:
            return {"clerk_user_id": clerk_user_id, "onboarding_complete": False, "plan": "", "is_admin": is_admin}
        # Self-heal: admins auto-approve on set_plan(), but a profile row
        # created before approval_status existed (or before this admin was
        # added to SUPER_ADMIN_EMAILS) would otherwise be stuck at the
        # column's 'pending' default forever, since nothing re-calls
        # set_plan() on an existing account. Every /me fetch (i.e. every
        # login) corrects it here instead.
        if is_admin and profile.get("approval_status") != "approved":
            db_upsert_business_profile(clerk_user_id, approval_status="approved")
            profile["approval_status"] = "approved"

        # Self-heal a second impossible state: onboarding_complete=True with no
        # usable WhatsApp number. onboard() can't produce that (it validates the
        # phone first), but two other writers can — the primary-client backfill
        # in main.py, and any db_upsert_business_profile() call that sets
        # approval/plan fields on a row that was never really filled in. Such a
        # profile is stranded: the frontend only routes to the onboarding form
        # when onboarding_complete is false, so the one screen that could
        # supply the missing number is unreachable, and the account instead
        # sits on the review screen looking like it submitted details it never
        # submitted. Correcting the flag here sends them back to the form.
        if profile.get("onboarding_complete") and len(profile.get("whatsapp_phone") or "") < 8:
            db_upsert_business_profile(clerk_user_id, onboarding_complete=False)
            profile["onboarding_complete"] = False
            logger.info(
                "Profile %s marked incomplete — complete but no usable WhatsApp number",
                clerk_user_id[:14],
            )
        profile["is_admin"] = is_admin
        return profile

    @router.post("/api/business/website")
    def set_website(req: WebsiteRequest, session: dict = Depends(verify_session)):
        """
        Save which website this account publishes to and make sure it has a
        public feed address (public_slug). Onboarding normally assigns one,
        but admins skip onboarding and older profiles predate it, which left
        the Connect Website screen with nothing to offer them.
        """
        clerk_user_id = _clerk_id(session)
        name = req.business_name.strip()[:255]
        if len(name) < 2:
            raise HTTPException(status_code=400, detail="Enter your business name.")
        url = req.website_url.strip()
        if url:
            if "://" not in url:
                url = "https://" + url
            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https") or "." not in (parsed.hostname or ""):
                raise HTTPException(status_code=400, detail="Enter a full website address, like https://example.com.")
        fields: dict = {
            "business_name":    name,
            "website_url":      url,
            "blog_path_prefix": _clean_blog_path(req.blog_path_prefix),
            "public_slug":      db_generate_unique_public_slug(clerk_user_id, name),
        }
        is_admin = is_super_admin(clerk_user_id)
        if is_admin:
            fields["approval_status"] = "approved"
        previous_url = (db_get_business_profile(clerk_user_id) or {}).get("website_url") or ""
        saved = db_save_business_profile(clerk_user_id, **fields)
        if not saved:
            raise HTTPException(status_code=500, detail="Failed to save your website. Please try again.")
        # Same as a website change in Settings: pick up its logo and colours.
        if url != (previous_url):
            from brand_kit_jobs import refresh_brand_kit_async
            refresh_brand_kit_async(clerk_user_id, force=bool(url))
        logger.info("Website set — user %s, slug %s", clerk_user_id[:14], saved["public_slug"])
        return {"success": True, "profile": {**saved, "is_admin": is_admin}}

    @router.patch("/api/business/profile")
    def update_profile(req: ProfileUpdateRequest, session: dict = Depends(verify_session)):
        clerk_user_id = _clerk_id(session)
        current = db_get_business_profile(clerk_user_id)
        if not current:
            # Admins skip onboarding, so their row may not exist yet.
            if not is_super_admin(clerk_user_id):
                raise HTTPException(status_code=404, detail="Complete onboarding before editing your profile.")
            current = {}

        fields: dict = {}
        if req.contact_name is not None:
            fields["contact_name"] = req.contact_name.strip()
        if req.business_name is not None:
            fields["business_name"] = req.business_name.strip()
        if req.website_url is not None:
            fields["website_url"] = req.website_url.strip()
        if req.blog_path_prefix is not None:
            fields["blog_path_prefix"] = _clean_blog_path(req.blog_path_prefix)
        if req.niche_summary is not None:
            fields["niche_summary"] = req.niche_summary.strip()
        if req.service_area is not None:
            fields["service_area"] = req.service_area.strip()[:160]
        if req.custom_topics is not None:
            cleaned, seen = [], set()
            for t in req.custom_topics:
                t = (t or "").strip()[:80]
                if t and t.lower() not in seen:
                    seen.add(t.lower())
                    cleaned.append(t)
            fields["custom_topics"] = cleaned[:20]
        if req.whatsapp_phone is not None:
            phone = _normalize_phone(req.whatsapp_phone.strip())
            if len(phone) < 8:
                raise HTTPException(status_code=400, detail="A valid WhatsApp number is required.")
            _require_unclaimed_phone(phone, clerk_user_id)
            fields["whatsapp_phone"] = phone
        if req.timezone is not None:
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
                fields["publish_hour_local"] = None  # revert to publish-immediately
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

        # Re-anchor next_run_at whenever the schedule itself changes, same
        # calculation onboarding uses — otherwise a changed run_hour_local
        # wouldn't take effect until whatever run was already queued fires.
        if {"run_hour_local", "anchor_weekday", "timezone"} & fields.keys():
            run_hour_local = fields.get("run_hour_local", current.get("run_hour_local", 8))
            tz_name = fields.get("timezone", current.get("timezone", "Asia/Kolkata"))
            fields["next_run_at"] = _compute_first_next_run(run_hour_local, tz_name)

        if not current:  # an admin's first save creates the row
            fields["approval_status"] = "approved"
        saved = db_save_business_profile(clerk_user_id, **fields)
        if not saved:
            raise HTTPException(status_code=500, detail="Failed to save profile.")

        if "website_url" in fields and fields["website_url"] != (current.get("website_url") or ""):
            from brand_kit_jobs import refresh_brand_kit_async
            refresh_brand_kit_async(clerk_user_id, force=bool(fields["website_url"]))

        logger.info("Profile updated — user %s: %s", clerk_user_id[:14], list(fields.keys()))
        return {"success": True, "profile": saved}

    return router





    