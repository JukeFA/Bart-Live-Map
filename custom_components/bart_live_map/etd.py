"""Fetching, parsing, caching, and matching helpers for BART's legacy ETD API."""

import aiohttp
import json
import math

from .const import ETD_URL


class ETDRequestError(Exception):
    """Raised when a BART ETD request or response fails."""


class ETDAuthError(ETDRequestError):
    """Raised when BART rejects the API key."""


class ETDFeedError(ETDRequestError):
    """Raised when BART returns an invalid ETD response."""


def _objects(value) -> list[dict]:
    if value is None or value == "":
        return []
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list) and all(isinstance(item, dict) for item in value):
        return value
    raise ETDFeedError("BART ETD response has an invalid structure")


def parse_etd_feed(payload: bytes) -> list[dict]:
    """Extract car-count estimates and their station, line, and arrival data."""
    try:
        response = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise ETDFeedError("BART ETD response is not valid JSON") from err

    root = response.get("root") if isinstance(response, dict) else None
    if not isinstance(root, dict):
        raise ETDFeedError("BART ETD response is missing its root object")

    stations = _objects(root.get("station"))
    if not stations and root.get("message"):
        message = str(root["message"]).casefold()
        if "key" in message or "unauthorized" in message or "authentication" in message:
            raise ETDAuthError("BART rejected the API key")
        raise ETDFeedError("BART ETD returned an error response")

    estimates = []
    for station in stations:
        station_id = str(station.get("abbr", "")).strip().upper()
        for etd in _objects(station.get("etd")):
            destination_id = str(etd.get("abbreviation", "")).strip().upper()
            for estimate in _objects(etd.get("estimate")):
                try:
                    car_count = int(estimate["length"])
                    minutes_value = estimate["minutes"]
                except (KeyError, TypeError, ValueError):
                    continue
                if car_count < 1:
                    continue
                if str(minutes_value).strip().casefold() == "leaving":
                    minutes = 0.0
                else:
                    try:
                        minutes = float(minutes_value)
                    except (TypeError, ValueError):
                        continue
                    if not math.isfinite(minutes) or minutes < 0:
                        continue

                color = str(estimate.get("color", "")).strip().upper()
                if station_id and destination_id and color:
                    estimates.append(
                        {
                            "station_id": station_id,
                            "destination_id": destination_id,
                            "color": color,
                            "minutes": minutes,
                            "car_count": car_count,
                        }
                    )
    return estimates


async def async_fetch_etd_estimates(session, api_key: str) -> list[dict]:
    """Fetch and parse BART car-count estimates without exposing the API key."""
    try:
        async with session.get(
            ETD_URL,
            params={
                "cmd": "etd",
                "orig": "ALL",
                "key": api_key,
                "json": "y",
            },
            timeout=aiohttp.ClientTimeout(total=15),
        ) as response:
            if response.status in (401, 403):
                raise ETDAuthError("BART rejected the API key")
            response.raise_for_status()
            payload = await response.read()
    except aiohttp.ClientResponseError as err:
        if err.status in (401, 403):
            raise ETDAuthError("BART rejected the API key") from err
        raise ETDRequestError(f"BART ETD returned HTTP {err.status}") from err
    except (aiohttp.ClientError, TimeoutError) as err:
        raise ETDRequestError("Unable to reach the BART ETD API") from err

    return parse_etd_feed(payload)


def age_etd_estimates(estimates: list[dict], elapsed_minutes: float) -> list[dict]:
    """Adjust cached ETA minutes as time passes since the ETD response."""
    return [
        {
            **estimate,
            "minutes": max(0.0, estimate["minutes"] - elapsed_minutes),
        }
        for estimate in estimates
    ]


def add_car_counts(trains: list[dict], estimates: list[dict]) -> None:
    """Attach a car count only when one ETD estimate maps unambiguously."""
    proposals: dict[int, list[dict]] = {}
    for train in trains:
        train["car_count"] = None
        station_id = str(train.pop("_next_station_id", "")).upper()
        destination_id = str(train.pop("_destination_station_id", "")).upper()
        eta_minutes = train.pop("_eta_minutes", None)
        line = str(train.get("line", "")).split("-", 1)[0].strip().upper()
        if not station_id or not destination_id or not line:
            continue
        if not isinstance(eta_minutes, (int, float)) or not math.isfinite(eta_minutes):
            continue

        candidates = [
            (index, abs(estimate["minutes"] - eta_minutes))
            for index, estimate in enumerate(estimates)
            if estimate["station_id"] == station_id
            and estimate["destination_id"] == destination_id
            and estimate["color"] == line
            and abs(estimate["minutes"] - eta_minutes) <= 2
        ]
        if not candidates:
            continue
        closest_delta = min(delta for _, delta in candidates)
        closest = [index for index, delta in candidates if delta == closest_delta]
        if len(closest) == 1:
            proposals.setdefault(closest[0], []).append(train)

    for index, matched_trains in proposals.items():
        if len(matched_trains) == 1:
            matched_trains[0]["car_count"] = estimates[index]["car_count"]
