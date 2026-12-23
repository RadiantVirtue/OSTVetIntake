# Section 2 Proof of Concept — Veterinary Data Intake and Standardisation

**Design document · v1.0 · 20 December 2026**
**Report section:** 2 Data Management and Governance (mainly 2.1 and 2.2)
**Companion to:** Veterinary Triage System Reference Specification v2.2 (the "reference spec"). Section numbers like "§11.2" refer to it.

---

## 1. Purpose

### 1.1 The question this answers

> Can the features the triage model needs be collected from existing practice systems with little extra nurse entry, and made consistent, validated, leakage-free and reproducible across practices that record data differently?

This follows your earlier direction: no performance targets, no synthetic clinical labels, no model. The proof of concept (PoC) shows ease of logging and ingestion, and how data quality can be improved and compared across practices.

### 1.2 What it demonstrates

1. Records from five simulated practices, each with its own recording habits, are harmonised into identical canonical rows (VeNom-style codes, SI units).
2. Genuine missing data are distinguished from formatting problems, so each practice gets the right fix (mapping change vs template change).
3. Known, deliberately injected defects are detected and handled (quarantine for training, review in live use).
4. Information entered after the prediction cutoff never enters a snapshot (leakage control).
5. Measurements are standardised against versioned reference intervals with the fallback chain, so crossbreeds and breeds without norms are handled explicitly.
6. The pipeline is reproducible: same inputs give the same snapshot hash; changing the reference-data version changes the hash and only the affected values.
7. Most model features come from the PMS or derivation rather than new entry (capture-burden analysis).

### 1.3 What it does not demonstrate (state this in the report)

- No clinical validity, model performance or real workload saving.
- No connection to Provet. The mock records imitate the general shape of a REST API with webhooks; field names are invented and would need confirming in a Provet sandbox.
- Synthetic distributions are assumptions, not estimates of real practice data.

Suggested report wording: *"A proof of concept on synthetic, Provet-shaped records from five simulated practices tested the intake design. It demonstrates engineering behaviour, not clinical performance."*

---

## 2. What goes in the report

Word budget for PoC material inside Section 2: **about 150 words of text** plus captions. Everything else is shown in the figure and tables.

| Item | Placement | Content | Size |
|---|---|---|---|
| **Figure 1** | 2.2 | Data generation pipeline diagram (the placeholder you already have). Shows the production design; label PoC components where they differ (§9) | Full width |
| **Table 2** | 2.2 | Before/after harmonisation for one animal-visit-like row from three practices, 5 fields | ~6 rows × 4 columns |
| **Figure 2** | 2.2 | Required-field completeness by practice: "as received" vs "after mapping", stacked into *present* / *missing (genuine)* / *unusable (format)* | Half width |
| **Table 3** | 2.2 | Injected defects: type · injected · detected · handling | ~8 rows × 4 columns |
| One sentence | 2.2 | Reproducibility result (E5) | — |
| One sentence | 2.1 | Capture burden result (E7): "X of N model features need no new entry" | — |

If words get tight, drop Table 2 first (Figure 2 and Table 3 carry the argument).

**Accessibility (required by the brief):** no meaning carried by colour alone. Use hatching and labels in Figure 2; shapes and line styles in Figure 1.

---

## 3. Tooling

| Purpose | Tool | Version (pin in `requirements.txt`) |
|---|---|---|
| Language | Python | 3.12 |
| Data frames | pandas | 2.2.x |
| Columnar storage | pyarrow (Parquet) | 18.x |
| Record schemas | pydantic | 2.x |
| Dataset validation | pandera | 0.21.x |
| Config | PyYAML | 6.x |
| Figures | matplotlib | 3.9.x |
| Tests | pytest | 8.x |
| Pipeline and data versioning | DVC | 3.x |

Production counterparts for the report's tools table (2.4): Pandera → AWS Glue Data Quality; DVC + local Parquet → S3 versioning + manifests; Makefile/DVC stages → Step Functions.

