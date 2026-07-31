"""
Ads Agent Service — drafts paid ad campaign proposals for Zernio's Ads API
and summarizes live campaign performance.

v1 safety model (see /Users/navnitnaman/.claude/plans/snappy-waddling-pond.md):
this module only ever produces a *proposal* — it never calls
zernio_service.create_ad() itself. Launch happens only after an explicit
WhatsApp APPROVE AD reply (main.py's webhook), which re-validates the budget
against the client's max_ad_budget_daily ceiling independently of whatever
this module proposed. Treat every number this module returns as a suggestion,
not a guarantee — the ceiling is enforced in code below AND again at launch.

No imports from main.py, routes, or DB helpers — plain arguments only.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

import google.generativeai as genai

from research_agent import _safe_parse

logger = logging.getLogger("contentai.ads_agent_service")

_GEMINI_MODEL_DEFAULT = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")

_ALLOWED_GOALS = {"awareness", "traffic", "engagement", "conversions"}

# Meta targeting also supports an "interests" array of Zernio-specific
# {id, name} pairs, but there's no confirmed way for the agent to look up
# valid interest IDs — guessing them would just produce API errors, so v1
# only targets age range + country, which both platforms support today.
# LinkedIn's Ads API doesn't support B2B targeting (job title/seniority/
# company size) via Zernio yet either — see docs.zernio.com/platforms.


def propose_ad_campaign(
    workflow: dict,
    niche_json: dict,
    audience_json: dict,
    business_name: str,
    max_daily_budget: float,
    connected_platforms: list,
    api_key: str,
    gemini_model: str = _GEMINI_MODEL_DEFAULT,
    duration_days: int = 7,
) -> Optional[dict]:
    """
    Draft one ad campaign proposal promoting an already-approved blog, on one
    of the client's connected ad platforms. Returns None if there's nothing
    sensible to propose (no connected platforms, no budget ceiling set, or
    generation fails) — callers should treat that as "skip the ad proposal
    for this blog," never as a reason to block the underlying publish flow.

    Reuses already-generated content (blog_json, linkedin_post, cover image)
    as creative source material and the client's existing onboarding
    research (niche_json/audience_json) for targeting — no new scraping or
    research call needed.
    """
    if not connected_platforms or max_daily_budget is None or max_daily_budget <= 0:
        return None

    blog = workflow.get("blog_json") or {}
    topic = workflow.get("selected_topic") or blog.get("seo_title") or ""
    if not topic:
        return None

    try:
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel(gemini_model)

        platforms_line = ", ".join(connected_platforms)
        demographics = (audience_json or {}).get("demographics", {})
        website_url = workflow.get("url", "")
        prompt = f"""You are a paid-ads strategist proposing ONE ad campaign for {business_name} to promote a blog post they just published.

Business website: {website_url}
Blog: "{topic}"
Blog summary: {blog.get("meta_description", "")}
Business niche: {(niche_json or {}).get("niche", "")}
Primary audience: {(audience_json or {}).get("primary_audience", "")}
Audience age range: {demographics.get("age_range", "unknown")}
Audience pain points: {", ".join((audience_json or {}).get("pain_points", [])[:3])}

Infer the business's actual country/market from its website domain and content above (e.g. a ".in" domain or an India-focused business name means target India, not a default like the US) — get this right, it matters more than anything else in targeting.

Client's connected ad platforms (pick exactly ONE, whichever fits best): {platforms_line}
Maximum allowed daily budget: {max_daily_budget} (NEVER propose above this)

Return ONLY raw JSON — no markdown fences, no extra text:
{{
  "platform": "one of: {platforms_line}",
  "name": "short internal campaign name, under 60 chars",
  "goal": "one of: awareness, traffic, engagement, conversions",
  "daily_budget": number (<= {max_daily_budget}),
  "duration_days": number (3-14),
  "headline": "ad headline, under 40 characters",
  "body": "ad body text, 1-2 sentences",
  "call_to_action": "one of: LEARN_MORE, SHOP_NOW, SIGN_UP, SUBSCRIBE",
  "age_min": number (18-65),
  "age_max": number (18-65, >= age_min),
  "countries": ["ISO country code(s) most relevant to this audience"],
  "summary": "one short paragraph, plain English, explaining this proposal and why it fits the blog/audience — this gets sent directly to the client on WhatsApp, so make it clear and concrete, not generic"
}}"""
        response = model.generate_content(prompt)
        result = _safe_parse(response.text, {})
        if not isinstance(result, dict) or not result.get("platform"):
            return None

        platform = result["platform"].strip()
        if platform not in connected_platforms:
            platform = connected_platforms[0]  # model didn't follow instructions — fall back rather than reject

        goal = (result.get("goal") or "traffic").strip().lower()
        if goal not in _ALLOWED_GOALS:
            goal = "traffic"

        # Hard ceiling enforced here in code — never trust the model's own arithmetic alone.
        budget_amount = min(float(result.get("daily_budget") or 0) or max_daily_budget, max_daily_budget)
        if budget_amount <= 0:
            budget_amount = max_daily_budget

        days = result.get("duration_days") or duration_days
        try:
            days = max(3, min(14, int(days)))
        except (TypeError, ValueError):
            days = duration_days
        start = datetime.now(timezone.utc) + timedelta(days=1)
        end = start + timedelta(days=days - 1)

        creative = {
            "headline":       (result.get("headline") or topic)[:40],
            "body":           result.get("body") or blog.get("meta_description", ""),
            "imageUrl":       workflow.get("blog_cover_url", ""),
            "landingPageUrl": workflow.get("url", ""),
        }
        if platform == "metaads":
            creative["callToAction"] = result.get("call_to_action") or "LEARN_MORE"

        targeting: dict = {"countries": result.get("countries") or []}
        if platform == "metaads":
            targeting["age_min"] = result.get("age_min", 25)
            targeting["age_max"] = result.get("age_max", 55)

        return {
            "platform":       platform,
            "name":           (result.get("name") or topic)[:60],
            "goal":           goal,
            "budget":         {"amount": round(budget_amount, 2), "type": "daily"},
            "schedule":       {"startDate": start.strftime("%Y-%m-%d"), "endDate": end.strftime("%Y-%m-%d")},
            "creative":       creative,
            "targeting":      targeting,
            "summary":        result.get("summary") or "",
        }
    except Exception as exc:
        logger.warning("propose_ad_campaign failed for %r: %s", business_name, exc)
        return None


def summarize_campaign_performance(campaigns: list) -> str:
    """
    Plain-string digest of live campaigns' cached metrics for the periodic
    WhatsApp update — no Gemini call needed, this is just formatting.
    Returns "" if there's nothing worth reporting.
    """
    live = [c for c in campaigns if c.get("status") == "live" and c.get("metrics")]
    if not live:
        return ""

    lines = ["📊 Ad campaign performance:"]
    for c in live:
        m = c.get("metrics") or {}
        spend = m.get("spend", 0)
        impressions = m.get("impressions", 0)
        clicks = m.get("clicks", 0)
        roas = m.get("roas")
        line = f"• {c.get('name', c.get('platform', 'Campaign'))}: ₹{spend} spent, {impressions} impressions, {clicks} clicks"
        if roas is not None:
            line += f", {roas}x ROAS"
        lines.append(line)
    return "\n".join(lines)
