from pathlib import Path


def test_upload_page_uses_worker_and_thread_safe_polling() -> None:
    root = Path(__file__).parents[1] / "src" / "psa_automation" / "ui" / "pages"
    text = (root / "upload_document_page.py").read_text(encoding="utf-8")
    assert "TaskRunner" in text and "UploadSessionController" in text
    assert "after(120, self.poll_events)" in text
    assert ".join(" not in text
