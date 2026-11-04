"""Sharing engine. Pure Python: must never import Qt or any UI toolkit."""

from .config import ShareConfig
from .errors import ConfigError, ServerStartError, ShareError
from .events import (
    Event,
    EventBus,
    FileReceived,
    RequestServed,
    ServerStarted,
    ServerStopped,
    UploadRejected,
)
from .server import ShareServer
from .stats import SessionStats

__all__ = [
    "ConfigError",
    "Event",
    "EventBus",
    "FileReceived",
    "RequestServed",
    "ServerStartError",
    "ServerStarted",
    "ServerStopped",
    "SessionStats",
    "ShareConfig",
    "ShareError",
    "ShareServer",
    "UploadRejected",
]
