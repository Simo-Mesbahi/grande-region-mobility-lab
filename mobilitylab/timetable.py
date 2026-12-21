"""Generate a dated, spatially scoped GTFS network for the browser planner."""
from __future__ import annotations

from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

import numpy as np
import pandas as pd

from .geography import Geography


def times(values: pd.Series) -> pd.Series:
    parts=values.str.extract(r"^(\d{1,2}):([0-5]\d):([0-5]\d)$").astype(float)
    return parts[0]*3600+parts[1]*60+parts[2]


def mode_for(route_type: str) -> str:
    try:
        n=int(route_type)
    except (TypeError, ValueError):
        return "autre"
    if n==2 or 100<=n<200 or 300<=n<400:
        return "train"
    if n==0 or 900<=n<1000:
        return "tram"
    if n in {3,11} or 200<=n<300 or 700<=n<900:
        return "bus"
    return "autre"


def active_services(calendar: pd.DataFrame, exceptions: pd.DataFrame, day) -> set[str]:
    d=day.strftime("%Y%m%d")
    weekday=("monday","tuesday","wednesday","thursday","friday","saturday","sunday")[day.weekday()]
    active=set()
    if not calendar.empty:
        enabled=calendar[weekday].eq("1") & calendar["start_date"].le(d) & calendar["end_date"].ge(d)
        active.update(calendar.loc[enabled,"service_id"])
    if not exceptions.empty:
        today=exceptions.loc[exceptions["date"].eq(d)]
        active.update(today.loc[today["exception_type"].eq("1"),"service_id"])
        active.difference_update(today.loc[today["exception_type"].eq("2"),"service_id"])
    return active


def read_network(feed: dict, geo: Geography, day) -> tuple[list,list,list]:
    with ZipFile(feed["file"]) as zip_file:
        files={PurePosixPath(n).name.lower():n for n in zip_file.namelist()}
        def read(name, columns=None):
            if name not in files:
                return pd.DataFrame()
            with zip_file.open(files[name]) as f:
                return pd.read_csv(f,dtype=str,usecols=None if columns is None else lambda c:c in columns)
        active=active_services(read("calendar.txt"),read("calendar_dates.txt"),day)
        stops=read("stops.txt", {"stop_id","stop_name","stop_lat","stop_lon"})
        if stops.empty:
            raise ValueError("Missing or empty stops.txt")
        boundary=tuple(np.array([g.bounds for g in geo.geometries]).reshape((-1,4)).T)
        lon=pd.to_numeric(stops["stop_lon"],errors="coerce")
        lat=pd.to_numeric(stops["stop_lat"],errors="coerce")
        stops=stops.loc[lon.between(boundary[0].min(),boundary[2].max()) &
                        lat.between(boundary[1].min(),boundary[3].max())].copy()
        stops["lon"]=lon.loc[stops.index]
        stops["lat"]=lat.loc[stops.index]
        stops=stops.reset_index(drop=True)
        assignment=geo.assign(stops["lon"].to_numpy(),stops["lat"].to_numpy())
        kept={}
        nodes=[]
        for i,j in sorted(assignment.items()):
            row=stops.iloc[i]
            if row.stop_id in kept:
                continue
            kept[row.stop_id]=len(nodes)
            nodes.append([str(row.stop_name),round(float(row.lon),5),round(float(row.lat),5),j])
        trips=read("trips.txt",{"route_id","service_id","trip_id","trip_headsign"})
        routes=read("routes.txt",{"route_id","route_short_name","route_long_name","route_type"})
        trips=trips.loc[trips["service_id"].isin(active)].drop_duplicates("trip_id")
        if not len(trips):
            return [],[],[]
        if len(kept)==0:
            return [],[],[]
        raw=[]
        read_columns={"trip_id","stop_id","arrival_time","departure_time","stop_sequence",
                      "pickup_type","drop_off_type"}
        with zip_file.open(files["stop_times.txt"]) as f:
            chunks=pd.read_csv(f,dtype=str,usecols=lambda c:c in read_columns,chunksize=175_000)
            for x in chunks:
                kept_x=x.loc[x["stop_id"].isin(kept) & x["trip_id"].isin(trips["trip_id"])]
                if not kept_x.empty:
                    raw.append(kept_x)
        if not raw:
            return [],[],[]
        calls=pd.concat(raw,ignore_index=True)
        calls["node"]=calls["stop_id"].map(kept)
        calls["seq"]=pd.to_numeric(calls["stop_sequence"],errors="coerce")
        calls=calls.dropna(subset=["seq"]).sort_values(["trip_id","seq"])
        calls["arrival"]=times(calls["arrival_time"])
        calls["departure"]=times(calls["departure_time"])
        calls["pickup"]=calls.get("pickup_type",pd.Series("",index=calls.index)).fillna("").isin(["","0"])
        calls["dropoff"]=calls.get("drop_off_type",pd.Series("",index=calls.index)).fillna("").isin(["","0"])
        by_trip=calls.groupby("trip_id",sort=False)
        calls["next_node"]=by_trip["node"].shift(-1)
        calls["next_arrival"]=by_trip["arrival"].shift(-1)
        calls["next_dropoff"]=by_trip["dropoff"].shift(-1)
        calls=calls.loc[calls["next_arrival"].ge(calls["departure"])
                        & calls["departure"].lt(108000)
                        & calls["node"].ne(calls["next_node"])]
        route_lookup=routes.drop_duplicates("route_id").set_index("route_id").fillna("").to_dict("index")
        trip_lookup=trips.set_index("trip_id").fillna("").to_dict("index")
        label_ids={}
        labels=[]
        trip_ids={}
        edges=[]
        for c in calls.itertuples(index=False):
            trip=trip_lookup[c.trip_id]
            route=route_lookup.get(trip["route_id"],{})
            text=route.get("route_short_name") or route.get("route_long_name") or "Service"
            mode=mode_for(route.get("route_type"))
            label=(str(text),mode,feed["label"],str(trip.get("trip_headsign","")))
            if label not in label_ids:
                label_ids[label]=len(labels)
                labels.append(list(label))
            if c.trip_id not in trip_ids:
                trip_ids[c.trip_id]=len(trip_ids)
            edges.append([int(c.departure),int(c.next_arrival),int(c.node),int(c.next_node),
                          trip_ids[c.trip_id],label_ids[label],int(bool(c.pickup)),int(bool(c.next_dropoff))])
        return nodes, labels, edges


