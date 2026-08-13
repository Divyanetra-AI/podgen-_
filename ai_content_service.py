"""
AI Content Service — orchestrates a single article-generation call.

No imports from main.py; receives Gemini config as plain arguments so it can
be called from any FastAPI route without coupling.
"""
from __future__ import annotations

import logging
import os
from typing import List

import google.generativeai as genai

from ai_research_service import find_authoritative_sources
from content_generator import generate_article

logger = logging.getLogger("contentai.ai_content_service")

_GEMINI_MODEL_DEFAULT = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")


def run_content_generation(
    topic: str,
    keywords: List[str],
    website_name: str,
    tone: str = "professional",
    api_key: str = "",
    target_words: int = 1500,
    gemini_model: str = _GEMINI_MODEL_DEFAULT,
    content_angle: str = "",
    internal_links: list | None = None,
) -> dict:
    """
    Generate a full SEO article and return the structured result dict.

    Returns a dict with keys:
      seo_title, meta_description, primary_keyword, keywords,
      reading_time, word_count, table_of_contents,
      article_content, faq, cta, hashtags
    """
    print(f"[Content] generation started — topic: {topic!r}, words: {target_words}")
    logger.info("Content generation starting for: %s", topic)

    # Best-effort — find_authoritative_sources() already swallows its own
    # errors and returns [] on any failure, so a slow/failed search here
    # degrades to "article written without outbound citations," never blocks
    # generation.
    external_sources = find_authoritative_sources(topic, website_name, api_key, gemini_model)

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(gemini_model)

    result = generate_article(
        model            = model,
        topic            = topic,
        keywords         = keywords,
        website_name     = website_name,
        tone             = tone,
        target_words     = target_words,
        content_angle    = content_angle,
        internal_links   = internal_links,
        external_sources = external_sources,
    )

    article_len = len(result.get("article_content", ""))
    print(f"[Content] Gemini response received — article body: {article_len} chars")
    logger.info("Content generation complete for: %s (%d chars)", topic, article_len)

    return result
