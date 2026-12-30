"""
Reference selector: for an approved topic/news item, find real, verified,
freely-licensed reference photos of what the story is about, and package them
as a reference_pack for image generation (Phase 3 passes them to
images.edit()). Returns None when nothing trustworthy is found, which tells
the caller to make a conceptual editorial visual instead.

Successor to entity_image_service.fetch_reference_images (still used by the
live pipeline until Phase 3 switches over). What changes:
  - one Gemini call reads the approved content and returns the primary
    subject, typed entities (person, company, event, product, place), 3
    concrete scene queries and a one-line visual hook (was two calls, people
    and companies only)
  - every image is checked before use: free licence only (Wikimedia Commons;
    English-Wikipedia fair-use uploads such as most company logos are
    refused), the page really is that entity (no disambiguation pages, name
    must match, a "person" page must describe a person), minimum resolution,
    sane framing, not near-blank, not tagged as watermarked
  - a named real person is only ever represented by a verified photo of that
    person, found through their own Wikipedia article. There is no
    search-by-name fallback for people (it returns the wrong person), and
    people without a verified photo are listed in the pack so generation
    never invents their likeness.
  - no static pool: the old fixed "modern office interior / handshake"
    fallback is gone. Scene photos are searched per topic and must match the
    query's words, or they are not used.
  - short-TTL in-process cache per entity and per story, so a retry or a
    second channel for the same story does not refetch (single-instance app)

Pure service like the other *_service modules: plain arguments, no imports
from main.py, routes or DB helpers, never raises to the caller.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import threading
import time
import urllib.parse
from typing import Callable, Optional

logger = logging.getLogger("contentai.reference_selector")

PACK_VERSION = 1
MAX_REFERENCES = 3            # images.edit() references per image
MAX_DOWNLOADS = 6             # hard cap on image downloads per pack
MIN_SHORT_SIDE = 320          # px, after Wikimedia's 1024px thumbnail
THUMB_WIDTH = 1024            # listed thumbnail size: originals trip Wikimedia's throttle
ENTITY_TTL = 24 * 3600        # a found (or confirmed missing) entity image
ENTITY_MISS_TTL = 2 * 3600
PACK_TTL = 6 * 3600
ENTITY_TYPES = ("person", "company", "event", "product", "place")

# Wikimedia's User-Agent policy: identify the client with a contact, or get
# throttled hard (seen in testing). WIKIMEDIA_CONTACT overrides the default.
import os as _os
_CONTACT = _os.getenv("WIKIMEDIA_CONTACT", "https://forensicservicesindia.com/").strip()
_UA = {"User-Agent": f"NetraSocial-reference-selector/1.0 ({_CONTACT}) python-requests"}
_WIKI_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/"
_COMMONS_API = "https://commons.wikimedia.org/w/api.php"
_IMAGE_HOSTS = ("upload.wikimedia.org", "thumb.wikimedia.org")
_RASTER_EXT = (".jpg", ".jpeg", ".png", ".webp")
_RASTER_MIME = ("image/jpeg", "image/png", "image/webp")

# Licences that allow reuse in a derived commercial image (attribution kept in the pack).
_FREE_LICENSE = re.compile(r"^(cc0|cc[ -]?by|cc[ -]?by[ -]?sa|public domain|pd\b|pd-|attribution|"
                           r"no restrictions|copyrighted free use|gfdl|godl|ogl|open government licen[cs]e)", re.I)
_PERSON_DESC_BAD = re.compile(r"\b(company|corporation|brand|band|film|album|song|novel|video game|"
                              r"software|website|television series|organisation|organization|city|"
                              r"town|village|river|ship|newspaper|magazine)\b", re.I)
_STOP = {"the", "a", "an", "of", "and", "or", "in", "on", "at", "for", "to", "with", "by", "from",
         "is", "are", "its", "it", "this", "that", "inc", "ltd", "llc", "co", "corp", "company",
         "photo", "image", "file", "jpg", "jpeg", "png", "webp", "de", "la", "le", "der", "das"}


# ── small helpers ─────────────────────────────────────────────────────────────

def _tokens(text: str) -> set:
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) > 1 and t not in _STOP}


def story_key(topic: str, summary: str = "") -> str:
    return hashlib.sha256(f"{(topic or '').strip().lower()}|{(summary or '')[:300].strip().lower()}".encode()).hexdigest()[:16]


class _TTLCache:
    """Tiny thread-safe TTL cache. Values may be None (a cached miss)."""

    def __init__(self, max_items: int = 200):
        self._d: dict = {}
        self._lock = threading.Lock()
        self._max = max_items

    def get(self, key):
        with self._lock:
            hit = self._d.get(key)
            if not hit:
                return False, None
            expires, value = hit
            if expires < time.monotonic():
                self._d.pop(key, None)
                return False, None
            return True, value

    def set(self, key, value, ttl: float):
        with self._lock:
            if len(self._d) >= self._max:
                for k in sorted(self._d, key=lambda k: self._d[k][0])[: max(1, self._max // 10)]:
                    self._d.pop(k, None)
            self._d[key] = (time.monotonic() + ttl, value)

    def clear(self):
        with self._lock:
            self._d.clear()


_entity_cache = _TTLCache(300)
_pack_cache = _TTLCache(100)


class _Ctx:
    """Per-pack state: deadline, download budget, injectable HTTP, notes for telemetry."""

    def __init__(self, budget_s: float, http_get: Optional[Callable], sleep: Callable):
        self.deadline = time.monotonic() + budget_s
        self.downloads = 0
        self.http_get = http_get
        self.sleep = sleep
        self.notes: list = []
        self._last_commons = 0.0

    def left(self) -> float:
        return self.deadline - time.monotonic()

    def get(self, url: str, params: Optional[dict] = None, timeout: float = 8.0):
        if self.left() <= 0.5:
            raise TimeoutError("reference time budget spent")
        if "commons.wikimedia.org" in url or "en.wikipedia.org" in url:
            # Be gentle with the Wikimedia APIs: space consecutive calls.
            gap = time.monotonic() - self._last_commons
            if gap < 0.3:
                self.sleep(0.3 - gap)
            self._last_commons = time.monotonic()
        get = self.http_get
        if get is None:
            import requests
            get = requests.get
        resp = get(url, params=params, timeout=min(timeout, max(1.0, self.left())), headers=_UA)
        if resp.status_code == 429:
            # Wikimedia throttles bursts. One wait-and-retry when it asks for a
            # short pause; otherwise give up on this lookup (the pack just has
            # fewer references) rather than hammering the API.
            try:
                wait = float(resp.headers.get("Retry-After") or 2)
            except ValueError:
                wait = 2.0
            if wait <= 5 and self.left() > wait + 3:
                self.sleep(wait)
                resp = get(url, params=params, timeout=min(timeout, max(1.0, self.left())), headers=_UA)
            if resp.status_code == 429:
                self.note("rate limited by Wikimedia")
        return resp

    def note(self, msg: str):
        self.notes.append(msg[:200])


# ── 1. reading the approved content ───────────────────────────────────────────

def analyze_content(api_key: str, gemini_model: str, topic: str, topic_type: str = "",
                    summary: str = "", article_text: str = "", sources: Optional[list] = None,
                    timeout_s: float = 30.0) -> dict:
    """
    One Gemini JSON call over the approved topic + draft: who/what the story
    is about, concrete scene queries and a visual hook. Returns a normalised
    dict (possibly empty lists) and never raises.
    """
    empty = {"primary": None, "entities": [], "people_named": [], "scene_queries": [], "hook": "", "headline": ""}
    topic = (topic or "").strip()
    if not topic or not api_key or not gemini_model:
        return empty
    src_lines = "\n".join(f"- {(s.get('title') or '')[:120]} ({s.get('url', '')[:120]})"
                          for s in (sources or [])[:4] if isinstance(s, dict))
    prompt = f"""You are a photo editor preparing the lead image for this approved social post.

