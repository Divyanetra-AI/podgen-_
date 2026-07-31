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
    niche_profile: Optional[dict] = None,
    audience_profile: Optional[dict] = None,
) -> list:
    """
    The single shared topic-suggestion prompt — originally only in main.py's
    /api/suggest/topics (the Blog tab), now the one implementation both the
    Blog tab and the WhatsApp pipeline call, so they always produce the same
    style/quality of topics instead of two prompts drifting apart.

    Grounded in real, current news via Google Search — not Gemini's own
    training-data guesses. Each topic must anchor to a specific real event,
    company, or person found from a live search, in the shape "X just did
    Y — what it means for {{audience}}", rather than a generic evergreen
    theme. This requires the newer `google-genai` SDK: the legacy
    `google.generativeai` SDK used elsewhere in this codebase does not
    support the Search tool at all (verified — it raises a proto ValueError
    on `tools=[{{"google_search": {{}}}}]`).

    A loosely-worded "what's trending" prompt was tested and produced
    unreliable grounding (sometimes no real search fired at all, sometimes
    a stale multi-year-old story cited as current) — the explicit
    date/source-anchored structure below is what made grounding reliable
    across every model tested in a 2026-07 comparison.

    Research widens to a pool of up to 100 stories before narrowing to
    `count`, rather than asking for `count` directly — tested asking
    directly, and it reliably converged on whichever story type is most
    numerous in the news cycle (funding-round press releases, which get
    wire-syndicated constantly): the model's own search queries narrowed to
    "funding OR launch" and spent search budget re-confirming stories it
    already found instead of covering other categories. A large, explicitly
    category-diverse pool gives the selection step (Step 2) actual variety
    to choose from, plus an enforced cap on any one category, instead of
    trying to force diversity out of an already-skewed set of 5.

    `context` is the scraped page title/summary from the WhatsApp
    pipeline's URL-analysis step — still used to understand what the
    business does. `niche_profile` / `audience_profile` are the client's
    onboarding-time domain profile (NicheAnalyzerAgent / AudienceProfilerAgent
    output, business_profiles.niche_json/audience_json) — used to scope
    which real news actually matters to THIS client rather than searching
    blind. Both are optional and empty for manually-onboarded clients;
    topics then fall back to context-only grounding.

    Returns a list of {{title, description, category, based_on, event_date,
    source, content_angle}} dicts. `content_angle` is populated so the real
    event survives into the actual article — generate_and_send_blog() reads
    the selected topic's `content_angle` and threads it into the writer
    prompt, an existing mechanism this reuses rather than duplicates.

    Implemented as TWO calls, not one — verified necessary, not just extra
    caution: asking Gemini for both Search grounding AND JSON output in the
    same call silently breaks grounding (the model fabricates plausible-
    looking fake headlines/dates instead of searching), and in one config
    variant (tools + response_mime_type="application/json") the API call
    returns no candidates at all. Splitting into a plain-text grounded
    research call, then a separate tool-free call that structures that
    already-real text into JSON, avoids the conflict entirely and was
    confirmed reliable in testing.
    """
    from google import genai as ng
    from google.genai import types as gt

    client = ng.Client(api_key=api_key)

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
        f"actually does and who it serves:\n{context[:1500]}\n"
        if context else ""
    )

    niche_block = ""
    if niche_profile:
        pillars = ", ".join(niche_profile.get("content_pillars") or [])
        niche_name = niche_profile.get("niche", "")
        if niche_name or pillars:
            niche_block = f"\n\nThis client's niche: {niche_name}. Content pillars to prioritize when searching for relevant news: {pillars}."

    audience_block = ""
    if audience_profile:
        pains = ", ".join(audience_profile.get("pain_points") or [])
        primary = audience_profile.get("primary_audience", "")
        if primary or pains:
            audience_block = f"\n\nTheir actual audience: {primary}. What this audience cares about: {pains}."

    # ── Step 1: grounded research, plain text (JSON here would kill grounding) ──
    # Deliberately asks for a large pool (up to 100), not just `count` — asking
    # for exactly 5 directly was tested and reliably converged on whichever
    # story type is most numerous in the news cycle (funding-round press
    # releases, which get wire-syndicated constantly), because the model's own
    # search queries narrowed onto "funding OR launch" and then spent search
    # budget re-confirming those same stories instead of covering other
    # categories. Explicitly naming categories and asking for breadth across
    # them, over a much larger pool, gives Step 2 actual variety to select
    # from instead of forcing diversity out of a too-small, already-skewed set.
    research_prompt = f"""You are researching real, current news for {website_name}, a business in this space.
{context_block}{niche_block}{audience_block}
Search broadly and thoroughly for real, specific news from the last 7-14 days relevant to {website_name}'s industry. Actively cover a genuine MIX of these categories — do not let any single one dominate:
  - Product launches and feature releases
  - Funding rounds, acquisitions, and M&A
  - Research findings, studies, and industry reports
  - Executive statements, warnings, and predictions
  - Partnerships and integrations
  - Regulatory, policy, or compliance developments

Find as many distinct real stories as you can, up to 100 — but only ones you can actually verify from search. Do NOT invent or pad the list to hit a number; if you can only verify 30, return 30.{avoid_block}

For each story, give: the real headline, the exact date, the source publication, and which category above it falls into. Write as a plain numbered list — no JSON, no markdown formatting."""

    research = client.models.generate_content(
        model=gemini_model,
        contents=research_prompt,
        config=gt.GenerateContentConfig(
            tools=[gt.Tool(google_search=gt.GoogleSearch())],
        ),
    )

    # NOTE on chunk_count: verified by hand-checking real output against live
    # web search (twice, different niches) that gemini-3.6-flash performs
    # genuine, accurate grounded search here even when grounding_chunks comes
    # back empty — the SDK doesn't reliably populate grounding_metadata for
    # this call shape, but the results themselves check out as real. So this
    # is logged as a diagnostic only, never treated as proof the research is
    # fake — don't wire this into any logic that discards results on it.
    cand = research.candidates[0] if research.candidates else None
    gm = getattr(cand, "grounding_metadata", None) if cand else None
    chunk_count = len(getattr(gm, "grounding_chunks", None) or []) if gm else 0
    if chunk_count == 0:
        logger.info(
            "suggest_simple_topics: grounding_metadata empty for %r (known SDK "
            "reporting gap, not a reliability signal — see note above)", website_name,
        )
    research_text = (research.text or "").strip() if research.candidates else ""

    # ── Step 2: select + structure from that pool (no tools needed) ──
    # A batch that's ALL news-reactive still reads as one-note even once the
    # news itself is category-diverse — every title is still "event happened,
    # here's what it means." A real content calendar mixes formats, not just
    # news categories: this asks for a genuine blend of news-reactive pieces,
    # evergreen domain explainers, and deep dives on things already popular
    # in the space (not this week's news, just genuinely current interest).
    # Explainers/popular-topic picks don't need search grounding — they're
    # stable domain knowledge, not "as of today" claims — so they're written
    # here directly rather than requiring a `based_on` news anchor.
    niche_pillars_line = ""
    if niche_profile and niche_profile.get("content_pillars"):
        niche_pillars_line = f"\nThis client's content pillars (for explainer/popular-topic ideas): {', '.join(niche_profile['content_pillars'])}."
    audience_questions_line = ""
    if audience_profile and audience_profile.get("top_questions"):
        audience_questions_line = f"\nQuestions this audience actually asks: {', '.join(audience_profile['top_questions'])}."

    structure_prompt = f"""Here is a broad pool of real, verified news research for {website_name}'s industry:
{research_text}
{niche_pillars_line}{audience_questions_line}

Build a genuinely DIVERSE batch of {count} blog topics — mix these three formats, don't make them all the same kind of piece:

1. NEWS-REACTIVE (roughly half of the {count}): pick from the research pool above, anchored to one specific, real, named story, framed as what it means for the reader. No more than 1 of these may be a funding/acquisition story — prioritize variety across product launches, research findings, executive statements, partnerships, and regulatory news. Don't pick two stories that are essentially the same shape.

2. DOMAIN EXPLAINER (at least 1): a fundamental "What is X, and why does it matter" piece — a real term, concept, or practice from this industry that a newcomer would genuinely need explained. Evergreen, not tied to any specific news event.

3. POPULAR-IN-THE-DOMAIN DEEP DIVE (at least 1): a specific technique, framework, tool category, or practice that's widely discussed and searched for in this space right now — not this week's news specifically, just genuine current interest in the field.

For every topic, name something real and specific — a real company/event for type 1, a real concept/practice for types 2 and 3 — never vague or generic. VARY your phrasing across all {count} titles so the batch doesn't read as templated: mix framings like "X Just Did Y — What It Means for Z", "Why X's Y Should Worry/Excite Z", "What Is X, and Why Does It Matter", "The Real Story Behind X's Y", "Everything You Need to Know About X". Write every title in plain, everyday language — not {website_name}'s own internal product names or jargon.

Return ONLY raw JSON (no markdown fences, no extra text):
{{
  "topics": [
    {{
      "title": "Specific, click-worthy blog post title (under 70 chars)",
      "description": "One sentence: what this covers and why it matters to {website_name}'s audience",
      "category": "News, Explainer, or Deep Dive",
      "topic_type": "news | explainer | popular_topic",
      "based_on": "For news: the real headline/story from the pool above. For explainer/popular_topic: the concept or practice this covers.",
      "event_date": "YYYY-MM-DD if this is a news topic, else empty string",
      "source": "Publication named in the pool above if this is a news topic, else empty string"
    }}
  ]
}}

Return exactly {count} topic objects: roughly half news-reactive (each based on a DIFFERENT story from the pool above), at least 1 explainer, at least 1 popular-topic deep dive."""

    response = client.models.generate_content(model=gemini_model, contents=structure_prompt)
    result = _safe_parse(response.text, {"topics": []})
    topics = result.get("topics", []) if isinstance(result, dict) else []

    # Thread the angle into content_angle — generate_and_send_blog() already
    # reads topic_card["content_angle"] and passes it to the writer (see
    # run_content_generation), so this alone makes the selected article
    # follow through on whichever format was picked, instead of writing
    # generically regardless of what kind of piece this was meant to be.
    for t in topics:
        if t.get("topic_type") == "news" and t.get("based_on"):
            t["content_angle"] = (
                f"This piece is a direct response to real, current news: "
                f"{t['based_on']} ({t.get('event_date', '')}, per {t.get('source', 'reporting')}). "
                f"Reference this specific event explicitly early in the article and explain "
                f"concretely what it means for the reader — do not write generic evergreen advice."
            )
        elif t.get("based_on"):
            t["content_angle"] = (
                f"This is an evergreen explainer on: {t['based_on']}. Write clear, educational "
                f"content that teaches the reader this concept from first principles — do not "
                f"frame it as a reaction to a news event, there isn't one."
            )

    print(
        f"[Topics] suggest_simple_topics — {len(topics)} topics generated for "
        f"{website_name!r} (grounding chunks: {chunk_count})"
    )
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

    If the topics already carry `based_on` (suggest_simple_topics' real,
    grounded news anchor), this builds the sentence directly from that data
    locally — no extra Gemini call, and no risk of re-introducing an
    ungrounded guess on top of an already-real topic. Falls back to the old
    ungrounded Gemini call only for topics without it (e.g. from the
    unrelated Blog-tab research pipeline, which doesn't set `based_on`).
    """
    topics = topics or []
    based_on_list = [t.get("based_on", "") for t in topics[:3] if t.get("based_on")]
    if based_on_list:
        first = based_on_list[0]
        return f"In the news right now: {first}."[:300]

    titles = ", ".join(t.get("title", "") for t in topics[:5])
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
