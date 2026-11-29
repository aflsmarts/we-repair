"""API keys are stored only in the OS keyring (Windows Credential Manager on Windows). Never in files."""
from __future__ import annotations

import logging

from werepair import APP_ID

log = logging.getLogger(__name__)
SERVICE = APP_ID


class SecretStoreUnavailable(Exception):
    pass


def _backend_ok() -> bool:
    try:
        import keyring
        from keyring.backends import fail
        return not isinstance(keyring.get_keyring(), fail.Keyring)
    except Exception:  # noqa: BLE001
        return False


def keyring_available() -> bool:
    return _backend_ok()


def get_secret(name: str) -> str | None:
    if not _backend_ok():
        return None
    import keyring
    try:
        return keyring.get_password(SERVICE, name)
    except Exception as exc:  # noqa: BLE001
        log.warning("keyring read failed: %s", exc)
        return None


def set_secret(name: str, value: str) -> None:
    if not _backend_ok():
        raise SecretStoreUnavailable("No secure system keyring is available, so the key was not saved.")
    import keyring
    keyring.set_password(SERVICE, name, value)


def delete_secret(name: str) -> None:
    if not _backend_ok():
        return
    import keyring
    try:
        keyring.delete_password(SERVICE, name)
    except Exception:  # noqa: BLE001  (PasswordDeleteError when absent)
        pass
