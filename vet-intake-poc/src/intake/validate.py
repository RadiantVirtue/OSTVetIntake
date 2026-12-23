"""Validation: the V001-V022 subset of reference spec §14.4 (design doc §6.3).

Pandera checks the *shape* of the observation table (a failure here is a pipeline bug and
raises). The V-rules check the *data* (a failure here is a data defect and is recorded).

Outcomes: a failing field becomes status `invalid`; every rule here has TRAIN severity, so the
assessment is quarantined from training snapshots with the rule ids. V014 (cutoff leakage) is
applied in the snapshot step, and is excluded rather than quarantined (spec §14.4).
"""
from __future__ import annotations

import json
from datetime import date

import numpy as np
import pandas as pd
import pandera as pa

from .common import Paths, age_months, load_dictionary, utc
from .common import load_practices
from .observations import OBSERVATION_COLUMNS, STATUSES
from .reference import Reference, load_reference

VALIDATOR_VERSION = "1.0"   # row-level rules V001-V016; held-out defects (E8) are scored against this version
FAILURE_COLUMNS = ["assessment_id", "observation_id", "feature_id", "rule_id", "reason", "severity"]
PLAUSIBILITY_RULE = {"F06": "weight_kg", "F20": "temperature_c", "F21": "heart_rate_bpm",
                     "F22": "respiratory_rate_per_min", "F23": "capillary_refill_s"}
NEEDS_REASON = {"unsafe_to_assess", "invalid", "unsupported_method"}   # spec §9.1 `status_reason`

ObservationSchema = pa.DataFrameSchema(
    {
        "observation_id": pa.Column(str, unique=True),
        "assessment_id": pa.Column(str),
        "revision": pa.Column(int, pa.Check.ge(1)),
        "practice_id": pa.Column(str),
        "feature_id": pa.Column(str, pa.Check.str_matches(r"^F\d\d$")),
        "value": pa.Column(str, nullable=True),
        "value_num": pa.Column(float, nullable=True),
        "status": pa.Column(str, pa.Check.isin(STATUSES)),
        "status_reason": pa.Column(str),
        "measured_at": pa.Column("datetime64[ns, UTC]", nullable=True),
        "first_available_at": pa.Column("datetime64[ns, UTC]", nullable=True),
    },
    checks=[
        pa.Check(lambda df: ~((df["status"] == "present") & df["value"].isna()), error="status present requires a value"),
        pa.Check(lambda df: ~(df["status"].isin(NEEDS_REASON) & (df["status_reason"] == "")), error="status_reason required (spec §9.1)"),
    ],
    strict=False,
)


def _fail(df: pd.DataFrame, rule: str, reason) -> pd.DataFrame:
    out = df[["assessment_id", "observation_id", "feature_id"]].copy()
    out["rule_id"] = rule
    out["reason"] = reason if isinstance(reason, (str, pd.Series)) else str(reason)
    out["severity"] = "TRAIN"
    return out


def rule_failures(obs: pd.DataFrame, asm: pd.DataFrame, ref: Reference, dictionary, now: pd.Timestamp) -> pd.DataFrame:
    """Apply the V-rules; returns one row per failure. Never mutates `obs`."""
    parts: list[pd.DataFrame] = []
    present = obs["status"] == "present"
    cutoff = asm.set_index("assessment_id")["cutoff_at"]
    species = obs[(obs.feature_id == "F01") & present].set_index("assessment_id")["value"]

    # V001 species in {dog, cat}
    f1 = obs[obs.feature_id == "F01"]
    bad = f1[~(f1["status"].eq("present") & f1["value"].isin(["dog", "cat"]))]
    parts.append(_fail(bad, "V001", "species is not dog or cat (" + bad["status"] + ")"))

    # V002 DOB not in the future and age <= 360 months
    f3 = obs[(obs.feature_id == "F03")]
    for r in f3.itertuples():
        if r.status == "invalid":
            parts.append(_fail(f3.loc[[r.Index]], "V002", "date of birth not a valid date"))
        elif r.status == "present":
            dob = date.fromisoformat(r.value)
            cut = cutoff[r.assessment_id].date()
            if dob > cut:
                parts.append(_fail(f3.loc[[r.Index]], "V002", f"date of birth {dob} is in the future"))
            elif age_months(dob, cut) > ref.plausibility["age_months"]["upper"]:
                parts.append(_fail(f3.loc[[r.Index]], "V002", f"age above {ref.plausibility['age_months']['upper']} months"))

    # V003-V007 plausibility bounds
    for fid, name in PLAUSIBILITY_RULE.items():
        b = ref.plausibility[name]
        sub = obs[(obs.feature_id == fid) & present]
        bad = sub[(sub["value_num"] < b["lower"]) | (sub["value_num"] > b["upper"])]
        if len(bad):
            parts.append(_fail(bad, b["rule"], bad["value_num"].map(
                lambda v, n=name, b=b: f"{n} {v:g} outside {b['lower']}-{b['upper']}")))

    # V008 pain score within instrument max, instrument valid for the species
    pain = obs[(obs.feature_id == "F31") & present]
    for r in pain.itertuples():
        inst = ref.pain[r.method]
        sp = species.get(r.assessment_id)
        why = None
        if sp is not None and sp not in inst["species"]:
            why = f"instrument {r.method} not valid for {sp}"
        elif np.isnan(r.scale_max) or r.scale_max not in inst["allowed_max"]:
            why = f"max {r.scale_max} not valid for {r.method}"
        elif not (0 <= r.value_num <= r.scale_max):
            why = f"score {r.value_num:g} outside 0-{r.scale_max:g}"
        if why:
            parts.append(_fail(pain.loc[[r.Index]], "V008", why))

    # V009 BCS within its native scale
    bcs = obs[(obs.feature_id == "F32") & present]
    for r in bcs.itertuples():
        lo, hi = ref.plausibility["bcs_native"]["scales"][str(r.raw_unit)]
        raw = float(r.raw_value)
        if not (lo <= raw <= hi):
            parts.append(_fail(bcs.loc[[r.Index]], "V009", f"BCS {raw:g} outside native scale {lo}-{hi}"))

    # V010 enum value allowed
    for f in dictionary.poc:
        if f.get("values") and f["type"] in ("enum", "neuter"):
            sub = obs[(obs.feature_id == f["id"]) & present]
            bad = sub[~sub["value"].isin(f["values"])]
            parts.append(_fail(bad, "V010", bad["value"].map(lambda v, n=f["name"]: f"'{v}' is not an allowed {n} value")))

    # V011 unit known or defaulted
    bad = obs[obs["unit_resolution"].isin(["missing", "unmapped"])]
    parts.append(_fail(bad, "V011", "unit " + bad["unit_resolution"] + " and no practice default"))

    # V012 measured_at <= first_available_at, both <= now + 5 min
    t = obs.dropna(subset=["measured_at", "first_available_at"])
    horizon = now + pd.Timedelta(minutes=5)
    bad = t[(t.measured_at > t.first_available_at) | (t.first_available_at > horizon) | (t.measured_at > horizon)]
    parts.append(_fail(bad, "V012", "timestamps out of order or in the future"))

    # V015 duplicate (assessment_id, revision); V016 exactly one verified patient
    dup = asm[asm.duplicated(["assessment_id", "revision"], keep=False)]
    parts.append(pd.DataFrame(dict(assessment_id=dup["assessment_id"], observation_id=None, feature_id=None, rule_id="V015",
                                   reason="duplicate (assessment_id, revision)", severity="TRAIN")))
    nolink = asm[~asm["patient_found"] | asm["patient_ref"].isna()]
    parts.append(pd.DataFrame(dict(assessment_id=nolink["assessment_id"], observation_id=None, feature_id=None, rule_id="V016",
                                   reason="assessment not linked to a verified patient", severity="TRAIN")))

    parts = [p for p in parts if len(p)]
    out = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=FAILURE_COLUMNS)
    return out[FAILURE_COLUMNS].sort_values(["assessment_id", "rule_id", "observation_id"], na_position="last").reset_index(drop=True)


