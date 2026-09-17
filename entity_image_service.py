"""
Entity Image Service — fetches real reference photos relevant to a topic,
so generated images can be composed from real references instead of an
invented abstract graphic.

Two complementary sources, both real Wikimedia properties (clear, checkable
licensing — matters since a subject can be an identifiable public figure or
a trademarked logo; Clearbit's logo API was tried and no longer resolves at
all, so it's not used here):
  - extract_topic_entities() + fetch_reference_images()'s entity pass:
    when a topic names a specific, well-known real person/company (e.g.
    "Tesla's Q3 earnings, Elon Musk announced"), precise per-title Wikipedia
    lookups get their exact photo/logo. High confidence when it hits.
  - generate_reference_queries() + search_commons_image(): for every topic
    (most name no well-known entity), a few concrete, physically-
    photographable scene descriptions get searched against Wikimedia
    Commons to top up the reference set with real, generically-relevant
    photos (e.g. a topic about on-prem banking infra gets a real data-
    center photo). Confirmed by hand that CONCRETE phrasing ("person
    writing notes at a desk") reliably returns usable photos, while
    ABSTRACT phrasing ("clock time management workspace") returns mostly
    irrelevant PDFs — so query phrasing is constrained accordingly, and
    results are filtered to actual raster image files before use.

fetch_reference_images() combines both, entity results first, topped up to
_MAX_REFERENCE_IMAGES total. It always returns cleanly — an empty list on
total failure — so callers can fall back to the existing abstract-graphic
path unchanged; that fallback still matters even with the generic-search
top-up, since Commons search can legitimately come up empty.

Isolated module: no imports from main.py, routes, or DB helpers — same
pattern as ai_research_service.py / social_image_generator.py.
"""
from __future__ import annotations

import json
import logging
import random
import re
import time
from typing import Optional

import google.generativeai as genai
import requests

logger = logging.getLogger("contentai.entity_image_service")

_UA = {"User-Agent": "NetraSocial-entity-image/1.0"}
_MAX_PEOPLE = 2
_MAX_COMPANIES = 2
_MAX_REFERENCE_IMAGES = 4

_CONTENT_TYPE_EXT = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}


def extract_topic_entities(
    gemini_api_key: str,
    topic: str,
    snippet: str = "",
    gemini_model: str = "gemini-3.6-flash",
) -> dict:
    """
    Identify the real, well-known people/companies a topic is actually
    about, if any. Returns {"people": [...], "companies": [...]}, each item
    {"name": str, "wikipedia_title": str}. Empty lists when the topic names
    no well-known real entity (the common case) or on any failure — never
    raises.
    """
    empty = {"people": [], "companies": []}
    topic = (topic or "").strip()
    if not topic:
        return empty

    try:
        genai.configure(api_key=gemini_api_key)
        model = genai.GenerativeModel(gemini_model)
        prompt = f"""Does this topic center on a specific, well-known, real-world person and/or company (e.g. a named public figure, a named notable company) — as opposed to a generic industry topic with no single named real subject?

Topic: {topic}
{f"Additional context: {snippet[:280]}" if snippet else ""}

If NO specific well-known real person or company is named, return exactly:
{{"people": [], "companies": []}}

If YES, return ONLY valid JSON, no markdown fences, in this exact shape:
{{
  "people": [{{"name": "Full Name", "wikipedia_title": "Exact Wikipedia article title"}}],
  "companies": [{{"name": "Company Name", "wikipedia_title": "Exact Wikipedia article title (the legal-entity page, not a bare disambiguation title)"}}]
}}
Include at most {_MAX_PEOPLE} people and at most {_MAX_COMPANIES} companies — only the ones truly central to this topic. Only include entities you are confident are real, notable, and have a real Wikipedia article — never invent or guess a plausible-sounding one."""

        response = model.generate_content(prompt)
        raw = (response.text or "").strip()
        raw = re.sub(r"^```(json)?|```$", "", raw, flags=re.MULTILINE).strip()
        data = json.loads(raw)
        people = (data.get("people") or [])[:_MAX_PEOPLE]
        companies = (data.get("companies") or [])[:_MAX_COMPANIES]
        return {"people": people, "companies": companies}
    except Exception as exc:
        logger.warning("extract_topic_entities failed for %r: %s", topic[:80], exc)
        return empty


