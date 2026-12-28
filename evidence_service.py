"""
Evidence Service — the "check before you write" step of the topic engine.

Two jobs:

1. Number checking (pure functions, no network): pull the meaningful figures
   out of a piece of text and say which of them are not backed by a given
   body of evidence. Used on topic titles and on finished drafts.

2. verify_topic_evidence(): the deep check that runs on the ONE topic a
   client picked, before the article is written. It fetches the real source
   pages, has Gemini pull out facts with a word-for-word quote, and then keeps
   only the facts whose quote really is on the fetched page — a plain string
   check, not another model call, so a fabricated quote cannot pass.

No imports from main.py, routes, or DB helpers — config comes in as plain
arguments, same as the other *_service.py modules. Never raises: on any
failure it returns an empty pack, and the writer then simply states no
specific figures.
"""
from __future__ import annotations

import json
import logging
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

logger = logging.getLogger("contentai.evidence_service")

_FETCH_TIMEOUT   = 10        # seconds per request hop
_PAGE_CHAR_LIMIT = 12000     # text kept per fetched page (sent to Gemini)
_MAX_PAGES       = 4
_MAX_FACTS       = 8
_USER_AGENT      = "Mozilla/5.0 (compatible; ContentAI-FactCheck/1.0)"


# ── Number checking ───────────────────────────────────────────────────────────

# A figure: optional currency, digits (with thousands commas or a decimal),
# optional percent / "x" multiplier / k-m-b magnitude. The lookbehind keeps
# figures that are part of a name out ("GPT-4", "Web3", "Q3", "COVID-19");
# the lookahead only stops a match mid-number or in "24/7", so unit letters
# right after a figure ("150ms", "$9.8k/mo") still count.
_NUM_RE = re.compile(
    r"(?<![\w.\-/])"
    r"(?P<cur>[$€£₹])?\s?"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?P<unit>\s?%|\s?per\s?cent\b|\s?percent\b|x\b|(?:bn|tn|[kmb])\b)?"
    r"(?!\d|[.,]\d|/\d)",
    re.IGNORECASE,
)
_RATING_RE = re.compile(r"(?<![\w.\-/])(?P<num>\d{1,3}(?:\.\d+)?)\s?/\s?(?P<den>5|10|100)(?![\d.,/])")
_NAME_AFTER_RE  = re.compile(r"\s*(?:,|\bvs\b\.?|\bversus\b|\band\b|\bor\b)", re.IGNORECASE)
_NAME_BEFORE_RE = re.compile(r"(?:,|\bvs\b\.?|\bversus\b|\band\b|\bor\b)\s*$", re.IGNORECASE)


def _normalize_number(raw: str) -> str:
    n = raw.replace(",", "")
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    return n or "0"


def significant_numbers(text: str) -> set:
    """
    The figures in `text` that state a fact: anything with a % / currency /
    "x" multiplier, any decimal, and any whole number of 10 or more. Small
    whole numbers are left out because they are usually structure ("5 tips",
    "Step 3"), and plain years (1900-2100) because they are dates, not
    statistics — checking them would flag nearly every news article.
    """
    found = set()
    text = text or ""
    # Ratings / scores ("4.47/5", "8/10"): the main pattern skips "a/b" so
    # "24/7" and "12/24" dates aren't read as figures, which also hid these.
    for m in _RATING_RE.finditer(text):
        if float(m.group("num")) <= float(m.group("den")):
            found.add(_normalize_number(m.group("num")))
    for m in _NUM_RE.finditer(text):
        raw  = m.group("num")
        norm = _normalize_number(raw)
        unit = (m.group("unit") or "").strip().lower()
        if unit == "x" and not m.group("cur") and (
                _NAME_AFTER_RE.match(text, m.end()) or _NAME_BEFORE_RE.search(text[:m.start()])):
            continue   # "11x vs AiSDR vs Artisan": a company name in a list, not a multiplier
        has_marker = bool(m.group("cur") or m.group("unit"))
        try:
            value = float(norm)
        except ValueError:
            continue
        is_decimal = "." in norm
        is_year = (not has_marker and not is_decimal and 1900 <= value <= 2100)
        if is_year:
            continue
        if has_marker or is_decimal or value >= 10:
            found.add(norm)
    return found


