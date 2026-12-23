"""Standardisation exactly as reference spec §11 (design doc §6.4).

Input is the *cutoff-visible* observation set (see snapshot.apply_cutoff), so nothing entered after
the prediction cutoff can reach a derived value. Output is one wide row per assessment.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .common import Paths, age_months, fmt_ts, load_dictionary, round_half_up
from .reference import Reference, load_reference, resolve_interval
from .snapshot import apply_cutoff

NAN = float("nan")
DEV_SPEC = {  # measure -> (feature id, output prefix, decimal places for the deviation)
    "temperature_c": ("F20", "temp", 1), "heart_rate_bpm": ("F21", "hr", 0),
    "respiratory_rate_per_min": ("F22", "rr", 0), "capillary_refill_s": ("F23", "crt", 1),
}
SIZE_BY_GROUP = {"dog_toy": "toy", "dog_small": "small", "dog_medium": "medium", "dog_large": "large", "dog_giant": "giant"}


# ------------------------------------------------------------------ pure derivations
def interval_deviation(x: float, lower: float, upper: float, dp: int) -> tuple[float, float]:
    """S1 (spec §11.1): both outputs non-negative, at most one non-zero."""
    return round_half_up(max(lower - x, 0.0), dp), round_half_up(max(x - upper, 0.0), dp)


def size_from_weight(kg: float) -> str:
    """Size class by weight (spec §11.6)."""
    return "toy" if kg < 5 else "small" if kg < 10 else "medium" if kg < 25 else "large" if kg < 45 else "giant"


def derive_breed_group(species: str | None, breed_code: str | None, ref: Reference, age_m: int | None, weight_kg: float | None):
    """Returns (breed_group, breed_type). Spec §11.6; an unmapped or missing breed never gets guessed."""
    if species not in ("dog", "cat"):
        return None, None
    row = ref.breeds.loc[breed_code] if breed_code in ref.breeds.index else None
    if row is None:
        return f"{species}_unknown", "unknown"
    btype = row["breed_type"]
    if species == "dog":
        if row["brachycephalic"]:
            return "dog_brachy", btype
        if btype in ("pedigree", "designer_cross") and row["size_class"]:
            return f"dog_{row['size_class']}", btype
        if btype in ("crossbreed", "unknown") and age_m is not None and age_m >= 12 and weight_kg is not None and not np.isnan(weight_kg):
            return f"dog_{size_from_weight(weight_kg)}", btype
        return "dog_unknown", btype
    if row["brachycephalic"]:
        return "cat_brachy", btype
    if btype == "crossbreed":
        return "cat_domestic", btype
    if btype == "pedigree":
        return "cat_other_pedigree", btype
    return "cat_unknown", btype


def life_stage(breed_group: str | None, breed_code: str | None, age_m: int | None, ref: Reference) -> str | None:
    """Spec §11.5. Brachycephalic dogs use their breed-table size class."""
    if breed_group is None or age_m is None:
        return None
    if breed_group.startswith("cat"):
        key = "cat"
    elif breed_group == "dog_brachy":
        key = f"dog_{ref.breeds.loc[breed_code, 'size_class']}"
    else:
        key = breed_group
    t = ref.life_stages[key]
    return ("juvenile" if age_m < t["juvenile_lt"] else "young_adult" if age_m < t["mature_from"]
            else "mature_adult" if age_m < t["senior_from"] else "senior")


def weight_change(current_kg, history: list[tuple[pd.Timestamp, float]], cutoff: pd.Timestamp, age_m) -> tuple[float, float, int]:
    """S2 (spec §11.8): returns (weight_loss_pct, weight_gain_pct, missing_indicator)."""
    if age_m is None or age_m < 18 or current_kg is None or np.isnan(current_kg):
        return 0.0, 0.0, 1
    lo, hi = cutoff - pd.Timedelta(days=365), cutoff - pd.Timedelta(days=14)
    eligible = [kg for t, kg in history if lo <= t <= hi]
    if not eligible:
        return 0.0, 0.0, 1
    baseline = float(np.median(eligible))
    change = round_half_up(100 * (current_kg - baseline) / baseline, 1)
    return max(-change, 0.0) + 0.0, max(change, 0.0) + 0.0, 0


def derive_pain(instrument: str, score: float, max_score: float, ref: Reference):
    """S3 (spec §11.3): returns (status, pain_ratio, pain_above_intervention, reason)."""
    inst = ref.pain[instrument]
    if instrument == "fgs" and max_score / 2 < inst["min_units_scored"]:
        return "not_assessed", NAN, None, "insufficient_action_units"
    ratio = round_half_up(score / max_score, 3)
    rule = inst["intervention"]
    if rule["type"] == "score_at_least":
        above = score >= rule[str(int(max_score))]
    else:
        above = ratio > rule["ratio"]
    return "present", ratio, "yes" if above else "no", ""


# ------------------------------------------------------------------ per-assessment derivation
def _recs(group: pd.DataFrame) -> dict:
    out = {}
    for r in group.sort_values("measured_at", na_position="first").itertuples(index=False):
        out[r.feature_id] = r
    return out


def _val(rec):
    return rec.value if rec is not None and rec.status == "present" else None


def _status(rec) -> str:
    return rec.status if rec is not None else "not_documented"


def _deviation(measure, rec, species, ref, life, breed_code, size_cls):
    """Interval deviation for one value, with fallback resolution (spec §11.1-11.2)."""
    fid, prefix, dp = DEV_SPEC[measure]
    res = {f"{prefix}_dev_low": 0.0, f"{prefix}_dev_high": 0.0, f"{prefix}_dev_missing": 1,
           f"{prefix}_dev_status": _status(rec), f"{prefix}_ref_level": pd.NA}
    if rec is None or rec.status != "present" or species is None:
        return res
    if measure == "temperature_c" and rec.method != "rectal":
        res[f"{prefix}_dev_status"] = "unsupported_method"       # spec §11.2: auricular is not standardised
        return res
    interval, level = resolve_interval(ref, measure, species, context="in_clinic", method=rec.method if measure == "temperature_c" else None,
                                       breed_code=breed_code, size_class=size_cls, life_stage=life)
    if interval is None:
        res[f"{prefix}_dev_status"] = "no_interval"              # e.g. juvenile heart/respiratory rate (spec §11.2)
        return res
    lo, hi = interval_deviation(rec.value_num, interval["lower"], interval["upper"], dp)
    res.update({f"{prefix}_dev_low": lo, f"{prefix}_dev_high": hi, f"{prefix}_dev_missing": 0,
                f"{prefix}_dev_status": "present", f"{prefix}_ref_level": level})
    return res


def standardise(visible: pd.DataFrame, asm: pd.DataFrame, all_obs: pd.DataFrame, ref: Reference) -> pd.DataFrame:
    """One wide row per assessment. `all_obs` supplies the animal's weight history."""
    # weight history per patient: (measured_at, first_available_at, kg) of valid weights
    w = all_obs[(all_obs.feature_id == "F06") & (all_obs.status == "present")]
    hist: dict[str, list] = {}
    for r in w.itertuples(index=False):
        hist.setdefault(r.patient_ref, []).append((r.measured_at, r.first_available_at, r.value_num))

    groups = {k: g for k, g in visible.groupby("assessment_id", sort=True)}
    rows = []
    for a in asm.sort_values("assessment_id").itertuples(index=False):
        rec = _recs(groups[a.assessment_id]) if a.assessment_id in groups else {}
        cutoff = a.cutoff_at
        row = dict(assessment_id=a.assessment_id, practice_id=a.practice_id, patient_ref=a.patient_ref,
                   linked_encounter_id=a.linked_encounter_id, revision=a.revision, cutoff_at=fmt_ts(cutoff))
        species = _val(rec.get("F01"))
        row.update(species=species, status_species=_status(rec.get("F01")))
        # age and breed
        age_m = None
        if _val(rec.get("F03")):
            age_m = age_months(pd.Timestamp(_val(rec["F03"])).date(), cutoff.date())
        wt = rec.get("F06")
        weight = wt.value_num if wt is not None and wt.status == "present" else None
        breed_code = _val(rec.get("F02"))
        bg, btype = derive_breed_group(species, breed_code, ref, age_m, weight)
        ls = life_stage(bg, breed_code, age_m, ref)
        row.update(breed_group=bg, status_breed_group=_status(rec.get("F02")), breed_type=btype,
                   age_months=age_m if age_m is not None else pd.NA, life_stage=ls, status_age_months=_status(rec.get("F03")),
                   sex=_val(rec.get("F04")), status_sex=_status(rec.get("F04")),
                   neuter_status=_val(rec.get("F05")), status_neuter_status=_status(rec.get("F05")))
        # weight and baseline change
        h = [(m, kg) for m, avail, kg in hist.get(a.patient_ref, []) if avail <= cutoff]
        loss, gain, miss = weight_change(weight, h, cutoff, age_m)
        row.update(weight_kg=weight if weight is not None else NAN, status_weight_kg=_status(wt),
                   weight_loss_pct=loss, weight_gain_pct=gain, weight_change_missing=miss)
        # history questions; complaint group is never missing: unmapped -> cg16 (spec §10.3)
        row.update(complaint_group=_val(rec.get("F07")) or "cg16_other_unclassified", status_complaint_group=_status(rec.get("F07")))
        for fid, name in (("F08", "onset_band"), ("F09", "progression"), ("F14", "appetite_change"), ("F18", "activity_change")):
            row[name], row[f"status_{name}"] = _val(rec.get(fid)), _status(rec.get(fid))
        # size class and breed code used to resolve intervals
        size_cls = None
        if species == "dog" and bg:
            size_cls = SIZE_BY_GROUP.get(bg) or (ref.breeds.loc[breed_code, "size_class"] if bg == "dog_brachy" else None)
        # measurements with interval deviation
        t = rec.get("F20")
        row.update(temperature_c=t.value_num if t is not None and t.status == "present" else NAN,
                   temperature_method=t.method if t is not None and t.status == "present" else None, status_temperature_c=_status(t))
        row.update(_deviation("temperature_c", t, species, ref, ls, breed_code, size_cls))
        for measure, fid, name in (("heart_rate_bpm", "F21", "heart_rate_bpm"), ("respiratory_rate_per_min", "F22", "respiratory_rate_per_min"),
                                   ("capillary_refill_s", "F23", "capillary_refill_s")):
            r = rec.get(fid)
            row[name] = r.value_num if r is not None and r.status == "present" else NAN
            row[f"status_{name}"] = _status(r)
            row.update(_deviation(measure, r, species, ref, ls, breed_code, size_cls))
        for fid, name in (("F24", "mobility"), ("F25", "demeanour"), ("F26", "hydration"), ("F27", "respiratory_effort")):
            row[name], row[f"status_{name}"] = _val(rec.get(fid)), _status(rec.get(fid))
        # pain
        pn = rec.get("F31")
        row.update(pain_scale_id=None, pain_score_raw=NAN, pain_score_max=NAN, pain_ratio=NAN, pain_above_intervention=None,
                   pain_assessment_status=_status(pn))
        if pn is not None and pn.status == "present":
            st, ratio, above, why = derive_pain(pn.method, pn.value_num, pn.scale_max, ref)
            row.update(pain_scale_id=pn.method, pain_score_raw=pn.value_num, pain_score_max=pn.scale_max, pain_ratio=ratio,
                       pain_above_intervention=above, pain_assessment_status=st)
        # body condition score
        b = rec.get("F32")
        row.update(bcs_9=NAN, status_body_condition_score=_status(b), bcs_under=0.0, bcs_over=0.0, bcs_dev_missing=1, bcs_ref_level=pd.NA)
        if b is not None and b.status == "present" and species:
            row["bcs_9"] = b.value_num
            interval, level = resolve_interval(ref, "bcs_9", species, life_stage=ls)
            if interval is not None:
                row.update(bcs_under=round_half_up(max(interval["lower"] - b.value_num, 0), 1),
                           bcs_over=round_half_up(max(b.value_num - interval["upper"], 0), 1), bcs_dev_missing=0, bcs_ref_level=level)
        rows.append(row)
    df = pd.DataFrame(rows)
    for c in ("temp_ref_level", "hr_ref_level", "rr_ref_level", "crt_ref_level", "bcs_ref_level", "age_months"):
        df[c] = df[c].astype("Int64")
    return df[COLUMNS]


