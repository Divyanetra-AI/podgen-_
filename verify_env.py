#!/usr/bin/env python
"""
Verify every credential in .env actually works — run this after rotating
secrets and BEFORE deploying, so a bad paste is caught locally instead of at
8am when the scheduler tries to message a client.

    .venv/bin/python verify_env.py

Every check is READ-ONLY. Nothing here sends a WhatsApp message, publishes a
post, spends ad budget, or writes to the database. Secrets are never printed:
values are shown as a length and a short fingerprint so you can confirm the
right key is loaded without exposing it in a terminal or screenshot.

Exit code is 0 only if every configured service passes, so this is safe to
use as a deploy gate.
"""
from __future__ import annotations

import hashlib
import os
import sys

from dotenv import load_dotenv

load_dotenv()

# (label, env var, required) — required=False means "skip quietly if unset"
CHECKS: list[tuple[str, str, bool]] = []

OK, FAIL, SKIP = "\033[32m  OK  \033[0m", "\033[31m FAIL \033[0m", "\033[33m SKIP \033[0m"
results: list[tuple[str, bool | None, str]] = []


def fingerprint(value: str) -> str:
    """Non-reversible identifier so two people can confirm they hold the same
    secret without either revealing it."""
    if not value:
        return "unset"
    return f"len={len(value)} sha256:{hashlib.sha256(value.encode()).hexdigest()[:8]}"


def record(name: str, ok: bool | None, detail: str) -> None:
    results.append((name, ok, detail))
    marker = SKIP if ok is None else (OK if ok else FAIL)
    print(f"[{marker}] {name:22} {detail}")


def check_database() -> None:
    url = os.getenv("DATABASE_URL", "")
    if not url:
        return record("DATABASE_URL", None, "not set — app runs memory-only")
    try:
        from sqlalchemy import create_engine, text

        engine = create_engine(url, connect_args={} if "sslmode" in url else {"sslmode": "require"})
        with engine.connect() as c:
            c.execute(text("select 1"))
            clients = c.execute(text("select count(*) from business_profiles")).scalar()
            wf = c.execute(text("select count(*) from workflows")).scalar()
        host = url.split("@")[-1].split("/")[0] if "@" in url else "?"
        record("DATABASE_URL", True, f"connected to {host} — {clients} clients, {wf} workflows")
    except Exception as exc:
        record("DATABASE_URL", False, f"{type(exc).__name__}: {str(exc)[:110]}")


def check_gemini() -> None:
    key = os.getenv("GEMINI_API_KEY", "")
    model = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
    if not key:
        return record("GEMINI_API_KEY", False, "not set — topics/blog/podcast generation will fail")
    try:
        import google.generativeai as genai

        genai.configure(api_key=key)
        names = [m.name for m in genai.list_models()]
        has = any(model in n for n in names)
        record(
            "GEMINI_API_KEY",
            has,
            f"{fingerprint(key)} — {len(names)} models"
            + ("" if has else f"; but GEMINI_MODEL '{model}' NOT among them"),
        )
    except Exception as exc:
        record("GEMINI_API_KEY", False, f"{type(exc).__name__}: {str(exc)[:110]}")


def check_openai() -> None:
    key = os.getenv("OPENAI_API_KEY", "")
    model = os.getenv("OPENAI_MODEL", "gpt-5.6-sol")
    if not key:
        return record("OPENAI_API_KEY", False, "not set — posts/ads/image generation will fail")
    try:
        from openai import OpenAI

        client = OpenAI(api_key=key)
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "Reply with exactly one word: OK"}],
        )
        ok = bool(resp.choices[0].message.content)
        record(
            "OPENAI_API_KEY",
            ok,
            f"{fingerprint(key)} — model '{model}' responded" if ok else f"model '{model}' returned no content",
        )
    except Exception as exc:
        record("OPENAI_API_KEY", False, f"{type(exc).__name__}: {str(exc)[:110]}")


def check_clerk() -> None:
    pk = os.getenv("NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY", "")
    sk = os.getenv("CLERK_SECRET_KEY", "")
    if not pk:
        record("CLERK_PUBLISHABLE", False, "not set — login is impossible")
    else:
        try:
            import base64

            import requests

            suffix = pk.split("_", 2)[-1]
            domain = base64.b64decode(suffix + "=" * ((-len(suffix)) % 4)).decode().rstrip("$")
            r = requests.get(f"https://{domain}/.well-known/jwks.json", timeout=15)
            n_keys = len(r.json().get("keys", []))
            record("CLERK_PUBLISHABLE", r.ok and n_keys > 0, f"JWKS at {domain} — {n_keys} signing key(s)")
        except Exception as exc:
            record("CLERK_PUBLISHABLE", False, f"{type(exc).__name__}: {str(exc)[:110]}")

    if not sk:
        record("CLERK_SECRET_KEY", None, "not set — unused by the current auth path")
    else:
        try:
            import requests

            r = requests.get(
                "https://api.clerk.com/v1/users?limit=1",
                headers={"Authorization": f"Bearer {sk}"},
                timeout=15,
            )
            record("CLERK_SECRET_KEY", r.ok, f"{fingerprint(sk)} — API returned {r.status_code}")
        except Exception as exc:
            record("CLERK_SECRET_KEY", False, f"{type(exc).__name__}: {str(exc)[:110]}")


