from __future__ import annotations

from typing import Any, Callable

import customtkinter as ctk

from psa_automation.database import Database

from ..theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from ..widgets import DataTable, PageHeader, StatCard, secondary_button


class DashboardPage(ctk.CTkFrame):
    def __init__(self, parent: Any, database: Database, open_history: Callable[[], None]) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.database = database
        PageHeader(self, "DASHBOARD", "Ringkasan batch dan status operasional dari SQLite").pack(fill="x", padx=SPACING["lg"], pady=(SPACING["lg"], 14))
        cards = ctk.CTkFrame(self, fg_color="transparent", height=96)
        cards.pack(fill="x", padx=SPACING["lg"])
        accents = [COLORS["blue"], COLORS["yellow"], COLORS["orange"], COLORS["success"], COLORS["success"], COLORS["yellow"], COLORS["danger"], COLORS["danger"]]
        self.cards: dict[str, StatCard] = {}
        for index, (label, accent) in enumerate(zip(("TOTAL DATA", "PENDING", "PROCESSING", "SUCCESS", "NO CHANGE", "CONFLICT", "FAILED", "VALIDATION FAILED"), accents)):
            cards.grid_columnconfigure(index, weight=1)
            card = StatCard(cards, label, accent)
            card.grid(row=0, column=index, sticky="nsew", padx=3)
            self.cards[label] = card
        batch_card = ctk.CTkFrame(self, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], corner_radius=RADIUS["md"])
        batch_card.pack(fill="x", padx=SPACING["lg"], pady=SPACING["md"])
        info = ctk.CTkFrame(batch_card, fg_color="transparent")
        info.pack(side="left", fill="x", expand=True, padx=SPACING["md"], pady=12)
        self.batch_title = ctk.CTkLabel(info, text="Belum ada batch", text_color=COLORS["navy"], font=(FONT_FAMILY, 15, "bold"))
        self.batch_title.pack(anchor="w")
        self.batch_meta = ctk.CTkLabel(info, text="Import file Excel untuk memulai.", text_color=COLORS["muted"], font=(FONT_FAMILY, 11))
        self.batch_meta.pack(anchor="w", pady=(3, 7))
        self.progress = ctk.CTkProgressBar(info, progress_color=COLORS["blue"], fg_color=COLORS["surface_alt"], height=9)
        self.progress.set(0)
        self.progress.pack(fill="x")
        secondary_button(batch_card, "LIHAT DETAIL", open_history, width=130).pack(side="right", padx=SPACING["md"])
        self.module_label = ctk.CTkLabel(self, text="PROGRESS MODUL", text_color=COLORS["navy"], font=(FONT_FAMILY, 11, "bold"))
        self.module_label.pack(anchor="w", padx=SPACING["lg"], pady=(0, 6))
        ctk.CTkLabel(self, text="RECORD TERBARU", text_color=COLORS["navy"], font=(FONT_FAMILY, 12, "bold")).pack(anchor="w", padx=SPACING["lg"], pady=(0, 8))
        self.table = DataTable(self, [("row", "BARIS", 70), ("nik", "NIK", 150), ("name", "NAMA", 240), ("module", "MODUL", 190), ("status", "STATUS", 150), ("reason", "RINGKASAN", 350)])
        self.table.pack(fill="both", expand=True, padx=SPACING["lg"], pady=(0, SPACING["lg"]))

    def refresh(self) -> None:
        for label, value in self.database.full_dashboard_stats().items():
            self.cards[label].set(value)
        progress = self.database.module_progress()
        parts = []
        for module, values in progress.items():
            parts.append(f"{module}: {values['complete']}/{values['total']} selesai, {values['pending']} pending, {values['failed']} perlu review")
        self.module_label.configure(text="   |   ".join(parts))
        batch = self.database.latest_batch()
        if not batch:
            self.table.replace([])
            return
        self.batch_title.configure(text=batch["source_filename"])
        self.batch_meta.configure(text=f"{batch['selected_module']}  •  {batch['imported_at']}  •  {batch['valid_rows']} valid / {batch['invalid_rows']} invalid")
        complete, total = self.database.batch_progress(batch["id"])
        self.progress.set(complete / total if total else 0)
        rows = self.database.batch_rows(batch["id"], limit=12)
        self.table.replace([[item["source_row_number"], item.get("nik_value") or item["normalized_data"].get("nik", "-"), item["normalized_data"].get("nama", "—"), item["module"], item["status"], item["error_message"] or "Siap diproses"] for item in rows])

