"""One training run: snapshot + labels -> splits -> M0, M2-B-LR and M2-B-GBM -> tracked MLflow runs. Run as a fresh process each time.

Reports no performance figures. Validation metrics are used internally for threshold choice and candidate selection (spec 19, 20.2) only.
"""
from __future__ import annotations

import argparse
import json
import shutil
import warnings
from pathlib import Path

import mlflow
import numpy as np
import pandas as pd

from intake.common import ROOT

from . import encode, models, rules, splits
from .common import L1_ELIGIBLE, LABEL_SOURCE, canon, code_state, content_sha256, sha256_bytes, sha256_file

warnings.filterwarnings("ignore")
FEATURE_SET, REPRESENTATION = "M2", "B"


def build_frame(features: pd.DataFrame, labels: pd.DataFrame) -> pd.DataFrame:
    assert set(labels["label_source"]) == {LABEL_SOURCE}, "labels must carry label_source = synthetic_placeholder"
    f = features.merge(labels[["assessment_id", "revision", "label"]], on=["assessment_id", "revision"], how="left", validate="one_to_one")
    return f.sort_values("assessment_id").reset_index(drop=True)


def eligible(f: pd.DataFrame) -> pd.Series:
    """17.1 model dataset. No red-flag or RV rules exist in the PoC; quarantined rows never reach the snapshot."""
    return f["species"].isin(["dog", "cat"]) & (f["age_months"].fillna(-1) >= 2) & f["label"].isin(["L1", "L2", "L3"])


