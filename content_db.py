"""
Content DB — ORM model and helpers for the ai_articles table (Phase 5).

Uses the same shared Base from database.py so Base.metadata.create_all()
(called inside init_db() at startup) automatically creates this table, as long
as this module is imported before startup_event runs — guaranteed because
content_routes.py (which imports this) is included at the bottom of main.py.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db

logger = logging.getLogger("contentai.content_db")

# ── ORM model (only when DB is available) ────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, Integer, String, Text
    from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID

    from database import Base  # type: ignore[attr-defined]

    class AiArticle(Base):
        """Full AI-generated articles produced by Phase 5 content generation."""

        __tablename__ = "ai_articles"

        id               = Column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
        clerk_user_id    = Column(String(128), nullable=True, index=True)
        topic            = Column(Text, nullable=False, default="")
        seo_title        = Column(Text, default="")
        meta_description = Column(Text, default="")
        keywords         = Column(JSONB, default=list)
        article_content  = Column(Text, default="")
        article_json     = Column(JSONB, default=dict)   # full Gemini response
        word_count       = Column(Integer, default=0)
        created_at       = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )


def init_article_tables() -> None:
    """
    Ensure the ai_articles table exists.
    Called explicitly in startup_event as a safety net alongside the
    automatic create_all() path.
    """
    if not DB_AVAILABLE:
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        AiArticle.__table__.create(bind=engine, checkfirst=True)
        logger.info("ai_articles table verified / created.")
        print("[NetraSocial] ai_articles table ready.")
    except Exception as exc:
        logger.warning("init_article_tables (non-fatal): %s", exc)
        print(f"[NetraSocial] init_article_tables note: {exc}")


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def db_save_article(
    clerk_user_id: str,
    topic: str,
    article_data: dict,
) -> Optional[str]:
    """
    Persist a generated article to ai_articles.
    Returns the new record UUID or None.  Never raises — fire-and-forget.
    """
    if not DB_AVAILABLE:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            record = AiArticle(
                clerk_user_id    = clerk_user_id or None,
                topic            = topic,
                seo_title        = article_data.get("seo_title", ""),
                meta_description = article_data.get("meta_description", ""),
                keywords         = article_data.get("keywords", []),
                article_content  = article_data.get("article_content", ""),
                article_json     = article_data,
                word_count       = article_data.get("word_count", 0),
            )
            db.add(record)
            db.flush()
            record_id = str(record.id)
            logger.info("Article saved: %s", record_id)
            print(f"[Content] DB save success — id: {record_id}")
            return record_id
    except Exception as exc:
        logger.error("db_save_article: %s", exc)
    return None
