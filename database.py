"""
Neon PostgreSQL persistence layer.
SQLAlchemy 2.x (sync ORM) + psycopg2-binary.

Gracefully degrades to in-memory-only mode when DATABASE_URL is absent,
so the app still boots without a database configured.
"""
from __future__ import annotations

import logging
import time
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger("contentai.db")

# ── Connection setup ─────────────────────────────────────────────────────────

DATABASE_URL: str = os.getenv("DATABASE_URL", "")
DB_AVAILABLE: bool = False

engine        = None
SessionLocal  = None
ReadSessionLocal = None
read_engine = None


def _build_engine(url: str, **options):
    from sqlalchemy import create_engine

    # Neon requires SSL; only inject connect_args when not already in the URL.
    # Keepalives notice a dropped connection instead of hanging on it.
    connect_args = {"keepalives": 1, "keepalives_idle": 30, "keepalives_interval": 10, "keepalives_count": 3}
    if "sslmode" not in url:
        connect_args["sslmode"] = "require"

    built = create_engine(
        url,
        pool_size=5,
        max_overflow=10,
        pool_recycle=1800,    # idle ones are pinged below, so age alone rarely matters
        connect_args=connect_args,
        **options,
    )
    _ping_idle_connections(built)
    return built


# pool_pre_ping would test the connection before every single use, which costs
# a full round trip each time. One used moments ago is still good, so only test
# those that have been sitting idle.
_PING_AFTER_IDLE_SECONDS = 30


def _ping_idle_connections(target) -> None:
    from sqlalchemy import event
    from sqlalchemy.exc import DisconnectionError

    @event.listens_for(target, "checkin")
    def _mark_used(_dbapi_conn, record):
        record.info["last_used"] = time.monotonic()

    @event.listens_for(target, "checkout")
    def _ping_if_idle(dbapi_conn, record, _proxy):
        last_used = record.info.get("last_used")
        if last_used is None or time.monotonic() - last_used < _PING_AFTER_IDLE_SECONDS:
            return
        try:
            target.dialect.do_ping(dbapi_conn)
        except Exception as exc:
            raise DisconnectionError() from exc  # the pool reconnects and retries


if DATABASE_URL:
    try:
        from sqlalchemy.orm import sessionmaker as _sessionmaker

        engine       = _build_engine(DATABASE_URL)
        SessionLocal = _sessionmaker(autocommit=False, autoflush=False, bind=engine)
        # A separate pool, because switching a shared connection in and out of
        # AUTOCOMMIT costs the very round trip it is meant to save.
        read_engine      = _build_engine(DATABASE_URL, isolation_level="AUTOCOMMIT")
        ReadSessionLocal = _sessionmaker(autoflush=False, bind=read_engine)
        DB_AVAILABLE = True
        logger.info("Neon PostgreSQL engine created.")
    except Exception as _e:
        logger.warning("Database engine creation failed (%s). Running without persistence.", _e)


