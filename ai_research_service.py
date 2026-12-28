"""
AI Research Service — orchestrates the four research agents into a single pipeline call.

No imports from main.py; receives Gemini config as plain arguments so it can be
called from any FastAPI route without coupling.
"""
from __future__ import annotations

import logging
import os
import re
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

# Words that start a sentence or are generic enough that treating them as a
# named actor produces noise ("The", "How", "Why" lead most headlines).
_ENTITY_STOPWORDS = {
    "The", "This", "That", "These", "Those", "How", "Why", "What", "When",
    "Where", "Who", "New", "Enterprise", "AI", "Data", "Report", "Study",
    "Guide", "Best", "Top", "First", "Global", "Industry", "Business",
    "Companies", "Teams", "Leaders", "Fixing", "Building", "Moving", "Beyond",
    "Inside", "Behind", "Meet", "Learn", "Understanding", "Introducing",
    "It", "Its", "Means", "Is", "Are", "Will", "Can", "Should", "Live",
}


def _extract_entities(texts: list, min_topics: int = 2, protected: set | None = None) -> list:
    """
    Pull the named actors (companies, regulators, institutions) that keep
    RECURRING across past topics — e.g. OpenAI appearing in 7 of 25 recent
    topics, IBM in 5, "EU AI Act" in 3.

    Deliberately a deterministic heuristic, not an LLM call: this runs on
    every topic generation, and asking a model to "be diverse" is a request
    it can quietly ignore, whereas handing it a computed list of
    already-overused names is a constraint it cannot.

    Recurrence (appearing in >= min_topics DISTINCT topics) is what makes
    this work on Title Case headlines. Naive capitalised-run matching can't
    tell a named actor from ordinary title words, because in a headline
    almost every word is capitalised — verified directly against real
    history, where it returned junk like "Multi-Agent LLMs Fail Like Human
    Institutions Cambridge University Study Finds". A one-off title phrase
    appears in exactly one topic; a genuinely over-covered actor shows up
    again and again, which is precisely the thing worth suppressing.

    `protected` holds the client's OWN domain vocabulary (niche, pillars,
    custom topics). Those recur by design and must never be suppressed —
    without this guard, an AI company's list came back containing "LLMs"
    and "High-Stakes", and steering the model away from those would gut the
    client's actual subject matter instead of just varying which companies
    get written about.
    """
    import re
    from collections import defaultdict

    protected_lower = {p.lower() for p in (protected or set())}
    topics_per_name: dict = defaultdict(set)
    for idx, text in enumerate(texts):
        if not text:
            continue
        # Capitalised runs, capped at 3 words — org/regulation names are
        # short ("EU AI Act", "Carnegie Mellon", "Palo Alto Networks");
        # anything longer is a sentence fragment, not an actor.
        for match in re.findall(r"\b[A-Z][A-Za-z0-9.&-]*(?:\s+[A-Z][A-Za-z0-9.&-]*){0,3}", text):
            parts = [p for p in match.split() if p and p not in _ENTITY_STOPWORDS]
            if not parts:
                continue
            # Emit every 1-to-3-word sub-phrase, not just the whole run: the
            # same actor shows up with different trailing words each time
            # ("OpenAI Partner", "OpenAI Pauses Astra"), so matching only
            # full runs never groups them. Sub-phrases let the bare name
            # ("OpenAI") accumulate across all of its appearances.
            for size in (1, 2, 3):
                for start in range(len(parts) - size + 1):
                    name = " ".join(parts[start:start + size])
                    if len(name) < 2 or name in _ENTITY_STOPWORDS:
                        continue
                    # Single generic capitalised words are headline noise;
                    # keep only real acronyms/brands (IBM, FTC, OpenAI —
                    # all-caps or an internal capital).
                    if size == 1 and not (name.isupper() or any(c.isupper() for c in name[1:])):
                        continue
                    topics_per_name[name].add(idx)

    recurring = [
        (n, len(ids)) for n, ids in topics_per_name.items()
        if len(ids) >= min_topics
        and n.lower() not in protected_lower
        # Also drop anything that is merely a word inside the client's own
        # domain vocabulary ("LLM" inside "LLMs and agentic AI").
        and not any(n.lower() in p for p in protected_lower)
    ]
    recurring.sort(key=lambda x: x[1], reverse=True)
    return [n for n, _ in recurring]


