"""
GBP Grader Service — deterministic scoring of a public Google Business
Profile listing (from places_service.py's data), plus a Gemini-narrated
summary.

Scoring is rule-based, not AI-guessed, so the same listing always produces
the same score and issue list — the only AI step is turning that fixed list
into a readable paragraph. Deliberately limited to what the public Places
API can actually see: it can't tell whether a business description is set
(that field is only visible to the listing's own owner, not exposed here),
so this only flags gaps a Maps visitor can genuinely observe.
"""
from __future__ import annotations

import logging

import google.generativeai as genai

logger = logging.getLogger("contentai.gbp_grader_service")


def grade_listing(details: dict) -> dict:
    """Score a Places Details result out of 100 and list concrete issues."""
    issues: list[str] = []
    score = 100

    if not details.get("website"):
        issues.append("No website linked on your Google listing — you're sending interested customers nowhere.")
        score -= 20
    if not details.get("formatted_phone_number"):
        issues.append("No phone number listed — customers searching on mobile can't tap to call.")
        score -= 15

    review_count = details.get("user_ratings_total", 0) or 0
    if review_count == 0:
        issues.append("Zero reviews — a listing with no reviews loses almost every comparison against a competitor with even a handful.")
        score -= 25
    elif review_count < 10:
        issues.append(f"Only {review_count} review(s) — under 10 reviews reads as untested to most searchers.")
        score -= 12

    rating = details.get("rating")
    if rating is not None and rating < 4.0:
        issues.append(f"{rating}★ average rating — below 4.0 measurably reduces click-through in local search results.")
        score -= 10

    photo_count = len(details.get("photos") or [])
    if photo_count == 0:
        issues.append("No photos — listings with zero photos are the least-clicked in local search.")
        score -= 15
    elif photo_count < 3:
        issues.append(f"Only {photo_count} photo(s) — Google recommends several to build trust before a visit.")
        score -= 8

    if not details.get("opening_hours"):
        issues.append("Business hours aren't set — this alone sends nearby customers to a competitor instead.")
        score -= 10

    if details.get("business_status") == "CLOSED_TEMPORARILY":
        issues.append("Google currently shows this listing as temporarily closed.")
        score -= 20

    return {"score": max(score, 0), "issues": issues}


def narrate_report(
    gemini_api_key: str,
    business_name:  str,
    score:          int,
    issues:         list,
    gemini_model:   str,
) -> str:
    """Turn the scored issue list into a short, personalized paragraph. Never raises — returns "" on failure."""
    summary_line = "; ".join(issues) if issues else "no major gaps found in what's publicly visible"
    prompt = (
        f"Write a short (3-5 sentence) personalized message for the owner of "
        f"'{business_name or 'this business'}' explaining their Google Business Profile health score "
        f"of {score}/100.\n\n"
        f"Issues found: {summary_line}\n\n"
        "Be direct and specific — reference the actual issues, not generic advice. Tone: helpful expert, "
        "not salesy or alarmist. End with one sentence noting these are all fixable. Plain text, no markdown."
    )
    try:
        genai.configure(api_key=gemini_api_key)
        model = genai.GenerativeModel(gemini_model)
        raw = model.generate_content(prompt).text or ""
        return raw.strip()
    except Exception as exc:
        logger.error("narrate_report: %s", exc)
        return ""
