"""Shared fixtures: tiny hand-built observation frames and a small end-to-end run."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from intake.adapter import ASSESSMENT_COLUMNS, OBS_COLUMNS  # noqa: E402
from intake.common import Paths, load_dictionary  # noqa: E402
from intake.mapping import MapContext  # noqa: E402
from intake.observations import OBSERVATION_COLUMNS  # noqa: E402
from intake.reference import load_reference  # noqa: E402

CUTOFF = "2026-05-03T09:14:40Z"


@pytest.fixture(scope="session")
def paths():
    return Paths()


@pytest.fixture(scope="session")
def ref(paths):
    return load_reference(paths.clinical_reference)


@pytest.fixture(scope="session")
def dictionary(paths):
    return load_dictionary(paths)


@pytest.fixture(scope="session")
def ctx(paths, ref):
    return MapContext.load(paths, ref)


def asm_frame(*ids, cutoff=CUTOFF, practice="P1", patient="P1-PAT-1"):
    rows = [dict(assessment_id=a, revision=1, practice_id=practice, consultation_ref=f"{practice}-CON-1", patient_ref=patient,
                 linked_encounter_id="enc_x", started_at=pd.Timestamp(cutoff) - pd.Timedelta(minutes=12),
                 cutoff_at=pd.Timestamp(cutoff), source_record_version=1, patient_found=True, patients_in_consultation=1)
            for a in ids]
    return pd.DataFrame(rows, columns=ASSESSMENT_COLUMNS)


def obs_frame(rows: list[dict]) -> pd.DataFrame:
    """Observation records with sensible defaults; `rows` need feature_id and whatever differs."""
    out = []
    for i, r in enumerate(rows):
        d = dict(observation_id=f"obs_{i:04d}", assessment_id="A1", revision=1, practice_id="P1", patient_ref="P1-PAT-1",
                 feature_id="F01", feature_name="x", value=None, value_num=np.nan, raw_value=None, raw_unit=None,
                 status="present", status_reason="", source="nurse_entry", reporter_role="rvn", method=None, context="",
                 scale_max=np.nan, unit_resolution="n/a", mapping_flag="", rule_ids="",
                 measured_at="2026-05-03T09:05:00Z", first_available_at="2026-05-03T09:05:10Z",
                 source_record_ref="P1-CON-1", source_record_version=1)
        d.update(r)
        out.append(d)
    df = pd.DataFrame(out, columns=OBSERVATION_COLUMNS)
    df["measured_at"] = pd.to_datetime(df["measured_at"], utc=True)
    df["first_available_at"] = pd.to_datetime(df["first_available_at"], utc=True)
    return df[OBSERVATION_COLUMNS]


def ing_frame(rows: list[dict]) -> pd.DataFrame:
    out = []
    for r in rows:
        d = dict(practice_id="P2", assessment_id="A1", patient_ref="P2-PAT-1", consultation_ref="P2-CON-1", code="WEIGHT",
                 raw_value=None, raw_unit=None, method=None, scale=None, scale_max=None, raw_status=None,
                 source_record_ref="P2-CON-1", source_record_version=1, measured_at=pd.Timestamp("2026-05-03T09:05:00Z"),
                 first_available_at=pd.Timestamp("2026-05-03T09:05:10Z"), item_index=0)
        d.update(r)
        out.append(d)
    return pd.DataFrame(out, columns=OBS_COLUMNS)


def standardise_one(ref, rows, cutoff=CUTOFF, extra_all_obs=None):
    """Standardise a single hand-built assessment (A1) and return its row as a Series."""
    from intake import standardise as S

    obs = obs_frame(rows)
    asm = asm_frame("A1", cutoff=cutoff)
    all_obs = obs if extra_all_obs is None else pd.concat([obs, extra_all_obs], ignore_index=True)
    return S.standardise(obs, asm, all_obs, ref).iloc[0]


def write_raw(root: Path, practice: str, patients: list[dict], consultations: list[dict], events: list[dict]):
    d = root / practice
    d.mkdir(parents=True, exist_ok=True)
    for name, rows in (("patients", patients), ("consultations", consultations), ("events", events)):
        with open(d / f"{name}.jsonl", "w") as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")


@pytest.fixture(scope="session")
def small_run(tmp_path_factory):
    """A full small pipeline run + report (30 patients and 60 consultations per practice)."""
    from intake import report
    from intake.pipeline import run_all

    root = tmp_path_factory.mktemp("small")
    p = Paths(data=root / "data", figures=root / "figures", tables=root / "tables")
    manifest = run_all(p, patients_per_practice=30, consultations_per_practice=60)
    quality = report.run(p, with_experiments=False)
    return p, manifest, quality
