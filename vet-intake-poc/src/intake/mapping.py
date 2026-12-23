"""Local -> canonical codes and units (design doc §6.2, reference spec §14.3).

No fuzzy matching: a value that is not in the practice's local map is reported in the mapping
queue and left unusable, never guessed ("never guess" rule). Unit conversions follow §4.

`apply_maps=False` runs the same logic on the data *as received*: only values that are already
canonical are usable. The report uses it to measure what mapping recovers (Figure 2).
"""
from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from .common import Dictionary, Paths, det_id, fmt_num, load_dictionary, load_practices, round_half_up
from .observations import OBSERVATION_COLUMNS, SOURCE_BY_DICT_SOURCE, SOURCE_SUPPLIED
from .reference import Reference, load_reference

LB_TO_KG = 0.45359237
CANONICAL_UNITS = {"weight": {"kg"}, "temperature": {"C"}}
SEX_MAP = {"m": "male", "f": "female", "male": "male", "female": "female"}


def norm(s: str) -> str:
    return s.strip().casefold()


def load_local_maps(config_dir: Path) -> dict[str, dict[str, dict[str, str]]]:
    maps: dict[str, dict[str, dict[str, str]]] = {}
    for pdir in sorted((Path(config_dir) / "local_maps").iterdir()):
        maps[pdir.name] = {}
        for kind in ("species", "breeds", "reasons", "units"):
            table: dict[str, str] = {}
            with open(pdir / f"{kind}.csv", encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    k = norm(r["local_value"])
                    if k in table and table[k] != r["canonical_code"]:
                        raise ValueError(f"{pdir.name}/{kind}.csv: '{r['local_value']}' maps to two codes")
                    table[k] = r["canonical_code"]
            maps[pdir.name][kind] = table
    return maps


@dataclass
class MapContext:
    dictionary: Dictionary
    ref: Reference
    maps: dict
    practices: dict       # practices.yaml `practices:` block

    @classmethod
    def load(cls, paths: Paths, ref: Reference | None = None) -> "MapContext":
        return cls(load_dictionary(paths), ref or load_reference(paths.clinical_reference),
                   load_local_maps(paths.config), load_practices(paths)["practices"])


def _num(raw: str):
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _resolve_unit(ctx: MapContext, practice: str, kind: str, raw_unit, apply_maps: bool):
    """Return (canonical unit or None, resolution) per reference spec §14.3."""
    blank = raw_unit is None or str(raw_unit).strip() == ""
    if apply_maps:
        if not blank:
            canon = ctx.maps[practice]["units"].get(norm(raw_unit))
            return (canon, "explicit") if canon else (None, "unmapped")
        default = ctx.practices[practice]["pipeline"].get("default_units", {}).get(kind)
        return (default, "default") if default else (None, "missing")
    if blank:
        return None, "missing"
    return (raw_unit, "explicit") if raw_unit in CANONICAL_UNITS[kind] else (None, "unmapped")


def _map_value(r, f: dict, ctx: MapContext, apply_maps: bool, queue: Counter) -> dict:
    """Map one raw observation. Returns the value-related fields of an observation record."""
    p, raw, typ = r.practice_id, r.raw_value, f["type"]
    out = dict(value=None, value_num=float("nan"), status="present", status_reason="", unit_resolution="n/a",
               mapping_flag="", method=r.method, context="", scale_max=float("nan"))
    if f["id"] in ("F20", "F21", "F22", "F23"):
        out["context"] = "in_clinic"
    if raw is None or raw.strip() == "":
        out["status"] = r.raw_status if r.raw_status in SOURCE_SUPPLIED else "not_documented"
        return out

    def invalid(reason, flag=""):
        out.update(status="invalid", status_reason=reason, mapping_flag=flag, value=None, value_num=float("nan"))
        return out

    if typ in ("species", "breed", "reason"):
        kind = {"species": "species", "breed": "breeds", "reason": "reasons"}[typ]
        if apply_maps:
            code = ctx.maps[p][kind].get(norm(raw))
        elif typ == "species":
            code = raw if raw in ("dog", "cat") else None
        elif typ == "breed":
            code = raw if raw in ctx.ref.breed_codes else None
        else:
            code = raw if raw in ctx.ref.complaint_map else None
        if code is not None and typ == "reason":
            code = ctx.ref.complaint_map.get(code)          # venom code -> complaint group (spec §11.7)
        if code is None:
            if apply_maps:
                queue[(p, kind, raw.strip())] += 1
            return invalid("unmapped_code", "unmapped")
        out["value"] = code
        return out
    if typ == "date":
        try:
            date.fromisoformat(raw.strip())
        except ValueError:
            return invalid("invalid_date")
        out["value"] = raw.strip()
        return out
    if typ == "neuter":
        if raw not in ("true", "false"):
            return invalid("invalid_boolean")
        out["value"] = "neutered" if raw == "true" else "entire"
        return out
    if typ == "enum":
        if f["name"] == "sex":
            out["value"] = SEX_MAP.get(norm(raw), norm(raw)) if apply_maps else raw
        else:
            out["value"] = norm(raw) if apply_maps else raw
        return out                                           # membership is rule V010
    if typ in ("weight", "temperature"):
        kind = "weight" if typ == "weight" else "temperature"
        unit, res = _resolve_unit(ctx, p, kind, r.raw_unit, apply_maps)
        out["unit_resolution"] = res
        if unit is None:
            if res == "unmapped" and apply_maps:
                queue[(p, "units", str(r.raw_unit).strip())] += 1
            return invalid("unit_unknown" if res == "missing" else "unit_unmapped", "")
        x = _num(raw)
        if x is None:
            return invalid("not_numeric")
        if typ == "weight":
            kg = {"kg": x, "g": x / 1000, "lb": x * LB_TO_KG}[unit]
            out["value_num"] = round_half_up(kg, 2)
            out["value"] = fmt_num(out["value_num"], 2)
        else:
            c = x if unit == "C" else (x - 32) * 5 / 9
            out["value_num"] = round_half_up(c, 1)
            out["value"] = fmt_num(out["value_num"], 1)
            out["method"] = (r.method or "other").strip().lower()
        return out
    if typ == "numeric":
        x = _num(raw)
        if x is None:
            return invalid("not_numeric")
        dp = 1 if f["name"] == "capillary_refill_s" else 0
        out["value_num"] = round_half_up(x, dp)
        out["value"] = fmt_num(out["value_num"], dp)
        return out
    if typ == "pain":
        scale = (r.scale or "").strip().lower()
        x, mx = _num(raw), _num(r.scale_max)
        out["method"] = scale
        out["scale_max"] = mx if mx is not None else float("nan")
        if x is None:
            return invalid("not_numeric")
        if scale not in ctx.ref.pain:
            out.update(status="unsupported_method", status_reason=f"instrument '{scale}' not supported", value_num=x, value=raw)
            return out
        out["value_num"], out["value"] = x, raw.strip()
        return out
    if typ == "bcs":
        x = _num(raw)
        if x is None:
            return invalid("not_numeric")
        if r.scale == "9":
            b9 = x
        elif r.scale == "5":
            b9 = 2 * x - 1                                   # spec §11.4
        else:
            out.update(status="unsupported_method", status_reason=f"BCS scale '{r.scale}' not supported", value_num=x, value=raw)
            return out
        out["value_num"] = b9
        out["value"] = f"{b9:g}"
        return out
    raise ValueError(f"no mapping rule for feature type {typ}")


def map_observations(ingested: pd.DataFrame, assessments: pd.DataFrame, ctx: MapContext, apply_maps: bool = True,
                     group_override: dict | None = None):
    """Return (observations, mapping_queue). One record per raw observation plus explicit missing slots.

    `group_override` (assessment_id -> canonical complaint group) fixes which history questions apply. The as-received
    run passes the canonical groups so both stages share one denominator; applicability is a property of the visit,
    not of how the practice happened to spell its reason code.
    """
    queue: Counter = Counter()
    rows: list[dict] = []
    for r in ingested.itertuples(index=False):
        f = ctx.dictionary.by_code.get(r.code)
        if f is None:
            queue[(r.practice_id, "item_code", r.code)] += 1
            continue
        v = _map_value(r, f, ctx, apply_maps, queue)
        src, role = SOURCE_BY_DICT_SOURCE[f["source"]]
        rows.append(dict(
            observation_id=det_id("obs", r.assessment_id, f["id"], r.item_index), assessment_id=r.assessment_id, revision=1,
            practice_id=r.practice_id, patient_ref=r.patient_ref, feature_id=f["id"], feature_name=f["name"],
            raw_value=r.raw_value, raw_unit=r.raw_unit if r.raw_unit is not None else r.scale, source=src, reporter_role=role,
            rule_ids="", measured_at=r.measured_at, first_available_at=r.first_available_at,
            source_record_ref=r.source_record_ref, source_record_version=r.source_record_version, **v))
    obs = pd.DataFrame(rows)

    # explicit slots: a blank field is a record with a status, never an absent row or a negative answer (spec §9.2)
    have = set(zip(obs["assessment_id"], obs["feature_id"]))
    group = {a: v for a, v, s in zip(obs.loc[obs.feature_id == "F07", "assessment_id"], obs.loc[obs.feature_id == "F07", "value"],
                                     obs.loc[obs.feature_id == "F07", "status"]) if s == "present"}
    if group_override is not None:
        group = dict(group_override)
    extra = []
    for a in assessments.itertuples(index=False):
        for f in (x for x in ctx.dictionary.poc if x["id"].startswith("F")):
            if (a.assessment_id, f["id"]) in have:
                continue
            n_a = f.get("applies") == "except_cg01" and str(group.get(a.assessment_id, "")).startswith("cg01")
            src, role = SOURCE_BY_DICT_SOURCE[f["source"]]
            extra.append(dict(
                observation_id=det_id("obs", a.assessment_id, f["id"], "missing"), assessment_id=a.assessment_id, revision=1,
                practice_id=a.practice_id, patient_ref=a.patient_ref, feature_id=f["id"], feature_name=f["name"], value=None,
                value_num=float("nan"), raw_value=None, raw_unit=None, status="not_applicable" if n_a else "not_documented",
                status_reason="", source=src, reporter_role=role, method=None, context="", scale_max=float("nan"),
                unit_resolution="n/a", mapping_flag="", rule_ids="", measured_at=pd.NaT, first_available_at=pd.NaT,
                source_record_ref=a.consultation_ref, source_record_version=a.source_record_version))
    obs = pd.concat([obs, pd.DataFrame(extra)], ignore_index=True)
    obs["measured_at"] = pd.to_datetime(obs["measured_at"], utc=True)
    obs["first_available_at"] = pd.to_datetime(obs["first_available_at"], utc=True)
    obs["status_reason"] = obs["status_reason"].fillna("").astype(str)
    obs = obs[OBSERVATION_COLUMNS].sort_values(["assessment_id", "feature_id", "observation_id"]).reset_index(drop=True)
    q = pd.DataFrame([dict(practice_id=k[0], field=k[1], local_value=k[2], count=n) for k, n in sorted(queue.items())],
                     columns=["practice_id", "field", "local_value", "count"])
    return obs, q


def run(paths: Paths | None = None) -> None:
    paths = paths or Paths()
    ctx = MapContext.load(paths)
    ing = pd.read_parquet(paths.canonical / "ingested.parquet")
    asm = pd.read_parquet(paths.canonical / "ingested_assessments.parquet")
    obs, queue = map_observations(ing, asm, ctx)
    obs.to_parquet(paths.canonical / "observations.parquet", index=False)
    queue.to_csv(paths.canonical / "mapping_queue.csv", index=False)
    print(f"mapped {len(obs)} observation records; {len(queue)} distinct unmapped values queued for the data steward")


if __name__ == "__main__":
    run()
