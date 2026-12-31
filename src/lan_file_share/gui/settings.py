from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSettings

from ..core.config import DEFAULT_PORT


@dataclass(frozen=True, slots=True)
class Preferences:
    folder: str
    port: int = DEFAULT_PORT
    allow_upload: bool = False
    open_firewall: bool = False
    share_folder: bool = False


def default_folder() -> str:
    downloads = Path.home() / "Downloads"
    return str(downloads if downloads.is_dir() else Path.home())


class AppSettings:
    """Persists the user's last choices between launches."""

    def __init__(self) -> None:
        self._store = QSettings("lan-file-share", "lan-file-share")

    def load(self) -> Preferences:
        folder = str(self._store.value("folder", "", type=str))
        if not folder or not Path(folder).is_dir():
            folder = default_folder()
        return Preferences(
            folder=folder,
            port=int(self._store.value("port", DEFAULT_PORT, type=int)),
            allow_upload=bool(self._store.value("allow_upload", False, type=bool)),
            open_firewall=bool(self._store.value("open_firewall", False, type=bool)),
            share_folder=bool(self._store.value("share_folder", False, type=bool)),
        )

    def save(self, prefs: Preferences) -> None:
        self._store.setValue("folder", prefs.folder)
        self._store.setValue("port", prefs.port)
        self._store.setValue("allow_upload", prefs.allow_upload)
        self._store.setValue("open_firewall", prefs.open_firewall)
        self._store.setValue("share_folder", prefs.share_folder)
