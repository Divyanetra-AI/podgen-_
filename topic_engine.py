"""
Topic Engine v2, Phase 2 — builds a checked, varied pool of 10 topics.

Pipeline (each step is a plain function, so it can be tested on its own):

  1. Audience brief  — who reads this client's content, what they ask, the
     client's themes, words to avoid, and the topic-type mix. Built once and
     reused (see brief_needs_rebuild); not rebuilt every run.
  2. Research        — two grounded Gemini calls, run in parallel: recent
     news, and real pages that answer the audience's questions.
  3. Candidates      — one tool-free call turns that research into ~20
     candidates, each tied to a story or page from the research.
  4. First check     — light, no page reading: the source link must be in the
     research and still answer; a title may state a figure only if the
     research contains it; news older than 30 days is dropped.
  5. Repeat check    — embeddings against every topic shown to this client in
     the last 90 days; anything too similar is dropped.
  6. Selection       — ranks by audience fit, evidence and freshness while
     spreading similar topics apart (MMR) and filling the type mix. The first
     5 make page 1, the next 5 page 2.

No imports from main.py, routes or DB helpers: config comes in as plain
arguments, and the caller persists the result. Raises on a failure that
leaves fewer than 5 usable topics, so the caller can fall back to the
Phase 1 path rather than send a short list.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("contentai.topic_engine")

POOL_SIZE         = 10
PAGE_SIZE         = 5
MAX_NEWS          = 3          # confirmed: news at most 3 of 10
MIN_AUDIENCE_Q    = 3
# Cosine similarity at or above which two topics count as the same topic.
# Tuned on 390 real topics shown to 5 clients over 90 days (2026-12-24):
# pairs at 0.84-0.88 were clearly different stories (same niche scores 0.80+
# for almost everything), 0.88-0.90 mostly different, 0.90+ mostly the same
# story or angle reworded. 0.85 would have flagged ~3,200 pairs; 0.90 flags 70.
SIM_THRESHOLD     = 0.90
# Similarity below this is treated as "unrelated" when spreading the pool out
# (see _redundancy) — within one niche nearly every pair scores above 0.80.
SIM_FLOOR         = 0.80
# Inside ONE batch the bar is higher than across runs: two topics a client
# sees side by side should not answer the same thing. Real run 2026-12-24:
# two SDR-cost comparisons at 0.891 both landed on page 1 under 0.90.
POOL_SIM_THRESHOLD = 0.88
HISTORY_DAYS      = 90
NEWS_MAX_AGE_DAYS = 30
BRIEF_MAX_AGE_DAYS = 30
# Client-context fallback (topics built from the client's own website and
# profile when web search is weak). Capped so a pool never becomes mostly
# about the client's own material, and evergreen-only: their site is not news.
MAX_CONTEXT_TOPICS  = 4
# Titles that state a figure: at most 3 in the 10 and 1 on page 1, so the
# list doesn't read like a wall of stats. Relaxed only if the pool would
# otherwise come up short.
MAX_FIGURE_TITLES   = 3
MAX_FIGURE_PAGE1    = 1
MIN_SEARCH_PAGES    = 8         # fewer searched pages than this = "weak search"
CONTEXT_TYPES       = ("audience_question", "how_to", "explainer", "mythbust")
CONTEXT_CHUNK_CHARS = 1200
CONTEXT_MAX_CHARS   = 8000
EMBED_MODEL       = "gemini-embedding-001"
EMBED_DIMS        = 256

TOPIC_TYPES = ("news", "audience_question", "how_to", "comparison", "mythbust",
               "explainer", "prediction", "popular_topic")
DEFAULT_MIX = {"news": 3, "audience_question": 3, "how_to": 1, "comparison": 1,
               "mythbust": 1, "explainer": 1}
_CATEGORY = {"news": "News", "audience_question": "Question", "how_to": "How-To",
             "comparison": "Comparison", "mythbust": "Myth-Bust", "explainer": "Explainer",
             "prediction": "Prediction", "popular_topic": "Deep Dive"}

_URL_RE = re.compile(r"https?://[^\s<>\"'\]\)]+")


# ── helpers ───────────────────────────────────────────────────────────────────

def _client(api_key: str):
    from google import genai as ng
    return ng.Client(api_key=api_key)


def _json_call(client, model: str, prompt: str, fallback):
    from google.genai import types as gt
    resp = client.models.generate_content(
        model=model, contents=prompt,
        config=gt.GenerateContentConfig(response_mime_type="application/json"),
    )
    text = resp.text or ""
    try:
        return json.loads(text)
    except Exception:
        try:
            from json_repair import repair_json
            return json.loads(repair_json(text)) or fallback
        except Exception:
            logger.warning("topic_engine: JSON parse failed: %.200s", text)
            return fallback


def cite_grounded_text(text: str, gm, prefix: str) -> tuple:
    """
    Number the pages Google's search actually returned and mark them inline:
    each grounded sentence gets " [N1,N3]" after it (grounding_supports give
    the sentence's UTF-8 byte span and the pages backing it). Returns
    (marked text, {"N1": {"url", "title"}, ...}).

    Why: the research text's own URLs are written by the model, and in a
    real run 14 of 20 were plausible-looking paths that return 404. Grounding
    chunk URIs are pages the search really returned (as Google redirect
    links, resolved later), so citing them by number cannot produce a
    made-up link. Returns the text unmarked and {} when the SDK leaves the
    metadata empty (a known gap — see suggest_simple_topics).
    """
    chunks = list(getattr(gm, "grounding_chunks", None) or []) if gm else []
    supports = list(getattr(gm, "grounding_supports", None) or []) if gm else []
    sources = {}
    for i, chunk in enumerate(chunks):
        web = getattr(chunk, "web", None)
        if web and getattr(web, "uri", None):
            sources[f"{prefix}{i + 1}"] = {"url": web.uri, "title": getattr(web, "title", "") or ""}
    if not sources or not supports:
        return text, sources
    raw = (text or "").encode("utf-8")
    inserts = []
    for sup in supports:
        seg = getattr(sup, "segment", None)
        end = getattr(seg, "end_index", None) if seg else None
        ids = [f"{prefix}{i + 1}" for i in (getattr(sup, "grounding_chunk_indices", None) or [])
               if f"{prefix}{i + 1}" in sources]
        if end is not None and ids and 0 < end <= len(raw):
            inserts.append((end, " [" + ",".join(dict.fromkeys(ids)) + "]"))
    for end, marker in sorted(inserts, key=lambda x: x[0], reverse=True):
        raw = raw[:end] + marker.encode("utf-8") + raw[end:]
    return raw.decode("utf-8", errors="ignore"), sources


def search_ran(gm) -> bool:
    """True only if Google confirms it actually searched for this response."""
    return bool(gm and (getattr(gm, "web_search_queries", None) or getattr(gm, "grounding_chunks", None)))


_MUST_SEARCH = ("\n\nYou MUST use Google Search to answer this. Do not answer from memory: "
                "every item has to come from a page you found in search.")


def _grounded_text(client, model: str, prompt: str, prefix: str, attempts: int = 2) -> tuple:
    """
    Grounded call → (text with [prefixN] source markers, {id: {url, title}}, attempts used).

    Even with the Search tool attached, the model sometimes answers from
    memory and says nothing: a diagnostic on 2 clients (2026-12-24) found 2 of
    4 calls ran no search at all, finished normally, and returned plausible
    text — one with 22 made-up URLs (the 404s), one with ~9,000 characters
    of "news" and no sources. So a call only counts when the response's
    grounding metadata shows a search ran; otherwise retry once with an
    explicit instruction, and if it still didn't search, return EMPTY text —
    never feed memory-written research into topics.
    """
    from google.genai import types as gt
    for attempt in range(1, attempts + 1):
        resp = client.models.generate_content(
            model=model, contents=prompt if attempt == 1 else prompt + _MUST_SEARCH,
            config=gt.GenerateContentConfig(tools=[gt.Tool(google_search=gt.GoogleSearch())]),
        )
        cand = resp.candidates[0] if resp.candidates else None
        gm = getattr(cand, "grounding_metadata", None) if cand else None
        raw = (resp.text or "") if resp.candidates else ""
        if raw.strip() and search_ran(gm):
            # Mark the untrimmed text: strip() would shift Google's byte offsets.
            marked, sources = cite_grounded_text(raw, gm, prefix)
            return marked.strip(), sources, attempt
        logger.warning("topic_engine: %s research call ran no search (attempt %d/%d)%s",
                       prefix, attempt, attempts, "" if attempt < attempts else " — discarding it")
    return "", {}, attempts


def _parse_date(value: str):
    value = (value or "").strip()[:10]
    try:
        return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def cosine(a: list, b: list) -> float:
    if not a or not b:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "for", "on", "with", "how", "why",
         "what", "is", "are", "your", "you", "it", "its", "this", "that", "vs", "new", "from",
         "by", "at", "as", "be", "can", "do", "does", "will", "should", "about", "into"}


def _tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in _STOP and len(w) > 2}


def keyword_overlap(a: str, b: str) -> float:
    """Jaccard overlap of content words — the fallback repeat check."""
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def topic_text(t: dict) -> str:
    return f"{t.get('title', '')} — {t.get('based_on', '')}".strip(" —")


def embed_texts(client, texts: list) -> list | None:
    """Embeddings (256 dims, rounded) for `texts`, batched; None on any failure."""
    from google.genai import types as gt
    if not texts:
        return []
    out: list = []
    try:
        for i in range(0, len(texts), 100):
            resp = client.models.embed_content(
                model=EMBED_MODEL, contents=texts[i:i + 100],
                config=gt.EmbedContentConfig(output_dimensionality=EMBED_DIMS,
                                             task_type="SEMANTIC_SIMILARITY"),
            )
            out += [[round(v, 5) for v in e.values] for e in resp.embeddings]
        return out
    except Exception as exc:
        logger.warning("topic_engine: embedding failed, using keyword overlap instead: %s", exc)
        return None


# ── 1. audience brief ─────────────────────────────────────────────────────────

def brief_inputs_hash(business_name: str, niche_summary: str, niche_profile, audience_profile,
                      custom_topics) -> str:
    """Fingerprint of the profile fields the brief is built from."""
    payload = json.dumps([business_name or "", niche_summary or "", niche_profile or {},
                          audience_profile or {}, sorted(custom_topics or [])],
                         sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def brief_needs_rebuild(brief: dict | None, inputs_hash: str, built_at: str | None,
                        now: datetime | None = None) -> bool:
    """
    Rebuild when there is none, when the client's profile changed (hash of
    its inputs, not updated_at — the scheduler bumps updated_at every run),
    or when it is older than BRIEF_MAX_AGE_DAYS.
    """
    if not brief or not brief.get("top_questions"):
        return True
    if brief.get("inputs_hash") != inputs_hash:
        return True
    now = now or datetime.now(timezone.utc)
    try:
        built = datetime.fromisoformat(built_at) if built_at else None
    except ValueError:
        built = None
    return built is None or now - built > timedelta(days=BRIEF_MAX_AGE_DAYS)


def normalize_mix(mix) -> dict:
    """Clamp a type mix to valid types, news <= 3, questions >= 3, total 10."""
    clean = {}
    if isinstance(mix, dict):
        for k, v in mix.items():
            if k in TOPIC_TYPES:
                try:
                    clean[k] = max(0, int(v))
                except (TypeError, ValueError):
                    pass
    if sum(clean.values()) == 0:
        clean = dict(DEFAULT_MIX)
    clean["news"] = min(clean.get("news", 0), MAX_NEWS)
    clean["audience_question"] = max(clean.get("audience_question", 0), MIN_AUDIENCE_Q)
    total = sum(clean.values())
    while total > POOL_SIZE:   # trim the largest non-fixed slot first
        flexible = [k for k in clean if k not in ("news",) and
                    not (k == "audience_question" and clean[k] <= MIN_AUDIENCE_Q) and clean[k] > 0]
        k = max(flexible, key=lambda x: clean[x])
        clean[k] -= 1
        total -= 1
    fill = ["how_to", "comparison", "mythbust", "explainer", "audience_question"]
    i = 0
    while total < POOL_SIZE:
        k = fill[i % len(fill)]
        clean[k] = clean.get(k, 0) + 1
        total += 1
        i += 1
    return {k: v for k, v in clean.items() if v > 0}


def build_audience_brief(api_key: str, gemini_model: str, business_name: str, website_text: str,
                         niche_profile=None, audience_profile=None, custom_topics=None) -> dict:
    """One tool-free call that writes the client's audience brief. Raises on failure."""
    client = _client(api_key)
    prompt = f"""You are a content strategist. Write a short audience brief for {business_name}.

What their website says (may be messy scraped text):
{(website_text or '')[:3000]}

Earlier niche analysis: {json.dumps(niche_profile or {}, default=str)[:1500]}
Earlier audience analysis: {json.dumps(audience_profile or {}, default=str)[:1500]}
Topics the client explicitly asked to cover: {", ".join(custom_topics or []) or "none"}

Return ONLY JSON:
{{
  "audience": "who actually reads this business's content, in one sentence",
  "top_questions": ["8 real questions this audience asks, in their own words"],
  "problems": ["5 concrete problems or decisions they face"],
  "themes": ["5-8 subject areas this business should be known for, including every client-requested topic"],
  "avoid": ["words, jargon or angles to avoid — e.g. the business's own internal product names"],
  "mix": {{"news": 3, "audience_question": 3, "how_to": 1, "comparison": 1, "mythbust": 1, "explainer": 1}}
}}
"mix" is how many of 10 topics should be each type ({", ".join(TOPIC_TYPES)}); at most 3 news.
Adjust it to this audience — e.g. a local service business needs fewer news topics."""
    raw = _json_call(client, gemini_model, prompt, {})
    if not isinstance(raw, dict) or not raw.get("top_questions"):
        raise ValueError("audience brief came back empty")
    brief = {
        "audience":      str(raw.get("audience", ""))[:300],
        "top_questions": [str(q)[:200] for q in raw.get("top_questions", [])][:10],
        "problems":      [str(p)[:200] for p in raw.get("problems", [])][:8],
        "themes":        [str(t)[:120] for t in raw.get("themes", [])][:10],
        "avoid":         [str(a)[:120] for a in raw.get("avoid", [])][:10],
        "mix":           normalize_mix(raw.get("mix")),
    }
    for t in custom_topics or []:      # client-requested topics are never dropped
        if t and t not in brief["themes"]:
            brief["themes"].append(t)
    return clean_brief(brief)


