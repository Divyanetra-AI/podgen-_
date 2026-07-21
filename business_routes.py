"""
Business Routes — isolated FastAPI router for plan selection and onboarding.

Routes:
  POST /api/business/plan     — set the client's chosen plan (starter/growth/pro)
  POST /api/business/onboard  — capture business profile: either scrape a
                                 submitted website (reusing the Topic Research
                                 Agent's niche/audience agents) or accept
                                 manually-typed details, plus the WhatsApp
                                 number the scheduler will message. Gated on
                                 approval_status == "approved" — see below.
  GET  /api/business/me       — current profile + plan, for frontend routing

No payment integration — picking a plan just sets posting cadence/features
(see business_profiles_db.PLAN_CADENCE and the PLAN_FEATURES gate in
whatsapp_workflow_routes.py). Instead, a super admin (admin_routes.py's
/api/admin/clients/{id}/review) manually reviews each plan selection before
the client can reach the onboarding form — this is the real security
boundary, the frontend's pendingScreen is UX only.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from zoneinfo import ZoneInfo

import google.generativeai as genai
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from business_profiles_db import (
    PLAN_CADENCE,
    db_generate_unique_public_slug,
    db_get_business_profile,
    db_upsert_business_profile,
)
import business_profiles_db  # noqa: F401 — registers BusinessProfile with Base.metadata
from admin_utils import is_super_admin
from research_agent import AudienceProfilerAgent, NicheAnalyzerAgent
from web_utils import _clean_brand_name, _normalize_phone, _scrape_url

logger = logging.getLogger("contentai.business_routes")

_GEMINI_KEY   = os.getenv("GEMINI_API_KEY", "")
_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")


class PlanRequest(BaseModel):
    plan: str  # "starter" | "growth" | "pro"


class OnboardRequest(BaseModel):
    mode:           str  # "scraped" | "manual"
    website_url:    Optional[str] = None
    business_name:  Optional[str] = None
    niche_summary:  Optional[str] = None
    whatsapp_phone: str
    api_key:        Optional[str] = None


def _clerk_id(session: dict) -> str:
    cid = session.get("_clerk_user_id") or session.get("_token", "")
    if not cid:
        raise HTTPException(status_code=401, detail="Could not identify user.")
    return cid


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

    @router.post("/api/business/plan")
    async def set_plan(req: PlanRequest, session: dict = Depends(verify_session)):
        plan = (req.plan or "").strip().lower()
        if plan not in PLAN_CADENCE:
            raise HTTPException(status_code=400, detail="plan must be 'starter', 'growth', or 'pro'.")
        clerk_user_id = _clerk_id(session)
        fields = {"plan": plan, "cadence": PLAN_CADENCE[plan]}
        # Admins skip the review queue entirely — there's no one else to approve them.
        if is_super_admin(clerk_user_id):
            fields["approval_status"] = "approved"
        db_upsert_business_profile(clerk_user_id, **fields)
        logger.info("Plan set — user %s: %s", clerk_user_id[:14], plan)
        return {"success": True, "plan": plan, "cadence": PLAN_CADENCE[plan]}

    @router.post("/api/business/onboard")
    async def onboard(req: OnboardRequest, session: dict = Depends(verify_session)):
        clerk_user_id = _clerk_id(session)
        current = db_get_business_profile(clerk_user_id) or {}
        if current.get("approval_status") != "approved":
            raise HTTPException(status_code=403, detail="Your plan is pending admin approval.")
        mode = (req.mode or "").strip().lower()
        if mode not in ("scraped", "manual"):
            raise HTTPException(status_code=400, detail="mode must be 'scraped' or 'manual'.")

        phone = _normalize_phone((req.whatsapp_phone or "").strip())
        if len(phone) < 8:
            raise HTTPException(status_code=400, detail="A valid WhatsApp number is required.")

        api_key = (req.api_key or session.get("api_key") or _GEMINI_KEY)
        if mode == "scraped" and not api_key:
            raise HTTPException(status_code=400, detail="Gemini API key required to auto-detect a business profile.")

        fields: dict = {"onboarding_mode": mode, "whatsapp_phone": phone}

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
            fields.update(
                website_url   = (req.website_url or "").strip(),
                business_name = business_name,
                niche_summary = (req.niche_summary or "").strip(),
                niche_json    = {},
                audience_json = {},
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

        ok = db_upsert_business_profile(clerk_user_id, **fields)
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to save business profile.")

        logger.info("Onboarding complete — user %s (%s mode)", clerk_user_id[:14], mode)
        return {"success": True, "profile": db_get_business_profile(clerk_user_id)}

    @router.get("/api/business/me")
    async def get_me(session: dict = Depends(verify_session)):
        clerk_user_id = _clerk_id(session)
        profile = db_get_business_profile(clerk_user_id)
        if not profile:
            return {"onboarding_complete": False, "plan": ""}
        # Self-heal: admins auto-approve on set_plan(), but a profile row
        # created before approval_status existed (or before this admin was
        # added to SUPER_ADMIN_EMAILS) would otherwise be stuck at the
        # column's 'pending' default forever, since nothing re-calls
        # set_plan() on an existing account. Every /me fetch (i.e. every
        # login) corrects it here instead.
        if is_super_admin(clerk_user_id) and profile.get("approval_status") != "approved":
            db_upsert_business_profile(clerk_user_id, approval_status="approved")
            profile["approval_status"] = "approved"
        return profile

    return router
