"""Common exceptions raised by the Hero client."""

from __future__ import annotations


class HeroError(RuntimeError):
    """Base class for errors raised by the Hero client."""


class ConfigurationError(HeroError):
    """Raised when client configuration or precedence is invalid."""


class ResponseValidationError(HeroError):
    """Raised when an observed response shape cannot be interpreted safely."""


class AuthError(HeroError):
    """Authentication or authorization failed."""


class RateLimitError(AuthError):
    """HTTP 429 — stop and wait; do not hammer login or probes."""

    def __init__(self, message: str, *, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class HeroConnectionError(HeroError):
    """Hero service could not be reached or timed out."""


class HeroApiError(HeroError):
    """Hero service returned an unexpected API response."""


class DispenseError(HeroError):
    """A safety-sensitive dispensing operation failed."""


class AsNeededDispenseDenied(DispenseError):
    """An as-needed dispense failed a safety preflight check."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class DispenseOutcomeUnknown(DispenseError):
    """Start was sent; physical outcome is ambiguous — do not auto-retry."""


class DispenseJournalError(HeroError):
    """A dispense attempt could not be safely read from or recorded in persistent storage."""


__all__ = [
    "AsNeededDispenseDenied",
    "AuthError",
    "ConfigurationError",
    "DispenseError",
    "DispenseJournalError",
    "DispenseOutcomeUnknown",
    "HeroApiError",
    "HeroConnectionError",
    "HeroError",
    "RateLimitError",
    "ResponseValidationError",
]
