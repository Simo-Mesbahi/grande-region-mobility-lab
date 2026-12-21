from datetime import datetime
import unittest

import pandas as pd

from mobilitylab.germany import last_event, usable_archive
from mobilitylab.observations import observed_pairs


class GermanEvidenceTest(unittest.TestCase):
    def test_only_latest_explicit_post_event_revision_qualifies(self):
        def instant(minute):
            return datetime(2026, 11, 6, 8, minute)

        revisions = pd.DataFrame([
            {"id": "1", "eva": "8000139", "snapshot_timestamp": instant(14), "arrival_change_time": instant(12)},
            {"id": "1", "eva": "8000139", "snapshot_timestamp": instant(18), "arrival_change_time": instant(13)},
            {"id": "2", "eva": "8000139", "snapshot_timestamp": instant(11), "arrival_change_time": instant(13)},
        ])
        schedule = pd.DataFrame([
            {"id": str(i), "eva": "8000139", "train_line_ride_id": str(i), "train_number": str(i),
             "origin": "Saarburg", "final_destination_station": "Koblenz Hbf",
             "arrival_is_canceled": False, "departure_is_canceled": False,
             "arrival_planned_time": instant(10), "departure_planned_time": instant(15),
             "departure_change_time": pd.NaT, "departure_reported_at": pd.NaT}
            for i in range(1, 4)
        ])
        stops = schedule.merge(last_event(revisions, "arrival"), on=["id", "eva"], how="left")
        out, _, evidence = usable_archive(stops, {"8000139": {"label": "Trier Hbf"}}, {"2026-11"})
        self.assertEqual(evidence["arrivals_eligible"], 1)
        self.assertEqual(out["arr_delay"].dropna().tolist(), [180.0])
        self.assertEqual(evidence["departures_eligible"], 0)

    def test_a_missing_first_departure_is_not_replaced_in_the_evidence(self):
        station = {"day": "2026-11-06", "station": "trier hbf", "source": "db fixture", "country": "DE"}

        def time(minute):
            return pd.Timestamp(f"2026-11-06T08:{minute:02d}:00+01:00")

        stops = pd.DataFrame([
            {**station, "run": "1", "train": "1", "origin": "Saarburg", "destination": "Trier Hbf",
             "arr": time(5), "dep": pd.NaT, "arr_delay": 300, "dep_delay": None},
            {**station, "run": "2", "train": "2", "origin": "Trier Hbf", "destination": "Koblenz Hbf",
             "arr": pd.NaT, "dep": time(12), "arr_delay": None, "dep_delay": None},
            {**station, "run": "3", "train": "3", "origin": "Trier Hbf", "destination": "Koblenz Hbf",
             "arr": pd.NaT, "dep": time(20), "arr_delay": None, "dep_delay": 0},
        ])
        self.assertTrue(observed_pairs(stops, choose_scheduled_first=True).empty)
        planned = observed_pairs(stops.assign(dep_delay=0), choose_scheduled_first=True)
        self.assertEqual(planned["dep_train"].tolist(), ["2"])


if __name__ == "__main__":
    unittest.main()
