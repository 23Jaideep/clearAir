"""Lambda function URL handler (payload format 2.0). See docs/api.md.

Routes (GET only)::

    /health          liveness + mode
    /grounds         grounds being compared
    /recommendation  full answer from service.build_recommendation
    /history         one station's stored reports and reporting gaps (stored mode only)
    /finder          nearby cricket grounds ranked for a practice window today (see finder/)
    /places          place search for the finder (Geoapify Autocomplete, India only)
    /nearby          the full evidence-aware comparison for the cricket grounds near any point in India
                     (Geoapify grounds + live OpenAQ stations + Open-Meteo forecast, per request)

Configuration comes from environment variables, read on every request:

    CLEARAIR_DATA_MODE   "live" (OpenAQ + Open-Meteo, grounds from CLEARAIR_CONFIG),
                         "stored" (what the scheduled ingest saved; no provider calls per request)
                         or "fixture" (made-up scenarios). Default: "fixture".
    CLEARAIR_TABLE       DynamoDB table in stored mode (or CLEARAIR_STORE_FILE, a local JSON file).
    CLEARAIR_SCENARIO    default fixture scenario. Default: "hard_part".
    CLEARAIR_CONFIG      path to grounds.json in live/stored mode (on AWS: CLEARAIR_CONFIG_PARAM, see runtime.py).
    OPENAQ_API_KEY       OpenAQ key in live mode (on AWS: OPENAQ_API_KEY_PARAM).
    GEOAPIFY_API_KEY     Geoapify key for /finder and /places in live and stored mode
                         (on AWS: GEOAPIFY_API_KEY_PARAM). The finder is never ingested:
                         outside fixture mode it calls Geoapify and Open-Meteo per request,
                         with in-memory caches per warm Lambda.
    CORS_ALLOW_ORIGIN    if set, CORS headers are added (local dev). On AWS, configure
                         CORS on the function URL instead, so headers are not doubled.

Providers are created per request, so no data is cached between invocations
(except the finder's ground and place searches, cached as described above).
Errors always use ``{"error": {"code": ..., "message": ...}}``; a provider outage
returns 503 with the (empty) recommendation body plus ``error``.
"""
from __future__ import annotations

import json
import math
import os
import re
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from ..config import ConfigError
from ..finder import fixtures as finder_fixtures
from ..finder.forecast import default_fetch as finder_forecast_fetch
from ..finder.service import DEFAULT_RADIUS_KM, MAX_RADIUS_KM, FinderInputError, find_grounds
from .. import nearby
from ..providers.http import get_json
from ..providers.fixtures import FixtureProvider, list_scenarios
from ..providers.geoapify import (
    MAX_QUERY_LEN, MIN_QUERY_LEN, CachedGroundSearch, CachedPlaceSearch, GeoapifyGrounds, GeoapifyPlaces,
    normalise_query,
)
from ..providers.openaq import OpenAQMeasurements
from ..providers.openmeteo import OpenMeteoForecast
from ..providers.stored import StoredForecast, StoredMeasurements
from ..runtime import geoapify_api_key, load_runtime_config, openaq_api_key
from ..service import Settings, build_recommendation
from ..store import Store, StoreError, iso_utc, store_from_env

VERSION = "0.1.0"
DEFAULT_CONFIG = Path(__file__).resolve().parents[4] / "config" / "grounds.json"
MODES = ("fixture", "live", "stored")
HISTORY_MAX_H = 168
GAP_AFTER_H = 2.0  # same as the "fresh" limit: a longer silence is a gap worth showing


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ---------- request plumbing ----------

def _env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _response(status: int, body: dict, extra_headers: dict | None = None) -> dict:
    headers = {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}
    origin = _env("CORS_ALLOW_ORIGIN")
    if origin:
        headers.update({
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
            "Access-Control-Max-Age": "600",
        })
    headers.update(extra_headers or {})
    return {"statusCode": status, "headers": headers, "body": json.dumps(body, ensure_ascii=False)}


def _error(status: int, code: str, message: str) -> dict:
    return _response(status, {"error": {"code": code, "message": message}})


def _mode() -> str:
    mode = _env("CLEARAIR_DATA_MODE", "fixture")
    if mode not in MODES:
        raise ApiError(500, "config_error", f"CLEARAIR_DATA_MODE must be one of {list(MODES)}")
    return mode


def _scenario(params: dict, mode: str) -> str:
    requested = params.get("scenario")
    if mode != "fixture":
        if requested is not None:
            raise ApiError(400, "scenario_not_allowed", "'scenario' only works when the API serves fixture data.")
        return ""
    scenario = requested or _env("CLEARAIR_SCENARIO", "hard_part")
    if scenario not in list_scenarios():
        raise ApiError(400, "unknown_scenario", f"Unknown scenario {scenario!r}; choose from {list_scenarios()}.")
    return scenario


