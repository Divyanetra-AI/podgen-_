"""
GBP Listing Routes — for a client's already-connected Google Business
Profile location: a read-only completeness checklist, an AI-drafted
description rewrite (apply-gated, same proposal-then-approve shape as
gbp_reviews_routes.py), and a ready-to-forward review-request message built
from the listing's own Google review link.

Distinct from gbp_report_routes.py, which is the public, no-login "Free GBP
Health Report" lead magnet for a prospect who hasn't connected anything —
these routes only work for an authenticated client with a connected
googlebusiness_account_id.

Routes:
  GET  /api/gbp/listing                       — live listing + health checklist
  POST /api/gbp/listing/description/draft     — Gemini drafts a new description
  POST /api/gbp/listing/description/apply     — push an (edited) description live
  GET  /api/gbp/review-link                    — this client's Google review link + a ready WhatsApp message
"""
from __future__ import annotations

import logging
import os
from typing import Callable, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from gbp_listing_service import compute_listing_health, draft_listing_description
from zernio_db import db_get_zernio_profile
from zernio_service import get_location_details, update_location_details

logger = logging.getLogger("contentai.gbp_listing_routes")

_ZERNIO_API_KEY = os.getenv("ZERNIO_API_KEY", "")
_GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
_GEMINI_MODEL   = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")


class DescriptionApplyRequest(BaseModel):
    description: str


def _connected_account_id(clerk_user_id: str) -> str:
    zr = db_get_zernio_profile(clerk_user_id) or {}
    account_id = zr.get("googlebusiness_account_id", "")
    if not account_id:
        raise HTTPException(status_code=400, detail="Google Business Profile is not connected.")
    return account_id


def _review_link(details: dict, clerk_user_id: str) -> Optional[dict]:
    """The listing's own Google review link + a ready WhatsApp message, or None."""
    review_url = (details.get("location") or {}).get("reviewUrl", "")
    if not review_url:
        return None
    from business_profiles_db import db_get_business_profile
    profile = db_get_business_profile(clerk_user_id) or {}
    business_name = profile.get("business_name", "") or "us"
    message = (
        f"Hi! Thanks so much for choosing {business_name} 🙏 If you enjoyed the experience, "
        f"a quick Google review would mean a lot to us: {review_url}"
    )
    return {
        "review_url": review_url,
        "message": message,
        "whatsapp_share_url": f"https://wa.me/?text={quote(message)}",
    }


def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    # Plain `def`, not `async def`: the body does blocking I/O, so FastAPI must
    # run it in a worker thread or it stalls every other request.
    @router.get("/api/gbp/listing")
    def get_listing(session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")
        account_id = _connected_account_id(clerk_user_id)
        if not _ZERNIO_API_KEY:
            raise HTTPException(status_code=503, detail="Zernio is not configured.")

        details = get_location_details(_ZERNIO_API_KEY, account_id)
        if details is None:
            raise HTTPException(status_code=502, detail="Could not fetch your Google Business Profile listing.")

        health = compute_listing_health(details)
        return {
            "description": health["description"],
            "issues":      health["issues"],
            "categories":  (details.get("categories") or {}).get("primaryCategory", {}).get("displayName", ""),
            "website":     details.get("websiteUri", ""),
            # Same Google response, so the screen needs one request, not two.
            "review_link": _review_link(details, clerk_user_id),
        }

    @router.post("/api/gbp/listing/description/draft")
    def draft_description(session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")
        account_id = _connected_account_id(clerk_user_id)
        if not _ZERNIO_API_KEY or not _GEMINI_API_KEY:
            raise HTTPException(status_code=503, detail="Not configured.")

        details = get_location_details(_ZERNIO_API_KEY, account_id)
        if details is None:
            raise HTTPException(status_code=502, detail="Could not fetch your Google Business Profile listing.")

        from business_profiles_db import db_get_business_profile
        profile = db_get_business_profile(clerk_user_id) or {}
        current = (details.get("profile") or {}).get("description", "")
        category = (details.get("categories") or {}).get("primaryCategory", {}).get("displayName", "")

        draft = draft_listing_description(
            _GEMINI_API_KEY, profile.get("business_name", ""),
            [category] if category else [], current, _GEMINI_MODEL,
        )
        if not draft:
            raise HTTPException(status_code=502, detail="Failed to draft a description — try again.")
        return {"success": True, "description": draft}

    @router.post("/api/gbp/listing/description/apply")
    def apply_description(req: DescriptionApplyRequest, session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")
        account_id = _connected_account_id(clerk_user_id)
        if not _ZERNIO_API_KEY:
            raise HTTPException(status_code=503, detail="Zernio is not configured.")

        text = req.description.strip()
        if not text:
            raise HTTPException(status_code=400, detail="Description can't be empty.")
        if len(text) > 750:
            raise HTTPException(status_code=400, detail="Google's description limit is 750 characters.")

        result = update_location_details(_ZERNIO_API_KEY, account_id, {"profile": {"description": text}})
        if not result.get("success"):
            raise HTTPException(status_code=502, detail=result.get("error", "Failed to update your listing."))
        logger.info("GBP description updated — user %s", clerk_user_id[:14])
        return {"success": True}

    @router.get("/api/gbp/review-link")
    def review_link(session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")
        account_id = _connected_account_id(clerk_user_id)
        if not _ZERNIO_API_KEY:
            raise HTTPException(status_code=503, detail="Zernio is not configured.")

        details = get_location_details(_ZERNIO_API_KEY, account_id)
        if details is None:
            raise HTTPException(status_code=502, detail="Could not fetch your Google Business Profile listing.")
        link = _review_link(details, clerk_user_id)
        if not link:
            raise HTTPException(status_code=502, detail="Google didn't return a review link for this listing.")
        return link

    return router