def clean_brief(brief: dict | None) -> dict:
    """
    The brief with repeated list entries removed, comparing without case,
    spacing or punctuation. The model often copies the client's saved custom
    topics back into `themes` in another case ('AI Automation' and
    'AI AUTOMATION'), and those repeats crowded real themes out of the
    6-theme research prompt and the Change-focus options. Pure and
    idempotent, so it is applied both when a brief is built and when a
    stored one is read — stored rows are never rewritten for it.
    """
    from topic_picker import dedupe_texts
    if not isinstance(brief, dict):
        return brief or {}
    out = dict(brief)
    for key in ("top_questions", "problems", "themes", "avoid"):
        if isinstance(out.get(key), list):
            out[key] = dedupe_texts(out[key])
    return out


# ── 2-3. research and candidates ──────────────────────────────────────────────

def _avoid_block(history: list, protected: set | None = None) -> str:
    from ai_research_service import _extract_entities
    stories, titles = [], []
    for h in history:
        s = (h.get("based_on") or "").strip()
        if s and s not in stories:
            stories.append(s)
        if h.get("title"):
            titles.append(h["title"])
    lines = []
    if stories:
        lines.append("Stories/concepts already covered for this client — do NOT reuse them, even reworded:")
        lines += [f"  - {s}" for s in stories[:40]]
    if titles:
        lines.append("Titles already used — never repeat or closely paraphrase:")
        lines += [f"  - {t}" for t in titles[:40]]
    entities = _extract_entities([f"{h.get('title', '')} {h.get('based_on', '')}" for h in history],
                                 protected=protected)
    if entities:
        lines.append("Companies/organisations already written about a lot — prefer stories about someone else: "
                     + ", ".join(entities[:12]))
    picked = [h for h in history if h.get("selected")]
    if picked:
        lines.append("Topics this client actually picked before (aim for this kind of angle, new stories):")
        lines += [f"  - [{p.get('topic_type', '')}] {p.get('title', '')}" for p in picked[:8]]
    return ("\n" + "\n".join(lines)) if lines else ""