COLUMNS = [
    "assessment_id", "practice_id", "patient_ref", "linked_encounter_id", "revision", "cutoff_at",
    "species", "status_species", "breed_group", "status_breed_group", "breed_type", "age_months", "life_stage",
    "status_age_months", "sex", "status_sex", "neuter_status", "status_neuter_status",
    "weight_kg", "status_weight_kg", "weight_loss_pct", "weight_gain_pct", "weight_change_missing",
    "complaint_group", "status_complaint_group", "onset_band", "status_onset_band", "progression", "status_progression",
    "appetite_change", "status_appetite_change", "activity_change", "status_activity_change",
    "temperature_c", "temperature_method", "status_temperature_c", "temp_dev_low", "temp_dev_high", "temp_dev_missing", "temp_dev_status", "temp_ref_level",
    "heart_rate_bpm", "status_heart_rate_bpm", "hr_dev_low", "hr_dev_high", "hr_dev_missing", "hr_dev_status", "hr_ref_level",
    "respiratory_rate_per_min", "status_respiratory_rate_per_min", "rr_dev_low", "rr_dev_high", "rr_dev_missing", "rr_dev_status", "rr_ref_level",
    "capillary_refill_s", "status_capillary_refill_s", "crt_dev_low", "crt_dev_high", "crt_dev_missing", "crt_dev_status", "crt_ref_level",
    "mobility", "status_mobility", "demeanour", "status_demeanour", "hydration", "status_hydration",
    "respiratory_effort", "status_respiratory_effort",
    "pain_scale_id", "pain_score_raw", "pain_score_max", "pain_ratio", "pain_above_intervention", "pain_assessment_status",
    "bcs_9", "status_body_condition_score", "bcs_under", "bcs_over", "bcs_dev_missing", "bcs_ref_level",
]

