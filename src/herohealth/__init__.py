"""HeroConnect cloud API client (research / personal device)."""

from .async_client import AsyncHeroClient
from .auth import AsyncOAuthClient, OAuthClient, TokenSet
from .client import HeroClient
from .config import HeroClientConfig
from .eligibility import DispenseEligibility
from .exceptions import (
    AsNeededDispenseDenied,
    AuthError,
    ConfigurationError,
    DispenseError,
    DispenseJournalError,
    DispenseOutcomeUnknown,
    HeroApiError,
    HeroConnectionError,
    HeroError,
    RateLimitError,
    ResponseValidationError,
)
from .models import AccountIdentity, DeviceMetadata, Dose, Medication
from .storage import (
    AsyncFileSessionStore,
    AsyncInMemorySessionStore,
    AsyncSessionStore,
    FileSessionStore,
    InMemorySessionStore,
    SyncSessionStore,
)
from .util import summarize

__all__ = [
    "AccountIdentity",
    "AsNeededDispenseDenied",
    "AsyncFileSessionStore",
    "AsyncHeroClient",
    "AsyncInMemorySessionStore",
    "AsyncOAuthClient",
    "AsyncSessionStore",
    "AuthError",
    "ConfigurationError",
    "DeviceMetadata",
    "DispenseEligibility",
    "DispenseError",
    "DispenseJournalError",
    "DispenseOutcomeUnknown",
    "Dose",
    "FileSessionStore",
    "HeroApiError",
    "HeroClient",
    "HeroClientConfig",
    "HeroConnectionError",
    "HeroError",
    "InMemorySessionStore",
    "Medication",
    "OAuthClient",
    "RateLimitError",
    "ResponseValidationError",
    "SyncSessionStore",
    "TokenSet",
    "summarize",
]
__version__ = "0.2.1"
