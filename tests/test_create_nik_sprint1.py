from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

import pymupdf as fitz
from openpyxl import Workbook, load_workbook

from psa_automation.create_nik import CreateNikDatabase, CreateNikService
from psa_automation.create_nik.extraction import ExcelExtractor, extract_fields, split_person_name
from psa_automation.create_nik.models import FIELD_ORDER, CandidatePackage, DiscoveredFile, FieldValue
from psa_automation.create_nik.peoplesoft_mappings import (
    CONTRACT_TYPES,
    PROVINCE_STATES,
    RELIGIONS,
    resolve_contract_type,
    resolve_province_state,
    resolve_religion,
)


def write_pdf(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open() as document:
        page = document.new_page()
        page.insert_textbox(fitz.Rect(50, 50, 540, 780), text, fontsize=11)
        document.save(path)
    return path


def write_form(path: Path, rows: list[tuple[object, object]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    sheet = workbook.active
    for label, value in rows:
        sheet.append([label, value])
    workbook.save(path)
    return path


def test_ktp_parser_normalizes_primary_identity_and_full_address() -> None:
    text = """PROVINSIDKIJAKARTA
JAKARTA SELATAN
NIK
3273010101010001
BUDI SANTOSO
pEtT glLahir : SAWIT SEBERANG, 15-11-1995
Alamat
JL.GANDARIAKAVDKIBLOKC
96ON
RT/RW
008/002
Kel/Desa
JAGAKARSA
KecamatanJAGAKARSA
Agama
:ISLAM"""

    fields = extract_fields(text, "KTP")

    assert fields["nik_ktp"] == "3273010101010001"
    assert fields["nama_lengkap"] == "BUDI SANTOSO"
    assert fields["tempat_lahir"] == "SAWIT SEBERANG"
    assert fields["tanggal_lahir"] == "15/11/1995"
    assert fields["alamat_ktp"] == (
        "JL. GANDARIA KAV DKI BLOK C NO. 96 RT/RW 008/002 "
        "KEL. JAGAKARSA KEC. JAGAKARSA DKI JAKARTA"
    )


def test_ktp_parser_splits_address_and_reads_city_from_header() -> None:
    text = """PROVINSI DKI JAKARTA
JAKARTA SELATAN
NIK: 3273010101010001
Nama: ZULKARNAIN KURNIAWAN SHIDDIQ
Alamat: JL. GANDARIA KAV DKI BLOK C NO. 96 RT/RW 008/002 KEL. JAGAKARSA KEC. JAGAKARSA DKI JAKARTA"""
    fields = extract_fields(text, "KTP")
    assert fields["alamat_jalan_ktp"] == "JL. GANDARIA KAV DKI BLOK C NO. 96"
    assert fields["rt_rw_ktp"] == "008/002"
    assert fields["kelurahan_ktp"] == "JAGAKARSA"
    assert fields["kecamatan_ktp"] == "JAGAKARSA"
    assert fields["kabupaten_kota_ktp"] == "JAKARTA SELATAN"
    assert fields["provinsi_ktp"] == "DKI Jakarta"


def test_ktp_parser_splits_multiline_kelurahan_and_kecamatan() -> None:
    text = """PROVINSI DKI JAKARTA
JAKARTA SELATAN
Alamat
JL. GANDARIA KAV DKI BLOK C NO. 96
RT/RW
008/002
Kel/Desa
JAGAKARSA
Kecamatan
JAGAKARSA"""
    fields = extract_fields(text, "KTP")
    assert fields["kelurahan_ktp"] == "JAGAKARSA"
    assert fields["kecamatan_ktp"] == "JAGAKARSA"


def test_ktp_parser_handles_compact_kecamatan_label() -> None:
    text = """PROVINSI DKI JAKARTA
JAKARTA SELATAN
Alamat
JL. GANDARIA NO. 96
RT/RW
008/002
Kel/Desa
JAGAKARSA
KecamatanJAGAKARSA"""
    fields = extract_fields(text, "KTP")
    assert fields["kecamatan_ktp"] == "JAGAKARSA"


def test_agreed_person_name_split_rules() -> None:
    assert split_person_name("ZULKARNAIN") == {"first_name": "ZULKARNAIN", "middle_name": "", "last_name": "."}
    assert split_person_name("ZULKARNAIN SHIDDIQ") == {"first_name": "ZULKARNAIN", "middle_name": "", "last_name": "SHIDDIQ"}
    assert split_person_name("ZULKARNAIN KURNIAWAN SHIDDIQ") == {"first_name": "ZULKARNAIN", "middle_name": "KURNIAWAN", "last_name": "SHIDDIQ"}


def test_partial_review_keeps_state_and_replaces_stale_name_parts(tmp_path):
    database = CreateNikDatabase(tmp_path / "review.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    _, records = database.create_batch(tmp_path, "TEST", [CandidatePackage(tmp_path, "Synthetic", (), "NEW")])
    cid = records[0][0]
    database.save_review(cid, {"nama_lengkap": "NAMA TENGAH CONTOH", "first_name": "OLD",
                              "middle_name": "OLD", "last_name": "OLD", "provinsi_lahir_code": "JR"}, "TEST")
    assert service.repair_review_fields(cid)
    service.save_review(cid, {"jabatan": "STAFF"})
    fields = {row["field_name"]: row["final_value"] for row in database.candidate_detail(cid)["fields"]}
    assert fields["provinsi_ktp_code"] == fields["provinsi_lahir_code"] == "JR"
    assert (fields["first_name"], fields["middle_name"], fields["last_name"]) == ("NAMA", "TENGAH", "CONTOH")
    service.save_review(cid, {"nama_lengkap": "SINTETIS"})
    fields = {row["field_name"]: row["final_value"] for row in database.candidate_detail(cid)["fields"]}
    assert (fields["first_name"], fields["middle_name"], fields["last_name"]) == ("SINTETIS", "", ".")
    assert fields["provinsi_ktp_code"] == "JR"


def test_repair_review_fields_backfills_existing_candidate(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    source = tmp_path / "KTP.pdf"
    source.write_bytes(b"synthetic")
    item = DiscoveredFile(source, source.name, "hash", source.stat().st_size, "now", "PDF")
    _, records = database.create_batch(tmp_path, "TEST", [CandidatePackage(tmp_path, "SYNTHETIC", (item,), "NEW")])
    candidate_id = records[0][0]
    file_id = database.candidate_files(candidate_id)[0]["id"]
    database.save_page_result(file_id, 1, "KTP", "OCR", """PROVINSI DKI JAKARTA
JAKARTA SELATAN
Alamat
JL. GANDARIA NO. 96
RT/RW
008/002
Kel/Desa
JAGAKARSA
KecamatanJAGAKARSA""", 0.95, {})
    database.save_fields(candidate_id, {
        "nama_lengkap": FieldValue("nama_lengkap", final_value="ZULKARNAIN"),
        "joint_date": FieldValue("joint_date", final_value="20/12/2026"),
        "salary_admin_plan": FieldValue("salary_admin_plan", final_value="08"),
    })
    assert service.repair_review_fields(candidate_id)
    fields = {item["field_name"]: item["final_value"] for item in database.candidate_detail(candidate_id)["fields"]}
    assert fields["kecamatan_ktp"] == "JAGAKARSA"
    assert fields["provinsi_ktp_code"] == "JR"
    assert fields["employee_class"] == "CTR"
    assert fields["salary_grade"] == "08"
    assert fields["name_effective_date"] == "20/12/2026"


def test_kk_parser_extracts_primary_number_and_postal_code() -> None:
    text = """KARTU KELUARGA
No. 3174092712240015
12620
Alamat
RT/RW
Kode Pos
Nama Lengkap
ZULKARNAIN SHIDDIQ
NIK
3174095412250001"""

    fields = extract_fields(text, "KK")

    assert fields["nomor_kk"] == "3174092712240015"
    assert fields["kode_pos"] == "12620"
    assert "kode_pos" in FIELD_ORDER


def test_people_soft_province_descriptions_resolve_to_state_codes() -> None:
    expected = {
        "Aceh": "AC", "Bali": "BA", "Banten": "BAN",
        "Kepulauan Bangka Belitung": "BB", "Bengkulu": "BE", "Gorontalo": "GOR",
        "Irian Jaya": "IJ", "Jambi": "JA", "Jawa Barat": "JB",
        "DKI Jakarta": "JR", "Jawa Tengah": "JT", "Jawa Timur": "JTI",
        "Kalimantan Barat": "KB", "Kepulauan Riau": "KRI", "Kalimantan Selatan": "KS",
        "Kalimantan Tengah": "KT", "Kalimantan Timur": "KTI", "Kalimantan Utara": "KU",
        "Lampung": "LA", "Maluku": "MA", "Maluku Utara": "MU",
        "Nusa Tenggara Barat": "NTB", "Nusa Tenggara Timur": "NTT", "Papua Barat": "PB",
        "Riau": "RI", "Sulawesi Utara": "SLU", "Sulawesi Selatan": "SS",
        "Sulawesi Tenggara": "STA", "Sulawesi Tengah": "STH", "Sumatera Barat": "SUB",
        "Sumatera Selatan": "SUS", "Sumatera Utara": "SUU", "Timor Timur": "TT",
        "DI Yogyakarta": "YK",
    }

    assert {item.description: item.code for item in PROVINCE_STATES} == expected
    assert all(resolve_province_state(description).code == code for description, code in expected.items())
    assert resolve_province_state("jawa barat").code == "JB"
    assert resolve_province_state("Provinsi Jawa Barat").code == "JB"
    assert resolve_province_state("Jakarta").code == "JR"
    assert resolve_province_state("DIY").code == "YK"
    assert resolve_province_state("Papua").code == "IJ"
    assert resolve_province_state("PROVINSI TIDAK DIKENAL") is None


def test_people_soft_state_code_is_derived_and_unknown_province_needs_review(tmp_path: Path) -> None:
    service = CreateNikService(CreateNikDatabase(tmp_path / "review_data.db"), tmp_path / "reports")
    package = CandidatePackage(tmp_path, "PAIRING", (), "NEW")
    pages = [{
        "document_type": "EXCEL",
        "extraction_method": "EXCEL",
        "confidence": 1.0,
        "file_path": "FORM.xlsx",
        "page_number": 1,
        "fields": {"provinsi_lahir": "jawa barat"},
    }]

    fields, _notes = service._merge_fields(package, pages)
    service._validate(fields, ())

    assert fields["provinsi_lahir"].final_value == "Jawa Barat"
    assert fields["provinsi_lahir_code"].final_value == "JB"
    assert fields["provinsi_lahir_code"].source_type == "PEOPLESOFT_MAPPING"
    assert fields["provinsi_lahir"].valid is True

    pages[0]["fields"]["provinsi_lahir"] = "PROVINSI TIDAK DIKENAL"
    invalid_fields, _notes = service._merge_fields(package, pages)
    service._validate(invalid_fields, ())
    assert invalid_fields["provinsi_lahir_code"].final_value == ""
    assert invalid_fields["provinsi_lahir"].valid is False


def test_people_soft_religion_and_contract_descriptions_resolve_to_codes() -> None:
    assert {item.description: item.code for item in RELIGIONS} == {
        "Buddhist": "BDH",
        "Christian": "CHR",
        "Catholic": "CTH",
        "Hindu": "HND",
        "Konghucu": "KHC",
        "Moslem": "MSL",
    }
    assert {item.description: item.code for item in CONTRACT_TYPES} == {
        "Probation": "P03",
        "PKWT 6 Bulan": "P06",
        "PKWT 12 Bulan": "P12",
    }
    assert resolve_religion("Islam").code == "MSL"
    assert resolve_religion("Kristen").code == "CHR"
    assert resolve_religion("Katolik").code == "CTH"
    assert resolve_contract_type("P03 (Probation)").code == "P03"
    assert resolve_contract_type("pkWt 6 bulan").code == "P06"
    assert resolve_contract_type("PKWT 12 Bulan").code == "P12"
    assert resolve_religion("TIDAK DIKENAL") is None
    assert resolve_contract_type("KONTRAK TIDAK DIKENAL") is None


def test_people_soft_religion_and_contract_codes_are_derived(tmp_path: Path) -> None:
    service = CreateNikService(CreateNikDatabase(tmp_path / "review_data.db"), tmp_path / "reports")
    package = CandidatePackage(tmp_path, "PAIRING", (), "NEW")
    pages = [{
        "document_type": "EXCEL",
        "extraction_method": "EXCEL",
        "confidence": 1.0,
        "file_path": "FORM.xlsx",
        "page_number": 1,
        "fields": {"agama": "Islam", "masa_kontrak": "P06 (PKWT 6 Bulan)"},
    }]

    fields, _notes = service._merge_fields(package, pages)
    service._validate(fields, ())

    assert fields["agama"].final_value == "Moslem"
    assert fields["agama_code"].final_value == "MSL"
    assert fields["masa_kontrak"].final_value == "PKWT 6 Bulan"
    assert fields["masa_kontrak_code"].final_value == "P06"
    assert fields["agama_code"].source_type == "PEOPLESOFT_MAPPING"
    assert fields["masa_kontrak_code"].source_type == "PEOPLESOFT_MAPPING"

    pages[0]["fields"] = {"agama": "TIDAK DIKENAL", "masa_kontrak": "KONTRAK LAIN"}
    invalid_fields, _notes = service._merge_fields(package, pages)
    service._validate(invalid_fields, ())
    assert invalid_fields["agama"].valid is False
    assert invalid_fields["masa_kontrak"].valid is False
    assert invalid_fields["agama_code"].final_value == ""
    assert invalid_fields["masa_kontrak_code"].final_value == ""


def test_complete_review_candidate_can_be_selected_for_create_queue() -> None:
    from psa_automation.ui.pages.create_nik_page import candidate_can_be_selected

    assert candidate_can_be_selected({"status": "PERLU REVIEW", "completeness": 100}) is True
    assert candidate_can_be_selected({"status": "SIAP DIBUAT", "completeness": 100}) is True
    assert candidate_can_be_selected({"status": "REVIEW DISIMPAN", "completeness": 100}) is True
    assert candidate_can_be_selected({"status": "PERLU REVIEW", "completeness": 75}) is False
    assert candidate_can_be_selected({"status": "TERBLOKIR", "completeness": 100}) is False
    assert candidate_can_be_selected({"status": "ERROR", "completeness": 100}) is False


def test_pdf_ktp_name_has_priority_over_excel_c4(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    candidate = tmp_path / "input" / "BATCH_01" / "PAIRING ONLY"
    write_pdf(
        candidate / "KTP.pdf",
        "KARTU TANDA PENDUDUK\nPROVINSI JAWA BARAT\n"
        "NIK: 3273010101010001\nNama: NAMA DARI PDF",
    )
    workbook = Workbook()
    sheet = workbook.active
    sheet["C4"] = "NAMA DARI EXCEL"
    sheet["C15"] = "STAFF"
    sheet["A1"] = "Cabang"
    sheet["B1"] = "BANDUNG"
    candidate.mkdir(parents=True, exist_ok=True)
    workbook.save(candidate / "FORM.xlsx")

    scan = service.scan(tmp_path / "input")
    service.process(scan, list(scan.candidates), "STANDARD", lambda *_: None, threading.Event())

    row = database.list_candidates()[0]
    detail = database.candidate_detail(int(row["id"]))
    assert detail is not None
    name = next(item for item in detail["fields"] if item["field_name"] == "nama_lengkap")
    assert name["final_value"] == "NAMA DARI PDF"
    assert name["source_type"] == "PDF_TEXT"
    assert name["conflict_flag"] == 1


def test_recursive_scanner_groups_candidate_and_ignores_processing_folders(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "data" / "review_data.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    candidate = tmp_path / "2026" / "REQUEST NIK" / "BATCH_01" / "BUDI SANTOSO"
    write_pdf(candidate / "KTP.pdf", "KARTU TANDA PENDUDUK")
    write_form(candidate / "FORM REQUEST.xlsx", [("Jabatan", "Staff")])
    write_pdf(tmp_path / "_PROCESSING" / "IGNORED" / "KTP.pdf", "ignored")

    result = service.scan(tmp_path)

    assert len(result.candidates) == 1
    assert result.candidates[0].name == "BUDI SANTOSO"
    assert result.candidates[0].pdf_count == 1
    assert result.candidates[0].excel_count == 1
    assert result.candidates[0].status == "NEW"


def test_scanner_marks_missing_document_types(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    write_pdf(tmp_path / "BATCH" / "PDF ONLY" / "KTP.pdf", "KTP")
    write_form(tmp_path / "BATCH" / "EXCEL ONLY" / "FORM.xlsx", [("Nama", "Siti")])

    statuses = {item.name: item.status for item in service.scan(tmp_path).candidates}

    assert statuses == {"EXCEL ONLY": "MISSING PDF", "PDF ONLY": "MISSING EXCEL"}


def test_scanner_marks_empty_candidate_but_not_empty_batch(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    (tmp_path / "2026" / "REQUEST NIK" / "BATCH_01" / "EMPTY EMPLOYEE").mkdir(parents=True)
    (tmp_path / "2026" / "REQUEST NIK" / "BATCH_02").mkdir(parents=True)

    result = service.scan(tmp_path / "2026")

    assert [(item.name, item.status) for item in result.candidates] == [
        ("EMPTY EMPLOYEE", "INVALID PACKAGE")
    ]


def test_excel_identity_numbers_stay_strings_and_keep_zero_format(tmp_path: Path) -> None:
    path = write_form(tmp_path / "form.xlsx", [("NIK KTP", 1234), ("Nomor Rekening", "001234")])
    workbook = load_workbook(path)
    workbook.active["B1"].number_format = "0000000000000000"
    workbook.save(path)

    page = ExcelExtractor().extract(path)

    assert page.fields["nik_ktp"] == "0000000000001234"
    assert page.fields["nomor_rekening"] == "001234"
    assert isinstance(page.fields["nik_ktp"], str)


def test_excel_updated_fixed_c_cell_mapping(tmp_path: Path) -> None:
    path = tmp_path / "form-fixed.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    values = {
        "C4": "BUDI SANTOSO",
        "C5": datetime(1998, 7, 21),
        "C6": "BANDUNG",
        "C7": "JAWA BARAT",
        "C8": "JL. MERDEKA 1",
        "C9": "MALE",
        "C10": "MOSLEM",
        "C11": "S1",
        "C12": "SINGLE",
        "C13": "3273010101010001",
        "C14": "123456789012",
        "C15": datetime(2025, 1, 1),
        "C17": datetime(2030, 1, 1),
        "C18": "SUPERVISOR",
        "C20": "BANDUNG",
        "C21": 5000000,
        "C22": datetime(2026, 1, 15),
        "C23": "P03 (Probation)",
        "C25": "08123456789",
        "C26": "budi@example.com",
        "C27": "0012345678",
        "C28": "BANK TEST",
        "C29": "BUDI SANTOSO",
        "C31": "T0 (Single)",
        "C32": "SITI",
        "C33": "SITI",
        "C34": "IBU",
        "C35": "081299998888",
        "C36": "JL. DARURAT 10",
    }
    for address, value in values.items():
        sheet[address] = value
    sheet["E16"] = "SUPERVISOR"
    sheet["F16"] = "09"
    sheet["C19"] = "=VLOOKUP(C18,E16:F26,2,0)"
    sheet["C30"] = "=C13"
    workbook.save(path)

    fields = ExcelExtractor().extract(path).fields

    assert fields["nama_lengkap"] == "BUDI SANTOSO"
    assert fields["tempat_lahir"] == "BANDUNG"
    assert fields["tanggal_lahir"] == "21/07/1998"
    assert fields["provinsi_lahir"] == "JAWA BARAT"
    assert fields["alamat_ktp"] == "JL. MERDEKA 1"
    assert fields["jenis_kelamin"] == "MALE"
    assert fields["agama"] == "MOSLEM"
    assert fields["pendidikan"] == "S1"
    assert fields["status_perkawinan"] == "SINGLE"
    assert fields["nik_ktp"] == "3273010101010001"
    assert fields["nomor_sim"] == "123456789012"
    assert fields["sim_berlaku_dari"] == "01/01/2025"
    assert fields["sim_berlaku_sampai"] == "01/01/2030"
    assert fields["jabatan"] == "SUPERVISOR"
    assert fields["salary_admin_plan"] == "09"
    assert fields["cabang"] == "BANDUNG"
    assert fields["compensation_rate"] == "5000000"
    assert fields["joint_date"] == "15/01/2026"
    assert fields["masa_kontrak"] == "P03 (Probation)"
    assert fields["nomor_telepon"] == "08123456789"
    assert fields["email"] == "budi@example.com"
    assert fields["nomor_rekening"] == "0012345678"
    assert fields["nama_bank"] == "BANK TEST"
    assert fields["nama_pemilik_rekening"] == "BUDI SANTOSO"
    assert fields["npwp"] == "3273010101010001"
    assert fields["tax_status"] == "T0 (Single)"
    assert fields["nama_ibu"] == "SITI"
    assert fields["nama_kontak_darurat"] == "SITI"
    assert fields["hubungan_kontak_darurat"] == "IBU"
    assert fields["telepon_kontak_darurat"] == "081299998888"
    assert fields["alamat_kontak_darurat"] == "JL. DARURAT 10"


def test_removed_fields_are_not_part_of_final_review() -> None:
    assert {
        "alamat_darurat",
        "anggota_keluarga",
        "hubungan_keluarga",
        "nama_ayah",
        "pekerjaan",
        "tanggal_terbit",
        "tanggal_berlaku",
    }.isdisjoint(FIELD_ORDER)
    assert {
        "provinsi_lahir",
        "provinsi_lahir_code",
        "agama",
        "agama_code",
        "masa_kontrak",
        "masa_kontrak_code",
        "jenis_kelamin",
        "tax_status",
    } <= set(FIELD_ORDER)
    assert {
        "nama_kontak_darurat",
        "hubungan_kontak_darurat",
        "telepon_kontak_darurat",
        "alamat_kontak_darurat",
    } <= set(FIELD_ORDER)


def test_equivalent_pdf_and_excel_addresses_do_not_conflict(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    package = CandidatePackage(tmp_path, "PAIRING", (), "NEW")
    pages = [
        {
            "document_type": "KTP",
            "extraction_method": "RAPID_OCR",
            "confidence": 0.95,
            "file_path": "KTP.pdf",
            "page_number": 1,
            "fields": {
                "alamat_ktp": (
                    "JL. GANDARIA KAV DKI BLOK C NO. 96 RT/RW 008/002 "
                    "KEL. JAGAKARSA KEC. JAGAKARSA DKI JAKARTA"
                )
            },
        },
        {
            "document_type": "EXCEL",
            "extraction_method": "EXCEL",
            "confidence": 1.0,
            "file_path": "FORM.xlsx",
            "page_number": 1,
            "fields": {
                "alamat_ktp": (
                    "JL. GANDARIA KAV DKI BLOK C NO. 96, RT.008 RW.002, "
                    "JAGAKARSA, JAGAKARSA, DKI JAKARTA"
                )
            },
        },
    ]

    fields, _notes = service._merge_fields(package, pages)

    assert fields["alamat_ktp"].final_value.startswith("JL. GANDARIA")
    assert fields["alamat_ktp"].conflict_flag is False

    pages[1]["fields"]["alamat_ktp"] = (
        "JL. GANDARIA KAV DKI BLOK C NO. 97, RT.008 RW.002, "
        "JAGAKARSA, JAGAKARSA, DKI JAKARTA"
    )
    different_fields, _notes = service._merge_fields(package, pages)
    assert different_fields["alamat_ktp"].conflict_flag is True


def test_new_excel_fields_are_persisted_for_review(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    candidate = tmp_path / "input" / "BATCH_01" / "PAIRING KEY"
    write_pdf(
        candidate / "KTP.pdf",
        "KARTU TANDA PENDUDUK\nPROVINSI JAWA BARAT\n"
        "NIK: 3273010101010001\nNama: BUDI SANTOSO",
    )
    workbook = Workbook()
    sheet = workbook.active
    sheet["C4"] = "BUDI EXCEL"
    sheet["C7"] = "JAWA BARAT"
    sheet["C9"] = "MALE"
    sheet["C10"] = "Islam"
    sheet["C18"] = "STAFF"
    sheet["C20"] = "BANDUNG"
    sheet["C23"] = "P03 (Probation)"
    sheet["C31"] = "T0 (Single)"
    sheet["C33"] = "SITI"
    sheet["C34"] = "IBU"
    sheet["C35"] = "081299998888"
    sheet["C36"] = "JL. DARURAT 10"
    workbook.save(candidate / "FORM.xlsx")

    scan = service.scan(tmp_path / "input")
    service.process(scan, list(scan.candidates), "STANDARD", lambda *_: None, threading.Event())

    row = database.list_candidates()[0]
    detail = database.candidate_detail(int(row["id"]))
    assert detail is not None
    fields = {item["field_name"]: item for item in detail["fields"]}
    assert fields["provinsi_lahir"]["final_value"] == "Jawa Barat"
    assert fields["provinsi_lahir_code"]["final_value"] == "JB"
    assert fields["agama"]["final_value"] == "Moslem"
    assert fields["agama_code"]["final_value"] == "MSL"
    assert fields["masa_kontrak"]["final_value"] == "Probation"
    assert fields["masa_kontrak_code"]["final_value"] == "P03"
    assert fields["jenis_kelamin"]["final_value"] == "MALE"
    assert fields["tax_status"]["final_value"] == "T0 (Single)"
    assert fields["nama_kontak_darurat"]["final_value"] == "SITI"
    assert fields["hubungan_kontak_darurat"]["final_value"] == "IBU"
    assert fields["telepon_kontak_darurat"]["final_value"] == "081299998888"
    assert fields["alamat_kontak_darurat"]["final_value"] == "JL. DARURAT 10"
    assert fields["nama_lengkap"]["final_value"] == "BUDI SANTOSO"

    service.save_review(
        int(row["id"]),
        {
            "provinsi_lahir": "dki jakarta",
            "provinsi_lahir_code": "WRONG",
            "agama": "Katolik",
            "agama_code": "WRONG",
            "masa_kontrak": "PKWT 12 Bulan",
            "masa_kontrak_code": "WRONG",
        },
        "tester",
    )
    reviewed = database.candidate_detail(int(row["id"]))
    assert reviewed is not None
    reviewed_fields = {item["field_name"]: item for item in reviewed["fields"]}
    assert reviewed_fields["provinsi_lahir"]["final_value"] == "DKI Jakarta"
    assert reviewed_fields["provinsi_lahir_code"]["final_value"] == "JR"
    assert reviewed_fields["agama"]["final_value"] == "Catholic"
    assert reviewed_fields["agama_code"]["final_value"] == "CTH"
    assert reviewed_fields["masa_kontrak"]["final_value"] == "PKWT 12 Bulan"
    assert reviewed_fields["masa_kontrak_code"]["final_value"] == "P12"


def test_end_to_end_extract_manifest_change_and_review(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "data" / "review_data.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    candidate = tmp_path / "input" / "2026" / "REQUEST NIK" / "BATCH_01" / "BUDI SANTOSO"
    pdf = write_pdf(
        candidate / "KTP.pdf",
        "KARTU TANDA PENDUDUK\nPROVINSI JAWA BARAT\n"
        "NIK: 3273010101010001\nNama: BUDI SANTOSO\n"
        "Tempat/Tgl Lahir: BANDUNG, 01-01-2001\nAgama: ISLAM",
    )
    write_form(
        candidate / "FORM REQUEST.xlsx",
        [("Jabatan", "STAFF"), ("Cabang", "BANDUNG"), ("Nomor Rekening", "0012345678")],
    )
    first_scan = service.scan(tmp_path / "input")
    events: list[tuple[int, str]] = []

    summary = service.process(
        first_scan,
        list(first_scan.candidates),
        "NEW_CHANGED_ONLY",
        lambda percent, message: events.append((percent, message)),
        threading.Event(),
    )

    assert summary.processed == 1
    assert summary.ready == 1
    assert summary.report_path.name == "extraction_log.csv"
    assert summary.report_path.is_file()
    row = database.list_candidates()[0]
    assert row["employee_id"] is None
    assert row["display_name"] == "BUDI SANTOSO"
    assert row["nik_ktp"] == "3273010101010001"
    assert row["status"] == "SIAP DIBUAT"
    assert row["completeness"] == 100
    detail_before_review = database.candidate_detail(int(row["id"]))
    assert detail_before_review is not None
    extracted_fields = {item["field_name"]: item for item in detail_before_review["fields"]}
    assert extracted_fields["jenis_sim"]["final_value"] == "SIM C"
    assert extracted_fields["jenis_sim"]["source_type"] == "DEFAULT"
    assert extracted_fields["nomor_kk"]["final_value"] == "3273010101010001"
    assert extracted_fields["nomor_kk"]["source_type"] == "NIK_FALLBACK"

    second_scan = service.scan(tmp_path / "input")
    assert second_scan.candidates[0].status == "ALREADY PROCESSED"

    original = pdf.read_bytes()
    pdf.unlink()
    write_pdf(
        pdf,
        "KARTU TANDA PENDUDUK\nPROVINSI JAWA BARAT\n"
        "NIK: 3273010101010002\nNama: BUDI SANTOSO",
    )
    assert pdf.read_bytes() != original
    changed_scan = service.scan(tmp_path / "input")
    assert changed_scan.candidates[0].status == "CHANGED"

    candidate_id = int(row["id"])
    status = service.save_review(candidate_id, {"jabatan": "SENIOR STAFF"}, "tester")
    assert status == "REVIEW DISIMPAN"
    detail = database.candidate_detail(candidate_id)
    assert detail is not None
    fields = {item["field_name"]: item for item in detail["fields"]}
    assert fields["jabatan"]["final_value"] == "SENIOR STAFF"
    assert fields["jabatan"]["source_type"] == "MANUAL"

    unchanged_values = {name: item["final_value"] for name, item in fields.items()}
    service.save_review(candidate_id, unchanged_values, "tester")
    confirmed = database.candidate_detail(candidate_id)
    assert confirmed is not None
    confirmed_fields = {item["field_name"]: item for item in confirmed["fields"]}
    assert confirmed_fields["nik_ktp"]["source_type"] == "PDF_TEXT"


def test_same_hash_at_new_path_reuses_manifest_status(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    first = tmp_path / "root" / "BATCH_1" / "BUDI"
    write_pdf(first / "KTP.pdf", "KARTU TANDA PENDUDUK\nNIK: 3273010101010001\nNama: BUDI")
    write_form(first / "FORM.xlsx", [("Jabatan", "Staff"), ("Cabang", "Bandung")])
    scan = service.scan(tmp_path / "root")
    service.process(scan, list(scan.candidates), "STANDARD", lambda *_: None, threading.Event())

    moved = tmp_path / "root" / "BATCH_2" / "BUDI"
    moved.mkdir(parents=True)
    for source in first.iterdir():
        source.rename(moved / source.name)
    first.rmdir()

    moved_scan = service.scan(tmp_path / "root")
    assert moved_scan.candidates[0].status == "ALREADY PROCESSED"


def test_review_database_contains_required_sprint_tables(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    with database.connect() as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert {
        "create_nik_batches",
        "create_nik_candidates",
        "create_nik_files",
        "create_nik_ocr_results",
        "create_nik_field_values",
        "create_nik_review_logs",
    } <= tables
    with database.connect() as connection:
        candidate_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(create_nik_candidates)")
        }
    assert "nik_created_at" in candidate_columns


def test_candidate_list_filters_nik_creation_date_range(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    with database.transaction() as connection:
        connection.execute(
            """INSERT INTO create_nik_batches(
                   source_root, extraction_version, processing_mode, status, created_at
               ) VALUES ('source', 'test', 'STANDARD', 'DONE', '2026-11-01')"""
        )
        batch_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        for folder, pairing_key, created_date in (
            ("folder-a", "A", "2026-11-10T08:00:00"),
            ("folder-b", "B", "2026-11-20T08:00:00"),
            ("folder-c", "C", None),
        ):
            connection.execute(
                """INSERT INTO create_nik_candidates(
                       batch_id, candidate_folder, candidate_name, pairing_key, status,
                       created_at, updated_at, nik_created_at
                   ) VALUES (?, ?, ?, ?, 'SIAP DIBUAT', '2026-11-01', '2026-11-01', ?)""",
                (batch_id, folder, pairing_key, pairing_key, created_date),
            )

    rows = database.list_candidates(date_from="2026-11-15", date_to="2026-11-30")

    assert [row["pairing_key"] for row in rows] == ["B"]


def test_migration_preserves_retired_emergency_address_in_existing_reviews(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    with database.transaction() as connection:
        connection.execute(
            """INSERT INTO create_nik_batches(
                   source_root, extraction_version, processing_mode, status,
                   created_at
               ) VALUES ('source', 'old', 'STANDARD', 'DONE', '2026-01-01')"""
        )
        batch_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute(
            """INSERT INTO create_nik_candidates(
                   batch_id, candidate_folder, candidate_name, pairing_key,
                   status, created_at, updated_at
               ) VALUES (?, 'folder', 'PAIRING', 'PAIRING', 'PERLU REVIEW',
                         '2026-01-01', '2026-01-01')""",
            (batch_id,),
        )
        candidate_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        connection.execute(
            """INSERT INTO create_nik_field_values(
                   candidate_id, field_name, final_value
               ) VALUES (?, 'alamat_darurat', 'OLD VALUE')""",
            (candidate_id,),
        )
        connection.execute("DELETE FROM schema_version WHERE version=3")

    database.migrate()

    with database.connect() as connection:
        remaining = connection.execute(
            "SELECT COUNT(*) FROM create_nik_field_values WHERE field_name='alamat_darurat'"
        ).fetchone()[0]
    assert remaining == 1


def test_invalid_optional_email_requires_review(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    candidate = tmp_path / "input" / "BATCH_01" / "SITI AMINAH"
    write_pdf(
        candidate / "KTP.pdf",
        "KARTU TANDA PENDUDUK\nNIK: 3273010101010001\nNama: SITI AMINAH",
    )
    write_form(
        candidate / "FORM.xlsx",
        [("Jabatan", "STAFF"), ("Cabang", "BANDUNG"), ("Email", "bukan-email")],
    )
    scan = service.scan(tmp_path / "input")

    summary = service.process(scan, list(scan.candidates), "STANDARD", lambda *_: None, threading.Event())

    assert summary.review == 1
    row = database.list_candidates()[0]
    assert row["status"] == "PERLU REVIEW"
    assert row["completeness"] == 100


def test_folder_name_is_pairing_key_not_final_employee_name(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    candidate = tmp_path / "input" / "BATCH_01" / "FOLDER PAIRING KEY"
    write_pdf(candidate / "KTP.pdf", "KARTU TANDA PENDUDUK\nNIK: 3273010101010001")
    write_form(candidate / "FORM.xlsx", [("Jabatan", "STAFF"), ("Cabang", "BANDUNG")])
    scan = service.scan(tmp_path / "input")

    summary = service.process(scan, list(scan.candidates), "STANDARD", lambda *_: None, threading.Event())

    assert summary.blocked == 1
    row = database.list_candidates()[0]
    assert row["display_name"] == ""
    assert row["pairing_key"] == "FOLDER PAIRING KEY"
    detail = database.candidate_detail(int(row["id"]))
    assert detail is not None
    fields = {item["field_name"]: item for item in detail["fields"]}
    assert fields["nama_lengkap"]["final_value"] == ""
    assert fields["nama_lengkap"]["source_type"] == ""


def test_reset_history_keeps_sources_and_allows_rescan(tmp_path: Path) -> None:
    database = CreateNikDatabase(tmp_path / "review_data.db")
    database.migrate()
    service = CreateNikService(database, tmp_path / "reports")
    candidate = tmp_path / "input" / "BATCH_01" / "PAIRING RESET"
    pdf = write_pdf(
        candidate / "KTP.pdf",
        "KARTU TANDA PENDUDUK\nNIK: 3273010101010001\nNama: BUDI SANTOSO",
    )
    excel = write_form(candidate / "FORM.xlsx", [("Jabatan", "STAFF"), ("Cabang", "BANDUNG")])
    scan = service.scan(tmp_path / "input")
    service.process(scan, list(scan.candidates), "STANDARD", lambda *_: None, threading.Event())
    candidate_id = int(database.list_candidates()[0]["id"])

    deleted = database.reset_candidate_history([candidate_id])

    assert deleted == 1
    assert database.list_candidates() == []
    assert pdf.is_file() and excel.is_file()
    assert service.scan(tmp_path / "input").candidates[0].status == "NEW"
