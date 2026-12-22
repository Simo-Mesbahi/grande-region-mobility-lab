import unittest

import numpy as np
import pandas as pd

from mobilitylab.diagnostics import analyse_holdout, alert_budgets, delay_patterns, standardized_territories


class DiagnosticsTest(unittest.TestCase):
    def test_budget_uses_exact_workload_with_stable_ties(self):
        outcomes = np.array([1, 0, 0, 1, 1, 0, 1, 0, 0, 1, 0])
        budgets = alert_budgets(outcomes, {"tied": np.ones(len(outcomes)),
                                           "perfect": outcomes.astype(float)})
        ten = next(row for row in budgets if row["percent"] == 10)
        self.assertEqual(ten, {"percent": 10, "alerts": 2, "caught": {"tied": 1, "perfect": 2}})
        self.assertEqual(budgets[-1]["alerts"], 4)

    def test_patterns_reconcile_to_observed_misses(self):
        frame = pd.DataFrame({"margin": [10] * 5, "inbound_delay": [6, 2, 3, 6, None],
                              "outbound_delay": [0, -6, -3, -6, 0]})
        self.assertEqual(delay_patterns(frame).tolist(),
                         ["inbound", "outbound", "combined", "both_sufficient", "unavailable"])

    def test_standardization_removes_a_known_mix_difference(self):
        records = []
        for day in pd.date_range("2026-09-01", periods=28):
            for country, mix in [("BE", [(8, 24), (25, 4)]), ("FR", [(8, 4), (25, 24)])]:
                for margin, count in mix:
                    records.extend({"country": country, "day": day.date().isoformat(),
                                    "margin": margin, "hour": 8, "weekday": day.weekday(),
                                    "missed": int(margin == 8)} for _ in range(count))
        records.append({"country": "LU", "day": "2026-09-01", "margin": 8,
                        "hour": 8, "weekday": 1, "missed": 1})
        frame = pd.DataFrame(records)
        result = standardized_territories(frame, "country")
        belgium, france, luxembourg = result["groups"]
        self.assertGreater(belgium["missed"], france["missed"])
        self.assertEqual(belgium["adjusted"], .5)
        self.assertEqual(france["adjusted"], .5)
        self.assertEqual(belgium["interval"], [.5, .5])
        self.assertIsNone(luxembourg["adjusted"])
        self.assertEqual(result["matched"], len(frame) - 1)

    def test_error_slices_reconcile_to_the_fixed_policy(self):
        frame = pd.DataFrame({
            "day": ["2026-09-01"] * 4, "source": ["one", "one", "two", "two"],
            "station": ["a", "a", "b", "b"], "country": ["FR", "FR", "BE", "BE"],
            "hour": [8, 8, 15, 15], "weekday": [1] * 4, "margin": [10, 8, 6, 20],
            "inbound_delay": [7, 0, 4, 0], "outbound_delay": [0] * 4, "missed": [1, 0, 1, 0],
        })
        report = analyse_holdout(frame, {"reference": [.5, .6, .2, .1]}, "reference", .5, "regional")
        for rows in report["error_slices"].values():
            self.assertEqual(sum(row["alerts"] for row in rows), 2)
            self.assertEqual(sum(row["caught"] for row in rows), 1)
            self.assertEqual(sum(row["missed"] for row in rows), 2)
        self.assertEqual(sum(row["n"] for row in report["delay_patterns"]), 2)