_MARKER_RE = re.compile(r"\s?\[((?:[NEC]\d+)(?:,\s*[NEC]\d+)*)\]")


def marker_segments(text: str) -> dict:
    """
    {"N3": "the sentences Google said page N3 supports", ...}, read back from
    the inline markers cite_grounded_text inserted. Each marker's segment is
    the text since the previous marker, limited to its last two lines so a
    long unmarked stretch isn't credited to the next source.
    """
    out, prev = {}, 0
    for m in _MARKER_RE.finditer(text or ""):
        seg = (text[prev:m.start()]).strip()
        lines = [ln for ln in seg.splitlines() if ln.strip()]
        seg = "\n".join(lines[-2:])
        for sid in m.group(1).split(","):
            sid = sid.strip()
            out[sid] = (out.get(sid, "") + "\n" + seg).strip()
        prev = m.end()
    return out


def build_client_context(pages: list, profile_text: str) -> list:
    """
    The client's own material as numbered sources for the fallback:
    website page text cut into ~1,200-char chunks (C1, C2, ... each linked
    to its page), then one chunk from the saved profile (no link). Total is
    capped at CONTEXT_MAX_CHARS. `pages` are {url, title, text} from
    evidence_service._fetch_page (SSRF-guarded, 12,000 chars max per page).
    """
    items, used = [], 0
    for page in pages or []:
        text = " ".join((page.get("text") or "").split())
        for start in range(0, len(text), CONTEXT_CHUNK_CHARS):
            chunk = text[start:start + CONTEXT_CHUNK_CHARS]
            if len(chunk) < 200 or used + len(chunk) > CONTEXT_MAX_CHARS - 1500:
                break
            items.append({"id": f"C{len(items) + 1}", "text": chunk, "url": page.get("url", ""),
                          "title": page.get("title", "")})
            used += len(chunk)
    profile_text = " ".join((profile_text or "").split())[:1500]
    if len(profile_text) >= 80:
        items.append({"id": f"C{len(items) + 1}", "text": profile_text, "url": "", "title": "client profile"})
    return items