# How the writer should approach each topic type — threaded into the selected
# topic's content_angle (see suggest_simple_topics and topic_engine.py).
_ANGLE_BY_TYPE = {
    "news": lambda t: (
        f"This piece is a direct response to real, current news: "
        f"{t.get('based_on', '')} ({t.get('event_date', '')}, per {t.get('source', 'reporting')}). "
        f"Reference this specific event explicitly early in the article and explain "
        f"concretely what it means for the reader — do not write generic evergreen advice."
    ),
    "explainer": lambda t: (
        f"This is an evergreen explainer on: {t.get('based_on', '')}. Write clear, educational "
        f"content that teaches the reader this concept from first principles — do not "
        f"frame it as a reaction to a news event, there isn't one."
    ),
    "popular_topic": lambda t: (
        f"This is a deep dive on {t.get('based_on', '')}, a topic genuinely popular and widely "
        f"discussed in this space right now. Assume the reader has heard the term but wants real "
        f"depth and nuance — not a beginner's first-principles explainer."
    ),
    "comparison": lambda t: (
        f"This is a comparison piece: {t.get('based_on', '')}. Give the reader a genuinely useful "
        f"decision framework with real tradeoffs — do not hedge with a wishy-washy 'it depends'; "
        f"help them actually decide by the end of the article."
    ),
    "how_to": lambda t: (
        f"This is a practical how-to guide on: {t.get('based_on', '')}. Give concrete, actionable "
        f"steps the reader can actually follow — real specifics, not abstract advice."
    ),
    "mythbust": lambda t: (
        f"This piece corrects a common misconception or mistake: {t.get('based_on', '')}. Take a "
        f"clear, confident stance on what's actually true — do not hedge or both-sides it."
    ),
    "prediction": lambda t: (
        f"This is a forward-looking prediction piece on: {t.get('based_on', '')}. Commit to a "
        f"genuine, specific stance on where this is heading — avoid vague, safe hedging."
    ),
    # Topic Engine v2 (Phase 2): topics built from a question this client's
    # audience actually asks (see topic_engine.py).
    "audience_question": lambda t: (
        f"This piece directly answers a question this audience actually asks: "
        f"{t.get('audience_question') or t.get('based_on', '')}. Lead with a clear, practical answer, "
        f"then the detail — anchored to the concrete example it is based on: {t.get('based_on', '')}."
    ),
}


