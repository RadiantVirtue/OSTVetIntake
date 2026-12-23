"""Deterministic splits (reference spec 17.2). Salt 'vet-triage-split-v1'."""
from __future__ import annotations

import math

import pandas as pd

from .common import SALT, sha256_bytes


def _h(s: str) -> str:
    return sha256_bytes((SALT + ":" + s).encode())


def assign(features: pd.DataFrame, temporal_days: int = 90) -> tuple[pd.DataFrame, dict]:
    f = features[["assessment_id", "practice_id", "patient_ref", "cutoff_at"]].copy()
    f["cutoff"] = pd.to_datetime(f["cutoff_at"], utc=True)
    practices = sorted(f["practice_id"].unique())
    ranked = sorted(practices, key=lambda p: _h(p))
    n_ext = math.ceil(0.15 * len(practices))
    external = set(ranked[:n_ext])
    f["split"] = "development"
    f.loc[f["practice_id"].isin(external), "split"] = "external_test"
    rest = f[f["split"] != "external_test"]
    t0 = rest["cutoff"].max() - pd.Timedelta(days=temporal_days)
    cand = rest[rest["cutoff"] >= t0]
    dev_patients = set(rest.loc[rest["cutoff"] < t0, "patient_ref"])
    leaky = cand[cand["patient_ref"].isin(dev_patients)]
    f.loc[cand.index, "split"] = "temporal_test"
    f.loc[leaky.index, "split"] = "removed_patient_overlap"          # reported, not used anywhere
    f["fold"] = -1
    dev = f["split"] == "development"
    f.loc[dev, "fold"] = f.loc[dev, "patient_ref"].map(lambda p: int(_h(p)[:8], 16) % 5)
    f.loc[dev, "split"] = f.loc[dev, "fold"].map(lambda k: "validation" if k == 4 else "train")
    out = f[["assessment_id", "practice_id", "patient_ref", "split", "fold"]].sort_values("assessment_id").reset_index(drop=True)
    info = {"external_practices": sorted(external), "temporal_from": str(t0), "removed_patient_overlap": int(len(leaky)),
            "counts": {k: int(v) for k, v in out["split"].value_counts().sort_index().items()}}
    return out, info


def split_hash(split: pd.DataFrame) -> str:
    """Hash of the assignment itself (assessment id, split, fold), independent of parquet byte layout."""
    s = "\n".join(f"{a}|{b}|{c}" for a, b, c in zip(split["assessment_id"], split["split"], split["fold"]))
    return sha256_bytes(s.encode())
