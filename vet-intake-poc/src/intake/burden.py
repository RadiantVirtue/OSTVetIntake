"""E7: capture-burden analysis from the feature dictionary (design doc §7, feedback §3).

This is the *design classification* from reference spec §10, not measured entry time. The pilot
measures real entry time (reference spec §36, P3). Engineered features are listed separately: they need no entry
of their own but depend on measurements that do, so they are not counted as "no new entry".
"""
from __future__ import annotations

from collections import Counter

from .common import Dictionary


def analyse(d: Dictionary) -> dict:
    raw = [f for f in d.features if f["id"].startswith("F")]
    eng = [f for f in d.features if f["id"].startswith("E")]
    direct = [f for f in raw if f["source"] == "pms" and f["burden"] == 0]
    prefilled = [f for f in raw if f["source"] == "pms" and f["burden"] > 0]   # PMS value shown for confirmation (burden 0-1)
    history = [f for f in raw if f["source"] == "history"]
    exam = [f for f in raw if f["source"] == "exam"]
    measured = [f for f in exam if f["burden"] == 3]
    sets = {s: [f for f in d.in_set(s) if f["id"].startswith("F")] for s in ("M1", "M2", "M3")}
    return {
        "n_raw_features": len(raw),
        "n_engineered_features": len(eng),
        "read_directly_from_record": len(direct), "prefilled_for_confirmation": len(prefilled),
        "history_questions": len(history), "examination_findings": len(exam), "measurement_or_scored_instrument": len(measured),
        "by_burden_raw": {str(b): sum(1 for f in raw if f["burden"] == b) for b in range(4)},
        "by_source_raw": dict(Counter(f["source"] for f in raw)),
        "by_set": {s: {"features_raw": len(v), "features_with_derived": len(d.in_set(s)),
                       "raw_burden0": sum(1 for f in v if f["burden"] == 0)} for s, v in sets.items()},
        "engineered_note": "6 engineered deviations need no entry of their own but derive from measurements that do",
        "classification": "design (reference spec §10), not measured time",
        "sentence": (f"Of the {len(raw)} candidate features, {len(direct)} are read directly from the practice record and "
                     f"{len(prefilled)} are prefilled for confirmation; the remainder are {len(history)} history questions and "
                     f"{len(exam)} examination findings, of which {len(measured)} require a measurement or scored instrument."),
    }
