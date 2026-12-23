"""Behaviour of the intake stages: missing data, mapping, dedup, splitting, cutoff, validation, reproducibility."""
from __future__ import annotations

import numpy as np
import pandas as pd

from conftest import CUTOFF, asm_frame, ing_frame, obs_frame, standardise_one, write_raw
from intake import adapter, experiments, snapshot, standardise as S, validate as V
from intake.common import Paths, load_practices, manifest_hash, utc
from intake.mapping import map_observations
from intake.pipeline import run_all


# ------------------------------------------------------------------------ missing is not negative
def test_missing_is_not_negative(ctx, ref):
    ing = ing_frame([dict(code="HYDRATION", raw_value="", item_index=0),
                     dict(code="MOBILITY", raw_value=None, raw_status="not_assessed", item_index=1)])
    obs, _ = map_observations(ing, asm_frame("A1", practice="P2", patient="P2-PAT-1"), ctx)
    hyd = obs[obs.feature_id == "F26"].iloc[0]
    assert hyd.status == "not_documented" and hyd.value is None
    assert obs[obs.feature_id == "F24"].iloc[0].status == "not_assessed"
    # a field absent from the payload becomes an explicit record too
    assert (obs[obs.feature_id == "F27"].status == "not_documented").all()
    row = standardise_one(ref, [])
    assert row.hydration is None and row.status_hydration == "not_documented"
    assert row.mobility is None and row.respiratory_effort is None


def test_history_not_applicable_for_preventive_visits(ctx):
    ing = ing_frame([dict(code="REASON", raw_value="VACCINATION", item_index=0)])
    obs, _ = map_observations(ing, asm_frame("A1", practice="P2", patient="P2-PAT-1"), ctx)
    assert (obs[obs.feature_id.isin(["F08", "F09", "F14", "F18"])].status == "not_applicable").all()


# ------------------------------------------------------------------------ mapping
def test_unmapped_breed(ctx, ref):
    ing = ing_frame([dict(practice_id="P3", code="SPECIES", raw_value="Canine", item_index=0),
                     dict(practice_id="P3", code="BREED", raw_value="Labradoodle-ish", item_index=1),
                     dict(practice_id="P3", code="BREED", raw_value="Labrador Retriver", assessment_id="A2", item_index=1)])
    obs, queue = map_observations(ing, asm_frame("A1", "A2", practice="P3", patient="P3-PAT-1"), ctx)
    b = obs[(obs.feature_id == "F02") & (obs.assessment_id == "A1")].iloc[0]
    assert b.status == "invalid" and b.mapping_flag == "unmapped"
    assert ((queue.field == "breeds") & (queue.local_value == "Labradoodle-ish")).any()
    assert obs[(obs.feature_id == "F02") & (obs.assessment_id == "A2")].iloc[0].value == "VB-D-LAB"   # misspelling is in the map
    assert S.derive_breed_group("dog", None, ref, 60, 22.0)[0] == "dog_unknown"
    assert S.derive_breed_group("cat", None, ref, 60, 4.0)[0] == "cat_unknown"


def test_no_fuzzy_matching(ctx):
    ing = ing_frame([dict(practice_id="P3", code="BREED", raw_value="Labrador Retrievr", item_index=0)])
    obs, _ = map_observations(ing, asm_frame("A1", practice="P3", patient="P3-PAT-1"), ctx)
    assert obs[obs.feature_id == "F02"].iloc[0].status == "invalid"


def test_missing_unit_without_default_is_invalid(ctx):
    ing = ing_frame([dict(code="WEIGHT", raw_value="12.4", raw_unit=None, item_index=0)])        # P2 has no default
    obs, _ = map_observations(ing, asm_frame("A1", practice="P2", patient="P2-PAT-1"), ctx)
    w = obs[obs.feature_id == "F06"].iloc[0]
    assert w.status == "invalid" and w.unit_resolution == "missing"
    ing["practice_id"] = "P1"                                                                      # P1 defaults to kg
    obs, _ = map_observations(ing, asm_frame("A1", practice="P1"), ctx)
    w = obs[obs.feature_id == "F06"].iloc[0]
    assert w.status == "present" and w.unit_resolution == "default" and w.value_num == 12.4


