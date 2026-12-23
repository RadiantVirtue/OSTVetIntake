"""E5: reproducibility and reference-version change (design doc §7)."""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from . import adapter, checks_crossfield, checks_history, checks_species, generate, mapping, monitor_practice, snapshot, standardise, validate
from .common import Paths, det_id, git_commit, load_dictionary
from .pipeline import run_all
from .reference import load_reference

DEMO_OLD, DEMO_NEW = "upper: 40", "upper: 36   # DEMO change for E5 (cat respiratory rate upper limit 40 -> 36); not a clinical proposal"


@contextlib.contextmanager
def pinned_commit(commit: str):
    """The manifest records the code commit, so a comparison of two runs must hold it fixed."""
    old = os.environ.get("INTAKE_CODE_COMMIT")
    os.environ["INTAKE_CODE_COMMIT"] = commit
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("INTAKE_CODE_COMMIT", None)
        else:
            os.environ["INTAKE_CODE_COMMIT"] = old


def make_demo_reference(src: Path, dst: Path, version: str = "0.2.0") -> Path:
    """Copy the repository and change exactly one interval: cat respiratory rate upper 40 -> 36."""
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    (dst / "VERSION").write_text(version + "\n")
    text = (dst / "intervals.yaml").read_text()
    head, sep, tail = text.partition("id: RI-RR-CAT-001")
    assert sep and DEMO_OLD in tail, "demo interval not found"
    tail = tail.replace(DEMO_OLD, DEMO_NEW, 1)
    (dst / "intervals.yaml").write_text(head + sep + tail)
    return dst


def reproducibility(paths: Paths, patients_per_practice=None, consultations_per_practice=None) -> dict:
    """Run the whole pipeline twice from clean and compare manifest hashes."""
    hashes = []
    with pinned_commit(git_commit()):
        for _ in range(2):
            with tempfile.TemporaryDirectory(prefix="intake_repro_") as tmp:
                p = Paths(data=Path(tmp), clinical_reference=paths.clinical_reference, config=paths.config)
                m = run_all(p, patients_per_practice, consultations_per_practice)
                hashes.append(m["manifest_sha256"])
    return {"run1": hashes[0], "run2": hashes[1], "identical": hashes[0] == hashes[1]}


def reference_version_change(paths: Paths, main_manifest: dict) -> dict:
    """Re-standardise with reference 0.2.0 and compare with the 0.1.0 snapshot column by column."""
    exp = paths.data / "experiments" / "ref_0.2.0"
    ref_dir = make_demo_reference(paths.clinical_reference, exp / "clinical_reference")
    p2 = Paths(data=exp / "data", clinical_reference=ref_dir, config=paths.config)
    p2.ensure("canonical")
    for name in ("validated.parquet", "ingested_assessments.parquet", "validation_failures.parquet"):
        shutil.copy(paths.canonical / name, p2.canonical / name)
    with pinned_commit(main_manifest["code_commit"]):       # only the reference version may differ
        standardise.run(p2, ref=load_reference(ref_dir))
        m2 = snapshot.run(p2)

    a = pd.read_parquet(paths.snapshots / main_manifest["dataset_id"] / "features.parquet").set_index("assessment_id")
    b = pd.read_parquet(p2.snapshots / m2["dataset_id"] / "features.parquet").set_index("assessment_id")
    assert list(a.index) == list(b.index) and list(a.columns) == list(b.columns)
    changed_cols = []
    for c in a.columns:
        same = (a[c] == b[c]) | (a[c].isna() & b[c].isna())
        if not same.all():
            changed_cols.append(c)
    rr_changed = ((a["rr_dev_low"] != b["rr_dev_low"]) | (a["rr_dev_high"] != b["rr_dev_high"]))
    # independent expectation: every cat with a standardised RR above 36 changes, because the deviation is
    # measured from the upper limit (RR 38 goes 0 -> 2; RR 45 goes 5 -> 9)
    expected = int(((a["species"] == "cat") & (a["rr_dev_missing"] == 0) & (a["respiratory_rate_per_min"] > 36)).sum())
    return {
        "old_version": main_manifest["clinical_reference_version"], "new_version": m2["clinical_reference_version"],
        "old_manifest_sha256": main_manifest["manifest_sha256"], "new_manifest_sha256": m2["manifest_sha256"],
        "hash_changed": main_manifest["manifest_sha256"] != m2["manifest_sha256"],
        "rows": int(len(a)), "rows_with_rr_dev_changed": int(rr_changed.sum()), "expected_rows_cats_rr_above_36": expected,
        "columns_changed": changed_cols, "only_rr_dev_columns_changed": set(changed_cols) <= {"rr_dev_low", "rr_dev_high"},
        "changed_rows_match_expectation": int(rr_changed.sum()) == expected,
    }


