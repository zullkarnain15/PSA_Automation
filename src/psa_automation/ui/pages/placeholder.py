from __future__ import annotations

from typing import Any

import customtkinter as ctk

from ..theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from ..widgets import PageHeader


class PlaceholderPage(ctk.CTkFrame):
    def __init__(self, parent: Any, title: str) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        PageHeader(self, title, "Fondasi halaman telah tersedia untuk sprint berikutnya").pack(fill="x", padx=SPACING["lg"], pady=(SPACING["lg"], 12))
        card = ctk.CTkFrame(self, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["lg"])
        card.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(0, SPACING["lg"]))
        ctk.CTkLabel(card, text="UPLOAD DOCUMENT", text_color=COLORS["navy"], font=(FONT_FAMILY, 22, "bold")).place(relx=.5, rely=.43, anchor="center")
        ctk.CTkLabel(card, text="Fitur upload dokumen akan dirinci pada sprint lanjutan.", text_color=COLORS["muted"], font=(FONT_FAMILY, 12)).place(relx=.5, rely=.5, anchor="center")

