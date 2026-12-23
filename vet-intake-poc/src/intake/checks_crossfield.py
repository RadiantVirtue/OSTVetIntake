"""Cross-field layer (V023). WARN: flag for review. Threshold is a PoC choice pending clinical review."""
from __future__ import annotations

import pandas as pd

RULE = "V023"


def flags(obs: pd.DataFrame) -> dict[str, set[str]]:
    """Heart rate below respiratory rate is implausible in a dog or cat (the two values were probably swapped)."""
    p = obs[obs.feature_id.isin(["F21", "F22"]) & (obs.status == "present")].pivot_table(
        index="assessment_id", columns="feature_id", values="value_num", aggfunc="first")
    if p.empty or not {"F21", "F22"} <= set(p.columns):
        return {}
    bad = p.dropna()[lambda d: d["F21"] < d["F22"]]
    return {a: {"F21", "F22"} for a in bad.index}
