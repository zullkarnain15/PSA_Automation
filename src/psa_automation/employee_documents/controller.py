from __future__ import annotations

import queue
import threading
import traceback
from collections.abc import Callable
from typing import Any

from psa_automation.database import Database
from psa_automation.peoplesoft.browser import PeopleSoftBrowserFactory
from psa_automation.peoplesoft.login import CredentialPayload, LoginSelectors
from psa_automation.settings import AppSettings, SettingsService
from psa_automation.workers import TaskEvent

from .peoplesoft import EmployeeDocumentPeopleSoftAdapter
from .runner import DocumentUploadRunner


class UploadSessionController:
    def __init__(
        self,
        database: Database,
        settings_service: SettingsService,
        adapter_factory: Callable[[AppSettings], Any] | None = None,
    ) -> None:
        self.database = database
        self.settings_service = settings_service
        self.adapter_factory = adapter_factory or self._real_adapter
        self.events: queue.Queue[TaskEvent] = queue.Queue()
        self.pause_event = threading.Event()
        self.stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @staticmethod
    def _real_adapter(settings: AppSettings) -> EmployeeDocumentPeopleSoftAdapter:
        browser = PeopleSoftBrowserFactory(
            headless=False,
            navigation_timeout_seconds=settings.navigation_timeout,
            operation_timeout_seconds=settings.operation_timeout,
        )
        return EmployeeDocumentPeopleSoftAdapter(
            browser,
            settings.portal_ready_selector,
            LoginSelectors(portal_ready=settings.portal_ready_selector),
        )

    def start(self, credentials: CredentialPayload, batch_id: int) -> None:
        if self.running:
            credentials.clear()
            raise RuntimeError("Upload Employee Document masih berjalan.")
        settings = self.settings_service.load()
        self.pause_event.clear()
        self.stop_event.clear()

        def work() -> None:
            adapter: Any = None
            try:
                adapter = self.adapter_factory(settings)
                adapter.open(settings.peoplesoft_base_url)
                adapter.login(credentials)
                credentials.clear()
                adapter.clear_login_password()
                self.events.put(TaskEvent("session_ready"))
                runner = DocumentUploadRunner(self.database, adapter)

                def progress(percent: int, message: str) -> None:
                    self.events.put(TaskEvent("automation_progress", (percent, message)))

                summary = runner.run(
                    batch_id,
                    pause_event=self.pause_event,
                    stop_event=self.stop_event,
                    progress=progress,
                )
                self.events.put(TaskEvent("automation_complete", summary))
            except Exception as exc:
                credentials.clear()
                self.events.put(TaskEvent("session_error", (exc, traceback.format_exc())))
            finally:
                if adapter:
                    adapter.close()
                self.events.put(TaskEvent("session_closed"))

        self._thread = threading.Thread(target=work, daemon=True, name="psa-upload-session")
        self._thread.start()

    def pause(self) -> None:
        self.pause_event.set()

    def resume(self) -> None:
        self.pause_event.clear()

    def stop(self) -> None:
        self.stop_event.set()
        self.pause_event.clear()

    def close(self) -> None:
        self.stop()
