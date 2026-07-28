"""
Carousel Generator — turns a blog article into a branded, swipeable LinkedIn
document post ("carousel"): Gemini writes the slide copy, Pillow draws each
slide and assembles them into one multi-page PDF.

LinkedIn "carousels" are actually PDF document uploads — LinkedIn renders each
PDF page as a swipeable card in the feed. See zernio_service.upload_media() /
publish_to_linkedin() for how the resulting PDF gets attached to a post.

Slides are drawn directly with Pillow rather than rendered through a headless
browser. The previous implementation built HTML/CSS and screenshotted it with
Playwright, which failed in production: Render's native Python runtime does
not grant root, so `playwright install chromium` cannot install Chromium's OS
dependencies, and every carousel silently came back empty. render.yaml called
that risk out in advance. A slide is a background, a headline, some body text
and a footer — no layout engine required — so the browser was a large runtime
dependency bought for very little.

Two things improved as a side effect. The font is now bundled with the repo,
so output is byte-identical on macOS and on Render; the old CSS font stack
("-apple-system, …, Helvetica, Arial") silently resolved to a different
typeface on each. And rendering dropped from a browser launch per deck to a
few milliseconds per slide.

No imports from main.py, routes, or DB helpers.
"""
from __future__ import annotations

import io
import json
import logging
import os
from typing import List, Optional, Tuple

logger = logging.getLogger("contentai.carousel_generator")

# ── Slide palette (neutral dark — carries no company's branding) ─────────────
_BG       = (10, 10, 10)
_ACCENT   = (74, 222, 128)
_TEXT     = (248, 250, 252)
_TEXT_DIM = (248, 250, 252, 153)   # 60% alpha, matching the old rgba()

_SLIDE_W = 1080
_SLIDE_H = 1350  # LinkedIn document-post recommended portrait aspect (4:5)
_PAD     = 90    # matches the old CSS padding

_FONT_DIR  = os.path.join(os.path.dirname(__file__), "static", "brand", "fonts")
_FONT_BOLD = os.path.join(_FONT_DIR, "DejaVuSans-Bold.ttf")
_FONT_REG  = os.path.join(_FONT_DIR, "DejaVuSans.ttf")

# NOTE: slides used to carry the DivyaNetra logo (and fell back to a hardcoded
# "DivyaNetra AI" wordmark when the file failed to load). Both are gone. These
# carousels publish to the CLIENT's own LinkedIn account via
# publish_workflow_to_linkedin(), so any agency or platform mark on them is
# somebody else's branding on the client's feed — putting the NetraSocial mark
# there instead would repeat the same mistake. The footer now carries the
# client's own brand name, which the caller already has to hand.


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return text.strip()


# ── Slide copy (Gemini) ───────────────────────────────────────────────────────

def generate_slide_content(model, topic: str, article_content: str, website_name: str) -> List[dict]:
    """
    Ask Gemini for a 7-slide LinkedIn carousel derived from the blog article.
    Returns a list of {"type": "hook"|"insight"|"stat"|"cta", "headline": str, "body": str}.
    Never raises — returns [] on failure so callers can fail soft.
    """
    snippet = (article_content or topic)[:4000]
    prompt = (
        f"You are a LinkedIn carousel (document post) copywriter for {website_name or 'a professional brand'}.\n\n"
        f"Source article:\n---\nTopic: {topic}\n\n{snippet}\n---\n\n"
        "Turn this into a 7-slide LinkedIn carousel. Return ONLY a JSON array of exactly 7 objects, "
        'each with "type", "headline", "body":\n'
        '  Slide 1 type "hook": headline = a scroll-stopping stat, sharp claim, or specific result '
        "(max 12 words). body: empty string.\n"
        '  Slides 2-3 type "insight": headline = a short label (max 6 words), '
        "body = one concrete point, max 2 sentences.\n"
        '  Slide 4 type "stat": headline = a single striking number/stat (max 6 words, e.g. "73%"), '
        "body = 1 short sentence of context.\n"
        '  Slides 5-6 type "insight": same shape as slides 2-3, continuing the argument.\n'
        '  Slide 7 type "cta": headline = a specific, debate-inviting question, '
        "body = a one-line prompt to comment or follow.\n\n"
        "No markdown formatting, no extra commentary. Start with [ and end with ]."
    )

    try:
        try:
            raw = model.generate_content(
                prompt, generation_config={"response_mime_type": "application/json"},
            ).text
        except Exception:
            raw = model.generate_content(prompt).text
        stripped = _strip_fences(raw)
        try:
            slides = json.loads(stripped)
        except json.JSONDecodeError:
            from json_repair import repair_json
            slides = json.loads(repair_json(stripped))
        if not isinstance(slides, list) or not slides:
            raise ValueError("Gemini did not return a slide list")
        return slides
    except Exception as exc:
        logger.error("generate_slide_content: %s", exc)
        return []




# ── Slide rendering (Pillow, no browser) ─────────────────────────────────────

def _font(size: int, bold: bool = True):
    from PIL import ImageFont

    return ImageFont.truetype(_FONT_BOLD if bold else _FONT_REG, size)


