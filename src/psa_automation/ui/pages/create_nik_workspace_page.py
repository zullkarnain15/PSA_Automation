from __future__ import annotations

import base64
import html
import json
import os
import re
import subprocess
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from urllib.parse import quote
import webbrowser

import customtkinter as ctk

from psa_automation.create_nik import CreateNikDatabase, CreateNikService
from psa_automation.create_nik.hires_controller import HireSessionController
from psa_automation.create_nik.hires_import import read_manage_hires
from psa_automation.create_nik.photo import default_photo
from psa_automation.create_nik.models import FIELD_ORDER
from psa_automation.create_nik.workspace import CandidateWorkspace
from psa_automation.workers import TaskRunner
from ..login_panel import CredentialPanel
from ..theme import COLORS
from ..widgets import DataTable, primary_button, secondary_button
from .create_nik_page import ReviewDetailDialog, DatePickerField, FIELD_LABELS


BRANCH_EMAIL_SUBJECT = 'Informasi NIK Karyawan Baru'
EMAIL_TABLE_TOKEN = '{{TABLE}}'
DEFAULT_EMAIL_BODY = f'''Dear Bapak/Ibu,

Dengan hormat,

Berikut kami informasikan NIK karyawan baru sebagai berikut:

{EMAIL_TABLE_TOKEN}

Best regards,
Personnel Dept.'''


def build_employee_table(rows):
    """Render selected employees as a styled HTML email table."""
    headers = ('No', 'Nama Karyawan', 'NIK', 'Cabang')
    data = []
    for index, row in enumerate(rows, start=1):
        values = (
            str(index),
            str(row.get('name') or row.get('employee_id') or 'Karyawan tanpa nama'),
            str(row.get('nik') or row.get('employee_id') or '-'),
            str(row.get('branch') or row.get('location') or row.get('company') or 'Cabang belum ditentukan'),
        )
        data.append(tuple(html.escape(value.replace('\r', ' ').replace('\n', ' ').strip()) for value in values))
    header_html = ''.join(
        f'<th style="background:#071D49;color:#FFFFFF;border:1px solid #CBD5E1;padding:8px 10px;text-align:left;">{html.escape(header)}</th>'
        for header in headers
    )
    row_html = []
    for index, row in enumerate(data):
        background = '#FFFFFF' if index % 2 == 0 else '#F4F7FB'
        cells = ''.join(
            f'<td style="background:{background};border:1px solid #CBD5E1;padding:8px 10px;">{value}</td>'
            for value in row
        )
        row_html.append(f'<tr>{cells}</tr>')
    return (
        '<table style="border-collapse:collapse;width:100%;font-family:Segoe UI,Arial,sans-serif;'
        'font-size:10pt;margin:12px 0;">'
        f'<thead><tr>{header_html}</tr></thead>'
        f'<tbody>{"".join(row_html)}</tbody>'
        '</table>'
    )


def build_branch_email(rows, subject=BRANCH_EMAIL_SUBJECT, body_template=DEFAULT_EMAIL_BODY):
    """Build an Outlook HTML draft without filling To, Cc, or Bcc."""
    table = build_employee_table(rows)
    body = html.escape(body_template).replace('\n', '<br>\n').replace(EMAIL_TABLE_TOKEN, table)
    if EMAIL_TABLE_TOKEN not in body_template:
        body = f'{body}<br><br>{table}'
    return subject.strip() or BRANCH_EMAIL_SUBJECT, f'<div style="font-family:Segoe UI,Arial,sans-serif;font-size:10pt;">{body}</div>'


