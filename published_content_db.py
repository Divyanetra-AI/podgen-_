"""
Published Content DB — ORM model and CRUD helpers for the published_content
table: one row per blog post or podcast episode made public via the shared
multi-tenant content API (public_content_routes.py) and/or the embed widget
(static/embed.js).

Follows the established pattern of zernio_db.py / business_profiles_db.py:
importing Base from database.py registers PublishedContent with the shared
metadata so Base.metadata.create_all() in init_db() creates the table
automatically when public_content_routes.py is imported by main.py.

Isolated module: no imports from main.py, routes, or DB helpers.
"""
from __future__ import annotations

import json
import logging
import re
import secrets
from datetime import datetime, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db, get_read_db

logger = logging.getLogger("contentai.published_content_db")

# ── ORM model ─────────────────────────────────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, Index, String, Text, UniqueConstraint
    from database import Base  # type: ignore[attr-defined]

    class PublishedContent(Base):
        """A publicly-servable blog post or podcast episode for one client."""
        __tablename__ = "published_content"

        id               = Column(String(24), primary_key=True)           # PC-XXXXXXXX
        clerk_user_id    = Column(String(128), nullable=False, index=True)  # owner — never exposed publicly
        content_type     = Column(String(10), nullable=False)             # "blog" | "podcast"
        title            = Column(Text, default="")
        slug             = Column(String(160), nullable=False)
        excerpt          = Column(Text, default="")
        content_html     = Column(Text, default="")                       # blog body, pre-rendered HTML (empty for podcasts)
        cover_image_url  = Column(Text, default="")
        cover_image_alt  = Column(Text, default="")                       # descriptive alt text — accessibility + image search
        audio_url        = Column(Text, default="")                       # podcast only
        duration         = Column(String(20), default="")                 # podcast only, e.g. "10 min"
        read_time        = Column(String(20), default="")                 # blog only, e.g. "4 min read"
        author           = Column(String(120), default="")
        category         = Column(String(80), default="")
        faq_json         = Column(Text, default="")                       # JSON list of {question, answer} — blog only, powers FAQPage schema
        workflow_id      = Column(String(20), default="")                 # traceability to WorkflowModel.id
        published_at     = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
        updated_at       = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

        __table_args__ = (
            UniqueConstraint("clerk_user_id", "content_type", "slug", name="uq_published_content_owner_type_slug"),
            Index("ix_published_content_owner_type", "clerk_user_id", "content_type"),
        )


# ── Internal helpers ──────────────────────────────────────────────────────────

def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug[:140] or "untitled"


def _safe_faq_list(raw: str) -> list:
    """Rows published before faq_json existed have it empty/NULL — treat that as no FAQ, not an error."""
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _pc_to_dict(rec) -> dict:
    return {
        "id":              rec.id,
        "clerk_user_id":   rec.clerk_user_id,
        "content_type":    rec.content_type,
        "title":           rec.title or "",
        "slug":            rec.slug,
        "excerpt":         rec.excerpt or "",
        "content_html":    rec.content_html or "",
        "cover_image_url": rec.cover_image_url or "",
        "cover_image_alt": rec.cover_image_alt or "",
        "audio_url":       rec.audio_url or "",
        "duration":        rec.duration or "",
        "read_time":       rec.read_time or "",
        "author":          rec.author or "",
        "category":        rec.category or "",
        "faq":             _safe_faq_list(rec.faq_json),
        "workflow_id":     rec.workflow_id or "",
        "published_at":    rec.published_at.isoformat() if rec.published_at else "",
        "updated_at":      rec.updated_at.isoformat() if rec.updated_at else "",
    }


