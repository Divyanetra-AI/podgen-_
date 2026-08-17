"""
Public Content Routes — unauthenticated, multi-tenant read API serving each
client's published blog posts and podcast episodes to their own website
(direct fetch()) or the embed widget (static/embed.js).

No verify_session usage — these are intentionally public, CORS-open routes
(main.py's CORSMiddleware already allows all origins). verify_session is
still accepted in create_router() to match every other route module's
factory signature/convention.

Unauthenticated is correct here, not a shortcut: every row this API can
return is already published, unauthenticated content on the client's own
website (that's the entire point — a client's site fetches it to display
publicly). Requiring an API key would not protect anything additional, and
would break the embed widget, since a visitor's browser has nowhere to hold
a secret. This is the same shape as RSS/Atom feeds, oEmbed, or a Disqus
widget — public read data, unauthenticated by design.

What auth WOULDN'T have stopped but rate limiting does: this endpoint has no
volume cap otherwise, so an unthrottled scraper or accidental infinite-retry
loop can drive up hosting cost / DB load with no attacker needing anything
more than a slug. RATE_LIMIT below caps that per client IP without touching
real visitors, who never come close to 60 req/min on a content feed.

Routes:
  GET /api/public/{slug}/posts               — paginated blog post list
  GET /api/public/{slug}/posts/{post_slug}    — single blog post
  GET /api/public/{slug}/podcasts             — paginated podcast episode list
  GET /api/public/{slug}/podcasts/{podcast_slug} — single podcast episode

Response shape deliberately mirrors a typical client site's existing
BlogPost/Podcast TypeScript interfaces (title/description/fullContent/image/
date/category/slug/readTime for posts; title/slug/date/duration/host/
description/fullDescription/image/audioUrl/category for podcasts) so wiring
a real frontend up to this is a mechanical fetch-swap.
"""
from __future__ import annotations

from typing import Callable

import jwt as _pyjwt
from fastapi import APIRouter, HTTPException, Query, Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from business_profiles_db import db_get_business_profile_by_public_slug
import published_content_db  # noqa: F401 — registers PublishedContent with Base.metadata
from published_content_db import (
    db_count_published_content,
    db_get_published_content_by_slug,
    db_list_published_content,
)

_DEFAULT_LIMIT = 12
_MAX_LIMIT = 50
RATE_LIMIT = "60/minute"

# Keyed by remote IP, not by slug — a scraper hitting many different clients'
# feeds from one IP should still be throttled, and a shared office/NAT IP
# hitting one client's feed heavily is the actual abuse case worth catching.
# main.py registers this on the FastAPI app (app.state.limiter) and adds the
# exception handler + SlowAPIMiddleware; it must be the same instance these
# routes decorate with, so it lives here and main.py imports it back.
#
# IMPORTANT: slowapi's plain @limiter.limit() defaults to key_style="url",
# meaning its scope is the literal request path — /posts for slug "a" and
# /posts for slug "b" get SEPARATE 60/minute buckets even from the same IP.
# That silently defeats the "one IP, many slugs" abuse case above. Use
# @limiter.shared_limit(RATE_LIMIT, scope=PUBLIC_API_SCOPE) instead so every
# route shares one bucket keyed purely by IP (verified empirically: without
# this, exhausting one slug's budget left a second slug's requests at 200).
limiter = Limiter(key_func=get_remote_address)
PUBLIC_API_SCOPE = "public_content_api"

# Per-user key for the AI generation / messaging endpoints (main.py and the
# other *_routes.py modules import this alongside `limiter` above) — those
# endpoints need a per-Clerk-user bucket, not per-IP, since NAT/office IPs
# would otherwise share one limit across unrelated clients. Deliberately an
# UNVERIFIED decode (no signature check): this key_func only ever runs
# inside a slowapi @limiter.limit()-wrapped endpoint that also declares
# `session: dict = Depends(verify_session)` — FastAPI resolves dependencies
# (full cryptographic JWT verification included) before the wrapped endpoint
# body runs, so by the time this executes the token has already been
# validated; re-verifying the signature here would just be redundant work.
# Falls back to remote IP if no bearer token is present at all.
GEN_RATE_LIMIT = "10/minute;200/day"


