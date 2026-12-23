"""Quality report, Figure 2, Tables 2 and 3 (design doc §6.6, §7, §8).

Every number that appears in the report is read from `data/reports/quality.json` or from a
generated table; none is typed by hand.
"""
from __future__ import annotations

import json
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from . import burden, e9, experiments  # noqa: E402
from . import figure1
from .common import Paths, det_id, load_dictionary, load_practices, utc  # noqa: E402
from .mapping import MapContext, map_observations  # noqa: E402
from .observations import MISSING_IN_SOURCE  # noqa: E402
from .reference import load_reference  # noqa: E402
from .snapshot import leakage_violations  # noqa: E402
from .validate import validate  # noqa: E402

DEFECTS = [  # (defect_type, table label, handling text)
    ("duplicate_event", "Duplicate webhook event", "Deduplicated by event id"),
    ("out_of_range", "Out-of-range vital sign", "Invalid (V004--V007); quarantined from training"),
    ("unit_missing", "Missing unit (P2 weights)", "Invalid (V011); quarantined from training"),
    ("invalid_enum", "Invalid category value (P3, P4)", "Invalid (V010); quarantined from training"),
    ("future_dob", "Future date of birth", "Invalid (V002); case out of scope, quarantined"),
    ("post_cutoff_entry", "Entry after prediction cutoff", "Excluded from snapshot (V014)"),
    ("two_animals_one_consult", "Two animals in one consultation", "Split into one assessment per animal"),
    ("unmapped_breed", "Unmapped breed string (P3)", "Breed group unknown; added to mapping queue"),
]


def _category(status: str) -> str:
    if status == "present":
        return "present"
    if status in MISSING_IN_SOURCE:
        return "missing"
    return "unusable"        # invalid, unsupported_method, stale: in the source, but not usable


# ------------------------------------------------------------------ E2
def defect_detection(inj, ing_log, asm, validated, failures, excluded, std, queue, dictionary) -> dict:
    code_to_fid = {c: f["id"] for c, f in dictionary.by_code.items()}
    obs_keys = validated.set_index("observation_id")[["source_record_ref", "patient_ref", "feature_id"]]
    f = failures.dropna(subset=["observation_id"]).join(obs_keys, on="observation_id", rsuffix="_o")

    def keyset(df, rules=None):
        d = df if rules is None else df[df["rule_id"].isin(rules)]
        return set(zip(d["source_record_ref"], d["patient_ref"], d["feature_id"]))

    detected_sets = {
        "out_of_range": keyset(f, ["V003", "V004", "V005", "V006", "V007"]),
        "unit_missing": keyset(f, ["V011"]),
        "invalid_enum": keyset(f, ["V010"]),
        "post_cutoff_entry": set(zip(excluded["source_record_ref"], excluded["patient_ref"], excluded["feature_id"])),
    }
    dropped = {d["event_id"] for d in ing_log["duplicates_dropped"]}
    dob_bad = set(f[f["rule_id"] == "V002"]["patient_ref"])
    per_cons = asm.groupby("consultation_ref")["patient_ref"].nunique()
    queued = set(zip(queue[queue["field"] == "breeds"]["practice_id"], queue[queue["field"] == "breeds"]["local_value"]))
    unmapped = validated[(validated.feature_id == "F02") & (validated.mapping_flag == "unmapped")]
    unmapped_pat = {(r.practice_id, r.patient_ref): r.raw_value.strip() for r in unmapped.itertuples()}
    unk = set(std[std["breed_group"].fillna("").str.endswith("_unknown")]["patient_ref"])

    out = {}
    for dtype, label, handling in DEFECTS:
        sub = inj[inj["defect_type"] == dtype]
        injected = len(sub)
        keys = set()
        if dtype == "duplicate_event":
            hit = sub["record_ref"].isin(dropped)
            flagged = dropped
            keys = set(sub["record_ref"])
        elif dtype in detected_sets:
            ks = [(r.record_ref, r.patient_ref, code_to_fid[r.field]) for r in sub.itertuples()]
            hit = pd.Series([k in detected_sets[dtype] for k in ks], index=sub.index)
            flagged, keys = detected_sets[dtype], set(ks)
        elif dtype == "future_dob":
            hit = sub["record_ref"].isin(dob_bad)
            flagged, keys = dob_bad, set(sub["record_ref"])
        elif dtype == "two_animals_one_consult":
            hit = sub["record_ref"].map(lambda c: per_cons.get(c, 0) >= 2)
            flagged, keys = set(per_cons[per_cons >= 2].index), set(sub["record_ref"])
        else:  # unmapped_breed
            def ok(r):
                raw = unmapped_pat.get((r.practice_id, r.record_ref))
                return raw is not None and (r.practice_id, raw) in queued and r.record_ref in unk
            hit = pd.Series([ok(r) for r in sub.itertuples()], index=sub.index)
            flagged, keys = {p for _, p in unmapped_pat}, set(sub["record_ref"])
        detected = int(hit.sum())
        missed = sub[~hit]
        out[dtype] = {
            "label": label, "handling": handling, "injected": int(injected), "detected": detected,
            "missed": int(injected - detected), "flagged_not_injected": int(len(set(flagged) - keys)),
            "missed_records": missed[["injection_id", "practice_id", "record_ref", "field"]].head(10).to_dict("records"),
            "by_practice": {p: {"injected": int(len(g)), "detected": int(hit[g.index].sum())} for p, g in sub.groupby("practice_id")},
        }
    return out


