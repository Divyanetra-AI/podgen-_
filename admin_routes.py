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
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from admin_utils import is_super_admin
from business_profiles_db import (
    db_get_business_profile,
    db_list_all_business_profiles,
    db_upsert_business_profile,
)
from database import db_get_user_email

logger = logging.getLogger("contentai.admin_routes")


class ReviewRequest(BaseModel):
    approval_status: str  # "approved" | "rejected"


def _require_admin(session: dict) -> str:
    clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
    if not is_super_admin(clerk_user_id):
        raise HTTPException(status_code=403, detail="Admin access required.")
    return clerk_user_id


def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/status")
    async def admin_status(session: dict = Depends(verify_session)):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        return {"is_admin": is_super_admin(clerk_user_id)}

    @router.get("/api/admin/clients")
    async def list_clients(session: dict = Depends(verify_session)):
        _require_admin(session)
        profiles = db_list_all_business_profiles()
        for p in profiles:
            p["email"] = db_get_user_email(p["clerk_user_id"])
        return {"clients": profiles}

    @router.post("/api/admin/clients/{clerk_user_id}/review")
    async def review_client(clerk_user_id: str, req: ReviewRequest, session: dict = Depends(verify_session)):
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
        if not db_get_business_profile(clerk_user_id):
            raise HTTPException(status_code=404, detail="No such client.")

        ok = db_upsert_business_profile(clerk_user_id, approval_status=status)
        if not ok:
            raise HTTPException(status_code=500, detail="Failed to update approval status.")
        logger.info("Client %s: approval_status -> %s", clerk_user_id[:14], status)
        return {"success": True, "clerk_user_id": clerk_user_id, "approval_status": status}

    return router
