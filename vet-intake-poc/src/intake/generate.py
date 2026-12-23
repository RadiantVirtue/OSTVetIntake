"""Synthetic Provet-shaped payloads and ground truth (design doc §5).

Writes, per practice, `patients.jsonl`, `consultations.jsonl` and `events.jsonl` under
`data/raw/<P>/`, the underlying truth to `data/ground_truth/truth_visits.parquet`, and every
deliberately injected defect to `data/ground_truth/injections.csv`.

The distributions only exist to exercise the pipeline; they are not estimates of real practice data.
"""
from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd

from . import dialects as D
from .common import SEED, Paths, age_months, load_practices
from .reference import load_reference

VITAL_CODES = ["TEMP", "HR", "RR", "CRT"]
CATEGORICAL = ["MOBILITY", "DEMEANOUR", "HYDRATION", "RESP_EFFORT", "ONSET", "PROGRESSION", "APPETITE", "ACTIVITY"]
HISTORY = ["ONSET", "PROGRESSION", "APPETITE", "ACTIVITY"]
ENUM_P = {   # (values, probabilities): synthetic assumptions
    "MOBILITY": (["normal", "reduced", "non_ambulatory"], [0.85, 0.12, 0.03]),
    "DEMEANOUR": (["bar", "qar", "dull", "distressed"], [0.50, 0.35, 0.12, 0.03]),
    "HYDRATION": (["euhydrated", "mild", "moderate", "severe"], [0.85, 0.10, 0.04, 0.01]),
    "RESP_EFFORT": (["normal", "increased", "laboured"], [0.90, 0.08, 0.02]),
    "ONSET": (["lt_24h", "d1_3", "d4_7", "w1_4", "gt_4w", "not_new"], [0.20, 0.25, 0.20, 0.15, 0.10, 0.10]),
    "PROGRESSION": (["unchanged", "improving", "worsening", "fluctuating"], [0.30, 0.20, 0.40, 0.10]),
    "APPETITE": (["unchanged", "decreased", "absent", "increased"], [0.50, 0.30, 0.15, 0.05]),
    "ACTIVITY": (["unchanged", "decreased", "increased"], [0.50, 0.45, 0.05]),
}
INVALID_ENUM_STRINGS = ["bright-ish", "n/a??", "ok", "xx", "BAR/QAR", "see notes"]
OUT_OF_RANGE = {   # canonical-unit ranges guaranteed to violate V004-V007
    "TEMP": [(20.0, 29.0), (45.0, 50.0)], "HR": [(2, 15), (450, 600)],
    "RR": [(1, 3), (220, 300)], "CRT": [(11.0, 30.0)],
}
LAB = "VB-D-LAB"
PLANTED_START = pd.Timestamp("2026-05-03T09:02:11Z")
PLANTED_END = pd.Timestamp("2026-05-03T09:14:40Z")


def _ts(t: pd.Timestamp) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------------ value rendering
def render(item: dict) -> str | None:
    v, unit, code = item["_v"], item.get("_ru", item.get("unit")), item["code"]
    if v is None:
        return None
    if code == "WEIGHT":
        return {"kg": f"{v:.2f}", "g": str(int(round(v * 1000))), "lb": f"{v * 2.2046226218:.2f}"}[unit or "kg"]
    if code == "TEMP":
        return f"{v * 9 / 5 + 32:.1f}" if unit == "F" else f"{v:.1f}"
    if code in ("HR", "RR"):
        return str(int(round(v)))
    if code == "CRT":
        return f"{v:.1f}"
    return str(v)