# ------------------------------------------------------------------ E3
def completeness(obs: pd.DataFrame, required_ids: list[str]) -> dict:
    """Required-field slots per practice split into present / unusable / missing in source."""
    o = obs[obs["feature_id"].isin(required_ids) & (obs["status"] != "not_applicable")].copy()
    o["cat"] = o["status"].map(_category)
    res = {}
    for p, g in o.groupby("practice_id"):
        n = len(g)
        c = g["cat"].value_counts()
        res[p] = {"slots": int(n), **{k: int(c.get(k, 0)) for k in ("present", "unusable", "missing")},
                  **{f"{k}_pct": round(100 * c.get(k, 0) / n, 2) for k in ("present", "unusable", "missing")}}
        by_field = {}
        for fid, gg in g.groupby("feature_id"):
            cc = gg["cat"].value_counts()
            by_field[fid] = {k: int(cc.get(k, 0)) for k in ("present", "unusable", "missing")}
        res[p]["by_field"] = by_field
        reasons = g[g["cat"] == "unusable"]["status_reason"].str.replace(r"^V\d+[,V\d]*: ", "", regex=True).str.replace(r"[-\d.]+", "#", regex=True)
        res[p]["unusable_reasons"] = reasons.str.slice(0, 40).value_counts().head(6).to_dict()
    return res


def weekly_completion(obs: pd.DataFrame, asm: pd.DataFrame, required_ids: list[str], threshold: float = 0.90,
                      late_ids: set | None = None) -> dict:
    """V022: per practice-week required-field completion below 90% (WARN), measured at the prediction cutoff.

    Values entered after the cutoff (late_ids = their observation ids) count as missing, as they are at prediction time.
    """
    o = obs[obs["feature_id"].isin(required_ids) & (obs["status"] != "not_applicable")].copy()
    if late_ids:
        o.loc[o["observation_id"].isin(late_ids), "status"] = "not_documented"
    o["week"] = o["assessment_id"].map(asm.set_index("assessment_id")["cutoff_at"]).dt.strftime("%G-W%V")
    g = o.groupby(["practice_id", "week"])["status"].agg(lambda s: (s == "present").mean()).reset_index(name="completion")
    out = {}
    for p, gg in g.groupby("practice_id"):
        out[p] = {"weeks": int(len(gg)), "weeks_below_90pct": int((gg["completion"] < threshold).sum()),
                  "min_completion_pct": round(100 * gg["completion"].min(), 1)}
    return out


# ------------------------------------------------------------------ E1 / Table 2
def harmonisation_examples(truth, ing, std, excluded, practices=("P2", "P3", "P5")) -> dict:
    res = {}
    for p in practices:
        t = truth[(truth["practice_id"] == p) & truth["planted"]].iloc[0]
        asm_id = det_id("asm", p, t["consultation_id"], t["patient_id"])
        raw = ing[ing["assessment_id"] == asm_id].set_index("code")
        s = std[std["assessment_id"] == asm_id].iloc[0]
        late = set(excluded[excluded["assessment_id"] == asm_id]["feature_id"])

        def r(code, unit=True):
            if code not in raw.index or pd.isna(raw.at[code, "raw_value"]):
                return "(blank)"
            u = raw.at[code, "raw_unit"]
            return f"{raw.at[code, 'raw_value']} {u}".strip() if unit and isinstance(u, str) else str(raw.at[code, "raw_value"])

        temp_raw = r("TEMP").replace(" F", " °F").replace(" C", " °C")
        if raw.at["TEMP", "method"] == "auricular":
            temp_raw = f"{raw.at['TEMP', 'raw_value']} auricular"
        temp_canon = "not standardised" if s["temp_dev_status"] == "unsupported_method" else f"{s['temperature_c']:.1f} °C"
        hyd = s["hydration"] if isinstance(s["hydration"], str) else ("excluded (entered after cutoff)" if "F26" in late else "missing (not documented)")
        res[p] = {
            "assessment_id": asm_id,
            "Species": [r("SPECIES", False), s["species"]],
            "Breed group": [r("BREED", False), s["breed_group"]],
            "Weight": [r("WEIGHT"), f"{s['weight_kg']:.2f} kg"],
            "Temperature": [temp_raw, temp_canon],
            "Hydration": [r("HYDRATION", False), hyd],
        }
    return res


