from __future__ import annotations

import queue
import threading
import traceback
from dataclasses import dataclass
from typing import Any, Callable


@dataclass(slots=True)
class TaskEvent:
    kind: str
    payload: Any = None


class CancellationToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    @property
    def event(self) -> threading.Event:
        return self._event

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()


class TaskRunner:
    """Runs work off the Tk thread and communicates only through a queue."""

    def __init__(self) -> None:
        self.events: queue.Queue[TaskEvent] = queue.Queue()
        self._thread: threading.Thread | None = None
        self.token = CancellationToken()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self, target: Callable[[Callable[[int, str], None], threading.Event], Any]) -> None:
        if self.running:
            raise RuntimeError("Pekerjaan lain masih berjalan.")
        self.token = CancellationToken()

        def progress(percent: int, message: str) -> None:
            self.events.put(TaskEvent("progress", (percent, message)))

        def run() -> None:
            try:
                result = target(progress, self.token.event)
                self.events.put(TaskEvent("success", result))
            except Exception as exc:  # technical details are retained for logs only
                self.events.put(TaskEvent("error", (exc, traceback.format_exc())))

        self._thread = threading.Thread(target=run, daemon=True, name="psa-background-task")
        self._thread.start()

