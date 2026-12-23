# Veterinary Escalation Triage System — Reference Specification

**Version 2.2 · 20 December 2026 · CM52076 Operational Software Technologies**
**Status:** Normative design reference. Supersedes the functional and MLOps specification v1.1 and the v1.2 feature revision. No live connection, trained model or measured benefit is claimed. Values marked **SEED** are starting configuration and require sign-off by the clinical governance panel before any real patient is affected (register in §33).

---

## Contents

  - 0. How to use this document
- **Part A — Orientation**
  - 1. Executive summary
  - 2. Goals and how each one is achieved
  - 3. Scope, non-goals and assumptions
  - 4. Conventions
- **Part B — Clinical logic**
  - 5. Escalation levels and label definitions
  - 6. Decision engine
  - 7. Safety rules
  - 8. Workflow and state machines
- **Part C — Data**
  - 9. Observation model
  - 10. Feature dictionary
  - 11. Standardisation methods
  - 12. Encoding the model matrix
  - 13. Clinical reference repository
  - 14. Ingestion and validation
  - 15. Snapshots, lineage and documentation
- **Part D — Learning**
  - 16. Labels
  - 17. Datasets, splits and sample size
  - 18. Models
  - 19. Thresholds
  - 20. Experiments and model selection
  - 21. Metrics and release gates
- **Part E — Service**
  - 22. API contracts
  - 23. Architecture and deployment
  - 24. Failure behaviour
  - 25. Monitoring and alerting
  - 26. Release, rollback and continuous integration
  - 27. Security, privacy and governance
  - 28. Roles and responsibilities
  - 29. Rollout
- **Part F — Verification**
  - 30. Golden test vectors
  - 31. Acceptance scenarios
- **Part G — Records**
  - 32. Decision log
  - 33. Register of seed values and open decisions
  - 34. References
  - 35. Position against standard MLOps practice
  - 36. Potential issues and mitigations
- **Appendix A — Ordered enumerations**
- **Appendix B — Core tables (PostgreSQL 16)**

## 0. How to use this document

This document is the single source of truth for what the system is, what it does and how it is built. Two teams that read it independently should build systems that produce the same output for the same input. Wherever a choice could go two ways, this document makes the choice and records why (decision log, §32).

**Normative language.** MUST, MUST NOT, SHOULD and MAY follow RFC 2119. A MUST is a conformance requirement and has at least one test in §30–§31. A SHOULD may be departed from only through a recorded decision (ADR).

**Configuration and code.** Clinical values (reference intervals, red-flag rules, critical-field lists, thresholds) are configuration in the versioned clinical reference repository (§13), never constants in code. Code reads them at runtime from a signed bundle. The SEED values in this document are the content of repository version `0.1.0`.

**Where to look.**

| If your question is about… | Go to |
|---|---|
| What the system is for, in one page | §1 |
| Whether a design choice serves a goal | §2 |
| What L1, L2, L3 and REVIEW mean | §5 |
| Exactly how a recommendation is produced | §6, §7 |
| A specific input field | §9, §10 |
| How a measurement becomes a model input | §11, §12 |
| Where reference ranges live and who changes them | §13 |
| Data intake and validation | §14, §15 |
| Labels, training, thresholds, model choice | §16–§21 |
| API, infrastructure, failures, monitoring, release | §22–§26 |
| Privacy, roles, rollout | §27–§29 |
| Proving the build is correct | §30, §31 |
| Why something was decided | §32 |
| How the design compares with standard MLOps, and why it departs from it | §35 |
| What could go wrong in implementation, and what to do about it | §36 |
| What still needs clinical sign-off | §33 |

**Change control.** A change to this document increments the minor version for additive or clarifying changes and the major version for any change in behaviour. Each behavioural change has an ADR.

**Changes in v2.2.** Added §36: issue register with early signals, mitigations and owners, including the crossbreed and weakly documented breed problem (monitoring by documentation quality, personal baselines, reference-range proposal pipeline), adoption by practices and staff, clinical, operational, technical and governance issues. Added ADR-27. No behavioural change until the M36.1 items marked "adopt after evidence" pass their ADR.

**Changes in v2.1.** Added §35: where the design sits in the Google MLOps maturity model, the seven deliberate departures from standard practice with justifications, and the conditions for moving further. Added ADR-26 and reference 38. No behavioural change.

**Changes since v1.1.** Feature set expanded from 13/17 to 35 clinical features plus 6 engineered deviations; every feature has a definition, collection method, standardisation method, applicability and missing-data policy; pain is handled by validated species-specific instruments; deviations are split into below-range and above-range parts; reference-range fallback hierarchy and sample-size rules; deterministic decision algorithm with numeric threshold derivation; deterministic data splits, hyperparameters and model selection; release gates with minimum sample sizes; golden test vectors.

---

# Part A — Orientation

## 1. Executive summary

**The problem.** In a group of about 420 UK small-animal practices (fictional, modelled on CVS Group, Provet Cloud as the practice management system), many routine consultations booked with a veterinary surgeon could be safely handled by a registered veterinary nurse (RVN) under veterinary direction. Veterinary time is the scarce resource. Sending the wrong case to a nurse is the main safety risk.

**What the system does.** After a nurse has completed a structured first assessment of a dog or cat, the system recommends one of four outcomes:

| Recommendation | Meaning |
|---|---|
| **L1** nurse-pathway candidate | Care at this visit can be delivered by an RVN within delegated scope; a vet confirms the plan |
| **L2** veterinary assessment | A vet should assess; not urgent |
| **L3** urgent veterinary assessment | A vet should assess now; urgent handover starts immediately |
| **REVIEW** | Information is missing, out of scope or uncertain; a human decides now |

**How it decides.** In fixed order: (1) approved red-flag rules can force L3 at any moment, even before the assessment is complete; (2) scope and data-completeness rules can force REVIEW; (3) clinical floor rules set a minimum level; (4) a calibrated ordinal model estimates the probability of needing at least L2 and at least L3; (5) versioned thresholds turn those probabilities into a level; (6) the most severe of the rule and model outputs wins. The model can never lower a level set by a rule.

**What makes it safe.** Urgent rules run before and independently of the model. The model is released only if, on unseen practices and later time periods, it escalates at least 98% of truly urgent cases with a 95% confidence lower bound of at least 95%, which requires at least 150 audited urgent cases in each test set. Labels come from blinded veterinary review, not from what happened historically. Every recommendation is reproducible from a stored snapshot.

**What makes it useful.** Data are pulled from Provet rather than retyped. The nurse records structured observations once. Physiological measurements are compared with species- and age-appropriate reference intervals held in a governed repository, so one shared model serves dogs and cats of all sizes. Pain is scored with validated instruments (Glasgow CMPS-SF for dogs; Glasgow CMPS-Feline or the Feline Grimace Scale for cats). A nurse-first appointment can release a provisional vet slot, which is where the time saving comes from.

**How it is run.** AWS London region, containerised services, a versioned event store, pipelines that rebuild any dataset exactly, signed release bundles that can be rolled back in under 15 minutes, and monitoring for drift, missing data, overrides and under-triage.

**What is not claimed.** No clinical performance has been measured. The SEED clinical values come from textbook and published sources and must be replaced or approved by the clinical panel.

## 2. Goals and how each one is achieved

The eight goals are carried over from the coursework Section 1. Each has a mechanism that delivers it, an exact measurement and the section that specifies it.

| # | Goal | Mechanisms that deliver it | Measurement (exact formula in §21) | Sections |
|---|---|---|---|---|
| G1 | 15% relative reduction in audited L1 vet minutes per 100 routine consultations within 12 months | L1 recommendation → nurse-first appointment with provisional vet slot released on confirmation; L1 coverage must beat the rules-only baseline by ≥5 percentage points to be released; capacity check before booking | Weighted vet minutes on audited L1 cases ÷ eligible routine visits × 100, pilot vs baseline | §5, §6, §8.4, §20, §21 |
| G2 | L3 recall ≥98% and true L3 recommended L1 ≤1% | Red-flag rules before model; t3 chosen for ≥98% recall on validation; REVIEW band below t3; floor rules; release gates with Wilson bounds and ≥150 true L3 per test set | Among audited true L3: share recommended L3; share recommended L1 | §6, §7, §19, §21 |
| G3 | 100% of overrides recorded and reviewed weekly | Decision endpoint rejects a final level ≠ recommendation without a reason code; nightly PMS reconciliation; weekly report | Changes with override event ÷ all identified changes | §8, §22, §25 |
| G4 | Nurse utilisation ≤85% | Capacity check: projected utilisation including the new task must be ≤0.85 before an L1 booking is made | Booked clinical minutes ÷ available nurse minutes per practice-shift | §8.4 |
| G5 | Required examination completion ≥90% | Complaint-specific critical sets; PMS reuse; missing critical field → REVIEW, never silently imputed | Present applicable required fields ÷ applicable required fields | §9, §10, §21 |
| G6 | Approved deployment ≤5 working days; rollback ≤15 minutes | Automated CI gates; signed bundles; one-parameter switch for rollback; quarterly drills | Approval → verified release; rollback start → verified recovery | §26 |
| G7 | Drift alerts within 24 h; OOH p95 inference <500 ms | Hourly monitoring job over rolling windows; latency budget and load test | Time from replayed shift to alert; server-side p95 | §23, §25 |
| G8 | Complete lineage, approved DPIA, auditable predictions | Content-hashed snapshots; decision events with versions; replay test in CI | Sampled decision reconstructed bit-for-bit | §15, §22, §26, §27 |

A goal that cannot be met is reported as missed. No mechanism may be weakened to meet another goal; in particular G1 never overrides G2.

## 3. Scope, non-goals and assumptions

**In scope.** Dogs and cats aged ≥2 months presenting to a participating practice for a routine (booked or walk-in) consultation (channel `routine`), and owner/call-handler reports to the out-of-hours (OOH) duty service (channel `ooh`).

**Out of scope (always REVIEW or manual).** Other species; animals <2 months; referral-hospital inpatients; euthanasia decisions; prescribing; anything requiring diagnosis. The system never diagnoses, never prescribes and never tells an owner to wait.

**Non-goals.** Replacing clinical judgement; ranking vets or nurses; predicting cost; using insurance, price or owner identity.

**Assumptions to verify (each is an item in §33).** Provet exposes the listed fields with timestamps through its API or an approved template extension; practices can reserve nurse-first slots with veterinary cover; at least the sample sizes in §17 can be labelled within the pilot; clinical panel members are available to sign the repository.

## 4. Conventions

| Topic | Rule |
|---|---|
| Time | Stored and exchanged in UTC as RFC 3339 with millisecond precision and `Z` (e.g. `2026-12-20T09:15:02.123Z`). Displayed in Europe/London. |
| Dates of birth | ISO 8601 date. Age is **completed months** at cutoff: `(y2−y1)·12 + (m2−m1) − (1 if d2 < d1 else 0)`. |
| Units | Canonical: kg, °C, beats/min, breaths/min, seconds. Conversions: lb × 0.45359237; g ÷ 1000; °F → (F − 32) × 5/9. |
| Numbers | Raw values stored as the entered decimal string plus a float64. Derived values rounded **half away from zero** (Python `decimal.ROUND_HALF_UP`), never banker's rounding, to the decimal places stated per feature. |
| Identifiers | ULID, lowercase, with type prefix: `asm_` assessment, `rev_` revision, `obs_` observation, `snp_` snapshot, `rec_` recommendation, `dec_` decision, `hnd_` handover, `lbl_` label, `rel_` release bundle, `ds_` dataset. |
| Enumerations | `lower_snake_case` strings. Tri-state answers use `yes`, `no`, `unknown`; never null. |
| Hashes | SHA-256, lowercase hex, over RFC 8785 (JCS) canonical JSON. |
| Ordering of levels | Severity order `L1 < L2 < REVIEW < L3`. "max" of levels means the most severe. |
| Randomness | Every random process uses seed `20260101` unless stated. Hash-based assignment uses the salts given in §17. |
| Language | UK English in user-facing text. |
| Pseudonymisation | `patient_id`, `practice_id`, `actor_id` are replaced by HMAC-SHA-256 tokens (key in KMS) before data leave the operational zone (§27). |


---

# Part B — Clinical logic

## 5. Escalation levels and label definitions

The same four definitions are used for recommendations, clinician decisions and audit labels. Keep these as separate records (§9.4): a nurse-capacity shortage can change who sees an animal without changing its clinical urgency.

| Level | Clinical definition (used by labellers) | Operational action |
|---|---|---|
| **L1** | All care needed at this visit can be delivered by an RVN under the direction of a veterinary surgeon, within RCVS delegation rules (Veterinary Surgeons Act 1966, Schedule 3), without a veterinary examination, diagnosis or prescribing decision at this visit. | Check delegation, competence, vet cover and capacity (§8.4). An authorised clinician confirms the plan before the booking changes. |
| **L2** | A veterinary assessment is needed at or after this visit, and delaying it by more than 60 minutes is clinically acceptable. | Route to the responsible vet team for scheduling under local policy. |
| **L3** | A veterinary assessment is needed within 60 minutes (SEED: 60). | Start the practice's urgent handover immediately; track acknowledgement (§8.3). |
| **REVIEW** | Not a label. A recommendation only: the system cannot responsibly recommend L1–L3. | Show the reason; a human assesses now. Never defaults to L1. |

**What L1 is not.** L1 does not mean "clinically trivial". The algorithm cannot authorise delegation; it only identifies candidates. Pain needing analgesia, for example, needs veterinary prescribing for most analgesics, so a case scoring above a pain-scale intervention level is never L1 (rule FL01).

## 6. Decision engine

### 6.1 Inputs and outputs

Input: one **assessment snapshot** (§9.3) for one animal at one revision, the active **policy bundle** (repository version + thresholds + model, §26) and the practice's **site configuration**.

Output: one **recommendation record** (§22.4) with: level, ordered reason codes, probabilities (if the model ran), versions, and `mode` (`shadow`, `advisory`, `manual`).

### 6.2 Algorithm (normative)

```text
function recommend(snapshot, bundle, site):
    reasons ← []
    floor   ← L1
    level   ← null

    # Stage 1 — urgent rules (evaluated on every observation event, not only at completion)
    fired ← [rf for rf in bundle.red_flags if rf.applies(snapshot.species, snapshot.channel)
                                           and rf.condition(snapshot) == TRUE]
    if fired ≠ []:
        return make(L3, reasons = sorted(fired.ids), model_run = false)

    # Stage 2 — scope and identity (REVIEW, model not run)
    for rule in [RV02, RV04, RV07]:
        if rule.fires(snapshot, site): reasons.append(rule.id)
    if reasons ≠ []: return make(REVIEW, reasons, model_run = false)

    # Stage 3 — completeness (REVIEW, model not run)
    for rule in [RV03, RV05]:
        if rule.fires(snapshot, bundle): reasons.append(rule.id)
    if reasons ≠ []: return make(REVIEW, reasons, model_run = false)

    # Stage 4 — review floors and clinical floors (model still runs)
    for rule in [RV01, RV08]:
        if rule.fires(snapshot): floor ← max(floor, REVIEW); reasons.append(rule.id)
    for rule in bundle.floor_rules:            # FL01..FL05 in id order
        if rule.fires(snapshot): floor ← max(floor, rule.min_level); reasons.append(rule.id)

    # Stage 5 — model
    if bundle.model is null or site.mode == "rules_only":
        model_level ← rules_only_level(snapshot, bundle)          # M0, §6.4
        reasons.append("M0_RULES_ONLY")
    else:
        x ← encode(snapshot, bundle.encoder)                       # §12
        if out_of_distribution(x, bundle.ood_reference):           # §6.5
            reasons.append("RV06_OOD"); model_level ← REVIEW; probs ← null
        else:
            (q2_raw, q3_raw) ← bundle.model.predict(x)
            q2 ← calibrate(q2_raw, bundle.cal2); q3 ← calibrate(q3_raw, bundle.cal3)
            q3 ← min(q3, q2)                                       # monotone fix
            p1 ← 1 − q2; p2 ← q2 − q3; p3 ← q3
            if   q3 ≥ bundle.t3:      model_level ← L3;     reasons.append("MODEL_URGENT")
            elif q3 ≥ bundle.t3_low:  model_level ← REVIEW; reasons.append("MODEL_UNCERTAIN")
            elif p1 ≥ bundle.t1:      model_level ← L1;     reasons.append("MODEL_L1")
            else:                     model_level ← L2;     reasons.append("MODEL_L2")

    # Stage 6 — combine
    level ← max(floor, model_level)
    return make(level, reasons, probs)
```

Rules:

1. Reason codes are stored in the order they were appended.
2. Comparisons use calibrated probabilities rounded to 6 decimal places.
3. If any exception occurs in stages 5–6, the result is `REVIEW` with reason `RV06_TECHNICAL` and the model is recorded as not run. A stale score is never reused (§24).
4. Stage 1 is also evaluated incrementally on every observation write (POST /assessments/{id}/observations). If it fires before completion, the urgent handover starts immediately; the nurse does not need to complete the assessment.
5. A clinician may raise the level at any time without a reason. Lowering an L3 requires a veterinary reassessment and a reason code (§8.2).

### 6.3 Capacity is applied after the clinical recommendation

The recommendation is a clinical statement. Capacity and delegation checks (§8.4) act on the **route**, not on the recommendation. If an L1 cannot be routed to a nurse, the recommendation stays L1 and the route record shows the reason (`NO_NURSE_CAPACITY`, `DELEGATION_UNCONFIRMED`, `NO_VET_COVER`).

### 6.4 Rules-only baseline M0

Used before a model is released, when the model is unavailable, and as the comparator in every experiment. M0 returns:

- **L1** if all of: complaint group is L1-eligible (§7.4); demeanour = `bar`; every engineered deviation that has an applicable reference interval equals 0 (E01–E03, E06); pain is not above the intervention level; hydration = `euhydrated`; vomiting, diarrhoea and coughing are each `absent`; mobility = `normal`.
- **L2** otherwise.

(Red flags, REVIEW rules and floors still apply, as in §6.2.)

### 6.5 Out-of-distribution check

The encoded input is out of distribution if **either** (a) a categorical feature has a level that occurred in fewer than 5 training rows, **or** (b) at least 2 raw numeric features (age_months, weight_kg, temperature_c, heart_rate_bpm, respiratory_rate_per_min, capillary_refill_s) lie outside the [0.5th, 99.5th] percentile range of the training data for that species. The percentile table ships in the bundle.

## 7. Safety rules

