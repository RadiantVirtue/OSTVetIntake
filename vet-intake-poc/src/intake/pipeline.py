"""Run all pipeline stages in-process (used by tests and the E5 reproducibility experiment)."""
from __future__ import annotations

from . import adapter, generate, mapping, snapshot, standardise, validate
from .common import Paths


def run_all(paths: Paths | None = None, patients_per_practice: int | None = None,
            consultations_per_practice: int | None = None) -> dict:
    paths = paths or Paths()
    generate.generate(paths, patients_per_practice=patients_per_practice, consultations_per_practice=consultations_per_practice)
    adapter.run(paths)
    mapping.run(paths)
    validate.run(paths)
    standardise.run(paths)
    return snapshot.run(paths)


if __name__ == "__main__":
    m = run_all()
    print(m["manifest_sha256"])
