from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .errors import ConfigError

DEFAULT_PORT = 8000


@dataclass(frozen=True, slots=True)
class ShareConfig:
    """Immutable, validated description of one sharing session."""

    root: Path
    port: int = DEFAULT_PORT
    allow_upload: bool = False
    open_firewall: bool = False  # open the port while sharing, close it afterwards
    host: str = "0.0.0.0"
    max_upload_bytes: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", Path(self.root).expanduser().resolve())
        if not self.root.is_dir():
            raise ConfigError(f"Not a directory: {self.root}")
        if not 0 <= self.port <= 65535:
            raise ConfigError(f"Port out of range: {self.port}")
        if self.max_upload_bytes is not None and self.max_upload_bytes <= 0:
            raise ConfigError("Maximum upload size must be positive")
