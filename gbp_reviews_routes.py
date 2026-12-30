"""
GBP Reviews Routes — isolated FastAPI router for the Google Business Profile
(and Facebook Page) review auto-responder.

scheduler_service.py's check_new_reviews() job polls Zernio's unified
reviews inbox for every client with a connected Google Business Profile
location, drafts a reply for each new unreplied review with
review_response_service.generate_review_reply(), and pings the client on
WhatsApp with the draft. Nothing is ever posted automatically — v1 safety
model mirrors ads_routes.py's exactly: a reply only actually goes out
(reply_to_review() called) once a human replies APPROVE REVIEW on WhatsApp
(handled in main.py's webhook) or clicks Approve on the dashboard below.
post_review_reply() is the single implementation both paths call, so they
can't drift apart.

Routes:
  GET  /api/gbp/overview                 — is Google Business connected + tracked reviews
  GET  /api/gbp/reviews                  — list this client's tracked reviews
  POST /api/gbp/reviews/{id}/approve     — post the drafted reply now
  POST /api/gbp/reviews/{id}/reject      — discard the draft, never post it
  POST /api/gbp/reviews/{id}/regenerate  — redraft the reply if the tone is off
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException

import gbp_reviews_db  # noqa: F401 — registers GbpReview with Base.metadata
from gbp_reviews_db import db_get_gbp_review, db_list_gbp_reviews, db_update_gbp_review
from zernio_db import db_get_zernio_profile
from review_response_service import generate_review_reply
from zernio_service import reply_to_review

logger = logging.getLogger("contentai.gbp_reviews_routes")

_ZERNIO_API_KEY = os.getenv("ZERNIO_API_KEY", "")
_GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
_GEMINI_MODEL   = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")


def post_review_reply(review_id: str) -> dict:
    """Validate + actually post a drafted reply via Zernio, and persist the
    result. Shared by the WhatsApp APPROVE REVIEW webhook (main.py) and
    POST /api/gbp/reviews/{id}/approve below."""
    review = db_get_gbp_review(review_id)
    if not review:
        return {"success": False, "error": "Review not found."}
    if review["status"] != "pending_approval":
        return {"success": False, "error": f"Review is already {review['status']}."}
    if not _ZERNIO_API_KEY:
        return {"success": False, "error": "Zernio is not configured."}

    result = reply_to_review(
        _ZERNIO_API_KEY, review["zernio_review_id"], review["account_id"], review["drafted_reply"],
    )
    if result.get("success"):
        db_update_gbp_review(review_id, status="posted", replied_at=datetime.now(timezone.utc))
        return {"success": True}

    db_update_gbp_review(review_id, status="error", error=result.get("error", ""))
    return {"success": False, "error": result.get("error", "unknown error")}


def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    def _owned_review(review_id: str, clerk_user_id: str) -> dict:
        review = db_get_gbp_review(review_id)
        if not review or review["clerk_user_id"] != clerk_user_id:
            raise HTTPException(status_code=404, detail="Review not found.")
        return review

    # Plain `def`, not `async def`: the body does blocking I/O, so FastAPI must
    # run it in a worker thread or it stalls every other request.
    @router.get("/api/gbp/reviews")
    def list_reviews_route(session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        return {"reviews": db_list_gbp_reviews(clerk_user_id) if clerk_user_id else []}

    @router.get("/api/gbp/overview")
    def overview(session: dict = Depends(verify_session)):
        """
        Everything the Google Business screen can show from our own database.
        The dashboard asks this first, so someone who has not connected Google
        sees that at once instead of waiting on Google for nothing.
        """
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        zernio = db_get_zernio_profile(clerk_user_id) or {}
        return {
            "connected": bool(zernio.get("googlebusiness_account_id")),
            "reviews":   db_list_gbp_reviews(clerk_user_id) if clerk_user_id else [],
        }

    @router.post("/api/gbp/reviews/{review_id}/approve")
    async def approve_review(review_id: str, session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")
        _owned_review(review_id, clerk_user_id)

        result = post_review_reply(review_id)
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "Failed to post reply."))
        logger.info("Review reply posted from dashboard — %s, user %s", review_id, clerk_user_id[:14])
        return {"success": True, "review": db_get_gbp_review(review_id)}

    @router.post("/api/gbp/reviews/{review_id}/reject")
    async def reject_review(review_id: str, session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")
        review = _owned_review(review_id, clerk_user_id)
        if review["status"] != "pending_approval":
            raise HTTPException(status_code=400, detail=f"Review is already {review['status']}.")

        db_update_gbp_review(review_id, status="rejected")
        logger.info("Review reply rejected from dashboard — %s, user %s", review_id, clerk_user_id[:14])
        return {"success": True, "review": db_get_gbp_review(review_id)}

    @router.post("/api/gbp/reviews/{review_id}/regenerate")
    def regenerate_review(review_id: str, session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")
        review = _owned_review(review_id, clerk_user_id)
        if review["status"] != "pending_approval":
            raise HTTPException(status_code=400, detail=f"Review is already {review['status']}.")
        if not _GEMINI_API_KEY:
            raise HTTPException(status_code=503, detail="Gemini is not configured.")

        from business_profiles_db import db_get_business_profile
        profile = db_get_business_profile(clerk_user_id) or {}
        new_reply = generate_review_reply(
            _GEMINI_API_KEY, profile.get("business_name", ""),
            review["review_text"], review["rating"], _GEMINI_MODEL,
        )
        if not new_reply:
            raise HTTPException(status_code=502, detail="Failed to generate a new reply — try again.")

        db_update_gbp_review(review_id, drafted_reply=new_reply)
        return {"success": True, "review": db_get_gbp_review(review_id)}

    return router
