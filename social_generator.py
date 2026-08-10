"""
Social Generator — builds platform-specific prompts and returns plain post text.

No imports from main.py, database.py, or any route file.
"""
from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger("contentai.social_generator")

# Google Business Profile's fixed CTA button set (docs.google.com/business —
# a post may carry at most one). No "custom URL" option — Google resolves
# each of these to a fixed button label of its own.
_GBP_CTA_TYPES = {"LEARN_MORE", "CALL", "BOOK", "ORDER_ONLINE", "SIGN_UP"}

_PLATFORM_CONFIG = {
    "linkedin": {
        "name": "LinkedIn",
        "instructions": (
            "Write a high-engagement LinkedIn post. LinkedIn does NOT render Markdown —\n"
            "never use **, __, *, or # for emphasis or headers anywhere in the post;\n"
            "asterisks and underscores show up as literal characters, not bold/italic.\n"
            "Use plain text only; let word choice and line breaks carry emphasis.\n\n"
            "Structure:\n"
            "1. Hook (1-2 lines, must work standalone before LinkedIn's 'see more' cutoff):\n"
            "   a specific stat, a sharp concrete claim, or a first-person 'I saw X happen'\n"
            "   opener. Never a vague corporate platitude, never a 'Stop doing X' command.\n"
            "2. Blank line, then 3-5 short paragraphs (1-2 sentences each, generous line\n"
            "   breaks). Each paragraph makes ONE concrete point — a number, a named\n"
            "   example, a specific mechanism — not a restatement of the hook.\n"
            "3. One specific, debate-inviting closing question — not generic\n"
            "   'What do you think?', something a reader can actually answer from experience.\n"
            "4. A CTA asking for a comment or share. If a link is genuinely needed, say\n"
            "   'Link in the comments' rather than naming a URL inline (inline links\n"
            "   suppress reach).\n"
            "5. Exactly 3-5 hashtags on their own line at the very end — one broad\n"
            "   (e.g. #AI), the rest specific to the topic. Never more than 5.\n\n"
            "Rules: authentic practitioner voice, not marketing-brochure tone. 900-1300\n"
            "characters total (this range measurably outperforms shorter posts)."
        ),
    },
    "twitter": {
        "name": "Twitter/X Thread",
        "instructions": (
            "Write a Twitter/X thread of 7-9 tweets.\n"
            "Format: start each tweet with its number and a slash (1/ 2/ 3/ etc.).\n"
            "Rules:\n"
            "• Tweet 1: a bold hook that stops the scroll, end with 🧵\n"
            "• Tweets 2-6: one punchy insight per tweet — specific, concrete, scannable\n"
            "• Tweet 7: most actionable takeaway\n"
            "• Tweet 8: wrap-up sentence\n"
            "• Tweet 9: CTA + 3-4 hashtags\n"
            "Each tweet must be under 280 characters. Keep language simple and direct."
        ),
    },
    "instagram": {
        "name": "Instagram Caption",
        "instructions": (
            "Write an Instagram caption.\n"
            "Structure:\n"
            "1. Opening line: attention-grabbing, use 1-2 emojis — make people stop scrolling\n"
            "2. 3-4 sentences of value: conversational, relatable, warm tone, sprinkle emojis\n"
            "3. A question to spark comments (e.g. 'Which tip surprised you most?')\n"
            "4. A save/share CTA (e.g. 'Save this for later ⬇️')\n"
            "5. 10-15 niche hashtags on a new line\n\n"
            "Rules: warm, energetic, human. Total 80-150 words before hashtags."
        ),
    },
    "facebook": {
        "name": "Facebook Post",
        "instructions": (
            "Write a Facebook feed post.\n"
            "Structure:\n"
            "1. Opening line: a relatable, conversational hook — a question, a short story\n"
            "   beat, or a specific claim. Warmer and less polished than LinkedIn, more\n"
            "   substantial than a tweet.\n"
            "2. 2-4 short paragraphs (1-3 sentences each, generous line breaks) building on\n"
            "   the hook with one concrete detail per paragraph — a number, a named example,\n"
            "   a real outcome. Friendly, first-person, like talking to a community, not\n"
            "   broadcasting at one.\n"
            "3. A simple, genuine question inviting comments — not a generic 'thoughts?'.\n"
            "4. At most 1-2 hashtags at the very end, only if they're genuinely specific —\n"
            "   Facebook hashtags don't drive discovery the way Instagram's do, so skip them\n"
            "   entirely rather than pad with generic ones.\n\n"
            "Rules: no Markdown (**, __, *, #) for emphasis — plain text only. 400-800\n"
            "characters total. Conversational, warm, never corporate."
        ),
    },
    "twitter_auto": {
        "name": "Twitter/X Post",
        "instructions": (
            "Write ONE single, self-contained tweet (NOT a thread — a single post).\n"
            "No Markdown formatting (**, __, *, # ) — plain text only.\n"
            "Rules:\n"
            "• A sharp, specific hook — a stat, a concrete claim, or a punchy insight\n"
            "• No filler like 'Excited to share' or generic corporate language\n"
            "• 2-3 relevant hashtags at the end\n"
            "• The ENTIRE post (including hashtags) must be under 280 characters — this is a\n"
            "  hard limit, not a suggestion. Prioritise punch over completeness."
        ),
    },
}


