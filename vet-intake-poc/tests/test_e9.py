"""E9 (exploratory H4 placement analysis): config, input hygiene, determinism, isolation, species adjustment, detection rule."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from intake import e9  # noqa: E402
from intake.common import ROOT  # noqa: E402

PRACTICES = ["P1", "P2", "P3", "P4", "P5"]


def _cfg():
    return e9.load_config()


def _synthetic(seed=0, n_weeks=30, per_week=8):
    rng = np.random.default_rng(seed)
    arrs = {}
    for p in PRACTICES:
        for w in range(n_weeks):
            arrs[(p, 3000 + w)] = rng.normal(0.0, 0.8, per_week)
    return arrs, range(3000, 3000 + n_weeks)


def test_e9_config_unchanged():
    """The config recorded in quality.json is the committed blob, unchanged since it was committed."""
    ev = e9.config_evidence()
    if not ev["config_blob"]:
        pytest.skip("not a git checkout")
    assert ev["config_commit"] != "uncommitted"
    assert ev["config_blob_matches_committed"]
    q = ROOT / "data" / "reports" / "quality.json"
    if q.exists():
        b = json.load(open(q)).get("e9_h4_placements")
        if b:
            assert b["config_blob"] == ev["config_blob"]


def test_e9_clean_input_excludes_h4():
    rows, inj = [], []
    for i in range(6):
        for fid, val in (("F20", 38.0 + i), ("F01", "dog")):
            rows.append(dict(feature_id=fid, status="present", method="rectal" if fid == "F20" else None, value=val if fid == "F01" else None,
                             value_num=val if fid == "F20" else np.nan, practice_id="P1", assessment_id=f"a{i}", source_record_ref=f"R{i}",
                             patient_ref=f"PAT{i}", measured_at=pd.Timestamp("2025-03-03", tz="UTC") + pd.Timedelta(days=i)))
    inj = pd.DataFrame([dict(defect_class="H4", record_ref="R2", patient_ref="PAT2"), dict(defect_class="H1", record_ref="R3", patient_ref="PAT3")])
    t = e9.monitoring_input(pd.DataFrame(rows), inj)
    assert len(t) == 5                                    # only the H4 reading (R2) is removed


def test_e9_placements_deterministic():
    arrs, weeks = _synthetic()
    a, b = e9.draw_placements(arrs, _cfg(), weeks), e9.draw_placements(arrs, _cfg(), weeks)
    pd.testing.assert_frame_equal(a, b)
    assert len(a) == 50 and (a.groupby("practice").size() == 10).all()
    assert all(a.groupby("practice")["start_week"].apply(lambda s: s.is_unique))


def test_e9_offset_isolated():
    arrs, weeks = _synthetic()
    before = copy.deepcopy(arrs)
    cfg = _cfg()
    stats = {k: v["statistic"] for k, v in cfg["monitors"].items()}
    thr = {k: 0.4 for k in stats}
    e9.run_placement(arrs, cfg, thr, stats, "P2", 3005)
    e9.run_placement(arrs, cfg, thr, stats, "P3", 3010)
    assert arrs.keys() == before.keys() and all(np.array_equal(arrs[k], before[k]) for k in arrs)


def test_e9_species_adjustment():
    mid = e9.species_midpoints()
    rows = [dict(feature_id="F20", status="present", method="rectal", value_num=v, practice_id="P1", assessment_id=a, source_record_ref="R", patient_ref=a,
                 measured_at=pd.Timestamp("2025-03-03", tz="UTC")) for a, v in (("dog", 38.35), ("cat", 38.65))]
    rows += [dict(feature_id="F01", status="present", value=s, practice_id="P1", assessment_id=s, measured_at=pd.Timestamp("2025-03-03", tz="UTC"),
                  source_record_ref="R", patient_ref=s) for s in ("dog", "cat")]
    t = e9.monitoring_input(pd.DataFrame(rows), None, mid)
    assert np.allclose(t["d"], 0.0)


def test_e9_detection_rule():
    """A known +1.0 C shift, applied by the placement runner, is detected within one week of the offset weeks."""
    arrs, _ = _synthetic(seed=3)
    cfg = _cfg()
    cfg["offset_c"] = 1.0
    stats = {k: v["statistic"] for k, v in cfg["monitors"].items()}
    res = e9.run_placement(arrs, cfg, {k: 0.4 for k in stats}, stats, "P1", 3010)
    assert res["mean_0.4"]["detected"] and res["median_0.4"]["detected"]
    assert res["mean_0.4"]["weeks_to_alert"] <= cfg["duration_weeks"] + cfg["detection_grace_weeks"]