# ------------------------------------------------------------------------ adapter
def _patient(pid, ver=1):
    return dict(id=pid, species="dog", breed="VB-D-LAB", sex="male", neutered=True, date_of_birth="2019-03-15",
                updated_at="2026-04-01T08:00:00Z", version=ver)


def _consult(cid, pids, ver=1, items=None):
    return dict(id=cid, patient_ids=pids, reason_code="VPC-VAX", started_at="2026-05-03T09:02:11Z",
                completed_at=CUTOFF, version=ver, clinical_items=items or [])


def _event(eid, resource, rid, ver, sent):
    return dict(event_id=eid, resource=resource, resource_id=rid, resource_version=ver, sent_at=sent)


def test_dedup(tmp_path):
    ev = [_event("e1", "patient", "P1-PAT-1", 1, "2026-04-01T08:00:01Z"),
          _event("e2", "consultation", "P1-CON-1", 1, "2026-05-03T09:15:00Z"),
          _event("e2", "consultation", "P1-CON-1", 1, "2026-05-03T09:15:00Z"),     # webhook delivered twice
          _event("e3", "consultation", "P1-CON-1", 1, "2026-05-03T09:16:00Z")]     # same version again: skipped
    write_raw(tmp_path, "P1", [_patient("P1-PAT-1")], [_consult("P1-CON-1", ["P1-PAT-1"])], ev)
    a = adapter.MockPmsAdapter(tmp_path)
    log = {"skipped_versions": 0, "fetch_failed": []}
    obs, asm = adapter.ingest_practice(a, "P1", log)
    assert [d["event_id"] for d in a.duplicates] == ["e2"]
    assert log["skipped_versions"] == 1
    assert len(asm) == 1 and pd.DataFrame(obs).duplicated(["assessment_id", "code", "item_index"]).sum() == 0


def test_two_animals(tmp_path):
    items = [dict(patient_id="P1-PAT-1", code="HR", value="100", measured_at="2026-05-03T09:05:00Z", entered_at="2026-05-03T09:05:05Z"),
             dict(patient_id="P1-PAT-2", code="HR", value="140", measured_at="2026-05-03T09:06:00Z", entered_at="2026-05-03T09:06:05Z")]
    write_raw(tmp_path, "P1", [_patient("P1-PAT-1"), _patient("P1-PAT-2")], [_consult("P1-CON-1", ["P1-PAT-1", "P1-PAT-2"], items=items)],
              [_event("e1", "consultation", "P1-CON-1", 1, "2026-05-03T09:15:00Z"), _event("e0", "patient", "P1-PAT-1", 1, "2026-04-01T08:00:00Z"),
               _event("e00", "patient", "P1-PAT-2", 1, "2026-04-01T08:00:00Z")])
    obs, asm = adapter.ingest_practice(adapter.MockPmsAdapter(tmp_path), "P1", {"skipped_versions": 0, "fetch_failed": []})
    asm, obs = pd.DataFrame(asm), pd.DataFrame(obs)
    assert len(asm) == 2 and asm["linked_encounter_id"].nunique() == 1 and asm["assessment_id"].nunique() == 2
    hr = obs[obs.code == "HR"].set_index("patient_ref")["raw_value"]
    assert hr["P1-PAT-1"] == "100" and hr["P1-PAT-2"] == "140"       # each animal keeps its own reading


# ------------------------------------------------------------------------ cutoff (§9.1)
def test_cutoff():
    cut = pd.Timestamp(CUTOFF)
    obs = obs_frame([
        dict(feature_id="F06", value="10.0", value_num=10.0, measured_at=cut - pd.Timedelta(minutes=5), first_available_at=cut),            # on time
        dict(feature_id="F20", value="39.0", value_num=39.0, measured_at=cut - pd.Timedelta(minutes=5), first_available_at=cut + pd.Timedelta(seconds=1)),
        dict(feature_id="F21", value="90", value_num=90.0, measured_at=cut + pd.Timedelta(seconds=1), first_available_at=cut + pd.Timedelta(seconds=2)),
        dict(feature_id="F26", status="not_documented", measured_at=pd.NaT, first_available_at=pd.NaT),
    ])
    visible, excluded = snapshot.apply_cutoff(obs, asm_frame("A1"))
    assert set(visible.feature_id) == {"F06", "F26"}
    assert set(excluded.feature_id) == {"F20", "F21"} and (excluded.rule_id == "V014").all()


