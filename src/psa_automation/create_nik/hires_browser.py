"""Manage Hires adapter. Selectors are sourced from the supplied recordings/HTML.

No production success marker was supplied for the final Save: it stays unverified.
All row suffixes and frame positions are resolved at runtime.
"""
from __future__ import annotations

from datetime import date
import re
import time

from psa_automation.peoplesoft.playwright_adapter import PlaywrightPeopleSoftAdapter
from psa_automation.peoplesoft.selectors import BUSY_SELECTORS

from .hires_import import name_key, normalize_date
from .photo import validate_photo


class HireReviewRequired(RuntimeError):
    pass


def element_id(value: str) -> str:
    return f'[id="{value}"]'


def row_id(prefix: str) -> str:
    return f':is(input,select,button,a)[id^="{prefix}$"]:not([id*="$prompt"]):not([id*="$img"]):not([id*="$lbl"])'


ADDRESS_FIELDS = {
    "alamat_jalan_ktp": "DERIVED_ADDRESS_ADDRESS1",
    "rt_rw_ktp": "DERIVED_ADDRESS_ADDRESS3",
    "kelurahan_ktp": "DERIVED_ADDRESS_ADDRESS4",
    "kabupaten_kota_ktp": "DERIVED_ADDRESS_CITY",
    "provinsi_ktp_code": "DERIVED_ADDRESS_STATE",
    "kecamatan_ktp": "DERIVED_ADDRESS_COUNTY",
}
EDUCATION = {"sd": "A", "smp": "B", "sma": "C", "smk": "C", "sma/sederajat": "C",
             "d1": "D", "d2": "E", "d3": "F", "d4": "G", "s1": "H", "s2": "I", "s3": "J"}


