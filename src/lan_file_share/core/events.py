"""Domain events published by the server, plus a tiny thread-safe bus.

The server never talks to a UI or prints anything; front ends (CLI, GUI)
subscribe to the bus and decide how to present events.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .config import ShareConfig

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ServerStarted:
    config: ShareConfig


@dataclass(frozen=True, slots=True)
class ServerStopped:
    pass


@dataclass(frozen=True, slots=True)
class RequestServed:
    client: str
    method: str
    path: str
    status: int


@dataclass(frozen=True, slots=True)
class FileReceived:
    client: str
    path: Path
    size: int


@dataclass(frozen=True, slots=True)
class UploadRejected:
    client: str
    reason: str


@dataclass(frozen=True, slots=True)
class FirewallStatus:
    kind: Literal["opened", "closed", "skipped", "failed"]
    port: int
    detail: str = ""


@dataclass(frozen=True, slots=True)
class TunnelStatus:
    kind: Literal["starting", "started", "stopped", "failed"]
    url: str = ""  # public base URL, set when kind == "started"
    detail: str = ""


@dataclass(frozen=True, slots=True)
class DeviceConnected:
    """A device logged in. If one-time QR codes are on, its code is used up and a new one is available."""

    client: str


@dataclass(frozen=True, slots=True)
class LoginFailed:
    client: str
    reason: str


@dataclass(frozen=True, slots=True)
class PasswordChanged:
    """The password changed: every device was logged out and any one-time QR code is new.
    `protected` is False if the password was removed."""

    protected: bool = True


@dataclass(frozen=True, slots=True)
class UserJoined:
    """Someone picked a name in the messenger, or signed in to theirs on another device."""

    client: str
    name: str


Event = (
    ServerStarted
    | ServerStopped
    | RequestServed
    | FileReceived
    | UploadRejected
    | FirewallStatus
    | TunnelStatus
    | DeviceConnected
    | LoginFailed
    | PasswordChanged
    | UserJoined
)


class EventBus:
    """Synchronous publish/subscribe. Subscribers run on the publisher's thread."""

    def __init__(self) -> None:
        self._subscribers: list[Callable[[Event], None]] = []
        self._lock = threading.Lock()

    def subscribe(self, callback: Callable[[Event], None]) -> Callable[[], None]:
        """Register a callback; returns a function that unsubscribes it."""
        with self._lock:
            self._subscribers.append(callback)

        def unsubscribe() -> None:
            with self._lock:
                if callback in self._subscribers:
                    self._subscribers.remove(callback)

        return unsubscribe

    def publish(self, event: Event) -> None:
        with self._lock:
            subscribers = list(self._subscribers)
        for callback in subscribers:
            try:
                callback(event)
            except Exception:  # a broken subscriber must never break the server
                log.exception("Event subscriber failed for %r", event)
