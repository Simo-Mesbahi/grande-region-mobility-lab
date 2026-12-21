"""Reconstruct passenger-transfer outcomes from observed train-stop records."""
from __future__ import annotations

from collections import Counter
import csv
import gzip

import numpy as np
import pandas as pd

from .geography import normalize
from .sources import CONFIG

FR_COLUMNS = (
    "date", "train", "categorie", "origine", "destination", "gare_uic", "gare",
    "arrivee_prevue", "depart_prevu", "retard_arrivee_s", "retard_depart_s",
    "passage_constate", "train_supprime", "arret_supprime"
)
BE_COLUMNS = (
    "datdep","train_no","ptcar_lg_nm_nl","relation_direction",
    "planned_date_arr","planned_date_dep","planned_time_arr","planned_time_dep",
    "real_date_arr","real_date_dep","real_time_arr","real_time_dep","delay_arr","delay_dep"
)
COUNTRIES = {"80":"DE","82":"LU","87":"FR","88":"BE"}
ALIASES = {"metz ville":"metz", "nancy ville":"nancy", "tgv lorraine":"lorraine tgv",
           "forbach fr":"forbach", "luxemburg":"luxembourg", "luxembourg gare":"luxembourg",
           "esch alzette":"esch sur alzette", "athus cfl":"athus",
           "arlen":"arlon", "trier hbf":"trier", "luetzebuerg":"luxembourg",
           "neufchateau belgique":"neufchateau", "libramont chevigny":"libramont"}
BE_PLACE = {normalize(v):"BE" for v in CONFIG["training_hubs_be"]}
BE_PLACE.update({k:"LU" for k in ("rodange","luxembourg","kleinbettingen")})
MIN_TRANSFER_S = 5 * 60
MAX_TRANSFER_S = 40 * 60


def station_key(name: str) -> str:
    name = normalize(name)
    return ALIASES.get(name,name)


def map_stations(values: pd.Series) -> pd.Series:
    return values.map({str(x):station_key(str(x)) for x in values.dropna().unique()})


def valid_hubs(geo) -> set[str]:
    return {station_key(v) for v in CONFIG["training_hubs_fr"] + CONFIG["training_hubs_be"]} | {
        station_key(row["name"]) for row in geo.records
    }


def stats_by_day(frame: pd.DataFrame, observed: pd.Series, cancelled: pd.Series,
                 target: dict) -> None:
    for day, ix in frame.groupby("day",sort=False).groups.items():
        counts = target.setdefault(str(day), Counter())
        counts.update({"records":len(ix),"observed":int(observed.loc[ix].sum()),
                       "cancelled":int(cancelled.loc[ix].sum())})


def fr_rows(files: list[dict], hubs: set[str]) -> tuple[pd.DataFrame,dict]:
    parts = []
    audit = {}
    for entry in files:
        reader = pd.read_csv(entry["file"],usecols=list(FR_COLUMNS),dtype=str,
                             chunksize=125_000,compression="gzip")
        for chunk in reader:
            stations = map_stations(chunk["gare"])
            # International passenger trains can have several GTFS categories.
            rail = chunk["categorie"].isin(
                ["regionalRail","highSpeedRail","interregionalRail","longDistance","nightRail","rail"]
            )
            keep = stations.isin(hubs) & rail
            x = chunk.loc[keep].rename(columns={"date":"day","origine":"origin","destination":"destination"})
            if x.empty:
                continue
            x["station"] = stations.loc[x.index]
            x["country"] = x["gare_uic"].str[:2].map(COUNTRIES).fillna("XX")
            flags = x["passage_constate"].eq("oui")
            cancelled = x["train_supprime"].eq("oui") | x["arret_supprime"].eq("oui")
            stats_by_day(x, flags & ~cancelled, cancelled, audit)
            x = x.loc[~cancelled].copy()
            x["arr"] = pd.to_datetime(x["arrivee_prevue"],utc=True,format="ISO8601",errors="coerce")
            x["dep"] = pd.to_datetime(x["depart_prevu"],utc=True,format="ISO8601",errors="coerce")
            x["arr_delay"] = pd.to_numeric(x["retard_arrivee_s"],errors="coerce").where(flags)
            x["dep_delay"] = pd.to_numeric(x["retard_depart_s"],errors="coerce").where(flags)
            x["source"] = "Train Nomade · SNCF"
            parts.append(x[["day","source","station","country","train","origin","destination","arr","dep","arr_delay","dep_delay"]])
    return (pd.concat(parts,ignore_index=True) if parts else pd.DataFrame(),audit)