def _authenticated_rate_key(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        try:
            claims = _pyjwt.decode(auth[7:], options={"verify_signature": False})
            sub = claims.get("sub", "")
            if sub:
                return f"user:{sub}"
        except Exception:
            pass
    return f"ip:{get_remote_address(request)}"


def _resolve_owner(slug: str) -> dict:
    profile = db_get_business_profile_by_public_slug(slug)
    if not profile:
        raise HTTPException(status_code=404, detail="Unknown client slug.")
    return profile


def _blog_out(rec: dict) -> dict:
    return {
        "id":          rec["id"],
        "title":       rec["title"],
        "slug":        rec["slug"],
        "description": rec["excerpt"],
        "fullContent": rec["content_html"],
        "image":       rec["cover_image_url"],
        "imageAlt":    rec.get("cover_image_alt", ""),
        "date":        rec["published_at"],
        "category":    rec["category"],
        "readTime":    rec["read_time"],
        "author":      rec["author"],
    }


def _build_article_schema(rec: dict, owner: dict) -> dict:
    """
    Deterministically-built JSON-LD (Article + FAQPage, if FAQ data exists,
    + BreadcrumbList) for a single blog post — never AI-generated, since
    schema.org validity matters more than any wording variation a model
    might introduce. Only attached to the single-post endpoint, not the list
    endpoint — Article/FAQPage schema belongs on the canonical page for that
    content, not repeated per-item on an index page.

    canonical_url is built from the client's own blog_path_prefix, because
    clients genuinely route differently and guessing is worse than useless:
    this previously hardcoded `/blog/`, while FICS serves posts at `/blogs`
    (verified — `/blog` returns 404 there). Every Article and BreadcrumbList
    URL emitted for that client therefore pointed Google at a page that does
    not exist, which is more harmful than emitting no schema at all.
    """
    base_url = (owner.get("website_url") or "").rstrip("/")
    prefix = (owner.get("blog_path_prefix") or "/blog").strip()
    if not prefix.startswith("/"):
        prefix = "/" + prefix
    prefix = prefix.rstrip("/")
    canonical_url = f"{base_url}{prefix}/{rec['slug']}" if base_url else ""
    business_name = owner.get("business_name") or rec.get("author") or ""

    article: dict = {
        "@type":        "Article",
        "headline":     rec["title"],
        "description":  rec["excerpt"],
        "datePublished": rec["published_at"],
        "dateModified":  rec.get("updated_at") or rec["published_at"],
    }
    if rec.get("cover_image_url"):
        article["image"] = rec["cover_image_url"]
    if business_name:
        article["author"] = {"@type": "Organization", "name": business_name}
        article["publisher"] = {"@type": "Organization", "name": business_name}
    if canonical_url:
        article["mainEntityOfPage"] = {"@type": "WebPage", "@id": canonical_url}

    graph = [article]

    valid_faq = [q for q in (rec.get("faq") or []) if q.get("question") and q.get("answer")]
    if valid_faq:
        graph.append({
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": q["question"],
                    "acceptedAnswer": {"@type": "Answer", "text": q["answer"]},
                }
                for q in valid_faq
            ],
        })

    if canonical_url:
        graph.append({
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Home", "item": base_url},
                {"@type": "ListItem", "position": 2, "name": "Blog", "item": f"{base_url}/blog"},
                {"@type": "ListItem", "position": 3, "name": rec["title"], "item": canonical_url},
            ],
        })

    return {"@context": "https://schema.org", "@graph": graph}


def _podcast_out(rec: dict) -> dict:
    return {
        "id":              rec["id"],
        "title":           rec["title"],
        "slug":            rec["slug"],
        "date":            rec["published_at"],
        "duration":        rec["duration"],
        "host":            rec["author"],
        "description":     rec["excerpt"],
        "fullDescription": rec["excerpt"],
        "image":           rec["cover_image_url"],
        "audioUrl":        rec["audio_url"],
        "category":        rec["category"],
    }


def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    # slowapi reads the client IP off a `request: Request` argument by name,
    # so it must be present on every decorated endpoint even though the
    # handler body never touches it — slowapi's FastAPI integration inspects
    # the call signature, not just the decorator.
    @router.get("/api/public/{slug}/posts")
    @limiter.shared_limit(RATE_LIMIT, scope=PUBLIC_API_SCOPE)
    async def list_posts(
        request: Request,
        slug: str,
        page: int = Query(1, ge=1),
        limit: int = Query(_DEFAULT_LIMIT, ge=1, le=_MAX_LIMIT),
    ):
        owner = _resolve_owner(slug)
        offset = (page - 1) * limit
        recs = db_list_published_content(owner["clerk_user_id"], "blog", limit=limit, offset=offset)
        total = db_count_published_content(owner["clerk_user_id"], "blog")
        return {"posts": [_blog_out(r) for r in recs], "total": total, "page": page, "limit": limit}

    @router.get("/api/public/{slug}/posts/{post_slug}")
    @limiter.shared_limit(RATE_LIMIT, scope=PUBLIC_API_SCOPE)
    async def get_post(request: Request, slug: str, post_slug: str):
        owner = _resolve_owner(slug)
        rec = db_get_published_content_by_slug(owner["clerk_user_id"], "blog", post_slug)
        if not rec:
            raise HTTPException(status_code=404, detail="Post not found.")
        return {**_blog_out(rec), "schema": _build_article_schema(rec, owner)}

    @router.get("/api/public/{slug}/podcasts")
    @limiter.shared_limit(RATE_LIMIT, scope=PUBLIC_API_SCOPE)
    async def list_podcasts(
        request: Request,
        slug: str,
        page: int = Query(1, ge=1),
        limit: int = Query(_DEFAULT_LIMIT, ge=1, le=_MAX_LIMIT),
    ):
        owner = _resolve_owner(slug)
        offset = (page - 1) * limit
        recs = db_list_published_content(owner["clerk_user_id"], "podcast", limit=limit, offset=offset)
        total = db_count_published_content(owner["clerk_user_id"], "podcast")
        return {"podcasts": [_podcast_out(r) for r in recs], "total": total, "page": page, "limit": limit}

    @router.get("/api/public/{slug}/podcasts/{podcast_slug}")
    @limiter.shared_limit(RATE_LIMIT, scope=PUBLIC_API_SCOPE)
    async def get_podcast(request: Request, slug: str, podcast_slug: str):
        owner = _resolve_owner(slug)
        rec = db_get_published_content_by_slug(owner["clerk_user_id"], "podcast", podcast_slug)
        if not rec:
            raise HTTPException(status_code=404, detail="Podcast not found.")
        return _podcast_out(rec)

    return router
