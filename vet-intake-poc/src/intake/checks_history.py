"""History layer (V024, V025). WARN. Thresholds are PoC choices pending clinical review."""
from __future__ import annotations

import numpy as np
import pandas as pd

WEIGHT_CHANGE_PCT = 30.0     # V024
JUVENILE_MONTHS = 18         # no weight baseline below this age (spec §11.8; 18 = the largest juvenile threshold, giant dogs)
BASELINE_DAYS = 365          # prior weights used for the baseline (the spec's "within 30 days" gives almost no eligible animals)


def weight_flags(obs: pd.DataFrame, asm: pd.DataFrame) -> tuple[dict[str, set[str]], set[str]]:
    """V024: |weight change| > 30% (animals under 18 months excluded) against the median of the animal's earlier valid weights (previous 365 days).

    Returns (flags, eligible) where eligible is the set of assessments that have any earlier weight to compare with.
    """
    cutoff = asm.set_index("assessment_id")["cutoff_at"]
    w = obs[(obs.feature_id == "F06") & (obs.status == "present")][["assessment_id", "patient_ref", "value_num", "measured_at", "first_available_at"]]
    dob = pd.to_datetime(obs[(obs.feature_id == "F03") & (obs.status == "present")].drop_duplicates("patient_ref")
                         .set_index("patient_ref")["value"], errors="coerce", utc=True)
    by_pat = {k: g.sort_values("measured_at") for k, g in w.groupby("patient_ref")}
    flags, eligible = {}, set()
    for r in w.itertuples():
        g = by_pat[r.patient_ref]
        born = dob.get(r.patient_ref)
        if born is not None and pd.notna(born) and (r.measured_at - born).days / 30.4375 < JUVENILE_MONTHS:
            continue                      # juveniles grow: not eligible, never flagged
        prior = g[(g.measured_at < r.measured_at) & (g.measured_at >= r.measured_at - pd.Timedelta(days=BASELINE_DAYS))
                  & (g.first_available_at <= cutoff[r.assessment_id])]
        if prior.empty:
            continue
        eligible.add(r.assessment_id)
        base = float(np.median(prior["value_num"]))
        if abs(100 * (r.value_num - base) / base) > WEIGHT_CHANGE_PCT:
            flags[r.assessment_id] = {"F06"}
    return flags, eligible


def copy_forward_flags(obs: pd.DataFrame, asm: pd.DataFrame) -> dict[str, set[str]]:
    """V025: temperature, heart rate and respiratory rate all identical to the animal's previous visit."""
    p = obs[obs.feature_id.isin(["F20", "F21", "F22"]) & (obs.status == "present")].pivot_table(
        index="assessment_id", columns="feature_id", values="value_num", aggfunc="first").dropna()
    if p.empty or len(p.columns) < 3:
        return {}
    a = asm.set_index("assessment_id").loc[p.index, ["patient_ref", "cutoff_at"]]
    p = p.join(a).sort_values(["patient_ref", "cutoff_at"])
    out = {}
    for _, g in p.groupby("patient_ref"):
        v = g[["F20", "F21", "F22"]].to_numpy()
        for i in range(1, len(g)):
            if (v[i] == v[i - 1]).all():
                out[g.index[i]] = {"F20", "F21", "F22"}
    return out
