"""
AI Research Service — orchestrates the four research agents into a single pipeline call.

No imports from main.py; receives Gemini config as plain arguments so it can be
called from any FastAPI route without coupling.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

import google.generativeai as genai

from research_agent import (
    AudienceProfilerAgent,
    NicheAnalyzerAgent,
    TrendDetectorAgent,
    TopicGeneratorAgent,
)

logger = logging.getLogger("contentai.ai_research_service")

_GEMINI_MODEL_DEFAULT = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")


def run_topic_research(
    website_or_niche: str,
    api_key: str,
    topic_count: int = 8,
    gemini_model: str = _GEMINI_MODEL_DEFAULT,
) -> dict:
    """
    Full multi-agent research pipeline.

    Returns a dict with keys:
      input, niche_analysis, audience_profile, trend_report,
      topic_cards, research_summary
    """
    print(
        f"[Research] research started — niche: {website_or_niche!r}, "
        f"topics requested: {topic_count}"
    )
    logger.info("Research pipeline starting for: %s", website_or_niche)

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(gemini_model)

    # Agent 1 — Niche Analysis
    niche_data = NicheAnalyzerAgent(model).run(website_or_niche)

    # Agent 2 — Audience Profiling
    audience_data = AudienceProfilerAgent(model).run(website_or_niche, niche_data)

    # Agent 3 — Trend Detection
    trend_data = TrendDetectorAgent(model).run(website_or_niche, audience_data)

    # Agent 4 — Topic Generation
    topics = TopicGeneratorAgent(model).run(
        website_or_niche,
        niche_data,
        audience_data,
        trend_data,
        count=topic_count,
    )

    research_summary = (
        f"Analyzed '{niche_data.get('niche', website_or_niche)}' niche — "
        f"profiled audience ({audience_data.get('demographics', {}).get('age_range', 'various ages')}), "
        f"detected {len(trend_data.get('trending_themes', []))} trending themes, "
        f"identified {len(trend_data.get('content_gaps', []))} content gaps, "
        f"and generated {len(topics)} optimized blog ideas."
    )

    logger.info("Research pipeline complete — %d topics generated", len(topics))
    print(f"[Research] pipeline complete — {len(topics)} topics ready")

    return {
        "input":            website_or_niche,
        "niche_analysis":   niche_data,
        "audience_profile": audience_data,
        "trend_report":     trend_data,
        "topic_cards":      topics,
        "research_summary": research_summary,
    }
