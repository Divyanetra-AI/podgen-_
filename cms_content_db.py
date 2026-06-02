"""
CMS Content DB — ORM model and helpers for the cms_posts table.

Isolated module: imports shared Base from database.py so that
Base.metadata.create_all() in init_db() automatically creates this table
as long as this module is imported before startup_event runs (guaranteed
because cms_routes.py imports it at module level).

Table design: one row per blog post saved to the internal CMS.
Status lifecycle: draft → approved → published
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from database import DB_AVAILABLE, get_db

logger = logging.getLogger("contentai.cms_content_db")

# ── ORM model ─────────────────────────────────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, Integer, String, Text
    from sqlalchemy.dialects.postgresql import UUID as PG_UUID
    from database import Base  # type: ignore[attr-defined]

    class CmsPost(Base):
        """A blog post stored in the internal CMS with a status workflow."""
        __tablename__ = "cms_posts"

        id            = Column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
        clerk_user_id = Column(String(128), nullable=True, index=True)
        title         = Column(Text,        nullable=False, default="")
        slug          = Column(String(255), default="")
        content       = Column(Text,        default="")   # full markdown blog content
        excerpt       = Column(Text,        default="")   # meta_description / summary
        focus_keyword = Column(String(255), default="")
        tags_json     = Column(Text,        default="[]") # JSON-encoded list of tag strings
        status        = Column(String(20),  default="draft", index=True)  # draft|approved|published
        website_name  = Column(String(255), default="")
        word_count    = Column(Integer,     default=0)
        seo_score     = Column(Integer,     default=0)
        published_at  = Column(DateTime(timezone=True), nullable=True)
        created_at    = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )
        updated_at    = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )


# ── Table initialisation ──────────────────────────────────────────────────────

def init_cms_content_tables() -> None:
    """
    Create cms_posts if it does not exist.
    Called from startup_event in main.py as a safety net alongside create_all().
    """
    if not DB_AVAILABLE:
        print("[CMS Content] DB not available — skipping table init")
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        CmsPost.__table__.create(bind=engine, checkfirst=True)
        print("[CMS Content] cms_posts table ready.")
        logger.info("cms_posts table verified / created.")
    except Exception as exc:
        logger.warning("init_cms_content_tables (non-fatal): %s", exc)
        print(f"[CMS Content] init_cms_content_tables note: {exc}")


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def db_save_cms_post(
    clerk_user_id: str,
    title:         str,
    slug:          str = "",
    content:       str = "",
    excerpt:       str = "",
    focus_keyword: str = "",
    tags:          Optional[List[str]] = None,
    website_name:  str = "",
    word_count:    int = 0,
    seo_score:     int = 0,
) -> Optional[str]:
    """
    Insert a new CMS post with status='draft'.
    Returns the new UUID string or None on failure.
    """
    if not DB_AVAILABLE:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            record = CmsPost(
                clerk_user_id = clerk_user_id or None,
                title         = (title or "")[:1000],
                slug          = (slug  or "")[:255],
                content       = content or "",
                excerpt       = (excerpt or "")[:2000],
                focus_keyword = (focus_keyword or "")[:255],
                tags_json     = json.dumps(tags or []),
                status        = "draft",
                website_name  = (website_name or "")[:255],
                word_count    = max(0, word_count),
                seo_score     = max(0, min(100, seo_score)),
            )
            db.add(record)
            db.flush()
            post_id = str(record.id)
            print(f"[CMS Content] post saved — id: {post_id}, title: {title[:60]!r}")
            logger.info("CMS post saved: %s (%s)", post_id, title[:60])
            return post_id
    except Exception as exc:
        logger.error("db_save_cms_post: %s", exc)
    return None


def db_list_cms_posts(
    clerk_user_id: str,
    status_filter: Optional[str] = None,
) -> dict:
    """
    Return a list of posts for the user (without full content) plus status counts.

    Returns:
        {
          "posts": [...],
          "counts": {"total": int, "draft": int, "approved": int, "published": int}
        }
    """
    if not DB_AVAILABLE:
        return {"posts": [], "counts": {"total": 0, "draft": 0, "approved": 0, "published": 0}}
    try:
        with get_db() as db:
            if db is None:
                return {"posts": [], "counts": {"total": 0, "draft": 0, "approved": 0, "published": 0}}

            # All posts for this user (for counts)
            all_posts = (
                db.query(CmsPost)
                .filter(CmsPost.clerk_user_id == clerk_user_id)
                .order_by(CmsPost.created_at.desc())
                .all()
            )

            counts = {"total": len(all_posts), "draft": 0, "approved": 0, "published": 0}
            for p in all_posts:
                if p.status in counts:
                    counts[p.status] += 1

            # Optionally filter
            if status_filter and status_filter != "all":
                display_posts = [p for p in all_posts if p.status == status_filter]
            else:
                display_posts = all_posts

            posts = []
            for p in display_posts:
                try:
                    tags = json.loads(p.tags_json or "[]")
                except Exception:
                    tags = []
                posts.append({
                    "id":           str(p.id),
                    "title":        p.title,
                    "slug":         p.slug,
                    "excerpt":      p.excerpt,
                    "focus_keyword":p.focus_keyword,
                    "tags":         tags,
                    "status":       p.status,
                    "website_name": p.website_name,
                    "word_count":   p.word_count,
                    "seo_score":    p.seo_score,
                    "published_at": p.published_at.isoformat() if p.published_at else None,
                    "created_at":   p.created_at.isoformat() if p.created_at else None,
                    "updated_at":   p.updated_at.isoformat() if p.updated_at else None,
                })

            return {"posts": posts, "counts": counts}

    except Exception as exc:
        logger.error("db_list_cms_posts: %s", exc)
    return {"posts": [], "counts": {"total": 0, "draft": 0, "approved": 0, "published": 0}}


def db_update_cms_post_status(
    post_id:       str,
    clerk_user_id: str,
    new_status:    str,
) -> bool:
    """
    Change the status of a post owned by clerk_user_id.
    Sets published_at when transitioning to 'published'.
    Returns True on success.
    """
    if not DB_AVAILABLE:
        return False
    if new_status not in ("draft", "approved", "published"):
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            rec = (
                db.query(CmsPost)
                .filter(
                    CmsPost.id == uuid.UUID(post_id),
                    CmsPost.clerk_user_id == clerk_user_id,
                )
                .first()
            )
            if not rec:
                return False
            rec.status     = new_status
            rec.updated_at = datetime.now(timezone.utc)
            if new_status == "published" and not rec.published_at:
                rec.published_at = datetime.now(timezone.utc)
            print(f"[CMS Content] post {post_id} status → {new_status}")
            logger.info("CMS post status updated: %s → %s", post_id, new_status)
            return True
    except Exception as exc:
        logger.error("db_update_cms_post_status: %s", exc)
    return False


def db_delete_cms_post(post_id: str, clerk_user_id: str) -> bool:
    """Hard-delete a post owned by clerk_user_id. Returns True on success."""
    if not DB_AVAILABLE:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            rec = (
                db.query(CmsPost)
                .filter(
                    CmsPost.id == uuid.UUID(post_id),
                    CmsPost.clerk_user_id == clerk_user_id,
                )
                .first()
            )
            if not rec:
                return False
            db.delete(rec)
            print(f"[CMS Content] post deleted: {post_id}")
            logger.info("CMS post deleted: %s", post_id)
            return True
    except Exception as exc:
        logger.error("db_delete_cms_post: %s", exc)
    return False


def db_get_cms_post(post_id: str, clerk_user_id: str) -> Optional[dict]:
    """Return a single post including full content. Returns None if not found."""
    if not DB_AVAILABLE:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            rec = (
                db.query(CmsPost)
                .filter(
                    CmsPost.id == uuid.UUID(post_id),
                    CmsPost.clerk_user_id == clerk_user_id,
                )
                .first()
            )
            if not rec:
                return None
            try:
                tags = json.loads(rec.tags_json or "[]")
            except Exception:
                tags = []
            return {
                "id":           str(rec.id),
                "title":        rec.title,
                "slug":         rec.slug,
                "content":      rec.content,
                "excerpt":      rec.excerpt,
                "focus_keyword":rec.focus_keyword,
                "tags":         tags,
                "status":       rec.status,
                "website_name": rec.website_name,
                "word_count":   rec.word_count,
                "seo_score":    rec.seo_score,
                "published_at": rec.published_at.isoformat() if rec.published_at else None,
                "created_at":   rec.created_at.isoformat() if rec.created_at else None,
                "updated_at":   rec.updated_at.isoformat() if rec.updated_at else None,
            }
    except Exception as exc:
        logger.error("db_get_cms_post: %s", exc)
    return None
