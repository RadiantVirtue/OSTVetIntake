"""Section 3 PoC tests: identical retraining, release gate, registry guard, synthetic-label tagging, encoder conformance."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from train import encode, gate, registry, splits, synth_labels  # noqa: E402
from train.common import LABEL_SOURCE, wilson  # noqa: E402

SNAP = ROOT / "data" / "snapshots" / "ds_poc_0001"
needs_data = pytest.mark.skipif(not (SNAP / "features.parquet").exists(), reason="run `make pipeline` first")


def _frame(n3, n_other=400, hit=1.0, seed=0):
    rng = np.random.default_rng(seed)
    lab = ["L3"] * n3 + ["L2"] * n_other
    rec = ["L3" if (i < n3 and rng.random() < hit) else "L2" for i in range(len(lab))]
    return pd.DataFrame({"label": lab, "rec": rec})


def test_wilson_spec_check_values():
    """Spec 17.4: 49/50 gives a lower bound of 0.895; 140/142 first reaches 0.95."""
    assert abs(wilson(49, 50)[0] - 0.895) < 0.001
    assert wilson(140, 142)[0] >= 0.95 > wilson(139, 141)[0]


def test_gate_blocks_at_50_and_evaluates_at_150():
    g50 = gate.gate_check(_frame(50))
    assert g50["status"] == "BLOCKED" and g50["reason"] == "BLOCKED: insufficient evidence (50 < 150)"
    g = gate.gate_check(_frame(150))
    assert g["status"] == "PASS" and set(g["gates"].values()) == {"pass"}
    assert "recall" not in json.dumps(g).replace("l3_recall", "")           # pass/fail only: no rates exposed
    bad = gate.gate_check(_frame(200, hit=0.9, seed=1))
    assert bad["status"] == "FAIL" and bad["gates"]["l3_recall"] == "fail"
    assert gate.gate_check(_frame(150))["not_evaluated"], "unimplemented gates must be listed, never silently passed"


def _store(tmp_path):
    import mlflow
    uri = f"file:{tmp_path / 'mlruns'}"
    mlflow.set_tracking_uri(uri)
    mlflow.set_experiment("t")
    with mlflow.start_run() as r:
        mlflow.set_tag("label_source", LABEL_SOURCE)
    return uri, r.info.run_id


def test_promotion_refused_without_tags_and_allowed_with_both(tmp_path):
    uri, rid = _store(tmp_path)
    c = registry.client(uri)
    v = registry.register_candidate(c, "m", rid)
    assert c.get_model_version("m", v).tags["stage"] == "candidate"
    with pytest.raises(registry.PromotionRefused) as e:
        registry.promote(c, "m", v)
    assert len(e.value.reasons) == 2
    registry.set_gate_tags(c, "m", v, {"gates_passed": "true"})
    with pytest.raises(registry.PromotionRefused) as e:                      # approval still missing
        registry.promote(c, "m", v)
    assert e.value.reasons == ["tag clinical_approval is missing"]
    registry.set_gate_tags(c, "m", v, {"gates_passed": "false", "clinical_approval": "approver-1"})
    with pytest.raises(registry.PromotionRefused):                           # gates not passed
        registry.promote(c, "m", v)
    registry.set_gate_tags(c, "m", v, {"gates_passed": "true"})
    registry.promote(c, "m", v)
    assert c.get_model_version("m", v).tags["stage"] == "production"


def test_encoder_column_counts():
    assert len(encode.columns("M1")) == 57                                    # AT-13 / spec 12.3 check value
    assert len(encode.columns("M2")) == 74
    assert encode.columns("M1")[:3] == ["breed_group=dog_small", "breed_group=dog_medium", "breed_group=dog_large"]


@needs_data
def test_encoder_shape_independent_of_data():
    f = pd.read_parquet(SNAP / "features.parquet")
    assert encode.encode(f, "M2").shape == (len(f), 74)
    assert encode.encode(f.head(5), "M2").shape == (5, 74)


@needs_data
def test_labels_deterministic_and_tagged(tmp_path):
    a = synth_labels.write_labels(SNAP / "features.parquet", tmp_path / "a.parquet")
    b = synth_labels.write_labels(SNAP / "features.parquet", tmp_path / "b.parquet")
    assert a.read_bytes() == b.read_bytes()
    lab = pd.read_parquet(a)
    assert set(lab["label_source"]) == {LABEL_SOURCE} and set(lab["label"]) == {"L1", "L2", "L3"}


@needs_data
def test_splits_follow_spec_and_animals_stay_together():
    f = pd.read_parquet(SNAP / "features.parquet")
    s1, info = splits.assign(f)
    s2, _ = splits.assign(f)
    pd.testing.assert_frame_equal(s1, s2)
    assert len(info["external_practices"]) == 1                               # ceil(0.15 * 5)
    dev = s1[s1["split"].isin(["train", "validation"])]
    assert (dev.groupby("patient_ref")["fold"].nunique() == 1).all()
    assert set(dev.loc[dev["split"] == "validation", "fold"]) == {4}
    ext = s1[s1["split"] == "external_test"]["practice_id"].unique()
    assert not set(ext) & set(s1[s1["split"].isin(["train", "validation", "temporal_test"])]["practice_id"])
    tmp = s1[s1["split"] == "temporal_test"]["patient_ref"]
    assert not set(tmp) & set(dev["patient_ref"])


@needs_data
def test_two_fresh_processes_give_identical_model_files(tmp_path):
    labels = synth_labels.write_labels(SNAP / "features.parquet", tmp_path / "labels.parquet")
    import hashlib
    val = hashlib.sha256((ROOT / "data" / "canonical" / "validated.parquet").read_bytes()).hexdigest()
    hashes = []
    for i in (1, 2):
        out = tmp_path / f"run{i}"
        subprocess.run([sys.executable, "-m", "train.train_run", "--features", str(SNAP / "features.parquet"), "--manifest", str(SNAP / "manifest.json"),
                        "--labels", str(labels), "--out", str(out), "--tag", f"r{i}", "--tracking-uri", f"file:{tmp_path / 'mlruns'}",
                        "--experiment", "t", "--validated-sha256", val],
                       check=True, cwd=ROOT, env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin", "INTAKE_CODE_COMMIT": "test", "INTAKE_CODE_DIRTY": "0"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        s = json.load(open(out / "summary.json"))
        hashes.append({k: v["artifact_sha256"] for k, v in s["candidates"].items()})
    assert hashes[0] == hashes[1] and hashes[0]["M2-B-GBM"] and hashes[0]["M2-B-LR"]
    import mlflow
    runs = mlflow.MlflowClient(f"file:{tmp_path / 'mlruns'}").search_runs([mlflow.MlflowClient(f"file:{tmp_path / 'mlruns'}").get_experiment_by_name("t").experiment_id])
    assert len(runs) == 6 and all(r.data.tags["label_source"] == "synthetic_placeholder" for r in runs)


def test_quality_s3_matches_claims():
    p = ROOT / "s3" / "quality_s3.json"
    if not p.exists():
        pytest.skip("run `make train` first")
    q = json.load(open(p))
    assert q["reproducibility"]["identical"] and q["label_source"] == LABEL_SOURCE
    sel = q["selected_candidate"]
    assert q["reference_change"]["model_bundle_sha256"][sel]["changed"]
    assert set(q["reference_change"]["lineage_diff_run1_vs_run3"][sel]["inputs_changed"]) <= {"clinical_reference_version", "dataset_manifest_sha256", "dataset_content_sha256"}
    assert q["release_gate"]["demo_sets"]["n50"]["status"] == "BLOCKED"
    assert all(v["refused"] for v in q["registry"]["promotion_attempts"].values())
    assert q["registry"]["tags"]["gates_passed"] == "false"
    assert q["inputs"]["code_dirty"] is False and q["inputs"]["code_commit"] != "unknown"
    # no performance figures are stored: no metric-like keys anywhere in the report
    def keys(o):
        if isinstance(o, dict):
            for k, v in o.items():
                yield str(k).lower()
                yield from keys(v)
    bad = {"accuracy", "auc", "recall", "precision", "coverage", "log_loss", "logloss", "f1"}
    assert not [k for k in keys(q) if any(b in k.replace("l3_recall", "") for b in bad)]


def test_code_state_reports_dirty_and_hash(tmp_path):
    from train.common import code_state
    repo = tmp_path / "r"
    (repo / "src").mkdir(parents=True)
    run = lambda *a: subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True)
    run("init", "-q"); run("config", "user.email", "t@t"); run("config", "user.name", "t")
    (repo / "src" / "a.py").write_text("x = 1\n")
    run("add", "."); run("commit", "-qm", "c")
    clean = code_state(repo)
    assert clean["dirty"] is False and clean["diff_sha256"] == ""
    (repo / "src" / "a.py").write_text("x = 2\n")
    d1 = code_state(repo)
    assert d1["dirty"] and d1["diff_sha256"] and d1["commit"] == clean["commit"]
    (repo / "src" / "new.py").write_text("y = 1\n")                      # untracked code also counts
    assert code_state(repo)["diff_sha256"] != d1["diff_sha256"]
    (repo / "outputs.txt").write_text("generated")                       # generated output outside code paths does not
    (repo / "src" / "new.py").unlink(); (repo / "src" / "a.py").write_text("x = 1\n")
    assert code_state(repo)["dirty"] is False


def test_run_all_refuses_dirty_tree(monkeypatch):
    from train import run_all
    monkeypatch.delenv("TRAIN_ALLOW_DIRTY", raising=False)
    for k in ("INTAKE_CODE_COMMIT", "INTAKE_CODE_DIRTY", "INTAKE_CODE_DIFF_SHA256"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(run_all, "code_state", lambda: {"commit": "abc", "dirty": True, "diff_sha256": "d"})
    with pytest.raises(SystemExit) as e:
        run_all.main()
    assert "refusing to train" in str(e.value)


@needs_data
def test_content_hash_ignores_commit_and_layout(tmp_path):
    """The manifest hash includes code_commit; the dataset content hash must not change with it, nor with parquet byte layout."""
    from train.common import content_sha256
    f = pd.read_parquet(SNAP / "features.parquet")
    f.to_parquet(tmp_path / "x.parquet", index=False, compression="gzip")
    assert content_sha256(f) == content_sha256(pd.read_parquet(tmp_path / "x.parquet"))
    assert content_sha256(f) == content_sha256(f.sample(frac=1, random_state=1))
    m = json.load(open(SNAP / "manifest.json"))
    assert "code_commit" in m                                              # why the manifest hash moves with every commit
    g = f.copy(); g.loc[g.index[0], "temp_dev_high"] = 9.0
    assert content_sha256(g) != content_sha256(f)
