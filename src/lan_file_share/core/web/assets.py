"""Static files of the messenger page. A fixed list: request paths never reach the filesystem."""

from __future__ import annotations

from functools import cache
from importlib import resources

ASSETS = {
    "/": ("chat.html", "text/html; charset=utf-8"),
    "/chat.css": ("chat.css", "text/css; charset=utf-8"),
    "/chat.js": ("chat.js", "text/javascript; charset=utf-8"),
}


@cache
def load_asset(path: str) -> tuple[bytes, str]:
    name, content_type = ASSETS[path]
    return resources.files(__package__).joinpath(name).read_bytes(), content_type
