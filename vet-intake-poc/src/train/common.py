from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
from pathlib import Path

LABEL_SOURCE = "synthetic_placeholder"
SALT = "vet-triage-split-v1"                     # reference spec 17.2
SEED_LABELS = 20260505
SEED_MODEL = 20260101
LEVELS = ["L1", "L2", "REVIEW", "L3"]            # severity order (Appendix A)
L1_ELIGIBLE = {"cg01_preventive_routine", "cg02_post_procedure_recheck", "cg03_weight_nutrition", "cg07_skin_ear", "cg13_dental_oral"}  # 7.4


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path | str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canon(obj) -> str:
    """Canonical JSON: sorted keys, compact separators, repr floats. Used for every model artifact so bytes are reproducible."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


CODE_PATHS = ["src", "tests", "config", "clinical_reference", "requirements.txt", "Makefile", "dvc.yaml"]


def code_state(root: Path | None = None) -> dict:
    """Commit of the code, whether the code tree has uncommitted changes, and a hash of those changes (tracked diff + untracked file contents).

    Only code and configuration paths count; generated outputs (data, results, h4, s3) do not. The INTAKE_CODE_* environment variables
    pass the orchestrator's state to child processes so every run in one session records the same state.
    """
    if os.environ.get("INTAKE_CODE_COMMIT") and "INTAKE_CODE_DIRTY" in os.environ:
        return {"commit": os.environ["INTAKE_CODE_COMMIT"], "dirty": os.environ["INTAKE_CODE_DIRTY"] == "1",
                "diff_sha256": os.environ.get("INTAKE_CODE_DIFF_SHA256", "")}
    root = root or Path(__file__).resolve().parents[2]

    def git(*a):
        return subprocess.run(["git", *a], cwd=root, capture_output=True, check=True).stdout

    commit = os.environ.get("INTAKE_CODE_COMMIT") or git("rev-parse", "HEAD").decode().strip()
    paths = [p for p in CODE_PATHS if (root / p).exists()]
    status = git("status", "--porcelain", "--untracked-files=all", "--", *paths).decode()
    dirty = bool(status.strip())
    h = hashlib.sha256()
    if dirty:
        h.update(git("diff", "HEAD", "--", *paths))
        for line in sorted(status.splitlines()):
            if line.startswith("??"):
                f = root / line[3:]
                h.update(line.encode() + (f.read_bytes() if f.is_file() else b""))
    return {"commit": commit, "dirty": dirty, "diff_sha256": h.hexdigest() if dirty else ""}


def content_sha256(df) -> str:
    """Hash of the table's values, independent of parquet byte layout, writer metadata and any commit or timestamp."""
    d = df.sort_values("assessment_id").reset_index(drop=True)
    return sha256_bytes(d.to_csv(index=False, na_rep="<NA>").encode())