def apply_failures(obs: pd.DataFrame, failures: pd.DataFrame) -> pd.DataFrame:
    """A failing field becomes `invalid` (spec §14.4 LIVE). Raw values are kept; canonical values are cleared."""
    obs = obs.copy()
    f = failures.dropna(subset=["observation_id"])
    if f.empty:
        return obs
    rules = f.groupby("observation_id")["rule_id"].agg(lambda s: ",".join(sorted(set(s))))
    reasons = f.groupby("observation_id")["reason"].first()
    idx = obs["observation_id"].isin(rules.index)
    ids = obs.loc[idx, "observation_id"]
    obs.loc[idx, "rule_ids"] = ids.map(rules).values
    new_reason = ids.map(reasons)
    keep = obs.loc[idx, "status_reason"].eq("")
    obs.loc[idx, "status_reason"] = np.where(keep, (ids.map(rules) + ": " + new_reason).str.slice(0, 200), obs.loc[idx, "status_reason"])
    obs.loc[idx, "status"] = "invalid"
    obs.loc[idx, ["value"]] = None
    obs.loc[idx, "value_num"] = np.nan
    return obs


def validate(obs: pd.DataFrame, asm: pd.DataFrame, ref: Reference, dictionary, now: pd.Timestamp):
    ObservationSchema.validate(obs, lazy=True)
    failures = rule_failures(obs, asm, ref, dictionary, now)
    out = apply_failures(obs, failures)
    ObservationSchema.validate(out, lazy=True)
    return out[OBSERVATION_COLUMNS], failures


def quarantine_table(obs: pd.DataFrame, failures: pd.DataFrame) -> pd.DataFrame:
    ctx = obs[["observation_id", "practice_id", "patient_ref", "raw_value", "raw_unit", "source_record_ref"]]
    return failures.merge(ctx, on="observation_id", how="left")


def run(paths: Paths | None = None) -> dict:
    paths = paths or Paths()
    paths.ensure("canonical", "quarantine")
    ref = load_reference(paths.clinical_reference)
    dictionary = load_dictionary(paths)
    now = utc(load_practices(paths)["run"]["reference_now"])
    obs = pd.read_parquet(paths.canonical / "observations.parquet")
    asm = pd.read_parquet(paths.canonical / "ingested_assessments.parquet")
    out, failures = validate(obs, asm, ref, dictionary, now)
    out.to_parquet(paths.canonical / "validated.parquet", index=False)
    failures.to_parquet(paths.canonical / "validation_failures.parquet", index=False)
    q = quarantine_table(out, failures)
    q.to_parquet(paths.quarantine / "quarantine.parquet", index=False)
    by_rule = failures.groupby("rule_id")["assessment_id"].nunique().to_dict()
    summary = {"quarantined_assessments": int(failures["assessment_id"].nunique()), "assessments_by_rule": by_rule,
               "failures_by_rule": failures.groupby("rule_id").size().to_dict()}
    with open(paths.quarantine / "summary.json", "w") as fh:
        json.dump(summary, fh, indent=1, sort_keys=True)
    return summary


def main():
    s = run()
    print(f"{s['quarantined_assessments']} assessments quarantined from training; failures by rule {s['failures_by_rule']}")


if __name__ == "__main__":
    main()
