import unittest

import pandas as pd

from mobilitylab.coverage import audit_coverage
from mobilitylab.evaluate import fixed_threshold, split_temporal, temporal_windows
from mobilitylab.observations import observed_pairs


class CoverageTest(unittest.TestCase):
    def test_missing_first_departure_stays_in_the_denominator(self):
        stop = {"day": "2026-10-12", "station": "metz", "country": "FR", "source": "fixture"}
        rows = [
            {**stop, "train": "A", "origin": "Nancy", "destination": "Metz", "arr": "2026-10-12T08:00:00Z",
             "dep": None, "arr_delay": 300, "dep_delay": None},
            {**stop, "train": "B", "origin": "Metz", "destination": "Luxembourg", "arr": None,
             "dep": "2026-10-12T08:08:00Z", "arr_delay": None, "dep_delay": None},
            {**stop, "train": "C", "origin": "Metz", "destination": "Luxembourg", "arr": None,
             "dep": "2026-10-12T08:20:00Z", "arr_delay": None, "dep_delay": 0},
        ]
        frame = pd.DataFrame(rows)
        for column in ("arr", "dep"):
            frame[column] = pd.to_datetime(frame[column], utc=True)
        pairs = observed_pairs(frame, keep_unlabelled=True)
        audit = audit_coverage(pairs)
        self.assertEqual(pairs["dep_train"].tolist(), ["B"])
        self.assertEqual(audit["planned"], 1)
        self.assertEqual(audit["labelled"], 0)
        self.assertEqual(audit["missing"], {"arrival": 0, "departure": 1, "both": 0})

    def test_expanding_windows_leave_the_final_test_unseen(self):
        days = pd.date_range("2026-04-01", "2026-11-30").strftime("%Y-%m-%d")
        frame = pd.DataFrame([{"day": day, "source": "DB", "missed": y} for day in days for y in (0, 1)])
        learning, calibration, selection, final_test = split_temporal(frame, "germany")
        self.assertEqual(final_test["day"].nunique(), 28)
        prefix = pd.concat([learning, calibration, selection])
        windows = list(temporal_windows(prefix))
        self.assertEqual(len(windows), 5)
        previous = ""
        for train, calibrate, evaluate in windows:
            self.assertLess(train["day"].max(), calibrate["day"].min())
            self.assertLess(calibrate["day"].max(), evaluate["day"].min())
            self.assertLess(evaluate["day"].max(), final_test["day"].min())
            self.assertLess(previous, evaluate["day"].min())
            previous = evaluate["day"].max()

    def test_fixed_alert_threshold_is_derived_from_selection_only(self):
        score = fixed_threshold([0.1, 0.3, 0.5, 0.9], [0.8, 0.9, 0.95], [1, 0, 1])
        self.assertEqual(score["threshold"], 0.9)
        self.assertEqual(score["alerts"], 2)
        self.assertEqual(score["caught"], 1)