def unsupported_numbers(text: str, evidence_text: str) -> list:
    """Figures stated in `text` that never appear anywhere in `evidence_text`."""
    allowed = significant_numbers(evidence_text)
    return sorted(significant_numbers(text) - allowed, key=lambda s: (len(s), s))


def _normalize_for_match(text: str) -> str:
    t = (text or "").lower()
    t = t.replace("\u2019", "'").replace("\u2018", "'")
    t = t.replace("\u201c", '"').replace("\u201d", '"')
    t = t.replace("\u2013", "-").replace("\u2014", "-").replace("\u00a0", " ")
    return " ".join(t.split())


def quote_on_page(quote: str, page_text: str) -> bool:
    """True if `quote` appears word for word (ignoring case/spacing/quote style)."""
    q = _normalize_for_match(quote).strip(" .\"'")
    if len(q) < 20:
        return False
    return q in _normalize_for_match(page_text)


# ── Fetching ──────────────────────────────────────────────────────────────────

def _fetch_page(url: str) -> dict | None:
    """
    Fetch one public page and return {url, title, text}, or None. Every
    redirect hop is re-checked against the same SSRF guard the website
    scraper uses (web_utils._validate_public_url) — these URLs come from a
    model's output, so they are untrusted. This also resolves Google's
    grounding redirect links to the real article URL.
    """
    import requests as _req
    from bs4 import BeautifulSoup
    from web_utils import _validate_public_url

    if not url or not url.startswith(("http://", "https://")):
        return None
    next_url = url
    try:
        _validate_public_url(next_url)
        for _ in range(5):
            resp = _req.get(
                next_url, timeout=_FETCH_TIMEOUT,
                headers={"User-Agent": _USER_AGENT},
                allow_redirects=False,
            )
            if resp.is_redirect or resp.is_permanent_redirect:
                next_url = urllib.parse.urljoin(next_url, resp.headers.get("Location", ""))
                _validate_public_url(next_url)
                continue
            if resp.status_code != 200:
                return None
            break
        else:
            return None
        ctype = resp.headers.get("Content-Type", "")
        if "html" not in ctype and "text" not in ctype:
            return None
        soup = BeautifulSoup(resp.text, "html.parser")
        title = soup.title.string.strip() if soup.title and soup.title.string else ""
        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form"]):
            tag.decompose()
        text = " ".join(soup.get_text(separator=" ").split())
        if len(text) < 300:   # paywall / consent wall / empty shell
            return None
        return {"url": next_url, "title": title or next_url, "text": text[:_PAGE_CHAR_LIMIT]}
    except Exception as exc:
        logger.info("evidence fetch skipped %s: %s", url[:120], exc)
        return None


def resolve_url(url: str) -> str:
    """
    Follow redirects (without downloading the page body) and return the final
    public URL, or the input unchanged if it can't be resolved. Used to turn
    Google's temporary grounding redirect links into the real article address
    before they are stored. Same SSRF guard on every hop as _fetch_page.
    """
    import requests as _req
    from web_utils import _validate_public_url

    if not url or "grounding-api-redirect" not in url:
        return url
    next_url = url
    try:
        _validate_public_url(next_url)
        for _ in range(5):
            resp = _req.get(next_url, timeout=_FETCH_TIMEOUT, headers={"User-Agent": _USER_AGENT},
                            allow_redirects=False, stream=True)
            resp.close()
            if resp.is_redirect or resp.is_permanent_redirect:
                next_url = urllib.parse.urljoin(next_url, resp.headers.get("Location", ""))
                _validate_public_url(next_url)
                continue
            return next_url if "grounding-api-redirect" not in next_url else url
    except Exception as exc:
        logger.info("resolve_url failed for %s: %s", url[:100], exc)
    return url


