"""Turns core events into activity-log lines. Pure functions, no Qt."""

from __future__ import annotations

from ..core import (
    Event,
    FileReceived,
    RequestServed,
    ServerStarted,
    ServerStopped,
    UploadRejected,
)
from ..core.units import human_size

ActivityEntry = tuple[str, str]  # (kind, text); kind is info | request | received | error


def describe(event: Event) -> ActivityEntry | None:
    """Return the log line for an event, or None if it isn't worth showing."""
    match event:
        case ServerStarted(config=config):
            mode = "download + upload" if config.allow_upload else "download only"
            return "info", f"Sharing {config.root} ({mode})"
        case ServerStopped():
            return "info", "Sharing stopped"
        case RequestServed(path=path) if path.split("?", 1)[0].endswith("/favicon.ico"):
            return None
        case RequestServed(client=client, method=method, path=path, status=status):
            return "request", f"{client}  {method} {path} → {status}"
        case FileReceived(path=path, size=size):
            return "received", f"File received: {path.name} ({human_size(size)})"
        case UploadRejected(client=client, reason=reason):
            return "error", f"{client}  upload rejected: {reason}"
    return None
