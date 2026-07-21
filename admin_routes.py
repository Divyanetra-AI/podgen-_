"""
Admin Routes — isolated FastAPI router for super-admin controls.

Plan-based feature gating is disabled for now (every client gets full
access) — this router just gives admins visibility into who has signed up.

Routes:
  GET  /api/admin/status   — {"is_admin": bool} for the current user
  GET  /api/admin/clients  — list every client's business profile (+ email)

Every route except /status is hard-gated server-side by is_super_admin() —
the frontend hiding the Admin tab is a UX nicety, not the security boundary.
"""
from __future__ import annotations

import logging
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException

from admin_utils import is_super_admin
from business_profiles_db import db_list_all_business_profiles
from database import db_get_user_email

logger = logging.getLogger("contentai.admin_routes")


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

    return router