class Generator:
    def __init__(self, paths: Paths, patients_per_practice: int | None = None, consultations_per_practice: int | None = None):
        self.paths = paths
        self.cfg = load_practices(paths)
        run = self.cfg["run"]
        self.n_pat = patients_per_practice or run["patients_per_practice"]
        self.n_con = consultations_per_practice or run["consultations_per_practice"]
        self.defects = self.cfg["defects"]
        self.window_start = pd.Timestamp(run["window"]["start"], tz="UTC")
        self.n_days = (pd.Timestamp(run["window"]["end"], tz="UTC") - self.window_start).days + 1
        self.ref = load_reference(paths.clinical_reference)
        self.breeds = self.ref.breeds
        self.rng = np.random.default_rng(SEED)
        self.injections: list[dict] = []
        self.seed_interval = {
            (r["measure"], r["species"]): (r["lower"], r["upper"])
            for r in self.ref.intervals if r["partition"]["level"] == "species"
        }
        self.groups = D.GROUPS
        self.venom_by_group: dict[str, list[str]] = {}
        for code, _t, g, *_ in D.COMPLAINTS:
            self.venom_by_group.setdefault(g, []).append(code)
        # ---- breed pools
        b = self.breeds
        self.dog_named = [c for c in b.index if b.loc[c, "species"] == "dog" and b.loc[c, "breed_type"] == "pedigree"]
        w = np.array([3.0 if c == LAB else 1.0 for c in self.dog_named])   # Labradors common, so the demo partition has volume
        self.dog_named_p = w / w.sum()
        self.cat_pedigree = [c for c in b.index if b.loc[c, "species"] == "cat" and b.loc[c, "breed_type"] == "pedigree"]

    # ---------------------------------------------------------------- injection log
    def log(self, practice, record_ref, field, defect, original, injected, patient_ref=""):
        self.injections.append(dict(
            injection_id=f"inj_{len(self.injections) + 1:06d}", practice_id=practice, record_ref=record_ref,
            patient_ref=patient_ref, field=field, defect_type=defect, original_value=original, injected_value=injected,
            phase="designed", defect_class=""))

    # ---------------------------------------------------------------- patients
    def _breed_for(self, species: str) -> str:
        r = self.rng.random()
        if species == "dog":
            if r < 0.25:
                return "VB-D-XBR"
            if r < 0.28:
                return "VB-D-UNK"
            return str(self.rng.choice(self.dog_named, p=self.dog_named_p))
        if r < 0.85:
            return "VB-C-DSH" if self.rng.random() < 0.7 else "VB-C-DLH"
        if r < 0.95:
            return str(self.rng.choice(self.cat_pedigree))
        return "VB-C-UNK"

    def _adult_weight(self, species: str, code: str) -> float:
        exp = self.breeds.loc[code, "expected_adult_weight_kg"]
        if math.isnan(exp):
            return float(self.rng.uniform(5, 40)) if species == "dog" else 4.2
        return max(float(exp * self.rng.normal(1, 0.1)), float(exp) * 0.5)

    def make_patients(self, practice: str) -> list[dict]:
        pats = []
        for k in range(1, self.n_pat + 1):
            sp = "dog" if self.rng.random() < 0.6 else "cat"
            code = self._breed_for(sp)
            pats.append(dict(
                practice=practice, pid=f"{practice}-PAT-{k:04d}", species=sp, breed=code,
                sex="male" if self.rng.random() < 0.5 else "female", neutered=bool(self.rng.random() < 0.7),
                age_first=int(self.rng.integers(3, 181 if sp == "dog" else 201)),
                adult_w=self._adult_weight(sp, code), planted=False, loss=0.0, dob_days=int(self.rng.integers(0, 28)),
                version=int(self.rng.choice([1, 2, 3], p=[0.5, 0.3, 0.2]))))
        p0 = pats[0]   # planted E1 case: identical underlying truth at every practice
        p0.update(species="dog", breed=LAB, sex="male", neutered=True, adult_w=29.40, planted=True,
                  dob="2019-03-15", age_first=0, dob_days=0)
        return pats

    # ---------------------------------------------------------------- schedule
    def _counts(self, n_pat: int, n_total: int):
        counts = np.ones(n_pat, int)
        multi = self.rng.choice(n_pat, size=int(round(0.3 * n_pat)), replace=False)
        counts[multi] = self.rng.integers(3, 6, size=len(multi))
        is_multi = np.zeros(n_pat, bool)
        is_multi[multi] = True
        singles = np.flatnonzero(~is_multi)
        while counts.sum() < n_total:
            counts[self.rng.choice(singles)] += 1
        while counts.sum() > n_total:
            cand = np.flatnonzero(counts > np.where(is_multi, 3, 1))
            counts[self.rng.choice(cand)] -= 1
        return counts

    def _visit_time(self, day: int):
        start = self.window_start + pd.Timedelta(days=int(day), hours=int(self.rng.integers(8, 18)),
                                                 minutes=int(self.rng.integers(0, 60)), seconds=int(self.rng.integers(0, 60)))
        return start, start + pd.Timedelta(seconds=int(self.rng.integers(8 * 60, 30 * 60)))

    def make_schedule(self, practice: str, pats: list[dict]):
        others = pats[1:]
        counts = self._counts(len(others), self.n_con - 1)
        cons = [dict(practice=practice, patients=[pats[0]["pid"]], start=PLANTED_START, end=PLANTED_END, planted=True)]
        for p, c in zip(others, counts):
            days = self.rng.choice(self.n_days, size=int(c), replace=False)
            for d in days:
                s, e = self._visit_time(d)
                cons.append(dict(practice=practice, patients=[p["pid"]], start=s, end=e, planted=False))
        # two animals in one consultation: a second patient joins a random non-planted consultation
        n_two = int(math.floor(self.defects["two_animals_rate"] * self.n_con + 0.5))
        eligible = [i for i, c in enumerate(cons) if not c["planted"]]
        for i in self.rng.choice(eligible, size=n_two, replace=False):
            first = cons[i]["patients"][0]
            second = str(self.rng.choice([p["pid"] for p in others if p["pid"] != first]))
            cons[i]["patients"].append(second)
            self.log(practice, "", "patient_ids", "two_animals_one_consult", first, f"{first}+{second}", second)
            cons[i]["_inj_idx"] = len(self.injections) - 1
        cons.sort(key=lambda c: (c["start"], c["patients"][0]))
        for k, c in enumerate(cons, 1):
            c["cid"] = f"{practice}-CON-{k:04d}"
            if "_inj_idx" in c:
                self.injections[c.pop("_inj_idx")]["record_ref"] = c["cid"]
        return cons

    # ---------------------------------------------------------------- truth
    def _vital(self, measure: str, species: str, code: str) -> float:
        lo, hi = self.seed_interval[(measure, species)]
        plaus = self.ref.plausibility[measure]
        x = self.rng.normal((lo + hi) / 2, (hi - lo) / 4)
        if self.rng.random() < 0.10:                       # deliberately abnormal: shift by 1-2 interval widths
            sign = 1 if self.rng.random() < 0.5 else -1
            mag = self.rng.uniform(1, 2) * (hi - lo)
            for sgn in (sign, -sign):                      # flip direction if the shift leaves the plausible range
                if plaus["lower"] <= x + sgn * mag <= plaus["upper"]:
                    x = x + sgn * mag
                    break
        x = min(max(x, plaus["lower"] + (0.5 if code == "CRT" else 1)), plaus["upper"] - 1)
        if code == "TEMP":
            return round(x, 1)
        if code == "CRT":
            return round(x * 2) / 2
        return float(int(round(x)))

    def _enum(self, code: str) -> str:
        vals, p = ENUM_P[code]
        return str(self.rng.choice(vals, p=p))

    def truth_for(self, pat: dict, visit: dict, age_m: int, loss_factor: float) -> dict:
        sp = pat["species"]
        if pat["planted"]:
            return dict(weight_kg=29.40, TEMP=39.5, HR=120.0, RR=24.0, CRT=1.5, MOBILITY="normal", DEMEANOUR="qar",
                        HYDRATION="mild", RESP_EFFORT="normal", ONSET="d1_3", PROGRESSION="worsening",
                        APPETITE="decreased", ACTIVITY="decreased", venom="VPC-VD", group="cg04_gastrointestinal",
                        pain=("cmps_sf", 3, 24), bcs9=6)
        growth = min(1.0, 0.25 + 0.75 * age_m / 12)
        t = dict(weight_kg=round(pat["adult_w"] * growth * loss_factor * self.rng.normal(1, 0.02), 2))
        for code, measure in (("TEMP", "temperature_c"), ("HR", "heart_rate_bpm"), ("RR", "respiratory_rate_per_min"), ("CRT", "capillary_refill_s")):
            t[code] = self._vital(measure, sp, code)
        for code in CATEGORICAL:
            t[code] = self._enum(code)
        g = self.groups[0] if self.rng.random() < 0.40 else str(self.rng.choice(self.groups[1:]))
        t["group"] = g
        t["venom"] = str(self.rng.choice(self.venom_by_group[g]))
        t["pain"] = None
        if self.rng.random() < 0.30:
            if sp == "dog":
                reduced = self.rng.random() < 0.10
                mx = 20 if reduced else 24
                t["pain"] = ("cmps_sf", int(min(self.rng.poisson(3), mx)), mx)
            elif self.rng.random() < 0.70:
                n_au = int(self.rng.choice([5, 4, 3], p=[0.90, 0.07, 0.03]))
                score = int(self.rng.choice([0, 1, 2], size=n_au, p=[0.6, 0.3, 0.1]).sum())
                t["pain"] = ("fgs", score, 2 * n_au)
            else:
                t["pain"] = ("cmps_feline", int(min(self.rng.poisson(2), 20)), 20)
        t["bcs9"] = int(self.rng.choice(range(1, 10), p=[0.01, 0.04, 0.05, 0.20, 0.35, 0.20, 0.10, 0.04, 0.01])) \
            if self.rng.random() < 0.60 else None
        t["has_crt"] = bool(self.rng.random() < 0.50)
        return t

    # ---------------------------------------------------------------- items
    def build_items(self, practice: str, pat: dict, visit: dict, tr: dict) -> list[dict]:
        g = self.cfg["practices"][practice]["generator"]
        planted = pat["planted"]
        start, end = visit["start"], visit["end"]
        dur = (end - start).total_seconds()
        items: list[dict] = []

        def add(code, v, **kw):
            items.append(dict(code=code, _v=v, patient_id=pat["pid"], _planted=planted, **kw))

        # weight
        unit = "kg"
        if "weight_unit_share" in g:
            ws = g["weight_unit_share"]
            unit = str(self.rng.choice(list(ws), p=list(ws.values())))
            if planted:
                unit = "g"
        add("WEIGHT", tr["weight_kg"], unit=unit, _ru=unit)
        # temperature
        t_unit = "C"
        if "temp_f_share" in g and (self.rng.random() < g["temp_f_share"] or planted):
            t_unit = "F"
        method = "rectal"
        if "auricular_share" in g and (self.rng.random() < g["auricular_share"] or planted):
            method = "auricular"
        add("TEMP", tr["TEMP"], unit=t_unit, _ru=t_unit, method=method)
        add("HR", tr["HR"], method="auscultation")
        if planted or self.rng.random() < g.get("item_share", {}).get("RR", 1.0):
            add("RR", tr["RR"], method="count")
        if planted or tr.get("has_crt"):
            add("CRT", tr["CRT"])
        for code in ("MOBILITY", "DEMEANOUR", "HYDRATION", "RESP_EFFORT"):
            if code in g.get("blank_items", []):
                continue
            add(code, tr[code])
        if tr["pain"]:
            sc, val, mx = tr["pain"]
            add("PAIN", str(val), scale=sc, max=str(mx))
        if tr["bcs9"] is not None or planted:
            b9 = tr["bcs9"]
            if g.get("bcs_scale") == "5":
                s5 = (b9 + 1) / 2
                add("BCS", f"{s5:g}", scale="5")
            else:
                add("BCS", str(b9), scale="9")
        if tr["group"] != self.groups[0]:       # history questions are not asked for cg01 (spec §10.5)
            for code in HISTORY:
                add(code, tr[code])
        # timing
        for i, it in enumerate(items):
            if planted:
                m = start + pd.Timedelta(seconds=60 + 30 * i)
                e = m + pd.Timedelta(seconds=20)
            else:
                lo, hi = (5, 60) if it["code"] in HISTORY else (30, max(dur - 15, 31))
                m = start + pd.Timedelta(seconds=float(self.rng.uniform(lo, hi)))
                m = m.floor("s")
                e = min(m + pd.Timedelta(seconds=int(self.rng.integers(1, 11))), end - pd.Timedelta(seconds=1))
                e = max(e, m)
            it["measured_at"], it["entered_at"] = m, e
            it["_k"] = i
        # genuine missing: asked / examined but no value (2%)
        for it in items:
            if not it["_planted"] and it["code"] != "WEIGHT" and self.rng.random() < 0.02:
                it["_v"] = None
                it["status"] = "not_asked" if it["code"] in HISTORY else "not_assessed"
        return items

    # ---------------------------------------------------------------- run
    def run(self):
        paths = self.paths
        paths.ensure("raw", "ground_truth")
        practices = list(self.cfg["practices"])
        P: dict[str, dict] = {}
        for p in practices:
            pats = self.make_patients(p)
            cons = self.make_schedule(p, pats)
            P[p] = dict(pats=pats, cons=cons, by_id={x["pid"]: x for x in pats})

        # patient timelines, DOB, weight-loss patients
        for p, d in P.items():
            visits: dict[str, list] = {x["pid"]: [] for x in d["pats"]}
            for c in d["cons"]:
                for pid in c["patients"]:
                    visits[pid].append(c)
            d["visits"] = visits
            multi = [x for x in d["pats"] if not x["planted"] and len(visits[x["pid"]]) >= 3]
            n_loss = int(math.floor(0.05 * self.n_pat + 0.5))
            for i in self.rng.choice(len(multi), size=min(n_loss, len(multi)), replace=False):
                multi[i]["loss"] = float(self.rng.uniform(0.08, 0.15))
            for x in d["pats"]:
                first = min(c["start"] for c in visits[x["pid"]])
                x["first"], x["last"] = first, max(c["start"] for c in visits[x["pid"]])
                if not x["planted"]:
                    dob = (pd.Timestamp(first.date()) - pd.DateOffset(months=x["age_first"]) - pd.Timedelta(days=x["dob_days"]))
                    x["dob"] = dob.strftime("%Y-%m-%d")
                x["updated_at"] = first - pd.Timedelta(days=float(self.rng.uniform(1, 30)))

        # ---- visit truth + items
        truth_rows = []
        for p, d in P.items():
            for c in d["cons"]:
                c["items"], c["truth"] = [], {}
                for n_pat, pid in enumerate(c["patients"]):
                    pat = d["by_id"][pid]
                    age_m = age_months(pd.Timestamp(pat["dob"]).date(), c["start"].date())
                    lf = 1.0
                    if pat["loss"]:
                        frac = (c["start"] - (pat["last"] - pd.Timedelta(days=182))).total_seconds() / (182 * 86400)
                        lf = 1 - pat["loss"] * min(max(frac, 0.0), 1.0)
                    tr = self.truth_for(pat, c, age_m, lf)
                    if n_pat:                       # one consultation has one reason: the second animal shares it
                        first = c["truth"][c["patients"][0]]
                        tr["group"], tr["venom"] = first["group"], first["venom"]
                    c["truth"][pid] = tr
                    c["items"] += self.build_items(p, pat, c, tr)
                    pain = tr["pain"]
                    truth_rows.append(dict(
                        practice_id=p, consultation_id=c["cid"], patient_id=pid, planted=pat["planted"], started_at=c["start"],
                        completed_at=c["end"], species=pat["species"], breed_code=pat["breed"], sex=pat["sex"],
                        neutered=pat["neutered"], dob=pat["dob"], age_months=age_m, complaint_group=tr["group"],
                        venom_code=tr["venom"], weight_kg=tr["weight_kg"], temperature_c=tr["TEMP"], heart_rate_bpm=tr["HR"],
                        respiratory_rate_per_min=tr["RR"], capillary_refill_s=tr["CRT"], mobility=tr["MOBILITY"],
                        demeanour=tr["DEMEANOUR"], hydration=tr["HYDRATION"], respiratory_effort=tr["RESP_EFFORT"],
                        pain_scale=pain[0] if pain else None, pain_score=pain[1] if pain else None,
                        pain_max=pain[2] if pain else None, bcs_9=tr.get("bcs9")))

        self._inject_patients(P)
        self._inject_items(P)
        self._write(P)
        truth = pd.DataFrame(truth_rows)
        truth.to_parquet(paths.ground_truth / "truth_visits.parquet", index=False)
        inj = pd.DataFrame(self.injections, columns=[
            "injection_id", "practice_id", "record_ref", "patient_ref", "field", "defect_type", "original_value", "injected_value",
            "phase", "defect_class"])
        inj.to_csv(paths.ground_truth / "injections.csv", index=False)
        return inj

    # ---------------------------------------------------------------- injections
    def _inject_patients(self, P):
        d = self.defects
        pool = [(p, x) for p, dd in P.items() for x in dd["pats"] if not x["planted"]]
        n = int(math.floor(d["future_dob_rate"] * len(pool) + 0.5))
        for i in self.rng.choice(len(pool), size=n, replace=False):
            p, x = pool[i]
            new = (pd.Timestamp("2026-07-02") + pd.Timedelta(days=int(self.rng.integers(1, 365)))).strftime("%Y-%m-%d")
            self.log(p, x["pid"], "date_of_birth", "future_dob", x["dob"], new)
            x["dob_raw"] = new
        p3 = [x for x in P["P3"]["pats"] if not x["planted"]]
        n = int(math.floor(d["unmapped_breed_rate"] * len(P["P3"]["pats"]) + 0.5))
        for i in self.rng.choice(len(p3), size=n, replace=False):
            x = p3[i]
            new = str(self.rng.choice(D.UNMAPPED_BREED_STRINGS))
            self.log("P3", x["pid"], "breed", "unmapped_breed", D.breed_strings("P3", x["breed"])[0], new)
            x["breed_raw"] = new

    def _inject_items(self, P):
        d = self.defects
        allitems = [(p, c, it) for p, dd in P.items() for c in dd["cons"] for it in c["items"]]
        valued = lambda it: it["_v"] is not None and not it["_planted"]   # noqa: E731

        # out_of_range: 1% of vital signs
        pool = [(p, c, it) for p, c, it in allitems if it["code"] in VITAL_CODES and valued(it)]
        n = int(math.floor(d["out_of_range_rate"] * len(pool) + 0.5))
        for i in self.rng.choice(len(pool), size=n, replace=False):
            p, c, it = pool[i]
            lo, hi = OUT_OF_RANGE[it["code"]][int(self.rng.integers(len(OUT_OF_RANGE[it["code"]])))]
            new = float(self.rng.uniform(lo, hi))
            new = round(new, 1) if it["code"] in ("TEMP", "CRT") else float(int(round(new)))
            before = render(it)
            it["_v"] = new
            self.log(p, c["cid"], it["code"], "out_of_range", before, render(it), it["patient_id"])
        # unit_missing: 2% of P2 weights
        pool = [(p, c, it) for p, c, it in allitems if p == "P2" and it["code"] == "WEIGHT" and valued(it)]
        n = int(math.floor(d["unit_missing_rate"] * len(pool) + 0.5))
        for i in self.rng.choice(len(pool), size=n, replace=False):
            p, c, it = pool[i]
            self.log(p, c["cid"], "WEIGHT", "unit_missing", f"{render(it)} {it['unit']}", f"{render(it)} <missing>", it["patient_id"])
            it["unit"] = None
        # invalid_enum: 1% of categorical fields at P3 and P4
        for p in ("P3", "P4"):
            pool = [(pp, c, it) for pp, c, it in allitems if pp == p and it["code"] in CATEGORICAL and valued(it)]
            n = int(math.floor(d["invalid_enum_rate"] * len(pool) + 0.5))
            for i in self.rng.choice(len(pool), size=n, replace=False):
                _, c, it = pool[i]
                new = str(self.rng.choice(INVALID_ENUM_STRINGS))
                self.log(p, c["cid"], it["code"], "invalid_enum", it["_v"], new, it["patient_id"])
                it["_v"] = new
        # post_cutoff_entry: 5% of items (P5: 20%) entered 10-90 min after the completion event
        for p in P:
            rate = self.cfg["practices"][p]["generator"].get("post_cutoff_rate", d["post_cutoff_rate"])
            pool = [(pp, c, it) for pp, c, it in allitems if pp == p and valued(it)]
            n = int(math.floor(rate * len(pool) + 0.5))
            for i in self.rng.choice(len(pool), size=n, replace=False):
                _, c, it = pool[i]
                late = c["end"] + pd.Timedelta(minutes=float(self.rng.uniform(10, 90)))
                it["entered_at"] = late.floor("s")
                self.log(p, c["cid"], it["code"], "post_cutoff_entry", _ts(c["end"]), _ts(it["entered_at"]), it["patient_id"])
        # planted E1 case at P5: hydration entered after the cutoff (demonstrates leakage control in Table 2)
        c = next(x for x in P["P5"]["cons"] if x["planted"])
        for it in c["items"]:
            if it["code"] == "HYDRATION":
                it["entered_at"] = c["end"] + pd.Timedelta(minutes=25)
                self.log("P5", c["cid"], "HYDRATION", "post_cutoff_entry", _ts(c["end"]), _ts(it["entered_at"]), it["patient_id"])

    # ---------------------------------------------------------------- write
    def _write(self, P):
        for p, dd in P.items():
            out = self.paths.raw / p
            out.mkdir(parents=True, exist_ok=True)
            sp = D.SPECIES_STRINGS[p]
            sx = D.SEX_STRINGS[p]
            events, patients_out, cons_out = [], [], []
            n_evt = 0

            def evt(resource, rid, ver, sent):
                nonlocal n_evt
                n_evt += 1
                events.append(dict(event_id=f"evt-{p[1]}-{n_evt:05d}", resource=resource, resource_id=rid,
                                   resource_version=ver, sent_at=_ts(sent)))

            for x in dd["pats"]:
                strings = D.breed_strings(p, x["breed"])
                breed = x.get("breed_raw") or (strings[0] if x["planted"] and p == "P3" else str(self.rng.choice(strings)))
                if x["planted"] and p == "P3":
                    breed = "Labrador Retriver"
                patients_out.append(dict(
                    id=x["pid"], species=sp[x["species"]], breed=breed, sex=sx[x["sex"]], neutered=x["neutered"],
                    date_of_birth=x.get("dob_raw") or x["dob"], updated_at=_ts(x["updated_at"].floor("s")), version=x["version"]))
                for k in range(1, x["version"] + 1):
                    evt("patient", x["pid"], k, x["updated_at"].floor("s") - pd.Timedelta(days=float(self.rng.uniform(1, 3)) * (x["version"] - k)))
            for c in dd["cons"]:
                ver = int(self.rng.choice([1, 2, 3], p=[0.5, 0.3, 0.2]))
                tr0 = c["truth"][c["patients"][0]]
                reason = D.reason_string(p, tr0["venom"])
                items = []
                for it in c["items"]:
                    rec = dict(patient_id=it["patient_id"], code=it["code"], value=render(it))
                    for k in ("unit", "method", "scale", "max", "status"):
                        if it.get(k) is not None:
                            rec[k] = it[k]
                    rec["measured_at"], rec["entered_at"] = _ts(it["measured_at"]), _ts(it["entered_at"])
                    items.append(rec)
                cons_out.append(dict(id=c["cid"], patient_ids=c["patients"], reason_code=reason, started_at=_ts(c["start"]),
                                     completed_at=_ts(c["end"]), clinical_items=items, version=ver))
                last_seen = max(it["entered_at"] for it in c["items"])
                t = c["end"] + pd.Timedelta(seconds=5)
                for k in range(1, ver + 1):
                    if k == ver:
                        t = max(t, last_seen + pd.Timedelta(seconds=5))
                    evt("consultation", c["cid"], k, t)
                    t = t + pd.Timedelta(minutes=float(self.rng.uniform(1, 30)))
            # duplicate webhook deliveries
            rate = self.cfg["practices"][p]["generator"].get("duplicate_event_rate", self.defects["duplicate_event_rate"])
            n_dup = int(math.floor(rate * len(events) + 0.5))
            dup_idx = sorted(int(i) for i in self.rng.choice(len(events), size=n_dup, replace=False))
            for i in dup_idx:
                self.log(p, events[i]["event_id"], "event_id", "duplicate_event", "delivered once", "delivered twice")
            events = events + [dict(events[i]) for i in dup_idx]
            for name, rows in (("patients", patients_out), ("consultations", cons_out), ("events", events)):
                with open(out / f"{name}.jsonl", "w", encoding="utf-8") as fh:
                    for r in rows:
                        fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def generate(paths: Paths | None = None, **kw) -> pd.DataFrame:
    return Generator(paths or Paths(), **kw).run()