All randomness uses `numpy.random.default_rng(20260101)`.

---

## 4. Repository layout

```text
vet-intake-poc/
  README.md
  requirements.txt
  Makefile                      # make data | pipeline | report | test | all
  dvc.yaml                      # stages: generate → ingest → map → validate → standardise → snapshot → report
  clinical_reference/           # version 0.1.0 (copy of reference spec seed values)
    VERSION
    intervals.yaml
    breeds.csv
    complaint_groups.csv
    pain_instruments.yaml
    life_stages.yaml
    plausibility.yaml
  config/
    practices.yaml              # the five practice "dialects" (§5.2)
    local_maps/P1..P5/{species,breeds,reasons,units}.csv
    feature_dictionary.yaml     # subset of reference spec §10 with burden scores
  src/intake/
    generate.py                 # synthetic mock API payloads + ground truth
    adapter.py                  # mock PMS adapter (reads payloads, dedupes events)
    mapping.py                  # local → canonical codes and units
    observations.py             # observation records and status vocabulary
    validate.py                 # validation rules V001–V022 subset
    standardise.py              # reference intervals, deviations, life stage, breed group, pain, BCS, weight baseline
    snapshot.py                 # cutoff filter, Parquet + manifest + hash
    report.py                   # quality report, figures, tables
    burden.py                   # capture-burden analysis
  data/                         # DVC-tracked, not in git
    raw/  ground_truth/  canonical/  quarantine/  snapshots/  reports/
  tests/
  figures/
```

---

## 5. Synthetic data

### 5.1 Population

| Parameter | Value |
|---|---|
| Practices | 5 (P1–P5) |
| Simulation window | 2025-01-01 to 2026-06-30 (18 months, so weight baselines exist) |
| Patients | 1,500 (300 per practice) |
| Consultations | 3,000 (≈2 per patient; 30% of patients have 3–5 visits) |
| Species | 60% dog, 40% cat (synthetic assumption) |
| Dog breeds | 20 named breeds from `breeds.csv` (include ≥4 brachycephalic) + 25% crossbreed + 3% unknown |
| Cat breeds | 85% domestic (DSH/DLH), 10% named pedigree (incl. Persian, Exotic Shorthair), 5% unknown |
| Age at first visit | uniform 3–180 months (dogs), 3–200 (cats) |
| Complaint groups | sample from cg01–cg16 with cg01 at 40% |

Vital signs: draw from normal distributions centred on the midpoint of the species seed interval (reference spec §11.2), SD = interval width / 4, so ≈95% fall inside; then make 10% deliberately abnormal (shift by ±1–2 interval widths). Weights: per-patient adult weight from breed `expected_adult_weight_kg` × N(1, 0.1); visit weights vary by N(0, 2%); 5% of patients lose 8–15% over 6 months.

These distributions exist only to exercise the pipeline. Do not report them as realistic.

### 5.2 Practice dialects

Each practice records the same underlying truth differently. This is the core of the demonstration.

| Practice | Dialect | Specific behaviour |
|---|---|---|
| P1 | Clean reference | Canonical codes, kg, °C rectal, full structured template |
| P2 | Legacy units | Weight in g (40%) or lb (20%) with unit strings; temperature in °F (30%); unit missing on 2% of weights |
| P3 | Local codes | Species `Canine`/`Feline`; breeds as local strings with misspellings (`Lab`, `Labrador Retriver`, `GSD`); complaint reasons as local codes `VAX1`, `RCHK`, `D+V` |
| P4 | Sparse template | Template lacks hydration and demeanour fields → always blank; respiratory rate recorded in 60% |
| P5 | Late entry | 20% of exam observations entered 10–90 min after the completion event; 25% of temperatures auricular; webhook events delivered twice 5% of the time |

### 5.3 Injected defects (ground truth)

The generator writes every injection to `data/ground_truth/injections.csv` with `injection_id, practice_id, record_ref, field, defect_type, original_value, injected_value`.