def _config():
    try:
        return load_runtime_config(DEFAULT_CONFIG)
    except ConfigError as e:
        raise ApiError(500, "config_error", "; ".join(e.problems)) from None


def _store() -> Store:
    try:
        return store_from_env()
    except StoreError as e:
        raise ApiError(500, "config_error", e.message) from None


def _last_ingest(store: Store) -> dict | None:
    """Brief status of the newest ingest run; None if there is none or it can't be read."""
    try:
        run = store.latest_run()
    except StoreError:
        return None
    if not run:
        return None
    return {"at": run.get("started_at"), "ok": run.get("ok"), "providers_ok": run.get("providers_ok")}


# ---------- routes ----------

def route_health(params: dict, now: datetime) -> dict:
    mode = _mode()
    body = {"status": "ok", "version": VERSION, "data_mode": mode, "time": now.isoformat()}
    if mode == "stored":
        body["last_ingest"] = _last_ingest(_store())
    return _response(200, body)


def route_grounds(params: dict, now: datetime) -> dict:
    mode = _mode()
    if mode == "fixture":
        scenario = _scenario(params, mode)
        grounds = FixtureProvider(scenario, now).grounds()
        extra = {"data_mode": mode, "scenario": scenario}
    else:
        _scenario(params, mode)  # rejects ?scenario= outside fixture mode
        grounds = list(_config().grounds)
        extra = {"data_mode": mode}
    return _response(200, {**extra, "grounds": [
        {"id": g.id, "name": g.name, "lat": g.lat, "lon": g.lon, "ground_type": g.ground_type, "note": g.note}
        for g in grounds
    ]})


def route_recommendation(params: dict, now: datetime) -> dict:
    mode = _mode()
    if mode == "fixture":
        scenario = _scenario(params, mode)
        fx = FixtureProvider(scenario, now)
        result = build_recommendation(fx.grounds(), fx, fx, now)
        result = {"data_mode": mode, "scenario": scenario, **result}
    elif mode == "live":
        _scenario(params, mode)  # rejects ?scenario= outside fixture mode
        cfg = _config()
        result = build_recommendation(
            cfg.grounds, OpenAQMeasurements(openaq_api_key()), OpenMeteoForecast(), now, Settings.from_config(cfg),
        )
        result = {"data_mode": mode, **result}
    else:  # stored: what the ingest job saved, scored against this request's clock
        _scenario(params, mode)
        cfg = _config()
        store = _store()
        result = build_recommendation(
            cfg.grounds, StoredMeasurements(store, now), StoredForecast(store, now), now, Settings.from_config(cfg),
        )
        result = {"data_mode": mode, "last_ingest": _last_ingest(store), **result}
    if result["status"] == "unavailable":
        result["error"] = {"code": "providers_unavailable", "message": "Air-quality providers are unavailable; try again shortly."}
        return _response(503, result, {"Retry-After": "300"})
    return _response(200, result)


def route_history(params: dict, now: datetime) -> dict:
    mode = _mode()
    if mode != "stored":
        raise ApiError(400, "history_unavailable", "Station history is only kept when the API serves stored data.")
    station = (params.get("station") or "").strip()
    if not station or len(station) > 128:
        raise ApiError(400, "bad_request", "Pass ?station=<station_id> (as listed in /recommendation).")
    raw_h = params.get("hours", "24")
    try:
        hours = int(raw_h)
    except ValueError:
        hours = 0
    if not 1 <= hours <= HISTORY_MAX_H:
        raise ApiError(400, "bad_request", f"'hours' must be a whole number from 1 to {HISTORY_MAX_H}.")
    since = now - timedelta(hours=hours)
    try:
        rows = _store().readings(station, since, now)
    except StoreError as e:
        raise ApiError(503, "store_unavailable", e.message) from None

    gaps, prev = [], since
    for r in rows:
        if (r.reported_at - prev).total_seconds() / 3600 > GAP_AFTER_H:
            gaps.append({"from": iso_utc(prev), "to": iso_utc(r.reported_at),
                         "hours": round((r.reported_at - prev).total_seconds() / 3600, 1)})
        prev = r.reported_at
    silent_h = (now - prev).total_seconds() / 3600
    if silent_h > GAP_AFTER_H:
        gaps.append({"from": iso_utc(prev), "to": None, "hours": round(silent_h, 1)})
    return _response(200, {
        "station_id": station,
        "station_name": rows[-1].station_name if rows else None,
        "since": iso_utc(since), "until": iso_utc(now),
        "last_reported_at": iso_utc(rows[-1].reported_at) if rows else None,
        "readings": [{"reported_at": iso_utc(r.reported_at), "pm25": r.pm25, "pm10": r.pm10} for r in rows],
        "gaps": gaps,
        "note": f"A gap is more than {GAP_AFTER_H:g} h without a report inside the window. "
                "Reports are sampled each time the ingest job runs, so very short-lived values may be missed.",
    })


