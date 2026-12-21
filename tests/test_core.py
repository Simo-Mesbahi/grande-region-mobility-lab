from datetime import date
import unittest

import pandas as pd

from mobilitylab.evaluate import split_temporal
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


if __name__=="__main__":
    unittest.main()
