from __future__ import annotations

import pytest

from psa_automation.validators.headers import HeaderValidationError, normalize_header, resolve_headers


def test_normalize_header_trims_case_and_spaces() -> None:
    assert normalize_header("  Status   Data IDN ") == "status data idn"


def test_header_line_break() -> None:
    assert normalize_header("Nomor\nRegistrasi\r\nBPJS") == "nomor registrasi bpjs"


def test_missing_required_header() -> None:
    with pytest.raises(HeaderValidationError, match="nama"):
        resolve_headers(["nik"], {"nik", "nama"})


def test_duplicate_normalized_header() -> None:
    with pytest.raises(HeaderValidationError, match="duplikat"):
        resolve_headers(["No KK", "no_kk"], {"no_kk"})

