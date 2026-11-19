from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


class Module(StrEnum):
    BPJS_KESEHATAN = "BPJS_KESEHATAN"
    BPJS_DATA_IDN = "BPJS_DATA_IDN"
    BOTH = "BOTH"


class OperationStatus(StrEnum):
    IMPORTED = "IMPORTED"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    SUCCESS = "SUCCESS"
    NO_CHANGE = "NO_CHANGE"
    CONFLICT = "CONFLICT"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass(slots=True)
class RowValidation:
    source_row_number: int
    raw_data: dict[str, Any]
    normalized_data: dict[str, Any]
    module_results: dict[str, dict[str, Any]]
    nik_masked: str

    @property
    def is_valid(self) -> bool:
        return all(bool(result.get("valid")) for result in self.module_results.values())


@dataclass(slots=True)
class ImportResult:
    batch_id: int
    source_path: Path
    total_rows: int
    valid_rows: int
    invalid_rows: int
    rows: list[RowValidation] = field(default_factory=list)