Topic: {topic}
Topic type: {topic_type or 'unknown'}
Summary: {(summary or '')[:600]}
Draft excerpt: {(article_text or '')[:2500]}
Sources:
{src_lines or '- none'}

1. Which real, specific, notable entities is this story centrally about? Types: person, company,
   event, product, place. Only include entities that are explicitly named in the content and that
   you are confident have an English Wikipedia article. Never guess or invent. Generic industry
   topics have none — return an empty list then.
2. List every real person named in the content (even minor ones), full names.
3. Give 3 short search queries for real, CONCRETE, physically photographable scenes or objects
   that fit this story (e.g. "forensic lab technician examining documents", "server room racks").
   No abstract concepts ("digital transformation").
4. Give one sentence describing the single strongest scroll-stopping visual idea for this story:
   a clear focal subject, tension or curiosity, editorial not stock. No text in the image.
5. Write the on-image headline: at most 6 words, punchy, the most concrete or surprising point (not the
   topic restated). Use the SAME language and script as the content: if the content is Hinglish (Hindi
   in Latin letters), write Hinglish in Latin letters with the common standard spellings (e.g. "nuksaan",
   "zyada", "galtiyan"). Every claim or number must appear in the content. No hashtags, emojis or quotes.

Return JSON only:
{{"entities": [{{"name": "...", "type": "person|company|event|product|place", "wikipedia_title": "exact English Wikipedia article title", "central": true}}],
  "people_named": ["..."],
  "scene_queries": ["...", "...", "..."],
  "hook": "...",
  "headline": "..."}}
