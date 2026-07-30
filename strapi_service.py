"""
Strapi Service — publishes generated blog posts and podcasts to the client's
Strapi 5 CMS (divyaNetraAi_cms), matching its exact content-type schema:

  blog-post: title, slug, excerpt, content (HTML), author, readTime,
             coverImage (media id), category (relation id)
  podcast:   title, slug, description, duration,
             audio_file (media id[]), cover_image (media id)

The website (divyaNetraAi_website) renders `content` via
dangerouslySetInnerHTML — it expects HTML, not raw Markdown, so
publish_blog_to_strapi() converts the Gemini-generated Markdown before
sending it.

No imports from main.py, routes, or DB helpers — config read from env,
matching the existing (previously broken) call sites in main.py.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Optional

import markdown as _markdown
import requests

logger = logging.getLogger("contentai.strapi_service")

_STRAPI_URL   = os.getenv("STRAPI_URL", "http://localhost:1337").rstrip("/")
_STRAPI_TOKEN = os.getenv("STRAPI_API_TOKEN", "")

# STRAPI_URL has shown up in the wild set to a bare placeholder like "unused"
# rather than left empty — requests then raises a raw MissingSchema error
# ("Invalid URL 'unused/api/blog-posts': No scheme supplied...") that was
# leaking verbatim into a client-facing WhatsApp publish-results message.
# Treat anything without a real scheme as "not configured" up front instead.
_STRAPI_CONFIGURED = _STRAPI_URL.startswith(("http://", "https://"))

_TIMEOUT = 30


def _headers(extra: Optional[dict] = None) -> dict:
    headers = {"Authorization": f"Bearer {_STRAPI_TOKEN}"}
    if extra:
        headers.update(extra)
    return headers


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug[:100] or "untitled"


def _estimate_read_time(text: str) -> str:
    words = len((text or "").split())
    minutes = max(1, round(words / 200))
    return f"{minutes} min read"


# ── Media upload ──────────────────────────────────────────────────────────────

def upload_media(file_bytes: bytes, filename: str, mime: str) -> Optional[dict]:
    """
    Upload a file to Strapi's media library.
    Returns {"id": int, "url": str} (url made absolute if Strapi returned a
    relative path), or None on failure.
    """
    try:
        resp = requests.post(
            f"{_STRAPI_URL}/api/upload",
            headers = _headers(),
            files   = {"files": (filename, file_bytes, mime)},
            timeout = _TIMEOUT,
        )
        if resp.status_code in (200, 201):
            data = resp.json()
            if not data:
                return None
            entry = data[0]
            url = entry.get("url", "")
            if url and not url.startswith("http"):
                url = f"{_STRAPI_URL}{url}"
            return {"id": entry.get("id"), "url": url}
        logger.error("upload_media failed: %d — %s", resp.status_code, resp.text[:400])
    except Exception as exc:
        logger.error("upload_media: %s", exc)
    return None


# ── Category resolution ────────────────────────────────────────────────────────

def _get_or_create_category(name: str) -> Optional[int]:
    """Find a blog-category by name, creating it if it doesn't exist yet."""
    name = (name or "").strip()
    if not name:
        return None
    try:
        resp = requests.get(
            f"{_STRAPI_URL}/api/blog-categories",
            headers = _headers(),
            params  = {"filters[name][$eq]": name},
            timeout = _TIMEOUT,
        )
        if resp.status_code == 200:
            data = resp.json().get("data", [])
            if data:
                return data[0]["id"]

        create = requests.post(
            f"{_STRAPI_URL}/api/blog-categories",
            headers = _headers({"Content-Type": "application/json"}),
            json    = {"data": {"name": name, "slug": _slugify(name)}},
            timeout = _TIMEOUT,
        )
        if create.status_code in (200, 201):
            return create.json()["data"]["id"]
        logger.error("_get_or_create_category create failed: %d — %s", create.status_code, create.text[:300])
    except Exception as exc:
        logger.error("_get_or_create_category: %s", exc)
    return None


# ── Read helpers (for internal linking) ───────────────────────────────────────

def list_recent_blog_posts(limit: int = 8) -> list:
    """
    Return [{title, slug}, ...] for the client's most recently published blog
    posts — used by the SEO Writer Agent to suggest genuine internal links
    instead of generic ones. Best-effort: returns [] on any failure.
    """
    try:
        resp = requests.get(
            f"{_STRAPI_URL}/api/blog-posts",
            headers = _headers(),
            params  = {
                "sort":               "publishedAt:desc",
                "pagination[pageSize]": limit,
                "fields[0]":          "title",
                "fields[1]":          "slug",
            },
            timeout = _TIMEOUT,
        )
        if resp.status_code == 200:
            return [
                {"title": p.get("title", ""), "slug": p.get("slug", "")}
                for p in resp.json().get("data", [])
                if p.get("title") and p.get("slug")
            ]
        logger.warning("list_recent_blog_posts: HTTP %d — %s", resp.status_code, resp.text[:300])
    except Exception as exc:
        logger.warning("list_recent_blog_posts: %s", exc)
    return []


# ── Publishing ────────────────────────────────────────────────────────────────

