"""
Topic DB — ORM model and helpers for the generated_topics table.

Imports the shared Base from database.py so that Base.metadata.create_all()
(called inside init_db() at startup) automatically creates this table too —
as long as this module is imported before startup_event runs, which is
guaranteed by topic_routes.py being imported at the bottom of main.py.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db

logger = logging.getLogger("contentai.topic_db")

# ── ORM model (only when DB is available) ────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, Integer, String, Text
    from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID

    # Re-use the same Base so create_all() in init_db() picks this table up.
    from database import Base  # type: ignore[attr-defined]

    class GeneratedTopics(Base):
        """AI research results — topic cards produced by the research pipeline."""

        __tablename__ = "generated_topics"

        id               = Column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
        clerk_user_id    = Column(String(128), nullable=True, index=True)
        website_or_niche = Column(Text, nullable=False, default="")
        niche_analysis   = Column(JSONB, default=dict)
        audience_profile = Column(JSONB, default=dict)
        trend_report     = Column(JSONB, default=dict)
        topic_cards      = Column(JSONB, default=list)
        research_summary = Column(Text, default="")
        topic_count      = Column(Integer, default=0)
        created_at       = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )


def init_topic_tables() -> None:
    """
    Ensure the generated_topics table exists.
    Called from startup_event in main.py as a safety net — create_all() already
    handles this if the module is imported before startup, but an explicit call
    is clearer and costs nothing.
    """
    if not DB_AVAILABLE:
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        GeneratedTopics.__table__.create(bind=engine, checkfirst=True)
        logger.info("generated_topics table verified / created.")
        print("[NetraSocial] generated_topics table ready.")
    except Exception as exc:
        logger.warning("init_topic_tables (non-fatal): %s", exc)
        print(f"[NetraSocial] init_topic_tables note: {exc}")


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def db_save_research_topics(
    clerk_user_id: str,
    website_or_niche: str,
    research_result: dict,
) -> Optional[str]:
    """
    Persist a research run to generated_topics.
    Returns the new record UUID as a string, or None on failure / no-DB mode.
    Never raises — callers treat this as fire-and-forget.
    """
    if not DB_AVAILABLE:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            topics = research_result.get("topic_cards", [])
            record = GeneratedTopics(
                clerk_user_id    = clerk_user_id or None,
                website_or_niche = website_or_niche,
                niche_analysis   = research_result.get("niche_analysis", {}),
                audience_profile = research_result.get("audience_profile", {}),
                trend_report     = research_result.get("trend_report", {}),
                topic_cards      = topics,
                research_summary = research_result.get("research_summary", ""),
                topic_count      = len(topics),
            )
            db.add(record)
            db.flush()
            record_id = str(record.id)
            logger.info("Research saved to DB: %s (%d topics)", record_id, len(topics))
            return record_id
    except Exception as exc:
        logger.error("db_save_research_topics: %s", exc)
    return None