def suggest_simple_topics(
    website_name: str,
    api_key: str,
    gemini_model: str = _GEMINI_MODEL_DEFAULT,
    count: int = 10,
    avoid_history: Optional[list] = None,
    context: str = "",
    niche_profile: Optional[dict] = None,
    audience_profile: Optional[dict] = None,
    custom_topics: Optional[list] = None,
    engine_v2: bool = False,
) -> list:
    """
    engine_v2 (Topic Engine v2, Phase 1 — off unless the caller passes True):
    keeps each news story's real article link (`sources`), stops forcing a
    statistic into every topic and title, and rewrites any title whose figure
    is not in the research. False keeps every prompt exactly as before.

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

    `custom_topics` (business_profiles.custom_topics) is a client-typed list
    of topics they explicitly want covered (e.g. "AI Agentics", "LLMs",
    "Software Development") — set in Settings, independent of whatever the
    auto-detected niche_profile inferred from their website. Treated as
    REQUIRED coverage areas, not just another hint: these are the one signal
    in this function the client stated directly rather than something an
    agent guessed, so they're weighted at least as heavily as niche_profile
    in both the search step and the selection step.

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

    # Dedup at the STORY level (based_on), not just the title level. A
    # title-only avoid list only catches near-identical sentences — "EU AI
    # Act Transparency Rules" vs "EU AI Act Article 50 Enforcement" read as
    # unrelated strings even though they're the same underlying regulatory
    # story reworded two days apart (confirmed happening in production).
    # based_on is the real story/concept each past title was anchored to, so
    # telling the model "this STORY was already covered" is a far stronger
    # signal than "this SENTENCE was already used" — the model can't dodge
    # it by just rephrasing the same event into a new headline.
    avoid_history = avoid_history or []
    seen_stories: list = []
    for h in avoid_history:
        story = (h.get("based_on") or "").strip()
        if story and story not in seen_stories:
            seen_stories.append(story)
    seen_titles = [h["title"] for h in avoid_history if h.get("title")]

    # The client's own subject matter — never suppressed by the entity
    # diversity rule below, only the ACTORS being written about are.
    protected_terms: set = set(custom_topics or [])
    if niche_profile:
        protected_terms |= set(niche_profile.get("content_pillars") or [])
        protected_terms |= set(niche_profile.get("sub_niches") or [])
        protected_terms |= set(niche_profile.get("key_topics_overview") or [])
        if niche_profile.get("niche"):
            protected_terms.add(niche_profile["niche"])

    # Story-level dedup alone does NOT stop "same actor, different story"
    # repetition, which is the failure clients actually notice: measured on
    # real history, OpenAI appeared in 7 of 25 recent topics, IBM in 5, the
    # EU AI Act in 3 — every one of them a legitimately DIFFERENT story, so
    # the story-level avoid list correctly allowed all of them while the
    # batch still read as "the same news again".
    overused_entities = _extract_entities(
        [f"{h.get('title', '')} {h.get('based_on', '')}" for h in avoid_history],
        protected=protected_terms,
    )

    # Which topics did this client actually PICK vs ignore? Every send is an
    # implicit A/B test they already ran: choosing #3 rejected 1, 2, 4, 5.
    # Only counts runs that were actually answered — an unanswered run means
    # they were busy, not that all 5 topics were bad.
    picked = [h for h in avoid_history if h.get("selected")]
    ignored = [h for h in avoid_history if h.get("answered") and not h.get("selected")]

    avoid_lines = []
    if seen_stories:
        avoid_lines.append(
            "Stories/concepts already covered in recent posts — do NOT select these same "
            "underlying stories again, even reworded into a new headline, unless something "
            "materially NEW has happened since:"
        )
        avoid_lines += [f"  - {s}" for s in seen_stories[:40]]
    if seen_titles:
        avoid_lines.append("Exact titles already used — never repeat these or close paraphrases of them:")
        avoid_lines += [f"  - {t}" for t in seen_titles[:40]]
    if overused_entities:
        avoid_lines.append(
            "Companies/organisations/regulations ALREADY written about repeatedly in recent "
            "posts: " + ", ".join(overused_entities[:12]) + ". "
            "Actively pick stories whose main actor is someone ELSE — a different company, "
            "regulator, researcher or institution. Only return to one of the names above if "
            "the story is genuinely major AND clearly distinct from what was already covered. "
            "This is about varying WHO is written about, not avoiding the client's subject area."
        )
    if picked:
        avoid_lines.append(
            "Topics this client actually CHOSE in past runs (their revealed preference — "
            "aim for this kind of angle again, without repeating the stories themselves):"
        )
        avoid_lines += [f"  - [{p.get('topic_type', '')}] {p.get('title', '')}" for p in picked[:10]]
    # At least 8 ignored topics across at least 2 answered runs: with the
    # 2-page list a single run can show 10, and one run's 9 unpicked topics
    # is one choice, not a pattern.
    if len(ignored) >= 8 and len({h.get("run", i) for i, h in enumerate(ignored)}) >= 2:
        avoid_lines.append(
            "Topics this client was OFFERED but did NOT choose — treat as weak signal only, "
            "de-prioritise this kind of angle when there's a better option:"
        )
        avoid_lines += [f"  - [{i.get('topic_type', '')}] {i.get('title', '')}" for i in ignored[:10]]
    avoid_block = ("\n\n" + "\n".join(avoid_lines)) if avoid_lines else ""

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

    custom_topics = [t for t in (custom_topics or []) if t]
    custom_topics_block = ""
    if custom_topics:
        topics_str = ", ".join(custom_topics)
        custom_topics_block = (
            f"\n\nThe client has EXPLICITLY requested content covering these topics: {topics_str}. "
            f"This is a direct client instruction, not an inference — search for real news in these "
            f"specific areas even if they seem broader than the niche above, and make sure at least "
            f"some of the final batch draws from them."
        )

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
    if engine_v2:
        story_fields_line = (
            "For each story, give: the real headline, the exact date, the source publication, "
            "the full URL of the article you found it in (copied exactly — leave it out rather "
            "than guess), any key figure exactly as the article reports it, and which category "
            "above it falls into."
        )
    else:
        story_fields_line = (
            "For each story, give: the real headline, the exact date, the source publication, "
            "and which category above it falls into."
        )

    research_prompt = f"""You are researching real, current news for {website_name}, a business in this space.
{context_block}{niche_block}{audience_block}{custom_topics_block}
Search broadly and thoroughly for real, specific news from the last 7-14 days relevant to {website_name}'s industry.

