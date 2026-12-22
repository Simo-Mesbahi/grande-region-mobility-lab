"""Out-of-time alert trade-offs, error attribution and geographic comparisons."""
from __future__ import annotations

import numpy as np
import pandas as pd


ALERT_BUDGETS = (1, 2, 5, 10, 15, 20, 30)
MINIMUM_AREA_CASES = 500
MINIMUM_PROFILE_CASES = 15
BOOTSTRAP_DRAWS = 1000


def alert_budgets(outcomes, predictions):
    observed = np.asarray(outcomes, dtype=np.int64)
    if not len(observed):
        return []
    budgets = [{"percent": percent, "alerts": (len(observed) * percent + 99) // 100, "caught": {}}
               for percent in ALERT_BUDGETS]
    for model, probabilities in predictions.items():
        # Match the existing benchmark tie rule and reuse one ranking across budgets.
        order = np.argsort(-np.asarray(probabilities), kind="stable")
        caught = observed[order].cumsum()
        for budget in budgets:
            budget["caught"][model] = int(caught[budget["alerts"] - 1])
    return budgets


def delay_patterns(frame, minimum_minutes=5):
    margin = frame["margin"].to_numpy(dtype=float)
    inbound = frame["inbound_delay"].to_numpy(dtype=float)
    outbound = frame["outbound_delay"].to_numpy(dtype=float)
    known = np.isfinite(margin) & np.isfinite(inbound) & np.isfinite(outbound)
    late_arrival = (margin - inbound) < minimum_minutes
    early_departure = (margin + outbound) < minimum_minutes
    return np.select(
        [~known, late_arrival & early_departure, late_arrival, early_departure],
        ["unavailable", "both_sufficient", "inbound", "outbound"],
        default="combined",
    )


def summarize_groups(frame, field):
    grouped = frame.groupby(field, observed=True, dropna=False).agg(
        n=("missed", "size"), missed=("missed", "sum"), alerts=("alert", "sum"),
        caught=("caught", "sum"), risk=("probability", "mean"),
    ).reset_index(names="name")
    return grouped.to_dict("records")


def sampled_days(days):
    width = 7 if len(days) >= 21 else 1
    random = np.random.default_rng(42)
    blocks = random.integers(0, len(days) - width + 1,
                             size=(BOOTSTRAP_DRAWS, int(np.ceil(len(days) / width))))
    draws = (blocks[:, :, None] + np.arange(width)).reshape(BOOTSTRAP_DRAWS, -1)[:, :len(days)]
    return width, draws


def standardized_territories(frame, dimension):
    """Direct standardization against one pooled profile on shared support."""
    counts = frame.groupby(dimension, observed=True)["missed"].agg(["size", "sum"])
    result = {
        "dimension": dimension,
        "n": len(frame),
        "minimum_area_cases": MINIMUM_AREA_CASES,
        "minimum_profile_cases": MINIMUM_PROFILE_CASES,
        "matched": 0,
        "profiles": 0,
        "block_days": None,
        "groups": [{"name": str(name), "n": int(row["size"]), "missed": int(row["sum"]),
                    "matched": 0, "matched_missed": 0, "adjusted": None, "interval": None}
                   for name, row in counts.iterrows()],
    }
    eligible = counts.index[counts["size"] >= MINIMUM_AREA_CASES]
    if len(eligible) < 2:
        return result

    sample = frame.loc[frame[dimension].isin(eligible), [dimension, "day", "margin", "hour", "weekday", "missed"]].copy()
    margin_band = np.digitize(sample["margin"], [10, 20])
    hour_band = np.digitize(sample["hour"], [10, 16])
    sample["profile"] = margin_band * 6 + hour_band * 2 + sample["weekday"].ge(5).astype(int)
    counts_by_profile = pd.crosstab(sample[dimension], sample["profile"])
    shared = counts_by_profile.columns[counts_by_profile.min(axis=0).ge(MINIMUM_PROFILE_CASES)]
    if shared.empty:
        return result

    matched = sample.loc[sample["profile"].isin(shared)]
    days = sorted(frame["day"].unique())
    block_days, draws = sampled_days(days)
    weights = matched["profile"].value_counts(normalize=True).reindex(shared).to_numpy()
    result.update(matched=len(matched), profiles=len(shared), block_days=block_days)
    daily_index = pd.MultiIndex.from_product([days, shared], names=["day", "profile"])
    rows = {row["name"]: row for row in result["groups"]}
    for name, group in matched.groupby(dimension, observed=True):
        daily = group.groupby(["day", "profile"])["missed"].agg(["size", "sum"]).reindex(daily_index, fill_value=0)
        size = daily["size"].to_numpy().reshape(len(days), len(shared))
        missed = daily["sum"].to_numpy().reshape(len(days), len(shared))
        adjusted = float(np.dot(missed.sum(axis=0) / size.sum(axis=0), weights))
        trial_size = size[draws].sum(axis=1)
        trial_missed = missed[draws].sum(axis=1)
        valid = (trial_size > 0).all(axis=1)
        interval = None
        if valid.sum() >= BOOTSTRAP_DRAWS * .8:
            estimates = (trial_missed[valid] / trial_size[valid]) @ weights
            interval = np.quantile(estimates, [.025, .975]).tolist()
        rows[str(name)].update(matched=len(group), matched_missed=int(group["missed"].sum()),
                               adjusted=adjusted, interval=interval)
    return result


def analyse_holdout(test, predictions, champion, threshold, protocol):
    columns = ["day", "source", "station", "country", "hour", "weekday", "margin",
               "inbound_delay", "outbound_delay", "missed"]
    frame = test[columns].copy()
    frame["probability"] = predictions[champion]
    frame["alert"] = frame["probability"].ge(threshold)
    frame["caught"] = frame["alert"] & frame["missed"].astype(bool)
    frame["margin_band"] = np.select(
        [frame["margin"].lt(8), frame["margin"].lt(12), frame["margin"].lt(20)],
        ["5–7", "8–11", "12–19"], default="20–40",
    )
    frame["week"] = pd.to_datetime(frame["day"]).dt.to_period("W-SUN").dt.start_time.dt.strftime("%Y-%m-%d")
    verified_misses = frame.loc[frame["missed"].eq(1)].copy()
    verified_misses["pattern"] = delay_patterns(verified_misses)
    return {
        "version": 1,
        "budgets": alert_budgets(frame["missed"], predictions),
        "error_slices": {field: summarize_groups(frame, field)
                         for field in ("station", "source", "margin_band", "hour", "week")},
        "delay_patterns": summarize_groups(verified_misses, "pattern"),
        "territories": standardized_territories(frame, "station" if protocol == "germany" else "country"),
    }
