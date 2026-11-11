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
        case DeviceConnected(client=client):
            return "info", f"{client} connected. That QR code is used up; a new one is ready."
        case LoginFailed(client=client, reason=reason):
            return "error", f"{client}  login failed: {reason}"
        case PasswordChanged():
            return "info", "Password changed. All devices were logged out; scan the new QR code."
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