# ---------- ground finder ----------

INDIA_BOUNDS = (6.0, 37.6, 68.0, 97.5)  # lat min/max, lon min/max (generous box around India)
DEFAULT_HOURS = 2
_NUMBER = re.compile(r"^-?\d{1,3}(\.\d{1,8})?$")
_WHOLE = re.compile(r"^\d{1,2}$")
_live: dict[str, object] = {}  # per warm Lambda: cached Geoapify searches


def _live_ground_search() -> CachedGroundSearch:
    if "grounds" not in _live:
        _live["grounds"] = CachedGroundSearch(GeoapifyGrounds(geoapify_api_key))
    return _live["grounds"]  # type: ignore[return-value]


def _live_place_search() -> CachedPlaceSearch:
    if "places" not in _live:
        _live["places"] = CachedPlaceSearch(GeoapifyPlaces(geoapify_api_key))
    return _live["places"]  # type: ignore[return-value]


def reset_live_caches() -> None:
    _live.clear()


def _number(params: dict, name: str, default: float | None = None) -> float:
    raw = (params.get(name) or "").strip()
    if not raw:
        if default is None:
            raise ApiError(400, "bad_request", f"'{name}' is required.")
        return default
    if not _NUMBER.match(raw) or not math.isfinite(float(raw)):
        raise ApiError(400, "bad_request", f"'{name}' must be a decimal number.")
    return float(raw)


def _whole(params: dict, name: str, default: int | None = None) -> int:
    raw = (params.get(name) or "").strip()
    if not raw:
        if default is None:
            raise ApiError(400, "bad_request", f"'{name}' is required.")
        return default
    if not _WHOLE.match(raw):
        raise ApiError(400, "bad_request", f"'{name}' must be a whole number.")
    return int(raw)


def route_finder(params: dict, now: datetime) -> dict:
    mode = _mode()
    lat, lon = _number(params, "lat"), _number(params, "lon")
    if not (INDIA_BOUNDS[0] <= lat <= INDIA_BOUNDS[1] and INDIA_BOUNDS[2] <= lon <= INDIA_BOUNDS[3]):
        raise ApiError(400, "outside_india", "The ground finder only covers India.")
    radius = _number(params, "radius_km", DEFAULT_RADIUS_KM)
    if not 1 <= radius <= MAX_RADIUS_KM:
        raise ApiError(400, "bad_radius", f"'radius_km' must be from 1 to {MAX_RADIUS_KM:g}.")
    start = _whole(params, "start")
    hours = _whole(params, "hours", DEFAULT_HOURS)
    day = (params.get("date") or "").strip() or None

    if mode == "fixture":
        grounds, fetch = finder_fixtures.FixtureGrounds(), finder_fixtures.forecast_fetch(now)
    else:
        grounds, fetch = _live_ground_search(), finder_forecast_fetch
    try:
        out = find_grounds(lat, lon, radius, start, hours, now=now, grounds=grounds, forecast_fetch=fetch, day=day)
    except FinderInputError as e:
        raise ApiError(400, e.code, e.message) from None

    body = {"data_mode": mode, **out}
    if mode == "fixture":
        body["fixture_note"] = finder_fixtures.NOTE
    if out["outcome"] in ("grounds_unavailable", "forecast_unavailable"):
        code = out["search"].get("error_code") or out["forecast"].get("error_code")
        _log("warning", "/finder", out["outcome"], f"provider error_code={code}")  # no coordinates logged
        body["error"] = {"code": out["outcome"], "message": out["message"]}
        return _response(503, body, {"Retry-After": "60"})
    return _response(200, body)


