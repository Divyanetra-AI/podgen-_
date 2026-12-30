"""
Social Image Generator — generates platform-specific social media images
using OpenAI's gpt-image-2 model.

Supported platforms: blog, podcast, instagram, linkedin, twitter, google_business, facebook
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
import random
from typing import Optional

logger = logging.getLogger("contentai.social_image_generator")

# Platforms whose image bakes in a headline + one supporting graphic element
# (as opposed to blog/podcast's text-free backgrounds or google_business's
# photorealistic style) — these are the ones that visually converged on the
# same look run after run (e.g. always a cracking-shield-and-falling-arrow
# graphic on a purple/pink gradient) once the prompt only vaguely suggested
# "one striking element" and gave the same two gradient examples every time.
# Picking a concrete motif + palette here in code, rather than leaving it to
# the model's own judgment inside a loosely-worded prompt, is what actually
# forces variety — same fix shape as the topic-generator's format rotation.
_VISUAL_MOTIFS = [
    "one bold abstract geometric shape (a fractured circle, an ascending bar cluster, a sharp diagonal split) rendered as flat graphic vector art, not a literal illustration",
    "a single dramatic data/metric visualization (a jagged line breaking through a threshold, a gauge needle pinned at the extreme, one bar breaking out of a chart frame) rendered as bold flat graphic art, not a realistic dashboard screenshot",
    "a striking typographic treatment where one key word or number from the headline is rendered dramatically larger and bolder than the rest, doing the visual work instead of a separate icon",
    "one symbolic object rendered as bold flat vector art (a single gear, a compass needle, a key, an hourglass — whichever fits the message) with no second competing element",
    "a dynamic diagonal color-block split across the canvas with the headline sitting across the seam — the composition itself carries the drama, no separate icon needed",
    "a minimal isometric object (a single cube, a stack of layers, an arrow suspended in space) rendered in flat bold colors floating against the background — not a busy 3D scene",
    "a bold outlined line-art icon (single continuous stroke style) of one concrete object tied to the headline, oversized and off-center",
]

_ENERGETIC_PALETTES = [
    "deep purple-to-hot-pink gradient",
    "electric blue-to-teal gradient",
    "burnt orange-to-deep red gradient",
    "emerald green-to-black gradient",
    "indigo-to-cyan gradient",
    "amber-to-magenta gradient",
    "near-black with a single neon-yellow accent",
]

_WARM_PALETTES = [
    "warm coral-to-gold gradient",
    "soft terracotta-to-cream gradient",
    "muted sage green-to-ivory gradient",
    "dusty rose-to-warm beige gradient",
    "honey amber-to-soft brown gradient",
    "warm sky blue-to-sand gradient",
]

# Platforms where, if real reference images (a named person's photo, a real
# company logo) are supplied, generation switches from images.generate()'s
# invented-abstract-graphic path to images.edit()'s real-photo-composite
# path. Validated by hand: producing a genuine editorial/news-style graphic
# from real Wikipedia-sourced references reads as dramatically more
# "real news outlet" than the abstract style below — but only worth the
# switch on platforms whose post IS the final image (this excludes
# google_business, which already has its own distinct photorealistic-but-
# no-faces constraint for an unrelated reason, and blog/podcast, whose
# covers are deliberately text-free backgrounds, not entity-driven news
# graphics).
_ENTITY_MODE_PLATFORMS = {"instagram", "facebook"}

_ENTITY_STYLE_PROMPTS: dict[str, str] = {
    "instagram": (
        "You are given real reference images — a photo of a real person and/or a "
        "real company's logo, central to the topic below. Compose a professional, "
        "scroll-stopping editorial/breaking-news-style social graphic using them.\n"
        "Specifications:\n"
        "  • Preserve any company logo EXACTLY as provided — do not redraw, distort, "
        "restylize, or recolor it.\n"
        "  • Keep any person's likeness realistic and recognizable, composed naturally "
        "into the scene — not distorted, caricatured, or altered.\n"
        "  • Arrange in a professional editorial/news layout — e.g. the person's photo "
        "as the dominant visual with the logo placed as a clean corner badge.\n"
        "  • A SHORT, punchy headline (max ~8 words) baked directly into the image in "
        "huge, bold, ultra-readable sans-serif type — spelled exactly correctly.\n"
        "  • Dark, premium news-network color grading (deep navy/charcoal background, "
        "one accent color) — not a cartoonish gradient.\n"
        "  • Small brand watermark, bottom corner.\n"
        "  • Feel: like a real news outlet's breaking-news social graphic, not a "
        "marketing ad.\n"
        "  • Render ONLY the headline as baked-in text — no summary sentence, "
        "disclaimer, or fact-check note anywhere in the image.\n"
        "  • Keep every piece of text at least 5% of the canvas away from every edge."
    ),
    "facebook": (
        "You are given real reference images — a photo of a real person and/or a "
        "real company's logo, central to the topic below. Compose a warm but "
        "professional editorial-style social graphic using them.\n"
        "Specifications:\n"
        "  • Preserve any company logo EXACTLY as provided — do not redraw, distort, "
        "restylize, or recolor it.\n"
        "  • Keep any person's likeness realistic and recognizable, composed naturally "
        "into the scene — not distorted, caricatured, or altered.\n"
        "  • Arrange in a professional editorial/news layout — e.g. the person's photo "
        "as the dominant visual with the logo placed as a clean corner badge.\n"
        "  • A SHORT, punchy headline (max ~8 words) baked directly into the image in "
        "large, bold, ultra-readable sans-serif type — spelled exactly correctly.\n"
        "  • Feel: like a real news outlet's social post — approachable but credible, "
        "not a corporate ad unit.\n"
        "  • Small brand watermark, bottom corner.\n"
        "  • Render ONLY the headline as baked-in text — no summary sentence, "
        "disclaimer, or fact-check note anywhere in the image.\n"
        "  • Keep every piece of text at least 5% of the canvas away from every edge."
    ),
}

# ── Model & platform specs ────────────────────────────────────────────────────

_IMAGE_MODEL = "gpt-image-2"
_QUALITY     = "medium"   # also the ceiling: "high" is never sent (cost policy, 2026-12-30)
# Sizes are about one megapixel (multiples of 16), ~₹4-5 an image at medium.

_PLATFORM_SPECS: dict[str, dict] = {
    "blog": {
        "label":      "Blog Cover",
        "size":       "1344x704",   # ~1.91:1, covers 1200x630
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
        "size":       "1344x704",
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
        # This is also the shared hero image reused for the blog cover/
        # Twitter/LinkedIn post image, and LinkedIn wants 1080px+ wide. The
        # model draws it at 1024x1024 (medium; cost policy 2026-12-30) and it
        # is enlarged to "out" (1536x1536) before it is returned.
        "size":       "1024x1024",
        "out":        "1536x1536",
        "style_prompt": (
            "Design a bold, scroll-stopping Instagram feed post graphic. Unlike a website\n"
            "header, this image IS the final post — there is no separate text overlay\n"
            "rendered on top later, so the image itself must carry the hook.\n"
            "Specifications:\n"
            "  • {palette} background — never a dull or generic dark-tech gradient\n"
            "  • A SHORT, punchy headline (max ~8 words) baked directly into the image in\n"
            "    huge, bold, ultra-readable sans-serif type — this is the single most\n"
            "    important element, it must be legible at thumbnail size in a feed\n"
            "  • The headline must distill the ACTUAL hook/insight from the content below —\n"
            "    not a generic restatement of the topic. Pull out the single most surprising\n"
            "    or concrete claim, question, or stat and feature that.\n"
            "  • Supporting visual: {motif}. No vague stock-photo-style circuit boards,\n"
            "    generic AI brain icons, or literal illustrations.\n"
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
        "size":       "1344x704",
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
        "size":       "1344x752",   # ~16:9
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
    "google_business": {
        "label":      "Google Business Profile Post",
        "size":       "1024x768",   # 4:3, Google's 1200x900 shape
        "style_prompt": (
            "Design a photorealistic image for a Google Business Profile post. This image "
            "appears directly next to the business on Google Search and Maps, right beside real "
            "customer photos — so unlike a social graphic, it must read as an authentic photo of "
            "the business's actual work/product/space, NOT as a marketing banner or infographic.\n"
            "Specifications:\n"
            "  • Photorealistic style — natural lighting, real depth of field, believable textures\n"
            "  • Show the tangible output or setting of the business itself: the finished product, "
            "the workspace/storefront/service in action, materials or tools relevant to the work — "
            "grounded in the specific topic below, not a generic stock-photo scene\n"
            "  • ZERO text, words, letters, numbers, logos, or watermarks anywhere in the image — "
            "the post caption carries the message separately, any baked-in text here would look "
            "fake or clash with the real caption Google displays beneath it\n"
            "  • No human faces (avoid uncanny AI-generated people) — feature objects, environments, "
            "products, or work-in-progress shots instead\n"
            "  • Warm, inviting, true-to-life color grading — never a synthetic gradient or "
            "sci-fi/tech-abstract look; this must be mistakable for a real photograph\n"
            "  • Feel: the kind of photo a genuinely good local business would post themselves — "
            "clean, well-lit, trustworthy, not staged or artificial-looking"
        ),
    },
    "facebook": {
        "label":      "Facebook Post",
        "size":       "1344x704",   # ~1.91:1, Facebook's classic 1200x630 feed/link shape
        "style_prompt": (
            "Design a warm, scroll-stopping Facebook feed post graphic. Like Instagram, this "
            "image IS the final post — there is no separate overlay rendered on top later, so "
            "the image itself must carry the hook.\n"
            "Specifications:\n"
            "  • {palette} — never a cold sci-fi/tech gradient; Facebook's audience skews "
            "toward a friendlier, more community feel than LinkedIn or Twitter\n"
            "  • A SHORT, punchy headline (max ~8 words) baked directly into the image in "
            "large, bold, ultra-readable sans-serif type — the single most important element, "
            "legible at feed thumbnail size\n"
            "  • The headline must distill the ACTUAL hook/insight from the content below — "
            "not a generic restatement of the topic\n"
            "  • Supporting visual: {motif}, rendered in a warm/friendly style. No cold "
            "corporate stock photography, no generic circuit-board or AI-brain imagery.\n"
            "  • Small brand watermark, bottom corner\n"
            "  • Feel: like a real, well-loved local-brand or community-page post — approachable "
            "and inviting, not a corporate ad unit\n"
            "  • Do NOT include human faces or realistic photography\n"
            "  • CRITICAL: every word you render must be spelled correctly — re-check each "
            "word before finalizing\n"
            "  • Keep every piece of text at least 5% of the canvas away from every edge — "
            "nothing may touch or clip the border"
        ),
    },
}


def _enlarge_b64(b64: str, size: str) -> str:
    """Scale the model's PNG up to `size` (LANCZOS). On any error, the original."""
    try:
        import base64, io
        from PIL import Image, ImageOps
        w, h = (int(x) for x in size.split("x"))
        img = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
        if img.size == (w, h):
            return b64
        buf = io.BytesIO()
        ImageOps.fit(img, (w, h), Image.LANCZOS).save(buf, "PNG", optimize=True)
        return base64.b64encode(buf.getvalue()).decode()
    except Exception as exc:
        logger.warning("generate_social_image: enlarge to %s failed: %s", size, exc)
        return b64