# ── ORM models ───────────────────────────────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import (
        Boolean, Column, DateTime, Integer, String, Text
    )
    from sqlalchemy.dialects.postgresql import JSONB, UUID
    from sqlalchemy.orm import DeclarativeBase

    class Base(DeclarativeBase):
        pass

    # ── users ─────────────────────────────────────────────────────────────────
    class User(Base):
        """Clerk-authenticated users."""
        __tablename__ = "users"

        id            = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
        clerk_user_id = Column(String(128), unique=True, nullable=True, index=True)
        email         = Column(String(255), nullable=True, default="")
        username      = Column(String(100), nullable=True)
        created_at    = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )

    # ── sessions ──────────────────────────────────────────────────────────────
    class SessionRecord(Base):
        """Persistent bearer-token sessions (survives server restarts)."""
        __tablename__ = "sessions"

        id           = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
        token        = Column(String(128), unique=True, nullable=False, index=True)
        username     = Column(String(100), nullable=False)
        website_name = Column(String(255), default="")
        api_key      = Column(Text, default="")   # legacy user-supplied Gemini key — no
        # longer read by any AI call as of the OpenAI migration (no per-tenant
        # BYO-key path exists for OpenAI); column kept for now, unused
        is_active    = Column(Boolean, default=True)
        created_at   = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )
        last_used    = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )

    # ── generated_content ─────────────────────────────────────────────────────
    class GeneratedContent(Base):
        """Blog posts and podcast scripts produced by the AI."""
        __tablename__ = "generated_content"

        id            = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
        session_token = Column(String(128), nullable=False, index=True)
        username      = Column(String(100), nullable=False)
        website_name  = Column(String(255), default="")
        content_type  = Column(String(20), nullable=False)  # "blog" | "podcast"
        topic         = Column(Text, default="")
        content_json  = Column(JSONB, default=dict)         # full AI response payload
        created_at    = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )

    # ── social_posts ──────────────────────────────────────────────────────────
    class SocialPost(Base):
        """LinkedIn / Twitter / Instagram captions derived from generated content."""
        __tablename__ = "social_posts"

        id            = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
        content_id    = Column(UUID(as_uuid=True), nullable=True)   # → generated_content
        session_token = Column(String(128), nullable=False, index=True)
        username      = Column(String(100), nullable=False)
        platform      = Column(String(30), nullable=False)           # twitter | linkedin | instagram
        post_text     = Column(Text, default="")
        website_name  = Column(String(255), default="")
        topic         = Column(Text, default="")
        status        = Column(String(20), default="draft")          # draft | scheduled | published
        created_at    = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )

    # ── client_approvals ──────────────────────────────────────────────────────
    class ClientApproval(Base):
        """WhatsApp / SMS blog approval workflow records."""
        __tablename__ = "client_approvals"

        id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
        approval_id = Column(String(20), unique=True, nullable=False, index=True)
        to_number   = Column(String(30), nullable=False)
        blog_title  = Column(Text, default="")
        blog_slug   = Column(String(255), default="")
        status      = Column(String(20), default="pending")   # pending | approved | rejected
        channel     = Column(String(10), default="whatsapp")  # whatsapp | sms
        content_id  = Column(UUID(as_uuid=True), nullable=True)
        reason      = Column(Text, default="")
        sent_at     = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )
        updated_at  = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )

    # ── publishing_logs ───────────────────────────────────────────────────────
    class PublishingLog(Base):
        """Immutable audit trail for every publishing action."""
        __tablename__ = "publishing_logs"

        id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
        content_id  = Column(UUID(as_uuid=True), nullable=True)
        approval_id = Column(String(20), nullable=True, index=True)
        username    = Column(String(100), default="")
        action      = Column(String(50), nullable=False)  # login | logout | generate | sent | approved | rejected | published | failed
        channel     = Column(String(20), default="")      # whatsapp | sms | api
        details     = Column(JSONB, default=dict)
        created_at  = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )


# ── Session context manager ───────────────────────────────────────────────────

@contextmanager
def get_db():
    if not DB_AVAILABLE:
        yield None
        return
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def get_read_db():
    """
    get_db() for code that only reads. With no transaction to open and commit,
    a query is one round trip instead of three. Never write through this: each
    statement would commit on its own, with nothing to roll back.
    """
    if not DB_AVAILABLE:
        yield None
        return
    db = ReadSessionLocal()
    try:
        yield db
    finally:
        db.close()


# ── Database initialisation ───────────────────────────────────────────────────

