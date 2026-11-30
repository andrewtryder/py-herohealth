"""HeroConnect cloud API client (research / personal device)."""

from .auth import AuthError, RateLimitError, TokenSet
from .client import HeroClient
from .dispense import DispenseError, DispenseOutcomeUnknown
from .config import HeroClientConfig
from .exceptions import ConfigurationError, HeroError, ResponseValidationError
from .util import summarize

__all__ = [
    "HeroClient",
    "HeroClientConfig",
    "HeroError",
    "AuthError",
    "ConfigurationError",
    "RateLimitError",
    "ResponseValidationError",
    "TokenSet",
    "DispenseError",
    "DispenseOutcomeUnknown",
    "summarize",
]
__version__ = "0.2.1"
