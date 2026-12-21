"""`lan-share`: serve a folder from the terminal and print a QR code to scan."""

from __future__ import annotations

import argparse
import getpass
import secrets
import signal
import threading
from pathlib import Path

import qrcode

from .. import __version__
from ..core import (
    ConfigError,
    DeviceConnected,
    Event,
    FileReceived,
    FirewallStatus,
    LoginFailed,
    NgrokTunnel,
    ServerStartError,
    ShareConfig,
    ShareServer,
    TunnelStatus,
    UfwFirewall,
    UploadRejected,
)
from ..core.config import DEFAULT_PORT
from ..core.network import build_url, discover_ips, with_invite
from ..core.units import human_size


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lan-share",
        description="Share a folder with your phone over WiFi — no app needed.",
    )
    parser.add_argument("directory", nargs="?", help="folder to share (asked for if omitted)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port to listen on (default: {DEFAULT_PORT})")
    parser.add_argument("--upload", action="store_true", help="let the phone upload files into the folder")
    parser.add_argument("--max-upload-mb", type=int, metavar="MB", help="reject uploads larger than this")
    parser.add_argument(
        "--open-firewall",
        action="store_true",
        help="open the port in ufw while sharing and close it again on exit (asks for your sudo password)",
    )
    parser.add_argument(
        "--ngrok",
        action="store_true",
        help="also share over the internet through ngrok; requires a password",
    )
    parser.add_argument(
        "--password",
        nargs="?",
        const="",
        metavar="PASSWORD",
        help="strict mode: choose your own password and require a one-time QR code as well "
        "(omit the value to be prompted). Default: a random 4-digit PIN and a plain URL",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _print_event(event: Event) -> None:
    match event:
        case FileReceived(path=path, size=size):
            print(f"  received: {path} ({human_size(size)})")
        case UploadRejected(reason=reason):
            print(f"  upload rejected: {reason}")
        case LoginFailed(client=client, reason=reason):
            print(f"  login failed from {client}: {reason}")
        case TunnelStatus(kind="starting"):
            print("  internet: starting ngrok…")
        case TunnelStatus(kind="failed", detail=detail):
            print(f"  internet: {detail}")
        case FirewallStatus(kind=kind, port=port, detail=detail):
            messages = {
                "opened": f"firewall: opened port {port} (will be closed when you stop)",
                "closed": f"firewall: closed port {port}",
                "skipped": f"firewall: left unchanged: {detail}",
                "failed": f"firewall: {detail}",
            }
            print(f"  {messages[kind]}")


def _ask_directory() -> str:
    """Ask which folder to share; Enter accepts the current directory."""
    while True:
        try:
            answer = input(f"Folder to share [{Path.cwd()}]: ").strip().strip("'\"")
        except EOFError:
            return "."
        path = Path(answer or ".").expanduser()
        if path.is_dir():
            return str(path)
        print(f"  not a folder: {path}")


def _ask_password() -> str | None:
    """Prompt twice (nothing is echoed). Returns None if the entries differ."""
    first = getpass.getpass("Password for this share: ")
    if getpass.getpass("Confirm password: ") != first:
        print("error: the passwords don't match")
        return None
    return first


def _show_links(server: ShareServer, config: ShareConfig) -> None:
    """Print the current links and QR code. With a password the invite changes after every
    connection, so this runs again each time a device logs in."""
    invite = server.invite_token  # None unless a password is set
    urls = [with_invite(build_url(ip, config.port), invite) for ip in discover_ips()]
    public = with_invite(server.public_url, invite) if server.public_url else None

    print("Open on your phone (same WiFi):")
    for url in urls:
        print(f"  {url}")
    if public:
        print("Open from anywhere (internet):")
        print(f"  {public}")

    qr_url = public or urls[0]
    print(f"\nScan to open {qr_url}\n")
    qr = qrcode.QRCode(border=1)
    qr.add_data(qr_url)
    qr.make()
    qr.print_ascii(invert=True)
    if invite:
        print("\nThis QR code works once. A new one is shown after each device connects.")


def _show_pin_links(server: ShareServer, config: ShareConfig, pin: str) -> None:
    print("Open this address in a browser on the same WiFi:")
    for ip in discover_ips():
        print(f"  {build_url(ip, config.port)}")
    if server.public_url:
        print("Or from anywhere (internet):")
        print(f"  {server.public_url}")
    print(f"\nPassword: {pin}")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    directory = args.directory if args.directory is not None else _ask_directory()
    strict = args.password is not None
    password = args.password
    if strict and password == "":
        password = _ask_password()
        if password is None:
            return 2
    elif not strict:
        password = f"{secrets.randbelow(10000):04d}"  # random 4-digit PIN

    try:
        config = ShareConfig(
            root=directory,
            port=args.port,
            allow_upload=args.upload,
            open_firewall=args.open_firewall,
            max_upload_bytes=args.max_upload_mb * 1024 * 1024 if args.max_upload_mb else None,
            password=password,
            require_invite=strict,
        )
    except ConfigError as e:
        print(f"error: {e}")
        return 2

    # Turn SIGTERM into the Ctrl+C path so the firewall rule is always cleaned up.
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))

    firewall = UfwFirewall(elevate="sudo") if UfwFirewall.available() else None
    tunnel = NgrokTunnel() if args.ngrok and NgrokTunnel.available() else None
    if args.ngrok and tunnel is None:
        print("error: --ngrok needs the ngrok command (https://ngrok.com/download)")
        return 2
    server = ShareServer(firewall=firewall, tunnel=tunnel)
    server.bus.subscribe(_print_event)
    try:
        server.start(config)
    except ServerStartError as e:
        print(f"error: {e}")
        return 1

    if args.ngrok:
        server.start_tunnel()  # blocks until ngrok is up; a failure is printed and we stay local-only

    print(f"Sharing: {config.root}")
    print(f"Mode:    {'download + upload' if config.allow_upload else 'download only'}")
    print(f"Access:  {'password + one-time QR code' if strict else 'password (4-digit PIN)'}\n")
    if strict:
        _show_links(server, config)
    else:
        _show_pin_links(server, config, password)

    def on_event(event: Event) -> None:
        if isinstance(event, DeviceConnected):
            print(f"\n  {event.client} connected.\n")
            if strict:
                _show_links(server, config)

    server.bus.subscribe(on_event)

    print("\nIf that doesn't load, your WiFi may isolate devices from each other —")
    print("connect this PC to your phone's hotspot and run it again.")
    print("\nCtrl+C to stop.\n")

    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.stop()
    return 0
