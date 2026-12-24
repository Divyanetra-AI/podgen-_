"""
GBP Listing Service — drafts an improved, SEO-oriented Google Business
Profile description via Gemini, and computes a read-only completeness
checklist, for a client's already-connected listing.

Scoped deliberately to the description field only: it's the one part of a
GBP listing that's purely creative/text, so an AI draft is safe to propose.
Attributes (has_delivery, wheelchair_accessible, ...) are factual claims
about the business that Gemini has no way to verify — guessing those and
pushing them live risks publishing something false, so this stays out of
scope here; compute_listing_health() only flags a gap for the client to fix
themselves, never guesses the value.

No imports from main.py, routes, or DB helpers — config passed as plain
arguments, same convention as review_response_service.py.
"""
from __future__ import annotations

import logging

import google.generativeai as genai

logger = logging.getLogger("contentai.gbp_listing_service")


def compute_listing_health(details: dict) -> dict:
    """
    Read-only completeness checklist from a get_location_details() response.
    Field paths follow Zernio's documented gmb-location-details shape;
    every access is defensive (.get() chains) since this hasn't been
    spot-checked against a real connected listing yet — see this feature's
    rollout note. Returns {"description": str, "issues": [str, ...]}.
    """
    location = details.get("location") or {}
    profile  = details.get("profile") or {}
    issues: list[str] = []

    description = (profile.get("description") or "").strip()
    if not description:
        issues.append("No business description set.")

    if not (details.get("websiteUri") or "").strip():
        issues.append("No website linked.")
    if not details.get("phoneNumbers"):
        issues.append("No phone number listed.")
    if not (details.get("categories") or {}):
        issues.append("No business category set.")

    regular_hours = details.get("regularHours") or {}
    if not regular_hours.get("periods"):
        issues.append("Business hours aren't set.")

    if location.get("isVerified") is False:
        issues.append("This listing isn't verified with Google yet.")

    return {"description": description, "issues": issues}


def draft_listing_description(
    gemini_api_key: str,
    business_name:  str,
    categories:     list,
    current_description: str,
    gemini_model:   str,
) -> str:
    """
    Draft an SEO-oriented Google Business Profile description (the "From
    the business" field, 750-character limit). Never raises — returns ""
    on failure so the caller can show an error instead of an empty draft.
    """
    category_line = f"Categories on file: {', '.join(categories)}.\n" if categories else ""
    current_line = (
        f'Current description: "{current_description.strip()}"\n'
        if current_description.strip() else
        "No description is currently set.\n"
    )
    prompt = (
        f"Write a Google Business Profile description for '{business_name or 'this business'}'.\n"
        f"{category_line}{current_line}\n"
        "Requirements:\n"
        "- 250-750 characters (Google's hard limit is 750; aim for the upper half so it reads complete).\n"
        "- Front-load what the business does and where, naturally weaving in the kind of terms a "
        "local customer would actually search for — never keyword-stuffed or robotic.\n"
        "- Plain text only: no markdown, no emoji, no phone numbers or URLs (those have their own fields).\n"
        "- Confident and specific, not generic filler like 'we are committed to quality service.'\n\n"
        "Return ONLY the description text — no quotes, no commentary."
    )
    try:
        genai.configure(api_key=gemini_api_key)
        model = genai.GenerativeModel(gemini_model)
        raw = model.generate_content(prompt).text or ""
        text = raw.strip().strip('"').strip()
        if not text:
            raise ValueError("model returned an empty description")
        return text[:750]
    except Exception as exc:
        logger.error("draft_listing_description: %s", exc)
        return ""
