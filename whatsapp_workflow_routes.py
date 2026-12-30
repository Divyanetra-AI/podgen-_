"""
WhatsApp Automation Pipeline — routes and helpers.

New endpoints (registered in main.py via create_router):
  POST /api/workflow/start        — begin URL→topics→blog→approval pipeline
  GET  /api/workflow/{workflow_id} — poll workflow status

Module-level helpers (also imported by main.py for webhook handling in Phase 4):
  _wa_send_free_form    — non-blocking Twilio REST POST (free-form message)
  _wa_send_template     — non-blocking Twilio REST POST (pre-approved template)
  _wa_poll_delivery     — background thread: check delivery SID after delay
  research_and_send_topics — background task: multi-agent Topic Research
                             (niche/audience profiling + live trend search),
                             then sends the WhatsApp consent-ping template
  generate_and_send_blog — background task: full blog + WhatsApp preview

Auth: routes use the verify_session Callable injected via create_router().
Twilio: direct HTTP POST to Twilio REST (requests + HTTPBasicAuth) — non-blocking,
        unlike the blocking poll in /api/notify/whatsapp which is kept as-is.
Gemini: calls ai_content_service.run_content_generation() — no prompt duplication.
DB: uses whatsapp_workflow_db CRUD helpers — separate workflows table.

Deliberately NOT using `from __future__ import annotations` here (unlike most
other modules in this codebase) — with it enabled, slowapi's rate-limit
decorator (see the @_public_content_limiter.limit(...) calls below) breaks
FastAPI's request-body binding on every endpoint it wraps. The decorator's
functools.wraps-based wrapper lives in slowapi's own module, so when
annotations are lazy strings, FastAPI's get_type_hints() resolves them
against slowapi's globals instead of this module's — WorkflowStartRequest/
BackgroundTasks/etc. aren't found there, resolution silently fails, and
FastAPI falls back to treating those parameters as required query params
(reproduced directly: POST /api/workflow/start returned 422 "req"/
"background_tasks" missing from query). Confirmed safe to remove — nothing
in this file relies on deferred/forward-reference type evaluation.
"""

import json
import logging
import os
import re
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from zoneinfo import ZoneInfo

import google.generativeai as genai
import openai_text_client as oa_client
import markdown as _markdown
import requests as _req
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel
from requests.auth import HTTPBasicAuth

from admin_utils import is_super_admin
from public_content_routes import GEN_RATE_LIMIT, _authenticated_rate_key
from public_content_routes import limiter as _public_content_limiter
import ad_accounts_db  # noqa: F401 — registers AdAccount with Base.metadata
from ad_accounts_db import db_get_ad_accounts
import ad_campaigns_db  # noqa: F401 — registers AdCampaign with Base.metadata
from ad_campaigns_db import db_create_ad_campaign, db_find_pending_by_phone
from ads_agent_service import propose_ad_campaign
from ai_content_service import run_content_generation
from ai_research_service import generate_domain_insight, suggest_simple_topics
from database import DB_AVAILABLE
from entity_image_service import extract_topic_entities, fetch_reference_images
from evidence_service import verify_topic_evidence
from topic_engine import (
    brief_inputs_hash,
    brief_needs_rebuild,
    build_audience_brief,
    build_client_context,
    build_topic_pool,
    clean_brief,
    shown_topics,
)
from media_storage import upload_audio, upload_image as media_upload_image
from podcast_generator import generate_audio, generate_podcast_script, script_to_speech_text
import published_content_db  # noqa: F401 — registers PublishedContent with Base.metadata
from published_content_db import db_list_published_content, db_upsert_published_content
from social_generator import generate_google_business_post, generate_social_post
from social_image_generator import generate_social_image
from twilio_utils import _normalize_wa
from web_utils import _clean_brand_name, _normalize_phone, _scrape_url
from whatsapp_workflow_db import (
    TERMINAL_STATUSES,
    wf_create,
    wf_find_active_by_phone,
    wf_get,
    wf_get_recent_by_phone,
    wf_get_recent_topic_history,
    wf_append_topic_batch,
    wf_claim_status,
    wf_get_topic_history_window,
    wf_list_by_clerk_user,
    wf_update,
)
import topic_picker as tp
from zernio_db import db_get_zernio_profile
from zernio_service import publish_to_linkedin as _zernio_publish
from zernio_service import upload_media

logger = logging.getLogger("contentai.wa_pipeline")

# ── Twilio config ─────────────────────────────────────────────────────────────
_TWILIO_SID   = os.getenv("TWILIO_ACCOUNT_SID", "")
_TWILIO_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
_TWILIO_FROM  = os.getenv("TWILIO_WHATSAPP_FROM", "")        # whatsapp:+NNNN

# ── Zernio config (LinkedIn company-page publishing) ──────────────────────────
_ZERNIO_API_KEY = os.getenv("ZERNIO_API_KEY", "")

# ── Provider split ─────────────────────────────────────────────────────────
# Topics, blog, and podcast (script + audio) run on Gemini — faster and, in
# side-by-side testing, comparable or better quality for those stages, plus
# topic research needs Gemini's native Search-grounding tool. Social posts,
# ad copy, and every generated image run on OpenAI — clearly better
# image/text-rendering quality in the same testing. Neither
# has a per-tenant BYO-key path (the old session/req api_key override was a
# Gemini-format key, meaningless against OpenAI, and was dropped everywhere
# these constants are used).
_GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
_GEMINI_MODEL   = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
_OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
_OPENAI_MODEL   = os.getenv("OPENAI_MODEL", "gpt-5.6-sol")


def _topic_engine_v2() -> bool:
    """
    Topic Engine v2 switch (TOPIC_ENGINE_V2, off by default). Read on every
    call rather than once at import, so turning it off in Render's env takes
    effect on the next run, with no redeploy. Off = the exact previous
    behaviour: same prompts, same citation lookup, no evidence check.
    """
    return os.getenv("TOPIC_ENGINE_V2", "").strip().lower() in ("1", "true", "yes", "on")


def _image_engine_v2() -> bool:
    """
    Image engine v2 switch (IMAGE_ENGINE_V2, off by default; read per run, so
    turning it off on Render takes effect on the next run). On: brand kit +
    verified references + code-stamped logo/name + brand-card fallback
    (image_engine.py). Off: the previous social_image_generator path, unchanged.
    """
    return os.getenv("IMAGE_ENGINE_V2", "").strip().lower() in ("1", "true", "yes", "on")


def _store_image(data: bytes, filename: str) -> str:
    """R2 first (durable), Zernio's presign as the fallback. "" if neither works."""
    url = media_upload_image(data, filename, "image/png") or ""
    if not url and _ZERNIO_API_KEY:
        url = upload_media(_ZERNIO_API_KEY, data, filename, "image/png") or ""
    return url


def _brand_logo_fetch(url: str):
    """Logo bytes — only from our own media store (logo URLs are ours), never an arbitrary host."""
    import requests as _rq
    base = urllib.parse.urlparse(os.getenv("MEDIA_S3_PUBLIC_BASE", ""))
    u = urllib.parse.urlparse(url or "")
    if not base.hostname or u.hostname != base.hostname or u.scheme != "https":
        return None
    r = _rq.get(url, timeout=8)
    return r.content if r.status_code == 200 and len(r.content) < 5_000_000 else None


_FONT_RESOLVER = None


def _fonts():
    global _FONT_RESOLVER
    if _FONT_RESOLVER is None:
        from brand_compositor import FontResolver
        _FONT_RESOLVER = FontResolver(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "brand", "fonts"))
    return _FONT_RESOLVER


def _image_kit_for(wf: dict, website: str) -> dict:
    """The effective brand kit for this run (admin demos: name only, never the admin's own kit)."""
    from brand_kit_service import effective_brand_kit
    if (wf.get("topic_run_context") or {}).get("is_demo") or not wf.get("clerk_user_id"):
        return effective_brand_kit({}, website)
    from business_profiles_db import db_get_business_profile
    profile = db_get_business_profile(wf["clerk_user_id"]) or {}
    return effective_brand_kit(profile.get("brand_kit") or {}, profile.get("business_name") or website)


def _image_history(clerk_user_id: str, workflow_id: str) -> list:
    if not clerk_user_id:
        return []
    from whatsapp_workflow_db import wf_list_by_clerk_user
    out = []
    for w in wf_list_by_clerk_user(clerk_user_id, limit=12):
        v = (w.get("image_meta") or {}).get("variation")
        if v and (w.get("id") or w.get("workflow_id")) != workflow_id:
            out.append(v)
    return out[:8]


def _openai_image_client():
    if not _OPENAI_API_KEY:
        return None
    from openai import OpenAI
    return OpenAI(api_key=_OPENAI_API_KEY)


def _run_image_engine_v2(wf: dict, workflow_id: str, topic: str, topic_card: dict, blog: dict,
                         website: str, eff_key: str, eff_model: str) -> dict:
    """Square + cover + LinkedIn/Twitter variant for this run. Never raises."""
    import image_engine
    from reference_selector import build_reference_pack, conceptual_brief, pack_summary, analyze_content
    out = {"square_url": "", "cover_url": "", "social_url": "", "meta": {"engine": "v2"}, "kit": {}}
    try:
        kit = _image_kit_for(wf, website)
        out["kit"] = kit
        analysis = analyze_content(eff_key, eff_model, topic, topic_card.get("topic_type", ""),
                                   blog.get("meta_description", ""), blog.get("article_content", ""),
                                   topic_card.get("sources") or [])
        pack = build_reference_pack(topic, topic_type=topic_card.get("topic_type", ""),
                                    summary=blog.get("meta_description", ""), analysis=analysis)
        brief = conceptual_brief(analysis)
        people = (pack or {}).get("people_without_photo") if pack else brief["people_without_photo"]
        imgs = image_engine.make_run_images(
            openai_client=_openai_image_client(), topic=topic,
            key_message=blog.get("meta_description", ""), kit=kit, pack=pack,
            people_without_photo=people or [], hook=analysis.get("hook", ""), headline=analysis.get("headline", ""),
            history=_image_history(wf.get("clerk_user_id", ""), workflow_id),
            topic_type=topic_card.get("topic_type", ""), fonts=_fonts(), logo_fetch=_brand_logo_fetch,
        )
        out["square_url"] = _store_image(imgs["square"], f"{workflow_id}-square.png")
        out["cover_url"] = _store_image(imgs["cover"], f"{workflow_id}-cover.png")
        out["social_url"] = _store_image(imgs["social"], f"{workflow_id}-social.png")
        out["meta"] = {**imgs["meta"], "references": pack_summary(pack)}
        logger.info("WF %s images v2: %s refs=%s fallbacks=%s", workflow_id, imgs["meta"]["variation"],
                    imgs["meta"]["references_used"], imgs["meta"]["fallbacks"] or "none")
    except Exception as exc:
        logger.error("WF %s: image engine v2 failed: %s", workflow_id, exc)
        out["meta"]["error"] = type(exc).__name__
    return out


def _phone_digits(phone: str) -> str:
    return re.sub(r"\D", "", phone or "")


