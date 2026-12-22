"""Chronological, calibrated benchmarks and a reproducible historical replay."""
from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (average_precision_score, brier_score_loss, log_loss,
                             precision_recall_curve, roc_auc_score)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler
from threadpoolctl import threadpool_limits

from .diagnostics import analyse_holdout

NUMERIC=["margin"]
CATEGORICAL=["station","country","source","origin","destination","hour","weekday"]
FEATURES=NUMERIC+CATEGORICAL
BANDS=np.array([5,8,12,18,25,41])
ALERT_FRACTION=.10
MIN_STATION_SUPPORT = 500


def has_both_outcomes(part: pd.DataFrame) -> bool:
    counts = part["missed"].value_counts()
    return min(counts.get(0, 0), counts.get(1, 0)) >= 8


def calendar_window(data: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    return data.loc[data["day"].ge(start.isoformat()) & data["day"].lt(end.isoformat())].copy()


def split_temporal(data: pd.DataFrame, protocol: str = "regional") -> list[pd.DataFrame]:
    common_end=data.groupby("source")["day"].max().min()
    days=sorted(data.loc[data["day"]<=common_end,"day"].unique())
    if len(days)<20:
        raise ValueError(f"{len(days)} service days; need at least 20 for chronological evaluation")
    last = date.fromisoformat(data["day"].max())
    common = date.fromisoformat(common_end)
    test_start = min(last-timedelta(days=27), common-timedelta(days=9))
    selection_start = test_start-timedelta(days=14 if protocol == "germany" else 6)
    calibration_start = selection_start-timedelta(days=14 if protocol == "germany" else 9)
    expanded = [
        data.loc[data["day"].lt(calibration_start.isoformat())].copy(),
        calendar_window(data, calibration_start, selection_start),
        calendar_window(data, selection_start, test_start),
        data.loc[data["day"].ge(test_start.isoformat())].copy(),
    ]
    if (expanded[0]["day"].nunique() >= 30 and expanded[-1]["day"].nunique() >= 20
            and all(has_both_outcomes(part) for part in expanded)):
        return expanded
    a,b,c=(int(len(days)*x) for x in (.60,.74,.85))
    parts=[data.loc[data["day"].isin(ix)].copy() for ix in
           (days[:a],days[a:b],days[b:c],sorted(data.loc[data["day"]>=days[c],"day"].unique()))]
    for part in parts:
        if not has_both_outcomes(part):
            raise ValueError("A chronological split lacks both outcome classes")
    return parts


class EmpiricalReference:
    def fit(self, x, y):
        bands=np.digitize(x["margin"],BANDS[1:-1])
        tmp=pd.DataFrame({"band":bands,"outcome":np.asarray(y),"station":x["station"].to_numpy()})
        self.mean_=float(np.mean(y))
        national=tmp.groupby("band")["outcome"].agg(["sum","count"])
        self.bands_=((national["sum"]+25*self.mean_)/(national["count"]+25)).to_dict()
        self.stations_=tmp.groupby(["station","band"])["outcome"].agg(["sum","count"]).to_dict("index")
        return self

    def predict_proba(self,x):
        p=[]
        for station,band in zip(x["station"],np.digitize(x["margin"],BANDS[1:-1])):
            prior=self.bands_.get(band,self.mean_)
            sample=self.stations_.get((station,band))
            p.append(prior if sample is None else (sample["sum"]+50*prior)/(sample["count"]+50))
        return np.column_stack((1-np.asarray(p),p))


class ContextFrequency:
    """Estimate a transferable risk from timetable context without station identity."""

    @staticmethod
    def keys(x):
        return pd.DataFrame({"country": x["country"], "source": x["source"],
                             "band": np.digitize(x["margin"], BANDS[1:-1]),
                             "period": x["hour"].astype(int)//4, "weekend": x["weekday"].astype(int).ge(5)})

    def fit(self, x, y):
        frame = self.keys(x)
        frame["outcome"] = np.asarray(y)
        self.mean = float(np.mean(y))
        margin = frame.groupby("band")["outcome"].agg(["sum", "count"])
        self.bands = {band: (row["sum"]+50*self.mean)/(row["count"]+50) for band, row in margin.iterrows()}
        context = ["country", "source", "band"]
        self.service = {}
        for key, group in frame.groupby(context)["outcome"]:
            self.service[key] = (float(group.sum())+120*self.bands[key[2]])/(len(group)+120)
        self.timeline = {}
        for key, group in frame.groupby(context+["period", "weekend"])["outcome"]:
            self.timeline[key] = (float(group.sum())+250*self.service[key[:3]])/(len(group)+250)
        return self

    def predict_proba(self, x):
        p = np.array([self.timeline.get(key, self.service.get(key[:3], self.bands.get(key[2], self.mean)))
                      for key in self.keys(x).itertuples(index=False, name=None)])
        return np.column_stack((1-p,p))


def logit(p):
    p=np.clip(p,1e-6,1-1e-6)
    return np.log(p/(1-p)).reshape(-1,1)


def metrics(y, p) -> dict:
    y=np.asarray(y,dtype=int)
    p=np.asarray(p,dtype=float)
    k=max(1,math.ceil(ALERT_FRACTION*len(y)))
    alerts=np.argsort(-p,kind="stable")[:k]
    found=int(y[alerts].sum())
    both=len(np.unique(y))==2
    return {"n":len(y),"missed":int(y.sum()),"brier":float(brier_score_loss(y,p)),
            "log_loss":float(log_loss(y,p,labels=[0,1])),
            "ap":float(average_precision_score(y,p)) if both else None,
            "roc_auc":float(roc_auc_score(y,p)) if both else None,
            "recall_at_budget":found/int(y.sum()) if y.sum() else None,
            "precision_at_budget":found/k,"alerts":k,"caught":found}


def curve(y,p):
    prec,rec,_=precision_recall_curve(y,p)
    take=np.unique(np.linspace(0,len(rec)-1,min(46,len(rec)),dtype=int))
    return [[round(float(rec[i]),5),round(float(prec[i]),5)] for i in take]


def reliability(y,p):
    result=[]
    for i in range(10):
        keep=np.minimum((p*10).astype(int),9)==i
        n=int(keep.sum())
        if n:
            result.append({"predicted":float(p[keep].mean()),"observed":float(np.asarray(y)[keep].mean()),"n":n})
    return result


def block_interval(test,y,p,reference):
    diff=(np.asarray(y)-reference)**2-(np.asarray(y)-p)**2
    per_day=pd.DataFrame({"day":test["day"].to_numpy(),"diff":diff}).groupby("day")["diff"].agg(["sum","count"])
    if len(per_day)<4:
        return None
    rng=np.random.default_rng(42)
    width = 7 if len(per_day) >= 21 else 1
    blocks = rng.integers(0, len(per_day)-width+1, size=(1000, math.ceil(len(per_day)/width)))
    batches = (blocks[:, :, None] + np.arange(width)).reshape(1000, -1)[:, :len(per_day)]
    deltas=per_day["sum"].to_numpy()[batches].sum(axis=1)/per_day["count"].to_numpy()[batches].sum(axis=1)
    return [float(v) for v in np.quantile(deltas,[.025,.975])]


def candidates(training_rows: int) -> dict:
    from catboost import CatBoostClassifier
    from xgboost import XGBClassifier

    one_hot=ColumnTransformer([("num",StandardScaler(),NUMERIC),
                               ("cat",OneHotEncoder(handle_unknown="ignore",min_frequency=6),CATEGORICAL)])

    def ordinal():
        return ColumnTransformer([("num", "passthrough", NUMERIC),
            ("cat", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1,
                                   max_categories=127), CATEGORICAL)])

    models={
        "reference":("Fréquences historiques",EmpiricalReference(),{}),
        "logistic":("Régression logistique",make_pipeline(one_hot,LogisticRegression(C=.7,max_iter=350)),{}),
        "gradient":("Gradient boosting histogramme",make_pipeline(
            ordinal(),HistGradientBoostingClassifier(max_iter=150,max_leaf_nodes=18,min_samples_leaf=35,
                                                    learning_rate=.055,l2_regularization=2,random_state=42,
                                                    early_stopping=False)),{}),
    }
    try:
        from lightgbm import LGBMClassifier
    except ImportError:
        pass
    else:
        models["lightgbm"]=("LightGBM",make_pipeline(
            ordinal(),LGBMClassifier(n_estimators=180,num_leaves=19,learning_rate=.045,
                                     reg_lambda=2,min_child_samples=35,random_state=42,n_jobs=2,verbosity=-1)),{})
        models["lightgbm_native"]=("LightGBM catégoriel",make_pipeline(
            ordinal(), LGBMClassifier(n_estimators=260, num_leaves=31, learning_rate=.045,
                                      reg_lambda=4, min_child_samples=55, cat_smooth=18,
                                      random_state=42, n_jobs=2, verbosity=-1)),
            {"lgbmclassifier__categorical_feature": list(range(len(NUMERIC), len(FEATURES)))})
    models.update({
        "catboost": ("CatBoost", CatBoostClassifier(
            iterations=220, depth=7, learning_rate=.055, l2_leaf_reg=6, max_ctr_complexity=1,
            cat_features=CATEGORICAL, has_time=True, thread_count=2, random_seed=42,
            allow_writing_files=False, verbose=False), {}),
        "xgboost": ("XGBoost (hist)", make_pipeline(ordinal(), XGBClassifier(
            tree_method="hist", n_estimators=260, max_depth=6, learning_rate=.045,
            min_child_weight=20, subsample=.85, colsample_bytree=.9, reg_lambda=5,
            random_state=42, n_jobs=2, eval_metric="logloss")), {}),
        "random_forest": ("Forêt aléatoire", make_pipeline(ordinal(), RandomForestClassifier(
            n_estimators=128, max_depth=16, min_samples_leaf=35, max_features=.8,
            max_samples=min(90_000, training_rows), random_state=42, n_jobs=2)), {}),
    })
    return models


def station_panel(learning, quantiles):
    counts = learning.groupby(["country", "station"]).size().rename("cases").reset_index()
    selected = []
    for country, group in counts.loc[counts["cases"].ge(50)].groupby("country"):
        order = group.sort_values(["cases", "station"])
        slots = sorted({int((len(order)-1)*quantile) for quantile in quantiles})
        for slot in slots:
            row = order.iloc[slot]
            selected.append({"country": country, "station": row["station"], "prior_cases": int(row["cases"])})
    return selected


def fit_cold_start(learning, calibration):
    validation_stations = {row["station"] for row in station_panel(learning, (.33, .67))}
    other_stations = learning.loc[~learning["station"].isin(validation_stations)]
    assessment = calibration.loc[calibration["station"].isin(validation_stations)]
    choice = "reference"
    validation = None
    if len(assessment) >= 500 and has_both_outcomes(other_stations) and has_both_outcomes(assessment):
        y = assessment["missed"]
        reference = EmpiricalReference().fit(other_stations[FEATURES], other_stations["missed"])
        context = ContextFrequency().fit(other_stations[FEATURES], other_stations["missed"])
        p_reference = reference.predict_proba(assessment[FEATURES])[:, 1]
        p_context = context.predict_proba(assessment[FEATURES])[:, 1]
        bounds = block_interval(assessment, y, p_context, p_reference)
        if bounds is not None and bounds[0] > 0:
            choice = "context"
        validation = {"n": len(y), "stations": sorted(validation_stations),
                      "reference_brier": float(brier_score_loss(y,p_reference)),
                      "context_brier": float(brier_score_loss(y,p_context))}
    estimator = ContextFrequency() if choice == "context" else EmpiricalReference()
    estimator.fit(learning[FEATURES], learning["missed"])
    return {"id": choice, "minimum_support": MIN_STATION_SUPPORT, "validation": validation,
            "supported_stations": set(learning["station"].value_counts().loc[lambda n: n>=MIN_STATION_SUPPORT].index),
            "estimator": estimator}


def fit_candidate(key, specification, learning, calibration, cold_start=None):
    _, estimator, options = specification
    if key == "catboost" and not learning["day"].is_monotonic_increasing:
        learning = learning.sort_values("day", kind="stable")
    estimator.fit(learning[FEATURES], learning["missed"], **options)
    fitted = {"estimator": estimator, "calibration": None, "features": FEATURES, "id": key}
    if key != "reference":
        raw = estimator.predict_proba(calibration[FEATURES])[:, 1]
        fitted["calibration"] = LogisticRegression(C=1.0).fit(logit(raw), calibration["missed"])
        fitted["cold_start"] = cold_start
    return fitted


def probabilities(bundle, data):
    raw = bundle["estimator"].predict_proba(data[bundle["features"]])[:, 1]
    platt = bundle["calibration"]
    result = raw if platt is None else platt.predict_proba(logit(raw))[:, 1]
    policy = bundle.get("cold_start")
    if policy:
        unknown = ~data["station"].isin(policy["supported_stations"])
        if unknown.any():
            result[unknown.to_numpy()] = policy["estimator"].predict_proba(data.loc[unknown,bundle["features"]])[:, 1]
    return result


def part_stats(part):
    return {"from": part["day"].min(), "to": part["day"].max(), "n": len(part),
            "missed": int(part["missed"].sum()), "days": int(part["day"].nunique()),
            "sources": {str(key): int(count) for key, count in part["source"].value_counts().items()}}


def temporal_windows(prefix: pd.DataFrame, count: int = 5):
    """Use disjoint retrospective blocks with strictly earlier fit and calibration windows."""
    if prefix.empty:
        return
    end = date.fromisoformat(prefix["day"].max()) + timedelta(days=1)
    for offset in reversed(range(count)):
        stop = end - timedelta(days=28*offset)
        start = stop - timedelta(days=28)
        calibration_start = start - timedelta(days=14)
        training = prefix.loc[prefix["day"].lt(calibration_start.isoformat())].copy()
        calibration = calendar_window(prefix, calibration_start, start)
        evaluation = calendar_window(prefix, start, stop)
        if (training["day"].nunique() >= 28 and calibration["day"].nunique() >= 8
                and evaluation["day"].nunique() >= 14
                and all(has_both_outcomes(part) for part in (training, calibration, evaluation))):
            yield training, calibration, evaluation


def compare_refit(champion, training, calibration, evaluation):
    if len(training) > 250_000:
        training = training.sample(n=250_000, random_state=42).sort_index()
    specifications = candidates(len(training))
    baseline = fit_candidate("reference", specifications["reference"], training, calibration)
    fitted = baseline
    policy = None
    if champion != "reference":
        policy = fit_cold_start(training, calibration)
        fitted = fit_candidate(champion, specifications[champion], training, calibration, policy)
    return {"train": part_stats(training), "calibration": part_stats(calibration),
            "evaluation": part_stats(evaluation),
            "model": metrics(evaluation["missed"], probabilities(fitted, evaluation)),
            "reference": metrics(evaluation["missed"], probabilities(baseline, evaluation)),
            "cold_start": policy["id"] if policy else None}


def rolling_evaluation(champion, prefix):
    windows = []
    for training, calibration, evaluation in temporal_windows(prefix):
        print("Walk-forward", evaluation["day"].min(), evaluation["day"].max(), len(evaluation), flush=True)
        windows.append(compare_refit(champion, training, calibration, evaluation))
    return windows


def station_generalization(champion, learning, calibration, test):
    chosen = station_panel(learning, (.25, .5, .75))
    stations = {row["station"] for row in chosen}
    unseen = test.loc[test["station"].isin(stations)].copy()
    learning = learning.loc[~learning["station"].isin(stations)].copy()
    calibration = calibration.loc[~calibration["station"].isin(stations)].copy()
    if not all(has_both_outcomes(part) for part in (learning, calibration, unseen)):
        return None
    results = compare_refit(champion, learning, calibration, unseen)
    tested = set(unseen["station"])
    results["stations"] = [station for station in chosen if station["station"] in tested]
    return results


def fixed_threshold(selection, evaluation, outcomes):
    threshold = float(np.quantile(selection, 1-ALERT_FRACTION, method="higher"))
    alerted = np.asarray(evaluation, dtype=float) >= threshold
    alerts = int(alerted.sum())
    y = np.asarray(outcomes, dtype=int)
    caught = int(y[alerted].sum())
    return {"threshold": threshold, "alerts": alerts, "alert_rate": alerts/len(y), "caught": caught,
            "recall": caught/int(y.sum()) if y.sum() else None, "precision": caught/alerts if alerts else None}


def train(data: pd.DataFrame, artifact: Path, protocol: str = "regional") -> dict:
    learning,calibration,selection,test=split_temporal(data, protocol)
    results=[]
    predictions={}
    bundles={}
    selection_probabilities={}
    with threadpool_limits(limits=2):
        policy=fit_cold_start(learning, calibration)
        for key,specification in candidates(len(learning)).items():
            print("Fitting",specification[0],len(learning),flush=True)
            bundles[key]=fit_candidate(key,specification,learning,calibration,policy)
            p_sel=probabilities(bundles[key],selection)
            selection_probabilities[key]=p_sel
            results.append({"id":key,"name":specification[0],"selection":metrics(selection["missed"],p_sel)})
        best=min(results,key=lambda m:(m["selection"]["brier"],-m["selection"]["ap"]))
        champion=best["id"]
        for candidate in results:
            key=candidate["id"]
            p_test=probabilities(bundles[key], test)
            predictions[key]=p_test
            candidate.update({"test":metrics(test["missed"],p_test),"curve":curve(test["missed"],p_test),
                              "calibration":reliability(test["missed"],p_test)})
        prefix=data.loc[data["day"].lt(test["day"].min())]
        windows=rolling_evaluation(champion, prefix)
        held_out=station_generalization(champion, learning, calibration, test)
    y_test=test["missed"]
    p=predictions[champion]
    reference=predictions["reference"]
    if "lightgbm_native" in predictions:
        incumbent = next(candidate for candidate in results if candidate["id"] == "lightgbm_native")
        for candidate in results:
            if candidate is incumbent:
                continue
            candidate["lightgbm_comparison"] = {
                "brier_gain": incumbent["test"]["brier"] - candidate["test"]["brier"],
                "interval": block_interval(test, y_test, predictions[candidate["id"]], predictions["lightgbm_native"]),
            }
    artifact.parent.mkdir(parents=True,exist_ok=True)
    joblib.dump(bundles[champion],artifact,compress=3)
    cohorts=[]
    test_cohorts=test.reset_index(drop=True).copy()
    training_support=test_cohorts["station"].map(learning["station"].value_counts()).fillna(0)
    test_cohorts["support"]=np.select([training_support.eq(0),training_support.lt(MIN_STATION_SUPPORT)],
                                      ["unseen", "rare"],default="established")
    for field in ("country","source","station","support"):
        for value, ix in test_cohorts.groupby(field).groups.items():
            mask=np.asarray(ix,dtype=int)
            cohorts.append({"dimension":field,"name":str(value),
                            **metrics(y_test.iloc[mask],p[mask]),
                            "reference_brier":metrics(y_test.iloc[mask],reference[mask])["brier"]})
    cohorts.sort(key=lambda r:(r["dimension"],-r["n"]))
    sample=test.reset_index(drop=True).copy()
    sample["probability"]=p
    sample["reference_probability"]=reference
    chosen=[]
    for _,group in sample.groupby(["station","missed"]):
        ranked=group.sort_values("probability")
        pos=sorted({0,len(ranked)//2,len(ranked)-1})
        chosen.extend(ranked.iloc[pos].to_dict("records"))
    case_keys=("day","source","station","country","origin","destination","arr_train","dep_train",
               "arrival","departure","margin","actual_margin","inbound_delay","outbound_delay",
               "fallback_minutes","missed","probability","reference_probability")
    scenarios=[{k:(None if pd.isna(row[k]) else row[k]) for k in case_keys}
               for row in sorted(chosen,key=lambda r:(r["station"],r["day"]))[:180]]
    split_names=["train","calibration","selection","test"]
    split={name:part_stats(part) for name,part in zip(split_names,(learning,calibration,selection,test))}
    robustness={"windows": windows, "held_out_stations": held_out,
                "bootstrap_days": 7 if test["day"].nunique() >= 21 else 1,
                "cold_start": {key:policy[key] for key in ("id", "minimum_support", "validation")} if champion!="reference" else None,
                "fixed_thresholds": {
                    key:fixed_threshold(selection_probabilities[key], predictions[key], y_test)
                    for key in predictions
                }}
    diagnostics = analyse_holdout(test, predictions, champion, robustness["fixed_thresholds"][champion]["threshold"], protocol)
    return {"status":"evaluated","champion":champion,"champion_name":best["name"],
            "models":results,"cohorts":cohorts,"splits":split,"scenarios":scenarios,
            "delta_brier_ci":block_interval(test,y_test,p,reference),
            "robustness":robustness,"diagnostics":diagnostics,
            "alert_budget":ALERT_FRACTION,"minimum_transfer_minutes":5}