| Defect type | Rate | Where | Expected handling (reference spec) |
|---|---|---|---|
| `duplicate_event` | 3% of events (P5: 5%) | all | Deduplicated by event id; no duplicate record (§14.2) |
| `out_of_range` | 1% of vital signs | all | V003–V007 → status `invalid`; TRAIN quarantine |
| `unit_missing` | 2% of weights | P2 | V011 → `invalid` unless practice default unit configured |
| `invalid_enum` | 1% of categorical fields | P3, P4 | V010 → `invalid` |
| `future_dob` | 0.5% of patients | all | V002 → `invalid`, case out of scope |
| `post_cutoff_entry` | 5% (P5: 20%) | all | Excluded from snapshot (V014, cutoff rule) |
| `two_animals_one_consult` | 2% of consultations | all | Split into one assessment per animal |
| `unmapped_breed` | 3% of breed strings | P3 | Breed group `*_unknown`; added to mapping queue |

The ground truth lets you count detection exactly. These counts are evaluation of the pipeline, not targets.

### 5.4 Mock payloads

Written to `data/raw/` as JSON Lines, one file per resource type and practice. Field names are invented.

```json
// data/raw/P3/patients.jsonl
{"id": "P3-PAT-0041", "species": "Canine", "breed": "Labrador Retriver", "sex": "M",
 "neutered": true, "date_of_birth": "2019-03-15", "updated_at": "2026-05-02T08:10:00Z", "version": 4}

// data/raw/P2/consultations.jsonl
{"id": "P2-CON-1182", "patient_ids": ["P2-PAT-0007"], "reason_code": "RECHECK",
 "started_at": "2026-05-03T09:02:11Z", "completed_at": "2026-05-03T09:14:40Z",
 "clinical_items": [
   {"code": "WEIGHT", "value": "12400", "unit": "g", "measured_at": "2026-05-03T09:04:00Z",
    "entered_at": "2026-05-03T09:04:20Z"},
   {"code": "TEMP", "value": "103.1", "unit": "F", "method": "rectal",
    "measured_at": "2026-05-03T09:05:10Z", "entered_at": "2026-05-03T09:05:30Z"}],
 "version": 2}

// data/raw/P5/events.jsonl   (simulated webhooks)
{"event_id": "evt-5-00931", "resource": "consultation", "resource_id": "P5-CON-0410",
 "resource_version": 3, "sent_at": "2026-05-03T09:15:02Z"}
```

---

## 6. Pipeline stages

### 6.1 Ingest (`adapter.py`)

```python
class MockPmsAdapter:
    def parse_events(self, practice_id) -> list[ChangedResource]   # dedupe on (practice_id, event_id)
    def fetch_patient(self, practice_id, patient_ref) -> dict
    def fetch_consultation(self, practice_id, consultation_ref) -> dict
```

- Process events in `sent_at` order; skip a resource version already stored.
- One consultation with two patients → two assessments sharing `linked_encounter_id`.
- Output: `data/canonical/ingested.parquet`, one row per raw observation with provenance columns (`practice_id, source_record_ref, source_record_version, raw_value, raw_unit, measured_at, first_available_at`), where `first_available_at = entered_at`.

### 6.2 Map (`mapping.py`)

- Species, breed, complaint reason: look up `config/local_maps/<practice>/*.csv` (`local_value, canonical_code`), case-insensitive, whitespace-trimmed. No fuzzy matching: unmapped values are reported, not guessed. This mirrors the "never guess" rule.
- Units: per reference spec §4 (lb × 0.45359237; g ÷ 1000; °F → (F − 32) × 5/9). A missing unit uses the practice default in `practices.yaml` if one exists, else `invalid`.
- Breed → `breed_group` and size class via `clinical_reference/breeds.csv` (reference spec §11.6).
- Output `data/canonical/observations.parquet` with the observation fields of reference spec §9.1 and `status` from §9.2.

