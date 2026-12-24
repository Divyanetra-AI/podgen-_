"""
Content Generator — single-responsibility module that builds the article
prompt and parses the structured full-article response.

No imports from main.py, database.py, or any route file.
"""
from __future__ import annotations

import json
import logging
from typing import List

logger = logging.getLogger("contentai.content_generator")

_ARTICLE_DELIM = "===ARTICLE==="


def _strip_fences(text: str) -> str:
    text = text.strip()
    for fence in ("```json", "```JSON", "```"):
        if text.startswith(fence):
            text = text[len(fence):].strip()
            if text.endswith("```"):
                text = text[:-3].strip()
            break
    return text


def _safe_parse(text: str) -> dict:
    stripped = _strip_fences(text)
    try:
        return json.loads(stripped)
    except Exception as exc:
        # Salvage the outermost {...} block in case of a stray leading/trailing
        # sentence that _strip_fences (fence-only) doesn't catch.
        start, end = stripped.find("{"), stripped.rfind("}")
        candidate = stripped[start:end + 1] if start != -1 and end > start else stripped
        try:
            return json.loads(candidate)
        except Exception:
            pass
        # The model's JSON mode still occasionally leaves an unescaped quote or
        # similar inside a long string value — repair_json tolerates exactly
        # this class of near-valid JSON rather than giving up entirely.
        try:
            from json_repair import repair_json
            repaired = json.loads(repair_json(candidate))
            if repaired:
                return repaired
        except Exception:
            pass
        logger.warning("JSON parse failed (%s) | snippet: %.300s", exc, text)
        return {}