HOLDOUT_UNITS = {"H1": "values", "H2": "values", "H3": "assessments", "H4": "weeks", "H5": "values", "H6": "assessments", "H7": "values"}
LAYERS = ["row", "crossfield", "history", "species", "practice_monitor"]


def _merge(*dicts):
    out: dict[str, set] = {}
    for d in dicts:
        for a, f in d.items():
            out.setdefault(a, set()).update(f)
    return out


def _week_alerted(alert_set: set, practice: str, week: str) -> bool:
    """A week counts as alerted if any alerting window that contains it (ending in it or the next four weeks) fired."""
    yr, wk = int(week[:4]), int(week[-2:])
    return any((practice, f"{yr}-W{w:02d}") in alert_set for w in range(wk, wk + monitor_practice.WINDOW_WEEKS))


def _monitor_evidence(obs: pd.DataFrame, g: pd.DataFrame, weeks: list[str], with_offset: pd.DataFrame) -> dict:
    """Counterfactual: the same monitor on the data without the offset, for windows containing the injected weeks."""
    clean = obs.copy()
    orig = {(r.record_ref, r.patient_ref): float(r.original_value.split()[0]) for r in g.itertuples()}
    m = (clean.feature_id == "F20") & (clean.practice_id == g["practice_id"].iloc[0])
    keys = list(zip(clean.loc[m, "source_record_ref"], clean.loc[m, "patient_ref"]))
    clean.loc[m, "value_num"] = [orig.get(k, v) for k, v in zip(keys, clean.loc[m, "value_num"])]
    without = monitor_practice.alerts(clean)
    yr, w0, w1 = int(weeks[0][:4]), int(weeks[0][-2:]), int(weeks[-1][-2:])
    labels = [f"{yr}-W{w:02d}" for w in range(w0, w1 + monitor_practice.WINDOW_WEEKS)]

    def series(df):
        d = df[(df.practice_id == g["practice_id"].iloc[0]) & df.iso_week.isin(labels)].set_index("iso_week")["diff_c"]
        return {k: float(v) for k, v in d.items()}
    a, b = series(without), series(with_offset)
    shift = [b[k] - a[k] for k in b if k in a]
    return {"windows": labels, "diff_without_offset": a, "diff_with_offset": b,
            "mean_shift_c": round(sum(shift) / len(shift), 3) if shift else None,
            "min_diff_without_offset": min(a.values()) if a else None, "n_readings_offset": int(len(g)), "threshold_c": monitor_practice.DIFF_C}


