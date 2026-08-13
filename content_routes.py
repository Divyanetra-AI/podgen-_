"""
Content Routes — FastAPI router factory for Phase 5 AI content generation.

Uses create_router(verify_session) factory to avoid circular imports with main.py.
Imports content_db as a side-effect so AiArticle is registered with Base.metadata
before startup_event() calls init_db() → create_all().

Deliberately NOT using `from __future__ import annotations` — it breaks
FastAPI's request-body binding on endpoints wrapped by slowapi's rate-limit
decorator (see whatsapp_workflow_routes.py's module docstring for the full
explanation).
"""

import logging
import os
from typing import Callable, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

import content_db  # noqa: F401 — registers AiArticle with Base.metadata
from ai_content_service import run_content_generation
from content_db import db_save_article
from public_content_routes import GEN_RATE_LIMIT, _authenticated_rate_key
from public_content_routes import limiter as _public_content_limiter

logger = logging.getLogger("contentai.content_routes")

_GEMINI_MODEL_DEFAULT = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")


class ContentRequest(BaseModel):
    topic: str
    keywords: Optional[List[str]] = []
    website_name: Optional[str] = ""
    tone: Optional[str] = "professional"
    target_words: Optional[int] = 1500
    api_key: Optional[str] = None


def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    @router.post("/api/generate-content")
    @_public_content_limiter.limit(GEN_RATE_LIMIT, key_func=_authenticated_rate_key)
    async def generate_content_endpoint(
        request: Request,
        req: ContentRequest,
        session: dict = Depends(verify_session),
    ):
        if req.target_words and (req.target_words < 100 or req.target_words > 5000):
            raise HTTPException(status_code=422, detail="target_words must be between 100 and 5000.")
        clerk_user_id = session.get("sub", "")

        # Blog generation runs on the platform's own Gemini key only — the
        # req.api_key per-tenant override was dropped during the OpenAI
        # migration elsewhere and not restored here.
        api_key = os.getenv("GEMINI_API_KEY", "")
        if not api_key:
            raise HTTPException(status_code=400, detail="An AI API key is required.")

        topic = (req.topic or "").strip()
        if not topic:
            raise HTTPException(status_code=400, detail="Topic is required.")

        keywords   = req.keywords or []
        website    = (req.website_name or "").strip() or "our website"
        tone       = (req.tone or "professional").strip()
        target_wds = max(300, min(int(req.target_words or 1500), 5000))

        try:
            result = run_content_generation(
                topic        = topic,
                keywords     = keywords,
                website_name = website,
                tone         = tone,
                api_key      = api_key,
                target_words = target_wds,
                gemini_model = _GEMINI_MODEL_DEFAULT,
            )
        except Exception as exc:
            logger.error("generate_content_endpoint error: %s", exc)
            raise HTTPException(status_code=500, detail=f"Content generation failed: {exc}")

        _persist(clerk_user_id, topic, result)

        return {"success": True, "data": result}

    return router


def _persist(clerk_user_id: str, topic: str, result: dict) -> None:
    try:
        article_id = db_save_article(clerk_user_id, topic, result)
        if article_id:
            logger.info("Article persisted — id: %s", article_id)
    except Exception as exc:
        logger.warning("_persist (non-fatal): %s", exc)