def generate_article(
    model,
    topic: str,
    keywords: List[str],
    website_name: str,
    tone: str = "professional",
    target_words: int = 1500,
    content_angle: str = "",
    internal_links: List[dict] | None = None,
    external_sources: List[dict] | None = None,
    evidence: List[dict] | None = None,
) -> dict:
    """
    Call the model to produce a fully-structured SEO article.

    evidence: checked facts from evidence_service.verify_topic_evidence()
    ([{"claim", "url"}, ...]). None = the original behaviour, unchanged.
    A list (even an empty one) switches on Topic Engine v2's rule: the only
    specific figures the article may state are the ones in this list.
    Returns a dict with keys:
      seo_title, meta_description, primary_keyword, keywords,
      reading_time, word_count, table_of_contents,
      article_content, faq, cta, hashtags

    content_angle: the unique hook/perspective from the Topic Research Agent
    (e.g. tying a real current trend to this brand's expertise) — passed
    through so the angle that made the topic attention-worthy survives into
    the actual writing instead of getting written generically.

    internal_links: [{"title": ..., "slug": ...}, ...] of the client's own
    recently-published posts (from published_content_db.db_list_published_content)
    — offered as candidates for the writer to link to naturally where
    genuinely relevant, not forced into every article.

    external_sources: [{"title": ..., "url": ...}, ...] real, currently-live
    authoritative pages (from ai_research_service.find_authoritative_sources,
    a grounded search call) — same "offer real candidates, never let the
    model invent its own" pattern as internal_links. Outbound links to
    fabricated URLs are worse than no outbound links at all (dead/wrong
    citations actively hurt trust), so the model is never asked to produce
    a URL on its own here.
    """
    kw_str = ", ".join(keywords[:8]) if keywords else "identify the most relevant keywords"
    print(f"[Content] building prompt for topic: {topic!r}")

    angle_line = f"\nContent angle (the hook that makes this topic timely/distinct — build the article around it): {content_angle}" if content_angle else ""

    links_line = ""
    if internal_links:
        candidates = "\n".join(f'  - "{l["title"]}" → /blog/{l["slug"]}' for l in internal_links[:8] if l.get("title") and l.get("slug"))
        if candidates:
            links_line = f"""

Internal link candidates — this brand's own recently-published posts. Where
genuinely relevant to a sentence you're already writing, link to 1-3 of them
as Markdown links (e.g. [anchor text](/blog/{{slug}})) using natural anchor
text. Do NOT force a link where there's no real relevance, and never invent
a slug not listed here:
{candidates}"""

    external_links_line = ""
    if external_sources:
        ext_candidates = "\n".join(f'  - "{s["title"]}" → {s["url"]}' for s in external_sources[:4] if s.get("title") and s.get("url"))
        if ext_candidates:
            external_links_line = f"""

External source candidates — real, currently-live authoritative pages found
via search. Cite 1-3 of them naturally as outbound Markdown links (e.g.
[specific claim or term](url)) at the point where you reference the fact or
idea they support — this is what search engines and AI answer engines weigh
as a trust signal. Do NOT force one in where nothing you're writing actually
relates to it, and NEVER write a URL that isn't in this list — an invented
citation is worse than no citation:
{ext_candidates}"""

    # Topic Engine v2: two prompt lines used to contradict each other — one
    # said never state an unsupported figure, the other said "include
    # statistics throughout", and the model resolved that by inventing them.
    # With an evidence list the figure rule is explicit and checkable.
    if evidence is not None:
        fact_lines = "\n".join(
            f"  - {f['claim']} (source: {f['url']})"
            for f in evidence if f.get("claim") and f.get("url")
        )
        if fact_lines:
            evidence_line = f"""

Verified facts — checked word for word against the source pages. These are
the ONLY specific numbers, percentages, money amounts or statistics you may
state. Cite the source as a Markdown link where you use one:
{fact_lines}"""
        else:
            evidence_line = """

No verified figures are available for this topic. Do NOT state any specific
statistic, percentage, money amount or survey result — write qualitatively."""
        expertise_rule = """- Write from genuine, specific expertise: concrete examples and precise
  claims beat generic statements. Any specific number, percentage, money
  amount or statistic MUST come from the verified facts above — if it isn't
  there, don't state it; never invent a study, survey or figure."""
        body_rule = (
            "Include concrete examples and real use cases throughout; any statistic must come from\n"
            "the verified facts above."
        )
    else:
        evidence_line = ""
        expertise_rule = """- Write from genuine, specific expertise: concrete examples, real numbers,
  and precise claims beat generic statements. Never state a specific
  statistic, date, or fact you cannot support — vague ("many businesses...")
  is safer than a confident-sounding invented specific."""
        body_rule = "Include specific examples, statistics, and real use cases throughout."

    # article_content is deliberately requested OUTSIDE the JSON object, as
    # raw Markdown after a plain-text delimiter — not as a JSON string value.
    # Long free-text with embedded quotes/apostrophes is exactly what breaks
    # JSON escaping in practice (reproduced directly: the model's own JSON
    # mode still emits occasional unescaped quotes inside long string fields).
    # Keeping metadata (short fields) as JSON and the article as plain text
    # eliminates that whole failure class rather than hoping escaping works.
    prompt = f"""You are a senior SEO content writer creating a publication-ready article for {website_name}.

Topic: {topic}
Target keywords: {kw_str}
Tone: {tone}
Target length: ~{target_words} words
Brand: {website_name}{angle_line}{links_line}{external_links_line}{evidence_line}

SEO and trust requirements — these affect how search engines and AI answer
engines (Google AI Overviews, ChatGPT, Perplexity) rank and cite this piece,
not just how it reads:
- Weave 2-3 of the target keywords above naturally into H2 section headings
  themselves, not just the body text under them — do not force it into every
  heading, only where it reads naturally.
{expertise_rule}
- Keep it broadly readable: vary sentence length, avoid stacking more than
  one jargon term per sentence, and keep paragraphs to 2-4 sentences so the
  piece stays scannable, not a wall of text.

Respond in exactly this two-part format:

PART 1 — a JSON object (no markdown fences around it):
{{
  "seo_title": "SEO-optimized title under 65 characters with primary keyword near the start",
  "meta_description": "150-160 char meta description with primary keyword and clear value proposition",
  "primary_keyword": "main 2-4 word keyword phrase",
  "keywords": ["kw1", "kw2", "kw3", "kw4", "kw5", "kw6"],
  "reading_time": "X min read",
  "word_count": {target_words},
  "table_of_contents": ["Introduction", "Section 2 heading", "Section 3 heading", "Section 4 heading", "Frequently Asked Questions", "Conclusion"],
  "faq": [
    {{"question": "Most common beginner question about {topic}?", "answer": "Clear, thorough 2-3 sentence answer."}},
    {{"question": "Second common question about {topic}?", "answer": "Clear, thorough 2-3 sentence answer."}},
    {{"question": "Third common question about {topic}?", "answer": "Clear, thorough 2-3 sentence answer."}},
    {{"question": "Fourth common question about {topic}?", "answer": "Clear, thorough 2-3 sentence answer."}}
  ],
  "cta": "One compelling, specific call-to-action sentence tailored to {website_name}'s audience",
  "hashtags": ["#hashtag1", "#hashtag2", "#hashtag3", "#hashtag4", "#hashtag5", "#hashtag6", "#hashtag7", "#hashtag8"]
}}

PART 2 — on the line immediately after the JSON, write exactly the delimiter
"{_ARTICLE_DELIM}" alone on its own line, then the full article as plain
Markdown text (NOT inside the JSON, NOT quoted, NOT escaped):

# {topic}

## Introduction
[Write a compelling 2-3 paragraph introduction that hooks the reader and previews the value of the article.]

## [Section 2 — first main concept with practical depth]
[200-300 words. Include bullet points or numbered lists where appropriate.]

### [Sub-section if needed]
[Specific details, example, or use case.]

## [Section 3 — second main concept]
[200-300 words. Include a real-world example or case study.]

## [Section 4 — actionable strategies or tips]
[Numbered list of 5-7 practical, immediately actionable tips.]

## Conclusion
[Strong summary of key takeaways — 2-3 paragraphs. Reinforce the primary keyword naturally.]

CRITICAL: the article must be complete, well-structured Markdown targeting {target_words} words.
Use ## for H2 sections, ### for H3 sub-sections, **bold** for key terms, and - for bullet lists.
{body_rule} Quotes, apostrophes, and
special characters in the article are fine to use naturally — this part is plain text, not JSON."""

    try:
        raw = model.generate_content(
            prompt,
            generation_config={"response_mime_type": "text/plain"},
        ).text
    except Exception as exc:
        logger.warning("generate_article: request failed (%s), retrying", exc)
        raw = model.generate_content(prompt).text
    print(f"[Content] response received ({len(raw)} chars)")

    if _ARTICLE_DELIM in raw:
        meta_part, article_part = raw.split(_ARTICLE_DELIM, 1)
        result = _safe_parse(meta_part)
        article_content = article_part.strip()
    else:
        # Model ignored the two-part format — fall back to whole-response
        # JSON parsing (the old behaviour) before giving up entirely.
        logger.warning("generate_article: delimiter missing from response, falling back to JSON-only parse")
        result = _safe_parse(raw)
        article_content = result.get("article_content", "") if result else ""

    if not result or not article_content:
        logger.warning("generate_article: parse yielded no article — using raw text as article body")
        result = {
            "seo_title":          topic[:65],
            "meta_description":   f"Complete guide to {topic} for {website_name}.",
            "primary_keyword":    topic,
            "keywords":           keywords[:6] if keywords else [topic],
            "reading_time":       f"{max(1, target_words // 250)} min read",
            "word_count":         target_words,
            "table_of_contents":  ["Introduction", "Main Content", "Conclusion"],
            "faq":                [],
            "cta":                f"Start applying these insights for {website_name} today.",
            "hashtags":           [f"#{w}" for w in topic.lower().split()[:6]],
        }
        article_content = raw

    result["article_content"] = article_content
    return result