def publish_blog_to_strapi(
    title:          str,
    article_content_md: str,
    excerpt:        str = "",
    author:         str = "",
    slug:           str = "",
    category_name:  str = "",
    cover_bytes:    Optional[bytes] = None,
    cover_mime:     str = "image/png",
    as_draft:       bool = False,
    website_name:   str = "",
) -> dict:
    """
    Create a blog-post entry in Strapi from Gemini-generated Markdown content.

    Returns {"ok": True, "strapi_document_id": ..., "strapi_id": ...} or
    {"ok": False, "error": ...}.
    """
    if not _STRAPI_TOKEN:
        return {"ok": False, "error": "STRAPI_API_TOKEN not configured."}
    if not _STRAPI_CONFIGURED:
        return {"ok": False, "error": "STRAPI_URL not configured."}

    title = (title or "").strip()
    if not title:
        return {"ok": False, "error": "title is required."}

    body = (article_content_md or "").strip()
    if body.startswith("{") and '"seo_title"' in body[:400]:
        # Guards against a generation-layer bug where a JSON-parse failure
        # dumped the raw structured response (not just the article text)
        # into this field — refuse to publish garbage rather than ship it.
        return {"ok": False, "error": "article_content looks like raw JSON, not article text — refusing to publish."}

    content_html = _markdown.markdown(article_content_md or "", extensions=["extra"])

    payload: dict = {
        "title":    title,
        "slug":     slug or _slugify(title),
        "excerpt":  (excerpt or "")[:500],
        "content":  content_html,
        "author":   author or website_name or "DivyaNetra AI",
        "readTime": _estimate_read_time(article_content_md),
    }

    if cover_bytes:
        cover_media = upload_media(cover_bytes, f"{payload['slug']}-cover.png", cover_mime)
        if cover_media:
            payload["coverImage"] = cover_media["id"]

    category_id = _get_or_create_category(category_name) if category_name else None
    if category_id:
        payload["category"] = category_id

    try:
        resp = requests.post(
            f"{_STRAPI_URL}/api/blog-posts",
            headers = _headers({"Content-Type": "application/json"}),
            json    = {"data": payload},
            timeout = _TIMEOUT,
        )
        if resp.status_code in (200, 201):
            entry = resp.json()["data"]
            return {"ok": True, "strapi_document_id": entry.get("documentId"), "strapi_id": entry.get("id")}
        logger.error("publish_blog_to_strapi failed: %d — %s", resp.status_code, resp.text[:400])
        return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:300]}"}
    except Exception as exc:
        logger.error("publish_blog_to_strapi: %s", exc)
        return {"ok": False, "error": str(exc)}


def publish_podcast_to_strapi(
    title:          str,
    description:    str,
    duration:       str,
    audio_bytes:    Optional[bytes] = None,
    audio_mime:     str = "",
    audio_media_id: Optional[int] = None,
    cover_bytes:    Optional[bytes] = None,
    cover_mime:     str = "image/png",
    cover_media_id: Optional[int] = None,
    as_draft:       bool = False,
    website_name:   str = "",
) -> dict:
    """
    Create a podcast entry in Strapi. Matches the call signature already used
    (and previously broken) in main.py's /api/publish/podcast route.

    Pass either audio_bytes (uploads fresh) or audio_media_id (reuses a file
    already uploaded earlier — e.g. the WA pipeline uploads once at
    generation time for the WhatsApp preview, then reuses that same file
    here instead of uploading twice).

    Returns {"ok": True, "strapi_document_id": ..., "strapi_id": ...} or
    {"ok": False, "error": ...}.
    """
    if not _STRAPI_TOKEN:
        return {"ok": False, "error": "STRAPI_API_TOKEN not configured."}
    if not _STRAPI_CONFIGURED:
        return {"ok": False, "error": "STRAPI_URL not configured."}

    title = (title or "").strip()
    if not title:
        return {"ok": False, "error": "title is required."}

    if audio_media_id:
        audio_id = audio_media_id
    else:
        if not audio_bytes:
            return {"ok": False, "error": "audio_bytes or audio_media_id is required."}
        ext = "wav" if "wav" in (audio_mime or "").lower() else "mp3"
        audio_media = upload_media(audio_bytes, f"{_slugify(title)}.{ext}", audio_mime)
        if not audio_media:
            return {"ok": False, "error": "Audio upload to Strapi failed."}
        audio_id = audio_media["id"]

    payload: dict = {
        "title":       title,
        "slug":        _slugify(title),
        "description": description or "",
        "duration":    duration or "",
        "audio_file":  [audio_id],
    }

    if cover_media_id:
        payload["cover_image"] = cover_media_id
    elif cover_bytes:
        cover_media = upload_media(cover_bytes, f"{_slugify(title)}-cover.png", cover_mime)
        if cover_media:
            payload["cover_image"] = cover_media["id"]

    try:
        resp = requests.post(
            f"{_STRAPI_URL}/api/podcasts",
            headers = _headers({"Content-Type": "application/json"}),
            json    = {"data": payload},
            timeout = _TIMEOUT,
        )
        if resp.status_code in (200, 201):
            entry = resp.json()["data"]
            return {"ok": True, "strapi_document_id": entry.get("documentId"), "strapi_id": entry.get("id")}
        logger.error("publish_podcast_to_strapi failed: %d — %s", resp.status_code, resp.text[:400])
        return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:300]}"}
    except Exception as exc:
        logger.error("publish_podcast_to_strapi: %s", exc)
        return {"ok": False, "error": str(exc)}
