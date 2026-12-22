"""
Review Response Service — drafts an on-brand reply to a Google Business
Profile / Facebook Page review via Gemini.

No imports from main.py, routes, or DB helpers — config (API key, model)
passed as plain arguments, same convention as social_generator.py.
"""
from __future__ import annotations

import logging

import google.generativeai as genai

logger = logging.getLogger("contentai.review_response_service")


def generate_review_reply(
    gemini_api_key: str,
    business_name:  str,
    review_text:    str,
    rating:         int,
    gemini_model:   str,
) -> str:
    """
    Draft a short, on-brand reply to a customer review, as the business
    owner. Never raises — returns "" on failure so the caller can skip
    proposing a reply for that review rather than showing a broken draft.

    Tone branches on rating: 4-5 stars gets a genuine, specific thank-you.
    1-3 stars gets a calm, non-defensive acknowledgment that takes the
    concern seriously and invites the reviewer to resolve it offline —
    this branch is the highest-risk part of the whole feature, since a
    combative or dismissive public reply to a bad review does more
    reputational damage than the review itself. That's exactly why this
    only ever produces a draft — see gbp_reviews_routes.py for the
    approval gate before anything posts.
    """
    text = (review_text or "").strip()
    if not text:
        text = "(no written comment, star rating only)"

    tone_guidance = (
        "This is a positive review. Write a warm, specific thank-you that "
        "references something concrete from their comment when possible. "
        "Never sound like a generic form letter."
        if rating >= 4 else
        "This is a critical review. Write a calm, non-defensive, empathetic "
        "reply: acknowledge the specific concern, do not argue facts or make "
        "excuses, and invite them to reach out directly (phone/email/DM) to "
        "resolve it. Never sound dismissive, scripted, or combative."
    )

    prompt = (
        f"You are the owner of '{business_name or 'this business'}', replying "
        f"publicly to a customer review.\n\n"
        f"Review ({rating}/5 stars): \"{text[:1500]}\"\n\n"
        f"{tone_guidance}\n"
        "Keep it under 350 characters, plain text only (no markdown, no "
        "hashtags, no emoji unless the review itself used one first).\n\n"
        "Return ONLY the reply text — no quotes, no signature line, no commentary."
    )

    try:
        genai.configure(api_key=gemini_api_key)
        model = genai.GenerativeModel(gemini_model)
        raw = model.generate_content(prompt).text or ""
        reply = raw.strip().strip('"').strip()
        if not reply:
            raise ValueError("model returned empty reply")
        return reply[:4000]
    except Exception as exc:
        logger.error("generate_review_reply: %s", exc)
        return ""
