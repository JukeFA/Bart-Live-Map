import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path

_ETD_PATH = (
    Path(__file__).parents[1] / "custom_components" / "bart_live_map" / "etd.py"
)
_PACKAGE_NAME = "bart_live_map_etd_test"
_PACKAGE = types.ModuleType(_PACKAGE_NAME)
_PACKAGE.__path__ = [str(_ETD_PATH.parent)]
sys.modules[_PACKAGE_NAME] = _PACKAGE
_ETD_SPEC = importlib.util.spec_from_file_location(
    f"{_PACKAGE_NAME}.etd", _ETD_PATH
)
_ETD = importlib.util.module_from_spec(_ETD_SPEC)
sys.modules[_ETD_SPEC.name] = _ETD
_ETD_SPEC.loader.exec_module(_ETD)
add_car_counts = _ETD.add_car_counts
age_etd_estimates = _ETD.age_etd_estimates
parse_etd_feed = _ETD.parse_etd_feed


class ParseEtdFeedTests(unittest.TestCase):
    def test_extracts_train_length_and_matching_fields(self):
        payload = json.dumps(
            {
                "root": {
                    "station": {
                        "abbr": "FRMT",
                        "etd": {
                            "abbreviation": "BERY",
                            "estimate": {
                                "minutes": "4",
                                "length": "8",
                                "color": "GREEN",
                            },
                        },
                    },
                    "message": "",
                }
            }
        ).encode()

        self.assertEqual(
            parse_etd_feed(payload),
            [
                {
                    "station_id": "FRMT",
                    "destination_id": "BERY",
                    "color": "GREEN",
                    "minutes": 4.0,
                    "car_count": 8,
                }
            ],
        )

    def test_rejects_an_invalid_api_response(self):
        with self.assertRaises(_ETD.ETDAuthError):
            parse_etd_feed(b'{"root":{"message":"invalid key"}}')


class AgeEtdEstimatesTests(unittest.TestCase):
    def test_ages_cached_eta_and_clamps_departed_estimates(self):
        estimates = [
            {"minutes": 4.0, "car_count": 8},
            {"minutes": 0.0, "car_count": 5},
        ]

        self.assertEqual(
            age_etd_estimates(estimates, 1.5),
            [
                {"minutes": 2.5, "car_count": 8},
                {"minutes": 0.0, "car_count": 5},
            ],
        )


class AddCarCountsTests(unittest.TestCase):
    def test_attaches_unique_matching_count_and_removes_internal_fields(self):
        train = {
            "id": "trip-1",
            "line": "Green-N",
            "_next_station_id": "FRMT",
            "_destination_station_id": "BERY",
            "_eta_minutes": 3.8,
            "next_stop": "Fremont",
            "next_stop_eta_minutes": 3.8,
        }
        estimates = [
            {
                "station_id": "FRMT",
                "destination_id": "BERY",
                "color": "GREEN",
                "minutes": 4.0,
                "car_count": 8,
            }
        ]

        add_car_counts([train], estimates)

        self.assertEqual(train["car_count"], 8)
        self.assertEqual(train["next_stop"], "Fremont")
        self.assertEqual(train["next_stop_eta_minutes"], 3.8)
        self.assertNotIn("_next_station_id", train)

    def test_does_not_guess_when_multiple_lengths_match_equally(self):
        train = {
            "id": "trip-1",
            "line": "Green-N",
            "_next_station_id": "FRMT",
            "_destination_station_id": "BERY",
            "_eta_minutes": 4.0,
        }
        estimates = [
            {
                "station_id": "FRMT",
                "destination_id": "BERY",
                "color": "GREEN",
                "minutes": 4.0,
                "car_count": 5,
            },
            {
                "station_id": "FRMT",
                "destination_id": "BERY",
                "color": "GREEN",
                "minutes": 4.0,
                "car_count": 8,
            },
        ]

        add_car_counts([train], estimates)

        self.assertIsNone(train["car_count"])


if __name__ == "__main__":
    unittest.main()
