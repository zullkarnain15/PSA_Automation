"""Synthetic browser fixtures: exercise real Playwright without connecting to PeopleSoft."""
from __future__ import annotations

from contextlib import contextmanager
import html
import json
from types import SimpleNamespace

import pytest

from psa_automation.create_nik.hires_browser import ManageHiresAdapter, HireReviewRequired, ADDRESS_FIELDS, element_id, row_id
from psa_automation.create_nik.photo import default_photo
from psa_automation.peoplesoft.browser import PeopleSoftBrowserFactory, find_installed_edge
from psa_automation.settings import AppSettings


@pytest.fixture(scope="module")
def browser():
    if find_installed_edge() is None:
        pytest.skip("Edge is required for local Playwright fixtures")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        yield browser
        browser.close()


@pytest.fixture
def adapter(browser):
    # Keep synthetic portal state isolated per test.  A shared browser context
    # made iframe replacement timing depend on unrelated full-suite activity.
    context = browser.new_context()
    page = context.new_page()
    adapter = ManageHiresAdapter(PeopleSoftBrowserFactory(headless=True, operation_timeout_seconds=8))
    adapter.resources = SimpleNamespace(page=page)
    yield adapter
    context.close()


def frame(page, body):
    page.set_content('<iframe title="unrelated" srcdoc="<p>unrelated</p>"></iframe>'
                     '<iframe title="component" srcdoc="' + html.escape(body, quote=True) + '"></iframe>')


def notifications(page, messages, delay=0, repeat=False):
    page.evaluate("""({messages,delay,repeat}) => {
      window.popupClicks=0; const show=()=>{
        if(!messages.length) {window.finished=true; return;}
        const text=repeat ? messages[0] : messages.shift();
        const node=document.createElement('div'); node.setAttribute('role','dialog');
        const p=document.createElement('p');p.textContent=text;node.append(p);
        const button=document.createElement('button');button.id='#ICOK';button.textContent='OK';
        button.onclick=()=>{window.popupClicks++;node.remove();setTimeout(show,40);};
        node.append(button);document.body.append(node);
      }; setTimeout(show,delay);
    }""", dict(messages=messages, delay=delay, repeat=repeat))


@pytest.mark.parametrize("count", [0, 2, 5])
def test_dynamic_notification_count(adapter, count):
    adapter.page.set_content("<p>Waiting</p>")
    notifications(adapter.page, [f"Information number {i}" for i in range(count)])
    adapter.wait(lambda: adapter.page.evaluate("window.finished"), "notifications")
    assert adapter.page.evaluate("window.popupClicks") == count


def test_late_popup_during_expected_result(adapter):
    adapter.page.set_content("<p>Waiting</p>")
    notifications(adapter.page, ["Information delayed"], delay=500)
    adapter.wait(lambda: adapter.page.evaluate("window.finished"), "late result")
    assert adapter.page.evaluate("window.popupClicks") == 1


def test_repeated_popup_stops_without_infinite_loop(adapter):
    adapter.page.set_content("<p>Waiting</p>")
    notifications(adapter.page, ["Same notification"], repeat=True)
    with pytest.raises(HireReviewRequired, match="berulang"):
        adapter.wait(lambda: False, "repeat")
    assert adapter.page.evaluate("window.popupClicks") == 3


def test_validation_popup_not_treated_as_success(adapter):
    adapter.page.set_content("<p>Waiting</p>")
    notifications(adapter.page, ["Error: salary value invalid"])
    with pytest.raises(HireReviewRequired, match="error/validasi"):
        adapter.wait(lambda: True, "error")
    assert adapter.page.evaluate("window.popupClicks") == 0


def test_frame_replaced_and_suffix_not_hardcoded(adapter):
    frame(adapter.page, '<input id="JOB_GRADE$8" maxlength="3"><a id="JOB_GRADE$prompt$img">lookup</a>')
    adapter.fill(row_id("JOB_GRADE"), "08")
    adapter.page.evaluate("""()=>{
      document.querySelector('iframe[title=component]').remove();
      const el=document.createElement('iframe');el.srcdoc='<input id="JOB_GRADE$19" maxlength="3">';document.body.append(el);
    }""")
    adapter.fill(row_id("JOB_GRADE"), "09")
    assert adapter.one(row_id("JOB_GRADE")).input_value() == "09"
    with pytest.raises(HireReviewRequired, match="maxlength"):
        adapter.fill(row_id("JOB_GRADE"), "12345")


