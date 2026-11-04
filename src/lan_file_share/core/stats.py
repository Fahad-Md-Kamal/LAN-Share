from __future__ import annotations

from dataclasses import dataclass, field

from .events import Event, FileReceived, RequestServed


@dataclass
class SessionStats:
    """Aggregates events into counters. Not thread-safe: feed it from one thread."""

    clients: set[str] = field(default_factory=set)
    requests: int = 0
    files_received: int = 0
    bytes_received: int = 0

    @property
    def devices(self) -> int:
        return len(self.clients)

    def reset(self) -> None:
        self.clients.clear()
        self.requests = self.files_received = self.bytes_received = 0

    def record(self, event: Event) -> None:
        match event:
            case RequestServed(client=client, path=path):
                if path.split("?", 1)[0].endswith("/favicon.ico"):
                    return  # browsers fetch this automatically; not user activity
                self.clients.add(client)
                self.requests += 1
            case FileReceived(size=size):
                self.files_received += 1
                self.bytes_received += size
