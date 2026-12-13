"""ID-owned, incremental import and extraction for the single Create NIK table."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from pathlib import Path

from .database import utc_now
from .hires_import import name_key, normalize_date
from .hires_store import HireStore
from .hires_validation import prepare_review
from .models import CandidatePackage, EXTRACTION_VERSION


class CandidateWorkspace:
    def __init__(self, database, service):
        self.db, self.service = database, service
        self.store = HireStore(database)
        # Existing unlinked imports get their own empty review, never an OCR-name guess.
        with self.db.transaction() as con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("INSERT OR IGNORE INTO create_nik_settings(key,value_json,updated_at) VALUES ('workspace_identity',?,?)",
                        (json.dumps(str(uuid.uuid4())),utc_now()))
            self.identity = json.loads(con.execute("SELECT value_json FROM create_nik_settings WHERE key='workspace_identity'").fetchone()[0])
            con.execute('''INSERT OR IGNORE INTO create_nik_workspace(candidate_id,hire_id)
                SELECT c.id,h.id FROM create_nik_candidates c LEFT JOIN create_nik_hires h ON h.candidate_id=c.id''')
            for hire in con.execute("SELECT * FROM create_nik_hires WHERE candidate_id IS NULL AND owner IS NULL").fetchall():
                cid = self._candidate(con, hire['name'])
                con.execute("UPDATE create_nik_hires SET candidate_id=? WHERE id=?", (cid, hire['id']))
                con.execute("INSERT INTO create_nik_workspace(candidate_id,hire_id,message) VALUES (?,?,?)",
                            (cid, hire['id'], 'Import lama: periksa hubungan dengan data ekstraksi lama.'))

    @staticmethod
    def _candidate(con, name):
        now = utc_now()
        batch = con.execute("""INSERT INTO create_nik_batches(source_root,extraction_version,processing_mode,
            status,total_candidates,created_at) VALUES ('',?,'INCREMENTAL','READY',1,?)""",
                            (EXTRACTION_VERSION, now)).lastrowid
        return con.execute("""INSERT INTO create_nik_candidates(batch_id,candidate_folder,candidate_name,
            pairing_key,status,created_at,updated_at) VALUES (?,'',?,?,'PERLU REVIEW',?,?)""",
                           (batch, name, name, now, now)).lastrowid

    def import_rows(self, result):
        with self.db.transaction() as con:
            con.execute("BEGIN IMMEDIATE")
            for row in result.rows:
                if con.execute("SELECT 1 FROM create_nik_hires WHERE name_key=? AND start_date=?", row.key).fetchone():
                    result.existing += 1
                    continue
                # Legacy reviews remain separate until an explicit user association.
                legacy = []
                for item in con.execute("""SELECT c.id,c.candidate_name,n.final_value AS name,d.final_value AS start
                    FROM create_nik_workspace w JOIN create_nik_candidates c ON c.id=w.candidate_id
                    LEFT JOIN create_nik_field_values n ON n.candidate_id=c.id AND n.field_name='nama_lengkap'
                    LEFT JOIN create_nik_field_values d ON d.candidate_id=c.id AND d.field_name='joint_date'
                    WHERE w.hire_id IS NULL"""):
                    try:
                        if (name_key(item['name'] or item['candidate_name']), normalize_date(item['start'], day_first=True)) == row.key:
                            legacy.append(item['id'])
                    except (ValueError, TypeError):
                        pass
                if legacy:
                    result.existing += 1
                    result.invalid.append(f'Baris {row.row_number}: data lama ID {legacy} sudah ada; hubungkan melalui Review, tidak diperbarui.')
                    continue
                cid = self._candidate(con, row.name)
                hid = con.execute("""INSERT INTO create_nik_hires(name,name_key,start_date,job,location,company,
                    candidate_id,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                    (row.name, *row.key, row.job, row.location, row.company, cid, utc_now(), utc_now())).lastrowid
                con.execute("INSERT INTO create_nik_workspace(candidate_id,hire_id) VALUES (?,?)", (cid,hid))
                result.new += 1
                result.new_candidate_ids.append(cid)
        return result

    def rows(self, cid=None):
        with self.db.connect() as con:
            return [dict(r) for r in con.execute("""SELECT w.*,c.candidate_name,c.candidate_folder,
                COALESCE(h.name,c.candidate_name) AS name,COALESCE(h.start_date,'') AS start_date,
                COALESCE(h.job,'') AS job,COALESCE(h.location,'') AS location,COALESCE(h.company,'') AS company,
                COALESCE(h.employee_id,c.employee_id) AS employee_id,
                COALESCE(h.nik_created_at,c.nik_created_at) AS nik_created_at,
                COALESCE(h.checkpoint,'LEGACY') AS checkpoint,COALESCE(h.status,c.status) AS status,
                COALESCE(h.message,'') AS process_message,h.owner
                FROM create_nik_workspace w JOIN create_nik_candidates c ON c.id=w.candidate_id
                LEFT JOIN create_nik_hires h ON h.id=w.hire_id
                WHERE (? IS NULL OR c.id=?) ORDER BY c.id DESC""",(cid,cid))]

    def get(self, cid):
        rows = self.rows(cid)
        if not rows:
            raise ValueError('ID kandidat tidak ditemukan.')
        return rows[0]

    def conflicts(self, cid):
        with self.db.connect() as con:
            return [dict(r) for r in con.execute("SELECT * FROM create_nik_document_conflicts WHERE candidate_id=? AND resolved_at IS NULL", (cid,))]

    def resolve_conflicts(self, cid):
        """Explicit reviewer acknowledgement; retained alternatives remain auditable."""
        with self.db.transaction() as con:
            self._idle(con, cid)
            con.execute("UPDATE create_nik_document_conflicts SET resolved_at=?,resolution='Reviewed; keep current review values' WHERE candidate_id=? AND resolved_at IS NULL", (utc_now(),cid))

    @staticmethod
    def _idle(con, cid):
        if con.execute("SELECT 1 FROM create_nik_hires WHERE candidate_id=? AND owner IS NOT NULL", (cid,)).fetchone():
            raise ValueError('Kandidat sedang diproses Playwright.')

    def save_import(self, cid, values):
        """Only called by explicit detail edits, including adoption of a legacy row."""
        name = values['name'].strip()
        start = normalize_date(values['start_date'])
        if not name:
            raise ValueError('Nama PeopleSoft wajib diisi.')
        with self.db.transaction() as con:
            con.execute('BEGIN IMMEDIATE')
            self._idle(con,cid)
            row = con.execute('SELECT hire_id FROM create_nik_workspace WHERE candidate_id=?',(cid,)).fetchone()
            args = (name,name_key(name),start,values['job'].strip(),values['location'].strip(),values['company'].strip())
            if row['hire_id']:
                con.execute('UPDATE create_nik_hires SET name=?,name_key=?,start_date=?,job=?,location=?,company=?,updated_at=? WHERE id=?',(*args,utc_now(),row['hire_id']))
            else:
                candidate = con.execute('SELECT * FROM create_nik_candidates WHERE id=?',(cid,)).fetchone()
                # Existing NIK must not become an IMPORTED checkpoint that can create another Person.
                checkpoint = 'PERSON_SAVED' if candidate['employee_id'] else 'IMPORTED'
                hid = con.execute('''INSERT INTO create_nik_hires(name,name_key,start_date,job,location,company,
                    candidate_id,employee_id,nik_created_at,checkpoint,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (*args,cid,candidate['employee_id'],candidate['nik_created_at'],checkpoint,utc_now(),utc_now())).lastrowid
                con.execute('UPDATE create_nik_workspace SET hire_id=? WHERE candidate_id=?',(hid,cid))

    def link_legacy(self, cid, import_cid):
        """Explicitly attach an old review to an unprocessed import; retain both records."""
        with self.db.transaction() as con:
            con.execute('BEGIN IMMEDIATE')
            self._idle(con,cid)
            self._idle(con,import_cid)
            target = con.execute('SELECT * FROM create_nik_workspace WHERE candidate_id=?',(cid,)).fetchone()
            source = con.execute('''SELECT h.* FROM create_nik_workspace w JOIN create_nik_hires h ON h.id=w.hire_id
                WHERE w.candidate_id=?''',(import_cid,)).fetchone()
            if not target or target['hire_id'] or not source or source['checkpoint']!='IMPORTED' or source['employee_id']:
                raise ValueError('Hanya review lama tanpa import dan import belum diproses yang dapat dihubungkan.')
            old = con.execute('SELECT * FROM create_nik_candidates WHERE id=?',(cid,)).fetchone()
            if old['employee_id']:
                raise ValueError('Review sudah memiliki NIK; periksa hubungan secara manual sebelum menghubungkan.')
            con.execute('UPDATE create_nik_workspace SET hire_id=NULL,message=? WHERE candidate_id=?',
                        (f'Import dihubungkan eksplisit ke review ID {cid}; record ini tetap disimpan.',import_cid))
            con.execute('UPDATE create_nik_hires SET candidate_id=? WHERE id=?',(cid,source['id']))
            con.execute('UPDATE create_nik_workspace SET hire_id=? WHERE candidate_id=?',(source['id'],cid))

    def create_folder(self, cid, parent):
        try:
            path = self._create_folder(cid,parent)
        except (ValueError,OSError) as exc:
            with self.db.transaction() as con:
                self._idle(con,cid)
                con.execute("UPDATE create_nik_workspace SET message=? WHERE candidate_id=?",(f'Konflik folder: {exc}',cid))
            raise
        with self.db.transaction() as con:
            con.execute("UPDATE create_nik_workspace SET message='' WHERE candidate_id=? AND message LIKE 'Konflik folder:%'",(cid,))
        return path

    def _create_folder(self, cid, parent):
        row = self.get(cid)
        if row['folder_path']:
            path = Path(row['folder_path'])
        elif row['candidate_folder'] and Path(row['candidate_folder']).is_dir():
            path = Path(row['candidate_folder'])
            with self.db.connect() as con:
                if con.execute('SELECT 1 FROM create_nik_candidates WHERE candidate_folder=? AND id<>?',(str(path),cid)).fetchone():
                    raise ValueError('Folder lama dimiliki lebih dari satu kandidat; perlu review.')
        else:
            safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', row['name']).strip(' .')[:90] or 'KANDIDAT'
            path = Path(parent) / f"{safe}_{row['start_date'] or 'LEGACY'}_{cid}"
        path = path.resolve()
        marker = path / '.psa-candidate.json'
        identity = {'candidate_id':cid,'database_id':self.identity}
        with self.db.transaction() as con:
            con.execute('BEGIN IMMEDIATE')
            self._idle(con,cid)
            owner = con.execute('SELECT candidate_id FROM create_nik_workspace WHERE folder_key=?',(str(path).casefold(),)).fetchone()
            if owner and owner[0] != cid:
                raise ValueError('Konflik: folder sudah dimiliki kandidat lain.')
            if marker.exists():
                if json.loads(marker.read_text(encoding='utf-8')) != identity:
                    raise ValueError('Konflik: penanda folder milik kandidat/database lain.')
            else:
                if path.exists() and any(path.iterdir()) and str(path) != row['candidate_folder']:
                    raise ValueError('Folder berisi dokumen tanpa penanda pemilik; perlu review.')
                path.mkdir(parents=True,exist_ok=True)
                with marker.open('x',encoding='utf-8') as stream:
                    json.dump(identity,stream)
            con.execute('UPDATE create_nik_workspace SET folder_path=?,folder_key=? WHERE candidate_id=?',(str(path),str(path).casefold(),cid))
        return path

    def documents(self,cid):
        row = self.get(cid)
        if not row['folder_path']:
            return []
        return sorted(p for p in Path(row['folder_path']).iterdir() if p.is_file() and p.suffix.lower() in {'.pdf','.xlsx','.xlsm'})

    def issues(self,cid):
        row = self.get(cid)
        errors = []
        if row['message'].startswith('Konflik folder:'):
            errors.append(row['message'])
        if row['folder_path']:
            try:
                marker = json.loads((Path(row['folder_path'])/'.psa-candidate.json').read_text(encoding='utf-8'))
                if marker != {'candidate_id':cid,'database_id':self.identity}:
                    errors.append('Konflik pemilik folder; periksa sebelum proses.')
            except (OSError,ValueError):
                errors.append('Folder/penanda pemilik tidak tersedia; klik Buat Folder untuk pemeriksaan.')
        if self.conflicts(cid):
            errors.append('Konflik dokumen/identitas belum direview.')
        if self.pending_documents(cid):
            errors.append('Ada dokumen baru/berubah; jalankan Scan & Extract dahulu.')
        if not row['hire_id']:
            return errors + ['Data lama: lengkapi data import melalui Detail sebelum Start.']
        _, validation = prepare_review(self.store.get(row['hire_id']),self.db.candidate_detail(cid))
        return errors + validation

    def pending_documents(self,cid):
        # Metadata is a cheap UI hint. The worker always verifies the content hash.
        with self.db.connect() as con:
            known = {r['file_path']:(r['file_size'],r['modified_time']) for r in con.execute(
                "SELECT * FROM create_nik_files WHERE candidate_id=? AND processing_status='PROCESSED'",(cid,))}
        for path in self.documents(cid):
            stat = path.stat()
            if known.get(str(path)) != (stat.st_size,str(stat.st_mtime)):
                return True
        return False

    def status(self,row):
        cid = row['candidate_id']
        if row['checkpoint'] not in {'IMPORTED','LEGACY'} or row['employee_id']:
            return f"{row['status']} / {row['checkpoint']}"
        if self.conflicts(cid) or row['message'].startswith('Konflik folder:'):
            return 'PERLU REVIEW'
        if self.pending_documents(cid):
            return 'SIAP EKSTRAKSI'
        if not self.issues(cid):
            return 'SIAP DIPROSES'
        docs = self.documents(cid)
        if not docs:
            return 'PERLU REVIEW' if self.db.candidate_detail(cid)['fields'] else 'MENUNGGU DOKUMEN'
        with self.db.connect() as con:
            processed = con.execute('SELECT COUNT(*) FROM create_nik_processed_documents WHERE candidate_id=?',(cid,)).fetchone()[0]
        return 'PERLU REVIEW' if processed else 'SIAP EKSTRAKSI'

    def scan_extract(self, ids, progress, cancel):
        processed = skipped = 0
        errors = []
        for cid in ids:
            if cancel.is_set():
                break
            row = self.get(cid)
            try:
                if not row['folder_path']:
                    raise ValueError('Buat Folder terlebih dahulu.')
                self.create_folder(cid,Path(row['folder_path']).parent)
                for path in self.documents(cid):
                    if cancel.is_set():
                        break
                    progress(0,f"{row['name']}: {path.name}")
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    with self.db.connect() as con:
                        done = con.execute('SELECT 1 FROM create_nik_processed_documents WHERE candidate_id=? AND fingerprint=?',(cid,digest)).fetchone()
                    if done:
                        # Rename is acknowledged without re-extraction; remember the current path for UI readiness.
                        with self.db.transaction() as con:
                            self._idle(con,cid)
                            con.execute('''INSERT INTO create_nik_files(candidate_id,file_path,file_name,file_hash_sha256,
                                file_size,modified_time,candidate_folder,document_type,extraction_version,processing_status,processed_at)
                                VALUES (?,?,?,?,?,?,?,?,?,'PROCESSED',?) ON CONFLICT(candidate_id,file_path) DO UPDATE SET
                                file_hash_sha256=excluded.file_hash_sha256,file_size=excluded.file_size,
                                modified_time=excluded.modified_time,processing_status='PROCESSED' ''',
                                (cid,str(path),path.name,digest,path.stat().st_size,str(path.stat().st_mtime),str(path.parent),
                                 'PDF' if path.suffix.lower()=='.pdf' else 'EXCEL',EXTRACTION_VERSION,utc_now()))
                        skipped += 1
                        continue
                    try:
                        self._extract(cid,path,digest)
                        processed += 1
                    except Exception as exc:
                        errors.append(f"{row['name']} / {path.name}: {exc}")
            except Exception as exc:
                errors.append(f"{row['name']}: {exc}")
        return f'Diproses: {processed} | Dilewati: {skipped}\n' + '\n'.join(errors)

    def _extract(self,cid,path,digest):
        pages = self.service.pdf_extractor.extract(path) if path.suffix.lower()=='.pdf' else [self.service.excel_extractor.extract(path)]
        if not pages or not any(p.fields for p in pages):
            raise ValueError(f'{path.name}: tidak ada field yang berhasil diekstrak.')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError('File berubah selama ekstraksi; ulangi scan.')
        row = self.get(cid)
        packed = [dict(fields=p.fields,file_path=str(path),page_number=p.page_number,confidence=p.confidence,
                       extraction_method=p.extraction_method,document_type=p.document_type) for p in pages]
        fields,_ = self.service._merge_fields(CandidatePackage(path.parent,row['name'],(), 'READY'),packed)
        self.service._validate(fields,self.db.required_fields())
        identities = {name_key(str(p.fields['nama_lengkap'])) for p in pages if p.fields.get('nama_lengkap')}
        mismatch = bool(identities and identities != {name_key(row['name'])})
        # Missing document identity also needs explicit review before merging/running.
        with self.db.transaction() as con:
            con.execute('BEGIN IMMEDIATE')
            self._idle(con,cid)
            if con.execute('SELECT 1 FROM create_nik_processed_documents WHERE candidate_id=? AND fingerprint=?',(cid,digest)).fetchone():
                return
            def conflict(field,old,new):
                con.execute('''INSERT OR IGNORE INTO create_nik_document_conflicts(candidate_id,fingerprint,field_name,
                    old_value,new_value,source) VALUES (?,?,?,?,?,?)''',(cid,digest,field,old,new,str(path)))
            if mismatch or not identities:
                conflict('IDENTITAS',row['name'], ' / '.join(sorted(identities)) or 'Nama dokumen tidak ditemukan')
            previous = con.execute('SELECT * FROM create_nik_files WHERE candidate_id=? AND file_path=?',(cid,str(path))).fetchone()
            if previous:
                old_pages = [dict(r) for r in con.execute('SELECT * FROM create_nik_ocr_results WHERE file_id=?',(previous['id'],))]
                con.execute("UPDATE create_nik_processed_documents SET pages_json=? WHERE candidate_id=? AND fingerprint=? AND pages_json='[]'",
                            (json.dumps(old_pages),cid,previous['file_hash_sha256']))
            # Store raw pages for review even when identity does not match. Do not merge the document.
            file_id = con.execute('''INSERT INTO create_nik_files(candidate_id,file_path,file_name,file_hash_sha256,
                file_size,modified_time,candidate_folder,document_type,extraction_version,processing_status,processed_at)
                VALUES (?,?,?,?,?,?,?,?,?,'PROCESSED',?) ON CONFLICT(candidate_id,file_path) DO UPDATE SET
                file_hash_sha256=excluded.file_hash_sha256,file_size=excluded.file_size,modified_time=excluded.modified_time,
                processed_at=excluded.processed_at,processing_status='PROCESSED' RETURNING id''',
                (cid,str(path),path.name,digest,path.stat().st_size,str(path.stat().st_mtime),str(path.parent),
                 'PDF' if path.suffix.lower()=='.pdf' else 'EXCEL',EXTRACTION_VERSION,utc_now())).fetchone()[0]
            for p in pages:
                con.execute('''INSERT INTO create_nik_ocr_results(file_id,page_number,document_type,extraction_method,
                    raw_text,confidence,fields_json,created_at) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(file_id,page_number)
                    DO UPDATE SET fields_json=excluded.fields_json,raw_text=excluded.raw_text''',
                    (file_id,p.page_number,p.document_type,p.extraction_method,p.raw_text,p.confidence,json.dumps(p.fields),utc_now()))
            if not mismatch and identities:
                existing = {r['field_name']:dict(r) for r in con.execute('SELECT * FROM create_nik_field_values WHERE candidate_id=?',(cid,))}
                for name,value in fields.items():
                    if not value.final_value:
                        continue
                    old = existing.get(name)
                    if old and (old['final_value'] or old['reviewed_at']):
                        if self.service._comparable(name,old['final_value']) != self.service._comparable(name,value.final_value):
                            conflict(name,old['final_value'],value.final_value)
                        continue
                    con.execute('''INSERT INTO create_nik_field_values(candidate_id,field_name,raw_value,final_value,
                        source_type,source_file,source_page,confidence,conflict_flag,valid,validation_message)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(candidate_id,field_name) DO UPDATE SET
                        raw_value=excluded.raw_value,final_value=excluded.final_value,source_type=excluded.source_type,
                        source_file=excluded.source_file,source_page=excluded.source_page,confidence=excluded.confidence,
                        conflict_flag=excluded.conflict_flag,valid=excluded.valid,validation_message=excluded.validation_message''',
                        (cid,name,value.raw_value,value.final_value,value.source_type,value.source_file,value.source_page,
                         value.confidence,int(value.conflict_flag),int(value.valid),value.validation_message))
                    if value.conflict_flag:
                        conflict(name,'',value.final_value)
            archive = [dict(page_number=p.page_number,document_type=p.document_type,
                            raw_text=p.raw_text,fields=p.fields,confidence=p.confidence,
                            extraction_method=p.extraction_method) for p in pages]
            con.execute('INSERT INTO create_nik_processed_documents VALUES (?,?,?,?,?)',(cid,digest,str(path),utc_now(),json.dumps(archive)))
