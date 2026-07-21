"""
Ads Routes — isolated FastAPI router for connecting ad platform accounts
(Meta Ads, LinkedIn Ads) via Zernio, setting a client's ad budget ceiling,
and viewing campaign proposals/status.

This is the supporting UI layer around the actual agentic ad system, which
lives in ads_agent_service.py (proposal) + main.py's webhook (APPROVE AD /
REJECT AD / SET BUDGET) — campaigns are drafted by the agent and approved
over WhatsApp by design, not built in this dashboard. These routes only
handle: connecting an ad account, setting the budget ceiling, and viewing
read-only campaign history/status.

Routes:
  POST /api/ads/connect    — get-or-create the user's Zernio profile, return
                              a one-time connect URL for an ad platform
  GET  /api/ads/accounts   — list this client's connected ad accounts
  POST /api/ads/budget     — set the max daily ad budget ceiling
  GET  /api/ads/campaigns  — list this client's ad campaigns (any status)

Connection flow mirrors zernio_routes.py's connect-platform pattern exactly,
reusing the same Zernio profile and the same /api/zernio/callback popup-
closer page (extended there to also persist ad-account connections).
"""
from __future__ import annotations

import logging
import os
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import ad_accounts_db  # noqa: F401 — registers AdAccount with Base.metadata
from ad_accounts_db import db_get_ad_accounts
import ad_campaigns_db  # noqa: F401 — registers AdCampaign with Base.metadata
from ad_campaigns_db import db_list_ad_campaigns
from business_profiles_db import db_upsert_business_profile
from zernio_db import db_get_zernio_profile, db_upsert_zernio_profile
from zernio_service import create_profile, get_connect_url

logger = logging.getLogger("contentai.ads_routes")

_API_KEY      = os.getenv("ZERNIO_API_KEY", "")
_REDIRECT_URI = os.getenv("ZERNIO_REDIRECT_URI", "http://localhost:8000/api/zernio/callback")

_AD_PLATFORMS = ("metaads", "linkedinads")


class AdConnectRequest(BaseModel):
    platform: str  # "metaads" | "linkedinads"


class AdBudgetRequest(BaseModel):
    max_daily_budget: float


def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    @router.post("/api/ads/connect")
    async def ads_connect(req: AdConnectRequest, session: dict = Depends(verify_session)):
        if not _API_KEY:
            raise HTTPException(status_code=503, detail="Zernio is not configured. Add ZERNIO_API_KEY to your .env file.")
        platform = req.platform.lower().strip()
        if platform not in _AD_PLATFORMS:
            raise HTTPException(status_code=400, detail=f"platform must be one of: {', '.join(_AD_PLATFORMS)}")

        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")

        # Same Zernio profile already used for organic LinkedIn/Twitter/Instagram —
        # ad accounts are a connection under it, not a separate profile.
        profile = db_get_zernio_profile(clerk_user_id)
        if not profile:
            profile_id = create_profile(_API_KEY, f"user-{clerk_user_id}")
            if not profile_id:
                raise HTTPException(status_code=502, detail="Failed to create a Zernio profile for this user.")
            db_upsert_zernio_profile(clerk_user_id, zernio_profile_id=profile_id)
        else:
            profile_id = profile["zernio_profile_id"]

        auth_url = get_connect_url(_API_KEY, platform, profile_id, _REDIRECT_URI)
        if not auth_url:
            raise HTTPException(status_code=502, detail=f"Failed to generate the {platform} connect URL from Zernio.")

        logger.info("Ads connect URL generated — platform %s, user %s", platform, clerk_user_id[:14])
        return {"url": auth_url}

    @router.get("/api/ads/accounts")
    async def ads_accounts(session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        return {"accounts": db_get_ad_accounts(clerk_user_id) if clerk_user_id else []}

    @router.post("/api/ads/budget")
    async def ads_set_budget(req: AdBudgetRequest, session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")
        if req.max_daily_budget <= 0:
            raise HTTPException(status_code=400, detail="max_daily_budget must be greater than 0.")
        ok = db_upsert_business_profile(clerk_user_id, max_ad_budget_daily=req.max_daily_budget)
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to save budget ceiling.")
        return {"success": True, "max_daily_budget": req.max_daily_budget}

    @router.get("/api/ads/campaigns")
    async def ads_campaigns(session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        return {"campaigns": db_list_ad_campaigns(clerk_user_id) if clerk_user_id else []}

    return router
