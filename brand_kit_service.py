"""
Brand kit extraction: a client's colours, fonts, shape cues, logo and mood,
read from their own website so generated images can look like that brand.

Built once at onboarding and refreshed every 30 days or when the website URL
changes (brand_kit_jobs.py decides when), never during a content run. Phase 1
only builds and stores the kit; image generation starts using it later.

How it reads a site, cheapest signal first, all without a browser (Render's
native runtime cannot run Chromium, which is why Playwright was removed):
  1. the home page <head>: theme-color, manifest, icons, JSON-LD Organization
     logo, og:site_name
  2. logo candidates in the header/nav (<img> and inline <svg>)
  3. up to 4 stylesheets plus inline <style>: brand CSS variables, button and
     link colours, body/heading font-family, Google Fonts families, corner
     radius
  4. one Gemini text call for mood, voice and image style hints (never
     colours: those stay deterministic)

Every fetch, including each redirect hop, goes through web_utils'
_validate_public_url SSRF guard, with a byte cap, a content-type allowlist and
a shared deadline. SVGs are stripped of scripts and every external or local
file reference before resvg renders them (resvg never touches the network,
but it would read local files an href points to).

Like the other *_service.py modules this takes plain arguments (API key,
model, an upload callable) and imports nothing from main.py, routes or DB
helpers. Nothing here raises to the caller: build_brand_kit() always returns
a kit dict whose "status" says how far it got.
"""
from __future__ import annotations

import colorsys
import hashlib
import io
import json
import logging
import math
import re
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

logger = logging.getLogger("contentai.brand_kit")

KIT_VERSION = 2              # 2: icon/JS-bundle logo fallbacks, short_name, issues
MAX_DISPLAY_NAME = 28        # longer business names get a short display name in images
NO_LOGO_RETRY_DAYS = 7       # a kit with no logo is retried sooner than the 30-day refresh
REFRESH_DAYS = 30            # a good kit is rebuilt after this
RETRY_FAILED_HOURS = 24      # a failed attempt is retried after this, not every run

_UA = "Mozilla/5.0 (compatible; NetraSocialBot/1.0; brand kit)"
_PAGE_MAX = 1_500_000
_CSS_MAX = 400_000
_MANIFEST_MAX = 100_000
_IMAGE_MAX = 3_000_000
_SVG_MAX = 500_000
_JS_MAX = 3_000_000          # a single-page app's main bundle (Swareach's is ~0.75 MB)
_MAX_JS_FILES = 2
_MAX_PIXELS = 25_000_000     # decompression-bomb guard for raster logos
_LOGO_MAX_SIDE = 1024        # stored logos are downscaled to this, never upscaled
_MAX_STYLESHEETS = 4
_MAX_LOGO_TRIES = 4

_HTML_TYPES = ("text/html", "application/xhtml+xml")
_CSS_TYPES = ("text/css", "text/plain")
_MANIFEST_TYPES = ("application/manifest+json", "application/json", "text/plain")
_IMAGE_TYPES = ("image/",)


# ── colours ───────────────────────────────────────────────────────────────────

_NAMED = {
    "white": (255, 255, 255), "black": (0, 0, 0), "red": (255, 0, 0),
    "green": (0, 128, 0), "blue": (0, 0, 255), "navy": (0, 0, 128),
    "teal": (0, 128, 128), "orange": (255, 165, 0), "purple": (128, 0, 128),
    "gray": (128, 128, 128), "grey": (128, 128, 128), "yellow": (255, 255, 0),
    "maroon": (128, 0, 0), "gold": (255, 215, 0), "silver": (192, 192, 192),
    "crimson": (220, 20, 60), "indigo": (75, 0, 130), "darkblue": (0, 0, 139),
    "royalblue": (65, 105, 225), "tomato": (255, 99, 71), "coral": (255, 127, 80),
}

_HEX_RE = re.compile(r"#([0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b")
_FUNC_RE = re.compile(r"\b(rgba?|hsla?)\(\s*([^)]*)\)", re.IGNORECASE)


def _num(tok: str, scale: float) -> float:
    tok = tok.strip()
    if tok.endswith("%"):
        return float(tok[:-1]) / 100.0 * scale
    return float(tok)


def parse_color(value: str) -> Optional[tuple]:
    """A CSS colour string as (r, g, b), or None (transparent/invalid/var)."""
    if not value:
        return None
    v = value.strip().lower()
    if v in _NAMED:
        return _NAMED[v]
    m = _HEX_RE.fullmatch(v) if v.startswith("#") else None
    if m:
        h = m.group(1)
        if len(h) in (3, 4):
            if len(h) == 4 and int(h[3], 16) < 8:
                return None
            return tuple(int(c * 2, 16) for c in h[:3])
        if len(h) == 8 and int(h[6:], 16) < 128:
            return None
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    m = _FUNC_RE.fullmatch(v)
    if not m:
        return None
    kind, args = m.group(1), m.group(2)
    parts = [p for p in re.split(r"[\s,/]+", args.strip()) if p]
    try:
        if len(parts) >= 4 and _num(parts[3], 1.0) < 0.5:
            return None
        if kind.startswith("rgb") and len(parts) >= 3:
            rgb = tuple(max(0, min(255, round(_num(p, 255.0)))) for p in parts[:3])
            return rgb  # type: ignore[return-value]
        if kind.startswith("hsl") and len(parts) >= 3:
            hue = float(parts[0].replace("deg", "")) % 360 / 360.0
            sat = _num(parts[1], 1.0) if parts[1].endswith("%") else float(parts[1]) / 100.0
            lig = _num(parts[2], 1.0) if parts[2].endswith("%") else float(parts[2]) / 100.0
            r, g, b = colorsys.hls_to_rgb(hue, max(0, min(1, lig)), max(0, min(1, sat)))
            return (round(r * 255), round(g * 255), round(b * 255))
    except (ValueError, IndexError):
        return None
    return None


def to_hex(rgb: tuple) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb[:3])


def hex_to_rgb(value: str) -> Optional[tuple]:
    return parse_color(value) if value and value.startswith("#") else None


def luminance(rgb: tuple) -> float:
    """WCAG relative luminance, 0 (black) to 1 (white)."""
    def ch(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb[:3]
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast_ratio(a: tuple, b: tuple) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def saturation(rgb: tuple) -> float:
    r, g, b = (c / 255.0 for c in rgb[:3])
    _, l, s = colorsys.rgb_to_hls(r, g, b)
    # HLS saturation explodes near black/white; damp it so near-black greys
    # don't read as vivid.
    return s * (1 - abs(2 * l - 1))


def is_neutral(rgb: tuple) -> bool:
    return saturation(rgb) < 0.12 or luminance(rgb) > 0.9 or luminance(rgb) < 0.012


def color_distance(a: tuple, b: tuple) -> float:
    """'Redmean' perceptual approximation, 0..~765."""
    rm = (a[0] + b[0]) / 2.0
    dr, dg, db = a[0] - b[0], a[1] - b[1], a[2] - b[2]
    return math.sqrt((2 + rm / 256) * dr * dr + 4 * dg * dg + (2 + (255 - rm) / 256) * db * db)


def best_text_on(bg: tuple) -> tuple:
    """Near-black or white, whichever reads better on bg."""
    dark, light = (17, 17, 17), (255, 255, 255)
    return dark if contrast_ratio(bg, dark) >= contrast_ratio(bg, light) else light


# Framework palettes that ship as defaults and are often left untouched — a
# site carrying these in a variable has not chosen them as its brand.
_FRAMEWORK_DEFAULTS = {
    "#6ec1e4", "#54595f", "#7a7a7a", "#61ce70",          # Elementor
    "#0d6efd", "#007bff", "#6c757d",                      # Bootstrap 5 / 4
    "#3858e9", "#0073aa", "#2271b1",                      # WordPress admin blues
}


class _Palette:
    """Weighted colour candidates, merged when perceptually close."""

    def __init__(self):
        self.items: list = []   # [{rgb, score, sources:set, counts:{src:n}}]

    def add(self, rgb: Optional[tuple], source: str, weight: float):
        if not rgb:
            return
        if source.startswith("var") and to_hex(rgb) in _FRAMEWORK_DEFAULTS:
            weight *= 0.2
        for it in self.items:
            if color_distance(it["rgb"], rgb) < 35:
                n = it["counts"].get(source, 0)
                # First sighting from a source counts fully, repeats add a
                # little (capped) so one huge stylesheet can't dominate.
                it["score"] += weight if n == 0 else (weight * 0.15 if n < 5 else 0)
                it["counts"][source] = n + 1
                it["sources"].add(source)
                return
        self.items.append({"rgb": rgb, "score": weight, "sources": {source},
                           "counts": {source: 1}})

    def ranked(self) -> list:
        return sorted(self.items, key=lambda it: -it["score"])


# ── CSS parsing ───────────────────────────────────────────────────────────────

_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_VAR_REF_RE = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*(?:\([^()]*\))?[^()]*))?\)")
_BRAND_VAR_RE = re.compile(r"(primary|brand|accent|secondary|main|theme|highlight|cta)", re.I)
_NOT_BRAND_VAR_RE = re.compile(
    r"(^--tw-|text|font|shadow|border|gray|grey|neutral|white|black|muted|error|danger|"
    r"warning|success|info|light|dark|bg-?light|contrast|base|foreground|background|surface)", re.I)
_PRIMARY_VAR_RE = re.compile(r"(primary|brand)", re.I)
_BUTTON_SEL_RE = re.compile(r"(button|\bbtn\b|\.btn|-btn|btn-|\bcta\b|wp-block-button|\.button)", re.I)
_LINK_SEL_RE = re.compile(r"(^|[\s,>+~])a(:link|:visited)?(\s*$|[\s,])", re.I)
_HEADER_SEL_RE = re.compile(r"(header|navbar|\bnav\b|masthead|top-?bar|site-branding)", re.I)
_BODY_SEL_RE = re.compile(r"^\s*(html|body|:root|html\s+body)\s*$", re.I)
_HEADING_SEL_RE = re.compile(r"(^|[\s,])(h1|h2|h3)\b|heading|title", re.I)
_RADIUS_SEL_RE = re.compile(r"(button|\bbtn\b|\.btn|card|input|\.button)", re.I)

