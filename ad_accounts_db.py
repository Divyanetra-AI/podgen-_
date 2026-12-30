"""
Ad Accounts DB — ORM model and CRUD helpers for the ad_accounts table.

Separate from zernio_profiles (which tracks organic posting accounts) because
an ad account is a distinct connection: a client can have zero, one, or many
connected ad platforms (metaads, linkedinads, ...), each needing its own
adAccountId — a dedicated table scales across platforms without repeated
schema migrations the way zernio_profiles grew a new column per organic
platform (twitter_account_id, instagram_account_id, ...).

Isolated module: no imports from main.py, routes, or DB helpers.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db, get_read_db

logger = logging.getLogger("contentai.ad_accounts_db")

# ── ORM model ─────────────────────────────────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, String, UniqueConstraint
    from database import Base  # type: ignore[attr-defined]

    class AdAccount(Base):
        """One connected ad platform account for one client."""
        __tablename__ = "ad_accounts"

        id               = Column(String(24), primary_key=True)   # AA-XXXXXXXX
        clerk_user_id    = Column(String(128), nullable=False, index=True)
        platform         = Column(String(20), nullable=False)     # "metaads" | "linkedinads"
        account_id       = Column(String(64), default="")         # Zernio account id (auth identity)
        ad_account_id    = Column(String(128), default="")        # platform ad-account id (act_..., urn:li:sponsoredAccount:...)
        ad_account_name  = Column(String(255), default="")
        connected_at     = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

        __table_args__ = (
            UniqueConstraint("clerk_user_id", "platform", name="uq_ad_accounts_owner_platform"),
        )


# ── Table initialisation ──────────────────────────────────────────────────────

def init_ad_accounts_tables() -> None:
    if not DB_AVAILABLE:
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        AdAccount.__table__.create(bind=engine, checkfirst=True)
        logger.info("ad_accounts table verified / created.")
    except Exception as exc:
        logger.error("init_ad_accounts_tables: %s", exc)


# ── Internal helpers ──────────────────────────────────────────────────────────

def _aa_to_dict(rec) -> dict:
    return {
        "id":              rec.id,
        "clerk_user_id":   rec.clerk_user_id,
        "platform":        rec.platform,
        "account_id":      rec.account_id or "",
        "ad_account_id":   rec.ad_account_id or "",
        "ad_account_name": rec.ad_account_name or "",
        "connected_at":    rec.connected_at.isoformat() if rec.connected_at else "",
    }


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def db_upsert_ad_account(
    clerk_user_id: str,
    platform: str,
    account_id: str = "",
    ad_account_id: str = "",
    ad_account_name: str = "",
) -> bool:
    """Insert or update the connected ad account for (clerk_user_id, platform)."""
    if not DB_AVAILABLE or not clerk_user_id or not platform:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            rec = db.query(AdAccount).filter_by(clerk_user_id=clerk_user_id, platform=platform).first()
            if rec:
                if account_id:
                    rec.account_id = account_id
                if ad_account_id:
                    rec.ad_account_id = ad_account_id
                if ad_account_name:
                    rec.ad_account_name = ad_account_name
            else:
                import secrets
                db.add(AdAccount(
                    id=f"AA-{secrets.token_hex(4).upper()}",
                    clerk_user_id=clerk_user_id,
                    platform=platform,
                    account_id=account_id,
                    ad_account_id=ad_account_id,
                    ad_account_name=ad_account_name,
                ))
            logger.info("Ad account upserted — user: %s, platform: %s", clerk_user_id[:14], platform)
            return True
    except Exception as exc:
        logger.error("db_upsert_ad_account: %s", exc)
    return False


def db_get_ad_accounts(clerk_user_id: str) -> list:
    """Return all connected ad accounts for a client (empty list if none)."""
    if not DB_AVAILABLE or not clerk_user_id:
        return []
    try:
        with get_read_db() as db:
            if db is None:
                return []
            recs = db.query(AdAccount).filter_by(clerk_user_id=clerk_user_id).all()
            return [_aa_to_dict(r) for r in recs]
    except Exception as exc:
        logger.error("db_get_ad_accounts: %s", exc)
        return []


def db_get_ad_account(clerk_user_id: str, platform: str) -> Optional[dict]:
    if not DB_AVAILABLE or not clerk_user_id or not platform:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = db.query(AdAccount).filter_by(clerk_user_id=clerk_user_id, platform=platform).first()
            return _aa_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("db_get_ad_account: %s", exc)
        return None


def db_delete_ad_account(clerk_user_id: str, platform: str) -> bool:
    if not DB_AVAILABLE:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            rec = db.query(AdAccount).filter_by(clerk_user_id=clerk_user_id, platform=platform).first()
            if rec:
                db.delete(rec)
                return True
    except Exception as exc:
        logger.error("db_delete_ad_account: %s", exc)
    return False
