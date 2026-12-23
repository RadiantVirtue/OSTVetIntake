# Section 2 Proof of Concept — Feedback on Run `ds_poc_0001`

**20 December 2026 · Reviewed:** `quality.json`, `table2_before_after.tex`, `table3_defects.tex`, `snippets.tex`, `fig2_completeness.pdf`

The pipeline works and its outputs reconcile with each other: the 102 out-of-range values equal the V004–V007 quarantine counts, and the 123 changed rows equal the expected count. The changes below are about what the results claim, not about broken code.

| # | Item | Priority |
|---|---|---|
| 1 | Figure 2 denominator inflates "missing in source" before mapping | Must fix |
| 2 | 100% defect detection is circular | Must fix (redesign below) |
| 3 | Capture-burden sentence counts derived features as "no new entry" | Must fix |
| 4 | Table 2 likely too wide | Should fix |
| 5 | Table 3 mixes counting units | Should fix |
| 6 | Feature-set labels (M1 = 13 or 17?) | Should fix |
| 7 | Template wording "(yes)"; bar-label rounding | Should fix |
| 8 | Completeness at the prediction cutoff: feature it | Opportunity |

---

## 1. Figure 2 denominator (must fix)

**Problem.** For P2, P3 and P5 the "missing in source" segment drops from about 11% to about 1% after mapping. Mapping cannot create values that were never recorded, so the figure contradicts its own caption.

**Cause.** Before mapping, local complaint codes are unreadable, so the pipeline cannot tell that history questions (F08, F09, F14, F18) are not applicable to preventive visits (cg01). It counts them as missing. Evidence from P2: F08 missing 261 → 6 while present stays 351; total slots 10,404 → 9,384. P1 (already canonical) has 9,508 slots at both stages.

**Fix.**
- Decide applicability once, from the **canonical** complaint group (ground-truth mapping), and use the same denominator for both bars.
- "As received" then differs from "after mapping" only by moving values between *unusable format* and *present*.
- Add a test: `slots(as_received) == slots(after_mapping)` for every practice.

**Expected result.** The cross-hatched segment is nearly identical in both bars of each practice; only the diagonal-hatched segment shrinks. Re-check P4 (82.8%) and the snippet sentence after the fix.

**Also:** "Unusable format" currently includes out-of-range values, which are invalid values, not format problems. Either rename the category "Unusable (format or invalid value)" or split invalid values into their own segment.

---

## 2. Defect detection is circular (must fix)

### 2.1 Why variance alone does not fix it

The generator injects exactly the defect types the validator was written to catch, using the same definitions. Randomising magnitudes or frequencies still produces defects that a purpose-built rule catches, so detection stays at or near 100%. The table shows the rules were implemented. It says nothing about errors nobody anticipated, which is the question that matters in practice.

Variance helps only in one place: **magnitudes spread around a threshold** show how a rule behaves at its boundary (see H7).

### 2.2 The fix: held-out defects and layered detection

Test the validator the way a model is tested: on data it was not designed around.

**Protocol (prevents circularity):**

1. Write `config/holdout_defects.yaml` and commit it **before** touching the validator. Record the commit hash in `quality.json`.
2. The validator must never read this file. Add a test that fails if any module under `src/intake/` other than `generate.py` imports or opens it.
3. Generate holdout defects with a **different seed** (`20260202`), on top of the normal run.
4. **Phase A:** run validator v1.0 unchanged. Report detection per class, including misses.
5. **Phase B (optional, shows the MLOps loop):** for important misses, add rules (validator v1.1, versioned), then re-test on a **fresh seed** (`20260303`) so the new rules are not tuned to the instances they were written from.

### 2.3 Held-out defect classes

Each class is plausible in real practice and passes at least one existing rule. The last column is the layer you would expect to catch it. It is a hypothesis, not a target: report what actually happens.

