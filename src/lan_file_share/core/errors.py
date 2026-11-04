class ShareError(Exception):
    """Base class for errors the UI can show to the user as-is."""


class ConfigError(ShareError):
    """The requested share configuration is invalid."""


class ServerStartError(ShareError):
    """The server could not start (e.g. the port is already in use)."""