At most 4 entities; mark central=true only for the one or two the story is really about."""
    try:
        from google import genai as ng
        from google.genai import types as gt
        client = ng.Client(api_key=api_key, http_options=gt.HttpOptions(timeout=int(timeout_s * 1000)))
        resp = client.models.generate_content(
            model=gemini_model, contents=prompt,
            config=gt.GenerateContentConfig(response_mime_type="application/json", temperature=0.2),
        )
        text = resp.text or ""
        try:
            data = json.loads(text)
        except Exception:
            from json_repair import repair_json
            data = json.loads(repair_json(text))
    except Exception as exc:
        logger.warning("reference_selector: content analysis failed: %s", type(exc).__name__)
        return empty
    return normalize_analysis(data, topic + " " + (summary or "") + " " + (article_text or ""))


def normalize_analysis(data, content: str) -> dict:
    """Validate the model's JSON. Entities not actually named in the content are dropped."""
    out = {"primary": None, "entities": [], "people_named": [], "scene_queries": [], "hook": "", "headline": ""}
    if not isinstance(data, dict):
        return out
    content_l = (content or "").lower()
    seen = set()
    for e in data.get("entities") or []:
        if not isinstance(e, dict):
            continue
        name = str(e.get("name") or "").strip()[:120]
        etype = str(e.get("type") or "").strip().lower()
        if not name or etype not in ENTITY_TYPES or name.lower() in seen:
            continue
        # Anti-hallucination: the entity has to appear in the content we were given
        # (full name, or every significant word of it).
        toks = _tokens(name)
        if name.lower() not in content_l and not (toks and all(t in content_l for t in toks)):
            continue
        seen.add(name.lower())
        out["entities"].append({"name": name, "type": etype,
                                "wikipedia_title": str(e.get("wikipedia_title") or "").strip()[:150],
                                "central": bool(e.get("central"))})
    out["entities"] = sorted(out["entities"], key=lambda e: not e["central"])[:4]
    out["primary"] = out["entities"][0] if out["entities"] and out["entities"][0]["central"] else None
    people = [str(p).strip()[:120] for p in (data.get("people_named") or []) if str(p).strip()]
    people += [e["name"] for e in out["entities"] if e["type"] == "person"]
    out["people_named"] = list(dict.fromkeys(people))[:10]
    out["scene_queries"] = [str(q).strip()[:100] for q in (data.get("scene_queries") or [])
                            if str(q).strip()][:3]
    out["hook"] = str(data.get("hook") or "").strip()[:300]
    out["headline"] = clean_headline(data.get("headline"), content_l)
    return out


