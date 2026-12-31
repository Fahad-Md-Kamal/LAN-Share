"""SQLite persistence for the messenger. Holds no rules: `service.py` decides who may do what."""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS chats (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('everyone', 'group', 'direct')),
    name TEXT NOT NULL DEFAULT '',
    unique_key TEXT UNIQUE,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS members (
    chat_id INTEGER NOT NULL REFERENCES chats(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    last_read INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (chat_id, user_id)
);
CREATE INDEX IF NOT EXISTS members_by_user ON members(user_id);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL REFERENCES chats(id),
    sender_id INTEGER NOT NULL REFERENCES users(id),
    text TEXT NOT NULL DEFAULT '',
    file_name TEXT,
    file_stored TEXT,
    file_size INTEGER,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_by_chat ON messages(chat_id, id);
"""


class ChatStore:
    """One connection shared by all request threads, serialized by a lock."""

    def __init__(self, path: Path) -> None:
        # Create the file ourselves so it is private from the first byte.
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)
            self._db.execute(
                "INSERT OR IGNORE INTO chats (kind, name, unique_key, created) VALUES ('everyone', 'Everyone', 'everyone', ?)",
                (time.time(),),
            )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _all(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _one(self, sql: str, args: tuple = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute(sql, args).fetchone()

    # ---- users ----
    def create_user(self, name: str, name_key: str, code: str, token_hash: str) -> int:
        """Raises sqlite3.IntegrityError if the name is taken. The user joins the Everyone chat."""
        with self._lock, self._db:
            user_id = self._db.execute(
                "INSERT INTO users (name, name_key, code, created) VALUES (?, ?, ?, ?)",
                (name, name_key, code, time.time()),
            ).lastrowid
            self._db.execute("INSERT INTO devices VALUES (?, ?)", (token_hash, user_id))
            # Earlier messages are visible but don't count as unread.
            self._db.execute(
                "INSERT INTO members SELECT id, ?, (SELECT COALESCE(MAX(id), 0) FROM messages) "
                "FROM chats WHERE kind = 'everyone'",
                (user_id,),
            )
            return user_id

    def add_device(self, user_id: int, token_hash: str) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO devices VALUES (?, ?)", (token_hash, user_id))

    def user_by_token(self, token_hash: str) -> sqlite3.Row | None:
        return self._one(
            "SELECT u.* FROM users u JOIN devices d ON d.user_id = u.id WHERE d.token_hash = ?", (token_hash,)
        )

    def user_by_name(self, name_key: str) -> sqlite3.Row | None:
        return self._one("SELECT * FROM users WHERE name_key = ?", (name_key,))

    def users(self) -> list[sqlite3.Row]:
        return self._all("SELECT id, name FROM users ORDER BY name_key")

    # ---- chats ----
    def create_chat(self, kind: str, name: str, member_ids: set[int], unique_key: str | None = None) -> int:
        with self._lock, self._db:
            if unique_key is not None:
                existing = self._db.execute("SELECT id FROM chats WHERE unique_key = ?", (unique_key,)).fetchone()
                if existing:
                    return existing["id"]
            chat_id = self._db.execute(
                "INSERT INTO chats (kind, name, unique_key, created) VALUES (?, ?, ?, ?)",
                (kind, name, unique_key, time.time()),
            ).lastrowid
            self._db.executemany(
                "INSERT INTO members (chat_id, user_id) VALUES (?, ?)", [(chat_id, uid) for uid in member_ids]
            )
            return chat_id

    def chat(self, chat_id: int) -> sqlite3.Row | None:
        return self._one("SELECT * FROM chats WHERE id = ?", (chat_id,))

    def chats_of(self, user_id: int) -> list[sqlite3.Row]:
        return self._all(
            "SELECT c.*, m.last_read, "
            "(SELECT COUNT(*) FROM messages x WHERE x.chat_id = c.id AND x.id > m.last_read AND x.sender_id != m.user_id) "
            "AS unread, (SELECT MAX(id) FROM messages x WHERE x.chat_id = c.id) AS last_id "
            "FROM chats c JOIN members m ON m.chat_id = c.id WHERE m.user_id = ?",
            (user_id,),
        )

    def members(self, chat_id: int) -> set[int]:
        return {row["user_id"] for row in self._all("SELECT user_id FROM members WHERE chat_id = ?", (chat_id,))}

    def add_members(self, chat_id: int, user_ids: set[int]) -> None:
        with self._lock, self._db:
            self._db.executemany(
                "INSERT OR IGNORE INTO members (chat_id, user_id) VALUES (?, ?)", [(chat_id, uid) for uid in user_ids]
            )

    def remove_member(self, chat_id: int, user_id: int) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM members WHERE chat_id = ? AND user_id = ?", (chat_id, user_id))

    def mark_read(self, chat_id: int, user_id: int, message_id: int) -> None:
        with self._lock, self._db:
            self._db.execute(
                "UPDATE members SET last_read = MAX(last_read, MIN(?, "
                "(SELECT COALESCE(MAX(id), 0) FROM messages WHERE chat_id = ?))) WHERE chat_id = ? AND user_id = ?",
                (message_id, chat_id, chat_id, user_id),
            )

    # ---- messages ----
    def add_message(
        self,
        chat_id: int,
        sender_id: int,
        text: str = "",
        file_name: str | None = None,
        file_stored: str | None = None,
        file_size: int | None = None,
    ) -> sqlite3.Row:
        with self._lock, self._db:
            message_id = self._db.execute(
                "INSERT INTO messages (chat_id, sender_id, text, file_name, file_stored, file_size, created) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (chat_id, sender_id, text, file_name, file_stored, file_size, time.time()),
            ).lastrowid
            return self._db.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()

    def message(self, message_id: int) -> sqlite3.Row | None:
        return self._one("SELECT * FROM messages WHERE id = ?", (message_id,))

    def messages(self, chat_id: int, before: int | None, limit: int) -> list[sqlite3.Row]:
        """The newest `limit` messages older than `before`, oldest first."""
        if before is None:
            rows = self._all("SELECT * FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?", (chat_id, limit))
        else:
            rows = self._all(
                "SELECT * FROM messages WHERE chat_id = ? AND id < ? ORDER BY id DESC LIMIT ?",
                (chat_id, before, limit),
            )
        return rows[::-1]