def context_block(context: list) -> str:
    return "\n".join(f"{c['text']} [{c['id']}]" for c in context or [])


def weak_search(research_out: dict) -> bool:
    """True if a search call was discarded or too few real pages came back."""
    searched = research_out.get("searched", {})
    return (not all(searched.values())) or len(research_out.get("cited", {})) < MIN_SEARCH_PAGES


def research(client, model: str, business_name: str, brief: dict, history: list,
             focus: str = "") -> dict:
    """The two grounded research calls, in parallel → {news, evergreen, urls}."""
    # Short, search-shaped prompts on purpose: measured 2026-12-28 on Swareach,
    # these ran Google Search on 5 of 6 calls (17-23 pages each) where the
    # long prompts with audience notes + avoid lists ran it on ~5 of 14. The
    # avoid list and the audience framing live in generate_candidates instead.
    themes = ", ".join(brief.get("themes", [])[:6]) or business_name
    questions = "\n".join(f"  - {q}" for q in brief.get("top_questions", [])[:6])
    focus_line = f"\nStay within this focus: {focus}." if focus else ""
    news_prompt = f"""Search for real news from the last 14 days about: {themes}.{focus_line}
List up to 20 stories you found. For each: headline | date (YYYY-MM-DD) | publication | any key figure
exactly as reported. Plain numbered list, no JSON."""
    evergreen_prompt = f"""Search the web for real pages that help answer these questions:
{questions or "  - " + themes}{focus_line}
List up to 20 findings. For each: which question | what the page shows (a named company, tool, study or
case) | site | any key figure exactly as stated. Plain numbered list, no JSON."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_news = pool.submit(_grounded_text, client, model, news_prompt, "N")
        f_ever = pool.submit(_grounded_text, client, model, evergreen_prompt, "E")
        news_text, news_src, news_tries = f_news.result()
        ever_text, ever_src, ever_tries = f_ever.result()
    # No raise here: when neither call searched, build_topic_pool decides
    # (the client's own context may still give a few topics, never memory).
    cited = {**news_src, **ever_src}
    # Model-typed URLs: used only as a fallback when grounding metadata is
    # missing, and even then the light check opens every one.
    urls = {u.rstrip(".,;:") for text in (news_text, ever_text) for u in _URL_RE.findall(text or "")}
    return {"news": news_text, "evergreen": ever_text, "urls": urls, "cited": cited,
            "searched": {"news": bool(news_text), "evergreen": bool(ever_text)},
            "attempts": {"news": news_tries, "evergreen": ever_tries}}


def generate_candidates(client, model: str, business_name: str, brief: dict, mix: dict,
                        research_out: dict, history: list, focus: str = "",
                        context: list | None = None) -> list:
    """One tool-free call → ~20 candidates, each tied to the research (and,
    when search was weak, up to 6 tied to the client's own context)."""
    wanted = {k: (v * 2 if k in ("news", "audience_question") else max(2, v * 2)) for k, v in mix.items()}
    wanted_lines = "\n".join(f"  - {k}: {n}" for k, n in wanted.items())
    ctx_section, ctx_rules = "", ""
    if context:
        ctx_section = (
            "\n\n=== CLIENT CONTEXT (the business's own website and profile) ===\n"
            + context_block(context)
        )
        ctx_rules = (
            "\n  - Web research above is thin, so you may ALSO write up to 6 candidates from CLIENT CONTEXT,"
            " cited with its C markers. These must be one of: " + ", ".join(CONTEXT_TYPES) + " — never"
            " news, predictions or comparisons. Use the context only to understand the audience's"
            " problems and the business's area of expertise: each topic must be useful to a reader on"
            f" its own, NOT about {business_name}, its products or its results, and must not name the"
            " business or its products. Any figure must appear in the context. Never add facts from memory."
        )
    focus_line = f"\nClient's focus for this run: {focus}. Every candidate must fit it.\n" if focus else ""
    prompt = f"""Research gathered for {business_name} (audience: {brief.get('audience', '')}):

=== NEWS ===
{research_out.get('news', '')}

=== EVERGREEN FINDINGS ===
{research_out.get('evergreen', '')}{ctx_section}

Questions this audience asks: {"; ".join(brief.get('top_questions', []))}
Avoid: {", ".join(brief.get('avoid', [])) or "nothing specific"}{focus_line}{_avoid_block(history, set(brief.get('themes', [])))}

Write blog topic CANDIDATES from this research, about this many of each type:
{wanted_lines}

Types:
  - news: one specific story from NEWS, framed as what it means for this audience.
  - audience_question: answers one of the audience's questions above, anchored to a finding.
  - how_to / comparison / mythbust / explainer / prediction / popular_topic: practical or
    stance-taking pieces, each anchored to a concrete finding (named company, tool, study, incident).

Rules:
  - Every candidate must come from the research above — never from memory.
  - "source_ids": the bracketed source markers (like N3 or E12) that appear right after the
    sentences this candidate is based on, most relevant first. Only markers that appear above.
  - "source_url": only if the research has NO bracketed markers at all — the URL listed for that
    story, copied exactly; otherwise empty. Never write a URL that is not in the research.
  - A title may state a figure (number, %, money) ONLY if that exact figure is in the sentences of
    the sources it cites. Most titles should have NO numbers: use a figure only when it is the story
    itself; otherwise make it specific with the named company, product, rule or problem.
  - Types must be honest: a comparison names two or more real options side by side ("X vs Y"); a
    mythbust states the belief it corrects. If the research has no real head-to-head, write fewer
    comparisons — never force one.
  - Plain, everyday language. Not the business's own product names. Titles under 70 characters.
  - "label": a 2-4 word version of the title for a WhatsApp list row, max 24 characters.
  - "fit": 1-5, how directly this helps THIS audience (5 = they would definitely click).
  - Candidates must be clearly different from each other.{ctx_rules}

Return ONLY JSON:
{{"candidates": [{{"title": "", "label": "", "description": "one sentence, max 72 characters",
  "topic_type": "", "based_on": "the story or finding it comes from",
  "audience_question": "the audience question it answers, or empty",
  "event_date": "YYYY-MM-DD for news, else empty", "source": "publication",
  "source_ids": ["N3"], "source_url": "", "fit": 4}}]}}"""
    raw = _json_call(client, model, prompt, {"candidates": []})
    cands = raw.get("candidates", []) if isinstance(raw, dict) else []
    out = []
    for c in cands:
        if not isinstance(c, dict) or not c.get("title"):
            continue
        ttype = c.get("topic_type") if c.get("topic_type") in TOPIC_TYPES else "explainer"
        try:
            fit = min(5, max(1, int(c.get("fit", 3))))
        except (TypeError, ValueError):
            fit = 3
        out.append({
            "title":             str(c["title"]).strip()[:90],
            "label":             str(c.get("label", "")).strip()[:40],
            "description":       str(c.get("description", "")).strip()[:160],
            "topic_type":        ttype,
            "category":          _CATEGORY.get(ttype, "Explainer"),
            "based_on":          str(c.get("based_on", "")).strip()[:400],
            "audience_question": str(c.get("audience_question", "")).strip()[:200],
            "event_date":        str(c.get("event_date", "")).strip()[:10] if ttype == "news" else "",
            "source":            str(c.get("source", "")).strip()[:120],
            "source_url":        str(c.get("source_url", "")).strip().rstrip(".,;:"),
            "source_ids":        [str(x).strip().strip("[]") for x in (c.get("source_ids") or [])
                                  if isinstance(x, (str, int))][:4],
            "fit":               fit,
        })
    return out


# ── 4. first (light) check ────────────────────────────────────────────────────

def _rewrite_figure_titles(client, model: str, cands: list, research_text: str,
                           evidence_for=None) -> None:
    """Rewrite (or drop) titles whose figures aren't backed. `evidence_for(c)`
    gives the text a candidate's figures must appear in — its own cited
    sources' sentences — falling back to the whole research text."""
    from evidence_service import unsupported_numbers
    ev = evidence_for or (lambda c: research_text)
    bad = [(i, c["title"]) for i, c in enumerate(cands) if unsupported_numbers(c["title"], ev(c))]
    if not bad:
        return
    listing = "\n".join(f"{i}: {t}" for i, t in bad)
    prompt = f"""These blog titles state figures that are not in the research. Rewrite each WITHOUT any
number, percentage or money amount — same subject, specific through the named company, product, rule
or problem instead. Under 70 characters.

{listing}

Return ONLY JSON: {{"titles": {{"<number>": "<new title>"}}}}"""
    try:
        new = (_json_call(client, model, prompt, {"titles": {}}) or {}).get("titles", {}) or {}
    except Exception as exc:
        logger.warning("topic_engine: title rewrite failed: %s", exc)
        new = {}
    for i, _old in bad:
        t = str(new.get(str(i), "")).strip()
        if t and not unsupported_numbers(t, ev(cands[i])):
            cands[i]["title"] = t[:90]
        else:
            cands[i]["_drop"] = "title states an unchecked figure"


def _brand_terms(business_name: str, avoid: list | None) -> set:
    """Words that mark a topic as being about the client itself: the brand
    part of the business name ("Swareach" from "Swareach — AI calling...")
    plus short literal terms from the brief's avoid list (product names)."""
    terms = set()
    brand = re.split(r"\s[—–\-|:]\s|[,(]", business_name or "")[0]
    for w in re.findall(r"[A-Za-z0-9]+", brand):
        if len(w) >= 4 and w.lower() not in _STOP:
            terms.add(w.lower())
    for a in avoid or []:
        a = (a or "").strip()
        if a and len(a.split()) <= 3 and len(a) >= 4:
            terms.add(a.lower())
    return terms


def light_check(client, model: str, cands: list, research_out: dict,
                now: datetime | None = None, context: list | None = None,
                business_name: str = "", avoid: list | None = None) -> tuple:
    """
    First pass (no page reading). Returns (kept, dropped) — dropped carries
    a `_drop` reason for the verification report.

    Candidates citing only CLIENT CONTEXT (C markers) are marked
    origin="client_context" and must also: be an evergreen type, not name the
    business/its products, and either link to a live page of the client's
    site or (profile-only source) state no figures at all.
    """
    from evidence_service import check_links, significant_numbers
    now = now or datetime.now(timezone.utc)
    ctx_map = {c["id"]: c for c in context or []}
    ctx_text = "\n".join(c["text"] for c in context or [])
    research_text = f"{research_out.get('news', '')}\n{research_out.get('evergreen', '')}\n{ctx_text}"
    pool_urls = research_out.get("urls", set())
    brand = _brand_terms(business_name, avoid)

    cited = research_out.get("cited", {})
    for c in cands:
        # Links from the search's own page list (by marker) come first; a
        # model-typed URL is used only if the research has no markers.
        urls = [cited[i]["url"] for i in c.get("source_ids", []) if i in cited]
        if not urls and c["source_url"] and c["source_url"] in pool_urls:
            urls = [c["source_url"]]
        ctx_ids = [i for i in c.get("source_ids", []) if i in ctx_map]
        if not urls and ctx_ids:
            c["origin"] = "client_context"
            urls = list(dict.fromkeys(ctx_map[i]["url"] for i in ctx_ids if ctx_map[i]["url"]))
            title_l = c["title"].lower()
            if c["topic_type"] not in CONTEXT_TYPES:
                c["_drop"] = f"client-context topic must be evergreen, not {c['topic_type']}"
            elif any(re.search(rf"\b{re.escape(b)}\b", title_l) for b in brand):
                c["_drop"] = "client-context topic names the business or its products"
            elif not urls and significant_numbers(c["title"]):
                c["_drop"] = "profile-only topic states a figure"
        else:
            c["origin"] = "web"
        c["_urls"] = urls[:3]
        if "_drop" in c:
            continue
        if c["topic_type"] == "news":
            d = _parse_date(c["event_date"])
            if d and now - d > timedelta(days=NEWS_MAX_AGE_DAYS):
                c["_drop"] = f"news older than {NEWS_MAX_AGE_DAYS} days ({c['event_date']})"
            elif d and d - now > timedelta(days=2):
                c["_drop"] = f"news dated in the future ({c['event_date']})"

    links = check_links([u for c in cands if "_drop" not in c for u in c["_urls"]])
    for c in cands:
        if "_drop" in c:
            continue
        if not c["_urls"] and c.get("origin") == "client_context":
            c["sources"] = []        # profile-only: allowed, figure-free (checked above)
            continue
        if not c["_urls"]:
            c["_drop"] = "no source link from the research"
            continue
        live = [(u, links.get(u, (False, u, "not checked"))) for u in c["_urls"]]
        ok = [(u, res) for u, res in live if res[0]]
        if not ok:
            u, (_, _, why) = live[0]
            c["_drop"] = f"source link does not answer ({why}): {u[:120]}"
            continue
        c["sources"] = [{"url": res[1], "title": c.get("source", "")} for _, res in ok[:2]]

    # A title's figure must be in the sentences ITS sources back, not just
    # anywhere in the research (a "40%" from one story can't title another).
    segs = marker_segments(f"{research_out.get('news', '')}\n{research_out.get('evergreen', '')}")
    segs.update({cid: c["text"] for cid, c in ctx_map.items()})

    def evidence_for(c):
        own = [segs[i] for i in c.get("source_ids", []) if i in segs]
        return "\n".join(own) if own else research_text

    _rewrite_figure_titles(client, model, [c for c in cands if "_drop" not in c], research_text,
                           evidence_for)
    kept = [c for c in cands if "_drop" not in c]
    dropped = [c for c in cands if "_drop" in c]
    return kept, dropped


# ── 5. 90-day repeat check ────────────────────────────────────────────────────

def repeat_check(client, cands: list, history: list, threshold: float = SIM_THRESHOLD) -> tuple:
    """
    Drop candidates too similar to anything shown in the last 90 days.
    Fills c["embedding"] (needed for selection). Returns (kept, dropped, method).
    """
    cand_vecs = embed_texts(client, [topic_text(c) for c in cands])
    if cand_vecs is None:
        for c in cands:
            c["embedding"] = None
            for h in history:
                if keyword_overlap(topic_text(c), topic_text(h)) >= 0.5:
                    c["_drop"] = f"repeats a recent topic: {h.get('title', '')[:80]}"
                    break
        return ([c for c in cands if "_drop" not in c], [c for c in cands if "_drop" in c], "keywords")

    for c, v in zip(cands, cand_vecs):
        c["embedding"] = v
    missing = [h for h in history if not h.get("embedding")]
    if missing:
        vecs = embed_texts(client, [topic_text(h) for h in missing]) or []
        for h, v in zip(missing, vecs):
            h["embedding"] = v
    for c in cands:
        best, best_h = 0.0, None
        for h in history:
            s = cosine(c["embedding"], h.get("embedding"))
            if s > best:
                best, best_h = s, h
        c["_max_history_sim"] = round(best, 3)
        if best >= threshold:
            c["_drop"] = f"repeats a recent topic ({best:.2f}): {best_h.get('title', '')[:80]}"
    return ([c for c in cands if "_drop" not in c], [c for c in cands if "_drop" in c], "embeddings")


# ── 6. selection ──────────────────────────────────────────────────────────────

def _score(c: dict, now: datetime) -> float:
    s = c.get("fit", 3) / 5.0
    if c.get("sources"):
        s += 0.15
    if c["topic_type"] == "news":
        d = _parse_date(c.get("event_date", ""))
        if d is None:
            s -= 0.1
        elif now - d <= timedelta(days=7):
            s += 0.1
    return s


def _similar(a: dict, b: dict) -> float:
    if a.get("embedding") and b.get("embedding"):
        return cosine(a["embedding"], b["embedding"])
    return keyword_overlap(topic_text(a), topic_text(b))


def _norm_q(q: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (q or "").lower()))


