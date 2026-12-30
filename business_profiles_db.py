"""
Business Profiles DB — ORM model and CRUD helpers for the business_profiles
table: one row per Clerk user, holding their onboarded business profile,
chosen plan/cadence, and the scheduler's next-run bookkeeping.

Follows the established pattern of zernio_db.py: importing Base from
database.py registers BusinessProfile with the shared metadata so
Base.metadata.create_all() in init_db() creates the table automatically
when business_routes.py is imported by main.py.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db, get_read_db

logger = logging.getLogger("contentai.business_profiles_db")

PLAN_CADENCE = {"starter": "weekly", "growth": "3_days", "pro": "weekdays", "demo": ""}

# ── ORM model ─────────────────────────────────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Boolean, Column, DateTime, Integer, Numeric, String, Text, func, or_
    from sqlalchemy.dialects.postgresql import JSONB
    from database import Base  # type: ignore[attr-defined]

    class BusinessProfile(Base):
        """Onboarded business profile + plan/cadence, keyed by Clerk user ID."""
        __tablename__ = "business_profiles"

        clerk_user_id       = Column(String(128), primary_key=True)
        contact_name        = Column(String(120), default="")  # the person, not the business — captured at onboarding
        website_url         = Column(Text, default="")
        business_name       = Column(String(255), default="")
        public_slug         = Column(String(80), unique=True, index=True, nullable=True)  # public content-API path segment, immutable once assigned
        # Path segment where this client's own site serves blog posts, used to
        # build canonical URLs in JSON-LD (and, later, sitemaps). Clients route
        # differently — FICS serves /blogs while the assumed default was /blog,
        # so their structured data was pointing Google at 404s.
        blog_path_prefix    = Column(String(60), default="/blog")
        niche_summary       = Column(Text, default="")        # synthesized, used as prompt context
        service_area        = Column(String(160), default="")  # e.g. "Koramangala, Bengaluru" — grounds Google Business Profile posts locally
        niche_json          = Column(JSONB, default=dict)      # raw NicheAnalyzerAgent output
        audience_json       = Column(JSONB, default=dict)      # raw AudienceProfilerAgent output
        custom_topics       = Column(JSONB, default=list)      # client-specified content topics, e.g. ["AI Agentics", "LLMs"] — supplements the auto-detected niche, doesn't replace it
        onboarding_mode     = Column(String(20), default="")   # "scraped" | "manual"
        whatsapp_phone      = Column(String(30), default="")   # +NNNNNNNNNN
        plan                = Column(String(20), default="")   # "starter" | "growth" | "pro"
        approval_status     = Column(String(20), default="pending")  # "pending" | "approved" | "rejected" — admin-reviewed before onboarding unlocks
        cadence             = Column(String(10), default="")   # "weekly" | "3_days" | "weekdays" | "daily" (legacy value, still honored)
        timezone            = Column(String(50), default="Asia/Kolkata")
        run_hour_local      = Column(Integer, default=8)
        publish_hour_local  = Column(Integer, nullable=True)    # None = publish immediately on APPROVE (default/legacy behavior); 0-23 = defer publish to this local hour
        anchor_weekday      = Column(Integer, default=0)       # 0=Monday, keeps weekly cadence on the same day
        onboarding_complete = Column(Boolean, default=False)
        last_run_at         = Column(DateTime(timezone=True), nullable=True)
        next_run_at         = Column(DateTime(timezone=True), nullable=True)
        # Set only when plan == "demo", at the moment an admin grants it (not
        # when the client requests it) — informational only (roughly when
        # the 2 automatic runs below will be done), NOT what actually stops
        # the scheduler. None for every non-demo plan.
        demo_expires_at     = Column(DateTime(timezone=True), nullable=True)
        # The actual "token" cap on a demo: starts at 2 on grant, decremented
        # by one every time the scheduler's due-check reaches this profile
        # (business_profiles_db.db_find_due_profiles() excludes it once this
        # hits 0). There is no manual-run path for demo at all, so this is
        # the only way a demo account ever gets used up.
        demo_runs_remaining = Column(Integer, nullable=True)
        # Soft-delete: an admin-set kill switch, not a data-destroying
        # operation. None = active. Set = excluded from scheduling and
        # dashboard access (business_routes.get_me() short-circuits), but
        # every row this client owns elsewhere (workflows, social
        # connections, already-published content) is left completely
        # untouched — clearing this back to None fully restores them.
        deactivated_at      = Column(DateTime(timezone=True), nullable=True)
        max_ad_budget_daily = Column(Numeric(10, 2), nullable=True)  # hard ceiling enforced in code, not just prompted — see ads_agent_service.py
        # Topic Engine v2: the client's audience brief (topic_engine.build_audience_brief)
        # — audience, top questions, themes, words to avoid, topic-type mix. Rebuilt when
        # the profile inputs change or it is 30+ days old, not every run.
        audience_brief      = Column(JSONB, default=dict)
        audience_brief_at   = Column(DateTime(timezone=True), nullable=True)
        # Brand kit (brand_kit_service.build_brand_kit): colours, fonts, logo
        # URLs, mood, read from the client's website, plus the client's own
        # "overrides" and a "locked" flag inside the same JSON. Rebuilt in the
        # background (brand_kit_jobs.py), never during a content run.
        # brand_kit_at is the last successful extraction.
        brand_kit           = Column(JSONB, default=dict)
        brand_kit_at        = Column(DateTime(timezone=True), nullable=True)
        created_at          = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )
        updated_at          = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )


# ── Internal helper ───────────────────────────────────────────────────────────

def _bp_to_dict(rec) -> dict:
    return {
        "clerk_user_id":       rec.clerk_user_id,
        "contact_name":        rec.contact_name or "",
        "website_url":         rec.website_url or "",
        "business_name":       rec.business_name or "",
        "public_slug":         rec.public_slug or "",
        "blog_path_prefix":    rec.blog_path_prefix or "/blog",
        "niche_summary":       rec.niche_summary or "",
        "service_area":        rec.service_area or "",
        "niche_json":          rec.niche_json or {},
        "audience_json":       rec.audience_json or {},
        "custom_topics":       rec.custom_topics or [],
        "onboarding_mode":     rec.onboarding_mode or "",
        "whatsapp_phone":      rec.whatsapp_phone or "",
        "plan":                rec.plan or "",
        "approval_status":     rec.approval_status or "pending",
        "cadence":             rec.cadence or "",
        "timezone":            rec.timezone or "Asia/Kolkata",
        "run_hour_local":      rec.run_hour_local if rec.run_hour_local is not None else 8,
        "publish_hour_local":  rec.publish_hour_local,  # None means "publish immediately" — must survive as None, not coerced to a default hour
        "anchor_weekday":      rec.anchor_weekday if rec.anchor_weekday is not None else 0,
        "onboarding_complete": bool(rec.onboarding_complete),
        "last_run_at":         rec.last_run_at.isoformat() if rec.last_run_at else "",
        "next_run_at":         rec.next_run_at.isoformat() if rec.next_run_at else "",
        "demo_expires_at":     rec.demo_expires_at.isoformat() if rec.demo_expires_at else "",
        "demo_runs_remaining": rec.demo_runs_remaining if rec.demo_runs_remaining is not None else 0,
        "deactivated_at":     rec.deactivated_at.isoformat() if rec.deactivated_at else "",
        "max_ad_budget_daily": float(rec.max_ad_budget_daily) if rec.max_ad_budget_daily is not None else 0,
        "audience_brief":      rec.audience_brief or {},
        "audience_brief_at":   rec.audience_brief_at.isoformat() if rec.audience_brief_at else "",
        "brand_kit":           rec.brand_kit or {},
        "brand_kit_at":        rec.brand_kit_at.isoformat() if rec.brand_kit_at else "",
        "created_at":          rec.created_at.isoformat() if rec.created_at else "",
        "updated_at":          rec.updated_at.isoformat() if rec.updated_at else "",
    }


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def db_get_business_profile(clerk_user_id: str) -> Optional[dict]:
    if not DB_AVAILABLE or not clerk_user_id:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = db.query(BusinessProfile).filter_by(clerk_user_id=clerk_user_id).first()
            return _bp_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("db_get_business_profile(%s): %s", clerk_user_id, exc)
        return None


def db_upsert_business_profile(clerk_user_id: str, **fields) -> bool:
    return db_save_business_profile(clerk_user_id, **fields) is not None


def db_save_business_profile(clerk_user_id: str, **fields) -> Optional[dict]:
    """
    Upsert and return the saved profile (None on failure). Use this when the
    caller needs the result: it saves a second trip to read the row back.
    """
    if not DB_AVAILABLE or not clerk_user_id:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            rec = db.query(BusinessProfile).filter_by(clerk_user_id=clerk_user_id).first()
            if rec is None:
                rec = BusinessProfile(clerk_user_id=clerk_user_id)
                db.add(rec)
            for field, value in fields.items():
                if hasattr(rec, field):
                    setattr(rec, field, value)
            rec.updated_at = datetime.now(timezone.utc)
            db.flush()
            saved = _bp_to_dict(rec)
        return saved
    except Exception as exc:
        logger.error("db_save_business_profile(%s): %s", clerk_user_id, exc)
        return None


def db_save_brand_kit_auto(clerk_user_id: str, kit: dict) -> Optional[dict]:
    """
    Store a freshly extracted brand kit under a row lock, carrying over the
    client's overrides and locked flag from the row as it is NOW (not as it
    was when extraction started), so an override saved mid-extraction is
    never lost. A failed attempt does not replace a good kit for the same
    website: the good one is kept and only the attempt/error are recorded.
    Returns the stored kit, or None if nothing was stored.
    """
    if not DB_AVAILABLE or not clerk_user_id or not isinstance(kit, dict):
        return None
    import copy
    try:
        with get_db() as db:
            if db is None:
                return None
            rec = (db.query(BusinessProfile).filter_by(clerk_user_id=clerk_user_id)
                   .with_for_update().first())
            if rec is None:
                return None
            current = copy.deepcopy(rec.brand_kit or {})
            new = copy.deepcopy(kit)
            if (new.get("status") == "failed" and current.get("status") in ("ok", "partial")
                    and current.get("inputs_hash") == new.get("inputs_hash")):
                current["attempted_at"] = new.get("attempted_at")
                current["last_error"] = new.get("error", "")
                new = current
            else:
                new["overrides"] = current.get("overrides") or {}
                new["locked"] = bool(current.get("locked"))
                if new.get("status") in ("ok", "partial"):
                    rec.brand_kit_at = datetime.now(timezone.utc)
            rec.brand_kit = new
            return new
    except Exception as exc:
        logger.error("db_save_brand_kit_auto(%s): %s", clerk_user_id, exc)
        return None


def db_update_brand_kit(clerk_user_id: str, mutate) -> Optional[dict]:
    """
    Change a client's brand kit (overrides, locked) under a row lock:
    mutate(kit_copy) returns the new kit. A ValueError from mutate is
    re-raised (bad input), any other failure returns None.
    """
    if not DB_AVAILABLE or not clerk_user_id:
        return None
    import copy
    try:
        with get_db() as db:
            if db is None:
                return None
            rec = (db.query(BusinessProfile).filter_by(clerk_user_id=clerk_user_id)
                   .with_for_update().first())
            if rec is None:
                return None
            new = mutate(copy.deepcopy(rec.brand_kit or {}))
            rec.brand_kit = new
            return new
    except ValueError:
        raise
    except Exception as exc:
        logger.error("db_update_brand_kit(%s): %s", clerk_user_id, exc)
        return None


def db_claim_demo_run(clerk_user_id: str) -> Optional[int]:
    """
    Atomically consume one demo run: a single conditional UPDATE ... WHERE
    demo_runs_remaining > 0 RETURNING, so concurrent admin triggers can't
    overspend the quota. Returns the remaining count after the decrement, or
    None if there was no run left to consume (or the DB is unavailable).
    """
    if not DB_AVAILABLE or not clerk_user_id:
        return None
    try:
        from sqlalchemy import update
        with get_db() as db:
            if db is None:
                return None
            return db.execute(
                update(BusinessProfile)
                .where(
                    BusinessProfile.clerk_user_id == clerk_user_id,
                    BusinessProfile.demo_runs_remaining > 0,
                )
                .values(
                    demo_runs_remaining=BusinessProfile.demo_runs_remaining - 1,
                    updated_at=datetime.now(timezone.utc),
                )
                .returning(BusinessProfile.demo_runs_remaining)
            ).scalar()
    except Exception as exc:
        logger.error("db_claim_demo_run(%s): %s", clerk_user_id, exc)
        return None


def db_find_due_profiles(now_utc: datetime) -> list:
    """Return onboarded profiles whose next_run_at has arrived — the scheduler's core query."""
    if not DB_AVAILABLE:
        return []
    try:
        with get_read_db() as db:
            if db is None:
                return []
            recs = (
                db.query(BusinessProfile)
                .filter(
                    BusinessProfile.onboarding_complete.is_(True),
                    BusinessProfile.approval_status == "approved",
                    BusinessProfile.deactivated_at.is_(None),
                    # A demo account DOES run on the scheduler — same
                    # automatic experience as a real client — but capped at
                    # exactly demo_runs_remaining uses (2 at grant, see
                    # admin_routes._stamp_demo_grant), never open-ended.
                    # There is no manual-run path for demo at all, so this
                    # count is the ONLY thing that can ever consume it —
                    # deliberately not time-based, so a demo can't be
                    # stretched into extra runs by being slow to reply.
                    # cadence == "" for demo falls through
                    # compute_next_run()'s "daily / anything else" branch, so
                    # it advances ~24h at a time on its own with no extra
                    # code here; scheduler_service.py decrements the count
                    # each time it reaches this profile.
                    or_(
                        BusinessProfile.plan != "demo",
                        BusinessProfile.demo_runs_remaining > 0,
                    ),
                    BusinessProfile.next_run_at.isnot(None),
                    BusinessProfile.next_run_at <= now_utc,
                    # A run with no number to text is guaranteed to fail at the
                    # Twilio send, but only *after* scraping the site and paying
                    # for a round of AI topic generation — and it leaves an
                    # errored workflow row behind every single day. Rows can
                    # legitimately reach onboarding_complete without a usable
                    # phone (the primary-client backfill in main.py, or an
                    # admin upsert), so filter them out here rather than
                    # trusting onboarding_complete alone.
                    BusinessProfile.whatsapp_phone.isnot(None),
                    func.length(BusinessProfile.whatsapp_phone) >= 8,
                )
                .all()
            )
            return [_bp_to_dict(r) for r in recs]
    except Exception as exc:
        logger.error("db_find_due_profiles: %s", exc)
        return []


