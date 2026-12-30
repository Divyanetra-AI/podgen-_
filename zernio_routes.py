"""
Zernio Routes — isolated FastAPI router for connecting and publishing to a
client's LinkedIn company page via Zernio (shared, pre-approved LinkedIn app —
no per-client LinkedIn review needed; first 2 connected accounts are free).

Routes:
  POST /api/zernio/connect      — get-or-create the user's Zernio profile,
                                   return a one-time LinkedIn connect URL
  GET  /api/zernio/callback     — static popup-closer page (no business logic —
                                   see note below on why identity isn't threaded
                                   through this redirect)
  GET  /api/zernio/status       — connection state + org list / chosen org
  POST /api/zernio/select-org   — store which connected company page to post as
  POST /api/zernio/publish      — publish post_text to the chosen company page
  POST /api/zernio/disconnect   — disconnect ONE platform, leaving the others alone

Flow (popup-based, mirrors linkedin_routes.py's OAuth popup pattern):
  1. Frontend calls POST /api/zernio/connect (Clerk Bearer token)
  2. Backend creates a Zernio profile for this client if one doesn't exist yet
     (stored keyed by clerk_user_id — no identity needs to survive the OAuth
     redirect since we already know profile_id ↔ clerk_user_id locally)
  3. Frontend opens the returned URL in a popup — client logs into LinkedIn
     directly and authorizes their company page(s)
  4. Zernio redirects the popup to /api/zernio/callback, which just closes
     the window; the opener then polls GET /api/zernio/status, which re-queries
     Zernio for accounts under this user's already-known profile_id
  5. If the account administers multiple pages, status returns the list for
     the frontend to render a picker; POST /api/zernio/select-org stores the
     choice
"""
from __future__ import annotations

import logging
import os
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import zernio_db  # noqa: F401 — registers ZernioProfile with Base.metadata
from zernio_db import (
    db_get_clerk_user_id_by_zernio_profile_id,
    db_get_zernio_profile,
    db_upsert_zernio_profile,
)
from zernio_service import (
    create_profile,
    disconnect_account,
    get_connect_url,
    list_connected_accounts,
    list_organizations,
    publish_to_linkedin,
)

logger = logging.getLogger("contentai.zernio_routes")

_API_KEY      = os.getenv("ZERNIO_API_KEY", "")
_REDIRECT_URI = os.getenv("ZERNIO_REDIRECT_URI", "http://localhost:8000/api/zernio/callback")

