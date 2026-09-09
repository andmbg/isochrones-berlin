import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

_BASE_URL = os.getenv("MOTIS_URL", "http://localhost:8080")
_BERLIN = ZoneInfo("Europe/Berlin")


def _next_tuesday_8am() -> str:
    """Return next Tuesday 08:00 Europe/Berlin as ISO 8601 string."""
    now = datetime.now(_BERLIN)
    days_ahead = (1 - now.weekday()) % 7  # Tuesday = weekday 1
    if days_ahead == 0 and now.hour >= 8:
        days_ahead = 7
    target = (now + timedelta(days=days_ahead)).replace(
        hour=8, minute=0, second=0, microsecond=0
    )
    return target.isoformat()


def nearest_stop(lat: float, lng: float) -> dict:
    """Return the nearest public transit stop to the given coordinates.

    Returns a dict with: id, name, lat, lng.
    """
    r = requests.get(
        f"{_BASE_URL}/api/v1/reverse-geocode",
        params={"place": f"{lat},{lng}", "type": "STOP"},
        timeout=10,
    )
    r.raise_for_status()
    results = r.json()
    if not results:
        raise requests.exceptions.HTTPError(f"no stop found near {lat},{lng}")
    stop = results[0]
    return {
        "id": stop["id"],
        "name": stop["name"],
        "lat": stop["lat"],
        "lng": stop["lon"],
    }


def fetch_reachable_stops(lat: float, lng: float, max_duration: int) -> list[dict]:
    """Fetch reachable stops from the local MOTIS instance (no caching).

    Searches for next Tuesday at 08:00 Europe/Berlin.
    Each stop dict contains: id, name, lat, lng, duration (minutes).
    """
    r = requests.get(
        f"{_BASE_URL}/api/v1/one-to-all",
        params={
            "one": f"{lat},{lng}",
            "maxTravelTime": max_duration,
            "time": _next_tuesday_8am(),
        },
        timeout=15,
    )
    r.raise_for_status()

    best: dict[str, dict] = {}
    for entry in r.json().get("all", []):
        place = entry["place"]
        # multiple platforms/levels of the same station share a parentId;
        # collapse those into one point, keeping the shortest duration.
        sid = place.get("parentId") or place["stopId"]
        duration = entry["duration"]
        if sid not in best or duration < best[sid]["duration"]:
            best[sid] = {
                "id": sid,
                "name": place["name"],
                "lat": place["lat"],
                "lng": place["lon"],
                "duration": duration,
            }
    return list(best.values())
