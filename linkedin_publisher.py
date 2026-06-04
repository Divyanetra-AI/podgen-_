"""
LinkedIn Publisher — posts text to LinkedIn via the UGC Posts API v2.

No imports from main.py, routes, or DB helpers.
Uses the `requests` library (already in requirements.txt).
"""
from __future__ import annotations

import logging
from typing import Optional

import requests

logger = logging.getLogger("contentai.linkedin_publisher")

# /v2/me is the LEGACY endpoint — it ignores LinkedIn-Version and requires the
# deprecated r_liteprofile scope, returning 403 "me.GET.NO_VERSION".
# The versioned REST API lives under /rest/ (not /v2/).  Sending
# LinkedIn-Version: 202401 to /rest/me is what w_member_social actually grants.
_ME_URL       = "https://api.linkedin.com/rest/me"
_LI_VERSION = "202605"        # LinkedIn REST API version — format YYYYMM (NOT YYYYMMDD). Latest: May 2026.

_UGCPOSTS_URL = "https://api.linkedin.com/v2/ugcPosts"

_TIMEOUT_PROFILE = 15   # seconds
_TIMEOUT_POST    = 30   # seconds
_MAX_POST_CHARS  = 3000  # LinkedIn character limit for post text


# ── Member URN ────────────────────────────────────────────────────────────────

def get_member_urn(access_token: str) -> Optional[str]:
    """
    Resolve the member's person URN via GET /v2/me with the LinkedIn-Version header.

    The LinkedIn-Version header is required — calling the unversioned endpoint
    hits the legacy path that requires r_liteprofile (deprecated, returns 403).
    The versioned endpoint is accessible to apps with the Share on LinkedIn
    product (w_member_social scope) and returns {"id": "<member_id>", ...}.

    Returns 'urn:li:person:XXXXX' on success, or None on failure.
    """
    # ── DEBUG: trace every step so failures are visible in server stdout ─────
    print(f"[LinkedIn] get_member_urn called — token prefix: {access_token[:10]!r}")
    print(f"[LinkedIn] GET {_ME_URL}  LinkedIn-Version: {_LI_VERSION}")
    logger.info("get_member_urn: GET %s  version=%s", _ME_URL, _LI_VERSION)

    try:
        resp = requests.get(
            _ME_URL,
            headers={
                "Authorization":             f"Bearer {access_token}",
                "LinkedIn-Version":          _LI_VERSION,
                "X-Restli-Protocol-Version": "2.0.0",
            },
            timeout=_TIMEOUT_PROFILE,
        )
        print(f"[LinkedIn] /rest/me response: HTTP {resp.status_code}")
        print(f"[LinkedIn] /rest/me body: {resp.text[:600]}")
        logger.info("get_member_urn: HTTP %d — %s", resp.status_code, resp.text[:600])

        if resp.status_code == 200:
            data      = resp.json()
            print(f"[LinkedIn] /rest/me parsed JSON: {data}")
            member_id = data.get("id", "")
            print(f"[LinkedIn] extracted member_id: {member_id!r}")
            if member_id:
                urn = f"urn:li:person:{member_id}"
                print(f"[LinkedIn] get_member_urn returning URN: {urn!r}")
                logger.info("get_member_urn: URN resolved: %s", urn)
                return urn
            # 200 OK but no "id" key — log full body so we can see what fields exist
            print(f"[LinkedIn] ERROR: 200 OK but 'id' field missing. Full response: {data}")
            logger.warning("get_member_urn: 'id' missing in response: %s", data)
            print("[LinkedIn] get_member_urn returning: None (id field absent)")
            return None

        # Non-200 — already printed body above; return None
        print(f"[LinkedIn] get_member_urn returning: None (HTTP {resp.status_code})")
        logger.warning("get_member_urn: HTTP %d — %s", resp.status_code, resp.text[:300])
        return None

    except Exception as exc:
        print(f"[LinkedIn] get_member_urn EXCEPTION: {exc!r}")
        logger.error("get_member_urn: %s", exc)
        print("[LinkedIn] get_member_urn returning: None (exception)")
        return None


# ── Publishing ────────────────────────────────────────────────────────────────

def publish_to_linkedin(
    access_token: str,
    person_urn:   str,
    post_text:    str,
) -> dict:
    """
    Create a public text post on LinkedIn via the UGC Posts API.

    Returns:
        {"success": True,  "post_id": "...", "post_url": "..."}
        {"success": False, "error": "..."}
    """
    post_text = (post_text or "").strip()
    if not post_text:
        return {"success": False, "error": "post_text is empty."}
    if not person_urn or not person_urn.startswith("urn:li:"):
        return {"success": False, "error": f"Invalid person_urn: {person_urn!r}"}

    payload = {
        "author":         person_urn,
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {
                    "text": post_text[:_MAX_POST_CHARS],
                },
                "shareMediaCategory": "NONE",
            }
        },
        "visibility": {
            "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"
        },
    }

    headers = {
        "Authorization":                 f"Bearer {access_token}",
        "Content-Type":                  "application/json",
        "X-Restli-Protocol-Version":     "2.0.0",
    }

    print(f"[LinkedIn Publish] posting — author: {person_urn}, chars: {len(post_text)}")
    logger.info("LinkedIn publish — author: %s, chars: %d", person_urn, len(post_text))

    try:
        resp = requests.post(
            _UGCPOSTS_URL,
            json    = payload,
            headers = headers,
            timeout = _TIMEOUT_POST,
        )

        if resp.status_code in (200, 201):
            # LinkedIn returns the new post URN in X-RestLi-Id or response body
            post_id = (
                resp.headers.get("X-RestLi-Id", "")
                or (resp.json().get("id", "") if resp.text else "")
            )
            print(f"[LinkedIn Publish] success — post_id: {post_id!r}")
            logger.info("LinkedIn post created: %s", post_id)
            return {
                "success":  True,
                "post_id":  post_id,
                "post_url": "https://www.linkedin.com/feed/",
            }

        error_body = resp.text[:600] if resp.text else "(empty response)"
        print(f"[LinkedIn Publish] failed: HTTP {resp.status_code} — {error_body}")
        logger.error("LinkedIn publish failed: %d — %s", resp.status_code, error_body)
        return {
            "success": False,
            "error":   f"LinkedIn API returned {resp.status_code}: {error_body}",
            "status_code": resp.status_code,
        }

    except requests.Timeout:
        msg = "LinkedIn API request timed out."
        logger.error("publish_to_linkedin: timeout")
        return {"success": False, "error": msg}
    except Exception as exc:
        logger.error("publish_to_linkedin: %s", exc)
        return {"success": False, "error": str(exc)}
