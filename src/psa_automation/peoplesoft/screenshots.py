from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path


def safe_screenshot_filename(batch_id: int, source_row: int, module: str, error_code: str, now: datetime | None = None) -> str:
    timestamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    safe_module = re.sub(r"[^a-z0-9_]+", "_", module.casefold()).strip("_")
    safe_error = re.sub(r"[^a-z0-9_]+", "_", error_code.casefold()).strip("_")
    return f"batch_{batch_id}_row_{source_row}_{safe_module}_{safe_error}_{timestamp}.png"


class ScreenshotService:
    def __init__(self, folder: Path, enabled: bool = True) -> None:
        self.folder = folder
        self.enabled = enabled

    def capture(self, adapter: object, batch_id: int, source_row: int, module: str, error_code: str) -> str | None:
        if not self.enabled:
            return None
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / safe_screenshot_filename(batch_id, source_row, module, error_code)
        try:
            adapter.screenshot(str(path))
            return str(path)
        except Exception:
            return None

