"""
Admin identification — super-admin emails are configured via the
SUPER_ADMIN_EMAILS env var (comma-separated), matching the same
env-var-as-source-of-truth pattern used for PRIMARY_CLIENT_CLERK_USER_ID.

Isolated module: no imports from main.py or route files, so both main.py
and admin_routes.py can import it without circularity.
"""
from __future__ import annotations

import os
import time

from database import db_get_user_email


def _admin_emails() -> set:
    raw = os.getenv("SUPER_ADMIN_EMAILS", "")
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


# clerk_user_id -> (email, expires_at). Every admin request and every /me asks
# "is this an admin?", and each lookup is several database round trips. Only
# non-empty emails are kept, and only briefly, so a changed email still takes
# effect within minutes.
_EMAIL_TTL_SECONDS = 300
_email_cache: dict = {}


def _cached_email(clerk_user_id: str) -> str:
    hit = _email_cache.get(clerk_user_id)
    if hit and hit[1] > time.monotonic():
        return hit[0]
    email = db_get_user_email(clerk_user_id).strip().lower()
    if email:
        _email_cache[clerk_user_id] = (email, time.monotonic() + _EMAIL_TTL_SECONDS)
    return email


def is_super_admin(clerk_user_id: str) -> bool:
    """True if this Clerk user's email is in SUPER_ADMIN_EMAILS."""
    if not clerk_user_id:
        return False
    admins = _admin_emails()
    if not admins:
        return False
    email = _cached_email(clerk_user_id)
    return bool(email) and email in admins
