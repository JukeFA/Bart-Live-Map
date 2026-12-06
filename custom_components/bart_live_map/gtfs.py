"""GTFS parsing and estimated train position helpers."""

import csv
import io
import math
import zipfile
from datetime import UTC, datetime, time, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

from google.transit import gtfs_realtime_pb2

_BART_TIMEZONE = ZoneInfo("America/Los_Angeles")
_APP_MAP_STATION_POSITIONS = {
    "RICH": (303, 151),
    "DELN": (318, 184),
    "PLZA": (334, 206),
    "NBRK": (353, 226),
    "DBRK": (371, 250),
    "ASHB": (379, 269),
    "ROCK": (388, 275),
    "ORIN": (431, 263),
    "LAFY": (470, 226),
    "WCRK": (510, 201),
    "PHIL": (550, 175),
    "CONC": (590, 147),
    "NCON": (669, 119),
    "PITT": (747, 90),
    "PCTR": (825, 90),
    "ANTC": (906, 91),
    "MCAR": (380, 298),
    "19TH": (379, 321),
    "12TH": (379, 344),
    "WOAK": (329, 353),
    "LAKE": (412, 405),
    "FTVL": (434, 431),
    "COLS": (460, 461),
    "SANL": (491, 493),
    "BAYF": (521, 530),
    "HAYW": (579, 606),
    "SHAY": (618, 644),
    "UCTY": (661, 685),
    "FRMT": (708, 736),
    "WARM": (728, 792),
    "MLPT": (737, 859),
    "BERY": (744, 922),
    "CAST": (616, 545),
    "WDUB": (728, 536),
    "DUBL": (803, 527),
    "EMBR": (201, 387),
    "MONT": (192, 403),
    "POWL": (179, 418),
    "CIVC": (150, 432),
    "16TH": (138, 448),
    "24TH": (123, 464),
    "GLEN": (113, 484),
    "BALB": (137, 503),
    "DALY": (127, 530),
    "COLM": (140, 565),
    "SSAN": (161, 594),
    "SBRN": (181, 627),
    "SFIA": (218, 650),
    "MLBR": (235, 693),
    "OAKL": (433, 514),
}


def _csv_rows(archive: zipfile.ZipFile, filename: str):
    with archive.open(filename) as source:
        yield from csv.DictReader(
            io.TextIOWrapper(source, encoding="utf-8-sig", newline="")
        )


def _seconds(value: str) -> int | None:
    if not value:
        return None
    try:
        hours, minutes, seconds = (int(part) for part in value.split(":"))
        return hours * 3600 + minutes * 60 + seconds
    except (TypeError, ValueError):
        return None


