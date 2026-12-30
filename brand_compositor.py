"""
Brand compositor: everything drawn by code, never by the image model.

  - stamp_brand():        the client's real logo + company name in the calmest
                          allowed corner, with a contrast check (WCAG 3:1 for
                          the mark, 4.5:1 for the name) and a subtle plate when
                          the background would swallow it
  - draw_headline_band(): a deterministic headline in the brand font (used for
                          the LinkedIn/Twitter variant of the text-free key art)
  - brand_card():         the fallback image when OpenAI fails or is out of
                          credit, so a preview never goes out without an image
  - FontResolver:         the brand's Google Font (downloaded once, cached on
                          disk), Next.js hashed family names cleaned
                          ("__Source_Serif_4_5155d9" -> "Source Serif 4"), Noto
                          for Indian scripts, DejaVu (bundled) as the fallback

Pillow only (no browser — Render's native runtime cannot run one). Pure:
plain arguments, no imports from main.py, routes or DB helpers.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import tempfile
import threading
import urllib.parse
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageStat

logger = logging.getLogger("contentai.brand_compositor")

CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")
MARGIN = 0.045          # of the short side
LOGO_H = 0.065          # mark height, of the short side
WORDMARK_H = 0.055      # a wide wordmark is shorter, it carries more ink
MAX_NAME_CHARS = 28     # longer names: logo only (or shrink when there is no logo)


# ── colour helpers (kept local so this module stands alone) ──────────────────

def hex_rgb(value: Optional[str], default=(17, 17, 17)) -> tuple:
    v = (value or "").strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    try:
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4)) if len(v) == 6 else default
    except ValueError:
        return default


def luminance(rgb) -> float:
    def ch(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2])


def contrast(a, b) -> float:
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def shade(rgb, factor: float) -> tuple:
    """factor < 1 darkens, > 1 lightens toward white."""
    if factor <= 1:
        return tuple(max(0, int(c * factor)) for c in rgb)
    return tuple(min(255, int(c + (255 - c) * (factor - 1))) for c in rgb)


# ── fonts ─────────────────────────────────────────────────────────────────────

_NEXT_FONT = re.compile(r"^_{1,2}([A-Za-z0-9_]+?)_[0-9a-f]{5,8}(?:_Fallback(?:_[0-9a-f]{5,8})?)?$")
_SCRIPT_FONTS = [   # (unicode range, Google Noto family)
    ((0x0900, 0x097F), "Noto Sans Devanagari"), ((0x0980, 0x09FF), "Noto Sans Bengali"),
    ((0x0A00, 0x0A7F), "Noto Sans Gurmukhi"), ((0x0A80, 0x0AFF), "Noto Sans Gujarati"),
    ((0x0B00, 0x0B7F), "Noto Sans Oriya"), ((0x0B80, 0x0BFF), "Noto Sans Tamil"),
    ((0x0C00, 0x0C7F), "Noto Sans Telugu"), ((0x0C80, 0x0CFF), "Noto Sans Kannada"),
    ((0x0D00, 0x0D7F), "Noto Sans Malayalam"), ((0x0600, 0x06FF), "Noto Sans Arabic"),
]


def clean_font_family(name: Optional[str]) -> str:
    """A family name Google Fonts would recognise, or "" (system/unknown)."""
    n = (name or "").strip().strip("'\"").strip()
    if not n or n.lower() in ("system", "inherit", "initial") or n.lower().startswith("var("):
        return ""
    m = _NEXT_FONT.match(n)
    if m:   # next/font: "__Source_Serif_4_5155d9" -> "Source Serif 4"
        n = m.group(1).replace("_", " ").strip()
    if n.lower().endswith(" fallback"):
        n = n[: -len(" fallback")]
    return n[:60] if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .'-]*", n) else ""


def script_family(text: str) -> str:
    """Noto family needed to render text in an Indian/Arabic script, else ""."""
    for ch in text or "":
        cp = ord(ch)
        for (lo, hi), fam in _SCRIPT_FONTS:
            if lo <= cp <= hi:
                return fam
    return ""


class FontResolver:
    """
    Loads TrueType fonts by family name. Google Fonts are fetched once
    (CSS2 API; a non-browser User-Agent makes it serve plain TTF that
    FreeType reads) from fonts.gstatic.com only, size-capped, cached on disk
    and in memory. Any failure falls back to the bundled DejaVu.
    """

    def __init__(self, fallback_dir: str, cache_dir: Optional[str] = None,
                 http_get: Optional[Callable] = None, allow_download: bool = True):
        self.fallback_dir = fallback_dir
        self.cache_dir = cache_dir or os.path.join(tempfile.gettempdir(), "netrasocial_fonts")
        self.http_get = http_get
        self.allow_download = allow_download
        self._paths: dict = {}
        self._lock = threading.Lock()

    def _fallback_path(self, bold: bool) -> Optional[str]:
        p = os.path.join(self.fallback_dir, "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
        return p if os.path.exists(p) else None

    def path_for(self, family: str, weight: int = 700) -> Optional[str]:
        fam = clean_font_family(family)
        if not fam or not self.allow_download:
            return None
        key = (fam.lower(), weight)
        with self._lock:
            if key in self._paths:
                return self._paths[key]
        path = None
        try:
            path = self._download(fam, weight)
        except Exception as exc:
            logger.info("font %r unavailable: %s", fam, type(exc).__name__)
        with self._lock:
            self._paths[key] = path
        return path

    def _download(self, fam: str, weight: int) -> Optional[str]:
        os.makedirs(self.cache_dir, exist_ok=True)
        fname = hashlib.sha256(f"{fam}|{weight}".encode()).hexdigest()[:20] + ".ttf"
        dest = os.path.join(self.cache_dir, fname)
        if os.path.exists(dest) and os.path.getsize(dest) > 1000:
            return dest
        get = self.http_get
        if get is None:
            import requests
            get = requests.get
        # A plain non-browser User-Agent gets TTF (FreeType reads it); browser
        # UAs get WOFF2, and very old ones EOT, which Pillow cannot load.
        old_ua = {"User-Agent": "NetraSocial-fonts/1.0"}
        css = None
        for spec in (f"{fam}:wght@{weight}", fam):
            r = get("https://fonts.googleapis.com/css2", params={"family": spec}, timeout=8, headers=old_ua)
            if r.status_code == 200:
                css = r.text
                break
        if not css:
            return None
        m = re.search(r"url\((https://fonts\.gstatic\.com/[^)]+)\)", css)
        if not m:
            return None
        url = m.group(1)
        if (urllib.parse.urlparse(url).hostname or "") != "fonts.gstatic.com":
            return None
        r = get(url, timeout=10, headers=old_ua)
        data = r.content if r.status_code == 200 else b""
        if not data or len(data) > 4_000_000:
            return None
        ImageFont.truetype(io.BytesIO(data), 20)      # must actually load
        tmp = dest + ".part"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, dest)
        return dest

    def font(self, family: str, size: int, bold: bool = True, text: str = "") -> ImageFont.FreeTypeFont:
        fam = script_family(text) or family
        path = self.path_for(fam, 700 if bold else 400) if fam else None
        if not path and fam != family and family:
            path = self.path_for(family, 700 if bold else 400)
        path = path or self._fallback_path(bold)
        try:
            return ImageFont.truetype(path, max(8, int(size))) if path else ImageFont.load_default(size)
        except Exception:
            return ImageFont.load_default(size)


# ── measuring the canvas ─────────────────────────────────────────────────────

def corner_box(size: tuple, corner: str, box_w: int, box_h: int, margin: int) -> tuple:
    W, H = size
    x0 = margin if "left" in corner else W - margin - box_w
    y0 = margin if "top" in corner else H - margin - box_h
    return (x0, y0, x0 + box_w, y0 + box_h)


def region_stats(img: Image.Image, box: tuple) -> dict:
    """Busyness (edge density + variance) and mean colour of a region."""
    crop = img.convert("RGB").crop(box)
    grey = crop.convert("L")
    edges = ImageStat.Stat(grey.filter(ImageFilter.FIND_EDGES)).mean[0]
    sd = ImageStat.Stat(grey).stddev[0]
    mean = tuple(int(v) for v in ImageStat.Stat(crop).mean[:3])
    return {"busy": edges + 0.35 * sd, "edges": edges, "sd": sd, "mean": mean, "lum": luminance(mean)}


def pick_corner(img: Image.Image, allowed, preferred: str, box_w: int, box_h: int, margin: int) -> tuple:
    """(corner, stats). A client's fixed corner wins; otherwise the calmest allowed one."""
    allowed = [c for c in (allowed or CORNERS) if c in CORNERS] or list(CORNERS)
    if preferred in CORNERS:
        return preferred, region_stats(img, corner_box(img.size, preferred, box_w, box_h, margin))
    scored = [(region_stats(img, corner_box(img.size, c, box_w, box_h, margin)), c) for c in allowed]
    best = min(scored, key=lambda sc: sc[0]["busy"])
    return best[1], best[0]