def rewrite_unsupported_figures(model, article: str, figures: List[str]) -> str:
    """
    Topic Engine v2 draft check: ask the model to reword ONLY the sentences
    that state `figures` (numbers not found in the verified facts) so they no
    longer state them, leaving the rest of the article as it was. Returns the
    original article unchanged if the call fails or comes back implausibly
    short, so this can never lose a draft.
    """
    if not figures or not article:
        return article
    prompt = f"""Below is a Markdown article. These figures appear in it but are NOT supported
by any verified source: {", ".join(figures)}

Rewrite ONLY the sentences, headings or list items that state one of these
figures so they no longer state it — use accurate qualitative wording instead
(e.g. "a large share", "several", "many teams"). Do not add any new numbers.
Keep every other sentence, heading, link and the Markdown structure exactly
as it is. Return ONLY the full rewritten Markdown article, nothing else.

{article}"""
    try:
        new = (model.generate_content(
            prompt, generation_config={"response_mime_type": "text/plain"},
        ).text or "").strip()
    except Exception as exc:
        logger.warning("rewrite_unsupported_figures failed: %s", exc)
        return article
    new = _strip_fences(new) if new.startswith("```") else new
    if len(new) < 0.6 * len(article):
        logger.warning("rewrite_unsupported_figures: rewrite too short (%d vs %d chars), kept original",
                       len(new), len(article))
        return article
    return new
