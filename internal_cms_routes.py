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

logger = logging.getLogger("contentai.internal_cms_routes")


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
        result = db_list_cms_posts(clerk_user_id, status_filter=status)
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
        clerk_user_id = session.get("_clerk_user_id") or session.get("_token", "")
        ok = db_delete_cms_post(post_id, clerk_user_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Post not found.")
        logger.info("Internal CMS post deleted: %s", post_id)
        return {"success": True, "post_id": post_id}

    return router
