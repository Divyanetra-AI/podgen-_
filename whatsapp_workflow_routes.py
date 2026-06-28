"""
WhatsApp Automation Pipeline — routes and helpers.

New endpoints (registered in main.py via create_router):
  POST /api/workflow/start        — begin URL→topics→blog→approval pipeline
  GET  /api/workflow/{workflow_id} — poll workflow status

Module-level helpers (also imported by main.py for webhook handling in Phase 4):
  _normalize_phone      — strip whatsapp: prefix, ensure + prefix (+NNNNNNNNNN)
  _wa_send_free_form    — non-blocking Twilio REST POST (free-form message)
  _wa_send_template     — non-blocking Twilio REST POST (pre-approved template)
  _wa_poll_delivery     — background thread: check delivery SID after delay
  _scrape_url           — BeautifulSoup page title / headings / body extraction
  _generate_topics      — Gemini: produce 5 blog topics from page content
  generate_and_send_blog — background task: full blog + WhatsApp preview

Auth: routes use the verify_session Callable injected via create_router().
Twilio: direct HTTP POST to Twilio REST (requests + HTTPBasicAuth) — non-blocking,
        unlike the blocking poll in /api/notify/whatsapp which is kept as-is.
Gemini: calls ai_content_service.run_content_generation() — no prompt duplication.
DB: uses whatsapp_workflow_db CRUD helpers — separate workflows table.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from typing import Callable, Optional

import google.generativeai as genai
import requests as _req
from bs4 import BeautifulSoup
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from requests.auth import HTTPBasicAuth

from ai_content_service import run_content_generation
from twilio_utils import _normalize_wa
from whatsapp_workflow_db import (
    wf_create,
    wf_find_active_by_phone,
    wf_get,
    wf_update,
)

logger = logging.getLogger("contentai.wa_pipeline")

# ── Twilio config ─────────────────────────────────────────────────────────────
_TWILIO_SID   = os.getenv("TWILIO_ACCOUNT_SID", "")
_TWILIO_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
_TWILIO_FROM  = os.getenv("TWILIO_WHATSAPP_FROM", "")        # whatsapp:+NNNN

_TMPL_TOPIC_SID    = os.getenv("TWILIO_TEMPLATE_TOPIC_SID", "")       # consent ping
_TMPL_TOPICS_LIST  = os.getenv("TWILIO_TEMPLATE_TOPICS_LIST_SID", "")  # 5-topic list

_TWILIO_MESSAGES_URL = (
    f"https://api.twilio.com/2010-04-01/Accounts/{_TWILIO_SID}/Messages.json"
    if _TWILIO_SID else ""
)

# ── Gemini config ─────────────────────────────────────────────────────────────
_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
_GEMINI_KEY   = os.getenv("GEMINI_API_KEY", "")


# ── Request models ────────────────────────────────────────────────────────────
class WorkflowStartRequest(BaseModel):
    url:          str
    user_phone:   str
    website_name: str = ""


# ── Phone normalisation ───────────────────────────────────────────────────────
def _normalize_phone(raw: str) -> str:
    """
    Return phone in +NNNNNNNNNN format for DB storage and webhook lookup.
    Strips whatsapp: prefix; adds + if absent.
    _normalize_wa() (for sending) is the complement — it adds the whatsapp: prefix.
    """
    n = raw.strip().replace(" ", "").replace("-", "").replace("whatsapp:", "")
    if not n.startswith("+"):
        n = "+" + n
    return n


# ── Twilio helpers ────────────────────────────────────────────────────────────
def _wa_send_free_form(to_plain: str, body: str) -> Optional[str]:
    """
    Send a free-form WhatsApp message via direct Twilio REST POST.
    Returns the message SID on success, or None on failure.
    Non-blocking — does not wait for delivery confirmation.
    Requires an active 24h user session (user must have messaged first).
    """
    if not all([_TWILIO_SID, _TWILIO_TOKEN, _TWILIO_FROM, _TWILIO_MESSAGES_URL]):
        logger.error("_wa_send_free_form: Twilio not configured")
        return None
    to_wa = _normalize_wa(to_plain)
    try:
        resp = _req.post(
            _TWILIO_MESSAGES_URL,
            auth=HTTPBasicAuth(_TWILIO_SID, _TWILIO_TOKEN),
            data={"From": _TWILIO_FROM, "To": to_wa, "Body": body},
            timeout=15,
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
            timeout=15,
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


def _wa_poll_delivery(message_sid: str, workflow_id: str, delay: int = 6) -> None:
    """
    Spawn a daemon thread that waits `delay` seconds then fetches the Twilio
    message status. On known hard-failure error codes, marks the workflow as
    'error' so the pipeline does not remain stuck.

    Error codes handled:
      63016 — 24h session expired (user must initiate first)
      63007 — recipient not on WhatsApp
      63001 — sandbox opt-in required
    """
    def _poll() -> None:
        import time
        time.sleep(delay)
        try:
            url = (
                f"https://api.twilio.com/2010-04-01/Accounts/{_TWILIO_SID}"
                f"/Messages/{message_sid}.json"
            )
            r = _req.get(url, auth=HTTPBasicAuth(_TWILIO_SID, _TWILIO_TOKEN), timeout=10)
            d = r.json()
            status     = d.get("status", "unknown")
            error_code = d.get("error_code")
            logger.info(
                "Delivery poll WF=%s SID=%s status=%s error=%s",
                workflow_id, message_sid, status, error_code,
            )
            if error_code in (63016, 63007, 63001) or status in ("failed", "undelivered"):
                wf_update(workflow_id, status="error")
                logger.error(
                    "WF %s delivery hard-fail: status=%s error_code=%s",
                    workflow_id, status, error_code,
                )
        except Exception as exc:
            logger.error("_wa_poll_delivery WF=%s: %s", workflow_id, exc)

    threading.Thread(target=_poll, daemon=True).start()


# ── URL scraping ──────────────────────────────────────────────────────────────
def _scrape_url(url: str) -> dict:
    """
    Fetch and parse a URL. Returns {title, headings, body_text, summary}.
    Raises HTTPException(422) if the URL cannot be fetched or parsed.
    """
    try:
        resp = _req.get(
            url, timeout=15,
            headers={"User-Agent": "ContentAI-Bot/1.0"},
        )
        resp.raise_for_status()
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not fetch URL: {exc}")

    soup = BeautifulSoup(resp.text, "html.parser")

    title = ""
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    if not title:
        h1 = soup.find("h1")
        title = h1.get_text(strip=True) if h1 else ""

    headings = [h.get_text(strip=True) for h in soup.find_all(["h1", "h2", "h3"])[:10]]

    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()
    body_text = " ".join(soup.get_text(separator=" ").split())[:2000]

    return {
        "title":     title,
        "headings":  headings,
        "body_text": body_text,
        "summary":   body_text[:1000],
    }


# ── Gemini topic generation ───────────────────────────────────────────────────
def _generate_topics(
    page_title:   str,
    page_summary: str,
    headings:     list,
    website_name: str,
    api_key:      str = "",
    gemini_model: str = "",
) -> list:
    """
    Call Gemini to produce exactly 5 blog topic dicts [{title, description}].
    Returns a list of 5 dicts. Raises ValueError on unparseable Gemini output.
    Uses run_content_generation() for blog generation later; this prompt is
    distinct (topic ideation from URL content, not article writing).
    """
    eff_key   = api_key or _GEMINI_KEY
    eff_model = gemini_model or _GEMINI_MODEL

    genai.configure(api_key=eff_key)
    model = genai.GenerativeModel(eff_model)

    brand        = website_name or "the website"
    headings_str = "\n".join(f"  - {h}" for h in headings[:8]) if headings else "  (none)"

    prompt = (
        f"You are a content strategist for {brand}.\n\n"
        f"Analyse the following web page and suggest exactly 5 compelling blog post "
        f"topics that would be relevant to this page's theme, appeal to the target "
        f"audience, and drive organic traffic.\n\n"
        f"Page title: {page_title}\n"
        f"Key headings:\n{headings_str}\n\n"
        f"Page summary: {page_summary}\n\n"
        f"Return ONLY a valid JSON array with exactly 5 objects. Each object must have:\n"
        f'  "title": (string) — the blog post title\n'
        f'  "description": (string) — 1-2 sentences explaining the angle\n\n'
        f"No markdown, no extra text. Start with [ and end with ]."
    )

    response = model.generate_content(prompt)
    raw = response.text.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    raw = raw.strip()

    topics = json.loads(raw)
    if not isinstance(topics, list) or len(topics) != 5:
        raise ValueError(f"Unexpected topics format from Gemini: {raw[:200]}")
    return topics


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
    eff_key    = api_key or _GEMINI_KEY
    eff_model  = gemini_model or _GEMINI_MODEL

    try:
        wf_update(workflow_id, status="generating")

        blog = run_content_generation(
            topic        = topic,
            keywords     = [],
            website_name = website,
            tone         = "professional",
            api_key      = eff_key,
            target_words = 800,
            gemini_model = eff_model,
        )

        wf_update(workflow_id, blog_json=blog, status="preview_sent")

        seo_title = blog.get("seo_title", topic)
        meta_desc = blog.get("meta_description", "")
        excerpt   = (blog.get("article_content") or "")[:400]

        preview = (
            f"✦ *Blog Preview*\n\n"
            f"*{seo_title}*\n\n"
            f"_{meta_desc}_\n\n"
            f"{excerpt}...\n\n"
            f"Reply *APPROVE* to publish\n"
            f"Reply *REJECT <reason>* to decline\n\n"
            f"Ref: #{workflow_id}"
        )

        sid = _wa_send_free_form(phone, preview)
        if sid:
            _wa_poll_delivery(sid, workflow_id)
            wf_update(workflow_id, status="waiting_approval")
        else:
            wf_update(workflow_id, status="error")
            logger.error("generate_and_send_blog: preview send failed for WF %s", workflow_id)

    except Exception as exc:
        logger.error("generate_and_send_blog WF %s: %s", workflow_id, exc)
        wf_update(workflow_id, status="error")


# ── Router factory ────────────────────────────────────────────────────────────
def create_router(verify_session: Callable) -> APIRouter:
    """
    Return an APIRouter with the WhatsApp pipeline endpoints.
    verify_session is injected from main.py to avoid circular imports —
    the same pattern used by all other route files in this project.
    """
    router = APIRouter()

    @router.post("/api/workflow/start")
    async def workflow_start(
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
        if not _TMPL_TOPIC_SID:
            raise HTTPException(
                status_code=400,
                detail="TWILIO_TEMPLATE_TOPIC_SID not configured. Add the consent-ping template SID to .env"
            )

        phone        = _normalize_phone(req.user_phone)
        url          = req.url.strip()
        website_name = (req.website_name or session.get("website_name", "")).strip()
        api_key      = session.get("api_key", "") or _GEMINI_KEY
        gemini_model = _GEMINI_MODEL

        if not api_key:
            raise HTTPException(
                status_code=400,
                detail="Gemini API key required. Enter it in Setup or add GEMINI_API_KEY to .env"
            )

        # Scrape the URL
        page = _scrape_url(url)

        # Generate 5 topics from page content
        try:
            topics = _generate_topics(
                page_title   = page["title"],
                page_summary = page["summary"],
                headings     = page["headings"],
                website_name = website_name,
                api_key      = api_key,
                gemini_model = gemini_model,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Topic generation failed: {exc}")

        # Create workflow record
        workflow_id = wf_create(
            user_phone   = phone,
            url          = url,
            website_name = website_name,
        )
        if not workflow_id:
            raise HTTPException(status_code=500, detail="Failed to create workflow record.")

        wf_update(
            workflow_id,
            page_title   = page["title"],
            page_summary = page["summary"],
            topics       = topics,
            status       = "session_pending",
        )

        # Send consent-ping template (bypasses 24h session restriction)
        sid = _wa_send_template(phone, _TMPL_TOPIC_SID)
        if not sid:
            wf_update(workflow_id, status="error")
            raise HTTPException(
                status_code=502,
                detail="Failed to send WhatsApp consent template. Check Twilio config and template SID."
            )
        _wa_poll_delivery(sid, workflow_id)

        logger.info("WA pipeline started — WF %s phone %s url %s", workflow_id, phone, url)
        return {
            "success":     True,
            "workflow_id": workflow_id,
            "status":      "session_pending",
            "topics":      topics,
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
        return wf

    return router
