from __future__ import annotations

import csv
import json
import logging
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

from .database import CreateNikDatabase
from .extraction import (
    ExcelExtractor,
    LOW_CONFIDENCE,
    PdfExtractor,
    _extract_ktp_address_parts,
    clean_text,
    extract_fields,
    split_person_name,
)
from .models import (
    FIELD_ORDER,
    CandidatePackage,
    ExtractionRunSummary,
    FieldValue,
    ScanSummary,
)
from .peoplesoft_mappings import resolve_contract_type, resolve_province_state, resolve_religion
from .scanner import CreateNikScanner


LOGGER = logging.getLogger(__name__)
Progress = Callable[[int, str], None]


class CreateNikService:
    def __init__(self, database: CreateNikDatabase, report_folder: Path) -> None:
        self.database = database
        self.report_folder = Path(report_folder)
        self.scanner = CreateNikScanner(database.manifest_lookup)
        self.pdf_extractor = PdfExtractor()
        self.excel_extractor = ExcelExtractor()

    def scan(self, root: Path) -> ScanSummary:
        return self.scanner.scan(root)

    def repair_review_fields(self, candidate_id: int) -> bool:
        """Backfill newly added Create NIK fields for previously reviewed rows."""
        detail = self.database.candidate_detail(candidate_id)
        if not detail:
            return False
        current = {item["field_name"]: str(item["final_value"] or "").strip() for item in detail["fields"]}
        updates: dict[str, str] = {}
        for page in detail["pages"]:
            if str(page.get("document_type")) != "KTP":
                continue
            text = str(page.get("raw_text") or "")
            parsed = extract_fields(text, "KTP")
            parsed.update(_extract_ktp_address_parts(text))
            for name in ("nama_lengkap", "alamat_ktp", "alamat_jalan_ktp", "rt_rw_ktp",
                         "kelurahan_ktp", "kabupaten_kota_ktp", "provinsi_ktp", "kecamatan_ktp"):
                if not current.get(name) and parsed.get(name):
                    updates[name] = parsed[name]
        name = current.get("nama_lengkap") or updates.get("nama_lengkap", "")
        for key, value in split_person_name(name).items():
            if current.get(key, "") != value:
                updates[key] = value
        join_date = current.get("joint_date")
        if join_date:
            for key in ("name_effective_date", "personal_effective_date"):
                if not current.get(key):
                    updates[key] = join_date
        if not current.get("employee_class"):
            updates["employee_class"] = "CTR"
        if current.get("salary_admin_plan") and not current.get("salary_grade"):
            updates["salary_grade"] = current["salary_admin_plan"]
        province = current.get("provinsi_lahir_code") or current.get("provinsi_ktp") or updates.get("provinsi_ktp", "")
        state = resolve_province_state(province)
        if state and current.get("provinsi_ktp_code") != state.code:
            updates["provinsi_ktp_code"] = state.code
        if not updates:
            return False
        self.save_review(candidate_id, updates, "SYSTEM_DERIVED")
        return True

    def process(
        self,
        scan: ScanSummary,
        packages: list[CandidatePackage],
        mode: str,
        progress: Progress,
        cancel: threading.Event,
    ) -> ExtractionRunSummary:
        if not packages:
            raise ValueError("Tidak ada kandidat yang dipilih untuk ekstraksi.")
        batch_id, records = self.database.create_batch(scan.root, mode, packages)
        counts = {"SIAP DIBUAT": 0, "PERLU REVIEW": 0, "TERBLOKIR": 0, "ERROR": 0}
        try:
            for index, (candidate_id, package) in enumerate(records, start=1):
                if cancel.is_set():
                    self.database.cancel_batch(batch_id)
                    break
                progress(
                    int(((index - 1) / max(len(records), 1)) * 100),
                    f"Mengekstrak {package.name} ({index}/{len(records)})",
                )
                try:
                    status = self._process_candidate(candidate_id, package, mode, cancel)
                except Exception as exc:
                    LOGGER.exception("Create Employee ID extraction failed for %s", package.folder)
                    status = "ERROR"
                    self.database.finish_candidate(
                        candidate_id, status, 0, "", "Ekstraksi gagal.", str(exc)
                    )
                    for item in self.database.candidate_files(candidate_id):
                        if item["processing_status"] == "PROCESSING":
                            self.database.finish_file(int(item["id"]), "ERROR", str(exc))
                counts[status] = counts.get(status, 0) + 1
            else:
                self.database.finish_batch(batch_id)
            progress(100, "Ekstraksi dan validasi selesai.")
        except Exception as exc:
            self.database.finish_batch(batch_id, "ERROR", str(exc))
            raise
        report_path = self.export_log(batch_id)
        return ExtractionRunSummary(
            batch_id=batch_id,
            processed=sum(counts.values()),
            ready=counts["SIAP DIBUAT"],
            review=counts["PERLU REVIEW"],
            blocked=counts["TERBLOKIR"],
            errors=counts["ERROR"],
            report_path=report_path,
        )

    def _process_candidate(
        self,
        candidate_id: int,
        package: CandidatePackage,
        mode: str,
        cancel: threading.Event,
    ) -> str:
        notes: list[str] = list(package.issues)
        for item in self.database.candidate_files(candidate_id):
            if cancel.is_set():
                raise RuntimeError("Proses dibatalkan oleh pengguna.")
            file_id = int(item["id"])
            reusable = None
            if mode.upper() != "FORCE":
                reusable = self.database.reusable_ocr(
                    str(item["file_hash_sha256"]), str(item["extraction_version"])
                )
            if reusable:
                self.database.clone_page_results(file_id, reusable)
                continue
            path = Path(item["file_path"])
            try:
                if item["document_type"] == "PDF":
                    pages = self.pdf_extractor.extract(path)
                else:
                    pages = [self.excel_extractor.extract(path)]
                for page in pages:
                    self.database.save_page_result(
                        file_id,
                        page.page_number,
                        page.document_type,
                        page.extraction_method,
                        page.raw_text,
                        page.confidence,
                        page.fields,
                    )
                if not pages:
                    notes.append(f"{path.name}: tidak ada halaman berisi data.")
                self.database.finish_file(file_id)
            except Exception as exc:
                LOGGER.exception("Failed to extract %s", path)
                notes.append(f"{path.name}: {exc}")
                self.database.finish_file(file_id, "ERROR", str(exc))

        page_results = self.database.page_results(candidate_id)
        fields, merge_notes = self._merge_fields(package, page_results)
        notes.extend(merge_notes)
        required = self.database.required_fields()
        self._validate(fields, required)
        completeness = self._completeness(fields, required)
        missing_required = [name for name in required if not fields.get(name) or not fields[name].final_value]
        invalid_required = [
            name for name in required
            if name in fields and fields[name].final_value and not fields[name].valid
        ]
        invalid_optional = [
            name for name, value in fields.items()
            if name not in required and value.final_value and not value.valid
        ]
        unresolved_conflicts = [name for name, value in fields.items() if value.conflict_flag]
        low_confidence = [
            name for name, value in fields.items()
            if value.final_value and value.confidence is not None and value.confidence < LOW_CONFIDENCE
        ]
        extraction_issue = any(
            "tidak ada halaman berisi data" in note.casefold()
            or "tidak dapat diekstrak" in note.casefold()
            for note in notes
        )
        if missing_required or invalid_required:
            status = "TERBLOKIR"
        elif invalid_optional or unresolved_conflicts or low_confidence or extraction_issue:
            status = "PERLU REVIEW"
        elif completeness == 100:
            status = "SIAP DIBUAT"
        else:
            status = "PERLU REVIEW"
        if missing_required:
            notes.append("Field wajib kosong: " + ", ".join(missing_required))
        if invalid_required:
            notes.append("Field wajib tidak valid: " + ", ".join(invalid_required))
        if invalid_optional:
            notes.append("Field tidak valid: " + ", ".join(invalid_optional))
        if unresolved_conflicts:
            notes.append("Konflik PDF/Excel: " + ", ".join(unresolved_conflicts))
        self.database.save_fields(candidate_id, fields)
        sources = sorted({value.source_type for value in fields.values() if value.final_value and value.source_type})
        self.database.finish_candidate(
            candidate_id,
            status,
            completeness,
            ", ".join(sources),
            "; ".join(dict.fromkeys(note for note in notes if note)),
        )
        return status

    def _merge_fields(
        self, package: CandidatePackage, pages: list[dict[str, object]]
    ) -> tuple[dict[str, FieldValue], list[str]]:
        fields = {name: FieldValue(name) for name in FIELD_ORDER}
        notes: list[str] = []
        pdf_values: dict[str, list[dict[str, object]]] = {}
        excel_values: dict[str, list[dict[str, object]]] = {}
        for page in pages:
            for field_name, raw_value in dict(page.get("fields") or {}).items():
                value = clean_text(raw_value)
                if not value:
                    continue
                record = {
                    "value": value,
                    "file": str(page.get("file_path") or ""),
                    "page": int(page.get("page_number") or 1),
                    "confidence": float(page.get("confidence") or 0),
                    "method": str(page.get("extraction_method") or ""),
                    "document_type": str(page.get("document_type") or "UNKNOWN"),
                }
                target = excel_values if record["document_type"] == "EXCEL" else pdf_values
                target.setdefault(str(field_name), []).append(record)

        for field_name in fields:
            pdf_options = pdf_values.get(field_name, [])
            excel_options = excel_values.get(field_name, [])
            pdf_options.sort(
                key=lambda item: (
                    field_name == "nama_lengkap" and item["document_type"] == "KTP",
                    item["document_type"] != "PKWTT",
                    float(item["confidence"]),
                ),
                reverse=True,
            )
            pdf_value = pdf_options[0] if pdf_options else None
            excel_value = excel_options[0] if excel_options else None
            chosen = fields[field_name]
            if pdf_value and (
                field_name == "nama_lengkap" or float(pdf_value["confidence"]) >= LOW_CONFIDENCE
            ):
                chosen.raw_value = str(pdf_value["value"])
                chosen.final_value = chosen.raw_value
                chosen.source_type = (
                    "PKWTT" if pdf_value["document_type"] == "PKWTT"
                    else "PDF_TEXT" if pdf_value["method"] == "TEXT_LAYER"
                    else "PDF_OCR"
                )
                chosen.source_file = str(pdf_value["file"])
                chosen.source_page = int(pdf_value["page"])
                chosen.confidence = float(pdf_value["confidence"])
                if excel_value and self._comparable(field_name, chosen.final_value) != self._comparable(
                    field_name, str(excel_value["value"])
                ):
                    chosen.conflict_flag = True
            elif excel_value:
                chosen.raw_value = str(excel_value["value"])
                chosen.final_value = chosen.raw_value
                chosen.source_type = "EXCEL_FALLBACK"
                chosen.source_file = str(excel_value["file"])
                chosen.source_page = int(excel_value["page"])
                chosen.confidence = 1.0
                if pdf_value:
                    chosen.fallback_reason = "OCR confidence rendah"
                elif package.pdf_count:
                    chosen.fallback_reason = "PDF field tidak ditemukan"
                else:
                    chosen.fallback_reason = "Dokumen PDF tidak tersedia"
            elif pdf_value:
                chosen.raw_value = str(pdf_value["value"])
                chosen.final_value = chosen.raw_value
                chosen.source_type = "PDF_OCR"
                chosen.source_file = str(pdf_value["file"])
                chosen.source_page = int(pdf_value["page"])
                chosen.confidence = float(pdf_value["confidence"])
                chosen.fallback_reason = "OCR confidence rendah; fallback Excel tidak tersedia"

        if not fields["jenis_sim"].final_value:
            fields["jenis_sim"] = FieldValue(
                "jenis_sim",
                raw_value="SIM C",
                final_value="SIM C",
                source_type="DEFAULT",
                confidence=1.0,
                fallback_reason="Jenis SIM tidak ditemukan; default SIM C",
            )
        if not fields["nomor_kk"].final_value and fields["nik_ktp"].final_value:
            fields["nomor_kk"] = FieldValue(
                "nomor_kk",
                raw_value=fields["nik_ktp"].final_value,
                final_value=fields["nik_ktp"].final_value,
                source_type="NIK_FALLBACK",
                source_file=fields["nik_ktp"].source_file,
                source_page=fields["nik_ktp"].source_page,
                confidence=fields["nik_ktp"].confidence,
                fallback_reason="Nomor KK tidak terbaca; menggunakan NIK KTP",
            )
        province = fields["provinsi_lahir"]
        state = resolve_province_state(province.final_value)
        state_code = fields["provinsi_lahir_code"]
        if state:
            province.final_value = state.description
            state_code.raw_value = state.code
            state_code.final_value = state.code
            state_code.source_type = "PEOPLESOFT_MAPPING"
            state_code.source_file = province.source_file
            state_code.source_page = province.source_page
            state_code.confidence = province.confidence
            state_code.fallback_reason = f"Dihitung dari Provinsi Lahir: {state.description}"
        religion = fields["agama"]
        religion_option = resolve_religion(religion.final_value)
        religion_code = fields["agama_code"]
        if religion_option:
            religion.final_value = religion_option.description
            religion_code.raw_value = religion_option.code
            religion_code.final_value = religion_option.code
            religion_code.source_type = "PEOPLESOFT_MAPPING"
            religion_code.source_file = religion.source_file
            religion_code.source_page = religion.source_page
            religion_code.confidence = religion.confidence
            religion_code.fallback_reason = f"Dihitung dari Agama: {religion_option.description}"
        contract = fields["masa_kontrak"]
        contract_option = resolve_contract_type(contract.final_value)
        contract_code = fields["masa_kontrak_code"]
        if contract_option:
            contract.final_value = contract_option.description
            contract_code.raw_value = contract_option.code
            contract_code.final_value = contract_option.code
            contract_code.source_type = "PEOPLESOFT_MAPPING"
            contract_code.source_file = contract.source_file
            contract_code.source_page = contract.source_page
            contract_code.confidence = contract.confidence
            contract_code.fallback_reason = f"Dihitung dari Masa Kontrak: {contract_option.description}"

        # Create NIK review defaults are derived from the reviewed source data.
        # They remain editable in the review UI, but are never guessed at run time.
        name_parts = split_person_name(fields["nama_lengkap"].final_value)
        for name, value in name_parts.items():
            self._derived_field(fields[name], value, fields["nama_lengkap"], "Nama dipecah otomatis untuk Add Person")
        join_date = fields["joint_date"].final_value
        for name in ("name_effective_date", "personal_effective_date"):
            self._derived_field(fields[name], join_date, fields["joint_date"], "Disamakan dengan Joint Date")
        self._derived_field(fields["employee_class"], "CTR", fields["joint_date"], "Default sprint Add Job Contract")
        salary_plan = fields["salary_admin_plan"].final_value
        self._derived_field(fields["salary_grade"], salary_plan, fields["salary_admin_plan"], "Disamakan dengan Salary Admin Plan")
        self._derived_field(fields["provinsi_ktp_code"], fields["provinsi_lahir_code"].final_value,
                            fields["provinsi_lahir_code"], "Mengikuti field State Code PeopleSoft")
        failed_files = [page for page in pages if not str(page.get("raw_text") or "").strip()]
        if failed_files:
            notes.append("Ada dokumen/halaman yang tidak menghasilkan teks.")
        return fields, notes

    @staticmethod
    def _derived_field(target: FieldValue, value: str, source: FieldValue, reason: str) -> None:
        if not value:
            return
        target.raw_value = value
        target.final_value = value
        target.source_type = "DERIVED_REVIEW"
        target.source_file = source.source_file
        target.source_page = source.source_page
        target.confidence = source.confidence
        target.fallback_reason = reason

    @staticmethod
    def _comparable(field_name: str, value: str) -> str:
        normalized = value.casefold()
        if field_name == "alamat_ktp":
            # Treat formatting variants as the same address while preserving
            # meaningful values such as house number and RT/RW digits.
            normalized = re.sub(
                r"\brt\s*/\s*rw\s*[:.]?\s*(\d{1,3})\s*/\s*(\d{1,3})\b",
                r" rt \1 rw \2 ",
                normalized,
            )
            normalized = re.sub(
                r"\b(?:kel(?:urahan)?|desa|kec(?:amatan)?)\.?\b",
                " ",
                normalized,
            )
            normalized = re.sub(r"\bjalan\b", "jl", normalized)
        return re.sub(r"\W+", "", normalized)

    @staticmethod
    def _validate(fields: dict[str, FieldValue], required: tuple[str, ...]) -> None:
        for name, value in fields.items():
            raw = value.final_value.strip()
            value.valid = True
            value.validation_message = ""
            if name in required and not raw:
                value.valid = False
                value.validation_message = "Field wajib belum diisi."
            elif name in {"nik_ktp", "nomor_kk"} and raw and not re.fullmatch(r"\d{16}", raw):
                value.valid = False
                value.validation_message = "Harus tepat 16 digit."
            elif name == "kode_pos" and raw and not re.fullmatch(r"\d{5}", raw):
                value.valid = False
                value.validation_message = "Harus tepat 5 digit."
            elif name == "provinsi_lahir" and raw and not resolve_province_state(raw):
                value.valid = False
                value.validation_message = "Provinsi tidak tersedia pada mapping State PeopleSoft."
            elif name == "provinsi_lahir_code" and raw:
                province = fields.get("provinsi_lahir")
                state = resolve_province_state(province.final_value if province else "")
                if not state or raw != state.code:
                    value.valid = False
                    value.validation_message = "State Code tidak sesuai dengan Provinsi Lahir."
            elif name == "agama" and raw and not resolve_religion(raw):
                value.valid = False
                value.validation_message = "Agama tidak tersedia pada mapping Religion PeopleSoft."
            elif name == "agama_code" and raw:
                religion = fields.get("agama")
                option = resolve_religion(religion.final_value if religion else "")
                if not option or raw != option.code:
                    value.valid = False
                    value.validation_message = "Religion Code tidak sesuai dengan Agama."
            elif name == "masa_kontrak" and raw and not resolve_contract_type(raw):
                value.valid = False
                value.validation_message = "Masa Kontrak tidak tersedia pada mapping Contract Type PeopleSoft."
            elif name == "masa_kontrak_code" and raw:
                contract = fields.get("masa_kontrak")
                option = resolve_contract_type(contract.final_value if contract else "")
                if not option or raw != option.code:
                    value.valid = False
                    value.validation_message = "Contract Type Code tidak sesuai dengan Masa Kontrak."
            elif name == "email" and raw and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", raw):
                value.valid = False
                value.validation_message = "Format email tidak valid."
            elif name in {
                "tanggal_lahir", "sim_berlaku_dari", "sim_berlaku_sampai", "joint_date"
            } and raw:
                if not CreateNikService._valid_date(raw):
                    value.valid = False
                    value.validation_message = "Format tanggal tidak dikenali."

    @staticmethod
    def _valid_date(value: str) -> bool:
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%y", "%d/%m/%y"):
            try:
                datetime.strptime(value.strip(), fmt)
                return True
            except ValueError:
                continue
        return False

    @staticmethod
    def _completeness(fields: dict[str, FieldValue], required: tuple[str, ...]) -> float:
        if not required:
            return 100.0
        complete = sum(
            bool(fields.get(name) and fields[name].final_value and fields[name].valid and not fields[name].conflict_flag)
            for name in required
        )
        return round((complete / len(required)) * 100, 1)

    def save_review(self, candidate_id: int, values: dict[str, str], reviewed_by: str = "LOCAL_USER") -> str:
        existing = self.database.candidate_detail(candidate_id)
        if not existing:
            raise ValueError("Kandidat tidak ditemukan.")
        current = {item["field_name"]: str(item["final_value"] or "") for item in existing["fields"]}
        prepared_values = current | values
        name_parts = split_person_name(prepared_values.get("nama_lengkap", ""))
        for key, value in name_parts.items():
            prepared_values[key] = value
        if prepared_values.get("joint_date"):
            prepared_values["name_effective_date"] = prepared_values["joint_date"]
            prepared_values["personal_effective_date"] = prepared_values["joint_date"]
        prepared_values["employee_class"] = "CTR"
        if prepared_values.get("salary_admin_plan"):
            prepared_values["salary_grade"] = prepared_values["salary_admin_plan"]
        address_state = resolve_province_state(prepared_values.get("provinsi_ktp", ""))
        prepared_values["provinsi_ktp_code"] = address_state.code if address_state else ""
        if address_state:
            prepared_values["provinsi_ktp"] = address_state.description
        state = resolve_province_state(prepared_values.get("provinsi_lahir", ""))
        prepared_values["provinsi_lahir_code"] = state.code if state else (
            "" if "provinsi_lahir" in values else current.get("provinsi_lahir_code", ""))
        if state:
            prepared_values["provinsi_lahir"] = state.description
        shared_state = resolve_province_state(prepared_values.get("provinsi_lahir_code", ""))
        if shared_state:
            prepared_values["provinsi_ktp_code"] = shared_state.code
        religion = resolve_religion(prepared_values.get("agama", ""))
        prepared_values["agama_code"] = religion.code if religion else ""
        if religion:
            prepared_values["agama"] = religion.description
        contract = resolve_contract_type(prepared_values.get("masa_kontrak", ""))
        prepared_values["masa_kontrak_code"] = contract.code if contract else ""
        if contract:
            prepared_values["masa_kontrak"] = contract.description
        changed = {key: value for key, value in prepared_values.items()
                   if key in values or current.get(key) != value}
        self.database.save_review(candidate_id, changed, reviewed_by)
        detail = self.database.candidate_detail(candidate_id)
        if not detail:
            raise ValueError("Kandidat tidak ditemukan.")
        fields = {
            item["field_name"]: FieldValue(
                field_name=item["field_name"],
                raw_value=item["raw_value"],
                final_value=item["final_value"],
                source_type=item["source_type"],
                source_file=item["source_file"],
                source_page=item["source_page"],
                confidence=item["confidence"],
                fallback_reason=item["fallback_reason"],
                conflict_flag=bool(item["conflict_flag"]),
            )
            for item in detail["fields"]
        }
        required = self.database.required_fields()
        self._validate(fields, required)
        self.database.update_field_validation(candidate_id, fields)
        completeness = self._completeness(fields, required)
        missing_or_invalid_required = any(
            not fields.get(name) or not fields[name].final_value or not fields[name].valid
            for name in required
        )
        invalid_optional = any(
            name not in required and value.final_value and not value.valid
            for name, value in fields.items()
        )
        if missing_or_invalid_required:
            status = "TERBLOKIR"
            notes = "Review disimpan; field wajib masih kosong/tidak valid."
        elif invalid_optional:
            status = "PERLU REVIEW"
            notes = "Review disimpan; masih ada field yang tidak valid."
        else:
            status = "REVIEW DISIMPAN"
            notes = "Review manual disimpan."
        self.database.update_review_outcome(candidate_id, status, completeness, notes)
        return status

    def export_log(self, batch_id: int) -> Path:
        self.report_folder.mkdir(parents=True, exist_ok=True)
        output = self.report_folder / "extraction_log.csv"
        rows = self.database.list_candidates()
        with output.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow([
                "batch_id", "candidate_folder", "employee_id", "nama", "nik_ktp",
                "cabang", "jabatan", "kelengkapan", "sumber", "catatan", "status",
            ])
            for row in rows:
                if int(row["batch_id"]) != batch_id:
                    continue
                writer.writerow([
                    batch_id,
                    row["candidate_folder"],
                    row["employee_id"] or "—",
                    row["display_name"],
                    row["nik_ktp"],
                    row["branch"],
                    row["position"],
                    row["completeness"],
                    row["source_summary"],
                    row["notes"],
                    row["status"],
                ])
        return output