### 6.3 Validate (`validate.py`)

Implement this subset of reference spec §14.4, as Pandera schemas plus row checks. Each failure records `rule_id` and reason.

| Rule | Check |
|---|---|
| V001 | species ∈ {dog, cat} |
| V002 | DOB not in future; age ≤ 360 months |
| V003–V007 | plausibility bounds for weight, temperature, HR, RR, CRT |
| V008 | pain score within instrument max and species |
| V010 | enum value allowed |
| V011 | unit known or defaulted |
| V012 | `measured_at ≤ first_available_at` |
| V014 | cutoff (applied in snapshot stage) |
| V015 | duplicate `(assessment_id, revision)` |
| V016 | assessment linked to exactly one patient |

Outcomes: invalid field → status `invalid`; TRAIN-severity failure → row copied to `data/quarantine/` with rule ids.

### 6.4 Standardise (`standardise.py`)

Implement exactly as the reference spec:

| Item | Reference spec | PoC detail |
|---|---|---|
| Age in completed months | §4 | — |
| Life stage | §11.5 | — |
| Breed group | §11.6 | — |
| Interval deviation (low/high) | §11.1 | Temperature (rectal only), HR, RR, CRT |
| Reference resolution with fallback | §11.2 | Record `reference_resolution_level` per value |
| Weight baseline change | §11.8 | Needs the 18-month history |
| Pain ratio and intervention flag | §11.3 | CMPS-SF for dogs, FGS for cats |
| BCS conversion | §11.4 | P2 records 5-point BCS, others 9-point |

**Fallback demonstration.** `intervals.yaml` holds the species-level seed intervals plus **one clearly marked demonstration partition** (Labrador Retriever temperature) with `derivation: demo_only` and the **same values as the species interval**, so no invented clinical value is introduced. It shows Labradors resolving at level 2 while crossbreeds and other breeds fall back to level 6.

### 6.5 Snapshot (`snapshot.py`)

- Cutoff = consultation `completed_at`. Keep an observation iff `measured_at ≤ cutoff` and `first_available_at ≤ cutoff` (reference spec §9.1).
- Write `data/snapshots/<dataset_id>/features.parquet` (one row per assessment, wide format, feature-dictionary order) and `manifest.json`:

```json
{
  "dataset_id": "ds_poc_0001",
  "created_by": "vet-intake-poc",
  "clinical_reference_version": "0.1.0",
  "code_commit": "<git rev-parse HEAD>",
  "practices": ["P1","P2","P3","P4","P5"],
  "rows": 0, "quarantined": 0, "excluded_post_cutoff_values": 0,
  "files": [{"path": "features.parquet", "sha256": "…"}],
  "manifest_sha256": "…"
}
```

- Hashing: SHA-256 over `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` with `manifest_sha256` removed before hashing. Parquet written with a fixed row order (`assessment_id` ascending), fixed column order and `compression="zstd"` so bytes are stable. Verify once that two runs give identical file hashes; if the Parquet writer embeds metadata that varies, hash a canonical CSV export instead and record that choice.

### 6.6 Report (`report.py`, `burden.py`)

Writes `data/reports/quality.json`, `figures/fig2_completeness.png` (+ `.pdf` for LaTeX), `tables/table2_before_after.tex`, `tables/table3_defects.tex`.

---

## 7. Demonstrations

All run with `make all`. Each produces a number or table for the report.

