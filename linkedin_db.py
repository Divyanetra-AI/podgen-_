"""
LinkedIn DB — ORM model and CRUD helpers for the linkedin_tokens table.

Isolated from all other tables. One row per Clerk user; stores their
LinkedIn access token, personUrn, and display name.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db, get_read_db

logger = logging.getLogger("contentai.linkedin_db")


# ── ORM model ─────────────────────────────────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, String, Text
    from database import Base  # type: ignore[attr-defined]

    class LinkedInToken(Base):
        """Stores LinkedIn OAuth access tokens keyed by Clerk user ID."""
        __tablename__ = "linkedin_tokens"

        clerk_user_id = Column(String(128), primary_key=True)
        access_token  = Column(Text, nullable=False)
        person_urn    = Column(String(128), nullable=False)   # urn:li:person:XXXXX
        person_name   = Column(String(255), default="")
        person_email  = Column(String(255), default="")
        expires_at    = Column(DateTime(timezone=True), nullable=True)
        created_at    = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )
        updated_at    = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )


# ── Table initialisation ──────────────────────────────────────────────────────

def init_linkedin_tables() -> None:
    """Create linkedin_tokens if it does not exist. Called from startup_event."""
    if not DB_AVAILABLE:
        print("[LinkedIn] DB not available — skipping table init")
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        LinkedInToken.__table__.create(bind=engine, checkfirst=True)
        print("[LinkedIn] linkedin_tokens table ready.")
        logger.info("linkedin_tokens table verified / created.")
    except Exception as exc:
        logger.warning("init_linkedin_tables (non-fatal): %s", exc)
        print(f"[LinkedIn] init_linkedin_tables note: {exc}")


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def db_upsert_linkedin_token(
    clerk_user_id: str,
    access_token:  str,
    person_urn:    str,
    person_name:   str = "",
    person_email:  str = "",
    expires_at:    Optional[datetime] = None,
) -> bool:
    """Insert or update a LinkedIn token for the given Clerk user. Returns True on success."""
    if not DB_AVAILABLE:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            now = datetime.now(timezone.utc)
            rec = db.query(LinkedInToken).filter_by(clerk_user_id=clerk_user_id).first()
            if rec:
                rec.access_token = access_token
                rec.person_urn   = person_urn
                if person_name:
                    rec.person_name  = person_name
                if person_email:
                    rec.person_email = person_email
                rec.expires_at   = expires_at
                rec.updated_at   = now
            else:
                db.add(LinkedInToken(
                    clerk_user_id = clerk_user_id,
                    access_token  = access_token,
                    person_urn    = person_urn,
                    person_name   = person_name,
                    person_email  = person_email,
                    expires_at    = expires_at,
                ))
            print(f"[LinkedIn] token upserted — user: {clerk_user_id[:14]}… urn: {person_urn}")
            logger.info("LinkedIn token upserted — %s → %s", clerk_user_id[:14], person_urn)
            return True
    except Exception as exc:
        logger.error("db_upsert_linkedin_token: %s", exc)
    return False


def db_get_linkedin_token(clerk_user_id: str) -> Optional[dict]:
    """Return the stored token record for a user, or None if not found."""
    if not DB_AVAILABLE:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = db.query(LinkedInToken).filter_by(clerk_user_id=clerk_user_id).first()
            if rec:
                return {
                    "access_token": rec.access_token,
                    "person_urn":   rec.person_urn,
                    "person_name":  rec.person_name  or "",
                    "person_email": rec.person_email or "",
                    "expires_at":   rec.expires_at.isoformat() if rec.expires_at else None,
                    "connected":    True,
                }
    except Exception as exc:
        logger.error("db_get_linkedin_token: %s", exc)
    return None


def db_delete_linkedin_token(clerk_user_id: str) -> bool:
    """Hard-delete the stored token for a user. Returns True if a record was removed."""
    if not DB_AVAILABLE:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            rec = db.query(LinkedInToken).filter_by(clerk_user_id=clerk_user_id).first()
            if rec:
                db.delete(rec)
                print(f"[LinkedIn] token deleted — user: {clerk_user_id[:14]}…")
                logger.info("LinkedIn token deleted for %s", clerk_user_id[:14])
                return True
    except Exception as exc:
        logger.error("db_delete_linkedin_token: %s", exc)
    return False
