"""
Zernio Service — thin wrapper around Zernio's Social Media API.

Used as a cheap stand-in for LinkedIn's direct Community Management API while
that app-level access is pending LinkedIn review: Zernio already holds a
shared, pre-approved LinkedIn app, so each client connects their own LinkedIn
company page instantly (no per-client LinkedIn review). First 2 connected
accounts are free; scales per-account beyond that.

No imports from main.py, routes, or DB helpers — the API key is passed in as
a plain argument.
"""
from __future__ import annotations

import logging
from typing import List, Optional
from urllib.parse import quote

import requests

logger = logging.getLogger("contentai.zernio_service")

_BASE_URL = "https://zernio.com/api/v1"
_TIMEOUT  = 20
_MAX_POST_CHARS = 3000


def _headers(api_key: str) -> dict:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type":  "application/json",
    }


# ── Profile management ────────────────────────────────────────────────────────

def create_profile(api_key: str, name: str) -> Optional[str]:
    """
    Create a new Zernio profile for a client. Returns the profile id, or None.

    A 409 profile_name_conflict means a profile with this deterministic name
    (f"user-{clerk_user_id}", see zernio_routes.py) already exists on
    Zernio's side while our zernio_profiles row for it is gone (disconnecting
    used to delete that row, so older accounts can still be in this state). Treat that as "found", not "failed": recover the
    existing profile id from the conflict response instead of erroring out,
    since the caller only needs a valid profile_id to proceed either way.
    """
    try:
        resp = requests.post(
            f"{_BASE_URL}/profiles",
            json    = {"name": name},
            headers = _headers(api_key),
            timeout = _TIMEOUT,
        )
        if resp.status_code in (200, 201):
            return resp.json().get("profile", {}).get("_id", "") or None
        if resp.status_code == 409:
            existing_id = (resp.json().get("details") or {}).get("existingProfileId", "")
            if existing_id:
                logger.info("create_profile: name conflict for %s — reusing existing profile %s", name, existing_id)
                return existing_id
        logger.error("create_profile failed: %d — %s", resp.status_code, resp.text[:400])
    except Exception as exc:
        logger.error("create_profile: %s", exc)
    return None


def get_connect_url(api_key: str, platform: str, profile_id: str, redirect_url: str) -> Optional[str]:
    """
    Return an OAuth connect URL scoped to this profile for the given platform
    (e.g. "linkedin", "twitter", "instagram"). The client opens this URL,
    logs into the platform directly, and authorizes access. Zernio redirects
    back to redirect_url when done.
    """
    try:
        resp = requests.get(
            f"{_BASE_URL}/connect/{platform}",
            params  = {"profileId": profile_id, "redirectUrl": redirect_url},
            headers = _headers(api_key),
            timeout = _TIMEOUT,
        )
        if resp.status_code == 200:
            return resp.json().get("authUrl", "") or None
        logger.error("get_connect_url(%s) failed: %d — %s", platform, resp.status_code, resp.text[:400])
    except Exception as exc:
        logger.error("get_connect_url(%s): %s", platform, exc)
    return None


def list_connected_accounts(api_key: str, profile_id: str) -> Optional[List[dict]]:
    """
    Every connected+active account under this profile, on any platform, in one
    request. Returns None (not []) when the lookup failed, so a caller can
    tell "nothing connected" from "couldn't check".
    """
    try:
        resp = requests.get(
            f"{_BASE_URL}/accounts",
            params  = {"profileId": profile_id, "status": "connected"},
            headers = _headers(api_key),
            timeout = _TIMEOUT,
        )
        if resp.status_code == 200:
            return [
                {"account_id": a.get("_id", ""), "platform": a.get("platform", ""), "username": a.get("username", "")}
                for a in resp.json().get("accounts", [])
                if a.get("isActive")
            ]
        logger.warning("list_connected_accounts: HTTP %d — %s", resp.status_code, resp.text[:300])
    except Exception as exc:
        logger.error("list_connected_accounts: %s", exc)
    return None


def disconnect_account(api_key: str, account_id: str) -> bool:
    """
    Disconnect one social account on Zernio's side. A 404 means it is already
    gone, which is the outcome the caller wanted.
    """
    try:
        resp = requests.delete(
            f"{_BASE_URL}/accounts/{quote(account_id, safe='')}",
            headers = _headers(api_key),
            timeout = _TIMEOUT,
        )
        if resp.status_code in (200, 204, 404):
            return True
        logger.error("disconnect_account: HTTP %d — %s", resp.status_code, resp.text[:300])
    except Exception as exc:
        logger.error("disconnect_account: %s", exc)
    return False