def parse_static_feed(payload: bytes) -> dict:
    """Read the schedule's lines, representative shapes, stations, and trips."""
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        routes = {
            row["route_id"]: {
                "name": row.get("route_short_name") or row["route_id"],
                "long_name": row.get("route_long_name", ""),
                "color": f"#{row.get('route_color') or '777777'}",
            }
            for row in _csv_rows(archive, "routes.txt")
        }

        stop_to_station: dict[str, str] = {}
        parent_station_names: dict[str, str] = {}
        station_groups: dict[str, dict] = {}
        for row in _csv_rows(archive, "stops.txt"):
            stop_id = row["stop_id"]
            if row.get("location_type") == "1":
                parent_station_names[stop_id] = row.get("stop_name") or stop_id
            station_id = row.get("parent_station") or stop_id
            stop_to_station[stop_id] = station_id
            try:
                lat, lon = float(row["stop_lat"]), float(row["stop_lon"])
            except (KeyError, ValueError):
                continue
            if not lat or not lon or row.get("location_type") not in ("", "0"):
                continue
            station = station_groups.setdefault(
                station_id,
                {
                    "id": station_id,
                    "name": row.get("stop_name") or station_id,
                    "lat_total": 0.0,
                    "lon_total": 0.0,
                    "count": 0,
                },
            )
            station["lat_total"] += lat
            station["lon_total"] += lon
            station["count"] += 1

        stations = []
        station_coordinates = {}
        for station in station_groups.values():
            station["name"] = parent_station_names.get(station["id"], station["name"])
            count = station.pop("count")
            lat = station.pop("lat_total") / count
            lon = station.pop("lon_total") / count
            station["lat"] = lat
            station["lon"] = lon
            map_position = _APP_MAP_STATION_POSITIONS.get(station["id"])
            if map_position is not None:
                station["map_x"], station["map_y"] = map_position
            stations.append(station)
            station_coordinates[station["id"]] = (lat, lon)

        trips: dict[str, dict] = {}
        shape_ids_by_line: dict[tuple[str, str], str] = {}
        for row in _csv_rows(archive, "trips.txt"):
            route_id = row["route_id"]
            direction = row.get("direction_id", "")
            trip = {
                "route_id": route_id,
                "direction": direction,
                "headsign": row.get("trip_headsign", ""),
                "shape_id": row.get("shape_id", ""),
                "stops": [],
            }
            trips[row["trip_id"]] = trip
            key = (route_id, direction)
            if trip["shape_id"]:
                shape_ids_by_line.setdefault(key, trip["shape_id"])

        for row in _csv_rows(archive, "stop_times.txt"):
            trip = trips.get(row["trip_id"])
            if trip is None:
                continue
            try:
                sequence = int(row["stop_sequence"])
            except (KeyError, ValueError):
                continue
            trip["stops"].append(
                {
                    "stop_id": row["stop_id"],
                    "station_id": stop_to_station.get(row["stop_id"], row["stop_id"]),
                    "sequence": sequence,
                    "arrival": _seconds(row.get("arrival_time", "")),
                    "departure": _seconds(row.get("departure_time", "")),
                }
            )
        for trip in trips.values():
            trip["stops"].sort(key=lambda stop: stop["sequence"])

        shape_ids = set(shape_ids_by_line.values())
        shape_points: dict[str, list[tuple[float, float]]] = {
            shape_id: [] for shape_id in shape_ids
        }
        shape_rows: dict[str, list[tuple[int, float, float]]] = {
            shape_id: [] for shape_id in shape_ids
        }
        for row in _csv_rows(archive, "shapes.txt"):
            shape_id = row["shape_id"]
            if shape_id not in shape_rows:
                continue
            try:
                shape_rows[shape_id].append(
                    (
                        int(row["shape_pt_sequence"]),
                        float(row["shape_pt_lat"]),
                        float(row["shape_pt_lon"]),
                    )
                )
            except (KeyError, ValueError):
                continue
        for shape_id, points in shape_rows.items():
            shape_points[shape_id] = [(lat, lon) for _, lat, lon in sorted(points)]

    lines = []
    for (route_id, direction), shape_id in shape_ids_by_line.items():
        route = routes.get(route_id)
        points = shape_points.get(shape_id, [])
        if route is None or len(points) < 2:
            continue
        lines.append(
            {
                "route_id": route_id,
                "direction": direction,
                "name": route["name"],
                "long_name": route["long_name"],
                "color": route["color"],
                "points": [{"lat": lat, "lon": lon} for lat, lon in points],
            }
        )

    return {
        "routes": routes,
        "trips": trips,
        "stations": stations,
        "station_names": {station["id"]: station["name"] for station in stations},
        "station_coordinates": station_coordinates,
        "stop_to_station": stop_to_station,
        "shape_points": shape_points,
        "lines": lines,
    }


def _event_time(event, field: str) -> int | None:
    value = getattr(event, field)
    return value.time if value.HasField("time") else None


def _scheduled_timestamp(seconds: int, now: float, prefer_past: bool) -> float:
    """Resolve a GTFS service-day time near now, including times after midnight."""
    local_now = datetime.fromtimestamp(now, _BART_TIMEZONE)
    candidates = []
    for offset in range(-2, 3):
        service_date = local_now.date() + timedelta(days=offset)
        event = datetime.combine(
            service_date, time.min, tzinfo=_BART_TIMEZONE
        ) + timedelta(seconds=seconds)
        candidates.append(event.timestamp())
    valid = [candidate for candidate in candidates if candidate <= now]
    if prefer_past and valid:
        return max(valid)
    future = [candidate for candidate in candidates if candidate >= now]
    if future:
        return min(future)
    return min(candidates, key=lambda candidate: abs(candidate - now))


def _nearest_shape_index(
    points: list[tuple[float, float]], coordinate: tuple[float, float]
) -> int:
    lat, lon = coordinate
    return min(
        range(len(points)),
        key=lambda index: (points[index][0] - lat) ** 2 + (points[index][1] - lon) ** 2,
    )


