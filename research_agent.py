"""
AI Research Agents — each agent is a single-responsibility Gemini call that
simulates autonomous research behaviour.

Isolated module: no imports from main.py, database.py, or topic_routes.py.
"""
from __future__ import annotations

import json
import logging
from typing import Union

logger = logging.getLogger("contentai.research_agent")


# ── helpers ──────────────────────────────────────────────────────────────────

def _strip_fences(text: str) -> str:
    text = text.strip()
    for fence in ("```json", "```JSON", "```"):
        if text.startswith(fence):
            text = text[len(fence):].strip()
            if text.endswith("```"):
                text = text[:-3].strip()
            break
    return text


def _safe_parse(text: str, fallback: Union[dict, list]) -> Union[dict, list]:
    cleaned = _strip_fences(text)
    try:
        return json.loads(cleaned)
    except Exception:
        pass
    # Bracket-salvage fallback — grounded/search-tool responses are more prone
    # to wrapping the JSON in extra prose despite "ONLY raw JSON" instructions.
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = cleaned.find(open_ch)
        end   = cleaned.rfind(close_ch)
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(cleaned[start:end + 1])
            except Exception:
                continue
    try:
        from json_repair import repair_json
        return json.loads(repair_json(cleaned))
    except Exception as exc:
        logger.warning("JSON parse failed (%s) | raw snippet: %.200s", exc, text)
        return fallback


# ── Agent 1 ───────────────────────────────────────────────────────────────────

class NicheAnalyzerAgent:
    """Understands the domain, content pillars, and competitive landscape."""

    def __init__(self, model):
        self._model = model

    def run(self, website_or_niche: str) -> dict:
        print(f"[Research] Agent 1/4 — NicheAnalyzer running for: {website_or_niche}")
        prompt = f"""You are a professional niche analyst. Analyze this website / niche: "{website_or_niche}"

Return ONLY raw JSON — no markdown fences, no extra text:
{{
  "niche": "identified niche or industry in 3-5 words",
  "sub_niches": ["sub-niche 1", "sub-niche 2", "sub-niche 3"],
  "content_pillars": ["pillar 1", "pillar 2", "pillar 3", "pillar 4"],
  "content_types": ["Tutorial", "Case Study", "Comparison"],
  "competitive_level": "low|medium|high",
  "monetization_potential": "low|medium|high",
  "key_topics_overview": ["broad topic 1", "broad topic 2", "broad topic 3"]
}}"""
        raw = self._model.generate_content(prompt).text
        return _safe_parse(raw, {
            "niche": website_or_niche,
            "sub_niches": [],
            "content_pillars": [],
            "content_types": [],
            "competitive_level": "medium",
            "monetization_potential": "medium",
            "key_topics_overview": [],
        })


# ── Agent 2 ───────────────────────────────────────────────────────────────────

class AudienceProfilerAgent:
    """Builds a detailed audience profile for precise content targeting."""

    def __init__(self, model):
        self._model = model

    def run(self, website_or_niche: str, niche_data: dict) -> dict:
        print("[Research] Agent 2/4 — AudienceProfiler running")
        prompt = f"""You are an audience research specialist. Build a detailed profile for:
Niche / Website: "{website_or_niche}"
Niche context: {json.dumps(niche_data)}

Return ONLY raw JSON — no markdown fences, no extra text:
{{
  "primary_audience": "one-sentence description of the primary reader",
  "demographics": {{
    "age_range": "e.g. 25-45",
    "profession": "common professional backgrounds",
    "experience_level": "beginner|intermediate|advanced|mixed"
  }},
  "pain_points": ["pain point 1", "pain point 2", "pain point 3"],
  "goals": ["goal 1", "goal 2", "goal 3"],
  "content_preferences": ["how-to guides", "quick tips", "deep dives"],
  "top_questions": ["question 1", "question 2", "question 3"],
  "preferred_platforms": ["LinkedIn", "Twitter", "YouTube"]
}}"""
        raw = self._model.generate_content(prompt).text
        return _safe_parse(raw, {
            "primary_audience": f"{website_or_niche} audience",
            "demographics": {},
            "pain_points": [],
            "goals": [],
            "content_preferences": [],
            "top_questions": [],
            "preferred_platforms": [],
        })