def tex(s: str) -> str:
    for a, b in (("\\", r"\textbackslash{}"), ("_", r"\_"), ("&", r"\&"), ("%", r"\%"), ("#", r"\#"), ("°", r"$^\circ$"), ("--", "--")):
        s = s.replace(a, b)
    return s


def _wrap(text: str, width: int = 15) -> str:
    """Break a long canonical value into lines for \\makecell."""
    out, line = [], ""
    for w in text.split():
        if line and len(line) + 1 + len(w) > width:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    return r"\\ ".join(tex(x) for x in out + [line])


def table2_tex(ex: dict) -> str:
    """Practices as rows, fields as columns; each cell shows the recorded value above its canonical form."""
    fields = ("Species", "Breed group", "Weight", "Temperature", "Hydration")
    rows = []
    for p, e in ex.items():
        cells = " & ".join(r"\makecell[l]{" + _wrap(e[f][0]) + r" \\ $\rightarrow$ " + _wrap(e[f][1]) + "}" for f in fields)
        rows.append(f"{p} & {cells} \\\\")
    return "\n".join([
        r"\begin{table}[htbp]", r"\centering\footnotesize", r"\setlength{\tabcolsep}{4pt}",
        r"\caption{One assessment as recorded at three simulated practices (upper line of each cell) and after harmonisation "
        r"($\rightarrow$, lower line). Genuinely missing or late values stay missing.}", r"\label{tab:harmonisation}",
        r"\begin{tabular}{l" + "l" * len(fields) + "}", r"\toprule", "Practice & " + " & ".join(fields) + r" \\", r"\midrule",
        *rows, r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


def table3_designed_tex(e2: dict) -> str:
    rows = [f"{tex(v['label'])} & {v['injected']} & {v['detected']} & {tex(v['handling'])} \\\\" for v in e2.values()]
    return "\n".join([
        r"\begin{table}[htbp]", r"\centering\small",
        r"\caption{Injected defects and their detection. Counts are read from the generator's ground truth.}",
        r"\label{tab:defects}", r"\begin{tabular}{lrrp{6.2cm}}", r"\toprule",
        r"Defect & Injected & Detected & Handling \\", r"\midrule", *rows, r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


HOLDOUT_LABEL = {
    "H1": "Weight in lb labelled kg", "H2": "Temperature digit swap", "H3": "HR/RR swapped",
    "H4": "Thermometer offset, one practice", "H5": "Wrong-patient weight", "H6": "Copy-forward vital signs",
    "H7": "Near-boundary temperature"}
LAYER_LABEL = {"row": "Row rules", "crossfield": "Cross-field check", "history": "History check", "species": "Species bounds",
               "practice_monitor": "Practice monitor"}


def layer_text(cls: str, c: dict) -> str:
    parts = []
    for layer, n in c["detected_by"].items():
        if cls == "H4" and layer == "practice_monitor":
            n = c["weeks_alerted"]
        if n:
            extra = f" of {c['eligible']} eligible" if (cls == "H1" and layer == "history") else ""
            parts.append(f"{LAYER_LABEL[layer]} ({n}{extra})")
    return "; ".join(parts) if parts else "None"


def table3_tex(e8: dict, designed: dict) -> str:
    n_des = sum(v["injected"] for v in designed.values())
    caught = sum(v["detected"] for v in designed.values())
    lead = ("All designed-for defects (8 types, $n = %d$) were caught, confirming rule implementation." % n_des
            if caught == n_des else f"{caught} of {n_des} designed-for defects (8 types) were caught.")
    rows = []
    for cls in sorted(e8["classes"]):
        c = e8["classes"][cls]
        rows.append(f"{tex(HOLDOUT_LABEL[cls])} ({c['unit']}) & {c['injected']} & {c['detected_any']} & {tex(layer_text(cls, c))} \\\\")
    return "\n".join([
        r"\begin{table}[htbp]", r"\centering\small",
        r"\caption{Detection of held-out defects not used to design the validation rules (synthetic data). " + lead + r" "
        r"Layers beyond the row rules were designed before the results were seen; thresholds are proof-of-concept choices. A value can be caught by more than one layer. Replication on a second seed gave similar results; for the thermometer offset it shares the same practice and weeks and is not independent. The offset coincided with naturally low readings at that practice; detection across random placements is assessed in Section~4.3.}",
        r"\label{tab:defects}", r"\begin{tabular}{p{4.6cm}rrp{5.2cm}}", r"\toprule",
        r"Held-out defect (unit) & Injected & Caught & Layer that caught it (count) \\", r"\midrule", *rows,
        r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])


# ------------------------------------------------------------------ Figure 2
def figure2(e3: dict, practices: list[str], out_png, out_pdf, cutoff_pct: dict, threshold: float = 90.0):
    plt.rcParams.update({"font.size": 9, "hatch.linewidth": 0.6, "font.family": "DejaVu Sans"})
    fig, ax = plt.subplots(figsize=(16 / 2.54, 8 / 2.54))
    styles = [("present", "Present", "#4d4d4d", ""), ("unusable", "Unusable (format or invalid value)", "#d9d9d9", "//"), ("missing", "Missing in source", "#ffffff", "xx")]
    ylabels, y = [], 0
    for p in practices:
        for stage, label in (("as_received", "as received"), ("after_mapping", "after mapping")):
            d = e3[p][stage]
            left = 0.0
            for key, _, color, hatch in styles:
                w = d[f"{key}_pct"]
                ax.barh(y, w, left=left, height=0.8, color=color, edgecolor="black", linewidth=0.5, hatch=hatch)
                if key == "present":
                    ax.text(1.0, y, f"{w:.1f}", ha="left", va="center", color="white", fontsize=9)
                left += w
            if stage == "after_mapping":
                ax.plot(cutoff_pct[p], y, marker="D", markersize=5, markerfacecolor="white", markeredgecolor="black", markeredgewidth=0.9, zorder=5)
            ylabels.append(f"{p} {label}")
            y += 1
        y += 0.6
    ys = [i + 0.6 * (i // 2) for i in range(len(ylabels))]
    ax.set_yticks(ys)
    ax.set_yticklabels(ylabels)
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xlabel("Share of required field values (%)")
    ax.axvline(threshold, color="black", linestyle="--", linewidth=1)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    handles = [Patch(facecolor=c, edgecolor="black", hatch=h, label=lbl, linewidth=0.5) for _, lbl, c, h in styles]
    handles.append(Line2D([0], [0], marker="D", color="none", markerfacecolor="white", markeredgecolor="black", markersize=5,
                          label="Present at prediction cutoff"))
    handles.append(Line2D([0], [0], color="black", linestyle="--", linewidth=1, label="Completion criterion (Table 1), 90%"))
    fig.legend(handles=handles, loc="upper center", ncol=2, frameon=False, fontsize=8.6, columnspacing=1.0, handlelength=1.8)
    fig.subplots_adjust(left=0.215, right=0.97, top=0.76, bottom=0.17)
    fig.savefig(out_png, dpi=300)
    fig.savefig(out_pdf)
    plt.close(fig)


# ------------------------------------------------------------------ agreement with truth (sanity)
def truth_agreement(truth, std) -> dict:
    t = truth.copy()
    t["assessment_id"] = [det_id("asm", p, c, pt) for p, c, pt in zip(t.practice_id, t.consultation_id, t.patient_id)]
    m = std.merge(t, on="assessment_id", suffixes=("", "_truth"))
    m = m[m["patient_ref"].notna()]
    checks = {
        "weight_kg": (m["weight_kg"], m["weight_kg_truth"], 0.011), "temperature_c": (m["temperature_c"], m["temperature_c_truth"], 0.051),
        "heart_rate_bpm": (m["heart_rate_bpm"], m["heart_rate_bpm_truth"], 0.5), "respiratory_rate_per_min": (m["respiratory_rate_per_min"], m["respiratory_rate_per_min_truth"], 0.5),
    }
    res = {}
    for k, (a, b, tol) in checks.items():
        ok = a.notna()
        res[k] = {"compared": int(ok.sum()), "within_tolerance": int(((a[ok] - b[ok]).abs() <= tol).sum())}
    for k in ("species", "mobility", "demeanour", "hydration", "respiratory_effort", "complaint_group", "sex"):
        ok = m[k].notna()
        res[k] = {"compared": int(ok.sum()), "within_tolerance": int((m.loc[ok, k] == m.loc[ok, f"{k}_truth"]).sum())}
    return res


# ------------------------------------------------------------------ main
def run(paths: Paths | None = None, with_experiments: bool = True) -> dict:
    paths = paths or Paths()
    paths.ensure("reports")
    paths.figures.mkdir(exist_ok=True)
    paths.tables.mkdir(exist_ok=True)
    cfg = load_practices(paths)
    practices = list(cfg["practices"])
    dictionary = load_dictionary(paths)
    ref = load_reference(paths.clinical_reference)
    now = utc(cfg["run"]["reference_now"])

    inj = pd.read_csv(paths.ground_truth / "injections.csv", dtype=str, keep_default_na=False)
    inj = inj[inj["phase"] == "designed"]          # holdout defects live in their own experiment (E8)
    truth = pd.read_parquet(paths.ground_truth / "truth_visits.parquet")
    ing = pd.read_parquet(paths.canonical / "ingested.parquet")
    asm = pd.read_parquet(paths.canonical / "ingested_assessments.parquet")
    mapped = pd.read_parquet(paths.canonical / "observations.parquet")
    validated = pd.read_parquet(paths.canonical / "validated.parquet")
    failures = pd.read_parquet(paths.canonical / "validation_failures.parquet")
    excluded = pd.read_parquet(paths.canonical / "excluded_post_cutoff.parquet")
    std = pd.read_parquet(paths.canonical / "standardised.parquet")
    queue = pd.read_csv(paths.canonical / "mapping_queue.csv", dtype=str, keep_default_na=False)
    ing_log = json.load(open(paths.canonical / "ingest_log.json"))
    manifest = json.load(open(paths.snapshots / cfg["run"]["dataset_id"] / "manifest.json"))
    features = pd.read_parquet(paths.snapshots / cfg["run"]["dataset_id"] / "features.parquet")

    # integrity: no duplicate records after dedup, one assessment per animal
    assert validated["observation_id"].is_unique and asm["assessment_id"].is_unique

    # E2
    e2 = defect_detection(inj, ing_log, asm, validated, failures, excluded, std, queue, dictionary)

    # E3: as received (no local maps, no unit conversion, no defaults) vs after mapping
    ctx = MapContext.load(paths, ref)
    canonical_groups = {a: v for a, v, st in zip(validated.loc[validated.feature_id == "F07", "assessment_id"],
                                                 validated.loc[validated.feature_id == "F07", "value"],
                                                 validated.loc[validated.feature_id == "F07", "status"]) if st == "present"}
    raw_obs, _ = map_observations(ing, asm, ctx, apply_maps=False, group_override=canonical_groups)
    raw_obs, _ = validate(raw_obs, asm, ref, dictionary, now)
    required = [f["id"] for f in dictionary.required_m2()]
    before, after = completeness(raw_obs, required), completeness(validated, required)
    e3 = {p: {"as_received": before[p], "after_mapping": after[p]} for p in practices}
    for p in practices:      # one denominator at both stages: mapping can move values between segments, never create slots
        assert before[p]["slots"] == after[p]["slots"], f"{p}: slots differ between stages"
    # late entries are absent from the snapshot, so they are missing at prediction time (E4 reports them separately)
    n_late = excluded[excluded.feature_id.isin(required) & (excluded.status == "present")].groupby("practice_id").size()
    slots = {p: after[p]["slots"] for p in practices}
    present_at_cutoff = {p: round(100 * (after[p]["present"] - int(n_late.get(p, 0))) / slots[p], 2) for p in practices}

    # E4
    obs_by_p = validated.groupby("practice_id").size()
    e4 = {"excluded_by_practice": {p: int((excluded["practice_id"] == p).sum()) for p in practices},
          "excluded_share_pct": {p: round(100 * (excluded["practice_id"] == p).sum() / obs_by_p[p], 2) for p in practices},
          "excluded_total": int(len(excluded)),
          "in_features_after_exclusion": int(len(leakage_violations(features, excluded)))}
    assert e4["in_features_after_exclusion"] == 0

    # E6: dog temperature deviation by resolution level and breed type
    dogs = features[(features["species"] == "dog") & (features["temp_dev_missing"] == 0)]
    e6 = {}
    for bt, g in dogs.groupby("breed_type"):
        lv = g["temp_ref_level"].astype(int).value_counts().sort_index()
        e6[bt] = {"n": int(len(g)), "by_level": {str(k): int(v) for k, v in lv.items()},
                  "share_level_pct": {str(k): round(100 * v / len(g), 1) for k, v in lv.items()}}

    # E1
    e1 = harmonisation_examples(truth, ing, std, excluded)

    # E7
    e7 = burden.analyse(dictionary)

    # E5, E8
    e5, e8, e9_block = {}, None, None
    if with_experiments:
        e9_block = e9.compute(paths)[0]
        e8 = experiments.holdout_detection(paths)
        e8["replication"] = {k: {kk: v[kk] for kk in ("unit", "injected", "detected_any", "missed", "detected_by")}
                             for k, v in experiments.holdout_detection(paths, seed=e8["holdout_config"]["replication_seed"])["classes"].items()}
        e8["replication_seed"] = e8["holdout_config"]["replication_seed"]
        e5["reproducibility"] = experiments.reproducibility(paths)
        e5["reference_version_change"] = experiments.reference_version_change(paths, manifest)
        hashes = {"run.manifest_sha256": manifest["manifest_sha256"], "reproducibility.run1": e5["reproducibility"]["run1"],
                  "reproducibility.run2": e5["reproducibility"]["run2"],
                  "reference_version_change.old_manifest_sha256": e5["reference_version_change"]["old_manifest_sha256"]}
        assert len(set(hashes.values())) == 1, f"snapshot hashes disagree (stale pipeline output?): {hashes}"

    quality = {
        "run": {"dataset_id": manifest["dataset_id"], "clinical_reference_version": manifest["clinical_reference_version"],
                "manifest_sha256": manifest["manifest_sha256"], "synthetic": True, "provet_connection": False,
                "note": "Synthetic, Provet-shaped records. Engineering behaviour only: no clinical validity or performance claims."},
        "counts": {"practices": len(practices), "assessments": int(len(asm)), "consultations": int(asm["consultation_ref"].nunique()),
                   "patients": int(asm["patient_ref"].nunique()), "observation_records": int(len(validated)),
                   "events_read": ing_log["events_read"], "duplicate_events_dropped": len(ing_log["duplicates_dropped"]),
                   "stale_event_versions_skipped": ing_log["skipped_versions"], "snapshot_rows": manifest["rows"],
                   "quarantined_assessments": manifest["quarantined"], "quarantined_by_rule": manifest["quarantined_by_rule"],
                   "mapping_queue_entries": int(len(queue)), "weight_history_baselines": int((features["weight_change_missing"] == 0).sum())},
        "e1_harmonisation": e1, "e2_defects": e2,
        "e3_completeness": e3, "e3_notes": {
            "required_features": required, "denominator": "present + unusable + missing; not_applicable excluded; computed before any cutoff filtering (spec §21.1)",
            "present_pct_at_cutoff_excluding_late_entries": present_at_cutoff, "weekly_completion_v022": weekly_completion(validated, asm, required, late_ids=set(excluded["observation_id"]))},
        "e4_leakage": e4, "e5_reproducibility": e5, "e8_holdout": e8, "e9_h4_placements": e9_block, "e6_breed_fallback_dog_temperature": e6, "e7_capture_burden": e7,
        "agreement_with_truth": truth_agreement(truth, std),
    }
    with open(paths.reports / "quality.json", "w", encoding="utf-8") as fh:
        json.dump(quality, fh, indent=1, sort_keys=True, default=str, ensure_ascii=False)

    figure1.draw(paths)
    figure2(e3, practices, paths.figures / "fig2_completeness.png", paths.figures / "fig2_completeness.pdf", present_at_cutoff)
    (paths.tables / "table2_defects.tex").write_text(
        table3_tex(e8, e2) if e8 else table3_designed_tex(e2), encoding="utf-8")
    return quality


def main():
    q = run(with_experiments="--no-experiments" not in sys.argv)
    print(json.dumps({k: q[k] for k in ("counts",)}, indent=1))
    for k, v in q["e2_defects"].items():
        print(f"{k:26s} injected {v['injected']:5d} detected {v['detected']:5d} missed {v['missed']:3d} flagged-not-injected {v['flagged_not_injected']}")
    print("E5:", json.dumps(q["e5_reproducibility"], indent=1))
    print("E7:", q["e7_capture_burden"]["sentence"])


if __name__ == "__main__":
    sys.exit(main())
