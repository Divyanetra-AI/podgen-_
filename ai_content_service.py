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
from content_generator import generate_article, rewrite_unsupported_figures
from evidence_service import evidence_text, unsupported_numbers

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
    evidence_pack: dict | None = None,
) -> dict:
    """
    Generate a full SEO article and return the structured result dict.

    Returns a dict with keys:
      seo_title, meta_description, primary_keyword, keywords,
      reading_time, word_count, table_of_contents,
      article_content, faq, cta, hashtags

    evidence_pack: Topic Engine v2 only (from
    evidence_service.verify_topic_evidence). None keeps the original path
    exactly. When given, the article cites only the pages that were actually
    fetched, may state only the checked figures, and is checked afterwards —
    see the end of this function. Adds a `fact_check` key to the result.
    """
    print(f"[Content] generation started — topic: {topic!r}, words: {target_words}")
    logger.info("Content generation starting for: %s", topic)

    if evidence_pack is None:
        # Best-effort — find_authoritative_sources() already swallows its own
        # errors and returns [] on any failure, so a slow/failed search here
        # degrades to "article written without outbound citations," never blocks
        # generation.
        external_sources = find_authoritative_sources(topic, website_name, api_key, gemini_model)
        evidence = None
    else:
        # The deep check already fetched these pages, so they are known to be
        # live — unlike find_authoritative_sources, whose URLs come straight
        # from model text and were never opened.
        external_sources = evidence_pack.get("sources") or []
        evidence = evidence_pack.get("facts") or []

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
        evidence         = evidence,
    )

    if evidence_pack is not None:
        result["fact_check"] = _check_draft_figures(model, result, topic, evidence_pack)

    article_len = len(result.get("article_content", ""))
    print(f"[Content] Gemini response received — article body: {article_len} chars")
    logger.info("Content generation complete for: %s (%d chars)", topic, article_len)

    return result


def _check_draft_figures(model, result: dict, topic: str, evidence_pack: dict) -> dict:
    """
    Topic Engine v2 draft check. Finds every figure in the article that is not
    in the checked evidence (or the topic title itself, which was already
    checked against the research when the topic was made), and asks the model
    to reword just those sentences — at most twice. FAQ answers that state an
    unchecked figure are dropped rather than rewritten (there are four; losing
    one is harmless). Whatever is still left afterwards is logged and recorded
    in the returned report — never silently published as if it were checked.
    """
    allowed = f"{evidence_text(evidence_pack)}\n{topic}"
    article = result.get("article_content", "")
    before  = unsupported_numbers(article, allowed)
    remaining = before
    attempts = 0
    while remaining and attempts < 2:
        attempts += 1
        article   = rewrite_unsupported_figures(model, article, remaining)
        remaining = unsupported_numbers(article, allowed)
    result["article_content"] = article

    faq = result.get("faq") or []
    kept_faq = [
        q for q in faq
        if isinstance(q, dict) and not unsupported_numbers(
            f"{q.get('question', '')} {q.get('answer', '')}", allowed)
    ]
    dropped_faq = len(faq) - len(kept_faq)
    if dropped_faq:
        result["faq"] = kept_faq

    meta_left = unsupported_numbers(result.get("meta_description", ""), allowed)
    if remaining or meta_left:
        logger.warning(
            "draft figure check for %r: still unsupported after %d rewrite(s): article=%s meta=%s",
            topic[:60], attempts, remaining, meta_left,
        )
    report = {
        "facts_used":         len(evidence_pack.get("facts") or []),
        "sources":            len(evidence_pack.get("sources") or []),
        "unsupported_before": before,
        "unsupported_after":  remaining,
        "meta_unsupported":   meta_left,
        "rewrites":           attempts,
        "faq_dropped":        dropped_faq,
    }
    print(f"[Content] fact check — {report}")
    return report
