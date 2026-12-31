from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .errors import ConfigError

DEFAULT_PORT = 8000
MIN_PASSWORD_LENGTH = 4
# The messenger's password is reusable and may face the internet, so it has to be stronger.
MIN_CHAT_PASSWORD_LENGTH = 8
DEFAULT_CHAT_MAX_UPLOAD = 2 * 1024**3


def default_chat_dir() -> Path:
    """Per-user folder where the messenger keeps its messages, files and certificate."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "lan-share"


def running_as_root() -> bool:
    return hasattr(os, "geteuid") and os.geteuid() == 0


def validate_password(password: str, minimum: int = MIN_PASSWORD_LENGTH) -> str:
    """Return the password if acceptable, else raise ConfigError."""
    if len(password) < minimum:
        raise ConfigError(f"The password must be at least {minimum} characters")
    return password


@dataclass(frozen=True, slots=True)
class ShareConfig:
    """Immutable, validated description of one sharing session."""

    root: Path | None = None  # folder to share; None (messenger only) exposes no folder at all
    port: int = DEFAULT_PORT
    allow_upload: bool = False
    open_firewall: bool = False  # open the port while sharing, close it afterwards
    host: str = "0.0.0.0"
    max_upload_bytes: int | None = None
    # None means no password protection. Never shown in repr/logs and never persisted.
    password: str | None = field(default=None, repr=False)
    # True: phones also need the one-time QR/invite link. False: the password alone unlocks the share.
    require_invite: bool = True
    # Where the messenger keeps its data. None turns the messenger off (plain folder sharing).
    # With the messenger on, everything is served over HTTPS.
    chat_dir: Path | None = None

    def __post_init__(self) -> None:
        if self.password is not None:
            validate_password(self.password, self.min_password_length)
        if self.chat_dir is not None:
            object.__setattr__(self, "chat_dir", Path(self.chat_dir).expanduser().resolve())
        if self.root is not None:
            object.__setattr__(self, "root", Path(self.root).expanduser().resolve())
            if not self.root.is_dir():
                raise ConfigError(f"Not a directory: {self.root}")
            if self.root == Path(self.root.anchor):
                raise ConfigError("Sharing the whole disk is not allowed; choose a folder")
        elif self.chat_dir is None:
            raise ConfigError("Choose a folder to share")
        if not 0 <= self.port <= 65535:
            raise ConfigError(f"Port out of range: {self.port}")
        if self.max_upload_bytes is not None and self.max_upload_bytes <= 0:
            raise ConfigError("Maximum upload size must be positive")

    @property
    def messenger(self) -> bool:
        return self.chat_dir is not None

    @property
    def min_password_length(self) -> int:
        return MIN_CHAT_PASSWORD_LENGTH if self.messenger else MIN_PASSWORD_LENGTH