def clean_headline(value, content_l: str) -> str:
    """The on-image headline, or "" (callers then fall back to the topic). It
    is rendered verbatim, so: short, no quotes/hashtags, and no number that
    the content does not contain (no invented statistics)."""
    hl = " ".join(str(value or "").split())
    hl = re.sub(r'^["\'“”‘’«»\s]+|["\'“”‘’«»\s]+$', "", hl)
    if not hl or "#" in hl or len(hl) > 60 or len(hl.split()) > 8:
        return ""
    for num in re.findall(r"\d[\d,.]*\d|\d", hl):
        if num not in (content_l or ""):
            return ""
    return hl


# ── 2. Wikimedia lookups ──────────────────────────────────────────────────────

def _commons_file_from_url(url: str) -> Optional[str]:
    """'File:Name.jpg' for a Commons-hosted upload URL; None for local (non-free) uploads."""
    path = urllib.parse.urlparse(url or "").path
    if "/wikipedia/commons/" not in path:
        return None
    parts = path.split("/")
    if "thumb" in parts:
        i = parts.index("thumb")
        name = parts[i + 3] if len(parts) > i + 3 else ""
    else:
        name = parts[-1]
    return "File:" + urllib.parse.unquote(name) if name else None


_II_PARAMS = {"prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": THUMB_WIDTH,
              "iiextmetadatafilter": "LicenseShortName|Artist|Categories|NonFree|Restrictions"}


def _page_info(page: dict) -> Optional[dict]:
    ii = (page.get("imageinfo") or [None])[0]
    if not ii:
        return None
    meta = ii.get("extmetadata") or {}
    val = lambda k: re.sub(r"<[^>]+>", "", str((meta.get(k) or {}).get("value") or "")).strip()
    return {"file": page.get("title") or "", "thumb_url": ii.get("thumburl") or ii.get("url"),
            "width": ii.get("width") or 0, "height": ii.get("height") or 0, "mime": ii.get("mime") or "",
            "license": val("LicenseShortName"), "artist": val("Artist")[:120],
            "categories": val("Categories"), "nonfree": val("NonFree"),
            "restrictions": val("Restrictions"), "page_url": ii.get("descriptionurl") or "",
            "index": page.get("index", 99)}


def _json(resp, ctx: Optional[_Ctx] = None, what: str = "") -> dict:
    """Body of a 200 API response; {} otherwise. MediaWiki reports some
    failures (e.g. ratelimited) as HTTP 200 + {"error": ...}: those are noted."""
    try:
        data = resp.json() if resp.status_code == 200 else {}
    except ValueError:
        data = {}
    if ctx is not None:
        if resp.status_code != 200:
            ctx.note(f"{what}: Wikimedia http {resp.status_code}")
        elif isinstance(data, dict) and data.get("error"):
            ctx.note(f"{what}: Wikimedia error {str((data['error'] or {}).get('code'))[:40]}")
    return data if isinstance(data, dict) and not data.get("error") else {}


def _commons_info(ctx: _Ctx, file_title: str) -> Optional[dict]:
    """Thumbnail URL, size, mime, licence, author and categories of one Commons file."""
    resp = ctx.get(_COMMONS_API, params={"action": "query", "titles": file_title, "format": "json",
                                         **_II_PARAMS})
    pages = (_json(resp, ctx, f"file info {file_title[:40]}").get("query") or {}).get("pages") or {}
    page = next(iter(pages.values()), {})
    info = _page_info(page)
    if info and not info["file"]:
        info["file"] = file_title
    return info


