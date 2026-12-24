"""
Places Service — thin wrapper around Google's Places API, used only by the
public "Free GBP Health Report" (static/gbp-report.html).

This is deliberately separate from zernio_service.py's GBP endpoints:
those only work for a location a client has already connected via OAuth
(Google's Business Profile management APIs require verified ownership) —
a cold prospect filling out a public form hasn't connected anything, so
their listing has to be looked up by name/location instead. Places API is
Google's own public-data surface for exactly that: name, rating, photo
count, website, hours — everything already visible to any Maps visitor,
nothing that requires ownership.

No imports from main.py, routes, or DB helpers — API key passed in as a
plain argument.
"""
from __future__ import annotations

import logging
from typing import Optional

import requests

logger = logging.getLogger("contentai.places_service")

_TIMEOUT = 15


def find_place(api_key: str, business_name: str, location_hint: str = "") -> Optional[dict]:
    """
    Resolve a business name (+ optional city/area) to a single Google Place.
    Uses Find Place From Text — one best-matched candidate, not a list to
    disambiguate — which is good enough here since the visitor already
    knows their own business name. Returns
    {"place_id": ..., "name": ..., "formatted_address": ...}, or None if
    nothing matched or the request failed.
    """
    query = f"{business_name} {location_hint}".strip()
    try:
        resp = requests.get(
            "https://maps.googleapis.com/maps/api/place/findplacefromtext/json",
            params  = {
                "input":     query,
                "inputtype": "textquery",
                "fields":    "place_id,name,formatted_address",
                "key":       api_key,
            },
            timeout = _TIMEOUT,
        )
        data = resp.json()
        candidates = data.get("candidates", [])
        if data.get("status") == "OK" and candidates:
            return candidates[0]
        logger.info("find_place: no match for %r (status=%s)", query, data.get("status"))
    except Exception as exc:
        logger.error("find_place: %s", exc)
    return None


def get_place_details(api_key: str, place_id: str) -> Optional[dict]:
    """
    Fetch the public fields needed to grade a listing's health. Returns the
    raw `result` dict from Places Details, or None on failure.
    """
    fields = (
        "name,formatted_address,formatted_phone_number,website,rating,"
        "user_ratings_total,opening_hours,photos,business_status,types"
    )
    try:
        resp = requests.get(
            "https://maps.googleapis.com/maps/api/place/details/json",
            params  = {"place_id": place_id, "fields": fields, "key": api_key},
            timeout = _TIMEOUT,
        )
        data = resp.json()
        if data.get("status") == "OK":
            return data.get("result", {})
        logger.error("get_place_details: status=%s", data.get("status"))
    except Exception as exc:
        logger.error("get_place_details: %s", exc)
    return None