| Id | Defect | Injection | Rate | Why existing rules may miss it | Layer that could catch it |
|---|---|---|---|---|---|
| H1 | Weight in lb recorded as kg | value × 2.20462, unit stays `kg` | 1% of weights, all practices | Within 0.05–120 kg (V003) | History: change from baseline (only animals with weight history) |
| H2 | Digit transposition in temperature | 38.9 ↔ 39.8 style swap of last two digits | 1% of temperatures | Stays inside plausible bounds | Probably none: a **negative control** that should be missed |
| H3 | Heart rate and respiratory rate swapped | swap F21 and F22 values | 0.5% of assessments with both | Each value inside its own bounds | Cross-field (HR < RR is implausible) |
| H4 | Thermometer offset at one practice | +0.6 °C on all P1 temperatures for 4 weeks | P1, weeks 30–33 | Each value plausible | Practice-level monitoring (mean shift / PSI vs other practices) |
| H5 | Wrong-patient value | weight of a random dog written on a cat record | 0.5% of cat visits | V003 is not species-specific | Species-specific plausibility; baseline change |
| H6 | Copy-forward of previous vital signs | current visit's temperature, HR, RR = previous visit's exactly | 2% of repeat visits | Values are valid | History: identical triple to the last visit |
| H7 | Near-boundary implausible temperatures | values drawn uniformly from 42.5–45.5 °C | 0.5% of temperatures | Only part of the range exceeds 44.0 °C | Row rule catches the portion above 44.0 °C; report detection by 0.5 °C bin |

H2 and H4 are the important ones for the argument:
- **H2** shows some errors cannot be caught by any data check. That is why the design keeps clinicians in the loop and audits samples.
- **H4** shows that some errors are invisible row by row and only appear in practice-level monitoring. That bridges Section 2 to Section 4.

### 2.4 Implementation details

**Ground truth.** Append to `data/ground_truth/injections.csv` with `phase = holdout` and `defect_class = H1…H7`.

**Detectors.** Implement each as its own module so every result is attributed to one layer:

| Layer | Module | Rule | Severity |
|---|---|---|---|
| Row | `validate.py` (v1.0, unchanged) | V001–V016 | existing |
| Cross-field | `checks_crossfield.py` | V023: dog/cat HR < RR | WARN, flag for review |
| History | `checks_history.py` | V024: weight change > 30% vs baseline within 30 days; V025: temperature, HR and RR all identical to previous visit | WARN |
| Species bounds | `checks_species.py` | V026: cat weight > 12 kg; dog weight outside 0.5–100 kg | WARN |
| Practice monitor | `monitor_practice.py` | weekly mean temperature per practice vs pooled other practices; alert if difference > 0.4 °C with ≥ 30 readings that week | alert |

Thresholds are **PoC choices**: label them as such and register them for clinical review. In Phase A, only the row layer counts as "v1.0". Report the other layers separately as "what each additional layer would add". In the report, say explicitly that the extra layers were designed after the holdout classes were defined (not after seeing results). That is still more honest than the current table.

**Output in `quality.json`:**

```json
"e8_holdout": {
  "holdout_config_commit": "…",
  "seed": 20260202,
  "validator_version": "1.0",
  "classes": {
    "H1": {"injected": 0, "detected_by": {"row": 0, "crossfield": 0, "history": 0,
            "species": 0, "practice_monitor": 0}, "detected_any": 0, "missed": 0,
            "eligible_note": "only animals with a weight baseline can be caught by history"}
  }
}
```

A value counts as detected by a layer if that layer flags the injected record (or, for H4, raises the practice alert during the injected weeks). Count each record once in `detected_any`.

**H7 detail.** Also output detection by 0.5 °C bin (42.5–43.0, …, 45.0–45.5) for one sentence or a tiny inset.

### 2.5 New Table 3 (replaces the current one)

Keep the rule-verification result as a single line; let the holdout result carry the table.

```latex
\begin{table}[htbp]
\centering\small
\caption{Detection of held-out defects not used to design the validation rules (synthetic data).
All designed-for defects (8 types, \(n = \dots\)) were caught, confirming rule implementation.}
\label{tab:defects}
\begin{tabular}{p{4.6cm}rrp{5.2cm}}
\toprule
Held-out defect (unit) & Injected & Caught & Layer that caught it \\
\midrule
Weight in lb labelled kg (values)        & … & … & Baseline change only \\
Temperature digit swap (values)          & … & … & None (expected) \\
HR/RR swapped (assessments)              & … & … & Cross-field check \\
Thermometer offset, one practice (weeks) & … & … & Practice-level monitor \\
Wrong-patient weight (values)            & … & … & Species bounds; baseline \\
Copy-forward vital signs (assessments)   & … & … & History check \\
Near-boundary temperature (values)       & … & … & Row rule above 44.0\,°C only \\
\bottomrule
\end{tabular}
\end{table}
```