def _topic_picker_v2(phone: str = "") -> bool:
    """
    Topic Engine v2, Phase 3: the two-page topic list (5 + "More topics" +
    5 + "Change focus"). Read on every call, off unless set, like
    TOPIC_ENGINE_V2. Off = today's 5-row list. The webhook understands the
    new row ids either way, so lists already sent keep working after a
    rollback. Change focus also needs TOPIC_ENGINE_V2 (it re-runs the engine).

    On for everyone with TOPIC_PICKER_V2=true, or only for the numbers in
    TOPIC_PICKER_V2_TEST_PHONES (comma-separated; compared by digits, so
    "+91 98...", "whatsapp:+9198..." and "9198..." all match) — so the new
    list can be tested live on one account without switching every client.
    """
    if os.getenv("TOPIC_PICKER_V2", "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    digits = _phone_digits(phone)
    if not digits:
        return False
    allow = {_phone_digits(x) for x in os.getenv("TOPIC_PICKER_V2_TEST_PHONES", "").split(",")}
    return digits in allow


def _client_home_page(url: str) -> dict | None:
    """The client's home page as {url, title, text}: evidence_service's
    SSRF-guarded fetch (12,000-char cap) rather than _scrape_url's 2,000, so
    the brief and the context fallback see more than the hero section."""
    from evidence_service import _fetch_page
    if url and not url.startswith(("http://", "https://")):
        url = "https://" + url
    try:
        return _fetch_page(url)
    except Exception as exc:
        logger.info("client home page fetch failed (%s)", exc)
        return None


def _client_context_loader(profile: dict, persist: bool, page_summary: str,
                           niche_profile=None, audience_profile=None, custom_topics=None):
    """A callable for build_topic_pool: builds the client's own material
    (website + saved profile) only if web search turns out weak."""
    def load():
        pages = []
        url = (profile or {}).get("website_url", "") if persist else ""
        if url:
            page = _client_home_page(url)
            if page:
                pages.append(page)
        parts = [(profile or {}).get("niche_summary", "") if persist else (page_summary or "")]
        for extra in (niche_profile, audience_profile, custom_topics):
            if extra:
                parts.append(extra if isinstance(extra, str) else json.dumps(extra, ensure_ascii=False))
        return build_client_context(pages, "\n".join(p for p in parts if p))
    return load


def _audience_brief_for_run(profile: dict, clerk_user_id: str, brand: str, page_summary: str,
                            api_key: str, gemini_model: str, persist: bool,
                            niche_profile=None, audience_profile=None, custom_topics=None) -> dict:
    """
    The client's audience brief for this run: the stored one if still valid,
    otherwise rebuilt (website text + onboarding profile + custom topics) and,
    when `persist`, saved on business_profiles. Admin demos pass persist=False
    and get a throwaway brief built from the demoed site only, so a prospect's
    demo never overwrites — or uses — the admin's own brief.
    """
    from business_profiles_db import db_upsert_business_profile

    inputs = brief_inputs_hash(
        brand, (profile or {}).get("niche_summary", "") if persist else page_summary,
        niche_profile, audience_profile, custom_topics,
    )
    stored = (profile or {}).get("audience_brief") or {}
    if persist and not brief_needs_rebuild(stored, inputs, (profile or {}).get("audience_brief_at")):
        return clean_brief(stored)

    website_text = page_summary or ""
    url = (profile or {}).get("website_url", "") if persist else ""
    if url:
        page = _client_home_page(url)
        if page:
            website_text = f"{page.get('title', '')}\n{page.get('text', '')[:6000]}"
    if persist and (profile or {}).get("niche_summary"):
        website_text = f"{website_text}\n{profile['niche_summary']}"

    brief = _retry_transient(
        build_audience_brief, api_key, gemini_model, brand, website_text,
        niche_profile=niche_profile, audience_profile=audience_profile,
        custom_topics=custom_topics, label="build_audience_brief",
    )
    brief["inputs_hash"] = inputs
    if persist:
        db_upsert_business_profile(clerk_user_id, audience_brief=brief,
                                   audience_brief_at=datetime.now(timezone.utc))
    return brief


_TMPL_TOPIC_SID    = os.getenv("TWILIO_TEMPLATE_TOPIC_SID", "")        # UTILITY consent ping — sent unconditionally, every run, see research_and_send_topics()
_TMPL_TOPICS_LIST  = os.getenv("TWILIO_TEMPLATE_TOPICS_LIST_SID", "")   # 5-topic list
_TMPL_GREETING     = os.getenv("TWILIO_TEMPLATE_GREETING_SID", "")     # 3-var personalised greeting sent before the topic list — see research_and_send_topics

# Interactive WhatsApp content (buttons / list). Every one is optional: unset
# means the plain-text message that was sent before, so these can be deployed
# ahead of Meta approval and switched on one by one from Render's env.
#   Meta-approved templates (may start a conversation / arrive after 24h):
_TMPL_OPENING        = os.getenv("TWILIO_TEMPLATE_OPENING_SID", "")         # {{1}} greeting + first name, {{2}} business — buttons show_topics / not_this_week
_TMPL_DRAFT_REMINDER = os.getenv("TWILIO_TEMPLATE_DRAFT_REMINDER_SID", "")  # {{1}} draft title, {{2}} business — buttons approve / reject
#   In-session content (sent only inside the 24h window, no Meta approval):
_CONTENT_TOPIC_PICKER = os.getenv("TWILIO_CONTENT_TOPIC_PICKER_SID", "")    # list: {{1}} business, {{2}}-{{6}} row names, {{7}}-{{11}} row descriptions
_CONTENT_TOPIC_PICKER_P1 = os.getenv("TWILIO_CONTENT_TOPIC_PICKER_P1_SID", "")  # Phase 3 page 1: 16 vars, rows p1_t1-5 + p1_more (+ p1_own in p1_v2)
_CONTENT_TOPIC_PICKER_P2 = os.getenv("TWILIO_CONTENT_TOPIC_PICKER_P2_SID", "")  # Phase 3 page 2: 16 vars, rows p2_t1-5 + p2_focus
_CONTENT_FOCUS_PICKER    = os.getenv("TWILIO_CONTENT_FOCUS_PICKER_SID", "")     # Phase 3 Change focus: 7 vars, rows f1-f3 + f_cancel
_CONTENT_DECISION_V3  = os.getenv("TWILIO_CONTENT_DECISION_V3_SID", "")     # optional 3 buttons approve / reject / change_topic, same {{1}} {{2}}
_CONTENT_DECISION     = os.getenv("TWILIO_CONTENT_DECISION_SID", "")        # buttons approve / reject: {{1}} title, {{2}} workflow ref
_CONTENT_AD_PROPOSAL  = os.getenv("TWILIO_CONTENT_AD_PROPOSAL_SID", "")     # buttons approve_ad / set_budget / reject_ad: {{1}}-{{6}}, see _ad_proposal_variables

# WhatsApp list rows: the row name is short, the description a bit longer.
_LIST_ROW_TITLE_MAX = 24
_LIST_ROW_DESC_MAX  = 72

_TWILIO_MESSAGES_URL = (
    f"https://api.twilio.com/2010-04-01/Accounts/{_TWILIO_SID}/Messages.json"
    if _TWILIO_SID else ""
)

# ── Request models ────────────────────────────────────────────────────────────
class WorkflowStartRequest(BaseModel):
    url:          str
    user_phone:   str = ""  # optional — falls back to the client's onboarded business_profiles phone
    website_name: str = ""
    is_demo:      bool = False  # set by the admin WhatsApp Flow panel — see research_and_send_topics()


def _one_line(value: str, limit: int = 0) -> str:
    """
    Make a value safe for a WhatsApp template variable: Meta rejects
    variables containing newlines, tabs or 4+ consecutive spaces, and an empty
    value fails the send outright.
    """
    text = " ".join((value or "").split())
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _short_label(title: str, limit: int = _LIST_ROW_TITLE_MAX) -> str:
    """Cut a topic title to a list row name, at a word boundary where possible."""
    text = _one_line(title)
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut[limit // 2:]:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,:;-") + "…"


def _greeting_for(local_hour: int) -> str:
    """Time-of-day greeting for the opening message (client's local hour, 0-23)."""
    if 5 <= local_hour < 12:
        return "Good morning"
    if 12 <= local_hour < 17:
        return "Good afternoon"
    if 17 <= local_hour < 21:
        return "Good evening"
    return "Good night"


def _opening_variables(contact_name: str, business: str, tz_name: str,
                       now: Optional[datetime] = None) -> dict:
    """
    Variables for TWILIO_TEMPLATE_OPENING_SID.

    {{1}} = greeting + first name in ONE variable ("Good morning Riya"): the
    greeting depends on the client's local time at send (their scheduled
    run_hour_local for scheduler runs, the click time for dashboard runs), and
    Meta rejects a template with two adjacent variables, so the two parts
    can't be split. Falls back to "there" when no name is known (admin demos).
    {{2}} = business name.
    """
    try:
        tz = ZoneInfo(tz_name or "Asia/Kolkata")
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    local = (now or datetime.now(timezone.utc)).astimezone(tz)
    first = _one_line(contact_name).split(" ")[0].title() if _one_line(contact_name) else "there"
    return {
        "1": f"{_greeting_for(local.hour)} {first}",
        "2": _one_line(business, 60) or "your business",
    }


def _topic_picker_variables(business: str, topics: list) -> dict:
    """
    Variables for TWILIO_CONTENT_TOPIC_PICKER_SID (5-row list).
    {{1}} business, {{2}}-{{6}} row names (topic 1-5), {{7}}-{{11}} row
    descriptions (the full title, cut to the description limit). Row ids are
    fixed in the content itself as topic_1 .. topic_5.
    """
    titles = [t.get("title", "") for t in topics[:5]]
    titles += [f"Topic {i + 1}" for i in range(len(titles), 5)]
    variables = {"1": _one_line(business, 60) or "your business"}
    for i, title in enumerate(titles):
        variables[str(2 + i)] = _short_label(title) or f"Topic {i + 1}"
        variables[str(7 + i)] = _one_line(title, _LIST_ROW_DESC_MAX) or f"Topic {i + 1}"
    return variables


def _topic_index_from_reply(reply: str, topics: list) -> Optional[int]:
    """
    Map a tapped list row back to a topic index when Twilio only gives us the
    row's visible text (Body) rather than its id — matches the full title or
    the shortened row name. None when nothing matches.
    """
    wanted = _one_line(reply).lower()
    if not wanted:
        return None
    for i, t in enumerate(topics[:5]):
        title = t.get("title", "")
        if wanted in (_one_line(title).lower(), _short_label(title).lower()):
            return i
    return None


# ── Phase 3: two-page list + Change focus (sending side) ─────────────────────
# State transitions live in main.py's webhook (row-locked claims); these only
# send and record what was sent. Rules and numbering: topic_picker.py.

def send_topic_page(phone: str, wf: dict, page: int) -> Optional[str]:
    """
    Send page 1 or 2 of the current batch: the P1/P2 list when its template
    is set up and the page has a full 5 topics (the templates have exactly 5
    rows), otherwise the same topics as numbered text. Returns the message
    SID, or None if nothing could be sent.
    """
    offset = int(wf.get("topic_batch_offset") or 0)
    if page == 1:
        items = (wf.get("topics") or [])[offset: offset + tp.PAGE_SIZE]
    else:
        items = tp.page_slice(wf.get("topic_pool") or [], wf.get("topic_batch_id", ""), 2)
    if not items:
        return None
    business = wf.get("website_name", "")
    template = _CONTENT_TOPIC_PICKER_P1 if page == 1 else _CONTENT_TOPIC_PICKER_P2
    sid = None
    if template and len(items) == tp.PAGE_SIZE:
        sid = _wa_send_template(phone, template, tp.picker_variables(business, items))
    if not sid:
        if page == 1:
            more = ", MORE for 5 more ideas," if tp.has_page2(wf) else ""
            sid = _wa_send_free_form(phone, tp.numbered_text(
                items, 1, f"Here are this week's topic ideas for {business or 'your business'}:",
                f"Reply with a number (1-{len(items)}) to pick a topic{more} or OWN to write your own."))
        else:
            last = tp.PAGE_SIZE + len(items)
            sid = _wa_send_free_form(phone, tp.numbered_text(
                items, tp.PAGE_SIZE + 1, "5 more topic ideas:" if len(items) == tp.PAGE_SIZE else "More topic ideas:",
                f"Reply with a number (1-{last}) to pick a topic, or FOCUS for topics on a different angle."))
    return sid


def send_more_topics(workflow_id: str, phone: str) -> None:
    """
    Page 2. The webhook has already claimed waiting_selection → loading_more,
    so this runs once per tap. Page 2 is appended to `topics` only after it
    was sent, and the status always returns to waiting_selection — a failed
    send leaves the client on page 1, never stuck.
    """
    wf = wf_get(workflow_id) or {}
    items = tp.page_slice(wf.get("topic_pool") or [], wf.get("topic_batch_id", ""), 2)
    if not items:
        wf_claim_status(workflow_id, "loading_more", "waiting_selection")
        _wa_send_free_form(phone, "That's every topic for this run. Reply with a number (1-5) to pick one, "
                                  "or FOCUS for topics on a different angle.")
        return
    sid = send_topic_page(phone, wf, 2)
    if sid:
        wf_claim_status(workflow_id, "loading_more", "waiting_selection",
                        topics=(wf.get("topics") or []) + items, topic_page=2)
    else:
        logger.warning("send_more_topics: WF %s — page 2 send failed, staying on page 1", workflow_id)
        wf_claim_status(workflow_id, "loading_more", "waiting_selection")


def focus_options(wf: dict) -> list:
    brief = clean_brief((wf.get("topic_run_context") or {}).get("brief") or {})
    return tp.focus_suggestions(brief, wf.get("focus_override", ""))


def send_focus_question(workflow_id: str, phone: str, wf: dict) -> None:
    """After the waiting_selection → waiting_focus claim: ask for the new
    focus (list with 3 suggestions from the run's brief, else plain text)."""
    options = focus_options(wf)
    sid = None
    if _CONTENT_FOCUS_PICKER and len(options) == 3:
        sid = _wa_send_template(phone, _CONTENT_FOCUS_PICKER,
                                tp.focus_variables(wf.get("website_name", ""), options))
    if not sid:
        sid = _wa_send_free_form(phone, tp.focus_prompt_text(options))
    if not sid:
        wf_claim_status(workflow_id, "waiting_focus", "waiting_selection")


# ── Write your own (p1_own / OWN → waiting_custom) ────────────────────────────
_LINK_FETCH_TIMEOUT = 10   # s, hard cap on reading a pasted link's headline


def send_custom_prompt(workflow_id: str, phone: str) -> None:
    """After the waiting_selection → waiting_custom claim: ask for the topic.
    A failed send puts the client back on their list, never stuck."""
    if not _wa_send_free_form(phone, tp.CUSTOM_PROMPT):
        wf_claim_status(workflow_id, "waiting_custom", "waiting_selection")


def _fetch_link_page(url: str, timeout: float = _LINK_FETCH_TIMEOUT) -> Optional[dict]:
    """
    Read a pasted link through web_utils._scrape_url (public-address and
    redirect checks included), but never wait longer than `timeout` overall:
    _scrape_url's own limit is per request and per redirect hop, so the call
    runs on a daemon thread and is abandoned when the deadline passes.
    Returns the page dict, or None on any failure or timeout.
    """
    box: dict = {}

    def _run() -> None:
        try:
            box["page"] = _scrape_url(url)
        except Exception as exc:          # HTTPException(422) for blocked/unreadable URLs
            box["error"] = str(getattr(exc, "detail", exc))[:200]

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        logger.info("_fetch_link_page: gave up on %s after %ss", url[:120], timeout)
        return None
    if "error" in box:
        logger.info("_fetch_link_page: %s — %s", url[:120], box["error"])
    return box.get("page")


def _send_generating_note(phone: str, topic: str) -> None:
    _wa_send_free_form(
        phone,
        f"✦ Great choice! Generating your blog post on:\n\n*{topic}*\n\nThis may take a moment...",
    )


def start_custom_link_topic(workflow_id: str, url: str, note: str = "") -> None:
    """
    Background task after a pasted link in waiting_custom (the webhook has
    already claimed waiting_custom → generating, so this runs once). Reads
    the page's headline with a strict timeout; if that gives a usable topic
    the run carries on exactly like a picked topic, with the link as its
    first source. Otherwise the client is asked to type the headline and the
    run goes back to waiting_custom.
    """
    wf = wf_get(workflow_id) or {}
    phone = wf.get("user_phone", "")
    topic = tp.custom_topic_from_page(_fetch_link_page(url), note)
    if not topic:
        if wf_claim_status(workflow_id, "generating", "waiting_custom"):
            _wa_send_free_form(phone, "Sorry, we couldn't read that link. Please type the headline or "
                                      "your topic in a sentence instead — or reply CANCEL to go back to the list.")
        return
    topics = wf.get("topics") or []
    wf_update(workflow_id, topics=topics + [tp.custom_topic_card(topic, url=url, note=note)],
              selected_index=len(topics), selected_topic=topic)
    _send_generating_note(phone, topic)
    generate_and_send_blog(workflow_id)


def research_focus_topics(workflow_id: str, api_key: str = "", gemini_model: str = "") -> None:
    """
    Background task after a Change focus reply (the webhook already moved
    waiting_focus → researching_focus and saved focus_override). Re-runs the
    Phase 2 engine with the focus, using this run's brief and demo scoping
    (topic_run_context), and appends the new batch. Any failure puts the
    client back on their existing topics with a message — never stuck.
    """
    wf = wf_get(workflow_id) or {}
    phone = wf.get("user_phone", "")
    focus = wf.get("focus_override", "")
    eff_key, eff_model = api_key or _GEMINI_API_KEY, gemini_model or _GEMINI_MODEL
    brand = wf.get("website_name") or "the website"
    ctx = wf.get("topic_run_context") or {}
    is_demo = bool(ctx.get("is_demo"))
    clerk_user_id = wf.get("clerk_user_id", "")
    page_summary = wf.get("page_summary", "")
    try:
        profile = {}
        if clerk_user_id:
            from business_profiles_db import db_get_business_profile
            profile = db_get_business_profile(clerk_user_id) or {}
        niche = audience = custom = None
        if clerk_user_id and not is_demo:
            niche, audience, custom = (profile.get("niche_json") or None, profile.get("audience_json") or None,
                                       profile.get("custom_topics") or None)
        brief = clean_brief(ctx.get("brief")) or _audience_brief_for_run(
            profile, clerk_user_id, brand, page_summary, eff_key, eff_model,
            persist=bool(clerk_user_id) and not is_demo,
            niche_profile=niche, audience_profile=audience, custom_topics=custom,
        )
        # The 90-day window already includes this run's shown topics; a run
        # with no client id still mustn't re-offer what it just showed.
        history = wf_get_topic_history_window(clerk_user_id) if clerk_user_id else [
            {"title": t.get("title", ""), "based_on": t.get("based_on", ""), "topic_type": t.get("topic_type", ""),
             "selected": False, "answered": False, "embedding": None}
            for t in (wf.get("topics") or []) if isinstance(t, dict) and t.get("title")]
        built = _retry_transient(
            build_topic_pool,
            api_key=eff_key, gemini_model=eff_model, business_name=brand, brief=brief,
            history=history, focus=focus,
            client_context=_client_context_loader(profile, bool(clerk_user_id) and not is_demo, page_summary,
                                                  niche, audience, custom),
            label="build_topic_pool(focus)",
        )
        if not wf_append_topic_batch(workflow_id, built["pool"], built["batch_id"], shown_topics(built["pool"])):
            raise RuntimeError("could not store the new batch")
        logger.info("research_focus_topics: WF %s — focus batch %s: %s",
                    workflow_id, built["batch_id"], json.dumps(built["report"])[:1500])
        sid = send_topic_page(phone, wf_get(workflow_id) or {}, 1)
        wf_claim_status(workflow_id, "researching_focus", "waiting_selection")
        if not sid:
            logger.error("research_focus_topics: WF %s — new page 1 send failed", workflow_id)
    except Exception as exc:
        logger.warning("research_focus_topics: WF %s — failed: %s", workflow_id, exc)
        if wf_claim_status(workflow_id, "researching_focus", "waiting_selection"):
            _wa_send_free_form(
                phone,
                "Sorry, we couldn't find enough checked topics on that focus. Your earlier topics are "
                "still open — reply with a number to pick one, or start a fresh run from your dashboard.",
            )


def _ad_proposal_variables(proposal: dict, campaign_id: str) -> dict:
    """
    Variables for TWILIO_CONTENT_AD_PROPOSAL_SID:
    {{1}} summary, {{2}} platform, {{3}} daily budget, {{4}} start date,
    {{5}} end date, {{6}} campaign ref.
    """
    return {
        "1": _one_line(proposal.get("summary", ""), 600) or "A paid campaign for this post.",
        "2": _one_line(str(proposal.get("platform", ""))) or "-",
        "3": _one_line(str(proposal.get("budget", {}).get("amount", ""))) or "-",
        "4": _one_line(str(proposal.get("schedule", {}).get("startDate", ""))) or "-",
        "5": _one_line(str(proposal.get("schedule", {}).get("endDate", ""))) or "-",
        "6": campaign_id,
    }



# ── Keep the flow moving after a draft exists ────────────────────────────────
# Switch topic before Approve/Reject (capped), never two drafts from a double
# tap, and "Create another" after a decision. Every reply gets an answer.

ANOTHER_HINT = "Want another post? Reply *ANOTHER* to pick a new topic from this list."
_RUN_ONLY_CTX = ("topic_switches", "replaced_drafts", "pending_switch", "pending_choice", "switch_after",
                 "busy_note_at", "origin", "parent")


def _ctx(wf: dict) -> dict:
    return dict((wf or {}).get("topic_run_context") or {})


def topic_title(wf: dict, idx: int) -> str:
    topics = (wf or {}).get("topics") or []
    return (topics[idx] or {}).get("title", "") if 0 <= idx < len(topics) and isinstance(topics[idx], dict) else ""


def send_topic_list(phone: str, wf: dict) -> Optional[str]:
    """Re-send this run's topics (the page the client was on), for a switch or a new run."""
    topics = wf.get("topics") or []
    if not topics:
        return None
    sid = None
    if _topic_picker_v2(phone):
        sid = send_topic_page(phone, wf, int(wf.get("topic_page") or 1))
    if not sid and _CONTENT_TOPIC_PICKER and len(topics) >= 5:
        sid = _wa_send_template(phone, _CONTENT_TOPIC_PICKER,
                                _topic_picker_variables(wf.get("website_name", ""), topics))
    if not sid:
        offset = int(wf.get("topic_batch_offset") or 0)
        shown = topics[offset: offset + tp.PAGE_SIZE] or topics[:tp.PAGE_SIZE]
        lines = [f"{i + 1}. {t.get('title', '')}" for i, t in enumerate(shown) if isinstance(t, dict)]
        sid = _wa_send_free_form(phone, "Your topics:\n\n" + "\n".join(lines) +
                                 "\n\nReply with a number to pick one.")
    return sid


def busy_note(wf: dict, phone: str, message: str, every_s: int = 90) -> None:
    """A short "still working" answer, at most once per `every_s` (Twilio retries, repeated taps)."""
    ctx = _ctx(wf)
    now = datetime.now(timezone.utc)
    try:
        last = datetime.fromisoformat(ctx.get("busy_note_at") or "")
    except ValueError:
        last = None
    if last and (now - last).total_seconds() < every_s:
        return
    ctx["busy_note_at"] = now.isoformat()
    wf_update(wf["id"], topic_run_context=ctx)
    _wa_send_free_form(phone, message)


def _switch_fields(wf: dict, idx: int) -> Optional[dict]:
    """wf_update fields that make topic idx the run's topic, or None if the cap is reached."""
    ctx = _ctx(wf)
    used = int(ctx.get("topic_switches") or 0)
    if used >= tp.MAX_TOPIC_SWITCHES:
        return None
    replaced = list(ctx.get("replaced_drafts") or [])
    if wf.get("selected_topic"):
        replaced.append({"topic": wf["selected_topic"][:200], "at": datetime.now(timezone.utc).isoformat()})
    for k in ("pending_switch", "pending_choice", "switch_after"):
        ctx.pop(k, None)
    ctx.update(topic_switches=used + 1, replaced_drafts=replaced[-5:])
    return {"selected_index": idx, "selected_topic": topic_title(wf, idx), "topic_run_context": ctx}


def switch_cap_message(wf: dict) -> str:
    return (f"You've switched topics {tp.MAX_TOPIC_SWITCHES} times for this run, so I'll keep the current draft "
            f"on *{_one_line(wf.get('selected_topic', ''), 120)}*. Reply *APPROVE* or *REJECT* — after that you "
            "can reply *ANOTHER* to make a new post.")


def begin_switch(wf: dict, phone: str, idx: int, from_status: str) -> bool:
    """
    Make topic idx the run's topic and claim from_status → generating. The
    caller schedules generate_and_send_blog. False if the cap is reached (the
    client is told, and the run goes back to waiting_approval) or the claim
    lost a race (a double tap).
    """
    fields = _switch_fields(wf, idx)
    if fields is None:
        if from_status != "waiting_approval":
            wf_claim_status(wf["id"], from_status, "waiting_approval")
        _wa_send_free_form(phone, switch_cap_message(wf))
        return False
    if not wf_claim_status(wf["id"], from_status, "generating", **fields):
        return False
    old = _one_line(wf.get("selected_topic", ""), 120)
    _wa_send_free_form(phone, f"✦ Switching to:\n\n*{fields['selected_topic']}*\n\n"
                              + (f"Your draft on _{old}_ won't be published. " if old else "")
                              + "This may take a moment...")
    return True


def take_queued_switch(workflow_id: str, phone: str) -> bool:
    """
    Called by generate_and_send_blog just before it would show a finished
    draft. If the client asked for another topic meanwhile ("2" after a
    double tap), write that one instead and return True (this draft is
    dropped). Otherwise False.
    """
    wf = wf_get(workflow_id) or {}
    idx = _ctx(wf).get("switch_after")
    if idx is None:
        return False
    fields = _switch_fields(wf, int(idx))
    if fields is None:
        ctx = _ctx(wf)
        ctx.pop("switch_after", None)
        wf_update(workflow_id, topic_run_context=ctx)
        return False
    wf_update(workflow_id, **fields)
    logger.info("WF %s: queued switch to topic %s — dropping the finished draft", workflow_id, idx)
    _wa_send_free_form(phone, f"✦ As you asked, writing your post on:\n\n*{fields['selected_topic']}*\n\n"
                              "instead. This may take a moment...")
    generate_and_send_blog(workflow_id)
    return True


def recent_finished_run(phone: str) -> Optional[dict]:
    """This number's latest run if it ended with Approve/Reject in the last 24h and has topics."""
    runs = wf_get_recent_by_phone(phone, limit=1)
    if not runs:
        return None
    wf = runs[0]
    created = wf.get("created_at")
    if isinstance(created, str):
        try:
            created = datetime.fromisoformat(created)
        except ValueError:
            created = None
    if created is not None and created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if wf.get("status") not in ("approved", "rejected", "published") or not wf.get("topics"):
        return None
    if created is None or datetime.now(timezone.utc) - created > timedelta(hours=24):
        return None
    return wf


def _extra_runs_last_day(clerk_user_id: str) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    n = 0
    for w in wf_list_by_clerk_user(clerk_user_id, limit=20):
        if _ctx(w).get("origin") != "create_another":
            continue
        c = w.get("created_at")
        try:
            c = datetime.fromisoformat(c) if isinstance(c, str) else c
            if c and c.tzinfo is None:
                c = c.replace(tzinfo=timezone.utc)
        except ValueError:
            c = None
        if c and c >= cutoff:
            n += 1
    return n


def create_another_run(phone: str, parent: dict, status: str, pending_idx: Optional[int] = None) -> tuple:
    """
    A new run on the same topics as `parent` (its brief, focus and list carry
    over). Returns (workflow_id, "") or (None, reason) where reason is
    "demo", "cap" or "error". The client's message is the caller's.
    """
    clerk_user_id = parent.get("clerk_user_id") or ""
    pctx = _ctx(parent)
    if not clerk_user_id or pctx.get("is_demo"):
        return None, "demo"
    from business_profiles_db import db_get_business_profile
    if (db_get_business_profile(clerk_user_id) or {}).get("plan") == "demo":
        return None, "demo"
    if _extra_runs_last_day(clerk_user_id) >= tp.MAX_EXTRA_RUNS_PER_DAY:
        return None, "cap"
    wf_id = wf_create(phone, parent.get("url", ""), parent.get("website_name", ""), clerk_user_id)
    if not wf_id:
        return None, "error"
    ctx = {k: v for k, v in pctx.items() if k not in _RUN_ONLY_CTX}
    ctx.update(origin="create_another", parent=parent.get("id"))
    if pending_idx is not None:
        ctx["pending_switch"] = pending_idx
    wf_update(wf_id, page_title=parent.get("page_title", ""), page_summary=parent.get("page_summary", ""),
              topics=parent.get("topics") or [], topic_pool=parent.get("topic_pool"),
              topic_batch_id=parent.get("topic_batch_id", ""), topic_page=parent.get("topic_page") or 1,
              topic_batch_offset=parent.get("topic_batch_offset") or 0,
              focus_override=parent.get("focus_override", ""), topic_run_context=ctx, status=status)
    logger.info("WF %s: created from %s (create another, %s)", wf_id, parent.get("id"), status)
    return wf_id, ""


def another_refusal(reason: str) -> str:
    if reason == "demo":
        return "Creating another post isn't available on this plan. Your next scheduled update will arrive as usual."
    if reason == "cap":
        return (f"You've already created {tp.MAX_EXTRA_RUNS_PER_DAY} extra posts today. "
                "Your next scheduled update will arrive as usual.")
    return "Sorry — I couldn't start another post just now. Please try again in a few minutes."


def send_draft_reminder(phone: str, workflow: dict) -> Optional[str]:
    """
    Send the approved draft-reminder template (TWILIO_TEMPLATE_DRAFT_REMINDER_SID)
    for a workflow still at waiting_approval. Returns the message SID, or None
    if the template isn't configured or the send failed.
    {{1}} draft title, {{2}} business name.
    """
    if not _TMPL_DRAFT_REMINDER:
        return None
    title = workflow.get("selected_topic") or (workflow.get("blog_json") or {}).get("seo_title", "")
    return _wa_send_template(phone, _TMPL_DRAFT_REMINDER, {
        "1": _one_line(title, 120) or "your latest post",
        "2": _one_line(workflow.get("website_name", ""), 60) or "your business",
    })


class WorkflowAbandonRequest(BaseModel):
    user_phone: str = ""  # optional — falls back to the client's onboarded business_profiles phone, same as WorkflowStartRequest


# ── Twilio helpers ────────────────────────────────────────────────────────────
def _wa_send_free_form(to_plain: str, body: str, media_url: str = "") -> Optional[str]:
    """
    Send a free-form WhatsApp message via direct Twilio REST POST.
    Returns the message SID on success, or None on failure.
    Non-blocking — does not wait for delivery confirmation.
    Requires an active 24h user session (user must have messaged first).

    media_url: optional public URL (e.g. the Zernio-hosted hero image) to
    attach — Twilio fetches it and delivers it as a WhatsApp media message.
    """
    if not all([_TWILIO_SID, _TWILIO_TOKEN, _TWILIO_FROM, _TWILIO_MESSAGES_URL]):
        logger.error("_wa_send_free_form: Twilio not configured")
        return None
    to_wa = _normalize_wa(to_plain)
    payload = {"From": _TWILIO_FROM, "To": to_wa, "Body": body}
    if media_url:
        payload["MediaUrl"] = media_url
    try:
        resp = _req.post(
            _TWILIO_MESSAGES_URL,
            auth=HTTPBasicAuth(_TWILIO_SID, _TWILIO_TOKEN),
            data=payload,
            timeout=30,
        )
        data = resp.json()
        if resp.status_code in (200, 201):
            sid = data.get("sid", "")
            logger.info("WA free-form sent — SID %s to %s", sid, to_wa)
            return sid
        logger.error("_wa_send_free_form HTTP %s: %s", resp.status_code, data)
    except Exception as exc:
        logger.error("_wa_send_free_form: %s", exc)
    return None


def _wa_send_template(
    to_plain: str,
    content_sid: str,
    variables: Optional[dict] = None,
) -> Optional[str]:
    """
    Send a pre-approved Twilio Content Template — bypasses the 24h session window.
    variables: {"1": value1, "2": value2, ...} matching the template placeholders.
    Returns message SID or None on failure.
    """
    if not all([_TWILIO_SID, _TWILIO_TOKEN, _TWILIO_FROM, _TWILIO_MESSAGES_URL]):
        logger.error("_wa_send_template: Twilio not configured")
        return None
    to_wa = _normalize_wa(to_plain)
    payload: dict = {"From": _TWILIO_FROM, "To": to_wa, "ContentSid": content_sid}
    if variables:
        payload["ContentVariables"] = json.dumps(variables)
    try:
        resp = _req.post(
            _TWILIO_MESSAGES_URL,
            auth=HTTPBasicAuth(_TWILIO_SID, _TWILIO_TOKEN),
            data=payload,
            timeout=30,
        )
        data = resp.json()
        if resp.status_code in (200, 201):
            sid = data.get("sid", "")
            logger.info("WA template sent — SID %s to %s (cid %s)", sid, to_wa, content_sid)
            return sid
        logger.error("_wa_send_template HTTP %s: %s", resp.status_code, data)
    except Exception as exc:
        logger.error("_wa_send_template: %s", exc)
    return None


def _retry_transient(fn, *args, attempts: int = 3, backoff: int = 4, label: str = "", **kwargs):
    """
    Run fn(*args, **kwargs), retrying on transient failures.

    A single dropped connection previously cost a client their entire run:
    research_and_send_topics() catches everything, marks the workflow 'error'
    and returns, so one network blip meant no content that day and no
    notification. Observed for real — three consecutive
    `SSL: UNEXPECTED_EOF_WHILE_READING` failures against the Gemini API, every
    one of which succeeded when retried.

    Re-raises the last exception if all attempts fail, so callers still handle
    genuine failure rather than receiving a silent None.
    """
    import time
    last = None
    for attempt in range(1, attempts + 1):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            last = exc
            logger.warning(
                "%s attempt %d/%d failed: %s", label or getattr(fn, "__name__", "call"),
                attempt, attempts, exc,
            )
            if attempt < attempts:
                time.sleep(backoff * attempt)
    raise last if last else RuntimeError(f"{label or 'call'} failed with no exception recorded")


# Twilio statuses/codes meaning the message will never arrive. 63049 is Meta
# declining to deliver a MARKETING-category template to a recipient it judges
# unlikely to engage — the exact failure that silently killed cold demo sends.
_WA_HARD_FAIL_CODES = (63016, 63007, 63001, 63049, 63003, 63024)


def _wa_poll_delivery(message_sid: str, workflow_id: str, delay: int = 6) -> None:
    """
    Spawn a daemon thread that polls Twilio for this message's final delivery
    status and marks the workflow 'error' if it will never arrive.

    Polls repeatedly rather than once: a Twilio SID only means Twilio ACCEPTED
    the message — Meta's refusal arrives asynchronously afterwards, often later
    than the original single 6-second check, so real failures were recorded as
    successes and the workflow parked waiting on a reply to a message nobody
    received.

    Deliberately does NOT notify the client over WhatsApp: WhatsApp delivery is
    exactly what just failed, so that message would fail too. Delivery failures
    are an operator-facing signal (visible on the Admin client page); it is
    generation failures — which still have a working channel — that get a
    client-facing message.
    """
    def _poll() -> None:
        import time
        url = (
            f"https://api.twilio.com/2010-04-01/Accounts/{_TWILIO_SID}"
            f"/Messages/{message_sid}.json"
        )
        for wait in (delay, 15, 40):
            time.sleep(wait)
            try:
                r = _req.get(url, auth=HTTPBasicAuth(_TWILIO_SID, _TWILIO_TOKEN), timeout=10)
                d = r.json()
                status     = d.get("status", "unknown")
                error_code = d.get("error_code")
                logger.info(
                    "Delivery poll WF=%s SID=%s status=%s error=%s",
                    workflow_id, message_sid, status, error_code,
                )
                if error_code in _WA_HARD_FAIL_CODES or status in ("failed", "undelivered"):
                    detail = f"WhatsApp {status}" + (f" (Twilio {error_code})" if error_code else "")
                    wf_update(workflow_id, status="error", error_detail=detail)
                    logger.error(
                        "WF %s delivery hard-fail: status=%s error_code=%s",
                        workflow_id, status, error_code,
                    )
                    return
                if status in ("delivered", "read"):
                    return          # confirmed landed — stop polling early
            except Exception as exc:
                logger.error("_wa_poll_delivery WF=%s: %s", workflow_id, exc)
                return

    threading.Thread(target=_poll, daemon=True).start()


# Preview ordering. Twilio accepts each send at once, but WhatsApp delivers
# them independently: in the 2026-12-28 Divyanetra run the Facebook preview
# (with its image) arrived AFTER the Approve/Reject prompt sent ~1s later.
# So each preview gets a short wait for its delivery before the next one is
# sent, and Approve/Reject is held until every preview has settled — always
# bounded, and the prompt is sent regardless when a wait runs out, so a slow
# or offline phone delays the buttons but never loses them.
_WA_SETTLED_STATUSES = ("delivered", "read", "failed", "undelivered")
_PREVIEW_STEP_WAIT   = 12    # s per preview before the next is sent
_PREVIEW_SETTLE_WAIT = 60    # s for all previews before Approve/Reject
_POLL_INTERVAL       = 2
_now, _sleep = time.monotonic, time.sleep     # patched in tests


def _wa_message_status(message_sid: str) -> str:
    """One Twilio status read for a message ('unknown' if it can't be read)."""
    if not (message_sid and _TWILIO_SID):
        return "unknown"
    try:
        r = _req.get(
            f"https://api.twilio.com/2010-04-01/Accounts/{_TWILIO_SID}/Messages/{message_sid}.json",
            auth=HTTPBasicAuth(_TWILIO_SID, _TWILIO_TOKEN), timeout=8,
        )
        return str(r.json().get("status") or "unknown")
    except Exception as exc:
        logger.warning("_wa_message_status %s: %s", message_sid, exc)
        return "unknown"


def _wa_wait_settled(sids: list, timeout: float) -> bool:
    """Wait (polling) until every message has reached a final status
    (delivered/read/failed/undelivered). True if all settled in time."""
    pending  = [s for s in sids if s]
    deadline = _now() + max(0.0, timeout)
    while pending:
        pending = [s for s in pending if _wa_message_status(s) not in _WA_SETTLED_STATUSES]
        if not pending:
            return True
        left = deadline - _now()
        if left <= 0:
            return False
        _sleep(min(_POLL_INTERVAL, left))
    return True


def _wa_send_previews_in_order(phone: str, previews: list, workflow_id: str = "") -> list:
    """
    Send [(body, media_url), ...] one at a time, each waiting (up to
    _PREVIEW_STEP_WAIT) for the previous one's delivery so they arrive in
    order. If one wait runs out the phone is probably offline, so the rest go
    without per-message waits. Returns the SIDs that were accepted.
    """
    sids, step_waits = [], True
    for body, media_url in previews:
        sid = _wa_send_free_form(phone, body, media_url=media_url or "")
        if not sid:
            continue
        sids.append(sid)
        if step_waits and not _wa_wait_settled([sid], _PREVIEW_STEP_WAIT):
            logger.info("WF %s: preview %s not delivered within %ss — sending the rest without waiting",
                        workflow_id, sid, _PREVIEW_STEP_WAIT)
            step_waits = False
    return sids


# ── Topic Research Agent (background task) ───────────────────────────────────
def research_and_send_topics(
    workflow_id:   str,
    website_name:  str,
    phone:         str,
    api_key:       str = "",
    gemini_model:  str = "",
    page_summary:  str = "",
    clerk_user_id: str = "",
    is_demo:       bool = False,
) -> None:
    """
    Background task: generate 5 topics using the exact same prompt as the
    Blog tab's /api/suggest/topics (suggest_simple_topics — one shared
    implementation so both flows produce matching-quality topics), then send
    a UTILITY consent-ping template first (unconditionally, every run) and
    move the workflow to 'session_pending' — the topics list itself only
    goes out once the client replies (webhook handler, main.py) and moves
    it to 'waiting_selection'.
    Runs after workflow_start() returns so the HTTP request isn't held open.

    The topics list (_TMPL_TOPICS_LIST) is a MARKETING-categorised template,
    and Meta throttles marketing templates per-recipient based on its own
    continuously-reassessed engagement score — confirmed in production
    (Twilio error 63049, "Meta chose not to deliver this WhatsApp marketing
    message") on a client who had engaged fine for weeks, then silently
    started failing every run once Meta's own scoring of that number
    changed, with no change on our side. A UTILITY template isn't subject to
    that throttle, so sending it first and waiting for a reply — which opens
    a real 24h session — routes around the block entirely rather than
    guessing which recipients are currently at risk.

    If TWILIO_TEMPLATE_GREETING_SID is configured, a personalised greeting
    (also an approved template — required, since it can be the very first
    message of a conversation) is sent immediately before the topic list.
    Optional: if unset, behavior is unchanged from before.

    Its three variables are {{1}} the client's first name (or "there" on
    admin demos, where no name is known), {{2}} the business name, and
    {{3}} a one-line grounded insight naming the real story behind today's
    topics — the point being to show the research actually happened rather
    than opening cold with a bare list.

    NOTE: whether this arrives at all depends on the template's Meta
    CATEGORY, not on its wording being friendly. A template categorised
    MARKETING is throttled to recipients who have never engaged with the
    business number, which is exactly what a cold demo prospect is —
    confirmed in production, where topics-list sends to two brand-new demo
    numbers both came back undelivered with Twilio error 63049 ("Meta chose
    not to deliver this WhatsApp marketing message") while the same template
    delivered normally to an already-engaged number. Submit this greeting as
    UTILITY, and keep the copy transactional ("your requested research is
    ready") rather than promotional, since Meta assigns the category largely
    from the wording.

    page_summary is the already-scraped page content from workflow_start()'s
    URL analysis — passed through as grounding context so topics are about
    the client's actual business, not a guess from a bare brand name (a short
    or ambiguous name like "FICS" alone gives Gemini nothing to go on).

    clerk_user_id scopes the anti-repetition "avoid these" lookup to this
    specific client rather than the phone number — a phone number isn't a
    reliable proxy for "which client" once the "send to a different WhatsApp
    number" override is used, and scoping by phone previously let one
    client's recent topics leak into a completely different client's avoid
    list, measurably biasing Gemini into blending both businesses' topics.

    clerk_user_id is also used to fetch this client's onboarding-time domain
    profile (business_profiles.niche_json/audience_json) and pass it into
    suggest_simple_topics() — scopes real-news search to what this specific
    client's audience actually cares about, not just their raw homepage
    text. Empty/absent for manually-onboarded clients (that flow never ran
    NicheAnalyzerAgent/AudienceProfilerAgent), which is fine — topics fall
    back to context-only grounding same as before.

    is_demo=True skips the niche/audience/custom-topics lookup entirely,
    even though clerk_user_id is still the admin running the demo (needed
    for Zernio/publishing to work). The admin WhatsApp Flow panel runs demos
    against arbitrary prospect URLs under the admin's own clerk_user_id, and
    using the admin's own saved profile there was grounding a prospect's
    demo in the ADMIN's business instead of the site actually being demoed
    (caught live — a forensic investigations firm's demo came back with
    enterprise-AI topics pulled from the admin's own profile). A plain
    is_super_admin(clerk_user_id) check was considered and rejected: an
    admin's own account can ALSO be a real onboarded client with its own
    legitimate profile (true here), so admin-status alone can't distinguish
    "demoing someone else's site" from "running my own real pipeline" — only
    the caller (workflow_start, which knows whether this request came from
    the admin-demo panel) can say which one this is. Falls back to
    context-only grounding (the freshly scraped page) when true, same as an
    empty profile already does.
    """
    eff_key   = api_key or _GEMINI_API_KEY
    eff_model = gemini_model or _GEMINI_MODEL
    brand     = website_name or "the website"

    niche_profile    = None
    audience_profile = None
    custom_topics    = None
    contact_name     = ""
    profile          = {}
    if clerk_user_id:
        from business_profiles_db import db_get_business_profile
        profile = db_get_business_profile(clerk_user_id) or {}
    # The client's timezone sets the opening message's greeting; on admin
    # demos it is the admin's, which is the best guess available.
    tz_name = profile.get("timezone") or "Asia/Kolkata"
    if clerk_user_id and not is_demo:
        # Brand kit: rebuilt in the background only when due (first time,
        # website changed, 30+ days old). Nothing in this run waits on it.
        from brand_kit_jobs import refresh_brand_kit_async
        refresh_brand_kit_async(clerk_user_id, profile=profile)
        niche_profile    = profile.get("niche_json") or None
        audience_profile = profile.get("audience_json") or None
        custom_topics    = profile.get("custom_topics") or None
        contact_name     = profile.get("contact_name") or ""

    try:
        # Topic Engine v2: audience brief → research → candidates → light
        # check → 90-day repeat check → pool of 10. Page 1 (5 topics) is what
        # gets sent; the full pool is stored for the 2-page list (Phase 3).
        # Any failure falls through to the Phase 1 path below, so a client
        # never loses a run to the new engine.
        topics = None
        if _topic_engine_v2():
            try:
                brief = _audience_brief_for_run(
                    profile, clerk_user_id, brand, page_summary, eff_key, eff_model,
                    persist=bool(clerk_user_id) and not is_demo,
                    niche_profile=niche_profile, audience_profile=audience_profile,
                    custom_topics=custom_topics,
                )
                history = wf_get_topic_history_window(clerk_user_id) if clerk_user_id else []
                built = _retry_transient(
                    build_topic_pool,
                    api_key=eff_key, gemini_model=eff_model, business_name=brand,
                    brief=brief, history=history,
                    client_context=_client_context_loader(
                        profile, bool(clerk_user_id) and not is_demo, page_summary,
                        niche_profile, audience_profile, custom_topics),
                    label="build_topic_pool",
                )
                topics = shown_topics(built["pool"])
                wf_update(workflow_id, topic_pool=built["pool"], topic_batch_id=built["batch_id"],
                          topic_page=1, topic_batch_offset=0,
                          topic_run_context={"brief": brief, "is_demo": bool(is_demo)})
                logger.info("research_and_send_topics: WF %s — v2 pool %s: %s",
                            workflow_id, built["batch_id"], json.dumps(built["report"])[:1500])
            except Exception as exc:
                logger.warning("research_and_send_topics: WF %s — v2 engine failed, "
                               "using the Phase 1 path: %s", workflow_id, exc)
                topics = None

        if topics is None:
            avoid_history = wf_get_recent_topic_history(clerk_user_id, limit=10)
            # Retried: a single dropped connection to the model API used to cost
            # this client their whole run, silently. See _retry_transient().
            topics = _retry_transient(
                suggest_simple_topics,
                website_name     = brand,
                api_key          = eff_key,
                gemini_model     = eff_model,
                count            = 5,
                avoid_history    = avoid_history,
                context          = page_summary,
                niche_profile    = niche_profile,
                audience_profile = audience_profile,
                custom_topics    = custom_topics,
                engine_v2        = _topic_engine_v2(),
                label            = "suggest_simple_topics",
            )
        if not topics:
            raise ValueError("Topic suggestion returned no topics")

        wf_update(workflow_id, topics=topics)

        if _TMPL_GREETING:
            insight = generate_domain_insight(brand, topics, eff_key, eff_model, context=page_summary)
            if insight:
                # First name only — "Good morning Navnit" reads far better
                # than a full contact name or a company name in a salutation.
                # "there" covers admin demos, where the only inputs are the
                # prospect's number and URL, so no name exists to use. An
                # empty string is not an option: Twilio rejects blank
                # template variables outright.
                first = (contact_name or "").strip().split(" ")[0]
                _wa_send_template(phone, _TMPL_GREETING, {
                    "1": first.title() if first else "there",
                    "2": brand,
                    "3": insight,
                })

        # Always send the UTILITY consent ping first and STOP here — every
        # run, automatic or admin-triggered, not just numbers we think are
        # "cold". The topics-list template is MARKETING-categorised, and
        # Meta throttles marketing templates per-recipient based on its own
        # continuously-reassessed engagement score — a number that engaged
        # fine last week can still get silently `undelivered` (Twilio 63049)
        # today. A one-time "has this number ever replied before" check
        # (the previous approach) can't catch that; sending the Utility ping
        # unconditionally sidesteps the marketing-throttle entirely, every
        # time. The topics are already saved on the workflow; main.py's
        # webhook handler sends them the moment this number replies (the
        # session_pending branch), by which point their reply has opened
        # the 24h window and delivery is no longer template-category
        # dependent.
        # Prefer the approved opening template with Show my topics / Not this
        # week buttons; fall back to the older consent ping if it isn't set
        # up yet or its send fails.
        ping_sid = None
        if _TMPL_OPENING:
            ping_sid = _wa_send_template(
                phone, _TMPL_OPENING, _opening_variables(contact_name, brand, tz_name),
            )
        if not ping_sid and _TMPL_TOPIC_SID:
            ping_sid = _wa_send_template(phone, _TMPL_TOPIC_SID)
        if _TMPL_OPENING or _TMPL_TOPIC_SID:
            if ping_sid:
                wf_update(workflow_id, status="session_pending")
                _wa_poll_delivery(ping_sid, workflow_id)
                logger.info(
                    "research_and_send_topics: WF %s — cold number, consent ping sent, "
                    "awaiting reply before topics", workflow_id,
                )
                return
            # Ping failed to send at all — fall through and try the normal
            # path rather than stranding the run with nothing delivered.
            logger.warning(
                "research_and_send_topics: WF %s — consent ping send failed, "
                "falling back to direct topic send", workflow_id,
            )

        sid = None
        if _topic_picker_v2(phone):
            sid = send_topic_page(phone, wf_get(workflow_id) or {"topics": topics, "website_name": brand}, 1)
        if not sid and _TMPL_TOPICS_LIST:
            variables = {str(i + 1): topics[i]["title"] for i in range(min(5, len(topics)))}
            sid = _wa_send_template(phone, _TMPL_TOPICS_LIST, variables)
        if not sid:
            lines = [f"{i + 1}. {t['title']}" for i, t in enumerate(topics)]
            sid = _wa_send_free_form(
                phone,
                "Here are 5 blog topics for your website:\n\n"
                + "\n".join(lines)
                + "\n\nReply with a number (1-5) to select your topic.",
            )
        if not sid:
            wf_update(workflow_id, status="error")
            logger.error("research_and_send_topics: topics-list send failed — WF %s", workflow_id)
            return

        wf_update(workflow_id, status="waiting_selection")
        _wa_poll_delivery(sid, workflow_id)
        logger.info("research_and_send_topics: WF %s ready — %d topics", workflow_id, len(topics))
    except Exception as exc:
        logger.error("research_and_send_topics failed — WF %s: %s", workflow_id, exc)
        wf_update(workflow_id, status="error", error_detail=f"topic generation failed: {exc}"[:400])
        # Tell the client. This previously returned silently, so a failed run
        # was indistinguishable from "we just didn't send anything today" —
        # which is how 18 errored workflows accumulated on one account without
        # anyone noticing. Unlike a DELIVERY failure, WhatsApp itself is
        # working here (it was generation that broke), so this message can
        # actually arrive. Best-effort: _wa_send_free_form swallows its own
        # errors, so a failed notification never masks the original failure.
        _wa_send_free_form(
            phone,
            "⚠️ We hit a problem preparing your content today and couldn't get your "
            "topics out. Nothing was published. We've logged it and you'll be back on "
            "your normal schedule next run — or reply here and we'll start a fresh one now.",
        )


# ── Blog generation + WhatsApp preview ───────────────────────────────────────
def generate_and_send_blog(
    workflow_id:  str,
    api_key:      str = "",
    gemini_model: str = "",
) -> None:
    """
    Background task: generate a full SEO blog for the user-selected topic,
    store it in the workflow record, then send a WhatsApp preview asking for
    APPROVE / REJECT.

    Called from the webhook handler in main.py (Phase 4) via FastAPI
    BackgroundTasks after the user replies with a topic number (1-5).

    Delegates to ai_content_service.run_content_generation() — no Gemini
    prompt duplication with the existing /api/generate/blog route.
    """
    wf = wf_get(workflow_id)
    if not wf:
        logger.error("generate_and_send_blog: workflow %s not found", workflow_id)
        return

    topic      = wf["selected_topic"]
    website    = wf["website_name"]
    phone      = wf["user_phone"]
    eff_key    = api_key or _GEMINI_API_KEY
    eff_model  = gemini_model or _GEMINI_MODEL

    # Plan-based feature gating is disabled for now — every client gets full
    # podcast access regardless of plan value.
    features = {"podcast": True}

    # The Topic Research Agent's rich card (primary_keyword, secondary_keywords,
    # content_angle) for the selected topic — looked up by index rather than
    # threaded through extra DB columns, since `topics` already stores the
    # full cards and `selected_index` already tracks which one was picked.
    topic_card: dict = {}
    topics_list = wf.get("topics") or []
    sel_idx     = wf.get("selected_index", -1)
    if isinstance(topics_list, list) and 0 <= sel_idx < len(topics_list):
        card = topics_list[sel_idx]
        if isinstance(card, dict):
            topic_card = card

    seo_keywords = []
    if topic_card.get("primary_keyword"):
        seo_keywords.append(topic_card["primary_keyword"])
    seo_keywords.extend(topic_card.get("secondary_keywords") or [])
    content_angle = topic_card.get("content_angle", "")

    try:
        internal_links = db_list_published_content(wf.get("clerk_user_id", ""), "blog", limit=8)
    except Exception as exc:
        logger.warning("generate_and_send_blog: internal-link lookup failed: %s", exc)
        internal_links = []

    try:
        wf_update(workflow_id, status="generating")

        # Topic Engine v2, second (deep) check: fetch the picked topic's real
        # source pages and keep only facts quoted word for word from them.
        # The writer then cites only those pages and may state only those
        # figures. verify_topic_evidence never raises — an empty pack just
        # means the article states no specific figures.
        evidence_pack = None
        if _topic_engine_v2():
            evidence_pack = verify_topic_evidence(
                topic_card or {"title": topic}, website, eff_key, eff_model,
            )
            wf_update(workflow_id, topic_evidence=evidence_pack)

        # Retried for the same reason as topic generation: the client has
        # already picked a topic by this point, so losing the run to one
        # transient API error is the most annoying possible failure.
        blog = _retry_transient(
            run_content_generation,
            topic          = topic,
            keywords       = seo_keywords,
            website_name   = website,
            tone           = "professional",
            api_key        = eff_key,
            target_words   = 800,
            gemini_model   = eff_model,
            content_angle  = content_angle,
            internal_links = internal_links,
            evidence_pack  = evidence_pack,
            label          = "run_content_generation",
        )

        # ONE shared hero image for the whole run — bold, headline-baked,
        # Instagram-style (the "instagram" spec is exactly this: a punchy
        # headline burned into the image itself, not a text-free background)
        # generated once at "high" quality and reused for the blog cover,
        # Instagram, Twitter, and LinkedIn's post image, instead of a
        # separate generation (and separate cost) per platform. Uploaded to
        # durable object storage first (the same store podcast audio uses;
        # this is what published_content.cover_image_url serves forever, so
        # it needs to still resolve months later). Zernio's presign flow is
        # only a fallback for when that store isn't configured — its own
        # storage path is literally named "temp" and isn't meant for a URL a
        # public website embeds indefinitely.
        # Fetch real reference photos relevant to this topic so the hero
        # image can be composed from real references instead of an invented
        # abstract graphic: a precise Wikipedia lookup if the topic names a
        # real, well-known person/company, topped up with real Wikimedia
        # Commons photos matched to the topic generally (e.g. a real data-
        # center photo for an on-prem-infra post). reference_images comes
        # back empty on total failure and generate_social_image() below
        # falls back to its existing abstract-graphic behavior unchanged.
        reference_images: list = []
        blog_cover_url = ""
        social_image_url = ""
        v2_images = None
        if _image_engine_v2():
            v2_images = _run_image_engine_v2(wf, workflow_id, topic, topic_card, blog, website,
                                             eff_key, eff_model)
            blog_cover_url = v2_images["cover_url"]
            social_image_url = v2_images["social_url"]
        if v2_images is None:   # previous engine, unchanged
            try:
                meta_desc = blog.get("meta_description", "")
                entities = extract_topic_entities(eff_key, topic, meta_desc, eff_model)
                reference_images = fetch_reference_images(
                    entities, gemini_api_key=eff_key, topic=topic, snippet=meta_desc, gemini_model=eff_model,
                )
            except Exception as exc:
                logger.warning("generate_and_send_blog: reference image lookup failed: %s", exc)

            try:
                img_result = generate_social_image(
                    _OPENAI_API_KEY, "instagram", topic,
                    post_text=blog.get("meta_description", ""), website_name=website,
                    quality="high", reference_images=reference_images,
                )
                if img_result:
                    b64, mime = img_result
                    import base64 as _b64
                    cover_bytes = _b64.b64decode(b64)
                    blog_cover_url = media_upload_image(cover_bytes, f"{workflow_id}-cover.png", mime) or ""
                    if not blog_cover_url and _ZERNIO_API_KEY:
                        blog_cover_url = upload_media(
                            _ZERNIO_API_KEY, cover_bytes, f"{workflow_id}-cover.png", mime,
                        ) or ""
            except Exception as exc:
                logger.warning("generate_and_send_blog: hero image generation failed: %s", exc)

        # Adapt the blog into a LinkedIn post now — on OpenAI, unlike the
        # blog body above which just ran on Gemini. Published later on
        # WhatsApp approval (see main.py webhook). Best-effort: a failure
        # here falls back to a caption-only publish rather than blocking the
        # approval flow.
        linkedin_post          = ""
        twitter_post           = ""
        instagram_post         = ""
        google_business_post   = ""
        google_business_cta    = ""
        google_business_image_url = ""
        facebook_post          = ""
        facebook_image_url     = ""
        try:
            oa_client.configure(api_key=_OPENAI_API_KEY)
            li_model = oa_client.GenerativeModel(_OPENAI_MODEL)
            linkedin_post = generate_social_post(
                li_model, "linkedin", topic,
                blog.get("article_content", ""), website,
            )
        except Exception as exc:
            logger.warning("generate_and_send_blog: LinkedIn post generation failed: %s", exc)

        # Twitter/Instagram — same generation call already used for LinkedIn,
        # just unused platforms until now. Best-effort: a failure here just
        # means that platform gets skipped at publish time, same as LinkedIn.
        try:
            twitter_post = generate_social_post(
                li_model, "twitter_auto", topic, blog.get("article_content", ""), website,
            )
        except Exception as exc:
            logger.warning("generate_and_send_blog: Twitter post generation failed: %s", exc)
        try:
            instagram_post = generate_social_post(
                li_model, "instagram", topic, blog.get("article_content", ""), website,
            )
        except Exception as exc:
            logger.warning("generate_and_send_blog: Instagram post generation failed: %s", exc)

        # Instagram reuses the shared hero image generated above (it was
        # already built in the Instagram style — headline baked in) rather
        # than paying for a second, near-identical generation.
        instagram_image_url = blog_cover_url
        if v2_images is not None:
            # v2: Instagram and Facebook share the square hook image; the
            # cover is text-free landscape key art.
            instagram_image_url = v2_images["square_url"]
            facebook_image_url = v2_images["square_url"]

        # Facebook — same dedicated-graphic pattern as Instagram (a headline
        # baked into the image itself, not the text-free blog cover), since
        # a Facebook feed post is also a standalone unit with no separate
        # website overlay.
        try:
            facebook_post = generate_social_post(
                li_model, "facebook", topic, blog.get("article_content", ""), website,
            )
        except Exception as exc:
            logger.warning("generate_and_send_blog: Facebook post generation failed: %s", exc)

        if facebook_post and v2_images is None:
            try:
                fb_result = generate_social_image(
                    _OPENAI_API_KEY, "facebook", topic,
                    post_text=facebook_post, website_name=website,
                    reference_images=reference_images,
                )
                if fb_result and _ZERNIO_API_KEY:
                    fbb64, fbmime = fb_result
                    import base64 as _b64
                    facebook_image_url = upload_media(
                        _ZERNIO_API_KEY, _b64.b64decode(fbb64), f"{workflow_id}-facebook.png", fbmime,
                    ) or ""
            except Exception as exc:
                logger.warning("generate_and_send_blog: Facebook image generation failed: %s", exc)

        # Google Business Profile post — front-loaded local hook + a
        # model-chosen CTA, grounded in the client's service_area if they
        # set one during onboarding/Settings. A dedicated photo-style image
        # (no baked-in text — see social_image_generator's google_business
        # spec) rather than reusing the blog cover, since GBP shows the
        # image directly beside real customer photos on Search/Maps.
        try:
            from business_profiles_db import db_get_business_profile
            biz_profile = db_get_business_profile(wf.get("clerk_user_id", "")) or {}
            gbp_result = generate_google_business_post(
                li_model, topic, blog.get("article_content", ""), website,
                service_area=biz_profile.get("service_area", ""),
            )
            google_business_post = gbp_result.get("text", "")
            google_business_cta  = gbp_result.get("cta_type", "")
        except Exception as exc:
            logger.warning("generate_and_send_blog: Google Business post generation failed: %s", exc)

        if google_business_post and v2_images is not None:
            try:
                import image_engine
                gbp_png, gbp_meta = image_engine.make_gbp_image(
                    openai_client=_openai_image_client(), topic=topic, post_text=google_business_post,
                    kit=v2_images["kit"], history=[], fonts=_fonts(), logo_fetch=_brand_logo_fetch,
                )
                v2_images["meta"]["gbp"] = gbp_meta
                if gbp_png:
                    google_business_image_url = _store_image(gbp_png, f"{workflow_id}-gbp.png")
            except Exception as exc:
                logger.warning("generate_and_send_blog: v2 Google Business image failed: %s", exc)
        elif google_business_post:
            try:
                gbp_img_result = generate_social_image(
                    _OPENAI_API_KEY, "google_business", topic,
                    post_text=google_business_post, website_name=website,
                )
                if gbp_img_result and _ZERNIO_API_KEY:
                    gbb64, gbmime = gbp_img_result
                    import base64 as _b64
                    google_business_image_url = upload_media(
                        _ZERNIO_API_KEY, _b64.b64decode(gbb64), f"{workflow_id}-gbp.png", gbmime,
                    ) or ""
            except Exception as exc:
                logger.warning("generate_and_send_blog: Google Business image generation failed: %s", exc)

        # Generate a companion podcast episode from the same blog — script,
        # then TTS audio, hosted in shared object storage so its URL doubles
        # as the WhatsApp preview media_url for every client (not just one).
        podcast_script_json     = ""
        podcast_audio_url       = ""
        podcast_audio_mime      = ""
        podcast_status          = "skipped"
        if features["podcast"]:
            try:
                # Podcast (script + audio) runs on Gemini, same as blog —
                # its own model instance since li_model above is OpenAI
                # (posts only).
                genai.configure(api_key=eff_key)
                podcast_model = genai.GenerativeModel(eff_model)
                script = generate_podcast_script(
                    # 5 minutes, not 10. TTS is billed per second of synthesised
                    # audio (25 tokens/sec), which made it the single largest
                    # line in a pipeline run — larger than the article, every
                    # social post and both images combined. Halving it takes
                    # roughly a quarter off the cost of every scheduled run,
                    # and a 5-minute companion episode is the better format for
                    # a daily brief anyway.
                    podcast_model, topic, website, duration_minutes=5,
                    blog_content=blog.get("article_content", ""),
                )
                audio_result = generate_audio(script_to_speech_text(script), eff_key)
                if audio_result:
                    import base64 as _b64
                    audio_bytes = _b64.b64decode(audio_result["audio"])
                    mime = "audio/wav" if audio_result["format"] == "wav" else "audio/mpeg"
                    ext  = "wav" if audio_result["format"] == "wav" else "mp3"

                    podcast_audio_url = upload_audio(audio_bytes, f"{workflow_id}.{ext}", mime) or ""

                    if podcast_audio_url:
                        podcast_script_json = json.dumps(script)
                        podcast_audio_mime  = mime
                        podcast_status      = "ready"
                    else:
                        logger.warning(
                            "generate_and_send_blog: no audio host available for WF %s "
                            "(media_storage unconfigured)", workflow_id,
                        )
                        podcast_status = "error"
                else:
                    podcast_status = "error"
            except Exception as exc:
                logger.warning("generate_and_send_blog: podcast generation failed: %s", exc)
                podcast_status = "error"

        # The client chose a different topic ("2" after a double tap) while
        # this one was being written: this draft is never shown; that topic
        # is written instead.
        if take_queued_switch(workflow_id, phone):
            return

        wf_update(
            workflow_id,
            blog_json                 = blog,
            blog_cover_url             = blog_cover_url,
            linkedin_post              = linkedin_post,
            twitter_post               = twitter_post,
            instagram_post             = instagram_post,
            instagram_image_url        = instagram_image_url,
            google_business_post       = google_business_post,
            google_business_cta        = google_business_cta,
            google_business_image_url  = google_business_image_url,
            facebook_post              = facebook_post,
            facebook_image_url         = facebook_image_url,
            podcast_script             = podcast_script_json,
            podcast_audio_path         = podcast_audio_url,
            podcast_audio_mime         = podcast_audio_mime,
            podcast_generation_status  = podcast_status,
            status                     = "preview_sent",
            **({"social_image_url": social_image_url, "image_meta": v2_images["meta"]}
               if v2_images is not None else {}),
        )

        seo_title = blog.get("seo_title", topic)
        meta_desc = blog.get("meta_description", "")
        excerpt   = (blog.get("article_content") or "")[:400]

        previews = []
        li_tw_image = social_image_url or blog_cover_url
        if blog_cover_url:
            cover_label = "🖼️ Blog cover image"
            if v2_images is not None and v2_images["meta"].get("fallbacks"):
                cover_label += "\n_(AI images unavailable this run — on-brand cards used instead)_"
            previews.append((cover_label, blog_cover_url))
        previews.append((
            f"✦ *Blog Preview*\n\n"
            f"*{seo_title}*\n\n"
            f"_{meta_desc}_\n\n"
            f"{excerpt}...\n\n"
            f"Ref: #{workflow_id}",
            "",
        ))
        # LinkedIn/Twitter caption previews — so the reviewer sees exactly
        # what will be published, including the shared hero image that goes
        # out attached to both.
        if linkedin_post:
            previews.append((f"🔗 *LinkedIn Post Preview*\n\n{linkedin_post}", li_tw_image))
        if twitter_post:
            previews.append((f"🐦 *Twitter/X Post Preview*\n\n{twitter_post}", li_tw_image))
        if instagram_post:
            previews.append((f"📸 *Instagram Post Preview*\n\n{instagram_post}", instagram_image_url))
        if facebook_post:
            previews.append((f"👍 *Facebook Post Preview*\n\n{facebook_post}", facebook_image_url))
        if google_business_post:
            cta_label = google_business_cta.replace("_", " ").title() if google_business_cta else "Learn More"
            previews.append((
                f"📍 *Google Business Profile Preview* (button: {cta_label})\n\n{google_business_post}",
                google_business_image_url,
            ))
        # Podcast preview — the generated episode audio, sent as a WhatsApp
        # voice/audio message using the same URL that will be republished to
        # the website's CMS at approval time.
        if podcast_audio_url:
            previews.append(("🎙️ Podcast preview attached — companion episode generated from this blog.",
                             podcast_audio_url))

        preview_sids = _wa_send_previews_in_order(phone, previews, workflow_id)
        # Approve / Reject must be the LAST message the client sees: hold it
        # until every preview has settled (bounded — see _PREVIEW_SETTLE_WAIT).
        if not _wa_wait_settled(preview_sids, _PREVIEW_SETTLE_WAIT):
            logger.info("WF %s: not every preview settled within %ss — sending Approve/Reject anyway",
                        workflow_id, _PREVIEW_SETTLE_WAIT)

        # Approve / Reject buttons when configured (sent minutes after the
        # client picked a topic, so the 24h window is open); the typed
        # prompt below stays the fallback and typed replies keep working.
        sid = None
        if _CONTENT_DECISION_V3 or _CONTENT_DECISION:
            sid = _wa_send_template(phone, _CONTENT_DECISION_V3 or _CONTENT_DECISION, {
                "1": _one_line(seo_title, 200) or _one_line(topic, 200) or "your new post",
                "2": workflow_id,
            })
        if not sid:
            decision_prompt = (
                f"Reply *APPROVE* to publish\n"
                f"Reply *REJECT <reason>* to decline\n"
                f"Reply *CHANGE* to pick a different topic\n\n"
                f"Ref: #{workflow_id}"
            )
            sid = _wa_send_free_form(phone, decision_prompt)
        if sid:
            _wa_poll_delivery(sid, workflow_id)
            wf_update(workflow_id, status="waiting_approval")
            # "2" arrived while the previews were going out: switch now.
            take_queued_switch(workflow_id, phone)
        else:
            wf_update(workflow_id, status="error")
            logger.error("generate_and_send_blog: preview send failed for WF %s", workflow_id)

    except Exception as exc:
        logger.error("generate_and_send_blog WF %s: %s", workflow_id, exc)
        wf_update(workflow_id, status="error", error_detail=f"blog generation failed: {exc}"[:400])
        # The client picked a topic and is now waiting on a draft that will
        # never arrive — the worst point in the flow to go silent. Same
        # reasoning as research_and_send_topics: WhatsApp is working here, it
        # was generation that failed, so this message can actually land.
        _wa_send_free_form(
            phone,
            "⚠️ We hit a problem writing that post and couldn't finish it. Nothing was "
            "published. Reply START and we'll send you a fresh set of topics to pick from.",
        )


def publish_workflow_to_linkedin(workflow_id: str) -> dict:
    """
    Publish an approved workflow's LinkedIn post — to the connected company
    page if one is selected, otherwise directly to the connected personal
    LinkedIn profile (organization_urn is optional for Zernio's publish API;
    a company page is a nice-to-have, not a hard requirement, since not every
    business has one set up).
    Called from the webhook handler in main.py right after a WhatsApp APPROVE.
    Never raises — returns {"success": bool, "error": str} for the caller to
    relay back to the user over WhatsApp.
    """
    wf = wf_get(workflow_id)
    if not wf:
        return {"success": False, "error": "workflow not found"}

    post_text = wf.get("linkedin_post", "")
    if not post_text:
        return {"success": False, "error": "no LinkedIn post was generated for this blog"}

    clerk_user_id = wf.get("clerk_user_id", "")
    zr_profile    = db_get_zernio_profile(clerk_user_id) if clerk_user_id else None
    if not zr_profile or not zr_profile.get("account_id"):
        return {"success": False, "error": "LinkedIn account not connected"}

    if not _ZERNIO_API_KEY:
        return {"success": False, "error": "Zernio not configured"}

    result = _zernio_publish(
        _ZERNIO_API_KEY, zr_profile["account_id"], zr_profile["organization_urn"], post_text,
        image_url = wf.get("social_image_url") or wf.get("blog_cover_url", ""),
    )
    if result.get("success"):
        wf_update(workflow_id, linkedin_urn=result.get("post_id", ""))
    return result


def publish_workflow_to_twitter(workflow_id: str) -> dict:
    """
    Publish an approved workflow's tweet plus the shared hero image, if a
    Twitter account is connected.
    Never raises — returns {"success": bool, "error": str}.
    """
    wf = wf_get(workflow_id)
    if not wf:
        return {"success": False, "error": "workflow not found"}

    post_text = wf.get("twitter_post", "")
    if not post_text:
        return {"success": False, "error": "no Twitter post was generated for this blog"}

    clerk_user_id = wf.get("clerk_user_id", "")
    zr_profile    = db_get_zernio_profile(clerk_user_id) if clerk_user_id else None
    if not zr_profile or not zr_profile.get("twitter_account_id"):
        return {"success": False, "error": "Twitter not connected"}
    if not _ZERNIO_API_KEY:
        return {"success": False, "error": "Zernio not configured"}

    from zernio_service import publish_post as _zernio_publish_post
    return _zernio_publish_post(
        _ZERNIO_API_KEY, "twitter", zr_profile["twitter_account_id"], post_text,
        image_url=wf.get("social_image_url") or wf.get("blog_cover_url", ""),
    )


def publish_workflow_to_instagram(workflow_id: str) -> dict:
    """
    Publish an approved workflow's Instagram caption, if an Instagram account
    is connected. Instagram requires media on every post — uses the shared
    hero image generated once for the whole run (see generate_and_send_blog).
    Never raises — returns {"success": bool, "error": str}.
    """
    wf = wf_get(workflow_id)
    if not wf:
        return {"success": False, "error": "workflow not found"}

    post_text = wf.get("instagram_post", "")
    if not post_text:
        return {"success": False, "error": "no Instagram caption was generated for this blog"}
    image_url = wf.get("instagram_image_url") or wf.get("blog_cover_url", "")
    if not image_url:
        return {"success": False, "error": "no cover image available — Instagram requires media"}

    clerk_user_id = wf.get("clerk_user_id", "")
    zr_profile    = db_get_zernio_profile(clerk_user_id) if clerk_user_id else None
    if not zr_profile or not zr_profile.get("instagram_account_id"):
        return {"success": False, "error": "Instagram not connected"}
    if not _ZERNIO_API_KEY:
        return {"success": False, "error": "Zernio not configured"}

    from zernio_service import publish_post as _zernio_publish_post
    return _zernio_publish_post(
        _ZERNIO_API_KEY, "instagram", zr_profile["instagram_account_id"], post_text,
        image_url=image_url,
    )


def publish_workflow_to_google_business(workflow_id: str) -> dict:
    """
    Publish an approved workflow's Google Business Profile post, if a
    location is connected. Always attaches the dedicated GBP graphic when one
    was generated (a photo-style image, not the blog cover — see
    social_image_generator.py's google_business spec) and carries through the
    model-chosen CTA button type.
    Never raises — returns {"success": bool, "error": str}.
    """
    wf = wf_get(workflow_id)
    if not wf:
        return {"success": False, "error": "workflow not found"}

    post_text = wf.get("google_business_post", "")
    if not post_text:
        return {"success": False, "error": "no Google Business post was generated for this blog"}

    clerk_user_id = wf.get("clerk_user_id", "")
    zr_profile    = db_get_zernio_profile(clerk_user_id) if clerk_user_id else None
    if not zr_profile or not zr_profile.get("googlebusiness_account_id"):
        return {"success": False, "error": "Google Business Profile not connected"}
    if not _ZERNIO_API_KEY:
        return {"success": False, "error": "Zernio not configured"}

    from zernio_service import publish_post as _zernio_publish_post
    result = _zernio_publish_post(
        _ZERNIO_API_KEY, "googlebusiness", zr_profile["googlebusiness_account_id"], post_text,
        image_url=wf.get("google_business_image_url", ""),
        cta_type=wf.get("google_business_cta", "") or "LEARN_MORE",
    )
    if result.get("success"):
        wf_update(workflow_id, google_business_post_id=result.get("post_id", ""))
    return result


def publish_workflow_to_facebook(workflow_id: str) -> dict:
    """
    Publish an approved workflow's Facebook post, if a Page is connected.
    Attaches the dedicated headline-baked Facebook graphic when one was
    generated, falling back to the blog cover only if that generation failed.
    Never raises — returns {"success": bool, "error": str}.
    """
    wf = wf_get(workflow_id)
    if not wf:
        return {"success": False, "error": "workflow not found"}

    post_text = wf.get("facebook_post", "")
    if not post_text:
        return {"success": False, "error": "no Facebook post was generated for this blog"}

    clerk_user_id = wf.get("clerk_user_id", "")
    zr_profile    = db_get_zernio_profile(clerk_user_id) if clerk_user_id else None
    if not zr_profile or not zr_profile.get("facebook_account_id"):
        return {"success": False, "error": "Facebook Page not connected"}
    if not _ZERNIO_API_KEY:
        return {"success": False, "error": "Zernio not configured"}

    image_url = wf.get("facebook_image_url") or wf.get("blog_cover_url", "")

    from zernio_service import publish_post as _zernio_publish_post
    result = _zernio_publish_post(
        _ZERNIO_API_KEY, "facebook", zr_profile["facebook_account_id"], post_text,
        image_url=image_url,
    )
    if result.get("success"):
        wf_update(workflow_id, facebook_post_id=result.get("post_id", ""))
    return result


def _estimate_read_time(text: str) -> str:
    words = len((text or "").split())
    minutes = max(1, round(words / 200))
    return f"{minutes} min read"


def _cover_alt_text(title: str, brand: str = "") -> str:
    """
    Descriptive alt text for a post's hero image.

    Deliberately DESCRIBES the image rather than repeating the target
    keywords: alt text is an accessibility feature first, and keyword-stuffed
    alt is a documented spam signal, so a keyword dump here would cost more
    than the empty string it replaces. These heroes are generated as abstract
    editorial illustrations of the post's subject, so naming them as such is
    both accurate and useful to a screen reader.

    Derived from the title we already have — no extra model call, so this
    adds no cost or latency to the publish path.
    """
    title = " ".join((title or "").split()).strip(" .")
    if not title:
        return f"Illustration for an article by {brand}".strip() if brand else "Article illustration"
    alt = f"Editorial illustration for the article '{title}'"
    if brand:
        alt += f" by {brand}"
    return alt[:280]


def publish_workflow_to_public_api(workflow_id: str) -> dict:
    """
    Write the approved workflow's blog (and podcast, if generated) into the
    shared published_content table — this is what every client's own website
    fetch() and the embed widget (static/embed.js) read from. Unconditional
    for every client — this is the "connect your own website" delivery path.
    Never raises — returns {"success": bool, "blog": ..., "podcast": ...}.
    """
    wf = wf_get(workflow_id)
    if not wf:
        return {"success": False, "error": "workflow not found"}
    clerk_user_id = wf.get("clerk_user_id", "")
    if not clerk_user_id:
        return {"success": False, "error": "workflow has no owning client"}

    blog = wf.get("blog_json") or {}
    results: dict = {"blog": None, "podcast": None}

    article_md = blog.get("article_content", "")
    if article_md:
        try:
            content_html = _markdown.markdown(article_md, extensions=["extra"])
            rec = db_upsert_published_content(
                clerk_user_id, "blog",
                blog.get("seo_title") or wf.get("selected_topic", ""),
                workflow_id=workflow_id,
                excerpt=blog.get("meta_description", ""),
                content_html=content_html,
                cover_image_url=wf.get("blog_cover_url", ""),
                cover_image_alt=_cover_alt_text(
                    blog.get("seo_title") or wf.get("selected_topic", ""),
                    wf.get("website_name", ""),
                ),
                read_time=_estimate_read_time(article_md),
                author=wf.get("website_name", ""),
                faq=blog.get("faq") or [],
            )
            results["blog"] = {"success": bool(rec)}
        except Exception as exc:
            logger.warning("publish_workflow_to_public_api: blog failed — WF %s: %s", workflow_id, exc)
            results["blog"] = {"success": False, "error": str(exc)}

    if wf.get("podcast_generation_status") == "ready":
        script = {}
        try:
            script = json.loads(wf.get("podcast_script") or "{}")
        except Exception:
            pass
        try:
            rec = db_upsert_published_content(
                clerk_user_id, "podcast",
                script.get("episode_title") or wf.get("selected_topic", ""),
                workflow_id=workflow_id,
                excerpt=script.get("episode_description", ""),
                cover_image_url=wf.get("blog_cover_url", ""),
                audio_url=wf.get("podcast_audio_path", ""),
                duration=script.get("duration_estimate", ""),
                author=wf.get("website_name", ""),
            )
            results["podcast"] = {"success": bool(rec)}
        except Exception as exc:
            logger.warning("publish_workflow_to_public_api: podcast failed — WF %s: %s", workflow_id, exc)
            results["podcast"] = {"success": False, "error": str(exc)}

    return {"success": True, **results}


def notify_publish_results(workflow_id: str, phone: str) -> None:
    """
    Background task: publish the approved workflow everywhere it's configured
    to go — LinkedIn company page (Zernio), the shared multi-tenant public
    content API (every client, read by their own site's fetch()/embed
    widget), and every other connected social platform — then send one
    consolidated WhatsApp summary. Runs after the immediate "Blog approved!"
    reply so the webhook itself stays fast.

    A demo account (plan == "demo") only ever gets the social side of this:
    blog/podcast-to-website and Google Business Profile are skipped outright
    (not attempted, not just hidden from the summary) — those come with a
    real plan.
    """
    wf = wf_get(workflow_id) or {}
    clerk_user_id = wf.get("clerk_user_id", "")

    # A demo account (plan == "demo") only ever publishes to social —
    # blog/podcast-to-website and Google Business Profile are reserved for
    # real plans, both gated below off this one flag. Does NOT affect the
    # admin's separate ad-hoc is_demo panel: an admin-run demo's
    # clerk_user_id is the ADMIN's own account, which is never plan=="demo".
    from business_profiles_db import db_get_business_profile
    profile = db_get_business_profile(clerk_user_id) if clerk_user_id else None
    is_demo = bool(profile and profile.get("plan") == "demo")

    li_result = publish_workflow_to_linkedin(workflow_id)

    blog_result = None
    podcast_result = None
    if not is_demo:
        public_api_result = publish_workflow_to_public_api(workflow_id)
        blog_result = public_api_result.get("blog") or {"success": False, "error": "not generated"}
        if wf.get("podcast_generation_status") == "ready":
            podcast_result = public_api_result.get("podcast") or {"success": False, "error": "not generated"}

    zr_profile    = db_get_zernio_profile(clerk_user_id) if clerk_user_id else None
    twitter_result   = publish_workflow_to_twitter(workflow_id)   if zr_profile and zr_profile.get("twitter_account_id")   else None
    instagram_result = publish_workflow_to_instagram(workflow_id) if zr_profile and zr_profile.get("instagram_account_id") else None
    gbp_result = (
        publish_workflow_to_google_business(workflow_id)
        if zr_profile and zr_profile.get("googlebusiness_account_id") and not is_demo else None
    )
    facebook_result = (
        publish_workflow_to_facebook(workflow_id)
        if zr_profile and zr_profile.get("facebook_account_id") else None
    )

    def _line(label: str, result: dict) -> str:
        return f"{label}: " + ("✅ Published" if result.get("success") else f"❌ {result.get('error', 'failed')}")

    lines = [
        "📣 *Publish results*",
        _line("🔗 LinkedIn", li_result),
    ]
    if blog_result is not None:
        lines.append(_line("🌐 Blog (website)", blog_result))
    if podcast_result is not None:
        lines.append(_line("🎙️ Podcast (website)", podcast_result))
    if twitter_result is not None:
        lines.append(_line("🐦 Twitter/X", twitter_result))
    if instagram_result is not None:
        lines.append(_line("📸 Instagram", instagram_result))
    if gbp_result is not None:
        lines.append(_line("📍 Google Business", gbp_result))
    if facebook_result is not None:
        lines.append(_line("👍 Facebook", facebook_result))

    if not _ctx(wf_get(workflow_id) or {}).get("is_demo"):
        lines += ["", ANOTHER_HINT]
    _wa_send_free_form(phone, "\n".join(lines))

    # ── Ad campaign proposal ──────────────────────────────────────────────────
    # Best-effort and strictly propose-only: nothing here ever calls
    # zernio_service.create_ad() — that only happens after an explicit
    # APPROVE AD reply (main.py's webhook), which re-validates budget against
    # max_ad_budget_daily independently of what's proposed here. Skipped
    # entirely if the client has no connected ad accounts, no budget ceiling
    # set, or already has a pending proposal on this number (same "one
    # pending item per phone" invariant as the workflow-approval fix).
    try:
        ad_accounts = db_get_ad_accounts(clerk_user_id) if clerk_user_id else []
        if ad_accounts and not db_find_pending_by_phone(phone):
            from business_profiles_db import db_get_business_profile
            profile = db_get_business_profile(clerk_user_id) or {}
            max_budget = profile.get("max_ad_budget_daily", 0)
            if max_budget and max_budget > 0:
                proposal = propose_ad_campaign(
                    workflow=wf,
                    niche_json=profile.get("niche_json", {}),
                    audience_json=profile.get("audience_json", {}),
                    business_name=profile.get("business_name") or wf.get("website_name", ""),
                    max_daily_budget=max_budget,
                    connected_platforms=[a["platform"] for a in ad_accounts],
                    api_key=_OPENAI_API_KEY,
                )
                if proposal:
                    campaign = db_create_ad_campaign(
                        clerk_user_id=clerk_user_id,
                        workflow_id=workflow_id,
                        phone=phone,
                        platform=proposal["platform"],
                        name=proposal["name"],
                        goal=proposal["goal"],
                        budget_amount=proposal["budget"]["amount"],
                        budget_type=proposal["budget"]["type"],
                        schedule_start=proposal["schedule"]["startDate"],
                        schedule_end=proposal["schedule"]["endDate"],
                        creative=proposal["creative"],
                        targeting=proposal["targeting"],
                        summary=proposal["summary"],
                    )
                    ad_sid = None
                    if campaign and _CONTENT_AD_PROPOSAL:
                        ad_sid = _wa_send_template(
                            phone, _CONTENT_AD_PROPOSAL, _ad_proposal_variables(proposal, campaign["id"]),
                        )
                    if campaign and not ad_sid:
                        ad_msg = (
                            f"📈 *Want to boost this as an ad?*\n\n"
                            f"{proposal['summary']}\n\n"
                            f"Platform: {proposal['platform']}\n"
                            f"Budget: ₹{proposal['budget']['amount']}/day, "
                            f"{proposal['schedule']['startDate']} to {proposal['schedule']['endDate']}\n\n"
                            f"Reply *APPROVE AD* to launch, *SET BUDGET <amount>* to adjust, "
                            f"or *REJECT AD* to skip.\n\nRef: #{campaign['id']}"
                        )
                        _wa_send_free_form(phone, ad_msg)
    except Exception as exc:
        logger.warning("ad campaign proposal failed — WF %s: %s", workflow_id, exc)


# ── Analytics/Results Agent (publish-history digest) ─────────────────────────
def send_performance_digest(phone: str, days: int = 7) -> bool:
    """
    Summarise what actually got produced/published for this client recently
    and send it over WhatsApp.

    Honesty note: this reports what we can actually see today — pipeline runs,
    what was published where, and which topics/angles were used. It does NOT
    report engagement numbers (views, likes, shares) — that requires two
    integrations this repo doesn't have yet: (1) Zernio's post-insights API
    (their OAuth scopes already request instagram_business_manage_insights,
    but no client method exists yet to call it — see zernio_service.py),
    and (2) page-view tracking on the client's own website (none exists in
    divyaNetraAi_website today). Wiring either in is straightforward once
    API access/credentials for them are available — this digest is built so
    real engagement lines can be added next to the counts below without
    restructuring it.
    """
    from datetime import datetime, timedelta, timezone

    recs = wf_get_recent_by_phone(phone, limit=20)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    recent = []
    for r in recs:
        try:
            created = datetime.fromisoformat(r["created_at"])
        except Exception:
            continue
        if created >= cutoff:
            recent.append(r)

    if not recent:
        return False

    approved = [r for r in recent if r["status"] == "approved"]
    published_blogs    = [r for r in approved if (r.get("blog_json") or {}).get("article_content")]
    published_podcasts = [r for r in approved if r.get("podcast_generation_status") == "ready"]
    published_linkedin = [r for r in approved if r.get("linkedin_urn")]

    lines = [
        f"📊 *Your last {days} days on NetraSocial*",
        f"",
        f"Pipeline runs: {len(recent)}  |  Approved & published: {len(approved)}",
        f"🌐 Blog posts live: {len(published_blogs)}",
        f"🎙️ Podcast episodes live: {len(published_podcasts)}",
        f"🔗 LinkedIn posts: {len(published_linkedin)}",
    ]
    if approved:
        lines.append("")
        lines.append("Recent topics:")
        for r in approved[:5]:
            lines.append(f"  • {r.get('selected_topic') or '(untitled)'}")

    _wa_send_free_form(phone, "\n".join(lines))
    return True


# ── Router factory ────────────────────────────────────────────────────────────
def create_router(verify_session: Callable) -> APIRouter:
    """
    Return an APIRouter with the WhatsApp pipeline endpoints.
    verify_session is injected from main.py to avoid circular imports —
    the same pattern used by all other route files in this project.
    """
    router = APIRouter()

    @router.post("/api/workflow/abandon")
    async def workflow_abandon(
        req: WorkflowAbandonRequest,
        session: dict = Depends(verify_session),
    ):
        """
        Look up whatever non-terminal workflow is currently blocking a phone
        number (same lookup workflow_start uses) and mark it rejected, without
        needing to already know its workflow_id — the proactive counterpart
        to POST /api/workflow/{id}/cancel, which requires the ID up front.
        Meant to sit right in the pipeline form, before a "start" attempt
        ever fails with a 409, not just as a reactive fix after one does.
        No-ops (success, cancelled:false) if the number isn't blocked.
        """
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        raw_phone = req.user_phone.strip()
        if not raw_phone:
            from business_profiles_db import db_get_business_profile
            profile = db_get_business_profile(clerk_user_id) or {}
            raw_phone = profile.get("whatsapp_phone", "")
        if not raw_phone:
            raise HTTPException(status_code=400, detail="No WhatsApp number on file.")
        phone = _normalize_phone(raw_phone)

        existing = wf_find_active_by_phone(phone)
        if not existing:
            return {"success": True, "cancelled": False}
        if existing.get("clerk_user_id") and existing["clerk_user_id"] != clerk_user_id and not is_super_admin(clerk_user_id):
            raise HTTPException(status_code=403, detail="Not your workflow.")

        wf_update(existing["id"], status="rejected")
        logger.info("Workflow %s abandoned via phone lookup by %s", existing["id"], clerk_user_id[:14])
        return {"success": True, "cancelled": True, "workflow_id": existing["id"]}

    @router.post("/api/workflow/start")
    @_public_content_limiter.limit(GEN_RATE_LIMIT, key_func=_authenticated_rate_key)
    async def workflow_start(
        request: Request,
        req: WorkflowStartRequest,
        background_tasks: BackgroundTasks,
        session: dict = Depends(verify_session),
    ):
        """
        Begin a WhatsApp automation pipeline:
        1. Scrape the submitted URL
        2. Generate 5 blog topic suggestions with Gemini
        3. Create a workflow record in the DB
        4. Send a consent-ping template to the user's phone (bypasses 24h session)
        5. Return the workflow_id for polling
        """
        if not DB_AVAILABLE:
            raise HTTPException(
                status_code=503,
                detail="Database not available — workflow pipeline requires persistence."
            )
        if not all([_TWILIO_SID, _TWILIO_TOKEN, _TWILIO_FROM]):
            raise HTTPException(
                status_code=400,
                detail="Twilio not configured. Add TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_FROM to .env"
            )
        # NOTE: deliberately no _TMPL_TOPIC_SID check, even though the consent
        # ping is in use again for cold numbers (_recipient_is_cold). An unset
        # TWILIO_TEMPLATE_TOPIC_SID must not hard-block a pipeline start:
        # research_and_send_topics() already treats the ping as optional and
        # falls through to a direct topic send when it isn't configured.
        # _TMPL_TOPICS_LIST isn't gated here either, for the same reason — it
        # degrades gracefully to a free-form message.

        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")

        from business_profiles_db import db_get_business_profile
        profile = db_get_business_profile(clerk_user_id) or {}

        # Manual pipeline starts are admin-only, full stop — including for a
        # client on a demo plan. A demo is exactly 2 automatic runs
        # (scheduler_service.py, gated by demo_runs_remaining in
        # business_profiles_db.db_find_due_profiles()), with no manual path
        # at all, specifically so it can't be stretched by triggering extra
        # runs on demand. Checked before the Zernio/LinkedIn requirement
        # below so a locked-out client sees the real reason, not a
        # LinkedIn-connection prompt for a feature they can't use anyway.
        if not is_super_admin(clerk_user_id):
            raise HTTPException(
                status_code=403,
                detail="Manual pipeline runs are admin-only. Your content runs automatically on your plan's schedule.",
            )

        zr_profile = db_get_zernio_profile(clerk_user_id) if clerk_user_id else None
        if not zr_profile or not zr_profile.get("account_id"):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Connect a LinkedIn account first — "
                    "use the LinkedIn card above. A company page is optional; "
                    "posts publish to your personal profile if none is selected."
                ),
            )

        own_phone = profile.get("whatsapp_phone", "")

        raw_phone = req.user_phone.strip()
        # A non-admin may only ever run the pipeline against their own
        # onboarded number — is_demo is a content-grounding flag (see
        # research_and_send_topics()), not an authorization flag, so it must
        # NOT be trusted to permit targeting someone else's WhatsApp number.
        # Admins keep the override since a shared demo number legitimately
        # belongs to a different account than whoever is running the demo.
        if (
            raw_phone
            and _normalize_phone(raw_phone) != _normalize_phone(own_phone)
            and not is_super_admin(clerk_user_id)
        ):
            raise HTTPException(status_code=403, detail="Only your own WhatsApp number can be used.")
        if not raw_phone:
            raw_phone = own_phone
        if not raw_phone:
            raise HTTPException(
                status_code=400,
                detail="No WhatsApp number on file — finish onboarding or pass user_phone explicitly.",
            )
        phone        = _normalize_phone(raw_phone)

        # Only one active (non-terminal) workflow per phone number can exist
        # at a time — incoming WhatsApp replies are matched to a workflow by
        # phone number alone (wf_find_active_by_phone), so starting a second
        # pipeline on the same number before the first finishes causes every
        # subsequent reply to silently resolve to the wrong conversation.
        existing = wf_find_active_by_phone(phone)
        if existing:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"This WhatsApp number already has an active pipeline in progress "
                    f"(#{existing['id']}, status: {existing['status']}). "
                    f"Finish or reject it on WhatsApp before starting a new one."
                ),
            )

        url          = req.url.strip()
        website_name = (req.website_name or session.get("website_name", "")).strip()
        api_key      = _GEMINI_API_KEY
        gemini_model = _GEMINI_MODEL

        if not api_key:
            raise HTTPException(
                status_code=400,
                detail="AI API key required. Enter one in Setup, or configure the server key."
            )

        # Scrape the URL
        page = _scrape_url(url)

        # Prefer a real brand name (scraped page title) over whatever's
        # configured in Setup if that looks like a raw URL — otherwise it
        # leaks verbatim into Gemini's output as "...for https://...".
        website_name = _clean_brand_name(website_name, page.get("title", ""), url)

        # Create workflow record immediately, generate topics as a background
        # task so the HTTP request returns right away.
        workflow_id = wf_create(
            user_phone    = phone,
            url           = url,
            website_name  = website_name,
            clerk_user_id = clerk_user_id,
        )
        if not workflow_id:
            raise HTTPException(status_code=500, detail="Failed to create workflow record.")

        wf_update(
            workflow_id,
            page_title   = page["title"],
            page_summary = page["summary"],
            status       = "researching_topics",
        )

        background_tasks.add_task(
            research_and_send_topics,
            workflow_id, website_name, phone, api_key, gemini_model, page["summary"], clerk_user_id,
            is_demo=req.is_demo,
        )

        logger.info("WA pipeline started — WF %s phone %s url %s", workflow_id, phone, url)
        return {
            "success":     True,
            "workflow_id": workflow_id,
            "status":      "researching_topics",
            "topics":      [],
            "page_title":  page["title"],
        }

    @router.get("/api/workflow/{workflow_id}")
    async def workflow_status(
        workflow_id: str,
        session: dict = Depends(verify_session),
    ):
        """Poll the current state of a WhatsApp automation workflow."""
        wf = wf_get(workflow_id)
        if not wf:
            raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found.")
        # Same owner-or-admin guard as workflow_cancel below — without it any
        # authenticated user can read any client's blog, phone number, and
        # social posts just by guessing/enumerating WF- ids.
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if wf.get("clerk_user_id") and wf["clerk_user_id"] != clerk_user_id and not is_super_admin(clerk_user_id):
            raise HTTPException(status_code=403, detail="Not your workflow.")
        return wf

    @router.post("/api/workflow/{workflow_id}/cancel")
    async def workflow_cancel(
        workflow_id: str,
        session: dict = Depends(verify_session),
    ):
        """
        Manually mark a stuck (non-terminal) workflow as rejected, freeing up
        its phone number for a new /api/workflow/start call. Needed because a
        workflow only ever moves to a terminal status via a WhatsApp reply —
        if someone never replies (abandoned test, wrong number, changed their
        mind), wf_find_active_by_phone() would otherwise block that number
        forever with no way to clear it short of a direct DB edit.

        Owner-or-admin, not owner-only: the "send to a different WhatsApp
        number" override lets any account run a test against a shared demo
        number, so that number's workflow history can legitimately belong to
        a different account than whoever is stuck on it next. An admin must
        be able to clear it regardless of who created it.
        """
        wf = wf_get(workflow_id)
        if not wf:
            raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found.")
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if wf.get("clerk_user_id") and wf["clerk_user_id"] != clerk_user_id and not is_super_admin(clerk_user_id):
            raise HTTPException(status_code=403, detail="Not your workflow.")
        if wf["status"] in TERMINAL_STATUSES:
            return {"success": True, "status": wf["status"]}
        wf_update(workflow_id, status="rejected")
        logger.info("Workflow %s manually cancelled by %s", workflow_id, clerk_user_id[:14])
        return {"success": True, "status": "rejected"}

    @router.post("/api/workflow/digest")
    async def send_digest(
        user_phone: str,
        days: int = 7,
        session: dict = Depends(verify_session),
    ):
        """
        Manually trigger the Analytics/Results Agent's performance digest over
        WhatsApp for a given phone number. No automatic scheduler exists yet —
        call this from an external cron, or wire one up (e.g. APScheduler) once
        real engagement-metric sources (Zernio insights, website page views)
        are also available to make the digest richer than publish counts.
        """
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        phone = _normalize_phone(user_phone)
        if not is_super_admin(clerk_user_id):
            from business_profiles_db import db_get_business_profile
            profile = db_get_business_profile(clerk_user_id) or {}
            if phone != _normalize_phone(profile.get("whatsapp_phone", "")):
                raise HTTPException(status_code=403, detail="Only your own WhatsApp number can be used.")
        sent = send_performance_digest(phone, days=days)
        if not sent:
            raise HTTPException(status_code=404, detail=f"No pipeline activity for {phone} in the last {days} days.")
        return {"success": True}

    return router