def _redundancy(sim: float, uses_embeddings: bool) -> float:
    """
    0..1 penalty for MMR. Raw cosine sits at 0.80-0.90 for almost any two
    topics in one niche, so subtracting it directly barely separates them;
    rescaling the 0.80-1.0 band to 0-1 makes "close" actually cost something.
    Keyword overlap is already 0..1.
    """
    if not uses_embeddings:
        return sim
    return min(1.0, max(0.0, (sim - SIM_FLOOR) / (1.0 - SIM_FLOOR)))


_COMPARISON_RE = re.compile(r"\b(?:vs\.?|versus|compared?|comparing|comparison)\b", re.I)
_EITHER_OR_RE  = re.compile(r"\b\w+\s+or\s+\w+\b.*[?:]|[?:].*\b\w+\s+or\s+\w+\b", re.I)
_MYTH_RE = re.compile(r"\b(?:myths?|really|truth|wrong|isn'?t|aren'?t|doesn'?t|don'?t|not|never|"
                      r"misconceptions?|debunk\w*|overrated|actually|lie|lies)\b|[’']t\b", re.I)


def validate_types(cands: list, top_questions: list | None = None) -> list:
    """
    Make each topic's type match its title, before selection fills the mix:
      comparison        → needs "vs / versus / compared" or an either-or question
      mythbust          → needs a myth/contradiction word ("myth", "really", "isn't"...)
      audience_question → needs a real link to one of the brief's questions
    A mismatch is relabelled "explainer" (never dropped). Returns
    [{"title", "from"}] for the report.
    """
    qs = [q for q in (top_questions or []) if q]
    retyped = []
    for c in cands:
        t, title = c["topic_type"], c["title"]
        ok = True
        if t == "comparison":
            ok = bool(_COMPARISON_RE.search(title) or _EITHER_OR_RE.search(title))
        elif t == "mythbust":
            ok = bool(_MYTH_RE.search(title))
        elif t == "audience_question":
            aq = c.get("audience_question", "")
            ok = bool(aq) and (not qs or any(_norm_q(aq) == _norm_q(q) or keyword_overlap(aq, q) >= 0.4
                                             for q in qs))
        if not ok:
            retyped.append({"title": title, "from": t})
            c["topic_type"] = "explainer"
            c["category"] = _CATEGORY.get("explainer", "Explainer")
    return retyped


