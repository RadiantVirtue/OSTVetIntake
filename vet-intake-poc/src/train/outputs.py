"""Table and report wording for Section 3.2, generated from quality_s3.json. Wording is only emitted if the facts it states hold."""
from __future__ import annotations

from pathlib import Path


def facts(q: dict) -> dict:
    sel = q["selected_candidate"]
    rc = q["reference_change"]
    inputs_changed = set(rc["lineage_diff_run1_vs_run3"][sel]["inputs_changed"])
    real = q["release_gate"]["real_test_sets"]
    att = q["registry"]["promotion_attempts"]
    return {
        "identical": q["reproducibility"]["identical"],
        "new_hash": rc["model_bundle_sha256"][sel]["changed"],
        "lineage_isolated": inputs_changed <= {"clinical_reference_version", "dataset_manifest_sha256", "dataset_content_sha256"} and "clinical_reference_version" in inputs_changed,
        "both_real_test_sets_blocked": all(v["status"] == "BLOCKED" for v in real.values()),
        "refused": all(v["refused"] for v in att.values()),
        "clean_code_tree": not q["inputs"]["code_dirty"],
    }


def short(h: str) -> str:
    return h[:12]


def write_outputs(q: dict, out: Path) -> None:
    sel, rc, att = q["selected_candidate"], q["reference_change"], q["registry"]["promotion_attempts"]
    real = q["release_gate"]["real_test_sets"]
    c = q["reproducibility"]["candidates"][sel]
    ch = rc["model_bundle_sha256"][sel]
    rows = [
        ("Model hash, run 1", r"\texttt{%s}" % short(c["run1"])),
        ("Model hash, run 2", r"\texttt{%s}" % short(c["run2"]) + (" (identical)" if c["files_identical"] else " (DIFFERENT)")),
        (f"Model hash, reference {rc['old_version']} $\\rightarrow$ {rc['new_version']}", r"\texttt{%s} (%s)" % (short(ch["after"]), "changed" if ch["changed"] else "unchanged")),
        (f"Release gate, external test set ({real['external_test']['n_true_l3']} urgent cases)", real["external_test"]["reason"].replace("<", r"$<$")),
        (f"Release gate, temporal test set ({real['temporal_test']['n_true_l3']} urgent cases)", real["temporal_test"]["reason"].replace("<", r"$<$")),
        ("Promotion without approval tag", "refused" if att["gates_passed_true_but_no_clinical_approval"]["refused"] else "NOT REFUSED"),
    ]
    tex = ["\\begin{table}[htbp]", "\\centering\\small",
           "\\caption{Reproducibility and release-gate demonstration on synthetic placeholder labels (no performance is claimed). "
           "Hashes are the first 12 hex digits of the SHA-256 of the selected candidate's model files. Both held-out test sets hold fewer urgent cases than the "
           "150 the evidence gate requires.}",
           "\\label{tab:s3repro}", "\\begin{tabular}{p{5.6cm}p{7.4cm}}", "\\toprule", "Item & Result \\\\", "\\midrule"]
    tex += [f"{a} & {b} \\\\" for a, b in rows]
    tex += ["\\bottomrule", "\\end{tabular}", "\\end{table}", ""]
    (out / "table_s3_reproducibility.tex").write_text("\n".join(tex), encoding="utf-8")

    f = facts(q)
    n_ext, n_tmp = real["external_test"]["n_true_l3"], real["temporal_test"]["n_true_l3"]
    if all(f.values()):
        text = ("Using synthetic placeholder labels, retraining from the same snapshot produced byte-identical models; changing one reference interval "
                "produced a new model whose tracked lineage isolated the change. The release gate blocked both held-out test sets for insufficient evidence "
                f"({n_ext} and {n_tmp} urgent cases against a minimum of 150), and the registry refused promotion without passed gates or clinical approval. "
                "No performance is claimed.")
        enforce = ("In this proof of concept the promotion rule is enforced by a wrapper function; in production it is enforced by registry permissions "
                   "(for example a manual approval status that only the clinical governance role can set), not by client code.")
    else:
        text = "% NOT EMITTED: a statement in the Section 3.2 wording does not hold: " + ", ".join(k for k, v in f.items() if not v)
        enforce = ""
    (out / "snippets_s3.tex").write_text("% Generated from quality_s3.json by `make train`. Do not edit by hand.\n% Section 3.2 wording\n" + text +
                                         "\n\n% Section 3.3 or 4.2 clause on how approval is enforced\n" + enforce + "\n", encoding="utf-8")
    (out / "README.txt").write_text(
        "Section 3 PoC: reproducibility and release-gate demonstration. Labels are SYNTHETIC placeholders (label_source = synthetic_placeholder).\n"
        "quality_s3.json            hashes of both runs, identical flag, code commit and dirty flag, reference-change lineage diff, gate results, registry refusals\n"
        "table_s3_reproducibility.tex   small table for Section 3.2 (needs booktabs)\n"
        "snippets_s3.tex            report wording, emitted only if every statement in it holds\n"
        "Regenerate with `make train` in vet-intake-poc (needs `make report` first; refuses to run on a dirty code tree unless TRAIN_ALLOW_DIRTY=1).\n", encoding="utf-8")
