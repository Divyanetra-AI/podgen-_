"""
Demo Leads DB — ORM model and CRUD helpers for the demo_leads table: one row
per submission of static/demo.html's "Not ready to sign up yet?" form.

This exists specifically for the ad-landing-page visitor who isn't ready to
create a full account (business details, WhatsApp number, admin approval)
but is willing to leave a contact so a human can follow up — a lower-friction
capture than the real onboarding flow, deliberately not tied to Clerk/
business_profiles at all.

Follows the established pattern of zernio_db.py: importing Base from
database.py registers DemoLead with the shared metadata so
Base.metadata.create_all() in init_db() creates the table automatically —
this is a brand-new table, so unlike most other *_db.py modules there is no
matching manual ALTER TABLE entry needed in database.py.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone
from typing import Optional

from database import DB_AVAILABLE, get_db, get_read_db

logger = logging.getLogger("contentai.demo_leads_db")

if DB_AVAILABLE:
    from sqlalchemy import Column, DateTime, String, Text
    from database import Base  # type: ignore[attr-defined]

    class DemoLead(Base):
        """A contact left on the demo landing page by someone not ready to sign up."""
        __tablename__ = "demo_leads"

        id         = Column(String(20), primary_key=True)  # LEAD-XXXXXX
        contact    = Column(Text, nullable=False)            # email or phone, as typed — not validated/normalized
        source     = Column(String(40), default="demo_page")
        created_at = Column(
            DateTime(timezone=True),
            default=lambda: datetime.now(timezone.utc),
        )


def _lead_to_dict(rec) -> dict:
    return {
        "id":         rec.id,
        "contact":    rec.contact,
        "source":     rec.source or "demo_page",
        "created_at": rec.created_at.isoformat() if rec.created_at else "",
    }


def db_create_lead(contact: str, source: str = "demo_page") -> Optional[str]:
    """Insert a new lead row. Returns the new lead_id or None."""
    if not DB_AVAILABLE:
        return None
    lead_id = "LEAD-" + secrets.token_hex(3).upper()
    try:
        with get_db() as db:
            if db is None:
                return None
            db.add(DemoLead(id=lead_id, contact=contact, source=source))
        return lead_id
    except Exception as exc:
        logger.error("db_create_lead: %s", exc)
        return None


def db_list_leads(limit: int = 200) -> list:
    """Admin-only listing of captured leads, newest first."""
    if not DB_AVAILABLE:
        return []
    try:
        with get_read_db() as db:
            if db is None:
                return []
            recs = (
                db.query(DemoLead)
                .order_by(DemoLead.created_at.desc())
                .limit(limit)
                .all()
            )
            return [_lead_to_dict(r) for r in recs]
    except Exception as exc:
        logger.error("db_list_leads: %s", exc)
        return []
