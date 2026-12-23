"""Single source of truth for the simulated practice dialects.

The generator writes records in these dialects; `python -m intake.dialects` (make maps)
writes the reference tables and per-practice local maps that the mapping stage reads.

Codes such as `VB-D-LAB` and `VPC-VAX` are VeNom-STYLE placeholders. They are not real
VeNom codes. A Provet sandbox and the licensed VeNom lists are needed for the real ones.
"""
from __future__ import annotations

import csv

from .common import ROOT, Paths

PRACTICES = ["P1", "P2", "P3", "P4", "P5"]

# code, name, species, expected adult kg, brachycephalic, breed_type, P3 local spellings
BREEDS = [
    ("VB-D-LAB", "Labrador Retriever", "dog", 30, False, "pedigree", ["Lab", "Labrador Retriver", "Labrador", "labrador retreiver"]),
    ("VB-D-GSD", "German Shepherd", "dog", 35, False, "pedigree", ["GSD", "German Shepard", "Alsatian"]),
    ("VB-D-GLD", "Golden Retriever", "dog", 32, False, "pedigree", ["Golden", "Golden Retreiver", "Goldie"]),
    ("VB-D-COC", "Cocker Spaniel", "dog", 14, False, "pedigree", ["Cocker", "Cocker Spainel"]),
    ("VB-D-SBT", "Staffordshire Bull Terrier", "dog", 15, False, "pedigree", ["Staffy", "Staffie", "Staffordshire Bull Terrer"]),
    ("VB-D-JRT", "Jack Russell Terrier", "dog", 7, False, "pedigree", ["JRT", "Jack Russel", "Jack Russell"]),
    ("VB-D-BCO", "Border Collie", "dog", 19, False, "pedigree", ["B Collie", "Border Colie", "Collie"]),
    ("VB-D-CHI", "Chihuahua", "dog", 2.5, False, "pedigree", ["Chi", "Chihuahau", "Chiwawa"]),
    ("VB-D-YKT", "Yorkshire Terrier", "dog", 3, False, "pedigree", ["Yorkie", "Yorkshire Terrer"]),
    ("VB-D-DAC", "Dachshund", "dog", 9, False, "pedigree", ["Doxie", "Dachsund", "Sausage dog"]),
    ("VB-D-BEA", "Beagle", "dog", 11, False, "pedigree", ["Beagel", "Beagle"]),
    ("VB-D-ROT", "Rottweiler", "dog", 45, False, "pedigree", ["Rottie", "Rotweiler"]),
    ("VB-D-GDA", "Great Dane", "dog", 60, False, "pedigree", ["GD", "Great Dain"]),
    ("VB-D-SPR", "Springer Spaniel", "dog", 20, False, "pedigree", ["Springer", "Springer Spainel", "English Springer"]),
    ("VB-D-WHT", "West Highland White Terrier", "dog", 9, False, "pedigree", ["Westie", "West Highland Terrier", "Westy"]),
    ("VB-D-PUG", "Pug", "dog", 8, True, "pedigree", ["Pug", "Pugg"]),
    ("VB-D-FBD", "French Bulldog", "dog", 12.5, True, "pedigree", ["Frenchie", "French Bull Dog", "F Bulldog"]),
    ("VB-D-BUL", "Bulldog", "dog", 24, True, "pedigree", ["Bull Dog", "English Bulldog", "Bulldog"]),
    ("VB-D-BOX", "Boxer", "dog", 30, True, "pedigree", ["Boxer", "Boxxer"]),
    ("VB-D-SHI", "Shih Tzu", "dog", 7, True, "pedigree", ["Shih-tzu", "Shitzu", "Shi Tzu"]),
    ("VB-D-XBR", "Crossbreed (dog)", "dog", None, False, "crossbreed", ["Cross", "Crossbreed", "Mixed breed"]),
    ("VB-D-UNK", "Unknown (dog)", "dog", None, False, "unknown", ["Unknown dog", "Unk dog", "Not known"]),
    # Domestic cats are typed 'crossbreed': reference spec §11.6 maps domestic hair types and crossbreeds
    # to cat_domestic, and §36.1 offers no separate "domestic" breed_type.
    ("VB-C-DSH", "Domestic Short Hair", "cat", 4.2, False, "crossbreed", ["DSH", "Moggy", "Short hair", "Domestic SH"]),
    ("VB-C-DLH", "Domestic Long Hair", "cat", 4.5, False, "crossbreed", ["DLH", "Long hair", "Domestic LH"]),
    ("VB-C-PER", "Persian", "cat", 4.5, True, "pedigree", ["Persian", "Persion"]),
    ("VB-C-EXO", "Exotic Shorthair", "cat", 4.5, True, "pedigree", ["Exotic", "Exotic SH"]),
    ("VB-C-MCO", "Maine Coon", "cat", 7, False, "pedigree", ["Maine Coon", "Main Coon", "MC"]),
    ("VB-C-BSH", "British Shorthair", "cat", 5.5, False, "pedigree", ["BSH", "British Short Hair"]),
    ("VB-C-SIA", "Siamese", "cat", 4, False, "pedigree", ["Siamese", "Siamise"]),
    ("VB-C-BEN", "Bengal", "cat", 5, False, "pedigree", ["Bengal", "Benghal"]),
    ("VB-C-RAG", "Ragdoll", "cat", 6, False, "pedigree", ["Ragdoll", "Rag doll"]),
    ("VB-C-UNK", "Unknown (cat)", "cat", None, False, "unknown", ["Unknown cat", "Unk cat", "Cat unknown"]),
]