def build_network(feeds: list[dict], geo: Geography, day, output: Path) -> dict:
    nodes=[]
    labels=[]
    edges=[]
    status=[]
    covered=set()
    trip_offset=0
    for feed in feeds:
        entry={key:feed[key] for key in ("id","label","country","source","license")}
        if "error" in feed:
            status.append({**entry,"status":"unavailable","error":feed["error"]})
            continue
        try:
            print("Reading",feed["id"],flush=True)
            local_nodes, local_labels, local_edges=read_network(feed,geo,day)
        except (KeyError,ValueError,OSError) as exc:
            status.append({**entry,"status":"invalid","error":str(exc)})
            continue
        touched={i for e in local_edges for i in e[2:4]}
        published=Counter(local_nodes[i][3] for i in touched)
        covered.update(published)
        for e in local_edges:
            e[2]+=len(nodes)
            e[3]+=len(nodes)
            e[4]+=trip_offset
            e[5]+=len(labels)
        if local_edges:
            trip_offset=1+max(e[4] for e in local_edges)
        nodes.extend(local_nodes)
        labels.extend(local_labels)
        edges.extend(local_edges)
        status.append({**entry,"status":"ready" if local_edges else "no_service","edges":len(local_edges),
                       "stops":len(touched),"communes":len(published),"sha256":feed["sha256"]})
    edges.sort(key=lambda e:(e[0],e[1],e[4]))
    identity={"date":day.isoformat(),"boundaries":geo.version,"feeds":status}
    revision=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    graph={"schema":1,"day":day.isoformat(),"revision":revision,"stops":nodes,"labels":labels,"edges":edges}
    output.parent.mkdir(parents=True,exist_ok=True)
    with gzip.open(output,"wt",encoding="utf-8",compresslevel=5) as f:
        json.dump(graph,f,ensure_ascii=False,separators=(",",":"))
    return {"schema":1,"date":day.isoformat(),"revision":revision,"feeds":status,"edges":len(edges),"stops":len(nodes),
            "countries":dict(Counter(geo.records[i]["country"] for i in covered)),
            "communes":[{**row,"service":i in covered} for i,row in enumerate(geo.records)],
            "scope":geo.counts,"boundary_sha256":geo.version}