Relevance test — apply this to every story before including it: you must be able to say in one line WHY THIS SPECIFIC BUSINESS'S AUDIENCE would care, tied to what they actually do or the problems they actually have (above). "It is a big story in this broad sector" is NOT enough. A giant industry headline that this particular audience has no distinct stake in is worth less here than a smaller, more specific story that speaks directly to their work. Deliberately include specific, less-obvious stories — smaller companies, niche regulators, individual research teams — not only the handful of mega-stories that dominate the sector's headlines this week.

Actively cover a genuine MIX of these categories — do not let any single one dominate:
  - Product launches and feature releases
  - Funding rounds, acquisitions, and M&A
  - Research findings, studies, and industry reports
  - Executive statements, warnings, and predictions
  - Partnerships and integrations
  - Regulatory, policy, or compliance developments

Find as many distinct real stories as you can, up to 100 — but only ones you can actually verify from search. Do NOT invent or pad the list to hit a number; if you can only verify 30, return 30.{avoid_block}

{story_fields_line} Write as a plain numbered list — no JSON, no markdown formatting."""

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
    # here's what it means." And fixing the remaining slots to always be the
    # same 2 formats (explainer + popular-topic) isn't real diversity either
    # — that's just two buckets padded out. Non-news slots now draw from a
    # pool of 6 distinct formats, 1 of each required per batch — so the mix
    # varies batch to batch, not just within one day's send. Only the news
    # slots need the research pool/grounding; the rest are stable domain
    # knowledge, not "as of today" claims, so they're written directly.
    #
    # news_count raised from 2 to 3 (of 5) — feedback on real output was that
    # batches skewed toward "philosophy" (explainer/prediction/myth-bust are
    # inherently idea-driven) over "facts" (a real event/number/named actor).
    # News-reactive topics are the only ones structurally forced to anchor to
    # a specific, dated, real thing, so a majority-news batch reads as more
    # important and less like invented commentary. The 2 remaining non-news
    # slots (below) now also carry their own hard proof-point requirement
    # rather than being pure concept pieces.
    #
    # ...but a FIXED 3 made every batch structurally identical: measured on
    # real history, 5 of the last 6 batches were exactly
    # [news, news, news, non-news, non-news]. Even with genuinely fresh
    # stories, an unchanging rhythm is a large part of why consecutive sends
    # "feel" like the same message. Rotating the ratio on how many past runs
    # exist keeps news dominant on average while making the shape itself
    # vary run to run.
    if count >= 5:
        news_count = (3, 2, 4)[(len(avoid_history) // max(count, 1)) % 3]
    else:
        news_count = min(2, count)
    other_count = max(0, count - news_count)

    niche_pillars_line = ""
    if niche_profile and niche_profile.get("content_pillars"):
        niche_pillars_line = f"\nThis client's content pillars (for non-news ideas): {', '.join(niche_profile['content_pillars'])}."
    audience_questions_line = ""
    if audience_profile and audience_profile.get("top_questions"):
        audience_questions_line = f"\nQuestions this audience actually asks: {', '.join(audience_profile['top_questions'])}."
    custom_topics_line = ""
    if custom_topics:
        custom_topics_line = (
            f"\nThe client has EXPLICITLY requested these topics — treat them as required "
            f"pillars, at least as important as the content pillars above, for BOTH news and "
            f"non-news slots: {', '.join(custom_topics)}."
        )

    # Format history — this is the SELECTION step, so it's the one that
    # actually needs to know which formats were used recently to rotate away
    # from them. Cross-batch format variety was previously only enforced
    # WITHIN one day's 5-topic batch (never repeat a format in the same
    # send) — nothing stopped the same format (e.g. "how-to on security")
    # from showing up again the very next day under a different headline.
    #
    # "news" is deliberately EXCLUDED from this calculation. It is 40-80% of
    # every batch by construction (news_count above), so it always ranked as
    # the single most-overused format — which made this instruction tell the
    # model to avoid news in the same breath the prompt below hard-requires
    # a fixed number of news topics. It spent its steering power on the one
    # slot that cannot move, instead of on the non-news slots it exists to
    # rotate.
    recent_types_line = ""
    if avoid_history:
        type_counts: dict = {}
        for h in avoid_history:
            t = (h.get("topic_type") or "").strip()
            if t and t != "news":
                type_counts[t] = type_counts.get(t, 0) + 1
        overused = sorted(type_counts, key=type_counts.get, reverse=True)[:3]
        if overused:
            recent_types_line = (
                f"\nNon-news formats used most in recent posts — pick OTHER formats from the "
                f"list below over these wherever the research pool allows it: {', '.join(overused)}."
            )

    # Original selection rules (engine_v2=False) — kept byte-for-byte.
    formats_block_v1 = f"""Non-news formats — pick {other_count} DIFFERENT ones from this list. EVERY one of them, not just the news topics, MUST cite a specific real proof point in `based_on` — a real statistic, a named benchmark/study, a concrete named example (a real company, tool, or incident), or a specific quoted figure. A concept description with no real number or named example attached ("the emerging need for X") is NOT acceptable — that reads as philosophy, not fact, which is exactly what this batch must avoid:
  - EXPLAINER: "What is X, and why does it matter" — ground it in a specific real example or stat of X in use/failing, not just a definition. Evergreen topic, non-evergreen proof.
  - POPULAR DEEP DIVE: a specific technique, framework, or practice genuinely popular/searched-for in this space right now — cite real adoption evidence (a named company using it, a real benchmark result), not just "this is popular."
  - COMPARISON: "X vs Y" — two real, named approaches/tools/strategies, with a real number or outcome differentiating them (a benchmark, a cost difference, a documented failure of one) — not a wishy-washy "it depends."
  - HOW-TO: a practical, actionable guide — anchor it to a real, specific problem (cite a real incident, stat, or named case this solves), not abstract advice.
  - MYTH-BUST / MISTAKE: takes a clear stance correcting a common misconception — must cite a specific real case, benchmark, or documented failure that proves the myth wrong, not just an assertion that it's wrong.
  - PREDICTION: a genuine, specific forward-looking view — must be grounded in a real, current data point or trend line that justifies it ("X is already happening at this rate, which leads to Y"), not just an opinion about the future."""
    title_rule_v1 = f"""For every topic, name something real and specific — never vague or generic. Where possible, put the concrete number or named example directly IN THE TITLE, not just in the description — a title that states a real fact ("73% of X still can't Y") reads as important and urgent; a title that only describes a topic ("What is X and why it matters") reads as a generic explainer, even when the underlying research is solid. VARY your phrasing across all {count} titles so the batch doesn't read as templated. Write every title in plain, everyday language — not {website_name}'s own internal product names or jargon."""

    # Topic Engine v2: the old rules REQUIRED a statistic in every topic and
    # asked for the number in the title, with a made-up example ("73% of X
    # still can't Y") that the model copied into real titles. With no search
    # in this step, any figure not already in the research text could only be
    # invented. Now: a concrete named example is still required, but a figure
    # is allowed only if it appears in the research pool above.
    formats_block_v2 = f"""Non-news formats — pick {other_count} DIFFERENT ones from this list. EVERY one of them must be anchored in `based_on` to something concrete and real — a named company, tool, study, incident or practice — not a vague concept ("the emerging need for X"). A figure may appear in `based_on` ONLY if that exact figure is in the research pool above; never supply statistics from memory:
  - EXPLAINER: "What is X, and why does it matter" — grounded in a specific real example of X in use or failing, not just a definition.
  - POPULAR DEEP DIVE: a specific technique, framework, or practice genuinely popular in this space right now — name who is using it.
  - COMPARISON: "X vs Y" — two real, named approaches/tools/strategies, with a clear, concrete difference that helps the reader decide.
  - HOW-TO: a practical, actionable guide anchored to a real, specific problem this audience has.
  - MYTH-BUST / MISTAKE: takes a clear stance correcting a common misconception, backed by a named real case or documented failure.
  - PREDICTION: a specific forward-looking view grounded in a real, current development named in the research pool."""
    title_rule_v2 = f"""For every topic, name something real and specific — never vague or generic. Titles must NOT contain a statistic, percentage or money figure unless that exact figure appears in the research pool above; otherwise make the title specific through the named company, product, regulation or problem instead. VARY your phrasing across all {count} titles so the batch doesn't read as templated. Write every title in plain, everyday language — not {website_name}'s own internal product names or jargon."""
    if engine_v2:
        formats_block, title_rule = formats_block_v2, title_rule_v2
        source_url_field = (
            ',\n      "source_url": "For a news topic: the article URL listed for that story in the pool '
            'above, copied exactly. Empty string if the pool gives none — never write a URL that is not in the pool."'
        )
    else:
        formats_block, title_rule = formats_block_v1, title_rule_v1
        source_url_field = ""

    structure_prompt = f"""Here is a broad pool of real, verified news research for {website_name}'s industry:
{research_text}
{niche_pillars_line}{audience_questions_line}{custom_topics_line}{recent_types_line}{avoid_block}

