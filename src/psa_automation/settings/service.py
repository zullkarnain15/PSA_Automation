from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlparse


@dataclass(slots=True)
class AppSettings:
    excel_source_path: str = ""
    sheet_name: str = "Sheet0"
    header_row: int = 2
    peoplesoft_base_url: str = ""
    browser_mode: str = "visible"
    navigation_timeout: int = 30
    operation_timeout: int = 60
    report_folder: str = ""
    screenshot_folder: str = ""
    upload_source_folder: str = ""
    upload_archive_folder: str = ""
    upload_attachment_description: str = ""
    upload_split_size_value: str = "1.05"
    upload_split_size_unit: str = "MB"
    conflict_policy: str = "overwrite"
    default_module: str = "BPJS_KESEHATAN"
    save_screenshot_on_failure: bool = True
    exact_national_id_length: bool = False
    login_mode: str = "auto"
    max_retries: int = 2
    portal_ready_selector: str = ""
    remembered_username: str = ""
    remember_username: bool = False
    create_nik_default_photo: str = ""
    create_nik_date_format: str = "%m/%d/%Y"

    def validate(self) -> dict[str, str]:
        errors: dict[str, str] = {}
        if self.create_nik_date_format not in {"%m/%d/%Y", "%d/%m/%Y"}:
            errors["create_nik_date_format"] = "Format tanggal PeopleSoft tidak dikenal."
        if self.create_nik_default_photo:
            from psa_automation.create_nik.photo import validate_photo
            try:
                validate_photo(Path(self.create_nik_default_photo))
            except ValueError as exc:
                errors["create_nik_default_photo"] = str(exc)
        if self.header_row < 1:
            errors["header_row"] = "Header Row minimal 1."
        if not 1 <= self.navigation_timeout <= 3600:
            errors["navigation_timeout"] = "Navigation Timeout harus 1–3600 detik."
        if not 1 <= self.operation_timeout <= 7200:
            errors["operation_timeout"] = "Operation Timeout harus 1–7200 detik."
        if self.browser_mode not in {"visible", "headless"}:
            errors["browser_mode"] = "Browser Mode tidak dikenal."
        if self.conflict_policy not in {"stop_and_review", "skip", "overwrite"}:
            errors["conflict_policy"] = "Conflict Policy tidak dikenal."
        if self.login_mode not in {"auto", "manual"}:
            errors["login_mode"] = "Login Mode tidak dikenal."
        if self.upload_split_size_unit not in {"KB", "MB"}:
            errors["upload_split_size_unit"] = "Split Size Unit harus KB atau MB."
        try:
            from psa_automation.employee_documents.pdf_split import size_to_bytes

            size_to_bytes(self.upload_split_size_value, self.upload_split_size_unit)
        except ValueError as exc:
            errors["upload_split_size_value"] = str(exc)
        if not 0 <= self.max_retries <= 5:
            errors["max_retries"] = "Max Retries harus 0–5."
        if self.excel_source_path:
            path = Path(self.excel_source_path)
            if not path.is_file() or path.suffix.lower() not in {".xlsx", ".xlsm"}:
                errors["excel_source_path"] = "Pilih file Excel .xlsx atau .xlsm yang tersedia."
        for field_name in ("report_folder", "screenshot_folder", "upload_source_folder", "upload_archive_folder"):
            value = getattr(self, field_name)
            if value and not Path(value).is_dir():
                errors[field_name] = "Folder tidak tersedia."
        if self.peoplesoft_base_url:
            parsed = urlparse(self.peoplesoft_base_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                errors["peoplesoft_base_url"] = "URL harus menggunakan http atau https."
        return errors


class SettingsService:
    def __init__(self, settings_path: Path, defaults: AppSettings | None = None) -> None:
        self.settings_path = settings_path
        self.defaults = defaults or AppSettings()

    def load(self) -> AppSettings:
        if not self.settings_path.exists():
            return AppSettings(**asdict(self.defaults))
        try:
            payload = json.loads(self.settings_path.read_text(encoding="utf-8"))
            allowed = AppSettings.__dataclass_fields__.keys()
            merged = asdict(self.defaults)
            merged.update({key: value for key, value in payload.items() if key in allowed})
            return AppSettings(**merged)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return AppSettings(**asdict(self.defaults))

    def save(self, settings: AppSettings) -> None:
        errors = settings.validate()
        if errors:
            raise ValueError(next(iter(errors.values())))
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.settings_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
        temporary.replace(self.settings_path)

    def reset(self) -> AppSettings:
        settings = AppSettings(**asdict(self.defaults))
        self.save(settings)
        return settings