# ── logo assets ───────────────────────────────────────────────────────────────

_logo_cache: dict = {}


def load_logo(effective_kit: dict, fetch: Callable[[str], Optional[bytes]]) -> Optional[dict]:
    """
    {"on_light", "on_dark", "original": RGBA images, "aspect", "needs_plate_on_light/dark"}
    for the kit's logo (an uploaded override wins, see effective_brand_kit),
    or None. fetch(url) -> bytes is injected (R2 public URLs).
    """
    logo = (effective_kit or {}).get("logo") or {}
    urls = logo.get("urls") or {}
    if not urls.get("original"):
        return None
    out = {"aspect": float(logo.get("aspect") or 1.0),
           "needs_plate_on_light": bool(logo.get("needs_plate_on_light")),
           "needs_plate_on_dark": bool(logo.get("needs_plate_on_dark")),
           "quality": logo.get("quality") or ""}
    for name in ("original", "on_light", "on_dark"):
        url = urls.get(name) or urls["original"]
        if url not in _logo_cache:
            try:
                data = fetch(url)
                im = Image.open(io.BytesIO(data)) if data else None
                if im is not None:
                    if im.width * im.height > 4_000_000:
                        raise ValueError("logo too large")
                    im = im.convert("RGBA")
                _logo_cache[url] = im
            except Exception as exc:
                logger.info("logo fetch failed: %s", type(exc).__name__)
                _logo_cache[url] = None
            if len(_logo_cache) > 64:
                _logo_cache.pop(next(iter(_logo_cache)))
        out[name] = _logo_cache.get(url)
    if out["original"] is None:
        return None
    out["on_light"] = out["on_light"] or out["original"]
    out["on_dark"] = out["on_dark"] or out["original"]
    out["aspect"] = out["original"].width / max(1, out["original"].height)
    return out


