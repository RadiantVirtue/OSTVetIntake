"""`make train`: two clean retrains, one-input change, gate demo, registry guard. Writes s3/quality_s3.json, a table and report wording.

Labels are SYNTHETIC placeholders: no accuracy or other performance figure is computed for reporting anywhere here.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from intake.common import ROOT, Paths

from . import gate, registry, synth_labels
from .common import LABEL_SOURCE, code_state, sha256_file

INPUT_KEYS = ["dataset_manifest_sha256", "dataset_content_sha256", "split_hash", "label_file_sha256", "code_commit", "code_dirty", "code_diff_sha256", "lockfile_sha256", "clinical_reference_version",
              "validated_input_sha256", "feature_set", "representation", "label_source"]
SEED_DEMO = 20260606


def _run(tag: str, paths: Paths, features: Path, manifest: Path, labels: Path, validated: Path, uri: str, root: Path) -> dict:
    out = root / tag
    cmd = [sys.executable, "-m", "train.train_run", "--features", str(features), "--manifest", str(manifest), "--labels", str(labels),
           "--out", str(out), "--tag", tag, "--tracking-uri", uri, "--experiment", "s3-reproducibility",
           "--validated-sha256", sha256_file(validated)]
    subprocess.run(cmd, check=True, cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONHASHSEED": "0"}, stdout=subprocess.DEVNULL)
    return json.load(open(out / "summary.json"))


def _run_params(uri: str, run_id: str) -> dict:
    r = registry.client(uri).get_run(run_id)
    return {**r.data.params, **{f"tag.{k}": v for k, v in r.data.tags.items() if k in ("label_source", "repro_run")}}


def lineage_diff(uri: str, a: dict, b: dict) -> dict:
    """Compare two tracked runs by logged inputs and outputs, never by run id or timestamp."""
    pa, pb = _run_params(uri, a["run_id"]), _run_params(uri, b["run_id"])
    keys = sorted((set(pa) | set(pb)) - {"tag.repro_run"})
    changed = [k for k in keys if pa.get(k) != pb.get(k)]
    return {"inputs_changed": [k for k in changed if k in INPUT_KEYS],
            "outputs_changed": [k for k in changed if k not in INPUT_KEYS]}


def _demo_sets(rec: pd.DataFrame) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(SEED_DEMO)
    pool = rec[["label", "rec"]].reset_index(drop=True)
    l3 = pool.index[pool["label"] == "L3"].to_numpy()
    keep3 = rng.choice(l3, 50, replace=False)
    rest = pool.index[pool["label"] != "L3"].to_numpy()
    keep_rest = rng.choice(rest, int(round(len(rest) * 50 / len(l3))), replace=False)
    return {"n50": pool.loc[np.sort(np.concatenate([keep3, keep_rest]))], "ge150": pool}


def main() -> None:
    state = code_state()
    if state["dirty"] and os.environ.get("TRAIN_ALLOW_DIRTY") != "1":
        sys.exit("refusing to train: code or configuration has uncommitted changes, so the recorded code commit would not describe the code that "
                 "trained the models. Commit first, or set TRAIN_ALLOW_DIRTY=1 to log dirty=true with a hash of the changes.")
    # a commit landing mid-run must not look like non-reproducibility: every child process records this state
    os.environ.update(INTAKE_CODE_COMMIT=state["commit"], INTAKE_CODE_DIRTY="1" if state["dirty"] else "0", INTAKE_CODE_DIFF_SHA256=state["diff_sha256"])
    paths = Paths()
    data, s3 = paths.data, ROOT / "s3"
    exp = data / "experiments" / "ref_0.2.0" / "data"
    if not (exp / "snapshots").exists():
        sys.exit("run `make report` first: the 0.2.0 reference snapshot comes from the reference-change experiment")
    for d in (data / "train", data / "mlruns", data / "labels", s3):
        shutil.rmtree(d, ignore_errors=True)
    s3.mkdir()
    uri = f"file:{data / 'mlruns'}"
    root = data / "train"

    snap = next(paths.snapshots.glob("*/features.parquet")).parent
    labels = synth_labels.write_labels(snap / "features.parquet", data / "labels" / "synthetic_labels.parquet")
    validated = paths.canonical / "validated.parquet"
    r1 = _run("run1", paths, snap / "features.parquet", snap / "manifest.json", labels, validated, uri, root)
    r2 = _run("run2", paths, snap / "features.parquet", snap / "manifest.json", labels, validated, uri, root)

    snap2 = next((exp / "snapshots").glob("*/features.parquet")).parent
    labels2 = synth_labels.write_labels(snap2 / "features.parquet", data / "labels" / "synthetic_labels_ref0.2.0.parquet")
    r3 = _run("run3_ref0.2.0", paths, snap2 / "features.parquet", snap2 / "manifest.json", labels2, exp / "canonical" / "validated.parquet", uri, root)

    sel = r1["selected"]
    cmp12 = {k: {"run1": r1["candidates"][k]["model_bundle_sha256"], "run2": r2["candidates"][k]["model_bundle_sha256"],
                 "files_identical": r1["candidates"][k]["artifact_sha256"] == r2["candidates"][k]["artifact_sha256"]} for k in r1["candidates"]}
    identical = all(v["files_identical"] for v in cmp12.values()) and r1["selected"] == r2["selected"]
    diff13 = {k: lineage_diff(uri, r1["candidates"][k], r3["candidates"][k]) for k in r1["candidates"]}
    diff12 = {k: lineage_diff(uri, r1["candidates"][k], r2["candidates"][k]) for k in r1["candidates"]}

    # release gate demo (spec 21.3 subset) on the selected system's recommendations
    rec = pd.read_parquet(root / "run1" / "recommendations.parquet")
    real = {s: gate.gate_check(rec[rec["split"] == s]) for s in ("external_test", "temporal_test")}
    demo = {k: gate.gate_check(v) for k, v in _demo_sets(rec).items()}
    all_pass = all(v["status"] == "PASS" and not v["not_evaluated"] for v in real.values())

    # registry
    c = registry.client(uri)
    name = f"triage-{sel}"
    ver = registry.register_candidate(c, name, r1["selected_run_id"])
    registry.set_gate_tags(c, name, ver, {
        "gate_external_test": real["external_test"]["reason"], "gate_temporal_test": real["temporal_test"]["reason"],
        "gate_demo_50_urgent": demo["n50"]["reason"], "gate_demo_ge150_urgent": demo["ge150"]["status"],
        "gates_passed": "true" if all_pass else "false"})
    refusals = {}

    def attempt(label, n, v):
        try:
            registry.promote(c, n, v)
            refusals[label] = {"refused": False}
        except registry.PromotionRefused as e:
            refusals[label] = {"refused": True, "reasons": e.reasons, "message": str(e)}
    attempt("selected_candidate_as_gated", name, ver)
    chk = "triage-mechanism-check"                                       # tag mechanism only: tags are set by this script, not by evaluation
    v_a = registry.register_candidate(c, chk, r1["selected_run_id"])
    registry.set_gate_tags(c, chk, v_a, {"gates_passed": "true"})
    attempt("gates_passed_true_but_no_clinical_approval", chk, v_a)
    v_b = registry.register_candidate(c, chk, r1["selected_run_id"])
    registry.set_gate_tags(c, chk, v_b, {"gates_passed": "false", "clinical_approval": "approver-0001"})
    attempt("approval_present_but_gates_not_passed", chk, v_b)

    import lightgbm, sklearn
    q = {"label_source": LABEL_SOURCE, "synthetic": True,
         "note": "Synthetic placeholder labels. No accuracy or other performance figure is computed for reporting.",
         "feature_set": "M2", "representation": "B", "selected_candidate": sel, "tracking_store": "local MLflow file store (managed MLflow in production)",
         "versions": {"lightgbm": lightgbm.__version__, "scikit-learn": sklearn.__version__, "numpy": np.__version__, "pandas": pd.__version__},
         "inputs": {"dataset_manifest_sha256": r1["dataset_manifest_sha256"], "dataset_content_sha256": r1["dataset_content_sha256"], "split_hash": r1["split_hash"], "label_file_sha256": r1["label_file_sha256"],
                    "code_commit": state["commit"], "code_dirty": state["dirty"], "code_diff_sha256": state["diff_sha256"], "lockfile_sha256": sha256_file(ROOT / "requirements.txt"),
                    "clinical_reference_version": r1["clinical_reference_version"]},
         "splits": r1["split_info"],
         "reproducibility": {"identical": identical, "candidates": cmp12, "run_diff_run1_vs_run2": diff12},
         "reference_change": {"old_version": r1["clinical_reference_version"], "new_version": r3["clinical_reference_version"],
                              "old_dataset_manifest_sha256": r1["dataset_manifest_sha256"], "new_dataset_manifest_sha256": r3["dataset_manifest_sha256"],
                              "old_dataset_content_sha256": r1["dataset_content_sha256"], "new_dataset_content_sha256": r3["dataset_content_sha256"],
                              "label_file_sha256_same": r1["label_file_sha256"] == r3["label_file_sha256"], "split_hash_same": r1["split_hash"] == r3["split_hash"],
                              "selected_new": r3["selected"],
                              "model_bundle_sha256": {k: {"before": r1["candidates"][k]["model_bundle_sha256"], "after": r3["candidates"][k]["model_bundle_sha256"],
                                                          "changed": r1["candidates"][k]["model_bundle_sha256"] != r3["candidates"][k]["model_bundle_sha256"]} for k in r1["candidates"]},
                              "lineage_diff_run1_vs_run3": diff13},
         "release_gate": {"real_test_sets": real, "demo_sets": demo,
                          "demo_note": "Demo sets are drawn from all eligible rows, including development rows: they exercise the gate mechanism and are not evaluations.",
                          "gates_passed_tag": "true" if all_pass else "false"},
         "registry": {"model": name, "version": ver, "stage": "candidate", "tags": c.get_model_version(name, ver).tags, "promotion_attempts": refusals}}
    (s3 / "quality_s3.json").write_text(json.dumps(q, indent=1, sort_keys=True, ensure_ascii=False, default=str), encoding="utf-8")
    from .outputs import write_outputs
    write_outputs(q, s3)
    print("wrote", s3)
    if not identical:
        sys.exit("retraining was NOT byte-identical")


if __name__ == "__main__":
    main()