_GENERIC_FONTS = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui",
                  "ui-sans-serif", "ui-serif", "ui-monospace", "inherit", "initial", "unset",
                  "emoji", "math", "fangsong", "ui-rounded"}
_SYSTEM_FONTS = {"-apple-system", "blinkmacsystemfont", "segoe ui", "helvetica neue",
                 "helvetica", "arial", "system-ui", "ui-sans-serif", "apple color emoji",
                 "segoe ui emoji", "noto color emoji", "tahoma", "verdana", "times new roman",
                 "times", "georgia", "sans-serif", "serif"}
_ICON_FONT_RE = re.compile(r"(awesome|icon|dashicons|eicons|glyph|material symbols|"
                           r"fontello|ionicons|feather|elementskit|themify|linearicons|slick|swiper)", re.I)
_SERIF_HINTS = re.compile(r"(serif|garamond|playfair|merriweather|lora|georgia|times|baskerville|"
                          r"caslon|bodoni|didot|libre|crimson|cormorant|dm serif|prata|spectral)", re.I)
_MONO_HINTS = re.compile(r"(mono|code|courier|consolas)", re.I)


def _decls(body: str) -> dict:
    out = {}
    for part in body.split(";"):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        k = k.strip().lower()
        v = v.replace("!important", "").strip()
        if k and v:
            out[k] = v
    return out


def _resolve_vars(value: str, variables: dict, depth: int = 0) -> str:
    if "var(" not in value or depth > 3:
        return value

    def sub(m):
        name, fallback = m.group(1), m.group(2)
        got = variables.get(name.lower())
        if got is None:
            return fallback or ""
        return _resolve_vars(got, variables, depth + 1)
    return _VAR_REF_RE.sub(sub, value)


def _first_color(value: str) -> Optional[tuple]:
    """First colour token in a declaration value (e.g. a background shorthand)."""
    if not value or "gradient" in value.lower() and not (_HEX_RE.search(value) or _FUNC_RE.search(value)):
        return None
    for m in re.finditer(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\([^)]*\)|\b[a-zA-Z]+\b", value):
        tok = m.group(0)
        rgb = parse_color(tok)
        if rgb:
            return rgb
    return None


def _font_stack(value: str) -> tuple:
    """(first real family or '', category) from a font-family value."""
    fams = [f.strip().strip("'\"").strip() for f in value.split(",")]
    fams = [f for f in fams if f]
    if not fams:
        return "", ""
    category = "sans"
    lowered = [f.lower() for f in fams]
    if "serif" in lowered and "sans-serif" not in lowered:
        category = "serif"
    if "monospace" in lowered:
        category = "mono"
    first = fams[0]
    fl = first.lower()
    if fl in _GENERIC_FONTS or fl.startswith("var(") or _ICON_FONT_RE.search(first):
        return "", category
    if fl in _SYSTEM_FONTS:
        return "system", category
    if _SERIF_HINTS.search(first) and "sans" not in fl:
        category = "serif"
    if _MONO_HINTS.search(first):
        category = "mono"
    return first[:60], category


def _radius_px(value: str) -> Optional[float]:
    tok = value.split()[0] if value.split() else ""
    try:
        if tok.endswith("px"):
            return float(tok[:-2])
        if tok.endswith("rem") or tok.endswith("em"):
            return float(tok.rstrip("rem").rstrip("e")) * 16
        if tok.endswith("%"):
            return 999.0 if float(tok[:-1]) >= 30 else float(tok[:-1])
        if tok == "0":
            return 0.0
    except ValueError:
        return None
    return None


def analyze_css(css_texts: list, palette: _Palette, fonts: dict, radii: list) -> None:
    """Feed colour/font/radius signals from stylesheets into the accumulators."""
    variables: dict = {}
    rules: list = []
    for css in css_texts:
        css = _COMMENT_RE.sub("", css or "")
        for m in _RULE_RE.finditer(css):
            # A rule right after an @import/@charset line carries it in its
            # selector text; keep only what follows the last semicolon.
            sel = m.group(1).split(";")[-1].strip()
            d = _decls(m.group(2))
            rules.append((sel, d))
            for k, v in d.items():
                if k.startswith("--"):
                    variables.setdefault(k, v)

    # Brand variables (--primary, --e-global-color-accent, --wp--preset--color--primary…)
    for name, raw in variables.items():
        if name.startswith("--tw-"):
            continue
        short = name
        for pre in ("--wp--preset--color--", "--e-global-color-", "--bs-", "--color-", "--clr-"):
            if short.startswith(pre):
                short = short[len(pre):]
                break
        if not _BRAND_VAR_RE.search(short) or _NOT_BRAND_VAR_RE.search(short):
            continue
        rgb = _first_color(_resolve_vars(raw, variables))
        if not rgb:
            continue
        weight = 5 if _PRIMARY_VAR_RE.search(short) else 3
        palette.add(rgb, "var:" + ("primary" if weight == 5 else "accent"), weight)

    for sel, d in rules:
        sel_l = sel.lower()
        bg = d.get("background-color") or d.get("background")
        col = d.get("color")
        if _BUTTON_SEL_RE.search(sel_l):
            rgb = _first_color(_resolve_vars(bg, variables)) if bg else None
            palette.add(rgb, "button", 4)
            if rgb and col:
                on = _first_color(_resolve_vars(col, variables))
                if on and not fonts.get("_on_primary"):
                    fonts["_on_primary"] = on
        elif _LINK_SEL_RE.search(sel_l) and col:
            palette.add(_first_color(_resolve_vars(col, variables)), "link", 2)
        if _HEADER_SEL_RE.search(sel_l) and bg:
            palette.add(_first_color(_resolve_vars(bg, variables)), "header", 2)
        if _BODY_SEL_RE.match(sel_l):
            if bg:
                rgb = _first_color(_resolve_vars(bg, variables))
                if rgb:
                    fonts.setdefault("_backgrounds", []).append(rgb)
            if col:
                rgb = _first_color(_resolve_vars(col, variables))
                if rgb:
                    fonts.setdefault("_texts", []).append(rgb)
        if _HEADING_SEL_RE.search(sel_l) and col:
            palette.add(_first_color(_resolve_vars(col, variables)), "heading", 1.5)

        ff = d.get("font-family")
        if ff:
            fam, cat = _font_stack(_resolve_vars(ff, variables))
            if fam:
                if _BODY_SEL_RE.match(sel_l) and not fonts.get("body"):
                    fonts["body"], fonts["body_category"] = fam, cat
                elif _HEADING_SEL_RE.search(sel_l) and not fonts.get("heading"):
                    fonts["heading"], fonts["heading_category"] = fam, cat
        br = d.get("border-radius")
        if br and _RADIUS_SEL_RE.search(sel_l):
            px = _radius_px(_resolve_vars(br, variables))
            if px is not None:
                radii.append(px)

    # Font variables (--wp--preset--font-family--heading, --font-primary…) as fallback.
    for name, raw in variables.items():
        if "font" not in name or "size" in name or "weight" in name:
            continue
        fam, cat = _font_stack(_resolve_vars(raw, variables))
        if not fam or fam == "system":
            continue
        if ("head" in name or "title" in name or "display" in name) and not fonts.get("heading"):
            fonts["heading"], fonts["heading_category"] = fam, cat
        elif ("body" in name or "base" in name or "primary" in name or "text" in name) and not fonts.get("body"):
            fonts["body"], fonts["body_category"] = fam, cat


