from pathlib import Path


def test_upload_page_uses_worker_and_thread_safe_polling() -> None:
    root = Path(__file__).parents[1] / "src" / "psa_automation" / "ui" / "pages"
    text = (root / "upload_document_page.py").read_text(encoding="utf-8")
    assert "TaskRunner" in text and "UploadSessionController" in text
    assert "after(120, self.poll_events)" in text
    assert ".join(" not in text


def test_pdf_password_checkbox_defaults_to_enabled_and_is_snapshotted() -> None:
    root = Path(__file__).parents[1] / "src" / "psa_automation" / "ui" / "pages"
    text = (root / "upload_document_page.py").read_text(encoding="utf-8")
    assert "self.use_nik_password_var = ctk.BooleanVar(value=True)" in text
    assert "GUNAKAN NIK SEBAGAI PASSWORD PDF" in text
    assert "ATTACHMENT DESCRIPTION" in text
    assert 'state="disabled"' in text
    assert "protect_pdf=True, custom_password=custom_password" in text
