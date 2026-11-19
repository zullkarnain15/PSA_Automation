from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class AutomationError(Exception):
    error_code: str
    user_message: str
    technical_message: str = ""
    retryable: bool = False
    context: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        return self.user_message


EDGE_UNAVAILABLE = lambda detail="": AutomationError(
    "EDGE_UNAVAILABLE",
    "Microsoft Edge tidak ditemukan. Instal atau perbaiki Microsoft Edge sebelum menjalankan batch.",
    detail,
    False,
)

