"""Live connections: fans events out to every open browser tab of the people concerned."""

from __future__ import annotations

import queue
import threading
from collections.abc import Iterable

_MAX_QUEUED = 500
MAX_CONNECTIONS_PER_USER = 10


class Connection:
    def __init__(self, user_id: int) -> None:
        self.user_id = user_id
        self.closed = threading.Event()
        self._queue: queue.Queue[dict | None] = queue.Queue(_MAX_QUEUED)

    def put(self, event: dict) -> None:
        try:
            self._queue.put_nowait(event)
        except queue.Full:
            self.close()  # hopelessly behind; the browser reconnects and reloads its state

    def get(self, timeout: float) -> dict | None:
        """The next event, or None if there was none within `timeout` (or the connection closed)."""
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self) -> None:
        self.closed.set()
        try:
            self._queue.put_nowait(None)  # wake a waiting reader
        except queue.Full:
            pass  # the reader has plenty to wake up for


class Hub:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._connections: dict[int, list[Connection]] = {}
        self._closed = False

    def connect(self, user_id: int) -> tuple[Connection, bool]:
        """Returns the connection and whether the user just came online."""
        connection = Connection(user_id)
        with self._lock:
            if self._closed:
                connection.close()
                return connection, False
            mine = self._connections.setdefault(user_id, [])
            mine.append(connection)
            if len(mine) > MAX_CONNECTIONS_PER_USER:
                mine.pop(0).close()
            return connection, len(mine) == 1

    def disconnect(self, connection: Connection) -> bool:
        """Returns whether the user just went offline."""
        with self._lock:
            mine = self._connections.get(connection.user_id, [])
            if connection not in mine:
                return False
            mine.remove(connection)
            if mine:
                return False
            del self._connections[connection.user_id]
            return True

    def online(self) -> list[int]:
        with self._lock:
            return sorted(self._connections)

    def send(self, user_ids: Iterable[int], event: dict) -> None:
        with self._lock:
            targets = [c for uid in user_ids for c in self._connections.get(uid, ())]
        for connection in targets:
            connection.put(event)

    def broadcast(self, event: dict) -> None:
        self.send(self.online(), event)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            connections = [c for mine in self._connections.values() for c in mine]
            self._connections.clear()
        for connection in connections:
            connection.close()
