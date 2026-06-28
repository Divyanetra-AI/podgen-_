"""
WhatsApp Workflow DB — ORM model and CRUD helpers for the workflows table.

Follows the established pattern of topic_db.py / linkedin_db.py:
importing Base from database.py registers WorkflowModel with the shared
metadata so Base.metadata.create_all() in init_db() creates the table
automatically when whatsapp_workflow_routes.py is imported by main.py.

Phone numbers are stored as +NNNNNNNNNN (plain E.164, no "whatsapp:" prefix).
The whatsapp: prefix is only added at send time via _normalize_wa() in
twilio_utils.py.

Status state machine:
  submitted → session_pending → waiting_selection → generating
  → preview_sent → waiting_approval → approved | rejected | error
"""
from __future__ import annotations

import json
import logging
import secrets
from datetime import datetime, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db

logger = logging.getLogger("contentai.whatsapp_workflow_db")

TERMINAL_STATUSES = {"approved", "rejected", "error"}

# ── ORM model ─────────────────────────────────────────────────────────────────

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, Integer, String, Text
    from database import Base  # type: ignore[attr-defined]

    class WorkflowModel(Base):
        """WhatsApp automation pipeline — one row per URL→blog→approval session."""
        __tablename__ = "workflows"

        id             = Column(String(20), primary_key=True)            # WF-XXXXXX
        user_phone     = Column(String(30), nullable=False, index=True)  # +NNNNNNNNNN
        url            = Column(Text, nullable=False)
        website_name   = Column(Text, default="")
        page_title     = Column(Text, default="")
        page_summary   = Column(Text, default="")
        topics         = Column(Text, default="[]")   # JSON: [{title, description}, ...]
        selected_index = Column(Integer, default=-1)
        selected_topic = Column(Text, default="")
        blog_json      = Column(Text, default="")     # full blog generation response JSON
        status         = Column(String(30), default="submitted", index=True)
        created_at     = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )
        updated_at     = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )


# ── Internal helper ───────────────────────────────────────────────────────────

def _wf_to_dict(rec) -> dict:
    """Convert a WorkflowModel row to a JSON-serialisable dict."""
    return {
        "id":             rec.id,
        "user_phone":     rec.user_phone,
        "url":            rec.url,
        "website_name":   rec.website_name,
        "page_title":     rec.page_title,
        "page_summary":   rec.page_summary,
        "topics":         json.loads(rec.topics or "[]"),
        "selected_index": rec.selected_index,
        "selected_topic": rec.selected_topic,
        "blog_json":      json.loads(rec.blog_json) if rec.blog_json else {},
        "status":         rec.status,
        "created_at":     rec.created_at.isoformat() if rec.created_at else "",
        "updated_at":     rec.updated_at.isoformat() if rec.updated_at else "",
    }


# ── CRUD helpers ──────────────────────────────────────────────────────────────

def wf_create(
    user_phone: str,
    url: str,
    website_name: str = "",
) -> Optional[str]:
    """Insert a new workflow row. Returns the new workflow_id or None."""
    if not DB_AVAILABLE:
        return None
    workflow_id = "WF-" + secrets.token_hex(3).upper()
    try:
        with get_db() as db:
            if db is None:
                return None
            db.add(WorkflowModel(
                id=workflow_id,
                user_phone=user_phone,
                url=url,
                website_name=website_name,
                status="submitted",
            ))
        return workflow_id
    except Exception as exc:
        logger.error("wf_create: %s", exc)
        return None


def wf_get(workflow_id: str) -> Optional[dict]:
    """Fetch a workflow by ID. Returns dict or None."""
    if not DB_AVAILABLE:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            rec = db.query(WorkflowModel).filter_by(id=workflow_id).first()
            return _wf_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("wf_get(%s): %s", workflow_id, exc)
        return None


def wf_update(workflow_id: str, **kwargs) -> None:
    """
    Update any subset of workflow fields by keyword argument.

    Pass topics as a Python list and blog_json as a Python dict —
    this function serialises them to JSON before storing.
    """
    if not DB_AVAILABLE:
        return
    try:
        with get_db() as db:
            if db is None:
                return
            rec = db.query(WorkflowModel).filter_by(id=workflow_id).first()
            if not rec:
                logger.warning("wf_update: workflow %s not found", workflow_id)
                return
            for field, value in kwargs.items():
                if field == "topics" and isinstance(value, list):
                    value = json.dumps(value)
                elif field == "blog_json" and isinstance(value, dict):
                    value = json.dumps(value)
                if hasattr(rec, field):
                    setattr(rec, field, value)
            rec.updated_at = datetime.now(timezone.utc)
    except Exception as exc:
        logger.error("wf_update(%s): %s", workflow_id, exc)


def wf_find_active_by_phone(phone: str) -> Optional[dict]:
    """
    Return the most recent non-terminal workflow for a phone number, or None.

    'phone' must be in +NNNNNNNNNN format (no whatsapp: prefix) — the same
    format used by sender_plain in the webhook handler.
    """
    if not DB_AVAILABLE:
        return None
    try:
        with get_db() as db:
            if db is None:
                return None
            rec = (
                db.query(WorkflowModel)
                .filter(
                    WorkflowModel.user_phone == phone,
                    ~WorkflowModel.status.in_(TERMINAL_STATUSES),
                )
                .order_by(WorkflowModel.created_at.desc())
                .first()
            )
            return _wf_to_dict(rec) if rec else None
    except Exception as exc:
        logger.error("wf_find_active_by_phone(%s): %s", phone, exc)
        return None


# ── Table initialisation (safety net) ────────────────────────────────────────

def init_workflow_tables() -> None:
    """
    Ensure the workflows table exists.
    Called from startup_event in main.py as a safety net alongside the
    other init_xxx_tables() calls — create_all() already handles this if
    this module is imported before startup, but an explicit call is safer.
    """
    if not DB_AVAILABLE:
        return
    try:
        from database import engine  # type: ignore[attr-defined]
        WorkflowModel.__table__.create(bind=engine, checkfirst=True)
        logger.info("workflows table verified / created.")
    except Exception as exc:
        logger.error("init_workflow_tables: %s", exc)
