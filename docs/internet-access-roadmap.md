# Internet access roadmap

Status: **planning**. Nothing below the "Done" section is built yet.

## Goal

Let a phone reach the shared folder from outside the local WiFi, with:

- nothing to install on the phone (it uses its normal browser),
- as little as possible to install on the PC,
- local-only sharing staying the default,
- a one-click way to turn internet access on and off.

## Done

- **ngrok tunnel provider** (`core/tunnel.py`, `NgrokTunnel`).
- **Password gate with one-time QR codes** (`core/access.py`). Every request needs a login session: scan a single-use invite, enter the password. The tunnel refuses to start without a password.
- **App switch** "Share over the internet", a Local/Internet selector for the QR code, and the `--ngrok` CLI flag.
- The tunnel is behind a `Tunnel` protocol, so new providers are an additive change.

Limitation: it needs the `ngrok` program and a free ngrok auth token on the user's PC.

## Options considered

| # | Option | Needs on the user's PC | Needs hosted by us | Verdict |
|---|--------|------------------------|--------------------|---------|
| 1 | SSH tunnel service (localhost.run, Pinggy, ...) | `ssh` (already present on Linux, macOS, Windows 10+) | nothing | **Do first**: small, immediate |
| 2 | Bundle or auto-download the ngrok / cloudflared binary | nothing visible | nothing | Possible later; ngrok still needs an account |
| 3 | Own relay server (frp, rathole, ...) | nothing | a server, bandwidth, TLS, abuse handling | **Not as a public hosted service** (cost, abuse, legal). Maybe "bring your own relay" later |
| 4 | WebRTC peer to peer | nothing | a static web page and a tiny signaling service (both can be free) | **Main long-term direction** |

### Why WebRTC (option 4)

- Files go phone to PC directly and are end-to-end encrypted. No bandwidth cost for us, and no one in the middle can read the files.
- It runs in the phone's browser, so there is no native app to install.
- The only hosted pieces are tiny and free-tier friendly:
  - a static page (GitHub Pages, Cloudflare Pages, ...) that holds the same web client for everyone, no files,
  - a signaling service (for example a Cloudflare Worker) that relays a few KB of connection setup.
- The secret lives after the `#` in the QR link (`https://<host>/#room=...&key=...`). Browsers never send the fragment to a server, so the hosts and the signaling service never see it.

If "nothing hosted at all" is a hard requirement, WebRTC cannot meet it. The SSH tunnel is then the closest option, because the phone loads the page straight from the PC.

## Plan

### Phase 1: SSH tunnel provider

- Add `SshTunnel` implementing the existing `Tunnel` protocol: run `ssh -R ...` against the chosen service, read the public URL from its output, reuse the access-code gate unchanged.
- Auto-select a provider: prefer ngrok if installed, otherwise fall back to SSH. The "Share over the internet" switch should never be greyed out just because ngrok is missing.
- Decide the service (see open questions) and try it against the real service before calling it done.
- Tests with a fake `ssh` runner, like the existing fake tunnel.
- Update the README (internet section, troubleshooting).

### Phase 2: WebRTC spike (go / no-go)

A throwaway prototype to answer, with numbers, whether option 4 is viable:

- Phone browser page connects to a PC-side peer through a minimal signaling endpoint.
- Transfer a large file (about 1 GB) in both directions.
- Record: throughput from the Python side (`aiortc` is known to be slow for large transfers), browser memory behavior when saving big files on phones, and how often direct connections fail across home WiFi, mobile data and corporate networks.

Exit criteria (to be confirmed before starting):

- Large transfers reach a speed that is acceptable compared with the SSH/ngrok path.
- Saving a multi-GB file on a phone does not run out of memory (chunked/streamed saving works on Chrome Android and Safari iOS).
- Direct connection success rate is high enough that a TURN fallback is optional rather than required.

If the spike fails, stay with Phase 1 and consider options 2 and 3 instead.

### Phase 3: WebRTC mode (only if the spike passes)

- New transport in `core/` (kept free of Qt), with the existing events and `SessionStats` reused.
- Web client: browse folders, download, upload (multiple files, progress) over a data channel with chunking and backpressure.
- Signaling service and static hosting set up, with a documented self-host path so the project does not depend on one maintainer's accounts.
- QR link carries room ID and key in the fragment. Keys are single-session.
- Optional: user-configurable TURN server for networks that block direct connections.
- GUI: a transport choice next to the internet switch.

## Open questions

- **Which SSH service for Phase 1?** Check each service's current free-tier limits and terms first (link expiry, bandwidth, anonymous access). Support more than one if they are cheap to add.
- **Who hosts the static page and signaling for WebRTC?** The maintainer's free accounts, or documented self-hosting only?
- **TURN fallback:** accept that a minority of networks will not connect, or support a configurable TURN server?
- **Protocol:** do we want the WebRTC client to be a separate, versioned web project in this repo?
- **Security review** of the WebRTC key exchange before release.

## Security notes that apply to every mode

- Local-only stays the default. Internet access is always an explicit, confirmed action.
- Anything reachable from outside must require a secret. Never expose the folder without it.
- Uploads stay off unless the user enables them, and the confirmation dialog warns when they are on.
- Third-party tunnels can see traffic that is not end-to-end encrypted. Say so in the docs.
