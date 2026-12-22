"""
LinkedIn Routes — isolated FastAPI router for OAuth and publishing.

Routes:
  GET  /api/linkedin/auth-url      — generate OAuth URL (requires Clerk auth)
  GET  /auth/linkedin/callback     — OAuth callback from LinkedIn (no Clerk auth)
  GET  /api/linkedin/status        — connection status (requires Clerk auth)
  POST /api/linkedin/disconnect    — remove stored token (requires Clerk auth)
  POST /api/linkedin/publish       — publish post (requires Clerk auth)

OAuth flow (popup-based, no page navigation):
  1. Frontend calls GET /api/linkedin/auth-url  (with Clerk Bearer token)
  2. Backend stores  state → clerk_user_id  in _oauth_states dict
  3. Frontend opens  auth_url in a popup window
  4. LinkedIn redirects browser to  /auth/linkedin/callback?code=X&state=Y
  5. Backend exchanges code for token, fetches personUrn, stores in DB
  6. Callback page calls  window.opener.postMessage(...)  then closes
  7. Frontend receives postMessage, updates UI
"""
from __future__ import annotations

import html
import json
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from urllib.parse import urlencode

import requests as _requests
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import linkedin_db  # noqa: F401 — registers LinkedInToken with Base.metadata
from linkedin_db import (
    db_delete_linkedin_token,
    db_get_linkedin_token,
    db_upsert_linkedin_token,
)
from linkedin_publisher import get_member_urn, publish_to_linkedin

logger = logging.getLogger("contentai.linkedin_routes")

# ── Config ────────────────────────────────────────────────────────────────────

_CLIENT_ID     = os.getenv("LINKEDIN_CLIENT_ID",     "")
_CLIENT_SECRET = os.getenv("LINKEDIN_CLIENT_SECRET",  "")
_REDIRECT_URI  = os.getenv(
    "LINKEDIN_REDIRECT_URI",
    "http://localhost:8000/auth/linkedin/callback",
)
_SCOPES        = "w_member_social"   # only authorized scope for this app
_AUTH_URL      = "https://www.linkedin.com/oauth/v2/authorization"
_TOKEN_URL     = "https://www.linkedin.com/oauth/v2/accessToken"

# In-memory CSRF state store: state_token → clerk_user_id
# Valid for the lifetime of the server process — fine for single-process deploys.
_oauth_states: dict[str, str] = {}


# ── Request models ────────────────────────────────────────────────────────────

class PublishRequest(BaseModel):
    post_text: str


# ── Router factory ────────────────────────────────────────────────────────────

