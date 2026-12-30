# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

ContentAI ("NetraSocial") — a FastAPI backend + hybrid landing/dashboard
frontend for multi-tenant AI-assisted content production: blog/article
generation, podcast (TTS) generation, social posts, LinkedIn publishing
(direct OAuth and via Zernio company pages), paid ad campaigns, and a
WhatsApp-driven content pipeline (URL → topics → blog draft → WhatsApp
approval → publish), all backed by Gemini/OpenAI and Neon Postgres.

## Commands

```bash
pip install -r requirements.txt   # install deps (Python)
cp .env.example .env              # then fill in GEMINI_API_KEY at minimum
python main.py                    # run the server → http://localhost:8000
```

`install.bat` / `run.bat` are Windows wrappers around the same two steps.
There is no Python test suite, linter, or build step for the backend.

```bash
.venv/bin/python verify_env.py    # read-only check that every configured
                                   # credential actually works; run after
                                   # rotating secrets and before deploying
```

Frontend bundles (see Architecture below) are separate Vite/React projects,
each with its own `node_modules`:

```bash
cd dashboard_frontend && npm run dev     # http://localhost:3001
cd landing_frontend && npm run dev       # http://localhost:3000
npm run build                            # either dir; outputs to static/dashboard or static/landing
npm run lint                             # tsc --noEmit — the only "lint" either project has
```

A pre-commit hook blocks staged `.env` files and credential-shaped strings
(this repo has leaked `.env` before — see `SECRET_ROTATION.md`). It is not
enabled by default per clone:

```bash
git config core.hooksPath .githooks
```

The app boots and serves the UI even with most integrations unconfigured —
missing `DATABASE_URL` degrades to in-memory-only mode, missing Twilio/
LinkedIn/Zernio/S3 keys just disable those specific endpoints at call time.

## Architecture

**Single FastAPI app, routers merged from feature modules.** `main.py` owns
the core endpoints directly (blog/podcast/audio generation, WhatsApp/SMS
notify, webhooks, auth) and additionally mounts routers from `*_routes.py`
modules: `topic_routes`, `content_routes`, `social_routes`,
`internal_cms_routes`, `social_image_routes`, `linkedin_routes`,
`zernio_routes`, `whatsapp_workflow_routes`, `business_routes`,
`admin_routes`, `public_content_routes`, `ads_routes`. Each exposes a
`create_router(verify_session: Callable) -> APIRouter` factory —
`verify_session` (defined in `main.py`) is passed in rather than imported,
specifically to avoid circular imports. When adding a new feature area,
follow this same factory pattern rather than importing from `main.py`.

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
`whatsapp_workflow_db.py`, `business_profiles_db.py`, `ad_accounts_db.py`,
`ad_campaigns_db.py`, `published_content_db.py`, `zernio_db.py`), but all
import `Base` from `database.py` so that a single `Base.metadata.create_all()`
(called from `startup_event()` in `main.py`) creates every table. **Table
registration only happens if the owning route module has been imported** —
this is why route modules import their `*_db` module even when unused, with
a comment explaining the ordering requirement. If you add a new `*_db.py`
model, make sure something imports it before `init_db()` runs at startup, or
its table will silently never be created. Schema changes are hand-written
`ALTER TABLE IF NOT EXISTS` statements in `database.py`'s init path, not a
migration framework — new columns on existing tables need a manual entry
there. The whole layer degrades gracefully: `DB_AVAILABLE` is `False` and
all `db_*` helpers become no-ops when `DATABASE_URL` is unset. Use
`get_read_db()` for code that only reads (one round trip, no transaction) and
`get_db()` for anything that writes. Handlers doing blocking I/O should be
plain `def`, since inside `async def` they stall every other request.

**AI/business-logic services are decoupled from FastAPI on purpose.**
`ai_content_service.py`, `ai_research_service.py`, `research_agent.py`,
`content_generator.py`, `podcast_generator.py`, `social_image_generator.py`,
`linkedin_publisher.py`, `zernio_service.py`, `ads_agent_service.py` take
plain arguments (API keys, config) and have no imports from `main.py`,
routes, or DB helpers — they're callable from any route or script. Keep new
service modules the same way; wire Gemini/OpenAI/Twilio/LinkedIn/Zernio
config through function args, not module-level globals shared with routes.
Text generation (topic research, blog, podcast script/TTS) runs on Gemini;
every generated image (blog/podcast covers, social graphics) runs on OpenAI's
gpt-image-2, chosen for noticeably sharper text/layout rendering than
Gemini's image model — the only place this codebase crosses providers.

