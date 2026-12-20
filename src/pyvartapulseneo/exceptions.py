"""Exceptions raised by pyvartapulseneo."""


class VartaError(Exception):
    """Base class for all errors of this library."""


class VartaConnectionError(VartaError):
    """The device could not be reached or sent an invalid answer."""


class VartaAuthError(VartaError):
    """The web interface rejected the username or password."""