def shape_from_radii(radii: list) -> str:
    if not radii:
        return ""
    radii = sorted(radii)
    mid = radii[len(radii) // 2]
    if mid >= 40:
        return "pill"
    if mid >= 8:
        return "rounded"
    if mid <= 2:
        return "sharp"
    return "soft"


def google_font_families(url: str) -> list:
    """Family names from a fonts.googleapis.com css/css2 URL."""
    try:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    except ValueError:
        return []
    out = []
    for fam in q.get("family", []):
        for part in fam.split("|"):
            name = part.split(":")[0].replace("+", " ").strip()
            if name and name not in out:
                out.append(name[:60])
    return out


# ── safe fetching ─────────────────────────────────────────────────────────────

class FetchError(Exception):
    pass


class _Budget:
    def __init__(self, seconds: float):
        self.deadline = time.monotonic() + seconds

    def left(self) -> float:
        return self.deadline - time.monotonic()


def _default_validator(url: str) -> None:
    from web_utils import _validate_public_url
    _validate_public_url(url)


def safe_fetch(url: str, budget: _Budget, max_bytes: int, allowed_types: tuple,
               validate: Callable[[str], None] = _default_validator,
               per_request: float = 8.0, http_get: Optional[Callable] = None) -> tuple:
    """
    GET url → (bytes, content_type, final_url). Redirects are followed by
    hand (max 5) and every hop is re-validated against the SSRF guard. The
    body is streamed and abandoned past max_bytes or the shared deadline.
    Raises FetchError on anything else.
    """
    if url.startswith("data:"):
        return _data_uri(url, max_bytes, allowed_types)
    if http_get is None:
        import requests
        http_get = requests.get
    next_url = url
    for _ in range(6):
        left = budget.left()
        if left <= 0.3:
            raise FetchError("time budget spent")
        try:
            validate(next_url)
        except Exception as exc:
            raise FetchError(f"blocked url: {getattr(exc, 'detail', exc)}")
        t = min(per_request, left)
        try:
            resp = http_get(next_url, timeout=(min(4.0, t), t), stream=True, allow_redirects=False,
                            headers={"User-Agent": _UA, "Accept": "*/*"})
        except Exception as exc:
            raise FetchError(f"request failed: {type(exc).__name__}")
        try:
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("Location", "")
                if not loc:
                    raise FetchError("redirect without location")
                next_url = urllib.parse.urljoin(next_url, loc)
                continue
            if resp.status_code != 200:
                raise FetchError(f"http {resp.status_code}")
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if allowed_types and not any(ctype.startswith(a) for a in allowed_types):
                # Some servers label SVG/ICO/CSS oddly; let the sniffers below decide.
                if not (ctype in ("", "application/octet-stream", "binary/octet-stream")
                        or (allowed_types == _IMAGE_TYPES and ctype in ("text/xml", "application/xml"))):
                    raise FetchError(f"content-type {ctype or '?'} not allowed")
            declared = resp.headers.get("Content-Length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FetchError("too large")
            buf = bytearray()
            for chunk in resp.iter_content(16384):
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    raise FetchError("too large")
                if budget.left() <= 0:
                    raise FetchError("time budget spent")
            return bytes(buf), ctype, next_url
        finally:
            try:
                resp.close()
            except Exception:
                pass
    raise FetchError("too many redirects")


def _data_uri(url: str, max_bytes: int, allowed_types: tuple) -> tuple:
    import base64
    head, _, payload = url.partition(",")
    ctype = head[5:].split(";")[0].lower()
    if allowed_types and not any(ctype.startswith(a) for a in allowed_types):
        raise FetchError("data uri type not allowed")
    if len(payload) > max_bytes * 1.4:
        raise FetchError("too large")
    try:
        data = base64.b64decode(payload) if ";base64" in head else urllib.parse.unquote_to_bytes(payload)
    except Exception:
        raise FetchError("bad data uri")
    return data, ctype, "data:"


# ── HTML signals ──────────────────────────────────────────────────────────────

_LOGO_WORD = re.compile(r"logo|brand|site-?title|custom-logo|wordmark", re.I)
_NEG_WORD = re.compile(r"partner|client|sponsor|award|badge|payment|visa|mastercard|paypal|"
                       r"trust|certif|review|google|facebook|instagram|linkedin|twitter|youtube|"
                       r"whatsapp|app-?store|play-?store|flag|avatar|author|gravatar|loader|spinner", re.I)
_LOGO_WALL = re.compile(r"logos\b|clients|customers|partners|sponsors|marquee|trusted|featured-?in|"
                        r"as-?seen|press|carousel|slider|ticker", re.I)
_PRODUCT_IMG = re.compile(r"/products?/|/collections/|_pdp|pdp_|\d{4}x\d{4}|/files/.*\.(jpe?g|webp)", re.I)
_ORG_TYPES = {"organization", "corporation", "localbusiness", "store", "brand", "ngo",
              "educationalorganization", "medicalorganization", "professionalservice",
              "onlinebusiness", "newsmediaorganization", "website"}


def _attrs_text(tag) -> str:
    parts = []
    for key in ("class", "id", "alt", "title", "aria-label", "src", "data-src", "href"):
        val = tag.get(key)
        if isinstance(val, list):
            val = " ".join(val)
        if val:
            parts.append(str(val))
    return " ".join(parts)


def _ancestry_text(tag, levels: int = 4) -> tuple:
    """(joined attrs of ancestors, in_header, in_footer, links_home_href)."""
    text, in_header, in_footer, home_href = [], False, False, None
    node = tag.parent
    for _ in range(levels + 8):
        if node is None or getattr(node, "name", None) in (None, "[document]"):
            break
        name = node.name
        at = _attrs_text(node)
        if len(text) < levels:
            text.append(at)
        if name in ("header", "nav") or node.get("role") == "banner" or re.search(
                r"header|navbar|masthead|site-branding|top-?bar", at, re.I):
            in_header = True
        if name == "footer" or re.search(r"footer", at, re.I):
            in_footer = True
        if name == "a" and home_href is None:
            home_href = node.get("href") or ""
        node = node.parent
    return " ".join(text), in_header, in_footer, home_href


def _is_home_link(href: Optional[str], page_url: str) -> bool:
    if href is None:
        return False
    href = href.strip()
    if href in ("/", "./", "", "#top"):
        return href != ""
    if re.fullmatch(r"/[a-z]{2}(-[a-z]{2,4})?/?", href, re.I):   # locale root: /in, /en-us
        return True
    try:
        a, b = urllib.parse.urlparse(urllib.parse.urljoin(page_url, href)), urllib.parse.urlparse(page_url)
    except ValueError:
        return False
    host = lambda h: (h or "").lower().removeprefix("www.")
    return host(a.hostname) == host(b.hostname) and a.path.rstrip("/") in ("", "/index.html", "/home")


def _best_src(img, page_url: str) -> str:
    srcset = img.get("srcset") or img.get("data-srcset") or ""
    best, best_w = "", -1
    for entry in srcset.split(","):
        bits = entry.strip().split()
        if not bits:
            continue
        w = 0
        if len(bits) > 1 and bits[1].endswith("w"):
            try:
                w = int(bits[1][:-1])
            except ValueError:
                w = 0
        if w > best_w:
            best, best_w = bits[0], w
    src = best or img.get("data-src") or img.get("data-lazy-src") or img.get("src") or ""
    src = src.strip()
    if not src or src.startswith("data:image/gif") or src.startswith("blob:"):
        return ""
    return src if src.startswith("data:") else urllib.parse.urljoin(page_url, src)


def _sizes_px(sizes: str) -> int:
    best = 0
    for s in (sizes or "").lower().split():
        if s == "any":
            return 512
        if "x" in s:
            try:
                best = max(best, int(s.split("x")[0]))
            except ValueError:
                pass
    return best


def _walk_jsonld(node, out: list):
    if isinstance(node, list):
        for n in node:
            _walk_jsonld(n, out)
    elif isinstance(node, dict):
        types = node.get("@type")
        types = [types] if isinstance(types, str) else (types or [])
        if any(str(t).lower() in _ORG_TYPES for t in types):
            out.append(node)
        for key in ("@graph", "publisher", "author", "brand", "organization"):
            if key in node:
                _walk_jsonld(node[key], out)


def parse_html_signals(html: str, page_url: str, business_name: str = "") -> dict:
    """Everything the home page itself says about the brand. Pure, no fetching."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html or "", "html.parser")
    base = soup.find("base", href=True)
    if base:
        page_url = urllib.parse.urljoin(page_url, base["href"])

    def meta(*names):
        for n in names:
            tag = soup.find("meta", attrs={"name": n}) or soup.find("meta", attrs={"property": n})
            if tag and tag.get("content") and not tag.get("media", "").startswith("(prefers-color-scheme: dark"):
                return tag["content"].strip()
        return ""

    sig: dict = {
        "page_url": page_url,
        "title": (soup.title.string or "").strip()[:200] if soup.title and soup.title.string else "",
        "description": meta("description", "og:description")[:400],
        "site_name": meta("og:site_name", "application-name")[:120],
        "theme_color": meta("theme-color"),
        "tile_color": meta("msapplication-TileColor"),
        "og_image": "",
        "icons": [],          # [{url, px, rel}]
        "mask_icon_color": "",
        "manifest_url": "",
        "stylesheets": [],    # [url]
        "google_fonts": [],
        "inline_css": [],
        "logo_candidates": [],  # [{url|svg, score, source}]
        "text": "",
        "headings": [],
        "scripts": [],        # same-site script URLs (for JavaScript-only pages)
        "js_shell": False,    # the page is an empty mount point filled in by JavaScript
    }
    og = meta("og:image", "og:image:url", "twitter:image")
    if og:
        sig["og_image"] = urllib.parse.urljoin(page_url, og)

    for link in soup.find_all("link", href=True):
        rel = " ".join(link.get("rel") or []).lower()
        href = urllib.parse.urljoin(page_url, link["href"].strip())
        if "stylesheet" in rel:
            if "fonts.googleapis.com" in href:
                for fam in google_font_families(href):
                    if fam not in sig["google_fonts"]:
                        sig["google_fonts"].append(fam)
            elif link.get("media", "all") not in ("print",):
                sig["stylesheets"].append(href)
        elif "mask-icon" in rel:
            sig["mask_icon_color"] = link.get("color", "")
            sig["icons"].append({"url": href, "px": 512, "rel": "mask-icon"})
        elif "apple-touch-icon" in rel:
            sig["icons"].append({"url": href, "px": _sizes_px(link.get("sizes", "")) or 180, "rel": "apple-touch-icon"})
        elif "icon" in rel:
            px = _sizes_px(link.get("sizes", ""))
            if not px and (_is_svg_url(href) or "svg" in (link.get("type") or "")):
                px = 512
            sig["icons"].append({"url": href, "px": px or 32, "rel": "icon"})
        elif rel == "manifest" or "manifest" in rel.split():
            sig["manifest_url"] = href
        elif "preload" in rel and link.get("as") == "style" and "fonts.googleapis.com" in href:
            for fam in google_font_families(href):
                if fam not in sig["google_fonts"]:
                    sig["google_fonts"].append(fam)
    for style in soup.find_all("style"):
        txt = style.string or style.get_text() or ""
        if txt.strip():
            sig["inline_css"].append(txt[:_CSS_MAX])
            for m in re.finditer(r"@import\s+url\(['\"]?([^'\")]+)", txt):
                if "fonts.googleapis.com" in m.group(1):
                    sig["google_fonts"] += [f for f in google_font_families(m.group(1))
                                            if f not in sig["google_fonts"]]
    # Inline style attributes on body/header/buttons are a cheap extra signal.
    attr_css = []
    for tag in soup.find_all(["body", "header", "nav", "button", "a"], style=True)[:60]:
        sel = "button" if tag.name == "button" or "btn" in _attrs_text(tag).lower() else tag.name
        attr_css.append(f"{sel}{{{tag['style']}}}")
    if attr_css:
        sig["inline_css"].append("\n".join(attr_css))

    # JSON-LD Organization logo (Yoast, Rank Math, Shopify and most SEO plugins emit it).
    cands = []
    for script in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
        try:
            data = json.loads(script.string or script.get_text() or "")
        except Exception:
            continue
        orgs: list = []
        _walk_jsonld(data, orgs)
        for org in orgs:
            logo = org.get("logo") or org.get("image")
            if isinstance(logo, list):
                logo = logo[0] if logo else None
            if isinstance(logo, dict):
                logo = logo.get("url") or logo.get("contentUrl")
            if isinstance(logo, str) and logo.strip():
                # Some sites put their favicon here; a real logo still wins then.
                iconish = re.search(r"favicon|/icon|apple-touch|\.ico\b", logo, re.I)
                cands.append({"url": urllib.parse.urljoin(page_url, logo.strip()),
                              "score": 4.0 if iconish else 7.0, "source": "jsonld"})
            if not sig["site_name"] and isinstance(org.get("name"), str):
                sig["site_name"] = org["name"].strip()[:120]

    name_tokens = {w for w in re.findall(r"[a-z0-9]{3,}", (business_name or sig["site_name"] or "").lower())}

    def score_candidate(tag, idx: int, is_svg: bool) -> Optional[float]:
        """None = not a logo candidate at all; otherwise a score (higher = likelier)."""
        own = _attrs_text(tag)
        if is_svg:
            t = tag.find("title")
            own += " " + (t.get_text(" ", strip=True) if t else "")
        anc, in_header, in_footer, home = _ancestry_text(tag)
        own_logo, anc_logo = bool(_LOGO_WORD.search(own)), bool(_LOGO_WORD.search(anc))
        links_home = _is_home_link(home, page_url)
        # Something has to say "this is the logo": the word, or a link home.
        if not (own_logo or anc_logo or links_home):
            return None
        score = 5.0 if own_logo else (3.0 if anc_logo else 0.0)
        score += (3 if not is_svg else 2) if in_header else 0
        score += 2 if links_home else 0
        if name_tokens and any(t in own.lower() for t in name_tokens):
            score += 1.5
        if _NEG_WORD.search(own):
            score -= 4
        if is_svg and re.search(r"menu|hamburger|close|search|arrow|chevron|caret|cart|toggle", own, re.I):
            score -= 4
        if _LOGO_WALL.search(anc):
            score -= 4          # "our clients / partners" strips are other companies' logos
        if in_footer:
            score -= 2
        return score - min(idx, 30) * 0.02

    for idx, img in enumerate(soup.find_all("img")[:200]):
        src = _best_src(img, page_url)
        if not src:
            continue
        sc = score_candidate(img, idx, False)
        if sc is None:
            continue
        if _PRODUCT_IMG.search(src):
            sc -= 3
        if sc >= 3:
            cands.append({"url": src, "score": round(sc, 2), "source": "img"})

    for idx, svg in enumerate(soup.find_all("svg")[:120]):
        sc = score_candidate(svg, idx, True)
        if sc is None:
            continue
        w, h = svg.get("width", ""), svg.get("height", "")
        try:
            if w and h and float(str(w).rstrip("px")) <= 28 and float(str(h).rstrip("px")) <= 28:
                sc -= 4
        except ValueError:
            pass
        markup = str(svg)
        if sc >= 3 and 200 < len(markup) <= _SVG_MAX:
            cands.append({"svg": markup, "score": round(sc, 2), "source": "inline_svg"})

    seen, uniq = set(), []
    for c in sorted(cands, key=lambda c: -c["score"]):
        key = c.get("url") or hashlib.sha1(c["svg"].encode()).hexdigest()
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    sig["logo_candidates"] = uniq[:8]

    sig["headings"] = [h.get_text(" ", strip=True)[:120] for h in soup.find_all(["h1", "h2"])[:8]]
    page_host = urllib.parse.urlparse(page_url).hostname or ""
    for sc in soup.find_all("script", src=True):
        src = urllib.parse.urljoin(page_url, sc["src"].strip())
        if (urllib.parse.urlparse(src).hostname or "") == page_host and src not in sig["scripts"]:
            sig["scripts"].append(src)
    mount = soup.find(id=re.compile(r"^(root|app|__next|__nuxt|svelte|main)$"))
    for t in soup(["script", "style", "noscript", "svg"]):
        t.decompose()
    sig["text"] = " ".join(soup.get_text(" ").split())[:2500]
    sig["js_shell"] = bool(sig["scripts"]) and len(sig["text"]) < 300 and (mount is not None or not sig["headings"])
    return sig


def _is_svg_url(url: str) -> bool:
    u = (url or "").lower()
    return u.startswith("data:image/svg") or urllib.parse.urlparse(u).path.endswith(".svg")


_JS_LOGO_PATH = re.compile(r"""["'`(]((?:https?://[^"'`()\s]+)?/?[^"'`()\s${}]*(?:logo|brand-?mark|wordmark)"""
                           r"""[^"'`()\s${}/]*\.(?:svg|png|webp))["'`)]""", re.I)


def js_logo_paths(js: str, base_url: str, limit: int = 3) -> list:
    """Logo image paths a JavaScript bundle refers to (e.g. Vite's
    "/assets/logo-a1b2c3.svg"), resolved and same-site only. Template
    strings ("${...}") and other companies' logo walls are skipped."""
    out, host = [], urllib.parse.urlparse(base_url).hostname or ""
    for m in _JS_LOGO_PATH.finditer(js or ""):
        path = m.group(1)
        if _LOGO_WALL.search(path) or re.search(r"integration|partner|client|customer|payment|social|"
                                               r"google|facebook|twitter|linkedin|whatsapp|apple|github", path, re.I):
            continue
        u = urllib.parse.urljoin(base_url, path)
        if (urllib.parse.urlparse(u).hostname or "") == host and u not in out:
            out.append(u)
        if len(out) >= limit:
            break
    return out


_NAME_SPLIT = re.compile(r"\s+[|–—:·•-]\s+|\s*[|–—·•]\s*")


def short_brand_name(business_name: str, candidates=(), max_len: int = MAX_DISPLAY_NAME) -> str:
    """
    The name to print on images. A business name that fits is used as is.
    A long one (often "Brand — tagline", as Swareach's profile has) becomes
    the first of: its own first segment, the site's own short names
    (og:site_name, manifest short_name, title), the domain — each only if
    it shares a word with the business name. Last resort: cut at a word.
    """
    bn = " ".join(str(business_name or "").split())
    if bn and len(bn) <= max_len:
        return bn
    bn_tokens = set(re.findall(r"[a-z0-9]{3,}", bn.lower()))
    for c in (bn, *candidates):
        c = " ".join(str(c or "").split())
        if not c:
            continue
        for option in (_NAME_SPLIT.split(c)[0].strip(" -–—|:·"), c):
            toks = set(re.findall(r"[a-z0-9]{3,}", option.lower()))
            if 3 <= len(option) <= max_len and toks and (not bn_tokens or toks & bn_tokens):
                return option
    if not bn:
        return ""
    cut = bn[:max_len].rsplit(" ", 1)[0].rstrip(" ,-–—|:")
    return cut or bn[:max_len]


def _domain_label(url: str) -> str:
    host = (urllib.parse.urlparse(url or "").hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    label = host.split(".")[0] if host else ""
    return label.capitalize() if label.isalpha() else label


def pick_stylesheets(urls: list, page_url: str, limit: int = _MAX_STYLESHEETS) -> list:
    """The stylesheets most likely to hold the theme, not plugins/icon packs."""
    page_host = (urllib.parse.urlparse(page_url).hostname or "").removeprefix("www.")
    scored = []
    for i, u in enumerate(urls):
        low = u.lower()
        host = (urllib.parse.urlparse(u).hostname or "").removeprefix("www.")
        s = 0.0
        if host == page_host or host.endswith("." + page_host):
            s += 2
        if re.search(r"style|main|theme|app|global|custom|site|kit|bundle|index|common|layout|_next/static/css", low):
            s += 3
        if re.search(r"elementor/css/post-|global-styles|astra|kadence|generatepress|divi|oceanwp|"
                     r"squarespace|wixstatic|shopify", low):
            s += 2
        if re.search(r"awesome|icon|dashicons|swiper|slick|animate|lightbox|fancybox|aos\.|"
                     r"woocommerce-(smallscreen|layout)|block-library|wp-includes|jquery|cookie|"
                     r"recaptcha|chat|font", low):
            s -= 5
        scored.append((s - i * 0.05, u))
    return [u for s, u in sorted(scored, key=lambda x: -x[0]) if s > -3][:limit]


# ── logo processing ───────────────────────────────────────────────────────────

_SVG_NS = "http://www.w3.org/2000/svg"
_XLINK_NS = "http://www.w3.org/1999/xlink"
# Allowlist: drawing, text, paint servers, clipping/masking and the filter
# primitives that cannot reference anything outside the document (no
# feImage, no foreignObject, no script, no animation).
_SVG_TAGS = [
    "svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text",
    "tspan", "textPath", "defs", "linearGradient", "radialGradient", "stop", "clipPath",
    "mask", "pattern", "use", "symbol", "title", "desc", "style", "image", "marker", "switch",
    "filter", "feGaussianBlur", "feOffset", "feBlend", "feColorMatrix", "feComposite", "feFlood",
    "feMerge", "feMergeNode", "feDropShadow", "feMorphology", "feComponentTransfer", "feFuncA",
    "feFuncR", "feFuncG", "feFuncB", "feTurbulence", "feDisplacementMap", "feTile",
]
_SVG_TAG_CASE = {t.lower(): t for t in _SVG_TAGS}
# HTML parsers lowercase attribute names; SVG needs these camelCased back.
_SVG_ATTR_CASE = {a.lower(): a for a in [
    "viewBox", "preserveAspectRatio", "gradientUnits", "gradientTransform", "patternUnits",
    "patternContentUnits", "patternTransform", "clipPathUnits", "maskUnits", "maskContentUnits",
    "spreadMethod", "stdDeviation", "textLength", "lengthAdjust", "startOffset", "markerWidth",
    "markerHeight", "refX", "refY", "markerUnits", "primitiveUnits", "filterUnits",
    "baseFrequency", "numOctaves", "tableValues", "stitchTiles", "xChannelSelector",
    "yChannelSelector", "kernelUnitLength", "pathLength", "dominantBaseline",
]}
_SVG_URL_FN = re.compile(r"url\(\s*(['\"]?)([^)'\"]*)\1\s*\)", re.I)
_SVG_DOCTYPE = re.compile(r"<!DOCTYPE[^>\[]*(\[.*?\])?\s*>", re.I | re.S)
_SAFE_DATA_IMG = re.compile(r"^data:image/(png|jpe?g|webp|gif);base64,", re.I)


def _clean_css_text(css: str) -> str:
    css = re.sub(r"@import[^;]*;?", "", css, flags=re.I)
    css = re.sub(r"expression\s*\(", "(", css, flags=re.I)
    return _SVG_URL_FN.sub(lambda m: m.group(0) if m.group(2).strip().startswith("#") else "none", css)


def sanitize_svg(svg: str) -> str:
    """
    Rebuild an SVG from an allowlist so nothing in it can run code or reach
    outside the document. The DOCTYPE (and with it every ENTITY: XXE and
    "billion laughs") is removed before parsing; unknown elements are
    dropped with their content; on* handlers go; every href and url() must
    be an in-document #fragment or an embedded raster data: URI. resvg has
    no network access, but it does resolve file paths, so a hostile logo
    could otherwise embed a local file. Raises ValueError if it won't parse.
    """
    import xml.etree.ElementTree as ET
    s = svg[:_SVG_MAX]
    s = re.sub(r"<\?xml[^>]*\?>", "", s)
    s = _SVG_DOCTYPE.sub("", s)
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    m = re.search(r"<svg\b[^>]*>", s, re.I)
    if not m:
        raise ValueError("not an svg")
    s = s[m.start():]
    if not re.search(r"\sxmlns\s*=", m.group(0)):
        s = f'<svg xmlns="{_SVG_NS}"' + s[4:]
    head = re.match(r"<svg\b[^>]*>", s, re.I).group(0)
    if "xlink:" in s and "xmlns:xlink" not in head:
        s = re.sub(r"<svg\b", f'<svg xmlns:xlink="{_XLINK_NS}"', s, count=1, flags=re.I)
    try:
        root = ET.fromstring(s)
    except ET.ParseError as exc:
        raise ValueError(f"svg does not parse: {exc}")

    def local(tag):
        return tag.split("}", 1)[1] if isinstance(tag, str) and "}" in tag else tag

    def clean(el):
        for child in list(el):
            name = local(child.tag)
            fixed = _SVG_TAG_CASE.get(str(name).lower()) if isinstance(name, str) else None
            if not fixed:
                el.remove(child)
                continue
            child.tag = f"{{{_SVG_NS}}}{fixed}"
            clean(child)
        for key in list(el.attrib):
            val = el.attrib.pop(key)
            lname = local(key)
            lname = _SVG_ATTR_CASE.get(lname.lower(), lname)
            if lname.lower().startswith("on"):
                continue
            if lname == "href":
                v = val.strip()
                if v.startswith("#") or _SAFE_DATA_IMG.match(v):
                    el.set(f"{{{_XLINK_NS}}}href" if key.startswith(f"{{{_XLINK_NS}}}") else "href", v)
                continue
            if lname == "style" or "url(" in val.lower():
                val = _clean_css_text(val)
            out_key = key if key.startswith("{") and not key.startswith(f"{{{_SVG_NS}}}") else lname
            el.set(out_key, val)
        if local(el.tag) == "style" and el.text:
            el.text = _clean_css_text(el.text)

    if str(local(root.tag)).lower() != "svg":
        raise ValueError("root is not svg")
    root.tag = f"{{{_SVG_NS}}}svg"
    clean(root)
    ET.register_namespace("", _SVG_NS)
    ET.register_namespace("xlink", _XLINK_NS)
    return ET.tostring(root, encoding="unicode")


def _svg_size(svg: str) -> tuple:
    def num(attr):
        m = re.search(r"<svg\b[^>]*\s" + attr + r"\s*=\s*['\"]\s*([\d.]+)\s*(px)?['\"]", svg, re.I | re.S)
        return float(m.group(1)) if m else 0.0
    w, h = num("width"), num("height")
    if not (w and h):
        m = re.search(r"viewBox\s*=\s*['\"]\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)", svg, re.I)
        if m:
            w, h = float(m.group(1)), float(m.group(2))
    return (w or 300.0, h or 150.0)


def render_svg(svg: str, color: Optional[str] = None, font_dirs: Optional[list] = None) -> bytes:
    """Sanitised SVG → PNG bytes, longest side _LOGO_MAX_SIDE. currentColor → color."""
    import resvg_py
    clean = sanitize_svg(svg)
    if color:
        clean = re.sub(r"currentcolor", color, clean, flags=re.I)
    w, h = _svg_size(clean)
    width = int(_LOGO_MAX_SIDE if w >= h else max(16, _LOGO_MAX_SIDE * w / h))
    kwargs = {"svg_string": clean, "width": width}
    if font_dirs:
        kwargs["font_dirs"] = font_dirs
    return bytes(resvg_py.svg_to_bytes(**kwargs))


def _is_svg(data: bytes, ctype: str) -> bool:
    if "svg" in (ctype or ""):
        return True
    head = data[:600].lstrip().lower()
    return head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:2000].lower())


