"""Collect everything the report needs into `results/` (drop it into Overleaf). Numbers come from quality.json."""
from __future__ import annotations

import json
import shutil

from .common import Paths
from .e9 import section2_text
from .report import tex


def run(paths: Paths | None = None) -> None:
    paths = paths or Paths()
    out = paths.figures.parent / "results"
    if out.exists():
        shutil.rmtree(out)
    (out / "figures").mkdir(parents=True)
    (out / "tables").mkdir()
    for f in ("fig1_pipeline.pdf", "fig1_pipeline.png", "fig2_completeness.pdf", "fig2_completeness.png"):
        shutil.copy(paths.figures / f, out / "figures" / f)
    for f in ("table2_defects.tex",):
        shutil.copy(paths.tables / f, out / "tables" / f)
    shutil.copy(paths.reports / "quality.json", out / "quality.json")

    q = json.load(open(paths.reports / "quality.json"))
    e5, e7, e8, e3 = q["e5_reproducibility"], q["e7_capture_burden"], q["e8_holdout"], q["e3_completeness"]
    cut = q["e3_notes"]["present_pct_at_cutoff_excluding_late_entries"]
    rep, ref = e5["reproducibility"], e5["reference_version_change"]
    des = q["e2_defects"]
    n_des, caught = sum(v["injected"] for v in des.values()), sum(v["detected"] for v in des.values())
    cl = e8["classes"]
    rec = [c for k, c in cl.items() if k != "H4"]                         # classes counted in values or assessments
    n_rec, n_row = sum(c["injected"] for c in rec), sum(c["detected_by"]["row"] for c in rec)
    n_more = sum(c["detected_any"] for c in rec) - n_row
    h2, h4 = cl["H2"], cl["H4"]
    h2_txt = ("passed every check" if h2["detected_any"] == 0 else f"was caught in only {h2['detected_any']} of {h2['injected']} cases")
    s2 = section2_text(q)
    wk = q["e3_notes"]["weekly_completion_v022"]["P5"]
    rep8 = e8["replication"]
    rep_txt = ", ".join(f"{k} {v['detected_any']}/{v['injected']}" for k, v in sorted(rep8.items()))
    lines = [
        "% Generated from quality.json by `make results`. Do not edit by hand.",
        "% Section 2.1 (capture burden)",
        tex(e7["sentence"]) + "%",
        "% Section 2.2 (reproducibility)",
        (f"Two clean runs produced identical snapshot hashes{'' if rep['identical'] else ' (NOT the case in this run)'}; changing one reference interval "
         f"({ref['old_version']} $\\rightarrow$ {ref['new_version']}) changed the hash and altered only the {ref['rows_with_rr_dev_changed']} rows affected, "
         "in the respiratory-rate deviation column."),
        "% Section 2.2 (completeness at the cutoff; supports Figure 2 and the Table 1 Data row)",
        ("At the prediction cutoff, completion is "
         + ", ".join(f"{p} {cut[p]:.1f}\\% (record: {e3[p]['after_mapping']['present_pct']:.1f}\\%)" for p in e3)
         + ". Suggested Table 1 Data row: $\\geq 90\\%$ completion of applicable required fields \\emph{at the prediction cutoff}."),
        "% Section 2.2 text (about 150 words), filled from quality.json",
        ("A proof of concept on synthetic, Provet-shaped records from five simulated practices tested the intake design; it demonstrates engineering behaviour, "
         "not clinical performance. Mapping resolved local codes and units, so one assessment gave identical canonical values at P2 and P3 while genuinely missing "
         "or late values stayed missing. "
         + ("Every designed-for defect was caught" if caught == n_des else f"{caught} of {n_des} designed-for defects were caught")
         + ", but this only confirms implementation, so seven held-out defect types were injected without changing the rules (Table~\\ref{tab:defects}). "
         f"Row-level rules caught {n_row} of {n_rec} affected values or assessments; history, cross-field and species checks caught {n_more} more. "
         f"{s2['clause']} A transposed temperature {h2_txt}, "
         "showing why clinical audit remains necessary. "
         f"Completeness separated format problems from genuine gaps (Figure~\\ref{{fig:completeness}}): P4 remained at {e3['P4']['after_mapping']['present_pct']:.1f}\\% "
         f"because its template lacks two fields. At the prediction cutoff, P5 fell from {e3['P5']['after_mapping']['present_pct']:.1f}\\% to {cut['P5']:.1f}\\% "
         f"because values were entered after consultations closed, so completion should be measured at the cutoff (P5 fell below 90\\% in {wk['weeks_below_90pct']} of {wk['weeks']} weeks). Two clean runs produced identical snapshot hashes."),
        "% Table 1, Data row (Section 1)",
        r"Data: $\geq 90\%$ completion of applicable required fields \emph{at the prediction cutoff}",
        "",
        "% Figure 1 environment (replaces the sources table; graphicx assumed)",
        r"\begin{figure*}[htbp]", r"\centering", r"\includegraphics[width=\textwidth]{figures/fig1_pipeline.pdf}",
        r"\caption{Data generation pipeline from capture to training snapshot. Source shapes show the source type, with its arrival timing relative to the prediction cutoff "
        r"(design assumptions, not measurements). Solid arrows carry features, dashed arrows labels, dotted arrows versioned clinical configuration; nodes tagged PoC were implemented on synthetic data.}",
        r"\label{fig:pipeline}", r"\end{figure*}", "",
        "% Cost of the extra layers (Section 2.2 or Table 2 discussion)",
        (lambda lf: "The extra layers also cost review effort: outside the injected defects, "
         f"the history check flagged {lf['history']['flagged_other']} assessments (against {lf['history']['flagged_in_holdout']} inside), "
         f"the cross-field check {lf['crossfield']['flagged_other']}, and the species bounds {lf['species']['flagged_other']}, "
         "so each added check should be weighed against alert fatigue. Animals under 18 months are excluded from the weight-change check because growth is expected.")(e8["layer_flags"]),
        f"% Replication on a fresh seed ({e8['replication_seed']}), caught/injected: {rep_txt}",
        f"% Note for Table 2: {des['future_dob']['injected']} future dates of birth quarantined {q['counts']['quarantined_by_rule'].get('V002', 0)} assessments, because those animals had several visits.",
        "", r"% Figure 2 environment (graphicx, booktabs, makecell and caption packages assumed)",
        r"\begin{figure}[htbp]", r"\centering", r"\includegraphics[width=\columnwidth]{figures/fig2_completeness.pdf}",
        r"\caption{Required-field completeness by simulated practice before and after mapping. Mapping removes format problems (diagonal hatch); "
        r"remaining gaps (cross hatch) are genuinely missing and need template changes rather than code fixes. Diamonds mark the share present at the prediction cutoff.}",
        r"\label{fig:completeness}", r"\end{figure}", ""]
    (out / "snippets.tex").write_text("\n".join(lines), encoding="utf-8")
    (out / "README.txt").write_text(
        "Synthetic, Provet-shaped data from five simulated practices. Engineering behaviour only; no clinical claims.\n"
        "Use: \\input{tables/table2_defects} (Table 2) and the Figure 1 and Figure 2 PDFs in figures/; needs \\usepackage{booktabs,graphicx,makecell}.\n"
        "snippets.tex holds the Figure 2 environment and the report sentences, filled from quality.json.\n"
        "Regenerate with `make results` in vet-intake-poc.\n")
    print("wrote", out)


if __name__ == "__main__":
    run()
