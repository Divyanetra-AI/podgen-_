"""
Image engine v2: brand-aware, reference-guided images for one pipeline run,
behind IMAGE_ENGINE_V2 (off = the previous social_image_generator path).

Three OpenAI image calls per run, as before:
  1. square hook image (1536x1536): a short headline (written by the content
     analysis, rendered verbatim), brand palette, a layout archetype chosen
     for the topic type and rotated per client, verified non-person
     references → Instagram + Facebook
  2. landscape key art (1536x800), drawn text-free by the model; code then
     adds the same headline as a compact one-line label → blog cover, and as
     a one-line band (no extra API call) → LinkedIn + Twitter
  3. Google Business photo (1200x896): photoreal, no text, no logo unless the
     client turned gbp_logo on

Real people: their photos are NEVER sent to the model, and the model is told
never to draw them. A verified, freely licensed photo is placed by code,
unaltered, as a small framed inset with name + credit.

The model never draws a logo, watermark or the company name. It is told to
keep one corner calm; brand_compositor then stamps the real logo + name there.
If OpenAI fails (e.g. out of credit) images 1 and 2 become code-drawn brand
cards, so no WhatsApp preview goes out without an image; GBP is skipped (a
fake "photo" would be worse than none).

Pure: plain arguments, injectable OpenAI client / fetchers, no imports from
main.py, routes or DB helpers. Never raises to the caller.
"""
from __future__ import annotations

import base64
import concurrent.futures as cf
import io
import logging
import random
import re
import time
from typing import Callable, Optional

import brand_compositor as bc

logger = logging.getLogger("contentai.image_engine")

IMAGE_MODEL = "gpt-image-2"
SQUARE_SIZE = "1536x1536"
LANDSCAPE_SIZE = "1536x800"
GBP_SIZE = "1200x896"
# Cost policy (decided 2026-12-30, production and testing alike): every OpenAI
# image is "medium" quality at about one megapixel, roughly ₹4-5 an image
# instead of ~₹40 for high at 1536x1536. The model is asked for GEN_SIZE and
# openai_image() enlarges the result to the output size above, so the
# compositor (stamp, headline band, inset, brand card) sees the same canvas
# sizes as before. "high" is never sent: openai_image() caps it.
IMAGE_QUALITY = "medium"
GEN_SIZE = {SQUARE_SIZE: "1024x1024", LANDSCAPE_SIZE: "1344x704", GBP_SIZE: "1024x768"}
HISTORY_WINDOW = 8

# ── layout archetypes ─────────────────────────────────────────────────────────
# corners: where the brand stamp may go (the layout keeps its text elsewhere).
ARCHETYPES = {
    "poster_type": {
        "types": ("news", "prediction", "popular_topic", "mythbust", "explainer"),
        "corners": ("bottom-left", "bottom-right"),
        "square": "Big typographic poster: the headline IS the visual, set huge across the upper two thirds, "
                  "one or two key words emphasised in the accent colour; a single small supporting object below.",
        "landscape": "Bold graphic composition built around one large symbolic object on the right third, "
                     "generous calm space on the left.",
    },
    "editorial_photo": {
        "types": ("news", "prediction", "popular_topic", "comparison"),
        "corners": ("top-left", "top-right"),
        "square": "Editorial magazine cover: one strong photographic focal subject filling the frame, "
                  "headline in a clean band across the lower third.",
        "landscape": "Cinematic editorial photograph: one focal subject on a rule-of-thirds line, shallow depth of field.",
    },
    "split_contrast": {
        "types": ("mythbust", "comparison"),
        "corners": ("bottom-left", "bottom-right"),
        "square": "Split-screen composition: two contrasting halves (myth vs fact, before vs after, option A vs B) "
                  "divided by a clean diagonal or vertical seam, headline across the top.",
        "landscape": "Split composition: two contrasting halves divided by a clean seam, each with one clear object.",
    },
    "big_stat": {
        "types": ("news", "explainer", "prediction"),
        "corners": ("bottom-left", "bottom-right", "top-right"),
        "square": "One oversized number, word or symbol from the story dominates the canvas; the headline sits "
                  "beneath it in smaller bold type. Only use a number that appears in the content.",
        "landscape": "One oversized abstract shape or symbol tied to the story dominates; strong negative space.",
    },
    "quote_card": {
        "types": ("audience_question",),
        "corners": ("bottom-left", "bottom-right"),
        "square": "Question card: the headline framed as the reader's real question in large type with oversized "
                  "quotation or question marks as the graphic device, calm textured background.",
        "landscape": "Calm, inviting scene that suggests a person thinking through a question; soft textures.",
    },
    "checklist": {
        "types": ("how_to",),
        "corners": ("top-right", "bottom-right"),
        "square": "Step card: the headline at top, below it three simple pictogram steps in a row or column "
                  "(icons only, no extra words), clean and practical.",
        "landscape": "Overhead flat-lay of the tools or materials involved in doing this task, neatly arranged.",
    },
    "isometric_object": {
        "types": ("explainer", "how_to", "comparison"),
        "corners": ("top-left", "bottom-left"),
        "square": "One clean isometric object or mini-diagram explaining the idea, floating on a calm background, "
                  "headline above it.",
        "landscape": "One clean isometric object or mini-diagram explaining the idea, floating in space.",
    },
    "negative_space": {
        "generalist": True,     # fits anything, so it only wins when nothing specific does
        "types": ("explainer", "audience_question", "news", "how_to", "mythbust", "comparison",
                  "prediction", "popular_topic"),
        "corners": ("top-left", "top-right", "bottom-left", "bottom-right"),
        "square": "Minimal composition: one small, precise focal object, lots of calm negative space, headline "
                  "set confidently in the open space.",
        "landscape": "Minimal composition: one small, precise focal object, lots of calm negative space.",
    },
}

