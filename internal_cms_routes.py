"""
Internal CMS Routes — FastAPI router factory for the Internal CMS Dashboard.

Routes (all require Clerk auth via verify_session):
  GET    /api/internal/cms/posts                  — list posts + status counts
  POST   /api/internal/cms/posts                  — save a new draft post
  GET    /api/internal/cms/posts/{post_id}        — get full post detail
  PATCH  /api/internal/cms/posts/{post_id}        — edit title / content / excerpt
  POST   /api/internal/cms/posts/{post_id}/audio  — attach a podcast's audio file
  PATCH  /api/internal/cms/posts/{post_id}/status — approve, reject, restore
  DELETE /api/internal/cms/posts/{post_id}        — delete a post
"""
from __future__ import annotations

import logging
import uuid
from typing import Callable, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import cms_content_db  # noqa: F401 — registers CmsPost with Base.metadata
from cms_content_db import (
    CMS_STATUSES,
    db_delete_cms_post,
    db_get_cms_post,
    db_list_cms_posts,
    db_save_cms_post,
    db_update_cms_post,
    db_update_cms_post_status,
)
from media_storage import is_configured as media_is_configured, upload_audio
from published_content_db import db_delete_published_content
from whatsapp_workflow_db import wf_get, wf_list_library_rows

logger = logging.getLogger("contentai.internal_cms_routes")

# WhatsApp Flow's own status → the Library's draft/approved/published model.
# submitted/researching_topics/waiting_selection/generating have no blog yet
# (nothing to show), and neither do most rejected runs — wf_list_library_rows
# only returns rows with an article, so "rejected" here means a finished blog
# the client turned down. error is omitted. "approved" maps straight
# to "published" because that's what it means for this pipeline: approving
# over WhatsApp immediately publishes to the client's own site (see
# notify_publish_results in whatsapp_workflow_routes.py) — there's no
# separate manual "publish" step to represent as "approved" here.
_WORKFLOW_STATUS_MAP = {
    "preview_sent":     "draft",
    "waiting_approval": "draft",
    "approved":         "published",
    "rejected":         "rejected",
}

# A 30-minute WAV (the longest episode offered) is about 86 MB.
_MAX_AUDIO_BYTES = 100 * 1024 * 1024
_AUDIO_TYPES = {"audio/wav": "wav", "audio/mpeg": "mp3"}


def _workflow_to_library_post(wf: dict) -> dict:
    """Reshape one wf_list_library_rows() row into a Content Library row."""
    status = _WORKFLOW_STATUS_MAP[wf["status"]]
    title = wf.get("seo_title") or wf.get("selected_topic") or wf.get("page_title") or "Untitled"
    tags = [h.lstrip("#") for h in (wf.get("hashtags") or [])]
    return {
        "id":            wf["id"],
        "clerk_user_id": wf.get("clerk_user_id") or "",
        "title":         title,
        "slug":          title.lower().strip().replace(" ", "-")[:255],
        "excerpt":       wf.get("meta_description") or "",
        "focus_keyword": wf.get("primary_keyword") or "",
        "tags":          tags,
        "status":        status,
        "website_name":  wf.get("website_name", ""),
        "word_count":    wf.get("word_count") or 0,
        "seo_score":     0,
        "published_at":  wf["updated_at"] if status == "published" else None,
        "created_at":    wf.get("created_at"),
        "updated_at":    wf.get("updated_at"),
        "source":        "whatsapp_flow",
        "content_type":  "blog",
        "audio_url":     "",
    }


def library_posts(clerk_user_id: Optional[str]) -> list:
    """
    Combine manually-saved cms_posts rows with WhatsApp Flow's own generated
    blogs into one list, newest first, so a client who mostly runs the
    automation pipeline isn't looking at a permanently-empty library.
    clerk_user_id=None returns every client's (admin_routes.py only).
    """
    limit = 500 if clerk_user_id is None else 200
    merged = [{**p, "source": "cms"} for p in db_list_cms_posts(clerk_user_id)] + [
        _workflow_to_library_post(wf)
        for wf in wf_list_library_rows(clerk_user_id, list(_WORKFLOW_STATUS_MAP), limit)
    ]
    merged.sort(key=lambda p: p.get("created_at") or "", reverse=True)
    return merged


