"""
Topic Engine v2, Phase 3 — the two-page WhatsApp topic list and Change focus.

Pure logic only: no database, no Twilio, no model calls, so every rule here
is testable offline. whatsapp_workflow_routes.py does the sending and
main.py's webhook does the state transitions; both call into this module.

How topics are numbered
-----------------------
`workflows.topics` holds every topic SHOWN in the run, in the order shown,
and only ever grows: page 1 (5), then page 2 appended when the client asks
for more, then, after a Change focus, the new batch's pages appended after
those. So a topic's index in `topics` never changes once shown, and an old
tap still resolves to the topic it showed — the same property the
generate_and_send_blog lookup (topics[selected_index]) relies on.

`topic_batch_offset` is where the current batch starts in `topics`
(0, or the length of `topics` when a Change focus started a new batch), and
`topic_page` is the current batch's page (1 or 2). Row ids then map to an
absolute index:

    p1_t3  -> offset + 2         (page 1, row 3)
    p2_t3  -> offset + 5 + 2     (page 2, row 3: topic number 8)
    topic_3 -> 2                 (the pre-Phase-3 5-row list; a list of that
                                  kind can only have been sent before any
                                  focus reset, when offset is 0)

The webhook accepts every one of these regardless of TOPIC_PICKER_V2, so
lists already in people's chats keep working after a rollback.
"""
from __future__ import annotations

import re
from typing import Optional

PAGE_SIZE        = 5
MAX_FOCUS_RESETS = 1     # Change focus at most once per run (cost: one more ~85s engine run)
FOCUS_MAX_CHARS  = 120
ROW_TITLE_MAX    = 24    # WhatsApp list row name limit
ROW_DESC_MAX     = 72    # WhatsApp list row description limit
BODY_TITLE_MAX   = 110   # one numbered line in the list message body

MORE_WORDS   = {"MORE", "MORE TOPICS", "NEXT", "SHOW MORE"}
FOCUS_WORDS  = {"FOCUS", "CHANGE FOCUS", "NEW FOCUS"}
CANCEL_WORDS = {"CANCEL", "NO", "BACK", "KEEP", "KEEP CURRENT TOPICS"}

_ROW_RE    = re.compile(r"^p([12])_t([1-5])$")
_LEGACY_RE = re.compile(r"^topic_([1-5])$")
_FOCUS_ROW = re.compile(r"^f([1-3])$")


# ── text helpers (WhatsApp template variables must be one line, non-empty) ────

