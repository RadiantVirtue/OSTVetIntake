"""Clinical reference repository loader (reference spec §13) and interval resolution (§11.2)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .common import load_yaml

# Resolution levels (spec §11.2): 1 breed+life stage, 2 breed, 3 size+life stage, 4 size,
# 5 species+life stage, 6 species. A record's level comes from its partition.
_LEVEL = {("breed", True): 1, ("breed", False): 2, ("size_class", True): 3,
          ("size_class", False): 4, ("species", True): 5, ("species", False): 6}


@dataclass
class Reference:
    version: str
    intervals: list[dict]
    breeds: pd.DataFrame            # indexed by venom_breed_code
    complaint_map: dict[str, str]   # venom code -> complaint group
    pain: dict
    life_stages: dict
    plausibility: dict
    path: Path

    @property
    def breed_codes(self) -> set[str]:
        return set(self.breeds.index)


def load_reference(path: Path) -> Reference:
    path = Path(path)
    breeds = pd.read_csv(path / "breeds.csv", dtype=str, keep_default_na=False)
    breeds["expected_adult_weight_kg"] = pd.to_numeric(breeds["expected_adult_weight_kg"], errors="coerce")
    breeds["brachycephalic"] = breeds["brachycephalic"].str.lower().eq("true")
    complaints = pd.read_csv(path / "complaint_groups.csv", dtype=str)
    return Reference(
        version=(path / "VERSION").read_text().strip(),
        intervals=load_yaml(path / "intervals.yaml"),
        breeds=breeds.set_index("venom_breed_code"),
        complaint_map=dict(zip(complaints["venom_code"], complaints["group"])),
        pain=load_yaml(path / "pain_instruments.yaml"),
        life_stages=load_yaml(path / "life_stages.yaml"),
        plausibility=load_yaml(path / "plausibility.yaml"),
        path=path,
    )


def interval_level(rec: dict) -> int:
    p = rec["partition"]
    return _LEVEL[(p["level"], bool(p.get("life_stage", False)))]


def resolve_interval(ref: Reference, measure: str, species: str, *, context: str = "in_clinic",
                     method: str | None = None, breed_code: str | None = None,
                     size_class: str | None = None, life_stage: str | None = None):
    """First approved match wins, most specific partition first. Returns (record, level) or (None, None).

    `method` is matched only for temperature (spec §10 F20: only rectal is standardised); the
    other measures carry their method in the interval record for documentation.
    """
    best = None
    for rec in ref.intervals:
        if rec["status"] != "approved" or rec["measure"] != measure or rec["species"] != species:
            continue
        if rec["context"] != context:
            continue
        if measure == "temperature_c" and rec["method"] != method:
            continue
        if life_stage is None or life_stage not in rec["life_stages"]:
            continue
        p = rec["partition"]
        if p["level"] == "breed" and p.get("breed_code") != breed_code:
            continue
        if p["level"] == "size_class" and p.get("size_class") != size_class:
            continue
        lvl = interval_level(rec)
        if best is None or lvl < best[1]:
            best = (rec, lvl)
    return best if best else (None, None)
