"""Optionally open the share port in the host firewall while sharing, and close it afterwards."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Literal, Protocol

from .errors import ShareError

OpenOutcome = Literal["added", "existing", "inactive"]

_UFW_CONF = Path("/etc/ufw/ufw.conf")
_TIMEOUT_SECONDS = 120  # leaves room for the user to type a password
_RULE = ("in", "proto", "tcp", "to", "any", "port")


class FirewallError(ShareError):
    """The firewall could not be changed (denied, cancelled, or ufw failed)."""


class Firewall(Protocol):
    def open_port(self, port: int) -> OpenOutcome:
        """Allow inbound TCP on `port`. "added" means the caller must close it again later."""
        ...

    def close_port(self, port: int) -> None: ...


class UfwFirewall:
    """Drives Ubuntu's `ufw`. Changing rules needs root, so commands are elevated.

    `elevate` is the command used to gain root: "pkexec" for a graphical password
    prompt, "sudo" for a terminal prompt, or None when already root.
    """

    def __init__(self, elevate: str | None = "sudo", run: Callable[..., subprocess.CompletedProcess] = subprocess.run):
        self._elevate = elevate
        self._run = run

    @staticmethod
    def available() -> bool:
        return shutil.which("ufw") is not None

    def is_enabled(self) -> bool | None:
        """True/False if ufw's enabled flag can be read without root, None if unknown."""
        try:
            for line in _UFW_CONF.read_text().splitlines():
                key, _, value = line.partition("=")
                if key.strip() == "ENABLED":
                    return value.strip().lower() == "yes"
        except OSError:
            pass
        return None

    def open_port(self, port: int) -> OpenOutcome:
        if self.is_enabled() is False:
            return "inactive"  # nothing is blocking us; don't ask for a password
        output = self._ufw("allow", *_RULE, str(port), "comment", "LAN Share")
        # ufw says "Skipping adding existing rule" when the user already allowed this port.
        return "existing" if "existing" in output.lower() else "added"

    def close_port(self, port: int) -> None:
        self._ufw("--force", "delete", "allow", *_RULE, str(port))

    def _ufw(self, *args: str) -> str:
        prefix = [self._elevate] if self._elevate and os.geteuid() != 0 else []
        try:
            result = self._run([*prefix, "ufw", *args], capture_output=True, text=True, timeout=_TIMEOUT_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise FirewallError(f"Could not run ufw: {e}") from e
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise FirewallError(detail or f"ufw exited with status {result.returncode}")
        return result.stdout
