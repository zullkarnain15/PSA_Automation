from __future__ import annotations

import queue
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psa_automation.database import Database
from psa_automation.settings import AppSettings, SettingsService
from psa_automation.workers import TaskEvent

from .adapters import SessionAdapter
from .browser import PeopleSoftBrowserFactory, find_installed_edge
from .errors import AutomationError
from .login import CredentialPayload, LoginSelectors
from psa_automation.models import Module
from .operation_runner import OperationRunner
from .playwright_adapter import PlaywrightPeopleSoftAdapter
from .retry import RetryPolicy
from .screenshots import ScreenshotService


@dataclass(slots=True)
class SessionCommand:
    kind: str
    payload: Any = None


class PeopleSoftSessionController:
    """Owns the Playwright adapter for its full lifetime on one background thread."""

    def __init__(
        self,
        database: Database,
        settings_service: SettingsService,
        adapter_factory: Callable[[AppSettings], SessionAdapter] | None = None,
    ) -> None:
        self.database = database
        self.settings_service = settings_service
        self.adapter_factory = adapter_factory or self._real_adapter
        self.events: queue.Queue[TaskEvent] = queue.Queue()
        self.commands: queue.Queue[SessionCommand] = queue.Queue()
        self.cancel_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.session_ready = False
        self.login_opened = False

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @staticmethod
    def edge_available() -> bool:
        return find_installed_edge() is not None

    def _real_adapter(self, settings: AppSettings) -> SessionAdapter:
        factory = PeopleSoftBrowserFactory(
            headless=False,
            navigation_timeout_seconds=settings.navigation_timeout,
            operation_timeout_seconds=settings.operation_timeout,
            disconnected_callback=lambda: self.events.put(TaskEvent("browser_disconnected")),
        )
        return PlaywrightPeopleSoftAdapter(
            factory,
            settings.portal_ready_selector,
            LoginSelectors(
                portal_ready=settings.portal_ready_selector,
            ),
        )

    def start_login(
        self,
        credentials: CredentialPayload | None = None,
        *,
        manual: bool | None = None,
        process_request: dict[str, Any] | None = None,
    ) -> None:
        if self.running:
            if self.login_opened and not self.session_ready:
                return
            raise RuntimeError("Sesi PeopleSoft sudah berjalan.")
        settings = self.settings_service.load()
        self.cancel_event.clear()
        self.session_ready = False
        self.login_opened = False
        use_manual = credentials is None if manual is None else manual

        def work() -> None:
            adapter: SessionAdapter | None = None
            try:
                adapter = self.adapter_factory(settings)
                adapter.open(settings.peoplesoft_base_url)
                self.login_opened = True
                if use_manual:
                    self.events.put(TaskEvent("login_opened", "manual"))
                else:
                    self.events.put(TaskEvent("login_started"))
                    if credentials is None:
                        raise AutomationError("CREDENTIALS_REQUIRED", "Username dan password wajib diisi.")
                    adapter.login(credentials)
                    credentials.clear()
                    clear_field = getattr(adapter, "clear_login_password", None)
                    if callable(clear_field):
                        clear_field()
                    self.session_ready = True
                    self.events.put(TaskEvent("session_ready"))
                    if process_request:
                        self._execute_process(adapter, settings, process_request)
                        return
                while True:
                    command = self.commands.get()
                    if command.kind == "close":
                        break
                    if command.kind == "confirm_login":
                        confirm = getattr(adapter, "confirm_manual_login", None)
                        if callable(confirm):
                            confirm()
                        self.session_ready = True
                        self.events.put(TaskEvent("session_ready"))
                    elif command.kind == "process":
                        if not self.session_ready:
                            raise AutomationError("SESSION_NOT_READY", "Selesaikan login PeopleSoft terlebih dahulu.")
                        self._execute_process(adapter, settings, command.payload)
            except Exception as exc:
                if credentials:
                    credentials.clear()
                if adapter:
                    clear_field = getattr(adapter, "clear_login_password", None)
                    if callable(clear_field):
                        clear_field()
                    if settings.save_screenshot_on_failure and isinstance(exc, AutomationError):
                        ScreenshotService(
                            Path(settings.screenshot_folder) if settings.screenshot_folder else Path("screenshots"), True
                        ).capture(adapter, 0, 0, "login", exc.error_code)
                self.events.put(TaskEvent("session_error", (exc, traceback.format_exc())))
            finally:
                if adapter:
                    adapter.close()
                self.session_ready = False
                self.login_opened = False
                self.events.put(TaskEvent("session_closed"))

        self._thread = threading.Thread(target=work, daemon=True, name="psa-playwright-session")
        self._thread.start()

    def confirm_login(self) -> None:
        self.commands.put(SessionCommand("confirm_login"))

    def _execute_process(self, adapter: SessionAdapter, settings: AppSettings, payload: dict[str, Any]) -> None:
        screenshot_folder = Path(settings.screenshot_folder) if settings.screenshot_folder else Path("screenshots")
        module = payload.get("module", Module.BPJS_KESEHATAN)
        if isinstance(module, str):
            module = Module(module)
        runner = OperationRunner(
            self.database, adapter, RetryPolicy(settings.max_retries),
            ScreenshotService(screenshot_folder, settings.save_screenshot_on_failure),
            settings.conflict_policy, module,
        )
        self.cancel_event.clear()

        def progress(percent: int, message: str, operation: dict[str, Any] | None) -> None:
            self.events.put(TaskEvent("automation_progress", (percent, message, operation)))

        summary = runner.run(
            payload["batch_id"], operation_ids=payload.get("operation_ids"),
            include_failed=payload.get("include_failed", False),
            cancel_event=self.cancel_event, progress=progress,
        )
        self.events.put(TaskEvent("automation_complete", summary))

    def process(
        self, batch_id: int, operation_ids: list[int] | None = None,
        include_failed: bool = False, module: Module = Module.BPJS_KESEHATAN,
    ) -> None:
        self.commands.put(SessionCommand("process", {
            "batch_id": batch_id, "operation_ids": operation_ids,
            "include_failed": include_failed, "module": module,
        }))

    def start_login_and_process(
        self, credentials: CredentialPayload, batch_id: int, module: Module,
        operation_ids: list[int] | None = None,
    ) -> None:
        self.start_login(
            credentials, manual=False,
            process_request={"batch_id": batch_id, "operation_ids": operation_ids, "module": module},
        )

    def stop(self) -> None:
        self.cancel_event.set()

    def close(self) -> None:
        self.cancel_event.set()
        if self.running:
            self.commands.put(SessionCommand("close"))
