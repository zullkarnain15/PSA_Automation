from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from psa_automation.peoplesoft.browser import PeopleSoftBrowserFactory
from psa_automation.peoplesoft.login import CredentialPayload
from psa_automation.peoplesoft.playwright_adapter import PlaywrightPeopleSoftAdapter
from psa_automation.peoplesoft.selectors import (
    MENU_BPJS_COMPONENT,
    MENU_DATA_IDN_COMPONENT,
    MENU_GLOBAL_PAYROLL,
    MENU_PAYEE_DATA,
    MENU_SOCIAL_SECURITY,
)


MOCK_URL = (Path(__file__).parent / "index.html").as_uri()
NIK = "00001234567"


def show_step(adapter: PlaywrightPeopleSoftAdapter, message: str, pause_ms: int = 1100) -> None:
    adapter.page.evaluate(
        """
        message => {
          let banner = document.querySelector('#psa-demo-step');
          if (!banner) {
            banner = document.createElement('div');
            banner.id = 'psa-demo-step';
            Object.assign(banner.style, {
              position: 'fixed', top: '90px', right: '24px', zIndex: '9999',
              maxWidth: '390px', padding: '14px 18px', borderRadius: '10px',
              background: '#071D49', color: '#FFFFFF', border: '2px solid #F4C430',
              boxShadow: '0 12px 30px rgba(7,29,73,.28)', font: '700 15px Segoe UI, sans-serif'
            });
            document.body.appendChild(banner);
          }
          banner.textContent = message;
        }
        """,
        message,
    )
    adapter.page.wait_for_timeout(pause_ms)


def click_menu(adapter: PlaywrightPeopleSoftAdapter, selector: str, label: str) -> None:
    show_step(adapter, label)
    scope = adapter.waits.wait_for_selector(adapter.page, selector)
    scope.locator(selector).first.click()
    adapter.page.wait_for_timeout(700)


def run() -> None:
    adapter = PlaywrightPeopleSoftAdapter(
        PeopleSoftBrowserFactory(
            headless=False,
            navigation_timeout_seconds=10,
            operation_timeout_seconds=10,
        ),
        portal_ready_selector="#portal-ready",
    )
    try:
        adapter.open(MOCK_URL)
        show_step(adapter, "1. Login PeopleSoft mock", 1400)
        adapter.login(CredentialPayload("mock_user", "test123"))

        click_menu(adapter, MENU_GLOBAL_PAYROLL, "2. Buka Global Payroll")
        click_menu(adapter, MENU_PAYEE_DATA, "3. Buka Payee Data")
        click_menu(adapter, MENU_SOCIAL_SECURITY, "4. Buka Social Security")
        click_menu(adapter, MENU_BPJS_COMPONENT, "5. Pilih BPJS Kesehatan")

        show_step(adapter, f"6. Cari NIK {NIK}")
        adapter.find_employee(NIK)
        health_values = {
            "no_kk": "0000000000001234",
            "no_ktp": "0000000000005678",
            "nama": "Budi Santoso",
            "status_peserta": "1",
        }
        for field, value in health_values.items():
            show_step(adapter, f"7. Isi BPJS Kesehatan: {field}", 750)
            adapter.apply_bpjs_values({field: value})
        show_step(adapter, "8. Save dan verifikasi BPJS Kesehatan")
        adapter.save()
        assert adapter.read_verification_values() == health_values

        click_menu(adapter, MENU_GLOBAL_PAYROLL, "9. Kembali ke Global Payroll")
        click_menu(adapter, MENU_PAYEE_DATA, "10. Buka Payee Data")
        click_menu(adapter, MENU_SOCIAL_SECURITY, "11. Buka Social Security")
        click_menu(adapter, MENU_DATA_IDN_COMPONENT, "12. Pilih Maintain BPJS Data IDN")

        show_step(adapter, f"13. Cari NIK {NIK}")
        adapter.find_employee_idn(NIK)
        show_step(adapter, "14. Aktifkan Correct History")
        adapter.enable_correct_history()

        idn_values = {
            "hubungan_keluarga": "1",
            "nomor_registrasi_bpjs": "0000000000123",
            "status_data_idn": "A",
            "effective_date": "11/18/2026",
            "kelas_rawat": "1",
            "bpjs_number": "0000000000456",
        }
        for field, value in idn_values.items():
            show_step(adapter, f"15. Isi Data IDN: {field}", 750)
            adapter.apply_data_idn_values({field: value})
        show_step(adapter, "16. Save dan verifikasi Data IDN")
        adapter.save()
        assert adapter.read_data_idn_verification_values() == idn_values

        show_step(adapter, "DEMO BERHASIL — kedua modul sudah terverifikasi", 30_000)
    finally:
        adapter.close()


if __name__ == "__main__":
    run()
