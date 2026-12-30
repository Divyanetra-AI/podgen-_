"""
Ad Campaigns DB — ORM model and CRUD helpers for the ad_campaigns table.

One row per proposed/launched paid ad campaign, always tied back to the blog
workflow it's promoting. Kept separate from WorkflowModel (workflows table)
because a campaign has its own lifecycle (proposed -> approved -> live ->
completed) and accumulates performance metrics over time, independent of the
blog's own lifecycle — same reasoning as published_content_db.py being kept
separate from workflows.

v1 safety model: campaigns are created with status="proposed" and never
actually launched (create_ad() called) until a human replies APPROVE AD on
WhatsApp — see main.py's webhook handling and whatsapp_workflow_routes.py's
notify_publish_results(). `phone` is stored directly (denormalized from the
owning workflow) so the webhook can resolve incoming replies without a join,
mirroring whatsapp_workflow_db.wf_find_active_by_phone()'s pattern — and,
critically, the same "one pending item per phone at a time" invariant that
pattern requires (see db_find_pending_by_phone).

Isolated module: no imports from main.py, routes, or DB helpers.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db, get_read_db

logger = logging.getLogger("contentai.ad_campaigns_db")

PENDING_STATUSES = {"proposed"}

# ── ORM model ─────────────────────────────────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, Numeric, String, Text
    from sqlalchemy.dialects.postgresql import JSONB
    from database import Base  # type: ignore[attr-defined]

    class AdCampaign(Base):
        """A proposed or launched paid ad campaign promoting one blog workflow."""
        __tablename__ = "ad_campaigns"

        id              = Column(String(24), primary_key=True)   # AC-XXXXXXXX
        clerk_user_id   = Column(String(128), nullable=False, index=True)
        workflow_id     = Column(String(20), default="")         # traceability to the blog it's promoting
        phone           = Column(String(30), default="", index=True)  # denormalized from the workflow, for webhook lookup
        platform        = Column(String(20), nullable=False)     # "metaads" | "linkedinads"
        zernio_ad_id    = Column(String(64), default="")         # set once launched
        name            = Column(Text, default="")
        goal            = Column(String(30), default="")
        budget_amount   = Column(Numeric(10, 2), default=0)
        budget_type     = Column(String(20), default="daily")
        schedule_start  = Column(String(10), default="")         # YYYY-MM-DD
        schedule_end    = Column(String(10), default="")         # YYYY-MM-DD
        creative_json   = Column(JSONB, default=dict)
        targeting_json  = Column(JSONB, default=dict)
        status          = Column(String(20), default="proposed", index=True)  # proposed|rejected|live|error|completed
        summary         = Column(Text, default="")               # plain-English blurb sent on WhatsApp
        metrics_json    = Column(JSONB, default=dict)             # last-fetched performance snapshot
        proposed_at     = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
        approved_at     = Column(DateTime(timezone=True), nullable=True)
        updated_at      = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


# ── Table initialisation ──────────────────────────────────────────────────────

def init_ad_campaigns_tables() -> None:
    if not DB_AVAILABLE:
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        AdCampaign.__table__.create(bind=engine, checkfirst=True)
        logger.info("ad_campaigns table verified / created.")
    except Exception as exc:
        logger.error("init_ad_campaigns_tables: %s", exc)


# ── Internal helpers ──────────────────────────────────────────────────────────

def _ac_to_dict(rec) -> dict:
    return {
        "id":             rec.id,
        "clerk_user_id":  rec.clerk_user_id,
        "workflow_id":    rec.workflow_id or "",
        "phone":          rec.phone or "",
        "platform":       rec.platform,
        "zernio_ad_id":   rec.zernio_ad_id or "",
        "name":           rec.name or "",
        "goal":           rec.goal or "",
        "budget_amount":  float(rec.budget_amount or 0),
        "budget_type":    rec.budget_type or "daily",
        "schedule_start": rec.schedule_start or "",
        "schedule_end":   rec.schedule_end or "",
        "creative":       rec.creative_json or {},
        "targeting":      rec.targeting_json or {},
        "status":         rec.status,
        "summary":        rec.summary or "",
        "metrics":        rec.metrics_json or {},
        "proposed_at":    rec.proposed_at.isoformat() if rec.proposed_at else "",
        "approved_at":    rec.approved_at.isoformat() if rec.approved_at else "",
        "updated_at":     rec.updated_at.isoformat() if rec.updated_at else "",
    }


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def db_create_ad_campaign(
    clerk_user_id: str,
    workflow_id: str,
    phone: str,
    platform: str,
    name: str,
    goal: str,
    budget_amount: float,
    budget_type: str,
    schedule_start: str,
    schedule_end: str,
    creative: dict,
    targeting: dict,
    summary: str = "",
) -> Optional[dict]:
    """Create a new campaign proposal. Always starts status='proposed' — never auto-launches."""
    if not DB_AVAILABLE or not clerk_user_id or not platform:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            rec = AdCampaign(
                id=f"AC-{secrets.token_hex(4).upper()}",
                clerk_user_id=clerk_user_id,
                workflow_id=workflow_id,
                phone=phone,
                platform=platform,
                name=name,
                goal=goal,
                budget_amount=budget_amount,
                budget_type=budget_type,
                schedule_start=schedule_start,
                schedule_end=schedule_end,
                creative_json=creative,
                targeting_json=targeting,
                summary=summary,
                status="proposed",
            )
            db.add(rec)
            db.flush()
            return _ac_to_dict(rec)
    except Exception as exc:
        logger.error("db_create_ad_campaign: %s", exc)
        return None


def db_update_ad_campaign(campaign_id: str, **fields) -> bool:
    if not DB_AVAILABLE or not campaign_id:
        return False
    try:
        with get_db() as db:
            if db is None:
                return False
            rec = db.query(AdCampaign).filter_by(id=campaign_id).first()
            if not rec:
                return False
            for field, value in fields.items():
                if field == "creative":
                    rec.creative_json = value
                elif field == "targeting":
                    rec.targeting_json = value
                elif field == "metrics":
                    rec.metrics_json = value
                elif hasattr(rec, field):
                    setattr(rec, field, value)
            rec.updated_at = datetime.now(timezone.utc)
            return True
    except Exception as exc:
        logger.error("db_update_ad_campaign(%s): %s", campaign_id, exc)
        return False


def db_claim_ad_campaign(campaign_id: str, from_status: str, to_status: str) -> Optional[dict]:
    """
    Atomically move a campaign from from_status to to_status in a single
    conditional UPDATE ... WHERE status = from_status RETURNING. Returns the
    claimed row as a dict, or None if it wasn't in from_status (e.g. a
    concurrent APPROVE from the dashboard and WhatsApp — only one wins).
    """
    if not DB_AVAILABLE or not campaign_id:
        return None
    try:
        from sqlalchemy import update
        with get_db() as db:
            if db is None:
                return None
            rec = db.execute(
                update(AdCampaign)
                .where(AdCampaign.id == campaign_id, AdCampaign.status == from_status)
                .values(status=to_status, updated_at=datetime.now(timezone.utc))
                .returning(AdCampaign)
            ).scalars().first()
            return _ac_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("db_claim_ad_campaign(%s): %s", campaign_id, exc)
        return None


def db_get_ad_campaign(campaign_id: str) -> Optional[dict]:
    if not DB_AVAILABLE or not campaign_id:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = db.query(AdCampaign).filter_by(id=campaign_id).first()
            return _ac_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("db_get_ad_campaign(%s): %s", campaign_id, exc)
        return None


def db_list_ad_campaigns(clerk_user_id: str, status: Optional[str] = None) -> list:
    if not DB_AVAILABLE or not clerk_user_id:
        return []
    try:
        with get_read_db() as db:
            if db is None:
                return []
            q = db.query(AdCampaign).filter_by(clerk_user_id=clerk_user_id)
            if status:
                q = q.filter_by(status=status)
            recs = q.order_by(AdCampaign.proposed_at.desc()).all()
            return [_ac_to_dict(r) for r in recs]
    except Exception as exc:
        logger.error("db_list_ad_campaigns: %s", exc)
        return []


def db_list_all_live_campaigns() -> list:
    """All status='live' campaigns across every client — used by the scheduler's
    periodic metrics refresh, which then groups results by clerk_user_id itself."""
    if not DB_AVAILABLE:
        return []
    try:
        with get_read_db() as db:
            if db is None:
                return []
            recs = db.query(AdCampaign).filter_by(status="live").all()
            return [_ac_to_dict(r) for r in recs]
    except Exception as exc:
        logger.error("db_list_all_live_campaigns: %s", exc)
        return []


def db_find_pending_by_phone(phone: str) -> Optional[dict]:
    """
    Most recent pending (status='proposed') campaign for a phone number, or
    None. Mirrors whatsapp_workflow_db.wf_find_active_by_phone()'s pattern —
    used by the webhook to resolve APPROVE AD / REJECT AD / SET BUDGET
    replies. At most one pending campaign per phone is ever created (see
    whatsapp_workflow_routes.notify_publish_results()'s guard) so "most
    recent" is unambiguous in practice, same invariant as the workflow fix.
    """
    if not DB_AVAILABLE or not phone:
        return None
    try:
        with get_read_db() as db:
            if db is None:
                return None
            rec = (
                db.query(AdCampaign)
                .filter(AdCampaign.phone == phone, AdCampaign.status.in_(PENDING_STATUSES))
                .order_by(AdCampaign.proposed_at.desc())
                .first()
            )
            return _ac_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("db_find_pending_by_phone(%s): %s", phone, exc)
        return None
