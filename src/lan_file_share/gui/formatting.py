"""Turns core events into activity-log lines. Pure functions, no Qt."""

from __future__ import annotations

from ..core import (
    DeviceConnected,
    Event,
    FileReceived,
    FirewallStatus,
    LoginFailed,
    PasswordChanged,
    RequestServed,
    ServerStarted,
    ServerStopped,
    TunnelStatus,
    UploadRejected,
    UserJoined,
)
from ..core.units import human_size

ActivityEntry = tuple[str, str]  # (kind, text); kind is info | request | received | error


def describe(event: Event) -> ActivityEntry | None:
    """Return the log line for an event, or None if it isn't worth showing."""
    match event:
        case ServerStarted(config=config) if config.messenger:
            access = "" if config.password is not None else " No password: anyone on this WiFi can join."
            if config.root is None:
                return "info", f"Messenger started. No folder of this PC is shared.{access}"
            mode = "download + upload" if config.allow_upload else "download only"
            return "info", f"Messenger started. Also sharing {config.root} ({mode}).{access}"
        case ServerStarted(config=config):
            mode = "download + upload" if config.allow_upload else "download only"
            return "info", f"Sharing {config.root} ({mode})"
        case ServerStopped():
            return "info", "Stopped"
        case RequestServed(path=path) if path.split("?", 1)[0].endswith("/favicon.ico"):
            return None
        case RequestServed(path=path) if path.startswith("/api/"):
            return None  # who chats with whom is nobody else's business
        case RequestServed(client=client, method=method, path=path, status=status):
            return "request", f"{client}  {method} {path} → {status}"
        case FileReceived(path=path, size=size):
            return "received", f"File received: {path.name} ({human_size(size)})"
        case UploadRejected(client=client, reason=reason):
            return "error", f"{client}  upload rejected: {reason}"
        case DeviceConnected(client=client):
            return "info", f"{client} logged in"
        case UserJoined(client=client, name=name):
            return "info", f"{name} joined the chat from {client}"
        case LoginFailed(client=client, reason=reason):
            return "error", f"{client}  login failed: {reason}"
        case PasswordChanged(protected=False):
            return "info", "Password removed. Anyone on this WiFi can join."
        case PasswordChanged():
            return "info", "Password changed. Everyone was logged out."
        case TunnelStatus(kind="starting"):
            return "info", "Internet: starting ngrok…"
        case TunnelStatus(kind="started", url=url):
            return "info", f"Internet: public link is live ({url}). Password required."
        case TunnelStatus(kind="stopped"):
            return "info", "Internet: ngrok stopped. Local sharing continues."
        case TunnelStatus(kind="failed", detail=detail):
            return "error", f"Internet: {detail}"
        case FirewallStatus(kind="opened", port=port):
            return "info", f"Firewall: opened port {port} (closes when you stop)"
        case FirewallStatus(kind="closed", port=port):
            return "info", f"Firewall: closed port {port}"
        case FirewallStatus(kind="skipped", detail=detail):
            return "info", f"Firewall: left unchanged: {detail}"
        case FirewallStatus(kind="failed", detail=detail):
            return "error", f"Firewall: {detail}"
    return None
