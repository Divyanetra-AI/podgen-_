"""
Content Generator — single-responsibility module that builds the Gemini prompt
and parses the structured full-article response.

No imports from main.py, database.py, or any route file.
"""
from __future__ import annotations

import json
import logging
from typing import List

logger = logging.getLogger("contentai.content_generator")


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
    try:
        return json.loads(_strip_fences(text))
    except Exception as exc:
        logger.warning("JSON parse failed (%s) | snippet: %.300s", exc, text)
        return {}


def generate_article(
    model,
    topic: str,
    keywords: List[str],
    website_name: str,
    tone: str = "professional",
    target_words: int = 1500,
) -> dict:
    """
    Call Gemini to produce a fully-structured SEO article.
    Returns a dict with keys:
      seo_title, meta_description, primary_keyword, keywords,
      reading_time, word_count, table_of_contents,
      article_content, faq, cta, hashtags
    """
    kw_str = ", ".join(keywords[:8]) if keywords else "identify the most relevant keywords"
    print(f"[Content] building Gemini prompt for topic: {topic!r}")

    prompt = f"""You are a senior SEO content writer creating a publication-ready article for {website_name}.

Topic: {topic}
Target keywords: {kw_str}
Tone: {tone}
Target length: ~{target_words} words
Brand: {website_name}

Return ONLY raw JSON — no markdown fences, no extra text:
{{
  "seo_title": "SEO-optimized title under 65 characters with primary keyword near the start",
  "meta_description": "150-160 char meta description with primary keyword and clear value proposition",
  "primary_keyword": "main 2-4 word keyword phrase",
  "keywords": ["kw1", "kw2", "kw3", "kw4", "kw5", "kw6"],
  "reading_time": "X min read",
  "word_count": {target_words},
  "table_of_contents": [
    "Introduction",
    "Section 2 heading",
    "Section 3 heading",
    "Section 4 heading",
    "Frequently Asked Questions",
    "Conclusion"
  ],
  "article_content": "# {topic}\\n\\n## Introduction\\n\\n[Write a compelling 2-3 paragraph introduction that hooks the reader and previews the value of the article.]\\n\\n## [Section 2 — first main concept with practical depth]\\n\\n[200-300 words. Include bullet points or numbered lists where appropriate.]\\n\\n### [Sub-section if needed]\\n\\n[Specific details, example, or use case.]\\n\\n## [Section 3 — second main concept]\\n\\n[200-300 words. Include a real-world example or case study.]\\n\\n## [Section 4 — actionable strategies or tips]\\n\\n[Numbered list of 5-7 practical, immediately actionable tips.]\\n\\n## Conclusion\\n\\n[Strong summary of key takeaways — 2-3 paragraphs. Reinforce the primary keyword naturally.]",
  "faq": [
    {{"question": "Most common beginner question about {topic}?", "answer": "Clear, thorough 2-3 sentence answer."}},
    {{"question": "Second common question about {topic}?", "answer": "Clear, thorough 2-3 sentence answer."}},
    {{"question": "Third common question about {topic}?", "answer": "Clear, thorough 2-3 sentence answer."}},
    {{"question": "Fourth common question about {topic}?", "answer": "Clear, thorough 2-3 sentence answer."}}
  ],
  "cta": "One compelling, specific call-to-action sentence tailored to {website_name}'s audience",
  "hashtags": ["#hashtag1", "#hashtag2", "#hashtag3", "#hashtag4", "#hashtag5", "#hashtag6", "#hashtag7", "#hashtag8"]
}}

CRITICAL: article_content must be a complete, well-structured markdown article targeting {target_words} words.
Use ## for H2 sections, ### for H3 sub-sections, **bold** for key terms, and - for bullet lists.
Include specific examples, statistics, and real use cases throughout."""

    raw = model.generate_content(prompt).text
    print(f"[Content] Gemini response received — parsing JSON ({len(raw)} chars)")

    result = _safe_parse(raw)

    if not result or not result.get("article_content"):
        logger.warning("JSON parse yielded empty result — using raw text as article body")
        result = {
            "seo_title":          topic[:65],
            "meta_description":   f"Complete guide to {topic} for {website_name}.",
            "primary_keyword":    topic,
            "keywords":           keywords[:6] if keywords else [topic],
            "reading_time":       f"{max(1, target_words // 250)} min read",
            "word_count":         target_words,
            "table_of_contents":  ["Introduction", "Main Content", "Conclusion"],
            "article_content":    raw,
            "faq":                [],
            "cta":                f"Start applying these insights for {website_name} today.",
            "hashtags":           [f"#{w}" for w in topic.lower().split()[:6]],
        }

    return result
