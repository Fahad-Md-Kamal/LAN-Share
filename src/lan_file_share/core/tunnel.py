"""Optional internet access through an ngrok tunnel to the local share server."""

from __future__ import annotations

import json
import queue
import shutil
import subprocess
import threading
from collections import deque
from typing import Protocol

from .errors import ShareError

_START_TIMEOUT_SECONDS = 20.0
_AUTH_HINT = " Run `ngrok config add-authtoken <your-token>` once (free token at ngrok.com), then try again."


class TunnelError(ShareError):
    """The tunnel could not be started."""


class Tunnel(Protocol):
    def start(self, port: int, https: bool = False) -> str:
        """Expose `port` publicly and return the public https URL. `https`: the local server uses TLS."""
        ...

    def stop(self) -> None: ...


class NgrokTunnel:
    """Runs the `ngrok` command-line agent and reads the public URL from its JSON log."""

    def __init__(self, binary: str = "ngrok") -> None:
        self._binary = binary
        self._process: subprocess.Popen | None = None

    @staticmethod
    def available() -> bool:
        return shutil.which("ngrok") is not None

    def start(self, port: int, https: bool = False) -> str:
        if self._process is not None:
            raise TunnelError("Tunnel is already running")
        target = f"https://127.0.0.1:{port}" if https else str(port)
        try:
            process = subprocess.Popen(
                [self._binary, "http", target, "--log=stdout", "--log-format=json"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except OSError as e:
            raise TunnelError(f"Could not run ngrok: {e}") from e

        found: queue.Queue[str | None] = queue.Queue()
        recent: deque[str] = deque(maxlen=30)

        def read_output() -> None:
            assert process.stdout is not None
            for line in process.stdout:  # keep draining so ngrok never blocks on a full pipe
                recent.append(line.strip())
                url = _started_tunnel_url(line)
                if url:
                    found.put(url)
            found.put(None)  # ngrok exited

        threading.Thread(target=read_output, name="lan-share-ngrok", daemon=True).start()

        try:
            url = found.get(timeout=_START_TIMEOUT_SECONDS)
        except queue.Empty:
            _terminate(process)
            raise TunnelError("Timed out waiting for ngrok to start") from None
        if url is None:
            _terminate(process)
            raise TunnelError(_explain_failure(recent))

        self._process = process
        return url

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is not None:
            _terminate(process)


def _started_tunnel_url(line: str) -> str | None:
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    url = entry.get("url") if isinstance(entry, dict) else None
    if isinstance(entry, dict) and entry.get("msg") == "started tunnel" and isinstance(url, str):
        return url if url.startswith("https://") else None
    return None


def _explain_failure(recent: deque[str]) -> str:
    errors: list[str] = []
    for line in recent:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("err"):
            errors.append(str(entry["err"]))
    text = (errors[-1] if errors else (recent[-1] if recent else "ngrok exited unexpectedly")).strip()
    if any(marker in text.lower() for marker in ("authtoken", "err_ngrok_4018", "authentication failed")):
        text += _AUTH_HINT
    return text


def _terminate(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
