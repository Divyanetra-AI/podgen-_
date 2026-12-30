"""
Ads Routes — isolated FastAPI router for connecting ad platform accounts
(Meta Ads, LinkedIn Ads) via Zernio, setting a client's ad budget ceiling,
launching/rejecting proposed campaigns, and viewing campaign status.

Campaigns are still drafted by the agent (ads_agent_service.py, never spends
money itself). Launching one was originally WhatsApp-reply-only (APPROVE AD /
REJECT AD / SET BUDGET, still handled in main.py's webhook, kept working
unchanged) specifically as a deliberate friction/anti-fat-finger step before
real ad spend. The dashboard Approve/Reject buttons below are a second,
equally-authenticated path to the same action — a conscious tradeoff for
convenience over that extra friction, not an oversight. `launch_ad_campaign()`
is the single implementation both paths call, so they can't drift apart.

Routes:
  POST /api/ads/connect                 — get-or-create the user's Zernio
                                           profile, return a connect URL
  GET  /api/ads/accounts                — list this client's connected ad accounts
  POST /api/ads/disconnect              — stop using one connected ad account
  POST /api/ads/budget                  — set the max daily ad budget ceiling
  GET  /api/ads/campaigns               — list this client's ad campaigns
  POST /api/ads/campaigns/{id}/approve  — launch a proposed campaign now
  POST /api/ads/campaigns/{id}/reject   — reject a proposed campaign

Connection flow mirrors zernio_routes.py's connect-platform pattern exactly,
reusing the same Zernio profile and the same /api/zernio/callback popup-
closer page (extended there to also persist ad-account connections).
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import ad_accounts_db  # noqa: F401 — registers AdAccount with Base.metadata
from ad_accounts_db import db_delete_ad_account, db_get_ad_account, db_get_ad_accounts
import ad_campaigns_db  # noqa: F401 — registers AdCampaign with Base.metadata
from ad_campaigns_db import db_claim_ad_campaign, db_get_ad_campaign, db_list_ad_campaigns, db_update_ad_campaign
from business_profiles_db import db_get_business_profile, db_upsert_business_profile
from zernio_db import db_get_zernio_profile, db_upsert_zernio_profile
from zernio_service import create_ad, create_profile, get_connect_url

logger = logging.getLogger("contentai.ads_routes")

_API_KEY      = os.getenv("ZERNIO_API_KEY", "")
_REDIRECT_URI = os.getenv("ZERNIO_REDIRECT_URI", "http://localhost:8000/api/zernio/callback")

_AD_PLATFORMS = ("metaads", "linkedinads")


class AdConnectRequest(BaseModel):
    platform: str  # "metaads" | "linkedinads"


class AdBudgetRequest(BaseModel):
    max_daily_budget: float


def launch_ad_campaign(campaign_id: str) -> dict:
    """Validate budget ceiling + ad account, call zernio_service.create_ad(),
    and persist the result. Shared by the WhatsApp APPROVE AD webhook
    (main.py) and POST /api/ads/campaigns/{id}/approve below — keep any
    changes here in sync with both callers' expectations (both just need
    the returned dict's "success"/"error"/"budget_amount" keys).
    """
    campaign = db_get_ad_campaign(campaign_id)
    if not campaign:
        return {"success": False, "error": "Campaign not found."}
    if campaign["status"] != "proposed":
        return {"success": False, "error": f"Campaign is already {campaign['status']}."}

    profile = db_get_business_profile(campaign["clerk_user_id"]) or {}
    max_budget = profile.get("max_ad_budget_daily", 0) or 0
    if not max_budget:
        return {"success": False, "error": "No ad budget ceiling set on this account."}

    # The status check above is only a fast path for a friendly message — the
    # real guard is this atomic proposed → launching claim. The dashboard and
    # the WhatsApp APPROVE AD reply both call this function; without the
    # claim, two near-simultaneous approvals could both reach create_ad() and
    # launch (and spend on) the same campaign twice.
    claimed = db_claim_ad_campaign(campaign_id, "proposed", "launching")
    if not claimed:
        current = db_get_ad_campaign(campaign_id) or {}
        return {"success": False, "error": f"Campaign is already {current.get('status') or 'being processed'}."}
    campaign = claimed  # fresh row — budget may have changed via SET BUDGET since the read above
    budget_amount = min(campaign["budget_amount"], max_budget)

    ad_account = db_get_ad_account(campaign["clerk_user_id"], campaign["platform"])
    zernio_api_key = _API_KEY
    if not ad_account or not ad_account.get("ad_account_id") or not zernio_api_key:
        db_update_ad_campaign(campaign_id, status="error")
        return {"success": False, "error": "Ad account not properly connected."}

    try:
        result = create_ad(
            zernio_api_key, campaign["platform"],
            ad_account["account_id"], ad_account["ad_account_id"],
            campaign["name"], campaign["goal"],
            {"amount": budget_amount, "type": campaign["budget_type"]},
            {"startDate": campaign["schedule_start"], "endDate": campaign["schedule_end"]},
            campaign["creative"], campaign["targeting"],
        )
    except Exception as exc:
        # Never leave the row stuck in "launching". "error" (not "proposed")
        # on purpose: the ad may have been created before the failure, so it
        # must not become re-approvable and risk a second launch.
        logger.error("launch_ad_campaign(%s): create_ad raised: %s", campaign_id, exc)
        result = {"success": False, "error": "Ad platform request failed."}
    if result.get("success"):
        db_update_ad_campaign(
            campaign_id, status="live",
            zernio_ad_id=result.get("ad_id", ""), approved_at=datetime.now(timezone.utc),
        )
        return {"success": True, "budget_amount": budget_amount, "platform": campaign["platform"]}

    db_update_ad_campaign(campaign_id, status="error")
    return {"success": False, "error": result.get("error", "unknown error")}


def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    @router.post("/api/ads/connect")
    def ads_connect(req: AdConnectRequest, session: dict = Depends(verify_session)):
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
    def ads_accounts(session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        return {"accounts": db_get_ad_accounts(clerk_user_id) if clerk_user_id else []}

    @router.post("/api/ads/disconnect")
    def ads_disconnect(req: AdConnectRequest, session: dict = Depends(verify_session)):
        """
        Forget one ad account, so nothing can be launched through it. Local
        only, on purpose: it can share a login with the same client's Facebook
        or LinkedIn posting connection, which must keep working.
        """
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")
        platform = req.platform.lower().strip()
        if platform not in _AD_PLATFORMS:
            raise HTTPException(status_code=400, detail=f"platform must be one of: {', '.join(_AD_PLATFORMS)}")
        if not db_delete_ad_account(clerk_user_id, platform):
            raise HTTPException(status_code=404, detail="That ad account is not connected.")
        return {"success": True}

    @router.post("/api/ads/budget")
    def ads_set_budget(req: AdBudgetRequest, session: dict = Depends(verify_session)):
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
    def ads_campaigns(session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        return {"campaigns": db_list_ad_campaigns(clerk_user_id) if clerk_user_id else []}

    def _owned_campaign(campaign_id: str, clerk_user_id: str) -> dict:
        campaign = db_get_ad_campaign(campaign_id)
        if not campaign or campaign["clerk_user_id"] != clerk_user_id:
            raise HTTPException(status_code=404, detail="Campaign not found.")
        return campaign

    @router.post("/api/ads/campaigns/{campaign_id}/approve")
    async def ads_approve_campaign(campaign_id: str, session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")
        _owned_campaign(campaign_id, clerk_user_id)

        result = launch_ad_campaign(campaign_id)
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "Failed to launch campaign."))
        logger.info("Ad campaign launched from dashboard — %s, user %s", campaign_id, clerk_user_id[:14])
        return {"success": True, "campaign": db_get_ad_campaign(campaign_id)}

    @router.post("/api/ads/campaigns/{campaign_id}/reject")
    async def ads_reject_campaign(campaign_id: str, session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")
        campaign = _owned_campaign(campaign_id, clerk_user_id)
        if campaign["status"] != "proposed":
            raise HTTPException(status_code=400, detail=f"Campaign is already {campaign['status']}.")

        db_update_ad_campaign(campaign_id, status="rejected")
        logger.info("Ad campaign rejected from dashboard — %s, user %s", campaign_id, clerk_user_id[:14])
        return {"success": True, "campaign": db_get_ad_campaign(campaign_id)}

    return router