def holdout_detection(paths: Paths, seed: int | None = None, patients_per_practice=None, consultations_per_practice=None) -> dict:
    """E8: inject held-out defects into a fresh copy of the data, run validator v1.0, then each extra layer."""
    dictionary = load_dictionary(paths)
    code_to_fid = {c: f["id"] for c, f in dictionary.by_code.items()}
    info = generate.holdout_config_info(paths)
    seed = seed or info["seed"]
    with tempfile.TemporaryDirectory(prefix="intake_holdout_") as tmp:
        p = Paths(data=Path(tmp), clinical_reference=paths.clinical_reference, config=paths.config)
        generate.generate(p, patients_per_practice=patients_per_practice, consultations_per_practice=consultations_per_practice)
        hold = generate.inject_holdout(p, seed)
        adapter.run(p)
        mapping.run(p)
        validate.run(p)
        obs = pd.read_parquet(p.canonical / "validated.parquet")
        asm = pd.read_parquet(p.canonical / "ingested_assessments.parquet")
        fails = pd.read_parquet(p.canonical / "validation_failures.parquet")

    row: dict[str, set] = {}
    for r in fails.itertuples():
        row.setdefault(r.assessment_id, set()).add(r.feature_id if r.feature_id else "*")
    wflags, eligible_w = checks_history.weight_flags(obs, asm)
    layers = {"row": row, "crossfield": checks_crossfield.flags(obs),
              "history": _merge(wflags, checks_history.copy_forward_flags(obs, asm)), "species": checks_species.flags(obs)}
    mon = monitor_practice.alerts(obs)
    alert_set = {(r.practice_id, r.iso_week) for r in mon[mon.alert.astype(bool)].itertuples()}

    hold = hold.copy()
    hold["assessment_id"] = [det_id("asm", a, b, c) for a, b, c in zip(hold.practice_id, hold.record_ref, hold.patient_ref)]
    hold["fids"] = hold["field"].map(lambda f: {code_to_fid[c] for c in f.split(",")})
    holdout_asm = set(hold["assessment_id"])

    def flagged(layer, r):
        f = layers[layer].get(r.assessment_id, set())
        return bool(f & r.fids) or "*" in f

    classes = {}
    for cls, g in hold.groupby("defect_class"):
        det = {l: [flagged(l, r) for r in g.itertuples()] for l in layers}
        if cls == "H4":
            wk = g["injected_value"].str.extract(r"\(ISO (\d{4}-W\d{2})\)")[0]
            det["practice_monitor"] = [_week_alerted(alert_set, pr, w) for pr, w in zip(g["practice_id"], wk)]
        else:
            det["practice_monitor"] = [False] * len(g)
        det = {l: pd.Series(v, index=g.index) for l, v in det.items()}
        anyd = pd.concat(det.values(), axis=1).any(axis=1)
        c = {"name": None, "unit": HOLDOUT_UNITS[cls], "records": int(len(g)), "injected": int(len(g)),
             "detected_by": {l: int(det[l].sum()) for l in LAYERS}, "detected_any": int(anyd.sum()), "missed": int((~anyd).sum()),
             "detected_row_only": int(det["row"].sum())}
        if cls == "H1":
            c["eligible"] = int(g["assessment_id"].isin(eligible_w).sum())
            c["eligible_note"] = "only animals with an earlier weight can be caught by the history layer"
        if cls == "H4":
            weeks = sorted(set(wk))
            c["weeks_injected"] = len(weeks)
            c["weeks_alerted"] = sum(1 for w in weeks if _week_alerted(alert_set, "P1", w))
            c["monitor_evidence"] = _monitor_evidence(obs, g, weeks, monitor_practice.alerts(obs))
            c["injected"], c["unit"] = len(weeks), "weeks"
            c["detected_any"], c["missed"] = c["weeks_alerted"], len(weeks) - c["weeks_alerted"]
        if cls == "H7":
            val = g["injected_value"].str.extract(r"\(([\d.]+) C\)")[0].astype(float)
            bins = [(42.5 + 0.5 * i, 43.0 + 0.5 * i) for i in range(6)]
            c["by_bin"] = {f"{lo:.1f}-{hi:.1f}": {"injected": int(((val >= lo) & ((val < hi) | (hi == 45.5) & (val <= hi))).sum()),
                                                  "detected": int((((val >= lo) & ((val < hi) | (hi == 45.5) & (val <= hi))) & anyd).sum())}
                           for lo, hi in bins}
        classes[cls] = c

    n_off = {l: {"flagged_total": len(layers[l]), "flagged_in_holdout": len(set(layers[l]) & holdout_asm),
                 "flagged_other": len(set(layers[l]) - holdout_asm)} for l in layers}
    off_alerts = mon[mon.alert.astype(bool)]
    n_off["practice_monitor"] = {"alert_windows": int(len(off_alerts)), "windows_evaluated": int(len(mon)),
                                 "alerts": off_alerts[["practice_id", "iso_week", "diff_c", "n"]].to_dict("records")}
    return {"seed": seed, "validator_version": validate.VALIDATOR_VERSION, "holdout_config": info, "classes": classes, "layer_flags": n_off,
            "thresholds_are_poc_choices": {"V023": "HR < RR", "V024": f"|weight change| > {checks_history.WEIGHT_CHANGE_PCT:g}% vs median of prior 365 days",
                                           "V025": "temperature, HR and RR all equal to previous visit",
                                           "V026": f"cat > {checks_species.CAT_MAX_KG:g} kg; dog outside {checks_species.DOG_RANGE_KG} kg",
                                           "monitor": f"{monitor_practice.WINDOW_WEEKS}-week window, >= {monitor_practice.MIN_READINGS} readings, |diff| > {monitor_practice.DIFF_C} C"}}


if __name__ == "__main__":
    pth = Paths()
    man = json.load(open(pth.snapshots / "ds_poc_0001" / "manifest.json"))
    print(json.dumps(reference_version_change(pth, man), indent=1))
