import importlib.util
import io
import json
import math
import unittest
import zipfile
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

from google.transit import gtfs_realtime_pb2

_GTFS_PATH = (
    Path(__file__).parents[1] / "custom_components" / "bart_live_map" / "gtfs.py"
)
_GTFS_SPEC = importlib.util.spec_from_file_location("bart_gtfs", _GTFS_PATH)
_GTFS = importlib.util.module_from_spec(_GTFS_SPEC)
_GTFS_SPEC.loader.exec_module(_GTFS)
build_snapshot = _GTFS.build_snapshot
parse_static_feed = _GTFS.parse_static_feed
_MAP_ROUTES = json.loads(
    (
        Path(__file__).parents[1]
        / "custom_components"
        / "bart_live_map"
        / "www"
        / "bart_map_routes.json"
    ).read_text(encoding="utf-8")
)


def _schedule_zip():
    files = {
        "routes.txt": (
            "route_id,route_short_name,route_long_name,route_color\n"
            "1,Red,Richmond to Millbrae,FF0000\n"
        ),
        "stops.txt": (
            "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station\n"
            "A-1,Oakland,37.800,-122.270,0,oak\n"
            "berkeley,Berkeley Station,37.900,-122.290,1,\n"
            "B-1,Berkeley Entrance / Exit,37.900,-122.290,0,berkeley\n"
            "WARM,Warm Springs / South Fremont,37.503,-121.939,0,WARM\n"
            "MLPT,Milpitas,37.410,-121.891,0,MLPT\n"
        ),
        "trips.txt": (
            "route_id,service_id,trip_id,trip_headsign,direction_id,shape_id\n"
            "1,weekday,trip-1,Berkeley,0,shape-1\n"
        ),
        "stop_times.txt": (
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
            "trip-1,08:00:00,08:00:00,A-1,1\n"
            "trip-1,08:10:00,08:10:00,B-1,2\n"
        ),
        "shapes.txt": (
            "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\n"
            "shape-1,37.800,-122.270,1\n"
            "shape-1,37.850,-122.280,2\n"
            "shape-1,37.900,-122.290,3\n"
        ),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for filename, contents in files.items():
            archive.writestr(filename, contents)
    return buffer.getvalue()


def _append_trip_update(feed, trip_id, now, entity_id):
    entity = feed.entity.add()
    entity.id = entity_id
    trip_update = entity.trip_update
    trip_update.trip.trip_id = trip_id
    previous = trip_update.stop_time_update.add()
    previous.stop_sequence = 0
    previous.stop_id = "A-1"
    previous.departure.time = int(now - 100)
    upcoming = trip_update.stop_time_update.add()
    upcoming.stop_sequence = 0
    upcoming.stop_id = "B-1"
    upcoming.arrival.time = int(now + 100)


def _feed(trip_id, now):
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(now)
    _append_trip_update(feed, trip_id, now, "entity-1")
    return feed


class ParseStaticFeedTests(unittest.TestCase):
    def test_builds_station_lines_and_trip_schedule(self):
        static = parse_static_feed(_schedule_zip())

        self.assertEqual(len(static["stations"]), 4)
        self.assertEqual(static["lines"][0]["color"], "#FF0000")
        self.assertEqual(len(static["lines"][0]["points"]), 3)
        self.assertEqual(static["station_names"]["berkeley"], "Berkeley Station")
        warm_springs = next(
            station for station in static["stations"] if station["id"] == "WARM"
        )
        self.assertEqual((warm_springs["map_x"], warm_springs["map_y"]), (728, 792))
        self.assertEqual(
            static["trips"]["trip-1"]["stops"][1]["station_id"], "berkeley"
        )


class BuildSnapshotTests(unittest.TestCase):
    def test_interpolates_estimate_along_gtfs_shape(self):
        static = parse_static_feed(_schedule_zip())
        now = datetime(2026, 12, 1, 18, 0, tzinfo=UTC).timestamp()
        alerts = gtfs_realtime_pb2.FeedMessage()
        alerts.header.gtfs_realtime_version = "2.0"

        snapshot = build_snapshot(
            static,
            _feed("trip-1", now).SerializeToString(),
            alerts.SerializeToString(),
            now,
        )

        self.assertEqual(len(snapshot["trains"]), 1)
        train = snapshot["trains"][0]
        self.assertEqual(train["between"], ["Oakland", "Berkeley Station"])
        self.assertAlmostEqual(train["lat"], 37.85, places=3)
        self.assertAlmostEqual(train["lon"], -122.28, places=3)
        self.assertAlmostEqual(train["segment_progress"], 0.5)
        self.assertEqual(train["next_stop"], "Berkeley Station")
        self.assertAlmostEqual(train["next_stop_eta_minutes"], 100 / 60)
        self.assertEqual(len(train["upcoming_stops"]), 1)
        self.assertEqual(train["upcoming_stops"][0]["station_id"], "berkeley")
        self.assertEqual(train["upcoming_stops"][0]["station"], "Berkeley Station")
        self.assertAlmostEqual(train["upcoming_stops"][0]["eta_minutes"], 100 / 60)
        self.assertTrue(train["estimated_position"])

    def test_skips_trip_ids_missing_from_static_schedule(self):
        static = parse_static_feed(_schedule_zip())
        now = datetime.now(UTC).timestamp()
        alerts = gtfs_realtime_pb2.FeedMessage()
        alerts.header.gtfs_realtime_version = "2.0"

        snapshot = build_snapshot(
            static,
            _feed("unmatched-trip", now).SerializeToString(),
            alerts.SerializeToString(),
            now,
        )

        self.assertEqual(snapshot["trains"], [])
        self.assertEqual(snapshot["unmatched_trip_updates"], 1)

    def test_includes_each_train_and_deduplicates_repeated_trip_updates(self):
        static = parse_static_feed(_schedule_zip())
        static["trips"]["trip-2"] = static["trips"]["trip-1"].copy()
        now = datetime.now(UTC).timestamp()
        feed = _feed("trip-1", now)
        _append_trip_update(feed, "trip-2", now, "entity-2")
        _append_trip_update(feed, "trip-1", now, "entity-3")
        alerts = gtfs_realtime_pb2.FeedMessage()
        alerts.header.gtfs_realtime_version = "2.0"

        snapshot = build_snapshot(
            static,
            feed.SerializeToString(),
            alerts.SerializeToString(),
            now,
        )

        self.assertEqual(
            {train["id"] for train in snapshot["trains"]}, {"trip-1", "trip-2"}
        )
        self.assertEqual(len(snapshot["trains"]), 2)


class MapRouteGeometryTests(unittest.TestCase):
    def test_orange_ashby_and_macarthur_progress_matches_map_stations(self):
        route = _MAP_ROUTES["routes"]["Orange"]
        points = route["path"]
        anchors = {"ASHB": (375, 257), "MCAR": (388, 298)}
        lengths = [
            math.dist(first, second) for first, second in pairwise(points)
        ]
        total_length = sum(lengths)

        for station_id in ("ASHB", "MCAR"):
            progress = route["stations"][station_id]["progress"]
            remaining = progress * total_length
            for index, length in enumerate(lengths):
                if remaining <= length:
                    fraction = remaining / length if length else 0
                    position = [
                        points[index][axis]
                        + (points[index + 1][axis] - points[index][axis]) * fraction
                        for axis in (0, 1)
                    ]
                    break
                remaining -= length
            else:
                position = points[-1]

            self.assertLessEqual(
                math.dist(position, anchors[station_id]),
                10,
                f"{station_id} progress should land near its map station marker",
            )

    def test_oakland_airport_connector_path_matches_map_stations(self):
        path = _MAP_ROUTES["routes"]["Grey"]["path"]

        self.assertLessEqual(math.dist(path[0], (430, 513)), 5)
        self.assertLessEqual(math.dist(path[-1], (452, 490)), 5)

    def test_each_line_has_ordered_station_progress_on_a_map_path(self):
        for route in _MAP_ROUTES["routes"].values():
            path = route["path"]
            stations = route["stations"]
            sequence = route["station_sequence"]
            progress = [stations[station]["progress"] for station in sequence]

            self.assertGreaterEqual(len(path), 2)
            self.assertEqual(progress[0], 0)
            self.assertEqual(progress[-1], 1)
            self.assertEqual(progress, sorted(progress))
            self.assertTrue(all(0 <= x <= 1000 and 0 <= y <= 1000 for x, y in path))


if __name__ == "__main__":
    unittest.main()
