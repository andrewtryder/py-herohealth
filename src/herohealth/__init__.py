"""HeroConnect cloud API client (research / personal device)."""

from .auth import AuthError, RateLimitError, TokenSet
from .client import HeroClient
from .dispense import DispenseError, DispenseOutcomeUnknown
from .exceptions import HeroError
from .util import summarize

__all__ = [
    "HeroClient",
    "HeroError",
    "AuthError",
    "RateLimitError",
    "TokenSet",
    "DispenseError",
    "DispenseOutcomeUnknown",
    "summarize",
]
__version__ = "0.1.1"
