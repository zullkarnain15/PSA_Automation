from __future__ import annotations

import logging
from dataclasses import dataclass
from threading import Event
from typing import Any, Callable

from psa_automation.database import Database
from psa_automation.models import Module
from psa_automation.services.masking import sanitize_for_log

from .adapters import SessionAdapter
from .bpjs_kesehatan import BPJSKesehatanService
from .bpjs_data_idn import BPJSDataIDNService
from .errors import AutomationError
from .retry import RetryPolicy
from .screenshots import ScreenshotService


@dataclass(slots=True)
class RunSummary:
    processed: int = 0
    success: int = 0
    no_change: int = 0
    conflict: int = 0
    failed: int = 0
    cancelled: int = 0


class OperationRunner:
    def __init__(
        self,
        database: Database,
        adapter: SessionAdapter,
        retry_policy: RetryPolicy,
        screenshot_service: ScreenshotService,
        conflict_policy: str = "stop_and_review",
        module: Module = Module.BPJS_KESEHATAN,
    ) -> None:
        self.database = database
        self.adapter = adapter
        self.retry_policy = retry_policy
        self.screenshot_service = screenshot_service
        self.conflict_policy = conflict_policy
        self.module = module
        self.service = BPJSKesehatanService() if module == Module.BPJS_KESEHATAN else BPJSDataIDNService()
        self.logger = logging.getLogger("psa_automation")

    def run(
        self,
        batch_id: int,
        *,
        operation_ids: list[int] | None = None,
        include_failed: bool = False,
        cancel_event: Event | None = None,
        progress: Callable[[int, str, dict[str, Any] | None], None] | None = None,
    ) -> RunSummary:
        summary = RunSummary()
        effective_operation_ids = operation_ids
        if include_failed:
            failed_operations = self.database.list_operations(
                batch_id,
                self.module,
                statuses={"FAILED", "CANCELLED"},
                operation_ids=operation_ids,
            )
            effective_operation_ids = [operation["id"] for operation in failed_operations]
            if not effective_operation_ids:
                return summary
            self.database.reset_failed_operations(
                batch_id, self.module, effective_operation_ids
            )
        operations = self.database.list_operations(
            batch_id,
            self.module,
            statuses={"PENDING"},
            operation_ids=effective_operation_ids,
        )
        if not operations:
            return summary
        self._navigate()
        total = len(operations)
        for index, operation in enumerate(operations, start=1):
            if cancel_event and cancel_event.is_set():
                break
            if progress:
                progress(int((index - 1) / total * 100), "Memproses employee…", operation)
            self._run_one(operation, summary, cancel_event)
            if progress:
                progress(int(index / total * 100), "Record selesai.", operation)
        return summary

    def _run_one(self, operation: dict[str, Any], summary: RunSummary, cancel_event: Event | None) -> None:
        while True:
            attempt = self.database.start_operation(operation["id"])
            try:
                outcome = self.service.process(
                    operation["normalized_data"], self.adapter,
                    conflict_policy=self.conflict_policy, cancel_event=cancel_event,
                )
                self.database.finish_operation(
                    operation["id"], attempt, outcome.status,
                    existing_values=outcome.existing_values,
                    applied_values=outcome.applied_values,
                    verification_values=outcome.verification_values,
                )
                self.database.replace_field_audit(operation["id"], outcome.audits)
                summary.processed += 1
                if outcome.status == "SUCCESS": summary.success += 1
                elif outcome.status == "NO_CHANGE": summary.no_change += 1
                elif outcome.status == "CONFLICT": summary.conflict += 1
                return
            except AutomationError as error:
                status = "CANCELLED" if error.error_code in {"CANCELLED", "CANCELLED_BY_USER"} else "FAILED"
                screenshot = self.screenshot_service.capture(
                    self.adapter, operation["batch_id"], operation["source_row_number"],
                    self.module.value.casefold(), error.error_code,
                )
                self.database.finish_operation(
                    operation["id"], attempt, status,
                    error_code=error.error_code, error_message=error.user_message,
                    existing_values=error.context.get("existing_values"),
                    applied_values=error.context.get("applied_values"),
                    verification_values=error.context.get("verification_values"),
                    screenshot_path=screenshot,
                )
                if error.context.get("audits"):
                    self.database.replace_field_audit(operation["id"], error.context["audits"])
                self.logger.error(
                    "Operation %s failed [%s]: %s | %s",
                    operation["id"], error.error_code,
                    sanitize_for_log(error.user_message), sanitize_for_log(error.technical_message),
                )
                if self.retry_policy.should_retry(error, attempt) and not (cancel_event and cancel_event.is_set()):
                    try:
                        self._navigate()
                    except AutomationError:
                        pass
                    continue
                summary.processed += 1
                if status == "CANCELLED": summary.cancelled += 1
                else: summary.failed += 1
                return
            except Exception as exc:
                error = AutomationError("UNEXPECTED_ERROR", "Operasi gagal karena kesalahan tak terduga.", str(exc))
                screenshot = self.screenshot_service.capture(
                    self.adapter, operation["batch_id"], operation["source_row_number"],
                    self.module.value.casefold(), error.error_code,
                )
                self.database.finish_operation(
                    operation["id"], attempt, "FAILED", error_code=error.error_code,
                    error_message=error.user_message, screenshot_path=screenshot,
                )
                self.logger.exception("Unexpected operation error: %s", sanitize_for_log(str(exc)))
                summary.processed += 1
                summary.failed += 1
                return

    def _navigate(self) -> None:
        if self.module == Module.BPJS_KESEHATAN:
            self.adapter.navigate_to_bpjs_kesehatan()
        else:
            self.adapter.navigate_to_bpjs_data_idn()

