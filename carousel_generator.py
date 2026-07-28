"""
Carousel Generator — turns a blog article into a branded, swipeable LinkedIn
document post ("carousel"): Gemini writes the slide copy, Playwright renders
each slide as a branded HTML/CSS card, Pillow assembles the screenshots into
one multi-page PDF.

LinkedIn "carousels" are actually PDF document uploads — LinkedIn renders each
PDF page as a swipeable card in the feed. See zernio_service.upload_media() /
publish_to_linkedin() for how the resulting PDF gets attached to a post.

No imports from main.py, routes, or DB helpers.
"""
from __future__ import annotations

import html
import io
import json
import logging
from typing import List, Optional

logger = logging.getLogger("contentai.carousel_generator")


def _escape(text: str) -> str:
    """Slide copy is interpolated straight into HTML that Chromium renders.
    The brand name comes from a client-supplied business profile, so escape it
    rather than trusting it not to contain < or &."""
    return html.escape(text or "", quote=True)


# ── Slide palette (neutral dark — carries no company's branding) ─────────────
_BG       = "#0a0a0a"
_BG_SOFT  = "#1e2124"
_ACCENT   = "#4ade80"
_TEXT     = "#f8fafc"
_TEXT_DIM = "rgba(248,250,252,0.6)"

_SLIDE_W = 1080
_SLIDE_H = 1350  # LinkedIn document-post recommended portrait aspect (4:5)

_FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"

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


# ── Slide rendering (HTML/CSS → screenshot) ──────────────────────────────────

def _slide_html(slide: dict, index: int, total: int, brand: str = "") -> str:
    kind     = (slide.get("type") or "insight").lower()
    headline = (slide.get("headline") or "").strip()
    body     = (slide.get("body") or "").strip()
    dots     = "".join(
        f'<span style="width:{18 if i==index else 7}px;height:7px;border-radius:4px;'
        f'background:{_ACCENT if i==index else "rgba(248,250,252,0.25)"};'
        f'display:inline-block;margin:0 3px;transition:all .2s"></span>'
        for i in range(total)
    )

    if kind == "hook":
        headline_html = f'<div style="font-size:76px;font-weight:800;line-height:1.15;letter-spacing:-1px">{headline}</div>'
        body_html = ""
        glow = f"radial-gradient(circle at 50% 30%, rgba(74,222,128,0.18), transparent 60%), {_BG}"
    elif kind == "stat":
        headline_html = f'<div style="font-size:180px;font-weight:800;color:{_ACCENT};line-height:1;letter-spacing:-4px">{headline}</div>'
        body_html = f'<div style="font-size:34px;color:{_TEXT_DIM};margin-top:24px;max-width:820px">{body}</div>'
        glow = f"radial-gradient(circle at 50% 40%, rgba(74,222,128,0.14), transparent 55%), {_BG}"
    elif kind == "cta":
        headline_html = f'<div style="font-size:58px;font-weight:800;line-height:1.25;max-width:900px">{headline}</div>'
        body_html = f'<div style="font-size:30px;color:{_ACCENT};margin-top:28px;font-weight:600">{body}</div>'
        glow = f"radial-gradient(circle at 50% 60%, rgba(74,222,128,0.16), transparent 60%), {_BG}"
    else:  # insight
        headline_html = (
            f'<div style="font-size:24px;font-weight:700;color:{_ACCENT};letter-spacing:2px;'
            f'text-transform:uppercase;margin-bottom:22px">{headline}</div>'
        )
        body_html = f'<div style="font-size:46px;font-weight:600;line-height:1.35;max-width:900px">{body}</div>'
        glow = _BG

    # The client's own name, or nothing at all — never a platform mark.
    brand_html = (
        f'<span style="font-size:16px;letter-spacing:3px;color:rgba(248,250,252,0.5);'
        f'text-transform:uppercase;font-weight:700">{_escape(brand)}</span>'
        if brand.strip()
        else "<span></span>"  # keeps the footer's space-between layout intact
    )

    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
      *{{margin:0;padding:0;box-sizing:border-box}}
      body{{width:{_SLIDE_W}px;height:{_SLIDE_H}px;background:{glow};
            font-family:{_FONT};color:{_TEXT};display:flex;flex-direction:column;
            justify-content:center;align-items:flex-start;padding:90px;position:relative;overflow:hidden}}
      .badge{{position:absolute;top:70px;right:90px;font-size:22px;color:{_TEXT_DIM};font-weight:600}}
      .footer{{position:absolute;bottom:56px;left:90px;right:90px;display:flex;
               justify-content:space-between;align-items:center}}
    </style></head><body>
      <div class="badge">{index+1:02d} / {total:02d}</div>
      {headline_html}
      {body_html}
      <div class="footer">
        {brand_html}
        <div>{dots}</div>
      </div>
    </body></html>"""


def render_carousel_pdf(slides: List[dict], brand: str = "") -> Optional[bytes]:
    """Render slide dicts to HTML cards and assemble into one PDF.

    brand: the client's own business name, shown in each slide footer. Left
    empty the footer simply carries no wordmark — which is correct, since these
    slides go out on the client's LinkedIn, not ours.
    """
    if not slides:
        return None
    try:
        from playwright.sync_api import sync_playwright
        from PIL import Image
    except ImportError as exc:
        logger.error("render_carousel_pdf: missing dependency: %s", exc)
        return None

    pngs: List[bytes] = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": _SLIDE_W, "height": _SLIDE_H})
            total = len(slides)
            for i, slide in enumerate(slides):
                page.set_content(_slide_html(slide, i, total, brand))
                pngs.append(page.screenshot(type="png"))
            browser.close()
    except Exception as exc:
        logger.error("render_carousel_pdf: rendering failed: %s", exc)
        return None

    try:
        images = [Image.open(io.BytesIO(b)).convert("RGB") for b in pngs]
        buf = io.BytesIO()
        images[0].save(buf, format="PDF", save_all=True, append_images=images[1:])
        return buf.getvalue()
    except Exception as exc:
        logger.error("render_carousel_pdf: PDF assembly failed: %s", exc)
        return None
