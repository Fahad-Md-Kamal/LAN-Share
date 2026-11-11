from __future__ import annotations

import secrets
import threading


class AccessGate:
    """Optional shared-secret check. When active, every request must carry the token,
    either as `?token=...` (the QR link) or as the cookie set after the first visit."""

    COOKIE = "lanshare_token"
    QUERY = "token"

    def __init__(self) -> None:
        self._token: str | None = None
        self._lock = threading.Lock()

    @property
    def token(self) -> str | None:
        return self._token

    @property
    def active(self) -> bool:
        return self._token is not None

    def require(self) -> str:
        """Start requiring a fresh random token and return it."""
        with self._lock:
            self._token = secrets.token_urlsafe(16)
            return self._token

    def clear(self) -> None:
        with self._lock:
            self._token = None

    def matches(self, candidate: str | None) -> bool:
        token = self._token
        if token is None or candidate is None:
            return False
        return secrets.compare_digest(candidate.encode(), token.encode())