def be_rows(files: list[dict], hubs: set[str]) -> tuple[pd.DataFrame,dict]:
    parts = []
    audit = {}
    for entry in files:
        with gzip.open(entry["file"],"rt",encoding="utf-8-sig",errors="strict") as f:
            heading = f.readline()
        dialect = csv.Sniffer().sniff(heading,delimiters=";,")
        normalized_cols = {col:normalize(col).replace(" ","_") for col in next(csv.reader([heading],dialect))}
        required = {key for key,value in normalized_cols.items() if value in BE_COLUMNS}
        if len(required) < len(BE_COLUMNS):
            raise ValueError(f"Infrabel source columns changed: {sorted(normalized_cols.values())}")
        for chunk in pd.read_csv(entry["file"],sep=dialect.delimiter,usecols=list(required),
                                 dtype=str,compression="gzip",encoding="utf-8-sig",chunksize=100_000):
            chunk = chunk.rename(columns=normalized_cols)
            stations = map_stations(chunk["ptcar_lg_nm_nl"])
            x = chunk.loc[stations.isin(hubs)].copy()
            if x.empty:
                continue
            x["station"] = stations.loc[x.index]
            x["country"] = x["station"].map(BE_PLACE).fillna("BE")
            x["day"] = pd.to_datetime(x["datdep"],format="mixed",dayfirst=False,errors="coerce").dt.strftime("%Y-%m-%d")
            x["train"] = x["train_no"]
            relation = x["relation_direction"].str.replace(r"^[^:]*:\s*","",regex=True)
            direction = relation.str.split(r"\s*(?:->|→)\s*",n=1,regex=True,expand=True)
            x["origin"] = direction[0]
            x["destination"] = direction[1] if direction.shape[1] > 1 else pd.NA
            for event in ("arr","dep"):
                scheduled = pd.to_datetime(x[f"planned_date_{event}"]+" "+x[f"planned_time_{event}"],
                                           format="mixed",errors="coerce")
                x[event] = scheduled.dt.tz_localize("Europe/Luxembourg",ambiguous="NaT",
                                                    nonexistent="NaT").dt.tz_convert("UTC")
                delay = pd.to_numeric(x[f"delay_{event}"],errors="coerce")
                recorded = x[f"real_time_{event}"].notna() & x[f"real_date_{event}"].notna()
                x[f"{event}_delay"] = delay.where(recorded)
            x["source"] = "Infrabel"
            observed = x["arr_delay"].notna() | x["dep_delay"].notna()
            stats_by_day(x, observed, pd.Series(False,index=x.index),audit)
            parts.append(x[["day","source","station","country","train","origin","destination","arr","dep","arr_delay","dep_delay"]])
    return (pd.concat(parts,ignore_index=True) if parts else pd.DataFrame(),audit)


