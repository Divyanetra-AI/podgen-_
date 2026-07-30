# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

ContentAI — a FastAPI backend + single-file vanilla JS frontend for AI-assisted
content production: blog/article generation, podcast (TTS) generation, social
posts, LinkedIn publishing, and a WhatsApp-driven content pipeline (URL → topics
→ blog draft → WhatsApp approval), all backed by Gemini and Neon Postgres.

## Commands

```bash
pip install -r requirements.txt   # install deps (Python)
cp .env.example .env              # then fill in GEMINI_API_KEY at minimum
python main.py                    # run the server → http://localhost:8000
```

`install.bat` / `run.bat` are Windows wrappers around the same two steps.
There is no test suite, linter, or build step in this repo.

The app boots and serves the UI even with most integrations unconfigured —
missing `DATABASE_URL` degrades to in-memory-only mode, missing Twilio/LinkedIn
keys just disable those specific endpoints at call time.

## Architecture

**Single FastAPI app, routers merged from feature modules.** `main.py` owns
the core endpoints directly (blog/podcast/audio generation, WhatsApp/SMS
notify, webhooks, auth) and additionally mounts routers from `*_routes.py`
modules for topics, articles, social, internal CMS, social images, LinkedIn,
and the WhatsApp pipeline. Each route module exposes a `create_router(verify_session: Callable) -> APIRouter`
factory — `verify_session` (defined in `main.py`) is passed in rather than
imported, specifically to avoid circular imports. When adding a new feature
area, follow this same factory pattern rather than importing from `main.py`.

**Auth is Clerk, JWT-verified per request.** The frontend gets a session JWT
from Clerk JS and sends it as `Authorization: Bearer`. `verify_session()` in
`main.py` derives the Clerk JWKS URL from the publishable key (base64-decoded
domain) and verifies the RS256 token via `PyJWKClient`. Verified sessions are
cached in-memory by `clerk_user_id` (`user_settings_cache`). There is no
separate login/session-cookie system despite `LoginRequest`/`ADMIN_USER` env
vars existing — those are legacy/unused by the current auth path.

**Persistence layer (`database.py`) is one shared SQLAlchemy `Base`.**
Feature-specific ORM models live in their own `*_db.py` modules (`topic_db.py`,
`content_db.py`, `social_db.py`, `cms_content_db.py`, `linkedin_db.py`,
`whatsapp_workflow_db.py`), but all import `Base` from `database.py` so that a
single `Base.metadata.create_all()` (called from `startup_event()` in
`main.py`) creates every table. **Table registration only happens if the
owning route module has been imported** — this is why `topic_routes.py` etc.
import their `*_db` module even when unused, with a comment explaining the
ordering requirement. If you add a new `*_db.py` model, make sure something
imports it before `init_db()` runs at startup, or its table will silently
never be created. The whole layer degrades gracefully: `DB_AVAILABLE` is
`False` and all `db_*` helpers become no-ops when `DATABASE_URL` is unset.

**AI/business-logic services are decoupled from FastAPI on purpose.**
`ai_content_service.py`, `ai_research_service.py`, `research_agent.py`,
`content_generator.py`, `linkedin_publisher.py`, `social_image_generator.py`
take plain arguments (API keys, config) and have no imports from `main.py`,
routes, or DB helpers — they're callable from any route or script. Keep new
service modules the same way; wire Gemini/Twilio/LinkedIn config through
function args, not module-level globals shared with routes.

**WhatsApp pipeline is a state machine**, distinct from the older blocking
`/api/notify/whatsapp` used for one-off approvals. `whatsapp_workflow_db.py`
tracks a `workflows` row per session through:
`submitted → session_pending → waiting_selection → generating → preview_sent → waiting_approval → approved | rejected | error`.
`whatsapp_workflow_routes.py` implements `POST /api/workflow/start` and the
scrape → Gemini-topics → blog → WhatsApp-preview flow; inbound Twilio replies
are still routed through the webhook handler in `main.py`
(`/api/webhook/whatsapp`), which imports helpers back from
`whatsapp_workflow_routes.py`. Twilio sends in this module are direct
non-blocking REST POSTs (`requests` + `HTTPBasicAuth`), unlike the blocking
`twilio.rest.Client` calls elsewhere in `main.py`.

**Frontend is one static file**, `static/index.html` (~190KB, HTML/CSS/JS
inline, no build step, no framework). It's mounted at `/static` and served at
`/`. Tabs (Blog / Podcast / Research / CMS / WA Pipeline) are plain
show/hide panels toggled by `swTab()`. Clerk JS is loaded dynamically at
runtime from a CDN URL derived from the publishable key fetched via
`/api/clerk-config`.

**No Strapi integration.** The pipeline used to additionally push the
primary client's blog/podcast into a separate Strapi CMS
(`strapi_service.py`, gated to one hardcoded client) — this was removed.
Every client, including the former primary one, now publishes exclusively
through the multi-tenant `published_content` table
(`publish_workflow_to_public_api` in `whatsapp_workflow_routes.py`), which
is what each client's own website (via `static/embed.js` or a direct fetch
against `public_content_routes.py`) reads from. `cms_content_db.py`/
`internal_cms_routes.py` are a separate, unrelated internal CMS dashboard
(its own `cms_posts` table with a draft → approved → published workflow) —
not a Strapi replacement.