PALETTE_ROLES = ("brand_dominant", "neutral_accent", "dark_mode", "light_mode", "duotone")
LIGHTING = (
    "soft window light, 50mm lens, eye level",
    "golden-hour side light, 35mm lens, slightly low angle",
    "crisp studio light with a soft shadow, 85mm lens",
    "overcast diffuse daylight, top-down view",
    "moody low-key light with one rim light, 50mm lens",
    "bright high-key light, wide 28mm lens",
)


def choose_variation(topic_type: str, history: list, has_person_ref: bool = False,
                     rng: Optional[random.Random] = None) -> dict:
    """
    Pick archetype + palette role + lighting: fit the topic type, never repeat
    the previous run's archetype, avoid any combo used in the last 6 runs,
    prefer the least recently used. history = recent variations, newest first.
    """
    rng = rng or random.Random()
    recent = [h for h in (history or []) if isinstance(h, dict)][:HISTORY_WINDOW]
    last_arch = recent[0].get("archetype") if recent else None
    combos = {(h.get("archetype"), h.get("palette_role")) for h in recent[:6]}

    def age(key, val):
        for i, h in enumerate(recent):
            if h.get(key) == val:
                return i
        return HISTORY_WINDOW + 1

    best, best_score = None, None
    for arch, spec in ARCHETYPES.items():
        if arch == last_arch:
            continue
        fit = (1 if spec.get("generalist") else 3) if topic_type in spec["types"] else 0
        if has_person_ref and arch == "editorial_photo":
            fit += 2      # a real news story reads best as an editorial scene
        for role in PALETTE_ROLES:
            if (arch, role) in combos:
                continue
            score = fit + age("archetype", arch) * 0.6 + age("palette_role", role) * 0.3 + rng.random() * 0.5
            if best_score is None or score > best_score:
                best, best_score = (arch, role), score
    if best is None:
        best = (rng.choice([a for a in ARCHETYPES if a != last_arch] or list(ARCHETYPES)), rng.choice(PALETTE_ROLES))
    lighting = max(LIGHTING, key=lambda l: age("lighting", l) + rng.random() * 0.5)
    return {"archetype": best[0], "palette_role": best[1], "lighting": lighting}


# ── prompts ───────────────────────────────────────────────────────────────────

def palette_text(kit: dict, role: str) -> str:
    c = kit.get("colors") or {}
    p, s, a = c.get("primary"), c.get("secondary"), c.get("accent") or c.get("secondary")
    bg, txt = c.get("background") or "#ffffff", c.get("text") or "#111111"
    if not p:
        mood = kit.get("mood") or "professional, credible"
        return (f"A restrained palette that feels {mood}: mostly deep neutrals with one confident accent colour. "
                "No rainbow gradients.")
    acc = f" and {a}" if a else ""
    return {
        "brand_dominant": f"Background dominated by the brand colour {p}, with {s or 'a lighter tint of it'} and {txt if bg != txt else '#ffffff'} for contrast.",
        "neutral_accent": f"Calm neutral background ({bg}), the brand colour {p}{acc} used only as accents.",
        "dark_mode": f"Deep, dark background (near-black tinted toward {p}), the brand colour {p}{acc} glowing as highlights.",
        "light_mode": f"Bright, airy light background, crisp {p} accents{acc}, plenty of white space.",
        "duotone": f"Duotone treatment in {p} and {s or a or '#ffffff'} only.",
    }.get(role, f"Brand colours {p}{acc} on {bg}.")