# ------------------------------------------------------------------------ held-out defects (feedback doc §2)
# These live here, and only here, so that no validator or detector module can read the holdout config.
HOLDOUT_FILE = "holdout_defects.yaml"
INJECTION_COLUMNS = ["injection_id", "practice_id", "record_ref", "patient_ref", "field", "defect_type", "original_value",
                     "injected_value", "phase", "defect_class"]


def holdout_config_info(paths: Paths) -> dict:
    """Provenance of the holdout config: content hash and the last commit that touched it (if committed)."""
    import hashlib
    import subprocess

    f = paths.config / HOLDOUT_FILE
    sha = hashlib.sha256(f.read_bytes()).hexdigest()
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%H", "--", str(f)], cwd=f.parent, capture_output=True, text=True)
        commit = out.stdout.strip() or None
    except Exception:
        commit = None
    from .common import load_yaml
    cfg = load_yaml(f)
    return {"file": f"config/{HOLDOUT_FILE}", "sha256": sha, "last_commit": commit or "uncommitted",
            "seed": cfg["seed"], "replication_seed": cfg["replication_seed"]}


def _nsel(rate: float, n: int) -> int:
    return int(math.floor(rate * n + 0.5))


def inject_holdout(paths: Paths, seed: int | None = None) -> pd.DataFrame:
    """Rewrite data/raw with the H1-H7 defects (a different seed from the main run) and log them as phase=holdout."""
    from .common import load_yaml

    cfg = load_yaml(paths.config / HOLDOUT_FILE)
    rng = np.random.default_rng(seed or cfg["seed"])
    cl = cfg["classes"]
    practices = list(load_practices(paths)["practices"])
    plaus = load_reference(paths.clinical_reference).plausibility
    designed = pd.read_csv(paths.ground_truth / "injections.csv", dtype=str, keep_default_na=False)
    bad_keys = {(r.record_ref, r.patient_ref, r.field) for r in designed.itertuples()}
    truth = pd.read_parquet(paths.ground_truth / "truth_visits.parquet")
    dog_kg = truth[(truth.species == "dog") & ~truth.planted]["weight_kg"].to_numpy()
    cat_names = {D.SPECIES_STRINGS[p]["cat"].lower() for p in practices}

    cons: dict[str, list[dict]] = {}
    species: dict[str, str] = {}
    for p in practices:
        with open(paths.raw / p / "consultations.jsonl", encoding="utf-8") as fh:
            cons[p] = [json.loads(line) for line in fh]
        with open(paths.raw / p / "patients.jsonl", encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                species[r["id"]] = "cat" if r["species"].lower() in cat_names else "dog"

    items = []   # (practice, consultation, item)
    for p in practices:
        for c in cons[p]:
            for it in c["clinical_items"]:
                items.append((p, c, it))
    used: set = set()
    log: list[dict] = []

    def key(c, it, code=None):
        return (c["id"], it["patient_id"], code or it["code"])

    def free(c, it):
        return (not it["patient_id"].endswith("-PAT-0001") and key(c, it) not in bad_keys and key(c, it) not in used
                and it.get("value") is not None)

    def rec(p, c, pid, field, cls, dtype, orig, new):
        log.append(dict(practice_id=p, record_ref=c["id"], patient_ref=pid, field=field, defect_type=dtype, original_value=orig,
                        injected_value=new, phase="holdout", defect_class=cls))

    def pick(pool, rate):
        n = _nsel(rate, len(pool))
        return [pool[i] for i in rng.choice(len(pool), size=n, replace=False)] if n else []

    def unit_of(it):
        return it.get("unit") or ""

    # snapshot of original values so copy-forward cannot chain through earlier modifications
    orig = {(c["id"], it["patient_id"], it["code"]): dict(it) for _, c, it in items}

    # H1 lb recorded as kg
    for p, c, it in pick([(p, c, it) for p, c, it in items if it["code"] == "WEIGHT" and unit_of(it) == "kg" and free(c, it)], cl["H1"]["rate"]):
        o = it["value"]
        it["value"] = f"{float(o) * cl['H1']['factor']:.2f}"
        used.add(key(c, it)); rec(p, c, it["patient_id"], "WEIGHT", "H1", "weight_lb_as_kg", f"{o} kg", f"{it['value']} kg")
    # H2 digit transposition in temperature
    def swapped(v):
        d = [i for i, ch in enumerate(v) if ch.isdigit()]
        i, j = d[-2], d[-1]
        if v[i] == v[j]:
            return None
        l = list(v); l[i], l[j] = l[j], l[i]
        return "".join(l)
    for p, c, it in pick([(p, c, it) for p, c, it in items if it["code"] == "TEMP" and free(c, it) and swapped(it["value"])], cl["H2"]["rate"]):
        o = it["value"]; it["value"] = swapped(o)
        used.add(key(c, it)); rec(p, c, it["patient_id"], "TEMP", "H2", "temp_digit_swap", f"{o} {unit_of(it)}", f"{it['value']} {unit_of(it)}")
    # H3 HR and RR swapped (both values stay inside their own bounds)
    pairs = {}
    for p, c, it in items:
        if it["code"] in ("HR", "RR") and free(c, it):
            pairs.setdefault((p, c["id"], it["patient_id"]), {})[it["code"]] = (c, it)
    hb, rb = plaus["heart_rate_bpm"], plaus["respiratory_rate_per_min"]
    pool = [(k, v) for k, v in pairs.items() if len(v) == 2
            and hb["lower"] <= float(v["RR"][1]["value"]) <= hb["upper"] and rb["lower"] <= float(v["HR"][1]["value"]) <= rb["upper"]
            and float(v["HR"][1]["value"]) != float(v["RR"][1]["value"])]
    for (p, cid, pid), v in pick(pool, cl["H3"]["rate"]):
        (c, hr), (_, rr) = v["HR"], v["RR"]
        a, b = hr["value"], rr["value"]
        hr["value"], rr["value"] = b, a
        used.update([key(c, hr), key(c, rr)]); rec(p, c, pid, "HR,RR", "H3", "hr_rr_swapped", f"HR {a} RR {b}", f"HR {b} RR {a}")
    # H4 thermometer offset at one practice for the configured ISO weeks
    h4 = cl["H4"]
    for p, c, it in items:
        if p != h4["practice"] or it["code"] != "TEMP" or not free(c, it):
            continue
        iso = pd.Timestamp(it["measured_at"]).isocalendar()
        if iso.year == h4["iso_year"] and iso.week in h4["iso_weeks"]:
            o = float(it["value"]); add = h4["offset_c"] * (9 / 5 if unit_of(it) == "F" else 1)
            it["value"] = f"{o + add:.1f}"
            used.add(key(c, it)); rec(p, c, it["patient_id"], "TEMP", "H4", "thermometer_offset",
                                      f"{o:.1f} {unit_of(it)}", f"{it['value']} {unit_of(it)}")
            log[-1]["injected_value"] += f" (ISO {iso.year}-W{iso.week:02d})"
    # H5 wrong-patient weight: a random dog's weight written on a cat record
    for p, c, it in pick([(p, c, it) for p, c, it in items if it["code"] == "WEIGHT" and species.get(it["patient_id"]) == "cat" and free(c, it)], cl["H5"]["rate"]):
        o = it["value"]
        it["value"] = render(dict(code="WEIGHT", _v=float(rng.choice(dog_kg)), _ru=it.get("unit") or "kg"))
        used.add(key(c, it)); rec(p, c, it["patient_id"], "WEIGHT", "H5", "wrong_patient_weight", f"{o} {unit_of(it)}", f"{it['value']} {unit_of(it)}")
    # H6 copy-forward: this visit's TEMP/HR/RR equal the previous visit's exactly
    pool = []
    for p in practices:
        by_pat: dict[str, list] = {}
        for c in sorted(cons[p], key=lambda c: c["started_at"]):
            for pid in c["patient_ids"]:
                by_pat.setdefault(pid, []).append(c)
        for pid, lst in by_pat.items():
            if pid.endswith("-PAT-0001"):
                continue
            for prev, cur in zip(lst, lst[1:]):
                cur_items = {it["code"]: it for it in cur["clinical_items"] if it["patient_id"] == pid}
                ok = True
                for code in ("TEMP", "HR", "RR"):
                    pv = orig.get((prev["id"], pid, code))
                    if pv is None or pv.get("value") is None or code not in cur_items or not free(cur, cur_items[code]) \
                            or key(prev, pv) in bad_keys or key(prev, pv) in used:
                        ok = False
                        break
                if ok:
                    pool.append((p, prev, cur, pid, cur_items))
    for p, prev, cur, pid, cur_items in pick(pool, cl["H6"]["rate"]):
        before = []
        for code in ("TEMP", "HR", "RR"):
            it, pv = cur_items[code], orig[(prev["id"], pid, code)]
            before.append(f"{code} {it['value']}")
            it["value"] = pv["value"]
            for k in ("unit", "method"):
                if pv.get(k) is not None:
                    it[k] = pv[k]
                else:
                    it.pop(k, None)
            used.add(key(cur, it))
        rec(p, cur, pid, "TEMP,HR,RR", "H6", "copy_forward", "; ".join(before), f"copied from {prev['id']}")
    # H7 near-boundary implausible temperatures (42.5-45.5 C)
    for p, c, it in pick([(p, c, it) for p, c, it in items if it["code"] == "TEMP" and free(c, it)], cl["H7"]["rate"]):
        o = it["value"]
        t = round(float(rng.uniform(cl["H7"]["low_c"], cl["H7"]["high_c"])), 1)
        it["value"] = render(dict(code="TEMP", _v=t, _ru=it.get("unit") or "C"))
        used.add(key(c, it)); rec(p, c, it["patient_id"], "TEMP", "H7", "near_boundary_temp", f"{o} {unit_of(it)}", f"{it['value']} {unit_of(it)} ({t:.1f} C)")

    for p in practices:
        with open(paths.raw / p / "consultations.jsonl", "w", encoding="utf-8") as fh:
            for c in cons[p]:
                fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    out = pd.DataFrame(log, columns=INJECTION_COLUMNS[1:])
    out.insert(0, "injection_id", [f"hld_{i + 1:06d}" for i in range(len(out))])
    old = pd.read_csv(paths.ground_truth / "injections.csv", dtype=str, keep_default_na=False)
    pd.concat([old, out], ignore_index=True).to_csv(paths.ground_truth / "injections.csv", index=False)
    return out


def main():
    inj = generate()
    print("injections:", inj.groupby("defect_type").size().to_dict())


if __name__ == "__main__":
    main()