def generate_reference_queries(
    gemini_api_key: str,
    topic: str,
    snippet: str = "",
    gemini_model: str = "gemini-3.6-flash",
) -> "list[str]":
    """
    Produce 3-4 short, CONCRETE, physically-photographable scene/object
    search queries relevant to this topic — the kind of phrase a stock-
    photo search would actually return real photos for (confirmed by hand:
    "person writing notes at a desk" works, "clock time management
    workspace" does not — returns only irrelevant PDFs). Returns [] on
    empty topic or any failure — never raises.
    """
    topic = (topic or "").strip()
    if not topic:
        return []

    try:
        genai.configure(api_key=gemini_api_key)
        model = genai.GenerativeModel(gemini_model)
        prompt = f"""Suggest 3-4 short search queries for real stock-photo-style reference images relevant to this topic.

Topic: {topic}
{f"Additional context: {snippet[:280]}" if snippet else ""}

CRITICAL: each query must describe a CONCRETE, physically-photographable real-world scene or object — the kind of thing a stock-photo library actually has real photos of (e.g. "person reviewing documents at a desk", "server room with server racks", "team meeting around a table"). Do NOT use abstract or conceptual phrases (e.g. "time management", "digital transformation", "financial growth") — those return no usable real photos.

Return ONLY a JSON array of 3-4 short strings, no markdown fences, no other text. Example: ["a bank server room with server racks", "a person reviewing documents at a desk"]"""

        response = model.generate_content(prompt)
        raw = (response.text or "").strip()
        raw = re.sub(r"^```(json)?|```$", "", raw, flags=re.MULTILINE).strip()
        queries = json.loads(raw)
        if not isinstance(queries, list):
            return []
        return [str(q).strip()[:100] for q in queries if str(q).strip()][:4]
    except Exception as exc:
        logger.warning("generate_reference_queries failed for %r: %s", topic[:80], exc)
        return []


_COMMONS_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")

# Pre-vetted by hand (each confirmed to return a real, on-theme photo) —
# broad enough to have large, well-tagged Commons result pools regardless
# of the specific topic, used only as a last resort when topic-specific
# search finds nothing at all.
_BROAD_FALLBACK_QUERIES = [
    "modern office interior",
    "business meeting around table",
    "person using laptop at desk",
    "server room with server racks",
    "business handshake",
    "stack of documents on desk",
]


def search_commons_image(query: str) -> "Optional[tuple[bytes, str]]":
    """
    Search Wikimedia Commons for one real photo matching `query`. Filters
    out non-raster hits (PDFs, SVGs, etc. — the exact junk that abstract
    queries return) before ever trying to use one. Returns None on no
    usable hit or any failure — never raises.
    """
    query = (query or "").strip()
    if not query:
        return None
    try:
        resp = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query", "list": "search", "srsearch": query,
                "srnamespace": 6, "format": "json", "srlimit": 5,
            },
            timeout=10, headers=_UA,
        )
        resp.raise_for_status()
        hits = resp.json().get("query", {}).get("search", [])
        title = next(
            (h["title"] for h in hits if h.get("title", "").lower().endswith(_COMMONS_IMAGE_EXTS)),
            None,
        )
        if not title:
            return None

        # Requesting the raw original (iiprop=url without iiurlwidth) hits
        # Wikimedia's abuse-throttle almost immediately — confirmed by hand,
        # its own error message says to use a listed thumbnail size instead.
        # 1024px is plenty for images.edit()'s reference input and rides the
        # much more lenient, CDN-cached thumbnail path.
        info_resp = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query", "titles": title, "prop": "imageinfo",
                "iiprop": "url", "iiurlwidth": 1024, "format": "json",
            },
            timeout=10, headers=_UA,
        )
        info_resp.raise_for_status()
        pages = info_resp.json().get("query", {}).get("pages", {})
        page = next(iter(pages.values()), {})
        imageinfo = page.get("imageinfo") or []
        img_url = (imageinfo[0].get("thumburl") or imageinfo[0].get("url")) if imageinfo else None
        return _download(img_url) if img_url else None
    except Exception as exc:
        logger.warning("search_commons_image failed for %r: %s", query[:80], exc)
        return None


def _download(url: str) -> "Optional[tuple[bytes, str]]":
    # One short retry on 429 — confirmed happening in practice against
    # upload.wikimedia.org under moderate request volume, not just a
    # theoretical edge case.
    for attempt in range(2):
        resp = requests.get(url, timeout=15, headers=_UA)
        if resp.status_code == 429 and attempt == 0:
            time.sleep(2)
            continue
        resp.raise_for_status()
        ct = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
        ext = _CONTENT_TYPE_EXT.get(ct)
        if not ext:
            return None  # SVG or unrecognized type — images.edit() needs a raster image
        return resp.content, ct
    return None