def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    # ── GET /api/linkedin/auth-url ─────────────────────────────────────────────
    @router.get("/api/linkedin/auth-url")
    async def get_auth_url(session: dict = Depends(verify_session)):
        """
        Return a LinkedIn OAuth authorization URL bound to this Clerk user.
        The frontend should open this URL in a popup window.
        """
        if not _CLIENT_ID or not _CLIENT_SECRET:
            raise HTTPException(
                status_code=503,
                detail=(
                    "LinkedIn OAuth is not configured. "
                    "Add LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET to your .env file."
                ),
            )

        clerk_user_id = (
            session.get("_clerk_user_id") or session.get("_token", "")
        )
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")

        # Generate a CSRF-proof state token
        state = secrets.token_urlsafe(32)
        _oauth_states[state] = clerk_user_id

        # Prune oldest entries if dict grows large
        if len(_oauth_states) > 500:
            for k in list(_oauth_states.keys())[:100]:
                _oauth_states.pop(k, None)

        params = {
            "response_type": "code",
            "client_id":     _CLIENT_ID,
            "redirect_uri":  _REDIRECT_URI,
            "state":         state,
            "scope":         _SCOPES,
        }
        auth_url = f"{_AUTH_URL}?{urlencode(params)}"
        logger.info("LinkedIn auth URL generated for user %s", clerk_user_id[:14])
        return {"auth_url": auth_url}

    # ── GET /auth/linkedin/callback ────────────────────────────────────────────
    @router.get("/auth/linkedin/callback", response_class=HTMLResponse)
    async def linkedin_callback(
        code:              Optional[str] = Query(default=None),
        state:             Optional[str] = Query(default=None),
        error:             Optional[str] = Query(default=None),
        error_description: Optional[str] = Query(default=None),
    ):
        """
        LinkedIn redirects here after the user grants/denies access.
        Returns a self-closing HTML page that notifies the opener window.
        """

        # ── LinkedIn reported an error ────────────────────────────────────────
        if error:
            msg = error_description or error
            logger.warning("LinkedIn OAuth error: %s", msg)
            return HTMLResponse(_callback_html(success=False, message=msg))

        # ── Validate CSRF state ───────────────────────────────────────────────
        if not state or state not in _oauth_states:
            logger.warning("LinkedIn callback: invalid or expired state token")
            return HTMLResponse(_callback_html(
                success=False,
                message="Session expired or invalid. Please try connecting again.",
            ))

        clerk_user_id = _oauth_states.pop(state)  # consume state

        if not code:
            return HTMLResponse(_callback_html(
                success=False,
                message="No authorization code received from LinkedIn.",
            ))

        # ── Exchange code for access token ────────────────────────────────────
        try:
            token_resp = _requests.post(
                _TOKEN_URL,
                data={
                    "grant_type":    "authorization_code",
                    "code":          code,
                    "redirect_uri":  _REDIRECT_URI,
                    "client_id":     _CLIENT_ID,
                    "client_secret": _CLIENT_SECRET,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=20,
            )
            token_resp.raise_for_status()
            token_data = token_resp.json()
        except Exception as exc:
            logger.error("LinkedIn token exchange failed: %s", exc)
            return HTMLResponse(_callback_html(
                success=False,
                message=f"Token exchange with LinkedIn failed: {exc}",
            ))

        access_token = token_data.get("access_token", "")
        expires_in   = int(token_data.get("expires_in", 5184000))  # default 60 days
        expires_at   = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

        # ── DEBUG: confirm token was received ────────────────────────────────
        print(f"[LinkedIn CB] access_token received — prefix: {access_token[:10]!r}, length: {len(access_token)}")
        logger.info("linkedin_callback: access_token length=%d", len(access_token))

        if not access_token:
            print("[LinkedIn CB] access_token is empty — aborting")
            return HTMLResponse(_callback_html(
                success=False,
                message="LinkedIn did not return an access token.",
            ))

        # ── Resolve member URN via versioned GET /rest/me ────────────────────
        print("[LinkedIn CB] calling get_member_urn()...")
        person_urn = get_member_urn(access_token)
        print(f"[LinkedIn CB] get_member_urn() returned: {person_urn!r}")
        logger.info("linkedin_callback: person_urn=%r", person_urn)

        if not person_urn:
            print("[LinkedIn CB] person_urn is falsy — returning failure to frontend")
            return HTMLResponse(_callback_html(
                success=False,
                message="Could not resolve your LinkedIn member ID. Please try again.",
            ))

        # ── Persist token to DB ───────────────────────────────────────────────
        print(f"[LinkedIn CB] saving to DB — clerk_user_id prefix: {clerk_user_id[:14]!r}, urn: {person_urn!r}")
        try:
            db_upsert_linkedin_token(
                clerk_user_id = clerk_user_id,
                access_token  = access_token,
                person_urn    = person_urn,
                person_name   = "",   # not available without profile scope
                person_email  = "",   # not available without email scope
                expires_at    = expires_at,
            )
            print("[LinkedIn CB] DB save succeeded")
        except Exception as db_exc:
            print(f"[LinkedIn CB] DB save FAILED: {db_exc!r}")
            logger.error("linkedin_callback: db_upsert_linkedin_token failed: %s", db_exc)
            return HTMLResponse(_callback_html(
                success=False,
                message=f"Failed to save LinkedIn connection: {db_exc}",
            ))

        logger.info(
            "LinkedIn connected — user: %s, urn: %s",
            clerk_user_id[:14], person_urn,
        )
        display_name = "LinkedIn Member"
        return HTMLResponse(_callback_html(
            success=True,
            message=f"Connected as {display_name}",
            person_name=display_name,
        ))

    # ── GET /api/linkedin/status ───────────────────────────────────────────────
    @router.get("/api/linkedin/status")
    async def linkedin_status(session: dict = Depends(verify_session)):
        """Return whether the current user has a stored LinkedIn token."""
        clerk_user_id = (
            session.get("_clerk_user_id") or session.get("_token", "")
        )
        token_data = db_get_linkedin_token(clerk_user_id)
        if token_data:
            return {
                "connected":    True,
                "person_name":  token_data.get("person_name",  ""),
                "person_email": token_data.get("person_email", ""),
                "expires_at":   token_data.get("expires_at"),
            }
        return {"connected": False}

    # ── POST /api/linkedin/disconnect ─────────────────────────────────────────
    @router.post("/api/linkedin/disconnect")
    async def linkedin_disconnect(session: dict = Depends(verify_session)):
        """Remove the stored LinkedIn token for the current user."""
        clerk_user_id = (
            session.get("_clerk_user_id") or session.get("_token", "")
        )
        db_delete_linkedin_token(clerk_user_id)
        logger.info("LinkedIn disconnected — user: %s", clerk_user_id[:14])
        return {"success": True, "connected": False}

    # ── POST /api/linkedin/publish ─────────────────────────────────────────────
    @router.post("/api/linkedin/publish")
    async def linkedin_publish(
        req:     PublishRequest,
        session: dict = Depends(verify_session),
    ):
        """
        Publish the provided post_text to the authenticated user's LinkedIn profile.
        Requires the user to have previously connected their LinkedIn account.
        """
        clerk_user_id = (
            session.get("_clerk_user_id") or session.get("_token", "")
        )

        token_data = db_get_linkedin_token(clerk_user_id)
        if not token_data:
            raise HTTPException(
                status_code=403,
                detail=(
                    "LinkedIn not connected. "
                    "Click 'Connect LinkedIn' to authorise your account first."
                ),
            )

        post_text = (req.post_text or "").strip()
        if not post_text:
            raise HTTPException(status_code=400, detail="post_text is required.")

        result = publish_to_linkedin(
            access_token = token_data["access_token"],
            person_urn   = token_data["person_urn"],
            post_text    = post_text,
        )

        if not result.get("success"):
            error_msg    = result.get("error", "Unknown error")
            status_code  = result.get("status_code", 0)

            # Token expired or revoked — auto-disconnect
            if status_code == 401 or "401" in error_msg or "UNAUTHORIZED" in error_msg.upper():
                db_delete_linkedin_token(clerk_user_id)
                raise HTTPException(
                    status_code=401,
                    detail=(
                        "Your LinkedIn access has expired or been revoked. "
                        "Please reconnect your LinkedIn account."
                    ),
                )

            raise HTTPException(
                status_code=502,
                detail=f"LinkedIn publishing failed: {error_msg}",
            )

        logger.info(
            "LinkedIn post published — user: %s, post_id: %s",
            clerk_user_id[:14], result.get("post_id", "?"),
        )
        return {
            "success":  True,
            "post_id":  result.get("post_id",  ""),
            "post_url": result.get("post_url", "https://www.linkedin.com/feed/"),
            "message":  "Post published to LinkedIn!",
        }

    return router


# ── Callback page HTML ─────────────────────────────────────────────────────────

def _callback_html(
    success:     bool,
    message:     str = "",
    person_name: str = "",
) -> str:
    """
    Self-closing HTML page returned at /auth/linkedin/callback.
    Sends a postMessage to the opener (ContentAI main window) and closes
    after 1.5 seconds.
    """
    icon         = "🔗" if success else "⚠️"
    status_label = "Connected!" if success else "Connection Failed"
    accent_color = "#10b981"    if success else "#ef4444"

    # message/person_name can carry untrusted text (LinkedIn's error /
    # error_description query params, exception strings) — escape for the
    # HTML body, and escape <, > and & inside the JSON so "</script>" can't
    # close the script element.
    payload = json.dumps({
        "type":        "LINKEDIN_AUTH",
        "success":     success,
        "message":     message,
        "person_name": person_name,
    }).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    safe_message = html.escape(message or "", quote=True)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>LinkedIn Authorization — ContentAI</title>
<style>
  *{{margin:0;padding:0;box-sizing:border-box}}
  body{{
    font-family:'Inter',system-ui,-apple-system,sans-serif;
    background:#060a0a;color:#f8fafc;
    display:flex;align-items:center;justify-content:center;
    min-height:100vh;
  }}
  .card{{
    background:rgba(255,255,255,.04);
    border:1px solid rgba(255,255,255,.1);
    border-radius:20px;padding:44px 52px;
    text-align:center;max-width:400px;width:90%;
    animation:up .4s cubic-bezier(.22,1,.36,1);
  }}
  @keyframes up{{from{{opacity:0;transform:translateY(20px)}}to{{opacity:1;transform:translateY(0)}}}}
  .icon{{font-size:52px;margin-bottom:18px}}
  .status{{
    font-size:20px;font-weight:700;
    color:{accent_color};margin-bottom:10px;
  }}
  .msg{{font-size:14px;color:rgba(255,255,255,.5);line-height:1.65;margin-bottom:18px}}
  .sub{{font-size:12px;color:rgba(255,255,255,.25)}}
  .bar{{
    width:100%;height:3px;background:rgba(255,255,255,.07);
    border-radius:2px;margin-top:22px;overflow:hidden;
  }}
  .fill{{
    height:100%;width:0%;border-radius:2px;
    background:{accent_color};
    animation:prog 1.5s linear forwards;
  }}
  @keyframes prog{{from{{width:0%}}to{{width:100%}}}}
</style>
</head>
<body>
<div class="card">
  <div class="icon">{icon}</div>
  <div class="status">{status_label}</div>
  <div class="msg">{safe_message}</div>
  <div class="sub">Closing window…</div>
  <div class="bar"><div class="fill"></div></div>
</div>
<script>
  try {{
    if (window.opener && !window.opener.closed) {{
      window.opener.postMessage({payload}, window.opener.location.origin || '*');
    }}
  }} catch (e) {{
    try {{ window.opener.postMessage({payload}, '*'); }} catch (_) {{}}
  }}
  setTimeout(() => window.close(), 1500);
</script>
</body>
</html>"""
