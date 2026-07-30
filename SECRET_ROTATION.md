# Secret rotation

## Why this is needed

`.env` was committed in `9872e95` and `c9dd5fc`, and both commits are pushed to
`origin/main`. `55592bd` ran `git rm --cached .env`, which stops *tracking* the
file but does **not** remove it from history — the values are still readable in
those commits, in every clone, and in every fork.

A comparison of the committed values against the current `.env` found **17
secrets that are still valid**. The repository is private, so this is not an
active incident, but anyone with repo access holds production database
credentials.

Rotate first. Scrubbing history without rotating changes nothing, because
anyone who already cloned the repo keeps the old values regardless.

## Order matters

Rotate `DATABASE_URL` **last**. Everything else can be swapped with the app
running; changing the database connection string mid-flight will drop the
scheduler's connection pool. Plan a short restart around it.

| # | Secret | Where to rotate | Notes |
|---|---|---|---|
| 1 | `GEMINI_API_KEY` | [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey) | Create the new key, update `.env`, then delete the old one. |
| 2 | `TWILIO_AUTH_TOKEN` | Twilio Console → Account → API keys & tokens → **Auth Token** → Request secondary token, then promote | Twilio supports a primary/secondary pair, so you can promote with zero downtime. `TWILIO_ACCOUNT_SID` is an identifier, not a secret — it does not need rotating, but it was exposed alongside the token. |
| 3 | `CLERK_SECRET_KEY` | [dashboard.clerk.com](https://dashboard.clerk.com) → your app → API Keys → Secret keys → regenerate | `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` is public by design (it ships in the browser bundle) — no action needed. |
| 4 | `META_WA_TOKEN` | developers.facebook.com → your app → WhatsApp → API Setup | Only used by the optional Meta Cloud API path. |
| 5 | `ZERNIO_API_KEY` | [zernio.com](https://zernio.com) → API Keys | Revoking this drops LinkedIn/Twitter/Instagram publishing and ads until the new key is in place. |
| 6 | `STRAPI_API_TOKEN` | Strapi admin → Settings → API Tokens → regenerate (if the Strapi instance still exists) | The Strapi integration itself was removed from the app — this is only about revoking a credential that was previously exposed. |
| 7 | `TWILIO_TEMPLATE_*` SIDs | Twilio Console → Messaging → Content Template Builder | Identifiers, not secrets. No rotation needed; listed only because they were in the leaked file. |
| 8 | `DATABASE_URL` | [console.neon.tech](https://console.neon.tech) → your project → Roles → reset password | **Do this last.** Copy the new pooled connection string, keep `?sslmode=require`. |

`ADMIN_USER` / `ADMIN_PASS` are legacy and unused by the current Clerk auth
path — see the note in `CLAUDE.md`. Rotating them changes nothing, but remove
them from `.env` so nobody mistakes them for live credentials.

## After rotating

```bash
.venv/bin/python verify_env.py
```

Read-only: it connects to each service and reports OK/FAIL without sending a
message, publishing anything, or spending budget. Secrets are printed as a
length plus a short SHA-256 fingerprint, so you can confirm the right value is
loaded without exposing it. Exit code is 0 only when everything configured
passes, so it works as a deploy gate.

Then update the same values in **Render → your service → Environment**. Every
secret in `render.yaml` is `sync: false`, meaning Render stores it in its own
dashboard rather than in this repo — the local `.env` and the deployed
environment are separate and must be updated separately.

## Optionally: purge history

Only worth doing if this repo will ever be made public or shared more widely.
It is destructive.

```bash
pip install git-filter-repo
git filter-repo --path .env --invert-paths
git push --force --all
```

Every commit SHA changes, so anyone else with a clone must re-clone rather than
pull. Old SHAs stay reachable in GitHub's cache until GitHub Support purges
them — contact them if that matters. Rotation makes the exposed values
worthless either way, which is why it is the step that actually fixes this.
