"""Observation records and the status vocabulary (reference spec §9.1-9.2, Appendix A)."""
from __future__ import annotations

# Appendix A `observation_status`
STATUSES = [
    "present", "unknown_to_informant", "not_asked", "not_assessed", "unsafe_to_assess",
    "not_applicable", "unsupported_method", "invalid", "stale", "not_documented",
]
# Statuses that mean "the value is missing in the source" (genuine gap, fixed by changing the template)
MISSING_IN_SOURCE = {"not_documented", "not_assessed", "not_asked", "unknown_to_informant", "unsafe_to_assess"}
# Statuses a source system may supply itself for a blank value
SOURCE_SUPPLIED = {"not_assessed", "not_asked", "unknown_to_informant", "unsafe_to_assess", "not_applicable"}

OBSERVATION_COLUMNS = [
    "observation_id", "assessment_id", "revision", "practice_id", "patient_ref", "feature_id", "feature_name",
    "value", "value_num", "raw_value", "raw_unit", "status", "status_reason", "source", "reporter_role",
    "method", "context", "scale_max", "unit_resolution", "mapping_flag", "rule_ids",
    "measured_at", "first_available_at", "source_record_ref", "source_record_version",
]

SOURCE_BY_DICT_SOURCE = {   # feature dictionary `source` -> (observation source, reporter role)
    "pms": ("pms_record", "system"),
    "history": ("owner_report", "owner"),
    "exam": ("nurse_entry", "rvn"),
    "derived": ("derived", "system"),
}


def is_present(status: str) -> bool:
    return status == "present"
