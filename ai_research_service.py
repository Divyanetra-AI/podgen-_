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
    _safe_parse,
)

logger = logging.getLogger("contentai.ai_research_service")

_GEMINI_MODEL_DEFAULT = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")


def suggest_simple_topics(
    website_name: str,
    api_key: str,
    gemini_model: str = _GEMINI_MODEL_DEFAULT,
    count: int = 10,
    avoid_titles: Optional[list] = None,
    context: str = "",
) -> list:
    """
    The single shared topic-suggestion prompt — originally only in main.py's
    /api/suggest/topics (the Blog tab), now the one implementation both the
    Blog tab and the WhatsApp pipeline call, so they always produce the same
    style/quality of topics instead of two prompts drifting apart.

    `context` is optional real-world grounding for the brand — e.g. the
    scraped page title/summary from the WhatsApp pipeline's URL-analysis
    step. Without it, the model has only a bare brand name to go on, which
    for short/ambiguous names (an acronym like "FICS") produces generic,
    off-domain topics instead of ones actually about the client's business.

    Returns a list of {title, description, category} dicts.
    """
    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(gemini_model)

    avoid = "\n".join(f"  - {t}" for t in (avoid_titles or [])[:15])
    avoid_block = (
        f"\n\nTopics already suggested recently — do NOT repeat these or close variants of them:\n{avoid}"
        if avoid else ""
    )

    context = (context or "").strip()
    context_block = (
        f"\n\nRaw scraped text from {website_name}'s website (this is often messy — "
        f"nav labels, feature-name fragments, or run-together phrases from page "
        f"formatting, not clean prose). Use it ONLY to understand what this business "
        f"actually does and who it serves. Do NOT quote, rephrase, or lightly reword "
        f"any nav item, product/feature name, or tagline from it as a topic title — "
        f"that produces topics that just parrot the site's own marketing copy back at "
        f"it, which is not useful to the client:\n{context[:1500]}\n"
        if context else ""
    )

    prompt = f"""You are an expert content strategist and blog editor for {website_name}, writing for readers who are NOT already familiar with {website_name}'s internal product names or vocabulary.
{context_block}
Suggest exactly {count} high-value, SEO-driven blog topics that will attract organic traffic and genuinely interest {website_name}'s target audience — pitched the way a smart, accessible trade publication would pitch reader-facing stories a curious prospect would click on, never the way a company describes its own product internally.

Write every title and description in plain, everyday language a first-time visitor would understand and search for — think "What is X and why does it matter", "How to do Y", "X vs Y, explained" — NOT the specialised terminology, coined product names, or internal jargon from the site itself. If the scraped text uses a term like "Decision Intelligence Platform" or "Agentic AI", translate it into the plain-English problem or question a reader actually has, rather than using that term as-is in a title.

Mix of: evergreen how-tos, trending industry news, comparison posts, beginner guides, and strategy pieces — all specific to {website_name}'s actual industry/niche, never generic or off-topic, and never a copy or light rewrite of the website's own feature names, product names, or navigation labels.{avoid_block}

Return ONLY raw JSON (no markdown fences, no extra text):
{{
  "topics": [
    {{
      "title": "Specific, click-worthy blog post title (under 70 chars)",
      "description": "One sentence explaining the value and who this helps",
      "category": "One of: Tutorial, Trends, Guide, Case Study, Comparison, Tips, News, Strategy"
    }}
  ]
}}

Return exactly {count} topic objects."""

    response = model.generate_content(prompt)
    result = _safe_parse(response.text, {"topics": []})
    topics = result.get("topics", []) if isinstance(result, dict) else []
    print(f"[Topics] suggest_simple_topics — {len(topics)} topics generated for {website_name!r}")
    return topics


def generate_domain_insight(
    website_name: str,
    topics: list,
    api_key: str,
    gemini_model: str = _GEMINI_MODEL_DEFAULT,
    context: str = "",
) -> str:
    """
    One short sentence summarizing why the just-generated topics matter right
    now for this client's domain — used as the {{2}} variable in the WhatsApp
    pipeline's opening greeting template (research_and_send_topics), sent
    just before the topic list itself. Never raises; returns "" on failure so
    a broken greeting never blocks the actual pipeline.
    """
    titles = ", ".join(t.get("title", "") for t in (topics or [])[:5])
    if not titles:
        return ""
    try:
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel(gemini_model)
        context_line = f"\nWhat their website says about their business: {context[:500]}" if context else ""
        prompt = f"""You are briefing {website_name} on why today's blog topic picks matter.
{context_line}
Topics picked for today: {titles}

Write ONE short sentence (under 25 words) summarizing what's currently important or trending in {website_name}'s specific domain that these topics address. Plain text only — no quotes, no markdown, no preamble."""
        response = model.generate_content(prompt)
        insight = (response.text or "").strip().strip('"')
        return insight[:300]
    except Exception as exc:
        logger.warning("generate_domain_insight failed for %r: %s", website_name, exc)
        return ""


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