**Social images prefer real reference photos over invented graphics when
one can be found.** `entity_image_service.py` fetches real photos relevant
to a topic from Wikimedia (a precise per-title lookup if the topic names a
well-known real person/company, e.g. a news-style post about a named
figure; otherwise a handful of Gemini-generated, concrete/photographable
search queries against Wikimedia Commons, topped up with a small pre-vetted
generic-category fallback if that finds nothing) — always requesting listed
thumbnail sizes, never raw originals, since Wikimedia's abuse-throttle
triggers almost immediately on full-resolution downloads. `whatsapp_workflow_routes.py`
passes whatever comes back into `generate_social_image()`
(`social_image_generator.py`), which switches from `images.generate()`
(an invented abstract graphic) to `images.edit()` composing the real
reference(s) instead — only for `instagram`/`facebook`, which is also what
the shared hero image (reused for blog cover/LinkedIn/Twitter) is generated
as. An empty/failed lookup falls back to the original abstract-graphic path
unchanged, so this is additive, never a hard dependency.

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
`twilio.rest.Client` calls elsewhere in `main.py`. `scheduler_service.py`
(an APScheduler `BackgroundScheduler` started from `startup_event()`, thread-
based, no asyncio) fires this same pipeline automatically per client on their
onboarded cadence/local time — generation and the WhatsApp preview only; the
approve/reject gate in the webhook state machine still has to clear before
anything publishes, so the scheduler cannot cause a blind auto-publish.

**Ads are proposal-then-approve, never auto-spend.** `ads_agent_service.py`
only ever drafts a paid-campaign proposal from `zernio_service`'s connected
ad accounts (Meta/LinkedIn Ads) and summarizes live performance — it never
calls the underlying "create campaign" API itself. Launching a drafted
campaign requires an explicit WhatsApp `APPROVE AD` reply (handled in
`main.py`'s webhook, alongside `REJECT AD` / `SET BUDGET`) or the dashboard's
equally-authenticated Approve/Reject controls (`ads_routes.py`) — both paths
call the same `launch_ad_campaign()`, so they can't drift apart, and the
budget is re-validated against the client's `max_ad_budget_daily` ceiling
independently at launch time regardless of what the agent proposed.

**Client onboarding gates on manual admin review.** `business_routes.py`
(`/api/business/onboard`, plan selection, website scrape or manual details)
writes a `business_profiles` row per Clerk user, but `admin_routes.py`
maintains the approval queue that must clear before that client is usable —
plan-based feature gating itself is currently disabled (every approved
client gets full access).

**Every client publishes through one multi-tenant table**, not a CMS
integration. `publish_workflow_to_public_api` in `whatsapp_workflow_routes.py`
writes to `published_content_db.py`'s `published_content` table, which
`public_content_routes.py` serves back out as an intentionally
unauthenticated, CORS-open read API — each client's own website (via
`static/embed.js` or a direct fetch) reads from it. A prior Strapi
integration that pushed one hardcoded client's blog/podcast into a separate
CMS has been fully removed; only leftover column names
(`strapi_blog_id`, etc.) remain as artifacts in `whatsapp_workflow_db.py`/
`database.py`, and `.env.example` still lists now-unused `STRAPI_*` vars.
`cms_content_db.py`/`internal_cms_routes.py` are a separate, unrelated
internal CMS dashboard (its own `cms_posts` table with a draft → approved →
published workflow) — not a Strapi replacement. Podcast audio/covers are
hosted on S3-compatible object storage (`media_storage.py`, Cloudflare R2
recommended) because neither Zernio's presign endpoint (images/video/PDF
only) nor Strapi (single-tenant) could serve them.

**Frontend is a landing/dashboard shell, not a single tabbed app.**
`static/index.html` is a thin shell that shows a marketing landing screen by
default and swaps to a dashboard screen once Clerk resolves the auth state.
The two screens are independently-built Tailwind/React 19 bundles compiled
from standalone Vite projects at the repo root — `landing_frontend/` and
`dashboard_frontend/` — into fixed, non-hashed filenames
(`static/landing/landing.{css,js}`, `static/dashboard/dashboard.{css,js}`).
Because the filenames don't change on rebuild, `main.py`'s `_render_index()`
writes `?v=<content hash>` bundle URLs (plus the public Clerk key) into
`index.html`, and `_static_cache_headers` marks those URLs immutable while
un-versioned ones stay `no-cache`. Keep each bundle a single file: a split
chunk would import the entry without `?v=` and run it twice. `loadBundle()`
in `index.html` downloads only the screen about to be shown, into
`<style media="not all">` tags that `show()` toggles. Visitors with no sign of
a previous session see the landing page immediately, before Clerk has loaded;
anyone who may be signed in waits on the boot screen instead. The two screens are never
shown at once, and only one of the two Tailwind builds' utility classes may
be active at a time (concatenating both corrupts responsive utility
precedence).

**Must stay single-instance.** Session/approval state
(`user_settings_cache`, `approvals` in `main.py`) lives in in-memory dicts,
and `scheduler_service.py`'s pipeline scheduler is in-process APScheduler —
running more than one instance or worker would duplicate-send scheduled
WhatsApp messages and ad proposals and fragment session state across
processes. `render.yaml` deploys this as a single Render web service
(`numInstances` intentionally left at the default of 1, `starter` plan or
higher — not free, since free-tier idle spin-down would silently delay or
skip scheduled pipeline runs). Don't add a `--workers` flag or horizontal
scaling without first moving that state to something shared/external.