Build a genuinely DIVERSE batch of {count} blog topics: exactly {news_count} NEWS-REACTIVE topics, and {other_count} more topics each from a DIFFERENT one of the non-news formats below — never repeat a format within one batch.

NEWS-REACTIVE ({news_count} of them): pick from the research pool above, anchored to one specific, real, named story, framed as what it means for the reader. No more than 1 may be a funding/acquisition story. If picking multiple, they must be genuinely different categories (e.g. one product launch, one regulatory move) — not two of the same shape. Skip any story listed above as already covered — if the pool's only strong stories are ones already covered, pick the non-news formats instead rather than rewording an old story into a "new" headline.

{formats_block}

{title_rule}

Return ONLY raw JSON (no markdown fences, no extra text):
{{
  "topics": [
    {{
      "title": "Specific, click-worthy blog post title (under 70 chars)",
      "description": "One sentence: what this covers and why it matters to {website_name}'s audience",
      "category": "News, Explainer, Deep Dive, Comparison, How-To, Myth-Bust, or Prediction",
      "topic_type": "news | explainer | popular_topic | comparison | how_to | mythbust | prediction",
      "based_on": "For news: the real headline/story from the pool above. For others: the concept, comparison, technique, misconception, or trend this covers.",
      "event_date": "YYYY-MM-DD if this is a news topic, else empty string",
      "source": "Publication named in the pool above if this is a news topic, else empty string"{source_url_field}
    }}
  ]
}}

