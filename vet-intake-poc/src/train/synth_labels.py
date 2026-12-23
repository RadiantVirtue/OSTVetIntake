"""Synthetic placeholder labels L1/L2/L3 from a documented rule. NOT clinical truth: only exercises the training machinery.

Rule (per snapshot row, rows ordered by assessment_id, one uniform draw per row from default_rng(20260505)):
    z  = -1.5 + 0.8*min(temp_dev_high, 3) + 0.35*min(hr_dev_high/20, 5)
              + demeanour {qar 0.5, dull 1.2, distressed 2.2} + hydration {mild 0.7, moderate 1.6, severe 2.6}
              - 0.8 * [complaint group is cg01_preventive_routine]
    q2 = sigmoid(z)           P(label >= L2)
    q3 = sigmoid(z - 1.5)     P(label == L3)
    label = L3 if u < q3, L2 if u < q2, else L1
Missing demeanour/hydration contribute 0. The rule uses no respiratory-rate feature.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from intake.common import Paths

from .common import LABEL_SOURCE, SEED_LABELS

RULE = {"intercept": -1.5, "temp_dev_high": 0.8, "hr_dev_high_per_20": 0.35, "l3_offset": 1.5, "routine_cg01": -0.8,
        "demeanour": {"qar": 0.5, "dull": 1.2, "distressed": 2.2}, "hydration": {"mild": 0.7, "moderate": 1.6, "severe": 2.6}}


def make_labels(features: pd.DataFrame) -> pd.DataFrame:
    f = features.sort_values("assessment_id").reset_index(drop=True)
    z = (RULE["intercept"] + RULE["temp_dev_high"] * f["temp_dev_high"].fillna(0).clip(0, 3)
         + RULE["hr_dev_high_per_20"] * (f["hr_dev_high"].fillna(0) / 20).clip(0, 5)
         + f["demeanour"].map(RULE["demeanour"]).fillna(0) + f["hydration"].map(RULE["hydration"]).fillna(0)
         + RULE["routine_cg01"] * (f["complaint_group"] == "cg01_preventive_routine"))
    q2 = 1 / (1 + np.exp(-z))
    q3 = 1 / (1 + np.exp(-(z - RULE["l3_offset"])))
    u = np.random.default_rng(SEED_LABELS).random(len(f))
    label = np.where(u < q3, "L3", np.where(u < q2, "L2", "L1"))
    return pd.DataFrame({"assessment_id": f["assessment_id"], "revision": f["revision"].astype("int64"), "label": label,
                         "label_source": LABEL_SOURCE})


def write_labels(features_path: Path, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    make_labels(pd.read_parquet(features_path)).to_parquet(out, index=False, compression="zstd")
    return out


def main():
    paths = Paths()
    feats = next(paths.snapshots.glob("*/features.parquet"))
    out = write_labels(feats, paths.data / "labels" / "synthetic_labels.parquet")
    print("wrote", out, "label_source =", LABEL_SOURCE)


if __name__ == "__main__":
    main()
