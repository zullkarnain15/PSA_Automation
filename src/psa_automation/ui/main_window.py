from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import Any, Callable

import customtkinter as ctk
from PIL import Image

from psa_automation.database import Database
from psa_automation.settings import SettingsService

from .pages import BPJSDataIDNPage, BPJSKesehatanPage, CreateNikPage, DashboardPage, HistoryPage, IdCardGeneratorPage, SettingsPage, UploadDocumentPage
from .theme import COLORS, FONT_FAMILY, SPACING
from .widgets import configure_tree_style


class _NavigationTooltip:
    """Small PSA-styled tooltip for navigation items that need extra context."""

    def __init__(self, widget: ctk.CTkButton, text: str) -> None:
        self.widget = widget
        self.text = text
        self.window: tk.Toplevel | None = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")

    def _show(self, _event: Any = None) -> None:
        if self.window is not None:
            return
        x = self.widget.winfo_rootx()
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 5
        self.window = tk.Toplevel(self.widget)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.geometry(f"+{x}+{y}")
        tk.Label(
            self.window,
            text=self.text,
            background=COLORS["navy"],
            foreground=COLORS["surface"],
            relief="solid",
            borderwidth=1,
            padx=8,
            pady=5,
            font=(FONT_FAMILY, 9),
        ).pack()

    def _hide(self, _event: Any = None) -> None:
        if self.window is not None:
            self.window.destroy()
            self.window = None


class MainWindow(ctk.CTk):
    IDCRAFT_PAGE_ID = "ID CARD GENERATOR"
    NAVIGATION = (
        ("DASHBOARD", "DASHBOARD"),
        ("BPJS KESEHATAN", "BPJS KESEHATAN"),
        ("BPJS DATA IDN", "BPJS DATA IDN"),
        ("CREATE EMPLOYEE ID", "CREATE EMPLOYEE ID"),
        ("UPLOAD DOCUMENT", "UPLOAD DOCUMENT"),
        (IDCRAFT_PAGE_ID, "IDCraft Studio"),
        ("HISTORY", "HISTORY"),
        ("SETTINGS", "SETTINGS"),
    )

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
            "CREATE EMPLOYEE ID": CreateNikPage(self.content, workspace_root or Path.cwd(), self.refresh_all, settings_service),
            "UPLOAD DOCUMENT": UploadDocumentPage(self.content, database, settings_service, self.refresh_all),
            self.IDCRAFT_PAGE_ID: IdCardGeneratorPage(self.content, database, workspace_root or Path.cwd()),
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
        header = ctk.CTkFrame(self, height=60, corner_radius=0, fg_color=COLORS["navy"])
        header.pack(fill="x")
        header.pack_propagate(False)
        brand = ctk.CTkFrame(header, fg_color="transparent", width=240)
        brand.pack(side="left", fill="y", padx=(SPACING["md"], 10))
        brand.pack_propagate(False)
        if logo_path.exists():
            self.logo_image = ctk.CTkImage(Image.open(logo_path), size=(44, 44))
            ctk.CTkLabel(brand, text="", image=self.logo_image).pack(side="left", pady=8)
        title_box = ctk.CTkFrame(brand, fg_color="transparent")
        title_box.pack(side="left", padx=8, pady=8)
        ctk.CTkLabel(title_box, text="PSA", text_color=COLORS["surface"], font=(FONT_FAMILY, 19, "bold")).pack(anchor="w")
        ctk.CTkLabel(
            title_box,
            text="Personnel System Assistant",
            text_color=COLORS["yellow"],
            font=(FONT_FAMILY, 9, "bold"),
        ).pack(anchor="w")
        nav = ctk.CTkFrame(header, fg_color="transparent")
        nav.pack(side="right", fill="both", expand=True, padx=(0, SPACING["lg"]))
        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        self.navigation_tooltips: list[_NavigationTooltip] = []
        self.idcraft_nav_icon: ctk.CTkImage | None = None
        id_card_icon_path = logo_path.parents[1] / "icons" / "id-card-outline.png"
        if id_card_icon_path.is_file():
            with Image.open(id_card_icon_path) as icon:
                self.idcraft_nav_icon = ctk.CTkImage(icon.convert("RGBA").copy(), size=(16, 16))
        for index, (page_id, label) in enumerate(self.NAVIGATION):
            nav.grid_columnconfigure(index, weight=1)
            icon = self.idcraft_nav_icon if page_id == self.IDCRAFT_PAGE_ID else None
            button = ctk.CTkButton(
                nav, text=label, height=34, corner_radius=6, fg_color="transparent", hover_color=COLORS["blue"],
                text_color=COLORS["surface"], font=(FONT_FAMILY, 10, "bold"), image=icon,
                compound="left", command=lambda name=page_id: self.show_page(name),
            )
            button.grid(row=0, column=index, sticky="ew", padx=2, pady=13)
            button.bind("<FocusIn>", lambda _event, b=button: b.configure(border_width=2, border_color=COLORS["focus"]))
            button.bind("<FocusOut>", lambda _event, b=button: b.configure(border_width=0))
            self.nav_buttons[page_id] = button
            if page_id == self.IDCRAFT_PAGE_ID:
                self.navigation_tooltips.append(
                    _NavigationTooltip(
                        button,
                        "IDCraft Studio — Photo Processing, Template Manager, Generate & Print, dan Production History",
                    )
                )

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
        create_page = getattr(self, "pages", {}).get("CREATE EMPLOYEE ID")
        hires = getattr(create_page, "hires_dialog", None)
        if hires and hires.winfo_exists() and hires.busy:
            hires.session.stop()
            hires.status.configure(text="Menutup aplikasi setelah worker berhenti dan checkpoint tersimpan…")
            self.after(200, self.destroy)
            return
        for page in getattr(self, "pages", {}).values():
            shutdown = getattr(page, "shutdown", None)
            if callable(shutdown):
                shutdown()
        super().destroy()