# ── Agent 3 ───────────────────────────────────────────────────────────────────

class TrendDetectorAgent:
    """Identifies trending themes, evergreen opportunities, and content gaps."""

    def __init__(self, model):
        self._model = model

    def run(self, website_or_niche: str, audience_data: dict) -> dict:
        print("[Research] Agent 3/4 — TrendDetector running")
        prompt = f"""You are a content trend analyst for the "{website_or_niche}" space.
Primary audience: {audience_data.get("primary_audience", website_or_niche)}
Their top questions: {json.dumps(audience_data.get("top_questions", []))}

Identify high-impact content opportunities.

Return ONLY raw JSON — no markdown fences, no extra text:
{{
  "trending_themes": ["theme 1", "theme 2", "theme 3", "theme 4", "theme 5"],
  "evergreen_topics": ["topic 1", "topic 2", "topic 3"],
  "content_gaps": ["gap 1", "gap 2", "gap 3"],
  "high_traffic_angles": ["angle 1", "angle 2", "angle 3"],
  "underserved_formats": ["format 1", "format 2"],
  "seasonal_hooks": ["hook 1", "hook 2"]
}}"""
        raw = self._model.generate_content(prompt).text
        return _safe_parse(raw, {
            "trending_themes": [],
            "evergreen_topics": [],
            "content_gaps": [],
            "high_traffic_angles": [],
            "underserved_formats": [],
            "seasonal_hooks": [],
        })


# ── Agent 4 ───────────────────────────────────────────────────────────────────

class TopicGeneratorAgent:
    """Generates keyword-rich, audience-targeted blog topic cards."""

    def __init__(self, model):
        self._model = model

    def run(
        self,
        website_or_niche: str,
        niche_data: dict,
        audience_data: dict,
        trend_data: dict,
        count: int = 8,
    ) -> list:
        print(f"[Research] Agent 4/4 — TopicGenerator running — requesting {count} topics")

        trending = ", ".join(trend_data.get("trending_themes", [])[:5])
        gaps     = ", ".join(trend_data.get("content_gaps", [])[:3])
        audience = audience_data.get("primary_audience", website_or_niche)
        pillars  = ", ".join(niche_data.get("content_pillars", [])[:4])
        pains    = ", ".join(audience_data.get("pain_points", [])[:3])

        prompt = f"""You are a senior SEO content strategist for the "{website_or_niche}" niche.

Context:
- Target audience: {audience}
- Content pillars: {pillars}
- Trending themes: {trending}
- Content gaps to fill: {gaps}
- Audience pain points: {pains}

Generate exactly {count} SEO-optimized blog topic cards.
Each card must be specific, actionable, and directly relevant to the niche.

Return ONLY raw JSON — no markdown fences, no extra text:
{{
  "topics": [
    {{
      "title": "Specific, click-worthy blog post title (max 70 chars)",
      "category": "Tutorial|Trends|Guide|Case Study|Comparison|Tips|Strategy|Review|Interview|News",
      "seo_score": 82,
      "description": "2 sentences: what this post covers and who it helps",
      "target_audience": "specific audience segment this post serves",
      "primary_keyword": "main SEO keyword phrase (2-4 words)",
      "secondary_keywords": ["keyword 2", "keyword 3", "keyword 4"],
      "search_intent": "informational|commercial|transactional|navigational",
      "difficulty": "easy|medium|hard",
      "traffic_potential": "low|medium|high",
      "content_angle": "the unique hook or perspective that makes THIS post different from competitors"
    }}
  ]
}}

All {count} topics must be unique, specific to the niche, and immediately actionable."""

        raw = self._model.generate_content(prompt).text
        result = _safe_parse(raw, {"topics": []})
        topics = result.get("topics", []) if isinstance(result, dict) else []
        print(f"[Research] AI response received — {len(topics)} topic cards generated")
        return topics
