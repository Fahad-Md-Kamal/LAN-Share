"""Path-safety helpers. Everything that turns client input into a filesystem path lives here."""

from __future__ import annotations

import re
from itertools import count
from pathlib import Path, PurePosixPath

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_MAX_NAME_BYTES = 255


def resolve_within(root: Path, url_path: str) -> Path | None:
    """Map a URL path onto `root`. Returns None if it would escape `root` (via `..` or symlinks)."""
    candidate = root / url_path.lstrip("/")
    return candidate.resolve() if is_within(root, candidate) else None


def is_within(root: Path, path: Path) -> bool:
    """True if `path` is `root` or below it once every symlink has been followed.
    Paths that can't be followed (a link to itself, a null byte) count as outside."""
    try:
        return path.resolve().is_relative_to(root.resolve())
    except (OSError, RuntimeError, ValueError):
        return False


def is_shareable(root: Path, path: Path) -> bool:
    """True if visitors may see `path`: inside `root` and not hidden (`.env`, `.ssh/...`),
    neither by its own name nor by the name of what it links to."""
    if not is_within(root, path):
        return False
    root = root.resolve()
    ways = [path.resolve().relative_to(root)]
    if path.is_relative_to(root):
        ways.append(path.relative_to(root))
    return not any(part.startswith(".") for way in ways for part in way.parts)


def sanitize_filename(raw: str) -> str | None:
    """Reduce a client-supplied filename to a safe single path component, or None if unusable."""
    name = PurePosixPath(raw.replace("\\", "/")).name
    name = _CONTROL_CHARS.sub("", name).strip()
    if name in ("", ".", ".."):
        return None

    if len(name.encode("utf-8")) > _MAX_NAME_BYTES:
        path = PurePosixPath(name)
        suffix, stem = path.suffix[:20], path.stem
        while stem and len((stem + suffix).encode("utf-8")) > _MAX_NAME_BYTES:
            stem = stem[:-1]
        if not stem:
            return None
        name = stem + suffix
    return name


def unique_destination(directory: Path, filename: str) -> Path:
    """`directory/filename`, or `name (1).ext`, `name (2).ext`... if it (or its temp file) exists."""

    def taken(p: Path) -> bool:
        return p.exists() or p.with_name(p.name + ".part").exists()

    candidate = directory / filename
    if not taken(candidate):
        return candidate
    path = PurePosixPath(filename)
    for n in count(1):
        candidate = directory / f"{path.stem} ({n}){path.suffix}"
        if not taken(candidate):
            return candidate
    raise AssertionError("unreachable")