def check_license(info: dict) -> Optional[str]:
    """None if reusable, else the reason it is not."""
    if not info:
        return "no file info"
    if str(info.get("nonfree") or "").lower() in ("true", "1", "yes"):
        return "non-free file"
    lic = info.get("license") or ""
    if not lic or not _FREE_LICENSE.search(lic):
        return f"licence not free/unknown ({lic or 'none'})"
    if re.search(r"watermark", info.get("categories") or "", re.I):
        return "tagged as watermarked"
    if (info.get("mime") or "") not in _RASTER_MIME:
        return f"not a raster photo ({info.get('mime')})"
    if _TEXT_BAKED.search(info.get("file") or ""):
        return "has text baked in (title says so)"
    return None


# File titles that say the picture carries its own lettering: as a reference
# the model copies that text (garbled) into our image.
_TEXT_BAKED = re.compile(r"with text|\(text\)|annotat|labell?ed|infographic|diagram|\bmap\b|poster|"
                         r"screenshot|\bchart\b|caption|title card|banner|flyer|brochure", re.I)


def _wiki_lead_image(ctx: _Ctx, entity: dict) -> tuple:
    """(commons info dict, page facts) for the entity's own Wikipedia article, or (None, reason)."""
    title = entity.get("wikipedia_title") or entity.get("name") or ""
    resp = ctx.get(_WIKI_SUMMARY + urllib.parse.quote(title.replace(" ", "_"), safe=""))
    if resp.status_code == 404:
        return None, "no wikipedia article"
    if resp.status_code != 200:
        return None, f"wikipedia http {resp.status_code}"
    j = resp.json()
    if j.get("type") != "standard":
        return None, f"wikipedia page is {j.get('type') or 'not standard'} (e.g. disambiguation)"
    page_title = j.get("title") or title
    desc = j.get("description") or ""
    # Wrong-entity guard: the article we landed on must carry the entity's name.
    name_t, page_t = _tokens(entity.get("name", "")), _tokens(page_title)
    if name_t and not (name_t & page_t):
        return None, f"article '{page_title}' does not match '{entity.get('name')}'"
    if entity.get("type") == "person":
        if _PERSON_DESC_BAD.search(desc):
            return None, f"article is not about a person ({desc[:60]})"
        if len(name_t & page_t) < min(2, len(name_t)):
            return None, f"person name only partly matches article '{page_title}'"
    img_url = (j.get("originalimage") or {}).get("source") or (j.get("thumbnail") or {}).get("source")
    facts = {"page_title": page_title, "description": desc[:160],
             "page_url": ((j.get("content_urls") or {}).get("desktop") or {}).get("page", "")}
    if not img_url:
        return None, "article has no lead image"
    file_title = _commons_file_from_url(img_url)
    if not file_title:
        return None, "lead image is a local fair-use upload (not freely licensed)"
    info = _commons_info(ctx, file_title)
    if not info:
        return None, "commons file info unavailable (rate limited or missing)"
    return info, facts


def _commons_search(ctx: _Ctx, query: str, must_match: set, min_overlap: int, limit: int = 8) -> list:
    """
    Commons file search + file info in ONE request (generator=search), so a
    search costs one API call, not one per hit. Returns info dicts for raster
    hits whose file title shares at least min_overlap words with must_match,
    best first. Words in the title are the wrong-subject guard: Commons'
    full-text search also matches descriptions, which drift off-topic.
    """
    params = {"action": "query", "generator": "search", "gsrsearch": query, "gsrnamespace": 6,
              "gsrlimit": limit, "format": "json", **_II_PARAMS}
    resp = ctx.get(_COMMONS_API, params=params)
    # Commons' search backend sheds load with HTTP 200 + cirrussearch-too-busy-error
    # (seen live). One short wait and retry, then move on.
    try:
        busy = resp.status_code == 200 and "too-busy" in str((resp.json().get("error") or {}).get("code", ""))
    except ValueError:
        busy = False
    if busy and ctx.left() > 5:
        ctx.sleep(2)
        resp = ctx.get(_COMMONS_API, params=params)
    pages = list(((_json(resp, ctx, f"search '{query[:40]}'").get("query") or {}).get("pages") or {}).values())
    scored = []
    for page in pages:
        info = _page_info(page)
        if not info or not info["file"].lower().endswith(_RASTER_EXT):
            continue
        overlap = len(_tokens(info["file"]) & must_match)
        if overlap >= min_overlap:
            scored.append((overlap - info["index"] * 0.1, info))
    if not scored:
        ctx.note(f"commons search '{query[:50]}': no matching photo ({len(pages)} hits)")
    return [i for _, i in sorted(scored, key=lambda x: -x[0])]


