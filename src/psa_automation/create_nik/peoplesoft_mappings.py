from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ProvinceState:
    code: str
    description: str


@dataclass(frozen=True, slots=True)
class PeopleSoftOption:
    code: str
    description: str


PROVINCE_STATES = (
    ProvinceState("AC", "Aceh"),
    ProvinceState("BA", "Bali"),
    ProvinceState("BAN", "Banten"),
    ProvinceState("BB", "Kepulauan Bangka Belitung"),
    ProvinceState("BE", "Bengkulu"),
    ProvinceState("GOR", "Gorontalo"),
    ProvinceState("IJ", "Irian Jaya"),
    ProvinceState("JA", "Jambi"),
    ProvinceState("JB", "Jawa Barat"),
    ProvinceState("JR", "DKI Jakarta"),
    ProvinceState("JT", "Jawa Tengah"),
    ProvinceState("JTI", "Jawa Timur"),
    ProvinceState("KB", "Kalimantan Barat"),
    ProvinceState("KRI", "Kepulauan Riau"),
    ProvinceState("KS", "Kalimantan Selatan"),
    ProvinceState("KT", "Kalimantan Tengah"),
    ProvinceState("KTI", "Kalimantan Timur"),
    ProvinceState("KU", "Kalimantan Utara"),
    ProvinceState("LA", "Lampung"),
    ProvinceState("MA", "Maluku"),
    ProvinceState("MU", "Maluku Utara"),
    ProvinceState("NTB", "Nusa Tenggara Barat"),
    ProvinceState("NTT", "Nusa Tenggara Timur"),
    ProvinceState("PB", "Papua Barat"),
    ProvinceState("RI", "Riau"),
    ProvinceState("SLU", "Sulawesi Utara"),
    ProvinceState("SS", "Sulawesi Selatan"),
    ProvinceState("STA", "Sulawesi Tenggara"),
    ProvinceState("STH", "Sulawesi Tengah"),
    ProvinceState("SUB", "Sumatera Barat"),
    ProvinceState("SUS", "Sumatera Selatan"),
    ProvinceState("SUU", "Sumatera Utara"),
    ProvinceState("TT", "Timor Timur"),
    ProvinceState("YK", "DI Yogyakarta"),
)

RELIGIONS = (
    PeopleSoftOption("BDH", "Buddhist"),
    PeopleSoftOption("CHR", "Christian"),
    PeopleSoftOption("CTH", "Catholic"),
    PeopleSoftOption("HND", "Hindu"),
    PeopleSoftOption("KHC", "Konghucu"),
    PeopleSoftOption("MSL", "Moslem"),
)

CONTRACT_TYPES = (
    PeopleSoftOption("P03", "Probation"),
    PeopleSoftOption("P06", "PKWT 6 Bulan"),
    PeopleSoftOption("P12", "PKWT 12 Bulan"),
)


def _key(value: str) -> str:
    return re.sub(r"[^A-Z0-9]+", " ", str(value).upper()).strip()


_BY_DESCRIPTION = {_key(item.description): item for item in PROVINCE_STATES}
_BY_CODE = {item.code: item for item in PROVINCE_STATES}
_ALIASES = {
    "NANGGROE ACEH DARUSSALAM": "Aceh",
    "BANGKA BELITUNG": "Kepulauan Bangka Belitung",
    "KEP BANGKA BELITUNG": "Kepulauan Bangka Belitung",
    "KEP RIAU": "Kepulauan Riau",
    "JAKARTA": "DKI Jakarta",
    "DAERAH KHUSUS IBUKOTA JAKARTA": "DKI Jakarta",
    "PAPUA": "Irian Jaya",
    "DAERAH ISTIMEWA YOGYAKARTA": "DI Yogyakarta",
    "YOGYAKARTA": "DI Yogyakarta",
    "DIY": "DI Yogyakarta",
    "D I YOGYAKARTA": "DI Yogyakarta",
    "TIMOR LESTE": "Timor Timur",
}

_RELIGION_BY_DESCRIPTION = {_key(item.description): item for item in RELIGIONS}
_RELIGION_BY_CODE = {item.code: item for item in RELIGIONS}
_RELIGION_ALIASES = {
    "BUDDHA": "Buddhist",
    "BUDDHISM": "Buddhist",
    "KRISTEN": "Christian",
    "KRISTEN PROTESTAN": "Christian",
    "PROTESTAN": "Christian",
    "KATOLIK": "Catholic",
    "KONG HU CU": "Konghucu",
    "ISLAM": "Moslem",
    "MUSLIM": "Moslem",
}

_CONTRACT_BY_DESCRIPTION = {_key(item.description): item for item in CONTRACT_TYPES}
_CONTRACT_BY_CODE = {item.code: item for item in CONTRACT_TYPES}
_CONTRACT_ALIASES = {
    "P03 PROBATION": "Probation",
    "P06 PKWT 6 BULAN": "PKWT 6 Bulan",
    "P12 PKWT 12 BULAN": "PKWT 12 Bulan",
    "PKWT 6 MONTHS": "PKWT 6 Bulan",
    "PKWT 12 MONTHS": "PKWT 12 Bulan",
}


def resolve_province_state(value: str) -> ProvinceState | None:
    """Resolve an employee-entered description to a PeopleSoft state value."""

    normalized = _key(value)
    if not normalized:
        return None
    if normalized.startswith("PROVINSI "):
        normalized = normalized.removeprefix("PROVINSI ").strip()
    if normalized in _BY_CODE:
        return _BY_CODE[normalized]
    alias = _ALIASES.get(normalized)
    if alias:
        normalized = _key(alias)
    return _BY_DESCRIPTION.get(normalized)


def _resolve_option(
    value: str,
    by_code: dict[str, PeopleSoftOption],
    by_description: dict[str, PeopleSoftOption],
    aliases: dict[str, str],
) -> PeopleSoftOption | None:
    normalized = _key(value)
    if not normalized:
        return None
    if normalized in by_code:
        return by_code[normalized]
    alias = aliases.get(normalized)
    if alias:
        normalized = _key(alias)
    return by_description.get(normalized)


def resolve_religion(value: str) -> PeopleSoftOption | None:
    """Resolve an employee-entered religion description to a PeopleSoft code."""

    return _resolve_option(
        value,
        _RELIGION_BY_CODE,
        _RELIGION_BY_DESCRIPTION,
        _RELIGION_ALIASES,
    )


def resolve_contract_type(value: str) -> PeopleSoftOption | None:
    """Resolve an employee-entered contract description to a PeopleSoft code."""

    return _resolve_option(
        value,
        _CONTRACT_BY_CODE,
        _CONTRACT_BY_DESCRIPTION,
        _CONTRACT_ALIASES,
    )
