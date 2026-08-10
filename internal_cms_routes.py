"""
Internal CMS Routes — FastAPI router factory for the Internal CMS Dashboard.

Routes (all require Clerk auth via verify_session):
  GET    /api/internal/cms/posts                  — list posts + status counts
  POST   /api/internal/cms/posts                  — save a new draft post
  GET    /api/internal/cms/posts/{post_id}        — get full post detail
  PATCH  /api/internal/cms/posts/{post_id}/status — update post status
  DELETE /api/internal/cms/posts/{post_id}        — delete a post
"""
from __future__ import annotations

import logging
from typing import Callable, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

import cms_content_db  # noqa: F401 — registers CmsPost with Base.metadata
from cms_content_db import (
    db_delete_cms_post,
    db_get_cms_post,
    db_list_cms_posts,
    db_save_cms_post,
    db_update_cms_post_status,
)
from whatsapp_workflow_db import wf_list_by_clerk_user

logger = logging.getLogger("contentai.internal_cms_routes")

# WhatsApp Flow's own status → the Library's draft/approved/published model.
# submitted/researching_topics/waiting_selection/generating have no blog yet
# (nothing to show); rejected/error never became usable content — both are
# omitted entirely rather than forced into a bucket. "approved" maps straight
# to "published" because that's what it means for this pipeline: approving
# over WhatsApp immediately publishes to the client's own site (see
# notify_publish_results in whatsapp_workflow_routes.py) — there's no
# separate manual "publish" step to represent as "approved" here.
_WORKFLOW_STATUS_MAP = {
    "preview_sent":     "draft",
    "waiting_approval": "draft",
    "approved":         "published",
}


def _workflow_to_library_post(wf: dict) -> Optional[dict]:
    """Reshape one WhatsApp Flow workflow into a Content Library row, or None if it isn't library-worthy yet."""
    status = _WORKFLOW_STATUS_MAP.get(wf.get("status", ""))
    if not status:
        return None
    blog = wf.get("blog_json") or {}
    article = blog.get("article_content", "")
    if not article:
        return None
    title = blog.get("seo_title") or wf.get("selected_topic") or wf.get("page_title") or "Untitled"
    tags = [h.lstrip("#") for h in (blog.get("hashtags") or [])]
    return {
        "id":            wf["id"],
        "title":         title,
        "slug":          title.lower().strip().replace(" ", "-")[:255],
        "excerpt":       blog.get("meta_description", ""),
        "focus_keyword": blog.get("primary_keyword", ""),
        "tags":          tags,
        "status":        status,
        "website_name":  wf.get("website_name", ""),
        "word_count":    len(article.split()),
        "seo_score":     0,
        "published_at":  wf["updated_at"] if status == "published" else None,
        "created_at":    wf.get("created_at"),
        "updated_at":    wf.get("updated_at"),
        "source":        "whatsapp_flow",
    }


def _merge_library_posts(clerk_user_id: str, status_filter: Optional[str]) -> dict:
    """
    Combine manually-saved cms_posts rows with WhatsApp Flow's own generated
    blogs into one Content Library view, so a client who mostly runs the
    automation pipeline isn't looking at a permanently-empty library.
    """
    cms_result = db_list_cms_posts(clerk_user_id, status_filter=None)
    cms_posts = [{**p, "source": "cms"} for p in cms_result["posts"]]

    wf_posts = [
        p for p in (
            _workflow_to_library_post(wf)
            for wf in wf_list_by_clerk_user(clerk_user_id)
        )
        if p is not None
    ]

    merged = cms_posts + wf_posts
    merged.sort(key=lambda p: p.get("created_at") or "", reverse=True)

    counts = {"total": len(merged), "draft": 0, "approved": 0, "published": 0}
    for p in merged:
        if p["status"] in counts:
            counts[p["status"]] += 1

    if status_filter and status_filter != "all":
        merged = [p for p in merged if p["status"] == status_filter]

    return {"posts": merged, "counts": counts}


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


class UpdateStatusRequest(BaseModel):
    status: str  # draft | approved | published


# ── Router factory ────────────────────────────────────────────────────────────

def create_router(verify_session: Callable) -> APIRouter:
    router = APIRouter()

    # ── GET /api/internal/cms/posts ───────────────────────────────────────────
    @router.get("/api/internal/cms/posts")
    async def list_cms_posts(
        status: Optional[str] = Query(default="all"),
        session: dict = Depends(verify_session),
    ):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        result = _merge_library_posts(clerk_user_id, status_filter=status)
        return result

    # ── POST /api/internal/cms/posts ──────────────────────────────────────────
    @router.post("/api/internal/cms/posts")
    async def save_cms_post(
        req: SaveCmsPostRequest,
        session: dict = Depends(verify_session),
    ):
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if not (req.title or "").strip():
            raise HTTPException(status_code=400, detail="title is required.")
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
        )
        if not post_id:
            raise HTTPException(status_code=500, detail="Failed to save post to Internal CMS.")
        logger.info("Internal CMS post created: %s", post_id)
        return {"success": True, "post_id": post_id, "status": "draft"}

    # ── GET /api/internal/cms/posts/{post_id} ─────────────────────────────────
    @router.get("/api/internal/cms/posts/{post_id}")
    async def get_cms_post(
        post_id: str,
        session: dict = Depends(verify_session),
    ):
        _reject_if_workflow_origin(post_id)
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        post = db_get_cms_post(post_id, clerk_user_id)
        if not post:
            raise HTTPException(status_code=404, detail="Post not found.")
        return post

    # ── PATCH /api/internal/cms/posts/{post_id}/status ────────────────────────
    @router.patch("/api/internal/cms/posts/{post_id}/status")
    async def update_cms_post_status(
        post_id: str,
        req: UpdateStatusRequest,
        session: dict = Depends(verify_session),
    ):
        _reject_if_workflow_origin(post_id)
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        if req.status not in ("draft", "approved", "published"):
            raise HTTPException(
                status_code=400,
                detail="status must be one of: draft, approved, published.",
            )
        ok = db_update_cms_post_status(post_id, clerk_user_id, req.status)
        if not ok:
            raise HTTPException(status_code=404, detail="Post not found or update failed.")
        logger.info("Internal CMS post %s → %s", post_id, req.status)
        return {"success": True, "post_id": post_id, "status": req.status}

    # ── DELETE /api/internal/cms/posts/{post_id} ──────────────────────────────
    @router.delete("/api/internal/cms/posts/{post_id}")
    async def delete_cms_post(
        post_id: str,
        session: dict = Depends(verify_session),
    ):
        _reject_if_workflow_origin(post_id)
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        ok = db_delete_cms_post(post_id, clerk_user_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Post not found.")
        logger.info("Internal CMS post deleted: %s", post_id)
        return {"success": True, "post_id": post_id}

    return router
