"""Validate the public snapshot and preserve the recent benchmark history."""
from __future__ import annotations

import gzip
import json
from pathlib import Path
import sys

from .sources import atomic_json, sha


def validate(folder: Path) -> dict:
    network=json.loads((folder/"network.json").read_text())
    model=json.loads((folder/"model.json").read_text())
    with gzip.open(folder/"timetable.json.gz","rt",encoding="utf-8") as f:
        graph=json.load(f)
    if graph["day"]!=network["date"] or graph["revision"]!=network["revision"]:
        raise ValueError("Scheduled graph and network are from different builds")
    if len(graph["edges"])!=network["edges"] or not network["edges"]:
        raise ValueError("Scheduled graph count does not match the network")
    if network["scope"].get("LU")!=100 or any(network["countries"].get(c,0)==0 for c in ("BE","DE","FR","LU")):
        raise ValueError("Public snapshot must contain scheduled service for all four countries")
    if model["benchmark"]["status"]!="evaluated" or not model["benchmark"]["scenarios"]:
        raise ValueError("Published model must have been evaluated")
    winner=next(x for x in model["benchmark"]["models"] if x["id"]==model["benchmark"]["champion"])
    runs_path=folder/"runs.json"
    runs=json.loads(runs_path.read_text()) if runs_path.exists() and runs_path.stat().st_size else []
    entry={"id":model["model_sha256"],"model":winner["name"],"evaluated_at":model["updated_at"],
           "test_period":model["benchmark"]["splits"]["test"],"test":winner["test"]}
    if not any(x["id"]==entry["id"] for x in runs):
        runs.append(entry)
    atomic_json(runs_path,runs[-52:])
    return {"schema":1,"producer":"mobilitylab","date":network["date"],"revision":network["revision"],
            "files":{name:sha(folder/name) for name in
                     ("network.json","geography.json","timetable.json.gz","model.json","runs.json")}}


if __name__=="__main__":
    root=Path(sys.argv[1])
    atomic_json(root/"release.json",validate(root))
