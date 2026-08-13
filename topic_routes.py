"""
Topic Research Routes — isolated FastAPI router for POST /api/research-topics.

Uses a factory function so that verify_session (defined in main.py) is injected
as a Depends callable, avoiding circular imports entirely.

Deliberately NOT using `from __future__ import annotations` — it breaks
FastAPI's request-body binding on endpoints wrapped by slowapi's rate-limit
decorator (see whatsapp_workflow_routes.py's module docstring for the full
explanation; reproduced directly here too — POST /api/research-topics
returned 422 with "req" reported as a missing query param).
"""

import logging
import os
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ai_research_service import run_topic_research
from public_content_routes import GEN_RATE_LIMIT, _authenticated_rate_key
from public_content_routes import limiter as _public_content_limiter

# Import topic_db here so its ORM model is registered with Base.metadata
# before startup_event() calls init_db() → Base.metadata.create_all().
import topic_db  # noqa: F401 — side-effect import registers GeneratedTopics

logger = logging.getLogger("contentai.topic_routes")

_SERVER_KEY   = os.getenv("GEMINI_API_KEY", "")
_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")


class ResearchRequest(BaseModel):
    website_or_niche: str
    topic_count:      Optional[int] = 8
    api_key:          Optional[str] = None


def _persist(clerk_user_id: str, website_or_niche: str, result: dict) -> None:
    """Fire-and-forget DB save; never raises."""
    try:
        from topic_db import db_save_research_topics
        db_save_research_topics(
            clerk_user_id    = clerk_user_id,
            website_or_niche = website_or_niche,
            research_result  = result,
        )
    except Exception as exc:
        logger.warning("Research DB persist failed (non-fatal): %s", exc)


def create_router(verify_session: Callable) -> APIRouter:
    """
    Return an APIRouter containing POST /api/research-topics.
    Pass verify_session from main.py to avoid circular imports.
    """
    router = APIRouter()

    @router.post("/api/research-topics")
    @_public_content_limiter.limit(GEN_RATE_LIMIT, key_func=_authenticated_rate_key)
    async def research_topics_endpoint(
        request: Request,
        req: ResearchRequest,
        session: dict = Depends(verify_session),
    ):
        niche = (req.website_or_niche or "").strip()
        if not niche:
            raise HTTPException(status_code=400, detail="website_or_niche is required")

        # Research pipeline runs on the platform's own Gemini key only — the
        # req.api_key/session api_key per-tenant override was dropped during
        # the OpenAI migration elsewhere and not restored here.
        api_key = _SERVER_KEY
        if not api_key:
            raise HTTPException(
                status_code=400,
                detail=(
                    "An AI API key is required. "
                    "Add GEMINI_API_KEY to .env"
                ),
            )

        count = max(4, min(req.topic_count or 8, 12))
        print(f"[Research] POST /api/research-topics — niche: {niche!r}, count: {count}")

        try:
            result = run_topic_research(
                website_or_niche = niche,
                api_key          = api_key,
                topic_count      = count,
                gemini_model     = _GEMINI_MODEL,
            )
        except Exception as exc:
            logger.error("[Research] pipeline failed: %s", exc)
            print(f"[Research] API error: {exc}")
            raise HTTPException(status_code=500, detail=f"Research failed: {exc}")

        clerk_user_id = session.get("_clerk_user_id", session.get("_token", ""))
        _persist(clerk_user_id, niche, result)

        return result

    return router
