"""Access control: a password, single-use invite codes (the QR code) and login sessions.

A phone needs two things to get in: a valid invite (it scanned the QR code) and the password.
Logging in consumes the invite and hands the phone a session cookie; the gate then issues a
fresh invite for the next device. Changing the password logs every device out.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections.abc import Callable
from typing import Literal

LoginResult = Literal["ok", "bad_invite", "bad_password", "locked"]

_ITERATIONS = 200_000
MAX_FAILURES = 5
LOCKOUT_SECONDS = 60.0
MAX_LOCKOUT_SECONDS = 3600.0  # each further lockout doubles, up to this


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)


class AccessGate:
    COOKIE = "lanshare_session"
    QUERY = "invite"

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._salt = b""
        self._digest: bytes | None = None  # only a hash of the password is ever kept
        self._invite: str | None = None
        self._require_invite = True
        self._sessions: set[str] = set()
        self._failures: dict[str, tuple[int, float]] = {}  # client -> (count, locked_until)
        self._lockouts: dict[str, int] = {}  # client -> how often it was locked out

    # ---- state ----
    @property
    def active(self) -> bool:
        return self._digest is not None

    @property
    def invite(self) -> str | None:
        return self._invite

    @property
    def requires_invite(self) -> bool:
        return self._require_invite

    def set_password(self, password: str, require_invite: bool = True) -> None:
        """Start requiring this password. Logs out every device and issues a fresh invite.
        With require_invite=False the password alone is enough (no QR code / invite link)."""
        salt = secrets.token_bytes(16)
        digest = _hash(password, salt)
        with self._lock:
            self._salt, self._digest = salt, digest
            self._require_invite = require_invite
            self._sessions.clear()
            self._failures.clear()
            self._lockouts.clear()
            self._invite = secrets.token_urlsafe(16) if require_invite else None

    def clear(self) -> None:
        with self._lock:
            self._digest = self._invite = None
            self._salt = b""
            self._sessions.clear()
            self._failures.clear()
            self._lockouts.clear()

    # ---- checks ----
    def invite_valid(self, candidate: str | None) -> bool:
        invite = self._invite
        if invite is None or not candidate:
            return False
        return secrets.compare_digest(candidate.encode(), invite.encode())

    def session_valid(self, candidate: str | None) -> bool:
        if not candidate:
            return False
        with self._lock:
            return any(secrets.compare_digest(candidate.encode(), s.encode()) for s in self._sessions)

    def lockout_remaining(self, client: str) -> int:
        """Whole seconds until this client may try again (0 if it may try now)."""
        with self._lock:
            _, until = self._failures.get(client, (0, 0.0))
        return max(0, int(until - self._clock() + 0.999))

    def login(self, client: str, invite: str | None, password: str) -> tuple[str | None, LoginResult]:
        """Check invite and password together. On success the invite is consumed, a new one is
        issued, and a session token is returned."""
        digest_attempt = _hash(password, self._salt)  # computed outside the lock; it is slow
        with self._lock:
            now = self._clock()
            count, until = self._failures.get(client, (0, 0.0))
            if until > now:
                return None, "locked"

            if not self._require_invite:
                invite_ok = True
            else:
                invite_ok = self._invite is not None and bool(invite) and secrets.compare_digest(
                    (invite or "").encode(), self._invite.encode()
                )
            password_ok = self._digest is not None and secrets.compare_digest(digest_attempt, self._digest)
            if not (invite_ok and password_ok):
                count += 1
                locked_until = 0.0
                if count >= MAX_FAILURES:
                    previous = self._lockouts.get(client, 0)
                    self._lockouts[client] = previous + 1
                    locked_until = now + min(LOCKOUT_SECONDS * 2 ** min(previous, 10), MAX_LOCKOUT_SECONDS)
                self._failures[client] = (0 if locked_until else count, locked_until)
                return None, ("bad_invite" if not invite_ok else "bad_password")

            self._failures.pop(client, None)
            self._lockouts.pop(client, None)
            session = secrets.token_urlsafe(24)
            self._sessions.add(session)
            if self._require_invite:
                self._invite = secrets.token_urlsafe(16)  # the used QR code is now dead
            return session, "ok"
