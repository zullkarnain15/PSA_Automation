from __future__ import annotations

import calendar
from datetime import date, datetime
from typing import Any, Callable

import customtkinter as ctk

from .theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from .widgets import secondary_button


MONTH_NAMES = (
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
)
WEEKDAY_NAMES = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")


def month_grid(year: int, month: int) -> list[list[date]]:
    weeks = calendar.Calendar(firstweekday=calendar.MONDAY).monthdatescalendar(year, month)
    while len(weeks) < 6:
        last = weeks[-1][-1]
        weeks.append([date.fromordinal(last.toordinal() + offset) for offset in range(1, 8)])
    return weeks


class CalendarPickerDialog(ctk.CTkToplevel):
    def __init__(
        self,
        parent: Any,
        selected: str,
        on_select: Callable[[str], None],
    ) -> None:
        super().__init__(parent, fg_color=COLORS["background"])
        self.on_select = on_select
        try:
            self.selected_date = datetime.strptime(selected, "%Y-%m-%d").date()
        except ValueError:
            self.selected_date = None
        initial = self.selected_date or date.today()
        self.year, self.month = initial.year, initial.month
        self.title("Pilih Tanggal")
        owner = parent.winfo_toplevel()
        owner.update_idletasks()
        x = owner.winfo_rootx() + max(0, (owner.winfo_width() - 410) // 2)
        y = owner.winfo_rooty() + max(0, (owner.winfo_height() - 430) // 2)
        self.geometry(f"410x430+{x}+{y}")
        self.resizable(False, False)
        self.transient(owner)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _event: self.close())

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=SPACING["md"], pady=(SPACING["md"], 8))
        secondary_button(header, "<", self.previous_month, width=46, height=36).pack(side="left")
        self.month_label = ctk.CTkLabel(
            header, text="", text_color=COLORS["navy"],
            font=(FONT_FAMILY, 16, "bold"),
        )
        self.month_label.pack(side="left", fill="x", expand=True)
        secondary_button(header, ">", self.next_month, width=46, height=36).pack(side="right")

        self.calendar_frame = ctk.CTkFrame(
            self, fg_color=COLORS["surface"], border_width=1,
            border_color=COLORS["border"], corner_radius=RADIUS["md"],
        )
        self.calendar_frame.pack(fill="both", expand=True, padx=SPACING["md"], pady=(0, 10))
        for column, label in enumerate(WEEKDAY_NAMES):
            self.calendar_frame.grid_columnconfigure(column, weight=1)
            ctk.CTkLabel(
                self.calendar_frame, text=label, text_color=COLORS["muted"],
                font=(FONT_FAMILY, 10, "bold"),
            ).grid(row=0, column=column, sticky="ew", padx=2, pady=(8, 4))
        self.day_buttons: list[ctk.CTkButton] = []

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=SPACING["md"], pady=(0, SPACING["md"]))
        secondary_button(footer, "HAPUS TANGGAL", self.clear, width=130).pack(side="left")
        secondary_button(footer, "BATAL", self.close, width=90).pack(side="right")
        self.render_month()
        self.after(20, self._activate)

    def _activate(self) -> None:
        self.deiconify()
        self.attributes("-topmost", True)
        self.lift()
        self.grab_set()
        self.focus_force()
        self.after(120, self._release_topmost)

    def _release_topmost(self) -> None:
        if self.winfo_exists():
            self.attributes("-topmost", False)

    def render_month(self) -> None:
        self.month_label.configure(text=f"{MONTH_NAMES[self.month]} {self.year}")
        for button in self.day_buttons:
            button.destroy()
        self.day_buttons.clear()
        today = date.today()
        for row, week in enumerate(month_grid(self.year, self.month), start=1):
            for column, current in enumerate(week):
                in_month = current.month == self.month
                selected = current == self.selected_date
                is_today = current == today
                button = ctk.CTkButton(
                    self.calendar_frame,
                    text=str(current.day),
                    command=lambda chosen=current: self.choose(chosen),
                    width=42,
                    height=36,
                    corner_radius=RADIUS["sm"],
                    fg_color=COLORS["orange"] if selected else (COLORS["blue_soft"] if is_today else "transparent"),
                    hover_color=COLORS["blue_soft"],
                    text_color=COLORS["navy"] if in_month else COLORS["disabled"],
                    border_width=1 if is_today and not selected else 0,
                    border_color=COLORS["blue"],
                    font=(FONT_FAMILY, 11, "bold" if selected or is_today else "normal"),
                )
                button.grid(row=row, column=column, sticky="nsew", padx=2, pady=2)
                self.day_buttons.append(button)

    def previous_month(self) -> None:
        self.month -= 1
        if self.month == 0:
            self.month, self.year = 12, self.year - 1
        self.render_month()

    def next_month(self) -> None:
        self.month += 1
        if self.month == 13:
            self.month, self.year = 1, self.year + 1
        self.render_month()

    def choose(self, chosen: date) -> None:
        self.on_select(chosen.isoformat())
        self.close()

    def clear(self) -> None:
        self.on_select("")
        self.close()

    def close(self) -> None:
        try:
            self.grab_release()
        except Exception:
            pass
        self.destroy()
