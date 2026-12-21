"""Evaluate German transfers using explicit DB Timetables revisions kept after each event."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .coverage import audit_coverage
from .evaluate import train
from .geography import Geography, normalize
from .observations import eda, observed_pairs, station_key, stats_by_day
from .sources import CACHE, atomic_json, download, sha

DATASET = "piebro/deutsche-bahn-data"
CATALOG = f"https://huggingface.co/api/datasets/{DATASET}/tree/main/"
DOWNLOAD = f"https://huggingface.co/datasets/{DATASET}/resolve/main/"
STATIONS_URL = "https://raw.githubusercontent.com/derf/Travel-Status-DE-IRIS/master/share/stations.json"
PLAN_FOLDER = "monthly_processed_data"
CHANGE_FOLDER = "monthly_processed_data_change"
TIMEZONE = "Europe/Berlin"
SOURCE = "Deutsche Bahn · mises à jour archivées"
PLAN_COLUMNS = [
    "id", "eva", "station_name", "train_number", "train_type", "train_line_ride_id",
    "train_line_station_num", "final_destination_station", "has_plan_record", "is_additional_stop",
    "arrival_planned_time", "departure_planned_time", "arrival_is_canceled", "departure_is_canceled",
]
CHANGE_COLUMNS = [
    "id", "eva", "snapshot_timestamp", "arrival_change_time", "departure_change_time",
]
EXTRACT_VERSION = 1
REPORT_VERSION = 4


def local_to_utc(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, errors="coerce").dt.tz_localize(
        TIMEZONE, ambiguous="NaT", nonexistent="NaT"
    ).dt.tz_convert("UTC")


def source_index(count: int = 8) -> list[dict]:
    def indexed(folder: str) -> dict:
        index = download(CATALOG + folder, CACHE / "db" / f"{folder}.json",
                         ttl=3600, max_bytes=2_000_000)
        files = {}
        for row in json.loads(index.read_text()):
            name = row["path"]
            match = re.fullmatch(r"data-(\d{4}-\d{2})\.parquet", Path(name).name)
            if match:
                files[match.group(1)] = {
                    "path": name, "size": int(row["size"]), "fingerprint": row["oid"],
                    "sha256": (row.get("lfs") or {}).get("oid"),
                }
        return files

    plans = indexed(PLAN_FOLDER)
    changes = indexed(CHANGE_FOLDER)
    months = sorted(plans.keys() & changes.keys())[-count:]
    if len(months) < 2:
        raise ValueError("Two archived monthly editions are required for chronological testing")
    return [{"month": month, "plan": plans[month], "change": changes[month]} for month in months]


def regional_stations(geo: Geography) -> tuple[dict, str]:
    path = download(STATIONS_URL, CACHE / "db" / "stations.json", ttl=86_400, max_bytes=5_000_000)
    stations = json.loads(path.read_text())
    stations = [station for station in stations
                if station.get("eva") and len(station.get("latlong") or []) == 2]
    assigned = geo.assign([float(station["latlong"][1]) for station in stations],
                          [float(station["latlong"][0]) for station in stations])
    result = {}
    for i, j in assigned.items():
        commune = geo.records[j]
        if commune["country"] != "DE":
            continue
        row = stations[i]
        eva = str(int(row["eva"]))
        result[eva] = {"label": row["name"], "commune": commune["name"]}
    if not result:
        raise ValueError("No German rail station intersects the project perimeter")
    return result, sha(path)


def download_edition(entry: dict, kind: str) -> Path:
    item = entry[kind]
    filename = f"{kind}-{entry['month']}-{item['fingerprint'][:12]}.parquet"
    path = CACHE / "db" / filename
    path = download(DOWNLOAD + item["path"], path, max_bytes=1_000_000_000)
    if path.stat().st_size != item["size"]:
        path.unlink()
        raise ValueError(f"Incomplete German {kind} edition {entry['month']}")
    if item["sha256"] and sha(path) != item["sha256"]:
        path.unlink()
        raise ValueError(f"Checksum mismatch for German {kind} edition {entry['month']}")
    return path


def filtered_rows(path: Path, columns: list[str], key: str, values: set[str]) -> pd.DataFrame:
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    wanted = pa.array(sorted(values), type=pa.string())
    reader = pq.ParquetFile(path)
    chunks = []
    for batch in reader.iter_batches(columns=columns, batch_size=160_000):
        field = batch.column(batch.schema.get_field_index(key))
        part = batch.filter(pc.is_in(field, value_set=wanted))
        if part.num_rows:
            chunks.append(part)
    if not chunks:
        return pd.DataFrame(columns=columns)
    return pa.Table.from_batches(chunks).to_pandas()


def train_origins(path: Path, rides: set[str]) -> dict:
    columns = ["train_line_ride_id", "train_line_station_num", "station_name"]
    frame = filtered_rows(path, columns, "train_line_ride_id", rides)
    frame = frame.dropna(subset=columns).sort_values("train_line_station_num")
    return frame.drop_duplicates("train_line_ride_id").set_index("train_line_ride_id")["station_name"].to_dict()


def last_event(changes: pd.DataFrame, event: str) -> pd.DataFrame:
    field = f"{event}_change_time"
    rows = changes.dropna(subset=[field, "snapshot_timestamp"])
    rows = rows.sort_values("snapshot_timestamp", kind="stable").drop_duplicates(["id", "eva"], keep="last")
    return rows[["id", "eva", field, "snapshot_timestamp"]].rename(
        columns={"snapshot_timestamp": f"{event}_reported_at"}
    )


def prepare_month(entry: dict, stations: dict, scope_hash: str, boundary_hash: str) -> pd.DataFrame:
    cache_key = json.dumps([EXTRACT_VERSION, entry, scope_hash, boundary_hash], sort_keys=True)
    identity = hashlib.sha256(cache_key.encode()).hexdigest()
    cached = CACHE / "db" / "extracts" / f"{entry['month']}-{identity[:18]}.parquet"
    if cached.exists():
        return pd.read_parquet(cached)
    plan_path = download_edition(entry, "plan")
    change_path = download_edition(entry, "change")
    eva = {alias for key in stations for alias in (key, key.zfill(8))}
    plan = filtered_rows(plan_path, PLAN_COLUMNS, "eva", eva)
    changes = filtered_rows(change_path, CHANGE_COLUMNS, "eva", eva)
    plan = plan.loc[plan["has_plan_record"].eq(True) & ~plan["is_additional_stop"].eq(True)].copy()
    rail_types = r"^(ICE|IC|EC|RE|RB|IRE|TGV|RJ|NJ|EN|S)(?:$|[ \-0-9])"
    plan = plan.loc[plan["train_type"].str.match(rail_types, na=False)].copy()
    plan["origin"] = plan["train_line_ride_id"].map(
        train_origins(plan_path, set(plan["train_line_ride_id"].dropna().unique()))
    )
    for event in ("arrival", "departure"):
        plan = plan.merge(last_event(changes, event), on=["id", "eva"], how="left", validate="many_to_one")
    cached.parent.mkdir(parents=True, exist_ok=True)
    temporary = cached.with_suffix(".tmp")
    plan.to_parquet(temporary, index=False)
    temporary.replace(cached)
    plan_path.unlink(missing_ok=True)
    change_path.unlink(missing_ok=True)
    print("Regional German edition", entry["month"], len(plan), "stops", flush=True)
    return plan


def usable_archive(stops: pd.DataFrame, stations: dict, months: set[str]) -> tuple[pd.DataFrame, dict, dict]:
    rows = stops.drop_duplicates(["id", "eva"]).copy()
    rows["place"] = rows["eva"].str.lstrip("0").map(stations)
    rows = rows.loc[rows["place"].notna()].copy()
    rows["station"] = rows["place"].map(lambda place: normalize(place["label"]))
    rows["country"] = "DE"
    rows["source"] = SOURCE
    rows["run"] = rows["train_line_ride_id"]
    rows["train"] = rows["train_number"].fillna(rows["id"])
    rows["destination"] = rows["final_destination_station"]
    for long, short in (("arrival", "arr"), ("departure", "dep")):
        planned = local_to_utc(rows[f"{long}_planned_time"])
        revised = local_to_utc(rows[f"{long}_change_time"])
        snapshot = local_to_utc(rows[f"{long}_reported_at"])
        not_cancelled = ~rows[f"{long}_is_canceled"].eq(True)
        rows[short] = planned.where(not_cancelled)
        # A scheduled time copied into a missing change field provides no evidence.
        eligible = not_cancelled & snapshot.ge(planned) & snapshot.ge(revised)
        rows[f"{short}_delay"] = (revised - planned).dt.total_seconds().where(eligible)
    planned = rows["arr"].combine_first(rows["dep"]).dt.tz_convert(TIMEZONE)
    rows["day"] = planned.dt.strftime("%Y-%m-%d")
    rows = rows.loc[rows["day"].str[:7].isin(months)].copy()
    cancellations = rows["arrival_is_canceled"].eq(True) | rows["departure_is_canceled"].eq(True)
    has_revision = rows["arr_delay"].notna() | rows["dep_delay"].notna()
    audit = {}
    stats_by_day(rows, has_revision, cancellations, audit)
    evidence = {"planned_stops": len(rows), "stops_with_post_event_revision": int(has_revision.sum()),
                "arrivals_eligible": int(rows["arr_delay"].notna().sum()),
                "departures_eligible": int(rows["dep_delay"].notna().sum()),
                "archived_stations": int(rows["station"].nunique())}
    return rows[["day", "source", "station", "country", "run", "train", "origin", "destination",
                 "arr", "dep", "arr_delay", "dep_delay"]], audit, evidence


def build(output: Path, previous: Path | None, rebuild: bool, month_count: int = 8) -> None:
    geo = Geography()
    entries = source_index(month_count)
    stations, station_hash = regional_stations(geo)
    scope_hash = hashlib.sha256(json.dumps(stations, sort_keys=True).encode()).hexdigest()
    fingerprint = hashlib.sha256(json.dumps(
        [EXTRACT_VERSION, REPORT_VERSION, entries, scope_hash, geo.version], sort_keys=True
    ).encode()).hexdigest()
    if previous and previous.exists():
        prior = json.loads(previous.read_text())
        previous_months = next((x.get("months", []) for x in prior["inputs"] if x["id"] == "db-timetables"), [])
        stale = bool(previous_months and entries[-1]["month"] < max(previous_months))
        unchanged = prior.get("source_fingerprint") == fingerprint
        if stale or (unchanged and not rebuild):
            print("Retain the evaluated German snapshot.", flush=True)
            atomic_json(output / "germany.json", prior)
            return

    parts = [prepare_month(entry, stations, scope_hash, geo.version) for entry in entries]
    months = {entry["month"] for entry in entries}
    observed, audit, evidence = usable_archive(pd.concat(parts, ignore_index=True), stations, months)
    candidates = observed_pairs(observed, keep_unlabelled=True)
    if candidates.empty:
        raise ValueError("No planned German transfers in the archive")
    coverage = audit_coverage(candidates)
    pairs = candidates.dropna(subset=["missed"]).copy()
    del candidates
    if pairs.empty:
        raise ValueError("No German transfer has both required post-event archived revisions")
    pairs["missed"] = pairs["missed"].astype("int8")
    evidence.update({"planned_pairs": coverage["planned"], "eligible_pairs": len(pairs),
                     "stations_in_catalog": len(stations), "tested_scope": "DE"})
    features = eda(observed, pairs, audit)
    artifact = CACHE / "german-model" / "champion.joblib"
    print("German archive evidence", evidence, flush=True)
    benchmark = train(pairs, artifact, protocol="germany")
    if benchmark.get("status") != "evaluated":
        raise ValueError("The German benchmark did not meet the minimum chronological evaluation requirements")
    inputs = [
        {"id": "db-timetables", "label": "Deutsche Bahn · archives Piet Brömmel",
         "url": f"https://huggingface.co/datasets/{DATASET}", "license": "CC BY 4.0",
         "months": [row["month"] for row in entries]},
        {"id": "stations-iris", "label": "Coordonnées des gares · Travel::Status::DE::IRIS",
         "url": "https://github.com/derf/Travel-Status-DE-IRIS/blob/master/share/stations.json"},
    ]
    station_labels = {normalize(row["label"]): row["label"] for row in stations.values()}
    for row in stations.values():
        station_labels.setdefault(station_key(row["label"]), row["label"])
    report = {
        "schema": 1, "updated_at": datetime.now(timezone.utc).isoformat(), "evidence_level": "post_event_archive",
        "source_fingerprint": fingerprint, "model_sha256": sha(artifact), "inputs": inputs,
        "eda": features, "coverage": coverage, "benchmark": benchmark, "evidence": evidence,
        "station_labels": station_labels,
    }
    atomic_json(artifact.parent / "provenance.json", {"sources": entries, "station_sha256": station_hash,
                                                    "geometry_sha256": geo.version,
                                                    "source_fingerprint": fingerprint,
                                                    "splits": benchmark["splits"]})
    atomic_json(output / "germany.json", report)
    print("German benchmark", benchmark["champion_name"], benchmark["splits"]["test"], flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("dist/data"))
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--months", type=int, default=8, choices=range(2, 13))
    args = parser.parse_args()
    build(args.out, args.previous, args.rebuild, args.months)


if __name__ == "__main__":
    main()
