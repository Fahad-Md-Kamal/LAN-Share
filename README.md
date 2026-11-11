# LAN Share

Share a folder between your PC and your phone over WiFi. Scan a QR code and you're connected, with nothing to install on the phone.

LAN Share runs a small web server on your computer. Your phone opens it in its normal browser, so files move at full local-network speed and never leave your network.

## Features

- **Scan and go.** A QR code opens the shared folder in your phone's browser.
- **Desktop app and CLI.** Use the PySide6 GUI, or `lan-share` in a terminal.
- **Two-way transfer.** Download from the PC. Optionally let the phone upload files, with multi-file selection and a progress bar.
- **Safe uploads.**
  - Files stream to disk, so memory use is constant even for multi-GB videos.
  - Existing files are never overwritten (`photo (1).jpg`).
  - A partial transfer never leaves a truncated file behind.
  - Filenames are sanitized and paths can't escape the shared folder.
- **Optional internet access.** A switch in the app (or `--ngrok`) shares the folder through an ngrok tunnel, protected by a secret access code, and turns it off again with one click.
- **Optional firewall help (Ubuntu/ufw).** Open the port while sharing and close it again when you stop, so it isn't left exposed.
- **Picks the right network address.** It prefers your WiFi interface and skips Docker bridge addresses.
- **Live activity.** The app shows connected devices, requests, received files and a running log.
- **Mobile-friendly pages.** The directory listing and upload form are designed for small screens.

## Install

Requires Python 3.12 or newer.

```bash
# with uv (recommended)
git clone https://github.com/Fahad-Md-Kamal/LAN-Share.git
cd LAN-Share
uv sync

# or with pip
pip install .
```

## Usage

### Desktop app

```bash
uv run lan-share-gui
```

1. Choose a folder (use **Browse** or drag a folder onto the window).
2. Pick your WiFi address under **Network** if more than one is listed.
3. Optionally turn on **Allow phone to upload files**.
4. Click **Start sharing** and scan the QR code with your phone.

The app remembers your last folder, port and upload setting.

### Command line

```bash
uv run lan-share                       # share the current directory (download only)
uv run lan-share ~/Downloads           # share a specific folder
uv run lan-share ~/Downloads --upload  # also let the phone upload into it
uv run lan-share --port 9000 --max-upload-mb 500
uv run lan-share --open-firewall       # open the port in ufw for this session only
uv run lan-share --ngrok               # also share over the internet (needs ngrok)
```

It prints the URLs and a QR code in the terminal. Press `Ctrl+C` to stop.

## Troubleshooting

**The phone can't connect.**

- The phone and PC must be on the same network.
- Make sure the address you scanned is your WiFi address (usually `192.168.x.x` or `10.x.x.x`), not a Docker or VPN address. In the app, change it under **Network**.
- Check your firewall. On Ubuntu with ufw, either let LAN Share handle it (see below) or do it by hand: `sudo ufw status`, then `sudo ufw allow 8000/tcp` (use your port).
- Many office and guest networks enable **client isolation**, which blocks device-to-device traffic. Turn on your phone's hotspot, connect the PC to it, and start sharing again.

### Sharing over the internet (ngrok)

By default LAN Share is local-only. To reach it from outside your WiFi:

1. Install [ngrok](https://ngrok.com/download) and run `ngrok config add-authtoken <token>` once (a free account is enough).
2. Start sharing, then flip **Share over the internet** in the app. The CLI equivalent is `--ngrok`.
3. Pick **Internet** next to the address and scan the new QR code, or copy the link.
4. Flip the switch off to close the tunnel. Local sharing keeps working.

How it stays safe:

- While the tunnel is on, **every request needs a secret access code**. It's inside the QR code and copied link, so scanning is still one step. Anyone without it gets a 401.
- The code is generated fresh each time you turn internet access on and is discarded when you turn it off.
- The code is required before the public link exists, so there is no unprotected moment. This also applies to devices on your WiFi: they need the new QR code while the tunnel is on.
- Turning it on asks for confirmation first, and warns you if uploads are enabled.
- Stopping sharing or quitting the app also shuts the tunnel down.

What to expect:

- Files travel through ngrok's servers over your internet upload speed, so transfers are much slower than on the LAN. Don't use it for sensitive files.
- The free ngrok plan may show a warning page on first visit and has bandwidth limits.
- The access code is a secret link. Don't post the link or QR code anywhere public.

### Letting LAN Share manage the firewall (ufw)

If ufw is installed, the app shows **Open firewall port while sharing**, and the CLI has `--open-firewall`. It's off by default.

- When sharing starts, LAN Share adds a rule allowing inbound TCP on the chosen port. The app asks for your password through the system prompt (`pkexec`); the CLI uses `sudo`.
- When you stop sharing, or quit, it removes that rule again.
- It only removes a rule it added itself. If you had already allowed the port, your rule is left alone.
- If ufw isn't enabled, nothing is changed and no password is requested.
- If the firewall can't be changed (for example you cancel the password prompt), sharing still starts and the activity log tells you what happened.
- If the app is killed abruptly (for example `kill -9` or a crash), the rule can be left behind. Remove it with `sudo ufw delete allow in proto tcp to any port 8000`, using your port.

Only ufw is supported for now. Firewalls such as firewalld or nftables can be added by implementing the `Firewall` protocol in `core/firewall.py`.

## Security

LAN Share is built for trusted local networks.

- There is **no authentication**: anyone on your network who has the address can browse the shared folder, and upload if you enabled it.
- Traffic is plain HTTP, not encrypted.
- Share only the folder you intend to, stop sharing when you're done, and avoid public WiFi.
- Uploads are off by default.

## Project layout

```
src/lan_file_share/
  core/        Sharing engine. Pure Python, no Qt: it never imports a UI toolkit.
    config.py      Validated, immutable ShareConfig
    server.py      ShareServer: lifecycle of the HTTP server
    handler.py     Request handling: listings, downloads, streamed uploads
    multipart.py   Incremental multipart/form-data parser
    uploads.py     Atomic file sink (.part file, renamed when complete)
    paths.py       Path-traversal and filename safety
    firewall.py    Optional ufw integration: open the port, then close it
    tunnel.py      Optional ngrok tunnel for internet access
    access.py      Access-code gate used while the tunnel is on
    events.py      Domain events and a thread-safe EventBus
    stats.py       Session counters built from events
    network.py     LAN address discovery
    web/           HTML served to the phone
  cli/         `lan-share` command
  gui/         PySide6 app
    controller.py  Bridges core events onto the GUI thread
    views/         Main window and the two panels
    widgets/       Reusable custom widgets
    theme.py       Colors and stylesheet
tests/
```

The core engine reports what happens by publishing events. The CLI and the GUI both subscribe to them, so you can add a new front end (tray icon, web dashboard) without touching the server.

## Development

```bash
uv sync                  # installs runtime and dev dependencies
uv run pytest            # run the tests
uv run lan-share-gui     # run the app from source
```

Guidelines for changes:

- Keep `core/` free of Qt imports.
- Anything that turns client input into a filesystem path goes through `core/paths.py`.
- Add tests for changes in `core/`. They run without a display.

## Contributing

Issues and pull requests are welcome. For larger changes, please open an issue first to discuss the approach.

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