def _callback_html(success: bool, message: str = "") -> str:
    """
    Popup-closer page. Must always reflect the REAL outcome — Zernio's own
    redirect tells us via ?error=... when the platform-side OAuth actually
    failed (e.g. Google Business Profile rejecting for missing permissions
    or no locations on the account), and this used to always render the same
    "Connected" success page regardless, silently swallowing that error. The
    popup would close looking successful while nothing was actually
    persisted, and the frontend's onSuccess fired because the postMessage
    never carried success:false to trigger onFail.

    message is untrusted (echoed from a redirect query param), so it's
    passed through json.dumps rather than interpolated directly into the
    <script> body — that's what keeps a crafted error_message from breaking
    out of the JS string literal.
    """
    import html as _html
    import json as _json
    icon  = "🔗" if success else "⚠️"
    text  = _html.escape("Connected — you can close this window." if success else (message or "Connection failed."), quote=True)
    title = _html.escape("Connected — ContentAI" if success else "Connection Failed — ContentAI", quote=True)
    # json.dumps alone doesn't stop "</script>" inside a string from closing
    # the script element — escape <, > and & as JSON unicode escapes too.
    payload = (
        _json.dumps({"type": "ZERNIO_LINKEDIN_CONNECTED", "success": success, "message": message})
        .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<title>{title}</title>
<style>
  body{{font-family:system-ui,-apple-system,sans-serif;background:#060a0a;color:#f8fafc;
       display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:24px;box-sizing:border-box}}
  .card{{text-align:center;max-width:420px}}
  .icon{{font-size:52px;margin-bottom:12px}}
</style></head>
<body><div class="card"><div class="icon">{icon}</div><div>{text}</div></div>
<script>
  try {{ if (window.opener && !window.opener.closed) {{
    window.opener.postMessage({payload}, window.location.origin);
  }} }} catch (e) {{}}
  setTimeout(() => window.close(), {"1200" if success else "4000"});
</script>
</body></html>"""


class SelectOrgRequest(BaseModel):
    organization_urn:  str
    organization_name: str = ""


class ConnectPlatformRequest(BaseModel):
    platform: str  # "twitter" | "instagram" | "googlebusiness" | "facebook"


class DisconnectRequest(BaseModel):
    platform: str  # "linkedin" | "twitter" | "instagram" | "googlebusiness" | "facebook"


class PublishRequest(BaseModel):
    post_text: str


def _require_config() -> None:
    if not _API_KEY:
        raise HTTPException(
            status_code=503,
            detail="Zernio is not configured. Add ZERNIO_API_KEY to your .env file.",
        )


# Which zernio_profiles columns hold each platform's connection.
_PLATFORM_COLUMNS = {
    "linkedin":       ("account_id", "organization_urn", "organization_name"),
    "twitter":        ("twitter_account_id",),
    "instagram":      ("instagram_account_id",),
    "googlebusiness": ("googlebusiness_account_id",),
    "facebook":       ("facebook_account_id",),
}
_EXTRA_PLATFORMS = ("twitter", "instagram", "googlebusiness", "facebook")


def _extra_platform_state(profile: dict) -> dict:
    return {f"{p}_connected": bool(profile.get(f"{p}_account_id")) for p in _EXTRA_PLATFORMS}


def _adopt_new_accounts(clerk_user_id: str, profile: dict) -> dict:
    """
    Store any account that is connected on Zernio's side but not yet recorded
    here (the OAuth callback normally does this; this is the safety net), and
    return the up-to-date profile. One Zernio request covers every platform.
    """
    missing = [p for p, cols in _PLATFORM_COLUMNS.items() if not profile.get(cols[0])]
    if not _API_KEY or not missing:
        return profile
    found = {}
    for account in list_connected_accounts(_API_KEY, profile["zernio_profile_id"]) or []:
        platform = account["platform"]
        if platform in missing and account["account_id"]:
            found.setdefault(_PLATFORM_COLUMNS[platform][0], account["account_id"])
    if found:
        db_upsert_zernio_profile(clerk_user_id, **found)
    return {**profile, **found}


def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    # Handlers are plain `def`, not `async def`: they do blocking network and
    # database I/O, so FastAPI must run them in a worker thread or they stall
    # every other request.

    @router.post("/api/zernio/connect")
    def zernio_connect(session: dict = Depends(verify_session)):
        """Get-or-create this user's Zernio profile and return a connect URL."""
        _require_config()
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")

        profile = db_get_zernio_profile(clerk_user_id)
        if not profile:
            profile_id = create_profile(_API_KEY, f"user-{clerk_user_id}")
            if not profile_id:
                raise HTTPException(
                    status_code=502,
                    detail="Failed to create a Zernio profile for this user.",
                )
            db_upsert_zernio_profile(clerk_user_id, zernio_profile_id=profile_id)
        else:
            profile_id = profile["zernio_profile_id"]
            # This is a reconnect ("Change page") — clear the previously
            # selected company page first. Without this, GET /api/zernio/status
            # short-circuits on the OLD organization_urn still in the DB and
            # never re-detects or re-prompts for whatever page was picked in
            # this fresh OAuth flow, so "Change page" silently does nothing.
            if profile.get("organization_urn") or profile.get("account_id"):
                db_upsert_zernio_profile(
                    clerk_user_id, account_id="", organization_urn="", organization_name="",
                )

        auth_url = get_connect_url(_API_KEY, "linkedin", profile_id, _REDIRECT_URI)
        if not auth_url:
            raise HTTPException(
                status_code=502,
                detail="Failed to generate the LinkedIn connect URL from Zernio.",
            )

        logger.info("Zernio connect URL generated for user %s", clerk_user_id[:14])
        return {"url": auth_url}

    @router.post("/api/zernio/connect-platform")
    def zernio_connect_platform(req: ConnectPlatformRequest, session: dict = Depends(verify_session)):
        """
        Get-or-create this user's Zernio profile and return a connect URL for
        an additional platform (Twitter, Instagram, Google Business Profile,
        or Facebook) — optional add-ons on top of the required LinkedIn
        connection.
        """
        _require_config()
        platform = req.platform.lower().strip()
        if platform not in ("twitter", "instagram", "googlebusiness", "facebook"):
            raise HTTPException(
                status_code=400,
                detail="platform must be 'twitter', 'instagram', 'googlebusiness', or 'facebook'.",
            )

        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not clerk_user_id:
            raise HTTPException(status_code=401, detail="Could not identify user.")

        profile = db_get_zernio_profile(clerk_user_id)
        if not profile:
            profile_id = create_profile(_API_KEY, f"user-{clerk_user_id}")
            if not profile_id:
                raise HTTPException(status_code=502, detail="Failed to create a Zernio profile for this user.")
            db_upsert_zernio_profile(clerk_user_id, zernio_profile_id=profile_id)
        else:
            profile_id = profile["zernio_profile_id"]

        auth_url = get_connect_url(_API_KEY, platform, profile_id, _REDIRECT_URI)
        if not auth_url:
            raise HTTPException(
                status_code=502,
                detail=f"Failed to generate the {platform} connect URL from Zernio.",
            )

        logger.info("Zernio %s connect URL generated for user %s", platform, clerk_user_id[:14])
        return {"url": auth_url}

    @router.get("/api/zernio/callback", response_class=HTMLResponse)
    def zernio_callback(
        connected: str = "", profileId: str = "", accountId: str = "",
        adAccountId: str = "", adAccountName: str = "",
        error: str = "", error_message: str = "", platform: str = "",
    ):
        """
        Popup-closer page. For twitter/instagram, Zernio hands back the
        connected `accountId` directly in these query params — persist it
        immediately here rather than relying solely on the list_accounts()
        poll in _check_extra_platforms(), which was found to sometimes miss
        a just-connected account (leaving it "invisible" locally even though
        Zernio's own side shows it connected, until a duplicate connect
        attempt hits Zernio's free-tier account cap).

        metaads/linkedinads (ad account connections, see ads_routes.py) are
        handled the same way, writing into ad_accounts_db instead — a
        separate table since a client can have many ad platforms connected,
        unlike the one-row-per-client zernio_profiles shape.

        On failure (e.g. Google Business Profile rejecting for missing
        permissions or no locations on the account), Zernio redirects here
        with ?error=...&error_message=...&platform=... instead of
        ?connected=... — this must render as a failure, not the same
        "Connected" page, or the popup misreports success while nothing was
        actually persisted.
        """
        if error:
            logger.warning("Zernio callback error — platform=%s error=%s: %s", platform, error, error_message)
            return HTMLResponse(_callback_html(False, error_message or f"Connection failed ({error})."))

        if connected in ("twitter", "instagram", "googlebusiness", "facebook") and profileId and accountId:
            clerk_user_id = db_get_clerk_user_id_by_zernio_profile_id(profileId)
            if clerk_user_id:
                db_upsert_zernio_profile(clerk_user_id, **{f"{connected}_account_id": accountId})
                logger.info("Zernio callback persisted %s account — user %s", connected, clerk_user_id[:14])
        elif connected in ("metaads", "linkedinads") and profileId and accountId:
            clerk_user_id = db_get_clerk_user_id_by_zernio_profile_id(profileId)
            if clerk_user_id:
                from ad_accounts_db import db_upsert_ad_account
                db_upsert_ad_account(
                    clerk_user_id, connected,
                    account_id=accountId,
                    ad_account_id=adAccountId or accountId,
                    ad_account_name=adAccountName,
                )
                logger.info("Zernio callback persisted %s ad account — user %s", connected, clerk_user_id[:14])
        return HTMLResponse(_callback_html(True))

    @router.get("/api/zernio/status")
    def zernio_status(check: bool = True, session: dict = Depends(verify_session)):
        """
        Connection state for every Zernio platform.

        check=false answers from our own database only, so the screen can paint
        straight away. The default also asks Zernio about accounts we have not
        recorded yet and, when no company page is chosen, which LinkedIn pages
        can be picked.
        """
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        profile = db_get_zernio_profile(clerk_user_id)
        if not profile:
            return {"connected": False, **_extra_platform_state({})}
        if check:
            profile = _adopt_new_accounts(clerk_user_id, profile)

        extra = _extra_platform_state(profile)
        if profile["organization_urn"]:
            return {
                "connected":         True,
                "posting_as":        "organization",
                "organization_name": profile["organization_name"],
                **extra,
            }
        if not profile["account_id"]:
            return {"connected": False, "awaiting_org_selection": False, **extra}

        # A connected personal profile is usable on its own — a company page
        # is optional (Zernio's publish API only needs an account_id; the
        # organizationUrn is an optional extra), not a hard requirement, since
        # not every business has (or wants) a separate LinkedIn Company Page.
        orgs = list_organizations(_API_KEY, profile["account_id"]) if check and _API_KEY else []
        return {
            "connected":               True,
            "posting_as":              "personal",
            "organization_name":       "",
            "awaiting_org_selection":  False,
            "organizations":           orgs,  # still offered so a page can be picked later, optionally
            **extra,
        }

    @router.post("/api/zernio/select-org")
    def zernio_select_org(req: SelectOrgRequest, session: dict = Depends(verify_session)):
        """Store which connected company page to publish to."""
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        profile = db_get_zernio_profile(clerk_user_id)
        if not profile or not profile["account_id"]:
            raise HTTPException(status_code=400, detail="Connect a LinkedIn account first.")

        db_upsert_zernio_profile(
            clerk_user_id,
            organization_urn  = req.organization_urn,
            organization_name = req.organization_name,
        )
        return {"success": True, "connected": True}

    @router.post("/api/zernio/disconnect")
    def zernio_disconnect(req: DisconnectRequest, session: dict = Depends(verify_session)):
        """
        Disconnect ONE platform. Every other connection on this user's Zernio
        profile is left exactly as it was.

        The account is removed on Zernio's side first. Clearing only our own
        column would not last: the next status check finds the account still
        connected there and records it again. For the same reason every account
        of that platform on this profile is removed, not just the stored one.
        """
        platform = req.platform.lower().strip()
        columns = _PLATFORM_COLUMNS.get(platform)
        if not columns:
            raise HTTPException(
                status_code=400,
                detail=f"platform must be one of: {', '.join(_PLATFORM_COLUMNS)}.",
            )
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        profile = db_get_zernio_profile(clerk_user_id)
        if not profile:
            return {"success": True, "platform": platform}

        if _API_KEY:
            accounts = list_connected_accounts(_API_KEY, profile["zernio_profile_id"])
            if accounts is None:
                raise HTTPException(status_code=502, detail="Could not reach the connection service. Nothing was disconnected. Please try again.")
            account_ids = {a["account_id"] for a in accounts if a["platform"] == platform and a["account_id"]}
            if profile.get(columns[0]):
                account_ids.add(profile[columns[0]])
            for account_id in account_ids:
                if not disconnect_account(_API_KEY, account_id):
                    raise HTTPException(status_code=502, detail="That account could not be disconnected. Please try again.")

        if not db_upsert_zernio_profile(clerk_user_id, **{c: "" for c in columns}):
            raise HTTPException(status_code=500, detail="Failed to save the disconnection. Please try again.")
        logger.info("Zernio %s disconnected — user: %s", platform, clerk_user_id[:14])
        return {"success": True, "platform": platform}

    @router.post("/api/zernio/publish")
    def zernio_publish(req: PublishRequest, session: dict = Depends(verify_session)):
        """
        Publish post_text to LinkedIn — the chosen company page if one is
        selected, otherwise the connected personal profile directly (a
        company page is optional, not required).
        """
        _require_config()
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")

        profile = db_get_zernio_profile(clerk_user_id)
        if not profile or not profile["account_id"]:
            raise HTTPException(
                status_code=403,
                detail="LinkedIn not connected. Connect an account first.",
            )

        post_text = (req.post_text or "").strip()
        if not post_text:
            raise HTTPException(status_code=400, detail="post_text is required.")

        result = publish_to_linkedin(
            _API_KEY, profile["account_id"], profile.get("organization_urn", ""), post_text,
        )
        if not result.get("success"):
            raise HTTPException(
                status_code=502,
                detail=f"LinkedIn publishing via Zernio failed: {result.get('error', 'Unknown error')}",
            )

        logger.info(
            "Zernio LinkedIn post published — user: %s, post_id: %s",
            clerk_user_id[:14], result.get("post_id", "?"),
        )
        return {
            "success": True,
            "post_id": result.get("post_id", ""),
            "message": "Post published to LinkedIn (via Zernio)!",
        }

    return router