def _open_raster(data: bytes):
    from PIL import Image
    try:
        img = Image.open(io.BytesIO(data))
    except Exception as exc:
        raise ValueError(f"not a readable image ({type(exc).__name__})")
    if img.format not in ("PNG", "JPEG", "WEBP", "GIF", "ICO", "BMP", "MPO"):
        raise ValueError(f"unsupported image format {img.format}")
    if img.width * img.height > _MAX_PIXELS:
        raise ValueError("image too large")
    if img.format == "ICO":
        try:
            sizes = sorted(img.ico.sizes(), key=lambda s: s[0] * s[1])
            img.size = sizes[-1]
        except Exception:
            pass
    img.load()
    return img.convert("RGBA")


def _remove_flat_background(img):
    """Make a uniform border-connected background transparent (JPG logo on white)."""
    import numpy as np
    from PIL import Image, ImageDraw
    rgb = np.asarray(img.convert("RGB")).astype(np.int32)
    h, w = rgb.shape[:2]
    border = np.concatenate([rgb[0, :], rgb[-1, :], rgb[:, 0], rgb[:, -1]])
    ref = np.median(border, axis=0)
    dist = np.abs(border - ref).sum(axis=1)
    if (dist < 45).mean() < 0.9:
        return img, False
    # Pixels close to the border colour, then only the region connected to
    # the border (so the inside of an "O" in white-on-white text survives).
    close = (np.abs(rgb - ref).sum(axis=2) < 45).astype(np.uint8) * 255
    mask = Image.fromarray(close).copy()   # fromarray can be a read-only view; floodfill needs a real buffer
    for sx, sy in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
                   (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)]:
        if mask.getpixel((sx, sy)) == 255:
            ImageDraw.floodfill(mask, (sx, sy), 128, thresh=0)
    bg = np.asarray(mask) == 128
    out = np.array(img.convert("RGBA"))
    out[bg, 3] = 0
    return Image.fromarray(out), True