def _fetch_person_image(title: str) -> "Optional[tuple[bytes, str]]":
    resp = requests.get(
        f"https://en.wikipedia.org/api/rest_v1/page/summary/{requests.utils.quote(title)}",
        timeout=10, headers=_UA,
    )
    resp.raise_for_status()
    j = resp.json()
    # Thumbnail only, deliberately no fallback to originalimage.source — full
    # originals are what triggers Wikimedia's throttle (see search_commons_image).
    img_url = (j.get("thumbnail") or {}).get("source")
    return _download(img_url) if img_url else None


def _fetch_company_image(title: str) -> "Optional[tuple[bytes, str]]":
    # action=query&prop=pageimages renders even an SVG logo down to a real
    # PNG thumbnail server-side — unlike the REST summary endpoint, which
    # hands back the raw (unusable-here) SVG source URL directly.
    resp = requests.get(
        "https://en.wikipedia.org/w/api.php",
        params={
            "action": "query", "titles": title, "prop": "pageimages",
            "pithumbsize": 400, "format": "json",
        },
        timeout=10, headers=_UA,
    )
    resp.raise_for_status()
    pages = resp.json().get("query", {}).get("pages", {})
    page = next(iter(pages.values()), {})
    img_url = (page.get("thumbnail") or {}).get("source")
    return _download(img_url) if img_url else None


def fetch_reference_images(
    entities: dict,
    gemini_api_key: str = "",
    topic: str = "",
    snippet: str = "",
    gemini_model: str = "gemini-3.6-flash",
) -> "list[tuple[bytes, str]]":
    """
    Fetch real reference images: entities (from extract_topic_entities())
    first — precise per-title Wikipedia lookups, high confidence when they
    hit — then, if there's still room, top up to _MAX_REFERENCE_IMAGES
    using generate_reference_queries() + search_commons_image() against
    `topic`/`snippet` (skipped if gemini_api_key/topic aren't supplied, so
    existing entity-only callers are unaffected). Returns a list of
    (bytes, content_type) pairs — [] if nothing usable was found anywhere.
    Never raises.
    """
    out: list[tuple[bytes, str]] = []

    for person in (entities or {}).get("people", []):
        if len(out) >= _MAX_REFERENCE_IMAGES:
            break
        title = person.get("wikipedia_title") or person.get("name") or ""
        if not title:
            continue
        try:
            img = _fetch_person_image(title)
            if img:
                out.append(img)
            else:
                logger.info("fetch_reference_images: no usable image for person %r", title)
        except Exception as exc:
            logger.warning("fetch_reference_images: person %r failed: %s", title, exc)

    for company in (entities or {}).get("companies", []):
        if len(out) >= _MAX_REFERENCE_IMAGES:
            break
        title = company.get("wikipedia_title") or company.get("name") or ""
        if not title:
            continue
        try:
            img = _fetch_company_image(title)
            if img:
                out.append(img)
            else:
                logger.info("fetch_reference_images: no usable image for company %r", title)
        except Exception as exc:
            logger.warning("fetch_reference_images: company %r failed: %s", title, exc)

    if len(out) < _MAX_REFERENCE_IMAGES and gemini_api_key and topic:
        queries = generate_reference_queries(gemini_api_key, topic, snippet, gemini_model)
        for i, query in enumerate(queries):
            if len(out) >= _MAX_REFERENCE_IMAGES:
                break
            if i > 0:
                time.sleep(0.5)  # a real post does 3-4 of these back to back — space them out
            img = search_commons_image(query)
            if img:
                out.append(img)
            else:
                logger.info("fetch_reference_images: no usable image for query %r", query)

    # Last resort: if the topic-specific queries above found nothing at all,
    # try a small set of pre-vetted, high-reliability generic B2B/office
    # categories instead of leaving the caller with zero real photos.
    # Commons' keyword search is inherently hit-or-miss on specific,
    # compound phrasing (confirmed by hand — several well-formed specific
    # queries in a row can all miss), but these broad categories reliably
    # have large, well-tagged result pools. Generic rather than on-topic,
    # but a real photo beats no real photo — gated on len(out) == 0 so it
    # never dilutes an already-successful, on-topic result set.
    if len(out) == 0:
        for i, query in enumerate(random.sample(_BROAD_FALLBACK_QUERIES, len(_BROAD_FALLBACK_QUERIES))):
            if len(out) >= 2:
                break
            if i > 0:
                time.sleep(0.5)
            img = search_commons_image(query)
            if img:
                out.append(img)
            else:
                logger.info("fetch_reference_images: broad fallback query %r missed too", query)

    return out
