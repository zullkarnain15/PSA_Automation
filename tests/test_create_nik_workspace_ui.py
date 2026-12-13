import pytest
import customtkinter as ctk

from psa_automation.create_nik.hires_import import HireImportRow, ImportResult
from psa_automation.create_nik.models import FIELD_ORDER
from psa_automation.ui.pages.create_nik_workspace_page import CreateNikPage, CandidateDetail, ReviewDateField, filter_rows


def test_filters_dates_inclusive_and_empty_creation_date():
    rows = [dict(name='Alpha',start_date='2026-12-20',nik_created_at=None,display_status='PERLU REVIEW'),
            dict(name='Beta',start_date='2026-12-21',nik_created_at='2026-12-22T08:00:00',display_status='SIAP DIPROSES')]
    assert filter_rows(rows,date_from='20/12/2026',date_to='20/12/2026')==rows[:1]
    assert filter_rows(rows,date_field='nik_created_at',date_from='22/12/2026')==rows[1:]
    assert filter_rows(rows,search='ALP',status='PERLU REVIEW')==rows[:1]
    with pytest.raises(ValueError):
        filter_rows(rows,date_from='23/12/2026',date_to='20/12/2026')
    with pytest.raises(ValueError):
        filter_rows(rows,date_from='31/02/2026')


@pytest.fixture(scope='module')
def root():
    root = ctk.CTk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def page(tmp_path,root):
    page = CreateNikPage(root,tmp_path)
    yield page
    page.shutdown()
    page.destroy()


def add(page,name):
    result = page.workspace.import_rows(ImportResult(rows=[HireImportRow(name,'2026-12-20','Staff','Lokasi','ABC',3)]))
    page.refresh()
    return result


def children(widget):
    for child in widget.winfo_children():
        yield child
        yield from children(child)


def test_import_summary_folder_offer_only_targets_new_rows(page,monkeypatch):
    old = add(page,'Kandidat Lama')
    new = add(page,'Kandidat Baru')
    captured = []
    monkeypatch.setattr(page,'create_folders',lambda ids=None:captured.extend(ids))
    page.import_summary(new)
    button = next(w for w in children(page) if isinstance(w,ctk.CTkButton) and w.cget('text').startswith('Buat folder 1 kandidat'))
    button.invoke()
    assert captured==new.new_candidate_ids
    assert captured!=old.new_candidate_ids
    repeat = add(page,'Kandidat Baru')
    assert not repeat.new_candidate_ids
    page.import_summary(repeat)
    assert not any(isinstance(w,ctk.CTkButton) and w.cget('text').startswith('Buat folder 0') for w in children(page))


def test_compact_review_keeps_all_fields_and_dates_without_writes(page):
    cid = add(page,'Kandidat Sintetis').new_candidate_ids[0]
    before = page.database.candidate_detail(cid)
    dialog = CandidateDetail(page,cid)
    assert set(dialog.entries)==set(FIELD_ORDER)
    assert isinstance(dialog.entries['tanggal_lahir'],ReviewDateField)
    assert isinstance(dialog.business_entries['start_date'],ReviewDateField)
    assert dialog.business_entries['start_date'].get()=='2026-12-20'
    assert page.database.candidate_detail(cid)==before
    dialog.destroy()


def test_loading_start_stop_and_filter_selection(page):
    cid = add(page,'Kandidat Sintetis').new_candidate_ids[0]
    page.table.tree.selection_set(str(cid))
    page.loading(True)
    assert page.progress.cget('mode')=='indeterminate'
    page.loading(False)
    assert page.progress.cget('mode')=='determinate'
    page.search_var.set('Tidak cocok')
    page.refresh()
    assert not page.selected_ids()
    page.reset_filters()
    assert len(page.table.tree.get_children())==1