def _run_migrations() -> None:
    """
    Add missing columns to existing tables without dropping data.
    Each statement runs in its own connection+transaction so a PostgreSQL
    error on one statement never aborts the others.
    """
    from sqlalchemy import text

    migrations = [
        (
            "add clerk_user_id",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS clerk_user_id VARCHAR(128)",
        ),
        (
            "add email",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(255) NOT NULL DEFAULT ''",
        ),
        (
            "drop username not-null",
            "ALTER TABLE users ALTER COLUMN username DROP NOT NULL",
        ),
        (
            "unique index clerk_user_id",
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_clerk_user_id "
            "ON users(clerk_user_id)",
        ),
        (
            "drop username unique index",
            # ix_users_username was created by an earlier schema that marked username
            # as globally unique.  Usernames are NOT globally unique — only
            # clerk_user_id is the primary identifier.  Drop it so that two users
            # with the same username (e.g. "John") can both exist.
            "DROP INDEX IF EXISTS ix_users_username",
        ),
        (
            "add linkedin_carousel_url",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS linkedin_carousel_url TEXT DEFAULT ''",
        ),
        (
            "add linkedin_carousel_title",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS linkedin_carousel_title TEXT DEFAULT ''",
        ),
        (
            "add podcast_script",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS podcast_script TEXT DEFAULT ''",
        ),
        (
            "add podcast_audio_path",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS podcast_audio_path TEXT DEFAULT ''",
        ),
        (
            "add podcast_audio_mime",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS podcast_audio_mime TEXT DEFAULT ''",
        ),
        (
            "add podcast_generation_status",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS podcast_generation_status VARCHAR(20) DEFAULT 'pending'",
        ),
        (
            "add strapi_blog_id",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS strapi_blog_id TEXT DEFAULT ''",
        ),
        (
            "add strapi_podcast_id",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS strapi_podcast_id TEXT DEFAULT ''",
        ),
        (
            "add blog_cover_url",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS blog_cover_url TEXT DEFAULT ''",
        ),
        (
            "add podcast_audio_strapi_id",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS podcast_audio_strapi_id INTEGER",
        ),
        (
            "add podcast_cover_strapi_id",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS podcast_cover_strapi_id INTEGER",
        ),
        (
            "add twitter_post",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS twitter_post TEXT DEFAULT ''",
        ),
        (
            "add instagram_post",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS instagram_post TEXT DEFAULT ''",
        ),
        (
            "add zernio twitter_account_id",
            "ALTER TABLE zernio_profiles ADD COLUMN IF NOT EXISTS twitter_account_id VARCHAR(64) DEFAULT ''",
        ),
        (
            "add zernio instagram_account_id",
            "ALTER TABLE zernio_profiles ADD COLUMN IF NOT EXISTS instagram_account_id VARCHAR(64) DEFAULT ''",
        ),
        (
            "add instagram_image_url",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS instagram_image_url TEXT DEFAULT ''",
        ),
        (
            "add business_profiles.public_slug",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS public_slug VARCHAR(80)",
        ),
        (
            "add business_profiles.public_slug unique index",
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_business_profiles_public_slug "
            "ON business_profiles (public_slug) WHERE public_slug IS NOT NULL",
        ),
        (
            "add business_profiles.max_ad_budget_daily",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS max_ad_budget_daily NUMERIC(10,2)",
        ),
        (
            "add business_profiles.approval_status",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS approval_status VARCHAR(20) DEFAULT 'pending'",
        ),
        (
            "add business_profiles.contact_name",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS contact_name VARCHAR(120) DEFAULT ''",
        ),
        (
            "add business_profiles.demo_expires_at",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS demo_expires_at TIMESTAMPTZ",
        ),
        (
            "add business_profiles.demo_runs_remaining",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS demo_runs_remaining INTEGER",
        ),
        (
            "add business_profiles.deactivated_at",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS deactivated_at TIMESTAMPTZ",
        ),
        (
            "add workflows.status_history",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS status_history JSONB DEFAULT '[]'::jsonb",
        ),
        (
            "add business_profiles.service_area",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS service_area VARCHAR(160) DEFAULT ''",
        ),
        (
            "add zernio googlebusiness_account_id",
            "ALTER TABLE zernio_profiles ADD COLUMN IF NOT EXISTS googlebusiness_account_id VARCHAR(64) DEFAULT ''",
        ),
        (
            "add google_business_post",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS google_business_post TEXT DEFAULT ''",
        ),
        (
            "add google_business_cta",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS google_business_cta VARCHAR(20) DEFAULT ''",
        ),
        (
            "add google_business_image_url",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS google_business_image_url TEXT DEFAULT ''",
        ),
        (
            "add google_business_post_id",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS google_business_post_id TEXT DEFAULT ''",
        ),
        (
            "add zernio facebook_account_id",
            "ALTER TABLE zernio_profiles ADD COLUMN IF NOT EXISTS facebook_account_id VARCHAR(64) DEFAULT ''",
        ),
        (
            "add facebook_post",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS facebook_post TEXT DEFAULT ''",
        ),
        (
            "add facebook_image_url",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS facebook_image_url TEXT DEFAULT ''",
        ),
        (
            "add facebook_post_id",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS facebook_post_id TEXT DEFAULT ''",
        ),
        (
            "add business_profiles.custom_topics",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS custom_topics JSONB DEFAULT '[]'::jsonb",
        ),
        (
            "add business_profiles.publish_hour_local",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS publish_hour_local INTEGER",
        ),
        (
            "add workflows.scheduled_publish_at",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS scheduled_publish_at TIMESTAMPTZ",
        ),
        (
            "add workflows.draft_reminder_sent_at",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS draft_reminder_sent_at TIMESTAMPTZ",
        ),
        (
            "add published_content.faq_json",
            "ALTER TABLE published_content ADD COLUMN IF NOT EXISTS faq_json TEXT DEFAULT ''",
        ),
        (
            "add business_profiles.blog_path_prefix",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS blog_path_prefix VARCHAR(60) DEFAULT '/blog'",
        ),
        (
            "add published_content.cover_image_alt",
            "ALTER TABLE published_content ADD COLUMN IF NOT EXISTS cover_image_alt TEXT DEFAULT ''",
        ),
        (
            "add workflows.error_detail",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS error_detail TEXT DEFAULT ''",
        ),
        (
            "add workflows.topic_evidence",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS topic_evidence JSONB DEFAULT '{}'::jsonb",
        ),
        (
            "add workflows.topic_pool",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS topic_pool JSONB DEFAULT '[]'::jsonb",
        ),
        (
            "add workflows.topic_batch_id",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS topic_batch_id TEXT DEFAULT ''",
        ),
        # Topic Engine v2, Phase 3 (two-page list + Change focus).
        (
            "add workflows.topic_page",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS topic_page INTEGER DEFAULT 1",
        ),
        (
            "add workflows.topic_batch_offset",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS topic_batch_offset INTEGER DEFAULT 0",
        ),
        (
            "add workflows.focus_override",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS focus_override TEXT DEFAULT ''",
        ),
        (
            "add workflows.focus_resets",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS focus_resets INTEGER DEFAULT 0",
        ),
        (
            "add workflows.topic_run_context",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS topic_run_context JSONB DEFAULT '{}'::jsonb",
        ),
        (
            "add business_profiles.audience_brief",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS audience_brief JSONB DEFAULT '{}'::jsonb",
        ),
        (
            "add business_profiles.audience_brief_at",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS audience_brief_at TIMESTAMPTZ",
        ),
        (
            "add cms_posts.content_type",
            "ALTER TABLE cms_posts ADD COLUMN IF NOT EXISTS content_type VARCHAR(10) DEFAULT 'blog'",
        ),
        (
            "add cms_posts.audio_url",
            "ALTER TABLE cms_posts ADD COLUMN IF NOT EXISTS audio_url TEXT DEFAULT ''",
        ),
        (
            "add business_profiles.brand_kit",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS brand_kit JSONB DEFAULT '{}'::jsonb",
        ),
        (
            "add business_profiles.brand_kit_at",
            "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS brand_kit_at TIMESTAMPTZ",
        ),
        (
            "add workflows.social_image_url",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS social_image_url TEXT DEFAULT ''",
        ),
        (
            "add workflows.image_meta",
            "ALTER TABLE workflows ADD COLUMN IF NOT EXISTS image_meta JSONB DEFAULT '{}'::jsonb",
        ),
        # generated_topics drifted to an older, incompatible shape (per-topic
        # rows: topic_title/category/trend_score) while the ORM model moved to
        # per-research-run rows with JSONB. create_all() never reconciles an
        # existing table, so every db_save_research_topics() insert failed with
        # UndefinedColumn — silently, since that write is fire-and-forget.
        # Detected by the legacy marker column; the table is a write-only cache
        # nothing reads, so dropping it loses nothing and create_all() rebuilds
        # it correctly on the next boot.
        (
            "rebuild generated_topics if drifted to legacy schema",
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'generated_topics' AND column_name = 'topic_title'
                ) THEN
                    DROP TABLE generated_topics;
                END IF;
            END $$;
            """,
        ),
    ]

    # Each statement still commits (or fails) on its own, without the extra
    # round trips of an explicit transaction around every one of them.
    for label, sql in migrations:
        try:
            with read_engine.connect() as conn:
                conn.execute(text(sql))
                print(f"[NetraSocial] Migration OK: {label}")
                logger.info("Migration OK: %s", label)
        except Exception as exc:
            # Column/index already exists → not an error worth alarming about
            print(f"[NetraSocial] Migration skip ({label}): {exc}")
            logger.debug("Migration skip (%s): %s", label, exc)


def init_db() -> bool:
    """
    Create all tables (idempotent — safe to call on every startup).
    Returns True if DB is available and tables were verified, False otherwise.
    """
    if not DB_AVAILABLE:
        logger.warning(
            "DATABASE_URL not set or connection failed. "
            "Running in memory-only mode — data will not persist across restarts."
        )
        return False

    try:
        Base.metadata.create_all(bind=engine)
        _run_migrations()
        logger.info("All database tables verified / created.")
        return True
    except Exception as exc:
        logger.error("init_db failed: %s", exc)
        return False


# ── CRUD helpers — Sessions ───────────────────────────────────────────────────

def db_create_session(token: str, username: str) -> None:
    if not DB_AVAILABLE:
        return
    try:
        with get_db() as db:
            if db and not db.query(SessionRecord).filter_by(token=token).first():
                db.add(SessionRecord(token=token, username=username))
    except Exception as exc:
        logger.error("db_create_session: %s", exc)


def db_get_session(token: str) -> Optional[dict]:
    """Returns session dict (including _token) or None if not found / DB unavailable."""
    if not DB_AVAILABLE:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            rec = db.query(SessionRecord).filter_by(token=token, is_active=True).first()
            if rec:
                rec.last_used = datetime.now(timezone.utc)
                return {
                    "_token":      rec.token,
                    "username":    rec.username,
                    "website_name": rec.website_name,
                    "api_key":     rec.api_key,
                }
    except Exception as exc:
        logger.error("db_get_session: %s", exc)
    return None


def db_update_session(token: str, website_name: str = None, api_key: str = None) -> None:
    if not DB_AVAILABLE:
        return
    try:
        with get_db() as db:
            if db is None:
                return
            rec = db.query(SessionRecord).filter_by(token=token).first()
            if rec:
                if website_name is not None:
                    rec.website_name = website_name
                if api_key is not None:
                    rec.api_key = api_key
    except Exception as exc:
        logger.error("db_update_session: %s", exc)


def db_invalidate_session(token: str) -> None:
    if not DB_AVAILABLE:
        return
    try:
        with get_db() as db:
            if db is None:
                return
            rec = db.query(SessionRecord).filter_by(token=token).first()
            if rec:
                rec.is_active = False
    except Exception as exc:
        logger.error("db_invalidate_session: %s", exc)


# ── CRUD helpers — Content ────────────────────────────────────────────────────

def db_save_content(
    session_token: str,
    username: str,
    website_name: str,
    content_type: str,
    topic: str,
    content_json: dict,
) -> Optional[str]:
    """Persist generated blog / podcast. Returns the new UUID string or None."""
    if not DB_AVAILABLE:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            record = GeneratedContent(
                session_token=session_token,
                username=username,
                website_name=website_name,
                content_type=content_type,
                topic=topic,
                content_json=content_json,
            )
            db.add(record)
            db.flush()  # populate record.id before commit
            return str(record.id)
    except Exception as exc:
        logger.error("db_save_content: %s", exc)
    return None


# ── CRUD helpers — Social Posts ───────────────────────────────────────────────

def db_save_social_posts(
    session_token: str,
    username: str,
    website_name: str,
    topic: str,
    social_media: dict,
    content_id: Optional[str] = None,
) -> None:
    """Save per-platform social post snippets linked to a piece of content."""
    if not DB_AVAILABLE:
        return
    try:
        with get_db() as db:
            if db is None:
                return
            cid = uuid.UUID(content_id) if content_id else None
            for platform, text in social_media.items():
                if text:
                    db.add(SocialPost(
                        content_id=cid,
                        session_token=session_token,
                        username=username,
                        platform=platform,
                        post_text=text,
                        website_name=website_name,
                        topic=topic,
                    ))
    except Exception as exc:
        logger.error("db_save_social_posts: %s", exc)


# ── CRUD helpers — Approvals ──────────────────────────────────────────────────

def db_create_approval(
    approval_id: str,
    to_number: str,
    blog_title: str,
    blog_slug: str,
    channel: str = "whatsapp",
    content_id: Optional[str] = None,
) -> None:
    if not DB_AVAILABLE:
        return
    try:
        with get_db() as db:
            if db is None:
                return
            db.add(ClientApproval(
                approval_id=approval_id,
                to_number=to_number,
                blog_title=blog_title,
                blog_slug=blog_slug,
                channel=channel,
                content_id=uuid.UUID(content_id) if content_id else None,
            ))
    except Exception as exc:
        logger.error("db_create_approval: %s", exc)


def db_get_approval(approval_id: str) -> Optional[dict]:
    if not DB_AVAILABLE:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = db.query(ClientApproval).filter_by(
                approval_id=approval_id.upper()
            ).first()
            if rec:
                return {
                    "approval_id": rec.approval_id,
                    "to":          rec.to_number,
                    "title":       rec.blog_title,
                    "slug":        rec.blog_slug,
                    "status":      rec.status,
                    "sent_at":     rec.sent_at.isoformat() if rec.sent_at else "",
                    "reason":      rec.reason,
                    "channel":     rec.channel,
                }
    except Exception as exc:
        logger.error("db_get_approval: %s", exc)
    return None


def db_update_approval(approval_id: str, status: str, reason: str = "") -> None:
    if not DB_AVAILABLE:
        return
    try:
        with get_db() as db:
            if db is None:
                return
            rec = db.query(ClientApproval).filter_by(
                approval_id=approval_id.upper()
            ).first()
            if rec:
                rec.status     = status
                rec.reason     = reason
                rec.updated_at = datetime.now(timezone.utc)
    except Exception as exc:
        logger.error("db_update_approval: %s", exc)


def db_find_pending_approval(to_number: str) -> Optional[dict]:
    """Find the most-recent pending approval for a given contact number."""
    if not DB_AVAILABLE:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = (
                db.query(ClientApproval)
                .filter_by(to_number=to_number, status="pending")
                .order_by(ClientApproval.sent_at.desc())
                .first()
            )
            if rec:
                return {
                    "approval_id": rec.approval_id,
                    "to":          rec.to_number,
                    "title":       rec.blog_title,
                    "slug":        rec.blog_slug,
                    "status":      rec.status,
                    "sent_at":     rec.sent_at.isoformat() if rec.sent_at else "",
                    "reason":      rec.reason,
                }
    except Exception as exc:
        logger.error("db_find_pending_approval: %s", exc)
    return None


# ── CRUD helpers — Publishing Log ─────────────────────────────────────────────

def db_log(
    action: str,
    username: str = "",
    approval_id: Optional[str] = None,
    content_id: Optional[str] = None,
    channel: str = "",
    details: Optional[dict] = None,
) -> None:
    """Append an immutable entry to the publishing audit log."""
    if not DB_AVAILABLE:
        return
    try:
        with get_db() as db:
            if db is None:
                return
            db.add(PublishingLog(
                content_id=uuid.UUID(content_id) if content_id else None,
                approval_id=approval_id,
                username=username,
                action=action,
                channel=channel,
                details=details or {},
            ))
    except Exception as exc:
        logger.error("db_log: %s", exc)


# ── CRUD helpers — Clerk User Settings ───────────────────────────────────────

def db_get_user_settings(clerk_user_id: str) -> Optional[dict]:
    """Fetch persistent website_name / api_key for a Clerk user ID."""
    if not DB_AVAILABLE:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = db.query(SessionRecord).filter_by(token=clerk_user_id).first()
            if rec:
                return {
                    "username":     rec.username,
                    "website_name": rec.website_name,
                    "api_key":      rec.api_key,
                }
    except Exception as exc:
        logger.error("db_get_user_settings: %s", exc)
    return None


def db_get_user_email(clerk_user_id: str) -> str:
    """Fetch a Clerk user's email by their clerk_user_id, or '' if unknown."""
    if not DB_AVAILABLE or not clerk_user_id:
        return ""
    try:
        with get_read_db() as db:
            if db is None:
                return ""
            rec = db.query(User).filter_by(clerk_user_id=clerk_user_id).first()
            return (rec.email or "") if rec else ""
    except Exception as exc:
        logger.error("db_get_user_email(%s): %s", clerk_user_id, exc)
        return ""


def db_get_user_emails(clerk_user_ids: list) -> dict:
    """
    {clerk_user_id: email} for many users in one query. Use this instead of
    calling db_get_user_email() in a loop: each call is several network round
    trips to the database. Unknown users are simply absent.
    """
    if not DB_AVAILABLE or not clerk_user_ids:
        return {}
    try:
        with get_read_db() as db:
            if db is None:
                return {}
            rows = (
                db.query(User.clerk_user_id, User.email)
                .filter(User.clerk_user_id.in_(clerk_user_ids))
                .all()
            )
            return {cid: email or "" for cid, email in rows}
    except Exception as exc:
        logger.error("db_get_user_emails: %s", exc)
        return {}


def db_upsert_clerk_user(
    clerk_user_id: str,
    email: str,
    username: str = "",
) -> None:
    """
    Atomically insert or update a Clerk user in the users table.
    Conflict target is clerk_user_id — usernames are NOT globally unique.
    """
    if not DB_AVAILABLE:
        print("[NetraSocial] db_upsert_clerk_user: DB not available — skipping")
        return

    print(f"[NetraSocial] db_upsert_clerk_user called: {clerk_user_id} ({email})")

    from sqlalchemy import text

    # email uses NULLIF/COALESCE, not a plain overwrite: an empty string here
    # means the Clerk Backend API lookup was unavailable this call (see
    # main.py's _fetch_clerk_email), and a transient lookup failure must not
    # blank out — or worse, silently downgrade — an already-verified email
    # on an existing row. Only a non-empty lookup result updates it.
    upsert_sql = text("""
        INSERT INTO users (id, clerk_user_id, email, username, created_at)
        VALUES (:row_id, :clerk_user_id, :email, :username, NOW())
        ON CONFLICT (clerk_user_id) DO UPDATE SET
            email    = COALESCE(NULLIF(EXCLUDED.email, ''), users.email),
            username = COALESCE(EXCLUDED.username, users.username)
        RETURNING (xmax = 0) AS inserted
    """)

    def _execute(uname):
        with engine.connect() as conn:
            result = conn.execute(upsert_sql, {
                "row_id":        str(uuid.uuid4()),
                "clerk_user_id": clerk_user_id,
                "email":         email,
                "username":      uname or None,
            })
            row = result.fetchone()
            conn.commit()
            return row

    try:
        row = _execute(username)
        print(f"[NetraSocial] DB commit success for user: {clerk_user_id}")
        if row and row[0]:
            print(f"[NetraSocial] User insert success: {clerk_user_id} ({email})")
            logger.info("User saved to DB: %s (%s)", clerk_user_id, email)
        else:
            print(f"[DB] existing user reused — skipping duplicate insert for {clerk_user_id}")
            print(f"[DB] user updated: {clerk_user_id} ({email})")
            logger.info("Existing user found + updated: %s (%s)", clerk_user_id, email)

    except Exception as exc:
        exc_str = str(exc).lower()
        # Belt-and-suspenders: if the stale ix_users_username index hasn't been
        # dropped yet by the migration, retry without the username field so the
        # login never fails due to a duplicate username.
        if "ix_users_username" in exc_str or ("unique" in exc_str and "username" in exc_str):
            print(f"[DB] duplicate prevented — username collision for {clerk_user_id}, retrying without username")
            logger.warning("Username unique conflict for %s — retrying without username", clerk_user_id)
            try:
                row = _execute("")
                print(f"[DB] user updated: {clerk_user_id} (username omitted to prevent duplicate)")
                logger.info("User upserted without username: %s", clerk_user_id)
            except Exception as exc2:
                print(f"[NetraSocial] DB error in db_upsert_clerk_user (retry): {exc2}")
                logger.error("db_upsert_clerk_user retry error: %s", exc2)
        else:
            print(f"[NetraSocial] DB error in db_upsert_clerk_user: {exc}")
            logger.error("db_upsert_clerk_user error: %s", exc)


def db_upsert_user_settings(
    clerk_user_id: str,
    username: str,
    website_name: str = "",
    api_key: str = "",
) -> None:
    """Create or update persistent settings for a Clerk user (keyed by user ID)."""
    if not DB_AVAILABLE:
        return
    try:
        with get_db() as db:
            if db is None:
                return
            rec = db.query(SessionRecord).filter_by(token=clerk_user_id).first()
            if rec:
                rec.username  = username
                if website_name:
                    rec.website_name = website_name
                if api_key:
                    rec.api_key = api_key
                rec.last_used = datetime.now(timezone.utc)
            else:
                db.add(SessionRecord(
                    token=clerk_user_id,
                    username=username,
                    website_name=website_name,
                    api_key=api_key,
                ))
    except Exception as exc:
        logger.error("db_upsert_user_settings: %s", exc)