Return exactly {count} topic objects: {news_count} news-reactive (each based on a DIFFERENT story from the pool above), and {other_count} more, each a DIFFERENT non-news format from the list above."""

    response = client.models.generate_content(model=gemini_model, contents=structure_prompt)
    result = _safe_parse(response.text, {"topics": []})
    topics = result.get("topics", []) if isinstance(result, dict) else []
    if engine_v2:
        topics = _v2_ground_topics(topics, research_text, gm, client, gemini_model, website_name)

    # Thread the angle into content_angle — generate_and_send_blog() already
    # reads topic_card["content_angle"] and passes it to the writer (see
    # run_content_generation), so this alone makes the selected article
    # follow through on whichever format was picked, instead of writing
    # generically regardless of what kind of piece this was meant to be.
    for t in topics:
        builder = _ANGLE_BY_TYPE.get(t.get("topic_type", ""))
        if builder and t.get("based_on"):
            t["content_angle"] = builder(t)

    print(
        f"[Topics] suggest_simple_topics — {len(topics)} topics generated for "
        f"{website_name!r} (grounding chunks: {chunk_count})"
    )
    return topics


_URL_RE = re.compile(r"https?://[^\s<>\"'\]\)]+")


def _v2_ground_topics(topics: list, research_text: str, grounding_metadata, client,
                      gemini_model: str, website_name: str) -> list:
    """
    Topic Engine v2 clean-up after the selection step (which has no search):

    - `source_url` is kept as `sources` ONLY if that exact URL appears in the
      grounded research text or the grounding metadata, so the selection step
      cannot invent a link. The deep check (evidence_service) fetches these
      later; nothing here is treated as verified yet.
    - Any title stating a figure that is not in the research text gets one
      rewrite (a single tool-free call for all such titles together). If that
      fails, the title is kept and logged — never silently dropped, since the
      client needs a full list.
    """
    from evidence_service import resolve_urls, unsupported_numbers

    pool_urls = {u.rstrip(".,;:") for u in _URL_RE.findall(research_text or "")}
    for chunk in (getattr(grounding_metadata, "grounding_chunks", None) or []) if grounding_metadata else []:
        web = getattr(chunk, "web", None)
        if web and getattr(web, "uri", None):
            pool_urls.add(web.uri)

    for t in topics:
        if not isinstance(t, dict):
            continue
        url = (t.pop("source_url", "") or "").strip().rstrip(".,;:")
        if url and url in pool_urls:
            t["sources"] = [{"url": url, "title": t.get("source", "") or ""}]
        else:
            if url:
                logger.info("topic source URL not in research pool, dropped: %s", url[:120])
            t["sources"] = []

    # Google's grounding links are temporary redirects; store the real
    # article address instead so the link still works when the deep check
    # (or anyone reading the stored topics) opens it later.
    resolved = resolve_urls([s["url"] for t in topics if isinstance(t, dict) for s in t.get("sources", [])])
    for t in topics:
        if isinstance(t, dict):
            for s in t.get("sources", []):
                s["url"] = resolved.get(s["url"], s["url"])

    bad = [
        (i, t["title"]) for i, t in enumerate(topics)
        if isinstance(t, dict) and t.get("title") and unsupported_numbers(t["title"], research_text)
    ]
    if bad:
        listing = "\n".join(f'{i}: {title}' for i, title in bad)
        prompt = f"""These blog titles for {website_name} state figures that could not be checked