def check_link(url: str) -> tuple:
    """
    Light liveness check for the first-pass topic check: follows redirects
    (SSRF-guarded on every hop) without downloading the page body. Returns
    (alive, final_url). 401/403/429 count as alive: the page exists, it just
    refuses bots (common for news sites), which is not what this pass checks.
    404/410, DNS failures and timeouts count as dead. A third element says
    why ("HTTP 404", "error: ...") for the drop report.
    """
    import requests as _req
    from web_utils import _validate_public_url

    if not url or not url.startswith(("http://", "https://")):
        return False, url, "not a web link"
    next_url = url
    try:
        _validate_public_url(next_url)
        for _ in range(6):
            resp = _req.get(next_url, timeout=_FETCH_TIMEOUT, headers={"User-Agent": _USER_AGENT},
                            allow_redirects=False, stream=True)
            resp.close()
            if resp.is_redirect or resp.is_permanent_redirect:
                next_url = urllib.parse.urljoin(next_url, resp.headers.get("Location", ""))
                _validate_public_url(next_url)
                continue
            alive = resp.status_code < 400 or resp.status_code in (401, 403, 429)
            return alive, next_url, f"HTTP {resp.status_code}"
        return False, url, "too many redirects"
    except Exception as exc:
        logger.info("check_link failed for %s: %s", url[:100], exc)
        return False, url, f"error: {type(exc).__name__}"


def check_links(urls: list) -> dict:
    """check_link for several URLs in parallel → {original: (alive, final_url, why)}."""
    unique = list(dict.fromkeys(u for u in urls if u))
    if not unique:
        return {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(unique, pool.map(check_link, unique)))


