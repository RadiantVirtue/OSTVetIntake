"""Golden vectors from reference spec §30 and the unit conversions of §4."""
from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from conftest import CUTOFF, asm_frame, ing_frame, obs_frame, standardise_one
from intake import standardise as S
from intake.common import age_months, round_half_up
from intake.mapping import map_observations


def species(sp="dog"):
    return dict(feature_id="F01", value=sp)


def breed(code="VB-D-XBR"):
    return dict(feature_id="F02", value=code)


def dob(s="2019-03-15"):
    return dict(feature_id="F03", value=s)


# ------------------------------------------------------------------------ units (§4)
def test_units(ctx):
    ing = ing_frame([
        dict(code="WEIGHT", raw_value="12400", raw_unit="g", item_index=0),
        dict(code="WEIGHT", raw_value="26.5", raw_unit="lb", item_index=1),
        dict(code="TEMP", raw_value="103.1", raw_unit="F", method="rectal", item_index=2),
    ])
    obs, _ = map_observations(ing, asm_frame("A1", practice="P2", patient="P2-PAT-1"), ctx)
    by = {r.raw_value: r for r in obs.itertuples() if r.feature_id in ("F06", "F20")}
    assert by["12400"].value_num == 12.40
    assert by["26.5"].value_num == 12.02
    assert by["103.1"].value_num == 39.5


def test_rounding_is_half_away_from_zero():
    assert round_half_up(0.125, 2) == 0.13
    assert round_half_up(2.5, 0) == 3.0           # banker's rounding would give 2
    assert round_half_up(-2.5, 0) == -3.0


# ------------------------------------------------------------------------ age (§4)
def test_age_months():
    assert age_months(date(2019, 3, 15), date(2026, 12, 20)) == 93     # GV01
    assert age_months(date(2026, 1, 31), date(2026, 2, 28)) == 0       # GV02


def test_breed_group_and_life_stage_gv03(ref):
    bg, _ = S.derive_breed_group("dog", "VB-D-LAB", ref, 93, 30.0)
    assert bg == "dog_large"
    assert S.life_stage(bg, "VB-D-LAB", 93, ref) == "mature_adult"


# ------------------------------------------------------------------------ deviations (§11.1)
def base(sp, b, d="2019-03-15"):
    return [species(sp), breed(b), dob(d)]


def test_deviation(ref):
    r = standardise_one(ref, base("dog", "VB-D-XBR") + [
        dict(feature_id="F20", value="39.8", value_num=39.8, method="rectal", context="in_clinic")])
    assert (r.temp_dev_low, r.temp_dev_high, r.temp_dev_missing) == (0.0, 0.6, 0)          # GV04
    r = standardise_one(ref, base("cat", "VB-C-DSH") + [
        dict(feature_id="F21", value="250", value_num=250.0, context="in_clinic")])
    assert (r.hr_dev_low, r.hr_dev_high, r.hr_dev_missing) == (0.0, 30.0, 0)               # GV06


def test_auricular(ref):                                                                    # GV05
    r = standardise_one(ref, base("dog", "VB-D-XBR") + [
        dict(feature_id="F20", value="40.0", value_num=40.0, method="auricular", context="in_clinic")])
    assert r.temp_dev_status == "unsupported_method"
    assert (r.temp_dev_low, r.temp_dev_high, r.temp_dev_missing) == (0.0, 0.0, 1)
    assert r.temperature_c == 40.0 and r.status_temperature_c == "present"   # kept for display and RF11


def test_juvenile_heart_rate_has_no_interval(ref):
    r = standardise_one(ref, base("dog", "VB-D-XBR", "2026-02-01") + [
        dict(feature_id="F21", value="150", value_num=150.0, context="in_clinic")])
    assert r.life_stage == "juvenile" and r.hr_dev_status == "no_interval" and r.hr_dev_missing == 1


