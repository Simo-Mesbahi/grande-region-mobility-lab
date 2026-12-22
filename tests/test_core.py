from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd

from mobilitylab.evaluate import split_temporal, train
from mobilitylab.observations import observed_pairs
from mobilitylab.timetable import active_services, times


class CoreTest(unittest.TestCase):
    def test_calendar_exceptions_override_weekdays(self):
        day=date(2026,12,21)
        calendar=pd.DataFrame([{"service_id":"base","monday":"1",
                                "start_date":"20261201","end_date":"20261231"}])
        exceptions=pd.DataFrame([{"service_id":"base","date":"20261221","exception_type":"2"},
                                 {"service_id":"special","date":"20261221","exception_type":"1"}])
        self.assertEqual(active_services(calendar,exceptions,day),{"special"})
        self.assertEqual(times(pd.Series(["25:05:00"])).iloc[0],90300)

    def test_transfer_truth_applies_both_delays(self):
        def event(train,origin,destination,arr,dep,arr_delay,dep_delay):
            return {"day":"2026-12-08","source":"fixture","station":"metz","country":"FR","train":train,
                    "origin":origin,"destination":destination,"arr":pd.Timestamp(arr) if arr else pd.NaT,
                    "dep":pd.Timestamp(dep) if dep else pd.NaT,"arr_delay":arr_delay,"dep_delay":dep_delay}
        stops=pd.DataFrame([
            event("1","Nancy","Metz","2026-12-08T09:00:00+01:00",None,360,None),
            event("2","Metz","Luxembourg",None,"2026-12-08T09:09:00+01:00",None,30),
            event("3","Metz","Nancy",None,"2026-12-08T09:15:00+01:00",None,0),
            event("4","Metz","Thionville",None,"2026-12-08T09:17:00+01:00",None,None),
        ])
        result=observed_pairs(stops)
        self.assertEqual(len(result),1)
        self.assertEqual(result.iloc[0]["missed"],1)
        self.assertEqual(result.iloc[0]["margin"],9.0)
        self.assertEqual(result.iloc[0]["actual_margin"],3.5)

    def test_all_benchmark_splits_are_disjoint_and_chronological(self):
        days=pd.date_range("2026-09-01",periods=45).strftime("%Y-%m-%d")
        data=pd.DataFrame([{"day":d,"source":s,"missed":y}
                           for d in days for s in ["a","b"] for y in [0,1] for _ in range(10)])
        parts=split_temporal(data)
        self.assertEqual(sum(len(x) for x in parts),len(data))
        for first, second in zip(parts,parts[1:]):
            self.assertLess(first["day"].max(),second["day"].min())

    def test_all_candidates_share_the_held_out_test_and_fixed_alert_policy(self):
        days = pd.date_range("2026-07-01", periods=75)
        data = pd.DataFrame([
            {"day": day.date().isoformat(), "source": "fixture", "station": f"station-{route % 2}",
             "country": "FR", "hour": hour, "weekday": day.weekday(), "margin": 6 + route * 4,
             "origin": f"origin-{hour % 4}", "destination": f"destination-{route}",
             "missed": int((hour + route * 2 + day.weekday()) % 9 < 3),
             "arr_train": "1", "dep_train": "2", "arrival": None, "departure": None,
             "actual_margin": None, "inbound_delay": None, "outbound_delay": None,
             "fallback_minutes": None}
            for day in days for hour in range(6, 22) for route in range(4)
        ]).sample(frac=1, random_state=42)
        with TemporaryDirectory() as root:
            benchmark = train(data, Path(root) / "champion.joblib")

        models = {model["id"]: model for model in benchmark["models"]}
        self.assertEqual(len(models), 8)
        self.assertEqual(set(benchmark["robustness"]["fixed_thresholds"]), set(models))
        for key in ("catboost", "xgboost", "random_forest"):
            result = models[key]
            self.assertEqual(result["test"]["n"], benchmark["splits"]["test"]["n"])
            comparison = result["lightgbm_comparison"]
            self.assertAlmostEqual(comparison["brier_gain"],
                                   models["lightgbm_native"]["test"]["brier"] - result["test"]["brier"])
            self.assertLessEqual(*comparison["interval"])


class PromotionTest(unittest.TestCase):
    def test_incomplete_archives_preserve_the_validated_model(self):
        import json
        from mobilitylab.release import promote

        with TemporaryDirectory() as root:
            folder=Path(root)
            now="2026-12-21T10:00:00Z"
            model=folder/"model.json"
            candidate=folder/"candidate.json"
            previous={"model_sha256":"a"*64,"updated_at":now,"benchmark":{"status":"evaluated"},
                      "inputs":[{"id":"train","files":59,"end":"2026-12-19","errors":[]}]}
            incoming={**previous,"model_sha256":"b"*64,
                      "inputs":[{"id":"train","files":31,"end":"2026-11-21","errors":[{"error":"429"}]}]}
            model.write_text(json.dumps(previous))
            candidate.write_text(json.dumps(incoming))
            promote(folder,candidate)
            self.assertEqual(json.loads(model.read_text())["model_sha256"],"a"*64)
            self.assertEqual(json.loads((folder/"training.json").read_text())["decision"],
                             "retained_incumbent")
            incoming["inputs"]=[{"id":"train","files":59,"end":"2026-12-20","errors":[]}]
            candidate.write_text(json.dumps(incoming))
            promote(folder,candidate)
            self.assertEqual(json.loads(model.read_text())["model_sha256"],"b"*64)


if __name__=="__main__":
    unittest.main()