def test_cutoff_keeps_late_values_out_of_derived_features(ref):
    cut = pd.Timestamp(CUTOFF)
    obs = obs_frame([species(), breed(), dob(), dict(feature_id="F20", value="41.0", value_num=41.0, method="rectal",
                                                     first_available_at=cut + pd.Timedelta(seconds=1))])
    visible, excluded = snapshot.apply_cutoff(obs, asm_frame("A1"))
    row = S.standardise(visible, asm_frame("A1"), obs, ref).iloc[0]
    assert np.isnan(row.temperature_c) and row.temp_dev_missing == 1 and row.status_temperature_c == "not_documented"
    assert len(snapshot.leakage_violations(pd.DataFrame([row]), excluded)) == 0


# ------------------------------------------------------------------------ validation rules
def test_validation_rules(ref, dictionary):
    now = utc("2026-07-02T00:00:00Z")
    obs = obs_frame([
        dict(feature_id="F01", value="rabbit"),
        dict(feature_id="F03", value="2026-06-01"),                                         # DOB after the cutoff
        dict(feature_id="F06", value="130", value_num=130.0),
        dict(feature_id="F20", value="39.0", value_num=39.0),                               # fine
        dict(feature_id="F25", value="bright-ish"),
        dict(feature_id="F31", value="30", value_num=30.0, method="cmps_sf", scale_max=24.0),
        dict(feature_id="F21", value="90", value_num=90.0, measured_at="2026-05-03T09:06:00Z", first_available_at="2026-05-03T09:05:00Z"),
        dict(feature_id="F22", status="invalid", status_reason="unit", unit_resolution="missing", value=None),
    ])
    asm = pd.concat([asm_frame("A1"), asm_frame("A2").assign(patient_found=False)], ignore_index=True)
    out, fails = V.validate(obs, asm, ref, dictionary, now)
    got = set(zip(fails.feature_id.fillna("-"), fails.rule_id))
    assert {("F01", "V001"), ("F03", "V002"), ("F06", "V003"), ("F25", "V010"), ("F31", "V008"), ("F21", "V012"), ("F22", "V011"), ("-", "V016")} <= got
    assert ("F20", "V004") not in got
    assert (out[out.feature_id.isin(["F01", "F03", "F06", "F25", "F31"])].status == "invalid").all()
    assert out.loc[out.feature_id == "F20", "status"].iloc[0] == "present"


def test_duplicate_assessment_revision_v015(ref, dictionary):
    asm = pd.concat([asm_frame("A1"), asm_frame("A1")], ignore_index=True)
    _, fails = V.validate(obs_frame([dict(feature_id="F20", value="39", value_num=39.0)]), asm, ref, dictionary, utc("2026-07-02T00:00:00Z"))
    assert "V015" in set(fails.rule_id)


# ------------------------------------------------------------------------ reproducibility (E5)
def test_reproducible(paths):
    r = experiments.reproducibility(paths, patients_per_practice=30, consultations_per_practice=60)
    assert r["identical"] and r["run1"] == r["run2"]


def test_manifest_hash_excludes_itself():
    m = {"a": 1, "b": [1, 2]}
    h = manifest_hash(m)
    assert manifest_hash({**m, "manifest_sha256": "whatever"}) == h


def test_reference_version_change(ref, paths, tmp_path):
    """0.1.0 -> 0.2.0 (cat RR upper 40 -> 36) changes only rr_dev_* columns."""
    rows = base_rows = [species("cat"), breed("VB-C-DSH"), dob("2019-03-15"),
                        dict(feature_id="F22", value="38", value_num=38.0, context="in_clinic"),
                        dict(feature_id="F21", value="200", value_num=200.0, context="in_clinic"),
                        dict(feature_id="F20", value="39.0", value_num=39.0, method="rectal", context="in_clinic")]
    from intake.reference import load_reference
    ref2 = load_reference(experiments.make_demo_reference(paths.clinical_reference, tmp_path / "ref02"))
    assert ref2.version == "0.2.0"
    a = standardise_one(ref, rows)
    b = standardise_one(ref2, rows)
    changed = [c for c in a.index if not ((pd.isna(a[c]) and pd.isna(b[c])) or (not pd.isna(a[c]) and not pd.isna(b[c]) and a[c] == b[c]))]
    assert a.rr_dev_high == 0.0 and b.rr_dev_high == 2.0
    assert set(changed) == {"rr_dev_high"}


