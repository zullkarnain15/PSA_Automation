import json
import sqlite3
import threading
from types import SimpleNamespace

import pytest

from psa_automation.create_nik.database import CreateNikDatabase, MIGRATIONS
from psa_automation.create_nik.hires_import import HireImportRow, ImportResult
from psa_automation.create_nik.models import CandidatePackage
from psa_automation.create_nik.service import CreateNikService
from psa_automation.create_nik.workspace import CandidateWorkspace


@pytest.fixture
def workspace(tmp_path):
    db = CreateNikDatabase(tmp_path/'review.db')
    db.migrate()
    return CandidateWorkspace(db,CreateNikService(db,tmp_path/'reports'))


def add(workspace,name='Kandidat Sintetis',job='Staff'):
    return workspace.import_rows(ImportResult(rows=[HireImportRow(name,'2026-12-20',job,'Lokasi','ABC',3)]))


def values(workspace,cid):
    return {r['field_name']:r['final_value'] for r in workspace.db.candidate_detail(cid)['fields']}


def fake_extractor(workspace,monkeypatch,fields):
    calls = []
    def extract(path):
        calls.append(path)
        return [SimpleNamespace(page_number=1,document_type='KTP',raw_text='synthetic',confidence=0.99,
                                extraction_method='TEXT_LAYER',fields=fields.copy())]
    monkeypatch.setattr(workspace.service.pdf_extractor,'extract',extract)
    return calls


def scan(workspace,cid):
    return workspace.scan_extract([cid],lambda *args:None,threading.Event())


def test_reimport_skips_every_change_and_keeps_checkpoint(workspace):
    assert add(workspace).new==1
    row=workspace.rows()[0]
    cid,hid=row['candidate_id'],row['hire_id']
    workspace.db.save_review(cid,{'nama_lengkap':'Edited name','nomor_telepon':'08123'},'TEST')
    workspace.store.record_person(hid,'0099001')
    workspace.store.checkpoint(hid,'JOB_SAVE_REQUESTED',status='PERLU VERIFIKASI')
    before=workspace.store.get(hid)
    detail=workspace.db.candidate_detail(cid)
    result=add(workspace,' kandidat   SINTETIS ','Changed')
    assert result.existing==1 and result.conflicts==0 and result.new==0
    assert workspace.store.get(hid)==before
    assert workspace.db.candidate_detail(cid)==detail
    assert len(workspace.rows())==1


def test_folder_reuse_ownership_and_contents(workspace,tmp_path):
    add(workspace)
    cid=workspace.rows()[0]['candidate_id']
    folder=workspace.create_folder(cid,tmp_path/'docs')
    (folder/'keep.txt').write_text('preserve')
    assert workspace.create_folder(cid,tmp_path/'other')==folder
    assert (folder/'keep.txt').read_text()=='preserve'
    marker=folder/'.psa-candidate.json'
    data=json.loads(marker.read_text())
    data['candidate_id']=999
    marker.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='Konflik'):
        workspace.create_folder(cid,tmp_path/'docs')


def test_scan_rename_skip_and_incremental_conflicts(workspace,tmp_path,monkeypatch):
    add(workspace)
    row=workspace.rows()[0]
    cid,hid=row['candidate_id'],row['hire_id']
    folder=workspace.create_folder(cid,tmp_path/'docs')
    fields={'nama_lengkap':'Kandidat Sintetis','nomor_telepon':'081200000000','tempat_lahir':'Kota Contoh'}
    calls=fake_extractor(workspace,monkeypatch,fields)
    doc=folder/'one.pdf'
    doc.write_bytes(b'synthetic-one')
    assert 'Diproses: 1' in scan(workspace,cid)
    assert values(workspace,cid)['nama_lengkap']=='Kandidat Sintetis'
    assert workspace.get(cid)['name']=='Kandidat Sintetis'
    doc.rename(folder/'renamed.pdf')
    assert 'Dilewati: 1' in scan(workspace,cid)
    assert len(calls)==1
    workspace.db.save_review(cid,{'nomor_telepon':'080000000000','agama':''},'TEST')
    workspace.store.record_person(hid,'0099001')
    workspace.store.checkpoint(hid,'JOB_SAVE_REQUESTED',status='PERLU VERIFIKASI')
    before=workspace.store.get(hid)
    fields.update(nomor_telepon='089999999999',agama='Islam',pendidikan='S1')
    (folder/'two.pdf').write_bytes(b'synthetic-two')
    scan(workspace,cid)
    assert len(calls)==2
    final=values(workspace,cid)
    assert final['nomor_telepon']=='080000000000' and final['agama']==''
    assert final['pendidikan']=='S1'
    assert workspace.store.get(hid)==before
    conflicts={r['field_name'] for r in workspace.conflicts(cid)}
    assert {'nomor_telepon','agama'}<=conflicts
    assert not workspace.store.claim(hid,'TEST')
    assert workspace.issues(cid)[0]=='Konflik dokumen/identitas belum direview.'
    workspace.resolve_conflicts(cid)
    assert not workspace.conflicts(cid)
    assert final==values(workspace,cid)


