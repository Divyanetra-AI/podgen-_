"""
GBP Reviews DB — ORM model and CRUD helpers for the gbp_reviews table.

One row per review the scheduler has already drafted a reply for (Google
Business Profile or Facebook Page, via Zernio's unified reviews inbox).
Tracking a row per zernio_review_id is what lets the poll loop skip reviews
it has already seen — Zernio itself is the source of truth for whether a
review still needs a reply (list_reviews(has_reply=False) in
zernio_service.py), this table only needs to remember "have we already
drafted/proposed something for this one" so we don't re-draft and re-notify
on every poll while a client is still deciding.

v1 safety model, same as ad_campaigns_db.py: a drafted reply is never
actually posted (reply_to_review() called) until a human replies APPROVE
REVIEW on WhatsApp or clicks Approve on the dashboard — see main.py's
webhook handling and gbp_reviews_routes.py's post_review_reply(). `phone`
is stored directly (denormalized) so the webhook can resolve incoming
replies without a join, mirroring ad_campaigns_db.py's pattern.

Isolated module: no imports from main.py, routes, or DB helpers.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db, get_read_db

logger = logging.getLogger("contentai.gbp_reviews_db")

PENDING_STATUSES = {"pending_approval"}

# ── ORM model ─────────────────────────────────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, Integer, String, Text
    from database import Base  # type: ignore[attr-defined]

    class GbpReview(Base):
        """A review (GBP or Facebook) with a drafted reply awaiting approval."""
        __tablename__ = "gbp_reviews"

        id                = Column(String(24), primary_key=True)   # GR-XXXXXXXX
        clerk_user_id     = Column(String(128), nullable=False, index=True)
        phone             = Column(String(30), default="", index=True)  # denormalized, for webhook lookup
        platform          = Column(String(20), default="googlebusiness")  # "googlebusiness" | "facebook"
        account_id        = Column(String(64), default="")         # needed to post the reply back
        zernio_review_id  = Column(Text, nullable=False, unique=True)
        rating            = Column(Integer, default=0)
        review_text       = Column(Text, default="")
        drafted_reply     = Column(Text, default="")
        status            = Column(String(20), default="pending_approval", index=True)
        # pending_approval | approved | rejected | posted | error
        error             = Column(Text, default="")
        review_created_at = Column(DateTime(timezone=True), nullable=True)  # when the review itself was posted
        created_at        = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
        replied_at        = Column(DateTime(timezone=True), nullable=True)


# ── Table initialisation ──────────────────────────────────────────────────────

def init_gbp_reviews_tables() -> None:
    if not DB_AVAILABLE:
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        GbpReview.__table__.create(bind=engine, checkfirst=True)
        logger.info("gbp_reviews table verified / created.")
    except Exception as exc:
        logger.error("init_gbp_reviews_tables: %s", exc)


# ── Internal helpers ──────────────────────────────────────────────────────────

def _gr_to_dict(rec) -> dict:
    return {
        "id":                rec.id,
        "clerk_user_id":     rec.clerk_user_id,
        "phone":             rec.phone or "",
        "platform":          rec.platform or "googlebusiness",
        "account_id":        rec.account_id or "",
        "zernio_review_id":  rec.zernio_review_id,
        "rating":            rec.rating or 0,
        "review_text":       rec.review_text or "",
        "drafted_reply":     rec.drafted_reply or "",
        "status":            rec.status,
        "error":             rec.error or "",
        "review_created_at": rec.review_created_at.isoformat() if rec.review_created_at else "",
        "created_at":        rec.created_at.isoformat() if rec.created_at else "",
        "replied_at":        rec.replied_at.isoformat() if rec.replied_at else "",
    }


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def db_review_exists(zernio_review_id: str) -> bool:
    """True if we've already drafted/tracked this review (any status)."""
    if not DB_AVAILABLE or not zernio_review_id:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            return (
                db.query(GbpReview.id).filter_by(zernio_review_id=zernio_review_id).first()
                is not None
            )
    except Exception as exc:
        logger.error("db_review_exists: %s", exc)
        return False


def db_create_gbp_review(
    clerk_user_id:     str,
    phone:             str,
    platform:          str,
    account_id:        str,
    zernio_review_id:  str,
    rating:            int,
    review_text:       str,
    drafted_reply:     str,
    review_created_at: Optional[datetime] = None,
) -> Optional[dict]:
    """Create a new drafted-reply row. Always starts status='pending_approval'."""
    if not DB_AVAILABLE or not clerk_user_id or not zernio_review_id:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            rec = GbpReview(
                id=f"GR-{secrets.token_hex(4).upper()}",
                clerk_user_id=clerk_user_id,
                phone=phone,
                platform=platform,
                account_id=account_id,
                zernio_review_id=zernio_review_id,
                rating=rating,
                review_text=review_text,
                drafted_reply=drafted_reply,
                review_created_at=review_created_at,
                status="pending_approval",
            )
            db.add(rec)
            db.flush()
            return _gr_to_dict(rec)
    except Exception as exc:
        logger.error("db_create_gbp_review: %s", exc)
        return None


def db_update_gbp_review(review_id: str, **fields) -> bool:
    if not DB_AVAILABLE or not review_id:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            rec = db.query(GbpReview).filter_by(id=review_id).first()
            if not rec:
                return False
            for field, value in fields.items():
                if hasattr(rec, field):
                    setattr(rec, field, value)
            return True
    except Exception as exc:
        logger.error("db_update_gbp_review(%s): %s", review_id, exc)
        return False


def db_get_gbp_review(review_id: str) -> Optional[dict]:
    if not DB_AVAILABLE or not review_id:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = db.query(GbpReview).filter_by(id=review_id).first()
            return _gr_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("db_get_gbp_review(%s): %s", review_id, exc)
        return None


def db_list_gbp_reviews(clerk_user_id: str, status: Optional[str] = None) -> list:
    if not DB_AVAILABLE or not clerk_user_id:
        return []
    try:
        with get_read_db() as db:
            if db is None:
                return []
            q = db.query(GbpReview).filter_by(clerk_user_id=clerk_user_id)
            if status:
                q = q.filter_by(status=status)
            recs = q.order_by(GbpReview.created_at.desc()).all()
            return [_gr_to_dict(r) for r in recs]
    except Exception as exc:
        logger.error("db_list_gbp_reviews: %s", exc)
        return []


def db_find_pending_by_phone(phone: str, review_id: str = "") -> Optional[dict]:
    """
    Resolve a WhatsApp APPROVE REVIEW / REJECT REVIEW reply for this phone.
    If review_id is given (e.g. "APPROVE REVIEW GR-AB12CD34"), look that row
    up directly — a client can have more than one pending review at once,
    unlike the single-proposed-campaign-at-a-time ads flow, so an explicit id
    disambiguates. With no id, fall back to the most recently drafted pending
    review for that phone (the common one-at-a-time case).
    """
    if not DB_AVAILABLE or not phone:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            if review_id:
                rec = (
                    db.query(GbpReview)
                    .filter(GbpReview.id == review_id, GbpReview.phone == phone)
                    .first()
                )
                return _gr_to_dict(rec) if rec else None
            rec = (
                db.query(GbpReview)
                .filter(GbpReview.phone == phone, GbpReview.status.in_(PENDING_STATUSES))
                .order_by(GbpReview.created_at.desc())
                .first()
            )
            return _gr_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("db_find_pending_by_phone(%s): %s", phone, exc)
        return None