def library_post_detail(post_id: str, clerk_user_id: Optional[str]) -> Optional[dict]:
    """One library item with its full text. None if missing or, unless
    clerk_user_id is None (admin), owned by someone else."""
    if not post_id.startswith("WF-"):
        post = db_get_cms_post(post_id, clerk_user_id)
        return {**post, "source": "cms"} if post else None
    wf = wf_get(post_id)
    if not wf or wf["status"] not in _WORKFLOW_STATUS_MAP:
        return None
    if clerk_user_id is not None and wf.get("clerk_user_id") != clerk_user_id:
        return None
    blog = wf.get("blog_json") or {}
    article = blog.get("article_content") or ""
    row = _workflow_to_library_post({**wf, **{
        k: blog.get(k) for k in ("seo_title", "meta_description", "primary_keyword", "hashtags")
    }, "word_count": len(article.split())})
    return {**row, "content": article, "cover_url": wf.get("blog_cover_url") or ""}


def _feed_key(post_id: str) -> str:
    """published_content.workflow_id for a library post — that column is 20 wide."""
    return f"CMS-{uuid.UUID(post_id).hex[:16]}"


def _reject_if_workflow_origin(post_id: str) -> None:
    """
    WhatsApp Flow rows use the workflow's own "WF-XXXXXX" id, not a cms_posts
    UUID — db_get/update/delete_cms_post would either 404 or throw trying to
    parse it as a UUID. Their status is owned by the WhatsApp approval flow,
    not this API, so reject up front with a clear reason instead.
    """
    if post_id.startswith("WF-"):
        raise HTTPException(
            status_code=400,
            detail="This post came from WhatsApp Flow and is managed by its own approval flow, not editable here.",
        )


# ── Request models ────────────────────────────────────────────────────────────

class SaveCmsPostRequest(BaseModel):
    title:         str
    slug:          str                  = ""
    content:       str                  = ""
    excerpt:       str                  = ""
    focus_keyword: str                  = ""
    tags:          Optional[List[str]]  = None
    website_name:  str                  = ""
    word_count:    int                  = 0
    seo_score:     int                  = 0
    content_type:  str                  = "blog"  # blog | podcast


class EditCmsPostRequest(BaseModel):
    title:   Optional[str] = None
    content: Optional[str] = None
    excerpt: Optional[str] = None


class UpdateStatusRequest(BaseModel):
    status: str  # one of CMS_STATUSES


# ── Router factory ────────────────────────────────────────────────────────────

