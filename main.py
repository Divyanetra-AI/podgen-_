from fastapi import FastAPI, HTTPException, Header, Depends, Form, BackgroundTasks, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response
from starlette.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel
from typing import Optional, List
import google.generativeai as genai
from dotenv import load_dotenv
import os, json, secrets, base64, hashlib, math
from datetime import datetime, timedelta, timezone

load_dotenv()

from podcast_generator import generate_podcast_script
from podcast_generator import generate_audio as _generate_audio_service
from ai_research_service import suggest_simple_topics
from admin_utils import is_super_admin

try:
    import jwt as pyjwt
    from jwt import PyJWKClient
    _PYJWT_OK = True
except ImportError:
    _PYJWT_OK = False

from database import (
    DB_AVAILABLE, init_db,
    db_save_content, db_save_social_posts,
    db_create_approval, db_get_approval, db_update_approval, db_find_pending_approval,
    db_log,
    db_get_user_settings, db_upsert_user_settings,
    db_upsert_clerk_user,
)
# Registers demo_leads with Base's shared metadata (see database.py's
# table-registration note in CLAUDE.md) — imported here, not just inside the
# route below, so init_db()'s create_all() actually creates the table.
from demo_leads_db import db_create_lead

app = FastAPI(title="NetraSocial")


def _backfill_primary_client_business_profile() -> None:
    """
    One-time seed: the developer's own existing client (identified by the
    PRIMARY_CLIENT_CLERK_USER_ID env var) predates the business_profiles
    table. Seed a row for them from their existing session/workflow history
    so they aren't forced through the new onboarding flow and their pipeline
    keeps working exactly as before. No-op if already seeded, or if the env
    var isn't set.
    """
    primary_id = os.getenv("PRIMARY_CLIENT_CLERK_USER_ID", "")
    if not primary_id:
        return
    from business_profiles_db import db_get_business_profile, db_upsert_business_profile
    existing = db_get_business_profile(primary_id)
    if existing:
        # Row predates approval_status (or predates this var being set to a
        # different client) — self-heal rather than silently leaving the
        # primary client stuck at the column's 'pending' default forever,
        # same class of bug as the admin auto-approve self-heal in
        # business_routes.py's get_me().
        if existing.get("approval_status") != "approved":
            db_upsert_business_profile(primary_id, approval_status="approved")
        return

    from whatsapp_workflow_db import wf_get_most_recent_by_clerk_user
    from web_utils import _clean_brand_name
    settings = db_get_user_settings(primary_id) or {}
    recent_wf = wf_get_most_recent_by_clerk_user(primary_id) or {}
    brand_name = _clean_brand_name(
        settings.get("website_name", ""), recent_wf.get("page_title", ""), recent_wf.get("url", ""),
    )

    from zoneinfo import ZoneInfo
    now = datetime.now(timezone.utc)
    ist = now.astimezone(ZoneInfo("Asia/Kolkata"))
    next_run_local = ist.replace(hour=8, minute=0, second=0, microsecond=0)
    if next_run_local <= ist:
        next_run_local += timedelta(days=1)

    # Only claim onboarding is finished if the seeded data is actually usable.
    # whatsapp_phone comes from whatever the most recent workflow happened to
    # record, which can legitimately be empty — and a profile that is
    # complete+approved but phone-less is unreachable by every path that
    # would fix it: the frontend only routes to the onboarding form when
    # onboarding_complete is false, and the scheduler happily runs each day,
    # burning a scrape and a Gemini call before dying at the Twilio send with
    # no number to send to. Leaving it incomplete instead sends the client
    # through the normal form, which validates the number properly.
    seeded_phone = recent_wf.get("user_phone", "")
    usable = len(seeded_phone) >= 8

    db_upsert_business_profile(
        primary_id,
        website_url         = recent_wf.get("url", ""),
        business_name        = brand_name,
        onboarding_mode      = "manual",
        whatsapp_phone       = seeded_phone,
        plan                 = "pro",
        approval_status      = "approved",
        cadence              = "daily",
        timezone             = "Asia/Kolkata",
        run_hour_local       = 8,
        anchor_weekday       = now.weekday(),
        onboarding_complete  = usable,
        next_run_at          = next_run_local.astimezone(timezone.utc) if usable else None,
    )
    print(
        f"[NetraSocial] Backfilled business_profiles row for primary client {primary_id[:14]}... "
        + ("" if usable else "(no usable phone on file — will be sent through onboarding)")
    )


