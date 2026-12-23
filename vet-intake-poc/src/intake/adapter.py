"""Mock PMS adapter and the ingest stage (reference spec §14.1-14.2, design doc §6.1).

The adapter reads the mock JSONL payloads and exposes the same shape a real Provet adapter
would: parse webhook events (deduplicated), then fetch changed patients and consultations.
Field names are invented and must be confirmed in a Provet sandbox (spec §33 item 15).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd
from pydantic import BaseModel

from .common import Paths, det_id, load_practices


# ------------------------------------------------------------------ record schemas (pydantic)
class ClinicalItem(BaseModel):
    patient_id: str | None = None
    code: str
    value: str | None = None
    unit: str | None = None
    method: str | None = None
    scale: str | None = None
    max: str | None = None
    status: str | None = None
    measured_at: datetime
    entered_at: datetime


class PatientRecord(BaseModel):
    id: str
    species: str | None = None
    breed: str | None = None
    sex: str | None = None
    neutered: bool | None = None
    date_of_birth: str | None = None
    updated_at: datetime
    version: int


class ConsultationRecord(BaseModel):
    id: str
    patient_ids: list[str]
    reason_code: str | None = None
    started_at: datetime
    completed_at: datetime
    clinical_items: list[ClinicalItem] = []
    version: int


class EventRecord(BaseModel):
    event_id: str
    resource: str
    resource_id: str
    resource_version: int
    sent_at: datetime


@dataclass(frozen=True)
class ChangedResource:
    practice_id: str
    event_id: str
    type: str          # "patient" | "consultation"
    id: str
    version: int
    sent_at: datetime


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


class MockPmsAdapter:
    """Reads `<raw_dir>/<practice>/{patients,consultations,events}.jsonl`."""

    def __init__(self, raw_dir: Path):
        self.raw_dir = Path(raw_dir)
        self._cache: dict[tuple[str, str], dict[str, dict]] = {}
        self.duplicates: list[dict] = []     # events dropped as already seen: (practice_id, event_id)

    def _resources(self, practice_id: str, kind: str) -> dict[str, dict]:
        key = (practice_id, kind)
        if key not in self._cache:
            rows = _read_jsonl(self.raw_dir / practice_id / f"{kind}.jsonl")
            self._cache[key] = {r["id"]: r for r in rows}
        return self._cache[key]

    def parse_events(self, practice_id: str) -> list[ChangedResource]:
        """Deduplicate on (practice_id, event_id), then order by sent_at (spec §14.2 step 1)."""
        seen: set[tuple[str, str]] = set()
        out: list[ChangedResource] = []
        for raw in _read_jsonl(self.raw_dir / practice_id / "events.jsonl"):
            ev = EventRecord(**raw)
            key = (practice_id, ev.event_id)
            if key in seen:
                self.duplicates.append({"practice_id": practice_id, "event_id": ev.event_id})
                continue
            seen.add(key)
            out.append(ChangedResource(practice_id, ev.event_id, ev.resource, ev.resource_id, ev.resource_version, ev.sent_at))
        out.sort(key=lambda r: (r.sent_at, r.event_id))
        return out

    def fetch_patient(self, practice_id: str, patient_ref: str) -> dict:
        return self._resources(practice_id, "patients")[patient_ref]

    def fetch_consultation(self, practice_id: str, consultation_ref: str) -> dict:
        return self._resources(practice_id, "consultations")[consultation_ref]


# ------------------------------------------------------------------ ingest
OBS_COLUMNS = [
    "practice_id", "assessment_id", "patient_ref", "consultation_ref", "code", "raw_value", "raw_unit", "method",
    "scale", "scale_max", "raw_status", "source_record_ref", "source_record_version", "measured_at",
    "first_available_at", "item_index",
]
ASSESSMENT_COLUMNS = [
    "assessment_id", "revision", "practice_id", "consultation_ref", "patient_ref", "linked_encounter_id",
    "started_at", "cutoff_at", "source_record_version", "patient_found", "patients_in_consultation",
]


def _str(x):
    return None if x is None else str(x)


def sync_practice(adapter: MockPmsAdapter, practice_id: str, log: dict):
    """Process events in sent_at order, skipping resource versions already stored (spec §14.2 step 2)."""
    stored: dict[tuple[str, str], tuple[int, dict]] = {}
    for ch in adapter.parse_events(practice_id):
        key = (ch.type, ch.id)
        if key in stored and ch.version <= stored[key][0]:
            log["skipped_versions"] += 1
            continue
        try:
            rec = (adapter.fetch_patient if ch.type == "patient" else adapter.fetch_consultation)(practice_id, ch.id)
        except KeyError:
            log["fetch_failed"].append({"practice_id": practice_id, "type": ch.type, "id": ch.id})
            continue
        stored[key] = (rec["version"], rec)
    return stored


def ingest_practice(adapter: MockPmsAdapter, practice_id: str, log: dict) -> tuple[list[dict], list[dict]]:
    stored = sync_practice(adapter, practice_id, log)
    patients = {k[1]: PatientRecord(**v[1]) for k, v in stored.items() if k[0] == "patient"}
    consults = sorted((ConsultationRecord(**v[1]) for k, v in stored.items() if k[0] == "consultation"), key=lambda c: c.id)
    obs_rows: list[dict] = []
    assessments: list[dict] = []

    for con in consults:
        refs = con.patient_ids or [None]
        linked = det_id("enc", practice_id, con.id)
        for pref in refs:
            asm = det_id("asm", practice_id, con.id, pref)
            pat = patients.get(pref) if pref else None
            assessments.append(dict(
                assessment_id=asm, revision=1, practice_id=practice_id, consultation_ref=con.id, patient_ref=pref,
                linked_encounter_id=linked, started_at=pd.Timestamp(con.started_at), cutoff_at=pd.Timestamp(con.completed_at),
                source_record_version=con.version, patient_found=pat is not None, patients_in_consultation=len(con.patient_ids)))

            def row(code, raw, rec_ref, rec_ver, measured, available, **kw):
                obs_rows.append(dict(
                    practice_id=practice_id, assessment_id=asm, patient_ref=pref, consultation_ref=con.id, code=code,
                    raw_value=_str(raw), raw_unit=kw.get("unit"), method=kw.get("method"), scale=kw.get("scale"),
                    scale_max=kw.get("max"), raw_status=kw.get("status"), source_record_ref=rec_ref,
                    source_record_version=rec_ver, measured_at=pd.Timestamp(measured), first_available_at=pd.Timestamp(available),
                    item_index=kw.get("idx", -1)))

            if pat is not None:
                for code, raw in (("SPECIES", pat.species), ("BREED", pat.breed), ("SEX", pat.sex),
                                  ("NEUTERED", None if pat.neutered is None else str(pat.neutered).lower()),
                                  ("DOB", pat.date_of_birth)):
                    row(code, raw, pat.id, pat.version, pat.updated_at, pat.updated_at)
            # the appointment reason is known when the consultation starts
            row("REASON", con.reason_code, con.id, con.version, con.started_at, con.started_at)
            for i, it in enumerate(con.clinical_items):
                owner = it.patient_id or (con.patient_ids[0] if len(con.patient_ids) == 1 else None)
                if owner != pref:
                    continue
                row(it.code, it.value, con.id, con.version, it.measured_at, it.entered_at,
                    unit=it.unit, method=it.method, scale=it.scale, max=it.max, status=it.status, idx=i)
    return obs_rows, assessments


def run(paths: Paths | None = None) -> dict:
    paths = paths or Paths()
    paths.ensure("canonical")
    adapter = MockPmsAdapter(paths.raw)
    practices = list(load_practices(paths)["practices"])
    all_obs, all_asm = [], []
    log = {"skipped_versions": 0, "fetch_failed": [], "events_read": 0}
    for p in practices:
        log["events_read"] += len(_read_jsonl(paths.raw / p / "events.jsonl"))
        o, a = ingest_practice(adapter, p, log)
        all_obs += o
        all_asm += a
    obs = pd.DataFrame(all_obs, columns=OBS_COLUMNS)
    asm = pd.DataFrame(all_asm, columns=ASSESSMENT_COLUMNS)
    obs.to_parquet(paths.canonical / "ingested.parquet", index=False)
    asm.to_parquet(paths.canonical / "ingested_assessments.parquet", index=False)
    log["duplicates_dropped"] = adapter.duplicates
    log["observations"], log["assessments"] = len(obs), len(asm)
    with open(paths.canonical / "ingest_log.json", "w") as fh:
        json.dump(log, fh, indent=1, sort_keys=True)
    return log


def main():
    log = run()
    print(f"ingested {log['observations']} observations, {log['assessments']} assessments; "
          f"{len(log['duplicates_dropped'])} duplicate events dropped; {log['skipped_versions']} stale versions skipped")


if __name__ == "__main__":
    main()