def species(sp="dog"):
    return dict(feature_id="F01", value=sp)


def breed(code="VB-D-XBR"):
    return dict(feature_id="F02", value=code)


def dob(s="2019-03-15"):
    return dict(feature_id="F03", value=s)


# ------------------------------------------------------------------------ end to end (small run)
def test_every_injected_defect_is_detected(small_run):
    _, _, q = small_run
    for dtype, d in q["e2_defects"].items():
        assert d["missed"] == 0, f"{dtype}: {d['missed_records']}"
        assert d["flagged_not_injected"] == 0, dtype


def test_snapshot_has_no_post_cutoff_values_and_no_quarantined_rows(small_run):
    p, m, q = small_run
    assert q["e4_leakage"]["in_features_after_exclusion"] == 0
    f = pd.read_parquet(p.snapshots / m["dataset_id"] / "features.parquet")
    fails = pd.read_parquet(p.canonical / "validation_failures.parquet")
    assert not set(f.assessment_id) & set(fails.assessment_id)
    assert f.assessment_id.is_monotonic_increasing and f.assessment_id.is_unique


def test_same_truth_gives_same_rows_across_practices(small_run):
    """AT-01: the planted animal recorded in three dialects yields identical feature rows (provenance aside)."""
    p, m, _ = small_run
    f = pd.read_parquet(p.snapshots / m["dataset_id"] / "features.parquet")
    rows = {pr: f[f.patient_ref == f"{pr}-PAT-0001"].drop(columns=["assessment_id", "practice_id", "patient_ref", "linked_encounter_id"]).reset_index(drop=True)
            for pr in ("P1", "P2", "P3")}
    pd.testing.assert_frame_equal(rows["P1"], rows["P2"])
    pd.testing.assert_frame_equal(rows["P1"], rows["P3"])
    p4 = f[f.patient_ref == "P4-PAT-0001"].iloc[0]
    assert p4.hydration is None and p4.status_hydration == "not_documented"              # the sparse template stays missing
    p5 = f[f.patient_ref == "P5-PAT-0001"].iloc[0]
    assert p5.temp_dev_status == "unsupported_method" and p5.hydration is None            # auricular; late hydration excluded


def test_pipeline_matches_generator_truth(small_run):
    _, _, q = small_run
    for k, v in q["agreement_with_truth"].items():
        assert v["within_tolerance"] == v["compared"], k


def test_manifest_matches_files(small_run):
    from intake.common import sha256_file
    p, m, _ = small_run
    d = p.snapshots / m["dataset_id"]
    assert sha256_file(d / "features.parquet") == m["files"][0]["sha256"]
    assert manifest_hash(m) == m["manifest_sha256"]


# ------------------------------------------------------------------------ feedback items
def test_same_denominator_before_and_after_mapping(small_run):
    """Figure 2: mapping may move values between segments but never change the number of slots."""
    _, _, q = small_run
    for p, d in q["e3_completeness"].items():
        assert d["as_received"]["slots"] == d["after_mapping"]["slots"], p


def test_applicability_does_not_depend_on_local_codes(ctx):
    ing = ing_frame([dict(code="REASON", raw_value="VACCINATION", item_index=0)])           # P2 spelling of cg01
    asm = asm_frame("A1", practice="P2", patient="P2-PAT-1")
    raw, _ = map_observations(ing, asm, ctx, apply_maps=False)                                # unreadable as received
    fixed, _ = map_observations(ing, asm, ctx, apply_maps=False, group_override={"A1": "cg01_preventive_routine"})
    assert (raw[raw.feature_id == "F08"].status == "not_documented").all()
    assert (fixed[fixed.feature_id == "F08"].status == "not_applicable").all()


def test_capture_burden_counts_raw_features_only(dictionary):
    from intake import burden
    b = burden.analyse(dictionary)
    assert (b["n_raw_features"], b["read_directly_from_record"], b["prefilled_for_confirmation"]) == (35, 6, 2)
    assert (b["history_questions"], b["examination_findings"], b["measurement_or_scored_instrument"]) == (13, 14, 5)
    assert b["by_set"]["M1"] == {"features_raw": 13, "features_with_derived": 17, "raw_burden0": 4}
    assert "12 of 41" not in b["sentence"]


