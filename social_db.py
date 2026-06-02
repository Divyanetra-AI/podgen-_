"""
Social DB — ORM model and helpers for the ai_social_posts table (Phase 6).

Distinct from the existing social_posts table (which stores podcast social captions
produced by the blog/podcast generator in database.py). This table links posts to
Phase 5 ai_articles.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db

logger = logging.getLogger("contentai.social_db")

# ── ORM model ─────────────────────────────────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, String, Text
    from sqlalchemy.dialects.postgresql import UUID as PG_UUID

    from database import Base  # type: ignore[attr-defined]

    class AiSocialPost(Base):
        """Social posts generated from Phase 5 AI articles."""

        __tablename__ = "ai_social_posts"

        id             = Column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
        clerk_user_id  = Column(String(128), nullable=True, index=True)
        article_id     = Column(String(128), nullable=True)   # ai_articles UUID (nullable)
        platform       = Column(String(30),  nullable=False)  # linkedin | twitter | instagram
        generated_text = Column(Text, default="")
        topic          = Column(Text, default="")
        created_at     = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )


def init_social_tables() -> None:
    """
    Ensure the ai_social_posts table exists.
    Called in startup_event as a safety net alongside the automatic create_all() path.
    """
    if not DB_AVAILABLE:
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        AiSocialPost.__table__.create(bind=engine, checkfirst=True)
        logger.info("ai_social_posts table verified / created.")
        print("[Social AI] ai_social_posts table ready.")
    except Exception as exc:
        logger.warning("init_social_tables (non-fatal): %s", exc)
        print(f"[Social AI] init_social_tables note: {exc}")


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def db_save_social_post(
    clerk_user_id: str,
    article_id: str,
    platform: str,
    generated_text: str,
    topic: str = "",
) -> Optional[str]:
    """
    Persist a generated social post to ai_social_posts.
    Returns the new record UUID or None. Never raises — fire-and-forget.
    """
    if not DB_AVAILABLE:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            record = AiSocialPost(
                clerk_user_id  = clerk_user_id or None,
                article_id     = article_id or None,
                platform       = platform,
                generated_text = generated_text,
                topic          = topic,
            )
            db.add(record)
            db.flush()
            record_id = str(record.id)
            logger.info("Social post saved: %s (%s)", record_id, platform)
            print(f"[Social AI] DB save success — id: {record_id}, platform: {platform}")
            return record_id
    except Exception as exc:
        logger.error("db_save_social_post: %s", exc)
    return None
