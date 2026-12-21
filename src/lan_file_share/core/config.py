from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .errors import ConfigError

DEFAULT_PORT = 8000
MIN_PASSWORD_LENGTH = 4


def validate_password(password: str) -> str:
    """Return the password if acceptable, else raise ConfigError."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ConfigError(f"The password must be at least {MIN_PASSWORD_LENGTH} characters")
    return password


@dataclass(frozen=True, slots=True)
class ShareConfig:
    """Immutable, validated description of one sharing session."""

    root: Path
    port: int = DEFAULT_PORT
    allow_upload: bool = False
    open_firewall: bool = False  # open the port while sharing, close it afterwards
    host: str = "0.0.0.0"
    max_upload_bytes: int | None = None
    # None means no password protection. Never shown in repr/logs and never persisted.
    password: str | None = field(default=None, repr=False)
    # True: phones also need the one-time QR/invite link. False: the password alone unlocks the share.
    require_invite: bool = True

    def __post_init__(self) -> None:
        if self.password is not None:
            validate_password(self.password)
        object.__setattr__(self, "root", Path(self.root).expanduser().resolve())
        if not self.root.is_dir():
            raise ConfigError(f"Not a directory: {self.root}")
        if not 0 <= self.port <= 65535:
            raise ConfigError(f"Port out of range: {self.port}")
        if self.max_upload_bytes is not None and self.max_upload_bytes <= 0:
            raise ConfigError("Maximum upload size must be positive")