def _slugify_business_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug[:60] or "client"


def db_generate_unique_public_slug(clerk_user_id: str, business_name: str) -> str:
    """
    Derive a URL-safe, globally-unique public_slug from business_name —
    appends -2, -3, ... on collision with a DIFFERENT client's slug.
    Idempotent: if this client already has one, returns it unchanged (slugs
    are immutable once assigned — they get baked into a client's live site
    code or embed snippet, so silently changing one would break it).
    """
    if not DB_AVAILABLE or not clerk_user_id:
        return _slugify_business_name(business_name)
    existing = db_get_business_profile(clerk_user_id)
    if existing and existing.get("public_slug"):
        return existing["public_slug"]
    base = _slugify_business_name(business_name)
    try:
        with get_db() as db:
            if db is None:
                return base
            candidate, n = base, 1
            while db.query(BusinessProfile).filter(
                BusinessProfile.public_slug == candidate,
                BusinessProfile.clerk_user_id != clerk_user_id,
            ).first():
                n += 1
                candidate = f"{base}-{n}"
            return candidate
    except Exception as exc:
        logger.error("db_generate_unique_public_slug(%s): %s", clerk_user_id, exc)
        return base


def db_get_business_profile_by_public_slug(public_slug: str) -> Optional[dict]:
    """Reverse lookup used by public_content_routes.py to resolve a client from its public URL slug."""
    if not DB_AVAILABLE or not public_slug:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = db.query(BusinessProfile).filter_by(public_slug=public_slug).first()
            return _bp_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("db_get_business_profile_by_public_slug(%s): %s", public_slug, exc)
        return None


