"""
Admin identification — super-admin emails are configured via the
SUPER_ADMIN_EMAILS env var (comma-separated), matching the same
env-var-as-source-of-truth pattern used for PRIMARY_CLIENT_CLERK_USER_ID.

Isolated module: no imports from main.py or route files, so both main.py
and admin_routes.py can import it without circularity.
"""
from __future__ import annotations

import os

from database import db_get_user_email


def _admin_emails() -> set:
    raw = os.getenv("SUPER_ADMIN_EMAILS", "")
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def is_super_admin(clerk_user_id: str) -> bool:
    """True if this Clerk user's email is in SUPER_ADMIN_EMAILS."""
    if not clerk_user_id:
        return False
    admins = _admin_emails()
    if not admins:
        return False
    email = db_get_user_email(clerk_user_id).strip().lower()
    return bool(email) and email in admins