def generate_unique_slug(clerk_user_id: str, content_type: str, title: str) -> str:
    """Per-(clerk_user_id, content_type) unique slug, appending -2, -3, ... on collision."""
    base = _slugify(title)
    if not DB_AVAILABLE:
        return base
    try:
        with get_db() as db:
            if db is None:
                return base
            candidate, n = base, 1
            while db.query(PublishedContent).filter_by(
                clerk_user_id=clerk_user_id, content_type=content_type, slug=candidate,
            ).first():
                n += 1
                candidate = f"{base}-{n}"
            return candidate
    except Exception as exc:
        logger.error("generate_unique_slug(%s,%s): %s", clerk_user_id, content_type, exc)
        return base


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def db_upsert_published_content(
    clerk_user_id: str,
    content_type: str,
    title: str,
    *,
    workflow_id: str = "",
    excerpt: str = "",
    content_html: str = "",
    cover_image_url: str = "",
    cover_image_alt: str = "",
    audio_url: str = "",
    duration: str = "",
    read_time: str = "",
    author: str = "",
    category: str = "",
    faq: Optional[list] = None,
) -> Optional[dict]:
    """
    Upsert keyed by (clerk_user_id, content_type, workflow_id) so re-running
    the publish step for the same workflow (e.g. a retry) updates the
    existing row instead of creating a duplicate. A fresh unique slug is
    only generated on first insert.
    """
    if not DB_AVAILABLE or not clerk_user_id or not title:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            rec = None
            if workflow_id:
                rec = (
                    db.query(PublishedContent)
                    .filter_by(clerk_user_id=clerk_user_id, content_type=content_type, workflow_id=workflow_id)
                    .first()
                )
            if rec is None:
                rec = PublishedContent(
                    id=f"PC-{secrets.token_hex(4).upper()}",
                    clerk_user_id=clerk_user_id,
                    content_type=content_type,
                    slug=generate_unique_slug(clerk_user_id, content_type, title),
                )
                db.add(rec)
            rec.title           = title
            rec.workflow_id     = workflow_id
            rec.excerpt         = excerpt
            rec.content_html    = content_html
            rec.cover_image_url = cover_image_url
            if cover_image_alt:
                rec.cover_image_alt = cover_image_alt
            rec.audio_url       = audio_url
            rec.duration        = duration
            rec.read_time       = read_time
            rec.author          = author
            rec.category        = category
            if faq:
                rec.faq_json = json.dumps(faq)
            rec.updated_at      = datetime.now(timezone.utc)
            db.flush()
            return _pc_to_dict(rec)
    except Exception as exc:
        logger.error("db_upsert_published_content(%s,%s): %s", clerk_user_id, content_type, exc)
        return None


def db_delete_published_content(clerk_user_id: str, workflow_id: str) -> bool:
    """Take one item off the public feed. True unless the delete itself failed."""
    if not DB_AVAILABLE or not clerk_user_id or not workflow_id:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            db.query(PublishedContent).filter_by(
                clerk_user_id=clerk_user_id, workflow_id=workflow_id,
            ).delete()
            return True
    except Exception as exc:
        logger.error("db_delete_published_content(%s,%s): %s", clerk_user_id, workflow_id, exc)
        return False


def db_list_published_content(clerk_user_id: str, content_type: str, limit: int = 20, offset: int = 0) -> list:
    """Newest-first (published_at desc), paginated."""
    if not DB_AVAILABLE or not clerk_user_id:
        return []
    try:
        with get_read_db() as db:
            if db is None:
                return []
            recs = (
                db.query(PublishedContent)
                .filter_by(clerk_user_id=clerk_user_id, content_type=content_type)
                .order_by(PublishedContent.published_at.desc())
                .offset(offset)
                .limit(limit)
                .all()
            )
            return [_pc_to_dict(r) for r in recs]
    except Exception as exc:
        logger.error("db_list_published_content(%s,%s): %s", clerk_user_id, content_type, exc)
        return []


def db_count_published_content(clerk_user_id: str, content_type: str) -> int:
    if not DB_AVAILABLE or not clerk_user_id:
        return 0
    try:
        with get_read_db() as db:
            if db is None:
                return 0
            return db.query(PublishedContent).filter_by(
                clerk_user_id=clerk_user_id, content_type=content_type,
            ).count()
    except Exception as exc:
        logger.error("db_count_published_content(%s,%s): %s", clerk_user_id, content_type, exc)
        return 0


def db_get_published_content_by_slug(clerk_user_id: str, content_type: str, slug: str) -> Optional[dict]:
    if not DB_AVAILABLE or not clerk_user_id or not slug:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = db.query(PublishedContent).filter_by(
                clerk_user_id=clerk_user_id, content_type=content_type, slug=slug,
            ).first()
            return _pc_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("db_get_published_content_by_slug(%s,%s,%s): %s", clerk_user_id, content_type, slug, exc)
        return None


# ── Table initialisation (safety net) ────────────────────────────────────────

def init_published_content_tables() -> None:
    if not DB_AVAILABLE:
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        PublishedContent.__table__.create(bind=engine, checkfirst=True)
        logger.info("published_content table verified / created.")
    except Exception as exc:
        logger.error("init_published_content_tables: %s", exc)
