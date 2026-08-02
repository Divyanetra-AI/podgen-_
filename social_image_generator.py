"""
Social Image Generator — generates platform-specific social media images
using OpenAI's gpt-image-2 model.

Supported platforms: blog, podcast, instagram, linkedin, twitter
Returns: base64-encoded PNG image data, or None on failure.

Isolated module — no imports from main.py, routes, or DB helpers. api_key here
is an OpenAI API key (platform-level, read from OPENAI_API_KEY by callers) —
distinct from the Gemini key used everywhere else in this codebase for text
generation. gpt-image-2 produced noticeably sharper, more legible text/layout
than Gemini's image model for this use case, so this module switched providers
while every other AI call in the app stays on Gemini.
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger("contentai.social_image_generator")

# ── Model & platform specs ────────────────────────────────────────────────────

_IMAGE_MODEL = "gpt-image-2"
_QUALITY     = "high"

_PLATFORM_SPECS: dict[str, dict] = {
    "blog": {
        "label":      "Blog Cover",
        "size":       "1536x800",   # ~1.92:1, closest 16-multiple match to 1200x630
        "style_prompt": (
            "Design an eye-catching blog article cover/hero background image.\n"
            "This image is used as a background behind text that the WEBSITE renders on\n"
            "top separately (the article title, author, date) — so it must contain\n"
            "ZERO text, words, letters, or numbers of any kind. Any text you render will\n"
            "visually collide with the real title overlaid on top by the site.\n"
            "Specifications:\n"
            "  • Bold, high-contrast background — a rich gradient or abstract tech pattern\n"
            "  • One strong focal visual motif relevant to the topic (abstract icon, chart shape,\n"
            "    network/circuit pattern, or similar) — no human faces, no stock photography\n"
            "  • Leave the lower-third visually calmer/darker — that's where the site overlays\n"
            "    its own title text, so avoid busy detail or bright elements there\n"
            "  • Feel: premium tech publication cover — the kind of image that stops a scroll\n"
            "    and clearly signals what the article is about at thumbnail size\n"
            "  • Absolutely no text, letters, words, numbers, or watermarks anywhere in the image"
        ),
    },
    "podcast": {
        "label":      "Podcast Cover",
        "size":       "1536x800",
        "style_prompt": (
            "Design an eye-catching podcast episode cover/hero background image.\n"
            "This image is used as a background behind text that the WEBSITE renders on\n"
            "top separately (the episode title, label, date) — so it must contain\n"
            "ZERO text, words, letters, or numbers of any kind. Any text you render will\n"
            "visually collide with the real title overlaid on top by the site.\n"
            "Specifications:\n"
            "  • Rich, moody gradient background evoking audio/sound — deep tones with a\n"
            "    single vibrant accent glow\n"
            "  • One strong focal visual motif relevant to the topic AND to audio (abstract\n"
            "    soundwave, waveform bars, radial pulse rings, or a subtle microphone silhouette\n"
            "    combined with a tech/data motif) — no human faces, no stock photography\n"
            "  • Leave the lower-third visually calmer/darker — that's where the site overlays\n"
            "    its own title text, so avoid busy detail or bright elements there\n"
            "  • Feel: premium podcast network cover art — polished, atmospheric, professional\n"
            "  • Absolutely no text, letters, words, numbers, or watermarks anywhere in the image"
        ),
    },
    "instagram": {
        "label":      "Instagram Post",
        "size":       "1024x1024",
        "style_prompt": (
            "Design a bold, scroll-stopping Instagram feed post graphic. Unlike a website\n"
            "header, this image IS the final post — there is no separate text overlay\n"
            "rendered on top later, so the image itself must carry the hook.\n"
            "Specifications:\n"
            "  • Vibrant, high-contrast gradient background (bold color pairing — e.g. deep\n"
            "    purple-to-hot-pink, electric blue-to-teal, or similar energetic combination)\n"
            "    — never a dull or generic dark-tech gradient\n"
            "  • A SHORT, punchy headline (max ~8 words) baked directly into the image in\n"
            "    huge, bold, ultra-readable sans-serif type — this is the single most\n"
            "    important element, it must be legible at thumbnail size in a feed\n"
            "  • The headline must distill the ACTUAL hook/insight from the content below —\n"
            "    not a generic restatement of the topic. Pull out the single most surprising\n"
            "    or concrete claim, question, or stat and feature that.\n"
            "  • One striking abstract graphic element that reinforces the message (a bold\n"
            "    icon, a dramatic shape, a stylized chart/number) — no vague stock-photo-style\n"
            "    circuit boards, generic AI brain icons, or literal illustrations\n"
            "  • Small brand watermark, bottom corner\n"
            "  • Feel: like a real high-performing marketing/growth Instagram post — bold,\n"
            "    opinionated, impossible to scroll past — not a corporate stock graphic\n"
            "  • Do NOT include human faces or realistic photography\n"
            "  • CRITICAL: every word you render must be spelled correctly — re-check each\n"
            "    word before finalizing. A misspelled word ruins an otherwise great post,\n"
            "    so prefer a shorter, simpler headline over a longer one if it reduces risk\n"
            "  • Keep every piece of text at least 5% of the canvas away from every edge —\n"
            "    nothing may touch or clip the border"
        ),
    },
    "linkedin": {
        "label":      "LinkedIn",
        "size":       "1536x800",
        "style_prompt": (
            "Design a professional LinkedIn social media graphic.\n"
            "Specifications:\n"
            "  • Dark navy background (#0a0f1e) with subtle deep-blue gradient\n"
            "  • A large, bold white headline prominently displaying the topic\n"
            "  • Teal/cyan accent color (#06b6d4) for divider lines, borders, or highlights\n"
            "  • Abstract geometric shapes in the background — subtle grid, hexagons, or circuit motifs\n"
            "  • Small brand name as a watermark text in one corner\n"
            "  • Optional: a minimal icon or infographic element relevant to the topic\n"
            "  • Typography: clean sans-serif, no decorative fonts\n"
            "  • Overall feel: premium B2B SaaS, trustworthy, corporate\n"
            "  • Do NOT include human faces, stock photos, or complex illustrations\n"
            "  • Keep every piece of text at least 5% of the canvas away from every edge —\n"
            "    nothing may touch or clip the border"
        ),
    },
    "twitter": {
        "label":      "Twitter/X",
        "size":       "1536x864",   # exact 16:9
        "style_prompt": (
            "Design a bold Twitter/X social media banner image.\n"
            "Specifications:\n"
            "  • Very dark background (#050505 or near-black) for high contrast\n"
            "  • A vibrant purple-to-cyan gradient accent (#7c3aed → #06b6d4) as a glow, "
            "    stripe, or shape overlay\n"
            "  • Ultra-bold white headline text, the topic displayed prominently and large\n"
            "  • Minimal supporting text or a single key stat/insight\n"
            "  • Abstract digital / data-flow decorative elements (particles, lines, nodes)\n"
            "  • Small brand watermark in a corner\n"
            "  • Typography: bold, modern, impactful — ideal for scrolling feeds\n"
            "  • Feel: cutting-edge tech, energetic, scroll-stopping\n"
            "  • Do NOT include human faces or realistic photography\n"
            "  • Keep every piece of text at least 5% of the canvas away from every edge —\n"
            "    nothing may touch or clip the border"
        ),
    },
}


# ── Public API ────────────────────────────────────────────────────────────────

def generate_social_image(
    api_key:      str,
    platform:     str,
    topic:        str,
    post_text:    str = "",
    website_name: str = "",
) -> "Optional[tuple[str, str]]":
    """
    Generate a platform-specific social media image using OpenAI's gpt-image-2.

    Returns (base64_str, mime_type) on success, or None on any failure.
    Never raises — all errors are caught and logged.
    """
    spec = _PLATFORM_SPECS.get(platform.lower())
    if not spec:
        logger.warning("generate_social_image: unsupported platform '%s'", platform)
        return None

    brand    = (website_name or "ContentAI").strip()[:60]
    headline = (topic or "").strip()[:120]
    snippet  = (post_text or "").strip()[:280]

    print(f"[Social Image] starting — platform: {spec['label']}, topic: {headline!r}")
    logger.info("Social image generation — %s: %s", platform, headline)

    prompt = _build_prompt(spec, headline, snippet, brand)

    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key)
        response = client.images.generate(
            model   = _IMAGE_MODEL,
            prompt  = prompt,
            size    = spec["size"],
            quality = _QUALITY,
        )
        b64 = response.data[0].b64_json
        if not b64:
            logger.error("generate_social_image: %s returned no image data", platform)
            print(f"[Social Image] {_IMAGE_MODEL} returned no image data for {spec['label']}")
            return None

        print(
            f"[Social Image] success — model={_IMAGE_MODEL}, "
            f"platform={spec['label']}, b64_len={len(b64)}"
        )
        logger.info(
            "Social image OK — model=%s platform=%s len=%d",
            _IMAGE_MODEL, platform, len(b64),
        )
        return b64, "image/png"

    except Exception as exc:
        logger.error("generate_social_image (%s): %s", platform, exc)
        print(f"[Social Image] {_IMAGE_MODEL} failed — {spec['label']}: {exc}")
        return None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _build_prompt(spec: dict, headline: str, snippet: str, brand: str) -> str:
    parts = [
        spec["style_prompt"],
        "",
        f"Content to feature on the image:",
        f"  Headline / Topic: {headline}",
    ]
    if snippet:
        parts.append(f"  Key message: {snippet[:200]}")
    parts += [
        f"  Brand name (watermark): {brand}",
        "",
        "Render a complete, publication-ready social media graphic. "
        "The headline text must be clearly readable at social media thumbnail size. "
        "Make it look like a real marketing asset — professional, polished, and on-brand. "
        "If the content above names a real company or product, render that name only as "
        "plain text — never invent or stylize a logo/icon for it, and never place it inside "
        "a badge or emblem that reads as a brand mark. Every word of text rendered anywhere "
        "in the image must be spelled exactly right — re-check every name and word, "
        "including the brand watermark, before finalizing.",
    ]
    return "\n".join(parts)
