"""
Zernio DB — ORM model and CRUD helpers for the zernio_profiles table.

Isolated from all other tables. One row per Clerk user, tracking their Zernio
profile, connected LinkedIn account, and chosen company page (organization).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db

logger = logging.getLogger("contentai.zernio_db")


# ── ORM model ─────────────────────────────────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, String
    from database import Base  # type: ignore[attr-defined]

    class ZernioProfile(Base):
        """Stores the Zernio profile/account mapping keyed by Clerk user ID."""
        __tablename__ = "zernio_profiles"

        clerk_user_id      = Column(String(128), primary_key=True)
        zernio_profile_id  = Column(String(64),  nullable=False)
        account_id         = Column(String(64),  default="")   # connected LinkedIn account
        organization_urn   = Column(String(128), default="")   # chosen company page
        organization_name  = Column(String(255), default="")
        twitter_account_id   = Column(String(64), default="")  # connected Twitter/X account
        instagram_account_id = Column(String(64), default="")  # connected Instagram account
        googlebusiness_account_id = Column(String(64), default="")  # connected Google Business Profile location
        facebook_account_id  = Column(String(64), default="")  # connected Facebook Page
        created_at        = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )
        updated_at         = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )


# ── Table initialisation ──────────────────────────────────────────────────────

def init_zernio_tables() -> None:
    """Create zernio_profiles if it does not exist. Called from startup_event."""
    if not DB_AVAILABLE:
        print("[Zernio] DB not available — skipping table init")
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        ZernioProfile.__table__.create(bind=engine, checkfirst=True)
        print("[Zernio] zernio_profiles table ready.")
        logger.info("zernio_profiles table verified / created.")
    except Exception as exc:
        logger.warning("init_zernio_tables (non-fatal): %s", exc)
        print(f"[Zernio] init_zernio_tables note: {exc}")


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def db_upsert_zernio_profile(clerk_user_id: str, **fields) -> bool:
    """Insert or partially update the Zernio profile mapping for a Clerk user."""
    if not DB_AVAILABLE:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            rec = db.query(ZernioProfile).filter_by(clerk_user_id=clerk_user_id).first()
            if rec:
                for field, value in fields.items():
                    if hasattr(rec, field):
                        setattr(rec, field, value)
                rec.updated_at = datetime.now(timezone.utc)
            else:
                db.add(ZernioProfile(clerk_user_id=clerk_user_id, **fields))
            logger.info("Zernio profile upserted — user: %s", clerk_user_id[:14])
            return True
    except Exception as exc:
        logger.error("db_upsert_zernio_profile: %s", exc)
    return False


def db_get_zernio_profile(clerk_user_id: str) -> Optional[dict]:
    """Return the stored Zernio profile record for a user, or None."""
    if not DB_AVAILABLE:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            rec = db.query(ZernioProfile).filter_by(clerk_user_id=clerk_user_id).first()
            if rec:
                return {
                    "zernio_profile_id":     rec.zernio_profile_id,
                    "account_id":            rec.account_id or "",
                    "organization_urn":      rec.organization_urn or "",
                    "organization_name":     rec.organization_name or "",
                    "twitter_account_id":    rec.twitter_account_id or "",
                    "instagram_account_id":  rec.instagram_account_id or "",
                    "googlebusiness_account_id": rec.googlebusiness_account_id or "",
                    "facebook_account_id":   rec.facebook_account_id or "",
                }
    except Exception as exc:
        logger.error("db_get_zernio_profile: %s", exc)
    return None


def db_get_clerk_user_id_by_zernio_profile_id(zernio_profile_id: str) -> Optional[str]:
    """
    Reverse lookup: given the zernio_profile_id Zernio hands back in its OAuth
    callback query params, find which local Clerk user owns it. Used so the
    callback can persist a newly-connected account_id directly instead of
    relying solely on a later list_accounts() poll to rediscover it.
    """
    if not DB_AVAILABLE or not zernio_profile_id:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            rec = db.query(ZernioProfile).filter_by(zernio_profile_id=zernio_profile_id).first()
            return rec.clerk_user_id if rec else None
    except Exception as exc:
        logger.error("db_get_clerk_user_id_by_zernio_profile_id: %s", exc)
        return None


def db_list_googlebusiness_connected_profiles() -> list:
    """
    Every client with a connected Google Business Profile location — used by
    the scheduler's periodic review poll, which then looks up each client's
    business_profiles row separately for name/phone. Read-only, one query.
    """
    if not DB_AVAILABLE:
        return []
    try:
        with get_db() as db:
            if db is None:
                return []
            recs = (
                db.query(ZernioProfile)
                .filter(ZernioProfile.googlebusiness_account_id != "")
                .all()
            )
            return [
                {
                    "clerk_user_id":             rec.clerk_user_id,
                    "zernio_profile_id":         rec.zernio_profile_id,
                    "googlebusiness_account_id": rec.googlebusiness_account_id,
                }
                for rec in recs
            ]
    except Exception as exc:
        logger.error("db_list_googlebusiness_connected_profiles: %s", exc)
        return []


def db_delete_zernio_profile(clerk_user_id: str) -> bool:
    """Remove the local Zernio mapping for a user (does not delete the remote profile)."""
    if not DB_AVAILABLE:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            rec = db.query(ZernioProfile).filter_by(clerk_user_id=clerk_user_id).first()
            if rec:
                db.delete(rec)
                logger.info("Zernio profile mapping deleted for %s", clerk_user_id[:14])
                return True
    except Exception as exc:
        logger.error("db_delete_zernio_profile: %s", exc)
    return False
