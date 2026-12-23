"""Species-specific weight bounds (V026). WARN. Bounds are PoC choices pending clinical review."""
from __future__ import annotations

import pandas as pd

CAT_MAX_KG = 12.0
DOG_RANGE_KG = (0.5, 100.0)


def flags(obs: pd.DataFrame) -> dict[str, set[str]]:
    sp = obs[(obs.feature_id == "F01") & (obs.status == "present")].set_index("assessment_id")["value"]
    w = obs[(obs.feature_id == "F06") & (obs.status == "present")].copy()
    w["species"] = w["assessment_id"].map(sp)
    bad = w[((w.species == "cat") & (w.value_num > CAT_MAX_KG))
            | ((w.species == "dog") & ((w.value_num < DOG_RANGE_KG[0]) | (w.value_num > DOG_RANGE_KG[1])))]
    return {a: {"F06"} for a in bad["assessment_id"]}
