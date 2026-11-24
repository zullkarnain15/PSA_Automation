from __future__ import annotations

from dataclasses import replace
from typing import Any, Callable

import customtkinter as ctk

from psa_automation.peoplesoft import CredentialPayload
from psa_automation.settings import SettingsService

from .theme import COLORS, FONT_FAMILY, RADIUS, SPACING
from .widgets import primary_button, secondary_button


class CredentialPanel(ctk.CTkFrame):
    """Reusable credential input; passwords are always kept in memory only."""

    def __init__(
        self,
        parent: Any,
        settings_service: SettingsService,
        process_callback: Callable[[CredentialPayload], None],
        *,
        compact: bool = False,
        section_title: str = "",
        always_remember_username: bool = False,
    ) -> None:
        super().__init__(
            parent, fg_color=COLORS["surface"], border_width=1,
            border_color=COLORS["border"], corner_radius=RADIUS["md"],
        )
        self.settings_service = settings_service
        self.process_callback = process_callback
        self.always_remember_username = always_remember_username
        settings = settings_service.load()
        remember_username = settings.remember_username or always_remember_username
        self.username_var = ctk.StringVar(value=settings.remembered_username if remember_username else "")
        self.password_var = ctk.StringVar(value="")
        self.remember_var = ctk.BooleanVar(value=remember_username)
        self._can_process = self._settings_ready = self._edge_available = False
        self._busy = False
        control_height = 28 if compact else 34
        label_size = 9 if compact else 10
        field_padding = (1, 4) if compact else (2, 7)
        button_font = (FONT_FAMILY, 10 if compact else 12, "bold")
        label_row = 1 if section_title else 0
        field_row = label_row + 1
        error_row = field_row + 1

        if section_title:
            ctk.CTkLabel(
                self,
                text=section_title,
                height=16,
                text_color=COLORS["navy"],
                font=(FONT_FAMILY, 10, "bold"),
            ).grid(row=0, column=0, columnspan=4, sticky="w", padx=10, pady=(3, 0))

        ctk.CTkLabel(self, text="USERNAME", text_color=COLORS["text"], font=(FONT_FAMILY, label_size, "bold")).grid(row=label_row, column=0, sticky="w", padx=(10, 6), pady=(2 if compact else 6, 0))
        ctk.CTkLabel(self, text="PASSWORD", text_color=COLORS["text"], font=(FONT_FAMILY, label_size, "bold")).grid(row=label_row, column=1, sticky="w", padx=6, pady=(2 if compact else 6, 0))
        self.username_entry = ctk.CTkEntry(self, textvariable=self.username_var, height=control_height, width=220)
        self.username_entry.grid(row=field_row, column=0, sticky="ew", padx=(10, 6), pady=field_padding)
        password_box = ctk.CTkFrame(self, fg_color="transparent")
        password_box.grid(row=field_row, column=1, sticky="ew", padx=6, pady=field_padding)
        self.password_entry = ctk.CTkEntry(password_box, textvariable=self.password_var, show="*", height=control_height)
        self.password_entry.pack(side="left", fill="x", expand=True)
        self.toggle_button = secondary_button(password_box, "TAMPILKAN", self.toggle_password, width=88, height=control_height, font=button_font)
        self.toggle_button.pack(side="left", padx=(5, 0))
        self.remember_checkbox = ctk.CTkCheckBox(
            self, text="Ingat username", variable=self.remember_var, width=130,
            text_color=COLORS["text"], fg_color=COLORS["blue"], hover_color=COLORS["blue_hover"],
            font=(FONT_FAMILY, label_size),
        )
        self.remember_checkbox.grid(row=field_row, column=2, padx=6)
        if always_remember_username:
            self.remember_checkbox.grid_remove()
        self.process_button = primary_button(
            self, "LOGIN & PROSES", self.submit, width=145, height=control_height,
            font=button_font, state="disabled",
        )
        self.process_button.grid(row=field_row, column=3, padx=(4, 10))
        self.error_label = ctk.CTkLabel(self, text="", height=16, text_color=COLORS["danger"], font=(FONT_FAMILY, 9))
        self.error_label.grid(row=error_row, column=0, columnspan=4, sticky="w", padx=10, pady=(0, 3))
        self.error_label.grid_remove()
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)
        self.username_var.trace_add("write", lambda *_: self._update_state())
        self.password_var.trace_add("write", lambda *_: self._update_state())
        self.password_entry.bind("<Return>", lambda _event: self.submit())

    def toggle_password(self) -> None:
        visible = self.password_entry.cget("show") == ""
        self.password_entry.configure(show="*" if visible else "")
        self.toggle_button.configure(text="TAMPILKAN" if visible else "SEMBUNYIKAN")

    def set_context(
        self, *, can_process: bool, busy: bool, edge_available: bool,
        settings_ready: bool,
    ) -> None:
        self._can_process = can_process
        self._busy = busy
        self._edge_available = edge_available
        self._settings_ready = settings_ready
        self._update_state()

    def _update_state(self) -> None:
        credentials_ready = bool(self.username_var.get().strip() and self.password_var.get())
        process_ready = (
            credentials_ready and self._can_process and self._edge_available
            and self._settings_ready and not self._busy
        )
        self.process_button.configure(state="normal" if process_ready else "disabled")

    def submit(self) -> None:
        if self.process_button.cget("state") == "disabled":
            return
        username = self.username_var.get().strip()
        password = self.password_var.get()
        if not username:
            self.set_error("Username wajib diisi.")
            self.username_entry.focus_set()
            return
        if not password:
            self.set_error("Password wajib diisi.")
            self.password_entry.focus_set()
            return
        self.set_error("")
        self.process_callback(CredentialPayload(username, password))

    def set_error(self, message: str) -> None:
        self.error_label.configure(text=message)
        if message:
            self.error_label.grid()
        else:
            self.error_label.grid_remove()

    def clear_password(self) -> None:
        self.password_var.set("")
        self.password_entry.configure(show="*")
        self.toggle_button.configure(text="TAMPILKAN")

    def persist_username_choice(self) -> None:
        settings = self.settings_service.load()
        remember_username = self.always_remember_username or self.remember_var.get()
        updated = replace(
            settings,
            remembered_username=self.username_var.get().strip() if remember_username else "",
            remember_username=remember_username,
        )
        try:
            self.settings_service.save(updated)
        except ValueError:
            pass