---

## 3. Capture-burden sentence (must fix)

`e7_capture_burden` counts the 6 engineered deviations as "no new entry", giving 12 of 41. They depend on temperature, heart rate and so on, which need measuring. Report raw features only:

```latex
Of the 35 candidate features, six are read directly from the practice record and two are prefilled for confirmation; the remainder are 13 history questions and 14 examination findings, of which five require a measurement or scored instrument.
```

Change the generated `sentence` field accordingly.

---

## 4. Table 2 width (should fix)

Four columns of strings like "Labrador Retriever / dog\_large" will probably overflow a 12 pt page. Options, in order of preference:
1. Transpose: practices as rows, fields as columns, raw value above canonical using `\makecell`.
2. Drop the Species row (only P3 differs) and abbreviate to "Labrador Retriver → dog\_large".
3. `tabularx` with `X` columns.

Compile and check the margin before deciding.

## 5. Table 3 counting units (should fix)

Rows count different things: events, values, patients, observations, consultations. Put the unit in the row label, as in the new Table 3. Note that 7 future dates of birth quarantined 21 assessments, because those animals had several visits.

## 6. Feature-set labels (should fix)

`by_set.M1.features = 17` includes the four derived deviations; the reference spec calls M1 the 13-feature set. In text, write "the 13 original features (17 including derived deviations)". Rename the JSON keys to `features_raw` and `features_with_derived`.

## 7. Small fixes

- The reproducibility sentence prints "(yes)". Generate: "Two clean runs produced identical snapshot hashes; changing one reference interval (0.1.0 → 0.2.0) changed the hash and altered only the 123 rows affected, in the respiratory-rate deviation column."
- Figure 2 bar labels round to integers (P2 shows 99, the text says 98.5). Show one decimal place or remove the labels.

---

## 8. Opportunity: completeness at the prediction cutoff

`e3_notes.present_pct_at_cutoff_excluding_late_entries` shows:

| Practice | Completeness in the record (after mapping) | At the prediction cutoff |
|---|---|---|
| P5 | 98.3% | 85.0% |
| P4 | 82.8% | 80.3% |

P5 looks complete, but about 11% of its values were entered after the consultation closed (`e4_leakage`). A check on the stored record cannot see this.

This also exposes a gap in the Table 1 completion criterion, which counts completion "before any filtering". **Recommend measuring completion at the cutoff.** Mention it in 2.2 and update Table 1's Data row, e.g. "≥90% completion of applicable required fields **at the prediction cutoff**". Consider adding both values to Figure 2 as a marker on each "after mapping" bar.

---

## 9. Suggested Section 2.2 text (≈150 words, fill the blanks from the new run)

```latex
A proof of concept on synthetic, Provet-shaped records from five simulated practices tested the intake design; it demonstrates engineering behaviour, not clinical performance. Mapping resolved local codes and units, so one assessment produced identical canonical rows at every practice (Table~\ref{tab:harmonisation}). Every designed-for defect was caught, but this only confirms implementation, so seven held-out defect types were injected without changing the rules (Table~\ref{tab:defects}). Row-level rules caught \dots{} of them; history, cross-field and practice-level checks caught \dots{} more, and a transposed temperature passed every check, showing why clinical audit remains necessary. Completeness separated format problems from genuine gaps (Figure~\ref{fig:completeness}): P4 remained at \dots\% because its template lacks two fields. At the prediction cutoff, P5 fell from \dots\% to \dots\% because values were entered after consultations closed, so completion should be measured at the cutoff. Two clean runs produced identical snapshot hashes.
```

---

## 10. Checklist for the next run

- [ ] Same denominator at both stages; test `slots(as_received) == slots(after_mapping)`
- [ ] "Unusable" split or renamed
- [ ] `holdout_defects.yaml` committed before validator changes; commit hash in `quality.json`
- [ ] Test that the validator never reads the holdout config
- [ ] Holdout seed 20260202; Phase B (if done) on fresh seed 20260303
- [ ] Detection reported by layer, misses kept in the table
- [ ] Capture-burden sentence uses raw features only
- [ ] Table 2 compiles within margins
- [ ] Units in Table 3 row labels
- [ ] Completeness at cutoff reported; Table 1 Data row updated
- [ ] All report numbers regenerated from `quality.json`
