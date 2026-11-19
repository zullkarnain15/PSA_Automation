from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .errors import EDGE_UNAVAILABLE, AutomationError


def edge_candidates() -> list[Path]:
    paths: list[Path] = []
    executable = shutil.which("msedge")
    if executable:
        paths.append(Path(executable))
    for env_name in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        root = os.environ.get(env_name)
        if root:
            paths.append(Path(root) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    return paths


def find_installed_edge() -> Path | None:
    return next((path for path in edge_candidates() if path.is_file()), None)


@dataclass(slots=True)
class BrowserResources:
    browser: Any
    context: Any
    page: Any

    def close(self) -> None:
        for resource in (self.page, self.context, self.browser):
            try:
                resource.close()
            except Exception:
                pass


class PeopleSoftBrowserFactory:
    def __init__(
        self,
        *,
        headless: bool = False,
        navigation_timeout_seconds: int = 30,
        operation_timeout_seconds: int = 60,
        disconnected_callback: Callable[[], None] | None = None,
        edge_finder: Callable[[], Path | None] = find_installed_edge,
    ) -> None:
        self.headless = headless
        self.navigation_timeout_ms = navigation_timeout_seconds * 1000
        self.operation_timeout_ms = operation_timeout_seconds * 1000
        self.disconnected_callback = disconnected_callback
        self.edge_finder = edge_finder

    def ensure_edge_available(self) -> Path:
        installed = self.edge_finder()
        if not installed:
            raise EDGE_UNAVAILABLE("msedge.exe was not found in standard installation locations.")
        return installed

    def launch(self, playwright: Any) -> BrowserResources:
        self.ensure_edge_available()
        try:
            browser = playwright.chromium.launch(
                channel="msedge",
                headless=self.headless,
                timeout=self.operation_timeout_ms,
            )
        except Exception as exc:
            raise EDGE_UNAVAILABLE(str(exc)) from exc
        if self.disconnected_callback:
            browser.on("disconnected", lambda *_: self.disconnected_callback())
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        context.set_default_timeout(self.operation_timeout_ms)
        context.set_default_navigation_timeout(self.navigation_timeout_ms)
        page = context.new_page()
        return BrowserResources(browser, context, page)