# ── 3. download + image checks ────────────────────────────────────────────────

def _download(ctx: _Ctx, url: str) -> Optional[tuple]:
    host = (urllib.parse.urlparse(url or "").hostname or "").lower()
    if host not in _IMAGE_HOSTS:
        ctx.note(f"refused non-Wikimedia image host {host}")
        return None
    if ctx.downloads >= MAX_DOWNLOADS:
        ctx.note("download cap reached")
        return None
    for attempt in range(2):
        ctx.downloads += 1
        resp = ctx.get(url, timeout=10.0)
        if resp.status_code == 429 and attempt == 0 and ctx.left() > 4:
            ctx.sleep(2)
            continue
        if resp.status_code != 200:
            return None
        ct = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ct not in _RASTER_MIME:
            return None
        data = resp.content
        if not data or len(data) > 8_000_000:
            return None
        return data, ct
    return None


def check_image(data: bytes, entity_type: str) -> tuple:
    """(facts dict, None) if usable, else (None, reason). Pillow only."""
    from PIL import Image, ImageStat
    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > 40_000_000:
            return None, "image too large"
        img.load()
    except Exception as exc:
        return None, f"unreadable ({type(exc).__name__})"
    w, h = img.size
    short, aspect = min(w, h), w / h if h else 0
    if short < MIN_SHORT_SIDE:
        return None, f"too small ({w}x{h})"
    lo, hi = (0.5, 1.6) if entity_type == "person" else (0.4, 2.6)
    if not lo <= aspect <= hi:
        return None, f"awkward framing (aspect {aspect:.2f})"
    grey = img.convert("L")
    grey.thumbnail((256, 256))
    stat = ImageStat.Stat(grey)
    if stat.stddev[0] < 12:
        return None, "near-blank image"
    # Mostly-white with little detail = a logo/diagram/scan, not a photo.
    hist = grey.histogram()
    white_share = sum(hist[245:]) / max(1, sum(hist))
    if white_share > 0.6 and entity_type in ("person", "place", "event", "scene"):
        return None, "looks like a graphic/scan, not a photo"
    return {"width": w, "height": h, "aspect": round(aspect, 3)}, None