against the research. Rewrite each one WITHOUT any number, percentage or money
amount — keep the same subject and make it specific through the named company,
product, regulation or problem instead. Under 70 characters each.

{listing}

Return ONLY JSON: {{"titles": {{"<number>": "<new title>"}}}}"""
        try:
            from google.genai import types as gt
            resp = client.models.generate_content(
                model=gemini_model, contents=prompt,
                config=gt.GenerateContentConfig(response_mime_type="application/json"),
            )
            new_titles = (_safe_parse(resp.text, {"titles": {}}) or {}).get("titles", {}) or {}
        except Exception as exc:
            logger.warning("title figure rewrite failed: %s", exc)
            new_titles = {}
        for i, old in bad:
            new = (new_titles.get(str(i)) or "").strip()
            if new and not unsupported_numbers(new, research_text):
                topics[i]["title"] = new[:90]
            else:
                logger.warning("title still states an unchecked figure, kept as is: %r", old)
        print(f"[Topics] v2 — rewrote {len(bad)} title(s) with unchecked figures")

    linked = sum(1 for t in topics if isinstance(t, dict) and t.get("sources"))
    print(f"[Topics] v2 — {linked}/{len(topics)} topics kept a source link from the research")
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


def find_authoritative_sources(
    topic: str,
    website_name: str,
    api_key: str,
    gemini_model: str = _GEMINI_MODEL_DEFAULT,
) -> list:
    """
    Grounded search for 2-4 real, currently-live authoritative pages relevant
    to `topic` — passed into content_generator.generate_article() as outbound
    citation candidates (see external_sources there). Never invents URLs
    itself; if the search returns nothing usable, returns [] and the article
    is simply written without outbound citations rather than blocking on it.

    Plain-text response, not JSON — same reason as suggest_simple_topics'
    Step 1: requesting Search grounding and JSON output in the same call
    silently breaks grounding (the model fabricates instead of searching).
    Asking for a simple "Title | URL" line format keeps parsing trivial
    without needing a second structuring call.
    """
    from google import genai as ng
    from google.genai import types as gt

    client = ng.Client(api_key=api_key)

    prompt = f"""Search for 2-4 real, currently-live, authoritative web pages
directly relevant to this topic for {website_name}, a business in this space:

Topic: {topic}

Prefer well-established, credible sources — established publications,
industry bodies, government/edu sites, or widely-recognized reference sites
(e.g. Wikipedia) — over blogs or unknown sites. Only include a page you can
verify actually exists from search; do not guess or pad the list.

Respond as a plain list, one source per line, in exactly this format and
nothing else:
Title of the page | https://the-real-url.com/path"""

    try:
        resp = client.models.generate_content(
            model=gemini_model,
            contents=prompt,
            config=gt.GenerateContentConfig(
                tools=[gt.Tool(google_search=gt.GoogleSearch())],
            ),
        )
        text = (resp.text or "").strip() if resp.candidates else ""
    except Exception as exc:
        logger.warning("find_authoritative_sources failed for %r: %s", topic, exc)
        return []

    sources = []
    for line in text.splitlines():
        line = line.strip().lstrip("-•").strip()
        if "|" not in line:
            continue
        title, _, url = line.partition("|")
        title, url = title.strip(), url.strip()
        if title and url.startswith(("http://", "https://")):
            sources.append({"title": title, "url": url})
    return sources[:4]
