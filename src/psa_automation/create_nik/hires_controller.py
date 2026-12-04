from __future__ import annotations

import queue
import threading

from psa_automation.peoplesoft.browser import PeopleSoftBrowserFactory
from psa_automation.peoplesoft.login import LoginSelectors
from psa_automation.workers import TaskEvent

from .hires_browser import ManageHiresAdapter
from .hires_runner import HireRunner, HireSessionLock
from .photo import default_photo


class HireSessionController:
    def __init__(self, store, settings_service, adapter_factory=None):
        self.store, self.settings_service = store, settings_service
        self.adapter_factory = adapter_factory or self._adapter
        self.events = queue.Queue()
        self.stop_event = threading.Event()
        self._thread = None

    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive())

    @staticmethod
    def _adapter(settings):
        return ManageHiresAdapter(
            PeopleSoftBrowserFactory(headless=False, navigation_timeout_seconds=settings.navigation_timeout,
                                     operation_timeout_seconds=settings.operation_timeout),
            settings.portal_ready_selector, LoginSelectors(portal_ready=settings.portal_ready_selector),
            date_format=settings.create_nik_date_format,
        )

    def start(self, credentials, ids):
        if self.running:
            credentials.clear()
            raise RuntimeError("Create NIK masih berjalan.")
        settings = self.settings_service.load()
        try:
            photo = default_photo(settings)
            if not settings.peoplesoft_base_url:
                raise ValueError("Isi PeopleSoft Base URL pada Settings.")
        except Exception:
            credentials.clear()
            raise
        self.stop_event.clear()

        def work():
            adapter = None
            try:
                with HireSessionLock(self.store.db.path):
                    self.store.recover()
                    adapter = self.adapter_factory(settings)
                    adapter.log = lambda text: self.events.put(TaskEvent("hire_log", text))
                    adapter.open(settings.peoplesoft_base_url)
                    adapter.login(credentials)
                    credentials.clear()
                    adapter.clear_login_password()
                    result = HireRunner(self.store, adapter).run(
                        ids, photo, self.stop_event,
                        lambda hire_id, text: self.events.put(TaskEvent("hire_progress", (hire_id, text))),
                    )
                    self.events.put(TaskEvent("hire_complete", result))
            except Exception as exc:
                self.events.put(TaskEvent("hire_error", str(exc)))
            finally:
                credentials.clear()
                try:
                    if adapter:
                        adapter.close()
                finally:
                    self.events.put(TaskEvent("hire_closed"))
        self._thread = threading.Thread(target=work, daemon=True, name="psa-create-nik-session")
        self._thread.start()

    def stop(self):
        self.stop_event.set()
