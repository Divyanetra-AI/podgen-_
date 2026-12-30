"""
Brand kit API: read the extracted kit, set overrides, upload a logo, lock it,
or ask for a fresh extraction. A client manages their own; a super admin can
manage any client's (same operations, /api/admin/clients/{id}/brand-kit...).

Overrides always win over extracted values (brand_kit_service.
effective_brand_kit); "locked" stops automatic refreshes from rebuilding the
extracted part, and overrides survive every refresh either way
(business_profiles_db.db_save_brand_kit_auto re-reads them under a row lock).

No dashboard UI yet: these endpoints come first, the screens follow.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

import business_profiles_db  # noqa: F401 — registers BusinessProfile (brand_kit column) with Base.metadata
from admin_utils import is_super_admin
from brand_kit_jobs import asset_prefix, font_dirs, is_refreshing, refresh_brand_kit_async, uploader
from brand_kit_service import effective_brand_kit, process_uploaded_logo, validate_overrides
from business_profiles_db import db_get_business_profile, db_update_brand_kit

logger = logging.getLogger("contentai.brand_kit_routes")

MANUAL_REFRESH_COOLDOWN = timedelta(minutes=10)
_LOGO_UPLOAD_MAX = 2_000_000


class BrandKitPatch(BaseModel):
    overrides: Optional[dict] = None
    locked: Optional[bool] = None


def _session_user(session: dict) -> str:
    cid = session.get("_clerk_user_id") or session.get("_token", "")
    if not cid:
        raise HTTPException(status_code=401, detail="Could not identify user.")
    return cid


def _require_admin(session: dict) -> str:
    cid = _session_user(session)
    if not is_super_admin(cid):
        raise HTTPException(status_code=403, detail="Admin access required.")
    return cid


def _profile_or_404(clerk_user_id: str) -> dict:
    profile = db_get_business_profile(clerk_user_id)
    if not profile:
        raise HTTPException(status_code=404, detail="No business profile for this account.")
    return profile


def _view(clerk_user_id: str, profile: dict) -> dict:
    kit = profile.get("brand_kit") or {}
    extracted = {k: v for k, v in kit.items() if k not in ("overrides", "locked")}
    return {
        "brand_kit": extracted,
        "overrides": kit.get("overrides") or {},
        "locked": bool(kit.get("locked")),
        "effective": effective_brand_kit(kit, profile.get("business_name") or ""),
        "brand_kit_at": profile.get("brand_kit_at") or "",
        "refreshing": is_refreshing(clerk_user_id),
        "website_url": profile.get("website_url") or "",
    }


def _patch(clerk_user_id: str, req: BrandKitPatch) -> dict:
    _profile_or_404(clerk_user_id)
    if req.overrides is None and req.locked is None:
        raise HTTPException(status_code=400, detail="Nothing to change.")

    def mutate(kit: dict) -> dict:
        if req.overrides is not None:
            kit["overrides"] = validate_overrides(req.overrides, kit.get("overrides") or {})
        if req.locked is not None:
            kit["locked"] = req.locked
        return kit
    try:
        saved = db_update_brand_kit(clerk_user_id, mutate)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if saved is None:
        raise HTTPException(status_code=500, detail="Could not save the brand kit.")
    return _view(clerk_user_id, db_get_business_profile(clerk_user_id) or {})


def _upload_logo(clerk_user_id: str, file: UploadFile) -> dict:
    _profile_or_404(clerk_user_id)
    data = file.file.read(_LOGO_UPLOAD_MAX + 1)
    if len(data) > _LOGO_UPLOAD_MAX:
        raise HTTPException(status_code=413, detail="Logo must be under 2 MB.")
    up = uploader()
    if up is None:
        raise HTTPException(status_code=503, detail="Logo storage is not configured.")
    try:
        info = process_uploaded_logo(data, file.filename or "", file.content_type or "", up,
                                     asset_prefix(clerk_user_id), font_dirs())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Could not use this logo: {exc}")
    except Exception as exc:
        logger.warning("logo upload processing failed for %s: %s", clerk_user_id[:14], type(exc).__name__)
        raise HTTPException(status_code=400, detail="Could not read this image.")

    def mutate(kit: dict) -> dict:
        ov = dict(kit.get("overrides") or {})
        ov["logo"] = info
        kit["overrides"] = ov
        return kit
    if db_update_brand_kit(clerk_user_id, mutate) is None:
        raise HTTPException(status_code=500, detail="Could not save the logo.")
    logger.info("brand kit logo uploaded for %s (%s, %sx%s)", clerk_user_id[:14],
                info.get("quality"), info.get("width"), info.get("height"))
    return _view(clerk_user_id, db_get_business_profile(clerk_user_id) or {})


def _refresh(clerk_user_id: str, bypass_cooldown: bool = False) -> dict:
    profile = _profile_or_404(clerk_user_id)
    if not (profile.get("website_url") or "").strip():
        raise HTTPException(status_code=400, detail="Add your website URL first.")
    kit = profile.get("brand_kit") or {}
    if not bypass_cooldown and kit.get("attempted_at"):
        try:
            last = datetime.fromisoformat(kit["attempted_at"])
            if datetime.now(timezone.utc) - last < MANUAL_REFRESH_COOLDOWN:
                raise HTTPException(status_code=429, detail="The brand kit was refreshed a few minutes ago. Try again later.")
        except ValueError:
            pass
    started = refresh_brand_kit_async(clerk_user_id, force=True, automatic=False)
    view = _view(clerk_user_id, profile)
    view["refresh_started"] = started
    view["refreshing"] = True if started else view["refreshing"]
    return view


def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    # ── the client's own kit ────────────────────────────────────────────────
    @router.get("/api/business/brand-kit")
    def get_brand_kit(session: dict = Depends(verify_session)):
        cid = _session_user(session)
        return _view(cid, _profile_or_404(cid))

    @router.patch("/api/business/brand-kit")
    def patch_brand_kit(req: BrandKitPatch, session: dict = Depends(verify_session)):
        return _patch(_session_user(session), req)

    @router.post("/api/business/brand-kit/logo")
    def upload_brand_logo(file: UploadFile = File(...), session: dict = Depends(verify_session)):
        return _upload_logo(_session_user(session), file)

    @router.post("/api/business/brand-kit/refresh")
    def refresh_brand_kit(session: dict = Depends(verify_session)):
        return _refresh(_session_user(session))

    # ── admin: any client's kit ─────────────────────────────────────────────
    @router.get("/api/admin/clients/{clerk_user_id}/brand-kit")
    def admin_get_brand_kit(clerk_user_id: str, session: dict = Depends(verify_session)):
        _require_admin(session)
        return _view(clerk_user_id, _profile_or_404(clerk_user_id))

    @router.patch("/api/admin/clients/{clerk_user_id}/brand-kit")
    def admin_patch_brand_kit(clerk_user_id: str, req: BrandKitPatch,
                              session: dict = Depends(verify_session)):
        _require_admin(session)
        return _patch(clerk_user_id, req)

    @router.post("/api/admin/clients/{clerk_user_id}/brand-kit/logo")
    def admin_upload_brand_logo(clerk_user_id: str, file: UploadFile = File(...),
                                session: dict = Depends(verify_session)):
        _require_admin(session)
        return _upload_logo(clerk_user_id, file)

    @router.post("/api/admin/clients/{clerk_user_id}/brand-kit/refresh")
    def admin_refresh_brand_kit(clerk_user_id: str, session: dict = Depends(verify_session)):
        _require_admin(session)
        return _refresh(clerk_user_id, bypass_cooldown=True)

    return router