def _interpolate_track(
    points: list[tuple[float, float]], fraction: float
) -> tuple[float, float]:
    if len(points) == 1:
        return points[0]
    lengths = []
    for first, second in pairwise(points):
        lat1, lon1 = map(math.radians, first)
        lat2, lon2 = map(math.radians, second)
        haversine = (
            math.sin((lat2 - lat1) / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
        )
        lengths.append(2 * math.asin(min(1.0, math.sqrt(haversine))))
    total = sum(lengths)
    if total == 0:
        return points[0]
    target = min(1.0, max(0.0, fraction)) * total
    travelled = 0.0
    for index, length in enumerate(lengths):
        if travelled + length >= target:
            segment_fraction = (target - travelled) / length if length else 0
            first, second = points[index], points[index + 1]
            return (
                first[0] + (second[0] - first[0]) * segment_fraction,
                first[1] + (second[1] - first[1]) * segment_fraction,
            )
        travelled += length
    return points[-1]


def _upcoming_stop_predictions(
    updates: list,
    static: dict,
    now: float,
) -> list[dict]:
    predictions = {}
    for update in updates:
        arrival_time = _event_time(update, "arrival")
        if arrival_time is None or arrival_time <= now:
            continue
        station_id = static["stop_to_station"].get(update.stop_id, update.stop_id)
        eta_minutes = (arrival_time - now) / 60
        prediction = {
            "station_id": station_id,
            "station": static["station_names"].get(station_id, station_id),
            "eta_minutes": eta_minutes,
        }
        current = predictions.get(station_id)
        if current is None or eta_minutes < current["eta_minutes"]:
            predictions[station_id] = prediction
    return sorted(
        predictions.values(), key=lambda prediction: prediction["eta_minutes"]
    )


def _estimate_position(
    trip: dict,
    updates: list,
    static: dict,
    now: float,
) -> tuple[float, float, str, str, float, float] | None:
    static_sequence_by_stop = {
        stop["stop_id"]: stop["sequence"] for stop in trip["stops"]
    }
    timed_updates = []
    for update in updates:
        arrival = _event_time(update, "arrival")
        departure = _event_time(update, "departure")
        sequence = update.stop_sequence
        scheduled_sequence = static_sequence_by_stop.get(update.stop_id)
        if scheduled_sequence is not None and (
            sequence == 0
            or not any(
                stop["stop_id"] == update.stop_id and stop["sequence"] == sequence
                for stop in trip["stops"]
            )
        ):
            sequence = scheduled_sequence
        if arrival is not None or departure is not None:
            timed_updates.append((sequence, update, arrival, departure))
    timed_updates.sort(key=lambda item: item[0])

    next_item = next(
        (
            item
            for item in timed_updates
            if (item[2] is not None and item[2] > now)
            or (item[3] is not None and item[3] > now)
        ),
        None,
    )
    if next_item is None:
        return None
    next_sequence, next_update, next_arrival, next_departure = next_item
    next_time = (
        next_arrival
        if next_arrival is not None and next_arrival > now
        else next_departure
    )
    next_stop_id = next_update.stop_id
    next_station_id = static["stop_to_station"].get(next_stop_id, next_stop_id)
    next_coordinate = static["station_coordinates"].get(next_station_id)
    if next_coordinate is None:
        return None

    previous_item = next(
        (
            item
            for item in reversed(timed_updates)
            if item[0] < next_sequence
            and (
                (item[3] is not None and item[3] <= now)
                or (item[2] is not None and item[2] <= now)
            )
        ),
        None,
    )
    previous_time = None
    previous_station_id = None
    previous_stop = None
    if previous_item is not None:
        _, previous_update, previous_arrival, previous_departure = previous_item
        previous_time = (
            previous_departure
            if previous_departure is not None and previous_departure <= now
            else previous_arrival
        )
        stop_id = previous_update.stop_id
        previous_station_id = static["stop_to_station"].get(stop_id, stop_id)
    else:
        previous_stop = next(
            (
                stop
                for stop in reversed(trip["stops"])
                if stop["sequence"] < next_sequence
            ),
            None,
        )
        if previous_stop is not None:
            scheduled = previous_stop["departure"]
            if scheduled is None:
                scheduled = previous_stop["arrival"]
            if scheduled is not None:
                previous_time = _scheduled_timestamp(scheduled, now, True)
                previous_station_id = previous_stop["station_id"]

    previous_coordinate = static["station_coordinates"].get(previous_station_id)
    if (
        previous_coordinate is None
        or previous_time is None
        or next_time is None
        or next_time <= previous_time
    ):
        return (
            next_coordinate[0],
            next_coordinate[1],
            next_station_id,
            next_station_id,
            1.0,
            next_time,
        )

    fraction = (now - previous_time) / (next_time - previous_time)
    fraction = min(1.0, max(0.0, fraction))
    shape = static["shape_points"].get(trip["shape_id"], [])
    if len(shape) >= 2:
        start = _nearest_shape_index(shape, previous_coordinate)
        end = _nearest_shape_index(shape, next_coordinate)
        if start <= end:
            segment = shape[start : end + 1]
        else:
            segment = list(reversed(shape[end : start + 1]))
        if not segment:
            segment = [previous_coordinate, next_coordinate]
    else:
        segment = [previous_coordinate, next_coordinate]

    latitude, longitude = _interpolate_track(segment, fraction)
    return (
        latitude,
        longitude,
        previous_station_id,
        next_station_id,
        fraction,
        next_time,
    )


def _translated_text(translations) -> str:
    for translation in translations:
        if translation.text:
            return translation.text
    return ""


def build_snapshot(
    static: dict,
    trip_payload: bytes,
    alerts_payload: bytes,
    now: float,
) -> dict:
    """Build the Home Assistant sensor data from BART's protobuf feeds."""
    trip_feed = gtfs_realtime_pb2.FeedMessage.FromString(trip_payload)
    alert_feed = gtfs_realtime_pb2.FeedMessage.FromString(alerts_payload)
    trains_by_id = {}
    unmatched = 0

    for entity in trip_feed.entity:
        if not entity.HasField("trip_update"):
            continue
        trip_update = entity.trip_update
        trip = static["trips"].get(trip_update.trip.trip_id)
        if trip is None:
            unmatched += 1
            continue
        estimate = _estimate_position(trip, trip_update.stop_time_update, static, now)
        if estimate is None:
            continue
        (
            latitude,
            longitude,
            previous_station_id,
            next_station_id,
            segment_progress,
            next_time,
        ) = estimate
        route = static["routes"].get(trip["route_id"], {})
        eta_minutes = max(0.0, (next_time - now) / 60)
        trains_by_id[trip_update.trip.trip_id] = {
            "id": trip_update.trip.trip_id,
            "route_id": trip["route_id"],
            "line": route.get("name", trip["route_id"]),
            "color": route.get("color", "#777777"),
            "destination": trip["headsign"],
            "lat": latitude,
            "lon": longitude,
            "between": [
                static["station_names"].get(previous_station_id, previous_station_id),
                static["station_names"].get(next_station_id, next_station_id),
            ],
            "between_station_ids": [previous_station_id, next_station_id],
            "segment_progress": segment_progress,
            "next_stop": static["station_names"].get(next_station_id, next_station_id),
            "next_stop_eta_minutes": eta_minutes,
            "upcoming_stops": _upcoming_stop_predictions(
                trip_update.stop_time_update, static, now
            ),
            "_next_station_id": next_station_id,
            "_destination_station_id": (
                trip["stops"][-1]["station_id"] if trip["stops"] else ""
            ),
            "_eta_minutes": eta_minutes,
            "estimated_position": True,
        }

    trains = list(trains_by_id.values())
    alerts = []
    for entity in alert_feed.entity:
        if not entity.HasField("alert"):
            continue
        alert = entity.alert
        header = _translated_text(alert.header_text.translation)
        description = _translated_text(alert.description_text.translation)
        if header or description:
            alerts.append(
                {"title": header or "BART service alert", "description": description}
            )

    return {
        "trains": trains,
        "stations": static["stations"],
        "lines": static["lines"],
        "alerts": alerts,
        "unmatched_trip_updates": unmatched,
        "feed_timestamp": trip_feed.header.timestamp
        if trip_feed.header.HasField("timestamp")
        else None,
        "last_updated": datetime.fromtimestamp(now, UTC).isoformat(),
        "estimated_positions": True,
        "attribution": "Train estimates from BART GTFS and GTFS-Realtime data.",
    }
