"""Release gate (reference spec 21.3), evidence / recall / L3->L1 subset. Returns pass/fail only; rates are not exposed.

Gates not implemented in the PoC (precision error, REVIEW rate, calibration, benefit, subgroups, engineering, prospective) are listed
as not_evaluated, so a PASS here can never be read as release approval.
"""
from __future__ import annotations

import pandas as pd

from .common import wilson

MIN_L3 = 150
NOT_EVALUATED = ["l1_precision_error", "review_rate", "calibration", "benefit", "subgroups", "engineering", "prospective"]


def gate_check(test: pd.DataFrame) -> dict:
    """`test` has columns `label` (audited truth) and `rec` (system recommendation: L1, L2, REVIEW or L3)."""
    t3 = test[test["label"] == "L3"]
    n = int(len(t3))
    if n < MIN_L3:
        return {"status": "BLOCKED", "reason": f"BLOCKED: insufficient evidence ({n} < {MIN_L3})", "n_true_l3": n, "gates": {"evidence": "fail"},
                "not_evaluated": NOT_EVALUATED}
    hit, to_l1 = int((t3["rec"] == "L3").sum()), int((t3["rec"] == "L1").sum())
    rec_lo = wilson(hit, n)[0]
    l1_hi = wilson(to_l1, n)[1]
    gates = {"evidence": "pass",
             "l3_recall": "pass" if (hit / n >= 0.98 and rec_lo >= 0.95) else "fail",
             "l3_to_l1": "pass" if (to_l1 / n <= 0.01 and l1_hi <= 0.03) else "fail"}
    ok = all(v == "pass" for v in gates.values())
    return {"status": "PASS" if ok else "FAIL", "reason": "evaluated gates passed" if ok else "one or more evaluated gates failed",
            "n_true_l3": n, "gates": gates, "not_evaluated": NOT_EVALUATED}
