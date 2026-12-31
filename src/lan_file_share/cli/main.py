"""`lan-share`: host the messenger (or just share a folder) from the terminal."""

from __future__ import annotations

import argparse
import getpass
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
    UserJoined,
)
from ..core.config import (
    DEFAULT_CHAT_MAX_UPLOAD,
    DEFAULT_PORT,
    MIN_CHAT_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    default_chat_dir,
    running_as_root,
)
from ..core.network import build_url, discover_ips, with_invite
from ..core.units import human_size


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lan-share",
        description="Chat and share files with everyone on your WiFi. They only need a browser.",
    )
    parser.add_argument("directory", nargs="?", help="also share this folder (default: none)")
    parser.add_argument(
        "--no-chat",
        action="store_true",
        help="only share a folder, without the messenger and over plain HTTP (asks for the folder if omitted)",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port to listen on (default: {DEFAULT_PORT})")
    parser.add_argument("--upload", action="store_true", help="let people upload files into the shared folder")
    parser.add_argument("--max-upload-mb", type=int, metavar="MB", help="reject uploads larger than this (messenger default: 2048)")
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
        help="set the password here instead of being asked for it (it may stay in your shell history). "
        "With --no-chat, each device then also needs a one-time QR code",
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
        case UserJoined(client=client, name=name):
            print(f"  {name} joined the chat from {client}")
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


def _ask_password(minimum: int, required: bool) -> str | None:
    """Ask for the password (nothing is echoed) until it is acceptable. None means the user left it
    empty to go without one. Raises EOFError if there is no one to ask."""
    hint = "" if required else ", empty for none"
    while True:
        password = getpass.getpass(f"Password (at least {minimum} characters{hint}): ")
        if not password:
            if not required:
                return None
            print("  a password is required here")
        elif len(password) < minimum:
            print(f"  use at least {minimum} characters")
        elif getpass.getpass("Confirm password: ") != password:
            print("  the passwords don't match")
        else:
            return password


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
    _print_qr(qr_url)
    if invite:
        print("\nThis QR code works once. A new one is shown after each device connects.")


def _show_plain_links(server: ShareServer, config: ShareConfig) -> None:
    print("Open this address in a browser on the same WiFi:")
    for ip in discover_ips():
        print(f"  {build_url(ip, config.port)}")
    if server.public_url:
        print("Or from anywhere (internet):")
        print(f"  {server.public_url}")


def _print_qr(url: str) -> None:
    qr = qrcode.QRCode(border=1)
    qr.add_data(url)
    qr.make()
    qr.print_ascii(invert=True)


def _show_messenger(server: ShareServer, config: ShareConfig) -> None:
    urls = [build_url(ip, config.port, https=True) for ip in discover_ips()]
    print("Open this address in a browser on the same WiFi, on this PC too:")
    for url in urls:
        print(f"  {url}")
    if server.public_url:
        print("Or from anywhere (internet):")
        print(f"  {server.public_url}")
        print("  Only the password protects this link. Stop when you no longer need it.")
    print()
    _print_qr(urls[0])
    print("\nThe browser warns about the certificate the first time. To be sure it is this PC,")
    print("compare the SHA-256 fingerprint in the certificate details before accepting:")
    print(f"  {server.fingerprint}")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if running_as_root():
        print("error: don't run this as root; start it as your normal user")
        return 2
    chat = not args.no_chat
    directory = args.directory
    if directory is None and not chat:
        directory = _ask_directory()
    if args.upload and directory is None:
        print("error: --upload needs a folder to upload into")
        return 2
    strict = args.password is not None and not chat  # one-time QR codes
    password = args.password
    if not password:
        minimum = MIN_CHAT_PASSWORD_LENGTH if chat else MIN_PASSWORD_LENGTH
        try:
            password = _ask_password(minimum, required=args.ngrok or strict)
        except EOFError:
            # Never fall back to an open share just because nobody could answer.
            print("\nerror: no password given; use --password PASSWORD when running without a terminal")
            return 2

    default_limit = DEFAULT_CHAT_MAX_UPLOAD if chat else None
    try:
        config = ShareConfig(
            root=directory,
            port=args.port,
            allow_upload=args.upload,
            open_firewall=args.open_firewall,
            max_upload_bytes=args.max_upload_mb * 1024 * 1024 if args.max_upload_mb else default_limit,
            password=password,
            require_invite=strict,
            chat_dir=default_chat_dir() if chat else None,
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

    print(f"Sharing: {config.root or 'no folder, only the messenger'}")
    if config.root is not None:
        print(f"Mode:    {'download + upload' if config.allow_upload else 'download only'}")
    if password is None:
        print("Access:  no password, anyone on this network can get in")
    else:
        print(f"Access:  {'password + one-time QR code' if strict else 'password'}")
    print()
    if chat:
        _show_messenger(server, config)
    elif strict:
        _show_links(server, config)
    else:
        _show_plain_links(server, config)

    def on_event(event: Event) -> None:
        if isinstance(event, DeviceConnected):
            print(f"  {event.client} logged in")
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
