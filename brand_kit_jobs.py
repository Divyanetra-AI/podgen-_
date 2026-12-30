"""
Brand kit background jobs: when to (re)build a client's brand kit, and the
glue between brand_kit_service (pure extraction), media_storage (logo PNGs in
R2) and business_profiles_db (the brand_kit column).

Triggers, none of which ever wait on the extraction:
  - onboarding (business_routes.onboard) and a changed website URL
    (business_routes.update_profile): forced rebuild
  - the start of every client pipeline run (whatsapp_workflow_routes): only
    if needs_refresh() says one is due (never built, URL changed, 30+ days
    old, or a failed attempt 24h+ ago). This is also how existing clients get
    their first kit. Admin demo runs never trigger it.
  - the client/admin "refresh" endpoints (brand_kit_routes): forced

At most one extraction per client runs at a time (in-process set — fine
because this app is single-instance by design, see CLAUDE.md).
BRAND_KIT_AUTO=false turns off the automatic triggers; manual refresh and
overrides keep working.
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
from typing import Optional

from brand_kit_service import build_brand_kit, needs_refresh

logger = logging.getLogger("contentai.brand_kit_jobs")

_FONT_DIRS = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "brand", "fonts")]
_inflight: set = set()
_lock = threading.Lock()


def auto_enabled() -> bool:
    return os.getenv("BRAND_KIT_AUTO", "true").strip().lower() not in ("0", "false", "no", "off")


def asset_prefix(clerk_user_id: str) -> str:
    """R2 folder for a client's logo files. Hashed: public URLs never carry the Clerk ID."""
    return "brand/" + hashlib.sha256((clerk_user_id or "").encode()).hexdigest()[:16]


def font_dirs() -> list:
    return [d for d in _FONT_DIRS if os.path.isdir(d)]


def uploader():
    """media_storage.upload_image when R2 is configured, else None (kit keeps facts, no URLs)."""
    import media_storage
    return media_storage.upload_image if media_storage.is_configured() else None


def run_brand_kit_refresh(clerk_user_id: str, force: bool = False) -> Optional[dict]:
    """Build and store the kit now (blocking). Returns the stored kit or None."""
    from business_profiles_db import db_get_business_profile, db_save_brand_kit_auto
    profile = db_get_business_profile(clerk_user_id) or {}
    url = (profile.get("website_url") or "").strip()
    if not url:
        return None
    if not force and not needs_refresh(profile.get("brand_kit"), url):
        return None
    kit = build_brand_kit(
        url, profile.get("business_name") or "",
        api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.6-flash"),
        brief=profile.get("audience_brief") or {},
        upload=uploader(), asset_prefix=asset_prefix(clerk_user_id),
        font_dirs=font_dirs(),
    )
    saved = db_save_brand_kit_auto(clerk_user_id, kit)
    logger.info(
        "brand kit %s for %s: status=%s logo=%s primary=%s font=%s %sms%s",
        "stored" if saved else "NOT stored", clerk_user_id[:14], kit.get("status"),
        (kit.get("logo") or {}).get("quality", "none"), (kit.get("colors") or {}).get("primary"),
        (kit.get("fonts") or {}).get("heading") or "-", (kit.get("timings_ms") or {}).get("total", "?"),
        f" error={kit['error']}" if kit.get("error") else "",
    )
    return saved


def refresh_brand_kit_async(clerk_user_id: str, force: bool = False,
                            profile: Optional[dict] = None, automatic: bool = True) -> bool:
    """
    Start a background rebuild if one is due (or force). Returns True if a
    job was started. Never raises and never blocks the caller.
    """
    try:
        if not clerk_user_id:
            return False
        if automatic and not auto_enabled():
            return False
        if not force and profile is not None and not needs_refresh(
                profile.get("brand_kit"), profile.get("website_url") or ""):
            return False
        with _lock:
            if clerk_user_id in _inflight:
                return False
            _inflight.add(clerk_user_id)

        def work():
            try:
                run_brand_kit_refresh(clerk_user_id, force=force)
            except Exception as exc:
                logger.error("brand kit refresh crashed for %s: %s", clerk_user_id[:14], exc)
            finally:
                with _lock:
                    _inflight.discard(clerk_user_id)

        threading.Thread(target=work, name=f"brand-kit-{clerk_user_id[:10]}", daemon=True).start()
        return True
    except Exception as exc:
        logger.error("refresh_brand_kit_async(%s): %s", (clerk_user_id or "")[:14], exc)
        return False


def is_refreshing(clerk_user_id: str) -> bool:
    with _lock:
        return clerk_user_id in _inflight
