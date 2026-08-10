"""
Web utilities shared across whatsapp_workflow_routes.py, business_routes.py,
and scheduler_service.py.

Extracted from whatsapp_workflow_routes.py so business_routes.py (onboarding)
and scheduler_service.py (automated runs) can reuse the same URL-scraping and
phone-normalisation logic without importing a routes module from another
routes module or from a non-route background service.

No imports from main.py, DB helpers, or other route files.
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup
from fastapi import HTTPException

_URL_LIKE_RE = re.compile(r'^(https?://)|^[\w-]+\.[a-z]{2,}(/|$)', re.IGNORECASE)


def _normalize_phone(raw: str) -> str:
    """
    Return phone in +NNNNNNNNNN format for DB storage and webhook lookup.
    Strips whatsapp: prefix; adds + if absent.
    _normalize_wa() (twilio_utils.py, for sending) is the complement — it
    adds the whatsapp: prefix back.
    """
    n = raw.strip().replace(" ", "").replace("-", "").replace("whatsapp:", "")
    if not n.startswith("+"):
        # A bare 10-digit Indian mobile number (no country code) is the most
        # common real input mistake — naively prepending "+" turns e.g.
        # "9835854484" into "+9835854484", which Twilio's E.164 parsing reads
        # as country code 98 (Iran) + the rest, not +91 (India), and gets
        # rejected outright (error 21408: disallowed country). Default bare
        # 10-digit numbers starting 6-9 to +91 rather than a raw "+" prepend.
        if len(n) == 10 and n[0] in "6789":
            n = "+91" + n
        else:
            n = "+" + n
    return n


def _clean_brand_name(configured: str, scraped_title: str, url: str) -> str:
    """
    Prefer a real brand name over a raw URL for content-generation prompts.
    If the configured site-name is a URL (e.g. "https://divyanetraai.com/"),
    it leaks verbatim into the model's output ("...for https://divyanetraai.com/.")
    since prompts reference it as "Brand: {website_name}". Prefer the scraped
    page title, then a titleised domain, over a raw URL string.
    """
    configured = (configured or "").strip()
    if configured and not _URL_LIKE_RE.match(configured):
        return configured

    scraped_title = (scraped_title or "").strip()
    if scraped_title:
        return scraped_title

    domain = re.sub(r'^https?://', '', url or '').split('/')[0]
    domain = re.sub(r'^www\.', '', domain).split('.')[0]
    return domain.replace('-', ' ').title() or "the website"


def _scrape_url(url: str) -> dict:
    """
    Fetch and parse a URL. Returns {title, headings, body_text, summary}.
    Raises HTTPException(422) if the URL cannot be fetched or parsed.
    """
    import requests as _req

    try:
        resp = _req.get(
            url, timeout=15,
            headers={"User-Agent": "ContentAI-Bot/1.0"},
        )
        resp.raise_for_status()
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not fetch URL: {exc}")

    soup = BeautifulSoup(resp.text, "html.parser")

    title = ""
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    if not title:
        h1 = soup.find("h1")
        title = h1.get_text(strip=True) if h1 else ""

    headings = [h.get_text(strip=True) for h in soup.find_all(["h1", "h2", "h3"])[:10]]

    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()
    body_text = " ".join(soup.get_text(separator=" ").split())[:2000]

    return {
        "title":     title,
        "headings":  headings,
        "body_text": body_text,
        "summary":   body_text[:1000],
    }