# P3 breed strings that are NOT in its local map ("unmapped_breed" defect)
UNMAPPED_BREED_STRINGS = [
    "Lurcher type", "Heinz 57", "Terrier X", "Spaniel x?", "Mutt", "Bichon cross", "Labradoodle-ish",
    "Rescue - unsure", "Tabby cross", "Tortie mix", "Fluffy ginger",
]


def size_class(weight_kg):
    """Dog size class by expected adult weight (reference spec §11.6)."""
    if weight_kg is None:
        return ""
    if weight_kg < 5:
        return "toy"
    if weight_kg < 10:
        return "small"
    if weight_kg < 25:
        return "medium"
    if weight_kg < 45:
        return "large"
    return "giant"


# venom_code, term, group, then the practice-specific reason strings for P2..P5.
# P1 records the VeNom-style code itself.
COMPLAINTS = [
    ("VPC-VAX", "vaccination", "cg01_preventive_routine", "VACCINATION", "VAX1", "Vaccination", "Vaccine booster"),
    ("VPC-CHK", "health check", "cg01_preventive_routine", "HEALTHCHECK", "CHK", "Health check", "Annual check"),
    ("VPC-RCK", "post-procedure recheck", "cg02_post_procedure_recheck", "RECHECK", "RCHK", "Post-op recheck", "Recheck"),
    ("VPC-WGT", "weight management", "cg03_weight_nutrition", "WEIGHT", "WGT", "Weight clinic", "Weight mgmt"),
    ("VPC-VOM", "vomiting", "cg04_gastrointestinal", "VOMITING", "VOM", "Vomiting", "Vomiting"),
    ("VPC-VD", "vomiting and diarrhoea", "cg04_gastrointestinal", "VD", "D+V", "Vomiting and diarrhoea", "V&D"),
    ("VPC-RSP", "respiratory signs", "cg05_respiratory", "BREATHING", "RESP", "Breathing difficulty", "Cough/breathing"),
    ("VPC-URI", "urinary signs", "cg06_urinary", "URINARY", "URIN", "Urinary problem", "Urinary"),
    ("VPC-SKN", "skin or ear problem", "cg07_skin_ear", "SKIN", "SKIN", "Skin/ear", "Itchy skin"),
    ("VPC-EYE", "eye problem", "cg08_ocular", "EYE", "EYE", "Eye problem", "Eye"),
    ("VPC-LAM", "lameness", "cg09_musculoskeletal_lameness", "LAMENESS", "LAME", "Lameness", "Limping"),
    ("VPC-NEU", "neurological signs", "cg10_neurological", "NEURO", "NEURO", "Neurological", "Seizure/neuro"),
    ("VPC-UNW", "general unwell", "cg11_general_unwell", "UNWELL", "UNWELL", "Unwell", "Off colour"),
    ("VPC-WND", "wound or trauma", "cg12_wound_trauma", "WOUND", "WND", "Wound", "Injury"),
    ("VPC-DEN", "dental or oral", "cg13_dental_oral", "DENTAL", "DENT", "Dental", "Teeth"),
    ("VPC-REP", "reproductive", "cg14_reproductive", "REPRO", "REPRO", "Reproductive", "Breeding"),
    ("VPC-BEH", "behavioural", "cg15_behavioural", "BEHAVIOUR", "BEHAV", "Behaviour", "Behaviour"),
    ("VPC-OTH", "other", "cg16_other_unclassified", "OTHER", "OTHER", "Other", "Other"),
]
_COMPLAINT_COL = {"P2": 3, "P3": 4, "P4": 5, "P5": 6}