def _strip_markdown_emphasis(text: str) -> str:
    """
    Strip Markdown bold/italic markers. LinkedIn, Twitter, and Instagram
    render none of them — a response that slips them in anyway just shows
    literal asterisks/underscores in the feed instead of actual emphasis.
    Defense-in-depth: the prompt already forbids this, this is the backstop.
    """
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)              # **bold**
    text = re.sub(r"__(.+?)__", r"\1", text)                   # __bold__
    text = re.sub(r"(?<!\w)\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"\1", text)  # *italic*
    text = re.sub(r"(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)", r"\1", text)    # _italic_
    return text


def generate_social_post(
    model,
    platform: str,
    topic: str,
    article_content: str,
    website_name: str,
) -> str:
    """
    Generate a platform-optimised social media post from an article.
    Returns the post text string. Never raises — returns empty string on failure.
    """
    config = _PLATFORM_CONFIG.get(platform.lower())
    if not config:
        logger.warning("Unknown platform: %s", platform)
        return ""

    platform_name = config["name"]
    snippet = (article_content or topic)[:4000]

    print(f"[Social AI] generation start — platform: {platform_name}, topic: {topic!r}")
    logger.info("Social generation starting — %s: %s", platform_name, topic)

    prompt = (
        f"You are a social media expert creating content for {website_name or 'a professional brand'}.\n\n"
        f"Use this article as context:\n"
        f"---\nTopic: {topic}\n\n{snippet}\n---\n\n"
        f"{config['instructions']}\n\n"
        f"Return ONLY the post text — no labels, no explanations, no markdown code fences."
    )

    try:
        raw = model.generate_content(prompt).text.strip()
        raw = _strip_markdown_emphasis(raw)
        print(f"[Social AI] success — {platform_name}, {len(raw)} chars")
        logger.info("Social generation complete — %s (%d chars)", platform_name, len(raw))
        return raw
    except Exception as exc:
        print(f"[Social AI] failed — {platform_name}: {exc}")
        logger.error("generate_social_post (%s): %s", platform_name, exc)
        return ""


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return text.strip()


def generate_google_business_post(
    model,
    topic: str,
    article_content: str,
    website_name: str,
    service_area: str = "",
) -> dict:
    """
    Generate a Google Business Profile "What's New" post: front-loaded local
    hook + a model-chosen CTA button type. Google shows roughly the first 100
    characters before truncating behind "Read more" in the feed, so unlike
    the other platforms this prompt explicitly engineers for that cutoff —
    the opening sentence must stand alone as a complete, locally-relevant
    hook, not a teaser that needs the rest of the post to make sense.

    Returns {"text": str, "cta_type": one of _GBP_CTA_TYPES} — cta_type
    defaults to "LEARN_MORE" if the model omits or misnames it. Never raises
    — returns {"text": "", "cta_type": "LEARN_MORE"} on failure.
    """
    snippet = (article_content or topic)[:4000]
    area_line = (
        f"This business serves customers in/near: {service_area}. Weave that location "
        f"in naturally — this is what makes the post surface for local ('near me') search "
        f"intent — never as a bolted-on tag.\n"
        if service_area else
        "No specific service area was given — write for a general audience, do not invent a location.\n"
    )

    print(f"[Social AI] generation start — platform: Google Business Profile, topic: {topic!r}")
    logger.info("Social generation starting — Google Business Profile: %s", topic)

    prompt = (
        f"You are a local-SEO copywriter creating a Google Business Profile post "
        f"(the 'What's New' update type) for {website_name or 'a local business'}.\n\n"
        f"Use this article as context:\n"
        f"---\nTopic: {topic}\n\n{snippet}\n---\n\n"
        f"{area_line}\n"
        "Write the post text:\n"
        "1. Opening sentence (roughly 90-100 characters) must be a COMPLETE, self-contained hook "
        "— Google Search and Maps truncate the post to about this length before a 'Read more' "
        "tap, so a reader who never taps still gets the full point.\n"
        "2. Then 2-4 short sentences expanding on it with one concrete, specific detail "
        "(a number, a named offering, a real benefit) — never vague marketing filler.\n"
        "3. No Markdown (**, __, *, #) — plain text only. No hashtags — Google Business Profile "
        "does not index or display them like a social feed.\n"
        "4. Hard limit 1500 characters total; aim for 350-500 so it reads well without truncation "
        "past the opener.\n\n"
        "Then choose exactly ONE call-to-action button from this fixed set, whichever best matches "
        "what a reader should do next for this specific business and post:\n"
        "  LEARN_MORE    — general informational post, no specific transactional next step\n"
        "  CALL          — service business where a phone call is the natural next step\n"
        "  BOOK          — appointment/reservation-based business\n"
        "  ORDER_ONLINE  — product/food business with online ordering\n"
        "  SIGN_UP       — event, webinar, waitlist, or newsletter\n\n"
        'Return ONLY a JSON object: {"text": "...", "cta_type": "..."} — no markdown code fences, '
        "no commentary."
    )

    try:
        raw = model.generate_content(prompt).text
        stripped = _strip_fences(raw)
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError:
            from json_repair import repair_json
            data = json.loads(repair_json(stripped))

        text = _strip_markdown_emphasis(str(data.get("text", "")).strip())[:1500]
        cta_type = str(data.get("cta_type", "")).strip().upper()
        if cta_type not in _GBP_CTA_TYPES:
            cta_type = "LEARN_MORE"

        if not text:
            raise ValueError("model returned empty text")

        print(f"[Social AI] success — Google Business Profile, {len(text)} chars, cta={cta_type}")
        logger.info("Social generation complete — Google Business Profile (%d chars, cta=%s)", len(text), cta_type)
        return {"text": text, "cta_type": cta_type}
    except Exception as exc:
        print(f"[Social AI] failed — Google Business Profile: {exc}")
        logger.error("generate_google_business_post: %s", exc)
        return {"text": "", "cta_type": "LEARN_MORE"}
