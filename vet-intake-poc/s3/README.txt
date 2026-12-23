Section 3 PoC: reproducibility and release-gate demonstration. Labels are SYNTHETIC placeholders (label_source = synthetic_placeholder).
quality_s3.json            hashes of both runs, identical flag, code commit and dirty flag, reference-change lineage diff, gate results, registry refusals
table_s3_reproducibility.tex   small table for Section 3.2 (needs booktabs)
snippets_s3.tex            report wording, emitted only if every statement in it holds
Regenerate with `make train` in vet-intake-poc (needs `make report` first; refuses to run on a dirty code tree unless TRAIN_ALLOW_DIRTY=1).