def route_places(params: dict, now: datetime) -> dict:
    mode = _mode()
    q = normalise_query(params.get("q") or "")
    if not MIN_QUERY_LEN <= len(q) <= MAX_QUERY_LEN:
        raise ApiError(400, "bad_request", f"'q' must be {MIN_QUERY_LEN} to {MAX_QUERY_LEN} characters.")
    result = (finder_fixtures.FixturePlaces() if mode == "fixture" else _live_place_search()).search(q)
    body = {
        "data_mode": mode,
        "query": q,
        "places": [{"name": p.name, "label": p.label, "lat": p.lat, "lon": p.lon, "kind": p.kind,
                    "city": p.city, "state": p.state} for p in result.places],
        "cached": result.cached,
        "attribution": result.attribution,
    }
    if mode == "fixture":
        body["fixture_note"] = "Sample list of city centres for testing; not a real place search."
    if not result.status.ok:
        _log("warning", "/places", "places_unavailable", f"provider error_code={result.status.error_code}")
        body["error"] = {"code": "places_unavailable", "message": "Place search is unavailable; try again shortly."}
        return _response(503, body, {"Retry-After": "60"})
    return _response(200, body)


# Per-request provider calls for /nearby run in parallel; each is capped so the whole answer fits
# the function's timeout (Geoapify ~5.5 s budget + one round of OpenAQ/Open-Meteo calls).
NEARBY_FETCH_TIMEOUT_S = 8.0


def _nearby_fetch(url, params=None, headers=None, **kw):
    kw.setdefault("timeout_s", NEARBY_FETCH_TIMEOUT_S)
    kw["retries"] = 0
    return get_json(url, params, headers, **kw)


def route_nearby(params: dict, now: datetime) -> dict:
    mode = _mode()
    if mode == "fixture":
        raise ApiError(400, "nearby_unavailable", "Comparing grounds near a place needs live data (live or stored mode).")
    lat, lon = _number(params, "lat"), _number(params, "lon")
    if not (INDIA_BOUNDS[0] <= lat <= INDIA_BOUNDS[1] and INDIA_BOUNDS[2] <= lon <= INDIA_BOUNDS[3]):
        raise ApiError(400, "outside_india", "Comparing nearby grounds only covers India.")
    radius = _number(params, "radius_km", nearby.DEFAULT_RADIUS_KM)
    if not 1 <= radius <= nearby.MAX_RADIUS_KM:
        raise ApiError(400, "bad_radius", f"'radius_km' must be from 1 to {nearby.MAX_RADIUS_KM:g}.")
    key = openaq_api_key()
    out = nearby.compare_nearby(
        lat, lon, radius, now,
        ground_search=_live_ground_search(),
        measurements=lambda: OpenAQMeasurements(key, fetch=_nearby_fetch),
        forecasts=lambda: OpenMeteoForecast(fetch=_nearby_fetch),
    )
    body = {"data_mode": "live", **out}
    if out["outcome"] in ("grounds_unavailable", "unavailable"):
        _log("warning", "/nearby", out["outcome"], f"provider error_code={out['search'].get('error_code')}")  # no coordinates
        body["error"] = {"code": out["outcome"], "message": out["message"]}
        return _response(503, body, {"Retry-After": "60"})
    return _response(200, body)


ROUTES: dict[str, Callable[[dict, datetime], dict]] = {
    "/health": route_health,
    "/grounds": route_grounds,
    "/recommendation": route_recommendation,
    "/history": route_history,
    "/finder": route_finder,
    "/places": route_places,
    "/nearby": route_nearby,
}


def lambda_handler(event: dict, context: object = None, now: datetime | None = None) -> dict:
    http = (event.get("requestContext") or {}).get("http") or {}
    method = (http.get("method") or event.get("httpMethod") or "GET").upper()
    path = (event.get("rawPath") or http.get("path") or "/").rstrip("/") or "/"
    params = event.get("queryStringParameters") or {}
    now = now or datetime.now(timezone.utc)

    if method == "OPTIONS":
        return {**_response(204, {}), "body": ""}
    if path == "/":
        return _response(200, {"service": "clear-air-window", "version": VERSION, "endpoints": sorted(ROUTES)})
    route = ROUTES.get(path)
    if route is None:
        return _error(404, "not_found", f"No endpoint {path!r}; try {sorted(ROUTES)}.")
    if method not in ("GET", "HEAD"):
        return _response(405, {"error": {"code": "method_not_allowed", "message": "Only GET is supported."}},
                         {"Allow": "GET, HEAD, OPTIONS"})
    try:
        resp = route(params, now)
    except ApiError as e:
        if e.status >= 500:
            _log("error", path, e.code, e.message)
        return _error(e.status, e.code, e.message)
    except Exception:  # never leak internals to clients
        _log("error", path, "internal_error", traceback.format_exc())
        return _error(500, "internal_error", "Something went wrong on our side.")
    if method == "HEAD":
        resp = {**resp, "body": ""}
    return resp


def _log(level: str, path: str, code: str, detail: str) -> None:
    print(json.dumps({"level": level, "path": path, "code": code, "detail": detail[-4000:]}))