def _opaque_stats(img) -> dict:
    """Mean luminance, colourfulness and dominant colours of the visible pixels."""
    from PIL import Image
    # Nearest-neighbour, not an averaging thumbnail: averaging blends a busy
    # photo into flat grey and would hide that it is a photo.
    scale = min(1.0, 128 / max(img.size))
    small = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.NEAREST)
    try:
        import numpy as np
        arr = np.asarray(small).reshape(-1, 4)
        pixels = [tuple(int(v) for v in p) for p in arr[arr[:, 3] > 128]]
    except ImportError:
        pixels = [p for p in small.getdata() if p[3] > 128]
    total = small.width * small.height or 1
    if not pixels:
        return {"coverage": 0.0, "lum": 0.5, "lum_sd": 0.0, "sat": 0.0, "colors": [], "spread": 0,
                "faint_on_light": 0.0, "faint_on_dark": 0.0}
    lums = [luminance(p) for p in pixels]
    lum = sum(lums) / len(lums)
    lum_sd = (sum((x - lum) ** 2 for x in lums) / len(lums)) ** 0.5
    sat = sum(saturation(p) for p in pixels) / len(pixels)
    # Share of the logo that would vanish on a white / black background.
    faint_on_light = sum(1 for x in lums if (1.05) / (x + 0.05) < 1.6) / len(lums)
    faint_on_dark = sum(1 for x in lums if (x + 0.05) / 0.05 < 1.6) / len(lums)
    buckets: dict = {}
    for p in pixels:
        key = (p[0] // 32, p[1] // 32, p[2] // 32)
        buckets.setdefault(key, []).append(p)
    ranked = sorted(buckets.values(), key=len, reverse=True)
    colors = []
    for group in ranked[:6]:
        avg = tuple(sum(c[i] for c in group) // len(group) for i in range(3))
        colors.append({"hex": to_hex(avg), "share": round(len(group) / len(pixels), 3)})
    covered, spread = 0, 0
    for g in ranked:
        covered += len(g)
        spread += 1
        if covered >= 0.8 * len(pixels):
            break
    # spread: colour buckets needed to cover 80% of the pixels — a logo needs
    # a handful, a photo dozens.
    return {"coverage": len(pixels) / total, "lum": lum, "lum_sd": lum_sd, "sat": sat,
            "colors": colors, "spread": spread, "faint_on_light": faint_on_light,
            "faint_on_dark": faint_on_dark}


def _recolor(img, rgb: tuple):
    """Same shape (alpha), one solid colour."""
    from PIL import Image
    solid = Image.new("RGBA", img.size, rgb + (255,))
    solid.putalpha(img.getchannel("A"))
    return solid


def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def process_logo(data: bytes, ctype: str = "", kind: str = "logo",
                 font_dirs: Optional[list] = None) -> dict:
    """
    Raw logo bytes → normalised variants and facts. Raises ValueError when
    the candidate is unusable (not an image, empty, a photo, too small).

    Returns {"variants": {"original", "on_light", "on_dark"}: PNG bytes,
             width, height, aspect, format, quality, tone, colors, bg_removed}.
    on_light is the version to place on light backgrounds (dark-enough ink),
    on_dark the one for dark backgrounds; either may simply be the original.
    """
    from PIL import Image
    vector = _is_svg(data, ctype)
    if vector:
        text = data.decode("utf-8", "replace") if isinstance(data, (bytes, bytearray)) else str(data)
        if len(text) > _SVG_MAX:
            raise ValueError("svg too large")
        img = _open_raster(render_svg(text, color="#111111", font_dirs=font_dirs))
        fmt = "svg"
    else:
        img = _open_raster(data)
        fmt = "raster"

    # Downscale before the flood fill below, which is pure Python per pixel.
    if max(img.size) > _LOGO_MAX_SIDE:
        img.thumbnail((_LOGO_MAX_SIDE, _LOGO_MAX_SIDE), Image.LANCZOS)
    bg_removed = False
    alpha_min = img.getchannel("A").getextrema()[0]
    if alpha_min > 250 and kind == "logo":
        img, bg_removed = _remove_flat_background(img)
    bbox = img.getchannel("A").point(lambda a: 255 if a > 16 else 0).getbbox()
    if not bbox:
        raise ValueError("logo is empty")
    img = img.crop(bbox)

    stats = _opaque_stats(img)
    w, h = img.size
    if stats["coverage"] < 0.02:
        raise ValueError("logo is almost empty")
    # A fully opaque, many-coloured, large rectangle is a banner photo, not a logo.
    if kind == "logo" and not bg_removed and alpha_min > 250 and stats["spread"] > 25 \
            and stats["coverage"] > 0.97 and w * h > 120_000:
        raise ValueError("looks like a photo, not a logo")

    short = min(w, h)
    if vector:
        quality = "vector"
    elif short >= 96 and max(w, h) >= 160:
        quality = "good"
    elif short >= 40:
        quality = "low"
    else:
        raise ValueError(f"too small ({w}x{h})")

    # mono: one ink colour (any shade) — safe to recolour to black/white.
    # Anything with internal contrast (a badge, a white wordmark beside a
    # coloured tile) is never recoloured: that would erase its inner detail.
    # It keeps its own colours and Phase 3 puts a plate behind it when the
    # background would swallow it (needs_plate_on_light / _dark).
    mono = stats["lum_sd"] < 0.08 and stats["sat"] < 0.2
    if not mono:
        tone = "color" if stats["sat"] > 0.2 else "multi"
    elif stats["lum"] < 0.3:
        tone = "dark"
    elif stats["lum"] > 0.7:
        tone = "light"
    else:
        tone = "mid"

    variants = {"original": _png(img)}
    plate_light = plate_dark = False
    if vector and re.search(rb"currentcolor", data if isinstance(data, bytes) else data.encode(), re.I):
        # Inherits the page's text colour: render real light/dark versions.
        text = data.decode("utf-8", "replace")
        variants["on_light"] = _png(_open_raster(render_svg(text, "#111111", font_dirs)).crop(bbox))
        variants["on_dark"] = _png(_open_raster(render_svg(text, "#ffffff", font_dirs)).crop(bbox))
    elif mono:
        grey = _lum_rgb(stats["lum"])
        dark_ok = contrast_ratio((255, 255, 255), grey) >= 3
        light_ok = contrast_ratio((0, 0, 0), grey) >= 3
        variants["on_light"] = variants["original"] if dark_ok else _png(_recolor(img, (17, 17, 17)))
        variants["on_dark"] = variants["original"] if light_ok else _png(_recolor(img, (255, 255, 255)))
    else:
        variants["on_light"] = variants["on_dark"] = variants["original"]
        plate_light = stats["faint_on_light"] > 0.25
        plate_dark = stats["faint_on_dark"] > 0.25
    return {"variants": variants, "width": w, "height": h, "aspect": round(w / h, 3),
            "format": fmt, "quality": quality, "tone": tone, "colors": stats["colors"],
            "bg_removed": bg_removed, "needs_plate_on_light": plate_light,
            "needs_plate_on_dark": plate_dark}


def _lum_rgb(lum: float) -> tuple:
    """A grey with roughly this WCAG luminance (for contrast estimates)."""
    v = lum * 12.92 if lum <= 0.0031308 else 1.055 * lum ** (1 / 2.4) - 0.055
    g = max(0, min(255, round(v * 255)))
    return (g, g, g)


# ── Gemini: mood, voice, image style ──────────────────────────────────────────

def _gemini_style(api_key: str, model: str, business_name: str, sig: dict, colors: dict,
                  fonts: dict, shape: str, brief: Optional[dict], timeout_s: float = 30.0) -> dict:
    if not api_key:
        return {}
    from google import genai as ng
    from google.genai import types as gt
    brief = brief or {}
    prompt = f"""You are a brand designer. From this website's own signals, describe how the
brand looks and sounds, so an image generator can make social images that feel native to it.

Business: {business_name}
Page title: {sig.get('title', '')}
Description: {sig.get('description', '')}
Headings: {'; '.join(sig.get('headings', [])[:6])}
Site copy excerpt: {sig.get('text', '')[:1800]}
Brand colours found (already decided, do not change): {json.dumps({k: v for k, v in colors.items() if k in ('primary', 'secondary', 'accent', 'background', 'text')})}
Fonts: heading {fonts.get('heading') or 'unknown'} ({fonts.get('heading_category') or '?'}), body {fonts.get('body') or 'unknown'}
Corner style: {shape or 'unknown'}
Audience: {brief.get('audience', '')}
Themes: {', '.join((brief.get('themes') or [])[:6]) if isinstance(brief.get('themes'), list) else ''}

Return JSON only:
{{"mood": "3-6 words, the visual mood (e.g. calm clinical trust)",
  "voice": "one sentence on how the brand talks",
  "style_keywords": ["3-6 visual adjectives"],
  "imagery": ["3-5 concrete, photographable subjects or settings that fit this business"],
  "avoid": ["0-5 visual things that would feel off-brand"]}}"""
    try:
        client = ng.Client(api_key=api_key, http_options=gt.HttpOptions(timeout=int(timeout_s * 1000)))
        resp = client.models.generate_content(
            model=model, contents=prompt,
            config=gt.GenerateContentConfig(response_mime_type="application/json", temperature=0.4),
        )
        text = resp.text or ""
        try:
            data = json.loads(text)
        except Exception:
            from json_repair import repair_json
            data = json.loads(repair_json(text))
    except Exception as exc:
        logger.warning("brand kit style summary failed: %s", type(exc).__name__)
        return {}
    if not isinstance(data, dict):
        return {}

    def strs(v, n, ln):
        return [str(x).strip()[:ln] for x in (v or []) if str(x).strip()][:n] if isinstance(v, list) else []
    return {
        "mood": str(data.get("mood") or "").strip()[:80],
        "voice": str(data.get("voice") or "").strip()[:240],
        "style_keywords": strs(data.get("style_keywords"), 6, 30),
        "imagery": strs(data.get("imagery"), 5, 80),
        "avoid": strs(data.get("avoid"), 5, 60),
    }


# ── assembly ──────────────────────────────────────────────────────────────────

def normalize_site_url(url: str) -> str:
    url = (url or "").strip()
    if url and not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    if url and not urllib.parse.urlparse(url).path:
        url += "/"
    return url


def kit_inputs_hash(website_url: str) -> str:
    u = urllib.parse.urlparse(normalize_site_url(website_url))
    key = f"{(u.hostname or '').lower().removeprefix('www.')}{u.path.rstrip('/')}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _resolve_colors(palette: _Palette, extras: dict) -> dict:
    ranked = palette.ranked()
    brandish = [it for it in ranked if not is_neutral(it["rgb"]) and it["score"] >= 1.5]
    primary = brandish[0]["rgb"] if brandish else None
    secondary = accent = None
    for it in brandish[1:]:
        if primary and color_distance(it["rgb"], primary) > 70:
            if secondary is None:
                secondary = it["rgb"]
            elif color_distance(it["rgb"], secondary) > 70:
                accent = it["rgb"]
                break
    bgs = extras.get("_backgrounds") or []
    background = bgs[0] if bgs else extras.get("_manifest_bg") or (255, 255, 255)
    texts = [t for t in extras.get("_texts") or [] if contrast_ratio(t, background) >= 3]
    text = texts[0] if texts else best_text_on(background)
    on_primary = None
    if primary:
        on = extras.get("_on_primary")
        on_primary = on if on and contrast_ratio(on, primary) >= 3 else best_text_on(primary)
    sources = sorted({s.split(":")[0] for it in brandish[:2] for s in it["sources"]})
    return {
        "primary": to_hex(primary) if primary else None,
        "secondary": to_hex(secondary) if secondary else None,
        "accent": to_hex(accent) if accent else None,
        "background": to_hex(background),
        "text": to_hex(text),
        "on_primary": to_hex(on_primary) if on_primary else None,
        "source": ",".join(sources) if sources else "none",
        "candidates": [{"hex": to_hex(it["rgb"]), "score": round(it["score"], 2),
                        "sources": sorted(it["sources"])} for it in ranked[:8]],
    }


def build_brand_kit(website_url: str, business_name: str = "", *, api_key: str = "",
                    gemini_model: str = "", brief: Optional[dict] = None,
                    upload: Optional[Callable[[bytes, str], Optional[str]]] = None,
                    asset_prefix: str = "brand/unknown", budget_s: float = 25.0,
                    validate: Callable[[str], None] = _default_validator,
                    http_get: Optional[Callable] = None, font_dirs: Optional[list] = None,
                    now: Optional[datetime] = None) -> dict:
    """
    Extract a brand kit from website_url. Never raises.

    upload(png_bytes, filename) -> public URL stores each logo variant (pass
    media_storage.upload_image); filenames are content-hashed, so a refresh
    of an unchanged logo rewrites the same object. Without upload the logo
    facts are still recorded but carry no URLs.
    """
    now = now or datetime.now(timezone.utc)
    started = time.monotonic()
    url = normalize_site_url(website_url)
    kit: dict = {
        "version": KIT_VERSION, "status": "failed", "error": "",
        "source_url": url, "inputs_hash": kit_inputs_hash(url) if url else "",
        "attempted_at": now.isoformat(), "extracted_at": None,
        "name": "", "colors": {}, "theme": "light", "fonts": {}, "shape": "",
        "logo": None, "mark": None, "mood": "", "voice": "", "style_keywords": [],
        "imagery": [], "avoid": [], "timings_ms": {},
    }
    if not url:
        kit["error"] = "no website url"
        return kit
    budget = _Budget(budget_s)
    fetch = lambda u, cap, types, per=8.0: safe_fetch(u, budget, cap, types, validate=validate,
                                                       per_request=per, http_get=http_get)
    try:
        html_bytes, _, final_url = fetch(url, _PAGE_MAX, _HTML_TYPES, 10.0)
    except FetchError as exc:
        kit["error"] = f"home page: {exc}"
        return kit
    except Exception as exc:  # never raise to the caller
        kit["error"] = f"home page: {type(exc).__name__}"
        return kit
    kit["source_url"] = final_url
    kit["timings_ms"]["page"] = int((time.monotonic() - started) * 1000)

    try:
        html = html_bytes.decode("utf-8", "replace")
        sig = parse_html_signals(html, final_url, business_name)
    except Exception as exc:
        kit["error"] = f"parse: {type(exc).__name__}"
        return kit
    kit["name"] = sig["site_name"] or ""

    palette, extras, radii = _Palette(), {}, []
    palette.add(parse_color(sig["theme_color"]), "theme-color", 6)
    palette.add(parse_color(sig["tile_color"]), "tile-color", 3)
    palette.add(parse_color(sig["mask_icon_color"]), "mask-icon", 4)

    manifest_icons = []
    if sig["manifest_url"] and budget.left() > 4:
        try:
            raw, _, murl = fetch(sig["manifest_url"], _MANIFEST_MAX, _MANIFEST_TYPES, 5.0)
            man = json.loads(raw.decode("utf-8", "replace"))
            if isinstance(man, dict):
                palette.add(parse_color(str(man.get("theme_color") or "")), "manifest", 4)
                bg = parse_color(str(man.get("background_color") or ""))
                if bg:
                    extras["_manifest_bg"] = bg
                if not kit["name"]:
                    kit["name"] = str(man.get("name") or man.get("short_name") or "")[:120]
                extras["_manifest_short"] = str(man.get("short_name") or "")[:60]
                for ic in man.get("icons") or []:
                    if isinstance(ic, dict) and ic.get("src"):
                        manifest_icons.append({"url": urllib.parse.urljoin(murl, ic["src"]),
                                               "px": _sizes_px(str(ic.get("sizes", ""))),
                                               "rel": "manifest"})
        except Exception:
            pass

    css_texts = list(sig["inline_css"])
    for css_url in pick_stylesheets(sig["stylesheets"], final_url):
        if budget.left() < 6:
            break
        try:
            raw, _, _ = fetch(css_url, _CSS_MAX, _CSS_TYPES, 5.0)
            css_texts.append(raw.decode("utf-8", "replace"))
        except Exception:
            continue
    try:
        analyze_css(css_texts, palette, extras, radii)
    except Exception as exc:
        logger.warning("brand kit css analysis failed: %s", exc)
    kit["timings_ms"]["css"] = int((time.monotonic() - started) * 1000)

    fonts = {
        "heading": extras.get("heading") or "", "heading_category": extras.get("heading_category") or "",
        "body": extras.get("body") or "", "body_category": extras.get("body_category") or "",
        "google_fonts": sig["google_fonts"][:4],
    }
    gf = sig["google_fonts"]
    for role in ("heading", "body"):
        # The CSS's own family wins; a page that loads Google Fonts but whose
        # stylesheets we couldn't read (or that only names a system stack)
        # falls back to the first family it loads.
        if fonts[role] in ("", "system") and gf:
            fonts[role], fonts[f"{role}_category"] = gf[0], ""
    for role in ("heading", "body"):
        if fonts[role] and not fonts[f"{role}_category"]:
            fonts[f"{role}_category"] = "serif" if _SERIF_HINTS.search(fonts[role]) else "sans"
    if not fonts["heading"]:
        fonts["heading"], fonts["heading_category"] = fonts["body"], fonts["body_category"]
    kit["fonts"] = fonts
    kit["shape"] = shape_from_radii(radii)

    # Logo: best header/JSON-LD candidates first; icons become the "mark".
    sha = lambda b: hashlib.sha256(b).hexdigest()[:16]

    def store(proc: dict, role: str, source: str, src_url: str) -> dict:
        info = {k: proc[k] for k in ("width", "height", "aspect", "format", "quality", "tone",
                                     "colors", "bg_removed",
                 "needs_plate_on_light", "needs_plate_on_dark")}
        info.update(source=source, source_url=src_url if not src_url.startswith("data:") else "inline",
                    urls={})
        if upload:
            for name, png in proc["variants"].items():
                fname = f"{asset_prefix}/{role}-{sha(png)}-{name}.png"
                try:
                    u = upload(png, fname)
                except Exception:
                    u = None
                if u:
                    info["urls"][name] = u
        return info

    tries = 0
    for cand in sig["logo_candidates"]:
        if tries >= _MAX_LOGO_TRIES or budget.left() < 3:
            break
        tries += 1
        try:
            if "svg" in cand:
                data, ctype, src_url = cand["svg"].encode("utf-8"), "image/svg+xml", "inline"
            else:
                data, ctype, src_url = fetch(cand["url"], _IMAGE_MAX, _IMAGE_TYPES, 6.0)
            proc = process_logo(data, ctype, "logo", font_dirs)
        except Exception as exc:
            logger.info("brand kit: logo candidate rejected (%s): %s", cand.get("source"), exc)
            continue
        if proc["aspect"] > 12 or proc["aspect"] < 0.2:
            continue
        kit["logo"] = store(proc, "logo", cand["source"], src_url)
        for c in proc["colors"][:3]:
            rgb = parse_color(c["hex"])
            if rgb and c["share"] > 0.08:
                palette.add(rgb, "logo", 5 * min(1.0, c["share"] * 2))
        break

    # JavaScript-only page (React/Vite/Next shell): the header isn't in the
    # HTML, but the bundle usually names its logo file. No browser needed.
    if not kit["logo"] and sig.get("js_shell"):
        js_found = []
        for js_url in sig["scripts"][:_MAX_JS_FILES]:
            if budget.left() < 5:
                break
            try:
                raw, _, js_final = fetch(js_url, _JS_MAX, ("application/javascript", "text/javascript",
                                                           "application/x-javascript", "text/plain",
                                                           "application/ecmascript"), 6.0)
                js_found += [u for u in js_logo_paths(raw.decode("utf-8", "replace"), final_url) if u not in js_found]
            except Exception as exc:
                logger.info("brand kit: script not read (%s)", type(exc).__name__)
        kit["timings_ms"]["js"] = int((time.monotonic() - started) * 1000)
        for u in js_found[:3]:
            if budget.left() < 3:
                break
            try:
                data, ctype, src_url = fetch(u, _IMAGE_MAX, _IMAGE_TYPES, 6.0)
                proc = process_logo(data, ctype, "logo", font_dirs)
            except Exception as exc:
                logger.info("brand kit: bundle logo rejected: %s", exc)
                continue
            if 0.2 <= proc["aspect"] <= 12:
                kit["logo"] = store(proc, "logo", "js_bundle", src_url)
                break

    icons = sorted(sig["icons"] + manifest_icons, key=lambda i: -(i["px"] or 0))
    for ic in icons[:3]:
        if budget.left() < 2:
            break
        if (ic["px"] or 0) < 96 and not _is_svg_url(ic["url"]):
            continue
        try:
            data, ctype, src_url = fetch(ic["url"], _IMAGE_MAX, _IMAGE_TYPES, 5.0)
            proc = process_logo(data, ctype, "icon", font_dirs)
        except Exception:
            continue
        kit["mark"] = store(proc, "mark", ic["rel"], src_url)
        if not kit["logo"]:
            for c in proc["colors"][:2]:
                rgb = parse_color(c["hex"])
                if rgb and c["share"] > 0.1:
                    palette.add(rgb, "icon", 2)
        break
    kit["timings_ms"]["logo"] = int((time.monotonic() - started) * 1000)

    colors = _resolve_colors(palette, extras)
    issues = []
    # Still no logo: the site's own icon is the brand mark when it is a real,
    # brand-coloured mark (SVG or a large app icon) rather than a generic
    # grey/default favicon. A header logo, when found, always wins above.
    mark = kit.get("mark")
    if not kit["logo"] and mark and _usable_icon_logo(mark, colors.get("primary")):
        kit["logo"] = dict(mark, source=f"site_icon:{mark.get('source')}")
        issues.append("logo_from_site_icon")
    if not kit["logo"]:
        issues.append("no_logo_found")
        logger.info("brand kit: no logo found for %s (js_shell=%s)", url, sig.get("js_shell"))
    kit["short_name"] = short_brand_name(business_name, (sig["site_name"], extras.get("_manifest_short"),
                                                         sig["title"], _domain_label(final_url)))
    kit["colors"] = colors
    bg = parse_color(colors["background"]) or (255, 255, 255)
    kit["theme"] = "dark" if luminance(bg) < 0.2 else "light"

    style = _gemini_style(api_key, gemini_model, business_name or kit["name"], sig, colors,
                          fonts, kit["shape"], brief) if gemini_model else {}
    kit.update({k: v for k, v in style.items() if v})
    kit["timings_ms"]["total"] = int((time.monotonic() - started) * 1000)

    found = sum(bool(x) for x in (colors.get("primary"), kit["logo"], fonts.get("heading")))
    # No logo = partial, flagged, whatever else was found: images then fall
    # back to the name as a wordmark, and the admin can see why.
    kit["status"] = "ok" if found >= 2 and kit["logo"] else "partial"
    kit["issues"] = issues
    kit["extracted_at"] = now.isoformat()
    return kit


def _usable_icon_logo(mark: dict, primary: Optional[str]) -> bool:
    """A site icon good enough to stand in as the logo mark."""
    if not mark or not (0.6 <= (mark.get("aspect") or 0) <= 1.7):
        return False
    if mark.get("quality") == "low" and min(mark.get("width") or 0, mark.get("height") or 0) < 128:
        return False
    cols = [parse_color(c.get("hex", "")) for c in (mark.get("colors") or []) if (c.get("share") or 0) >= 0.08]
    cols = [c for c in cols if c]
    if not cols:
        return False
    p = parse_color(primary or "")
    # Brand-coloured: carries a real (non-grey) colour, ideally the site's own primary.
    return any(not is_neutral(c) for c in cols) or (p is not None and any(color_distance(c, p) < 40 for c in cols))


# ── refresh policy, overrides, effective view ─────────────────────────────────

def needs_refresh(kit: Optional[dict], website_url: str, now: Optional[datetime] = None) -> bool:
    """
    True when a background rebuild is due: never built, the website changed,
    a good kit is 30+ days old, or the last attempt failed. Any attempt in
    the last 24h (good or failed) holds off another, so a site that keeps
    failing is retried once a day, not on every run. A locked kit is never
    rebuilt automatically (a manual refresh still can).
    """
    if not (website_url or "").strip():
        return False
    kit = kit or {}
    if kit.get("locked"):
        return False
    if not kit.get("attempted_at"):
        return True
    if kit.get("inputs_hash") != kit_inputs_hash(website_url):
        return True
    now = now or datetime.now(timezone.utc)

    def age(field):
        try:
            return now - datetime.fromisoformat(kit[field])
        except (KeyError, TypeError, ValueError):
            return None
    attempted = age("attempted_at")
    if attempted is not None and attempted < timedelta(hours=RETRY_FAILED_HOURS):
        return False
    if kit.get("status") == "failed" or not kit.get("extracted_at"):
        return True
    has_logo = bool(kit.get("logo") or (kit.get("overrides") or {}).get("logo"))
    if not has_logo and (kit.get("version") or 1) < KIT_VERSION:
        return True             # built before the icon/JS-bundle fallbacks existed
    extracted = age("extracted_at")
    days = REFRESH_DAYS if has_logo else NO_LOGO_RETRY_DAYS
    return extracted is None or extracted > timedelta(days=days)


CORNERS = ("auto", "top-left", "top-right", "bottom-left", "bottom-right")
_COLOR_ROLES = ("primary", "secondary", "accent", "background", "text")
_FONT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .'-]{0,59}$")


def validate_overrides(payload: dict, current: Optional[dict] = None) -> dict:
    """
    Merge a client/admin overrides patch into the current overrides.
    Keys set to None are cleared. Raises ValueError with a readable message.
    The logo itself is only set through the upload endpoint; {"logo": None}
    removes an uploaded one.
    """
    if not isinstance(payload, dict):
        raise ValueError("overrides must be an object")
    out = dict(current or {})
    allowed = {"colors", "fonts", "display_name", "logo_corner", "logo_enabled", "show_name",
               "gbp_logo", "style_keywords", "avoid", "mood", "voice", "logo"}
    unknown = set(payload) - allowed
    if unknown:
        raise ValueError(f"unknown override field(s): {', '.join(sorted(unknown))}")

    def setclear(key, val):
        if val is None:
            out.pop(key, None)
        else:
            out[key] = val

    if "colors" in payload:
        cols = payload["colors"]
        if cols is None:
            out.pop("colors", None)
        elif not isinstance(cols, dict):
            raise ValueError("colors must be an object")
        else:
            merged = dict(out.get("colors") or {})
            for role, val in cols.items():
                if role not in _COLOR_ROLES:
                    raise ValueError(f"unknown colour role {role}")
                if val is None or val == "":
                    merged.pop(role, None)
                    continue
                rgb = parse_color(str(val)) if str(val).startswith("#") else None
                if not rgb:
                    raise ValueError(f"{role} must be a hex colour like #1a2b3c")
                merged[role] = to_hex(rgb)
            setclear("colors", merged or None)
    if "fonts" in payload:
        f = payload["fonts"]
        if f is None:
            out.pop("fonts", None)
        elif not isinstance(f, dict):
            raise ValueError("fonts must be an object")
        else:
            merged = dict(out.get("fonts") or {})
            for role, val in f.items():
                if role not in ("heading", "body"):
                    raise ValueError(f"unknown font role {role}")
                if not val:
                    merged.pop(role, None)
                elif not _FONT_RE.match(str(val)):
                    raise ValueError(f"{role} font must be a plain family name")
                else:
                    merged[role] = str(val).strip()
            setclear("fonts", merged or None)
    if "display_name" in payload:
        v = payload["display_name"]
        setclear("display_name", None if v in (None, "") else str(v).strip()[:60])
    if "logo_corner" in payload:
        v = payload["logo_corner"]
        if v is not None and v not in CORNERS:
            raise ValueError(f"logo_corner must be one of {', '.join(CORNERS)}")
        setclear("logo_corner", v)
    for flag in ("logo_enabled", "show_name", "gbp_logo"):
        if flag in payload:
            v = payload[flag]
            if v is not None and not isinstance(v, bool):
                raise ValueError(f"{flag} must be true or false")
            setclear(flag, v)
    for lst in ("style_keywords", "avoid"):
        if lst in payload:
            v = payload[lst]
            if v is None:
                out.pop(lst, None)
            elif not isinstance(v, list):
                raise ValueError(f"{lst} must be a list")
            else:
                setclear(lst, [str(x).strip()[:40] for x in v if str(x).strip()][:8] or None)
    for txt, n in (("mood", 80), ("voice", 240)):
        if txt in payload:
            v = payload[txt]
            setclear(txt, None if v in (None, "") else str(v).strip()[:n])
    if "logo" in payload:
        if payload["logo"] is not None:
            raise ValueError("upload a logo through the logo endpoint; send null to remove it")
        out.pop("logo", None)
    return out


def effective_brand_kit(kit: Optional[dict], business_name: str = "") -> dict:
    """
    The kit image generation should use: extracted values with the client's
    overrides on top. Safe on an empty kit (everything None/default).
    """
    kit = kit or {}
    ov = kit.get("overrides") or {}
    colors = {r: (kit.get("colors") or {}).get(r) for r in _COLOR_ROLES + ("on_primary",)}
    colors.update({k: v for k, v in (ov.get("colors") or {}).items() if v})
    if (ov.get("colors") or {}).get("primary"):
        p = parse_color(ov["colors"]["primary"])
        colors["on_primary"] = to_hex(best_text_on(p)) if p else colors.get("on_primary")
    fonts = dict(kit.get("fonts") or {})
    fonts.update({k: v for k, v in (ov.get("fonts") or {}).items() if v})
    bg = parse_color(colors.get("background") or "") or (255, 255, 255)
    logo = ov.get("logo") or kit.get("logo")
    return {
        "name": ov.get("display_name") or short_brand_name(business_name or kit.get("name") or "",
                                                          (kit.get("short_name"),)),
        "colors": colors,
        "theme": "dark" if luminance(bg) < 0.2 else "light",
        "fonts": fonts,
        "shape": kit.get("shape") or "",
        "logo": logo,
        "mark": kit.get("mark"),
        "logo_enabled": ov.get("logo_enabled", True),
        "show_name": ov.get("show_name", True),
        "logo_corner": ov.get("logo_corner", "auto"),
        "gbp_logo": ov.get("gbp_logo", False),
        "mood": ov.get("mood") or kit.get("mood") or "",
        "voice": ov.get("voice") or kit.get("voice") or "",
        "style_keywords": ov.get("style_keywords") or kit.get("style_keywords") or [],
        "imagery": kit.get("imagery") or [],
        "avoid": (kit.get("avoid") or []) + [a for a in (ov.get("avoid") or []) if a not in (kit.get("avoid") or [])],
        "has_kit": kit.get("status") in ("ok", "partial") or bool(ov),
    }


def process_uploaded_logo(data: bytes, filename: str, content_type: str,
                          upload: Optional[Callable[[bytes, str], Optional[str]]],
                          asset_prefix: str, font_dirs: Optional[list] = None) -> dict:
    """A client-uploaded logo → the same shape kit["logo"] has. Raises ValueError."""
    if not data:
        raise ValueError("empty file")
    if len(data) > 2_000_000:
        raise ValueError("logo must be under 2 MB")
    name = (filename or "").lower()
    if not (re.search(r"\.(png|jpe?g|webp|svg)$", name) or (content_type or "").startswith("image/")):
        raise ValueError("logo must be PNG, JPG, WEBP or SVG")
    proc = process_logo(data, content_type or ("image/svg+xml" if name.endswith(".svg") else ""),
                        "logo", font_dirs)
    info = {k: proc[k] for k in ("width", "height", "aspect", "format", "quality", "tone",
                                 "colors", "bg_removed",
                 "needs_plate_on_light", "needs_plate_on_dark")}
    info.update(source="upload", source_url="upload", urls={},
                uploaded_at=datetime.now(timezone.utc).isoformat())
    if upload:
        for vname, png in proc["variants"].items():
            u = upload(png, f"{asset_prefix}/upload-{hashlib.sha256(png).hexdigest()[:16]}-{vname}.png")
            if u:
                info["urls"][vname] = u
        if not info["urls"]:
            raise ValueError("could not store the logo; try again")
    return info
