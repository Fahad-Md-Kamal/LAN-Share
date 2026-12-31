class ShareError(Exception):
    """Base class for errors the UI can show to the user as-is."""


class ConfigError(ShareError):
    """The requested share configuration is invalid."""


class ServerStartError(ShareError):
    """The server could not start (e.g. the port is already in use)."""


class UploadError(ShareError):
    """An upload was refused or failed. `status` is the HTTP status to answer with."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status, self.reason = status, reason
