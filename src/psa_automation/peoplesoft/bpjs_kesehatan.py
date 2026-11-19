from __future__ import annotations

from dataclasses import dataclass, field
from threading import Event
from typing import Any

from .adapters import PeopleSoftAdapter
from .errors import AutomationError
from .policy import FIELDS, evaluate_existing_values, normalize_value
from .save_verification import SaveVerificationService


@dataclass(slots=True)
class OperationOutcome:
    status: str
    existing_values: dict[str, str] = field(default_factory=dict)
    applied_values: dict[str, str] = field(default_factory=dict)
    verification_values: dict[str, str] = field(default_factory=dict)
    audits: list[dict[str, Any]] = field(default_factory=list)


class BPJSKesehatanService:
    def __init__(self, verification_service: SaveVerificationService | None = None) -> None:
        self.verification_service = verification_service or SaveVerificationService()

    def _check_cancelled(self, cancel_event: Event | None) -> None:
        if cancel_event and cancel_event.is_set():
            raise AutomationError("CANCELLED", "Operasi dibatalkan setelah langkah aman.")

    def process(
        self,
        source: dict[str, Any],
        adapter: PeopleSoftAdapter,
        *,
        conflict_policy: str = "stop_and_review",
        cancel_event: Event | None = None,
    ) -> OperationOutcome:
        nik = normalize_value("nik", source.get("nik"))
        if not nik or not nik.isdigit() or len(nik) > 11:
            raise AutomationError("INVALID_NIK", "NIK canonical tidak valid untuk pencarian.")
        self._check_cancelled(cancel_event)
        adapter.find_employee(nik)
        self._check_cancelled(cancel_event)
        existing = {field: normalize_value(field, value) for field, value in adapter.read_bpjs_values().items()}
        decision = evaluate_existing_values(source, existing, conflict_policy)
        if decision.status == "CONFLICT":
            return OperationOutcome("CONFLICT", existing_values=existing, audits=decision.audits)
        if decision.status == "NO_CHANGE":
            for audit in decision.audits:
                audit["verification_value"] = audit["existing_value"]
            return OperationOutcome(
                "NO_CHANGE", existing_values=existing, verification_values=existing, audits=decision.audits
            )
        self._check_cancelled(cancel_event)
        applied: dict[str, str] = {}
        verification: dict[str, str] = {}
        try:
            applied = adapter.apply_bpjs_values(decision.changes)
            self._check_cancelled(cancel_event)
            adapter.save()
            confirm_save = getattr(adapter, "confirm_bpjs_kesehatan_save", None)
            if callable(confirm_save):
                confirm_save()
            self._check_cancelled(cancel_event)
            verification = {
                field: normalize_value(field, value)
                for field, value in adapter.read_verification_values().items()
            }
        except AutomationError as error:
            error.context = {
                "existing_values": existing,
                "applied_values": applied,
                "verification_values": verification,
                "audits": decision.audits,
            }
            raise
        expected = {field: normalize_value(field, source.get(field)) for field in FIELDS}
        mismatches = [field for field in FIELDS if verification.get(field, "") != expected[field]]
        for audit in decision.audits:
            audit["verification_value"] = verification.get(audit["field_name"], "")
            audit["result"] = "MISMATCH" if audit["field_name"] in mismatches else "VERIFIED"
        if mismatches:
            try:
                self.verification_service.verify(expected, verification)
            except AutomationError as error:
                error.context = {
                    "existing_values": existing,
                    "applied_values": applied,
                    "verification_values": verification,
                    "audits": decision.audits,
                }
                raise
        return OperationOutcome("SUCCESS", existing, applied, verification, decision.audits)

