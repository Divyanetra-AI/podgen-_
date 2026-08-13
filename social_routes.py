"""
Social Routes — FastAPI router factory for Phase 6 social post generation.

POST /api/generate-social

Uses create_router(verify_session) factory pattern to avoid circular imports.
Imports social_db as a side-effect so AiSocialPost is registered with Base.metadata
before startup_event() calls init_db() → create_all().

Deliberately NOT using `from __future__ import annotations` — it breaks
FastAPI's request-body binding on endpoints wrapped by slowapi's rate-limit
decorator (see whatsapp_workflow_routes.py's module docstring for the full
explanation).
"""

import logging
import os
from typing import Callable, Optional

import openai_text_client as genai
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

import social_db  # noqa: F401 — registers AiSocialPost with Base.metadata
from public_content_routes import GEN_RATE_LIMIT, _authenticated_rate_key
from public_content_routes import limiter as _public_content_limiter
from social_db import db_save_social_post
from social_generator import generate_social_post

logger = logging.getLogger("contentai.social_routes")

_OPENAI_MODEL_DEFAULT = os.getenv("OPENAI_MODEL", "gpt-5.6-sol")
_VALID_PLATFORMS = {"linkedin", "twitter", "instagram"}


class SocialRequest(BaseModel):
    platform: str
    topic: str
    article_content: str
    website_name: Optional[str] = ""
    article_id: Optional[str] = None


def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    @router.post("/api/generate-social")
    @_public_content_limiter.limit(GEN_RATE_LIMIT, key_func=_authenticated_rate_key)
    async def generate_social_endpoint(
        request: Request,
        req: SocialRequest,
        session: dict = Depends(verify_session),
    ):
        clerk_user_id = (
            session.get("_clerk_user_id", "")
            or session.get("sub", "")
        )

        platform = (req.platform or "").strip().lower()
        if platform not in _VALID_PLATFORMS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid platform. Use one of: {', '.join(sorted(_VALID_PLATFORMS))}",
            )

        topic = (req.topic or "").strip()
        if not topic:
            raise HTTPException(status_code=400, detail="topic is required.")

        article_content = (req.article_content or "").strip()
        if not article_content:
            raise HTTPException(status_code=400, detail="article_content is required.")

        # Text generation runs on the platform's own OpenAI key — no
        # per-tenant BYO-key path exists for OpenAI (req.api_key/session
        # api_key was a Gemini-format key, meaningless against OpenAI).
        api_key = os.getenv("OPENAI_API_KEY", "")
        if not api_key:
            raise HTTPException(status_code=400, detail="An AI API key is required.")

        website = (req.website_name or "").strip() or "our brand"

        try:
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel(_OPENAI_MODEL_DEFAULT)
            post_text = generate_social_post(
                model           = model,
                platform        = platform,
                topic           = topic,
                article_content = article_content,
                website_name    = website,
            )
        except Exception as exc:
            logger.error("generate_social_endpoint error: %s", exc)
            raise HTTPException(
                status_code=500,
                detail=f"Social generation failed: {exc}",
            )

        if not post_text:
            raise HTTPException(
                status_code=500,
                detail="Generation returned an empty result — please retry.",
            )

        _persist(clerk_user_id, req.article_id or "", platform, post_text, topic)

        return {"success": True, "platform": platform, "post_text": post_text}

    return router


def _persist(
    clerk_user_id: str,
    article_id: str,
    platform: str,
    post_text: str,
    topic: str,
) -> None:
    try:
        post_id = db_save_social_post(
            clerk_user_id, article_id, platform, post_text, topic
        )
        if post_id:
            logger.info("Social post persisted — id: %s", post_id)
    except Exception as exc:
        logger.warning("_persist social (non-fatal): %s", exc)
