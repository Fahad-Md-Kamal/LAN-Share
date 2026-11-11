"""`lan-share`: serve a folder from the terminal and print a QR code to scan."""

from __future__ import annotations

import argparse
import signal
import threading

import qrcode

from .. import __version__
from ..core import (
    ConfigError,
    Event,
    FileReceived,
    FirewallStatus,
    NgrokTunnel,
    ServerStartError,
    ShareConfig,
    ShareServer,
    TunnelStatus,
    UfwFirewall,
    UploadRejected,
)
from ..core.config import DEFAULT_PORT
from ..core.network import build_url, discover_ips, with_token
from ..core.units import human_size


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lan-share",
        description="Share a folder with your phone over WiFi — no app needed.",
    )
    parser.add_argument("directory", nargs="?", default=".", help="folder to share (default: current directory)")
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
        help="also share over the internet through ngrok; links then require a secret access code",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _print_event(event: Event) -> None:
    match event:
        case FileReceived(path=path, size=size):
            print(f"  received: {path} ({human_size(size)})")
        case UploadRejected(reason=reason):
            print(f"  upload rejected: {reason}")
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


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        config = ShareConfig(
            root=args.directory,
            port=args.port,
            allow_upload=args.upload,
            open_firewall=args.open_firewall,
            max_upload_bytes=args.max_upload_mb * 1024 * 1024 if args.max_upload_mb else None,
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

    token = server.access_token  # None unless the tunnel came up
    urls = [with_token(build_url(ip, config.port), token) for ip in discover_ips()]
    public = with_token(server.public_url, token) if server.public_url else None

    print(f"Sharing: {config.root}")
    print(f"Mode:    {'download + upload' if config.allow_upload else 'download only'}")
    print("Open on your phone (same WiFi):")
    for url in urls:
        print(f"  {url}")
    if public:
        print("Open from anywhere (internet, access code included):")
        print(f"  {public}")

    qr_url = public or urls[0]
    print(f"\nScan to open {qr_url}\n")
    qr = qrcode.QRCode(border=1)
    qr.add_data(qr_url)
    qr.make()
    qr.print_ascii(invert=True)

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
