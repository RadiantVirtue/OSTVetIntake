"""Table and report wording for Section 3.2, generated from quality_s3.json. Wording is only emitted if the facts it states hold."""
from __future__ import annotations

from pathlib import Path


def facts(q: dict) -> dict:
    sel = q["selected_candidate"]
    rc = q["reference_change"]
    inputs_changed = set(rc["lineage_diff_run1_vs_run3"][sel]["inputs_changed"])
    gate = q["release_gate"]["demo_sets"]
    att = q["registry"]["promotion_attempts"]
    return {
        "identical": q["reproducibility"]["identical"],
        "new_hash": rc["model_bundle_sha256"][sel]["changed"],
        "lineage_isolated": inputs_changed <= {"clinical_reference_version", "dataset_manifest_sha256"} and "clinical_reference_version" in inputs_changed,
        "blocked_at_50": gate["n50"]["status"] == "BLOCKED" and gate["n50"]["n_true_l3"] == 50,
        "evaluated_ge150": gate["ge150"]["status"] in ("PASS", "FAIL"),
        "refused": all(v["refused"] for v in att.values()),
    }


def short(h: str) -> str:
    return h[:12]


def write_outputs(q: dict, out: Path) -> None:
    sel, rc, gate, att = q["selected_candidate"], q["reference_change"], q["release_gate"]["demo_sets"], q["registry"]["promotion_attempts"]
    c = q["reproducibility"]["candidates"][sel]
    n_ge = gate["ge150"]["n_true_l3"]
    gv = gate["ge150"]["gates"]
    names = {"evidence": "evidence", "l3_recall": "L3 recall", "l3_to_l1": "L3$\\rightarrow$L1"}
    ge_txt = "gates evaluated (pass/fail only): " + ", ".join(f"{names[k]} {v}" for k, v in gv.items())
    rows = [
        ("Model hash, run 1", r"\texttt{%s}" % short(c["run1"])),
        ("Model hash, run 2", r"\texttt{%s}" % short(c["run2"]) + (" (identical)" if c["files_identical"] else " (DIFFERENT)")),
        (f"Model hash, reference {rc['old_version']} $\\rightarrow$ {rc['new_version']}", r"\texttt{%s} (changed)" % short(rc["model_bundle_sha256"][sel]["after"])
         if rc["model_bundle_sha256"][sel]["changed"] else r"\texttt{%s} (unchanged)" % short(rc["model_bundle_sha256"][sel]["after"])),
        ("Release gate, 50 urgent cases", gate["n50"]["reason"].replace("<", r"$<$")),
        (f"Release gate, {n_ge} urgent cases", ge_txt),
        ("Promotion without approval tag", "refused" if att["gates_passed_true_but_no_clinical_approval"]["refused"] else "NOT REFUSED"),
    ]
    tex = ["\\begin{table}[htbp]", "\\centering\\small",
           "\\caption{Reproducibility and release-gate demonstration on synthetic placeholder labels (no performance is claimed). "
           "Hashes are the first 12 hex digits of the SHA-256 of the selected candidate's model files. "
           "The 50- and 216-case rows use sets drawn from all eligible rows, including development rows, to exercise the gate; they are not test-set evaluations.}",
           "\\label{tab:s3repro}", "\\begin{tabular}{p{5.6cm}p{7.4cm}}", "\\toprule", "Item & Result \\\\", "\\midrule"]
    tex += [f"{a} & {b} \\\\" for a, b in rows]
    tex += ["\\bottomrule", "\\end{tabular}", "\\end{table}", ""]
    (out / "table_s3_reproducibility.tex").write_text("\n".join(tex), encoding="utf-8")

    f = facts(q)
    if all(f.values()):
        text = ("Using synthetic placeholder labels, retraining from the same snapshot produced byte-identical models; changing one reference interval "
                "produced a new model whose tracked lineage isolated the change. The release gate blocked a test set with 50 urgent cases as insufficient "
                "evidence, and the registry refused promotion without clinical approval. No performance is claimed.")
    else:
        text = "% NOT EMITTED: a statement in the Section 3.2 wording does not hold: " + ", ".join(k for k, v in f.items() if not v)
    (out / "snippets_s3.tex").write_text("% Generated from quality_s3.json by `make train`. Do not edit by hand.\n% Section 3.2 wording\n" + text + "\n", encoding="utf-8")
    (out / "README.txt").write_text(
        "Section 3 PoC: reproducibility and release-gate demonstration. Labels are SYNTHETIC placeholders (label_source = synthetic_placeholder).\n"
        "quality_s3.json            hashes of both runs, identical flag, reference-change lineage diff, gate results, registry refusals\n"
        "table_s3_reproducibility.tex   small table for Section 3.2 (needs booktabs)\n"
        "snippets_s3.tex            report wording, emitted only if every statement in it holds\n"
        "Regenerate with `make train` in vet-intake-poc (needs `make report` first).\n", encoding="utf-8")