def resolve_urls(urls: list) -> dict:
    """resolve_url for several URLs in parallel → {original: resolved}."""
    unique = list(dict.fromkeys(u for u in urls if u))
    if not unique:
        return {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(zip(unique, pool.map(resolve_url, unique)))


def _search_source_urls(query: str, website_name: str, client, gemini_model: str) -> list:
    """
    Grounded search for pages about `query`. Returns [{url, title}] from both
    the grounding metadata (when the SDK fills it) and the model's own
    "Title | URL" lines — the URLs are fetched and checked afterwards either
    way, so nothing here is trusted yet.
    """
    from google.genai import types as gt

    prompt = f"""Search for 3-5 real, currently-live web pages that report concrete facts
about this topic, for {website_name}:

{query}

Prefer original reporting, official announcements, studies and reputable
publications. Only include pages you actually found in search.

Respond as a plain list, one page per line, exactly in this format and nothing else:
Title of the page | https://the-real-url.com/path"""
    try:
        resp = client.models.generate_content(
            model=gemini_model,
            contents=prompt,
            config=gt.GenerateContentConfig(tools=[gt.Tool(google_search=gt.GoogleSearch())]),
        )
    except Exception as exc:
        logger.warning("evidence search failed for %r: %s", query[:80], exc)
        return []

    found: list = []
    cand = resp.candidates[0] if resp.candidates else None
    gm = getattr(cand, "grounding_metadata", None) if cand else None
    for chunk in (getattr(gm, "grounding_chunks", None) or []) if gm else []:
        web = getattr(chunk, "web", None)
        if web and getattr(web, "uri", None):
            found.append({"url": web.uri, "title": getattr(web, "title", "") or ""})
    text = (resp.text or "") if resp.candidates else ""
    for line in text.splitlines():
        line = line.strip().lstrip("-•*0123456789. ").strip()
        if "|" not in line:
            continue
        title, _, url = line.partition("|")
        url = url.strip().strip("<>()[]")
        if url.startswith(("http://", "https://")):
            found.append({"url": url, "title": title.strip()})
    return found


# ── Deep check (pass 2) ───────────────────────────────────────────────────────

def _empty_pack(reason: str) -> dict:
    return {
        "facts":      [],
        "sources":    [],
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "note":       reason,
    }


def verify_topic_evidence(
    topic_card: dict,
    website_name: str,
    api_key: str,
    gemini_model: str,
) -> dict:
    """
    Build the checked evidence pack for the picked topic.

    Returns {facts: [{claim, quote, url, source_title}], sources: [{title, url}],
    checked_at, note}. `sources` are the pages that actually loaded (safe to
    cite); `facts` are only those whose quote was found word for word on its
    page and whose figures all appear inside that quote. Never raises.
    """
    try:
        from google import genai as ng
        from google.genai import types as gt

        title    = (topic_card or {}).get("title", "") or ""
        based_on = (topic_card or {}).get("based_on", "") or ""
        if not title:
            return _empty_pack("no topic title")
        client = ng.Client(api_key=api_key)

        # Candidate URLs: the topic's own sources first (from the research
        # step), then a fresh grounded search for this exact topic.
        candidates: list = list((topic_card or {}).get("sources") or [])
        query = title if not based_on else f"{title}\nBackground: {based_on}"
        candidates += _search_source_urls(query, website_name, client, gemini_model)

        seen, urls = set(), []
        for c in candidates:
            u = (c.get("url") or "").strip()
            if u and u not in seen:
                seen.add(u)
                urls.append(u)
        urls = urls[:_MAX_PAGES * 2]
        if not urls:
            return _empty_pack("no candidate source URLs")

        with ThreadPoolExecutor(max_workers=6) as pool:
            fetched = [p for p in pool.map(_fetch_page, urls) if p]

        # One page per final URL (grounding redirects often land on the same article).
        pages, final_seen = [], set()
        for p in fetched:
            if p["url"] not in final_seen:
                final_seen.add(p["url"])
                pages.append(p)
        pages = pages[:_MAX_PAGES]
        if not pages:
            return _empty_pack("no source page could be fetched")

        sources = [{"title": p["title"][:200], "url": p["url"]} for p in pages]
        page_blocks = "\n\n".join(
            f"[PAGE {i + 1}] {p['url']}\n{p['text']}" for i, p in enumerate(pages)
        )
        prompt = f"""You are a fact-checker preparing verified facts for an article titled:
"{title}"

Below are the full texts of {len(pages)} source pages. Extract up to {_MAX_FACTS} facts
that are directly useful for this article — especially specific figures, dates,
named examples and findings.

Rules:
- "quote" must be copied WORD FOR WORD from the page text (one sentence or
  clause, at least 6 words). Do not paraphrase, fix, or shorten inside it.
- "claim" restates the fact in plain words. Any number in "claim" must appear
  in "quote".
- Only use the pages below. Do not add anything from memory.

Return ONLY JSON:
{{"facts": [{{"claim": "...", "quote": "...", "page": 1}}]}}

{page_blocks}"""
        resp = client.models.generate_content(
            model=gemini_model,
            contents=prompt,
            config=gt.GenerateContentConfig(response_mime_type="application/json"),
        )
        try:
            raw = json.loads(resp.text or "{}")
        except Exception:
            from json_repair import repair_json
            raw = json.loads(repair_json(resp.text or "{}") or "{}")
        raw_facts = raw.get("facts", []) if isinstance(raw, dict) else []

        facts = []
        for f in raw_facts:
            if not isinstance(f, dict):
                continue
            try:
                page = pages[int(f.get("page", 0)) - 1]
            except (ValueError, IndexError, TypeError):
                continue
            claim, quote = (f.get("claim") or "").strip(), (f.get("quote") or "").strip()
            if not claim or not quote_on_page(quote, page["text"]):
                continue
            if unsupported_numbers(claim, quote):
                continue
            facts.append({
                "claim":        claim[:400],
                "quote":        quote[:600],
                "url":          page["url"],
                "source_title": page["title"][:200],
            })
            if len(facts) >= _MAX_FACTS:
                break

        logger.info(
            "verify_topic_evidence(%r): %d page(s) loaded, %d/%d fact(s) passed the quote check",
            title[:60], len(pages), len(facts), len(raw_facts),
        )
        pack = _empty_pack("")
        pack["facts"], pack["sources"] = facts, sources
        return pack
    except Exception as exc:
        logger.warning("verify_topic_evidence failed: %s", exc)
        return _empty_pack(f"error: {exc}"[:200])


def evidence_text(pack: dict | None) -> str:
    """All checked fact text in a pack, for number comparison."""
    facts = (pack or {}).get("facts") or []
    return "\n".join(f"{f.get('claim', '')} {f.get('quote', '')}" for f in facts)