def test_identity_mismatch_never_merges_or_creates_candidate(workspace,tmp_path,monkeypatch):
    add(workspace)
    cid=workspace.rows()[0]['candidate_id']
    folder=workspace.create_folder(cid,tmp_path/'docs')
    fake_extractor(workspace,monkeypatch,{'nama_lengkap':'Orang Lain','nomor_telepon':'081200000000'})
    (folder/'wrong.pdf').write_bytes(b'wrong')
    scan(workspace,cid)
    assert values(workspace,cid)=={}
    assert len(workspace.rows())==1
    assert workspace.conflicts(cid)[0]['field_name']=='IDENTITAS'
    assert not workspace.store.claim(workspace.get(cid)['hire_id'],'TEST')


def test_extraction_failure_retry_and_stop(workspace,tmp_path,monkeypatch):
    add(workspace)
    cid=workspace.rows()[0]['candidate_id']
    folder=workspace.create_folder(cid,tmp_path/'docs')
    (folder/'one.pdf').write_bytes(b'doc')
    def fail(path):
        raise RuntimeError('Synthetic extraction failure')
    monkeypatch.setattr(workspace.service.pdf_extractor,'extract',fail)
    assert 'Synthetic extraction failure' in scan(workspace,cid)
    calls=fake_extractor(workspace,monkeypatch,{'nama_lengkap':'Kandidat Sintetis'})
    cancel=threading.Event()
    cancel.set()
    workspace.scan_extract([cid],lambda *args:None,cancel)
    assert not calls
    assert 'Diproses: 1' in scan(workspace,cid)


def test_v5_migration_backup_keeps_legacy_and_never_guesses_link(tmp_path):
    path=tmp_path/'old.db'
    with sqlite3.connect(path) as con:
        for version,sql in MIGRATIONS[:5]:
            con.executescript(sql)
            con.execute('INSERT INTO schema_version VALUES (?,?)',(version,'old'))
    db=CreateNikDatabase(path)
    _,records=db.create_batch(tmp_path,'TEST',[CandidatePackage(tmp_path/'legacy','Legacy Person',(),'NEW')])
    cid=records[0][0]
    db.save_review(cid,{'nama_lengkap':'Kandidat Sintetis','joint_date':'20/12/2026','nomor_telepon':'08123'},'TEST')
    db.record_nik_created(cid,'0099001')
    before=db.candidate_detail(cid)
    db.migrate()
    assert len(list(tmp_path.glob('old.db.backup-*')))==1
    assert db.candidate_detail(cid)==before
    workspace=CandidateWorkspace(db,CreateNikService(db,tmp_path/'reports'))
    assert workspace.get(cid)['hire_id'] is None
    result=add(workspace)
    assert result.existing==1 and result.new==0
    assert db.candidate_detail(cid)==before
    workspace.save_import(cid,dict(name='Kandidat Sintetis',start_date='2026-12-20',job='Staff',location='Lokasi',company='ABC'))
    row=workspace.get(cid)
    assert row['employee_id']=='0099001' and row['checkpoint']=='PERSON_SAVED'
    db.migrate()
    assert len(list(tmp_path.glob('old.db.backup-*')))==1


