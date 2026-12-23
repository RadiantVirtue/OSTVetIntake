"""E9: exploratory placement analysis of a thermometer offset (Section 4.3 evidence).

Specified AFTER the pre-registered H4 result was seen, by config/exploratory_h4_placements.yaml (committed before the first run).
It never reads the pre-registered held-out config. Every number here is labelled exploratory wherever it is reported.

Input: clean validated rectal temperatures (no injection), species-adjusted to the species reference midpoint.
Each placement adds the offset to one practice for four ISO weeks, on a fresh copy; four monitors are evaluated.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from .common import ROOT, Paths
from .monitor_practice import species_midpoints

CONFIG = "config/exploratory_h4_placements.yaml"
Z95 = 1.959964
GRID = [round(0.10 + 0.01 * i, 2) for i in range(91)]       # 0.10 ... 1.00 C


# ------------------------------------------------------------------ input
def load_config(root: Path = ROOT) -> dict:
    return yaml.safe_load(open(root / CONFIG, encoding="utf-8"))


def monitoring_input(obs: pd.DataFrame, injections: pd.DataFrame | None = None, midpoints: dict | None = None) -> pd.DataFrame:
    """Valid rectal temperatures as species-adjusted deviations, with an integer ISO-week index. No injection."""
    midpoints = midpoints or species_midpoints()
    t = obs[(obs.feature_id == "F20") & (obs.status == "present") & (obs.method == "rectal")].copy()
    if injections is not None and len(injections):
        h4 = injections[injections["defect_class"] == "H4"]
        bad = set(zip(h4["record_ref"], h4["patient_ref"]))
        if bad:                                           # keep the pre-registered H4 injection out of this analysis
            t = t[[(a, b) not in bad for a, b in zip(t["source_record_ref"], t["patient_ref"])]]
    sp = obs[(obs.feature_id == "F01") & (obs.status == "present")].drop_duplicates("assessment_id").set_index("assessment_id")["value"]
    t["species"] = t["assessment_id"].map(sp)
    t = t[t["species"].isin(midpoints)]
    t["d"] = t["value_num"] - t["species"].map(midpoints)
    t["week"] = t["measured_at"].dt.tz_localize(None).dt.to_period("W-SUN").map(lambda p: p.ordinal)   # ISO week (Mon-Sun)
    return t[["practice_id", "week", "d"]].reset_index(drop=True)


def to_arrays(t: pd.DataFrame) -> dict:
    return {(p, int(w)): g["d"].to_numpy(dtype=float) for (p, w), g in t.groupby(["practice_id", "week"])}


# ------------------------------------------------------------------ monitor
def window_diff(arrs: dict, practices: list[str], p: str, end: int, stat: str, window: int, min_n: int,
                shift: dict | None = None) -> tuple[int, float | None]:
    """Statistic(practice p over the window) minus statistic(all other practices over the window). None if not evaluated."""
    fn = np.mean if stat == "mean" else np.median
    mine, others = [], []
    for w in range(end - window + 1, end + 1):
        for q in practices:
            a = arrs.get((q, w))
            if a is None:
                continue
            if q == p:
                mine.append(a + shift[w] if shift and w in shift else a)
            else:
                others.append(a)
    n = int(sum(len(a) for a in mine))
    if n < min_n or not others:
        return n, None
    return n, float(fn(np.concatenate(mine)) - fn(np.concatenate(others)))


def clean_diffs(arrs: dict, practices: list[str], weeks: range, stat: str, window: int, min_n: int) -> list[float]:
    out = []
    for p in practices:
        for end in range(weeks.start + window - 1, weeks.stop):
            _, d = window_diff(arrs, practices, p, end, stat, window, min_n)
            if d is not None:
                out.append(d)
    return out


def calibrate(diffs: list[float], target_per_100: float) -> tuple[float, float]:
    """Smallest grid threshold with at most `target_per_100` false alerts per 100 evaluated windows."""
    a = np.abs(np.asarray(diffs))
    for t in GRID:
        rate = 100 * float((a > t).sum()) / len(a)
        if rate <= target_per_100:
            return t, rate
    return GRID[-1], 100 * float((a > GRID[-1]).sum()) / len(a)


# ------------------------------------------------------------------ placements
def eligible_starts(arrs: dict, practices: list[str], p: str, weeks: range, duration: int, window: int, min_n: int) -> list[int]:
    """Start weeks w such that weeks w..w+4 exist and the window ending at w+4 has >= min_n readings for p."""
    out = []
    for w in range(weeks.start, weeks.stop - window + 1):
        end = w + window - 1
        n = sum(len(arrs.get((p, x), ())) for x in range(end - window + 1, end + 1))
        if n >= min_n:
            out.append(w)
    return out


def draw_placements(arrs: dict, cfg: dict, weeks: range) -> pd.DataFrame:
    rng = np.random.default_rng(cfg["seed"])
    rows = []
    for p in cfg["practices"]:                                           # practices in order P1..P5
        el = eligible_starts(arrs, cfg["practices"], p, weeks, cfg["duration_weeks"], cfg["window_weeks"], cfg["min_readings_per_window"])
        pick = sorted(int(x) for x in rng.choice(el, size=cfg["placements_per_practice"], replace=False))
        for s in pick:
            rows.append(dict(practice=p, start_week=s, end_week=s + cfg["duration_weeks"] - 1))
    df = pd.DataFrame(rows)
    df.insert(0, "placement_id", [f"E9-{i + 1:02d}" for i in range(len(df))])
    return df


def run_placement(arrs: dict, cfg: dict, thresholds: dict, stats: dict, p: str, start: int) -> dict:
    """One placement on a fresh view of the clean input (arrs is never modified). Returns per-monitor detection."""
    window, min_n, grace = cfg["window_weeks"], cfg["min_readings_per_window"], cfg["detection_grace_weeks"]
    shift = {w: cfg["offset_c"] for w in range(start, start + cfg["duration_weeks"])}
    practices = cfg["practices"]
    res = {}
    for name, stat in stats.items():
        first = None
        for end in range(start, start + cfg["duration_weeks"] + grace):
            _, d = window_diff(arrs, practices, p, end, stat, window, min_n, shift)
            if d is not None and d > thresholds[name]:                # positive differences only
                first = end
                break
        res[name] = {"detected": first is not None, "weeks_to_alert": None if first is None else first - start + 1}
    return res


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


# ------------------------------------------------------------------ git evidence
def config_evidence(root: Path = ROOT) -> dict:
    def git(*a):
        try:
            return subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
        except Exception:
            return ""
    blob = git("hash-object", CONFIG)
    committed = git("rev-parse", f"HEAD:./{CONFIG}")
    last = git("log", "-1", "--format=%H", "--", CONFIG)
    return {"config_file": CONFIG, "config_commit": last or "uncommitted", "config_blob": blob,
            "config_blob_matches_committed": bool(blob) and blob == committed}


# ------------------------------------------------------------------ main computation
def compute(paths: Paths | None = None, obs: pd.DataFrame | None = None, root: Path = ROOT) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    paths = paths or Paths()
    cfg = load_config(root)
    if obs is None:
        obs = pd.read_parquet(paths.canonical / "validated.parquet")
    inj_path = paths.ground_truth / "injections.csv"
    inj = pd.read_csv(inj_path, dtype=str, keep_default_na=False) if inj_path.exists() else None
    t = monitoring_input(obs, inj)
    arrs = to_arrays(t)
    weeks = range(int(t.week.min()), int(t.week.max()) + 1)
    practices = cfg["practices"]
    stats = {k: v["statistic"] for k, v in cfg["monitors"].items()}

    # B4: thresholds, calibrated on the clean data
    thresholds, false_per_100, cal_info = {}, {}, {}
    cleans = {s: clean_diffs(arrs, practices, weeks, s, cfg["window_weeks"], cfg["min_readings_per_window"]) for s in ("mean", "median")}
    for name, m in cfg["monitors"].items():
        d = np.abs(np.asarray(cleans[m["statistic"]]))
        if m.get("threshold") == "calibrated":
            thr, rate = calibrate(cleans[m["statistic"]], cfg["calibration_target_false_alerts_per_100_practice_weeks"])
        else:
            thr = float(m["threshold_c"])
            rate = 100 * float((d > thr).sum()) / len(d)
        thresholds[name], false_per_100[name] = thr, rate
        cal_info[name] = {"windows_evaluated": int(len(d))}

    # B5/B6: draw once, then run each placement independently on the untouched clean input
    placements = draw_placements(arrs, cfg, weeks)
    rows = []
    for r in placements.itertuples():
        res = run_placement(arrs, cfg, thresholds, stats, r.practice, r.start_week)
        for name, v in res.items():
            rows.append(dict(placement_id=r.placement_id, practice=r.practice, start_week=r.start_week, monitor=name,
                             detected=v["detected"], weeks_to_alert=v["weeks_to_alert"]))
    detail = pd.DataFrame(rows)

    # B7
    monitors = {}
    n_pl = len(placements)
    for name in cfg["monitors"]:
        d = detail[detail.monitor == name]
        k = int(d.detected.sum())
        lo, hi = wilson(k, n_pl)
        wk = d.loc[d.detected, "weeks_to_alert"].astype(float)
        monitors[name] = {
            "statistic": stats[name], "threshold_c": round(float(thresholds[name]), 2),
            "threshold_source": "calibrated" if cfg["monitors"][name].get("threshold") == "calibrated" else "fixed",
            "detected": k, "placements": n_pl, "detection_rate": round(k / n_pl, 3), "ci95": [round(lo, 3), round(hi, 3)],
            "median_weeks_to_alert": float(wk.median()) if len(wk) else None,
            "false_alerts_per_100_windows": round(false_per_100[name], 2), "windows_evaluated_clean": cal_info[name]["windows_evaluated"],
            "by_practice": {p: {"detected": int(d[d.practice == p].detected.sum()), "placements": int((d.practice == p).sum())} for p in practices}}
    block = {"status": "exploratory", **config_evidence(root), "seed": cfg["seed"], "placements": n_pl,
             "offset_c": cfg["offset_c"], "duration_weeks": cfg["duration_weeks"], "detection_grace_weeks": cfg["detection_grace_weeks"],
             "window_weeks": cfg["window_weeks"], "min_readings_per_window": cfg["min_readings_per_window"],
             "species_midpoints_c": {k: round(v, 2) for k, v in species_midpoints().items()},
             "ci_method": "Wilson, z = 1.959964",
             "note": "Specified after the pre-registered H4 result was seen; reported as exploratory drift-monitoring evidence.",
             "monitors": monitors}
    return block, placements, detail


# ------------------------------------------------------------------ outputs
def tex_table(b: dict) -> str:
    def row(label, m):
        lo, hi = m["ci95"]
        wk = "--" if m["median_weeks_to_alert"] is None else f"{m['median_weeks_to_alert']:g}"
        return (f"{label} & {m['threshold_c']:.2f} & {m['detected']}/{m['placements']} ({100 * lo:.0f}--{100 * hi:.0f}\\%) & {wk} & "
                f"{m['false_alerts_per_100_windows']:.1f} \\\\")
    mo = b["monitors"]
    return "\n".join([
        r"\begin{table}[htbp]", r"\centering\small",
        r"\caption{Exploratory detection of a %s\,\textdegree C thermometer offset over %d random four-week placements (synthetic data; "
        r"specified after the pre-registered result). Thresholds calibrated to at most one false alert per 100 practice-windows on clean data.}" % (b["offset_c"], b["placements"]),
        r"\label{tab:drift}", r"\begin{tabular}{lrrrr}", r"\toprule",
        r"Monitor (species-adjusted) & Threshold ($^\circ$C) & Detected (95\% CI) & Median weeks to alert & False alerts / 100 \\", r"\midrule",
        row("Mean difference", mo["mean_cal"]), row("Median difference", mo["median_cal"]),
        r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


def section43_text(b: dict) -> str:
    me, md, m4 = b["monitors"]["mean_cal"], b["monitors"]["median_cal"], b["monitors"]["mean_0.4"]
    same = f", whose calibrated threshold ({me['threshold_c']:.2f}\\,\\textdegree C) is the existing production setting" if me["threshold_c"] == m4["threshold_c"] else ""
    wk = lambda m: "no" if m["median_weeks_to_alert"] is None else f"{m['median_weeks_to_alert']:g}"
    return (f"In an exploratory analysis specified after the pre-registered result, a {b['offset_c']}\\,\\textdegree C thermometer offset was injected at "
            f"{b['placements']} randomly drawn four-week placements. With false alerts held to at most one per 100 practice-windows, the species-adjusted median monitor detected "
            f"{md['detected']} of {b['placements']} placements (median {wk(md)} weeks) against {me['detected']} for the mean (Table~\\ref{{tab:drift}}){same}. At roughly eight readings per practice per week, small calibration shifts "
            "therefore take weeks rather than hours to detect, so the 24-hour drift-alert criterion in Table~1 applies to larger shifts; "
            "production monitoring should aggregate by device as well as by practice.")


def section2_text(q: dict) -> dict:
    ev = q["e8_holdout"]["classes"]["H4"]["monitor_evidence"]
    mn = abs(ev["min_diff_without_offset"])
    return {
        "caption_ending": ("Replication on a second seed gave similar results; for the thermometer offset it shares the same practice and weeks and is not independent. "
                           "The offset coincided with naturally low readings at that practice; detection across random placements is assessed in Section~4.3."),
        "clause": (f"The pre-specified thermometer offset went undetected: it coincided with a period in which that practice already read up to {mn:.2f}\\,\\textdegree C "
                   "below the others, so it masked rather than created a difference (detection across random placements is assessed in Section~4.3)."),
    }


def run(paths: Paths | None = None) -> Path:
    paths = paths or Paths()
    out = paths.figures.parent / "h4"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir()
    q = json.load(open(paths.reports / "quality.json"))
    b = q["e9_h4_placements"]
    block, placements, detail = compute(paths)
    assert block["monitors"] == b["monitors"], "e9 block in quality.json is stale: rerun `make report`"
    (paths.data / "exploratory").mkdir(parents=True, exist_ok=True)
    placements.to_csv(paths.data / "exploratory" / "e9_placements.csv", index=False)
    placements.to_csv(out / "e9_placements.csv", index=False)
    detail.to_csv(out / "e9_results_by_placement.csv", index=False)
    (out / "quality_e9.json").write_text(json.dumps({"e9_h4_placements": b}, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    (out / "table_s4_drift.tex").write_text(tex_table(b), encoding="utf-8")
    shutil.copy(ROOT / CONFIG, out / "exploratory_h4_placements.yaml")
    s2 = section2_text(q)
    (out / "snippets_h4.tex").write_text("\n".join([
        "% Generated from quality.json by `make h4`. Do not edit by hand.",
        "% Section 2, Table tab:defects: H4 row unchanged. Replace the end of the caption with:", s2["caption_ending"], "",
        "% Section 2.2 proof-of-concept paragraph, H4 clause:", s2["clause"], "",
        "% Section 4.3 (data-drift paragraph), exploratory; Table tab:drift is table_s4_drift.tex:", section43_text(b), ""]), encoding="utf-8")
    (out / "README.txt").write_text(
        "E9: exploratory placement analysis of the 0.6 C thermometer offset (synthetic data).\n"
        "The pre-registered H4 result (Section 2) is unchanged; this analysis was specified afterwards and is exploratory.\n"
        "table_s4_drift.tex   Table tab:drift for Section 4.3 (needs booktabs)\n"
        "snippets_h4.tex      Section 2 caption ending and H4 clause; Section 4.3 text\n"
        "quality_e9.json      all four monitors, CIs, per-practice counts, config commit and blob hashes\n"
        "e9_placements.csv    the 50 drawn placements (seed %d); e9_results_by_placement.csv has each monitor's outcome\n"
        "exploratory_h4_placements.yaml  the config, committed before the first run (commit %s)\n"
        "Regenerate with `make report h4` in vet-intake-poc.\n" % (b["seed"], b["config_commit"]), encoding="utf-8")
    print("wrote", out)
    return out


if __name__ == "__main__":
    run()
