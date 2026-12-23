"""Model matrix encoder (reference spec 12), representation B (normalised), feature sets M1 and M2.

Column order follows the feature dictionary (12.1 rule 2); categorical levels follow Appendix A; the first level is the reference and is
dropped; a final __missing__ level is added for CAT/CRIT features. Engineered deviations are divided by fixed clinical scales.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

BREED = ["dog_toy", "dog_small", "dog_medium", "dog_large", "dog_giant", "dog_brachy", "dog_unknown",
         "cat_domestic", "cat_brachy", "cat_other_pedigree", "cat_unknown"]
LIFE = ["juvenile", "young_adult", "mature_adult", "senior"]
COMPLAINT = ["cg01_preventive_routine", "cg02_post_procedure_recheck", "cg03_weight_nutrition", "cg04_gastrointestinal", "cg05_respiratory",
             "cg06_urinary", "cg07_skin_ear", "cg08_ocular", "cg09_musculoskeletal_lameness", "cg10_neurological", "cg11_general_unwell",
             "cg12_wound_trauma", "cg13_dental_oral", "cg14_reproductive", "cg15_behavioural", "cg16_other_unclassified"]

# (feature id, kind, source column, status column, levels / scale columns, has __missing__ level)
SPEC = {
    "F02": ("cat", "breed_group", "status_breed_group", BREED, False),
    "F03": ("cat", "life_stage", "status_age_months", LIFE, True),
    "F04": ("cat", "sex", "status_sex", ["female", "male"], True),
    "F06": ("num", ["weight_loss_pct", "weight_gain_pct"], "weight_change_missing", 10.0),
    "F07": ("cat", "complaint_group", "status_complaint_group", COMPLAINT, False),
    "F08": ("cat", "onset_band", "status_onset_band", ["lt_24h", "d1_3", "d4_7", "w1_4", "gt_4w", "not_new"], True),
    "F09": ("cat", "progression", "status_progression", ["unchanged", "improving", "worsening", "fluctuating"], True),
    "F14": ("cat", "appetite_change", "status_appetite_change", ["unchanged", "decreased", "absent", "increased"], True),
    "F18": ("cat", "activity_change", "status_activity_change", ["unchanged", "decreased", "increased"], True),
    "F20": ("num", ["temp_dev_low", "temp_dev_high"], "temp_dev_missing", 1.0),
    "F21": ("num", ["hr_dev_low", "hr_dev_high"], "hr_dev_missing", 20.0),
    "F22": ("num", ["rr_dev_low", "rr_dev_high"], "rr_dev_missing", 10.0),
    "F24": ("cat", "mobility", "status_mobility", ["normal", "reduced", "non_ambulatory"], True),
    "F25": ("cat", "demeanour", "status_demeanour", ["bar", "qar", "dull", "distressed"], True),
    "F26": ("cat", "hydration", "status_hydration", ["euhydrated", "mild", "moderate", "severe"], True),
    "F27": ("cat", "respiratory_effort", "status_respiratory_effort", ["normal", "increased", "laboured"], True),
}
SETS = {"M1": ["F02", "F03", "F04", "F06", "F07", "F20", "F21", "F22", "F24", "F25", "F26", "F27"],
        "M2": ["F02", "F03", "F04", "F06", "F07", "F08", "F09", "F14", "F18", "F20", "F21", "F22", "F24", "F25", "F26", "F27"]}
MONOTONE_SUFFIX = ("_dev_low", "_dev_high")


def columns(feature_set: str = "M2") -> list[str]:
    cols = []
    for fid in SETS[feature_set]:
        s = SPEC[fid]
        if s[0] == "num":
            cols += list(s[1]) + [s[2]]
        else:
            cols += [f"{s[1]}={lv}" for lv in s[3][1:]] + ([f"{s[1]}=__missing__"] if s[4] else [])
    return cols


def monotone_constraints(cols: list[str]) -> list[int]:
    return [1 if (c.endswith(MONOTONE_SUFFIX) or c in ("weight_loss_pct", "bcs_under", "bcs_over")) else 0 for c in cols]


def encode(f: pd.DataFrame, feature_set: str = "M2") -> np.ndarray:
    """Matrix shape depends only on the feature set and representation, never on the data (12.1 rule 6)."""
    blocks = []
    for fid in SETS[feature_set]:
        s = SPEC[fid]
        if s[0] == "num":
            for c in s[1]:
                blocks.append((f[c].astype(float).fillna(0.0) / s[3]).to_numpy()[:, None])
            blocks.append(f[s[2]].astype(float).fillna(1.0).to_numpy()[:, None])
        else:
            _, col, stat, levels, has_missing = s
            val = f[col].where(f[stat] == "present")
            for lv in levels[1:]:
                blocks.append((val == lv).astype(float).to_numpy()[:, None])
            if has_missing:
                blocks.append(val.isna().astype(float).to_numpy()[:, None])
    return np.hstack(blocks)