def test_open_workspace_is_read_only_for_review_fields(workspace,tmp_path):
    add(workspace)
    cid=workspace.rows()[0]['candidate_id']
    workspace.db.save_review(cid,{'nama_lengkap':'Old reviewed','first_name':'Keep','provinsi_ktp_code':''},'TEST')
    before=workspace.db.candidate_detail(cid)
    reopened=CandidateWorkspace(workspace.db,workspace.service)
    reopened.status(reopened.get(cid))
    assert workspace.db.candidate_detail(cid)==before


def test_changed_file_keeps_both_extraction_archives(workspace,tmp_path,monkeypatch):
    add(workspace)
    cid=workspace.rows()[0]['candidate_id']
    folder=workspace.create_folder(cid,tmp_path/'docs')
    fields={'nama_lengkap':'Kandidat Sintetis','tempat_lahir':'Kota A'}
    fake_extractor(workspace,monkeypatch,fields)
    path=folder/'same.pdf'
    path.write_bytes(b'old')
    scan(workspace,cid)
    fields['tempat_lahir']='Kota B'
    path.write_bytes(b'new content')
    assert workspace.pending_documents(cid)
    scan(workspace,cid)
    assert not workspace.pending_documents(cid)
    assert values(workspace,cid)['tempat_lahir']=='Kota A'
    with workspace.db.connect() as con:
        archives=[json.loads(r[0]) for r in con.execute('SELECT pages_json FROM create_nik_processed_documents')]
    assert {a[0]['fields']['tempat_lahir'] for a in archives}=={'Kota A','Kota B'}


def test_folder_collision_between_candidates(workspace,tmp_path):
    add(workspace)
    first=workspace.rows()[0]['candidate_id']
    path=workspace.create_folder(first,tmp_path/'docs')
    add(workspace,'Kandidat Kedua')
    second=workspace.rows()[0]['candidate_id']
    with workspace.db.transaction() as con:
        con.execute('UPDATE create_nik_candidates SET candidate_folder=? WHERE id=?',(str(path),second))
    with pytest.raises(ValueError,match='Konflik'):
        workspace.create_folder(second,tmp_path/'docs')


def test_explicit_legacy_link_preserves_both_records(workspace,tmp_path):
    add(workspace)
    source=workspace.rows()[0]
    _,records=workspace.db.create_batch(tmp_path,'TEST',[CandidatePackage(tmp_path/'old','Old',(),'NEW')])
    cid=records[0][0]
    workspace.db.save_review(cid,{'nama_lengkap':'Kandidat Sintetis'},'TEST')
    workspace=CandidateWorkspace(workspace.db,workspace.service)
    before=workspace.db.candidate_detail(cid)
    workspace.link_legacy(cid,source['candidate_id'])
    assert workspace.get(cid)['hire_id']==source['hire_id']
    assert workspace.get(source['candidate_id'])['hire_id'] is None
    assert workspace.db.candidate_detail(cid)==before
    assert len(workspace.rows())==2


def test_early_schema_upgrade_retains_retired_fields(tmp_path):
    db=CreateNikDatabase(tmp_path/'v1.db')
    with db.transaction() as con:
        con.executescript(MIGRATIONS[0][1])
        con.execute("INSERT INTO schema_version VALUES (1,'old')")
        con.execute("INSERT INTO create_nik_batches(id,source_root,extraction_version,processing_mode,status,created_at) VALUES (1,'','old','TEST','READY','old')")
        con.execute("INSERT INTO create_nik_candidates(id,batch_id,candidate_folder,candidate_name,status,created_at,updated_at) VALUES (1,1,'','Legacy','READY','old','old')")
        con.execute("INSERT INTO create_nik_field_values(candidate_id,field_name,final_value) VALUES (1,'alamat_darurat','Preserved')")
    db.migrate()
    assert db.candidate_detail(1)['fields'][0]['final_value']=='Preserved'
    assert list(tmp_path.glob('v1.db.backup-*'))