class ManageHiresAdapter(PlaywrightPeopleSoftAdapter):
    def __init__(self, *args, date_format="%m/%d/%Y", **kwargs):
        super().__init__(*args, **kwargs)
        self.date_format = date_format
        self.log = lambda message: None
        self._notification_counts: dict[str, int] = {}
        self._native_error = ""

    def _handle_dialog(self, dialog):
        message = dialog.message
        self.log(f"Popup browser: {message}")
        self._notification_counts[message] = self._notification_counts.get(message, 0) + 1
        if self._is_error(message) or self._notification_counts[message] > 3 or dialog.type != "alert":
            self._native_error = "Popup browser membutuhkan pemeriksaan: " + message
            dialog.dismiss()
        else:
            dialog.accept()

    @staticmethod
    def _is_error(text: str) -> bool:
        return bool(re.search(r"\b(error|invalid|failed|failure|cannot|unable|required|must|duplicate|not valid|not allowed|not found|gagal|kesalahan|wajib)\b", text, re.I))

    def scopes(self):
        # page.frames includes main_frame; avoid counting it twice through page.
        return list(self.page.frames)

    def visible(self, selector: str):
        matches = []
        for frame in self.scopes():
            try:
                items = frame.locator(selector)
                matches.extend(items.nth(i) for i in range(items.count()) if items.nth(i).is_visible())
            except Exception:
                continue  # A detached frame is resolved again on the next poll.
        return matches

    def busy(self) -> bool:
        for frame in self.scopes():
            try:
                if frame.evaluate("() => typeof isLoaderInProcess === 'function' && isLoaderInProcess()"):
                    return True
                for selector in BUSY_SELECTORS:
                    items = frame.locator(selector)
                    if any(items.nth(i).is_visible() for i in range(items.count())):
                        return True
            except Exception:
                return True
        return False

    def notification(self) -> bool:
        if self._native_error:
            raise HireReviewRequired(self._native_error)
        buttons = self.visible(element_id("#ICOK"))
        if not buttons:
            return False
        if len(buttons) != 1:
            raise HireReviewRequired("Beberapa popup OK aktif; tidak dapat menentukan popup teratas.")
        button = buttons[0]
        read_message = """e => {
            let node=e.parentElement;
            while(node && node.tagName!=='BODY') {
                const text=(node.innerText || '').trim();
                if(text.replace(/OK/gi,'').trim() && !node.querySelector('input[type=text], select')) return text;
                node=node.parentElement;
            }
            return (e.ownerDocument.body.innerText || '').trim();
        }"""
        text = button.evaluate(read_message)
        if not text.strip() or text.strip().upper() == "OK":
            raise HireReviewRequired("Teks popup tidak dapat dibaca; perlu pemeriksaan.")
        self.log(f"Pemberitahuan: {text}")
        if self._is_error(text):
            raise HireReviewRequired("PeopleSoft menampilkan error/validasi: " + text)
        self._notification_counts[text] = self._notification_counts.get(text, 0) + 1
        if self._notification_counts[text] > 3:
            raise HireReviewRequired("Popup berulang tanpa kemajuan: " + text)
        # Keep the actual node: a locator could resolve to the next popup after
        # a postback. Never send another OK while this click is still pending.
        handle = button.element_handle()
        try:
            button.click(timeout=1500)
            deadline = time.monotonic() + self.waits.timeout_ms / 1000
            while time.monotonic() < deadline:
                try:
                    if not handle.evaluate("e => e.isConnected") or not handle.is_visible():
                        return True
                    if handle.evaluate(read_message) != text:
                        return True
                except Exception:
                    if self.page.is_closed():
                        raise HireReviewRequired("Browser ditutup saat menunggu popup.")
                    return True  # Frame/document was replaced; resolve the next popup.
                self.page.wait_for_timeout(75)
            raise HireReviewRequired("Popup tidak mengalami kemajuan setelah OK; periksa PeopleSoft sebelum retry.")
        finally:
            if handle:
                handle.dispose()
        return True

    def wait(self, predicate, description: str, *, timeout: float | None = None):
        deadline = time.monotonic() + (timeout or self.waits.timeout_ms / 1000)
        stable_since = None
        while time.monotonic() < deadline:
            if self.notification():
                stable_since = None
                continue
            result = None
            if not self.busy():
                try:
                    result = predicate()
                except HireReviewRequired:
                    raise
                except Exception:
                    result = None
            if result:
                if stable_since is None:
                    stable_since = time.monotonic()
                elif time.monotonic() - stable_since >= .35:
                    return result
            else:
                stable_since = None
            self.page.wait_for_timeout(75)  # Poll UI state, not a fixed completion delay.
        raise HireReviewRequired(f"Timeout: {description}. Periksa keadaan PeopleSoft sebelum retry.")

    def one(self, selector: str, *, editable=False):
        def locate():
            matches = self.visible(selector)
            if len(matches) > 1:
                raise HireReviewRequired(f"Baris aktif ambigu untuk {selector}.")
            if len(matches) == 1 and (matches[0].is_editable() if editable else matches[0].is_enabled()):
                return matches[0]
            return None
        return self.wait(locate, f"elemen {selector}")

    def click(self, selector: str):
        self._notification_counts.clear()
        self.one(selector).click()

    def watch_change(self):
        token = str(time.monotonic_ns())
        for scope in self.scopes():
            scope.evaluate("""token => {
                window.__psaTransition=token; window.__psaTransitionChanged=false;
                if(window.__psaTransitionObserver) window.__psaTransitionObserver.disconnect();
                window.__psaTransitionObserver=new MutationObserver(()=>window.__psaTransitionChanged=true);
                window.__psaTransitionObserver.observe(document.body,{childList:true,subtree:true,characterData:true,attributes:true});
            }""", token)
        return token

    def changed(self, token):
        return any(scope.evaluate("token => window.__psaTransition!==token || window.__psaTransitionChanged", token) for scope in self.scopes())

    def fill(self, selector: str, value: str):
        self._notification_counts.clear()
        field = self.one(selector, editable=True)
        maximum = field.get_attribute("maxlength")
        if maximum and len(value) > int(maximum):
            raise HireReviewRequired(f"Nilai melebihi maxlength {maximum} pada {selector}; tidak dipotong.")
        field.fill(value)
        field.press("Tab")
        self.wait(lambda: any(item.input_value() == value for item in self.visible(selector)), f"nilai {selector}")

    def select(self, selector: str, value: str, aliases=()):
        self._notification_counts.clear()
        field = self.one(selector)
        options = field.locator("option").evaluate_all("es => es.map(e=>({value:e.value,text:e.textContent.trim()}))")
        matches = [item for item in options if item["value"] == value or name_key(item["text"]) in {name_key(value), *map(name_key, aliases)}]
        if len(matches) != 1:
            raise HireReviewRequired(f"Pilihan {value!r} tidak unik/tersedia pada {selector}.")
        selected = matches[0]["value"]
        field.select_option(value=selected)
        self.wait(lambda: any(item.input_value() == selected for item in self.visible(selector)), f"dropdown {selector}")

    def semantic(self, role: str, label: str):
        def locate():
            found = []
            for scope in self.scopes():
                matches = scope.get_by_role(role, name=label, exact=True)
                found.extend(matches.nth(i) for i in range(matches.count()) if matches.nth(i).is_visible())
            if len(found) > 1:
                raise HireReviewRequired(f"Elemen {label} ambigu.")
            return found[0] if found and found[0].is_enabled() else None
        return self.wait(locate, label)

    def tab(self, label: str, marker: str):
        self._notification_counts.clear()
        self.semantic("tab", label).click()
        self.one(marker)

    def date_text(self, iso: str) -> str:
        return date.fromisoformat(iso).strftime(self.date_format)

    def navigate(self):
        if self.visible(element_id("HR_MNGHIRE_WRK_START_DT")):
            return
        self.semantic("menuitem", "Workforce Administration").click()
        self.click(element_id("fldra_CO_PERSONAL_INFORMATION"))
        self.click('[id="crefli_HC_HR_MANAGE_HIRES"] > a')
        self.one(element_id("HR_MNGHIRE_WRK_START_DT"))

    def open_candidate(self, hire: dict) -> str:
        self._notification_counts.clear()
        self.navigate()
        value = self.date_text(hire["start_date"])
        self.fill(element_id("HR_MNGHIRE_WRK_START_DT"), value)
        self.fill(element_id("HR_MNGHIRE_WRK_END_DT"), value)
        refresh = self.one(element_id("HR_MNGHIRE_WRK_REFRESH_BTN"))
        # Observe actual DOM changes from Refresh, rather than accepting stale rows.
        refresh.evaluate("""e => {
            const w=e.ownerDocument.defaultView; w.__psaHireChanged=false;
            if(w.__psaHireObserver) w.__psaHireObserver.disconnect();
            w.__psaHireObserver=new MutationObserver(()=>w.__psaHireChanged=true);
            w.__psaHireObserver.observe(e.ownerDocument.body,{childList:true,subtree:true,characterData:true});
        }""")
        refresh.click()
        self.wait(lambda: any(frame.evaluate("() => window.__psaHireChanged === true || !window.__psaHireObserver") for frame in self.scopes() if frame.locator(element_id("HR_MNGHIRE_WRK_START_DT")).count()), "Refresh hasil Manage Hires")
        found = []
        seen_pages = set()
        while True:
            links = self.visible(row_id("APPLICANT"))
            signature = tuple(link.inner_text() + link.locator("xpath=ancestor::tr[1]").inner_text() for link in links)
            if signature in seen_pages:
                raise HireReviewRequired("Pagination tidak mengalami kemajuan.")
            seen_pages.add(signature)
            for link in links:
                link.scroll_into_view_if_needed()
                cells = link.locator("xpath=ancestor::tr[1]").locator(":scope > td").all_inner_texts()
                dates = []
                for cell in cells:
                    try:
                        dates.append(normalize_date(cell.strip(), day_first=self.date_format == "%d/%m/%Y"))
                    except ValueError:
                        pass
                if name_key(link.inner_text()) == hire["name_key"] and hire["start_date"] in dates:
                    found.append((len(seen_pages), link.get_attribute("id")))
            # Resolve pagination from rendered accessible labels, never guessed PeopleSoft IDs.
            next_links = []
            for scope in self.scopes():
                for role in ("link", "button"):
                    items = scope.get_by_role(role, name=re.compile(r"^(?:Next|Next Page|Next row of data|Next set of rows)$", re.I))
                    next_links.extend(items.nth(i) for i in range(items.count()) if items.nth(i).is_visible() and items.nth(i).is_enabled())
            if not next_links:
                break
            if len(next_links) != 1 or len(seen_pages) >= 100:
                raise HireReviewRequired("Pagination perlu pemeriksaan manual.")
            next_links[0].click()
            self.wait(lambda: tuple(x.inner_text() + x.locator("xpath=ancestor::tr[1]").inner_text() for x in self.visible(row_id("APPLICANT"))) != signature, "halaman hasil berikutnya")
        if not found:
            raise HireReviewRequired("Kandidat tidak ditemukan untuk Nama + Start Date.")
        if len(found) != 1:
            raise HireReviewRequired("Lebih dari satu hasil Nama + Start Date; perlu review.")
        if found[0][0] != len(seen_pages):
            # Return through observed Previous controls, then verify the key again.
            for _ in range(len(seen_pages) - found[0][0]):
                previous = []
                for scope in self.scopes():
                    for role in ("link", "button"):
                        items = scope.get_by_role(role, name=re.compile(r"^(?:Previous|Previous Page|Previous row of data|Previous set of rows)$", re.I))
                        previous.extend(items.nth(i) for i in range(items.count()) if items.nth(i).is_visible() and items.nth(i).is_enabled())
                if len(previous) != 1:
                    raise HireReviewRequired("Kontrol halaman sebelumnya tidak tersedia secara unik.")
                prior = tuple(x.inner_text() + x.locator("xpath=ancestor::tr[1]").inner_text() for x in self.visible(row_id("APPLICANT")))
                previous[0].click()
                self.wait(lambda: tuple(x.inner_text() + x.locator("xpath=ancestor::tr[1]").inner_text() for x in self.visible(row_id("APPLICANT"))) != prior, "halaman hasil sebelumnya")
            target = self.one(element_id(found[0][1]))
            if name_key(target.inner_text()) != hire["name_key"]:
                raise HireReviewRequired("Hasil berubah selama pagination; cari ulang.")
        self.click(element_id(found[0][1]))
        self.wait(lambda: self.visible('[id^="HR_MNGHIRE_WRK_HR_ADD_PERSON$"]') or self.visible('[id^="HR_MNGHIRE_WRK_HR_ADD_JOB$"]'), "detail kandidat")
        self.verify_identity(hire)
        ids = self.visible(element_id("HR_MNGDET_WRK_EMPLID"))
        value = ids[0].input_value().strip() if len(ids) == 1 else ""
        return value if re.fullmatch(r"\d{1,11}", value) and int(value) else ""

    def verify_identity(self, hire: dict):
        # Inspect rendered detail fields and text; require both key values in the same frame.
        date_value = self.date_text(hire["start_date"])
        for scope in self.scopes():
            if not scope.locator('[id^="HR_MNGHIRE_WRK_HR_ADD_"]').count():
                continue
            values = scope.locator("input").evaluate_all("es=>es.map(e=>e.value)")
            texts = scope.locator("body").inner_text().splitlines()
            normalized = {name_key(value) for value in [*values, *texts]}
            if hire["name_key"] in normalized and name_key(date_value) in normalized:
                return
        raise HireReviewRequired("Nama + Start Date pada detail kandidat belum dapat diverifikasi.")

    def add_person(self, hire, values, before_save):
        self.click('[id^="HR_MNGHIRE_WRK_HR_ADD_PERSON$"]')
        self.fill(row_id("NAMES_EFFDT"), self.date_text(values["name_effective_date"]))
        if any(values.get(key) for key in ("first_name", "middle_name", "last_name")):
            if not values.get("first_name") or not values.get("last_name"):
                raise HireReviewRequired("Untuk Edit Name, isi First Name dan Last Name pada review.")
            self.click(row_id("DERIVED_NM_LVL2_UPDATE_NAME_BTN"))
            for key, prefix in (("first_name", "HCR_UPDNAME_DVW_FIRST_NAME"), ("middle_name", "HCR_UPDNAME_DVW_MIDDLE_NAME"), ("last_name", "HCR_UPDNAME_DVW_LAST_NAME")):
                self.fill(row_id(prefix), values.get(key, ""))
            self.click(element_id("DERIVED_NM_LVL2_OK_PB"))
        for selector, value in (
            (row_id("PERS_DATA_EFFDT_EFFDT"), self.date_text(values["personal_effective_date"])),
            (element_id("PERSON_BIRTHDATE"), self.date_text(values["tanggal_lahir"])),
            (element_id("PERSON_BIRTHSTATE"), values["provinsi_lahir_code"]),
            (element_id("PERSON_BIRTHPLACE"), values["tempat_lahir"]),
        ):
            self.fill(selector, value)
        gender = {"laki-laki": "Male", "laki laki": "Male", "perempuan": "Female"}.get(name_key(values["jenis_kelamin"]), values["jenis_kelamin"])
        self.select(row_id("PERS_DATA_EFFDT_SEX"), gender)
        self.select(row_id("PERS_DATA_EFFDT_HIGHEST_EDUC_LVL"), EDUCATION.get(name_key(values["pendidikan"]), values["pendidikan"]))
        marital = {"belum kawin": "Single", "kawin": "Married", "cerai hidup": "Divorced", "cerai mati": "Widowed"}.get(name_key(values["status_perkawinan"]), values["status_perkawinan"])
        self.select(row_id("PERS_DATA_EFFDT_MAR_STATUS"), marital)
        self.tab("Contact Information", row_id("ADDRESS_TYPE_VW_ADDRESS_TYPE"))
        address_rows = self.visible(row_id("ADDRESS_TYPE_VW_ADDRESS_TYPE"))
        ktp = [field for field in address_rows if field.input_value() == "KTP"]
        if len(ktp) > 1:
            raise HireReviewRequired("Beberapa baris alamat KTP sudah ada; perlu review.")
        if not ktp:
            blank = [field for field in address_rows if not field.input_value().strip()]
            if len(blank) > 1:
                raise HireReviewRequired("Beberapa baris alamat kosong; perlu review.")
            if not blank:
                buttons = self.visible('[id^="ADDRESS_TYPE_VW$new$"]')
                if len(buttons) != 1:
                    raise HireReviewRequired("Tombol tambah alamat aktif tidak unik.")
                buttons[0].click()
                self.wait(lambda: any(not x.input_value().strip() for x in self.visible(row_id("ADDRESS_TYPE_VW_ADDRESS_TYPE"))), "baris alamat baru")
                blank = [field for field in self.visible(row_id("ADDRESS_TYPE_VW_ADDRESS_TYPE")) if not field.input_value().strip()]
            if len(blank) != 1:
                raise HireReviewRequired("Baris KTP baru belum pasti.")
            self.select(element_id(blank[0].get_attribute("id")), "KTP")
            ktp = [field for field in self.visible(row_id("ADDRESS_TYPE_VW_ADDRESS_TYPE")) if field.input_value() == "KTP"]
        row = ktp[0].locator('xpath=ancestor::tr[starts-with(@id,"trADDRESS_TYPE_VW")][1]')
        history = row.locator(row_id("ADDR_HISTORY_BTN"))
        if history.count() != 1:
            raise HireReviewRequired("Link riwayat alamat pada baris KTP belum dapat dipastikan.")
        history.click()
        self.click(row_id("DERIVED_ADDR_UPDATE_ADDRESS"))
        for field, identifier in ADDRESS_FIELDS.items():
            # PeopleSoft State accepts the mapped code only (for example JR),
            # never the descriptive province text (for example DKI Jakarta).
            if field == "provinsi_ktp_code" and not values.get(field, "").strip():
                raise HireReviewRequired("State Code Provinsi KTP belum tersedia pada review.")
            self.fill(element_id(identifier), values[field])
        self.click(element_id("DERIVED_ADDRESS_OK_PB"))
        self.one(row_id("DERIVED_ADDR_UPDATE_ADDRESS"))
        self.click(element_id("#ICSave"))  # Address history OK, not Save Person.
        self.select(row_id("PERSONAL_PHONE_PHONE_TYPE"), "CELL")
        self.fill(row_id("PERSONAL_PHONE_PHONE"), values["nomor_telepon"])
        self.tab("Regional", row_id("DIVERS_RELIGION_RELIGION_CD"))
        self.fill(row_id("DIVERS_RELIGION_RELIGION_CD"), values["agama_code"])
        before_save()
        self.click(element_id("#ICSave"))
        def person_saved():
            ids = self.visible(element_id("HR_MNGDET_WRK_EMPLID"))
            if len(ids) != 1:
                return None
            nik = ids[0].input_value().strip()
            return nik if re.fullmatch(r"\d{1,11}", nik) and int(nik) else None
        nik = self.wait(person_saved, "Save Person dan Employee ID")
        self.verify_identity(hire)
        return nik

    def contract_number(self) -> str:
        # The recordings do not supply this field's ID. Resolve its actual label;
        # if the page does not expose one, do not guess a selector or repeat Next.
        found = []
        for scope in self.scopes():
            fields = scope.get_by_label(re.compile(r"^\*?\s*Contract Number\s*$", re.I))
            found.extend(fields.nth(i) for i in range(fields.count()) if fields.nth(i).is_visible())
        if len(found) != 1:
            raise HireReviewRequired("Perlu observasi field Contract Number di kantor; ID tidak tersedia dalam referensi.")
        return found[0].input_value().strip()

    def add_job(self, hire, values, photo, stage):
        self.click('[id^="HR_MNGHIRE_WRK_HR_ADD_JOB$"]')
        self.select(row_id("JOB_ACTION_REASON"), "FST")
        self.tab("Job Information", row_id("JOB_EMPL_CLASS"))
        self.select(row_id("JOB_EMPL_CLASS"), "CTR")
        number = self.contract_number()
        if number and hire.get("contract_number") and number != hire["contract_number"]:
            raise HireReviewRequired("Nomor kontrak PeopleSoft berbeda dengan checkpoint lokal; perlu pemeriksaan.")
        if not number:
            if hire.get("contract_number"):
                raise HireReviewRequired("Kontrak checkpoint tidak ditemukan; jangan membuat kontrak baru.")
            stage("CONTRACT_REQUESTED", "Sebelum Next Contract Number")
            self.click(row_id("DERIVED_HR_CONTRACT_NEXT_BTN"))
            number = self.wait(self.contract_number, "nomor kontrak")
        stage("CONTRACT_READY", number)
        self.tab("Salary Plan", row_id("JOB_SAL_ADMIN_PLAN"))
        self.fill(row_id("JOB_SAL_ADMIN_PLAN"), values["salary_admin_plan"])
        self.fill(row_id("JOB_GRADE"), values["salary_grade"])
        self.tab("Compensation", row_id("COMPENSATION_COMPRATE"))
        self.fill(row_id("COMPENSATION_COMPRATE"), values["compensation_rate"])
        stage("CALCULATE_REQUESTED", "Calculate Compensation melalui tombol")
        token = self.watch_change()
        self.click(row_id("DERIVED_HR_CMP_CALC_COMP_BTN"))
        self.wait(lambda: self.changed(token) and self.visible(row_id("DERIVED_HR_CMP_CALC_COMP_BTN")), "hasil Calculate Compensation")
        self.tab("Employee Photo", '[id^="DERIVED_HR_ADD_PHOTO_BTN$IMG$"]')
        stage("PHOTO_REQUESTED", "Upload foto default")
        self.click('[id^="DERIVED_HR_ADD_PHOTO_BTN$IMG$"]')
        selector = 'input[type="file"][name="#ICOrigFileName"]'
        upload_file = self.one(selector)
        upload_file.set_input_files(str(validate_photo(photo)))
        # Upload must be in the file input's own frame/modal.
        upload = upload_file.locator('xpath=ancestor::form[1]').locator(element_id("Upload"))
        if upload.count() != 1:
            raise HireReviewRequired("Tombol Upload dalam modal foto tidak ditemukan secara unik.")
        self.wait(lambda: upload.is_enabled(), "Upload foto enabled")
        upload.click()
        self.wait(lambda: not self.visible(selector) and self.visible(element_id("#ICSave")), "modal upload selesai")
        # Modal closure is only transport completion, not proof that the photo persisted.
        stage("JOB_SAVE_REQUESTED", "Sebelum Save Job; hasil simpan wajib diverifikasi")
        self.click(element_id("#ICSave"))
        self.wait(lambda: self.visible(element_id("HR_MNGDET_WRK_EMPLID")), "kembali ke detail setelah Save Job dan pemberitahuan")
        return False  # Final persisted Job/photo marker is not supplied; never fabricate success.

    def reconcile_job(self, hire):
        raise HireReviewRequired("NIK sudah tersimpan. Keadaan Job/kontrak perlu diperiksa di PeopleSoft sebelum lanjut; jangan mengulang Add Person/Save/Next Contract.")
