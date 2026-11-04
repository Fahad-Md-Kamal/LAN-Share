from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from .paths import unique_destination


class UploadSink:
    """Writes an upload to `<name>.part` and renames it into place only when complete,
    so a dropped connection never leaves a truncated file behind."""

    def __init__(self, directory: Path, filename: str, on_saved: Callable[[Path, int], None]):
        self.final = unique_destination(directory, filename)
        self._temp = self.final.with_name(self.final.name + ".part")
        self._file = open(self._temp, "wb")
        self._on_saved = on_saved
        self.size = 0

    def write(self, data: bytes) -> None:
        self._file.write(data)
        self.size += len(data)

    def close(self) -> None:
        self._file.close()
        os.replace(self._temp, self.final)
        self._on_saved(self.final, self.size)

    def abort(self) -> None:
        self._file.close()
        self._temp.unlink(missing_ok=True)