def one_line(value: str, limit: int = 0) -> str:
    text = " ".join((value or "").split())
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def short_label(title: str, limit: int = ROW_TITLE_MAX) -> str:
    """Cut to a row name at a word boundary where possible."""
    text = one_line(title)
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut[limit // 2:]:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,:;-") + "…"


# ── batches and pages ─────────────────────────────────────────────────────────

def batch_topics(pool: list, batch_id: str) -> list:
    """The current batch's topics from topic_pool (which keeps every batch
    of the run, so the repeat check still finds their embeddings)."""
    prefix = f"{batch_id}-"
    items = [t for t in (pool or []) if isinstance(t, dict) and str(t.get("id", "")).startswith(prefix)]
    return items if batch_id else list(pool or [])


def page_slice(pool: list, batch_id: str, page: int) -> list:
    """Topics for page 1 or 2 of the current batch, embeddings stripped."""
    items = batch_topics(pool, batch_id)[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
    return [{k: v for k, v in t.items() if k != "embedding"} for t in items]


def has_page2(wf: dict) -> bool:
    return bool(page_slice(wf.get("topic_pool") or [], wf.get("topic_batch_id", ""), 2))


# ── reading a reply ───────────────────────────────────────────────────────────

def parse_selection_reply(payload: str, text: str, wf: dict) -> tuple:
    """
    What a reply in `waiting_selection` means. Returns one of:
        ("pick", absolute_index)   ("more",)   ("focus",)   ("none",)
    An index is only returned if that topic has actually been shown.
    """
    topics = wf.get("topics") or []
    offset = int(wf.get("topic_batch_offset") or 0)
    page   = int(wf.get("topic_page") or 1)
    # A list tap's message text is the row id itself (seen in production:
    # Body "topic_3"), so fall back to it when ListId didn't come through.
    pid    = (payload or "").strip().lower() or one_line(text).lower()
    upper  = one_line(text).upper()

    def shown(idx: int) -> tuple:
        return ("pick", idx) if 0 <= idx < len(topics) else ("none",)

    # Tapped rows (exact ids).
    m = _ROW_RE.match(pid)
    if m:
        return shown(offset + (int(m.group(1)) - 1) * PAGE_SIZE + int(m.group(2)) - 1)
    m = _LEGACY_RE.match(pid)
    if m:
        return shown(int(m.group(1)) - 1)
    if pid == "p1_more":
        return ("more",) if page == 1 else ("none",)   # stale tap once page 2 is out
    if pid == "p2_focus":
        return ("focus",)

    # Typed replies.
    if upper in MORE_WORDS:
        return ("more",) if page == 1 else ("none",)
    if upper in FOCUS_WORDS:
        return ("focus",)
    if upper.isdigit():
        n = int(upper)
        if page == 1:
            if 1 <= n <= PAGE_SIZE:
                return shown(offset + n - 1)
            if n == PAGE_SIZE + 1:
                return ("more",)
        elif 1 <= n <= 2 * PAGE_SIZE:
            return shown(offset + n - 1)
        return ("none",)

    # A row tap that arrived as its visible text, or a typed title: match it
    # against everything shown, newest batch first.
    idx = match_title(text, topics, prefer_from=offset)
    return shown(idx) if idx is not None else ("none",)


def match_title(reply: str, topics: list, prefer_from: int = 0) -> Optional[int]:
    """Absolute index of the shown topic whose full title or row name the
    reply equals (case-insensitive); the current batch wins over older ones."""
    wanted = one_line(reply).lower()
    if not wanted:
        return None
    order = list(range(prefer_from, len(topics))) + list(range(0, min(prefer_from, len(topics))))
    for i in order:
        t = topics[i] if isinstance(topics[i], dict) else {}
        title = t.get("title", "")
        if wanted in (one_line(title).lower(), short_label(title).lower(),
                      one_line(t.get("label", "")).lower()):
            return i
    return None


def parse_focus_reply(payload: str, text: str, suggestions: list) -> tuple:
    """
    What a reply in `waiting_focus` means:
        ("cancel",)   ("focus", "<focus text>")   ("none",)
    Free text is taken as the focus (trimmed to FOCUS_MAX_CHARS).
    """
    pid   = (payload or "").strip().lower() or one_line(text).lower()
    upper = one_line(text).upper()
    if pid == "f_cancel" or upper in CANCEL_WORDS:
        return ("cancel",)
    m = _FOCUS_ROW.match(pid)
    if m:
        i = int(m.group(1)) - 1
        return ("focus", suggestions[i]["focus"]) if i < len(suggestions) else ("none",)
    if upper.isdigit() and 1 <= int(upper) <= len(suggestions):
        return ("focus", suggestions[int(upper) - 1]["focus"])
    focus = one_line(text, FOCUS_MAX_CHARS)
    if len(focus) < 3 or upper in FOCUS_WORDS or upper in MORE_WORDS:
        return ("none",)
    for s in suggestions:   # a suggestion's row name arriving as text
        if focus.lower() == s["label"].lower():
            return ("focus", s["focus"])
    return ("focus", focus)


# ── what gets sent ────────────────────────────────────────────────────────────

def picker_variables(business: str, page_topics: list) -> dict:
    """
    Variables for the P1 / P2 list templates (16):
      {{1}} business, {{2}}-{{6}} the numbered full titles in the message,
      {{7}}-{{11}} row names, {{12}}-{{16}} row descriptions.
    Every value is one line and non-empty (Twilio rejects blanks).
    """
    v = {"1": one_line(business, 60) or "your business"}
    for i in range(PAGE_SIZE):
        t = page_topics[i] if i < len(page_topics) else {}
        title = t.get("title", "") or f"Topic {i + 1}"
        v[str(2 + i)]  = one_line(title, BODY_TITLE_MAX)
        v[str(7 + i)]  = short_label(t.get("label") or title) or f"Topic {i + 1}"
        v[str(12 + i)] = one_line(t.get("description") or title, ROW_DESC_MAX) or f"Topic {i + 1}"
    return v


def numbered_text(page_topics: list, first_number: int, header: str, footer: str) -> str:
    """Plain-text fallback for a page (used when a template isn't set up or
    the page has fewer than 5 topics, which the 5-row templates can't show)."""
    lines = [f"{first_number + i}. {one_line(t.get('title', ''))}" for i, t in enumerate(page_topics)]
    return f"{header}\n\n" + "\n".join(lines) + f"\n\n{footer}"


def focus_suggestions(brief: dict, current_focus: str = "") -> list:
    """Up to 3 Change-focus options from the run's audience brief (its themes,
    then its audience problems) — no model call. [{label, description, focus}]"""
    seen, out = {current_focus.strip().lower()}, []
    for source in ((brief or {}).get("themes") or [], (brief or {}).get("problems") or []):
        for item in source:
            focus = one_line(str(item), FOCUS_MAX_CHARS)
            if not focus or focus.lower() in seen:
                continue
            seen.add(focus.lower())
            out.append({"label": short_label(focus), "description": one_line(focus, ROW_DESC_MAX),
                        "focus": focus})
            if len(out) == 3:
                return out
    return out


def focus_variables(business: str, suggestions: list) -> dict:
    """Variables for the focus list (7): {{1}} business, {{2}}-{{4}} row
    names, {{5}}-{{7}} row descriptions. Needs exactly 3 suggestions."""
    v = {"1": one_line(business, 60) or "your business"}
    for i in range(3):
        s = suggestions[i]
        v[str(2 + i)] = s["label"]
        v[str(5 + i)] = s["description"]
    return v


def focus_prompt_text(suggestions: list) -> str:
    """Plain-text version of the focus question."""
    lines = [f"{i + 1}. {s['focus']}" for i, s in enumerate(suggestions)]
    examples = ("\n\nFor example:\n" + "\n".join(lines) + "\n\nReply with a number, or") if lines else "\n\nReply with"
    return ("What should this week's topics focus on?" + examples
            + " your own focus in a few words. Reply CANCEL to keep your current topics.")
