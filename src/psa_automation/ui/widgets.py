from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

import customtkinter as ctk

from .theme import COLORS, FONT_FAMILY, RADIUS, SPACING


def primary_button(parent: Any, text: str, command: Any, **kwargs: Any) -> ctk.CTkButton:
    options = {
        "text": text, "command": command, "height": 40, "corner_radius": RADIUS["sm"],
        "fg_color": COLORS["orange"], "hover_color": COLORS["orange_hover"],
        "text_color": COLORS["navy"], "font": (FONT_FAMILY, 12, "bold"),
    }
    options.update(kwargs)
    button = ctk.CTkButton(parent, **options)
    _focus_ring(button)
    return button


def secondary_button(parent: Any, text: str, command: Any, **kwargs: Any) -> ctk.CTkButton:
    options = {
        "text": text, "command": command, "height": 40, "corner_radius": RADIUS["sm"],
        "fg_color": COLORS["blue"], "hover_color": COLORS["blue_hover"],
        "text_color": COLORS["surface"], "font": (FONT_FAMILY, 12, "bold"),
    }
    options.update(kwargs)
    button = ctk.CTkButton(parent, **options)
    _focus_ring(button)
    return button


def _focus_ring(button: ctk.CTkButton) -> None:
    button.bind("<FocusIn>", lambda _event: button.configure(border_width=2, border_color=COLORS["focus"]))
    button.bind("<FocusOut>", lambda _event: button.configure(border_width=0))


class PageHeader(ctk.CTkFrame):
    def __init__(self, parent: Any, title: str, subtitle: str, *, compact: bool = False) -> None:
        super().__init__(parent, fg_color="transparent")
        title_label = ctk.CTkLabel(
            self, text=title, text_color=COLORS["navy"], font=(FONT_FAMILY, 25, "bold")
        )
        subtitle_label = ctk.CTkLabel(
            self, text=subtitle, text_color=COLORS["muted"], font=(FONT_FAMILY, 12)
        )
        if compact:
            title_label.pack(side="left", anchor="w")
            subtitle_label.pack(side="left", anchor="w", padx=(14, 0))
        else:
            title_label.pack(anchor="w")
            subtitle_label.pack(anchor="w", pady=(2, 0))


class StatCard(ctk.CTkFrame):
    def __init__(self, parent: Any, label: str, accent: str, *, compact: bool = False, dense: bool = False) -> None:
        card_height = 42 if dense else (60 if compact else 78)
        body_height = 32 if dense else (48 if compact else 74)
        body_padding = 2 if dense else (6 if compact else 12)
        value_size = 16 if dense else (20 if compact else 24)
        super().__init__(parent, height=card_height, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        self.pack_propagate(False)
        ctk.CTkFrame(self, width=5, fg_color=accent, corner_radius=2).pack(side="left", fill="y")
        body = ctk.CTkFrame(self, fg_color="transparent", height=body_height)
        body.pack(side="left", fill="both", expand=True, padx=SPACING["sm"] if dense else SPACING["md"], pady=body_padding)
        label_widget = ctk.CTkLabel(body, text=label, text_color=COLORS["muted"], font=(FONT_FAMILY, 9 if dense else 10, "bold"))
        self.value = ctk.CTkLabel(body, text="0", text_color=COLORS["navy"], font=(FONT_FAMILY, value_size, "bold"))
        if dense:
            label_widget.pack(side="left", anchor="w")
            self.value.pack(side="right", anchor="e")
        else:
            label_widget.pack(anchor="w")
            self.value.pack(anchor="w")

    def set(self, value: int) -> None:
        self.value.configure(text=f"{value:,}".replace(",", "."))


def configure_tree_style() -> None:
    style = ttk.Style()
    style.theme_use("clam")
    style.configure(
        "PSA.Treeview", background=COLORS["surface"], fieldbackground=COLORS["surface"],
        foreground=COLORS["text"], rowheight=31, borderwidth=0, font=(FONT_FAMILY, 10),
    )
    style.configure(
        "PSA.Treeview.Heading", background=COLORS["navy"], foreground=COLORS["surface"],
        relief="flat", font=(FONT_FAMILY, 10, "bold"), padding=(8, 9),
    )
    style.map(
        "PSA.Treeview",
        background=[("selected", COLORS["purple"])],
        foreground=[("selected", COLORS["surface"])],
    )


class DataTable(ctk.CTkFrame):
    def __init__(self, parent: Any, columns: list[tuple[str, str, int]]) -> None:
        super().__init__(parent, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["sm"])
        keys = [item[0] for item in columns]
        self.tree = ttk.Treeview(self, columns=keys, show="headings", style="PSA.Treeview")
        for key, heading, width in columns:
            self.tree.heading(key, text=heading)
            self.tree.column(key, width=width, minwidth=60, anchor="w", stretch=True)
        vertical = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        horizontal = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(1, 0), pady=(1, 0))
        vertical.grid(row=0, column=1, sticky="ns", pady=(1, 0))
        horizontal.grid(row=1, column=0, sticky="ew", padx=(1, 0), pady=(0, 1))

    def replace(self, values: list[list[Any]]) -> None:
        self.tree.delete(*self.tree.get_children())
        for index, row in enumerate(values):
            self.tree.insert("", "end", values=row, tags=("even" if index % 2 == 0 else "odd",))
        self.tree.tag_configure("even", background=COLORS["surface"])
        self.tree.tag_configure("odd", background=COLORS["surface_alt"])

