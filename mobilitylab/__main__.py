"""Generate reproducible public snapshots and a private model artifact."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.error import URLError

import pandas as pd

from .coverage import audit_coverage
from .evaluate import train
from .geography import Geography
from .observations import be_rows, eda, fr_rows, observed_pairs, valid_hubs
from .sources import CACHE, atomic_json, fetch_belgium, fetch_feeds, fetch_index, sha
from .timetable import build_network


def model_run(output: Path, geo: Geography, days: int, months: int) -> None:
    fr, fr_errors=fetch_index(days)
    try:
        be, be_errors=fetch_belgium(months)
    except (OSError,URLError,ValueError) as err:
        be,be_errors=[],[{"error":str(err)}]
    allowed=valid_hubs(geo)
    print("Normalize",len(fr),"Train Nomade files and",len(be),"Infrabel files",flush=True)
    part_fr, audit_fr=fr_rows(fr,allowed)
    part_be, audit_be=be_rows(be,allowed)
    audit={}
    for source in (audit_fr,audit_be):
        for day,counts in source.items():
            audit.setdefault(day,Counter()).update(counts)
    observed=pd.concat([part_fr,part_be],ignore_index=True)
    candidates=observed_pairs(observed,keep_unlabelled=True)
    if candidates.empty:
        raise ValueError("No planned train transfers in the downloaded inputs")
    coverage=audit_coverage(candidates)
    pairs=candidates.dropna(subset=["missed"]).copy()
    del candidates
    if pairs.empty:
        raise ValueError("No verifiable train transfers in the downloaded inputs")
    pairs["missed"]=pairs["missed"].astype("int8")
    features=eda(observed,pairs,audit)
    artifact=CACHE/"models"/"champion.joblib"
    print("Training on",len(pairs),"reconstructed transfer candidates",flush=True)
    benchmark=train(pairs,artifact)
    version=sha(artifact)
    payload={
        "schema":1,"updated_at":datetime.now(timezone.utc).isoformat(),
        "eda":features,"coverage":coverage,"benchmark":benchmark,"model_sha256":version,
        "inputs":[
            {"id":"train-nomade","label":"Train Nomade d’après SNCF Voyageurs",
             "url":"https://www.data.gouv.fr/datasets/retards-observes-des-trains-sncf-train-par-train-et-arret-par-arret",
             "license":"ODbL 1.0","files":len(fr),"raw_rows":sum(x["lignes"] for x in fr),
             "start":fr[0]["date"] if fr else None,"end":fr[-1]["date"] if fr else None,
             "errors":fr_errors},
            {"id":"infrabel","label":"Infrabel — ponctualité brute",
             "url":"https://opendata.infrabel.be/explore/dataset/stiptheid-gegevens-maandelijksebestanden/",
             "license":"Licence du producteur","files":len(be),"months":[row["month"] for row in be],
             "errors":be_errors},
        ]
    }
    atomic_json(output/"model.json",payload)
    atomic_json(CACHE/"models"/"provenance.json",{"model_sha256":version,"fr":[{k:v for k,v in x.items() if k!="file"} for x in fr],
                                                "be":[{k:v for k,v in x.items() if k!="file"} for x in be],
                                                "splits":benchmark["splits"]})
    print("Champion",benchmark["champion_name"],"with",features["missed"],"missed transfers",flush=True)


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=["network","model","all"])
    parser.add_argument("--out",type=Path,default=Path("dist/data"))
    parser.add_argument("--service-date",type=date.fromisoformat,
                        default=datetime.now(ZoneInfo("Europe/Luxembourg")).date())
    parser.add_argument("--days",type=int,default=120)
    parser.add_argument("--months",type=int,default=8)
    args=parser.parse_args()
    if not 1<=args.days<=180 or not 1<=args.months<=12:
        parser.error("Use 1–180 daily SNCF files and 1–12 Infrabel editions")
    geo=Geography()
    if args.stage in {"network","all"}:
        feeds=fetch_feeds()
        args.out.mkdir(parents=True,exist_ok=True)
        graph=build_network(feeds,geo,args.service_date,args.out/"timetable.json.gz")
        if not graph["edges"]:
            raise ValueError("No service in the requested date and territory")
        atomic_json(args.out/"geography.json",geo.map_payload())
        atomic_json(args.out/"network.json",graph)
        print("Scheduled connections",graph["edges"],"served communes",graph["countries"],flush=True)
    if args.stage in {"model","all"}:
        model_run(args.out,geo,args.days,args.months)


if __name__=="__main__":
    main()
