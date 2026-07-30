"""
Media Storage — public hosting for generated podcast audio and cover images.

Podcast audio needs a public URL that three things read from: the WhatsApp
preview Twilio fetches, published_content.audio_url that every client's own
site and the embed widget serve, and the client's podcast player.

Neither existing media host can do it. Zernio's presign endpoint rejects
audio outright — it accepts only image/*, video/* and application/pdf
(verified against the live API). Strapi could, but there is exactly one
Strapi instance, it belongs to the primary client, and pointing every
tenant's audio at it would put one client's files inside another client's
CMS. It was also unreachable from the deploy host, which is why every
podcast so far has an audio_url of "http://localhost:1337/...".

So audio (and, since it has the exact same requirement, the blog/podcast
cover image written into published_content.cover_image_url) goes to
S3-compatible object storage instead of Zernio's presign flow — that flow's
own storage path is literally named "temp" (media.zernio.com/temp/...) and
was only ever meant for the one-shot WhatsApp preview / social-post upload,
not for a URL a public website embeds indefinitely.

Written against the S3 API rather than a vendor SDK, so Cloudflare R2, AWS
S3, Backblaze B2 and MinIO all work with nothing but different env values.
R2 is the recommendation: zero egress fees, which matters because podcast
files are large and streamed repeatedly — the one workload where S3
bandwidth bills bite.

Configuration (all optional — unset means "no audio hosting", and callers
degrade rather than fail):
    MEDIA_S3_ENDPOINT     https://<account>.r2.cloudflarestorage.com
    MEDIA_S3_BUCKET       netrasocial-media
    MEDIA_S3_ACCESS_KEY   R2 access key id
    MEDIA_S3_SECRET_KEY   R2 secret access key
    MEDIA_S3_PUBLIC_BASE  https://media.yourdomain.com   (bucket's public URL)
    MEDIA_S3_REGION       optional; defaults to "auto" for R2

No imports from main.py, routes, or DB helpers.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

logger = logging.getLogger("contentai.media_storage")

_ENDPOINT    = os.getenv("MEDIA_S3_ENDPOINT", "").rstrip("/")
_BUCKET      = os.getenv("MEDIA_S3_BUCKET", "")
_ACCESS_KEY  = os.getenv("MEDIA_S3_ACCESS_KEY", "")
_SECRET_KEY  = os.getenv("MEDIA_S3_SECRET_KEY", "")
_PUBLIC_BASE = os.getenv("MEDIA_S3_PUBLIC_BASE", "").rstrip("/")
_REGION      = os.getenv("MEDIA_S3_REGION", "auto")

_warned = False


def is_configured() -> bool:
    """True when every value needed to upload AND serve a file is present.

    MEDIA_S3_PUBLIC_BASE is required, not optional: an object we cannot hand
    back a public URL for is useless here. A private bucket would upload
    successfully and then produce a podcast nobody can play, which is a worse
    failure than declining up front.
    """
    return all([_ENDPOINT, _BUCKET, _ACCESS_KEY, _SECRET_KEY, _PUBLIC_BASE])


def _client():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=_ENDPOINT,
        aws_access_key_id=_ACCESS_KEY,
        aws_secret_access_key=_SECRET_KEY,
        region_name=_REGION,
        # R2 requires SigV4 and rejects the checksum headers boto3 started
        # adding by default, which surface as a confusing 400.
        config=Config(signature_version="s3v4", retries={"max_attempts": 3}),
    )


def _upload(prefix: str, data: bytes, filename: str, content_type: str, warn_label: str) -> Optional[str]:
    """Shared PUT + public-URL logic behind upload_audio/upload_image.

    Never raises. Callers treat None as "nothing to link to this run" and
    continue — a failed upload must not take the rest of the pipeline down.
    """
    global _warned
    if not is_configured():
        if not _warned:
            logger.warning(
                "media_storage not configured — %s has nowhere to live. "
                "Set MEDIA_S3_ENDPOINT/BUCKET/ACCESS_KEY/SECRET_KEY/PUBLIC_BASE.",
                warn_label,
            )
            _warned = True
        return None
    if not data:
        return None

    key = f"{prefix}/{filename.lstrip('/')}"
    try:
        _client().put_object(
            Bucket=_BUCKET,
            Key=key,
            Body=data,
            ContentType=content_type,
            # Players/browsers seek within audio, and a cover image never
            # changes once generated — either way, re-fetching on every
            # scrub/page-load without a long cache is wasted bandwidth.
            CacheControl="public, max-age=31536000, immutable",
        )
    except Exception as exc:
        logger.error("_upload(%s): %s", key, exc)
        return None

    url = f"{_PUBLIC_BASE}/{key}"
    logger.info("_upload: %s (%d bytes) -> %s", key, len(data), url)
    return url


def upload_audio(data: bytes, filename: str, content_type: str = "audio/mpeg") -> Optional[str]:
    """Upload podcast audio bytes and return their public URL, or None."""
    return _upload("audio", data, filename, content_type, "podcast audio")


def upload_image(data: bytes, filename: str, content_type: str = "image/png") -> Optional[str]:
    """Upload a cover image's bytes and return their public URL, or None."""
    return _upload("images", data, filename, content_type, "a cover image")