# ── Public API ────────────────────────────────────────────────────────────────

def generate_social_image(
    api_key:           str,
    platform:          str,
    topic:             str,
    post_text:         str = "",
    website_name:      str = "",
    quality:           str = "",
    reference_images:  "Optional[list[tuple[bytes, str]]]" = None,
) -> "Optional[tuple[str, str]]":
    """
    Generate a platform-specific social media image using OpenAI's gpt-image-2.

    quality may lower the module default (_QUALITY = "medium") but never
    raise it: "high" costs ~9x as much and is capped to "medium" (cost
    policy, 2026-12-30, production and testing alike).

    reference_images, when non-empty and platform is in _ENTITY_MODE_PLATFORMS,
    switches generation from images.generate() (an invented abstract graphic)
    to images.edit() composing the supplied real reference photos/logos into
    an editorial/news-style graphic instead — see entity_image_service.py for
    where these come from. Empty/None (the common case — most topics name no
    well-known real entity) or an unsupported platform falls back to the
    existing abstract-graphic path unchanged.

    Returns (base64_str, mime_type) on success, or None on any failure.
    Never raises — all errors are caught and logged.
    """
    quality = quality if quality in ("low", "medium") else _QUALITY
    spec = _PLATFORM_SPECS.get(platform.lower())
    if not spec:
        logger.warning("generate_social_image: unsupported platform '%s'", platform)
        return None

    brand    = (website_name or "ContentAI").strip()[:60]
    headline = (topic or "").strip()[:120]
    snippet  = (post_text or "").strip()[:280]

    use_entity_mode = bool(reference_images) and platform.lower() in _ENTITY_MODE_PLATFORMS

    print(f"[Social Image] starting — platform: {spec['label']}, topic: {headline!r}, entity_mode: {use_entity_mode}")
    logger.info("Social image generation — %s: %s (entity_mode=%s)", platform, headline, use_entity_mode)

    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key)

        if use_entity_mode:
            import io

            prompt = _build_entity_prompt(platform.lower(), headline, brand)
            # Plain BytesIO has no filename, so the SDK can't infer a
            # mimetype from it and the API rejects it as octet-stream —
            # pass explicit (filename, file, content_type) tuples instead.
            _EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
            files = [
                (f"ref_{i}.{_EXT.get(ct, 'png')}", io.BytesIO(img_bytes), ct)
                for i, (img_bytes, ct) in enumerate(reference_images)
            ]
            response = client.images.edit(
                model   = _IMAGE_MODEL,
                image   = files,
                prompt  = prompt,
                size    = spec["size"],
                quality = quality,
            )
        else:
            prompt = _build_prompt(spec, headline, snippet, brand, platform=platform.lower())
            response = client.images.generate(
                model   = _IMAGE_MODEL,
                prompt  = prompt,
                size    = spec["size"],
                quality = quality,
            )

        b64 = response.data[0].b64_json
        if not b64:
            logger.error("generate_social_image: %s returned no image data", platform)
            print(f"[Social Image] {_IMAGE_MODEL} returned no image data for {spec['label']}")
            return None
        if spec.get("out"):
            b64 = _enlarge_b64(b64, spec["out"])

        print(
            f"[Social Image] success — model={_IMAGE_MODEL}, "
            f"platform={spec['label']}, entity_mode={use_entity_mode}, b64_len={len(b64)}"
        )
        logger.info(
            "Social image OK — model=%s platform=%s entity_mode=%s len=%d",
            _IMAGE_MODEL, platform, use_entity_mode, len(b64),
        )
        return b64, "image/png"

    except Exception as exc:
        logger.error("generate_social_image (%s): %s", platform, exc)
        print(f"[Social Image] {_IMAGE_MODEL} failed — {spec['label']}: {exc}")
        return None