def select_pool(cands: list, mix: dict, size: int = POOL_SIZE, threshold: float = POOL_SIM_THRESHOLD,
                now: datetime | None = None, lam: float = 0.6) -> list:
    """
    MMR selection that fills the type mix. Pass 1 respects the mix exactly;
    pass 2 fills any shortfall from other types (news stays capped at 3).
    Never picks two candidates more similar than `threshold`, nor two that
    answer the same audience question. Then orders the
    result into page 1 (best 5, at most 2 of any type) and page 2.
    """
    from evidence_service import significant_numbers
    now = now or datetime.now(timezone.utc)
    for c in cands:
        c["_score"] = _score(c, now)
        c["_fig"] = bool(significant_numbers(c["title"]))
    chosen: list = []
    counts: dict = {}
    fig_cap = [MAX_FIGURE_TITLES]          # list so pick() sees the relaxation

    def pick(allowed) -> bool:
        best, best_val = None, -1e9
        for c in cands:
            if c in chosen or not allowed(c):
                continue
            if c.get("origin") == "client_context" and sum(
                    1 for s in chosen if s.get("origin") == "client_context") >= MAX_CONTEXT_TOPICS:
                continue
            if c["_fig"] and fig_cap[0] is not None and sum(1 for s in chosen if s["_fig"]) >= fig_cap[0]:
                continue
            q = _norm_q(c.get("audience_question", ""))
            if q and q in {_norm_q(s.get("audience_question", "")) for s in chosen}:
                continue
            sim = max((_similar(c, s) for s in chosen), default=0.0)
            emb = bool(c.get("embedding"))
            if sim >= (threshold if emb else 0.5):
                continue
            val = lam * c["_score"] - (1 - lam) * _redundancy(sim, emb)
            if val > best_val:
                best, best_val = c, val
        if best is None:
            return False
        chosen.append(best)
        counts[best["topic_type"]] = counts.get(best["topic_type"], 0) + 1
        return True

    while len(chosen) < size and pick(lambda c: counts.get(c["topic_type"], 0) < mix.get(c["topic_type"], 0)):
        pass
    news_ok = lambda c: c["topic_type"] != "news" or counts.get("news", 0) < MAX_NEWS  # noqa: E731
    while len(chosen) < size and pick(news_ok):
        pass
    if len(chosen) < size:
        # Soft cap: a full list beats a figure-free one. Logged in the report.
        fig_cap[0] = None
        while len(chosen) < size and pick(news_ok):
            pass

    # Page 1: the strongest five with a spread of types and at most one
    # figure title; each rule is relaxed in turn only if page 1 can't fill.
    page1, per_type = [], {}
    ranked = sorted(chosen, key=lambda x: -x["_score"])

    def figs_on_p1():
        return sum(1 for x in page1 if x["_fig"])

    for c in ranked:
        if (len(page1) < PAGE_SIZE and per_type.get(c["topic_type"], 0) < 2
                and (not c["_fig"] or figs_on_p1() < MAX_FIGURE_PAGE1)):
            page1.append(c)
            per_type[c["topic_type"]] = per_type.get(c["topic_type"], 0) + 1
    for c in ranked:   # top up: drop the type spread first, keep the figure limit
        if len(page1) < PAGE_SIZE and c not in page1 and (not c["_fig"] or figs_on_p1() < MAX_FIGURE_PAGE1):
            page1.append(c)
    for c in ranked:   # last resort
        if len(page1) < PAGE_SIZE and c not in page1:
            page1.append(c)
    page2 = [c for c in sorted(chosen, key=lambda x: -x["_score"]) if c not in page1]
    return page1 + page2