# ── the brand stamp ───────────────────────────────────────────────────────────

def _radius(shape: str, h: int) -> int:
    return {"sharp": 2, "soft": max(4, h // 6), "rounded": max(6, h // 4), "pill": h // 2}.get(shape or "", max(4, h // 5))


def _fit_text(draw, text: str, font_fn, size: int, max_w: int, min_size: int):
    while size > min_size:
        f = font_fn(size)
        if draw.textlength(text, font=f) <= max_w:
            return f, size
        size = int(size * 0.92)
    return font_fn(min_size), min_size


def stamp_brand(img: Image.Image, kit: dict, logo: Optional[dict], fonts: FontResolver,
                allowed_corners=CORNERS, avoid_boxes=None) -> tuple:
    """
    Place the real logo + company name in a corner. Returns (image, info).

    Layout by logo shape:
      wide wordmark (aspect >= 2.2): the logo alone (it already spells the name)
      mark / emblem (e.g. FICS' laurel badge): compact mark + the name set in
        the brand font beside it; the emblem's own tiny lettering would be
        unreadable at corner size, so the name carries the identity
      no logo: the name as a text wordmark
    Nothing is drawn if the client turned both logo and name off.
    """
    kit = kit or {}
    img = img.convert("RGBA")
    W, H = img.size
    short = min(W, H)
    # Size by overall area, not the short side: on a 1536x800 landscape the
    # short side alone made the mark ~50px and the name unreadable in a feed.
    short = int((W * H) ** 0.5)
    margin = int(MARGIN * min(W, H))
    name = (kit.get("name") or "").strip()
    show_logo = bool(logo) and kit.get("logo_enabled", True)
    show_name = kit.get("show_name", True) and bool(name)
    if not show_logo and not show_name:
        return img.convert("RGB"), {"mode": "none"}
    fam = (kit.get("fonts") or {}).get("heading") or (kit.get("fonts") or {}).get("body") or ""
    draw = ImageDraw.Draw(img)

    mode = "text"
    mark_h = int(LOGO_H * short)
    logo_w = logo_h = 0
    if show_logo:
        aspect = logo["aspect"]
        if aspect >= 2.2:
            mode = "wordmark"
            logo_h = int(WORDMARK_H * short)
            logo_w = int(logo_h * aspect)
            if logo_w > 0.32 * W:
                logo_w = int(0.32 * W)
                logo_h = int(logo_w / aspect)
        else:
            mode = "mark+name" if show_name and len(name) <= MAX_NAME_CHARS else "mark"
            logo_h = mark_h
            logo_w = int(logo_h * aspect)
    # An emblem + name needs more air than a wordmark (FICS' laurel read
    # cramped against its name at 0.28): wider gap, padding and edge margin.
    roomy = mode == "mark+name"
    pad = int((0.30 if roomy else 0.22) * mark_h)
    gap = int((0.42 if roomy else 0.28) * mark_h)
    margin = int(MARGIN * min(W, H) * (1.3 if roomy else 1.0))
    font = None
    text_w = text_h = 0
    if mode in ("mark+name", "text"):
        size = int((0.38 if mode == "mark+name" else 0.40) * mark_h)
        max_w = int(0.34 * W) - logo_w - gap
        font, size = _fit_text(draw, name, lambda s: fonts.font(fam, s, True, name), size, max_w, int(0.22 * mark_h))
        bbox = draw.textbbox((0, 0), name, font=font)
        text_w, text_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
        if mode == "text" and draw.textlength(name, font=font) > max_w:
            name = name[: max(4, int(len(name) * max_w / max(1, text_w)) - 1)].rstrip() + "…"
            bbox = draw.textbbox((0, 0), name, font=font)
            text_w, text_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    content_w = logo_w + (gap + text_w if mode == "mark+name" else 0) + (text_w if mode == "text" else 0)
    content_h = max(logo_h, text_h)
    box_w, box_h = content_w + 2 * pad, content_h + 2 * pad

    preferred = kit.get("logo_corner") or "auto"
    corner, st = pick_corner(img, allowed_corners, preferred, box_w, box_h, margin)
    x0, y0, x1, y1 = corner_box(img.size, corner, box_w, box_h, margin)
    region_dark = st["lum"] < 0.4
    bg = st["mean"]

    # Calibrated: a flat area scores ~0-5, a cluttered one 20+. Bare text
    # needs a calmer area than a logo to stay readable.
    needs_plate = st["busy"] > (8 if mode == "text" else 16)
    if show_logo:
        needs_plate |= logo["needs_plate_on_dark"] if region_dark else logo["needs_plate_on_light"]
    ink = (255, 255, 255) if region_dark else (17, 17, 17)
    if show_name and mode in ("mark+name", "text") and contrast(ink, bg) < 4.5:
        needs_plate = True

    plate_rgb = None
    if needs_plate:
        # Plate: the brand's own page background when it reads, else near
        # white on dark areas / near black on light ones.
        kbg = hex_rgb((kit.get("colors") or {}).get("background"), (255, 255, 255))
        plate_rgb = kbg if contrast(kbg, bg) >= 1.6 else ((250, 250, 250) if region_dark else (20, 20, 22))
        if show_logo:
            want_light = luminance(plate_rgb) >= 0.4
            if (want_light and logo["needs_plate_on_light"]) or (not want_light and logo["needs_plate_on_dark"]):
                plate_rgb = (20, 20, 22) if want_light else (250, 250, 250)
        overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(overlay).rounded_rectangle([x0, y0, x1, y1], radius=_radius(kit.get("shape"), box_h),
                                                  fill=plate_rgb + (232,))
        img = Image.alpha_composite(img, overlay)
        draw = ImageDraw.Draw(img)
        surface_dark = luminance(plate_rgb) < 0.4
    else:
        surface_dark = region_dark
    ink = (255, 255, 255) if surface_dark else (17, 17, 17)
    # The brand colour for the name when it is legible on this surface.
    primary = hex_rgb((kit.get("colors") or {}).get("primary"), None) if (kit.get("colors") or {}).get("primary") else None
    surface = plate_rgb or bg
    if primary and contrast(primary, surface) >= 4.5:
        ink = primary

    cx, cy = x0 + pad, y0 + pad
    variant = None
    if show_logo:
        variant = "on_dark" if surface_dark else "on_light"
        mark = logo[variant].copy()
        mark.thumbnail((max(1, logo_w), max(1, logo_h)), Image.LANCZOS)
        img.alpha_composite(mark, (cx, cy + (content_h - mark.height) // 2))
        cx += mark.width + gap
    if mode in ("mark+name", "text"):
        bbox = draw.textbbox((0, 0), name, font=font)
        draw.text((cx - bbox[0], y0 + pad + (content_h - text_h) // 2 - bbox[1]), name, font=font, fill=ink)
    return img.convert("RGB"), {"mode": mode, "corner": corner, "plate": bool(plate_rgb),
                                "variant": variant, "region_busy": round(st["busy"], 1)}


# ── text helpers ──────────────────────────────────────────────────────────────

def wrap_lines(draw, text: str, font, max_w: int, max_lines: int) -> list:
    words, lines, cur = (text or "").split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
            if len(lines) == max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    used = sum(len(l.split()) for l in lines)
    if used < len(words) and lines:
        last = lines[-1]
        while last and draw.textlength(last + "…", font=font) > max_w:
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        lines[-1] = last + "…"
    return lines


def fit_headline(draw, text: str, fonts: FontResolver, family: str, max_w: int, max_h: int,
                 start: int, min_size: int, max_lines: int = 3) -> tuple:
    size = start
    while True:
        f = fonts.font(family, size, True, text)
        lines = wrap_lines(draw, text, f, max_w, max_lines)
        line_h = int(size * 1.18)
        if (len(lines) * line_h <= max_h and not lines[-1].endswith("…")) or size <= min_size:
            return f, lines, line_h
        size = int(size * 0.92)


# ── headline band (LinkedIn/Twitter variant) ──────────────────────────────────

def draw_headline_band(img: Image.Image, headline: str, kit: dict, fonts: FontResolver,
                       max_lines: int = 1) -> Image.Image:
    """
    Bottom scrim + headline in the brand heading font, left-aligned, with a
    short accent rule in the brand colour. Leaves both top corners free for
    the brand stamp. One punchy line by default.
    """
    img = img.convert("RGBA")
    W, H = img.size
    band_h = int(H * (0.34 if max_lines == 1 else 0.42))
    colors = kit.get("colors") or {}
    base = shade(hex_rgb(colors.get("primary"), (15, 23, 42)), 0.22)
    scrim = Image.new("RGBA", (W, band_h), base + (0,))
    sd = ImageDraw.Draw(scrim)
    for y in range(band_h):
        a = int(235 * min(1.0, (y / band_h) ** 0.8 * 1.15))
        sd.line([(0, y), (W, y)], fill=base + (a,))
    img.alpha_composite(scrim, (0, H - band_h))
    draw = ImageDraw.Draw(img)
    margin = int(MARGIN * min(W, H)) + 8
    fam = (kit.get("fonts") or {}).get("heading") or ""
    font, lines, line_h = fit_headline(draw, headline, fonts, fam, int(W * 0.78), int(band_h * 0.62),
                                       int(H * 0.085), int(H * 0.04), max_lines)
    text_top = H - margin - len(lines) * line_h
    accent = hex_rgb(colors.get("accent") or colors.get("secondary") or colors.get("primary"), (255, 255, 255))
    if contrast(accent, base) < 2.2:
        accent = (255, 255, 255)
    draw.rectangle([margin, text_top - int(line_h * 0.45), margin + int(W * 0.06), text_top - int(line_h * 0.45) + max(4, H // 140)],
                   fill=accent)
    for i, line in enumerate(lines):
        draw.text((margin, text_top + i * line_h), line, font=font, fill=(255, 255, 255))
    return img.convert("RGB")


# ── fallback brand card ───────────────────────────────────────────────────────

def brand_card(size: tuple, headline: str, kit: dict, fonts: FontResolver, logo: Optional[dict],
               with_text: bool = True, text_w_frac: float = 1.0, stamp: bool = True) -> Image.Image:
    """
    Deterministic on-brand image for when the model is unavailable: brand
    gradient, a few shapes in the brand's corner style, the headline (unless
    with_text=False, e.g. a text-free blog cover) and the logo stamp.
    """
    W, H = size
    colors = kit.get("colors") or {}
    primary = hex_rgb(colors.get("primary"), None) if colors.get("primary") else None
    if not primary:
        primary = (15, 23, 42) if kit.get("theme") != "light" else (30, 41, 59)
    top, bottom = shade(primary, 0.95), shade(primary, 0.45)
    img = Image.new("RGB", size, top)
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / max(1, H - 1)
        d.line([(0, y), (W, y)], fill=tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3)))
    second = hex_rgb(colors.get("secondary") or colors.get("accent"), shade(primary, 1.5))
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    shape = kit.get("shape") or "rounded"
    s = min(W, H)
    if shape in ("sharp", "soft"):
        od.polygon([(int(W * 0.55), 0), (W, 0), (W, int(H * 0.55))], fill=second + (70,))
        od.polygon([(int(W * 0.72), 0), (W, 0), (W, int(H * 0.30))], fill=second + (90,))
    else:
        od.ellipse([int(W - s * 0.55), int(-s * 0.25), int(W + s * 0.25), int(s * 0.55)], fill=second + (70,))
        od.ellipse([int(W - s * 0.30), int(s * 0.05), int(W + s * 0.10), int(s * 0.45)], fill=second + (60,))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    if with_text and headline:
        d = ImageDraw.Draw(img)
        margin = int(0.08 * s)
        fam = (kit.get("fonts") or {}).get("heading") or ""
        ink = (255, 255, 255) if contrast((255, 255, 255), bottom) >= 4.5 else (17, 17, 17)
        font, lines, line_h = fit_headline(d, headline, fonts, fam, int((W - 2 * margin) * text_w_frac), int(H * 0.5),
                                           int(s * 0.10), int(s * 0.045), 4)
        y = int(H * 0.30)
        for i, line in enumerate(lines):
            d.text((margin, y + i * line_h), line, font=font, fill=ink)
    if not stamp:       # the caller stamps (after placing a photo inset)
        return img
    stamped, _ = stamp_brand(img, kit, logo, fonts, allowed_corners=("bottom-left", "bottom-right")
                             if with_text else ("top-left", "top-right"))
    return stamped


# ── one-line label (blog cover) ───────────────────────────────────────────────

def draw_label(img: Image.Image, text: str, kit: dict, fonts: FontResolver,
               corner: str = "bottom-left") -> tuple:
    """
    A compact one-line hook label on a soft brand-tinted chip. Sized well
    below a page title (about 5% of the height) with a generous margin, so it
    reads in a feed without fighting the article title on the website.
    """
    img = img.convert("RGBA")
    W, H = img.size
    text = " ".join((text or "").split())
    if not text:
        return img.convert("RGB"), {"label": False}
    draw = ImageDraw.Draw(img)
    fam = (kit.get("fonts") or {}).get("heading") or ""
    max_w = int(W * 0.60)
    size, min_size = int(H * 0.052), int(H * 0.034)
    while True:
        font = fonts.font(fam, size, True, text)
        if draw.textlength(text, font=font) <= max_w or size <= min_size:
            break
        size = int(size * 0.93)
    line = wrap_lines(draw, text, font, max_w, 1)[0]
    bbox = draw.textbbox((0, 0), line, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    bar = max(4, size // 7)
    px, py = int(size * 0.62), int(size * 0.42)
    box_w, box_h = bar + px * 2 + tw, th + 2 * py
    margin = int(MARGIN * min(W, H) * 1.5)
    x0, y0, x1, y1 = corner_box(img.size, corner, box_w, box_h, margin)
    colors = kit.get("colors") or {}
    base = shade(hex_rgb(colors.get("primary"), (15, 23, 42)), 0.25)
    accent = hex_rgb(colors.get("accent") or colors.get("secondary") or colors.get("primary"), (255, 255, 255))
    if contrast(accent, base) < 2.2:
        accent = (255, 255, 255)
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rounded_rectangle([x0, y0, x1, y1], radius=_radius(kit.get("shape"), box_h), fill=base + (218,))
    od.rectangle([x0 + px // 2, y0 + py, x0 + px // 2 + bar, y1 - py], fill=accent + (255,))
    img = Image.alpha_composite(img, overlay)
    ImageDraw.Draw(img).text((x0 + px // 2 + bar + px // 2 + px // 2 - bbox[0], y0 + py - bbox[1]), line,
                             font=font, fill=(255, 255, 255))
    return img.convert("RGB"), {"label": True, "corner": corner, "size": size, "truncated": line != text}


# ── real-person photo inset ───────────────────────────────────────────────────

def photo_inset(img: Image.Image, photo: bytes, name: str, credit: str, corner: str,
                width_frac: float, kit: dict, fonts: FontResolver) -> tuple:
    """
    A verified, freely licensed photo of a real person placed UNALTERED (only
    cropped and scaled) as a small framed card with the person's name and the
    photo credit/licence. The model never sees or redraws the person: this is
    how real people appear in our images, never as generated likenesses.
    """
    img = img.convert("RGBA")
    W, H = img.size
    src = Image.open(io.BytesIO(photo)).convert("RGB")
    iw, ih = src.size
    target = 4 / 5
    if iw / ih > target:                       # too wide: centre crop
        nw = int(ih * target)
        src = src.crop(((iw - nw) // 2, 0, (iw - nw) // 2 + nw, ih))
    else:                                      # too tall: keep the head (top bias)
        nh = int(iw / target)
        top = int((ih - nh) * 0.15)
        src = src.crop((0, top, iw, top + nh))
    pw = int(W * width_frac)
    ph = int(pw / target)
    src = src.resize((pw, ph), Image.LANCZOS)
    border = max(5, pw // 45)
    name_size, credit_size = max(13, int(pw * 0.070)), max(11, int(pw * 0.048))
    body = (kit.get("fonts") or {}).get("body") or (kit.get("fonts") or {}).get("heading") or ""
    f_name = fonts.font(body, name_size, True, name)
    f_credit = fonts.font(body, credit_size, False, credit)
    cw = pw + 2 * border
    cap_h = int(name_size * 1.35 + credit_size * 1.45 + border)
    ch = ph + 2 * border + cap_h
    card = Image.new("RGBA", (cw, ch), (255, 255, 255, 255))
    card.paste(src, (border, border))
    cd = ImageDraw.Draw(card)
    max_tw = cw - 2 * border
    name_line = wrap_lines(cd, name, f_name, max_tw, 1)[0]
    credit_line = wrap_lines(cd, credit, f_credit, max_tw, 1)[0]
    cd.text((border, ph + border + int(border * 0.8)), name_line, font=f_name, fill=(17, 17, 17))
    cd.text((border, ph + border + int(border * 0.8) + int(name_size * 1.35)), credit_line, font=f_credit,
            fill=(85, 85, 85))
    margin = int(MARGIN * min(W, H) * 1.2)
    x0, y0, _, _ = corner_box(img.size, corner, cw, ch, margin)
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    off = max(3, cw // 60)
    ImageDraw.Draw(shadow).rectangle([x0 + off, y0 + off, x0 + cw + off, y0 + ch + off], fill=(0, 0, 0, 110))
    img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(off * 1.5)))
    img.alpha_composite(card, (x0, y0))
    return img.convert("RGB"), {"inset": True, "corner": corner, "box": [x0, y0, x0 + cw, y0 + ch],
                                "credit_truncated": credit_line != credit}


def to_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()