def _wrap(text: str, font, max_w: int) -> List[str]:
    """Greedy word wrap measured against the real font metrics.

    CSS did this for free; drawing directly means doing it by hand. A single
    word longer than the line (a URL, a long compound) is left to overflow
    rather than hyphenated — breaking mid-word reads worse than a slightly
    wide line, and slide copy is prompted to stay short.
    """
    words, lines, cur = (text or "").split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if font.getlength(trial) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _glow(img, cx: float, cy: float, radius: float, intensity: float):
    """Soft radial accent behind the copy — the CSS radial-gradient equivalent.

    Falls back to a flat background if numpy is unavailable, since the glow is
    decorative and must never be the reason a carousel fails to render.
    """
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return img

    h, w = _SLIDE_H, _SLIDE_W
    yy, xx = np.mgrid[0:h, 0:w]
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / radius
    alpha = np.clip(1.0 - dist, 0, 1) ** 2 * intensity
    layer = np.zeros((h, w, 4), dtype=np.uint8)
    layer[..., 0], layer[..., 1], layer[..., 2] = _ACCENT
    layer[..., 3] = (alpha * 255).astype(np.uint8)
    return Image.alpha_composite(img, Image.fromarray(layer, "RGBA"))


def _tracked(draw, xy, text: str, font, fill, tracking: float):
    """Draw text with letter-spacing. Pillow has no tracking option, so the
    string is drawn a glyph at a time — used for the small uppercase labels
    where the spacing is doing real typographic work."""
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += font.getlength(ch) + tracking
    return x


def _render_slide(slide: dict, index: int, total: int, brand: str = ""):
    from PIL import Image, ImageDraw

    kind     = (slide.get("type") or "insight").lower()
    headline = (slide.get("headline") or "").strip()
    body     = (slide.get("body") or "").strip()
    inner_w  = _SLIDE_W - 2 * _PAD

    img = Image.new("RGBA", (_SLIDE_W, _SLIDE_H), _BG + (255,))
    # Glow position/strength per slide type, matching the old CSS gradients.
    if kind == "hook":
        img = _glow(img, _SLIDE_W * 0.5, _SLIDE_H * 0.30, _SLIDE_W * 0.75, 0.18)
    elif kind == "stat":
        img = _glow(img, _SLIDE_W * 0.5, _SLIDE_H * 0.40, _SLIDE_W * 0.70, 0.14)
    elif kind == "cta":
        img = _glow(img, _SLIDE_W * 0.5, _SLIDE_H * 0.60, _SLIDE_W * 0.75, 0.16)

    draw = ImageDraw.Draw(img)

    # ── Body block, vertically centred as a whole ────────────────────────────
    blocks: List[tuple] = []   # (lines, font, fill, line_height, space_after)
    if kind == "hook":
        f = _font(76)
        blocks.append((_wrap(headline, f, inner_w), f, _TEXT, 88, 0))
    elif kind == "stat":
        f = _font(180)
        blocks.append(([headline], f, _ACCENT, 186, 24))
        fb = _font(34, bold=False)
        blocks.append((_wrap(body, fb, 820), fb, _TEXT_DIM, 46, 0))
    elif kind == "cta":
        f = _font(58)
        blocks.append((_wrap(headline, f, 900), f, _TEXT, 73, 28))
        fb = _font(30)
        blocks.append((_wrap(body, fb, 900), fb, _ACCENT, 42, 0))
    else:  # insight
        f = _font(24)
        blocks.append(([headline.upper()], f, _ACCENT, 32, 22))
        fb = _font(46)
        blocks.append((_wrap(body, fb, 900), fb, _TEXT, 62, 0))

    total_h = sum(len(l) * lh + after for l, _, _, lh, after in blocks)
    y = (_SLIDE_H - total_h) / 2

    for lines, fnt, fill, lh, after in blocks:
        for i, line in enumerate(lines):
            # The insight label is the one place tracking carries meaning.
            if kind == "insight" and fnt.size == 24 and i == 0:
                _tracked(draw, (_PAD, y), line, fnt, fill, 2)
            else:
                draw.text((_PAD, y), line, font=fnt, fill=fill)
            y += lh
        y += after

    # ── Badge: 01 / 04 ──────────────────────────────────────────────────────
    fb = _font(22, bold=False)
    badge = f"{index + 1:02d} / {total:02d}"
    draw.text((_SLIDE_W - _PAD - fb.getlength(badge), 70), badge, font=fb, fill=_TEXT_DIM)

    # ── Footer: client's brand (never a platform mark) + progress dots ───────
    fy = _SLIDE_H - 56
    if brand.strip():
        fbr = _font(16)
        _tracked(draw, (_PAD, fy - 8), brand.upper(), fbr, (248, 250, 252, 128), 3)

    dot_x = _SLIDE_W - _PAD
    for i in range(total - 1, -1, -1):
        w = 18 if i == index else 7
        dot_x -= w
        draw.rounded_rectangle(
            [dot_x, fy - 2, dot_x + w, fy + 5], radius=4,
            fill=_ACCENT if i == index else (248, 250, 252, 64),
        )
        dot_x -= 6

    return img.convert("RGB")


def render_carousel_pdf(slides: List[dict], brand: str = "") -> Optional[bytes]:
    """Draw slide dicts and assemble them into one multi-page PDF.

    brand: the client's own business name, shown in each slide footer. Left
    empty the footer simply carries no wordmark — which is correct, since these
    slides go out on the client's LinkedIn, not ours.
    """
    if not slides:
        return None
    try:
        from PIL import Image  # noqa: F401 — surfaces a missing Pillow clearly
    except ImportError as exc:
        logger.error("render_carousel_pdf: Pillow unavailable: %s", exc)
        return None

    try:
        total = len(slides)
        images = [_render_slide(s, i, total, brand) for i, s in enumerate(slides)]
        buf = io.BytesIO()
        images[0].save(buf, format="PDF", save_all=True, append_images=images[1:])
        logger.info("render_carousel_pdf: %d slide(s) drawn", total)
        return buf.getvalue()
    except Exception as exc:
        logger.error("render_carousel_pdf: %s", exc)
        return None
