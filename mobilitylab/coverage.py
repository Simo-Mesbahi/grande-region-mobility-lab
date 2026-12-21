"""Audit the measurement coverage of first scheduled transfer candidates."""
from __future__ import annotations

import pandas as pd


def audit_coverage(candidates: pd.DataFrame) -> dict:
    evidence = pd.DataFrame({
        "station": candidates["station"],
        "source": candidates["source"],
        "month": candidates["day"].str[:7],
        "hour": candidates["hour"],
        "margin": pd.cut(candidates["margin"], [5, 8, 12, 18, 25, 40], right=False,
                         labels=["5–8", "8–12", "12–18", "18–25", "25–40"]),
        "labelled": candidates["missed"].notna(),
        "missed": candidates["missed"].eq(1),
    })
    missing_arrival = candidates["inbound_delay"].isna()
    missing_departure = candidates["outbound_delay"].isna()
    groups = {}
    for dimension in ("source", "month", "station", "margin", "hour"):
        table = evidence.groupby(dimension, observed=True).agg(
            planned=("labelled", "size"), labelled=("labelled", "sum"), missed=("missed", "sum")
        )
        if dimension == "station":
            table = table.sort_values("planned", ascending=False, kind="stable")
        groups[dimension] = [
            {"key": str(key), "planned": int(row.planned), "labelled": int(row.labelled), "missed": int(row.missed)}
            for key, row in table.iterrows()
        ]
    return {
        "planned": len(evidence),
        "labelled": int(evidence["labelled"].sum()),
        "missed": int(evidence["missed"].sum()),
        "missing": {
            "arrival": int((missing_arrival & ~missing_departure).sum()),
            "departure": int((~missing_arrival & missing_departure).sum()),
            "both": int((missing_arrival & missing_departure).sum()),
        },
        "groups": groups,
    }
