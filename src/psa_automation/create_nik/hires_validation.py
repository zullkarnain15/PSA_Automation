from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re

from .hires_import import name_key, normalize_date
from .peoplesoft_mappings import resolve_province_state, resolve_religion


# Separate reviewed values; never silently split/truncate an unstructured address.
HIRE_REVIEW_FIELDS = (
    "alamat_jalan_ktp", "rt_rw_ktp", "kelurahan_ktp", "kabupaten_kota_ktp",
    "provinsi_ktp", "provinsi_ktp_code", "kecamatan_ktp",
    "salary_grade", "employee_class", "name_effective_date", "personal_effective_date",
    "first_name", "middle_name", "last_name",
)
REQUIRED = (
    "nama_lengkap", "tanggal_lahir", "provinsi_lahir", "tempat_lahir", "jenis_kelamin",
    "pendidikan", "status_perkawinan", "agama", "nomor_telepon", "salary_admin_plan",
    "salary_grade", "compensation_rate", "employee_class", "name_effective_date",
    "personal_effective_date", "alamat_jalan_ktp", "rt_rw_ktp", "kelurahan_ktp",
    "kabupaten_kota_ktp", "provinsi_ktp", "kecamatan_ktp",
)
LENGTHS = {"alamat_jalan_ktp": 55, "rt_rw_ktp": 55, "kelurahan_ktp": 55,
           "kabupaten_kota_ktp": 50, "kecamatan_ktp": 30, "tempat_lahir": 30,
           "salary_admin_plan": 4, "salary_grade": 3, "nomor_telepon": 100,
           "first_name": 30, "middle_name": 30, "last_name": 30}


def prepare_review(hire: dict, detail: dict | None) -> tuple[dict[str, str], list[str]]:
    errors = []
    if not detail:
        return {}, ["Hubungkan baris import ke data review kandidat terlebih dahulu."]
    fields = {item["field_name"]: item for item in detail["fields"]}
    values = {key: str(item["final_value"] or "").strip() for key, item in fields.items()}
    if hire["conflict_json"] != "[]":
        errors.append("Konflik import belum diselesaikan.")
    if name_key(values.get("nama_lengkap", "")) != hire["name_key"]:
        errors.append("Nama review berbeda dengan Nama import.")
    try:
        if normalize_date(values.get("joint_date", ""), day_first=True) != hire["start_date"]:
            errors.append("Joint Date review berbeda dengan Start Date import.")
    except ValueError:
        errors.append("Joint Date review belum valid.")
    for key in REQUIRED:
        if not values.get(key):
            errors.append(f"{key}: wajib diisi pada review.")
        elif fields[key].get("conflict_flag") or not fields[key].get("valid", True):
            errors.append(f"{key}: konflik atau belum valid pada review.")
    for key, maximum in LENGTHS.items():
        if len(values.get(key, "")) > maximum:
            errors.append(f"{key}: melebihi batas {maximum} karakter; tidak dipotong otomatis.")
    if any(values.get(key) for key in ("first_name", "middle_name", "last_name")):
        if not values.get("first_name") or not values.get("last_name"):
            errors.append("Edit Name: isi first_name dan last_name pada review sebelum proses.")
    for key in ("tanggal_lahir", "name_effective_date", "personal_effective_date"):
        try:
            values[key] = normalize_date(values.get(key, ""), day_first=True)
        except ValueError:
            errors.append(f"{key}: tanggal belum valid (YYYY-MM-DD atau DD/MM/YYYY).")
    for key in ("name_effective_date", "personal_effective_date"):
        if values.get(key) and not fields.get(key, {}).get("reviewed_at"):
            errors.append(f"{key}: perlu konfirmasi Save Review; tanggal otomatis tidak digunakan.")
    if values.get("tanggal_lahir", "9999") >= hire["start_date"]:
        errors.append("Tanggal lahir harus sebelum Start Date.")
    for prefix in ("provinsi_lahir", "provinsi_ktp"):
        state = resolve_province_state(values.get(prefix + "_code", "")) if prefix == "provinsi_ktp" else None
        state = state or resolve_province_state(values.get(prefix, ""))
        values[prefix + "_code"] = state.code if state else ""
        if not state:
            errors.append(f"{prefix}: nama provinsi tidak ada dalam mapping PeopleSoft.")
    religion = resolve_religion(values.get("agama", ""))
    values["agama_code"] = religion.code if religion else ""
    if not religion:
        errors.append("Agama belum dapat dipetakan ke kode PeopleSoft.")
    if name_key(values.get("employee_class", "")) not in {"ctr", "contract"}:
        errors.append("Employee Class harus Contract (CTR) untuk sprint ini; periksa review.")
    if values.get("rt_rw_ktp") and not re.fullmatch(r"\d{1,3}\s*/\s*\d{1,3}", values["rt_rw_ktp"]):
        errors.append("RT/RW harus seperti 001/002.")
    try:
        amount = values.get("compensation_rate", "")
        if not re.fullmatch(r"\d+(?:\.\d{1,2})?", amount) or Decimal(amount) <= 0:
            raise InvalidOperation
    except InvalidOperation:
        errors.append("Compensation harus angka positif tanpa pemisah ribuan, contoh 4500000.00.")
    # Postal code is intentionally excluded from validation and the browser payload.
    values.pop("kode_pos", None)
    return values, errors
