"""HTML served to the phone's browser: a mobile-friendly directory listing with an upload form."""

from __future__ import annotations

import html
import urllib.parse
from collections.abc import Iterable
from dataclasses import dataclass

from ..units import human_size


@dataclass(frozen=True, slots=True)
class ListingEntry:
    name: str
    is_dir: bool
    size: int | None = None


_CSS = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0; font: 16px/1.4 system-ui, sans-serif; color: #e9ebff;
       background: radial-gradient(circle at 0 0, #2b2170 0, #0e1020 55%) fixed; min-height: 100vh; }
main { max-width: 720px; margin: 0 auto; padding: 24px 16px 48px; }
h1 { font-size: 20px; margin: 0 0 16px; word-break: break-all; }
h2 { font-size: 15px; margin: 0 0 12px; color: #8c93bd; letter-spacing: .08em; text-transform: uppercase; }
ul { list-style: none; margin: 0; padding: 0; background: #161a30; border: 1px solid #252a4a; border-radius: 16px; overflow: hidden; }
li + li { border-top: 1px solid #252a4a; }
a { display: flex; gap: 12px; align-items: center; padding: 14px 16px; color: inherit; text-decoration: none; }
a:active { background: #1e2342; }
li { display: flex; align-items: center; }
li a:first-child { flex: 1; min-width: 0; }
.download { flex: none; margin-right: 12px; padding: 8px 12px; border: 1px solid #7c5cff; border-radius: 10px;
            font-size: 14px; font-weight: 600; }
.name { flex: 1; word-break: break-all; }
.size { color: #8c93bd; font-size: 13px; white-space: nowrap; }
.upload { margin-top: 24px; padding: 18px; background: #161a30; border: 1px solid #252a4a; border-radius: 16px; }
input[type=file] { width: 100%; margin-bottom: 12px; color: #8c93bd; }
button { width: 100%; padding: 14px; border: 0; border-radius: 12px; font: inherit; font-weight: 700; color: #fff;
         background: linear-gradient(90deg, #7c5cff, #25c6ff); }
progress { width: 100%; margin-top: 12px; }
"""

_UPLOAD_SECTION = """
<section class="upload">
  <h2>Send to this PC</h2>
  <form id="upload" method="POST" enctype="multipart/form-data">
    <input type="file" name="file" multiple required>
    <button type="submit">Upload</button>
    <progress id="progress" max="100" value="0" hidden></progress>
  </form>
</section>
<script>
const form = document.getElementById('upload');
const bar = document.getElementById('progress');
form.addEventListener('submit', (e) => {
  e.preventDefault();
  const xhr = new XMLHttpRequest();
  xhr.open('POST', location.href);
  xhr.upload.onprogress = (ev) => { if (ev.lengthComputable) { bar.hidden = false; bar.value = ev.loaded / ev.total * 100; } };
  xhr.onload = () => xhr.status < 400 ? location.reload() : alert('Upload failed (' + xhr.status + ')');
  xhr.onerror = () => alert('Upload failed');
  xhr.send(new FormData(form));
});
</script>
"""


_LOGIN_CSS = """
.login { margin-top: 12vh; padding: 24px; background: #161a30; border: 1px solid #252a4a; border-radius: 16px; }
.login p { color: #8c93bd; margin: 0 0 16px; }
input[type=password] { width: 100%; padding: 14px; margin-bottom: 12px; border-radius: 12px; font: inherit;
                       color: inherit; background: #0e1020; border: 1px solid #252a4a; }
.error { color: #ff7a8a; margin: 0 0 12px; }
"""


def render_login(invite: str, error: str = "") -> bytes:
    """Password page shown after scanning the QR code. The invite rides along as a hidden field."""
    message = f'<p class="error">{html.escape(error)}</p>' if error else ""
    page = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>LAN Share</title><style>{_CSS}{_LOGIN_CSS}</style></head><body><main>"
        '<form class="login" method="POST" action="/__login">'
        "<h1>🔒 LAN Share</h1><p>Enter the password for this share.</p>"
        f"{message}"
        f'<input type="hidden" name="invite" value="{html.escape(invite)}">'
        '<input type="password" name="password" autocomplete="current-password" autofocus required>'
        '<button type="submit">Unlock</button>'
        "</form></main></body></html>"
    )
    return page.encode("utf-8")


def render_listing(
    display_path: str, entries: Iterable[ListingEntry], allow_upload: bool, home: str | None = None
) -> bytes:
    """`home`: optional link shown at the top, back to the messenger."""
    rows = []
    if home is not None:
        rows.append(f'<li><a href="{html.escape(home)}"><span>💬</span><span class="name">Back to chat</span></a></li>')
    if display_path != "/":
        rows.append('<li><a href="../"><span>↩</span><span class="name">..</span></a></li>')
    for entry in entries:
        shown = entry.name + ("/" if entry.is_dir else "")
        icon = "📁" if entry.is_dir else "📄"
        size = human_size(entry.size) if entry.size is not None and not entry.is_dir else ""
        href = urllib.parse.quote(shown)
        download = (
            ""
            if entry.is_dir
            else f'<a class="download" href="{href}" download aria-label="Download {html.escape(shown)}">Download</a>'
        )
        rows.append(
            f'<li><a href="{href}">'
            f"<span>{icon}</span>"
            f'<span class="name">{html.escape(shown)}</span>'
            f'<span class="size">{size}</span></a>{download}</li>'
        )

    title = html.escape(display_path, quote=False)
    page = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title><style>{_CSS}</style></head><body><main>"
        f"<h1>{title}</h1><ul>{''.join(rows)}</ul>"
        f"{_UPLOAD_SECTION if allow_upload else ''}"
        "</main></body></html>"
    )
    return page.encode("utf-8")
