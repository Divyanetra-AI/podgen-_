"""
Social Image Routes — isolated FastAPI router for social media image generation.

POST /api/generate-social-image

Completely additive — does NOT touch /api/generate-social, social_db,
social_generator, or any existing table.

Deliberately NOT using `from __future__ import annotations` — it breaks
FastAPI's request-body binding on endpoints wrapped by slowapi's rate-limit
decorator (see whatsapp_workflow_routes.py's module docstring for the full
explanation).
"""

import logging
import os
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from public_content_routes import GEN_RATE_LIMIT, _authenticated_rate_key
from public_content_routes import limiter as _public_content_limiter
from social_image_generator import generate_social_image

logger = logging.getLogger("contentai.social_image_routes")

_SUPPORTED_PLATFORMS = {"linkedin", "twitter"}


# ── Request model ─────────────────────────────────────────────────────────────

class SocialImageRequest(BaseModel):
    platform:     str
    topic:        str
    post_text:    Optional[str] = ""
    website_name: Optional[str] = ""


# ── Router factory ────────────────────────────────────────────────────────────

def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    @router.post("/api/generate-social-image")
    @_public_content_limiter.limit(GEN_RATE_LIMIT, key_func=_authenticated_rate_key)
    async def generate_social_image_endpoint(
        request: Request,
        req: SocialImageRequest,
        session: dict = Depends(verify_session),
    ):
        platform = (req.platform or "").strip().lower()
        if platform not in _SUPPORTED_PLATFORMS:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Image generation is supported for: "
                    f"{', '.join(sorted(_SUPPORTED_PLATFORMS))}. "
                    f"Received: '{platform}'."
                ),
            )

        topic = (req.topic or "").strip()
        if not topic:
            raise HTTPException(status_code=400, detail="topic is required.")

        # Image generation runs on OpenAI's gpt-image-2, a platform-level key
        # (like ZERNIO_API_KEY/TWILIO_*) rather than the per-tenant Gemini key
        # used for text — there's no per-tenant OpenAI key on the account yet.
        api_key = os.getenv("OPENAI_API_KEY", "")
        if not api_key:
            raise HTTPException(
                status_code=400,
                detail="OPENAI_API_KEY is not configured for image generation.",
            )

        website = (
            (req.website_name or "").strip()
            or session.get("website_name", "")
            or "ContentAI"
        )

        logger.info(
            "Social image request — platform: %s, topic: %s, user: %s",
            platform,
            topic[:60],
            session.get("_clerk_user_id", "?"),
        )

        result = generate_social_image(
            api_key      = api_key,
            platform     = platform,
            topic        = topic,
            post_text    = (req.post_text or "").strip(),
            website_name = website,
        )

        if not result:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Image generation is unavailable. "
                    "gpt-image-2 did not return an image. "
                    "Check the OpenAI API key/billing or retry in a moment."
                ),
            )

        image_b64, mime_type = result
        # Derive a clean format string from mime_type (e.g. 'image/png' → 'png')
        fmt = (mime_type or "image/png").split("/")[-1].split(";")[0].strip() or "png"

        return {
            "success":   True,
            "platform":  platform,
            "image_b64": image_b64,
            "format":    fmt,          # real format from model response
            "mime_type": mime_type,    # full MIME string for debugging
            "topic":     topic,
        }

    return router
