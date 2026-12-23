# vet-intake-poc

Proof of concept for Section 2 (Data Management and Governance) of the veterinary triage report.
It implements `Section2_Intake_PoC_Design.md` against `Veterinary_Triage_System_Reference_v2.2.md`.

**What it shows:** features can be collected from practice systems that record data differently, then
harmonised, validated, leakage-controlled and reproducibly snapshotted.
**What it does not show:** clinical validity, model performance, real workload saving, or any connection
to Provet. The records are synthetic and Provet-*shaped* (invented field names, VeNom-*style* placeholder
codes). The distributions exercise the pipeline and are not estimates of real practice data.

## Run it

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
make all          # clean, generate, pipeline, report (incl. E5 experiments), tests   (~1 min)
# or, one target at a time:  make data | pipeline | report | test
# or, via DVC:               dvc repro
```

Outputs: `data/reports/quality.json` (every number for the report), `figures/fig2_completeness.{png,pdf}`,
`tables/table2_defects.tex`, `figures/fig1_pipeline.*`, `data/snapshots/ds_poc_0001/{features.parquet,manifest.json}`.

## Layout

| Path | Purpose |
|---|---|
| `src/intake/generate.py`, `dialects.py` | Synthetic payloads, five practice dialects, injected defects + ground truth |
| `adapter.py` | Mock PMS adapter: event dedup, version skipping, one assessment per animal |
| `mapping.py` | Local → canonical codes and units. No fuzzy matching; unmapped values go to the mapping queue |
| `validate.py` | Pandera schema + rules V001–V012, V015, V016 (V009 added); quarantine |
| `standardise.py` | Cutoff filter, then intervals with 6-level fallback, life stage, breed group, pain, BCS, weight baseline |
| `snapshot.py` | Cutoff rule, Parquet + manifest + SHA-256 |
| `report.py`, `burden.py`, `experiments.py` | E1–E8, Figure 2, Tables 2 and 3 |
| `clinical_reference/` | Versioned reference data (0.1.0), copied from the spec's seed values |
| `config/` | Practice dialects, per-practice local maps, feature dictionary with burden scores |

`make maps` regenerates `breeds.csv`, `complaint_groups.csv` and `config/local_maps/` from `dialects.py`.

## Decisions where the spec or design doc was silent or conflicted

1. **Unmapped breed strings** become `dog_unknown`/`cat_unknown` and join the mapping queue (design §5.3, §10). Reference spec §11.6 would size an
   unknown-breed dog from its weight; the PoC applies that rule only to a *recorded* crossbreed/unknown VeNom code, never to a string it could not map.
2. **Cutoff filter runs at the start of the `standardise` stage**, not in `snapshot`. Deriving first and filtering later would let a late weight
   shape `breed_group` or the baseline. `snapshot` re-checks that no excluded value reached `features.parquet` and fails the build if one did.
3. **Quarantine is per assessment.** An assessment with any TRAIN-severity failure is left out of `features.parquet`; the failing observations are in
   `data/quarantine/quarantine.parquet` with rule ids. Live behaviour (field becomes `invalid`) is unchanged.
4. **Breed table, VeNom codes and complaint codes are invented placeholders.** `breed_type` comes from the spec §36.1 proposal; domestic cats are typed `crossbreed`
   so that §11.6 maps them to `cat_domestic`. Dog breed volume is weighted towards Labradors so the demonstration partition has data.
5. **P2 has no default unit**, so the injected missing units are `invalid` (V011). The other practices default to kg and °C.
6. **E3 is computed before the cutoff filter**, as spec §21.1 defines completion. Late entries therefore count as present there; the share that is
   still present at the cutoff is reported separately (`e3_notes.present_pct_at_cutoff_excluding_late_entries`). "Unusable" covers every value present in the
   source but not usable (unit, unmapped code, invalid enum, out of range), so some hatching remains after mapping.
7. **Capture burden (E7):** F11/F12 are "0–1" in the spec and counted as 1 (conservative). The 12 burden-0 features include the 6 engineered ones, which derive
   from inputs that may need entry; the raw-only count (6 of 35) is in `quality.json`. This is the design classification, not measured time.
8. **Manifest hash** follows the design doc (`json.dumps(sort_keys=True, separators=(",", ":"))`), not RFC 8785 JCS. It includes `code_commit`, so a new commit gives
   a new hash by design; E5 pins the commit so the comparison isolates the reference version.
9. **Planted case:** patient 0001 at every practice is the same animal in that practice's dialect (feeds Table 2 and the AT-01 test). Its dialect features are forced
   (P2 grams/°F, P3 `Labrador Retriver`, P5 auricular and a late hydration entry). Random injections never touch it.
10. Smaller choices: IDs are deterministic ULID-shaped hashes (reproducibility); `injections.csv` gains a `patient_ref` column; puppies and kittens
    grow towards adult weight (a synthetic assumption); panting is not generated; V013 (stale) and V017–V021 are not implemented; V022 is reported per practice-week.

## PoC versus production

| Concern | Production | PoC |
|---|---|---|
| Source | Provet REST API + webhooks | Mock JSONL payloads |
| Queue | SQS | In-memory event list |
| Validation | Glue Data Quality | Pandera + Python rules |
| Storage and versioning | S3 versioning + manifests | Local Parquet + DVC |
| Orchestration | Step Functions | DVC stages / Makefile |
| Labels | Blinded veterinary audit | Not implemented |

## Tests

`pytest` runs 41 tests: golden vectors GV01–GV06 and GV08–GV15 (derivation parts), mapping, dedup, two-animal split, cutoff, validation rules, reproducibility, reference-version change,
and an end-to-end small run asserting every injected defect is detected and the planted animal gives identical rows at P1–P3.


## Held-out defect evaluation (E8) and feedback changes

- `config/holdout_defects.yaml` defines seven held-out defect classes (H1–H7), seed 20260202 and replication seed 20260303. Only `generate.py` may read it (enforced by a test). **Commit it before changing any validator**; `quality.json` records its sha256 and last commit.
- Extra layers beyond row rules V001–V016: cross-field V023 (`checks_crossfield.py`), history V024/V025 (`checks_history.py`), species bounds V026 (`checks_species.py`), practice monitor (`monitor_practice.py`). All thresholds are PoC choices.
- Deviations from the feedback wording: the monitor uses a 5-week rolling window (weekly volume is below the 30-reading minimum); V024 compares against the median of the prior 365 days.
- Results are reported by layer with misses kept: H2 (digit swap) is a negative control that nothing catches, H4 (thermometer offset) is missed, and H7 is caught only above 44.0 C.
- Figure 2 uses identical slots in both stages (asserted and tested); the diamond marks completion at the prediction cutoff. Burden uses raw features only (`features_raw`, `features_with_derived`).
- LaTeX output is not compiled here (no pdflatex); needs `booktabs, graphicx, makecell`.
- Numbering: the harmonisation table is no longer built (its E1 numbers stay in `quality.json`); the held-out defects table is Table 2 (`tables/table2_defects.tex`). Figure 1 (`figure1.py`) shows source types and arrival timing; the timings are design assumptions.
- V024 skips animals under 18 months. The practice monitor adjusts each reading for species (reference midpoint). `report.py` asserts that the four snapshot hashes in `quality.json` agree.
- H4 sensitivity: the same offset is placed at other practice/week positions on the clean data (`placement_sensitivity` in `quality.json`).

## Section 3 PoC: reproducibility and release-gate demonstration (`make train`)

Labels are **synthetic placeholders** (`src/train/synth_labels.py`, documented rule, seed 20260505); every label file, MLflow run and registered version carries `label_source = synthetic_placeholder`. No performance figure is computed for reporting.

- `src/train/`: `splits.py` (spec 17.2), `encode.py` (M1/M2, representation B; M1-B = 57 columns, M2-B = 74), `models.py` (LR with CV over the TRAIN hash folds, LightGBM with the 18.2 settings, Platt calibration, 19 thresholds), `rules.py` (M0, 6.2 combine), `gate.py` (21.3 evidence, recall and L3-to-L1 gates), `registry.py` (promotion guard), `run_all.py` (orchestrator), `outputs.py`.
- Models are saved as canonical JSON (LR) or LightGBM text; never pickled. Each run is a fresh process; hashes are compared on artifacts, not run ids.
- `run_all` retrains twice, then once on the reference 0.2.0 snapshot (from the `make report` reference-change experiment), compares tracked lineage, runs the gate on real test sets and on demo sets, and tries promotions. Outputs in `s3/`.
- PoC simplifications: no red-flag or REVIEW rules (so model eligibility has no rule exclusions); M0 omits the vomiting/diarrhoea/coughing fields the PoC snapshot lacks; candidate selection uses spec 20.2 steps 2-3 on validation only; of the 21.3 gates only evidence, recall and L3-to-L1 are implemented, the rest are listed as not evaluated, so `gates_passed` can never be true in the PoC. The "50" and "216" gate demos use sets drawn from all eligible rows including development rows; the real external and temporal test sets are blocked on evidence. The promotion guard is a wrapper (`registry.promote`); production enforces it with registry permissions.
- The lockfile is `requirements.txt` (pinned). numpy is pinned to 2.1.3 as in spec 18.4; pandera (0.21.1 vs 0.21.0) and pydantic (2.14.4 vs 2.10.x) still differ from the spec table.
