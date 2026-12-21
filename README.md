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
- **Password and one-time QR codes.** The app asks for a password at launch. A phone must scan the QR code *and* enter the password. Each QR code works for one device, then a new one appears.
- **Optional internet access.** A switch in the app (or `--ngrok`) shares the folder through an ngrok tunnel. It always requires the password, and turns off again with one click.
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

1. Set a password when the app asks for it (every launch; it is never saved).
2. Choose a folder (use **Browse** or drag a folder onto the window).
3. Pick your WiFi address under **Network** if more than one is listed.
4. Optionally turn on **Allow phone to upload files**.
5. Click **Start sharing**, scan the QR code with your phone and enter the password.

Use **Change password** at any time. While sharing, it logs out every connected phone and replaces the QR code.

The app remembers your last folder, port and upload setting, but not the password.

### Command line

```bash
uv run lan-share                       # asks which folder to share, prints a URL and a random 4-digit password
uv run lan-share ~/Downloads           # share a specific folder
uv run lan-share ~/Downloads --upload  # also let the phone upload into it
uv run lan-share --port 9000 --max-upload-mb 500
uv run lan-share --open-firewall       # open the port in ufw for this session only
uv run lan-share --password            # strict mode: your own password plus a one-time QR code
uv run lan-share --ngrok               # also share over the internet (needs ngrok; always asks for a password)
```

It asks for the folder, then prints the URL and a random 4-digit password. Open the URL on any device on the network and enter the password. No QR code and no GUI needed. Wrong guesses lock a device out for 60 seconds after 5 tries. Press `Ctrl+C` to stop.

With `--password`, the CLI uses your own password and a one-time QR code per device, as the app does.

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

- **A password is required.** Internet access refuses to start without one, so the folder is never exposed unprotected.
- Visitors need the one-time QR code *and* the password. A used QR code is dead; a new one is shown after every connection.
- Wrong guesses are limited: after 5 failures a device is locked out for 60 seconds.
- Turning it on asks for confirmation first, and warns you if uploads are enabled.
- Stopping sharing or quitting the app also shuts the tunnel down.

What to expect:

- Files travel through ngrok's servers over your internet upload speed, so transfers are much slower than on the LAN. Don't use it for sensitive files.
- The free ngrok plan may show a warning page on first visit and has bandwidth limits.
- Don't post the QR code or link publicly. The password still protects the folder, but treat both as secrets.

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

LAN Share is built for trusted networks.

- **Password protection.** With a password set (always in the app), the folder, downloads and uploads are refused until a phone has scanned a valid QR code and entered the password. The server keeps only a salted hash of the password, in memory.
- **One-time QR codes.** Logging in uses up the QR code and issues a new one. Changing the password logs every device out.
- **Plain HTTP on the local network.** The password and session cookie travel unencrypted over your WiFi, so someone sniffing it could capture them. The internet tunnel uses HTTPS. Avoid public WiFi.
- Without a password (CLI without `--password`) anyone on your network with the address can browse the folder.
- Share only the folder you intend to, and stop sharing when you're done.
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
    access.py      Password, one-time invite (QR) codes and login sessions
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