def html_to_plain_text(value):
    """Keep the fallback mail handler readable when Outlook is unavailable."""
    text = re.sub(r'<br\s*/?>', '\n', value, flags=re.IGNORECASE)
    text = re.sub(r'</(?:div|p|tr)>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'<[^>]+>', '', text)
    return html.unescape(text).strip()


def open_outlook_draft(subject, body):
    """Open a new Outlook desktop draft, falling back only when Outlook is unavailable."""
    if os.name == 'nt':
        try:
            import win32com.client  # Optional dependency provided by some Outlook installs.

            outlook = win32com.client.Dispatch('Outlook.Application')
            draft = outlook.CreateItem(0)
            draft.Subject = subject
            draft.HTMLBody = body
            draft.Display(False)
            return
        except Exception:
            # Keep the feature usable when pywin32 or the Outlook COM server is unavailable.
            pass
        try:
            encode = lambda value: base64.b64encode(value.encode('utf-16le')).decode('ascii')
            subject64, body64 = encode(subject), encode(body)
            script = (
                "$encoding=[Text.Encoding]::Unicode;"
                f"$subject=$encoding.GetString([Convert]::FromBase64String('{subject64}'));"
                f"$body=$encoding.GetString([Convert]::FromBase64String('{body64}'));"
                "$outlook=New-Object -ComObject Outlook.Application;"
                "$draft=$outlook.CreateItem(0);$draft.Subject=$subject;$draft.HTMLBody=$body;"
                "$draft.Display($false)"
            )
            subprocess.Popen(
                ['powershell.exe', '-NoProfile', '-WindowStyle', 'Hidden', '-Command', script],
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            return
        except Exception:
            pass
    mailto = f'mailto:?subject={quote(subject)}&body={quote(html_to_plain_text(body))}'
    if os.name == 'nt':
        os.startfile(mailto)
    else:
        webbrowser.open(mailto)


def filter_rows(rows, search='', status='Semua status', date_field='start_date', date_from='', date_to=''):
    """Inclusive dates; never guess an ambiguous format entered by a user."""
    start = datetime.strptime(date_from,'%d/%m/%Y').date().isoformat() if date_from.strip() else ''
    end = datetime.strptime(date_to,'%d/%m/%Y').date().isoformat() if date_to.strip() else ''
    if start and end and start>end:
        raise ValueError('Tanggal awal harus sebelum atau sama dengan tanggal akhir.')
    result = []
    for row in rows:
        if search.casefold().strip() not in ' '.join(str(row.get(k) or '') for k in ('name','employee_id','job','location','company')).casefold():
            continue
        if status!='Semua status' and status not in row['display_status']:
            continue
        value = str(row.get(date_field) or '')[:10]
        if (start or end) and not value:
            continue
        if start and value<start or end and value>end:
            continue
        result.append(row)
    return result


class ReviewDateField(DatePickerField):
    def __init__(self,parent,value='',iso=False):
        self.iso = iso
        if value:
            try:
                value = datetime.strptime(value,'%Y-%m-%d').strftime('%d/%m/%Y')
            except ValueError:
                pass
        super().__init__(parent,tk.StringVar(value=value),lambda:None,width=180)

    def get(self):
        value = self.variable.get().strip()
        return datetime.strptime(value,'%d/%m/%Y').strftime('%Y-%m-%d') if value and self.iso else value


class CandidateDetail(ReviewDetailDialog):
    def __init__(self,parent,cid):
        self.workspace = parent.workspace
        self.import_values = self.workspace.get(cid)
        super().__init__(parent,parent.service,cid,parent.refresh)

    def _build(self):
        self.title('Review kandidat • '+self.import_values['name'])
        header = ctk.CTkFrame(self,fg_color=COLORS['surface'])
        header.pack(fill='x',padx=12,pady=(10,4))
        ctk.CTkLabel(header,text=self.import_values['name'],font=('Segoe UI',18,'bold'),text_color=COLORS['navy']).pack(anchor='w',padx=12,pady=(6,0))
        ctk.CTkLabel(header,text=f"NIK: {self.import_values['employee_id'] or '-'}   •   Create NIK: {self.import_values['nik_created_at'] or '-'}   •   {self.import_values['checkpoint']}",font=('Segoe UI',11),text_color=COLORS['muted']).pack(anchor='w',padx=12)
        footer = ctk.CTkFrame(self,fg_color=COLORS['surface'])
        footer.pack(side='bottom',fill='x',padx=12,pady=(4,10))
        primary_button(footer,'Simpan review',self._save,width=135,height=32).pack(side='right',padx=6,pady=6)
        secondary_button(footer,'Tutup',self.destroy,width=80,height=32).pack(side='right',padx=4,pady=6)
        secondary_button(footer,'Konflik',self.review_conflicts,width=90,height=32).pack(side='left',padx=6,pady=6)
        secondary_button(footer,'Hasil dokumen',self.show_documents,width=125,height=32).pack(side='left',padx=4,pady=6)
        self.field_hint = ctk.CTkLabel(self,text='Klik field untuk melihat sumber dan catatan validasi.',anchor='w',font=('Segoe UI',11),wraplength=960,text_color=COLORS['muted'])
        self.field_hint.pack(side='bottom',fill='x',padx=18,pady=2)
        self.tabs = ctk.CTkTabview(self,fg_color=COLORS['surface'],height=350)
        self.tabs.pack(fill='both',expand=True,padx=12,pady=0)
        personal = ('nama_lengkap','first_name','middle_name','last_name','nik_ktp','nomor_kk','tempat_lahir','tanggal_lahir','provinsi_lahir','provinsi_lahir_code','jenis_kelamin','agama','agama_code','status_perkawinan','nama_ibu','pendidikan')
        address = ('alamat_ktp','alamat_jalan_ktp','rt_rw_ktp','kelurahan_ktp','kecamatan_ktp','kabupaten_kota_ktp','provinsi_ktp','provinsi_ktp_code','kode_pos','nomor_telepon','email','nama_kontak_darurat','hubungan_kontak_darurat','telepon_kontak_darurat','alamat_kontak_darurat')
        job = ('jabatan','cabang','joint_date','masa_kontrak','masa_kontrak_code','compensation_rate','salary_admin_plan','salary_grade','employee_class','name_effective_date','personal_effective_date')
        rest = tuple(k for k in FIELD_ORDER if k not in personal+address+job)
        field_map = {r['field_name']:r for r in self.detail['fields']}
        dates = {'tanggal_lahir','joint_date','name_effective_date','personal_effective_date','sim_berlaku_dari','sim_berlaku_sampai'}
        for title,keys in [('Identitas',personal),('Alamat & kontak',address),('Pekerjaan',job),('Bank & dokumen',rest)]:
            tab = self.tabs.add(title)
            form = ctk.CTkScrollableFrame(tab,fg_color='transparent')
            form.pack(fill='both',expand=True)
            for col in range(3):
                form.columnconfigure(col,weight=1,uniform='field')
            for i,key in enumerate(keys):
                item = field_map.get(key,{})
                cell = ctk.CTkFrame(form,fg_color='transparent')
                cell.grid(row=i//3,column=i%3,sticky='ew',padx=6,pady=2)
                label = FIELD_LABELS[key]+(' • Periksa' if item.get('conflict_flag') or not item.get('valid',True) else '')
                ctk.CTkLabel(cell,text=label,anchor='w',font=('Segoe UI',11),height=17,text_color=COLORS['danger'] if item.get('conflict_flag') else COLORS['text']).pack(fill='x')
                value = str(item.get('final_value') or '')
                if key in dates:
                    entry = ReviewDateField(cell,value)
                    target = entry.entry
                else:
                    entry = ctk.CTkEntry(cell,height=27,font=('Segoe UI',12),border_color=COLORS['danger'] if item.get('conflict_flag') else COLORS['border'])
                    entry.insert(0,value)
                    if key in {'provinsi_lahir_code','provinsi_ktp_code','agama_code','masa_kontrak_code'}:
                        entry.configure(state='disabled')
                    target = entry
                entry.pack(fill='x')
                self.entries[key] = entry
                hint = f"{FIELD_LABELS[key]} | Sumber: {item.get('source_type') or '-'} | {item.get('source_file') or ''} | {item.get('validation_message') or item.get('fallback_reason') or ''}"
                target.bind('<FocusIn>',lambda event,text=hint:self.field_hint.configure(text=text),add='+')
        tab = self.tabs.add('Data import')
        form = ctk.CTkFrame(tab,fg_color='transparent')
        form.pack(fill='x',padx=8,pady=10)
        self.business_entries = {}
        for col,(key,label) in enumerate((('name','Nama PeopleSoft'),('start_date','Start Date (YYYY-MM-DD)'),
                                          ('job','Jabatan'),('location','Lokasi'),('company','Company'))):
            form.columnconfigure(col%3,weight=1)
            ctk.CTkLabel(form,text=label.replace('YYYY-MM-DD','DD/MM/YYYY'),anchor='w',font=('Segoe UI',11)).grid(row=(col//3)*2,column=col%3,padx=6,sticky='ew')
            if key=='start_date':
                entry = ReviewDateField(form,self.import_values[key],iso=True)
            else:
                entry = ctk.CTkEntry(form,height=30)
                entry.insert(0,self.import_values[key])
            entry.grid(row=(col//3)*2+1,column=col%3,padx=6,pady=(0,8),sticky='ew')
            self.business_entries[key] = entry
        secondary_button(tab,'Simpan data import',self.save_business,width=165,height=32).pack(anchor='w',padx=14,pady=6)
        if not self.import_values['hire_id']:
            secondary_button(tab,'Hubungkan import lama',self.link_legacy,width=180,height=32).pack(anchor='w',padx=14,pady=6)

    def show_documents(self):
        with self.workspace.db.connect() as con:
            records = [dict(r) for r in con.execute('SELECT * FROM create_nik_processed_documents WHERE candidate_id=?',(self.candidate_id,))]
        window = ctk.CTkToplevel(self)
        window.title('Arsip hasil ekstraksi')
        window.geometry('850x520')
        window.transient(self)
        text = ctk.CTkTextbox(window,wrap='word')
        text.pack(fill='both',expand=True,padx=10,pady=10)
        text.insert('1.0','\n\n'.join(r['source']+'\n'+r['fingerprint']+'\n'+json.dumps(json.loads(r['pages_json']),ensure_ascii=False,indent=2) for r in records) or 'Belum ada dokumen berhasil diproses.')
        text.configure(state='disabled')
        window.grab_set()

    def link_legacy(self):
        dialog = ctk.CTkInputDialog(text='ID kandidat baris import yang akan dihubungkan ke review ini:',title='Hubungkan import lama')
        value = dialog.get_input()
        if not value:
            return
        try:
            source = self.workspace.get(int(value))
            if messagebox.askyesno('Hubungkan',f"Hubungkan {source['name']} / {source['start_date']} ke review ID {self.candidate_id}? Kedua record lama tetap disimpan.",parent=self):
                self.workspace.link_legacy(self.candidate_id,int(value))
                self.on_saved()
                self.destroy()
        except Exception as exc:
            messagebox.showerror('Hubungkan',str(exc),parent=self)

    def save_business(self):
        try:
            self.workspace.save_import(self.candidate_id,{k:v.get() for k,v in self.business_entries.items()})
            self.on_saved()
            messagebox.showinfo('Data import','Perubahan eksplisit tersimpan.',parent=self)
        except Exception as exc:
            messagebox.showerror('Data import',str(exc),parent=self)

    def review_conflicts(self):
        rows = self.workspace.conflicts(self.candidate_id)
        if not rows:
            messagebox.showinfo('Konflik','Tidak ada konflik dokumen tertunda.',parent=self)
            return
        window = ctk.CTkToplevel(self)
        window.title('Review konflik dokumen')
        window.geometry('850x520')
        window.transient(self)
        window.grab_set()
        text = ctk.CTkTextbox(window,wrap='word')
        text.pack(fill='both',expand=True,padx=10,pady=10)
        text.insert('1.0','Nilai baru tidak diterapkan otomatis. Edit dan simpan field melalui Review bila diperlukan.\n\n'+
                    '\n\n'.join(f"{r['field_name']}\nTersimpan: {r['old_value']}\nDokumen: {r['new_value']}\nSumber: {r['source']}" for r in rows))
        text.configure(state='disabled')
        def resolve():
            if messagebox.askyesno('Konfirmasi review','Sudah memeriksa semua konflik dan identitas? Pertahankan nilai review tersimpan dan tandai konflik telah ditinjau?',parent=window):
                self.workspace.resolve_conflicts(self.candidate_id)
                self.on_saved()
                window.destroy()
                self.grab_set()
        primary_button(window,'PERTAHANKAN NILAI REVIEW TERSIMPAN',resolve,width=330).pack(pady=10)


class CreateNikPage(ctk.CTkFrame):
    """One selection and one permanent row throughout import, review and Step 1."""
    def __init__(self,parent,workspace_root,on_changed=None,settings_service=None):
        super().__init__(parent,fg_color=COLORS['background'])
        from psa_automation.settings import SettingsService
        root = Path(workspace_root)
        self.workspace_root = root
        self.settings_service = settings_service or SettingsService(root/'config'/'settings.json')
        self.database = CreateNikDatabase(root/'data'/'review_data.db')
        self.database.migrate()
        self.service = CreateNikService(self.database,root/'reports')
        self.workspace = CandidateWorkspace(self.database,self.service)
        self.session = HireSessionController(self.workspace.store,self.settings_service)
        self.runner = TaskRunner()
        self.hires_dialog = self  # Existing window-close safe-stop integration.
        self.parent_folder = ''
        self._was_busy = False
        self._loading = False
        self._pending_import = None
        self.checked_ids = set()
        self.email_subject, self.email_body = self._load_email_settings()
        self._email_settings_dialog = None
        self.search_var = tk.StringVar()
        self.from_var = tk.StringVar()
        self.to_var = tk.StringVar()
        self.buttons = []
        header = ctk.CTkFrame(self,fg_color='transparent')
        header.pack(fill='x',padx=16,pady=(10,4))
        ctk.CTkLabel(header,text='Create NIK',font=('Segoe UI',22,'bold'),text_color=COLORS['navy']).pack(side='left')
        self.count_label = ctk.CTkLabel(header,text='',font=('Segoe UI',11),text_color=COLORS['muted'])
        self.count_label.pack(side='right')
        actions = ctk.CTkFrame(self,fg_color=COLORS['surface'],corner_radius=8)
        actions.pack(fill='x',padx=12,pady=4)
        action_specs = [('1  Import Excel',self.import_excel),('2  Buat folder',self.create_folders),
                        ('3  Scan & Extract',self.extract),('4  Review',self.review),('Validasi',self.validate),
                        ('Email Setting',self.open_email_settings),('Send to Branch',self.send_to_branch)]
        for index,(label,command) in enumerate(action_specs):
            if label == 'Send to Branch':
                button = primary_button(actions,label,command,width=130,height=34,
                                        fg_color=COLORS['success'],hover_color='#0F5F3A',
                                        text_color=COLORS['surface'])
            else:
                factory = primary_button if index==0 else secondary_button
                button = factory(actions,label,command,width=112 if label == 'Email Setting' else 130,height=34)
            button.pack(side='left',padx=3)
            self.buttons.append(button)
        folder_line = ctk.CTkFrame(self,fg_color='transparent')
        folder_line.pack(fill='x',padx=16,pady=3)
        folder_button = secondary_button(folder_line,'Pilih folder induk',self.choose_parent,width=135,height=28)
        folder_button.pack(side='left',padx=(0,8))
        self.buttons.append(folder_button)
        self.folder_label = ctk.CTkLabel(folder_line,text='Belum dipilih',anchor='w',height=22,font=('Segoe UI',11),text_color=COLORS['muted'])
        self.folder_label.pack(side='left',fill='x',expand=True)
        filters = ctk.CTkFrame(self,fg_color=COLORS['surface'])
        filters.pack(fill='x',padx=12,pady=4)
        search_box = ctk.CTkFrame(filters,fg_color='transparent')
        search_box.grid(row=0,column=0,columnspan=2,sticky='ew',padx=8,pady=6)
        ctk.CTkLabel(search_box,text='Cari nama / NIK',font=('Segoe UI',11)).pack(side='left',padx=(0,8))
        search = ctk.CTkEntry(search_box,textvariable=self.search_var,width=190,height=30)
        search.pack(side='left',fill='x',expand=True)
        search.bind('<Return>',lambda event:self.refresh())
        self.status_filter = ctk.CTkComboBox(filters,values=['Semua status','MENUNGGU DOKUMEN','SIAP EKSTRAKSI','PERLU REVIEW','SIAP DIPROSES','PERSON_SAVED','STEP1_DONE'],width=180,height=30,state='readonly',command=lambda value:self.refresh())
        self.status_filter.grid(row=0,column=2,padx=6)
        self.status_filter.set('Semua status')
        self.date_kind = ctk.CTkComboBox(filters,values=['Start Date','Tanggal Create NIK'],width=150,height=30,state='readonly',command=lambda value:self.refresh())
        self.date_kind.grid(row=1,column=0,padx=8,pady=(0,6))
        self.date_kind.set('Start Date')
        for column,label,variable in ((1,'Dari',self.from_var),(2,'Sampai',self.to_var)):
            group = ctk.CTkFrame(filters,fg_color='transparent')
            group.grid(row=1,column=column,padx=6,pady=(0,6),sticky='ew')
            ctk.CTkLabel(group,text=label,font=('Segoe UI',11)).pack(side='left',padx=(0,5))
            DatePickerField(group,variable,self.refresh,width=160).pack(side='left',fill='x',expand=True)
        secondary_button(filters,'Terapkan',self.refresh,width=85,height=30).grid(row=0,column=3,padx=6)
        secondary_button(filters,'Reset',self.reset_filters,width=85,height=30).grid(row=1,column=3,padx=6,pady=(0,6))
        filters.columnconfigure(1,weight=1)
        filters.columnconfigure(2,weight=1)
        progress_line = ctk.CTkFrame(self,fg_color='transparent')
        progress_line.pack(fill='x',padx=16,pady=(2,0))
        self.status = ctk.CTkLabel(progress_line,text='Pilih kandidat • Double-click untuk detail/edit',anchor='w',font=('Segoe UI',11),height=22)
        self.status.pack(side='left',fill='x',expand=True)
        self.delete_button = secondary_button(
            progress_line, 'Hapus', self.delete_selected, width=82, height=26,
            fg_color=COLORS['danger'], hover_color='#8F1D14',
        )
        self.delete_button.pack(side='right', padx=(0, 6))
        self.buttons.append(self.delete_button)
        self.stop_button = secondary_button(progress_line,'Stop aman',self.stop,width=95,height=26)
        self.stop_button.pack(side='right')
        self.progress = ctk.CTkProgressBar(self,height=5,progress_color=COLORS['blue'])
        self.progress.pack(fill='x',padx=16,pady=(3,5))
        self.progress.set(0)
        self.credentials = CredentialPanel(self,self.settings_service,self.start,compact=True,section_title='START / LANJUT PLAYWRIGHT STEP 1')
        self.credentials.pack(side='bottom',fill='x',padx=12,pady=6)
        self.details = ctk.CTkTextbox(self,height=48,wrap='word',font=('Segoe UI',11))
        self.details.pack(side='bottom',fill='x',padx=12,pady=4)
        self.table = DataTable(self,[('selected','✓',42),('nik','NIK',100),('name','Nama',180),('start','Start Date',100),
                                    ('job','Jabatan',130),('location','Lokasi',120),('company','Company',90),('status','Status',230)])
        self.table.pack(fill='both',expand=True,padx=12,pady=6)
        self.table.tree.configure(selectmode='extended')
        self.table.tree.bind('<Button-1>',self.toggle_checked,add='+')
        self.table.tree.bind('<<TreeviewSelect>>',self.selected)
        self.table.tree.bind('<Double-1>',lambda _event:self.review())
        self.refresh()
        self._poll_id = self.after(150,self.poll)

    @property
    def busy(self):
        return self.runner.running or self.session.running

    def selected_ids(self):
        if self.checked_ids:
            return sorted(self.checked_ids)
        return [int(i) for i in self.table.tree.selection()]

    def show_details(self,text):
        self.details.configure(state='normal')
        self.details.delete('1.0','end')
        self.details.insert('1.0',text)
        self.details.configure(state='disabled')

    def refresh(self):
        selection = self.table.tree.selection()
        rows = self.workspace.rows()
        for row in rows:
            try:
                row['display_status'] = self.workspace.status(row)
            except OSError:
                row['display_status'] = 'PERLU REVIEW: folder tidak tersedia'
        try:
            visible = filter_rows(rows,self.search_var.get(),self.status_filter.get(),
                                  'start_date' if self.date_kind.get()=='Start Date' else 'nik_created_at',self.from_var.get(),self.to_var.get())
        except ValueError:
            self.status.configure(text='Periksa tanggal: gunakan DD/MM/YYYY, dan Dari tidak melebihi Sampai.')
            return
        self.table.tree.delete(*self.table.tree.get_children())
        for row in visible:
            cid = int(row['candidate_id'])
            self.table.tree.insert('','end',iid=str(cid),values=(
                '[x]' if cid in self.checked_ids else '[ ]',
                row['employee_id'] or '',row['name'],row['start_date'],row['job'],row['location'],row['company'],row['display_status'],
            ))
        checked_selection = [str(cid) for cid in self.checked_ids]
        self.table.tree.selection_set([
            iid for iid in dict.fromkeys((*selection, *checked_selection))
            if self.table.tree.exists(iid)
        ])
        self.count_label.configure(text=f'{len(visible)} dari {len(rows)} kandidat')
        self.update_controls()

    def toggle_checked(self, event):
        """Toggle the checklist column while keeping normal row selection intact."""
        tree = self.table.tree
        iid = tree.identify_row(event.y)
        if not iid or tree.identify_column(event.x) != '#1':
            return
        cid = int(iid)
        if cid in self.checked_ids:
            self.checked_ids.remove(cid)
            tree.selection_remove(iid)
        else:
            self.checked_ids.add(cid)
            tree.selection_add(iid)
        tree.set(iid, 'selected', '[x]' if cid in self.checked_ids else '[ ]')
        self.update_controls()
        return 'break'

    def _load_email_settings(self):
        path = self.workspace_root / 'data' / 'create_nik_email.json'
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
            return (
                str(payload.get('subject') or BRANCH_EMAIL_SUBJECT),
                str(payload.get('body') or DEFAULT_EMAIL_BODY),
            )
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            return BRANCH_EMAIL_SUBJECT, DEFAULT_EMAIL_BODY

    def _save_email_settings(self, subject, body):
        path = self.workspace_root / 'data' / 'create_nik_email.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'subject': subject, 'body': body}, indent=2), encoding='utf-8')
        temporary.replace(path)

    def open_email_settings(self):
        if self._email_settings_dialog is not None and self._email_settings_dialog.winfo_exists():
            self._email_settings_dialog.focus_force()
            return
        dialog = ctk.CTkToplevel(self)
        self._email_settings_dialog = dialog
        dialog.title('Email Setting - Send to Branch')
        dialog.geometry('760x610')
        dialog.minsize(620, 480)
        dialog.transient(self.winfo_toplevel())

        ctk.CTkLabel(dialog, text='EMAIL SETTING', font=('Segoe UI', 18, 'bold'),
                     text_color=COLORS['navy']).pack(anchor='w', padx=18, pady=(16, 4))
        ctk.CTkLabel(dialog, text='To, Cc, dan Bcc selalu dibiarkan kosong. Gunakan {{TABLE}} untuk menyisipkan tabel karyawan.',
                     text_color=COLORS['muted'], wraplength=700, justify='left').pack(anchor='w', padx=18, pady=(0, 12))

        ctk.CTkLabel(dialog, text='Subject', font=('Segoe UI', 11, 'bold')).pack(anchor='w', padx=18)
        subject_var = tk.StringVar(value=self.email_subject)
        ctk.CTkEntry(dialog, textvariable=subject_var, height=34).pack(fill='x', padx=18, pady=(4, 12))

        ctk.CTkLabel(dialog, text='Body email', font=('Segoe UI', 11, 'bold')).pack(anchor='w', padx=18)
        body = ctk.CTkTextbox(dialog, height=360, wrap='word', font=('Segoe UI', 11))
        body.pack(fill='both', expand=True, padx=18, pady=(4, 12))
        body.insert('1.0', self.email_body)

        actions = ctk.CTkFrame(dialog, fg_color='transparent')
        actions.pack(fill='x', padx=18, pady=(0, 16))

        def close():
            self._email_settings_dialog = None
            dialog.destroy()

        def save():
            subject = subject_var.get().strip() or BRANCH_EMAIL_SUBJECT
            template = body.get('1.0', 'end').strip()
            if not template:
                messagebox.showerror('Email Setting', 'Body email tidak boleh kosong.', parent=dialog)
                return
            if EMAIL_TABLE_TOKEN not in template:
                messagebox.showerror('Email Setting', 'Body email wajib memiliki placeholder {{TABLE}}.', parent=dialog)
                return
            try:
                self._save_email_settings(subject, template)
                self.email_subject, self.email_body = subject, template
                self.status.configure(text='Email setting berhasil disimpan.')
                close()
            except OSError as exc:
                messagebox.showerror('Email Setting', f'Setting tidak dapat disimpan: {exc}', parent=dialog)

        secondary_button(actions, 'BATAL', close, width=90, height=32).pack(side='right', padx=(6, 0))
        primary_button(actions, 'SIMPAN', save, width=100, height=32).pack(side='right')
        dialog.protocol('WM_DELETE_WINDOW', close)
        dialog.grab_set()

    def reset_filters(self):
        self.search_var.set('')
        self.from_var.set('')
        self.to_var.set('')
        self.status_filter.set('Semua status')
        self.refresh()

    def loading(self,active):
        if active==self._loading:
            return
        self._loading = active
        self.progress.stop()
        self.progress.configure(mode='indeterminate' if active else 'determinate')
        if active:
            self.progress.start()
        else:
            self.progress.set(0)

    def update_controls(self):
        for button in self.buttons:
            button.configure(state='disabled' if self.busy else 'normal')
        self.stop_button.configure(state='normal' if self.busy else 'disabled')
        ids = self.selected_ids()
        try:
            ready = bool(ids) and all(not self.workspace.issues(cid) and self.workspace.get(cid)['checkpoint']!='STEP1_DONE' for cid in ids)
        except OSError:
            ready = False
        self.credentials.set_context(can_process=ready,busy=self.busy,settings_ready=bool(self.settings_service.load().peoplesoft_base_url),edge_available=True)

    def selected(self,_event=None):
        ids = self.selected_ids()
        if len(ids)==1:
            row = self.workspace.get(ids[0])
            self.show_details(f"ID kandidat: {ids[0]} | Folder: {row['folder_path'] or row['candidate_folder'] or '-'}\nCreate NIK: {row['nik_created_at'] or '-'} | Checkpoint: {row['checkpoint']}\n{row['message']}\n{row['process_message']}")
        self.update_controls()

    def run_task(self,target):
        if self.busy:
            return
        self.runner.start(target)
        self.loading(True)
        self.status.configure(text='Sedang memproses…')
        self.update_controls()

    def import_excel(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(parent=self,filetypes=[('Manage Hires Excel','*.xlsx *.xlsm')])
        if path:
            self.run_task(lambda progress,cancel:self.workspace.import_rows(read_manage_hires(Path(path))))

    def choose_parent(self):
        path = filedialog.askdirectory(parent=self)
        if path:
            self.parent_folder = path
            self.folder_label.configure(text=path)

    def create_folders(self,ids=None):
        ids = self.selected_ids() if ids is None else ids
        if not ids:
            self.show_details('Pilih kandidat terlebih dahulu.')
            return
        if not self.parent_folder:
            self.choose_parent()
        if not self.parent_folder:
            return
        parent = Path(self.parent_folder)
        def work(progress,cancel):
            messages = []
            for cid in ids:
                if cancel.is_set():
                    break
                try:
                    messages.append(str(self.workspace.create_folder(cid,parent)))
                except Exception as exc:
                    messages.append(f'ID {cid}: {exc}')
            return '\n'.join(messages)
        self.run_task(work)

    def extract(self):
        ids = self.selected_ids()
        if ids:
            self.run_task(lambda progress,cancel:self.workspace.scan_extract(ids,progress,cancel))
        else:
            self.show_details('Pilih kandidat terlebih dahulu.')

    def review(self):
        if self.busy:
            return
        ids = self.selected_ids()
        if len(ids)!=1:
            self.show_details('Pilih satu kandidat untuk detail/edit.')
            return
        CandidateDetail(self,ids[0])

    def validate(self):
        try:
            self.show_details('\n\n'.join(f"{self.workspace.get(cid)['name']}:\n"+'\n'.join(self.workspace.issues(cid) or ['Siap diproses.']) for cid in self.selected_ids()) or 'Pilih kandidat.')
        except OSError as exc:
            self.show_details(f'Folder/dokumen tidak tersedia: {exc}')

    def delete_selected(self):
        ids = self.selected_ids()
        if not ids:
            self.show_details('Pilih kandidat melalui checklist atau seleksi baris terlebih dahulu.')
            return
        if self.busy:
            self.show_details('Tunggu proses aktif selesai sebelum menghapus kandidat.')
            return
        if not messagebox.askyesno(
            'Hapus kandidat',
            f'Hapus {len(ids)} kandidat terpilih dari workspace?\n\n'
            'Riwayat kandidat akan dihapus, tetapi folder dan file sumber tidak dihapus.',
            parent=self,
        ):
            return
        try:
            deleted = self.database.reset_candidate_history(ids)
        except ValueError as exc:
            messagebox.showerror('Hapus kandidat', str(exc), parent=self)
            return
        self.checked_ids.difference_update(ids)
        self.refresh()
        messagebox.showinfo('Hapus kandidat', f'{deleted} kandidat berhasil dihapus dari workspace.', parent=self)

    def send_to_branch(self):
        ids = self.selected_ids()
        if not ids:
            messagebox.showinfo('Send to Branch', 'Pilih karyawan melalui kolom checklist atau seleksi baris terlebih dahulu.', parent=self)
            return
        try:
            rows = [self.workspace.get(cid) for cid in ids]
            subject, body = build_branch_email(rows, self.email_subject, self.email_body)
            open_outlook_draft(subject, body)
            self.status.configure(text=f'Draft Outlook dibuat untuk {len(rows)} karyawan.')
        except Exception as exc:
            messagebox.showerror('Send to Branch', f'Draft email tidak dapat dibuka: {exc}', parent=self)

    def start(self,credentials):
        try:
            ids = self.selected_ids()
            if self.busy or not ids:
                raise ValueError('Pilih kandidat siap; tunggu worker selesai.')
            errors = [issue for cid in ids for issue in self.workspace.issues(cid)]
            if errors:
                raise ValueError('\n'.join(errors))
            default_photo(self.settings_service.load())
            self.credentials.persist_username_choice()
            self.session.start(credentials,[self.workspace.get(cid)['hire_id'] for cid in ids])
            self.loading(True)
        except Exception as exc:
            credentials.clear()
            self.show_details(str(exc))
        finally:
            self.credentials.clear_password()
            self.update_controls()

    def stop(self):
        self.runner.token.cancel()
        self.session.stop()
        self.status.configure(text='Stop diminta; menunggu titik aman dan checkpoint.')

    def poll(self):
        changed = False
        for queue in (self.runner.events,self.session.events):
            while not queue.empty():
                event = queue.get_nowait()
                changed = True
                if event.kind=='success':
                    result = event.payload
                    text = result.summary()+'\n'+'\n'.join(result.invalid) if hasattr(result,'summary') else str(result)
                    self.show_details(text)
                    self.status.configure(text='Selesai. Periksa hasil dan status kandidat.')
                    if hasattr(result,'new_candidate_ids'):
                        self._pending_import = result
                elif event.kind in {'progress','hire_progress'}:
                    self.status.configure(text=str(event.payload[1])[:170])
                elif event.kind in {'error','hire_error','hire_log'}:
                    self.show_details(str(event.payload[0]) if event.kind=='error' else str(event.payload))
                elif event.kind=='hire_complete':
                    self.status.configure(text='Worker selesai; periksa hasil Step 1.')
        if changed or self.busy != self._was_busy:
            self.refresh()
        self._was_busy = self.busy
        self.loading(self.busy)
        if self._pending_import is not None and not self.busy:
            result,self._pending_import = self._pending_import,None
            self.after_idle(lambda result=result:self.import_summary(result))
        self._poll_id = self.after(150,self.poll)

    def import_summary(self,result):
        dialog = ctk.CTkToplevel(self)
        dialog.title('Import Excel selesai')
        dialog.geometry('580x380')
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        ctk.CTkLabel(dialog,text='Import selesai',font=('Segoe UI',20,'bold'),text_color=COLORS['navy']).pack(anchor='w',padx=20,pady=(16,8))
        ctk.CTkLabel(dialog,text=f'Baru: {result.new}    •    Sudah ada: {result.existing}\nDilewati (EmplID): {result.skipped_emplid}    •    Konflik: {result.conflicts}    •    Tidak valid: {len(result.invalid)}',justify='left',font=('Segoe UI',13)).pack(anchor='w',padx=20)
        details = ctk.CTkTextbox(dialog,height=130,wrap='word')
        details.pack(fill='both',expand=True,padx=20,pady=10)
        details.insert('1.0','\n'.join(result.invalid) or 'Semua baris valid berhasil diperiksa. Data yang sudah ada tetap dipertahankan.')
        details.configure(state='disabled')
        actions = ctk.CTkFrame(dialog,fg_color='transparent')
        actions.pack(fill='x',padx=20,pady=(4,16))
        secondary_button(actions,'Tutup',dialog.destroy,width=85,height=34).pack(side='right')
        ids = list(result.new_candidate_ids)
        if ids:
            def folders():
                dialog.destroy()
                self.reset_filters()
                self.table.tree.selection_set([str(cid) for cid in ids if self.table.tree.exists(str(cid))])
                self.create_folders(ids)
            primary_button(actions,f'Buat folder {len(ids)} kandidat baru',folders,width=260,height=34).pack(side='left')

    def shutdown(self):
        self.stop()
        self.progress.stop()
        if self._poll_id:
            self.after_cancel(self._poll_id)