def _resolve_entity(ctx: _Ctx, entity: dict) -> Optional[dict]:
    """One verified reference for an entity, or None (reasons go to ctx.notes). Cached."""
    key = (entity["type"], (entity.get("wikipedia_title") or entity["name"]).lower())
    hit, cached = _entity_cache.get(key)
    if hit:
        ctx.note(f"{entity['name']}: cache {'hit' if cached else 'miss (cached)'}")
        return dict(cached) if cached else None

    def finish(ref: Optional[dict]):
        _entity_cache.set(key, ref, ENTITY_TTL if ref else ENTITY_MISS_TTL)
        return dict(ref) if ref else None

    candidates = []   # (info, facts, how)
    info, facts = _wiki_lead_image(ctx, entity)
    if info:
        why = check_license(info)
        if why:
            ctx.note(f"{entity['name']}: wikipedia image rejected: {why}")
        else:
            candidates.append((info, facts, "wikipedia"))
    else:
        ctx.note(f"{entity['name']}: {facts}")

    # People: their own article's photo or nothing. Searching Commons by name
    # returns namesakes and group shots; a wrong face is worse than none.
    if not candidates and entity["type"] != "person" and ctx.left() > 4:
        hint = {"company": "headquarters", "product": "", "event": "", "place": ""}[entity["type"]]
        name_t = _tokens(entity["name"])
        need = len(name_t) if len(name_t) <= 2 else 2
        for info in _commons_search(ctx, f'"{entity["name"]}" {hint}'.strip(), name_t, need)[:3]:
            why = check_license(info)
            if why:
                ctx.note(f"{entity['name']}: commons '{info['file'][:60]}' rejected: {why}")
                continue
            candidates.append((info, {"page_title": info["file"], "description": "",
                                      "page_url": info.get("page_url", "")}, "commons_search"))
            break

    for info, facts, how in candidates:
        got = _download(ctx, info["thumb_url"])
        if not got:
            ctx.note(f"{entity['name']}: download failed")
            continue
        data, ct = got
        dims, why = check_image(data, entity["type"])
        if why:
            ctx.note(f"{entity['name']}: image rejected: {why}")
            continue
        return finish({
            "kind": "entity", "entity_type": entity["type"], "name": entity["name"],
            "central": entity.get("central", False), "via": how, "data": data,
            "content_type": ct, "file": info["file"], "license": info["license"],
            "artist": info["artist"], "file_page": info.get("page_url", ""),
            "article": facts.get("page_title", ""), "article_url": facts.get("page_url", ""),
            "description": facts.get("description", ""),
            "personality_rights": bool(re.search(r"personality", info.get("restrictions") or "", re.I)),
            **dims,
        })
    return finish(None)


def _resolve_scene(ctx: _Ctx, query: str, used_files: set) -> Optional[dict]:
    words = _tokens(query)
    if len(words) < 2:
        return None
    for info in _commons_search(ctx, query, words, 2 if len(words) >= 3 else 1)[:3]:
        if info["file"] in used_files or ctx.left() < 3:
            continue
        why = check_license(info)
        if why:
            ctx.note(f"scene '{query[:40]}': '{info['file'][:50]}' rejected: {why}")
            continue
        got = _download(ctx, info["thumb_url"])
        if not got:
            continue
        dims, why = check_image(got[0], "scene")
        if why:
            ctx.note(f"scene '{query[:40]}': image rejected: {why}")
            continue
        return {"kind": "scene", "entity_type": "scene", "name": query, "central": False,
                "via": "commons_search", "data": got[0], "content_type": got[1],
                "file": info["file"], "license": info["license"], "artist": info["artist"],
                "file_page": info.get("page_url", ""), "article": "", "article_url": "",
                "description": "", "personality_rights": False, **dims}
    return None


# ── 4. the pack ───────────────────────────────────────────────────────────────

