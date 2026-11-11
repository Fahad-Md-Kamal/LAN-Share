from __future__ import annotations

import socket

# Docker's default bridge: reachable only from this machine, never from a phone.
_DOCKER_BRIDGE_PREFIX = "172.17."


def discover_ips() -> list[str]:
    """LAN IPv4 addresses, with the interface used for outbound traffic (usually WiFi) first."""
    primary = _outbound_ip()

    others: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and not ip.startswith(_DOCKER_BRIDGE_PREFIX):
                others.add(ip)
    except socket.gaierror:
        pass

    others.discard(primary)
    ips = ([primary] if primary else []) + sorted(others)
    return ips or ["127.0.0.1"]


def build_url(ip: str, port: int) -> str:
    return f"http://{ip}:{port}/"


def with_invite(url: str, invite: str | None) -> str:
    """Append the single-use invite to a share link (no-op when there is no password)."""
    return url if not invite else f"{url.rstrip('/')}/?invite={invite}"


def _outbound_ip() -> str | None:
    # A UDP "connect" sends nothing; it only reveals which interface routes outward.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return None