def db_get_business_profile_by_phone(
    whatsapp_phone: str, exclude_clerk_user_id: str = "",
) -> Optional[dict]:
    """
    Find the client that owns a WhatsApp number, optionally ignoring one
    clerk_user_id (so a client re-saving their own unchanged number doesn't
    collide with itself).

    Exists because inbound WhatsApp replies are matched to a workflow by
    phone number alone (wf_find_active_by_phone) — and to a pending ad
    campaign the same way (db_find_pending_by_phone). Two clients sharing a
    number makes "2" or "APPROVE" genuinely ambiguous: the reply resolves to
    whichever row the query happens to return, so one client's approval can
    publish the other client's content. Callers use this to keep numbers
    unique per client.
    """
    if not DB_AVAILABLE or not whatsapp_phone:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            q = db.query(BusinessProfile).filter_by(whatsapp_phone=whatsapp_phone)
            if exclude_clerk_user_id:
                q = q.filter(BusinessProfile.clerk_user_id != exclude_clerk_user_id)
            rec = q.first()
            return _bp_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("db_get_business_profile_by_phone(%s): %s", whatsapp_phone, exc)
        return None


def db_list_all_business_profiles() -> list:
    """Admin-only listing of every client's business profile, newest first."""
    if not DB_AVAILABLE:
        return []
    try:
        with get_read_db() as db:
            if db is None:
                return []
            recs = db.query(BusinessProfile).order_by(BusinessProfile.created_at.desc()).all()
            return [_bp_to_dict(r) for r in recs]
    except Exception as exc:
        logger.error("db_list_all_business_profiles: %s", exc)
        return []


# ── Table initialisation (safety net) ────────────────────────────────────────

def init_business_profile_tables() -> None:
    if not DB_AVAILABLE:
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        BusinessProfile.__table__.create(bind=engine, checkfirst=True)
        logger.info("business_profiles table verified / created.")
    except Exception as exc:
        logger.error("init_business_profile_tables: %s", exc)
