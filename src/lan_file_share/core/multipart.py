"""Incremental multipart/form-data parser.

Fed chunk by chunk, it streams each file part to a sink as it arrives, so
memory use stays constant no matter how large the upload is.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from email.parser import Parser
from email.utils import collapse_rfc2231_value
from enum import Enum, auto
from typing import Protocol

_MAX_HEADER_BYTES = 16 * 1024
_MAX_PADDING_BYTES = 1024


class MultipartError(ValueError):
    """The request body is not valid multipart data."""


@dataclass(frozen=True, slots=True)
class PartHeaders:
    name: str | None
    filename: str | None
    content_type: str | None


class PartSink(Protocol):
    def write(self, data: bytes) -> None: ...
    def close(self) -> None: ...  # part completed normally
    def abort(self) -> None: ...  # upload failed; discard


class _State(Enum):
    PREAMBLE = auto()
    AFTER_DELIMITER = auto()
    HEADERS = auto()
    BODY = auto()
    DONE = auto()


class MultipartParser:
    """`on_part` is called per part and returns a sink for its body, or None to skip it."""

    def __init__(self, boundary: str | bytes, on_part: Callable[[PartHeaders], PartSink | None]):
        if isinstance(boundary, str):
            boundary = boundary.encode("latin-1")
        if not boundary:
            raise MultipartError("Missing multipart boundary")
        # Every delimiter is preceded by CRLF; the buffer starts with a virtual CRLF
        # so the very first delimiter matches the same pattern.
        self._delimiter = b"\r\n--" + boundary
        self._on_part = on_part
        self._buf = bytearray(b"\r\n")
        self._state = _State.PREAMBLE
        self._sink: PartSink | None = None

    def feed(self, data: bytes) -> None:
        if self._state is _State.DONE:
            return
        self._buf += data
        while self._step():
            pass

    def finish(self) -> None:
        """Call once the whole body has been fed. Raises if it ended prematurely."""
        if self._state is not _State.DONE:
            self.abort()
            raise MultipartError("Upload ended unexpectedly")

    def abort(self) -> None:
        if self._sink is not None:
            self._sink.abort()
            self._sink = None
        self._state = _State.DONE

    def _step(self) -> bool:
        """Advance the state machine; True means more progress may be possible."""
        buf, delim = self._buf, self._delimiter

        if self._state is _State.PREAMBLE:
            i = buf.find(delim)
            if i < 0:
                keep = len(delim) - 1
                if len(buf) > keep:
                    del buf[: len(buf) - keep]
                return False
            del buf[: i + len(delim)]
            self._state = _State.AFTER_DELIMITER
            return True

        if self._state is _State.AFTER_DELIMITER:
            if len(buf) < 2:
                return False
            if buf[:2] == b"--":
                buf.clear()
                self._state = _State.DONE
                return False
            eol = buf.find(b"\r\n")  # tolerate transport padding before the line end
            if eol < 0:
                if len(buf) > _MAX_PADDING_BYTES:
                    raise MultipartError("Malformed boundary line")
                return False
            del buf[: eol + 2]
            self._state = _State.HEADERS
            return True

        if self._state is _State.HEADERS:
            end = buf.find(b"\r\n\r\n")
            if end < 0:
                if len(buf) > _MAX_HEADER_BYTES:
                    raise MultipartError("Part headers too large")
                return False
            blob = bytes(buf[:end])
            del buf[: end + 4]
            self._sink = self._on_part(_parse_headers(blob))
            self._state = _State.BODY
            return True

        if self._state is _State.BODY:
            i = buf.find(delim)
            if i >= 0:
                self._write(buf[:i])
                if self._sink is not None:
                    self._sink.close()
                    self._sink = None
                del buf[: i + len(delim)]
                self._state = _State.AFTER_DELIMITER
                return True
            # Hold back a tail that might be the start of a delimiter split across chunks.
            safe = len(buf) - (len(delim) - 1)
            if safe > 0:
                self._write(buf[:safe])
                del buf[:safe]
            return False

        return False

    def _write(self, chunk: bytearray) -> None:
        if self._sink is not None and chunk:
            self._sink.write(bytes(chunk))


def _parse_headers(blob: bytes) -> PartHeaders:
    message = Parser().parsestr(blob.decode("utf-8", errors="replace"), headersonly=True)
    name = message.get_param("name", header="content-disposition")
    if isinstance(name, tuple):
        name = collapse_rfc2231_value(name)
    return PartHeaders(
        name=name or None,
        filename=message.get_filename(),
        content_type=message.get("Content-Type"),
    )