@app.on_event("startup")
async def startup_event():
    ok = init_db()
    if ok:
        print("[NetraSocial] Neon PostgreSQL connected — persistence enabled.")
        from topic_db import init_topic_tables
        init_topic_tables()
        from content_db import init_article_tables
        init_article_tables()
        from social_db import init_social_tables
        init_social_tables()
        from cms_content_db import init_cms_content_tables
        init_cms_content_tables()
        from linkedin_db import init_linkedin_tables
        init_linkedin_tables()
        from zernio_db import init_zernio_tables
        init_zernio_tables()
        from whatsapp_workflow_db import init_workflow_tables
        init_workflow_tables()
        from business_profiles_db import init_business_profile_tables
        init_business_profile_tables()
        from published_content_db import init_published_content_tables
        init_published_content_tables()
        from ad_accounts_db import init_ad_accounts_tables
        init_ad_accounts_tables()
        from ad_campaigns_db import init_ad_campaigns_tables
        init_ad_campaigns_tables()
        from gbp_reviews_db import init_gbp_reviews_tables
        init_gbp_reviews_tables()
        _backfill_primary_client_business_profile()
        from scheduler_service import start_scheduler
        start_scheduler()
    else:
        print("[NetraSocial] WARNING: No DATABASE_URL — running in memory-only mode.")
    if CLERK_PUBLISHABLE_KEY:
        print(f"[NetraSocial] Clerk auth configured — JWKS: {_derive_jwks_url(CLERK_PUBLISHABLE_KEY)}")
    else:
        print("[NetraSocial] WARNING: CLERK_PUBLISHABLE_KEY not set — auth will fail.")


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Rate limiting for the public content API (/api/public/*) — the only
# unauthenticated read surface in the app, and the only one with no volume
# cap otherwise. The Limiter instance is created in public_content_routes.py
# (not here) because the @limiter.limit(...) decorators on those endpoints
# need the exact same instance; importing it back keeps there being only one.
from public_content_routes import GEN_RATE_LIMIT, _authenticated_rate_key
from public_content_routes import limiter as _public_content_limiter
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

app.state.limiter = _public_content_limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)


class _SelectiveGZip(GZipMiddleware):
    """Compress text (HTML, JS, CSS, JSON). Images and fonts are left alone, as
    is generated podcast audio: compressing up to ~100 MB of it would hold up
    every other request for no real saving."""

    _SKIP_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".ttf", ".woff2", ".mp3", ".wav")

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if path.endswith(self._SKIP_SUFFIXES) or path == "/api/generate/audio":
            await self.app(scope, receive, send)
        else:
            await super().__call__(scope, receive, send)


@app.middleware("http")
async def _static_cache_headers(request, call_next):
    """The built bundles keep the same filenames on every rebuild (see each
    vite.config.ts), so root() links to them as `...?v=<content hash>`: a new
    build is a new URL, and a given URL can be cached for good. Asked for
    without that, they are revalidated every time so nobody is ever served a
    stale bundle."""
    response = await call_next(request)
    path = request.url.path
    if response.status_code not in (200, 304):
        return response
    if path.startswith(("/static/landing/", "/static/dashboard/")):
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if request.query_params.get("v") else "no-cache"
        )
    elif path.startswith("/static/brand/"):
        response.headers["Cache-Control"] = "public, max-age=86400"
    return response


# Added last so it wraps everything above.
app.add_middleware(_SelectiveGZip, minimum_size=1000, compresslevel=5)

SERVER_KEY   = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")

CLERK_PUBLISHABLE_KEY = os.getenv("NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY", "")
CLERK_SECRET_KEY      = os.getenv("CLERK_SECRET_KEY", "")

TWILIO_SID      = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_TOKEN    = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM     = os.getenv("TWILIO_WHATSAPP_FROM", "")
TWILIO_TMPL_SID = os.getenv("TWILIO_TEMPLATE_SID", "")
TWILIO_SMS_FROM = os.getenv("TWILIO_SMS_FROM", "")

META_WA_TOKEN    = os.getenv("META_WA_TOKEN", "")
META_WA_PHONE_ID = os.getenv("META_WA_PHONE_ID", "")
META_WA_TEMPLATE = os.getenv("META_WA_TEMPLATE", "hello_world")

user_settings_cache: dict = {}   # clerk_user_id → session dict
approvals: dict = {}             # approval_id → record


# ── Models ─────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    username: str
    password: str

class SaveSettingsRequest(BaseModel):
    website_name: str
    api_key: Optional[str] = None

class UserSyncRequest(BaseModel):
    clerk_user_id: str
    email: str
    username: Optional[str] = ""

class BlogRequest(BaseModel):
    website_name: str
    topic: str
    keywords:   Optional[str] = ""
    tone:       str = "professional"
    word_count: int = 1400
    api_key:    Optional[str] = None

class PodcastRequest(BaseModel):
    website_name:     str
    topic:            str
    duration_minutes: int = 5   # TTS bills per second of audio — see podcast_generator
    blog_content:     Optional[str] = ""
    api_key:          Optional[str] = None

class TopicSuggestRequest(BaseModel):
    website_name: str
    api_key:      Optional[str] = None

class WhatsAppRequest(BaseModel):
    to_number:    str            # recipient's number, e.g. +91XXXXXXXXXX
    blog_title:   str
    blog_desc:    str
    blog_slug:    str
    read_time:    Optional[str] = ""
    tags:         Optional[List[str]] = []


# ── Helpers ────────────────────────────────────────────────────────────────

_jwks_client = None


def _derive_jwks_url(pk: str) -> str:
    suffix = pk.split("_", 2)[-1]
    padding = (-len(suffix)) % 4
    domain = base64.b64decode(suffix + "=" * padding).decode().rstrip("$")
    return f"https://{domain}/.well-known/jwks.json"


def _get_jwks_client():
    global _jwks_client
    if _jwks_client is None and _PYJWT_OK and CLERK_PUBLISHABLE_KEY:
        _jwks_client = PyJWKClient(_derive_jwks_url(CLERK_PUBLISHABLE_KEY), cache_keys=True)
    return _jwks_client


def verify_session(authorization: Optional[str] = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")
    if not _PYJWT_OK or not CLERK_PUBLISHABLE_KEY:
        raise HTTPException(status_code=503, detail="Clerk auth not configured on server")
    token = authorization[7:]
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required — empty token")
    try:
        client = _get_jwks_client()
        signing_key = client.get_signing_key_from_jwt(token)
        claims = pyjwt.decode(
            token, signing_key.key, algorithms=["RS256"],
            options={"verify_exp": True, "verify_iat": False},
        )
        print(f"[Auth] backend token verified successfully")
    except Exception as e:
        print(f"[Auth] JWT verification failed: {e}")
        raise HTTPException(status_code=401, detail="Session expired — please log in again")
    user_id: str = claims.get("sub", "")
    print(f"[Auth] authenticated user id: {user_id}")
    if user_id in user_settings_cache:
        return user_settings_cache[user_id]
    db_settings = db_get_user_settings(user_id) or {}
    session = {
        "_token":          user_id,
        "_clerk_user_id":  user_id,
        "username":        db_settings.get("username", user_id),
        "website_name":    db_settings.get("website_name", ""),
        "api_key":         db_settings.get("api_key", ""),
    }
    user_settings_cache[user_id] = session
    return session


def require_approved_client(session: dict = Depends(verify_session)) -> dict:
    """
    verify_session + tenant gate for endpoints that spend Gemini/OpenAI budget.
    The caller must have a business_profiles row that an admin has approved
    and that isn't deactivated — previously only the scheduler and the
    frontend's routing enforced this, so any Clerk signup could call the
    generation APIs directly. Super admins bypass the gate. The primary
    client passes normally: its profile is backfilled/auto-approved at
    startup (_backfill_primary_client_business_profile).

    Returns the same session dict as verify_session, so it can be passed to
    a router factory in verify_session's place.
    """
    if not DB_AVAILABLE:
        # Memory-only mode (no DATABASE_URL — local dev): there are no
        # business_profiles to check against, so the gate can't apply.
        print("[NetraSocial] WARNING: no database — approved-client gate skipped.")
        return session
    clerk_user_id = session.get("_clerk_user_id", "")
    if is_super_admin(clerk_user_id):
        return session
    from business_profiles_db import db_get_business_profile
    profile = db_get_business_profile(clerk_user_id)
    if not profile:
        raise HTTPException(status_code=403, detail="Complete onboarding before using content generation.")
    if profile.get("deactivated_at"):
        raise HTTPException(status_code=403, detail="This account has been deactivated.")
    if profile.get("approval_status") != "approved":
        raise HTTPException(status_code=403, detail="Your account is awaiting admin approval.")
    return session


def get_model():
    # Text generation runs on the platform's own OpenAI key only — no
    # per-tenant BYO-key path exists for OpenAI (session/req api_key was a
    # Gemini-format key from the Settings page, meaningless against OpenAI).
    key = SERVER_KEY
    if not key:
        raise HTTPException(
            status_code=400,
            detail="AI API key required. Enter one in Setup, or configure the server key."
        )
    genai.configure(api_key=key)
    return genai.GenerativeModel(GEMINI_MODEL)


def parse_json_response(text: str) -> dict:
    text = text.strip()
    for fence in ("```json", "```JSON", "```"):
        if text.startswith(fence):
            text = text[len(fence):].strip()
            if text.endswith("```"):
                text = text[:-3].strip()
            break
    return json.loads(text)


def _enrich_seo_fields(result: dict, topic: str, focus_kw: str, model) -> dict:
    """
    Validate every SEO field the scorer checks.  Any field that is missing,
    empty, or below the minimum count is collected into one compact gap-fill
    prompt and patched with a single additional AI call.

    Logs:
        [SEO] enrichment needed: [list of fields]
        [SEO] enriched '<field>': <preview>
        [SEO] enrichment skipped (all fields present)
        [SEO] enrichment failed (non-fatal): <error>
    """
    gaps: dict[str, str] = {}

    # 0. meta_title — needs 50-60 chars AND must contain focus keyword verbatim
    title = result.get("meta_title", "")
    if not (50 <= len(title) <= 60) or focus_kw.lower() not in title.lower():
        gaps["meta_title"] = (
            f'Write ONE SEO blog title for the topic "{topic}". '
            f'Requirements: (1) EXACTLY 50-60 characters long — count every character including spaces; '
            f'(2) must contain the exact phrase "{focus_kw}" near the start; '
            f'(3) compelling and click-worthy. '
            f'Return a plain string only, no JSON, no quotes.'
        )

    # 1. meta_description — needs 150-160 chars
    desc = result.get("meta_description", "")
    if not (148 <= len(desc) <= 162):
        gaps["meta_description"] = (
            f'Write ONE meta description for the topic "{topic}". '
            f'It MUST be exactly 150-160 characters long (count every character). '
            f'It MUST contain the keyword "{focus_kw}". '
            f'End with a clear value proposition. Return a plain string, not an array.'
        )

    # 2. secondary_keywords — need ≥ 5 distinct phrases
    if len(result.get("secondary_keywords", [])) < 5:
        gaps["secondary_keywords"] = (
            f'Generate 7 secondary keywords for a blog post about "{topic}". '
            f'Include long-tail phrases, related queries, and keyword variations of "{focus_kw}". '
            f'Return a JSON array of exactly 7 distinct strings.'
        )

    # 3. semantic_keywords — need ≥ 4 LSI variants
    if len(result.get("semantic_keywords", [])) < 4:
        gaps["semantic_keywords"] = (
            f'Generate 5 LSI / semantic keyword variants of "{focus_kw}" for the topic "{topic}". '
            f'Include synonyms, related concepts, and natural language alternatives. '
            f'Return a JSON array of exactly 5 distinct strings.'
        )

    # 4. faq — need ≥ 5 question/answer pairs
    if len(result.get("faq", [])) < 5:
        gaps["faq"] = (
            f'Write exactly 5 FAQ items about "{topic}". '
            f'Each question must mirror a real Google search query about this topic. '
            f'Each answer must be 2-3 complete sentences and naturally include the keyword "{focus_kw}". '
            f'Return a JSON array of objects: [{{"question": "...", "answer": "..."}}]'
        )

    # 5. tags — need ≥ 5 tags
    if len(result.get("tags", [])) < 5:
        gaps["tags"] = (
            f'Generate 6 SEO-friendly blog tags for a post about "{topic}". '
            f'Mix 2 broad category tags, 2 specific topic tags, and 2 long-tail tags. '
            f'Return a JSON array of exactly 6 lowercase strings.'
        )

    if not gaps:
        print("[SEO] enrichment skipped (all fields present)")
    else:
        print(f"[SEO] enrichment needed: {list(gaps.keys())}")

        # Build one compact gap-fill prompt requesting ALL missing fields at once
        schema_lines = "\n".join(
            f'  "{field}": <{instruction}>'
            for field, instruction in gaps.items()
        )
        fill_prompt = (
            f'You are an SEO specialist. A blog post about "{topic}" '
            f'(focus keyword: "{focus_kw}") is missing the following SEO fields.\n\n'
            f'Return ONLY a raw JSON object with EXACTLY these keys '
            f'(no markdown fences, no extra text):\n'
            f'{{\n{schema_lines}\n}}\n\n'
            f'Follow every instruction in the angle-brackets for each field precisely.'
        )

        for attempt in range(2):
            try:
                fill_resp = model.generate_content(fill_prompt)
                fill_data = parse_json_response(fill_resp.text)

                for field in list(gaps.keys()):
                    value = fill_data.get(field)
                    if value:
                        result[field] = value
                        preview = repr(value)[:80] if not isinstance(value, list) else f"{len(value)} items"
                        print(f"[SEO] enriched '{field}': {preview}")
                break
            except Exception as exc:
                if attempt == 1:
                    print(f"[SEO] enrichment failed (non-fatal): {exc}")

    # Always check blog_content word count — handled separately as it needs existing content as context
    content = result.get("blog_content", "")
    content_words = len(content.split())
    if content_words < 1100:
        print(f"[SEO] blog_content extension needed: {content_words} words < 1100")
        extend_prompt = (
            f'You are an SEO writer. The blog post about "{topic}" '
            f'(focus keyword: "{focus_kw}") is only {content_words} words and needs at least 1100 words.\n\n'
            f'Extend it by expanding 2-3 existing sections with more detail, examples, and actionable advice. '
            f'Return ONLY the complete extended blog post in markdown, starting with # H1. '
            f'Include all original content plus the additions.\n\n'
            f'CURRENT CONTENT:\n{content}'
        )
        try:
            ext_resp = model.generate_content(extend_prompt)
            extended = ext_resp.text.strip()
            if extended.startswith("```"):
                extended = extended.split("\n", 1)[1].rsplit("```", 1)[0].strip()
            if len(extended.split()) >= 1100:
                result["blog_content"] = extended
                print(f"[SEO] extended blog_content: {len(extended.split())} words")
        except Exception as exc:
            print(f"[SEO] blog_content extension failed (non-fatal): {exc}")

    return result


# ── Routes ─────────────────────────────────────────────────────────────────

@app.get("/api/status")
async def status():
    from media_storage import is_configured as _media_storage_configured
    return {
        "ok": True,
        "has_api_key": bool(SERVER_KEY),
        "media_storage_configured": _media_storage_configured(),
    }


@app.get("/api/clerk-config")
async def clerk_config():
    return {"publishable_key": CLERK_PUBLISHABLE_KEY}


class LeadRequest(BaseModel):
    contact: str
    source: str = "demo_page"


# The number that gets a real-time WhatsApp ping for every lead — the same
# one static/demo.html's own "Talk to us on WhatsApp" buttons point at, i.e.
# the one actually being watched day to day, not a config value nobody set.
_LEAD_NOTIFY_NUMBER = "+919217436471"


@app.post("/api/leads")
@_public_content_limiter.limit("5/minute;30/day")
def create_lead(request: Request, req: LeadRequest, background_tasks: BackgroundTasks):
    """
    Unauthenticated, public — static/demo.html's "Not ready to sign up yet?"
    form. Deliberately outside Clerk/business_profiles entirely: this exists
    specifically for a visitor who isn't ready for the real onboarding flow
    (business details, WhatsApp number, admin approval) but is willing to
    leave a contact for a human to follow up with directly. IP rate-limited
    (no session to key on) since it's a public write endpoint open to bots.
    """
    contact = req.contact.strip()
    if len(contact) < 3:
        raise HTTPException(status_code=400, detail="Enter a valid email or phone number.")
    if len(contact) > 200:
        raise HTTPException(status_code=400, detail="That doesn't look like a valid contact.")

    lead_id = db_create_lead(contact, req.source.strip()[:40] or "demo_page")
    if not lead_id:
        raise HTTPException(status_code=500, detail="Could not save that right now — please try WhatsApp instead.")

    # Best-effort real-time nudge — same 24h-session caveat as every other
    # free-form send in this codebase (see _wa_send_free_form's docstring),
    # so this can silently no-op if that window has lapsed. The lead is
    # already saved either way; this is a convenience, not the record of truth.
    def _notify():
        from whatsapp_workflow_routes import _wa_send_free_form
        _wa_send_free_form(
            _LEAD_NOTIFY_NUMBER,
            f"🆕 New demo-page lead ({lead_id}): {contact}",
        )
    background_tasks.add_task(_notify)

    return {"success": True}


def _fetch_clerk_email(clerk_user_id: str) -> str:
    """
    Authoritative email lookup via Clerk's Backend API — used instead of ever
    trusting a client-supplied email. is_super_admin() (admin_utils.py)
    trusts the users.email column completely, so a request-body email is a
    direct privilege-escalation path (any caller could claim a super admin's
    address). Returns "" if CLERK_SECRET_KEY isn't configured or the lookup
    fails — callers must treat "" as "unknown", never fall back to body data.
    """
    if not CLERK_SECRET_KEY or not clerk_user_id:
        return ""
    try:
        import requests as _req
        r = _req.get(
            f"https://api.clerk.com/v1/users/{clerk_user_id}",
            headers={"Authorization": f"Bearer {CLERK_SECRET_KEY}"},
            timeout=10,
        )
        r.raise_for_status()
        data = r.json()
        primary_id = data.get("primary_email_address_id")
        for e in data.get("email_addresses") or []:
            if e.get("id") == primary_id:
                return (e.get("email_address") or "").strip().lower()
    except Exception as exc:
        print(f"[NetraSocial] _fetch_clerk_email failed for {clerk_user_id}: {exc}")
    return ""


@app.post("/api/user/sync")
def user_sync(req: UserSyncRequest, session: dict = Depends(verify_session)):
    """
    Persist authenticated Clerk user into the users table.

    Identity and email are derived exclusively from the verified session /
    Clerk's own Backend API — never from the request body. req.clerk_user_id
    and req.email are accepted for backward compatibility with the current
    frontend payload but deliberately ignored: is_super_admin() trusts the
    stored email as the sole admin gate, so trusting a body-supplied email
    here was a direct account-takeover path (any authenticated caller could
    claim to be any email address, including a super admin's).
    """
    clerk_user_id = session.get("_clerk_user_id", "")
    if not clerk_user_id:
        print("[NetraSocial] /api/user/sync — no clerk_user_id, skipping")
        return {"ok": False, "reason": "no clerk_user_id"}

    email = _fetch_clerk_email(clerk_user_id)
    print(f"[NetraSocial] POST /api/user/sync — route hit: {clerk_user_id} ({email or 'email lookup unavailable'})")

    try:
        db_upsert_clerk_user(
            clerk_user_id=clerk_user_id,
            email=email,
            username=req.username or "",
        )
        print(f"[NetraSocial] /api/user/sync — db_upsert_clerk_user completed for {clerk_user_id}")
    except Exception as exc:
        print(f"[NetraSocial] /api/user/sync — db error: {exc}")
        raise HTTPException(status_code=500, detail=f"DB sync failed: {exc}")

    # is_admin: on someone's very first sign-in, /api/business/me can answer
    # before their email is stored here, so the page double-checks with this.
    return {"ok": True, "clerk_user_id": clerk_user_id, "is_admin": is_super_admin(clerk_user_id)}


@app.get("/api/user/settings")
def user_settings_endpoint(session: dict = Depends(verify_session)):
    return {
        "username":     session.get("username", ""),
        "website_name": session.get("website_name", ""),
        "has_api_key":  bool(session.get("api_key") or SERVER_KEY),
    }


@app.post("/api/save-settings")
def save_settings(req: SaveSettingsRequest, session: dict = Depends(verify_session)):
    session["website_name"] = req.website_name
    if req.api_key:
        session["api_key"] = req.api_key
    user_id = session.get("_clerk_user_id", session.get("_token", ""))
    db_upsert_user_settings(
        clerk_user_id=user_id,
        username=session.get("username", user_id),
        website_name=req.website_name,
        api_key=req.api_key or "",
    )
    return {"success": True}


@app.post("/api/suggest/topics")
@_public_content_limiter.limit(GEN_RATE_LIMIT, key_func=_authenticated_rate_key)
def suggest_topics(request: Request, req: TopicSuggestRequest, session: dict = Depends(require_approved_client)):
    """
    Delegates to ai_research_service.suggest_simple_topics() — the single
    shared implementation also used by the WhatsApp pipeline's topic step,
    so both flows produce matching-quality topics instead of two prompts
    drifting apart.
    """
    key = SERVER_KEY
    if not key:
        raise HTTPException(
            status_code=400,
            detail="AI API key required. Enter one in Setup, or configure the server key."
        )
    try:
        topics = suggest_simple_topics(
            website_name = req.website_name,
            api_key      = key,
            gemini_model = GEMINI_MODEL,
            count        = 10,
        )
        return {"topics": topics}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Suggestion error: {str(e)}")


@app.post("/api/generate/blog")
@_public_content_limiter.limit(GEN_RATE_LIMIT, key_func=_authenticated_rate_key)
def generate_blog(request: Request, req: BlogRequest, session: dict = Depends(require_approved_client)):
    model = get_model()

    prompt = f"""You are an expert SEO content strategist and writer for {req.website_name}.

TASK: Write a comprehensive, SEO-optimised blog post that ranks on Google.

CONTENT SPECS:
- Topic: {req.topic}
- Primary Keyword: {req.keywords or "identify the single highest-impact keyword for this topic"}
- Tone: {req.tone}
- Brand / Site: {req.website_name}
- Body Word Count: Write EXACTLY {req.word_count}–{req.word_count + 300} words of article body. MINIMUM {req.word_count} words — strictly enforced.

SEO RULES — follow every rule:
1. TITLE: Exactly 50–60 characters — count every character including spaces (REQUIRED range, not a max, not a min). Primary keyword must appear verbatim near the start. Verify the character count before finalising.
2. META DESCRIPTION: 150–160 characters. Include primary keyword + clear value proposition.
3. KEYWORD PLACEMENT: Use the primary keyword in: the H1, the opening paragraph, at least 2 H2 headings, and the conclusion. Do NOT repeat the exact phrase more than once per 150 words.
4. SEMANTIC VARIATION: Identify 4–6 LSI / semantic variants of the primary keyword. Weave them naturally throughout the body — never forced or repetitive.
5. CONTENT STRUCTURE: H1 → intro (80–120 words with primary keyword in first sentence) → 5–7 H2 sections (each 150–250 words, opening sentence contains keyword or variant) → conclusion paragraph with CTA.
6. FAQ SECTION: Write exactly 5 FAQ items. Each answer must be 2–4 sentences and naturally include a semantic variant. Questions must mirror real Google search queries for this topic.
7. INTERNAL LINKS: Suggest exactly 3 internal link opportunities. Each must have a specific anchor text phrase (3–6 words) and a plausible URL slug that could exist on {req.website_name}. Do NOT invent external URLs.

Return ONLY raw JSON (no markdown fences, no extra text):
{{
  "meta_title": "50-60 char title — primary keyword near the start",
  "meta_description": "150-160 char meta description with primary keyword and value prop",
  "slug": "lowercase-hyphenated-url-slug",
  "focus_keyword": "primary keyword phrase",
  "secondary_keywords": ["kw1", "kw2", "kw3", "kw4", "kw5"],
  "semantic_keywords": ["lsi-variant-1", "lsi-variant-2", "lsi-variant-3", "lsi-variant-4"],
  "estimated_read_time": "X min read",
  "blog_content": "Full markdown body. Start with # H1 (same as meta_title). Intro paragraph opens with primary keyword. ## H2 sections are 150-250 words each. Include real-world examples, data points, and numbered/bulleted lists. CTA in final paragraph. MINIMUM {req.word_count} words total.",
  "faq": [
    {{"question": "FAQ question 1 — mirrors a real search query?", "answer": "2-4 sentence answer with semantic keyword naturally used."}},
    {{"question": "FAQ question 2?", "answer": "Clear, helpful answer."}},
    {{"question": "FAQ question 3?", "answer": "Clear, helpful answer."}},
    {{"question": "FAQ question 4?", "answer": "Clear, helpful answer."}},
    {{"question": "FAQ question 5?", "answer": "Clear, helpful answer."}}
  ],
  "internal_links": [
    {{"anchor_text": "3-6 word anchor phrase", "suggested_url": "/relevant-slug", "placement_hint": "after the intro paragraph"}},
    {{"anchor_text": "second anchor phrase", "suggested_url": "/second-slug", "placement_hint": "within a relevant H2 section"}},
    {{"anchor_text": "third anchor phrase", "suggested_url": "/third-slug", "placement_hint": "in the conclusion"}}
  ],
  "tags": ["tag1", "tag2", "tag3", "tag4", "tag5"],
  "seo_score_tips": ["Specific actionable SEO tip 1", "tip 2", "tip 3"],
  "social_snippet": "Engaging 1-2 sentence excerpt for social sharing"
}}"""

    try:
        response = model.generate_content(prompt)
        result = parse_json_response(response.text)
        focus_kw = result.get("focus_keyword") or req.keywords or req.topic
        result = _enrich_seo_fields(result, req.topic, focus_kw, model)
        db_save_content(
            session_token=session.get("_token", ""),
            username=session.get("username", ""),
            website_name=req.website_name,
            content_type="blog",
            topic=req.topic,
            content_json=result,
        )
        db_log("generate", username=session.get("username", ""), channel="api",
               details={"type": "blog", "topic": req.topic, "site": req.website_name})
        return result
    except json.JSONDecodeError:
        result = {
            "meta_title": req.topic[:60],
            "meta_description": f"Read about {req.topic} on {req.website_name}",
            "slug": req.topic.lower().replace(" ", "-"),
            "focus_keyword": req.topic,
            "secondary_keywords": [],
            "semantic_keywords": [],
            "estimated_read_time": f"{req.word_count // 200} min read",
            "blog_content": response.text,
            "faq": [],
            "internal_links": [],
            "tags": [],
            "seo_score_tips": [],
            "social_snippet": "",
        }
        db_save_content(
            session_token=session.get("_token", ""),
            username=session.get("username", ""),
            website_name=req.website_name,
            content_type="blog",
            topic=req.topic,
            content_json=result,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Generation error: {str(e)}")


@app.post("/api/generate/podcast")
@_public_content_limiter.limit(GEN_RATE_LIMIT, key_func=_authenticated_rate_key)
def generate_podcast(request: Request, req: PodcastRequest, session: dict = Depends(require_approved_client)):
    # TTS bills per second of audio and duration_minutes was otherwise
    # unbounded — 30 matches the longest option the UI itself ever offers
    # (Podcast.tsx's DURATIONS list), so this only ever blocks values no
    # legitimate caller would send.
    if req.duration_minutes < 1 or req.duration_minutes > 30:
        raise HTTPException(status_code=422, detail="duration_minutes must be between 1 and 30.")

    model = get_model()

    try:
        result = generate_podcast_script(
            model,
            topic            = req.topic,
            website_name     = req.website_name,
            duration_minutes = req.duration_minutes,
            blog_content     = req.blog_content or "",
        )
        content_id = db_save_content(
            session_token=session.get("_token", ""),
            username=session.get("username", ""),
            website_name=req.website_name,
            content_type="podcast",
            topic=req.topic,
            content_json=result,
        )
        db_save_social_posts(
            session_token=session.get("_token", ""),
            username=session.get("username", ""),
            website_name=req.website_name,
            topic=req.topic,
            social_media=result.get("social_media", {}),
            content_id=content_id,
        )
        db_log("generate", username=session.get("username", ""), channel="api",
               content_id=content_id,
               details={"type": "podcast", "topic": req.topic, "site": req.website_name})
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Generation error: {str(e)}")


class AudioRequest(BaseModel):
    script_text: str
    voice: str = "Kore"


@app.post("/api/generate/audio")
@_public_content_limiter.limit(GEN_RATE_LIMIT, key_func=_authenticated_rate_key)
def generate_audio(request: Request, req: AudioRequest, session: dict = Depends(require_approved_client)):
    api_key = SERVER_KEY
    result = _generate_audio_service(req.script_text, api_key, req.voice)
    if not result:
        raise HTTPException(status_code=500, detail="Audio generation failed.")
    return result


from twilio_utils import _normalize_wa  # shared with whatsapp_workflow_routes


@app.post("/api/notify/whatsapp")
async def notify_whatsapp(req: WhatsAppRequest, session: dict = Depends(verify_session)):
    if not all([TWILIO_SID, TWILIO_TOKEN, TWILIO_FROM]):
        raise HTTPException(
            status_code=400,
            detail="Twilio not configured. Add TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_FROM to .env"
        )
    # Anyone with a valid session could otherwise message any phone number
    # through the platform's own Twilio account — restrict to the caller's
    # own onboarded number unless they're a super admin.
    clerk_user_id = session.get("_clerk_user_id", "")
    if not is_super_admin(clerk_user_id):
        from business_profiles_db import db_get_business_profile
        profile = db_get_business_profile(clerk_user_id) or {}
        if _normalize_wa(req.to_number) != _normalize_wa(profile.get("whatsapp_phone", "")):
            raise HTTPException(status_code=403, detail="Only your own WhatsApp number can be used.")
    try:
        from twilio.rest import Client
    except ImportError:
        raise HTTPException(status_code=500, detail="Twilio package not installed. Run: pip install twilio")

    approval_id = secrets.token_hex(4).upper()
    to_wa = _normalize_wa(req.to_number)
    tags_str = ", ".join(req.tags[:5]) if req.tags else "—"

    body = (
        f"✦ *ContentAI — Blog Approval Request*\n\n"
        f"📄 *{req.blog_title}*\n"
        f"⏱ {req.read_time or 'N/A'}\n\n"
        f"_{req.blog_desc}_\n\n"
        f"🏷 Tags: {tags_str}\n"
        f"🔗 Slug: /{req.blog_slug}\n\n"
        f"Reply *APPROVE* to publish\n"
        f"Reply *REJECT <reason>* to decline\n\n"
        f"Ref: #{approval_id}"
    )

    try:
        import asyncio
        client = Client(TWILIO_SID, TWILIO_TOKEN)

        # Use approved template (supports business-initiated messages)
        if TWILIO_TMPL_SID:
            msg = client.messages.create(
                from_=TWILIO_FROM,
                to=to_wa,
                content_sid=TWILIO_TMPL_SID
            )
        else:
            msg = client.messages.create(from_=TWILIO_FROM, to=to_wa, body=body)

        print(f"[WhatsApp] Message {msg.sid} created, status: {msg.status}, error: {msg.error_code}")

        # Poll up to 30s for delivery status
        for i in range(15):
            await asyncio.sleep(2)
            msg = client.messages(msg.sid).fetch()
            print(f"[WhatsApp] Poll {i+1}: status={msg.status}, error_code={msg.error_code}")
            if msg.status in ("delivered", "read", "sent"):
                break
            if msg.status in ("failed", "undelivered") or msg.error_code:
                raise Exception(f"WhatsApp delivery failed: {msg.error_code or msg.status}")

        # If still queued after 30s, return what we know
        if msg.status == "queued":
            raise Exception(f"Message stuck in queue after 30s — check Twilio Console. SID: {msg.sid}")

    except Exception as e:
        err = str(e)
        if "63016" in err:
            sender_display = TWILIO_FROM.replace("whatsapp:", "")
            raise HTTPException(status_code=422, detail=f"SESSION_REQUIRED|{sender_display}")
        if "63027" in err:
            raise HTTPException(
                status_code=422,
                detail=(
                    "WABA_NOT_CONFIGURED — Your Twilio WhatsApp number is not linked to a "
                    "WhatsApp Business Account for outbound sending. Fix: Twilio Console → "
                    "Messaging → WhatsApp Senders → click your number → "
                    "'Connect WhatsApp Business Account' and complete the Meta verification."
                )
            )
        raise HTTPException(status_code=500, detail=f"WhatsApp send failed: {err}")

    approvals[approval_id] = {
        "approval_id": approval_id,
        "to": to_wa,
        "title": req.blog_title,
        "slug": req.blog_slug,
        "status": "pending",
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "reason": "",
    }
    db_create_approval(
        approval_id=approval_id,
        to_number=to_wa,
        blog_title=req.blog_title,
        blog_slug=req.blog_slug,
        channel="whatsapp",
    )
    db_log("sent", approval_id=approval_id, channel="whatsapp",
           details={"to": to_wa, "title": req.blog_title})
    return {"success": True, "approval_id": approval_id}


@app.post("/api/notify/sms")
def notify_sms(req: WhatsAppRequest, session: dict = Depends(verify_session)):
    if not all([TWILIO_SID, TWILIO_TOKEN, TWILIO_SMS_FROM]):
        raise HTTPException(status_code=400, detail="Twilio SMS not configured. Add TWILIO_SMS_FROM to .env")
    clerk_user_id = session.get("_clerk_user_id", "")
    if not is_super_admin(clerk_user_id):
        from business_profiles_db import db_get_business_profile
        from web_utils import _normalize_phone
        profile = db_get_business_profile(clerk_user_id) or {}
        if _normalize_phone(req.to_number) != _normalize_phone(profile.get("whatsapp_phone", "")):
            raise HTTPException(status_code=403, detail="Only your own number can be used.")
    try:
        from twilio.rest import Client
    except ImportError:
        raise HTTPException(status_code=500, detail="Twilio not installed")

    approval_id = secrets.token_hex(4).upper()
    tags_str = ", ".join(req.tags[:5]) if req.tags else "—"
    to_num = req.to_number.strip()
    if not to_num.startswith("+"):
        to_num = "+" + to_num

    body = (
        f"ContentAI — Blog Approval\n\n"
        f"Title: {req.blog_title}\n\n"
        f"{req.blog_desc}\n\n"
        f"Tags: {tags_str}\n"
        f"Ref: #{approval_id}\n\n"
        f"Reply APPROVE to publish\n"
        f"Reply REJECT reason to decline"
    )

    try:
        from twilio.rest import Client
        client = Client(TWILIO_SID, TWILIO_TOKEN)
        client.messages.create(from_=TWILIO_SMS_FROM, to=to_num, body=body)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"SMS send failed: {str(e)}")

    approvals[approval_id] = {
        "approval_id": approval_id,
        "to": to_num,
        "title": req.blog_title,
        "slug": req.blog_slug,
        "status": "pending",
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "reason": "",
    }
    db_create_approval(
        approval_id=approval_id,
        to_number=to_num,
        blog_title=req.blog_title,
        blog_slug=req.blog_slug,
        channel="sms",
    )
    db_log("sent", approval_id=approval_id, channel="sms",
           details={"to": to_num, "title": req.blog_title})
    return {"success": True, "approval_id": approval_id}


def _compute_deferred_publish_time(publish_hour_local, tz_name: str):
    """
    Returns a UTC datetime to defer publishing to, or None to publish
    immediately. None publish_hour_local means the client never opted into
    a separate publish time — publish now, exactly like before this feature
    existed. Otherwise: today at that local hour, UNLESS it's already
    passed today, in which case also None (publish now) — a client
    approving after their usual publish slot already ran shouldn't have to
    wait a full extra day for content they just approved.
    """
    if publish_hour_local is None:
        return None
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(tz_name or "Asia/Kolkata")
    now_local = datetime.now(timezone.utc).astimezone(tz)
    target_local = now_local.replace(hour=publish_hour_local, minute=0, second=0, microsecond=0)
    if target_local <= now_local:
        return None
    return target_local.astimezone(timezone.utc)


# Explicit local-dev escape hatch for the Twilio signature check below. Never
# set this in production: with it, anyone who finds the webhook URL can forge
# APPROVE AD (real ad spend) or approve/reject replies for any phone number.
_ALLOW_UNSIGNED_WEBHOOKS = os.getenv("ALLOW_UNSIGNED_WEBHOOKS", "").strip() == "1"


async def _verify_twilio_signature(request: Request, label: str) -> None:
    """
    Verify an inbound webhook really came from Twilio. Fails closed: with no
    TWILIO_AUTH_TOKEN configured the request is rejected (403), unless
    ALLOW_UNSIGNED_WEBHOOKS=1 is set explicitly for local development.
    """
    if not TWILIO_TOKEN:
        if _ALLOW_UNSIGNED_WEBHOOKS:
            print(f"[NetraSocial] WARNING: ALLOW_UNSIGNED_WEBHOOKS=1 — {label} webhook signature NOT verified (local dev only).")
            return
        print(f"[NetraSocial] ERROR: TWILIO_AUTH_TOKEN not set — rejecting unsigned {label} webhook.")
        raise HTTPException(status_code=403, detail="Webhook signature verification is not configured.")

    from twilio.request_validator import RequestValidator
    form = await request.form()
    params = {k: str(v) for k, v in form.items()}
    signature = request.headers.get("X-Twilio-Signature", "")
    # Render (and most PaaS reverse proxies) terminate TLS and forward
    # over plain HTTP internally — request.url.scheme would read "http"
    # here and every signature check would fail behind such a proxy, so
    # trust X-Forwarded-Proto for the URL Twilio actually signed against.
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    signed_url = str(request.url.replace(scheme=proto))
    if not RequestValidator(TWILIO_TOKEN).validate(signed_url, params, signature):
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")


@app.post("/api/webhook/whatsapp", response_class=PlainTextResponse)
async def whatsapp_webhook(
    request: Request,
    From: str = Form(...),
    Body: str = Form(""),
    ButtonPayload: str = Form(""),
    ListId: str = Form(""),
    background_tasks: BackgroundTasks = BackgroundTasks(),
):
    """Twilio calls this when someone messages +918796289594 on WhatsApp."""
    # Verify this really came from Twilio before acting on it — without this,
    # anyone who finds this URL could spoof "APPROVE AD" (spends real ad
    # budget) or blog approve/reject replies for any phone number.
    await _verify_twilio_signature(request, "WhatsApp")
    # The handler body is all blocking I/O (Twilio REST, DB, Zernio ad
    # launch) — run it in the threadpool so it can't stall the event loop.
    return await run_in_threadpool(
        _handle_whatsapp_webhook, From, Body, background_tasks, ButtonPayload or ListId,
    )


# Button / list-row ids in the WhatsApp content templates, mapped to the typed
# reply each one stands for — so a tap runs exactly the same code path as the
# typed command, and typed replies keep working unchanged.
_INTERACTIVE_REPLIES = {
    "show_topics":   "YES",
    "not_this_week": "NOT THIS WEEK",
    "approve":       "APPROVE",
    "reject":        "REJECT",
    "approve_ad":    "APPROVE AD",
    "reject_ad":     "REJECT AD",
    "set_budget":    "SET BUDGET",
    "change_topic":   "CHANGE",
    "create_another": "ANOTHER",
    "switch_yes":     "YES",
    "keep_current":   "KEEP",
    **{f"topic_{i}": str(i) for i in range(1, 6)},
}

# Replies to the opening message that mean "not now": the run ends instead of
# sending topics. Anything else (including "yes") sends the topic list.
_DECLINE_REPLIES = {"NO", "N", "NOPE", "NOT NOW", "NOT THIS WEEK", "SKIP", "SKIP THIS WEEK", "STOP"}


def _handle_whatsapp_webhook(From: str, Body: str, background_tasks: BackgroundTasks, payload: str = ""):
    sender       = _normalize_wa(From)               # whatsapp:+NNNN  (for sending)
    sender_plain = From.replace("whatsapp:", "").strip()  # +NNNN  (for DB lookup)
    text  = (Body or "").strip()
    mapped = _INTERACTIVE_REPLIES.get((payload or "").strip().lower())
    if mapped:
        text = mapped
    upper = text.upper()

    _TWIML_OK = PlainTextResponse('<?xml version="1.0"?><Response></Response>', media_type="application/xml")

    # ── Ad campaign approval routing ──────────────────────────────────────────
    # Checked before the pipeline workflow block below: APPROVE AD / REJECT AD /
    # SET BUDGET are distinct, unambiguous phrases that never collide with the
    # blog flow's bare APPROVE/REJECT (blog approval is always plain "APPROVE").
    # launch_ad_campaign() (ads_routes.py) is the only place zernio_service.
    # create_ad() gets called, shared with POST /api/ads/campaigns/{id}/approve
    # — the dashboard can also launch a campaign now, not just WhatsApp; see
    # ads_routes.py's module docstring for that tradeoff.
    if upper.startswith("APPROVE AD") or upper.startswith("REJECT AD") or upper.startswith("SET BUDGET"):
        from ad_campaigns_db import db_find_pending_by_phone, db_update_ad_campaign
        from business_profiles_db import db_get_business_profile
        from whatsapp_workflow_routes import _wa_send_free_form
        from ads_routes import launch_ad_campaign

        campaign = db_find_pending_by_phone(sender_plain)
        if not campaign:
            _wa_send_free_form(sender_plain, "No pending ad campaign found for this number.")
            return _TWIML_OK

        if upper.startswith("APPROVE AD"):
            result = launch_ad_campaign(campaign["id"])
            if result.get("success"):
                _wa_send_free_form(
                    sender_plain,
                    f"✅ Ad campaign launched on {result['platform']}! Budget: ₹{result['budget_amount']}/day.",
                )
            else:
                _wa_send_free_form(sender_plain, f"❌ Failed to launch ad: {result.get('error', 'unknown error')}")

        elif upper.startswith("REJECT AD"):
            db_update_ad_campaign(campaign["id"], status="rejected")
            _wa_send_free_form(sender_plain, "❌ Ad campaign skipped.")

        elif upper.startswith("SET BUDGET"):
            if not text[len("SET BUDGET"):].strip():
                # The "Change budget" button (or a bare SET BUDGET) carries no
                # amount yet — ask for it instead of reporting a parse error.
                _wa_send_free_form(sender_plain, "Reply with the new daily budget, like: SET BUDGET 500")
                return _TWIML_OK
            try:
                amount = float(text[len("SET BUDGET"):].strip().replace(",", "").replace("₹", ""))
                # float() also accepts "-500", "nan" and "inf" — reject
                # anything that isn't a finite positive amount.
                if not math.isfinite(amount) or amount <= 0:
                    _wa_send_free_form(sender_plain, "Budget must be a positive amount — reply like: SET BUDGET 500")
                    return _TWIML_OK
                profile = db_get_business_profile(campaign["clerk_user_id"]) or {}
                max_budget = profile.get("max_ad_budget_daily", 0) or 0
                amount = min(amount, max_budget) if max_budget else amount
                db_update_ad_campaign(campaign["id"], budget_amount=amount)
                _wa_send_free_form(sender_plain, f"Budget updated to ₹{amount}/day. Reply APPROVE AD to launch.")
            except ValueError:
                _wa_send_free_form(sender_plain, "Couldn't read that amount — reply like: SET BUDGET 500")

        return _TWIML_OK

    # ── GBP review reply approval routing ───────────────────────────────────────
    # APPROVE REVIEW / REJECT REVIEW are distinct, unambiguous phrases that never
    # collide with the blog flow's bare APPROVE/REJECT. An id is optional (e.g.
    # "APPROVE REVIEW GR-AB12CD34") — needed when more than one review is pending
    # for this client at once, since unlike ads a business can get several
    # reviews in the same window; falls back to the most recently drafted
    # pending review when no id is given. post_review_reply() (gbp_reviews_routes.py)
    # is the only place zernio_service.reply_to_review() gets called, shared with
    # POST /api/gbp/reviews/{id}/approve — the dashboard can also post a reply,
    # not just WhatsApp.
    if upper.startswith("APPROVE REVIEW") or upper.startswith("REJECT REVIEW"):
        from gbp_reviews_db import db_find_pending_by_phone as _find_pending_review, db_update_gbp_review
        from whatsapp_workflow_routes import _wa_send_free_form
        from gbp_reviews_routes import post_review_reply

        is_approve = upper.startswith("APPROVE REVIEW")
        rest = text[len("APPROVE REVIEW" if is_approve else "REJECT REVIEW"):].strip()
        review = _find_pending_review(sender_plain, review_id=rest)
        if not review:
            _wa_send_free_form(sender_plain, "No pending review found for this number.")
            return _TWIML_OK

        if is_approve:
            result = post_review_reply(review["id"])
            if result.get("success"):
                _wa_send_free_form(sender_plain, "✅ Reply posted to your Google review.")
            else:
                _wa_send_free_form(sender_plain, f"❌ Failed to post reply: {result.get('error', 'unknown error')}")
        else:
            db_update_gbp_review(review["id"], status="rejected")
            _wa_send_free_form(sender_plain, "❌ Review reply skipped.")

        return _TWIML_OK

    # ── Pipeline state-machine routing (new) ──────────────────────────────────
    # Check the workflows table first. If this sender has an active pipeline
    # workflow, handle it and return early without touching the approvals dict.
    from whatsapp_workflow_db import wf_claim_status, wf_find_active_by_phone, wf_get, wf_update
    from whatsapp_workflow_routes import (
        ANOTHER_HINT,
        another_refusal,
        begin_switch,
        busy_note,
        create_another_run,
        recent_finished_run,
        send_topic_list,
        switch_cap_message,
        topic_title,
        _wa_send_free_form,
        _wa_send_template,
        _CONTENT_TOPIC_PICKER,
        _topic_engine_v2,
        _topic_picker_v2,
        _topic_picker_variables,
        focus_options,
        generate_and_send_blog,
        notify_publish_results,
        research_focus_topics,
        send_custom_prompt,
        send_focus_question,
        send_more_topics,
        send_topic_page,
        start_custom_link_topic,
        _TMPL_TOPICS_LIST,
    )
    import topic_picker as tp

    wf = wf_find_active_by_phone(sender_plain)
    if wf:
        wf_id  = wf["id"]
        status = wf["status"]

        if status == "session_pending":
            # User just replied to the consent-ping template, so the 24h
            # session is unambiguously open RIGHT NOW — send the 5-topic
            # selection as a free-form message, not the MARKETING-
            # categorised _TMPL_TOPICS_LIST template. A template send is
            # still subject to Meta's per-recipient marketing-template
            # throttle regardless of an open session (confirmed in
            # production, Twilio 63049) — free-form has no template
            # category at all, so it isn't at risk of that block. The
            # previous version preferred the template here even with a
            # confirmed-open session, and discarded the send result outright
            # (unconditionally marking 'waiting_selection'), which is exactly
            # how a client could see the consent ping succeed and then
            # receive nothing — the failure was silently swallowed.
            if upper in _DECLINE_REPLIES:
                # "Not this week" / "no": end this run instead of sending the
                # topics anyway. The next scheduled run is unaffected.
                wf_update(wf_id, status="rejected")
                _wa_send_free_form(
                    sender_plain,
                    "No problem, we'll skip this one. Your next scheduled update will arrive as usual.",
                )
                return _TWIML_OK
            topics = wf["topics"]
            sid = None
            # Phase 3 (TOPIC_PICKER_V2): page 1 of the two-page list, falling
            # back to its own numbered text; off = the 5-row list below.
            if topics and _topic_picker_v2(sender_plain):
                sid = send_topic_page(sender_plain, wf, 1)
            # Tap-to-choose list first (the reply just opened the 24h window,
            # so in-session content needs no Meta approval); the numbered text
            # and the approved topics-list template stay as fallbacks.
            if topics and not sid and _CONTENT_TOPIC_PICKER:
                sid = _wa_send_template(
                    sender_plain, _CONTENT_TOPIC_PICKER,
                    _topic_picker_variables(wf.get("website_name", ""), topics),
                )
            if topics and not sid:
                lines = [f"{i + 1}. {t['title']}" for i, t in enumerate(topics)]
                sid = _wa_send_free_form(
                    sender_plain,
                    "Here are 5 blog topics for your website:\n\n"
                    + "\n".join(lines)
                    + "\n\nReply with a number (1-5) to select your topic.",
                )
            if not sid and _TMPL_TOPICS_LIST and topics:
                variables = {str(i + 1): topics[i]["title"] for i in range(min(5, len(topics)))}
                sid = _wa_send_template(sender_plain, _TMPL_TOPICS_LIST, variables)
            if sid:
                wf_update(wf_id, status="waiting_selection")
            else:
                wf_update(wf_id, status="error", error_detail="Failed to send topic list after consent reply")
            return _TWIML_OK

        if status == "waiting_selection":
            # Every list version is read here whatever TOPIC_PICKER_V2 says,
            # so lists already in people's chats keep working after a
            # rollback: p1_tN / p2_tN (two-page list), topic_N (5-row list),
            # typed numbers, MORE, FOCUS, OWN (p1_own), or a row's visible text.
            # topic_picker.parse_selection_reply maps each to an absolute
            # index into `topics` (which only ever grows — see topic_picker).
            action = tp.parse_selection_reply(payload, text, wf)

            if action[0] == "more":
                # waiting_selection → loading_more is the lock: a double tap
                # or a Twilio retry fails the claim and is ignored.
                if wf_claim_status(wf_id, "waiting_selection", "loading_more"):
                    send_more_topics(wf_id, sender_plain)
                return _TWIML_OK

            if action[0] == "focus":
                if not _topic_engine_v2():
                    _wa_send_free_form(sender_plain, "Changing the focus isn't available right now — "
                                                     "reply with a number to pick one of your topics.")
                elif int(wf.get("focus_resets") or 0) >= tp.MAX_FOCUS_RESETS:
                    _wa_send_free_form(sender_plain, "You've already changed the focus once for this run. "
                                                     "Reply with a number to pick a topic, or start a fresh "
                                                     "run from your dashboard.")
                elif wf_claim_status(wf_id, "waiting_selection", "waiting_focus"):
                    send_focus_question(wf_id, sender_plain, wf)
                return _TWIML_OK

            if action[0] == "own":
                # Write your own: same lock pattern as Change focus — a double
                # tap fails the second claim and is ignored.
                if wf_claim_status(wf_id, "waiting_selection", "waiting_custom"):
                    send_custom_prompt(wf_id, sender_plain)
                return _TWIML_OK

            if action[0] == "pick":
                idx      = action[1]
                selected = (wf["topics"] or [])[idx]["title"]
                # Atomic waiting_selection → generating claim: two quick
                # replies (or a Twilio retry) must not both start a run.
                if not wf_claim_status(
                    wf_id, "waiting_selection", "generating",
                    selected_index=idx, selected_topic=selected,
                ):
                    return _TWIML_OK
                _wa_send_free_form(
                    sender_plain,
                    f"✦ Great choice! Generating your blog post on:\n\n"
                    f"*{selected}*\n\nThis may take a moment...",
                )
                background_tasks.add_task(generate_and_send_blog, wf_id)
                return _TWIML_OK
            # Anything else falls through, as before.

        if status == "waiting_focus":
            action = tp.parse_focus_reply(payload, text, focus_options(wf))
            if action[0] == "cancel":
                if wf_claim_status(wf_id, "waiting_focus", "waiting_selection"):
                    _wa_send_free_form(sender_plain, "OK — your current topics are still open. "
                                                     "Reply with a number to pick one.")
            elif action[0] == "focus":
                focus = action[1]
                if wf_claim_status(
                    wf_id, "waiting_focus", "researching_focus",
                    focus_override=focus, focus_resets=int(wf.get("focus_resets") or 0) + 1,
                ):
                    _wa_send_free_form(sender_plain, f"Got it — finding new topics on:\n\n*{focus}*\n\n"
                                                     "This takes about a minute and a half.")
                    background_tasks.add_task(research_focus_topics, wf_id)
            else:
                _wa_send_free_form(sender_plain, "Reply with the focus you'd like in a few words, "
                                                 "or CANCEL to keep your current topics.")
            return _TWIML_OK

        if status == "waiting_custom":
            # The reply after Write your own. Typed text is the topic; a
            # pasted link is read (strict timeout) in the background after
            # the claim, so the webhook answers Twilio at once. Either way
            # waiting_custom → generating is the lock against double sends.
            action = tp.parse_custom_reply(payload, text)
            if action[0] == "cancel":
                if wf_claim_status(wf_id, "waiting_custom", "waiting_selection"):
                    _wa_send_free_form(sender_plain, "OK — your topics are still open. "
                                                     "Reply with a number to pick one.")
            elif action[0] == "topic":
                topic  = action[1]
                topics = wf.get("topics") or []
                if wf_claim_status(
                    wf_id, "waiting_custom", "generating",
                    topics=topics + [tp.custom_topic_card(topic)],
                    selected_index=len(topics), selected_topic=topic,
                ):
                    _wa_send_free_form(
                        sender_plain,
                        f"✦ Great choice! Generating your blog post on:\n\n*{topic}*\n\nThis may take a moment...",
                    )
                    background_tasks.add_task(generate_and_send_blog, wf_id)
            elif action[0] == "link":
                if wf_claim_status(wf_id, "waiting_custom", "generating"):
                    _wa_send_free_form(sender_plain, "Reading that link — one moment...")
                    background_tasks.add_task(start_custom_link_topic, wf_id, action[1], action[2])
            else:
                _wa_send_free_form(sender_plain, "Please type your topic in a sentence (a few words at least), "
                                                 "or paste a news link. Reply CANCEL to go back to the list.")
            return _TWIML_OK

        if status in ("loading_more", "researching_focus"):
            # Working on it: taps and replies in this window are ignored so
            # nothing can start twice. Only the slow one gets a note.
            if status == "researching_focus":
                _wa_send_free_form(sender_plain, "Still finding topics on your new focus — "
                                                 "they'll arrive in about a minute.")
            return _TWIML_OK

        ctx = dict(wf.get("topic_run_context") or {})
        sel = int(wf.get("selected_index", -1) if wf.get("selected_index") is not None else -1)
        sel_title = (wf.get("selected_topic") or "").strip()

        if status in ("submitted", "researching_topics", "generating", "preview_sent"):
            # Working on it. Never silent, and never two drafts: a second
            # topic tapped while the first is being written (a double tap or
            # a change of mind) gets a question, not a second generation.
            if status in ("generating", "preview_sent"):
                choice = tp.parse_choice_reply(payload, text) if ctx.get("pending_choice") else None
                if choice is not None:
                    pc = ctx.pop("pending_choice")
                    if choice == 2:
                        ctx["switch_after"] = pc["b"]
                        wf_update(wf_id, topic_run_context=ctx)
                        _wa_send_free_form(sender_plain, f"OK — I'll write *{topic_title(wf, pc['b'])}* instead. "
                                                         "You'll get only that draft.")
                    else:
                        ctx.pop("switch_after", None)
                        wf_update(wf_id, topic_run_context=ctx)
                        _wa_send_free_form(sender_plain, f"OK — sticking with *{sel_title}*. "
                                                         "Previews in a couple of minutes.")
                    return _TWIML_OK
                action = tp.parse_selection_reply(payload, text, wf)
                if action[0] == "pick" and action[1] != sel:
                    ctx["pending_choice"] = {"a": sel, "b": action[1]}
                    wf_update(wf_id, topic_run_context=ctx)
                    _wa_send_free_form(
                        sender_plain,
                        "You picked two topics — which one should I write?\n\n"
                        f"*1* — {sel_title} (writing it now)\n*2* — {topic_title(wf, action[1])}\n\n"
                        "Reply *1* or *2*. I'll only make one.",
                    )
                    return _TWIML_OK
                busy_note(wf, sender_plain, f"Still writing your post on *{sel_title}* — "
                                            "previews in a couple of minutes.")
                return _TWIML_OK
            busy_note(wf, sender_plain, "Your topics are on the way — they'll arrive in about a minute.")
            return _TWIML_OK

        if status in ("switch_selection", "confirm_switch"):
            decision = tp.parse_decision_reply(payload, text, wf)
            if decision[0] in ("approve", "reject"):
                # An Approve/Reject tap on the draft above: leave the switch
                # and decide on the current draft (handled just below).
                if wf_claim_status(wf_id, status, "waiting_approval"):
                    status = "waiting_approval"
                else:
                    return _TWIML_OK

        if status == "switch_selection":
            # CHANGE was tapped and the topic list re-sent: the next pick
            # replaces the draft (switch cap applies); KEEP goes back.
            if tp.parse_yes_keep(payload, text) == "keep":
                if wf_claim_status(wf_id, "switch_selection", "waiting_approval"):
                    _wa_send_free_form(sender_plain, f"OK — keeping your draft on *{sel_title}*. "
                                                     "Reply *APPROVE* or *REJECT*.")
                return _TWIML_OK
            action = tp.parse_selection_reply(payload, text, wf)
            if action[0] == "pick" and action[1] == sel:
                _wa_send_free_form(sender_plain, "That's the topic of your current draft — pick a different one, "
                                                 "or reply *KEEP* to keep the draft.")
            elif action[0] == "pick":
                if begin_switch(wf, sender_plain, action[1], "switch_selection"):
                    background_tasks.add_task(generate_and_send_blog, wf_id)
            elif action[0] == "own":
                if int(ctx.get("topic_switches") or 0) >= tp.MAX_TOPIC_SWITCHES:
                    wf_claim_status(wf_id, "switch_selection", "waiting_approval")
                    _wa_send_free_form(sender_plain, switch_cap_message(wf))
                elif wf_claim_status(wf_id, "switch_selection", "waiting_custom", topic_run_context={
                        **ctx, "topic_switches": int(ctx.get("topic_switches") or 0) + 1}):
                    send_custom_prompt(wf_id, sender_plain)
            else:
                _wa_send_free_form(sender_plain, "Pick one of the topics above (tap it or reply with its number), "
                                                 "or reply *KEEP* to keep your current draft.")
            return _TWIML_OK

        if status == "confirm_switch":
            answer = tp.parse_yes_keep(payload, text)
            pending = ctx.get("pending_switch")
            if answer == "yes" and pending is not None:
                if begin_switch(wf, sender_plain, int(pending), "confirm_switch"):
                    background_tasks.add_task(generate_and_send_blog, wf_id)
            elif answer == "keep":
                ctx.pop("pending_switch", None)
                if wf_claim_status(wf_id, "confirm_switch", "waiting_approval", topic_run_context=ctx):
                    _wa_send_free_form(sender_plain, f"OK — keeping your draft on *{sel_title}*. "
                                                     "Reply *APPROVE* or *REJECT*.")
            else:
                action = tp.parse_selection_reply(payload, text, wf)
                if action[0] == "pick" and action[1] != sel:
                    ctx["pending_switch"] = action[1]           # they tapped yet another topic
                    wf_update(wf_id, topic_run_context=ctx)
                    pending = action[1]
                _wa_send_free_form(sender_plain, f"Reply *YES* to make a new draft on *{topic_title(wf, int(pending or 0))}*, "
                                                 f"or *KEEP* to keep your draft on *{sel_title}*.")
            return _TWIML_OK

        if status == "confirm_new":
            # A tap on a finished run's topic list started this run: confirm
            # before generating (a stray or double tap must not cost a draft).
            answer = tp.parse_yes_keep(payload, text)
            pending = ctx.get("pending_switch")
            if answer == "yes" and pending is not None:
                ctx.pop("pending_switch", None)
                title = topic_title(wf, int(pending))
                if wf_claim_status(wf_id, "confirm_new", "generating", selected_index=int(pending),
                                   selected_topic=title, topic_run_context=ctx):
                    _wa_send_free_form(sender_plain, f"✦ Great choice! Generating your blog post on:\n\n*{title}*"
                                                     "\n\nThis may take a moment...")
                    background_tasks.add_task(generate_and_send_blog, wf_id)
            elif answer == "keep":
                if wf_claim_status(wf_id, "confirm_new", "rejected", error_detail="new post not confirmed"):
                    _wa_send_free_form(sender_plain, "OK — nothing started.")
            else:
                _wa_send_free_form(sender_plain, f"Reply *YES* to start a new post on "
                                                 f"*{topic_title(wf, int(pending or 0))}*, or *NO*.")
            return _TWIML_OK

        if status == "waiting_approval":
            # APPROVE / REJECT as before; plus: switch topic (capped, always
            # confirmed), answer the double-tap question, and a helpful reply
            # to anything else instead of silence.
            if ctx.get("pending_choice"):
                choice = tp.parse_choice_reply(payload, text)
                if choice is not None:
                    pc = ctx.pop("pending_choice")
                    wf_update(wf_id, topic_run_context=ctx)
                    wf["topic_run_context"] = ctx
                    if choice == 2:
                        if begin_switch(wf, sender_plain, int(pc["b"]), "waiting_approval"):
                            background_tasks.add_task(generate_and_send_blog, wf_id)
                    else:
                        _wa_send_free_form(sender_plain, f"OK — your draft on *{sel_title}* is above. "
                                                         "Reply *APPROVE* or *REJECT*.")
                    return _TWIML_OK
            decision = tp.parse_decision_reply(payload, text, wf)
            if decision[0] == "change":
                if int(ctx.get("topic_switches") or 0) >= tp.MAX_TOPIC_SWITCHES:
                    _wa_send_free_form(sender_plain, switch_cap_message(wf))
                elif wf_claim_status(wf_id, "waiting_approval", "switch_selection"):
                    if not send_topic_list(sender_plain, wf):
                        wf_claim_status(wf_id, "switch_selection", "waiting_approval")
                        _wa_send_free_form(sender_plain, "Sorry — I couldn't load your topics. Your draft is still "
                                                         "waiting: reply *APPROVE* or *REJECT*.")
                return _TWIML_OK
            if decision[0] == "pick":
                if int(ctx.get("topic_switches") or 0) >= tp.MAX_TOPIC_SWITCHES:
                    _wa_send_free_form(sender_plain, switch_cap_message(wf))
                elif wf_claim_status(wf_id, "waiting_approval", "confirm_switch",
                                     topic_run_context={**ctx, "pending_switch": decision[1]}):
                    _wa_send_free_form(
                        sender_plain,
                        f"Make a new draft on *{topic_title(wf, decision[1])}* instead of *{sel_title}*?\n\n"
                        "Reply *YES* to switch (the current draft won't be published), or *KEEP* to keep it.",
                    )
                return _TWIML_OK
            if decision[0] == "same":
                _wa_send_free_form(sender_plain, "That's the topic of your current draft — reply *APPROVE* to "
                                                 "publish it, *REJECT* to decline, or *CHANGE* for another topic.")
                return _TWIML_OK
            if decision[0] == "none":
                busy_note(wf, sender_plain, f"Your draft on *{sel_title}* is waiting for you. Reply *APPROVE* to "
                                            "publish, *REJECT* to decline, or *CHANGE* to pick a different topic.",
                          every_s=20)
                return _TWIML_OK
            if upper.startswith("APPROVE"):
                # Atomic claim: a double tap on the Approve button (or a
                # Twilio retry) must not publish twice.
                if not wf_claim_status(wf_id, "waiting_approval", "approved"):
                    return _TWIML_OK

                # Publish immediately (legacy/default behavior) unless this
                # client has explicitly set a separate publish_hour_local —
                # in which case defer to that time instead of publishing in
                # the same instant as the APPROVE reply. If that hour has
                # already passed today, publish now rather than making the
                # client wait a full extra day for content they already
                # approved — see _compute_deferred_publish_time().
                scheduled_at = None
                clerk_user_id = wf.get("clerk_user_id", "")
                if clerk_user_id:
                    from business_profiles_db import db_get_business_profile
                    profile = db_get_business_profile(clerk_user_id) or {}
                    scheduled_at = _compute_deferred_publish_time(
                        profile.get("publish_hour_local"), profile.get("timezone") or "Asia/Kolkata",
                    )

                if scheduled_at is None:
                    _wa_send_free_form(sender_plain, "✅ Blog approved! Publishing to LinkedIn, blog, and podcast…")
                    background_tasks.add_task(notify_publish_results, wf_id, sender_plain)
                else:
                    wf_update(wf_id, scheduled_publish_at=scheduled_at)
                    from zoneinfo import ZoneInfo
                    local_str = scheduled_at.astimezone(ZoneInfo(profile.get("timezone") or "Asia/Kolkata")).strftime("%I:%M %p")
                    _wa_send_free_form(
                        sender_plain,
                        f"✅ Blog approved! It'll publish to LinkedIn, blog, and podcast at {local_str} today."
                        + ("" if ctx.get("is_demo") else f"\n\n{ANOTHER_HINT}"),
                    )
            elif upper.startswith("REJECT"):
                reason = text[6:].strip()
                if not wf_claim_status(wf_id, "waiting_approval", "rejected"):
                    return _TWIML_OK
                _wa_send_free_form(
                    sender_plain,
                    f"❌ Blog declined. Reason noted: {reason or '(none)'}"
                    + ("" if ctx.get("is_demo") else f"\n\n{ANOTHER_HINT}"),
                )
            return _TWIML_OK

    if not wf:
        # The run already ended (Approve/Reject): ANOTHER, or a tap on that
        # run's topic list, starts a new run on the same topics — capped per
        # day, and a tap is confirmed first so a stray tap costs nothing.
        parent = recent_finished_run(sender_plain)
        if parent:
            if upper in tp.ANOTHER_WORDS:
                new_id, why = create_another_run(sender_plain, parent, "waiting_selection")
                if not new_id:
                    _wa_send_free_form(sender_plain, another_refusal(why))
                elif not send_topic_list(sender_plain, wf_get(new_id) or {}):
                    wf_update(new_id, status="error", error_detail="Failed to send topic list for create-another")
                    _wa_send_free_form(sender_plain, another_refusal("error"))
                return _TWIML_OK
            action = tp.parse_selection_reply(payload, text, parent)
            if action[0] == "pick":
                new_id, why = create_another_run(sender_plain, parent, "confirm_new", pending_idx=action[1])
                if not new_id:
                    _wa_send_free_form(sender_plain, another_refusal(why))
                else:
                    _wa_send_free_form(sender_plain, f"Start a new post on *{topic_title(parent, action[1])}*?\n\n"
                                                     "Reply *YES* to start, or *NO*.")
                return _TWIML_OK

    # ── Existing simple approval flow (unchanged logic, bug fixed) ─────────────
    # Bug fix: compare against `sender` (whatsapp:+NNNN) which is what
    # /api/notify/whatsapp stores in approvals[id]["to"] via _normalize_wa().
    # Previously compared against sender_plain (+NNNN) which never matched.
    match = next(
        (r for r in reversed(list(approvals.values()))
         if r["to"] == sender and r["status"] == "pending"),
        None,
    )
    if match and upper.startswith("APPROVE"):
        match["status"] = "approved"
        db_update_approval(match["approval_id"], "approved")
        db_log("approved", approval_id=match["approval_id"], channel="whatsapp")
    elif match and upper.startswith("REJECT"):
        reason = text[6:].strip()
        match["status"] = "rejected"
        match["reason"] = reason
        db_update_approval(match["approval_id"], "rejected", reason)
        db_log("rejected", approval_id=match["approval_id"], channel="whatsapp",
               details={"reason": reason})
    else:
        # Not a reply — check if there's a pending blog to send to this person
        pending = next(
            (r for r in reversed(list(approvals.values()))
             if r["to"] == sender and r["status"] == "pending"),
            None,
        )
        if pending:
            # Send the pending blog approval via TwiML reply (within session — no 63016)
            if TWILIO_FROM and TWILIO_SID and TWILIO_TOKEN:
                try:
                    from twilio.rest import Client as TClient
                    tc = TClient(TWILIO_SID, TWILIO_TOKEN)
                    tc.messages.create(
                        from_=TWILIO_FROM,
                        to=_normalize_wa(sender_plain),
                        body=(
                            f"ContentAI — Blog Approval\n\n"
                            f"*{pending['title']}*\n\n"
                            f"Ref: #{pending['approval_id']}\n\n"
                            f"Reply *APPROVE* to publish\n"
                            f"Reply *REJECT reason* to decline"
                        )
                    )
                except Exception:
                    pass

    return _TWIML_OK


@app.post("/api/webhook/sms", response_class=PlainTextResponse)
async def sms_webhook(request: Request, From: str = Form(...), Body: str = Form(...)):
    """Twilio calls this when the recipient replies to the SMS."""
    # Same signature check as the WhatsApp webhook above — this one was
    # missing entirely, letting anyone forge an APPROVE/REJECT for any
    # pending approval with a single unauthenticated POST.
    await _verify_twilio_signature(request, "SMS")
    return await run_in_threadpool(_handle_sms_webhook, From, Body)


def _handle_sms_webhook(From: str, Body: str):
    sender = From.strip()
    text = Body.strip().upper()

    match = next(
        (r for r in reversed(list(approvals.values()))
         if r["to"] == sender and r["status"] == "pending"),
        None,
    )
    if match:
        if text.startswith("APPROVE"):
            match["status"] = "approved"
            db_update_approval(match["approval_id"], "approved")
            db_log("approved", approval_id=match["approval_id"], channel="sms")
        elif text.startswith("REJECT"):
            reason = Body.strip()[6:].strip()
            match["status"] = "rejected"
            match["reason"] = reason
            db_update_approval(match["approval_id"], "rejected", reason)
            db_log("rejected", approval_id=match["approval_id"], channel="sms",
                   details={"reason": reason})

    return PlainTextResponse("", media_type="text/plain")


@app.post("/api/whatsapp/test-send")
async def test_whatsapp_send(req: WhatsAppRequest, session: dict = Depends(verify_session)):
    """Test endpoint to diagnose WhatsApp issues — super admin only, since it
    sends a real Twilio message to an arbitrary number with no other limit."""
    if not is_super_admin(session.get("_clerk_user_id", "")):
        raise HTTPException(status_code=403, detail="Admin only.")
    if not all([TWILIO_SID, TWILIO_TOKEN, TWILIO_FROM]):
        return {"error": "Twilio not configured"}

    try:
        from twilio.rest import Client
        import asyncio

        client = Client(TWILIO_SID, TWILIO_TOKEN)
        to_wa = _normalize_wa(req.to_number)

        test_body = f"🧪 Test Message\n\nTo: {to_wa}\nFrom: {TWILIO_FROM}\nTime: {datetime.now(timezone.utc).isoformat()}"

        msg = client.messages.create(from_=TWILIO_FROM, to=to_wa, body=test_body)
        result = {"message_sid": msg.sid, "initial_status": msg.status, "error_code": msg.error_code, "polls": []}

        for i in range(15):
            await asyncio.sleep(2)
            msg = client.messages(msg.sid).fetch()
            result["polls"].append({
                "poll": i+1,
                "status": msg.status,
                "error_code": msg.error_code,
                "error_message": msg.error_message if hasattr(msg, 'error_message') else None
            })
            if msg.status in ("delivered", "read", "sent"):
                result["final_status"] = "SUCCESS"
                break
            if msg.status in ("failed", "undelivered"):
                result["final_status"] = "FAILED"
                break

        if msg.status == "queued":
            result["final_status"] = "QUEUED_TOO_LONG"

        return result

    except Exception as e:
        return {"error": str(e), "type": type(e).__name__}


@app.get("/api/whatsapp/template-status")
def template_status(_session: dict = Depends(verify_session)):
    if not TWILIO_TMPL_SID:
        return {"configured": False}
    import requests as req_lib
    from requests.auth import HTTPBasicAuth
    r = req_lib.get(
        f"https://content.twilio.com/v1/Content/{TWILIO_TMPL_SID}/ApprovalRequests",
        auth=HTTPBasicAuth(TWILIO_SID, TWILIO_TOKEN),
    )
    data = r.json()
    wa = data.get("whatsapp", {})
    return {
        "configured": True,
        "template_sid": TWILIO_TMPL_SID,
        "status": wa.get("status", "unknown"),
        "rejection_reason": wa.get("rejection_reason", ""),
    }


@app.get("/api/approval/{approval_id}")
async def get_approval(approval_id: str, _session: dict = Depends(verify_session)):
    record = approvals.get(approval_id.upper())
    if not record:
        record = db_get_approval(approval_id)
    if not record:
        raise HTTPException(status_code=404, detail="Approval not found")
    return record


_BUNDLES = {
    f"{name}_{ext}": f"static/{name}/{name}.{ext}"
    for name in ("landing", "dashboard") for ext in ("js", "css")
}
_index_page: dict = {}


def _render_index() -> dict:
    """
    static/index.html with the few facts its startup script needs written in:
    the bundle URLs (see _static_cache_headers) and the public config it used
    to make two extra requests for before it could even begin signing in.
    Rebuilt only when one of the files changes.
    """
    files = ["static/index.html", *_BUNDLES.values()]
    stamp = [os.stat(f).st_mtime_ns for f in files]
    if _index_page.get("stamp") != stamp:
        def _digest(path: str) -> str:
            with open(path, "rb") as fh:
                return hashlib.sha256(fh.read()).hexdigest()[:12]

        boot = {
            "bundles": {k: f"/{path}?v={_digest(path)}" for k, path in _BUNDLES.items()},
            "clerkKey": CLERK_PUBLISHABLE_KEY,
            "hasApiKey": bool(SERVER_KEY),
        }
        with open("static/index.html", encoding="utf-8") as fh:
            html = fh.read().replace("/*NS_BOOT*/null", json.dumps(boot).replace("<", "\\u003c"), 1)
        etag = f'W/"{hashlib.sha256(html.encode()).hexdigest()[:20]}"'
        _index_page.update(stamp=stamp, html=html, etag=etag)
    return _index_page


@app.get("/")
def root(request: Request):
    page = _render_index()
    headers = {"Cache-Control": "no-cache", "ETag": page["etag"]}
    if page["etag"] in request.headers.get("if-none-match", ""):
        return Response(status_code=304, headers=headers)
    return HTMLResponse(page["html"], headers=headers)

# Dedicated Google Ads landing page — deliberately separate from
# landing_frontend's homepage rather than routing paid traffic there. A paid
# click benefits from message-match to the search query and a single CTA;
# the homepage has several (nav links, live simulator, multiple sections)
# built for an organic visitor browsing freely. Hand-authored static file,
# same pattern as static/index.html, so it never touches the landing_frontend
# Vite build. The "Start free trial" CTA still lands on "/" — this page's
# only job is to convert a cold, high-intent click into that real flow.
@app.get("/demo")
async def demo_landing():
    return FileResponse(
        "static/demo.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )

# Free GBP Health Report — public lead magnet, same hand-authored static
# pattern as /demo above; POST /api/gbp-report (gbp_report_routes.py) is the
# only backend surface it talks to, no Clerk/Zernio involved.
@app.get("/gbp-report")
async def gbp_report_landing():
    return FileResponse(
        "static/gbp-report.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )

app.mount("/static", StaticFiles(directory="static"), name="static")

# ── Topic Research Router (isolated new feature) ─────────────────────────────
from topic_routes import create_router as _create_topic_router
# Billable routers (each has only Gemini/OpenAI generation endpoints) get
# require_approved_client — same session dict as verify_session, plus the
# approved / not-deactivated tenant gate.
app.include_router(_create_topic_router(require_approved_client))

# ── AI Content Generation Router (Phase 5) ────────────────────────────────────
from content_routes import create_router as _create_content_router
app.include_router(_create_content_router(require_approved_client))

# ── Social Post Generation Router (Phase 6) ───────────────────────────────────
from social_routes import create_router as _create_social_router
app.include_router(_create_social_router(require_approved_client))

# ── Internal CMS Dashboard Router ────────────────────────────────────────────
from internal_cms_routes import create_router as _create_internal_cms_router
app.include_router(_create_internal_cms_router(verify_session))

# ── Social Image Generation Router ───────────────────────────────────────────
from social_image_routes import create_router as _create_social_image_router
app.include_router(_create_social_image_router(require_approved_client))

# ── LinkedIn OAuth + Publishing Router ───────────────────────────────────────
from linkedin_routes import create_router as _create_linkedin_router
app.include_router(_create_linkedin_router(verify_session))

# ── Zernio (LinkedIn company-page publishing) Router ─────────────────────────
from zernio_routes import create_router as _create_zernio_router
app.include_router(_create_zernio_router(verify_session))

# ── WhatsApp Automation Pipeline Router ──────────────────────────────────────
from whatsapp_workflow_routes import create_router as _create_wa_pipeline_router
app.include_router(_create_wa_pipeline_router(verify_session))

# ── Business Profile / Plan / Onboarding Router ──────────────────────────────
from business_routes import create_router as _create_business_router
app.include_router(_create_business_router(verify_session))

# ── Admin Router ──────────────────────────────────────────────────────────────
from admin_routes import create_router as _create_admin_router
app.include_router(_create_admin_router(verify_session))

# ── Brand kit (website colours/fonts/logo + client overrides, see brand_kit_routes.py) ──
from brand_kit_routes import create_router as _create_brand_kit_router
app.include_router(_create_brand_kit_router(verify_session))

# ── Public Content API (shared multi-tenant blog/podcast feed) ──────────────
from public_content_routes import create_router as _create_public_content_router
app.include_router(_create_public_content_router(verify_session))

# ── Ads (connect ad accounts, budget ceiling, campaign list — see ads_routes.py) ──
from ads_routes import create_router as _create_ads_router
app.include_router(_create_ads_router(verify_session))

# ── GBP review auto-responder (see gbp_reviews_routes.py) ───────────────────
from gbp_reviews_routes import create_router as _create_gbp_reviews_router
app.include_router(_create_gbp_reviews_router(verify_session))

# ── GBP listing optimization + review-request link (connected clients) ──────
from gbp_listing_routes import create_router as _create_gbp_listing_router
app.include_router(_create_gbp_listing_router(verify_session))

# ── Free GBP Health Report — public lead magnet (see gbp_report_routes.py) ──
from gbp_report_routes import create_router as _create_gbp_report_router
app.include_router(_create_gbp_report_router(verify_session))

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    print(f"\n[NetraSocial] Running at http://localhost:{port}\n")
    # 0.0.0.0, not "localhost" — a hosting platform's reverse proxy (Render,
    # Railway, etc.) connects from outside the loopback interface, and
    # "localhost" would make the app completely unreachable in production.
    uvicorn.run(app, host="0.0.0.0", port=port, reload=False)