def test_slow_loading_blocks_predicate(adapter):
    frame(adapter.page, '<input id="value"><script>window.loading=true;function isLoaderInProcess(){return window.loading;}setTimeout(()=>window.loading=false,700);</script>')
    adapter.fill(element_id("value"), "ready")
    assert adapter.one(element_id("value")).input_value() == "ready"


def search_body(duplicate=False):
    rows = '<tr><td>12/20/2026</td><td><a id="APPLICANT$17" href="#" onclick="detail();return false">Kandidat Sintetis</a></td></tr>'
    if duplicate:
        rows += rows.replace("$17", "$21")
    return f'''<input id="HR_MNGHIRE_WRK_START_DT"><input id="HR_MNGHIRE_WRK_END_DT">
    <button id="HR_MNGHIRE_WRK_REFRESH_BTN" onclick="setTimeout(()=>document.querySelector('tbody').innerHTML=window.rows,500)">Refresh</button>
    <table><tbody><tr><td>Old result</td></tr></tbody></table>
    <script>window.rows={json.dumps(rows)};
    function detail(){{document.body.innerHTML='<p>Kandidat Sintetis</p><p>12/20/2026</p><input id="HR_MNGDET_WRK_EMPLID" value="00000012345" disabled><button id="HR_MNGHIRE_WRK_HR_ADD_JOB$9$">Add Job</button>';}}</script>'''


def test_refresh_wait_and_exact_row_match(adapter):
    frame(adapter.page, search_body())
    nik = adapter.open_candidate(dict(name_key="kandidat sintetis", start_date="2026-12-20"))
    assert nik == "00000012345"


def test_duplicate_search_rows_require_review(adapter):
    frame(adapter.page, search_body(duplicate=True))
    with pytest.raises(HireReviewRequired, match="Lebih dari satu"):
        adapter.open_candidate(dict(name_key="kandidat sintetis", start_date="2026-12-20"))


def job_body(upload_failure=False):
    return '''
    <button id="HR_MNGHIRE_WRK_HR_ADD_JOB$12$">Add Job</button>
    <select id="JOB_ACTION_REASON$7"><option value="FST">First Job</option></select>
    <button role="tab">Job Information</button>
    <select id="JOB_EMPL_CLASS$7"><option value="CTR">Contract</option></select>
    <label for="actual-contract">Contract Number</label><input id="actual-contract">
    <button id="DERIVED_HR_CONTRACT_NEXT_BTN$7" onclick="document.getElementById('actual-contract').value='SYNTHETIC-01';parent.contractClicks++">Next Contract Number</button>
    <button role="tab">Salary Plan</button><input id="JOB_SAL_ADMIN_PLAN$7" maxlength="4"><input id="JOB_GRADE$7" maxlength="3">
    <button role="tab">Compensation</button><input id="COMPENSATION_COMPRATE$7">
    <button id="DERIVED_HR_CMP_CALC_COMP_BTN$7" onclick="parent.calculateClicks++;this.dataset.calculated='yes'">Calculate Compensation</button>
    <button role="tab">Employee Photo</button>
    <button id="DERIVED_HR_ADD_PHOTO_BTN$IMG$7" onclick="parent.photo()">Add Photo</button>
    <button id="#ICSave" onclick="parent.saved++;const result=document.createElement('input');result.id='HR_MNGDET_WRK_EMPLID';result.value='00000012345';result.disabled=true;document.body.append(result)">Save</button>
    '''


