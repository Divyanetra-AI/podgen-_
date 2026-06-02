"""
Social Generator — builds platform-specific Gemini prompts and returns plain post text.

No imports from main.py, database.py, or any route file.
"""
from __future__ import annotations

import logging

logger = logging.getLogger("contentai.social_generator")

_PLATFORM_CONFIG = {
    "linkedin": {
        "name": "LinkedIn",
        "instructions": (
            "Write a professional LinkedIn post.\n"
            "Structure:\n"
            "1. A strong hook sentence — bold claim or surprising stat, NO filler like 'Excited to share'\n"
            "2. 3-5 short paragraphs, one key insight each, max 2 sentences per paragraph\n"
            "3. A clear, specific call-to-action (e.g. 'What's your take? Drop a comment.')\n"
            "4. 5-8 relevant hashtags on a new line\n\n"
            "Rules: professional but conversational tone, generous line breaks, 150-250 words total."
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
}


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
        print(f"[Social AI] success — {platform_name}, {len(raw)} chars")
        logger.info("Social generation complete — %s (%d chars)", platform_name, len(raw))
        return raw
    except Exception as exc:
        print(f"[Social AI] failed — {platform_name}: {exc}")
        logger.error("generate_social_post (%s): %s", platform_name, exc)
        return ""
