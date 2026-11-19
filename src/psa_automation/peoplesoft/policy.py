from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


FIELDS = ("no_kk", "no_ktp", "nama", "status_peserta")


def normalize_value(field: str, value: Any) -> str:
    text = "" if value is None else str(value).strip()
    if field == "nama":
        return re.sub(r"\s+", " ", text)
    return text


@dataclass(slots=True)
class PolicyDecision:
    status: str
    changes: dict[str, str] = field(default_factory=dict)
    audits: list[dict[str, Any]] = field(default_factory=list)


def evaluate_existing_values(
    source: dict[str, Any], existing: dict[str, Any], conflict_policy: str = "stop_and_review",
    fields: tuple[str, ...] = FIELDS,
) -> PolicyDecision:
    changes: dict[str, str] = {}
    audits: list[dict[str, Any]] = []
    conflict = False
    for field_name in fields:
        source_value = normalize_value(field_name, source.get(field_name))
        existing_value = normalize_value(field_name, existing.get(field_name))
        if not existing_value:
            result = "FILL"
            if source_value:
                changes[field_name] = source_value
        elif existing_value == source_value:
            result = "MATCH"
        elif conflict_policy == "overwrite":
            result = "OVERWRITE"
            changes[field_name] = source_value
        else:
            result = "CONFLICT"
            conflict = True
        audits.append({
            "field_name": field_name,
            "source_value": source_value,
            "existing_value": existing_value,
            "applied_value": changes.get(field_name),
            "verification_value": None,
            "result": result,
        })
    if conflict:
        return PolicyDecision("CONFLICT", {}, audits)
    if not changes:
        return PolicyDecision("NO_CHANGE", {}, audits)
    return PolicyDecision("APPLY", changes, audits)