def test_job_calculate_button_upload_frame_and_unverified_save(adapter):
    frame(adapter.page, job_body())
    adapter.page.evaluate("""() => {
      window.contractClicks=0;window.calculateClicks=0;window.saved=0;
      window.photo=()=>{
        const modal=document.createElement('iframe');modal.title='photo';
        modal.srcdoc=`<form><input type="file" name="#ICOrigFileName" onchange="document.getElementById('Upload').disabled=false">
        <button type="button" id="Upload" disabled onclick="parent.document.querySelector('iframe[title=photo]').remove()">Upload</button></form>`;
        document.body.append(modal);
      };
    }""")
    stages = []
    verified = adapter.add_job({}, dict(salary_admin_plan="08", salary_grade="08", compensation_rate="4500000.00"),
                               default_photo(AppSettings()), lambda stage, text: stages.append(stage))
    assert verified is False
    assert adapter.page.evaluate("window.calculateClicks") == 1
    assert adapter.page.evaluate("window.contractClicks") == 1
    assert adapter.page.evaluate("window.saved") == 1
    assert stages.index("CONTRACT_REQUESTED") < stages.index("CONTRACT_READY")
    assert stages[-1] == "JOB_SAVE_REQUESTED"
    assert adapter.one(row_id("JOB_GRADE")).input_value() == "08"


def test_existing_contract_not_regenerated(adapter):
    frame(adapter.page, job_body().replace('id="actual-contract">', 'id="actual-contract" value="ALREADY-EXISTS">'))
    assert adapter.contract_number() == "ALREADY-EXISTS"


def test_missing_contract_marker_blocks_without_guess(adapter):
    frame(adapter.page, '<button id="DERIVED_HR_CONTRACT_NEXT_BTN$8">Next Contract Number</button>')
    with pytest.raises(HireReviewRequired, match="observasi"):
        adapter.contract_number()


def test_person_address_split_existing_row_and_checkpoint_callback(adapter):
    main = '''
    <button id="HR_MNGHIRE_WRK_HR_ADD_PERSON$9$">Add Person</button>
    <input id="NAMES_EFFDT$8"><input id="PERS_DATA_EFFDT_EFFDT$8">
    <input id="PERSON_BIRTHDATE"><input id="PERSON_BIRTHSTATE"><input id="PERSON_BIRTHPLACE">
    <select id="PERS_DATA_EFFDT_SEX$8"><option value="M">Male</option></select>
    <select id="PERS_DATA_EFFDT_HIGHEST_EDUC_LVL$8"><option value="H">S1</option></select>
    <select id="PERS_DATA_EFFDT_MAR_STATUS$8"><option value="S">Single</option></select>
    <button role="tab">Contact Information</button>
    <table><tbody><tr id="trADDRESS_TYPE_VW$0_row8"><td>
    <select id="ADDRESS_TYPE_VW_ADDRESS_TYPE$56$$8"><option value="KTP">KTP</option></select>
    <a id="ADDR_HISTORY_BTN$8" href="#" onclick="parent.showHistory();return false">Address History</a>
    </td></tr></tbody></table>
    <select id="PERSONAL_PHONE_PHONE_TYPE$8"><option value="CELL">Mobile 1</option></select>
    <input id="PERSONAL_PHONE_PHONE$8"><button role="tab">Regional</button>
    <input id="DIVERS_RELIGION_RELIGION_CD$8"><button id="#ICSave" onclick="parent.personSave()">Save</button>
    '''
    address = "".join(f'<input id="{identifier}" maxlength="55">' for identifier in ADDRESS_FIELDS.values())
    address += '<button id="DERIVED_ADDRESS_OK_PB" onclick="parent.captureAddress();parent.showHistory()">OK Address</button>'
    history = '<a id="DERIVED_ADDR_UPDATE_ADDRESS$8" href="#" onclick="parent.showAddress();return false">Edit Address</a><button id="#ICSave" onclick="parent.showMain()">OK History</button>'
    frame(adapter.page, main)
    adapter.page.evaluate("""({main,address,history}) => {
       const component=()=>document.querySelector('iframe[title=component]');
       window.showMain=()=>component().srcdoc=main;
       window.showHistory=()=>component().srcdoc=history;
       window.showAddress=()=>component().srcdoc=address;
       window.captureAddress=()=>{window.addressValues={};component().contentDocument.querySelectorAll('input').forEach(e=>window.addressValues[e.id]=e.value);};
       window.personSave=()=>{
         window.phone=component().contentDocument.querySelector('[id="PERSONAL_PHONE_PHONE$8"]').value;
         component().srcdoc='<p>Kandidat Sintetis</p><p>12/20/2026</p><input id="HR_MNGDET_WRK_EMPLID" value="00000012345" disabled><button id="HR_MNGHIRE_WRK_HR_ADD_JOB$12$">Add Job</button>';
       };
    }""", dict(main=main, address=address, history=history))
    data = dict(name_effective_date="2026-12-20", personal_effective_date="2026-12-20", tanggal_lahir="1995-07-21",
                provinsi_lahir_code="JT", tempat_lahir="KOTA CONTOH", jenis_kelamin="Male", pendidikan="S1",
                status_perkawinan="Single", nomor_telepon="081200000000", agama_code="MSL",
                alamat_jalan_ktp="JL CONTOH 1", rt_rw_ktp="001/002", kelurahan_ktp="DESA CONTOH",
                kabupaten_kota_ktp="KOTA CONTOH", provinsi_ktp_code="JB", kecamatan_ktp="KECAMATAN CONTOH",
                kode_pos="NEVER SENT")
    saves = []
    nik = adapter.add_person(dict(name_key="kandidat sintetis", start_date="2026-12-20"), data, lambda: saves.append("before_save"))
    assert nik == "00000012345"
    assert saves == ["before_save"]
    assert adapter.page.evaluate("window.phone") == "081200000000"
    assert adapter.page.evaluate("window.addressValues") == {selector: data[field] for field, selector in ADDRESS_FIELDS.items()}




