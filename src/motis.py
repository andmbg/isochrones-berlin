import logging
import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import requests

_BASE_URL = os.getenv("MOTIS_URL", "http://localhost:8080")
_BERLIN = ZoneInfo("Europe/Berlin")

# How many weeks to step back from next Tuesday looking for a date the
# imported timetable still covers (GTFS feeds typically span a few months).
_MAX_WEEKS_BACK = 52

# Small box in central Berlin (Brandenburger Tor – Alexanderplatz) used to
# probe whether the timetable has any service at a given time: on a weekday
# morning there are always trips here if the date is inside the feed.
_PROBE_MIN = "52.50,13.38"
_PROBE_MAX = "52.53,13.42"

log = logging.getLogger(__name__)


def _next_tuesday_8am() -> datetime:
    """Return next Tuesday 08:00 Europe/Berlin."""
    now = datetime.now(_BERLIN)
    days_ahead = (1 - now.weekday()) % 7  # Tuesday = weekday 1
    if days_ahead == 0 and now.hour >= 8:
        days_ahead = 7
    return (now + timedelta(days=days_ahead)).replace(
        hour=8, minute=0, second=0, microsecond=0
    )


def _has_service(when: datetime) -> bool:
    """True if MOTIS knows of any trips in central Berlin around `when`.

    MOTIS doesn't report an error for times outside the imported timetable;
    one-to-all just silently degrades to walking-only results. So probe first.
    """
    start = when.astimezone(timezone.utc)
    r = requests.get(
        f"{_BASE_URL}/api/v5/map/trips",
        params={
            "zoom": 14,
            "min": _PROBE_MIN,
            "max": _PROBE_MAX,
            "startTime": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "endTime": (start + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        timeout=10,
    )
    r.raise_for_status()
    return bool(r.json())


@lru_cache(maxsize=8)
def _query_time_for(target_iso: str) -> str:
    target = datetime.fromisoformat(target_iso)
    for weeks_back in range(_MAX_WEEKS_BACK + 1):
        # step back in wall-clock time so 08:00 stays 08:00 across DST changes
        candidate = (target - timedelta(weeks=weeks_back)).replace(tzinfo=_BERLIN)
        if _has_service(candidate):
            if weeks_back:
                log.warning(
                    "MOTIS timetable has no service on %s; using %s instead. "
                    "The GTFS data needs refreshing.",
                    target.date(), candidate.date(),
                )
            return candidate.isoformat()
    log.error("MOTIS timetable has no service in the last %d weeks", _MAX_WEEKS_BACK)
    return target_iso


def query_time() -> str:
    """Departure time for isochrone queries, as an ISO 8601 string.

    Next Tuesday 08:00 Europe/Berlin if the imported timetable covers it,
    otherwise the latest earlier Tuesday 08:00 it does cover. Probed once per
    target Tuesday per process.
    """
    return _query_time_for(_next_tuesday_8am().isoformat())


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


def fetch_reachable_stops(
    lat: float, lng: float, max_duration: int, when: str
) -> list[dict]:
    """Fetch reachable stops from the local MOTIS instance (no caching).

    `when` is the departure time (ISO 8601), normally from query_time().
    Each stop dict contains: id, name, lat, lng, duration (minutes).
    """
    r = requests.get(
        f"{_BASE_URL}/api/v1/one-to-all",
        params={
            "one": f"{lat},{lng}",
            "maxTravelTime": max_duration,
            "time": when,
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
