from __future__ import annotations

from pathlib import Path

import pytest

from psa_automation.peoplesoft import CredentialPayload
from psa_automation.peoplesoft.bpjs_data_idn import BPJSDataIDNService
from psa_automation.peoplesoft.bpjs_kesehatan import BPJSKesehatanService
from psa_automation.peoplesoft.browser import PeopleSoftBrowserFactory, find_installed_edge
from psa_automation.peoplesoft.playwright_adapter import PlaywrightPeopleSoftAdapter


pytestmark = [pytest.mark.integration]

NIK = "00001234567"


def test_adapter_close_releases_runtime_for_next_session() -> None:
    import asyncio

    if find_installed_edge() is None:
        pytest.skip("Microsoft Edge tidak terpasang.")
    for _ in range(2):
        adapter = PlaywrightPeopleSoftAdapter(PeopleSoftBrowserFactory(headless=True))
        try:
            adapter.open("data:text/html,<p>Synthetic session</p>")
        finally:
            adapter.close()
        with pytest.raises(RuntimeError, match="no running event loop"):
            asyncio.get_running_loop()


def test_mock_portal_runs_both_real_playwright_flows() -> None:
    if find_installed_edge() is None:
        pytest.skip("Microsoft Edge tidak terpasang.")

    mock_url = (Path(__file__).parents[1] / "tools" / "peoplesoft_mock" / "index.html").as_uri()
    adapter = PlaywrightPeopleSoftAdapter(
        PeopleSoftBrowserFactory(
            headless=True,
            navigation_timeout_seconds=10,
            operation_timeout_seconds=10,
        ),
        portal_ready_selector="#portal-ready",
    )
    try:
        adapter.open(mock_url)
        login = adapter.login(CredentialPayload("mock_user", "test123"))
        assert login.success

        adapter.navigate_to_bpjs_kesehatan()
        health = BPJSKesehatanService().process(
            {
                "nik": NIK,
                "no_kk": "0000000000001234",
                "no_ktp": "0000000000005678",
                "nama": "Budi Santoso",
                "status_peserta": "1",
            },
            adapter,
        )
        assert health.status == "SUCCESS"
        assert adapter.page.locator('[id="#ICOK"]').count() == 0

        second_health = BPJSKesehatanService().process(
            {
                "nik": "00001234568",
                "no_kk": "0000000000002234",
                "no_ktp": "0000000000006678",
                "nama": "Siti Aminah",
                "status_peserta": "1",
            },
            adapter,
            conflict_policy="overwrite",
        )
        assert second_health.status == "SUCCESS"

        adapter.navigate_to_bpjs_data_idn()
        idn = BPJSDataIDNService().process(
            {
                "nik": NIK,
                "hubungan_keluarga": "1",
                "nomor_registrasi_bpjs": "0000000000123",
                "status_data_idn": "A",
                "effective_date": "2026-11-18",
                "kelas_rawat": "1",
                "bpjs_number": "0000000000456",
            },
            adapter,
        )
        assert idn.status == "SUCCESS"

        second_idn = BPJSDataIDNService().process(
            {
                "nik": "00001234568",
                "hubungan_keluarga": "1",
                "nomor_registrasi_bpjs": "0000000000223",
                "status_data_idn": "A",
                "effective_date": "2026-11-19",
                "kelas_rawat": "2",
                "bpjs_number": "0000000000556",
            },
            adapter,
            conflict_policy="overwrite",
        )
        assert second_idn.status == "SUCCESS"

        # Production inspection showed folder links without the assumed IDs,
        # a role-based Search button, and existing values that must be replaced.
        adapter.page.goto(f"{mock_url}?production=1", wait_until="domcontentloaded")
        adapter.login(CredentialPayload("mock_user", "test123"))
        adapter.navigate_to_bpjs_kesehatan()
        outcome = BPJSKesehatanService().process(
            {
                "nik": NIK,
                "no_kk": "0000000000001234",
                "no_ktp": "0000000000005678",
                "nama": "Budi Santoso",
                "status_peserta": "1",
            },
            adapter,
            conflict_policy="overwrite",
        )
        assert outcome.status == "SUCCESS"

        adapter.navigate_to_bpjs_data_idn()
        production_idn = BPJSDataIDNService().process(
            {
                "nik": NIK,
                "hubungan_keluarga": "1",
                "nomor_registrasi_bpjs": "0000000000123",
                "status_data_idn": "A",
                "effective_date": "2026-11-18",
                "kelas_rawat": "1",
                "bpjs_number": "0000000000456",
            },
            adapter,
            conflict_policy="overwrite",
        )
        assert production_idn.status == "SUCCESS"
    finally:
        adapter.close()