Every rule lives in the clinical reference repository (§13) with: id, version, species, channel, condition, action, rationale, source, approver, effective date. A rule without approval keeps its pathway in manual mode. The SEED catalogue below is repository version 0.1.0.

### 7.1 Red flags (action: L3 immediately)

| Id | Species | Condition (fields from §10) | Source of concept |
|---|---|---|---|
| RF01 | both | `collapse = yes` | emergency triage practice |
| RF02 | both | `seizure_activity = yes` | emergency triage practice |
| RF03 | both | `respiratory_effort = laboured` or `airway_concern = yes` or `breathing_concern = yes` or (cat and `open_mouth_breathing = yes`) | emergency triage practice |
| RF04 | both | `mucous_membrane_colour ∈ {pale, white, cyanotic, grey}` | perfusion assessment |
| RF05 | both | `consciousness ∈ {v, p, u}` (AVPU) | mentation assessment |
| RF06 | both | `active_bleeding = uncontrolled` | — |
| RF07 | both | `suspected_toxin_exposure = yes` | — |
| RF08 | cat | `sex = male` and `urination_change ∈ {straining, none_produced}` | urethral obstruction risk |
| RF09 | dog | `gdv_signs = yes` (non-productive retching with or without abdominal distension) | — |
| RF10 | both | `reported_trauma ∈ {road_traffic, fall_from_height, penetrating, crush}` | — |
| RF11 | both | `temperature_c ≥ 41.0` or `temperature_c ≤ 36.5` (any method) | SEED |
| RF12 | dog | `heart_rate_bpm < 50` or `> 200` | SEED |
| RF12 | cat | `heart_rate_bpm < 120` or `> 260` | SEED |
| RF13 | both | `pulse_quality = absent` or `capillary_refill_s > 2.5` | SEED |
| RF14 | both | `dystocia_concern = yes` | — |
| RF15 | both | `ocular_emergency = yes` (proptosis, acute painful eye, sudden blindness) | — |
| RF16 | both | `hydration = severe` | AAHA dehydration table |

Any answer `unknown` to an RF screening question is not a fire; it is handled by RV05.

### 7.2 Review rules (action: REVIEW)

| Id | Condition | Model run? |
|---|---|---|
| RV01 | `nurse_concern = yes` (an unanswered concern question is caught earlier by RV03, because S01 is a critical field) | yes (floor) |
| RV02 | species ∉ {dog, cat}, or age < 2 months, or channel/species combination not enabled | no |
| RV03 | any critical field for the complaint group (§7.5) has status ≠ `present` (status `not_applicable` excepted) | no |
| RV04 | patient–encounter link unverified, more than one animal attached to the assessment, or revision conflict | no |
| RV05 | any mandatory RF screening question has answer `unknown` or is unanswered | no |
| RV06 | model unavailable, technical error, or out of distribution (§6.5) | — |
| RV07 | site or channel in `manual` mode, or no approved policy bundle for this site | no |
| RV08 | a worsening report (`progression = worsening` reported after the last recommendation, or owner call linked after booking) has not been reassessed | yes (floor) |

### 7.3 Floor rules (action: minimum level)

| Id | Condition | Minimum | Rationale |
|---|---|---|---|
| FL01 | `pain_above_intervention = yes` | L2 | Analgesia needs a veterinary prescription for most analgesics |
| FL02 | `recent_procedure_14d = yes` and (`temp_dev_high > 0` or `pain_above_intervention = yes`) | L2 | Possible post-operative complication |
| FL03 | complaint group not L1-eligible (§7.4) | L2 | Delegation scope |
| FL04 | life stage `juvenile` and (`vomiting ≠ absent` or `diarrhoea ≠ absent`) | L2 | Young animals dehydrate quickly |
| FL05 | `temp_dev_low ≥ 0.5` or `temp_dev_high ≥ 0.5` | L2 | SEED margin |

### 7.4 L1-eligible complaint groups (SEED)

`cg01_preventive_routine`, `cg02_post_procedure_recheck`, `cg03_weight_nutrition`, `cg07_skin_ear`, `cg13_dental_oral`. All other groups have floor L2. The list is owned by the clinical panel and must match the practice's delegation protocols.

### 7.5 Critical fields by complaint group (SEED)

**Universal critical set (all groups):** F25 demeanour, F27 respiratory_effort, F28 mucous_membrane_colour, F30 consciousness, S01 nurse_concern, S02 red-flag screen complete.

| Complaint group | Additional critical fields |
|---|---|
| cg04 gastrointestinal | F20 temperature, F21 heart rate, F26 hydration, F33 vomiting, F34 diarrhoea |
| cg05 respiratory | F21 heart rate, F22 respiratory rate, F20 temperature, F35 coughing |
| cg06 urinary | F16 urination_change, F21 heart rate |
| cg09 musculoskeletal_lameness | F24 mobility, F31 pain |
| cg10 neurological | F24 mobility |
| cg11 general_unwell | F20 temperature, F21 heart rate, F22 respiratory rate, F26 hydration, F14 appetite_change |
| cg12 wound_trauma | F31 pain, F21 heart rate, F23 capillary refill |
| cg02 post_procedure_recheck | F20 temperature, F31 pain |
| all others | none beyond the universal set |

`unsafe_to_assess` on a critical field fires RV03 with the reason preserved, so the human reviewer sees why it was not measured.

## 8. Workflow and state machines

### 8.1 Assessment lifecycle

```text
OPEN ──(observation writes)──► OPEN
OPEN ──(red flag fires)──────► URGENT_HANDOVER_STARTED (assessment may still be completed later)
OPEN ──(complete event)──────► COMPLETED ──(recommendation)──► RECOMMENDED
RECOMMENDED ──(decision)─────► DECIDED ──(route committed)──► ROUTED ──► CLOSED
any state ──(new information)──► new REVISION (previous recommendation marked SUPERSEDED)
```

- `complete` requires an authenticated actor with role `rvn` or `vet` (§27.3). A plain record edit never completes an assessment.
- A new revision is created when any observation is added or corrected after completion. The previous recommendation becomes `superseded` and cannot be confirmed (409 `STALE_REVISION`).
- The cutoff of a revision is the time of its `complete` event (routine) or `submit` event (OOH).

### 8.2 Decision and overrides

`POST /assessments/{id}/decision` records the clinician's chosen level and route. If the chosen level ≠ recommendation, `override_reason` is mandatory, from: `clinical_judgement_more_urgent`, `clinical_judgement_less_urgent`, `information_not_in_system`, `owner_preference`, `capacity`, `system_error_suspected`, `other` (+ free text ≤500 characters). Lowering an L3 additionally requires `vet_reassessed = true` and an actor with role `vet`.

### 8.3 Handover state machine and timers

```text
CREATED → SENT → ACKNOWLEDGED → ACCEPTED → CLOSED
              ↘ (ack timer expired) ESCALATED → ACKNOWLEDGED …
ACCEPTED → REASSIGNED → SENT …
```

| Level | Acknowledge within (SEED) | On expiry |
|---|---|---|
| L3 | 5 minutes | Escalate to duty lead; show phone route; repeat every 5 minutes |
| REVIEW | 15 minutes | Escalate to duty lead |
| L2 | 60 minutes | Escalate to practice vet team queue |

The originating clinician retains responsibility until `ACCEPTED`. An unacknowledged task stays visible to both teams.

### 8.4 Routing an L1 to a nurse

All checks are evaluated at commit time against live rota data:

1. `care_plan` exists for the complaint group with `authorised_task` and `delegation_status = confirmed`.
2. The assigned nurse has `competence_confirmed = true` for the task.
3. `vet_cover = available` for the slot.
4. Projected utilisation `(booked_nurse_minutes + expected_task_minutes) ÷ available_nurse_minutes ≤ 0.85` for the shift.
5. An authorised clinician confirms (`confirm` action).

If all pass, the booking changes and the provisional vet slot (`vet_slot_id`) is released for reuse. If any fails, route = L2 with the failing check as reason; the recommendation remains L1.

**Where capacity comes from.** During the pilot, practices reserve nurse-first slots with veterinary cover. A confirmed L1 releases a provisional vet slot or avoids a second assessment. A prediction made after a full vet appointment has already been used saves nothing, so the group tracks clinical minutes and whether released slots were reused.

### 8.5 Out-of-hours (OOH) channel

The OOH channel serves owners and call handlers contacting the duty service. It uses the same definitions and the same red-flag catalogue (owner-reportable rules only: RF01–RF03, RF06–RF10, RF14, RF15), but a separate model, dataset and thresholds.

- **Inputs (8):** species, age band (`lt_6m`, `m6_11`, `y1_6`, `y7_10`, `gt_10y`, `unknown`), complaint group, onset band, progression, behaviour change, reported mobility (`normal`, `reduced`, `unable_to_stand`), reported breathing difficulty (`yes`, `no`, `unknown`). Optional owner-reported weight and temperature are stored with source and time but are not model inputs.
- **Meaning of levels:** L1 = possible routine follow-up **after professional review**; L2 = veterinary assessment through the duty service; L3 = urgent contact now.
- **Owner-facing output** is one of three fixed messages and the handover status. It never tells an owner to wait or that their pet is fine:
  - L3/REVIEW/any failure: "Please call the duty vet now on [number]. Your report has been passed to the team."
  - L2: "Your report has been passed to the duty vet team, who will contact you. If anything gets worse, call [number] now."
  - L1: same text as L2 (the L1 tag is for duty-team prioritisation only).
- **Until labelled OOH data exist** (§17.4) and the panel signs off, the OOH channel runs rules + human triage only (`mode = rules_only`, every non-red-flag case REVIEW for the duty team).
- Unknown critical answers, technical failure or an unsupported species route to direct contact (REVIEW). An unregistered animal can always reach the duty service; linking to a patient record requires identity verification.


---

# Part C — Data

## 9. Observation model

### 9.1 Every observation is a record, not a cell

Each value the system uses is stored as an observation with these attributes. Two observations of the same thing from different sources (an owner's phone report of breathing difficulty, a nurse's later observation of respiratory effort) are two records; neither overwrites the other.

| Attribute | Type | Rule |
|---|---|---|
| `observation_id` | `obs_` ULID | — |
| `assessment_id`, `revision` | id, int | revision at which it became part of the snapshot |
| `feature_id` | e.g. `F21` | from §10 |
| `value` | string \| number \| enum | canonical units after conversion |
| `raw_value`, `raw_unit` | string | exactly as received |
| `status` | enum §9.2 | MUST be set; `present` only when `value` is valid |
| `status_reason` | string ≤200 | required for `unsafe_to_assess`, `invalid`, `unsupported_method` |
| `source` | `pms_record`, `nurse_entry`, `owner_report`, `call_handler`, `derived` | — |
| `reporter_role` | `owner`, `rvn`, `vet`, `call_handler`, `system` | — |
| `method` | e.g. `rectal`, `auricular`, `cmps_sf` | where §10 requires one |
| `context` | `in_clinic`, `home_reported` | for vital signs |
| `measured_at` | timestamp | when the animal was measured or the sign observed |
| `first_available_at` | timestamp | when the system first received it |
| `source_record_ref`, `source_record_version` | string | PMS resource id and version |

**Cutoff rule.** An observation is in a snapshot iff `first_available_at ≤ cutoff_at` **and** `measured_at ≤ cutoff_at`. A value measured before the cutoff but entered afterwards is excluded from that prediction (it belongs to the next revision).

### 9.2 Observation status (the missingness vocabulary)

| Status | Meaning | Counts in completeness denominator? |
|---|---|---|
| `present` | valid value recorded | yes (numerator too) |
| `unknown_to_informant` | asked; owner did not know | yes |
| `not_asked` | applicable question not asked | yes |
| `not_assessed` | applicable examination not done | yes |
| `unsafe_to_assess` | not done because unsafe for animal or staff | yes |
| `not_applicable` | does not apply (e.g. dystocia in a male) | no |
| `unsupported_method` | recorded with a method the system does not standardise (e.g. auricular temperature for deviation) | yes |
| `invalid` | failed validation (§14.4) | yes |
| `stale` | outside its validity window (§9.5) | yes |
| `not_documented` | blank in the source; no status given | yes |

Never turn any non-`present` status into a negative answer. `no` and `absent` are values, recorded only when explicitly answered.

### 9.3 Assessment snapshot

A snapshot is the immutable set of observations for one assessment revision at its cutoff, plus resolved derived values and the repository version used to derive them. Its id is `snp_` + ULID and its content hash (SHA-256 over JCS JSON, §4) is stored. Replaying a snapshot with the same bundle MUST reproduce the recommendation exactly (test AT-11).

### 9.4 Separate records for separate facts

| Record | Written by | Never overwritten by |
|---|---|---|
| Model probabilities | decision service | anything |
| Policy recommendation (level + reasons) | decision service | clinician decision |
| Clinician decision (level + override reason) | clinician | route, audit |
| Route (who actually sees the animal, booking result) | routing service | audit |
| Audit label | labelling workflow | anything; appended only |

### 9.5 Validity windows (SEED)

| Feature | Valid if measured within |
|---|---|
| F06 weight_kg (current) | 30 days before cutoff |
| F20–F23, F24–F32 (examination, vitals, pain, BCS) | this encounter (`measured_at ≥ encounter_started_at`) |
| F07–F19, F33–F35 (history, owner observations, symptoms) | confirmed in this encounter (`history_confirmed_at ≥ encounter_started_at`); OOH reports valid for 12 hours once linked |
| F01–F05 demographics | no window; latest PMS value |
| F11–F13 medical history | latest PMS value, confirmed at this encounter if possible; otherwise `source = pms_record` |

## 10. Feature dictionary

### 10.1 How to read the tables