def list_organizations(api_key: str, account_id: str) -> List[dict]:
    """Return the LinkedIn company pages this connected account administers."""
    try:
        resp = requests.get(
            f"{_BASE_URL}/accounts/{account_id}/linkedin-organizations",
            headers = _headers(api_key),
            timeout = _TIMEOUT,
        )
        if resp.status_code == 200:
            data = resp.json()
            orgs = data.get("organizations", data if isinstance(data, list) else [])
            return [
                {"urn": o.get("organizationUrn", o.get("urn", "")), "name": o.get("name", "")}
                for o in orgs
            ]
        logger.warning("list_organizations: HTTP %d — %s", resp.status_code, resp.text[:300])
    except Exception as exc:
        logger.error("list_organizations: %s", exc)
    return []


# ── Media upload (presigned-URL flow) ─────────────────────────────────────────

def upload_media(api_key: str, file_bytes: bytes, filename: str, content_type: str) -> Optional[str]:
    """
    Upload a file (e.g. a rendered carousel PDF) via Zernio's presigned-URL
    flow: request a presigned PUT URL, upload the bytes there, then return the
    stable public URL to reference in a post's mediaItems.

    Returns the public URL, or None on failure.
    """
    try:
        presign = requests.post(
            f"{_BASE_URL}/media/presign",
            json    = {"filename": filename, "contentType": content_type},
            headers = _headers(api_key),
            timeout = _TIMEOUT,
        )
        if presign.status_code != 200:
            logger.error("upload_media: presign failed %d — %s", presign.status_code, presign.text[:300])
            return None
        data = presign.json()
        upload_url = data.get("uploadUrl", "")
        public_url = data.get("publicUrl", "")
        if not upload_url or not public_url:
            logger.error("upload_media: presign response missing uploadUrl/publicUrl: %s", data)
            return None

        put_resp = requests.put(
            upload_url,
            data    = file_bytes,
            headers = {"Content-Type": content_type},
            timeout = 60,
        )
        if put_resp.status_code not in (200, 201):
            logger.error("upload_media: PUT failed %d — %s", put_resp.status_code, put_resp.text[:300])
            return None
        return public_url
    except Exception as exc:
        logger.error("upload_media: %s", exc)
        return None


# ── Publishing ────────────────────────────────────────────────────────────────

def publish_post(
    api_key:            str,
    platform:           str,
    account_id:         str,
    post_text:          str,
    organization_urn:   str = "",
    document_url:       str = "",
    document_title:     str = "",
    image_url:          str = "",
    cta_type:            str = "",
) -> dict:
    """
    Publish post_text to a connected account on the given platform.

    organization_urn/document_url/document_title are LinkedIn-specific (company
    page + swipeable carousel attachment). image_url attaches a single image —
    required for Instagram (text-only posts aren't allowed there), optional
    elsewhere. cta_type is Google Business Profile-specific — one of
    LEARN_MORE/CALL/BOOK/ORDER_ONLINE/SIGN_UP, the fixed button Google shows
    on the post; ignored for every other platform.

    Returns {"success": True, "post_id": ...} or {"success": False, "error": ...}.
    """
    post_text = (post_text or "").strip()
    if not post_text:
        return {"success": False, "error": "post_text is empty."}

    platform_entry: dict = {"platform": platform, "accountId": account_id}
    platform_data: dict = {}
    if organization_urn:
        platform_data["organizationUrn"] = organization_urn
    if document_url:
        platform_data["documentTitle"] = document_title or "Read more"
    if cta_type:
        platform_data["callToAction"] = {"actionType": cta_type}
    if platform_data:
        platform_entry["platformSpecificData"] = platform_data

    body: dict = {
        "content":    post_text[:_MAX_POST_CHARS],
        "publishNow": True,   # without this, Zernio silently saves a draft instead
        "platforms":  [platform_entry],
    }
    if document_url:
        body["mediaItems"] = [{"type": "document", "url": document_url}]
    elif image_url:
        body["mediaItems"] = [{"type": "image", "url": image_url}]

    try:
        resp = requests.post(
            f"{_BASE_URL}/posts",
            json    = body,
            headers = _headers(api_key),
            timeout = 30,
        )
        if resp.status_code in (200, 201):
            data = resp.json()
            post = data.get("post", data)  # response nests the post under "post"
            return {"success": True, "post_id": post.get("_id", "")}
        logger.error("publish_post(%s) failed: %d — %s", platform, resp.status_code, resp.text[:400])
        return {"success": False, "error": resp.text[:400] or f"HTTP {resp.status_code}"}
    except Exception as exc:
        logger.error("publish_post(%s): %s", platform, exc)
        return {"success": False, "error": str(exc)}


