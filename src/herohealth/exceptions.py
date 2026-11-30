"""Common exceptions raised by the Hero client."""


class HeroError(RuntimeError):
    """Base class for errors raised by the Hero client."""


class ConfigurationError(HeroError):
    """Raised when client configuration or precedence is invalid."""


class ResponseValidationError(HeroError):
    """Raised when an observed response shape cannot be interpreted safely."""


__all__ = [
    "HeroError",
    "ConfigurationError",
    "ResponseValidationError",
]
