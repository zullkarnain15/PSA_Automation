from __future__ import annotations

from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from psa_automation.create_nik.hires_controller import HireSessionController
from psa_automation.create_nik.hires_import import read_manage_hires
from psa_automation.create_nik.hires_store import HireStore
from psa_automation.create_nik.hires_validation import prepare_review
from psa_automation.create_nik.photo import default_photo
from psa_automation.workers import TaskRunner
from .login_panel import CredentialPanel
from .theme import COLORS, FONT_FAMILY
from .widgets import DataTable, primary_button, secondary_button


class ManageHiresDialog(ctk.CTkToplevel):
    def __init__(self, parent, settings_service):
        super().__init__(parent)
        self.parent_page = parent
        self.store = HireStore(parent.database)
        self.settings_service = settings_service
        self.session = HireSessionController(self.store, settings_service)
        self.import_runner = TaskRunner()
        self.title("Create NIK — Manage Hires / Step 1")
        self.geometry("1100x700")
        self.minsize(950, 600)
        self.transient(parent.winfo_toplevel())
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self.close)
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=12, pady=10)
        self.import_button = primary_button(actions, "IMPORT MANAGE HIRES", self.import_excel, width=180)
        self.import_button.pack(side="left", padx=4)
        self.review_button = secondary_button(actions, "REVIEW DATA", self.review, width=120)
        self.review_button.pack(side="left", padx=4)
        self.validate_button = secondary_button(actions, "VALIDASI", self.validate, width=100)
        self.validate_button.pack(side="left", padx=4)
        self.stop_button = secondary_button(actions, "STOP AMAN", self.stop, width=110, state="disabled")
        self.stop_button.pack(side="right", padx=4)
        self.status = ctk.CTkLabel(self, text="Import Excel lalu pilih kandidat untuk validasi dan proses.", anchor="w")
        self.status.pack(fill="x", padx=16)
        self.progress = ctk.CTkProgressBar(self, mode="indeterminate", height=6, progress_color=COLORS["yellow"])
        self.progress.set(0)
        self.progress.pack(fill="x", padx=16, pady=6)
        self.credentials = CredentialPanel(self, settings_service, self.start, compact=True, section_title="PEOPLESOFT — START / LANJUT STEP 1")
        self.credentials.pack(fill="x", side="bottom", padx=12, pady=10)
        review_actions = ctk.CTkFrame(self, fg_color="transparent")
        review_actions.pack(fill="x", side="bottom", padx=12, pady=4)
        ctk.CTkLabel(review_actions, text="Hubungkan review (Nama + Start Date):", font=(FONT_FAMILY, 10)).pack(side="left")
        self.review_choice = ctk.CTkComboBox(review_actions, values=["Pilih baris import"], width=240, state="readonly")
        self.review_choice.pack(side="left", padx=6)
        self.link_button = secondary_button(review_actions, "HUBUNGKAN", self.link, width=110)
        self.link_button.pack(side="left", padx=4)
        self.conflict_button = secondary_button(review_actions, "TINJAU KONFLIK", self.resolve_conflict, width=130)
        self.conflict_button.pack(side="right")
        self.details = ctk.CTkTextbox(self, height=110, wrap="word")
        self.details.pack(fill="x", side="bottom", padx=12, pady=4)
        self.table = DataTable(self, [
            ("name", "Nama", 160), ("start", "Start Date", 95), ("job", "Jabatan", 130),
            ("location", "Lokasi", 120), ("company", "Company", 80),
            ("nik", "NIK (hasil)", 95), ("created", "Create NIK (hasil)", 140),
            ("status", "Status / Checkpoint", 210),
        ])
        self.table.pack(fill="both", expand=True, padx=12, pady=6)
        self.table.tree.configure(selectmode="extended")
        self.table.tree.bind("<<TreeviewSelect>>", self.selected)
        self._poll_id = None
        self.refresh()
        self.poll()

    @property
    def busy(self):
        return self.session.running or self.import_runner.running

    def selected_ids(self):
        return [int(iid) for iid in self.table.tree.selection()]

    def refresh(self):
        selection = self.table.tree.selection()
        if not self.busy:
            for row in self.store.rows():
                if row["candidate_id"]:
                    self.parent_page.service.repair_review_fields(int(row["candidate_id"]))
            self.store.match_reviews()
        self.table.tree.delete(*self.table.tree.get_children())
        for row in self.store.rows():
            self.table.tree.insert("", "end", iid=str(row["id"]), values=(
                row["name"], row["start_date"], row["job"], row["location"], row["company"],
                row["employee_id"] or "—", row["nik_created_at"] or "—",
                f'{row["status"]} / {row["checkpoint"]}',
            ))
        for iid in selection:
            if self.table.tree.exists(iid):
                self.table.tree.selection_add(iid)
        self.update_controls()
        self.parent_page.refresh()

    def update_controls(self):
        state = "disabled" if self.busy else "normal"
        for button in (self.import_button, self.review_button, self.validate_button, self.link_button, self.conflict_button):
            button.configure(state=state)
        self.stop_button.configure(state="normal" if self.session.running else "disabled")
        settings = self.settings_service.load()
        self.credentials.set_context(can_process=bool(self.selected_ids()), busy=self.busy,
                                     settings_ready=bool(settings.peoplesoft_base_url), edge_available=True)

    def show_details(self, text):
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", text)
        self.details.configure(state="disabled")

    def selected(self, _event=None):
        ids = self.selected_ids()
        if len(ids) == 1:
            hire = self.store.get(ids[0])
            matches = self.store.review_matches(hire)
            self.review_choice.configure(values=[str(value) for value in matches] or ["Belum ada review cocok"])
            self.review_choice.set(str(hire["candidate_id"]) if hire["candidate_id"] else "Pilih review")
            self.show_details(hire["message"] or "Pilih REVIEW DATA untuk melengkapi alamat, effective date, Grade, dan Compensation.")
        self.update_controls()

    def import_excel(self):
        if self.busy:
            return
        filename = filedialog.askopenfilename(parent=self, filetypes=[("Manage Hires Excel", "*.xlsx *.xlsm")])
        if not filename:
            return
        self.import_runner.start(lambda progress, cancel: self.store.import_rows(read_manage_hires(Path(filename))))
        self.progress.configure(mode="indeterminate")
        self.progress.start()
        self.update_controls()

    def review(self):
        ids = self.selected_ids()
        if len(ids) != 1:
            messagebox.showinfo("Review", "Pilih satu kandidat.", parent=self)
            return
        hire = self.store.get(ids[0])
        if not hire["candidate_id"]:
            messagebox.showinfo("Review", "Hubungkan kandidat review yang cocok terlebih dahulu. Ekstraksi dilakukan dari halaman Create NIK.", parent=self)
            return
        from .pages.create_nik_page import ReviewDetailDialog
        dialog = ReviewDetailDialog(self, self.parent_page.service, hire["candidate_id"], self.refresh)
        dialog.wait_window()
        self.grab_set()

    def link(self):
        ids = self.selected_ids()
        try:
            if len(ids) != 1:
                raise ValueError("Pilih satu baris import.")
            self.store.link_review(ids[0], int(self.review_choice.get()))
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Hubungkan Review", str(exc), parent=self)

    def resolve_conflict(self):
        ids = self.selected_ids()
        if len(ids) != 1:
            return
        hire = self.store.get(ids[0])
        if hire["conflict_json"] == "[]":
            return
        if messagebox.askyesno("Konflik Import", f'Data tersimpan: {hire["job"]} / {hire["location"]} / {hire["company"]}\nAlternatif:\n{hire["conflict_json"]}\n\nPertahankan data tersimpan setelah pemeriksaan?', parent=self):
            self.store.resolve_conflict(ids[0], keep_existing=True)
            self.refresh()

    def validate(self):
        messages = []
        for hire_id in self.selected_ids():
            hire = self.store.get(hire_id)
            detail = self.store.db.candidate_detail(hire["candidate_id"]) if hire["candidate_id"] else None
            _, errors = prepare_review(hire, detail)
            messages.append(f'{hire["name"]}:\n' + ("\n".join(errors) if errors else "Data siap. Retry tetap memerlukan rekonsiliasi checkpoint PeopleSoft."))
        try:
            default_photo(self.settings_service.load())
        except (ValueError, OSError) as exc:
            messages.append(str(exc))
        self.show_details("\n\n".join(messages) or "Pilih kandidat terlebih dahulu.")
        self.details.focus_set()

    def start(self, credentials):
        ids = self.selected_ids()
        errors = []
        for hire_id in ids:
            hire = self.store.get(hire_id)
            detail = self.store.db.candidate_detail(hire["candidate_id"]) if hire["candidate_id"] else None
            _, issues = prepare_review(hire, detail)
            errors.extend(f'{hire["name"]}: {issue}' for issue in issues)
        if errors or not ids:
            credentials.clear()
            self.credentials.clear_password()
            self.show_details("\n".join(errors) or "Pilih kandidat.")
            self.details.focus_set()
            return
        try:
            self.credentials.persist_username_choice()
            self.session.start(credentials, ids)
            self.progress.configure(mode="indeterminate")
            self.progress.start()
            self.status.configure(text="Membuka sesi PeopleSoft…")
        except Exception as exc:
            credentials.clear()
            self.show_details(str(exc))
        finally:
            self.credentials.clear_password()
            self.update_controls()

    def stop(self):
        self.session.stop()
        self.status.configure(text="Stop diminta; menunggu titik aman dan pencatatan NIK.")

    def poll(self):
        for events in (self.import_runner.events, self.session.events):
            while not events.empty():
                event = events.get_nowait()
                if event.kind == "success":
                    self.status.configure(text=event.payload.summary())
                    self.show_details("\n".join(event.payload.invalid) or "Import selesai.")
                elif event.kind in {"error", "hire_error"}:
                    self.show_details(str(event.payload[0]) if event.kind == "error" else event.payload)
                    self.status.configure(text="Proses memerlukan pemeriksaan.")
                elif event.kind == "hire_progress":
                    self.status.configure(text=event.payload[1][:160])
                elif event.kind == "hire_log":
                    self.show_details(event.payload)
                elif event.kind == "hire_complete":
                    self.status.configure(text="Worker selesai. Periksa status dan catatan setiap kandidat.")
                if event.kind != "hire_log":
                    self.refresh()
        if not self.busy:
            self.progress.stop()
            self.progress.configure(mode="determinate")
            self.progress.set(0)
        self.update_controls()
        self._poll_id = self.after(120, self.poll)

    def close(self):
        if self.busy:
            self.stop()
            messagebox.showinfo("Stop Aman", "Tunggu worker selesai agar checkpoint dapat disimpan.", parent=self)
            return
        if self._poll_id:
            self.after_cancel(self._poll_id)
        self.progress.stop()
        self.grab_release()
        self.destroy()