class PoolTooSmall(ValueError):
    """Fewer than PAGE_SIZE topics survived; `.report` says what was dropped and why."""

    def __init__(self, message: str, report: dict):
        super().__init__(message)
        self.report = report


# ── orchestrator ──────────────────────────────────────────────────────────────

def _cut_label(text: str, limit: int = 24) -> str:
    """Cut a label at a word boundary (same idea as the picker's _short_label)."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut[limit // 2:]:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,:;-") + "…"


def build_topic_pool(api_key: str, gemini_model: str, business_name: str, brief: dict,
                     history: list, focus: str = "", now: datetime | None = None,
                     client_context=None) -> dict:
    """
    Run steps 2-6. Returns {batch_id, pool, report}; `pool` is up to 10
    topics in page order, each with id, label, sources, content_angle and
    embedding. Raises if fewer than 5 topics survive.

    client_context (from build_client_context) is used ONLY when web search
    was weak (weak_search): then up to MAX_CONTEXT_TOPICS evergreen topics
    may come from the client's own website/profile, under the same checks.
    What the model writes when it skipped search is never used.
    """
    import time
    from ai_research_service import _ANGLE_BY_TYPE
    now = now or datetime.now(timezone.utc)
    client = _client(api_key)
    mix = normalize_mix(brief.get("mix"))
    timing, t = {}, time.time()

    def lap(name):
        nonlocal t
        timing[name] = round(time.time() - t, 1)
        t = time.time()

    research_out = research(client, gemini_model, business_name, brief, history, focus)
    lap("research")
    ctx = None
    if client_context and weak_search(research_out):
        # Fetched lazily (a callable) so a run with good search costs nothing extra.
        try:
            ctx = client_context() if callable(client_context) else client_context
        except Exception as exc:
            logger.warning("topic_engine: client context unavailable: %s", exc)
            ctx = None
    use_ctx = bool(ctx)
    if not any(research_out["searched"].values()) and not use_ctx:
        raise ValueError("neither research call used Google Search and there is no client "
                         "context — not building topics from memory")
    cands = generate_candidates(client, gemini_model, business_name, brief, mix, research_out,
                                history, focus, context=ctx)
    n_cands = len(cands)
    lap("candidates")
    kept, dropped_light = light_check(client, gemini_model, cands, research_out, now, context=ctx,
                                      business_name=business_name, avoid=brief.get("avoid"))
    lap("light_check")
    kept, dropped_repeat, method = repeat_check(client, kept, history)
    lap("repeat_check")
    retyped = validate_types(kept, brief.get("top_questions"))
    pool = select_pool(kept, mix, now=now)
    n_fig = sum(1 for c in pool if c.get("_fig"))
    report = {
        "candidates":     n_cands,
        "dropped_light":  [{"title": c["title"], "why": c["_drop"]} for c in dropped_light],
        "dropped_repeat": [{"title": c["title"], "why": c["_drop"]} for c in dropped_repeat],
        "repeat_method":  method,
        # Whether Google returned per-sentence sources (grounding_supports):
        # pages listed, and how many markers made it into the research text.
        "grounding":      {
            "searched":        research_out.get("searched"),
            "attempts":        research_out.get("attempts"),
            "news_pages":      sum(1 for k in research_out.get("cited", {}) if k.startswith("N")),
            "evergreen_pages": sum(1 for k in research_out.get("cited", {}) if k.startswith("E")),
            "news_markers":    len(re.findall(r"\[N\d+", research_out.get("news", ""))),
            "evergreen_markers": len(re.findall(r"\[E\d+", research_out.get("evergreen", ""))),
            "candidates_citing_pages": sum(1 for c in cands if c.get("source_ids")),
        },
        "client_context": {
            "used":            use_ctx,
            "chunks":          len(ctx or []),
            "candidates":      sum(1 for c in cands if c.get("origin") == "client_context"),
            "in_pool":         sum(1 for c in pool if c.get("origin") == "client_context"),
        },
        "retyped":        retyped,
        "figure_titles":  {"pool": n_fig, "page1": sum(1 for c in pool[:PAGE_SIZE] if c.get("_fig")),
                           "cap_relaxed": n_fig > MAX_FIGURE_TITLES},
        "history_topics": len(history),
        "mix":            mix,
        "pool_types":     [c["topic_type"] for c in pool],
        "timing_s":       timing,
    }
    if len(pool) < PAGE_SIZE:
        # Keep the reasons: without them a short pool can't be diagnosed.
        logger.warning("topic_engine: only %d topics survived — %s", len(pool), json.dumps(report)[:3000])
        raise PoolTooSmall(f"only {len(pool)} topics survived the checks ({n_cands} candidates)", report)

    batch_id = uuid.uuid4().hex[:10]
    for i, t in enumerate(pool):
        t["id"] = f"{batch_id}-{i + 1}"
        t["label"] = _cut_label(t.get("label") or t["title"])
        builder = _ANGLE_BY_TYPE.get(t["topic_type"])
        if builder and t.get("based_on"):
            t["content_angle"] = builder(t)
        if t.get("origin") == "client_context":
            t["content_angle"] = (t.get("content_angle", "") + " Write it as genuinely useful advice "
                                  f"for the reader — not as promotion of {business_name}, and make no "
                                  "claims about its products or results.").strip()
        t.pop("source_url", None)
        t.pop("source_ids", None)
        for k in [k for k in t if k.startswith("_")]:
            t.pop(k)

    logger.info("topic_engine: batch %s — %d candidates → %d in pool (%s)",
                batch_id, n_cands, len(pool), json.dumps(report["pool_types"]))
    return {"batch_id": batch_id, "pool": pool, "report": report}


def shown_topics(pool: list, n: int = PAGE_SIZE) -> list:
    """The first page, without embeddings — what goes in workflows.topics."""
    return [{k: v for k, v in t.items() if k != "embedding"} for t in pool[:n]]
