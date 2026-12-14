"""Custom exceptions for docbuild."""


class NoDeliverablesError(LookupError):
    """Raised when a doctype matches no deliverables in the portal config."""


class ZipArchiveError(Exception):
    """Raised when a ZIP archive cannot be created."""


class PortalConfigError(Exception):
    """The Portal Config cannot be read or resolved."""