def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    # ── GET /api/internal/cms/posts ───────────────────────────────────────────
    # Plain `def`, not `async def`: the bodies do blocking I/O, so FastAPI must
    # run them in a worker thread or they stall every other request.
    @router.get("/api/internal/cms/posts")
    def list_cms_posts(session: dict = Depends(verify_session)):
        """All of the user's content. The dashboard filters it locally, so
        switching tabs never waits on the server."""
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        return {"posts": library_posts(clerk_user_id)}

    # ── POST /api/internal/cms/posts ──────────────────────────────────────────
    @router.post("/api/internal/cms/posts")
    def save_cms_post(
        req: SaveCmsPostRequest,
        session: dict = Depends(verify_session),
    ):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not (req.title or "").strip():
            raise HTTPException(status_code=400, detail="title is required.")
        if req.content_type not in ("blog", "podcast"):
            raise HTTPException(status_code=400, detail="content_type must be blog or podcast.")
        post_id = db_save_cms_post(
            clerk_user_id = clerk_user_id,
            title         = req.title.strip(),
            slug          = req.slug          or "",
            content       = req.content       or "",
            excerpt       = req.excerpt       or "",
            focus_keyword = req.focus_keyword or "",
            tags          = req.tags          or [],
            website_name  = req.website_name  or "",
            word_count    = req.word_count,
            seo_score     = req.seo_score,
            content_type  = req.content_type,
        )
        if not post_id:
            raise HTTPException(status_code=500, detail="Failed to save post to Internal CMS.")
        logger.info("Internal CMS post created: %s", post_id)
        return {"success": True, "post_id": post_id, "status": "draft"}

    # ── GET /api/internal/cms/posts/{post_id} ─────────────────────────────────
    @router.get("/api/internal/cms/posts/{post_id}")
    def get_cms_post(
        post_id: str,
        session: dict = Depends(verify_session),
    ):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        post = library_post_detail(post_id, clerk_user_id)
        if not post:
            raise HTTPException(status_code=404, detail="Post not found.")
        return post

    # ── PATCH /api/internal/cms/posts/{post_id} ───────────────────────────────
    @router.patch("/api/internal/cms/posts/{post_id}")
    def edit_cms_post(post_id: str, req: EditCmsPostRequest, session: dict = Depends(verify_session)):
        _reject_if_workflow_origin(post_id)
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        fields = {k: v for k, v in req.model_dump().items() if v is not None}
        if "title" in fields:
            fields["title"] = fields["title"].strip()[:1000]
            if not fields["title"]:
                raise HTTPException(status_code=400, detail="title can't be empty.")
        if "excerpt" in fields:
            fields["excerpt"] = fields["excerpt"][:2000]
        if "content" in fields:
            fields["word_count"] = len(fields["content"].split())
        post = db_update_cms_post(post_id, clerk_user_id, **fields)
        if not post:
            raise HTTPException(status_code=404, detail="Post not found.")
        return {**post, "source": "cms"}

    # ── POST /api/internal/cms/posts/{post_id}/audio ──────────────────────────
    @router.post("/api/internal/cms/posts/{post_id}/audio")
    async def attach_audio(post_id: str, request: Request, session: dict = Depends(verify_session)):
        """Body is the raw audio file. async only to read it; the rest runs in a thread."""
        _reject_if_workflow_origin(post_id)
        ext = _AUDIO_TYPES.get(request.headers.get("content-type", "").split(";")[0].strip())
        if not ext:
            raise HTTPException(status_code=415, detail="Audio must be WAV or MP3.")
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > _MAX_AUDIO_BYTES:
                raise HTTPException(status_code=413, detail="That audio file is too large to save.")
        if not data:
            raise HTTPException(status_code=400, detail="The audio file was empty.")
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        return await run_in_threadpool(_store_audio, post_id, clerk_user_id, bytes(data), ext)

    def _store_audio(post_id: str, clerk_user_id: str, data: bytes, ext: str) -> dict:
        if not media_is_configured():
            raise HTTPException(status_code=503, detail="Audio storage isn't set up. The script is saved; download the audio to keep it.")
        post = db_get_cms_post(post_id, clerk_user_id)
        if not post or post["content_type"] != "podcast":
            raise HTTPException(status_code=404, detail="Episode not found.")
        # A fresh name each time: stored files are cached as immutable.
        url = upload_audio(data, f"library/{uuid.uuid4().hex}.{ext}", f"audio/{'mpeg' if ext == 'mp3' else ext}")
        saved = db_update_cms_post(post_id, clerk_user_id, audio_url=url) if url else None
        if not saved:
            raise HTTPException(status_code=502, detail="The audio could not be saved. Please try again.")
        return {**saved, "source": "cms"}

    # ── PATCH /api/internal/cms/posts/{post_id}/status ────────────────────────
    @router.patch("/api/internal/cms/posts/{post_id}/status")
    def update_cms_post_status(
        post_id: str,
        req: UpdateStatusRequest,
        session: dict = Depends(verify_session),
    ):
        _reject_if_workflow_origin(post_id)
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if req.status not in CMS_STATUSES:
            raise HTTPException(status_code=400, detail=f"status must be one of: {', '.join(CMS_STATUSES)}.")
        # Going live only ever happens by approving on WhatsApp.
        if req.status == "published":
            raise HTTPException(status_code=403, detail="Publishing is done by approving on WhatsApp, not from the dashboard.")
        post = db_get_cms_post(post_id, clerk_user_id)
        if not post:
            raise HTTPException(status_code=404, detail="Post not found.")
        # Move the public copy first, so the status never claims something the
        # client's website doesn't show.
        if post["status"] == "published" and not db_delete_published_content(clerk_user_id, _feed_key(post_id)):
            raise HTTPException(status_code=502, detail="Could not take this off your website feed. Please try again.")
        ok = db_update_cms_post_status(post_id, clerk_user_id, req.status)
        if not ok:
            raise HTTPException(status_code=404, detail="Post not found or update failed.")
        logger.info("Internal CMS post %s → %s", post_id, req.status)
        return {"success": True, "post_id": post_id, "status": req.status}

    # ── DELETE /api/internal/cms/posts/{post_id} ──────────────────────────────
    @router.delete("/api/internal/cms/posts/{post_id}")
    def delete_cms_post(
        post_id: str,
        session: dict = Depends(verify_session),
    ):
        _reject_if_workflow_origin(post_id)
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if db_get_cms_post(post_id, clerk_user_id) and not db_delete_published_content(clerk_user_id, _feed_key(post_id)):
            raise HTTPException(status_code=502, detail="Could not take this off your website feed. Please try again.")
        ok = db_delete_cms_post(post_id, clerk_user_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Post not found.")
        logger.info("Internal CMS post deleted: %s", post_id)
        return {"success": True, "post_id": post_id}

    return router
