"""Chronological, calibrated benchmarks and a reproducible historical replay."""
from __future__ import annotations

import math
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (average_precision_score, brier_score_loss, log_loss,
                             precision_recall_curve, roc_auc_score)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler
from threadpoolctl import threadpool_limits

NUMERIC=["margin"]
CATEGORICAL=["station","country","source","origin","destination","hour","weekday"]
FEATURES=NUMERIC+CATEGORICAL
BANDS=np.array([5,8,12,18,25,41])
ALERT_FRACTION=.10


def split_temporal(data: pd.DataFrame) -> list[pd.DataFrame]:
    common_end=data.groupby("source")["day"].max().min()
    days=sorted(data.loc[data["day"]<=common_end,"day"].unique())
    if len(days)<20:
        raise ValueError(f"{len(days)} service days; need at least 20 for chronological evaluation")
    a,b,c=(int(len(days)*x) for x in (.60,.74,.85))
    parts=[data.loc[data["day"].isin(ix)].copy() for ix in
           (days[:a],days[a:b],days[b:c],sorted(data.loc[data["day"]>=days[c],"day"].unique()))]
    for part in parts:
        counts=part["missed"].value_counts()
        if min(counts.get(0,0),counts.get(1,0))<8:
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
    batches=rng.integers(0,len(per_day),size=(700,len(per_day)))
    deltas=per_day["sum"].to_numpy()[batches].sum(axis=1)/per_day["count"].to_numpy()[batches].sum(axis=1)
    return [float(v) for v in np.quantile(deltas,[.025,.975])]


def train(data: pd.DataFrame, artifact: Path) -> dict:
    learning,calibration,selection,test=split_temporal(data)
    one_hot=ColumnTransformer([("num",StandardScaler(),NUMERIC),
                               ("cat",OneHotEncoder(handle_unknown="ignore",min_frequency=6),CATEGORICAL)])
    ordinal=ColumnTransformer([("num","passthrough",NUMERIC),
                               ("cat",OrdinalEncoder(handle_unknown="use_encoded_value",unknown_value=-1,
                                                     max_categories=127),CATEGORICAL)])
    candidates={
        "reference":("Fréquences historiques",EmpiricalReference()),
        "logistic":("Régression logistique",make_pipeline(one_hot,LogisticRegression(C=.7,max_iter=400))),
        "gradient":("Gradient boosting histogramme",make_pipeline(
            ordinal,HistGradientBoostingClassifier(max_iter=150,max_leaf_nodes=18,min_samples_leaf=35,
                                                    learning_rate=.055,l2_regularization=2,random_state=42,
                                                    early_stopping=False))),
    }
    try:
        from lightgbm import LGBMClassifier
    except ImportError:
        pass
    else:
        candidates["lightgbm"]=("LightGBM",make_pipeline(
            ordinal,LGBMClassifier(n_estimators=180,num_leaves=19,learning_rate=.045,
                                   reg_lambda=2,min_child_samples=35,random_state=42,n_jobs=2,verbosity=-1)))
    results=[]
    predictions={}
    bundles={}
    with threadpool_limits(limits=2):
        for key,(name,model) in candidates.items():
            print("Fitting",name,len(learning),flush=True)
            model.fit(learning[FEATURES],learning["missed"])
            platt=None
            if key!="reference":
                platt=LogisticRegression(C=1.0)
                platt.fit(logit(model.predict_proba(calibration[FEATURES])[:,1]),calibration["missed"])
            def probabilities(part):
                raw=model.predict_proba(part[FEATURES])[:,1]
                return raw if platt is None else platt.predict_proba(logit(raw))[:,1]
            p_sel=probabilities(selection)
            p_test=probabilities(test)
            predictions[key]=p_test
            bundles[key]={"estimator":model,"calibration":platt,"features":FEATURES,"id":key}
            results.append({"id":key,"name":name,"selection":metrics(selection["missed"],p_sel),
                            "test":metrics(test["missed"],p_test),"curve":curve(test["missed"],p_test),
                            "calibration":reliability(test["missed"],p_test)})
    best=min(results,key=lambda m:(m["selection"]["brier"],-m["selection"]["ap"]))
    champion=best["id"]
    y_test=test["missed"]
    p=predictions[champion]
    reference=predictions["reference"]
    artifact.parent.mkdir(parents=True,exist_ok=True)
    joblib.dump(bundles[champion],artifact,compress=3)
    cohorts=[]
    for field in ("country","source","station"):
        for value, ix in test.reset_index(drop=True).groupby(field).groups.items():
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
    split={name:{"from":part["day"].min(),"to":part["day"].max(),"n":len(part),
                 "missed":int(part["missed"].sum()),"days":int(part["day"].nunique())}
           for name,part in zip(split_names,(learning,calibration,selection,test))}
    return {"status":"evaluated","champion":champion,"champion_name":best["name"],
            "models":results,"cohorts":cohorts,"splits":split,"scenarios":scenarios,
            "delta_brier_ci":block_interval(test,y_test,p,reference),
            "alert_budget":ALERT_FRACTION,"minimum_transfer_minutes":5}
