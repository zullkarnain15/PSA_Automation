from __future__ import annotations

from typing import Any

from .errors import AutomationError
from .policy import FIELDS, normalize_value


class SaveVerificationService:
    def verify(self, expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
        mismatches = [
            field for field in FIELDS
            if normalize_value(field, actual.get(field)) != normalize_value(field, expected.get(field))
        ]
        if mismatches:
            raise AutomationError(
                "SAVE_VERIFICATION_FAILED",
                "Save selesai tetapi hasil verifikasi tidak sesuai.",
                f"Mismatched fields: {', '.join(mismatches)}",
            )
        return mismatches