def run(args) -> dict:
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    features = pd.read_parquet(args.features)
    labels = pd.read_parquet(args.labels)
    manifest = json.load(open(args.manifest))
    f = build_frame(features, labels)
    sp, sp_info = splits.assign(f)
    sp.to_parquet(out / "splits.parquet", index=False, compression="zstd")
    split_hash = splits.split_hash(sp)
    f = f.merge(sp[["assessment_id", "split", "fold"]], on="assessment_id", how="left")
    f = f[eligible(f)].reset_index(drop=True)

    X = encode.encode(f, FEATURE_SET)
    cols = encode.columns(FEATURE_SET)
    assert X.shape[1] == len(cols)
    mono = encode.monotone_constraints(cols)
    y2, y3 = f["label"].isin(["L2", "L3"]).to_numpy().astype(int), (f["label"] == "L3").to_numpy().astype(int)
    tr, va = (f["split"] == "train").to_numpy(), (f["split"] == "validation").to_numpy()
    fold = f["fold"].to_numpy()

    cands = {}
    for name, alg in (("M2-B-LR", "LR"), ("M2-B-GBM", "GBM")):
        arts, hp = {}, {}
        for tag, y in (("q2", y2), ("q3", y3)):
            if alg == "LR":
                arts[tag], hp[tag] = models.fit_lr(X[tr], y[tr], fold[tr], cols)
            else:
                arts[tag], hp[tag] = models.fit_gbm(X[tr], y[tr], fold[tr], cols, mono)
        raw = {t: models.predict(arts[t], X) for t in ("q2", "q3")}
        cal = {t: models.platt_fit(raw[t][va], (y2 if t == "q2" else y3)[va]) for t in ("q2", "q3")}
        q = {t: models.platt_apply(cal[t], raw[t]) for t in ("q2", "q3")}
        th = models.thresholds(q["q2"][va], q["q3"][va], f.loc[va, "label"].to_numpy())
        cands[name] = dict(alg=alg, arts=arts, hp=hp, cal=cal, q=q, th=th)

    # selection on VALIDATION (spec 20.2, steps 2-3; the validation-gate and M0-benefit steps are not applied to synthetic labels)
    sel_rows = []
    for name, c in cands.items():
        if c["th"]["t3"] is None:
            continue
        lvl = rules.combine(pd.Series(rules.model_level(c["q"]["q2"][va], c["q"]["q3"][va], c["th"])), f.loc[va, "complaint_group"].reset_index(drop=True))
        sel_rows.append((-round(float((lvl == "L1").mean()), 2), round(float((lvl == "REVIEW").mean()), 2), len(cols), name))
    selected = sorted(sel_rows)[0][-1] if sel_rows else None

    meta_common = {"label_source": LABEL_SOURCE, "feature_set": FEATURE_SET, "representation": REPRESENTATION, "columns": len(cols),
                   "clinical_reference_version": manifest["clinical_reference_version"]}
    lock_sha = sha256_file(ROOT / "requirements.txt")
    state = code_state()
    code_commit = state["commit"]
    mlflow.set_tracking_uri(args.tracking_uri)
    mlflow.set_experiment(args.experiment)
    content_sha = content_sha256(features)
    summary = {"tag": args.tag, "dataset_content_sha256": content_sha, "selected": selected, "split_hash": split_hash, "split_info": sp_info,
               "label_file_sha256": sha256_file(args.labels), "dataset_manifest_sha256": manifest["manifest_sha256"],
               "clinical_reference_version": manifest["clinical_reference_version"], "candidates": {}}

    def log_run(name, files: dict[str, bytes], params: dict):
        d = out / name
        d.mkdir()
        hashes = {}
        for fn, b in sorted(files.items()):
            (d / fn).write_bytes(b)
            hashes[fn] = sha256_bytes(b)
        bundle = sha256_bytes("\n".join(f"{k}:{v}" for k, v in sorted(hashes.items())).encode())
        with mlflow.start_run(run_name=f"{args.tag}-{name}") as r:
            mlflow.set_tags({"label_source": LABEL_SOURCE, "repro_run": args.tag, "candidate": name, "synthetic": "true"})
            P = {"dataset_manifest_sha256": manifest["manifest_sha256"], "dataset_content_sha256": content_sha, "split_hash": split_hash, "label_file_sha256": summary["label_file_sha256"],
                 "code_commit": code_commit, "code_dirty": str(state["dirty"]).lower(), "code_diff_sha256": state["diff_sha256"], "lockfile_sha256": lock_sha, "clinical_reference_version": manifest["clinical_reference_version"],
                 "validated_input_sha256": args.validated_sha256, "feature_set": FEATURE_SET, "representation": REPRESENTATION,
                 "label_source": LABEL_SOURCE, "model_bundle_sha256": bundle, **params}
            P.update({f"artifact_sha256.{k}": v for k, v in hashes.items()})
            mlflow.log_params({k: (str(v) if not isinstance(v, str) else v) for k, v in P.items()})
            mlflow.log_artifacts(str(d))
            rid = r.info.run_id
        return {"run_id": rid, "artifact_sha256": hashes, "model_bundle_sha256": bundle, "params": P}

    m0_desc = {"rule": "reference spec 6.4 (PoC fields only)", "l1_eligible": sorted(L1_ELIGIBLE), **meta_common}
    summary["candidates"]["M0"] = log_run("M0", {"rules.json": canon(m0_desc).encode()}, {"algorithm": "rules_only"})
    for name, c in cands.items():
        th = c["th"]
        files = models.artifact_files(name, c["arts"]["q2"], c["arts"]["q3"], c["cal"], th, {**meta_common, "candidate": name})
        hp = {f"{t}.{k}": v for t in ("q2", "q3") for k, v in c["hp"][t].items() if not k.startswith("cv_")}
        params = {"algorithm": c["alg"], **hp, "t1": th["t1"], "t3": th["t3"], "t3_low": th["t3_low"]}
        summary["candidates"][name] = log_run(name, files, params)
        summary["candidates"][name]["thresholds"] = th

    if selected:                                   # recommendations of the selected system, for the gate demo (run 1 only uses them)
        c = cands[selected]
        lvl = pd.Series(rules.model_level(c["q"]["q2"], c["q"]["q3"], c["th"]), index=f.index)
        f["rec"] = rules.combine(lvl, f["complaint_group"])
        f[["assessment_id", "practice_id", "split", "label", "rec", "complaint_group"]].to_parquet(out / "recommendations.parquet", index=False)
        summary["selected_run_id"] = summary["candidates"][selected]["run_id"]
    (out / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True, default=str))
    return summary


def main():
    ap = argparse.ArgumentParser()
    for a in ("features", "manifest", "labels", "out", "tag", "tracking_uri", "experiment", "validated_sha256"):
        ap.add_argument("--" + a.replace("_", "-"), required=True, dest=a)
    s = run(ap.parse_args())
    print(json.dumps({k: s[k] for k in ("tag", "selected", "split_hash", "dataset_manifest_sha256")}))


if __name__ == "__main__":
    main()