def check_twilio() -> None:
    sid = os.getenv("TWILIO_ACCOUNT_SID", "")
    tok = os.getenv("TWILIO_AUTH_TOKEN", "")
    if not (sid and tok):
        return record("TWILIO", False, "SID/token not set — no WhatsApp or SMS")
    try:
        import requests
        from requests.auth import HTTPBasicAuth

        r = requests.get(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}.json",
            auth=HTTPBasicAuth(sid, tok),
            timeout=15,
        )
        if not r.ok:
            return record("TWILIO", False, f"auth failed — HTTP {r.status_code}")
        status = r.json().get("status", "?")
        record("TWILIO", status == "active", f"account {status}, token {fingerprint(tok)}")

        # Content templates the pipeline actually sends.
        for label, var in (
            ("TWILIO_TMPL_TOPICS", "TWILIO_TEMPLATE_TOPICS_LIST_SID"),
            ("TWILIO_TMPL_GREETING", "TWILIO_TEMPLATE_GREETING_SID"),
        ):
            csid = os.getenv(var, "")
            if not csid:
                record(label, None, "not set — falls back to a free-form message")
                continue
            cr = requests.get(
                f"https://content.twilio.com/v1/Content/{csid}",
                auth=HTTPBasicAuth(sid, tok),
                timeout=15,
            )
            record(label, cr.ok, f"template {'found' if cr.ok else f'MISSING (HTTP {cr.status_code})'}")
    except Exception as exc:
        record("TWILIO", False, f"{type(exc).__name__}: {str(exc)[:110]}")


def check_zernio() -> None:
    key = os.getenv("ZERNIO_API_KEY", "")
    if not key:
        return record("ZERNIO_API_KEY", None, "not set — social publishing and ads disabled")
    try:
        import requests

        r = requests.get(
            "https://api.zernio.com/v1/profiles",
            headers={"Authorization": f"Bearer {key}"},
            timeout=20,
        )
        record("ZERNIO_API_KEY", r.status_code < 400, f"{fingerprint(key)} — API returned {r.status_code}")
    except Exception as exc:
        record("ZERNIO_API_KEY", False, f"{type(exc).__name__}: {str(exc)[:110]}")


def check_media_storage() -> None:
    """Podcast audio host. Unset is a valid state — podcasts degrade and the
    rest of the pipeline still publishes — so this reports SKIP, not FAIL."""
    import media_storage

    if not media_storage.is_configured():
        missing = [
            n for n, v in [
                ("ENDPOINT", os.getenv("MEDIA_S3_ENDPOINT")),
                ("BUCKET", os.getenv("MEDIA_S3_BUCKET")),
                ("ACCESS_KEY", os.getenv("MEDIA_S3_ACCESS_KEY")),
                ("SECRET_KEY", os.getenv("MEDIA_S3_SECRET_KEY")),
                ("PUBLIC_BASE", os.getenv("MEDIA_S3_PUBLIC_BASE")),
            ] if not v
        ]
        return record("MEDIA_S3 (podcasts)", None, f"not set — missing {', '.join(missing)}; podcasts will be skipped")
    try:
        import boto3
        from botocore.config import Config

        c = boto3.client(
            "s3",
            endpoint_url=os.getenv("MEDIA_S3_ENDPOINT"),
            aws_access_key_id=os.getenv("MEDIA_S3_ACCESS_KEY"),
            aws_secret_access_key=os.getenv("MEDIA_S3_SECRET_KEY"),
            region_name=os.getenv("MEDIA_S3_REGION", "auto"),
            config=Config(signature_version="s3v4"),
        )
        bucket = os.getenv("MEDIA_S3_BUCKET")
        c.head_bucket(Bucket=bucket)
        record("MEDIA_S3 (podcasts)", True, f"bucket '{bucket}' reachable, public base {os.getenv('MEDIA_S3_PUBLIC_BASE')}")
    except Exception as exc:
        record("MEDIA_S3 (podcasts)", False, f"{type(exc).__name__}: {str(exc)[:110]}")


def check_identity_vars() -> None:
    """Not credentials, but wrong values here silently change who gets what."""
    primary = os.getenv("PRIMARY_CLIENT_CLERK_USER_ID", "")
    admins = os.getenv("SUPER_ADMIN_EMAILS", "")
    record(
        "PRIMARY_CLIENT",
        bool(primary),
        f"{primary[:18]}… (seeded once at startup, skips the onboarding flow)" if primary else "unset",
    )
    record(
        "SUPER_ADMIN_EMAILS",
        bool(admins),
        f"{len([e for e in admins.split(',') if e.strip()])} admin(s) configured" if admins else "unset — nobody can approve clients",
    )


def main() -> int:
    print("\nVerifying .env against live services (read-only)\n" + "─" * 72)
    check_database()
    check_gemini()
    check_openai()
    check_clerk()
    check_twilio()
    check_zernio()
    check_media_storage()
    check_identity_vars()
    print("─" * 72)

    failed = [n for n, ok, _ in results if ok is False]
    skipped = [n for n, ok, _ in results if ok is None]
    if failed:
        print(f"\n{len(failed)} FAILED: {', '.join(failed)}")
        print("Do not deploy until these pass.\n")
        return 1
    print(f"\nAll configured services OK." + (f" ({len(skipped)} optional skipped)" if skipped else "") + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
