"""Shared helpers: paths, config loading, rounding, ids, hashing, age.

Everything that must be identical between pipeline stages (rounding rule, id
derivation, canonical JSON hashing) lives here so it exists exactly once.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[2]
SEED = 20260101  # reference spec §4: every random process uses this seed


# --------------------------------------------------------------------------- paths
def _default_data() -> Path:
    return Path(os.environ.get("INTAKE_DATA_DIR", ROOT / "data"))


@dataclass(frozen=True)
class Paths:
    """All file locations. Tests and experiments point `data` somewhere else."""

    data: Path = field(default_factory=_default_data)
    clinical_reference: Path = ROOT / "clinical_reference"
    config: Path = ROOT / "config"
    figures: Path = ROOT / "figures"
    tables: Path = ROOT / "tables"

    @property
    def raw(self) -> Path:
        return self.data / "raw"

    @property
    def ground_truth(self) -> Path:
        return self.data / "ground_truth"

    @property
    def canonical(self) -> Path:
        return self.data / "canonical"

    @property
    def quarantine(self) -> Path:
        return self.data / "quarantine"

    @property
    def snapshots(self) -> Path:
        return self.data / "snapshots"

    @property
    def reports(self) -> Path:
        return self.data / "reports"

    def ensure(self, *names: str) -> None:
        for n in names:
            getattr(self, n).mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------- config
def load_yaml(path: Path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_practices(paths: Paths) -> dict:
    return load_yaml(paths.config / "practices.yaml")


class Dictionary:
    """Feature dictionary (subset of reference spec §10) with PoC burden scores."""

    def __init__(self, raw: dict):
        self.features: list[dict] = raw["features"]
        self.by_id = {f["id"]: f for f in self.features}
        self.by_code = {f["code"]: f for f in self.features if f.get("code")}
        self.by_name = {f["name"]: f for f in self.features}

    @property
    def poc(self) -> list[dict]:
        return [f for f in self.features if f.get("poc")]

    def in_set(self, name: str) -> list[dict]:
        return [f for f in self.features if name in f["sets"]]

    def required_m2(self) -> list[dict]:
        """Required-field slots for E3: PoC-implemented raw features in M2 (spec §12.3)."""
        return [f for f in self.features if f.get("poc") and "M2" in f["sets"] and f["id"].startswith("F")]


def load_dictionary(paths: Paths) -> Dictionary:
    return Dictionary(load_yaml(paths.config / "feature_dictionary.yaml"))


# --------------------------------------------------------------------------- numbers
def round_half_up(x, dp: int) -> float:
    """Round half away from zero (reference spec §4); never banker's rounding."""
    if x is None:
        return math.nan
    x = float(x)
    if math.isnan(x):
        return math.nan
    q = Decimal(1).scaleb(-dp)
    return float(Decimal(repr(x)).quantize(q, rounding=ROUND_HALF_UP))


def fmt_num(x: float, dp: int) -> str:
    return f"{x:.{dp}f}"


# --------------------------------------------------------------------------- ids
_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"  # Crockford base32, lowercase


def det_id(prefix: str, *parts) -> str:
    """Deterministic ULID-shaped id: `<prefix>_` + 26 base32 characters.

    The spec asks for ULIDs; a PoC that must be byte-reproducible cannot use clock and
    entropy, so the 26 characters are derived from a hash of the identifying parts.
    """
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).digest()
    n = int.from_bytes(digest[:17], "big")
    chars = []
    for _ in range(26):
        chars.append(_ALPHABET[n & 31])
        n >>= 5
    return f"{prefix}_{''.join(reversed(chars))}"


# --------------------------------------------------------------------------- hashing
def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest_hash(manifest: dict) -> str:
    """SHA-256 over canonical JSON with `manifest_sha256` removed (design doc §6.5)."""
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    return sha256_bytes(canonical_json(body).encode("utf-8"))


def git_commit() -> str:
    """Commit of the code that produced a snapshot. `INTAKE_CODE_COMMIT` pins it (used by E5 so that a commit
    landing mid-experiment cannot masquerade as non-reproducibility)."""
    if os.environ.get("INTAKE_CODE_COMMIT"):
        return os.environ["INTAKE_CODE_COMMIT"]
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        )
        return out.stdout.strip()
    except Exception:  # not a git checkout
        return "unknown"


# --------------------------------------------------------------------------- time/age
def age_months(dob: date, cutoff: date) -> int:
    """Completed months (reference spec §4)."""
    return (cutoff.year - dob.year) * 12 + (cutoff.month - dob.month) - (1 if cutoff.day < dob.day else 0)


def fmt_ts(ts) -> str | None:
    """RFC 3339 with millisecond precision and Z (reference spec §4)."""
    if ts is None or pd.isna(ts):
        return None
    ts = pd.Timestamp(ts)
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    return ts.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ts.microsecond // 1000:03d}Z"


def utc(s) -> pd.Timestamp:
    ts = pd.Timestamp(s)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
