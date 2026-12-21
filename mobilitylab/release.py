"""Validate the public snapshot and preserve the recent benchmark history."""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

from .sources import atomic_json, sha



def source_watermark(source: dict) -> str:
    return source.get("end") or max(source.get("months",[]),default="")


def promote(folder: Path, candidate_path: Path) -> None:
    candidate=json.loads(candidate_path.read_text())
    target=folder/"model.json"
    if candidate["benchmark"]["status"]!="evaluated":
        raise ValueError("Candidate model did not complete evaluation")
    reasons=[]
    if target.exists() and target.stat().st_size:
        incumbent=json.loads(target.read_text())
        incoming={row["id"]:row for row in candidate["inputs"]}
        for previous in incumbent["inputs"]:
            new=incoming.get(previous["id"],{})
            if source_watermark(new)<source_watermark(previous):
                reasons.append(f'{previous["id"]}: fin de période en recul')
            if new.get("files",0)<previous["files"] and (new.get("errors") or not new):
                reasons.append(f'{previous["id"]}: moins de fichiers exploitables après des erreurs')
    status={"evaluated_at":candidate["updated_at"],"candidate":candidate["model_sha256"],
            "decision":"retained_incumbent" if reasons else "promoted","reasons":reasons}
    if not reasons:
        atomic_json(target,candidate)
    atomic_json(folder/"training.json",status)
    print("Model publication decision:", status["decision"], "; ".join(reasons),flush=True)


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
    files=["network.json","geography.json","timetable.json.gz","model.json","runs.json"]
    if (folder/"training.json").exists():
        files.append("training.json")
    return {"schema":1,"producer":"mobilitylab","date":network["date"],"revision":network["revision"],
            "files":{name:sha(folder/name) for name in files}}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--candidate",type=Path)
    args=parser.parse_args()
    if args.candidate:
        promote(args.root,args.candidate)
    atomic_json(args.root/"release.json",validate(args.root))