GROUPS = [
    "cg01_preventive_routine", "cg02_post_procedure_recheck", "cg03_weight_nutrition", "cg04_gastrointestinal",
    "cg05_respiratory", "cg06_urinary", "cg07_skin_ear", "cg08_ocular", "cg09_musculoskeletal_lameness",
    "cg10_neurological", "cg11_general_unwell", "cg12_wound_trauma", "cg13_dental_oral", "cg14_reproductive",
    "cg15_behavioural", "cg16_other_unclassified",
]


def reason_string(practice: str, venom_code: str) -> str:
    row = next(c for c in COMPLAINTS if c[0] == venom_code)
    return venom_code if practice == "P1" else row[_COMPLAINT_COL[practice]]


def breed_strings(practice: str, code: str) -> list[str]:
    """All spellings a practice may use for a breed (the first is the primary one)."""
    b = next(x for x in BREEDS if x[0] == code)
    name = b[1]
    if practice == "P1":
        return [code]
    if practice == "P3":
        return list(dict.fromkeys(b[6]))
    if practice == "P4":
        return [name.upper()]
    return [name]


SPECIES_STRINGS = {
    "P1": {"dog": "dog", "cat": "cat"},
    "P2": {"dog": "dog", "cat": "cat"},
    "P3": {"dog": "Canine", "cat": "Feline"},
    "P4": {"dog": "dog", "cat": "cat"},
    "P5": {"dog": "dog", "cat": "cat"},
}
SEX_STRINGS = {
    "P1": {"male": "male", "female": "female"},
    "P2": {"male": "M", "female": "F"},
    "P3": {"male": "M", "female": "F"},
    "P4": {"male": "Male", "female": "Female"},
    "P5": {"male": "M", "female": "F"},
}
# unit strings each practice may use; value is the canonical unit token
UNIT_STRINGS = {
    "P1": {"kg": "kg", "C": "C"},
    "P2": {"kg": "kg", "g": "g", "lb": "lb", "lbs": "lb", "C": "C", "F": "F"},
    "P3": {"kg": "kg", "C": "C"},
    "P4": {"kg": "kg", "C": "C"},
    "P5": {"kg": "kg", "C": "C"},
}


def build_reference_tables(paths: Paths | None = None) -> None:
    """Write breeds.csv, complaint_groups.csv and config/local_maps/<P>/*.csv."""
    paths = paths or Paths()
    ref = paths.clinical_reference
    ref.mkdir(parents=True, exist_ok=True)

    with open(ref / "breeds.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["venom_breed_code", "name", "species", "expected_adult_weight_kg", "size_class", "brachycephalic", "breed_type"])
        for code, name, sp, wt, brachy, btype, _ in BREEDS:
            w.writerow([code, name, sp, "" if wt is None else wt, size_class(wt) if sp == "dog" else "", str(brachy).lower(), btype])

    with open(ref / "complaint_groups.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["venom_code", "term", "group"])
        for code, term, group, *_ in COMPLAINTS:
            w.writerow([code, term, group])

    for p in PRACTICES:
        d = paths.config / "local_maps" / p
        d.mkdir(parents=True, exist_ok=True)
        _write_map(d / "species.csv", [(v, k) for k, v in SPECIES_STRINGS[p].items()])
        rows = []
        for code, *_ in BREEDS:
            for s in breed_strings(p, code):
                rows.append((s, code))
        _write_map(d / "breeds.csv", rows)
        _write_map(d / "reasons.csv", [(reason_string(p, c[0]), c[0]) for c in COMPLAINTS])
        _write_map(d / "units.csv", list(UNIT_STRINGS[p].items()))


def _write_map(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["local_value", "canonical_code"])
        for r in rows:
            w.writerow(r)


if __name__ == "__main__":
    build_reference_tables()
    print("reference tables and local maps written")
