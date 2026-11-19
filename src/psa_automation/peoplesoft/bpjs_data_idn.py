from __future__ import annotations

from datetime import datetime
from threading import Event
from typing import Any

from .bpjs_kesehatan import OperationOutcome
from .errors import AutomationError
from .policy import evaluate_existing_values, normalize_value


DATA_IDN_FIELDS = (
    "hubungan_keluarga",
    "nomor_registrasi_bpjs",
    "status_data_idn",
    "effective_date",
    "kelas_rawat",
    "bpjs_number",
)


def format_effective_date(value: Any) -> str:
    text = str(value or "").strip()
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise AutomationError(
            "FIELD_VALUE_REJECTED", "Effective Date internal harus berformat YYYY-MM-DD.", text
        ) from exc
    return parsed.strftime("%m/%d/%Y")


class BPJSDataIDNService:
    def _check_cancelled(self, cancel_event: Event | None) -> None:
        if cancel_event and cancel_event.is_set():
            raise AutomationError("CANCELLED_BY_USER", "Operasi dibatalkan setelah langkah aman.")

    def process(
        self,
        source: dict[str, Any],
        adapter: Any,
        *,
        conflict_policy: str = "stop_and_review",
        cancel_event: Event | None = None,
    ) -> OperationOutcome:
        nik = str(source.get("nik") or "").strip()
        if not nik.isdigit() or len(nik) > 11:
            raise AutomationError("INVALID_NIK", "NIK canonical tidak valid untuk pencarian.")
        prepared = {field: normalize_value(field, source.get(field)) for field in DATA_IDN_FIELDS}
        prepared["effective_date"] = format_effective_date(source.get("effective_date"))
        self._check_cancelled(cancel_event)
        adapter.find_employee_idn(nik)
        self._check_cancelled(cancel_event)
        adapter.enable_correct_history()
        self._check_cancelled(cancel_event)
        existing = {
            field: normalize_value(field, value)
            for field, value in adapter.read_data_idn_values().items()
        }
        decision = evaluate_existing_values(prepared, existing, conflict_policy, DATA_IDN_FIELDS)
        if decision.status == "CONFLICT":
            return OperationOutcome("CONFLICT", existing_values=existing, audits=decision.audits)
        if decision.status == "NO_CHANGE":
            for audit in decision.audits:
                audit["verification_value"] = audit["existing_value"]
            return OperationOutcome("NO_CHANGE", existing_values=existing, verification_values=existing, audits=decision.audits)
        applied: dict[str, str] = {}
        verification: dict[str, str] = {}
        try:
            self._check_cancelled(cancel_event)
            applied = adapter.apply_data_idn_values(decision.changes)
            self._check_cancelled(cancel_event)
            adapter.save()
            verification = {
                field: normalize_value(field, value)
                for field, value in adapter.read_data_idn_verification_values().items()
            }
        except AutomationError as error:
            error.context = {
                "existing_values": existing,
                "applied_values": applied,
                "verification_values": verification,
                "audits": decision.audits,
            }
            raise
        mismatches = [field for field in DATA_IDN_FIELDS if verification.get(field, "") != prepared[field]]
        for audit in decision.audits:
            audit["verification_value"] = verification.get(audit["field_name"], "")
            audit["result"] = "MISMATCH" if audit["field_name"] in mismatches else "VERIFIED"
        if mismatches:
            raise AutomationError(
                "SAVE_VERIFICATION_FAILED", "Save selesai tetapi hasil verifikasi Data IDN tidak sesuai.",
                f"Mismatched fields: {', '.join(mismatches)}", False,
                {
                    "existing_values": existing, "applied_values": applied,
                    "verification_values": verification, "audits": decision.audits,
                },
            )
        return OperationOutcome("SUCCESS", existing, applied, verification, decision.audits)