# feature id -> the features.parquet column that must be empty when that observation was excluded by the cutoff
VALUE_COLUMN = {
    "F06": "weight_kg", "F08": "onset_band", "F09": "progression", "F14": "appetite_change", "F18": "activity_change",
    "F20": "temperature_c", "F21": "heart_rate_bpm", "F22": "respiratory_rate_per_min", "F23": "capillary_refill_s",
    "F24": "mobility", "F25": "demeanour", "F26": "hydration", "F27": "respiratory_effort", "F31": "pain_score_raw", "F32": "bcs_9",
}


def run(paths: Paths | None = None, ref: Reference | None = None) -> dict:
    paths = paths or Paths()
    paths.ensure("canonical")
    ref = ref or load_reference(paths.clinical_reference)
    obs = pd.read_parquet(paths.canonical / "validated.parquet")
    asm = pd.read_parquet(paths.canonical / "ingested_assessments.parquet")
    visible, excluded = apply_cutoff(obs, asm)               # V014: applied BEFORE any value is derived
    excluded.to_parquet(paths.canonical / "excluded_post_cutoff.parquet", index=False)
    df = standardise(visible, asm, obs, ref)
    df.to_parquet(paths.canonical / "standardised.parquet", index=False)
    return {"assessments": len(df), "excluded_post_cutoff": len(excluded), "reference_version": ref.version}


def main():
    s = run()
    print(f"standardised {s['assessments']} assessments with reference {s['reference_version']}; "
          f"{s['excluded_post_cutoff']} observations excluded by the cutoff")


if __name__ == "__main__":
    main()