def test_holdout_config_is_read_only_by_the_generator():
    """Protocol: no validator, check or monitor module may touch the holdout config."""
    import pathlib
    src = pathlib.Path(__file__).resolve().parents[1] / "src" / "intake"
    for f in src.glob("*.py"):
        if f.name == "generate.py":
            continue
        assert "holdout_defects" not in f.read_text(), f.name


def test_holdout_layers_on_hand_built_cases(ref):
    from intake import checks_crossfield, checks_history, checks_species, monitor_practice
    cut = pd.Timestamp(CUTOFF)
    obs = obs_frame([
        dict(assessment_id="A1", feature_id="F21", value="24", value_num=24.0), dict(assessment_id="A1", feature_id="F22", value="120", value_num=120.0),
        dict(assessment_id="A2", feature_id="F21", value="120", value_num=120.0), dict(assessment_id="A2", feature_id="F22", value="24", value_num=24.0),
        dict(assessment_id="A3", feature_id="F01", value="cat"), dict(assessment_id="A3", feature_id="F06", value="25.0", value_num=25.0),
    ])
    assert set(checks_crossfield.flags(obs)) == {"A1"}
    assert set(checks_species.flags(obs)) == {"A3"}
    # history: second weight is 2.2x the first
    asm = pd.concat([asm_frame("W1", cutoff="2026-01-01T10:00:00Z"), asm_frame("W2", cutoff="2026-03-01T10:00:00Z")], ignore_index=True)
    w = obs_frame([dict(assessment_id="W1", feature_id="F06", value="10", value_num=10.0, measured_at="2026-01-01T09:00:00Z", first_available_at="2026-01-01T09:00:10Z"),
                   dict(assessment_id="W2", feature_id="F06", value="22", value_num=22.0, measured_at="2026-03-01T09:00:00Z", first_available_at="2026-03-01T09:00:10Z")])
    flags, eligible = checks_history.weight_flags(w, asm)
    assert set(flags) == {"W2"} and eligible == {"W2"}
    # copy-forward: identical triple at the second visit
    rows = []
    for a, t in (("W1", "2026-01-01T09:00:00Z"), ("W2", "2026-03-01T09:00:00Z")):
        for fid, v in (("F20", 38.5), ("F21", 100.0), ("F22", 24.0)):
            rows.append(dict(assessment_id=a, feature_id=fid, value=str(v), value_num=v, measured_at=t, first_available_at=t))
    assert set(checks_history.copy_forward_flags(obs_frame(rows), asm)) == {"W2"}
    assert monitor_practice.alerts(obs_frame([dict(feature_id="F20", value="38", value_num=38.0, method="rectal")])).empty


def test_holdout_detection_small_run(paths):
    from intake import experiments
    r = experiments.holdout_detection(paths, patients_per_practice=100, consultations_per_practice=200)
    assert r["validator_version"] == "1.0" and set(r["classes"]) <= {f"H{i}" for i in range(1, 8)}
    for k, c in r["classes"].items():
        assert c["detected_any"] + c["missed"] == c["injected"], k
        assert c["detected_any"] <= c["injected"]
    assert r["classes"]["H2"]["detected_by"]["row"] == 0        # negative control: a transposed in-range temperature passes the row rules


def test_monitor_detects_offset_on_clean_synthetic_data():
    """Sanity check on the monitor itself: with no baseline dip, a 0.9 C offset for 4 weeks of 8 readings/week is flagged."""
    import numpy as np
    from intake import monitor_practice
    rng = np.random.default_rng(1)
    rows = []
    for p in ("P1", "P2", "P3"):
        for wk in range(30):
            for k in range(8):
                v = 38.4 + rng.normal(0, 0.8) + (0.9 if p == "P1" and 10 <= wk < 14 else 0.0)
                rows.append(dict(feature_id="F20", status="present", method="rectal", practice_id=p, value_num=v, assessment_id=f"{p}{wk}{k}",
                                 measured_at=pd.Timestamp("2025-01-06", tz="UTC") + pd.Timedelta(weeks=wk, hours=k * 5)))
                rows.append(dict(feature_id="F01", status="present", value="dog", practice_id=p, assessment_id=f"{p}{wk}{k}",
                                 measured_at=rows[-1]["measured_at"]))
    a = monitor_practice.alerts(pd.DataFrame(rows))
    assert a[(a.practice_id == "P1") & a.alert.astype(bool)].shape[0] >= 1