def publish_to_linkedin(
    api_key:            str,
    account_id:         str,
    organization_urn:   str,
    post_text:          str,
    document_url:       str = "",
    document_title:     str = "",
    image_url:          str = "",
) -> dict:
    """Backward-compatible LinkedIn-only wrapper around publish_post()."""
    return publish_post(
        api_key, "linkedin", account_id, post_text,
        organization_urn=organization_urn, document_url=document_url, document_title=document_title,
        image_url=image_url,
    )


# ── Ads API (docs.zernio.com/ads) ───────────────────────────────────────────
# Unified across platform values: metaads, linkedinads, googleads, tiktokads,
# pinterestads, xads — same JSON shape for all. v1 only exercises metaads and
# linkedinads (see ads_agent_service.py / ad_campaigns_db.py).

def create_ad(
    api_key:      str,
    platform:     str,
    account_id:   str,
    ad_account_id: str,
    name:         str,
    goal:         str,
    budget:       dict,      # {"amount": number, "type": "daily"}
    schedule:     dict,      # {"startDate": "YYYY-MM-DD", "endDate": "YYYY-MM-DD"}
    creative:     dict,      # {"headline", "body", "imageUrl", "callToAction"?, "landingPageUrl"}
    targeting:    dict,
) -> dict:
    """
    Launch a paid ad campaign — real money, unlike publish_post(). Callers
    must have already gotten explicit human approval (see main.py's webhook
    APPROVE AD handling) and re-validated budget against the client's
    max_ad_budget_daily ceiling before calling this.

    Returns {"success": True, "ad_id": ...} or {"success": False, "error": ...}.
    """
    body: dict = {
        "platform":    platform,
        "accountId":   account_id,
        "adAccountId": ad_account_id,
        "name":        name,
        "goal":        goal,
        "budget":      budget,
        "schedule":    schedule,
        "creative":    creative,
        "targeting":   targeting,
    }
    try:
        resp = requests.post(
            f"{_BASE_URL}/ads/create",
            json    = body,
            headers = _headers(api_key),
            timeout = 30,
        )
        if resp.status_code in (200, 201):
            data = resp.json()
            ad = data.get("ad", data)  # defensively unwrap in case it's nested like publish_post()'s "post"
            ad_id = ad.get("_id") or ad.get("id") or ad.get("adId") or ""
            return {"success": True, "ad_id": ad_id}
        logger.error("create_ad(%s) failed: %d — %s", platform, resp.status_code, resp.text[:400])
        return {"success": False, "error": resp.text[:400] or f"HTTP {resp.status_code}"}
    except Exception as exc:
        logger.error("create_ad(%s): %s", platform, exc)
        return {"success": False, "error": str(exc)}


def list_ads(
    api_key:      str,
    profile_id:   str = "",
    platform:     str = "",
    status:       str = "",
    from_date:    str = "",
    to_date:      str = "",
    limit:        int = 50,
) -> List[dict]:
    """Fetch ads with cached performance metrics (spend, impressions, clicks, ROAS, ...)."""
    params: dict = {"limit": limit}
    if profile_id: params["profileId"] = profile_id
    if platform:   params["platform"] = platform
    if status:     params["status"] = status
    if from_date:  params["fromDate"] = from_date
    if to_date:    params["toDate"] = to_date
    try:
        resp = requests.get(
            f"{_BASE_URL}/ads",
            params  = params,
            headers = _headers(api_key),
            timeout = _TIMEOUT,
        )
        if resp.status_code == 200:
            return resp.json().get("ads", [])
        logger.warning("list_ads: HTTP %d — %s", resp.status_code, resp.text[:300])
    except Exception as exc:
        logger.error("list_ads: %s", exc)


# ── Reviews API (docs.zernio.com/reviews) ───────────────────────────────────
# Unified inbox across Facebook Pages and Google Business Profile.