def _corner_words(corner_list) -> str:
    names = {"top-left": "top-left", "top-right": "top-right", "bottom-left": "bottom-left", "bottom-right": "bottom-right"}
    return " or ".join(names[c] for c in corner_list)


def safeguard_text(model_refs: list, no_likeness: list, inset: Optional[dict] = None) -> str:
    """
    model_refs: the references the model actually receives (never people).
    no_likeness: every real person in the story; none of them may be drawn.
    inset: the real photo code places afterwards ({"name", "corner"}), if any.
    """
    lines = []
    if not model_refs:
        lines.append("Do not depict any real, identifiable person, and do not draw any real company's logo or branding. "
                     "Use conceptual, symbolic imagery instead.")
    else:
        if any(r.get("entity_type") in ("company", "product") for r in model_refs):
            lines.append("Reference photos of buildings or products may appear as photographed. Do not draw, redraw or "
                         "invent any company logo.")
        if any(r.get("entity_type") in ("event", "place") for r in model_refs):
            lines.append("Reference photos of the real event/place are for the true setting and objects; do not add "
                         "any real person to them.")
        if any(r.get("kind") == "scene" for r in model_refs):
            lines.append("Scene reference photos are for setting and mood; do not copy them exactly.")
    if no_likeness:
        lines.append("Never draw the face, likeness or body of: " + ", ".join(no_likeness[:8]) + ". Never invent "
                     "what they look like or show them doing anything. Any people in the image must be anonymous and "
                     "non-identifiable: seen from behind, silhouetted, out of focus, or hands only.")
    if inset:
        lines.append(f"A real, credited photo of {inset['name']} is added separately by the designer in the "
                     f"{inset['corner']} area: keep that area plain, and do not draw that person anywhere.")
    lines.append("No other real, identifiable people.")
    lines.append("Screens, phones, chat bubbles, documents and signs show only abstract shapes and lines: no readable "
                 "words, letters or numbers anywhere except the headline.")
    return "\n".join("  • " + l for l in lines)


def short_headline(topic: str) -> str:
    """Fallback when the analysis gave no headline: the topic's first clause, at most 8 words."""
    first = re.split(r"[:|—–]", topic or "")[0].strip() or (topic or "").strip()
    words = first.split()
    return first if len(words) <= 8 else " ".join(words[:7]) + "…"


def build_square_prompt(headline: str, key_message: str, kit: dict, variation: dict,
                        model_refs: list, no_likeness: list, hook: str,
                        stamp_corners=None, inset: Optional[dict] = None) -> str:
    arch = ARCHETYPES[variation["archetype"]]
    corners = stamp_corners or arch["corners"]
    style = ", ".join(kit.get("style_keywords") or []) or (kit.get("mood") or "confident, credible")
    avoid = ", ".join(kit.get("avoid") or [])
    font_cat = (kit.get("fonts") or {}).get("heading_category") or "sans"
    shape = kit.get("shape") or "rounded"
    parts = [
        "Design a scroll-stopping square social post image that makes people stop and read.",
        f"Layout: {arch['square']}",
        f"Visual hook: {hook}" if hook else "",
        f"Colour: {palette_text(kit, variation['palette_role'])}",
        f"Brand feel: {style}. Shapes: {'soft, rounded' if shape in ('rounded', 'pill', 'soft') else 'crisp, angular'} geometry.",
        f"Lighting/camera for any photographic element: {variation['lighting']}.",
        f"Typography: a {'serif' if font_cat == 'serif' else 'clean sans-serif'} headline, huge, bold, perfectly legible at thumbnail size.",
        "",
        f'Headline — render EXACTLY this text, letter for letter: "{headline}"',
        "  You may set it in capitals or split it across lines, but never change, add, drop or re-spell any letter "
        "or word, and add no other words.",
        f"  (Context only, do not write it: {key_message[:200]})" if key_message else "",
        "",
        "Rules:",
        f"  • Keep the {_corner_words(corners)} corner area (about 24% wide x 14% tall) plain, calm and free of text "
        "or detail — a logo is added there later.",
        (f"  • Keep the {inset['corner']} area (about 32% wide x 42% tall) plain, calm and free of text — a framed "
         "photo is placed there later.") if inset else "",
        "  • Do NOT draw any logo, watermark, brand name, signature, URL or handle anywhere.",
        "  • The headline is the ONLY text in the image. Keep all text at least 6% away from every edge.",
        safeguard_text(model_refs, no_likeness, inset),
    ]
    if avoid:
        parts.append(f"  • Avoid: {avoid}.")
    if model_refs:
        parts.insert(1, "Use the attached reference image(s) as the real subject/setting of the image.")
    return "\n".join(p for p in parts if p is not None)