def test_reference_resolution_fallback(ref):
    lab = standardise_one(ref, base("dog", "VB-D-LAB") + [dict(feature_id="F20", value="39.0", value_num=39.0, method="rectal")])
    cross = standardise_one(ref, base("dog", "VB-D-XBR") + [dict(feature_id="F20", value="39.0", value_num=39.0, method="rectal")])
    other = standardise_one(ref, base("dog", "VB-D-PUG") + [dict(feature_id="F20", value="39.0", value_num=39.0, method="rectal")])
    assert (lab.temp_ref_level, cross.temp_ref_level, other.temp_ref_level) == (2, 6, 6)


# ------------------------------------------------------------------------ weight baseline (§11.8)
def test_weight_baseline():
    cut = pd.Timestamp(CUTOFF)
    day = pd.Timedelta(days=1)
    hist = [(cut - 200 * day, 12.0), (cut - 90 * day, 12.4), (cut - 20 * day, 11.8), (cut - 5 * day, 12.6)]
    loss, gain, miss = S.weight_change(10.8, hist, cut, 30)                                   # GV08
    assert (loss, gain, miss) == (10.0, 0.0, 0)
    assert S.weight_change(10.8, hist, cut, 10)[2] == 1                                       # GV09: juvenile
    assert S.weight_change(10.8, [], cut, 30)[2] == 1


def test_weight_history_only_uses_what_was_available_at_cutoff(ref):
    """A past weight first available after this cutoff must not form the baseline."""
    cut = pd.Timestamp(CUTOFF)
    past = obs_frame([dict(assessment_id="OLD", feature_id="F06", value="12.0", value_num=12.0,
                           measured_at=cut - pd.Timedelta(days=30), first_available_at=cut + pd.Timedelta(hours=1))])
    cur = [species(), breed(), dob("2020-01-01"), dict(feature_id="F06", value="10.8", value_num=10.8)]
    r = standardise_one(ref, cur, extra_all_obs=past)
    assert r.weight_change_missing == 1


# ------------------------------------------------------------------------ pain (§11.3)
@pytest.mark.parametrize("inst,score,mx,ratio,above", [
    ("cmps_sf", 7, 24, 0.292, "yes"),            # GV10
    ("cmps_sf", 5, 20, 0.250, "yes"),            # GV11
    ("fgs", 3, 8, 0.375, "no"),                  # GV12
])
def test_pain(ref, inst, score, mx, ratio, above):
    st, r, a, _ = S.derive_pain(inst, score, mx, ref)
    assert (st, r, a) == ("present", ratio, above)


def test_pain_fgs_insufficient_units(ref):                                                  # GV13
    st, r, a, why = S.derive_pain("fgs", 2, 6, ref)
    assert st == "not_assessed" and why == "insufficient_action_units" and math.isnan(r) and a is None


# ------------------------------------------------------------------------ BCS (§11.4)
def test_bcs(ref, ctx):                                                                     # GV14
    ing = ing_frame([dict(code="BCS", raw_value="3.5", scale="5")])
    obs, _ = map_observations(ing, asm_frame("A1", practice="P2", patient="P2-PAT-1"), ctx)
    assert obs[obs.feature_id == "F32"].iloc[0].value_num == 6
    dog = standardise_one(ref, base("dog", "VB-D-XBR") + [dict(feature_id="F32", value="6", value_num=6.0)])
    assert (dog.bcs_9, dog.bcs_over, dog.bcs_under) == (6.0, 1.0, 0.0)
    cat = standardise_one(ref, base("cat", "VB-C-DSH") + [dict(feature_id="F32", value="3", value_num=3.0)])
    assert (cat.bcs_under, cat.bcs_over) == (2.0, 0.0)


def test_crt_deviation(ref):                                                                # GV15 (derivation part)
    r = standardise_one(ref, base("dog", "VB-D-XBR") + [dict(feature_id="F23", value="3.0", value_num=3.0, context="in_clinic")])
    assert r.crt_dev_high == 1.0