def list_reviews(
    api_key:      str,
    profile_id:   str,
    platform:     str = "googlebusiness",
    account_id:   str = "",
    has_reply:    Optional[bool] = None,
    limit:        int = 25,
    cursor:       str = "",
) -> dict:
    """
    List reviews from the unified inbox. Returns
    {"reviews": [...], "has_more": bool, "next_cursor": str} — each review
    dict has id/platform/rating/text/created/hasReply/reply. Never raises;
    returns an empty result on any failure so a poll loop can just skip it.
    """
    params: dict = {"profileId": profile_id, "platform": platform, "limit": limit}
    if account_id:
        params["accountId"] = account_id
    if has_reply is not None:
        params["hasReply"] = str(has_reply).lower()
    if cursor:
        params["cursor"] = cursor
    try:
        resp = requests.get(
            f"{_BASE_URL}/inbox/reviews",
            params  = params,
            headers = _headers(api_key),
            timeout = _TIMEOUT,
        )
        if resp.status_code == 200:
            data = resp.json()
            pagination = data.get("pagination") or {}
            return {
                "reviews":     data.get("data", []),
                "has_more":    bool(pagination.get("hasMore")),
                "next_cursor": pagination.get("nextCursor", ""),
            }
        logger.error("list_reviews: HTTP %d — %s", resp.status_code, resp.text[:400])
    except Exception as exc:
        logger.error("list_reviews: %s", exc)
    return {"reviews": [], "has_more": False, "next_cursor": ""}


def get_location_details(api_key: str, account_id: str) -> Optional[dict]:
    """
    Fetch the connected Google Business Profile location's full listing —
    description, categories, phone, website, hours, and (nested under
    "location") placeId/reviewUrl/mapsUri/isVerified. Only ever callable for
    an account the client has already connected (see gbp_listing_routes.py);
    unlike the reviews inbox there's no "unauthenticated by name" variant —
    Google's GBP management API only exposes a listing to its verified
    owner. Returns the raw parsed response, or None on failure.
    """
    try:
        resp = requests.get(
            f"{_BASE_URL}/accounts/{account_id}/gmb-location-details",
            headers=_headers(api_key),
            timeout=_TIMEOUT,
        )
        if resp.status_code == 200:
            return resp.json()
        logger.error("get_location_details: HTTP %d — %s", resp.status_code, resp.text[:400])
    except Exception as exc:
        logger.error("get_location_details: %s", exc)
    return None


def update_location_details(api_key: str, account_id: str, fields: dict) -> dict:
    """
    Update one or more top-level fields on the connected GBP listing (e.g.
    {"profile": {"description": "..."}}) — the dict's keys double as the
    required updateMask, so only ever pass the fields actually being
    changed. Returns {"success": True} or {"success": False, "error": ...}.
    """
    if not fields:
        return {"success": False, "error": "No fields to update."}
    body = dict(fields)
    body["updateMask"] = ",".join(fields.keys())
    try:
        resp = requests.put(
            f"{_BASE_URL}/accounts/{account_id}/gmb-location-details",
            json    = body,
            headers = _headers(api_key),
            timeout = _TIMEOUT,
        )
        if resp.status_code == 200:
            return {"success": True}
        logger.error("update_location_details: HTTP %d — %s", resp.status_code, resp.text[:400])
        return {"success": False, "error": resp.text[:400] or f"HTTP {resp.status_code}"}
    except Exception as exc:
        logger.error("update_location_details: %s", exc)
        return {"success": False, "error": str(exc)}


def reply_to_review(api_key: str, review_id: str, account_id: str, message: str) -> dict:
    """
    Post a reply to a review (Google Business Profile or Facebook Page).
    review_id is URL-encoded here since GBP review ids are themselves full
    resource paths (accounts/.../locations/.../reviews/...) containing
    slashes. Returns {"success": True, "reply_id": ...} or
    {"success": False, "error": ...}.
    """
    try:
        resp = requests.post(
            f"{_BASE_URL}/inbox/reviews/{quote(review_id, safe='')}/reply",
            json    = {"accountId": account_id, "message": message[:4000]},
            headers = _headers(api_key),
            timeout = _TIMEOUT,
        )
        if resp.status_code in (200, 201):
            reply = resp.json().get("reply", {})
            return {"success": True, "reply_id": reply.get("id", "")}
        logger.error("reply_to_review: HTTP %d — %s", resp.status_code, resp.text[:400])
        return {"success": False, "error": resp.text[:400] or f"HTTP {resp.status_code}"}
    except Exception as exc:
        logger.error("reply_to_review: %s", exc)
        return {"success": False, "error": str(exc)}
    return []
