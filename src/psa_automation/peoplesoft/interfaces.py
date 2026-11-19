from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class PeopleSoftSession(ABC):
    @abstractmethod
    def open(self) -> None: ...

    @abstractmethod
    def close(self) -> None: ...


class PeopleSoftNavigator(ABC):
    @abstractmethod
    def navigate(self, destination: str) -> None: ...


class BPJSKesehatanService(ABC):
    @abstractmethod
    def process_record(self, record: dict[str, Any]) -> dict[str, Any]: ...


class BPJSDataIDNService(ABC):
    @abstractmethod
    def process_record(self, record: dict[str, Any]) -> dict[str, Any]: ...


class SaveVerificationService(ABC):
    @abstractmethod
    def verify(self, expected: dict[str, Any]) -> dict[str, Any]: ...

