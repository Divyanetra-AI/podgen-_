"""
Social Image Generator — generates platform-specific social media images
using Gemini's image generation model.

Supported platforms: linkedin, twitter
Returns: base64-encoded PNG image data, or None on failure.

Isolated module — no imports from main.py, routes, or DB helpers.
"""
from __future__ import annotations

import base64
import logging
from typing import Optional

logger = logging.getLogger("contentai.social_image_generator")

# ── Model & platform specs ────────────────────────────────────────────────────

# Verified 2026-06-03 against this API key via client.models.list().
# models/gemini-2.5-flash-image — supports generateContent + IMAGE modality, returns image/png.
# Fallback chain: gemini-3.1-flash-image → gemini-3.1-flash-image-preview
_IMAGE_MODEL         = "models/gemini-2.5-flash-image"
_IMAGE_MODEL_FALLBACK = [
    "models/gemini-3.1-flash-image",
    "models/gemini-3.1-flash-image-preview",
]

_PLATFORM_SPECS: dict[str, dict] = {
    "blog": {
        "label":      "Blog Cover",
        "dimensions": "1200 × 630 px landscape (OG image)",
        "style_prompt": (
            "Design an eye-catching blog article cover/hero background image.\n"
            "This image is used as a background behind text that the WEBSITE renders on\n"
            "top separately (the article title, author, date) — so it must contain\n"
            "ZERO text, words, letters, or numbers of any kind. Any text you render will\n"
            "visually collide with the real title overlaid on top by the site.\n"
            "Specifications:\n"
            "  • Landscape 1200×630 format (standard blog/OG cover)\n"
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
        "dimensions": "1200 × 630 px landscape (hero background)",
        "style_prompt": (
            "Design an eye-catching podcast episode cover/hero background image.\n"
            "This image is used as a background behind text that the WEBSITE renders on\n"
            "top separately (the episode title, label, date) — so it must contain\n"
            "ZERO text, words, letters, or numbers of any kind. Any text you render will\n"
            "visually collide with the real title overlaid on top by the site.\n"
            "Specifications:\n"
            "  • Landscape 1200×630 format\n"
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
        "dimensions": "1080 × 1080 px square",
        "style_prompt": (
            "Design a bold, scroll-stopping Instagram feed post graphic. Unlike a website\n"
            "header, this image IS the final post — there is no separate text overlay\n"
            "rendered on top later, so the image itself must carry the hook.\n"
            "Specifications:\n"
            "  • Square 1080×1080 format\n"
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
            "    so prefer a shorter, simpler headline over a longer one if it reduces risk"
        ),
    },
    "linkedin": {
        "label":      "LinkedIn",
        "dimensions": "1200 × 628 px landscape",
        "style_prompt": (
            "Design a professional LinkedIn social media graphic.\n"
            "Specifications:\n"
            "  • Landscape 1200×628 format\n"
            "  • Dark navy background (#0a0f1e) with subtle deep-blue gradient\n"
            "  • A large, bold white headline prominently displaying the topic\n"
            "  • Teal/cyan accent color (#06b6d4) for divider lines, borders, or highlights\n"
            "  • Abstract geometric shapes in the background — subtle grid, hexagons, or circuit motifs\n"
            "  • Small brand name as a watermark text in one corner\n"
            "  • Optional: a minimal icon or infographic element relevant to the topic\n"
            "  • Typography: clean sans-serif, no decorative fonts\n"
            "  • Overall feel: premium B2B SaaS, trustworthy, corporate\n"
            "  • Do NOT include human faces, stock photos, or complex illustrations"
        ),
    },
    "twitter": {
        "label":      "Twitter/X",
        "dimensions": "1600 × 900 px landscape (16:9)",
        "style_prompt": (
            "Design a bold Twitter/X social media banner image.\n"
            "Specifications:\n"
            "  • 16:9 landscape aspect ratio (1600×900)\n"
            "  • Very dark background (#050505 or near-black) for high contrast\n"
            "  • A vibrant purple-to-cyan gradient accent (#7c3aed → #06b6d4) as a glow, "
            "    stripe, or shape overlay\n"
            "  • Ultra-bold white headline text, the topic displayed prominently and large\n"
            "  • Minimal supporting text or a single key stat/insight\n"
            "  • Abstract digital / data-flow decorative elements (particles, lines, nodes)\n"
            "  • Small brand watermark in a corner\n"
            "  • Typography: bold, modern, impactful — ideal for scrolling feeds\n"
            "  • Feel: cutting-edge tech, energetic, scroll-stopping\n"
            "  • Do NOT include human faces or realistic photography"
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
    Generate a platform-specific social media image using Gemini.

    Returns (base64_str, mime_type) on success, or None on any failure.
    Never raises — all errors are caught and logged.
    mime_type is the real value from the response (e.g. 'image/png', 'image/jpeg').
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
        from google import genai as ng
        from google.genai import types as gt

        client = ng.Client(api_key=api_key)
        config = gt.GenerateContentConfig(
            response_modalities=["TEXT", "IMAGE"],
        )

        # Try primary model then fallbacks
        models_to_try = [_IMAGE_MODEL] + _IMAGE_MODEL_FALLBACK
        last_exc: Optional[Exception] = None

        for model_name in models_to_try:
            try:
                print(f"[Social Image] trying model: {model_name}")
                response = client.models.generate_content(
                    model    = model_name,
                    contents = prompt,
                    config   = config,
                )
                result = _extract_image(response)
                if result:
                    b64, mime = result
                    print(
                        f"[Social Image] success — model={model_name}, "
                        f"platform={spec['label']}, mime={mime}, "
                        f"b64_len={len(b64)}"
                    )
                    logger.info(
                        "Social image OK — model=%s platform=%s mime=%s len=%d",
                        model_name, platform, mime, len(b64),
                    )
                    return b64, mime
                print(f"[Social Image] {model_name} returned no image part — trying next")
            except Exception as exc:
                last_exc = exc
                print(f"[Social Image] {model_name} failed: {exc} — trying next")
                logger.warning("Social image model %s failed: %s", model_name, exc)

        logger.error(
            "generate_social_image: all models exhausted for %s. last error: %s",
            platform, last_exc,
        )
        print(f"[Social Image] all models exhausted for {spec['label']}")
        return None

    except Exception as exc:
        logger.error("generate_social_image (%s): %s", platform, exc)
        print(f"[Social Image] unexpected error — {spec['label']}: {exc}")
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
        "Make it look like a real marketing asset — professional, polished, and on-brand.",
    ]
    return "\n".join(parts)


def _extract_image(response) -> "Optional[tuple[str, str]]":
    """
    Walk Gemini response candidates/parts for an inline image.
    Returns (base64_str, mime_type) or None.
    mime_type comes from the actual response (e.g. 'image/png', 'image/jpeg').
    """
    try:
        for candidate in response.candidates:
            for part in candidate.content.parts:
                inline = getattr(part, "inline_data", None)
                if inline is None:
                    continue
                raw  = getattr(inline, "data",      None)
                mime = getattr(inline, "mime_type", "image/png")
                if raw is None:
                    continue
                if isinstance(raw, (bytes, bytearray)):
                    return base64.b64encode(raw).decode(), mime
                if isinstance(raw, str) and raw:
                    return raw, mime    # already base64
    except Exception as exc:
        logger.debug("_extract_image: %s", exc)
    return None
