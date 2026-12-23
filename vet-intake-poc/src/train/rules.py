"""M0 rules-only baseline (6.4) and the system recommendation (6.2 stages 4-6, without red flags or REVIEW rules, which the PoC lacks)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .common import L1_ELIGIBLE, LEVELS


def m0_level(f: pd.DataFrame) -> pd.Series:
    """L1 if every 6.4 condition holds, else L2. The PoC snapshot has no vomiting, diarrhoea or coughing fields, so those three are not checked."""
    dev0 = np.ones(len(f), dtype=bool)
    for c in ("temp_dev_low", "temp_dev_high", "hr_dev_low", "hr_dev_high", "rr_dev_low", "rr_dev_high", "crt_dev_low", "crt_dev_high"):
        dev0 &= (f[c].fillna(0) == 0).to_numpy()
    ok = (f["complaint_group"].isin(L1_ELIGIBLE) & (f["demeanour"] == "bar") & dev0 & (f["pain_above_intervention"] != "yes")
          & (f["hydration"] == "euhydrated") & (f["mobility"] == "normal")).to_numpy()
    return pd.Series(np.where(ok, "L1", "L2"), index=f.index)


def combine(model_level: pd.Series, complaint_group: pd.Series) -> pd.Series:
    """level = max(floor, model level); groups outside 7.4 have floor L2."""
    floor = np.where(complaint_group.isin(L1_ELIGIBLE), 0, LEVELS.index("L2"))
    lv = np.maximum(model_level.map(LEVELS.index).to_numpy(), floor)
    return pd.Series([LEVELS[i] for i in lv], index=model_level.index)


def model_level(q2: np.ndarray, q3: np.ndarray, th: dict) -> np.ndarray:
    """6.2 stage 5 on calibrated probabilities rounded to 6 dp, with q3 <- min(q3, q2)."""
    q2, q3 = np.round(q2, 6), np.round(np.minimum(q3, q2), 6)
    p1 = 1 - q2
    out = np.full(len(q2), "L2", dtype=object)
    if th.get("t1") is not None:
        out[p1 >= th["t1"]] = "L1"
    out[q3 >= th["t3_low"]] = "REVIEW"
    out[q3 >= th["t3"]] = "L3"
    return out