def build_landscape_prompt(headline: str, kit: dict, variation: dict, model_refs: list,
                           no_likeness: list, hook: str, inset: Optional[dict] = None) -> str:
    arch = ARCHETYPES[variation["archetype"]]
    style = ", ".join(kit.get("style_keywords") or []) or (kit.get("mood") or "confident, credible")
    imagery = "; ".join(kit.get("imagery") or [])
    parts = [
        "Create a wide editorial key-art image for an article and its social posts.",
        "It must contain ZERO text: no letters, words, numbers, logos, watermarks or signage of any kind — a "
        "title label is added on top afterwards.",
        f"Composition: {arch['landscape']}",
        f"Visual hook: {hook}" if hook else "",
        f"Subject: the story '{headline}'.",
        f"Settings that fit this business: {imagery}." if imagery else "",
        f"Colour: {palette_text(kit, variation['palette_role'])}",
        f"Brand feel: {style}. Lighting/camera: {variation['lighting']}.",
        "Rules:",
        "  • Keep the lower-left area and the lower third calmer and darker (a title label is laid over it) and keep "
        "the top-left and top-right corners plain (a logo is added there).",
        (f"  • Keep the {inset['corner']} area (about 24% wide x 60% tall) plain — a framed photo is placed there."
         if inset else ""),
        safeguard_text(model_refs, no_likeness, inset),
    ]
    if model_refs:
        parts.insert(1, "Use the attached reference image(s) as the real subject/setting of the image.")
    return "\n".join(p for p in parts if p)


def build_gbp_prompt(topic: str, post_text: str, kit: dict, variation: dict) -> str:
    imagery = "; ".join(kit.get("imagery") or [])
    return "\n".join(p for p in [
        "Photorealistic image for a Google Business Profile post. It appears beside real customer photos on "
        "Google Search and Maps, so it must read as an authentic photo of this business's real work, product or space.",
        f"Topic: {topic}",
        f"Post: {post_text[:240]}" if post_text else "",
        f"Settings that fit this business: {imagery}." if imagery else "",
        f"Lighting/camera: {variation['lighting']}. Natural, true-to-life colour; subtle hints of {(kit.get('colors') or {}).get('primary') or 'the brand colour'} in props are fine.",
        "ZERO text, letters, numbers, logos, signage or watermarks. No human faces (objects, hands, spaces, products instead). "
        "No real, identifiable people.",
    ] if p)


# ── OpenAI ────────────────────────────────────────────────────────────────────

def classify_openai_error(exc: Exception) -> str:
    msg = f"{type(exc).__name__}: {exc}".lower()
    if "insufficient_quota" in msg or "credit" in msg or "billing" in msg:
        return "openai_out_of_credit"
    if "content_policy" in msg or "moderation" in msg or "safety" in msg:
        return "openai_refused"
    if "rate" in msg and "limit" in msg:
        return "openai_rate_limited"
    if "timeout" in msg:
        return "openai_timeout"
    return "openai_error"


def _cap_quality(quality: str) -> str:
    """Never above IMAGE_QUALITY ("high" costs ~9x as much)."""
    return quality if quality in ("low", "medium") else IMAGE_QUALITY


def _enlarge(png: bytes, size: str) -> bytes:
    """The model's ~1MP image scaled to the output size (cropped to fit if the shape differs a little)."""
    from PIL import Image, ImageOps
    w, h = (int(x) for x in size.split("x"))
    img = Image.open(io.BytesIO(png)).convert("RGB")
    if img.size == (w, h):
        return png
    img = ImageOps.fit(img, (w, h), Image.LANCZOS)
    return bc.to_png(img)