| Id | Demonstration | Method | Output | Used in report |
|---|---|---|---|---|
| E1 | Harmonisation | For P2, P3 and P5, take one assessment each with the same underlying truth; show raw vs canonical | Table 2 | Yes |
| E2 | Defect detection | Join validation and dedup results to `injections.csv` by `record_ref`; count detected and handling per type; list any missed | Table 3 | Yes |
| E3 | Genuine missing vs format problems | Per practice, required fields for the M2 feature set (reference spec §12.3) split into: present; missing in source (`not_documented`, `not_assessed`); present in source but unusable before mapping (unmapped code, unknown unit). Compute "as received" and "after mapping" | Figure 2 | Yes |
| E4 | Leakage control | Count observations excluded by the cutoff, by practice; assert none of them appear in `features.parquet` | Number in text | Optional, one clause |
| E5 | Reproducibility | Run the pipeline twice from clean → identical `manifest_sha256`. Bump reference version to 0.2.0 with one changed interval (cat RR upper 40 → 36, labelled demo) → new hash; count rows whose `rr_dev_*` changed and confirm no other column changed | Sentence | Yes |
| E6 | Breed fallback | Share of dog temperature deviations by resolution level, by breed type (pedigree / crossbreed / unknown) | Number in text or small table | Optional (useful in Section 3 too) |
| E7 | Capture burden | From `feature_dictionary.yaml`: count features by burden 0–3 (reference spec §10) and by source (PMS / derived / history / exam) | Sentence or 4-row table | Yes (2.1) |

E7 uses the design classification, not measured time. Say so, and note that the pilot measures real entry time (reference spec §36, P3).

---

## 8. Display specifications

### 8.1 Table 2 — before/after harmonisation

```latex
\begin{table}[htbp]
\centering\small
\caption{One assessment as recorded at three simulated practices, before and after
harmonisation. Genuinely missing values stay missing.}
\label{tab:harmonisation}
\begin{tabular}{lllll}
\toprule
Field & Stage & P2 & P3 & P5 \\
\midrule
Species     & raw / canonical & … & Canine / dog & … \\
Breed group & raw / canonical & … & Labrador Retriver / dog\_large & … \\
Weight      & raw / canonical & 12400 g / 12.40 kg & … & … \\
Temperature & raw / canonical & 103.1 °F / 39.5 °C & … & 39.6 auricular / not standardised \\
Hydration   & raw / canonical & … & … & … \\
\bottomrule
\end{tabular}
\end{table}
```

Fill all cells from E1 output, not by hand. Keep it to these five fields.

### 8.2 Figure 2 — completeness by practice

- Grouped horizontal bars: y-axis practices P1–P5; for each practice two bars, "As received" and "After mapping".
- Each bar stacked to 100% of required field slots: **Present** (solid fill), **Unusable format** (diagonal hatch `//`), **Missing in source** (cross hatch `xx`).
- Greyscale fills; legend with hatch swatches; x-axis "Share of required field values (%)" 0–100; vertical dashed line at 90% labelled "Completion criterion (Table 1)".
- Size: 16 × 8 cm, font ≥ 9 pt, saved as PDF and PNG at 300 dpi.
- Caption (draft): *"Required-field completeness by simulated practice before and after mapping. Mapping removes format problems (hatched); remaining gaps are genuinely missing and need template changes rather than code fixes."*

The expected reading, if the generator works as designed, is that P3's and P2's hatched segments shrink after mapping, while P4's cross-hatched segment remains. Report what the run actually shows.

### 8.3 Table 3 — defect detection

| Defect | Injected | Detected | Handling |
|---|---|---|---|
| Duplicate webhook event | n | n | Deduplicated |
| Out-of-range vital sign | n | n | Invalid; quarantined from training |
| … | | | |

Columns filled from E2. If anything is missed, keep the row and explain it in one sentence: a missed defect is a finding, not a failure to hide.

### 8.4 Figure 1 — pipeline diagram (production design)

Node list (draw in TikZ or draw.io; export PDF):

