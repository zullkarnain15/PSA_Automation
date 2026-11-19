from __future__ import annotations

from abc import ABC, abstractmethod


class CredentialService(ABC):
    @abstractmethod
    def get_username(self) -> str | None: ...

    @abstractmethod
    def get_password(self) -> str | None: ...

    @abstractmethod
    def clear(self) -> None: ...


class SessionCredentialService(CredentialService):
    """Memory-only development provider. Values disappear when the app closes."""

    def __init__(self) -> None:
        self._username: str | None = None
        self._password: str | None = None

    def set(self, username: str, password: str) -> None:
        self._username, self._password = username, password

    def get_username(self) -> str | None:
        return self._username

    def get_password(self) -> str | None:
        return self._password

    def clear(self) -> None:
        self._username = self._password = None


class KeyringCredentialService(CredentialService):
    """Windows Credential Manager-backed provider through the keyring package."""

    def __init__(self, service_name: str = "PSA_AUTOMATION_PEOPLESOFT", username: str | None = None) -> None:
        self.service_name = service_name
        self._username = username

    def set(self, username: str, password: str) -> None:
        import keyring
        keyring.set_password(self.service_name, username, password)
        self._username = username

    def get_username(self) -> str | None:
        return self._username

    def get_password(self) -> str | None:
        if not self._username:
            return None
        import keyring
        return keyring.get_password(self.service_name, self._username)

    def clear(self) -> None:
        if self._username:
            import keyring
            try:
                keyring.delete_password(self.service_name, self._username)
            except keyring.errors.PasswordDeleteError:
                pass
        self._username = None