def observed_pairs(stops: pd.DataFrame, *, choose_scheduled_first: bool = False,
                   keep_unlabelled: bool = False) -> pd.DataFrame:
    if stops.empty:
        return pd.DataFrame()
    data = stops.dropna(subset=["day"]).copy()
    data["arr_delay"] = data["arr_delay"].where(data["arr_delay"].between(-900,10800))
    data["dep_delay"] = data["dep_delay"].where(data["dep_delay"].between(-900,10800))
    data["run"] = data["run"].fillna(data["train"]) if "run" in data else data["train"]
    data = data.drop_duplicates(["day","source","station","run","arr","dep"])
    data["origin_key"] = map_stations(data["origin"]).fillna("")
    data["destination_key"] = map_stations(data["destination"]).fillna("")
    rows = []
    scheduled_first = choose_scheduled_first or keep_unlabelled
    arrival_columns = ["arr"] if keep_unlabelled else ["arr", "arr_delay"]
    departure_columns = ["dep"] if scheduled_first else ["dep", "dep_delay"]
    ordering = ["dep", "run"] if scheduled_first else "dep"
    for (day, source, station, country), group in data.groupby(["day","source","station","country"]):
        inbound = group.dropna(subset=arrival_columns)
        outbound = group.dropna(subset=departure_columns).sort_values(ordering)
        if inbound.empty or outbound.empty:
            continue
        station_identity = station_key(station) if scheduled_first else station
        deps = list(outbound.itertuples(index=False))
        dep_s = np.array([int(row.dep.timestamp()) for row in deps])
        for a in inbound.itertuples(index=False):
            arr_s = int(a.arr.timestamp())
            local = a.arr.tz_convert("Europe/Luxembourg")
            arrival_text = local.isoformat()
            incoming_known = pd.notna(a.arr_delay)
            left,right = np.searchsorted(dep_s,[arr_s+MIN_TRANSFER_S,arr_s+MAX_TRANSFER_S],side="left")
            # Evaluate the first usable scheduled departure for each distinct direction.
            used = set()
            for j in range(left,right):
                b = deps[j]
                direction = b.destination_key
                if b.run==a.run or not direction or direction in used or direction in {a.origin_key,station_identity}:
                    continue
                used.add(direction)
                outgoing_known = pd.notna(b.dep_delay)
                labelled = incoming_known and outgoing_known
                if not labelled and not keep_unlabelled:
                    continue
                actual_slack = (int(dep_s[j])-arr_s+float(b.dep_delay)-float(a.arr_delay)) if labelled else None
                end = np.searchsorted(dep_s,dep_s[j]+7200,side="right")
                alternate = next((int(dep_s[k]) for k in range(j+1,end)
                                  if deps[k].destination_key==direction
                                  and deps[k].run!=a.run and
                                  dep_s[k]>dep_s[j]),None)
                rows.append({"day":day,"source":source,"station":station,"country":country,
                             "origin":a.origin_key,"destination":direction,
                             "arr_train":a.train,"dep_train":b.train,"arrival":arrival_text,
                             "departure":b.dep.tz_convert("Europe/Luxembourg").isoformat(),
                             "hour":local.hour,"weekday":local.weekday(),
                             "margin":(dep_s[j]-arr_s)/60,"actual_margin":None if actual_slack is None else actual_slack/60,
                             "inbound_delay":float(a.arr_delay)/60 if incoming_known else None,
                             "outbound_delay":float(b.dep_delay)/60 if outgoing_known else None,
                             "fallback_minutes":None if alternate is None else int((alternate-dep_s[j])/60),
                             "missed":None if actual_slack is None else int(actual_slack<MIN_TRANSFER_S)})
    return pd.DataFrame(rows)


def eda(stops: pd.DataFrame, pairs: pd.DataFrame, audit: dict) -> dict:
    result = {"observed_events":len(stops),"paired":len(pairs),
              "daily":[],"stations":[],"hourly":[],"heatmap":[],"sources":[]}
    for day,stats in sorted(audit.items()):
        result["daily"].append({"date":day,**dict(stats)})
    if pairs.empty:
        return result
    result.update({
        "missed":int(pairs["missed"].sum()),"missed_rate":float(pairs["missed"].mean()),
        "median_margin":float(pairs["margin"].median()),
        "inbound_p90":float(pairs["inbound_delay"].quantile(.9)),
        "outbound_p90":float(pairs["outbound_delay"].quantile(.9)),
    })
    for station,x in pairs.groupby("station"):
        result["stations"].append({
            "station":station,"country":str(x["country"].mode().iloc[0]),
            "n":len(x),"missed":int(x["missed"].sum()),"p90_delay":round(float(x["inbound_delay"].quantile(.9)),2),
            "days":int(x["day"].nunique()),"rate":round(float(x["missed"].mean()),5)
        })
    result["stations"].sort(key=lambda row:(-row["n"],row["station"]))
    for h,x in pairs.groupby("hour"):
        result["hourly"].append({"hour":int(h),"n":len(x),"rate":round(float(x["missed"].mean()),5)})
    for (w,h),x in pairs.groupby(["weekday","hour"]):
        result["heatmap"].append([int(w),int(h),len(x),round(float(x["missed"].mean()),5)])
    for name,x in pairs.groupby("source"):
        result["sources"].append({"name":name,"n":len(x),"days":int(x["day"].nunique()),
                                  "start":x["day"].min(),"end":x["day"].max(),
                                  "missed":int(x["missed"].sum())})
    result["margin_bands"] = []
    for low,high in ((5,8),(8,12),(12,18),(18,25),(25,40)):
        x=pairs.loc[(pairs["margin"]>=low)&(pairs["margin"]<high)]
        if len(x):
            result["margin_bands"].append({"band":f"{low}–{high} min","n":len(x),
                                           "rate":round(float(x["missed"].mean()),5)})
    return result