def build_reference_pack(topic: str, *, topic_type: str = "", summary: str = "",
                         article_text: str = "", sources: Optional[list] = None,
                         api_key: str = "", gemini_model: str = "",
                         analysis: Optional[dict] = None, budget_s: float = 30.0,
                         http_get: Optional[Callable] = None, sleep: Callable = time.sleep,
                         use_cache: bool = True) -> Optional[dict]:
    """
    Verified real references for this story, or None (→ conceptual visual).

    The pack:
      references: up to 3 dicts, each with raw image `data` + content_type,
                  kind entity|scene, entity_type, name, licence, author,
                  source pages (for attribution), width/height
      subject_policy: "real_entity" (a central entity has a verified photo),
                  "scene" (only topic scene photos), never "invented person"
      people_without_photo: named real people we could NOT verify a photo
                  for — generation must not depict their faces or likeness
      hook, scene_queries, primary, entities, notes (why things were rejected),
      timings_ms
    `analysis` can be passed to skip the Gemini call (tests, retries).
    """
    started = time.monotonic()
    topic = (topic or "").strip()
    if not topic:
        return None
    key = story_key(topic, summary)
    if use_cache:
        hit, cached = _pack_cache.get(key)
        if hit:
            return cached
    try:
        an = analysis if analysis is not None else analyze_content(
            api_key, gemini_model, topic, topic_type, summary, article_text, sources)
        an = an or {}
        ctx = _Ctx(budget_s, http_get, sleep)
        refs, used = [], set()
        central = [e for e in an.get("entities") or [] if e.get("central")]
        others = [e for e in an.get("entities") or [] if not e.get("central")]
        for ent in central + others:
            if len(refs) >= MAX_REFERENCES or ctx.left() < 3:
                break
            try:
                ref = _resolve_entity(ctx, ent)
            except Exception as exc:
                ctx.note(f"{ent.get('name')}: lookup error {type(exc).__name__}")
                ref = None
            if ref and ref["file"] not in used:
                used.add(ref["file"])
                refs.append(ref)
        has_entity = any(r["kind"] == "entity" for r in refs)
        # Scenes top up only when no central entity was found, or alongside a
        # non-person entity; never more than one alongside a real person, so
        # the person stays the focal point.
        max_scenes = MAX_REFERENCES - len(refs)
        if any(r["entity_type"] == "person" for r in refs):
            max_scenes = min(max_scenes, 1)
        for q in an.get("scene_queries") or []:
            if max_scenes <= 0 or ctx.left() < 3:
                break
            try:
                ref = _resolve_scene(ctx, q, used)
            except Exception as exc:
                ctx.note(f"scene '{q[:40]}': error {type(exc).__name__}")
                ref = None
            if ref:
                used.add(ref["file"])
                refs.append(ref)
                max_scenes -= 1
        verified_people = {r["name"].lower() for r in refs if r["entity_type"] == "person"}
        pack = None
        if refs:
            pack = {
                "version": PACK_VERSION, "story_key": key, "topic": topic[:200],
                "references": refs,
                "subject_policy": "real_entity" if has_entity else "scene",
                "primary": an.get("primary") or (central[0] if central else None),
                "entities": an.get("entities") or [],
                "people_without_photo": [p for p in an.get("people_named") or []
                                         if p.lower() not in verified_people],
                "hook": an.get("hook") or "",
                "headline": an.get("headline") or "",
                "scene_queries": an.get("scene_queries") or [],
                "notes": ctx.notes[:30],
                "timings_ms": {"total": int((time.monotonic() - started) * 1000)},
            }
        else:
            logger.info("reference pack: nothing verified for %r: %s", topic[:60], " | ".join(ctx.notes[:12]))
        if use_cache:
            _pack_cache.set(key, pack, PACK_TTL if pack else ENTITY_MISS_TTL)
        return pack
    except Exception as exc:
        logger.warning("build_reference_pack failed for %r: %s", topic[:60], type(exc).__name__)
        return None


def conceptual_brief(analysis: Optional[dict]) -> dict:
    """
    What Phase 3 needs when the pack is None: the hook, the scenes to draw
    (as ideas, not photos) and the people it must not depict.
    """
    an = analysis or {}
    return {"subject_policy": "conceptual", "hook": an.get("hook") or "",
            "scene_queries": an.get("scene_queries") or [],
            "people_without_photo": an.get("people_named") or []}


def pack_summary(pack: Optional[dict]) -> dict:
    """JSON-safe telemetry (no image bytes) for logs / the workflow row."""
    if not pack:
        return {"subject_policy": "conceptual", "references": []}
    return {
        "subject_policy": pack["subject_policy"], "story_key": pack["story_key"],
        "references": [{k: r[k] for k in ("kind", "entity_type", "name", "via", "file", "license",
                                          "artist", "width", "height", "personality_rights")}
                       for r in pack["references"]],
        "people_without_photo": pack["people_without_photo"], "hook": pack["hook"][:160],
        "notes": pack["notes"][:10], "timings_ms": pack["timings_ms"],
    }


def clear_caches():
    _entity_cache.clear()
    _pack_cache.clear()
