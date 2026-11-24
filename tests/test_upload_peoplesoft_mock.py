from __future__ import annotations

from pathlib import Path

import pytest

from psa_automation.employee_documents.peoplesoft import EmployeeDocumentPeopleSoftAdapter
from psa_automation.peoplesoft.browser import PeopleSoftBrowserFactory, find_installed_edge
from psa_automation.peoplesoft.login import CredentialPayload


pytestmark = [pytest.mark.integration]


def test_employee_document_real_playwright_mock_flow(tmp_path: Path) -> None:
    if find_installed_edge() is None:
        pytest.skip("Microsoft Edge tidak tersedia.")
    pdf = tmp_path / "90000000001_001.pdf"
    second_pdf = tmp_path / "90000000001_002.pdf"
    next_employee_pdf = tmp_path / "90000000002_001.pdf"
    pdf.write_bytes(b"mock-pdf")
    second_pdf.write_bytes(b"mock-pdf-2")
    next_employee_pdf.write_bytes(b"mock-pdf-3")
    url = (Path(__file__).parents[1] / "tools" / "employee_document_mock" / "index.html").as_uri()
    adapter = EmployeeDocumentPeopleSoftAdapter(PeopleSoftBrowserFactory(headless=True, operation_timeout_seconds=5))
    try:
        adapter.open(url)
        adapter.login(CredentialPayload("user", "test"))
        adapter.navigate_to_employee_documents()
        adapter.open_employee("90000000001")
        adapter.upload_attachment(pdf)
        assert adapter.fill_attachment_description(pdf.name, "Employee document")
        assert adapter.save_and_verify_attachment(pdf.name)
        adapter.upload_attachment(second_pdf)
        assert adapter.fill_attachment_description(second_pdf.name, "Employee document")
        assert adapter.save_and_verify_attachment(second_pdf.name)
        adapter.open_employee("90000000002")
        adapter.upload_attachment(next_employee_pdf)
        assert adapter.fill_attachment_description(next_employee_pdf.name, "Employee document")
        assert adapter.save_and_verify_attachment(next_employee_pdf.name)
    finally:
        adapter.close()