| Node | Shape | Lane |
|---|---|---|
| Provet records (patients, consultations) | Cylinder | Feature pathway |
| Nurse structured assessment | Document | Feature pathway |
| OOH owner reports | Document | Feature pathway |
| Webhook events → queue | Parallelogram | Feature pathway |
| Ingest and deduplicate | Rectangle | Feature pathway |
| Map codes and units | Rectangle | Feature pathway |
| Validate | Diamond, two exits | Feature pathway |
| Quarantine | Cylinder, dashed outline | Feature pathway |
| Standardise against reference intervals | Rectangle | Feature pathway |
| Clinical reference repository (versioned) | Cylinder, double outline | Side input |
| Cutoff filter | Rectangle | Feature pathway |
| Vet audit and outcomes | Document | Label pathway |
| Blinded labelling and agreement | Rectangle | Label pathway |
| Join on assessment and revision | Rectangle | Both |
| Versioned training snapshot + manifest + datasheet | Cylinder | Output |

Edges: solid arrows for data, dashed for labels, dotted for configuration (reference repository → standardise). Two horizontal swim lanes labelled "Features (available at prediction time)" and "Labels (available later)". Mark PoC-implemented nodes with a small "PoC" tag in the corner, not colour.

Caption (draft): *"Data generation pipeline from capture to training snapshot. Solid arrows carry features, dashed arrows labels, dotted arrows versioned clinical configuration; nodes tagged PoC were implemented on synthetic data."*

---

## 9. PoC versus production

| Concern | Production (report) | PoC |
|---|---|---|
| Source | Provet REST API + webhooks | Mock JSONL payloads |
| Queue | SQS | In-memory event list |
| Validation | Glue Data Quality | Pandera + Python checks |
| Storage and versioning | S3 versioning + manifests | Local Parquet + DVC |
| Orchestration | Step Functions | DVC stages / Makefile |
| Labels | Blinded veterinary audit | Not implemented |

---

## 10. Tests (`pytest`)

| Test | Asserts |
|---|---|
| `test_units` | 12400 g → 12.40 kg; 26.5 lb → 12.02 kg; 103.1 °F → 39.5 °C |
| `test_age_months` | Golden vectors GV01, GV02 (reference spec §30) |
| `test_deviation` | GV04 (dog 39.8 °C → high 0.6), GV06 (cat HR 250 → high 30) |
| `test_auricular` | GV05: auricular not standardised, missing indicator = 1 |
| `test_weight_baseline` | GV08 (−10.0%), GV09 (juvenile → missing) |
| `test_pain` | GV10, GV11, GV12, GV13 |
| `test_bcs` | GV14 |
| `test_missing_is_not_negative` | blank hydration never becomes `normal`/`no` |
| `test_unmapped_breed` | unknown string → `dog_unknown`/`cat_unknown`, appears in mapping queue |
| `test_dedup` | duplicate event processed once |
| `test_two_animals` | one consultation, two patients → two assessments |
| `test_cutoff` | an observation with `first_available_at` 1 s after cutoff is absent from the snapshot |
| `test_reproducible` | two runs → same `manifest_sha256` |
| `test_reference_version_change` | 0.1.0 → 0.2.0 changes only `rr_dev_*` columns |

---

## 11. Acceptance checklist (before writing it up)

- [ ] `make all` runs from a clean checkout and regenerates every figure and table
- [ ] All tests pass
- [ ] Every number in the report is read from `quality.json` or a generated table, not typed
- [ ] Table 3 reconciles with `injections.csv` (no unexplained differences)
- [ ] Figure 2 is readable in greyscale
- [ ] The report states: synthetic data; no Provet connection; no clinical claims
- [ ] Code is available if requested (the brief does not require submitting it)

---

## 12. Effort estimate

| Part | Effort |
|---|---|
| Generator and dialects | 0.5–1 day |
| Adapter, mapping, validation | 1 day |
| Standardisation (reuses reference spec definitions) | 0.5–1 day |
| Snapshot, manifest, reproducibility | 0.5 day |
| Report outputs and figure | 0.5 day |
| Tests | 0.5 day |
| **Total** | **≈ 3.5–4.5 days** |

The same code base later feeds the Section 4 monitoring demonstration (inject a unit-mapping error at one practice and show the drift and completeness alerts), so little of this work is single-use.