def openai_image(client, prompt: str, size: str, quality: str, references: list) -> tuple:
    """(png_bytes at `size`, None) or (None, reason). references: [(bytes, content_type), ...].
    The model is asked for GEN_SIZE[size] at medium quality at most; see IMAGE_QUALITY."""
    gen, quality = GEN_SIZE.get(size, size), _cap_quality(quality)
    try:
        if references:
            ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
            files = [(f"ref_{i}.{ext.get(ct, 'png')}", io.BytesIO(b), ct) for i, (b, ct) in enumerate(references)]
            resp = client.images.edit(model=IMAGE_MODEL, image=files, prompt=prompt, size=gen, quality=quality)
        else:
            resp = client.images.generate(model=IMAGE_MODEL, prompt=prompt, size=gen, quality=quality)
        b64 = resp.data[0].b64_json if resp and resp.data else None
        return (_enlarge(base64.b64decode(b64), size), None) if b64 else (None, "openai_empty")
    except Exception as exc:
        reason = classify_openai_error(exc)
        logger.warning("image_engine: OpenAI %s failed (%s): %s", size, reason, str(exc)[:200])
        return None, reason


# ── the run ───────────────────────────────────────────────────────────────────

def _open(png: bytes):
    from PIL import Image
    return Image.open(io.BytesIO(png)).convert("RGB")


def _credit(ref: dict) -> str:
    artist = " ".join((ref.get("artist") or "").split()) or "Wikimedia Commons"
    return f"Photo: {artist} · {ref.get('license') or 'free licence'}"


def _split_corners(corners) -> tuple:
    """(stamp corners, inset corner): the inset takes the right-hand calm corner
    the layout already keeps free; the logo gets the rest."""
    corners = tuple(corners)
    inset = next((c for c in ("bottom-right", "top-right") if c in corners), None)
    if inset and len(corners) > 1:
        return tuple(c for c in corners if c != inset), inset
    other = {"top-left": "top-right", "bottom-left": "bottom-right"}.get(corners[0], "top-right")
    return tuple(c for c in corners if c != other) or ("top-left",), other


