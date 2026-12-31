"""Messenger rules: who can join, see, post and invite. Every access check lives here."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import threading
import time
import unicodedata
from collections import deque
from collections.abc import Callable
from http import HTTPStatus
from pathlib import Path

from .hub import Connection, Hub
from .store import ChatStore

MAX_NAME = 32
MAX_TEXT = 4000
MAX_USERS = 500
PAGE_SIZE = 50
# Per person: at most this many changes (messages, groups, ...) per window.
RATE_LIMIT = 40
RATE_WINDOW_SECONDS = 10.0

_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no look-alikes such as O/0 and I/1/L
_CODE_LENGTH = 12


class ChatError(Exception):
    """A request the messenger refuses. The message is shown to the user as-is."""

    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def clean_name(raw: object, what: str = "name") -> str:
    """Collapse whitespace and drop invisible characters that could be used to imitate someone."""
    if not isinstance(raw, str):
        raise ChatError(HTTPStatus.BAD_REQUEST, f"Enter a {what}")
    text = " ".join(unicodedata.normalize("NFKC", raw[:1000]).split())
    text = "".join(c for c in text if not unicodedata.category(c).startswith("C")).strip()
    if not text:
        raise ChatError(HTTPStatus.BAD_REQUEST, f"Enter a {what}")
    if len(text) > MAX_NAME:
        raise ChatError(HTTPStatus.BAD_REQUEST, f"The {what} can have at most {MAX_NAME} characters")
    return text


class ChatService:
    def __init__(self, directory: Path, clock: Callable[[], float] = time.monotonic) -> None:
        """Raises OSError or sqlite3.Error if the data folder can't be used."""
        directory.mkdir(parents=True, exist_ok=True)
        directory.chmod(0o700)  # other accounts on this PC must not read the chats
        self.files = directory / "files"
        self.files.mkdir(exist_ok=True)
        self.files.chmod(0o700)
        self._store = ChatStore(directory / "chat.db")
        self._hub = Hub()
        self._clock = clock
        self._rate_lock = threading.Lock()
        self._recent: dict[int, deque[float]] = {}

    def close(self) -> None:
        self._hub.close()
        self._store.close()

    # ---- people ----
    def join(self, raw_name: object, code: object = None) -> tuple[int, str, str]:
        """Take a free name, or sign in to an existing one with its code.
        Returns (user id, name, device token)."""
        name = clean_name(raw_name)
        key = name.casefold()
        token = secrets.token_urlsafe(32)
        existing = self._store.user_by_name(key)
        if existing is None:
            if len(self._store.users()) >= MAX_USERS:
                raise ChatError(HTTPStatus.FORBIDDEN, "This messenger is full")
            new_code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))
            try:
                user_id = self._store.create_user(name, key, new_code, _hash_token(token))
            except sqlite3.IntegrityError:
                raise ChatError(HTTPStatus.CONFLICT, "That name is taken") from None
            self._hub.broadcast({"type": "changed"})
            return user_id, name, token

        given = "".join(c for c in code.upper() if c.isalnum()) if isinstance(code, str) else ""
        if not given:
            raise ChatError(HTTPStatus.CONFLICT, "That name is taken. If it is yours, enter your sign-in code.")
        if not secrets.compare_digest(given.encode(), existing["code"].encode()):
            raise ChatError(HTTPStatus.FORBIDDEN, "Wrong sign-in code")
        self._store.add_device(existing["id"], _hash_token(token))
        return existing["id"], existing["name"], token

    def user_id_for(self, token: str | None) -> int | None:
        row = self._store.user_by_token(_hash_token(token)) if token else None
        return row["id"] if row else None

    def throttle(self, user_id: int) -> None:
        now = self._clock()
        with self._rate_lock:
            recent = self._recent.setdefault(user_id, deque())
            while recent and recent[0] <= now - RATE_WINDOW_SECONDS:
                recent.popleft()
            if len(recent) >= RATE_LIMIT:
                raise ChatError(HTTPStatus.TOO_MANY_REQUESTS, "Slow down a little and try again")
            recent.append(now)

    # ---- state ----
    def state(self, token: str) -> dict:
        me = self._store.user_by_token(_hash_token(token))
        if me is None:
            raise ChatError(HTTPStatus.FORBIDDEN, "Join first")
        online = set(self._hub.online())
        users = self._store.users()
        names = {u["id"]: u["name"] for u in users}
        chats = []
        for row in self._store.chats_of(me["id"]):
            members = sorted(self._store.members(row["id"]))
            name = row["name"]
            if row["kind"] == "direct":
                name = next((names[m] for m in members if m != me["id"]), me["name"])
            last = self._store.message(row["last_id"]) if row["last_id"] else None
            chats.append(
                {
                    "id": row["id"],
                    "kind": row["kind"],
                    "name": name,
                    "members": members,
                    "unread": row["unread"],
                    "last": self._message(last) if last else None,
                }
            )
        code = me["code"]
        return {
            "me": {
                "id": me["id"],
                "name": me["name"],
                "code": "-".join(code[i : i + 4] for i in range(0, len(code), 4)),
            },
            "users": [{"id": u["id"], "name": u["name"], "online": u["id"] in online} for u in users],
            "chats": chats,
        }

    # ---- chats ----
    def require_member(self, user_id: int, chat_id: int) -> set[int]:
        """The members of the chat. Same answer for a missing chat and somebody else's."""
        members = self._store.members(chat_id)
        if user_id not in members:
            raise ChatError(HTTPStatus.NOT_FOUND, "Chat not found")
        return members

    def _known_users(self, raw: object) -> set[int]:
        if not isinstance(raw, list) or len(raw) > MAX_USERS or any(type(x) is not int for x in raw):
            raise ChatError(HTTPStatus.BAD_REQUEST, "Choose who to add")
        wanted = set(raw)
        if not wanted <= {u["id"] for u in self._store.users()}:
            raise ChatError(HTTPStatus.BAD_REQUEST, "Unknown person")
        return wanted

    def open_direct(self, user_id: int, other: object) -> int:
        (other_id,) = self._known_users([other])
        if other_id == user_id:
            raise ChatError(HTTPStatus.BAD_REQUEST, "Choose someone else")
        key = f"direct:{min(user_id, other_id)}:{max(user_id, other_id)}"
        return self._store.create_chat("direct", "", {user_id, other_id}, key)

    def create_group(self, user_id: int, name: object, member_ids: object) -> int:
        group_name = clean_name(name, "group name")
        members = self._known_users(member_ids) | {user_id}
        if len(members) < 2:
            raise ChatError(HTTPStatus.BAD_REQUEST, "Choose at least one other person")
        chat_id = self._store.create_chat("group", group_name, members)
        self._hub.send(members, {"type": "changed"})
        return chat_id

    def _require_group(self, user_id: int, chat_id: int) -> set[int]:
        members = self.require_member(user_id, chat_id)
        chat = self._store.chat(chat_id)
        if chat is None or chat["kind"] != "group":
            raise ChatError(HTTPStatus.BAD_REQUEST, "Only groups can be changed")
        return members

    def add_to_group(self, user_id: int, chat_id: int, member_ids: object) -> None:
        members = self._require_group(user_id, chat_id)
        added = self._known_users(member_ids)
        self._store.add_members(chat_id, added)
        self._hub.send(members | added, {"type": "changed"})

    def leave_group(self, user_id: int, chat_id: int) -> None:
        members = self._require_group(user_id, chat_id)
        self._store.remove_member(chat_id, user_id)
        self._hub.send(members, {"type": "changed"})

    # ---- messages ----
    @staticmethod
    def _message(row: sqlite3.Row) -> dict:
        message = {
            "id": row["id"],
            "chat": row["chat_id"],
            "sender": row["sender_id"],
            "text": row["text"],
            "time": row["created"],
        }
        if row["file_name"] is not None:
            message["file"] = {"name": row["file_name"], "size": row["file_size"]}
        return message

    def history(self, user_id: int, chat_id: int, before: int | None = None) -> list[dict]:
        self.require_member(user_id, chat_id)
        return [self._message(row) for row in self._store.messages(chat_id, before, PAGE_SIZE)]

    def send_text(self, user_id: int, chat_id: int, text: object) -> dict:
        members = self.require_member(user_id, chat_id)
        if not isinstance(text, str) or not text.strip():
            raise ChatError(HTTPStatus.BAD_REQUEST, "The message is empty")
        if len(text) > MAX_TEXT:
            raise ChatError(HTTPStatus.BAD_REQUEST, f"A message can have at most {MAX_TEXT} characters")
        # A lone surrogate is valid JSON but can't be stored as UTF-8.
        text = text.strip().encode("utf-8", "replace").decode("utf-8")
        return self._deliver(members, self._store.add_message(chat_id, user_id, text))

    def send_file(self, user_id: int, chat_id: int, name: str, stored: str, size: int) -> dict:
        members = self.require_member(user_id, chat_id)
        row = self._store.add_message(chat_id, user_id, file_name=name, file_stored=stored, file_size=size)
        return self._deliver(members, row)

    def _deliver(self, members: set[int], row: sqlite3.Row) -> dict:
        message = self._message(row)
        self._hub.send(members, {"type": "message", "message": message})
        return message

    def mark_read(self, user_id: int, chat_id: int, message_id: object) -> None:
        self.require_member(user_id, chat_id)
        if type(message_id) is not int or not 0 <= message_id < 2**63:
            raise ChatError(HTTPStatus.BAD_REQUEST, "Invalid message")
        self._store.mark_read(chat_id, user_id, message_id)
        self._hub.send([user_id], {"type": "read", "chat": chat_id})

    def file_for(self, user_id: int, message_id: int) -> tuple[Path, str]:
        """Path on disk and original name of an attachment the user is allowed to download."""
        row = self._store.message(message_id)
        if row is None or row["file_stored"] is None or user_id not in self._store.members(row["chat_id"]):
            raise ChatError(HTTPStatus.NOT_FOUND, "File not found")
        return self.files / row["file_stored"], row["file_name"]

    # ---- live updates ----
    def connect(self, user_id: int) -> Connection:
        connection, came_online = self._hub.connect(user_id)
        if came_online:
            self._broadcast_presence()
        return connection

    def disconnect(self, connection: Connection) -> None:
        if self._hub.disconnect(connection):
            self._broadcast_presence()

    def _broadcast_presence(self) -> None:
        self._hub.broadcast({"type": "presence", "online": self._hub.online()})
