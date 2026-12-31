# LAN Share

A messenger for your WiFi. One PC hosts it; everyone on the same network joins from a normal browser, on a phone or a computer, with nothing to install.

Messages and files go directly to the host PC and stay there. No account and no internet connection needed.

## Features

- **Chats.** An Everyone room, one-to-one chats, and groups that anyone can create. Only members see a group or a one-to-one chat.
- **File sharing in any chat.** Several files at once, with progress. Drag and drop and pasting work too, and pictures show a preview.
- **History.** Messages and files are kept on the host PC and are still there after a restart.
- **Simple joining.** Scan the QR code or type the address, enter the shared password (if the host set one), pick a name.
- **Encrypted.** Everything travels over HTTPS.
- **Optional PC folder.** The host can also share one folder for browsing, downloading and (if allowed) uploading. Off by default.
- **Desktop app and CLI.** Host with the PySide6 app or with `lan-share` in a terminal.
- **Optional firewall help (Ubuntu/ufw)** and **optional internet access (ngrok)**, both off by default.
- **Folder-only mode.** `lan-share --no-chat` shares just a folder, without the messenger.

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

1. Set a password of at least 8 characters, or leave it empty to let anyone on the WiFi join. It is asked at every launch and never saved.
2. Pick your WiFi address under **Network** if more than one is listed.
3. Optionally turn on **Also share a folder from this PC** and choose the folder.
4. Click **Start messenger**. Others scan the QR code or type the address. Use **Open** to chat from this PC.

**Change password** logs everyone out, which is also the way to remove someone. Leaving it empty there removes the password.

### Joining

1. Open the address. It starts with `https://`.
2. The browser warns about the certificate the first time, because no public authority can vouch for a PC on your WiFi. To be sure you reached the right PC, compare the SHA-256 fingerprint in the certificate details with the one the host shows. Then accept.
3. Enter the password, if there is one, and pick a name.

Names belong to whoever took them first. Click your name to see your **sign-in code**: with it you can use the same name on a second device, or get back in if the browser forgets you. That also happens when the host PC gets a new address, so write the code down.

### Command line

```bash
uv run lan-share                       # messenger only; asks for a password, then prints the address and a QR code
uv run lan-share ~/Public              # also share this folder
uv run lan-share ~/Public --upload     # and let people upload into it
uv run lan-share --port 9000 --max-upload-mb 500
uv run lan-share --open-firewall       # open the port in ufw for this session only
uv run lan-share --ngrok               # also reachable from the internet (needs ngrok)
```

It asks for a password at every start. Leave it empty to run without one. `--password PASSWORD` skips the question, for scripts. Press `Ctrl+C` to stop.

**Folder-only mode** shares a folder over plain HTTP without the messenger:

```bash
uv run lan-share --no-chat ~/Downloads             # asks for a password; empty for none
uv run lan-share --no-chat ~/Downloads --password  # a password is required, plus a one-time QR code per device
```

### Where the data lives

Messages, chat files and the certificate are in `~/.local/share/lan-share` (Linux), `~/Library/Application Support/lan-share` (macOS) or `%LOCALAPPDATA%\lan-share` (Windows). Stop LAN Share and delete that folder to erase everything.

## Troubleshooting

**The phone can't connect.**

- The phone and PC must be on the same network.
- Make sure the address you scanned is your WiFi address (usually `192.168.x.x` or `10.x.x.x`), not a Docker or VPN address. In the app, change it under **Network**.
- Check your firewall. On Ubuntu with ufw, either let LAN Share handle it (see below) or do it by hand: `sudo ufw status`, then `sudo ufw allow 8000/tcp` (use your port).
- Many office and guest networks enable **client isolation**, which blocks device-to-device traffic. Turn on your phone's hotspot, connect the PC to it, and start sharing again.

### Sharing over the internet (ngrok)

By default LAN Share is local-only. To reach it from outside your WiFi:

1. Install [ngrok](https://ngrok.com/download) and run `ngrok config add-authtoken <token>` once (a free account is enough).
2. Start the messenger, then flip **Open to the internet** in the app. The CLI equivalent is `--ngrok`.
3. Pick **Internet** next to the address and scan the QR code, or copy the link.
4. Flip the switch off to close the tunnel. Local sharing keeps working.

How it stays safe:

- **A password is required,** at least 8 characters in the messenger. It is the only thing between the internet and your messenger, so use a long one.
- After 5 wrong guesses a device is locked out for 60 seconds. Each further lockout lasts twice as long, up to an hour.
- The app asks for confirmation first, and warns you if a folder is shared.
- Stopping or quitting also shuts the tunnel down.
- With `--no-chat --password`, visitors need a one-time QR code as well. That is the safer choice if you only want to send files.

What to expect:

- Files travel through ngrok's servers over your internet upload speed, so transfers are much slower than on the LAN. Don't use it for sensitive files.
- The free ngrok plan may show a warning page on first visit and has bandwidth limits.
- Don't post the QR code or link publicly. The password still protects the folder, but treat both as secrets.

### Letting LAN Share manage the firewall (ufw)

If ufw is installed, the app shows **Open firewall port while running**, and the CLI has `--open-firewall`. It's off by default.

- When sharing starts, LAN Share adds a rule allowing inbound TCP on the chosen port. The app asks for your password through the system prompt (`pkexec`); the CLI uses `sudo`.
- When you stop sharing, or quit, it removes that rule again.
- It only removes a rule it added itself. If you had already allowed the port, your rule is left alone.
- If ufw isn't enabled, nothing is changed and no password is requested.
- If the firewall can't be changed (for example you cancel the password prompt), sharing still starts and the activity log tells you what happened.
- If the app is killed abruptly (for example `kill -9` or a crash), the rule can be left behind. Remove it with `sudo ufw delete allow in proto tcp to any port 8000`, using your port.

Only ufw is supported for now. Firewalls such as firewalld or nftables can be added by implementing the `Firewall` protocol in `core/firewall.py`.

## Security

LAN Share opens a door into the host PC, so it opens as little as possible.

**What protects the host**

- No folder is shared unless you turn it on. Even then, hidden files, links that lead out of the folder and the messenger's own data are never served, and the whole disk can't be shared.
- Only private-network addresses may connect. The number of connections, the message rate and the upload size are limited, and uploads never use the last GB of disk space.
- Chat files are stored under random names without an extension, readable only by your account. Uploads can't create hidden files. HTML and similar files are only offered as downloads, or shown without scripts.
- Every request for a chat or a file checks that the person is a member.
- With a password set, nothing can be reached before entering it. Only a salted hash of the password is kept, in memory. It refuses to run as root.

**What it does not do**

- **Without a password, anyone on the WiFi can join,** read the Everyone room and open the shared folder if there is one. Internet access always requires a password.
- **No sandbox.** It runs as your user, so a serious bug could reach whatever your account can.
- **The host can read everything.** Chats are stored unencrypted on the host PC, including one-to-one chats.
- **No virus scan.** Treat received files like any download.
- **The certificate warning matters.** Someone who accepts it without comparing the fingerprint could be talking to an impostor.
- **Internet mode passes through ngrok,** which can read the traffic.
- **`--no-chat` uses plain HTTP,** so its password and files can be captured on the WiFi.
- It has not been independently audited. On an office network, check that running it is allowed.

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
    tls.py         Self-signed certificate for the messenger
    chat/          Messenger
      store.py       SQLite storage
      service.py     Rules: who may join, see and post
      hub.py         Live updates to open browsers
      routes.py      HTTP API under /api/
    web/           Pages served to browsers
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