def make_run_images(*, openai_client, topic: str, key_message: str, kit: dict, pack: Optional[dict],
                    people_without_photo: list, hook: str, history: list, topic_type: str,
                    fonts: bc.FontResolver, logo_fetch: Callable[[str], Optional[bytes]],
                    headline: str = "", square_quality: str = IMAGE_QUALITY, landscape_quality: str = IMAGE_QUALITY,
                    rng: Optional[random.Random] = None) -> dict:
    """
    The square hook image, the cover (one-line label) and its headline-band
    variant. Always returns PNG bytes for all three (brand cards on failure) plus meta.
    """
    started = time.monotonic()
    all_refs = list((pack or {}).get("references") or [])
    person_refs = [r for r in all_refs if r.get("entity_type") == "person"]
    model_refs = [r for r in all_refs if r.get("entity_type") != "person"]   # people never go to the model
    refs = [(r["data"], r["content_type"]) for r in model_refs]
    person = person_refs[0] if person_refs else None
    no_likeness = list(dict.fromkeys([r["name"] for r in person_refs] + list(people_without_photo or [])))
    headline = " ".join((headline or "").split()) or short_headline(topic)

    variation = choose_variation(topic_type, history, bool(person), rng)
    arch = ARCHETYPES[variation["archetype"]]
    sq_corners, sq_inset = (_split_corners(arch["corners"]) if person else (arch["corners"], None))
    ls_corners, ls_inset = (("top-left",), "top-right") if person else (("top-left", "top-right"), None)
    sq_inset_d = {"name": person["name"], "corner": sq_inset} if person else None
    ls_inset_d = {"name": person["name"], "corner": ls_inset} if person else None
    sq_prompt = build_square_prompt(headline, key_message, kit, variation, model_refs, no_likeness, hook,
                                    sq_corners, sq_inset_d)
    ls_prompt = build_landscape_prompt(topic, kit, variation, model_refs, no_likeness, hook, ls_inset_d)

    results = {}
    if openai_client is not None:
        with cf.ThreadPoolExecutor(max_workers=2) as ex:
            fs = {ex.submit(openai_image, openai_client, sq_prompt, SQUARE_SIZE, square_quality, refs): "square",
                  ex.submit(openai_image, openai_client, ls_prompt, LANDSCAPE_SIZE, landscape_quality, refs): "landscape"}
            for f in cf.as_completed(fs):
                try:
                    results[fs[f]] = f.result()
                except Exception as exc:
                    results[fs[f]] = (None, classify_openai_error(exc))
    else:
        results = {"square": (None, "openai_not_configured"), "landscape": (None, "openai_not_configured")}

    logo = None
    try:
        logo = bc.load_logo(kit, logo_fetch) if kit.get("logo_enabled", True) else None
    except Exception as exc:
        logger.info("image_engine: logo unavailable: %s", type(exc).__name__)

    def add_inset(img, corner, frac):
        if not person:
            return img, None
        try:
            return bc.photo_inset(img, person["data"], person["name"], _credit(person), corner, frac, kit, fonts)
        except Exception as exc:
            logger.warning("image_engine: photo inset failed: %s", type(exc).__name__)
            return img, None

    fallbacks, stamps, insets = {}, {}, {}
    sq_png, sq_err = results.get("square", (None, "openai_error"))
    if sq_png:
        img = _open(sq_png)
    else:
        fallbacks["square"] = sq_err
        if person:      # card text kept clear of the inset at top-right
            sq_corners, sq_inset = ("bottom-left", "bottom-right"), "top-right"
        img = bc.brand_card((1536, 1536), headline, kit, fonts, None, with_text=True,
                            text_w_frac=0.58 if person else 1.0, stamp=False)
        if not person:
            sq_corners = ("bottom-left", "bottom-right")
    img, insets["square"] = add_inset(img, sq_inset, 0.26)
    img, stamps["square"] = bc.stamp_brand(img, kit, logo, fonts, sq_corners)
    square = bc.to_png(img)

    ls_png, ls_err = results.get("landscape", (None, "openai_error"))
    if ls_png:
        base = _open(ls_png)
    else:
        fallbacks["landscape"] = ls_err
        base = bc.brand_card((1536, 800), topic, kit, fonts, None, with_text=False, stamp=False)
    base, insets["cover"] = add_inset(base, ls_inset, 0.17)
    cover_img, stamps["cover"] = bc.stamp_brand(base, kit, logo, fonts, ls_corners)
    cover_img, label = bc.draw_label(cover_img, headline, kit, fonts, "bottom-left")
    banded = bc.draw_headline_band(base, headline, kit, fonts, max_lines=1)
    social_img, stamps["social"] = bc.stamp_brand(banded, kit, logo, fonts, ls_corners)

    meta = {
        "engine": "v2", "variation": variation, "fallbacks": fallbacks, "stamps": stamps, "label": label,
        "headline": headline, "references_used": len(refs), "references_to_model": [r.get("name") for r in model_refs],
        "subject_policy": (pack or {}).get("subject_policy", "conceptual"),
        "person_inset": ({"name": person["name"], "file": person.get("file"), "license": person.get("license"),
                          "artist": person.get("artist"), "placed": {k: bool(v) for k, v in insets.items()}}
                         if person else None),
        "people_not_drawn": no_likeness[:8], "people_without_photo": list(people_without_photo or [])[:8],
        "has_logo": bool(logo), "timings_ms": {"images": int((time.monotonic() - started) * 1000)},
    }
    return {"square": square, "cover": bc.to_png(cover_img), "social": bc.to_png(social_img), "meta": meta}


def make_gbp_image(*, openai_client, topic: str, post_text: str, kit: dict, history: list,
                   fonts: bc.FontResolver, logo_fetch: Callable[[str], Optional[bytes]],
                   quality: str = IMAGE_QUALITY, rng: Optional[random.Random] = None) -> tuple:
    """(png or None, meta). Logo only when the client set gbp_logo; no brand-card fallback."""
    variation = choose_variation("", history, False, rng)
    if openai_client is None:
        return None, {"fallback": "openai_not_configured"}
    png, err = openai_image(openai_client, build_gbp_prompt(topic, post_text, kit, variation), GBP_SIZE, quality, [])
    if not png:
        return None, {"fallback": err}
    meta = {"lighting": variation["lighting"], "logo": False}
    if kit.get("gbp_logo"):
        logo = bc.load_logo(kit, logo_fetch)
        img, stamp = bc.stamp_brand(_open(png), kit, logo, fonts)
        png, meta["logo"], meta["stamp"] = bc.to_png(img), True, stamp
    return png, meta
