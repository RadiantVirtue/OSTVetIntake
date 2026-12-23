"""Cutoff filter, snapshot, manifest and hash (reference spec §9.1, §15.1; design doc §6.5)."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .common import (Paths, git_commit, load_practices, manifest_hash, sha256_file)
from .reference import load_reference

SCHEMA_VERSION = "poc-1.0.0"


def apply_cutoff(obs: pd.DataFrame, asm: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Keep an observation iff measured_at <= cutoff AND first_available_at <= cutoff (spec §9.1, V014).

    Returns (visible, excluded). Observations without timestamps (explicit missing slots) are always visible.
    """
    cutoff = obs["assessment_id"].map(asm.set_index("assessment_id")["cutoff_at"])
    late_measured = obs["measured_at"].notna() & (obs["measured_at"] > cutoff)
    late_entered = obs["first_available_at"].notna() & (obs["first_available_at"] > cutoff)
    drop = late_measured | late_entered
    excluded = obs[drop].copy()
    excluded["rule_id"] = "V014"
    excluded["cutoff_at"] = cutoff[drop]
    excluded["reason"] = "first_available_at after cutoff"
    excluded.loc[late_measured[drop], "reason"] = "measured_at after cutoff"
    return obs[~drop].copy(), excluded


def leakage_violations(features: pd.DataFrame, excluded: pd.DataFrame) -> pd.DataFrame:
    """Excluded observations whose value nevertheless appears in the snapshot (must be empty)."""
    from .standardise import VALUE_COLUMN

    f = features.set_index("assessment_id")
    bad = []
    for r in excluded.itertuples():
        col = VALUE_COLUMN.get(r.feature_id)
        if col and r.assessment_id in f.index and pd.notna(f.at[r.assessment_id, col]):
            bad.append((r.assessment_id, r.feature_id, col))
    return pd.DataFrame(bad, columns=["assessment_id", "feature_id", "column"])


def build_snapshot(standardised: pd.DataFrame, failures: pd.DataFrame, excluded: pd.DataFrame, paths: Paths,
                   dataset_id: str, out_dir: Path | None = None, reference_version: str | None = None) -> dict:
    """Write features.parquet and manifest.json; returns the manifest."""
    ref_version = reference_version or load_reference(paths.clinical_reference).version
    quarantined = set(failures["assessment_id"])
    features = standardised[~standardised["assessment_id"].isin(quarantined)].sort_values("assessment_id").reset_index(drop=True)
    bad = leakage_violations(features, excluded)
    if len(bad):
        raise AssertionError(f"{len(bad)} post-cutoff values reached the snapshot, e.g. {bad.head(3).to_dict('records')}")

    out_dir = Path(out_dir or paths.snapshots / dataset_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    fpath = out_dir / "features.parquet"
    features.to_parquet(fpath, index=False, engine="pyarrow", compression="zstd")   # fixed row and column order -> stable bytes

    manifest = {
        "dataset_id": dataset_id,
        "created_by": "vet-intake-poc",
        "schema_version": SCHEMA_VERSION,
        "clinical_reference_version": ref_version,
        "code_commit": git_commit(),
        "practices": sorted(features["practice_id"].unique().tolist()),
        "rows": int(len(features)),
        "quarantined": int(len(quarantined)),
        "quarantined_by_rule": {k: int(v) for k, v in failures.groupby("rule_id")["assessment_id"].nunique().items()},
        "excluded_post_cutoff_values": int(len(excluded)),
        "files": [{"path": "features.parquet", "sha256": sha256_file(fpath)}],
    }
    manifest["manifest_sha256"] = manifest_hash(manifest)
    with open(out_dir / "manifest.json", "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, sort_keys=True, ensure_ascii=False)
        fh.write("\n")
    return manifest


def run(paths: Paths | None = None, reference_version: str | None = None) -> dict:
    paths = paths or Paths()
    std = pd.read_parquet(paths.canonical / "standardised.parquet")
    failures = pd.read_parquet(paths.canonical / "validation_failures.parquet")
    excluded = pd.read_parquet(paths.canonical / "excluded_post_cutoff.parquet")
    dataset_id = load_practices(paths)["run"]["dataset_id"]
    return build_snapshot(std, failures, excluded, paths, dataset_id, reference_version=reference_version)


def main():
    m = run()
    print(f"snapshot {m['dataset_id']}: {m['rows']} rows, {m['quarantined']} quarantined, "
          f"{m['excluded_post_cutoff_values']} post-cutoff values excluded; manifest_sha256 {m['manifest_sha256'][:16]}…")


if __name__ == "__main__":
    main()
