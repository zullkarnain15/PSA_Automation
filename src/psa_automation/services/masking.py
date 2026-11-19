from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

SENSITIVE_KEYS = {"nik", "no_kk", "no_ktp", "nomor_registrasi_bpjs", "bpjs_number"}


def mask_identifier(value: Any, visible_start: int = 6, visible_end: int = 4) -> str:
    text = "" if value is None else str(value)
    if not text:
        return ""
    if len(text) <= visible_start + visible_end:
        if len(text) <= 4:
            return "*" * len(text)
        return f"{text[:2]}{'*' * (len(text) - 4)}{text[-2:]}"
    return f"{text[:visible_start]}{'*' * (len(text) - visible_start - visible_end)}{text[-visible_end:]}"


def sanitize_for_log(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            key: mask_identifier(item) if key.lower() in SENSITIVE_KEYS else sanitize_for_log(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitize_for_log(item) for item in value]
    return value


def redact_message(message: str) -> str:
    return re.sub(r"(?<!\d)\d{11,16}(?!\d)", lambda match: mask_identifier(match.group()), message)