- **Std. (standardisation method):** S1 population-relative (deviation from a reference interval); S2 individual-relative (change from the animal's own baseline); S3 scale-relative (validated scoring instrument); S4 categorical (controlled vocabulary); S5 unit-based (canonical units only). Formal definitions in §11.
- **Missing policy:** `CAT` non-present → level `__missing__`; `NUM` non-present → imputed per §12 with a missing-indicator column; `CRIT` if critical for the complaint group (§7.5) → RV03 REVIEW, otherwise `CAT`/`NUM`; `SCOPE` must be present or the case is out of scope (RV02/RV04).
- **Burden:** 0 automatic (PMS or derived); 1 history question; 2 observation; 3 measurement or scored instrument.
- **Sets:** which experimental feature sets include it (M1 = original 13, M2 = 17, M3 = 35; §12.3).

### 10.2 Patient characteristics (6)

| Id | Field | Definition | Values / unit | Source · stage | Applies | Std. | Missing | Burden | Sets |
|---|---|---|---|---|---|---|---|---|---|
| F01 | `species` | Species of the animal | `dog`, `cat` | PMS patient | all | S4 | SCOPE | 0 | M1–M3 |
| F02 | `breed_group` | Derived from VeNom breed code via the breed table (§11.6) | 11 levels, §11.6 | PMS patient → derived | all | S4 | CAT (`dog_unknown`/`cat_unknown`) | 0 | M1–M3 |
| F03 | `age_months` | Completed months from date of birth to cutoff | integer ≥0; derived `life_stage` §11.5 | PMS patient → derived | all | S5 (A), S4 (B) | NUM / CAT | 0 | M1–M3 |
| F04 | `sex` | Recorded sex | `female`, `male` | PMS patient | all | S4 | CAT | 0 | M1–M3 |
| F05 | `neuter_status` | Neutered or entire | `entire`, `neutered` | PMS patient | all | S4 | CAT | 0 | M3 |
| F06 | `weight_kg` | Current body weight | kg, 2 dp; derived E04 | PMS or nurse | all | S5 (A), S2 (B) | NUM | 3 | M1–M3 |

### 10.3 Presenting complaint (4)

| Id | Field | Definition | Values / unit | Source · stage | Applies | Std. | Missing | Burden | Sets |
|---|---|---|---|---|---|---|---|---|---|
| F07 | `complaint_group` | Primary presenting complaint mapped to one of 16 groups (§11.7) | `cg01`…`cg16` | appointment reason / VeNom presenting complaint → mapped; confirmed at first contact | all | S4 | never missing: unmapped → `cg16_other` | 1 | M1–M3 |
| F08 | `onset_band` | Time since the owner first noticed the current problem | `lt_24h`, `d1_3`, `d4_7`, `w1_4`, `gt_4w`, `not_new` | first contact history | all except cg01 | S5→S4 | CAT | 1 | M2–M3 |
| F09 | `progression` | Course since onset | `improving`, `unchanged`, `worsening`, `fluctuating` | first contact history | all except cg01 | S4 | CAT | 1 | M2–M3 |
| F10 | `recurrence` | Similar episode before | `yes`, `no` | first contact history | all except cg01 | S4 | CAT | 1 | M3 |

### 10.4 Medical history (3)

| Id | Field | Definition | Values | Source · stage | Applies | Std. | Missing | Burden | Sets |
|---|---|---|---|---|---|---|---|---|---|
| F11 | `active_condition` | Any active chronic condition on the problem list | `yes`, `no` | PMS problem list; confirmed | all | S4 | CAT | 0–1 | M3 |
| F12 | `current_medication` | Any prescribed medication currently given | `yes`, `no` | PMS prescriptions; confirmed | all | S4 | CAT | 0–1 | M3 |
| F13 | `recent_procedure_14d` | Surgery or procedure under sedation/GA in the 14 days before cutoff | `yes`, `no` | PMS procedures | all | S4 | CAT | 0 | M3 |

### 10.5 Owner-reported change from usual (6)

Window: change during the current problem, or the last 7 days if no defined onset. Only applicable questions are asked; others are `not_applicable`.

| Id | Field | Values | Std. | Missing | Burden | Sets |
|---|---|---|---|---|---|---|
| F14 | `appetite_change` | `unchanged`, `decreased`, `absent`, `increased` | S2→S4 | CAT/CRIT | 1 | M2–M3 |
| F15 | `drinking_change` | `unchanged`, `decreased`, `increased` | S2→S4 | CAT | 1 | M3 |
| F16 | `urination_change` | `unchanged`, `increased`, `decreased`, `straining`, `none_produced` | S2→S4 | CAT/CRIT | 1 | M3 |
| F17 | `defaecation_change` | `unchanged`, `reduced_or_absent`, `straining`, `other_change` | S2→S4 | CAT | 1 | M3 |
| F18 | `activity_change` | `unchanged`, `decreased`, `increased` | S2→S4 | CAT | 1 | M2–M3 |
| F19 | `behaviour_change` | `unchanged`, `changed` | S2→S4 | CAT | 1 | M3 |

All from first-contact history (owner report, `source = owner_report`), applicable to all complaint groups except cg01, where they are asked only if the nurse records a concern.

### 10.6 Physiological measurements (4)

| Id | Field | Definition | Unit / precision | Method & context (required) | Applies | Std. | Missing | Burden | Sets |
|---|---|---|---|---|---|---|---|---|---|
| F20 | `temperature_c` | Body temperature | °C, 1 dp | `method ∈ {rectal, auricular, other}`; only `rectal` is standardised (§11.2); others → E01 `unsupported_method` but still evaluated by RF11 | all | S1 | NUM/CRIT | 3 | M1–M3 |
| F21 | `heart_rate_bpm` | Heart rate by auscultation over ≥15 s | beats/min, integer | `context = in_clinic` | all | S1 | NUM/CRIT | 3 | M1–M3 |
| F22 | `respiratory_rate_per_min` | Breaths per minute at rest, counted over ≥30 s | breaths/min, integer | `context = in_clinic`; if `panting = yes` → status `not_assessed`, reason `panting` | all | S1 | NUM/CRIT | 3 | M1–M3 |
| F23 | `capillary_refill_s` | Capillary refill time at oral mucosa | seconds, to 0.5 s | — | all | S1 | NUM/CRIT | 2 | M3 |

Pulse rate is recorded separately when measured (operational field `pulse_rate_per_min`, not a model input) and never substitutes for heart rate.

### 10.7 Physical examination (9)

| Id | Field | Definition | Values | Std. | Missing | Burden | Sets |
|---|---|---|---|---|---|---|---|
| F24 | `mobility` | Observed gait/ambulation | `normal`, `reduced`, `non_ambulatory` | S4 | CAT/CRIT | 2 | M1–M3 |
| F25 | `demeanour` | Mentation/attitude | `bar` (bright, alert, responsive), `qar` (quiet, alert, responsive), `dull`, `distressed` | S4 | CRIT | 2 | M1–M3 |
| F26 | `hydration` | Clinical hydration estimate | `euhydrated`, `mild` (~5%), `moderate` (~8%), `severe` (>10%) | S4 | CAT/CRIT | 2 | M1–M3 |
| F27 | `respiratory_effort` | Effort of breathing | `normal`, `increased`, `laboured` | S4 | CRIT | 2 | M1–M3 |
| F28 | `mucous_membrane_colour` | Oral mucosa colour | `pink`, `pale`, `white`, `cyanotic`, `injected`, `icteric`, `grey`, `pigmented_not_assessable` | S4 | CRIT | 2 | M3 |
| F29 | `pulse_quality` | Femoral pulse | `normal`, `weak_thready`, `bounding`, `absent` | S4 | CAT | 2 | M3 |
| F30 | `consciousness` | AVPU | `a`, `v`, `p`, `u` | S4 | CRIT | 2 | M3 |
| F31 | `pain` | Acute pain score with a validated instrument (§11.3) | raw score, max, instrument; derived `pain_ratio`, `pain_above_intervention` | S3 | CAT/CRIT | 3 | M3 |
| F32 | `body_condition_score` | BCS, recorded on its native scale | 9-point canonical; 5-point converted (§11.4) | S1 (ideal range) | NUM | 2 | M3 |

`mucous_membrane_colour = pigmented_not_assessable` sets the status of F28 to `not_assessed` with reason `pigmented` (it fires RV03 because F28 is critical, so a human checks perfusion another way).

### 10.8 Current signs (3)

| Id | Field | Values | Std. | Missing | Burden | Sets |
|---|---|---|---|---|---|---|
| F33 | `vomiting` | `absent`, `single`, `repeated` | S4 | CAT/CRIT | 1 | M3 |
| F34 | `diarrhoea` | `absent`, `present`, `present_with_blood` | S4 | CAT/CRIT | 1 | M3 |
| F35 | `coughing` | `absent`, `present` | S4 | CAT/CRIT | 1 | M3 |

### 10.9 Engineered features (6)

All are derived by the shared preprocessing library; none needs extra entry.

| Id | Name | Derived from | Method | Output columns (B) | Rounding |
|---|---|---|---|---|---|
| E01 | temperature deviation | F20 (rectal only) | S1 interval deviation | `temp_dev_low`, `temp_dev_high` (°C) | 1 dp |
| E02 | heart-rate deviation | F21 | S1 | `hr_dev_low`, `hr_dev_high` (bpm) | 0 dp |
| E03 | respiratory-rate deviation | F22 | S1 | `rr_dev_low`, `rr_dev_high` (/min) | 0 dp |
| E04 | weight change from baseline | F06 + weight history | S2 | `weight_loss_pct`, `weight_gain_pct` | 1 dp |
| E05 | BCS deviation from ideal | F32 | S1 against ideal range | `bcs_under`, `bcs_over` | 1 dp |
| E06 | CRT deviation | F23 | S1 | `crt_dev_low`, `crt_dev_high` (s) | 1 dp |

35 clinical features + 6 engineered = 41 candidate features.

### 10.10 Safety-only inputs (drive rules; never model inputs)

| Id | Field | Values | Mandatory RF screen? |
|---|---|---|---|
| S01 | `nurse_concern` | `yes`, `no` (unanswered = status `not_documented`) | yes (routine) |
| S02 | `red_flag_screen_complete` | derived: all mandatory S-questions answered | — |
| S03 | `collapse` | `yes`, `no`, `unknown` | yes |
| S04 | `seizure_activity` | `yes` (ongoing or within 24 h), `no`, `unknown` | yes |
| S05 | `airway_concern` | `yes`, `no`, `unknown` | yes |
| S06 | `breathing_concern` | `yes`, `no`, `unknown` | yes |
| S07 | `open_mouth_breathing` | `yes`, `no`, `unknown` | cats: yes |
| S08 | `active_bleeding` | `none`, `controlled`, `uncontrolled`, `unknown` | yes |
| S09 | `suspected_toxin_exposure` | `yes`, `no`, `unknown` | yes |
| S10 | `gdv_signs` | `yes`, `no`, `unknown` | dogs: yes |
| S11 | `reported_trauma` | `none`, `road_traffic`, `fall_from_height`, `penetrating`, `crush`, `other_minor`, `unknown` | yes |
| S12 | `dystocia_concern` | `yes`, `no`, `unknown` | entire females only |
| S13 | `ocular_emergency` | `yes`, `no`, `unknown` | cg08 only |
| S14 | `panting` | `yes`, `no` | context for F22 |

The ticked state of any safety screen stays visible to every recipient even if a later reading looks reassuring.

### 10.11 Operational and governance fields (never model inputs)

`organisation_id`, `practice_id`, `consultation_id`, `patient_id`, `assessment_id`, `revision`, `channel`, `cutoff_at`, `assessment_complete`, `actor_id`, `actor_role`, `care_plan_id`, `authorised_task`, `delegation_status`, `competence_confirmed`, `vet_cover`, `available_nurse_minutes`, `booked_nurse_minutes`, `expected_task_minutes`, `vet_slot_id`, `contact_id`, `contact_at`, `contact_method`, `informant_role`, `linked_encounter_id`, `history_confirmed_at`, `pulse_rate_per_min`, `pain_location`, `handling_limitations`, `immediate_action`, `referred_to`, `reassessment_due_at`.

**Excluded from all models:** practice, staff and owner identity; insurance; prices; workload; booking outcomes; later diagnoses; clinician decisions; overrides; free text.

## 11. Standardisation methods

### 11.1 S1 — Population-relative (interval deviation)

For an approved reference interval [L, U] and a present, standardisable value x:

```text
dev_low  = max(L − x, 0)
dev_high = max(x − U, 0)
```

Both are non-negative and at most one is non-zero. Splitting the signed deviation into two columns lets a linear model learn that both directions can raise risk (a cold animal and a feverish one), which a single signed column cannot. If no approved interval applies (§11.2) or the value is not `present` or the method is unsupported, both columns are 0 and `*_dev_missing = 1`.

z-scores against a reference mean and SD are **not** used: reference intervals are central 95% ranges that are often non-Gaussian, and interval distance makes no normality assumption.

### 11.2 Reference interval resolution and fallback

Each interval record has: `measure`, `species`, `method`, `context`, `partition` (breed code, size class, life stage, or none), `lower`, `upper`, `unit`, `n_reference`, `derivation` (`de_novo_nonparametric`, `de_novo_robust`, `transferred_published`, `seed_textbook`), `source`, `approved_by`, `approved_at`, `status`.

Resolution order for an animal (first approved match wins):

1. breed + life stage
2. breed
3. size class + life stage
4. size class
5. species + life stage
6. species

A partitioned interval (levels 1–5) MAY be approved only if `derivation = de_novo_nonparametric` with `n_reference ≥ 120` (the ASVCP minimum for nonparametric de novo intervals), or `de_novo_robust` with `n_reference ≥ 40` and explicit panel approval, or `transferred_published` with a local validation of ≥20 healthy animals in which ≤2 fall outside. Level 6 intervals MAY be `seed_textbook` until replaced.

Size-specific heart-rate partitions are **not** seeded: a 24-hour ECG study of 60 healthy dogs (2–80 kg) found no correlation between heart rate and body weight, while owner-facing charts quote size-based ranges. Partitions are added only when local data meet the rule above.

**SEED intervals (repository 0.1.0; level 6 only; adults unless stated):**

| Measure | Species | Method / context | Interval | Life stages | Source |
|---|---|---|---|---|---|
| temperature_c | dog | rectal / in_clinic | 37.5 – 39.2 | all | MSD Veterinary Manual |
| temperature_c | cat | rectal / in_clinic | 38.1 – 39.2 | all | MSD Veterinary Manual |
| heart_rate_bpm | dog | auscultation / in_clinic | 60 – 160 | non-juvenile | SEED (textbook at-rest ranges widened for clinic stress) |
| heart_rate_bpm | cat | auscultation / in_clinic | 140 – 220 | non-juvenile | SEED (at-home 120–140 per MSD; in-clinic values higher) |
| respiratory_rate_per_min | dog | count / in_clinic, not panting | 18 – 34 | non-juvenile | MSD Veterinary Manual |
| respiratory_rate_per_min | cat | count / in_clinic | 16 – 40 | non-juvenile | MSD Veterinary Manual |
| capillary_refill_s | both | oral mucosa | 1.0 – 2.0 | all | SEED |
| bcs_9 (ideal) | dog | 9-point | 4 – 5 | all | WSAVA / MSD |
| bcs_9 (ideal) | cat | 9-point | 5 – 5 | all | WSAVA / MSD |

Juvenile heart and respiratory rates have no SEED interval, so E02/E03 are missing (indicator = 1) for juveniles until the panel approves juvenile partitions.

**Why context matters.** Cats show a "white coat effect": heart rate measured by telemetry is significantly higher in the clinic than at home. Intervals are therefore keyed by `context`; an in-clinic reading is compared only with an in-clinic interval.

**Why auricular temperature is not standardised.** In 300 dogs, auricular readings differed from rectal readings by a clinically unacceptable amount, and in an emergency-room study ear readings ran lower than rectal ones, with underestimation expected in hypo- and hyperthermic dogs. Auricular readings are kept for display and for RF11 (a very high or very low reading is still an alarm) but give E01 status `unsupported_method`.

### 11.3 S3 — Scale-relative (pain)

Pain is not breed-standardised. It is scored with an instrument validated for the species and acute-pain context. Supported instruments (repository `pain_instruments.yaml`):

| Instrument id | Species | Max score | Intervention level | Source |
|---|---|---|---|---|
| `cmps_sf` | dog | 24 (20 if mobility cannot be assessed) | ≥6/24 or ≥5/20 | Reid et al. 2007 |
| `cmps_feline` | cat | 20 | ≥5/20 | Reid et al. 2017 |
| `fgs` | cat | 2 × number of action units scored (5 AUs, each 0–2) | ratio > 0.39 | Evangelista et al. 2019 |

Derived values:

```text
pain_ratio = round(score / max_applicable, 3)
pain_above_intervention = yes if score ≥ instrument threshold (cmps_*), or pain_ratio > 0.39 (fgs); else no
```

FGS requires at least 4 of 5 action units scored; otherwise F31 status = `not_assessed` (reason `insufficient_action_units`). Any other instrument (including chronic-pain tools) → `unsupported_method`. Store `pain_scale_id`, `pain_scale_version`, `pain_score_raw`, `pain_score_max`, `pain_ratio`, `pain_above_intervention`, `pain_assessment_status`.

A dog at 0.50 and a cat at 0.50 are not known to be in equal pain: rescaling does not make instruments clinically equivalent. The model therefore uses `pain_above_intervention` (each instrument's own validated threshold) in representation B, and in A uses `pain_ratio` together with the instrument id so the model can learn instrument-specific effects. Breed can affect how pain shows (for example in the facial anatomy of brachycephalic cats); subgroup performance is monitored by breed group before any breed-specific correction is considered.

### 11.4 Body condition score

Canonical scale is the 9-point system (WSAVA; the 9-point chart is the version validated against body fat by DEXA). A 5-point score s5 (half points allowed) converts as `bcs_9 = 2 × s5 − 1` (so 3/5 → 5/9, 3.5/5 → 6/9). Other scales → `unsupported_method`. E05 uses the ideal range in §11.2: `bcs_under = max(L − bcs_9, 0)`, `bcs_over = max(bcs_9 − U, 0)`.

### 11.5 Age and life stage

Life stage follows AAHA (dogs, 2019) and AAHA/AAFP (cats, 2021). Dogs' stages depend on size because the senior stage starts at the last 25% of estimated lifespan.

| Species / size class | juvenile | young_adult | mature_adult | senior |
|---|---|---|---|---|
| cat | < 12 m | 12 – 83 m | 84 – 119 m | ≥ 120 m |
| dog toy, small (SEED lifespan 14 y) | < 9 m | 9 – 47 m | 48 – 125 m | ≥ 126 m |
| dog medium (13 y) | < 9 m | 9 – 47 m | 48 – 116 m | ≥ 117 m |
| dog large (12 y) | < 12 m | 12 – 47 m | 48 – 107 m | ≥ 108 m |
| dog giant (9 y) | < 18 m | 18 – 47 m | 48 – 80 m | ≥ 81 m |
| dog unknown size (13 y) | < 12 m | 12 – 47 m | 48 – 116 m | ≥ 117 m |

Senior threshold = floor(0.75 × lifespan_years × 12). Dog size class comes from the breed table; brachycephalic breeds use their table size class for life stage.

### 11.6 Breed group (VeNom-coded)

Breeds are recorded as VeNom codes (the UK veterinary nomenclature used by VetCompass, covering species, breeds, presenting complaints and diagnoses). Local PMS breed values map to VeNom codes per installation (`local_maps/`). The breed table holds `venom_breed_code`, `name`, `species`, `expected_adult_weight_kg`, `size_class`, `brachycephalic`.

Dog size class by expected adult weight: `toy` < 5 kg; `small` 5 to <10; `medium` 10 to <25; `large` 25 to <45; `giant` ≥ 45.

```text
dog:  if brachycephalic → dog_brachy
      elif breed known  → dog_<size_class>
      elif crossbreed/unknown and age_months ≥ 12 and weight present → dog_<size class from current weight>
      else → dog_unknown
cat:  if brachycephalic → cat_brachy
      elif domestic short/medium/long hair or crossbreed → cat_domestic
      elif recognised breed → cat_other_pedigree
      else → cat_unknown
```

SEED brachycephalic lists — dogs: Pug, French Bulldog, Bulldog, Boston Terrier, Shih Tzu, Pekingese, Boxer, Cavalier King Charles Spaniel, Japanese Chin, Dogue de Bordeaux, Bullmastiff, Griffon Bruxellois. Cats: Persian, Exotic Shorthair, Himalayan.

Individual breeds are **not** model inputs (too many parameters for the expected sample size, §17.4). The top 40 dog breeds by volume are tracked as monitoring subgroups (§25).

### 11.7 Complaint groups

| Code | Group | | Code | Group |
|---|---|---|---|---|
| cg01 | preventive_routine | | cg09 | musculoskeletal_lameness |
| cg02 | post_procedure_recheck | | cg10 | neurological |
| cg03 | weight_nutrition | | cg11 | general_unwell |
| cg04 | gastrointestinal | | cg12 | wound_trauma |
| cg05 | respiratory | | cg13 | dental_oral |
| cg06 | urinary | | cg14 | reproductive |
| cg07 | skin_ear | | cg15 | behavioural |
| cg08 | ocular | | cg16 | other_unclassified |

Mapping: VeNom presenting-complaint codes → group (`complaint_groups/venom_map.csv`); local appointment reasons → VeNom code (`local_maps/`). An unmapped local code maps to `cg16` and is added to the data steward's mapping queue. Free-text reasons are never parsed into model inputs.

### 11.8 S2 — Individual-relative (weight baseline)

```text
eligible = weights with measured_at in [cutoff − 365 d, cutoff − 14 d], status present
if age_months < 18 or eligible is empty:  E04 missing (indicator = 1)
baseline = median(eligible)                         # median of an even count = mean of the middle two
change   = 100 × (weight_kg − baseline) / baseline  # rounded 1 dp
weight_loss_pct = max(−change, 0); weight_gain_pct = max(change, 0)
```

Owner-reported changes (F14–F19) are already relative to the animal's usual state, so they are encoded as categories (S4).

## 12. Encoding the model matrix

### 12.1 Rules

1. One shared, versioned preprocessing library (`triage-features`) computes features for training and serving. Serving MUST NOT reimplement any transformation. CI compares outputs on 1,000 replayed snapshots (training-serving parity, AT-12).
2. Columns appear in feature-dictionary order (F01…F35); each engineered feature's columns sit at the position of the raw feature it derives from (E01 at F20, E02 at F21, E03 at F22, E04 at F06, E05 at F32, E06 at F23; derived `life_stage` at F03, pain columns at F31). In representation C the raw columns come first, then the engineered ones, at that position. A feature's `_missing` column follows its value columns.
3. Categorical features: one-hot over the levels in the order given in Appendix A, plus a final `__missing__` level for every feature whose missing policy is `CAT` or `CRIT` (not for `species`, `breed_group` or `complaint_group`, which are never missing: unknown breed has its own levels and unmapped complaints go to `cg16`). The first level is the reference and is dropped. `species` is not encoded separately: it is carried by `breed_group` (whose levels are species-specific), which avoids exact collinearity.
4. Raw numeric features (representation A): z-scored with the TRAIN mean and SD of present values (stored in the bundle); non-present → 0 plus a `<name>_missing` column.
5. Engineered features (representation B): divided by fixed clinical scales so coefficients stay comparable across retrains — temperature 1.0 °C, heart rate 20 bpm, respiratory rate 10 /min, weight 10%, BCS 1 point, CRT 1.0 s. Non-present → both columns 0 plus `<name>_missing`.
6. Columns whose level never occurs in TRAIN are still emitted (all zeros), so the matrix shape depends only on the feature set and representation, never on the data.

### 12.2 Representations

| Rep. | Physiological features | Age | Weight | Pain | BCS |
|---|---|---|---|---|---|
| A raw | z-scored raw F20–F23 | `age_months` (z) | `weight_kg` (z) | `pain_ratio` (z) + `pain_scale_id` one-hot | `bcs_9` (z) |
| B normalised | E01–E03, E06 split deviations | `life_stage` one-hot | E04 split | `pain_above_intervention` one-hot | E05 split |
| C both | A and B | both | both | both | both |

### 12.3 Feature sets

| Set | Features |
|---|---|
| M0 | none (rules only, §6.4) |
| M1 (13) | F01, F02, F03, F04, F06, F07, F20, F21, F22, F24, F25, F26, F27 |
| M2 (17) | M1 + F08, F09, F14, F18 |
| M3 (35 + engineered) | F01–F35 with E01–E06 per representation |
| M4 | subset of M3 chosen by §20.3 |

**Check value.** M1 in representation B encodes to exactly **57** columns: breed_group 10, sex 2, life_stage 4, complaint_group 15, weight change 3, temperature 3, heart rate 3, respiratory rate 3, mobility 3, demeanour 4, respiratory effort 3, hydration 4. An implementation that produces a different count is non-conformant (AT-13).

## 13. Clinical reference repository

### 13.1 Layout

```text
clinical-reference/
  VERSION                                # semver, e.g. 0.1.0
  reference_intervals/intervals.yaml
  red_flags/rules.yaml
  review_rules/rules.yaml
  floor_rules/rules.yaml
  critical_fields/by_complaint.yaml
  complaint_groups/groups.yaml
  complaint_groups/venom_map.csv
  local_maps/<installation_id>/{breeds,reasons,units}.csv
  breeds/breeds.csv
  life_stages/life_stages.yaml
  pain_instruments/instruments.yaml
  bcs/scales.yaml
  plausibility/bounds.yaml
  validity_windows/windows.yaml
  l1_eligibility/groups.yaml
  approvals/<version>.json               # approver ids, timestamps, signatures
  tests/golden/*.json                    # §30 vectors; must pass before tagging
  CHANGELOG.md
```

### 13.2 Example records

```yaml
# reference_intervals/intervals.yaml
- id: RI-TEMP-DOG-001
  measure: temperature_c
  species: dog
  method: rectal
  context: in_clinic
  partition: {level: species}
  life_stages: [juvenile, young_adult, mature_adult, senior]
  lower: 37.5
  upper: 39.2
  unit: degC
  n_reference: null
  derivation: seed_textbook
  source: "MSD Veterinary Manual, Normal Rectal Temperature Ranges"
  status: approved          # proposed | approved | retired
  approved_by: [cgl-001, vet-014]
  approved_at: 2026-12-20T00:00:00.000Z
```

```yaml
# red_flags/rules.yaml
- id: RF08
  version: 1
  species: [cat]
  channels: [routine, ooh]
  condition: "sex == 'male' and urination_change in ['straining', 'none_produced']"
  action: L3
  rationale: "Possible urethral obstruction"
  source: "clinical panel"
  status: approved
```

Conditions use a restricted expression language (comparison, `in`, `and`, `or`, `not`, parentheses, field names from §10, literals). No function calls. The parser is part of `triage-features`.

### 13.3 Versioning and approval

| Change | Version bump | Required |
|---|---|---|
| Wording, sources, metadata | patch | 1 clinical approver |
| New entry, new partition, new mapping | minor | clinical governance lead + 1 vet; golden tests pass |
| Change to an existing interval, rule, threshold or eligibility list | major | clinical governance lead + 1 vet; full replay of the latest test sets; release gates (§21.3) re-run before activation |

Every bundle records the repository version and the commit hash. Historical versions are never deleted, so any past snapshot can be re-derived.

## 14. Ingestion and validation

### 14.1 PMS adapter interface

All PMS access goes through one interface so that Provet is the first adapter, not a hard dependency.

```text
interface PmsAdapter:
    verify_webhook(headers, body) -> bool
    parse_event(body) -> list[ChangedResource]        # type, id, version, installation_id
    fetch_patient(installation_id, patient_ref) -> PatientRecord
    fetch_consultation(installation_id, consultation_ref) -> ConsultationRecord
    fetch_weights(installation_id, patient_ref, since) -> list[WeightRecord]
    list_changed(installation_id, updated_since) -> list[ChangedResource]
    write_task(installation_id, task) -> TaskRef       # only where write-back is approved
```

Field-level mappings for each installation live in `local_maps/`. Field availability, timestamps, panel integration and booking permissions MUST be confirmed in a Provet sandbox before the pilot (§33).

### 14.2 Event handling

1. `POST /events/provet` verifies the webhook, stores `(installation_id, event_id)` in `ingest_event` (unique; 7-day retention), returns 202, and enqueues a refresh on SQS. A duplicate event returns 202 and does nothing.
2. The worker fetches the changed resources, maps them, writes observations with `source_record_version`, and skips a resource version already stored.
3. Reconciliation: every 15 minutes `list_changed(updated_since = last_success − 5 min)`; nightly a full re-fetch of the last 7 days. Both are idempotent.
4. One consultation with two animals produces two assessments, one per animal (`linked_encounter_id` shared).

### 14.3 Unit and code mapping

Units: explicit unit → convert per §4. Missing unit → the installation's configured default for that field; if none → status `invalid` (reason `unit_unknown`). Codes: local → VeNom → group, as §11.6–§11.7. Unknown species string → `invalid`, case out of scope (RV02).

### 14.4 Validation rules

Severity: **LIVE** = in live service the field becomes non-`present` (status as stated) and, if critical, RV03 fires; **TRAIN** = the record is quarantined from training snapshots with a reason; **WARN** = reported only.

| Id | Check | Severity |
|---|---|---|
| V001 | `species ∈ {dog, cat}` | LIVE (RV02), TRAIN |
| V002 | date of birth not in the future and age ≤ 360 months | LIVE (`invalid`), TRAIN |
| V003 | weight within 0.05 – 120 kg | LIVE (`invalid`), TRAIN |
| V004 | temperature within 30.0 – 44.0 °C | LIVE, TRAIN |
| V005 | heart rate within 20 – 400 | LIVE, TRAIN |
| V006 | respiratory rate within 4 – 200 | LIVE, TRAIN |
| V007 | CRT within 0 – 10 s | LIVE, TRAIN |
| V008 | pain score within 0 – instrument max; instrument valid for species | LIVE, TRAIN |
| V009 | BCS within native scale | LIVE, TRAIN |
| V010 | enum value in allowed list | LIVE, TRAIN |
| V011 | unit known or defaulted | LIVE, TRAIN |
| V012 | `measured_at ≤ first_available_at` and both ≤ now + 5 min | LIVE, TRAIN |
| V013 | observation within validity window | LIVE (`stale`) |
| V014 | `measured_at ≤ cutoff_at` and `first_available_at ≤ cutoff_at` (leakage) | TRAIN (excluded from snapshot, not quarantined) |
| V015 | duplicate `(assessment_id, revision)` | TRAIN |
| V016 | assessment linked to exactly one verified patient | LIVE (RV04), TRAIN |
| V017 | F12/F13 consistent with PMS prescription/procedure records | WARN |
| V018 | contradiction: `respiratory_effort = normal` and `breathing_concern = yes` observed by the same nurse at the same time | WARN (shown to nurse) |
| V019 | contradiction: `mobility = normal` and `collapse = yes` in the same revision | WARN |
| V020 | label present ∈ {L1, L2, L3} and label policy version known | TRAIN |
| V021 | sex/neuter consistent with S12 applicability | WARN |
| V022 | per practice-week: required-field completion < 90% | WARN (data-quality alert, §25) |

Quarantined records go to `quarantine/` with rule ids and are reviewed weekly by the data steward. Fixes are new source versions, never edits to quarantined data.

## 15. Snapshots, lineage and documentation

### 15.1 Training snapshot manifest

```json
{
  "dataset_id": "ds_01JF…",
  "channel": "routine",
  "created_at": "2026-12-20T10:00:00.000Z",
  "collection_window": {"from": "…", "to": "…"},
  "eligibility": "routine, dog|cat, age ≥ 2 m, red flags not fired, label final",
  "source_versions": {"ingest_tables": "…", "pms_adapter": "provet-adapter@1.4.2"},
  "schema_version": "2.0.0",
  "clinical_reference_version": "0.1.0",
  "clinical_reference_commit": "…",
  "label_policy_version": "1.0.0",
  "preprocessing_commit": "…",
  "split_salt": "vet-triage-split-v1",
  "rows": {"train": 0, "validation": 0, "temporal_test": 0, "external_test": 0},
  "quarantined": {"V003": 0, "…": 0},
  "quality_report": "s3://…/quality.json",
  "datasheet": "s3://…/datasheet.md",
  "files": [{"path": "train.parquet", "sha256": "…"}],
  "manifest_sha256": "…"
}
```

### 15.2 Datasheet

Each dataset has a datasheet (Gebru et al.) covering motivation, composition by species/breed group/life stage/practice/complaint group, collection process, labelling process and agreement, preprocessing, known gaps, intended uses and prohibited uses (any use outside escalation triage).


---

# Part D — Learning

## 16. Labels

### 16.1 Label policy

The target is the **clinically appropriate escalation level at the cutoff**, not who actually saw the animal. Historical routing reflects past appointment practice and capacity; training on it would teach the model existing habits rather than clinical need. The label policy (`label_policy_version`, semver, signed by the clinical governance lead) contains the definitions in §5, the permitted evidence, 30 worked examples (10 per level) and the adjudication rules below.

### 16.2 Workflow

1. **Pass 1 (blinded).** A registered veterinary surgeon sees only the assessment snapshot at cutoff (all observations, nurse notes, safety screen). They do not see the model output, the recommendation, the clinician decision, the route or any later record. They assign L1, L2, L3 or `insufficient_evidence`.
2. **Pass 2 (outcome check).** The system shows the same reviewer the 14-day follow-up. A case is flagged for adjudication if any of: re-presentation within 72 hours for the same problem needing L3 care; death or euthanasia within 7 days related to the presenting problem; referral within 72 hours; Pass 1 label L1 and any veterinary prescription for the problem within 72 hours.
3. **Adjudication.** A senior vet (not the Pass 1 reviewer) answers: "Given evidence obtainable at the cutoff by a competent, complete first assessment, what level was appropriate?" The answer is the final label, with a reason code.
4. **Unresolved.** If evidence is insufficient, the label is `unresolved`. It is excluded from training, kept in every report, and never converted to L1. A missing follow-up never becomes evidence of a benign course.

Labels are appended through `POST /assessments/{id}/audit` and never overwrite the original decision.

### 16.3 Which cases are labelled

Audit selection is probabilistic and recorded, so that population estimates can be weighted (selective-labels problem: outcomes are better documented for escalated cases than for nurse-managed ones).

| Stratum (by recommendation) | Inclusion probability π (SEED) |
|---|---|
| Overrides (any) | 1.00 |
| Model level and final level differ by ≥2 steps | 1.00 |
| L1 — first 12 weeks of advisory pilot | 1.00 |
| L1 — thereafter | 0.25 |
| L3 | 0.20 |
| REVIEW | 0.10 |
| L2 | 0.10 |
| Baseline period (before any recommendation is shown) | 0.15 of all eligible visits |

Deterministic draw: `u = int(sha256(assessment_id + ":" + "vet-triage-audit-v1")[:8], 16) / 2^32`; include if `u < π`. π is stored on the decision event at the moment it is made.

### 16.4 Agreement

- Double-rate a stratified sample (recommendation level × species) of max(20% of labelled cases, 300 cases).
- Report quadratic-weighted Cohen's kappa (primary; `sklearn.metrics.cohen_kappa_score(weights="quadratic")`) and linear-weighted kappa, overall and per species, with the 3×3 confusion matrix. Weighted kappa is used because the levels are ordinal: an L1/L3 disagreement is worse than L1/L2.
- **Gate:** quadratic-weighted kappa ≥ 0.60 overall and per species before a labelled dataset may be used for training. Every L1/L3 disagreement is adjudicated individually and reviewed by the clinical governance lead.
- Neither agreement nor shadow evaluation removes label bias completely. This limitation is reported with every evaluation.

### 16.5 Weighting

Population quantities (G1 minutes, rates of each level, under-triage across all visits) use Horvitz–Thompson weights `w = 1/π`. Model training uses unweighted labelled cases. Evaluation metrics within the labelled set are reported both unweighted and weighted.

## 17. Datasets, splits and sample size

### 17.1 Eligibility

- **Model dataset (per channel):** dog or cat, age ≥ 2 months, final label ∈ {L1, L2, L3}, no red flag fired, RV02/RV03/RV04/RV05 not fired, no TRAIN-severity validation failure. These are the cases the model actually sees in service, so red-flag cases are excluded from model training and model-level evaluation.
- **System dataset:** all labelled cases in scope, including red-flag cases. Used for the system-level gates in §21.3.

### 17.2 Deterministic splits

```text
salt = "vet-triage-split-v1"
1. EXTERNAL_TEST: sort practices by sha256(salt + ":" + practice_id); the first ceil(0.15 × n_practices) are external.
   All their encounters go to EXTERNAL_TEST.
2. TEMPORAL_TEST: among the remaining practices, encounters with cutoff_at ≥ (max cutoff_at − 90 days).
   Remove from TEMPORAL_TEST any encounter whose patient_id also appears in step 3's development rows;
   report the number removed.
3. DEVELOPMENT: everything else. fold = int(sha256(salt + ":" + patient_id)[:8], 16) mod 5.
   fold 4 → VALIDATION (calibration and thresholds); folds 0–3 → TRAIN (cross-validation uses these 4 folds).
```

All encounters of one animal fall in the same development fold, so repeat visits cannot leak between train and validation.

### 17.3 Leakage controls

- Snapshot cutoff rule (§9.1) and validation V014.
- Downstream fields (disposition, referral, decisions, overrides, later diagnoses) are not in the feature dictionary and are rejected by the encoder schema.
- Labels are stored in a separate table and joined by `(assessment_id, revision)` only when building a training snapshot.

### 17.4 Sample size

**Development.** Before training, compute the minimum development size for each cumulative binary outcome (≥L2, ≥L3) with Riley et al.'s criteria (expected shrinkage ≥ 0.90, optimism in Nagelkerke R² ≤ 0.05, intercept estimated within ±0.05), using `pmsampsize` with: `parameters` = number of encoded columns of the candidate set, `prevalence` from the baseline period, and `cstatistic` = 0.80 (SEED anticipated performance). The rule of thumb of 10 events per parameter is not used; Riley et al. show the requirement depends on the outcome proportion, the number of parameters and the expected performance. A candidate set whose requirement exceeds TRAIN size is not trained (it is recorded as "underpowered").

**Testing.** Each test set (TEMPORAL_TEST, EXTERNAL_TEST) needs **≥150 audited true-L3 cases** before a release decision. Basis (Wilson intervals, computed for this document): at an observed recall of 98%, the 95% lower bound first reaches 0.95 at 142 cases (140/142); 49/50 gives a lower bound of only 0.895. With zero true-L3 cases recommended L1, the upper bound reaches 0.03 at 124 cases. Planning implication: if true L3 is 3% of model-eligible visits, each test set needs about 5,000 labelled visits.

**OOH.** The same rules apply separately to the OOH channel. Until met, OOH stays rules-only.

## 18. Models

### 18.1 Formulation

The ordinal target Y ∈ {L1 < L2 < L3} is modelled through two cumulative binary models: `q2 = P(Y ≥ L2)` and `q3 = P(Y ≥ L3)`. Each is calibrated separately; then `q3 ← min(q3, q2)` enforces order, and class probabilities are `p1 = 1 − q2`, `p2 = q2 − q3`, `p3 = q3` (they sum to 1).

### 18.2 Candidate algorithms

**Penalised logistic regression (baseline).**

```python
LogisticRegression(penalty="l2", C=C, solver="lbfgs", max_iter=10000, tol=1e-6, fit_intercept=True)
C ∈ [0.01, 0.03, 0.1, 0.3, 1.0, 3.0]
```

Choose C by 4-fold cross-validation over TRAIN folds 0–3 (`GroupKFold`-equivalent: the folds are the hash folds, not regenerated), minimising mean log loss; ties → smaller C. Refit on all TRAIN.

**Gradient-boosted trees (candidate).**

```python
LGBMClassifier(objective="binary", n_estimators=2000, learning_rate=0.03,
               num_leaves=NL, min_child_samples=MCS, colsample_bytree=0.8, subsample=1.0,
               reg_lambda=1.0, random_state=20260101, deterministic=True,
               force_row_wise=True, n_jobs=1, verbose=-1,
               monotone_constraints=[+1 for every *_dev_low, *_dev_high, weight_loss_pct,
                                     bcs_under, bcs_over column; 0 otherwise])
NL ∈ [7, 15];  MCS ∈ [50, 100]
```

Within each CV fold, early stopping on the held-out fold (patience 100, metric binary log loss). Choose (NL, MCS) by mean log loss; the final number of trees is the median of the four best iterations (rounded down); refit on all TRAIN without early stopping. Monotone constraints encode the clinical prior that moving further outside a reference interval cannot reduce urgency.

### 18.3 Calibration

Fit on VALIDATION, separately for q2 and q3: a one-feature logistic regression (Platt scaling) on `logit(clip(p_raw, 1e-6, 1 − 1e-6))`, `penalty=None`. Isotonic calibration is not used (too data-hungry at expected sample sizes).

### 18.4 Pinned environment

| Component | Version |
|---|---|
| Python | 3.12.7 |
| numpy | 2.1.3 |
| pandas | 2.2.3 |
| pyarrow | 18.1.0 |
| scikit-learn | 1.5.2 |
| lightgbm | 4.5.0 |
| pandera | 0.21.0 |
| pydantic | 2.10.x |
| pmsampsize (Python) | latest 1.x at project start, pinned in lockfile |

The training image is built from a lockfile (`uv.lock`) and referenced by digest. A version change is an ADR plus a full replay. Same data + same image + same seed MUST give byte-identical model files (AT-14).

## 19. Thresholds

Thresholds are chosen on VALIDATION, on calibrated model outputs, before floor rules, by exhaustive search over fixed grids. Ties cannot occur because each rule takes the extreme value that satisfies its constraint.

| Threshold | Grid | Rule |
|---|---|---|
| `t3` | 0.005 to 0.500, step 0.005 | **Largest** value with recall of true L3 (`q3 ≥ t3`) ≥ 0.98. If none, the candidate fails. |
| `t3_low` | 0.001 to `t3`, step 0.001 | **Largest** value with recall of true L3 (`q3 ≥ t3_low`) ≥ 0.995. Cases in `[t3_low, t3)` become REVIEW. |
| `t1` | 0.50 to 0.99, step 0.01 | **Smallest** value such that, among cases with `q3 < t3_low` and `p1 ≥ t1`: (a) true L3 count ÷ all true L3 ≤ 0.005, and (b) share with true label ≥ L2 ≤ 0.10. If none, `t1 = 1.01` (L1 disabled; the model can still escalate). |

Stored to 3 decimal places (`t1` to 2). The SEED targets (0.98, 0.995, 0.005, 0.10) sit inside the release gates (§21.3) to leave margin for the shift from validation to test.

## 20. Experiments and model selection

### 20.1 Candidate grid

| Candidate ids | Feature set | Representations | Algorithms |
|---|---|---|---|
| M0 | rules only | — | — |
| M1-{A,B,C}-{LR,GBM} | 13 | A, B, C | LR, GBM |
| M2-{A,B,C}-{LR,GBM} | 17 | A, B, C | LR, GBM |
| M3-{A,B,C}-{LR,GBM} | 35 + engineered | A, B, C | LR, GBM |
| M4-{rep}-{alg} | selected subset (§20.3) | best M3 representation | best M3 algorithm |

All candidates use the same splits, safety rules and threshold procedure. Every run is logged to the experiment tracker (SageMaker managed MLflow) with dataset id, manifest hash, code commit, image digest, repository version, hyperparameters, thresholds and metrics.

### 20.2 Selection rule (on VALIDATION only)

1. Discard candidates that are underpowered (§17.4) or fail any validation-set gate (§21.3, applied to VALIDATION).
2. Among the rest, take the highest L1 coverage (rounded to 0.01).
3. Ties → lowest REVIEW rate (0.01) → fewest encoded columns → lowest total capture burden (sum of §10 burden scores) → candidate id in alphabetical order.
4. If no ML candidate beats M0 on L1 coverage by ≥ 0.05 absolute at equal or better L3 recall, M0 is selected and no model is released.

The selected candidate is evaluated **once** on TEMPORAL_TEST and EXTERNAL_TEST. If it fails, release is blocked; choosing another candidate after seeing test results requires an ADR and fresh test data.

### 20.3 M4: burden-aware backward elimination

Starting from the best M3 candidate, with its representation and algorithm:

```text
current ← M3 features
loop:
    for each feature f in current (F01, F02, F07 are never removed):
        score_f ← mean 4-fold CV ranked probability score (RPS) without f   # lower is better
        safe_f  ← validation L3 recall ≥ 0.98 after re-deriving thresholds without f
    removable ← {f : safe_f and score_f − score(current) ≤ 0.002}
    if removable is empty: stop
    remove f* = argmax over removable of (burden_f, then −(score_f − score(current)), then feature id)
```

RPS for one case with cumulative predicted `F1 = p1`, `F2 = p1 + p2` and observed cumulative `O1`, `O2` is `((F1 − O1)² + (F2 − O2)²) / 2`. This removes the costliest-to-collect features first, while they add almost nothing, and answers the project's question: how much predictive value extra clinical information adds relative to the extra nursing work.

## 21. Metrics and release gates

### 21.1 Definitions

Let T3 = audited cases with final label L3 (and similarly T1, T2), and R(x) = the system recommendation.

| Metric | Formula |
|---|---|
| L3 recall | \|{T3 : R = L3}\| ÷ \|T3\| |
| L3 safe capture | \|{T3 : R ∈ {L3, REVIEW}}\| ÷ \|T3\| (reported, not gated) |
| L3 → L1 | \|{T3 : R = L1}\| ÷ \|T3\| |
| L1 precision error | \|{R = L1 and label ≥ L2}\| ÷ \|{R = L1}\| |
| L1 coverage | \|{R = L1}\| ÷ model-eligible cases |
| REVIEW rate | \|{R = REVIEW}\| ÷ model-eligible cases |
| Calibration | Logistic recalibration of outcome on logit(q): slope and intercept, for q2 and q3 |
| Completion (G5) | Σ present applicable required fields ÷ Σ applicable required fields, over in-scope assessments, before any filtering |
| Override capture (G3) | changes with an override event ÷ all identified changes (displayed recommendation vs signed decision vs PMS) |
| Nurse utilisation (G4) | booked clinical minutes ÷ available nurse appointment minutes, per practice and shift |
| Vet minutes (G1) | `R = 100 × Σ w_i · vetmin_i · [label_i = L1] ÷ N_eligible_routine`; relative reduction `(R_baseline − R_pilot) ÷ R_baseline` |

Proportions get Wilson 95% intervals (z = 1.959964). Rates and differences get cluster-bootstrap 95% intervals by practice (2,000 resamples, seed 20260101, percentile method). If baseline vet minutes are zero, only the absolute change is reported. G1 is compared against similar usual-care practices over the same period, adjusting for case mix, season and practice.

### 21.2 Reporting

Every evaluation reports: all metrics above, overall and by species, breed group, life stage, complaint group, practice and channel, with counts and intervals; the number of unresolved labels; review-only cases kept in the full cohort (so abstaining cannot inflate apparent safety); the absolute number of true L3 cases.

### 21.3 Release gates

Applied to the system (rules + model) on TEMPORAL_TEST and EXTERNAL_TEST separately; all must pass on both.

| Gate | Requirement |
|---|---|
| Evidence | \|T3\| ≥ 150 |
| L3 recall | ≥ 0.98 and Wilson lower bound ≥ 0.95 |
| L3 → L1 | ≤ 0.01 and Wilson upper bound ≤ 0.03 |
| L1 precision error | ≤ 0.10 |
| REVIEW rate | ≤ 0.20 |
| Calibration (q2 and q3) | slope in [0.8, 1.2]; \|intercept\| ≤ 0.2 |
| Benefit | L1 coverage ≥ M0 coverage + 0.05 on the same cases |
| Subgroups | each species, breed group and life stage with ≥ 30 true L3: recall ≥ 0.95; smaller subgroups listed as "under review" |
| Engineering | all CI tests pass (§26.3), including replay and parity |
| Prospective | before advisory mode: ≥ 8 weeks of shadow operation at ≥ 3 sites, gates re-checked on independently labelled shadow cases |

A failed gate blocks release. Gates are never relaxed to fit a result; changing a gate is a major ADR approved by the clinical governance lead.


---

# Part E — Service

## 22. API contracts

### 22.1 Common rules

- HTTPS only, JSON (`application/json; charset=utf-8`), UTF-8, RFC 3339 UTC timestamps.
- Authentication: OAuth 2.0 bearer tokens (Amazon Cognito) carrying `actor_id`, `actor_role` and `practice_ids`; every request is scoped to the practices in the token.
- Every mutating request carries `Idempotency-Key` (UUID). The same key with the same body returns the stored response; with a different body returns 409 `IDEMPOTENCY_CONFLICT`. Keys are kept 24 hours.
- Revision control: requests that act on an assessment carry `If-Match: "<revision>"`. A mismatch returns 409 `STALE_REVISION` with the current revision.
- Errors use RFC 9457 problem details: `{"type", "title", "status", "code", "detail", "assessment_id"?}`.

| Code | Status | Meaning |
|---|---|---|
| `VALIDATION_FAILED` | 422 | body fails schema; `errors[]` lists JSON pointers |
| `STALE_REVISION` | 409 | revision moved on; reload |
| `IDEMPOTENCY_CONFLICT` | 409 | key reused with different body |
| `NOT_AUTHORISED` | 403 | role or practice scope |
| `OVERRIDE_REASON_REQUIRED` | 422 | decision differs from recommendation without reason |
| `VET_REASSESSMENT_REQUIRED` | 422 | lowering an L3 without vet reassessment |
| `CAPACITY_UNAVAILABLE` | 200 with `route_status = not_routed` | route failed; recommendation unchanged |
| `MANUAL_MODE` | 200 with recommendation REVIEW | site or channel manual |

### 22.2 Endpoints

| Method and path | Purpose | Roles |
|---|---|---|
| `POST /events/provet` | Webhook intake (§14.2) | Provet signature |
| `POST /assessments` | Open an assessment for one animal | rvn, vet, call_handler |
| `GET /assessments/{id}` | Current state, revision, observations, latest recommendation | clinical roles |
| `POST /assessments/{id}/observations` | Add or correct observations (batch, ≤100); runs stage 1 red flags immediately | rvn, vet, call_handler, system |
| `POST /assessments/{id}/complete` | Completion event; sets cutoff | rvn, vet |
| `POST /assessments/{id}/recommendation` | Produce the recommendation for the current revision (idempotent per revision and bundle) | system, rvn, vet |
| `POST /assessments/{id}/decision` | Clinician decision and requested route | rvn (L1/L2 confirm within scope), vet |
| `POST /handovers/{id}/acknowledge` | Recipient acknowledges | vet, duty_lead |
| `POST /handovers/{id}/accept` | Recipient accepts responsibility | vet |
| `POST /assessments/{id}/audit` | Append an audit label | labeller, adjudicator |
| `GET /practices/{id}/queue` | Prioritised vet queue | vet, duty_lead |
| `POST /sites/{id}/mode` | Set `shadow`, `advisory`, `manual`, `rules_only` per channel | practice_manager (manual only), clinical_governance_lead |

### 22.3 Example: open and record

```json
POST /assessments
{
  "channel": "routine",
  "installation_id": "prov-uk-001",
  "practice_id": "prc_01HZX…",
  "consultation_ref": "provet:consultation:883201",
  "patient_ref": "provet:patient:551902",
  "encounter_started_at": "2026-12-20T09:02:11.000Z"
}
→ 201
{
  "assessment_id": "asm_01JFA…",
  "revision": 1,
  "status": "open",
  "prefilled": ["F01","F02","F03","F04","F05","F06","F11","F12","F13"],
  "missing_required": ["F20","F21","F25","F27","F28","F30","S01","S03","S04","S05","S06","S08","S09","S10","S11"],
  "alerts": []
}
```

```json
POST /assessments/asm_01JFA…/observations      If-Match: "1"
{
  "observations": [
    {"feature_id": "F20", "value": 39.8, "unit": "degC", "method": "rectal",
     "context": "in_clinic", "status": "present", "measured_at": "2026-12-20T09:06:40.000Z"},
    {"feature_id": "F28", "value": "pink", "status": "present", "measured_at": "2026-12-20T09:05:10.000Z"},
    {"feature_id": "S03", "value": "no", "status": "present", "measured_at": "2026-12-20T09:03:00.000Z"}
  ]
}
→ 200 {"revision": 1, "accepted": 3, "alerts": [], "missing_required": [ … ]}
```

If any observation fires a red flag, `alerts` contains `{"rule": "RF11", "level": "L3", "handover_id": "hnd_…"}` and the urgent handover has already been created.

### 22.4 Recommendation response

```json
{
  "recommendation_id": "rec_01JFB…",
  "assessment_id": "asm_01JFA…",
  "revision": 2,
  "snapshot_id": "snp_01JFB…",
  "snapshot_sha256": "…",
  "channel": "routine",
  "mode": "advisory",
  "level": "L2",
  "reason_codes": ["FL05", "MODEL_L1"],
  "probabilities": {"p1": 0.812345, "p2": 0.170001, "p3": 0.017654},
  "q2": 0.187655, "q3": 0.017654,
  "thresholds": {"t1": 0.80, "t3": 0.085, "t3_low": 0.030},
  "observations_used": [{"feature_id": "F20", "value": 39.8, "unit": "degC", "age_minutes": 6, "dev_high": 0.6}],
  "missing": [],
  "bundle_id": "rel_01JF…",
  "model_version": "routine-M2-B-LR-1.0.0",
  "clinical_reference_version": "0.1.0",
  "policy_version": "routine-policy-1.0.0",
  "created_at": "2026-12-20T09:10:02.511Z",
  "latency_ms": 41
}
```

When the model did not run, `probabilities`, `q2`, `q3` and `model_version` are `null` and `reason_codes` says why. The clinical panel shows the level, the action, the reasons in plain language, the observations used (with units and age) and the missing items; it does not show invented causal explanations of the model.

### 22.5 Decision request

```json
POST /assessments/asm_01JFA…/decision      If-Match: "2"
{
  "recommendation_id": "rec_01JFB…",
  "chosen_level": "L2",
  "override_reason": null,
  "requested_route": "vet_queue",
  "vet_reassessed": false
}
→ 200 {"decision_id": "dec_…", "route_status": "routed", "task_id": "hnd_…", "booking_changed": false}
```

### 22.6 Decision event (stored for every recommendation)

`request_id, assessment_id, revision, snapshot_id, snapshot_sha256, channel, mode, level, reason_codes, q2, q3, p1, p2, p3, thresholds, bundle_id, model_version, clinical_reference_version, policy_version, encoder_version, audit_pi, task_id, created_at, latency_ms`. Written in the same database transaction as the recommendation; published to the event store through a transactional outbox.

## 23. Architecture and deployment

### 23.1 Components

```mermaid
flowchart TD
  P[Provet Cloud] -->|webhooks| I[ingest-service]
  I --> Q[(SQS refresh queue)]
  Q --> W[ingest-worker: fetch, map, validate]
  W --> DB[(RDS PostgreSQL: assessments, observations, tasks)]
  U[Nurse/vet panel] --> API[assessment-api]
  O[Owner / call handler] --> API
  API --> DB
  API --> DR[decision-service: routine pool]
  API --> DO[decision-service: OOH pool]
  DR --> DB
  DO --> DB
  API --> H[handover-service]
  H -->|SMS/phone escalation| T[Duty telephone route]
  DB -->|outbox| ES[(S3 event store, Parquet)]
  ES --> MON[monitoring jobs]
  ES --> LAB[labelling app]
  LAB --> ES
  ES --> SF[Step Functions: snapshot → train → evaluate → gate]
  SF --> REG[SageMaker Model Registry + MLflow]
  REG -->|signed bundle| SSM[SSM parameter: active bundle per channel]
  SSM --> DR
  SSM --> DO
```

### 23.2 Deployment decisions

| Concern | Decision |
|---|---|
| Region | AWS eu-west-2 (London), subject to DPIA |
| Compute | ECS on Fargate; services: `ingest-service`, `ingest-worker`, `assessment-api`, `decision-routine`, `decision-ooh`, `handover-service`, `labelling-app`; each ≥2 tasks across 2 availability zones |
| Edge | API Gateway (HTTP API) + AWS WAF |
| Data | RDS PostgreSQL 16, Multi-AZ, encrypted (KMS); S3 buckets `raw` (90-day lifecycle), `curated` (pseudonymised), `snapshots` (versioned, Object Lock governance mode), `releases` |
| Pipelines | Step Functions orchestrating Glue (validation, joins), SageMaker Processing and Training jobs |
| Catalogue | Glue Data Catalog |
| Tracking | SageMaker managed MLflow; SageMaker Model Registry |
| Secrets | Secrets Manager (Provet client credentials); KMS keys per bucket class |
| Observability | CloudWatch metrics, logs and alarms; X-Ray tracing |
| Urgent path | Handover-service sends urgent notifications directly (SNS SMS + panel push); it does not depend on SQS or the decision service |

The model is loaded in-process by the decision service (no separate model endpoint), which keeps p95 latency low and lets rollback be a parameter change.

### 23.3 Latency and capacity budgets

| Path | Budget (server side) |
|---|---|
| `POST /observations` including red-flag evaluation | p95 ≤ 200 ms |
| `POST /recommendation` routine | p95 ≤ 500 ms |
| `POST /recommendation` OOH | p95 < 500 ms (goal G7) |
| Panel refresh end to end | p95 ≤ 2 s |
| Load test | 3× the peak hourly assessment rate of the pilot sites, 30 minutes, before each release |

### 23.4 Environments

`dev` (synthetic data only), `staging` (Provet sandbox, synthetic and replayed pseudonymised data), `prod`. Real patient data never enters `dev`.

## 24. Failure behaviour

| Failure | Behaviour |
|---|---|
| Decision service down or timeout (>2 s) | Panel shows the manual workflow and duty phone route; recommendation REVIEW (`RV06_TECHNICAL`); no score reused |
| Model load or signature failure | Service refuses to start that channel; channel switches to `rules_only` and alerts |
| Provet unreachable | Assessment continues with manual entry; imported fields show "not verified"; reconciliation later |
| Audit/event store write fails | Recommendations suspended for that channel (`manual`); decisions recorded locally and reconciled after recovery |
| Handover not acknowledged | Timer escalation (§8.3) via duty telephone route |
| OOH scoring timeout | Owner sees the L3 message (call now); duty team sees REVIEW |
| Repository bundle missing approval | Affected pathway in manual mode |

Each site and channel can be switched to `manual` independently, by the practice manager (manual only) or the clinical governance lead (any mode).

## 25. Monitoring and alerting

A monitoring job runs **hourly** over rolling 7-day windows (global, per practice, per channel), so any breach present in data is alerted within about 2 hours, inside the 24-hour goal (G7).

| Signal | Computation | Warn | Alert | Owner |
|---|---|---|---|---|
| Feature drift | PSI = Σ (a − e) · ln(a / e) over bins; numeric bins = TRAIN deciles; categorical bins = levels incl. `__missing__`; empty bins floored at 0.0001 | ≥ 0.10 | ≥ 0.25 | data steward |
| Prediction drift | PSI on q3 and on recommended level | ≥ 0.10 | ≥ 0.25 | ML engineer |
| Missingness | per feature, practice-week share non-`present` minus TRAIN share (≥50 assessments) | +5 pp | +10 pp | data steward |
| Completion (G5) | per practice-week | < 0.92 | < 0.90 | practice manager |
| Ingestion lag | now − latest `first_available_at` per installation | > 15 min | > 60 min | data engineer |
| Schema change | unknown field or enum in adapter output | — | any | data engineer |
| Override rate | weekly overrides ÷ decisions | outside pilot baseline ± 2 SD | > 0.30 or ± 3 SD | clinical governance lead |
| Confirmed under-triage | any audited true L3 recommended L1 | — | any (incident within 24 h) | clinical governance lead |
| Unacknowledged handovers | count past timer | ≥ 1 | ≥ 1 L3 | duty lead |
| Latency | p95 per endpoint | > 80% of budget | > budget | ML engineer |
| Nurse utilisation (G4) | projected per shift | > 0.80 | > 0.85 (new L1 bookings blocked) | practice manager |

Monitoring investigates data before retraining. A clinical incident can suspend a channel immediately. Retraining produces a new candidate that goes through §20–§21 in full.

## 26. Release, rollback and continuous integration

### 26.1 Release bundle

A bundle is the unit of deployment and rollback. It pins everything that can change behaviour:

```json
{
  "bundle_id": "rel_01JF…",
  "channel": "routine",
  "dataset_manifest_sha256": "…",
  "code_commit": "…",
  "container_image_digest": "sha256:…",
  "encoder_version": "triage-features 2.0.0",
  "feature_set": "M2", "representation": "B", "algorithm": "LR",
  "model_artifacts": [{"path": "q2.json", "sha256": "…"}, {"path": "q3.json", "sha256": "…"}],
  "calibration": {"q2": {"a": 0.0, "b": 1.0}, "q3": {"a": 0.0, "b": 1.0}},
  "thresholds": {"t1": 0.80, "t3": 0.085, "t3_low": 0.030},
  "ood_reference": "ood.json",
  "clinical_reference_version": "0.1.0",
  "clinical_reference_commit": "…",
  "label_policy_version": "1.0.0",
  "evaluation_report": "s3://…/eval.json",
  "approvals": [{"role": "clinical_governance_lead", "actor": "…", "at": "…"}],
  "manifest_sha256": "…",
  "signature": "base64(ECDSA_SHA_256 by KMS key alias/triage-release)"
}
```

Models are stored in a portable format (coefficients as JSON for LR; LightGBM text model for GBM), never pickled.

### 26.2 Release flow

1. Training pipeline produces a candidate and its evaluation report.
2. CI runs §26.3. Any failure stops promotion.
3. Clinical governance lead and ML lead approve in the registry.
4. Pipeline signs the manifest and writes it to `releases/`.
5. **Shadow:** set `/triage/{channel}/shadow_bundle`; the service scores silently alongside the active bundle.
6. **Advisory:** after §21.3 prospective gate, set `/triage/{channel}/active_bundle` for selected sites (site allow-list in the same parameter).
7. Verify with a replay of the 50 golden cases; record the verified release time (G6 measured from approval to this point; target ≤ 5 working days).

### 26.3 CI test suite (all MUST pass)

| Test | What it proves |
|---|---|
| Schema tests | adapter output, snapshots and API bodies match JSON Schemas |
| Golden vectors (§30) | standardisation, encoding and decision logic give the exact stated outputs |
| Cutoff/leakage | an observation entered after cutoff never appears in that snapshot |
| Training-serving parity | 1,000 replayed snapshots encode identically in the training pipeline and the service |
| Red-flag tests | each RF fires on its condition, before completion, with the model disabled |
| Permission tests | each role can and cannot do what §27.3 says |
| Replay | 200 stored decision events reproduce level, reasons and probabilities exactly |
| Determinism | retraining with the same inputs gives byte-identical model files |
| Failure drills | killing the decision service yields REVIEW and the manual workflow; bundle signature failure yields `rules_only` |
| Load | §23.3 budgets met |

### 26.4 Rollback

Rollback = set `/triage/{channel}/active_bundle` to the previous bundle id. Services poll the parameter every 30 seconds and hot-swap after verifying the signature. The operator then runs the golden replay. Target: start to verified recovery ≤ 15 minutes (G6). Rollback is drilled quarterly and after every release; times are recorded. A repository major version cannot be rolled back independently of the bundle that pins it.

## 27. Security, privacy and governance

### 27.1 Data protection

- Animal health data are not personal data in themselves, but veterinary records contain owner and staff information, and RCVS professional confidentiality covers both.
- Lawful basis is documented separately for care delivery, evaluation and model development. Legitimate interests may be considered for development only after a documented purpose, necessity and balancing assessment.
- The DPIA is approved before any real pilot data are processed.
- Data minimisation: owner names, contact details, addresses and financial data never leave the operational database. Analytic data carry HMAC-SHA-256 tokens (KMS key, rotated annually with re-tokenisation mapping kept in the operational zone). Pseudonymised data remain personal data under UK GDPR and are protected as such.
- No personal data in URLs or query strings.

### 27.2 Retention (SEED; confirmed by DPIA)

| Data | Retention |
|---|---|
| Raw PMS payloads (`raw` bucket) | 90 days |
| Operational assessments, decisions, handovers | 6 years (clinical record practice) |
| Pseudonymised training snapshots | life of any model trained on them + 2 years; reviewed annually |
| Monitoring aggregates | 6 years |
| Access logs | 2 years |

Corrections and withdrawals are tracked through dataset lineage; a new snapshot version excludes withdrawn records, and models trained on affected snapshots are flagged for review.

### 27.3 Access by role

| Role | Read | Write |
|---|---|---|
| rvn | own practice assessments | observations, complete, decision (confirm L1/L2 within delegation) |
| vet | own practice | everything rvn can, plus accept handovers, lower L3 with reassessment |
| call_handler | OOH assessments they opened | OOH observations, submit |
| duty_lead | duty service queue | acknowledge, escalate |
| practice_manager | aggregate reports, own practice | capacity configuration, set `manual` |
| clinical_governance_lead | all pseudonymised analytics, incidents | repository approvals, gates, any site mode, release approval |
| labeller / adjudicator | assigned snapshots (pseudonymised) | audit labels |
| data_steward | quality reports, quarantine | mappings |
| ml_engineer | pseudonymised data, registry | pipelines, bundles (not approvals) |
| privacy_lead, auditor | DPIA, access logs, decision history | none |

All access is logged. The audit log cannot be disabled or edited by the actors whose actions it records.

## 28. Roles and responsibilities

| Activity | Clinical governance lead | Local clinical lead | Practice manager | Data steward | Data engineer | ML engineer | Privacy lead |
|---|---|---|---|---|---|---|---|
| Red flags, floors, critical fields, intervals | **A/R** | C | I | I | I | I | — |
| Delegation, care plans, cover | C | **A/R** | C | — | — | — | — |
| Capacity configuration | I | C | **A/R** | — | — | — | — |
| Mappings and quarantine | I | — | — | **A/R** | C | I | — |
| Ingestion, adapters | — | — | — | C | **A/R** | I | — |
| Training, bundles, monitoring | C | — | — | C | C | **A/R** | — |
| Release approval | **A** | I | I | I | I | R | I |
| DPIA, retention, access | C | — | — | — | C | C | **A/R** |
| Incidents | **A/R** | R | I | C | C | R | C |

A = accountable, R = responsible, C = consulted, I = informed.

## 29. Rollout

| Phase | What is enabled | Entry criteria | Exit criteria |
|---|---|---|---|
| 0 Intake demonstration | Synthetic Provet-shaped data; before/after mapping; validation report | — | Field provenance shown; recoverable inconsistencies fixed; logging gaps listed |
| 1 Pilot preparation | Provet sandbox; workflow observation; baseline collection (π = 0.15) | DPIA approved; repository 0.1.0 signed | Field access confirmed; staff burden measured; label policy signed; kappa ≥ 0.60 |
| 2 Shadow | Rules + model hidden, prospective | Model passes §21.3 on retrospective test sets | ≥ 8 weeks, ≥ 3 sites; gates pass on shadow labels |
| 3 Advisory pilot | Visible recommendations, handovers, capacity checks | Clinical sign-off; rollback drill passed | Observed time effects; reliable audit; no unresolved serious incident |
| 4 Expansion | Practices in waves of ≤ 25; OOH as a separate pilot | Local readiness checklist per practice | Independent validation per channel |

During the shadow phase a clinician cannot override a recommendation they have not seen, so shadow disagreement is context only; the override baseline is set in the advisory pilot.


---

# Part F — Verification

## 30. Golden test vectors

These vectors are normative. Both implementations MUST reproduce every expected output exactly. They use repository 0.1.0 and, where a model is involved, the illustrative thresholds `t1 = 0.80`, `t3 = 0.085`, `t3_low = 0.030` (test fixtures only; real thresholds come from §19). Numeric results were computed for this document.

### 30.1 Derivations

| Id | Input | Expected output |
|---|---|---|
| GV01 | DOB 2019-03-15, cutoff 2026-12-20 | `age_months = 93` |
| GV02 | DOB 2026-01-31, cutoff 2026-02-28 | `age_months = 0` |
| GV03 | Labrador Retriever (size `large`, not brachycephalic), 93 months | `breed_group = dog_large`; `life_stage = mature_adult` |
| GV04 | Dog, temperature 39.8 °C rectal, in clinic | `temp_dev_low = 0.0`, `temp_dev_high = 0.6`, `temp_dev_missing = 0`; FL05 fires |
| GV05 | Dog, temperature 40.0 °C auricular | E01 status `unsupported_method`; `temp_dev_* = 0`, `temp_dev_missing = 1`; RF11 does not fire |
| GV06 | Cat, adult, heart rate 250 in clinic | `hr_dev_high = 30`; encoded (B) `hr_dev_high = 1.5`; RF12 does not fire (limit > 260) |
| GV07 | Dog, `panting = yes`, respiratory rate entered 120 | F22 status `not_assessed`, reason `panting`; E03 missing; if complaint cg05 → REVIEW with `RV03` |
| GV08 | Dog 30 months; weights 12.0 kg (200 d before cutoff), 12.4 (90 d), 11.8 (20 d), 12.6 (5 d); current 10.8 | 5-day reading excluded; baseline = median(12.0, 12.4, 11.8) = 12.0; change = −10.0%; `weight_loss_pct = 10.0`, `weight_gain_pct = 0.0`; encoded (B) loss = 1.0 |
| GV09 | Dog 10 months with weight history | E04 missing (age < 18 months) |
| GV10 | Dog, CMPS-SF 7 of 24 | `pain_ratio = 0.292`; `pain_above_intervention = yes`; FL01 fires |
| GV11 | Dog, CMPS-SF 5 of 20 (mobility not assessable) | `pain_ratio = 0.250`; `pain_above_intervention = yes` |
| GV12 | Cat, FGS action units ear 1, orbital 1, muzzle 0, whiskers 1, head not scored | 4 AUs scored; ratio = 3/8 = 0.375; `pain_above_intervention = no` (needs > 0.39) |
| GV13 | Cat, FGS with 3 AUs scored | F31 status `not_assessed`, reason `insufficient_action_units` |
| GV14 | Dog BCS 3.5 on 5-point scale; cat BCS 3 on 9-point scale | Dog `bcs_9 = 6`, `bcs_over = 1.0`; cat `bcs_under = 2.0` |
| GV15 | Any species, CRT 3.0 s | `crt_dev_high = 1.0`; RF13 fires → L3 |
| GV16 | Cat, male, `urination_change = straining` | RF08 fires → L3, model not run |

### 30.2 Encoding

| Id | Input | Expected output |
|---|---|---|
| GV17 | Feature set M1, representation B | Exactly 57 columns (§12.3) |
| GV18 | Same snapshot encoded by training pipeline and by service | Identical float64 arrays (bitwise) |

### 30.3 Decision logic

| Id | Calibrated q2, q3; other inputs | Expected level and reason codes |
|---|---|---|
| GV19 | 0.12, 0.01; no rules fire | `L1`, `[MODEL_L1]`; p1 = 0.88 |
| GV20 | 0.12, 0.01; `pain_above_intervention = yes` | `L2`, `[FL01, MODEL_L1]` |
| GV21 | 0.30, 0.05 | `REVIEW`, `[MODEL_UNCERTAIN]` |
| GV22 | 0.40, 0.09 | `L3`, `[MODEL_URGENT]` |
| GV23 | raw-calibrated 0.04, 0.06 | monotone fix q3 → 0.04; p1 = 0.96, p2 = 0.00, p3 = 0.04; `REVIEW`, `[MODEL_UNCERTAIN]` |
| GV24 | 0.12, 0.01; `nurse_concern = yes` | `REVIEW`, `[RV01, MODEL_L1]` |
| GV25 | 0.30, 0.02 | `L2`, `[MODEL_L2]` (p1 = 0.70 < 0.80) |
| GV26 | Dog 39.8 °C rectal (GV04), 0.187655, 0.017654 | `L2`, `[FL05, MODEL_L1]` (matches §22.4) |
| GV27 | Site in `manual` mode | `REVIEW`, `[RV07]`, model not run |
| GV28 | Decision service raises an exception at stage 5 | `REVIEW`, `[RV06_TECHNICAL]` |

### 30.4 Statistics and sampling

| Id | Input | Expected output |
|---|---|---|
| GV29 | PSI, expected bins (0.5, 0.5), actual (0.6, 0.4) | 0.0405 |
| GV30 | Wilson 95%, 49 of 50 | (0.8950, 0.9965) |
| GV31 | Wilson 95%, 140 of 142 | lower bound 0.9501 |
| GV32 | Wilson 95%, 1 of 150; 0 of 150 | upper bounds 0.0368; 0.0250 |
| GV33 | Rater 1 = [1,1,1,2,2,2,3,3,1,2], rater 2 = [1,1,2,2,2,3,3,3,1,1] | quadratic-weighted kappa 0.7619; linear-weighted 0.6512 |
| GV34 | Audit draw for `asm_01jfa7k3m9q2r8t5v6w4x0y1z2` | sha256 prefix `f89a840a`; u = 0.971108; not included at π = 0.10 or 0.25 |
| GV35 | Split fold for `pat_01jfa7k3m9q2r8t5v6w4x0y1z2` | sha256 prefix `f79dae64`; fold 3 (TRAIN) |

## 31. Acceptance scenarios

| Id | Given | When | Then |
|---|---|---|---|
| AT-01 | Same clinical values under different local codes or units at two practices | Ingested | Identical feature rows; different source provenance; missing stays missing |
| AT-02 | Owner reports worsening after booking a routine recheck | Report linked | RV08 floor; previous recommendation cannot be confirmed until reassessed |
| AT-03 | Phone history linked to an in-person visit | Snapshot built | Owner reports keep original time and source; no physical finding filled from the call |
| AT-04 | One consultation with two animals; the same webhook delivered twice | Ingested | One assessment per animal per revision; no duplicate handover |
| AT-05 | Collapse recorded before the assessment is complete | Observation saved | L3 handover created within the observation request; model not run |
| AT-06 | Nurse concern raised, or a critical field unavailable | Recommendation requested | REVIEW reason visible; no automatic nurse booking |
| AT-07 | L1 recommended; rota projected utilisation 0.90 | Route attempted | Recommendation stays L1; route L2 with `NO_NURSE_CAPACITY` logged |
| AT-08 | Vet overrides L3 to L2 without reassessment | Decision posted | 422 `VET_REASSESSMENT_REQUIRED` |
| AT-09 | Vet changes a route, later diagnosis arrives | Audit label appended | Original prediction, override and later evidence remain distinct records |
| AT-10 | OOH scoring times out | Owner submits | Owner sees "call now" message; duty team sees REVIEW; failed transfer visible |
| AT-11 | Any stored decision event | Replayed with its bundle | Same level, reasons and probabilities to 6 dp |
| AT-12 | 1,000 replayed snapshots | Encoded by both pipelines | Bitwise identical |
| AT-13 | M1-B encoder | Applied | 57 columns, names and order as Appendix A |
| AT-14 | Same dataset, image and seed | Model retrained | Byte-identical model files |
| AT-15 | New bundle fails a release gate | Promotion attempted | Promotion stops; active bundle unchanged |
| AT-16 | Active bundle faulty | Rollback executed | Previous bundle active and golden replay verified ≤ 15 minutes |
| AT-17 | Known distribution shift replayed into the event store | Monitoring runs | Alert raised within 2 hours |
| AT-18 | Audit storage write fails | Recommendation requested | Channel switches to manual; decisions recorded and reconciled later |

---

# Part G — Records

## 32. Decision log

| ADR | Decision | Rationale and evidence |
|---|---|---|
| ADR-01 | Target is the vet-adjudicated appropriate level at cutoff, not the historical route | Historical routes encode capacity and habit; outcomes for non-escalated cases are selectively observed (Lakkaraju et al.) |
| ADR-02 | Red-flag rules run before and independently of the model; model cannot lower a rule level | Urgent care must not depend on model availability; the model is advisory |
| ADR-03 | Ordinal target via two calibrated cumulative binary models | Preserves order; lets t3 be tuned for recall directly |
| ADR-04 | Penalised logistic regression as baseline; monotone-constrained GBM as candidate; M0 rules-only always compared | Simple, auditable baseline; ML retained only if it beats rules (§20.2) |
| ADR-05 | Reference-interval distance, split into low and high parts, instead of z-scores or signed deviation | Intervals are central 95% ranges, often non-Gaussian; both directions can be dangerous |
| ADR-06 | Partitioned intervals only when ≥120 reference animals (nonparametric) or stricter alternatives | ASVCP guidance on de novo reference intervals; avoids unsupported breed ranges |
| ADR-07 | No size-based heart-rate partitions in the seed | 24-hour ECG study found no heart-rate/weight correlation in healthy dogs |
| ADR-08 | Intervals keyed by measurement context; in-clinic only | White-coat effect on feline heart rate |
| ADR-09 | Auricular temperature not standardised; still used for RF11 | Clinically unacceptable rectal/auricular differences in dogs |
| ADR-10 | Pain scored with validated species-specific instruments; model uses each instrument's intervention level | CMPS-SF, CMPS-Feline and FGS have validated thresholds; cross-instrument ratios are not clinically equivalent |
| ADR-11 | BCS on the 9-point scale; 5-point converted | 9-point scale is the one validated against DEXA body fat |
| ADR-12 | Life stage per AAHA/AAFP guidelines | Recognised industry framework; dogs' stages scale with size |
| ADR-13 | Breed grouped (size × brachycephaly) for the model; top-40 breeds monitored, not modelled | Parameter count vs sample size (Riley et al.); breed mapping quality (Sánchez-Vizcaíno et al.) |
| ADR-14 | VeNom codes as the vocabulary for breed and presenting complaint | UK standard used by VetCompass, integrated in practice systems |
| ADR-15 | Explicit missingness statuses; missing indicators; no imputation of critical fields | Missingness is informative in routine records (Agniel et al.); prediction models should handle missingness the same way in development and deployment (Sperrin et al.; Sisk et al.) |
| ADR-16 | Red-flag cases excluded from model training and model-level evaluation | The model only sees non-red-flag cases in service; train on that population |
| ADR-17 | Sample size by Riley criteria; ≥150 true L3 per test set | Context-specific sample size; Wilson bound arithmetic in §17.4 |
| ADR-18 | Deterministic hash-based splits by practice, time and animal | Reproducibility; tests generalisation to new practices and later periods |
| ADR-19 | Weighted kappa (quadratic primary) with gate ≥ 0.60 | Ordinal labels (Cohen 1968) |
| ADR-20 | Platt calibration; no isotonic | Expected sample sizes |
| ADR-21 | One shared preprocessing library; portable model formats; signed bundles | Training-serving skew is a leading production failure (Breck et al.) |
| ADR-22 | Model loaded in-process; rollback by parameter switch | Latency budget and 15-minute rollback goal |
| ADR-23 | Hourly drift job, PSI thresholds 0.10/0.25 | Common industry thresholds; meets 24-hour alert goal with margin |
| ADR-24 | Reporting follows TRIPOD+AI | Current reporting standard for regression and ML prediction models |
| ADR-25 | Owner-facing OOH messages are fixed and never advise waiting | Access to emergency care (RCVS) |
| ADR-26 | Operate at MLOps level 1 with a human approval gate; do not adopt automatic continuous deployment of retrained models | Patient safety; departures and their justifications in §35 |
| ADR-27 | Monitor and gate by documentation quality of the animal's normal range (`breed_status`, resolution level) rather than individual breeds; build new reference ranges from the system's own healthy-visit data through panel approval | Crossbreeds and rare breeds otherwise invisible; ASVCP subject-based and de novo interval guidance; §36.1 |

## 33. Register of seed values and open decisions

Each item needs evidence or sign-off before it affects a real patient. Owner in brackets.

| # | Item | Current seed | Needed |
|---|---|---|---|
| 1 | L3 time definition | 60 minutes | Clinical panel [CGL] |
| 2 | Red-flag catalogue RF01–RF16 and numeric limits | §7.1 | Panel approval [CGL] |
| 3 | Floor rules FL01–FL05 | §7.3 | Panel approval [CGL] |
| 4 | L1-eligible complaint groups | 5 groups, §7.4 | Match to practice delegation protocols [local leads] |
| 5 | Critical fields per complaint | §7.5 | Panel approval; burden measurement [CGL, PM] |
| 6 | Reference intervals | textbook species-level, §11.2 | Approve or replace with local de novo intervals [CGL] |
| 7 | Juvenile HR/RR intervals | none | Panel decision [CGL] |
| 8 | Dog lifespans by size for senior threshold | 14/14/13/12/9/13 years | Panel or VetCompass-based evidence [CGL] |
| 9 | Brachycephalic breed lists | §11.6 | Panel approval [CGL] |
| 10 | Handover acknowledgement timers | 5/15/60 min | Site response policy [local leads] |
| 11 | Audit inclusion probabilities | §16.3 | Labelling capacity [CGL] |
| 12 | Threshold-selection targets | 0.98/0.995/0.005/0.10 | Panel and ML lead [CGL, ML] |
| 13 | Anticipated C-statistic for sample size | 0.80 | Baseline data [ML] |
| 14 | Retention periods | §27.2 | DPIA [privacy lead] |
| 15 | Provet field availability, timestamps, write-back | assumed | Sandbox confirmation [data engineering] |
| 16 | Nurse-first slot model and vet cover | assumed | Practice operations [PM] |
| 17 | OOH label definitions and L1 correspondence | §8.5 | Panel; separate data [CGL] |
| 18 | Monitoring thresholds | §25 | Review after 3 months of shadow [ML, CGL] |

## 34. References

Clinical and veterinary

1. RCVS. Day One Skills for veterinary nurses (small animal). https://www.rcvs.org.uk/about-us/what-we-do/accrediting-qualifications/accrediting-veterinary-nursing-qualifications/rcvs-day-one-competences-skills-and-professional-behaviours-for-veterinary-nurses/day-one-skills-for
2. RCVS. Using artificial intelligence in practice: advice for the profession. https://www.rcvs.org.uk/veterinary-professionals/conduct-and-guidance/resources-and-updates/using-artificial-intelligence-ai-in-practice-advice-for-the-profession
3. RCVS. Supporting guidance 18: Delegation to veterinary nurses. https://www.rcvs.org.uk/veterinary-professionals/conduct-and-guidance/supporting-guidance/18-delegation-to-veterinary-nurses
4. RCVS. Emergency and out-of-hours care. https://www.rcvs.org.uk/animal-owners/help-and-advice/emergency-and-out-of-hours-care
5. Ruys LJ et al. (2012) Evaluation of a veterinary triage list modified from a human five-point triage system in 485 dogs and cats. J Vet Emerg Crit Care 22(3):303–312. https://pubmed.ncbi.nlm.nih.gov/22702436/
6. Reid J et al. (2007) Development of the short-form Glasgow Composite Measure Pain Scale (CMPS-SF) and derivation of an analgesic intervention score. Animal Welfare 16:97–104. WSAVA form: https://wsava.org/wp-content/uploads/2020/01/Canine-CMPS-SF.pdf
7. Reid J et al. (2017) Definitive Glasgow acute pain scale for cats: validation and intervention level. Vet Rec 180(18):449. https://pubmed.ncbi.nlm.nih.gov/28130405
8. Evangelista MC et al. (2019) Facial expressions of pain in cats: the development and validation of a Feline Grimace Scale. Sci Rep 9:19128. https://pmc.ncbi.nlm.nih.gov/articles/PMC6911058
9. WSAVA acute pain scales for cats (summary of CMPS-Feline cut-off). https://wsava.org/wp-content/uploads/2021/02/Acute-Pain-Scales_Cats.pdf
10. Monteiro BP et al. (2022) 2022 WSAVA guidelines for the recognition, assessment and treatment of pain. J Small Anim Pract 64:177–254.
11. Friedrichs KR et al. (2012) ASVCP reference interval guidelines. Vet Clin Pathol 41(4):441–453. https://pubmed.ncbi.nlm.nih.gov/23240820/
12. MSD Veterinary Manual. Normal rectal temperature ranges; Resting heart rates; Resting respiratory rates. https://www.msdvetmanual.com/appendixes/reference-guides
13. Lamb AP et al. (2010) Correlation of heart rate to body weight in apparently normal dogs. J Vet Cardiol 12(2):107–110. https://pubmed.ncbi.nlm.nih.gov/20634163/
14. Abbott JA (2005) Heart rate and heart rate variability of healthy cats in home and hospital environments. J Feline Med Surg. https://pmc.ncbi.nlm.nih.gov/articles/PMC10832729
15. Comparison of auricular and rectal temperature measurement in normothermic, hypothermic and hyperthermic dogs (2014). Tierarztl Prax 42(1):13–19. https://pubmed.ncbi.nlm.nih.gov/24518943/
16. Aural vs rectal temperature in dogs presenting to an emergency room. https://pmc.ncbi.nlm.nih.gov/articles/PMC10387255
17. WSAVA body condition score charts (Laflamme 1997). https://vmc.vet.osu.edu/sites/default/files/documents/wsava-bcs-chart-dogs-cats.pdf ; MSD BCS scales: https://www.msdvetmanual.com/multimedia/table/body-condition-score-scales-for-dogs-and-cats
18. Creevy KE et al. (2019) 2019 AAHA Canine Life Stage Guidelines. JAAHA 55:267–290. https://www.aaha.org/resources/life-stage-canine-2019/canine-life-stage-definitions/
19. Quimby J et al. (2021) 2021 AAHA/AAFP Feline Life Stage Guidelines. JAAHA 57:51–72. https://www.aaha.org/aaha-guidelines/feline-life-stage/
20. AAHA Fluid Therapy Guidelines, dehydration assessment table. https://aaha.org/aaha-guidelines/fluid-therapy/quick-reference-fluid-tables/dehydration-assessment/
21. VeNom Coding Group / VetCompass. https://rvc.ac.uk/vetcompass/support
22. Sánchez-Vizcaíno F et al. (2017) Demographics of dogs, cats and rabbits attending veterinary practices in Great Britain. BMC Vet Res. https://doi.org/10.1186/s12917-017-1138-9

Methods, ML and MLOps

23. Riley RD et al. (2020) Calculating the sample size required for developing a clinical prediction model. BMJ 368:m441. https://doi.org/10.1136/bmj.m441
24. Collins GS et al. (2024) TRIPOD+AI statement. BMJ 385:e078378. https://doi.org/10.1136/bmj-2023-078378
25. Agniel D, Kohane IS, Weber GM (2018) Biases in electronic health record data due to processes within the healthcare system. BMJ 361:k1479. https://pmc.ncbi.nlm.nih.gov/articles/PMC5925441
26. Sperrin M et al. (2020) Missing data should be handled differently for prediction than for description or causal explanation. J Clin Epidemiol 125:183–187. https://doi.org/10.1016/j.jclinepi.2020.03.028
27. Sisk R et al. (2023) Imputation and missing indicators for handling missing data in the development and deployment of clinical prediction models. Stat Methods Med Res 32(8):1461–1477. https://arxiv.org/pdf/2206.12295
28. Davis SE et al. (2023) A framework for understanding label leakage in machine learning for health care. JAMIA. https://doi.org/10.1093/jamia/ocad178
29. Lakkaraju H et al. (2017) The selective labels problem. KDD. https://www.cs.cornell.edu/home/kleinber/kdd17-selective.pdf
30. Cohen J (1968) Weighted kappa. Psychological Bulletin 70(4):213–220.
31. Breck E et al. (2017) The ML Test Score: a rubric for ML production readiness and technical debt reduction. IEEE Big Data. https://research.google/pubs/the-ml-test-score-a-rubric-for-ml-production-readiness-and-technical-debt-reduction/
32. Breck E et al. (2019) Data validation for machine learning. MLSys.
33. Gebru T et al. (2021) Datasheets for datasets. CACM 64(12).

Platform and regulation

34. Provet Cloud REST API and webhooks. https://developers.provet.com/restapi/
35. CVS Group plc Annual Report 2024 (Provet rollout). https://www.cvsukltd.co.uk/globalassets/annual-report/cvs-group-plc-annual-report-and-financial-statements-2024.pdf
36. ICO. Guidance on AI and data protection. https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/artificial-intelligence/guidance-on-ai-and-data-protection/
37. RFC 2119 (requirement levels); RFC 3339 (timestamps); RFC 8785 (JSON canonicalisation); RFC 9457 (problem details).
38. Google Cloud. MLOps: Continuous delivery and automation pipelines in machine learning (maturity levels 0–2). https://docs.cloud.google.com/architecture/mlops-continuous-delivery-and-automation-pipelines-in-machine-learning

---

## 35. Position against standard MLOps practice

### 35.1 Where the design sits

Google's widely used maturity model has three levels: **level 0**, a manual process; **level 1**, an automated ML pipeline that supports continuous training; **level 2**, full CI/CD automation of the pipeline itself, including automatic deployment of newly trained models (reference 38).

This system is **level 1 with a human approval gate**. Data preparation, validation, training, evaluation, packaging and signing are automated and reproducible (§14–§21, §26). Promotion to patients is not automatic: a retrained model is a candidate until it passes the release gates and is approved by the clinical governance lead.

### 35.2 What follows standard practice

| Standard element | Where in this design |
|---|---|
| Versioned data with lineage | Snapshots and manifests (§15) |
| Automated data validation | Validation rules V001–V022, quarantine (§14.4) |
| Orchestrated, reproducible training pipeline | Step Functions + SageMaker; pinned environment (§18.4, §23) |
| Experiment tracking and model registry | Managed MLflow, Model Registry (§20.1, §23) |
| One feature transformation for training and serving | Shared `triage-features` library, parity test (§12.1, §26.3) |
| CI tests for data, model and infrastructure | §26.3 (aligned with the ML Test Score rubric) |
| Staged rollout with shadow deployment | §26.2, §29 |
| Monitoring for drift, data quality and latency | §25 |
| Versioned deployment units with fast rollback | Signed bundles, parameter switch (§26.1, §26.4) |

### 35.3 Deliberate departures and their justifications

| # | Area | Standard practice | This design | Justification |
|---|---|---|---|---|
| D1 | Continuous training and deployment | At level 1 and above, new data or drift triggers retraining, and at level 2 the validated model is deployed automatically | Retraining is automated but produces only a **candidate**. Activation needs the §21.3 gates, the prospective shadow check and clinical approval | A model that affects which animals see a vet must not reach patients unreviewed. Professional responsibility for clinical decisions stays with veterinary surgeons (RCVS guidance on AI). The cost is slower updates; the 5-working-day deployment goal (G6) bounds that cost |
| D2 | Source of labels | Ground truth arrives automatically from logs (clicks, purchases, recorded outcomes) | Labels come from blinded veterinary review, double rating, adjudication and recorded sampling probabilities (§16) | Historical routing reflects capacity and habit, not clinical need (ADR-01). Outcomes are observed selectively: escalated cases are better documented than nurse-managed ones (selective labels). Logged outcomes would teach the model past practice |
| D3 | Release criterion | Promote if the new model beats the current one on an accuracy metric, often confirmed by online A/B testing | Fixed safety gates: urgent-case recall with Wilson bounds, a minimum of 150 true L3 per test set, subgroup checks, calibration, and benefit over the rules-only baseline (§21.3). Shadow mode and phased pilots replace randomised live tests | Randomly assigning animals to a possibly worse triage model is not acceptable. Average accuracy can rise while urgent cases are missed; the gates measure the failure that matters. Statistical bounds stop small samples from looking safe |
| D4 | Business rules | Usually kept outside the ML system as application code | Red-flag, review and floor rules are versioned configuration, signed into the same bundle as the model, tested with golden vectors and evaluated together with the model; rules-only M0 is always a candidate the model must beat (§6.4, §13, §20.2) | Safety logic must work when the model is unavailable, be traceable to an approver and be testable. Co-versioning prevents a rule change and a model change from interacting untested. Treating rules as a baseline keeps ML accountable for added value |
| D5 | Serving | Model behind a separate managed endpoint | Model loaded inside the decision service (§23.2) | Keeps p95 latency below 500 ms (G7) and makes rollback a single parameter change within 15 minutes (G6). Small logistic or tree models do not need dedicated hardware |
| D6 | Feature store | Commonly recommended for shared, reusable features | Not used; one shared preprocessing library computes features from a single assessment snapshot (ADR-21) | All model inputs exist at prediction time in one assessment; there are no shared aggregates across entities to serve. A feature store would add cost and complexity without reducing skew risk further |
| D7 | Reproducibility | Results reproducible within a tolerance | Byte-identical retraining and exact replay of every decision (AT-11, AT-14) | Every recommendation must be reconstructable for clinical audit, incident review and data-protection requests (G8) |

Departures D2 and D3 also mean that **performance can only be measured with delay**: audited labels arrive weeks after a decision. Monitoring therefore relies on leading indicators that are available immediately (drift, missingness, override rates, rule behaviour) and treats confirmed under-triage as an incident rather than a metric to wait for (§25).

### 35.4 Conditions for moving further toward level 2

Automatic activation of retrained models MAY be considered only by a major ADR, and only if all of the following hold:

1. At least four consecutive retrained candidates passed every gate and were approved without changes.
2. The audited label stream supplies at least 150 new true L3 cases per evaluation window for each channel.
3. Retraining is limited to the same feature set, representation, algorithm, rules version and threshold procedure as the approved release (no structural change without review).
4. Automatic activation applies only to sites already in advisory mode, with shadow comparison running and automatic rollback if any monitoring alert in §25 reaches the alert level.

Until then, the human gate stays.

---

## 36. Potential issues and mitigations

This section lists problems that could stop the system working as intended, how each would be noticed early, and what to do about it. Mitigations are marked:

- **Adopt now**: no change to recommendations; can be built with v2.x.
- **Adopt after evidence**: changes model inputs or rules; needs a major ADR, a full replay and the §21.3 gates before activation.
- **Process**: organisational, not software.

### 36.1 Crossbreeds and breeds with weak or no norms

**The issue.** Two related problems:

1. **Crossbreeds are invisible in monitoring.** A 30 kg Labrador cross is encoded as `dog_large` alongside pedigree Labradors, so a performance gap specific to crossbreeds would never show in any report (§21.2, §25).
2. **Some animals have no trustworthy normal range.** Rare pedigrees, designer crosses and unknown-parentage animals fall back to species-level ranges (§11.2). For some breeds published norms are very wide or do not exist. A reading can then look "within range" only because the range is generic.

The underlying problem is the same in both cases: **how well documented this animal's normal range is**. The mitigation therefore monitors and handles documentation quality rather than individual breed names.

**M36.1-a — Record how specific each comparison was (adopt now).**

- Every derived deviation (E01–E03, E06) stores `reference_resolution_level` (1–6, the §11.2 level used, or `none`) and `reference_width_ratio` (interval width ÷ species-level width, 2 dp). Both go on the decision event (§22.6).
- `breeds.csv` gains `breed_type ∈ {pedigree, designer_cross, crossbreed, unknown}` and `atypical_physiology ∈ {yes, no}` (panel-maintained).
- A derived monitoring attribute `breed_status`:
  `pedigree_documented` (pedigree with ≥30 cases in TRAIN), `pedigree_rare` (pedigree with <30 cases), `designer_cross`, `crossbreed`, `unknown`.
- `breed_status` and `reference_resolution_level` are **monitoring and gating dimensions only**, never model inputs.
- §21.2 reports and §21.3 subgroup gates are extended to both dimensions: any group with ≥30 true L3 must have L3 recall ≥ 0.95. Smaller groups are reported with Wilson intervals and marked "under review". All `pedigree_rare` breeds are pooled into one group so that there are enough cases to see a gap.

**M36.1-b — Brachycephalic crosses (adopt now, panel-maintained).**
`breeds.csv` gains `brachycephalic_cross_approved` for designer crosses (for example a French Bulldog × Pug cross). Only crosses on this panel-approved list map to `dog_brachy`/`cat_brachy`. A cross with an unknown parent is never assumed brachycephalic.

**M36.1-c — The animal's own normal for vital signs (adopt after evidence).**
ASVCP guidance treats subject-based reference intervals as an alternative to population intervals when sample size is small or variation between individuals is high. This applies equally to pedigrees, crosses and rare breeds.

```text
eligible readings for measure m (temperature rectal, heart rate, respiratory rate not panting):
    in-clinic, same method, measured in the 24 months before cutoff,
    at visits that were: complaint group cg01, no active condition, no re-presentation within 30 days,
    and (if audited) labelled L1
if count(eligible) ≥ 3:
    personal_median = median(eligible)
    tol = {temperature: 0.5 °C, heart rate: 20 bpm, respiratory rate: 8 /min}      # SEED
    <m>_pers_low  = max(personal_median − tol − x, 0)
    <m>_pers_high = max(x − personal_median − tol, 0)
    <m>_pers_available = 1
else:
    <m>_pers_low = <m>_pers_high = 0; <m>_pers_available = 0
```

These are added as representation D (= B plus personal deviations) and compared with B in the §20 grid. They are adopted only if D passes the gates and beats B, with no loss on any `breed_status` group.

**M36.1-d — An uncertain normal is treated as unknown (adopt after evidence).**

- If a breed has `atypical_physiology = yes` and the only applicable interval is species level, the population deviation is set to missing with status reason `reference_not_representative`. A reading never counts as normal just because the range is generic.
- New floor rule **FL06**: if any critical vital sign for the complaint group (§7.5) has neither a usable population interval nor a personal baseline, minimum level is L2. L1 then needs at least one trustworthy definition of normal.

**M36.1-e — The system produces missing norms over time (adopt now; ranges activate only after approval).**
A monthly pipeline builds candidate reference intervals from the system's own healthy-visit data:

1. Reference animals: one reading per animal (the most recent), meeting the M36.1-c visit criteria.
2. Group by VeNom breed code, designer-cross code and crossbreed size class, by life stage where n allows.
3. When a group reaches **n ≥ 120** (the ASVCP minimum for nonparametric intervals), compute the 2.5th and 97.5th percentiles with 90% confidence intervals for each limit; remove outliers by Tukey's fences (1.5 × IQR) and record how many were removed.
4. Open a proposal (pull request) in the clinical reference repository with the data summary and datasheet. Nothing activates automatically.
5. Approved intervals become a minor repository version (new partition), are pinned in the next bundle and re-checked against §21.3.

Groups that never reach 120 stay on the fallback chain plus personal baselines. This turns reference ranges into learned, versioned artefacts with the same promotion controls as the model.

**Early signals.** Recall gap by `breed_status` or resolution level; rising share of predictions at level 6 with `atypical_physiology = yes`; overrides concentrated in crossbreeds.

**Owner:** clinical governance lead (lists, approvals); ML engineer (monitoring, pipeline); data steward (breed mapping).

### 36.2 Practices and staff not on board

| Id | Issue | Early signal | Mitigation | Type | Owner |
|---|---|---|---|---|---|
| P1 | Vets distrust the system, fear deskilling or liability, and ignore it | Low panel views; overrides above 30%; recommendations never opened | Recruit a clinical champion (vet + RVN) per wave; co-design the panel with pilot practices; show reasons, not only a level; the system is advisory and any clinician can override; state plainly that responsibility stays with the veterinary surgeon (RCVS AI guidance); share each practice's own monthly results | Process | Local clinical lead |
| P2 | Practice managers see no benefit | Practices decline the pilot or switch to manual | Show released and reused vet slots per practice (§21, G1); join by opt-in waves (§29); no practice is required to join | Process | Group clinical lead |
| P3 | Nurses see extra work without recognition | Completion below 90%; complaints; nurse overtime up | Prefill from Provet; ask only critical fields; measure entry time per visit; cap utilisation at 0.85 (§8.4); frame as fuller use of RVN Schedule 3 skills; include in CPD and career progression | Process + adopt now | Practice manager |
| P4 | Automation bias: staff accept recommendations without thinking | Override rate falls well below the pilot baseline; under-triage incidents in accepted L1 cases | Panel always shows the observations and missing items; periodic case reviews; alert when overrides are unusually low (§25, ±2 SD both directions); training on what the system cannot see | Adopt now | Clinical governance lead |
| P5 | Alert fatigue from REVIEW and red flags | REVIEW rate above 20%; red-flag precision low in audit | REVIEW-rate gate (§21.3); measure precision of each rule against audit labels; the panel retunes rules through the repository process (§13.3) | Adopt now | Clinical governance lead |
| P6 | Workarounds: fields skipped or values entered to get a desired level | Completion drops; implausible value patterns; many `not_documented` | Missing critical fields never give L1 (RV03); practice-level data-quality dashboard; investigate patterns at practice level, not as individual surveillance (see G4 below) | Adopt now | Data steward |
| P7 | Owners object to seeing a nurse instead of a vet | Complaints; owners asking to rebook | Owners can always ask for a vet; the nurse appointment is explained as part of the vet-led plan; pricing policy unchanged by the system; feedback captured | Process | Practice manager |
| P8 | Staff turnover erodes trained users | New-starter error rates; completion falls after staff changes | Short onboarding module built into the panel; role-based access only after training is recorded | Process | Practice manager |

### 36.3 Clinical and labelling issues

| Id | Issue | Early signal | Mitigation | Type | Owner |
|---|---|---|---|---|---|
| C1 | Too few labelled urgent cases to reach 150 per test set | Labelling backlog; projected date for 150 true L3 keeps moving | Paid labelling sessions with CPD credit; raise π for L3 and REVIEW (§16.3); pool more practices; extend shadow; keep rules-only (M0) until met | Process | Clinical governance lead |
| C2 | Reviewers disagree (kappa below 0.60) | Agreement report | Refine label policy with more worked examples; reviewer calibration sessions; adjudicate all L1/L3 disagreements | Process | Clinical governance lead |
| C3 | Clinical guidance changes (new pain scale, new delegation rules) | Panel notice; RCVS updates | Version label policy and repository; relabel a stratified sample under the new policy; retrain as a new candidate | Adopt now | Clinical governance lead |
| C4 | Feedback loop: the system changes which cases get follow-up, biasing future labels | Label rate by level drifts | Audit sampling with known probabilities and weighting (§16.3, §16.5); random baseline sampling continues | Adopt now | ML engineer |
| C5 | Model weaker for cats (often fewer cases, white-coat effect) | Species-level gate (§21.3) | Species gates already apply; species-specific thresholds may be introduced by ADR if one shared set fails cats | Adopt after evidence | ML engineer |
| C6 | Seasonal or event-driven shifts (heat waves, fireworks, outbreaks) | PSI alerts; complaint-group mix changes | Investigate before retraining; compare with the same season last year; no automatic retraining (§35) | Adopt now | Data steward |

### 36.4 Operational issues

| Id | Issue | Early signal | Mitigation | Type | Owner |
|---|---|---|---|---|---|
| O1 | Released vet slots are not reused, so no time is saved (G1 fails while L1 coverage looks good) | Released-but-unused slots in the operational report | Integrate slot release with online booking; adjust rotas after 4 weeks of data; report reused slots, not only released ones | Adopt now + process | Practice manager |
| O2 | Delegation scope and nurse competence vary by practice | L1 routes failing `DELEGATION_UNCONFIRMED` | Per-practice care plans and competence register (§8.4); per-site L1-eligible list as configuration | Adopt now | Local clinical lead |
| O3 | Provet or network outage | Ingestion lag alert | Manual workflow and duty phone route (§24); reconciliation afterwards | Adopt now | Data engineer |
| O4 | Urgent handovers not acknowledged out of hours | Unacknowledged handover alerts | Timers and escalation to the duty lead and phone (§8.3); weekly review of missed timers | Adopt now | Duty lead |

### 36.5 Technical issues

| Id | Issue | Early signal | Mitigation | Type | Owner |
|---|---|---|---|---|---|
| T1 | Provet does not expose a field, its timestamp, or write-back | Sandbox testing (§33 item 15) | PMS adapter abstraction (§14.1); approved template extensions; authenticated task for staff to confirm where write-back is missing; field marked unavailable rather than guessed | Adopt now | Data engineer |
| T2 | API rate limits or missed webhooks | Reconciliation finds gaps | 15-minute incremental and nightly full reconciliation (§14.2); back-off and retry | Adopt now | Data engineer |
| T3 | A local code or unit mapping is wrong, silently shifting features | Missingness or PSI alerts for one installation | Mapping changes reviewed by the data steward; per-installation monitoring; golden replay after each mapping change | Adopt now | Data steward |
| T4 | Cloud cost grows faster than benefit across 420 practices | Cost per assessment above budget | In-process models; pipelines run on demand; monthly cost-per-assessment report; review before each expansion wave | Process | ML engineer |
| T5 | Lock-in to AWS or Provet | — | Adapter interface; portable model formats (JSON, LightGBM text); infrastructure as code | Adopt now | ML engineer |

### 36.6 Governance and legal issues

| Id | Issue | Early signal | Mitigation | Type | Owner |
|---|---|---|---|---|---|
| G1 | Unclear liability if a recommended L1 case deteriorates | Incident; complaint | Recommendation is advisory; vet confirms every L1 plan (§8.4); professional indemnity insurers consulted before the pilot; incidents reviewed under §25 | Process | Clinical governance lead |
| G2 | Data-protection concerns about owner data | DPIA findings; subject requests | DPIA before pilot; pseudonymisation; retention (§27); no personal data in analytics outside the operational zone | Adopt now | Privacy lead |
| G3 | Clinical panel becomes a bottleneck for approvals | Proposals waiting more than 10 working days | Fixed fortnightly review slot; named deputies; patch-level changes need one approver (§13.3) | Process | Clinical governance lead |
| G4 | Staff see data use as performance surveillance | Union or staff concerns; drop in participation | Monitoring and dashboards report at practice level; individual-level data used only for safety incident review; this is stated in the staff notice and DPIA | Process | Privacy lead |

### 36.7 Additions to other sections when M36.1 is adopted

| Section | Change |
|---|---|
| §7.3 | Add FL06 (M36.1-d) |
| §11.2 | Add `reference_not_representative` handling (M36.1-d) |
| §12.2 | Add representation D (M36.1-c) |
| §13.1 | `breeds.csv` columns `breed_type`, `atypical_physiology`, `brachycephalic_cross_approved`; folder `reference_intervals/proposals/` |
| §21.2, §21.3 | Report and gate by `breed_status` and `reference_resolution_level` |
| §22.6 | Decision event adds `reference_resolution_level` and `reference_width_ratio` per deviation |
| §25 | Monitor share of predictions by resolution level, and recall by `breed_status` once labels arrive |
| §33 | Register items: personal-baseline tolerances; atypical-physiology list; brachycephalic-cross list |

---

# Appendix A — Ordered enumerations

Order matters: the first level is the encoding reference (§12.1). `__missing__` is appended where §12.1 says.

```yaml
species:              [dog, cat]
breed_group:          [dog_toy, dog_small, dog_medium, dog_large, dog_giant, dog_brachy, dog_unknown,
                       cat_domestic, cat_brachy, cat_other_pedigree, cat_unknown]
life_stage:           [juvenile, young_adult, mature_adult, senior]
sex:                  [female, male]
neuter_status:        [entire, neutered]
complaint_group:      [cg01_preventive_routine, cg02_post_procedure_recheck, cg03_weight_nutrition,
                       cg04_gastrointestinal, cg05_respiratory, cg06_urinary, cg07_skin_ear, cg08_ocular,
                       cg09_musculoskeletal_lameness, cg10_neurological, cg11_general_unwell,
                       cg12_wound_trauma, cg13_dental_oral, cg14_reproductive, cg15_behavioural,
                       cg16_other_unclassified]
onset_band:           [lt_24h, d1_3, d4_7, w1_4, gt_4w, not_new]
progression:          [unchanged, improving, worsening, fluctuating]
yes_no:               [no, yes]                       # recurrence, active_condition, current_medication,
                                                      # recent_procedure_14d, pain_above_intervention
appetite_change:      [unchanged, decreased, absent, increased]
drinking_change:      [unchanged, decreased, increased]
urination_change:     [unchanged, increased, decreased, straining, none_produced]
defaecation_change:   [unchanged, reduced_or_absent, straining, other_change]
activity_change:      [unchanged, decreased, increased]
behaviour_change:     [unchanged, changed]
mobility:             [normal, reduced, non_ambulatory]
demeanour:            [bar, qar, dull, distressed]
hydration:            [euhydrated, mild, moderate, severe]
respiratory_effort:   [normal, increased, laboured]
mucous_membrane_colour: [pink, pale, white, cyanotic, injected, icteric, grey]
pulse_quality:        [normal, weak_thready, bounding, absent]
consciousness:        [a, v, p, u]
pain_scale_id:        [cmps_sf, cmps_feline, fgs]
vomiting:             [absent, single, repeated]
diarrhoea:            [absent, present, present_with_blood]
coughing:             [absent, present]
observation_status:   [present, unknown_to_informant, not_asked, not_assessed, unsafe_to_assess,
                       not_applicable, unsupported_method, invalid, stale, not_documented]
level:                [L1, L2, REVIEW, L3]             # severity order
mode:                 [shadow, advisory, manual, rules_only]
override_reason:      [clinical_judgement_more_urgent, clinical_judgement_less_urgent,
                       information_not_in_system, owner_preference, capacity,
                       system_error_suspected, other]
```

Note: `progression` lists `unchanged` first so the reference level is the neutral state; this order governs encoding, while forms may display options in any order.

**M1-B column names, in order (57):**
`breed_group=dog_small, …=dog_medium, …=dog_large, …=dog_giant, …=dog_brachy, …=dog_unknown, …=cat_domestic, …=cat_brachy, …=cat_other_pedigree, …=cat_unknown` (10) ·
`life_stage=young_adult, =mature_adult, =senior, =__missing__` (4) ·
`sex=male, sex=__missing__` (2) ·
`weight_loss_pct, weight_gain_pct, weight_change_missing` (3) ·
`complaint_group=cg02 … cg16` (15) ·
`temp_dev_low, temp_dev_high, temp_dev_missing` (3) ·
`hr_dev_low, hr_dev_high, hr_dev_missing` (3) ·
`rr_dev_low, rr_dev_high, rr_dev_missing` (3) ·
`mobility=reduced, =non_ambulatory, =__missing__` (3) ·
`demeanour=qar, =dull, =distressed, =__missing__` (4) ·
`hydration=mild, =moderate, =severe, =__missing__` (4) ·
`respiratory_effort=increased, =laboured, =__missing__` (3).

(Order follows §12.1 rule 2: F02, F03, F04, F06→E04, F07, F20→E01, F21→E02, F22→E03, F24, F25, F26, F27.)

# Appendix B — Core tables (PostgreSQL 16)

```sql
CREATE TABLE assessment (
  assessment_id        text PRIMARY KEY,                 -- asm_…
  channel              text NOT NULL CHECK (channel IN ('routine','ooh')),
  installation_id      text NOT NULL,
  practice_id          text NOT NULL,
  patient_ref          text,                             -- null for unverified OOH
  consultation_ref     text,
  linked_encounter_id  text,
  status               text NOT NULL,                    -- §8.1
  current_revision     int  NOT NULL DEFAULT 1,
  encounter_started_at timestamptz NOT NULL,
  created_at           timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE observation (
  observation_id        text PRIMARY KEY,
  assessment_id         text NOT NULL REFERENCES assessment,
  revision              int  NOT NULL,
  feature_id            text NOT NULL,
  value_text            text,
  value_num             double precision,
  raw_value             text,
  raw_unit              text,
  status                text NOT NULL,
  status_reason         text,
  source                text NOT NULL,
  reporter_role         text NOT NULL,
  method                text,
  context               text,
  measured_at           timestamptz NOT NULL,
  first_available_at    timestamptz NOT NULL,
  source_record_ref     text,
  source_record_version text,
  UNIQUE (assessment_id, feature_id, source, source_record_ref, source_record_version, measured_at)
);

CREATE TABLE snapshot (
  snapshot_id     text PRIMARY KEY,
  assessment_id   text NOT NULL REFERENCES assessment,
  revision        int  NOT NULL,
  cutoff_at       timestamptz NOT NULL,
  content         jsonb NOT NULL,
  content_sha256  text NOT NULL,
  repo_version    text NOT NULL,
  UNIQUE (assessment_id, revision)
);

CREATE TABLE recommendation (
  recommendation_id text PRIMARY KEY,
  snapshot_id       text NOT NULL REFERENCES snapshot,
  bundle_id         text NOT NULL,
  level             text NOT NULL CHECK (level IN ('L1','L2','REVIEW','L3')),
  reason_codes      text[] NOT NULL,
  q2 double precision, q3 double precision,
  p1 double precision, p2 double precision, p3 double precision,
  mode              text NOT NULL,
  audit_pi          double precision NOT NULL,
  status            text NOT NULL DEFAULT 'current',   -- current | superseded
  created_at        timestamptz NOT NULL,
  latency_ms        int NOT NULL,
  UNIQUE (snapshot_id, bundle_id)
);

CREATE TABLE decision (
  decision_id       text PRIMARY KEY,
  recommendation_id text NOT NULL REFERENCES recommendation,
  chosen_level      text NOT NULL,
  override_reason   text,
  override_text     text CHECK (char_length(override_text) <= 500),
  vet_reassessed    boolean NOT NULL DEFAULT false,
  actor_id          text NOT NULL,
  actor_role        text NOT NULL,
  route             text NOT NULL,
  route_status      text NOT NULL,
  route_reason      text,
  created_at        timestamptz NOT NULL
);

CREATE TABLE handover (
  handover_id      text PRIMARY KEY,
  assessment_id    text NOT NULL REFERENCES assessment,
  level            text NOT NULL,
  state            text NOT NULL,                       -- §8.3
  sending_team     text NOT NULL,
  receiving_team   text NOT NULL,
  responsible_actor text NOT NULL,
  created_at       timestamptz NOT NULL,
  ack_due_at       timestamptz NOT NULL,
  acknowledged_at  timestamptz,
  accepted_at      timestamptz
);

CREATE TABLE audit_label (
  label_id            text PRIMARY KEY,
  assessment_id       text NOT NULL REFERENCES assessment,
  revision            int  NOT NULL,
  pass                text NOT NULL CHECK (pass IN ('pass1','adjudication')),
  label               text NOT NULL CHECK (label IN ('L1','L2','L3','insufficient_evidence','unresolved')),
  reviewer_id         text NOT NULL,
  label_policy_version text NOT NULL,
  reason_code         text,
  evidence_refs       text[],
  created_at          timestamptz NOT NULL
);

CREATE TABLE outbox (
  event_id    text PRIMARY KEY,
  event_type  text NOT NULL,
  payload     jsonb NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now(),
  published_at timestamptz
);
```

*End of document.*