def test_upload_failure_does_not_save_job(adapter):
    frame(adapter.page, job_body())
    adapter.page.evaluate("""()=>{
      window.contractClicks=window.calculateClicks=window.saved=0;
      window.photo=()=>{
        const modal=document.createElement('iframe');modal.title='photo';
        modal.srcdoc=`<form><input type="file" name="#ICOrigFileName"><button type="button" id="Upload">Upload</button></form>`;
        document.body.append(modal);
      };
    }""")
    with pytest.raises(HireReviewRequired, match="modal upload"):
        adapter.add_job({}, dict(salary_admin_plan="08", salary_grade="08", compensation_rate="4500000.00"),
                        default_photo(AppSettings()), lambda *_: None)
    assert adapter.page.evaluate("window.saved") == 0


def test_slow_popup_close_is_clicked_only_once(adapter):
    adapter.page.set_content('''<div role="dialog"><p>Information saved</p>
      <button id="#ICOK" onclick="window.clicks++;setTimeout(()=>this.parentElement.remove(),700)">OK</button></div>
      <script>window.clicks=0</script>''')
    adapter.wait(lambda: not adapter.visible(element_id("#ICOK")), "popup close")
    assert adapter.page.evaluate("window.clicks") == 1


def test_stuck_popup_does_not_retry_click(adapter):
    adapter.page.set_content('''<div role="dialog"><p>Information pending</p>
      <button id="#ICOK" onclick="window.clicks++">OK</button></div>
      <script>window.clicks=0</script>''')
    with pytest.raises(HireReviewRequired, match="tidak mengalami kemajuan"):
        adapter.wait(lambda: False, "stuck popup")
    assert adapter.page.evaluate("window.clicks") == 1


def test_mismatched_contract_blocks_calculate_and_save(adapter):
    frame(adapter.page, job_body().replace('id="actual-contract">', 'id="actual-contract" value="OTHER-CONTRACT">'))
    adapter.page.evaluate("window.contractClicks=window.calculateClicks=window.saved=0")
    with pytest.raises(HireReviewRequired, match="kontrak PeopleSoft berbeda"):
        adapter.add_job({"contract_number": "EXPECTED-CONTRACT"}, {}, default_photo(AppSettings()), lambda *_: None)
    assert adapter.page.evaluate("[window.contractClicks, window.calculateClicks, window.saved]") == [0, 0, 0]
