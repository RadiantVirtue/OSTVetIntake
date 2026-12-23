"""Practice-level monitor: rolling mean temperature of one practice against the pooled other practices.

Invisible row by row; visible only in aggregate (bridge to Section 4). PoC choices pending review:
  * window: 5 weeks. Weekly volume is about 8 readings per practice, so the 30-reading minimum the rule needs is never
    reached in a single week.
  * alert: |practice mean - pooled other-practice mean| > 0.4 C with >= 30 readings of this practice in the window.
Each reading is first converted to its deviation from the species reference midpoint (rectal, in clinic), so a practice's
dog/cat mix does not move its weekly mean. Only valid rectal readings are used (auricular readings read differently, and invalid values are excluded already).
"""
from __future__ import annotations

import pandas as pd
import yaml

from .common import ROOT

WINDOW_WEEKS = 5
MIN_READINGS = 30
DIFF_C = 0.4


def species_midpoints(ref_dir=None) -> dict[str, float]:
    """Midpoint of the species-level rectal temperature interval, from the clinical reference."""
    items = yaml.safe_load(open((ref_dir or ROOT / "clinical_reference") / "intervals.yaml"))
    items = items["intervals"] if isinstance(items, dict) else items
    return {i["species"]: (i["lower"] + i["upper"]) / 2 for i in items
            if i["measure"] == "temperature_c" and i.get("method") == "rectal" and i["partition"]["level"] == "species"}


def alerts(obs: pd.DataFrame, midpoints: dict[str, float] | None = None) -> pd.DataFrame:
    midpoints = midpoints or species_midpoints()
    t = obs[(obs.feature_id == "F20") & (obs.status == "present") & (obs.method == "rectal")].copy()
    sp = obs[(obs.feature_id == "F01") & (obs.status == "present")].drop_duplicates("assessment_id").set_index("assessment_id")["value"]
    t["species"] = t["assessment_id"].map(sp)
    t = t[t["species"].isin(midpoints)]
    t["value_num"] = t["value_num"] - t["species"].map(midpoints)
    if t.empty:
        return pd.DataFrame(columns=["practice_id", "window_end", "iso_week", "n", "diff_c", "alert"])
    t["week"] = t["measured_at"].dt.tz_localize(None).dt.to_period("W-SUN")      # ISO week, Monday to Sunday
    weeks = pd.period_range(t["week"].min(), t["week"].max(), freq="W-SUN")
    rows = []
    for end in weeks[WINDOW_WEEKS - 1:]:
        w = t[(t["week"] > end - WINDOW_WEEKS) & (t["week"] <= end)]
        for p in sorted(t["practice_id"].unique()):
            mine, others = w[w.practice_id == p], w[w.practice_id != p]
            if len(mine) < MIN_READINGS or others.empty:
                continue
            d = float(mine["value_num"].mean() - others["value_num"].mean())
            rows.append(dict(practice_id=p, window_end=str(end), iso_week=f"{end.start_time.isocalendar().year}-W{end.start_time.isocalendar().week:02d}",
                             n=int(len(mine)), diff_c=round(d, 3), alert=abs(d) > DIFF_C))
    return pd.DataFrame(rows, columns=["practice_id", "window_end", "iso_week", "n", "diff_c", "alert"])
