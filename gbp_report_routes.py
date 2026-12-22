"""
GBP Report Routes — public, unauthenticated "Free GBP Health Report" lead
magnet (static/gbp-report.html). No Clerk session, no Zernio connection —
looks a business up by name via Google Places API (places_service.py) since
a cold prospect hasn't connected anything yet, unlike gbp_listing_routes.py's
already-connected-client endpoints. Rate-limited the same way as main.py's
POST /api/leads (IP-keyed, no session to key on, public write-ish surface
open to bots).

No `from __future__ import annotations` here, unlike this codebase's other
new modules — with it, slowapi's @limiter.limit() wrapper loses FastAPI's
ability to resolve the string-annotated GbpReportRequest body param (the
wrapper's __globals__ don't contain it), and the request body silently gets
treated as a query param instead (a real 422 hit during verification).
main.py's own slowapi+Pydantic-body route (/api/leads) has the same
constraint, which is why it doesn't use the future import either.
"""
import logging
import os
from typing import Callable

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from gbp_grader_service import grade_listing, narrate_report
from places_service import find_place, get_place_details

logger = logging.getLogger("contentai.gbp_report_routes")

_PLACES_API_KEY = os.getenv("GOOGLE_PLACES_API_KEY", "")
_GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
_GEMINI_MODEL   = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")


class GbpReportRequest(BaseModel):
    business_name: str
    location:      str = ""


def create_router(verify_session: Callable) -> APIRouter:
    from public_content_routes import limiter as _public_content_limiter
    router = APIRouter()

    @router.post("/api/gbp-report")
    @_public_content_limiter.limit("5/minute;30/day")
    async def gbp_report(request: Request, req: GbpReportRequest):
        if not _PLACES_API_KEY:
            raise HTTPException(status_code=503, detail="This tool isn't configured yet — try again later.")
        name = req.business_name.strip()
        if len(name) < 2:
            raise HTTPException(status_code=400, detail="Enter your business name.")

        place = find_place(_PLACES_API_KEY, name, req.location.strip())
        if not place:
            return {
                "found": False,
                "message": "We couldn't find that listing on Google — try adding your city, or check the spelling.",
            }

        details = get_place_details(_PLACES_API_KEY, place["place_id"])
        if not details:
            return {"found": False, "message": "We found your listing but couldn't read its details — try again shortly."}

        graded = grade_listing(details)
        narrative = ""
        if _GEMINI_API_KEY:
            narrative = narrate_report(
                _GEMINI_API_KEY, details.get("name", name), graded["score"], graded["issues"], _GEMINI_MODEL,
            )

        return {
            "found":             True,
            "business_name":     details.get("name", name),
            "formatted_address": details.get("formatted_address", ""),
            "score":             graded["score"],
            "issues":            graded["issues"],
            "narrative":         narrative,
        }

    return router