# ── Helpers ───────────────────────────────────────────────────────────────────

_TEXT_FREE_PLATFORMS = {"blog", "podcast", "google_business"}


def _build_entity_prompt(platform: str, headline: str, brand: str) -> str:
    style_prompt = _ENTITY_STYLE_PROMPTS[platform]
    return "\n".join([
        style_prompt,
        "",
        f"Headline / Topic: {headline}",
        f"Brand name (watermark): {brand}",
    ])


def _build_prompt(spec: dict, headline: str, snippet: str, brand: str, platform: str = "") -> str:
    style_prompt = spec["style_prompt"]
    if platform == "instagram":
        style_prompt = style_prompt.format(
            palette=random.choice(_ENERGETIC_PALETTES), motif=random.choice(_VISUAL_MOTIFS),
        )
    elif platform == "facebook":
        style_prompt = style_prompt.format(
            palette=random.choice(_WARM_PALETTES), motif=random.choice(_VISUAL_MOTIFS),
        )

    parts = [
        style_prompt,
        "",
        f"Content to feature on the image:",
        f"  Headline / Topic: {headline}",
    ]
    if snippet:
        parts.append(f"  Key message: {snippet[:200]}")

    if platform in _TEXT_FREE_PLATFORMS:
        # These specs already mandate zero rendered text (a website title
        # overlay, or — for google_business — the illusion of a real,
        # unbranded photo) — the watermark/legibility instructions below are
        # for the baked-in-text platforms only and would directly contradict
        # that if included here.
        parts.append(
            "Render a complete, publication-ready image with NO text, letters, numbers, "
            "logos, or watermarks anywhere — confirm the image is fully text-free before finalizing."
        )
        return "\n".join(parts)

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
