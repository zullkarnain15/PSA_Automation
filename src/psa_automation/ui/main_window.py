from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import Any, Callable

import customtkinter as ctk
from PIL import Image

from psa_automation.database import Database
from psa_automation.settings import SettingsService

from .pages import BPJSDataIDNPage, BPJSKesehatanPage, CreateNikPage, DashboardPage, HistoryPage, SettingsPage, UploadDocumentPage
from .theme import COLORS, FONT_FAMILY, SPACING
from .widgets import configure_tree_style


class MainWindow(ctk.CTk):
    NAVIGATION = ("DASHBOARD", "BPJS KESEHATAN", "BPJS DATA IDN", "CREATE EMPLOYEE ID", "UPLOAD DOCUMENT", "HISTORY", "SETTINGS")

    def __init__(
        self,
        database: Database,
        settings_service: SettingsService,
        logo_path: Path,
        *,
        workspace_root: Path | None = None,
        on_workspace_changed: Callable[[Path], Path] | None = None,
    ) -> None:
        super().__init__(fg_color=COLORS["background"])
        self.database, self.settings_service = database, settings_service
        self.title("PSA AUTOMATION")
        icon_path = logo_path.with_suffix(".ico")
        if icon_path.is_file():
            try:
                self.iconbitmap(str(icon_path))
            except tk.TclError:
                pass
        self.geometry("1180x700")
        self.minsize(1000, 640)
        self.after(0, lambda: self.state("zoomed"))
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        configure_tree_style()
        self._build_header(logo_path)
        self.content = ctk.CTkFrame(self, fg_color=COLORS["background"], corner_radius=0)
        self.content.pack(fill="both", expand=True)
        self.pages: dict[str, ctk.CTkFrame] = {
            "DASHBOARD": DashboardPage(self.content, database, lambda: self.show_page("HISTORY")),
            "BPJS KESEHATAN": BPJSKesehatanPage(self.content, database, settings_service, self.refresh_all),
            "BPJS DATA IDN": BPJSDataIDNPage(self.content, database, settings_service, self.refresh_all),
            "CREATE EMPLOYEE ID": CreateNikPage(self.content, workspace_root or Path.cwd(), self.refresh_all),
            "UPLOAD DOCUMENT": UploadDocumentPage(self.content, database, settings_service, self.refresh_all),
            "HISTORY": HistoryPage(
                self.content,
                database,
                settings_service,
                calendar_icon_path=logo_path.parents[1] / "icons" / "calendar-outline.png",
            ),
            "SETTINGS": SettingsPage(
                self.content,
                settings_service,
                workspace_root=workspace_root,
                on_workspace_changed=on_workspace_changed,
            ),
        }
        self.show_page("DASHBOARD")

    def _build_header(self, logo_path: Path) -> None:
        header = ctk.CTkFrame(self, height=82, corner_radius=0, fg_color=COLORS["navy"])
        header.pack(fill="x")
        header.pack_propagate(False)
        brand = ctk.CTkFrame(header, fg_color="transparent", width=280)
        brand.pack(side="left", fill="y", padx=(SPACING["lg"], 12))
        brand.pack_propagate(False)
        if logo_path.exists():
            self.logo_image = ctk.CTkImage(Image.open(logo_path), size=(62, 62))
            ctk.CTkLabel(brand, text="", image=self.logo_image).pack(side="left", pady=9)
        title_box = ctk.CTkFrame(brand, fg_color="transparent")
        title_box.pack(side="left", padx=10, pady=15)
        ctk.CTkLabel(title_box, text="PSA", text_color=COLORS["surface"], font=(FONT_FAMILY, 24, "bold")).pack(anchor="w")
        ctk.CTkLabel(
            title_box,
            text="Personnel System Assistant",
            text_color=COLORS["yellow"],
            font=(FONT_FAMILY, 11, "bold"),
        ).pack(anchor="w")
        nav = ctk.CTkFrame(header, fg_color="transparent")
        nav.pack(side="right", fill="both", expand=True, padx=(0, SPACING["lg"]))
        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        for index, label in enumerate(self.NAVIGATION):
            nav.grid_columnconfigure(index, weight=1)
            button = ctk.CTkButton(
                nav, text=label, height=42, corner_radius=6, fg_color="transparent", hover_color=COLORS["blue"],
                text_color=COLORS["surface"], font=(FONT_FAMILY, 11, "bold"), command=lambda name=label: self.show_page(name),
            )
            button.grid(row=0, column=index, sticky="ew", padx=3, pady=20)
            button.bind("<FocusIn>", lambda _event, b=button: b.configure(border_width=2, border_color=COLORS["focus"]))
            button.bind("<FocusOut>", lambda _event, b=button: b.configure(border_width=0))
            self.nav_buttons[label] = button

    def show_page(self, name: str) -> None:
        for page in self.pages.values():
            page.pack_forget()
        page = self.pages[name]
        page.pack(fill="both", expand=True)
        for label, button in self.nav_buttons.items():
            button.configure(fg_color=COLORS["blue"] if label == name else "transparent", text_color=COLORS["yellow"] if label == name else COLORS["surface"])
        refresh = getattr(page, "refresh", None)
        if callable(refresh):
            refresh()

    def refresh_all(self) -> None:
        for page in self.pages.values():
            refresh = getattr(page, "refresh", None)
            if callable(refresh):
                refresh()

    def destroy(self) -> None:
        for page in getattr(self, "pages", {}).values():
            shutdown = getattr(page, "shutdown", None)
            if callable(shutdown):
                shutdown()
        super().destroy()

