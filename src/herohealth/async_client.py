"""Native asynchronous HeroConnect client powered by aiohttp."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import date, tzinfo
from pathlib import Path
from typing import Any

import aiohttp

from ._security import https_origin
from .api import (
    AsyncCaregiverAPI,
    AsyncDeviceAPI,
    AsyncHomeAPI,
    AsyncInsightsAPI,
    AsyncMedicationAPI,
    AsyncOnboardingAPI,
    AsyncRawAPI,
    AsyncScheduleAPI,
    AsyncSettingsAPI,
    AsyncUserAPI,
)
from .auth import (
    AsyncOAuthClient,
    TokenSet,
    credentials_from_env,
    tokens_from_env,
)
from .config import HeroClientConfig
from .dispense import (
    async_dispense_as_needed_dose,
    async_dispense_scheduled_dose,
)
from .eligibility import (
    evaluate_dispense_eligibility,
    find_loaded_pill,
    has_unknown_scheduled_dispense as _has_unknown_scheduled_dispense,
    is_as_needed_enabled,
)
from .exceptions import (
    AuthError,
    DispenseError,
    DispenseJournalError,
    DispenseOutcomeUnknown,
    HeroApiError,
    HeroConnectionError,
    RateLimitError,
)
from .journal import (
    as_needed_block_reason,
    build_legacy_scheduled_markers,
    compute_scheduled_expiry,
    has_pending_as_needed_dispense,
    merge_as_needed_records_for_verification,
    normalize_as_needed_attempts,
    normalize_scheduled_journal,
    prune_as_needed_attempts,
    prune_scheduled_journal,
    scheduled_block_reason,
    verify_as_needed_readback,
)
from .models import (
    AccountIdentity,
    extract_device_metadata,
    extract_vacation_mode,
    normalize_medications,
    normalize_stats,
    validate_snapshot_payloads,
)
from .protocol import (
    WS_FRONTEND_PATH,
    build_cloud_headers,
    extract_discovered_accounts,
    parse_retry_after,
    rate_limit_message,
    validate_request_target,
)
from .schedule import resolve_schedule_timezone
from .storage import AsyncFileSessionStore, AsyncInMemorySessionStore, AsyncSessionStore


class AsyncHeroClient:
    """Native asynchronous HeroConnect cloud and WebSocket client.

    Designed for asyncio applications and integrations (including Home Assistant).
    Supports injected :class:`aiohttp.ClientSession` instances, pluggable
    :class:`AsyncSessionStore` persistence, coordinated token refresh, concurrent
    snapshot reads, and safety-gated scheduled and as-needed dispensing.
    """

    def __init__(
        self,
        *,
        api_url: str | None = None,
        rtm_url: str | None = None,
        oauth_endpoint: str | None = None,
        oauth_client_id: str | None = None,
        token_path: Path | None = None,
        account_id: str | None = None,
        email: str | None = None,
        password: str | None = None,
        tokens: TokenSet | None = None,
        config: HeroClientConfig | None = None,
        session: aiohttp.ClientSession | None = None,
        auth_session: aiohttp.ClientSession | None = None,
        store: AsyncSessionStore | None = None,
        load_dotenv: bool = False,
        use_env: bool = False,
        persist_tokens: bool = True,
        request_timeout: float = 60.0,
        device_tz: tzinfo | None = None,
        token_refresh_margin: float = 300.0,
    ) -> None:
        self.config = config or HeroClientConfig.from_sources(
            api_url=api_url,
            rtm_url=rtm_url,
            oauth_endpoint=oauth_endpoint,
            oauth_client_id=oauth_client_id,
            token_path=token_path,
            account_id=account_id,
            load_dotenv=load_dotenv,
            use_env=use_env,
            persist_tokens=persist_tokens,
            request_timeout=request_timeout,
        )
        self.api_url = self.config.api_url
        self.rtm_url = self.config.rtm_url
        self.oauth_endpoint = self.config.oauth_endpoint
        self.oauth_client_id = self.config.oauth_client_id
        self._trusted_origins = {https_origin(self.api_url), https_origin(self.rtm_url)}
        self.token_path = self.config.token_path
        self.account_id = self.config.account_id
        self._email = (email or "").strip()
        self._password = password or ""
        self._use_env = self.config.use_env
        self._persist_tokens = self.config.persist_tokens
        self._token_refresh_margin = token_refresh_margin
        self._device_tz: tzinfo | None = device_tz
        self._account_discovery_unresolved = False
        self._ephemeral_default_store = store is None and not (
            self._persist_tokens and (token_path is not None or config is not None)
        )
        self._deferred_identity_reconcile = False

        if store is not None:
            self._store: AsyncSessionStore = store
        elif self._persist_tokens and (token_path is not None or config is not None):
            self._store = AsyncFileSessionStore(self.token_path)
        else:
            self._store = AsyncInMemorySessionStore()

        self._owns_session = session is None
        self._owns_auth_session = auth_session is None
        self._session = session
        self._auth_session = auth_session
        self.oauth = AsyncOAuthClient(
            client_id=self.oauth_client_id,
            issuer=self.oauth_endpoint,
            session=auth_session,
            request_timeout=self.config.request_timeout,
        )

        self.tokens: TokenSet | None = tokens
        self._scheduled_journal: dict[str, dict[str, Any]] = {}
        self._as_needed_attempts: dict[str, dict[str, Any]] = {}
        self._last_dispense_id: str | None = None
        self._dispense_attempt: dict[str, str] | None = None
        self._store_loaded = False

        self._auth_lock = asyncio.Lock()
        self._state_lock = asyncio.Lock()
        self._as_needed_state_lock = asyncio.Lock()
        self.dispense_lock = asyncio.Lock()

        self.user = AsyncUserAPI(self)
        self.home = AsyncHomeAPI(self)
        self.device = AsyncDeviceAPI(self)
        self.meds = AsyncMedicationAPI(self)
        self.schedule = AsyncScheduleAPI(self)
        self.caregivers = AsyncCaregiverAPI(self)
        self.insights = AsyncInsightsAPI(self)
        self.settings = AsyncSettingsAPI(self)
        self.onboarding = AsyncOnboardingAPI(self)
        self.raw = AsyncRawAPI(self)

    @property
    def ws_url(self) -> str:
        """Return the WebSocket endpoint derived from ``api_url``."""
        return self.api_url.replace("https://", "wss://").rstrip("/") + WS_FRONTEND_PATH

    @property
    def identity(self) -> AccountIdentity:
        """Return the normalized non-secret account identity for persisted state."""
        return AccountIdentity(email=self._email, account_id=self.account_id or "")

    @property
    def device_tz(self) -> tzinfo | None:
        return self._device_tz

    @device_tz.setter
    def device_tz(self, value: tzinfo | None) -> None:
        self._device_tz = value
        if value is not None:
            for sched_str, entry in self._scheduled_journal.items():
                if isinstance(entry, dict) and "expires_at" not in entry:
                    exp = compute_scheduled_expiry(sched_str, device_tz=value)
                    if exp is not None:
                        entry["expires_at"] = exp

    @property
    def dispense_journal(self) -> dict[str, dict[str, Any]]:
        """Return a pruned copy of the scheduled-dose journal."""
        prune_scheduled_journal(self._scheduled_journal, device_tz=self._device_tz)
        return dict(self._scheduled_journal)

    @property
    def as_needed_dispense_attempts(self) -> dict[str, dict[str, Any]]:
        """Return a pruned copy of the as-needed dispense attempt journal."""
        prune_as_needed_attempts(self._as_needed_attempts)
        return dict(self._as_needed_attempts)

    @property
    def as_needed_dispense_pending(self) -> bool:
        """Return whether any PRN request has an unresolved outcome."""
        return has_pending_as_needed_dispense(self._as_needed_attempts)

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                cookie_jar=aiohttp.DummyCookieJar(),
                timeout=aiohttp.ClientTimeout(total=self.config.request_timeout),
            )
        return self._session

    async def __aenter__(self) -> AsyncHeroClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()

    async def close(self) -> None:
        """Close internally owned aiohttp sessions; caller-owned sessions remain open."""
        first: BaseException | None = None
        if self._owns_session and self._session is not None and not self._session.closed:
            try:
                await self._session.close()
            except Exception as err:
                first = err
            finally:
                self._session = None
        if self._owns_auth_session:
            try:
                await self.oauth.close()
            except Exception as err:
                if first is None:
                    first = err
        if first is not None:
            raise first

    # --- Persistence & Journal Management ----------------------------------

    def _require_durable_storage(self, action: str) -> None:
        if not self._persist_tokens or self._ephemeral_default_store:
            raise DispenseJournalError(f"Durable persistent storage is required before {action}")
        if self._deferred_identity_reconcile:
            raise DispenseJournalError(
                "Persisted session identity has not been reconciled; "
                "call initialize() or set account_id before dispensing"
            )

    async def _ensure_reconciled_before_dispense(self) -> None:
        if not self._store_loaded:
            await self.load_persisted_state()
        await self.ensure_auth()
        if self._deferred_identity_reconcile:
            before_account_id = self.account_id
            await self._maybe_discover_account()
            self._ensure_account_ready()
            await self._reconcile_after_account_discovery(before_account_id)
        if self._deferred_identity_reconcile:
            raise DispenseJournalError(
                "Persisted session identity has not been reconciled; "
                "call initialize() or set account_id before dispensing"
            )

    async def load_persisted_state(
        self,
        *,
        force: bool = False,
        preserve_tokens: bool = False,
    ) -> None:
        """Load persisted tokens and dispense journals from the configured store."""
        async with self._state_lock:
            if self._store_loaded and not force:
                return
            if not self._persist_tokens:
                self._store_loaded = True
                return
            saved = await self._store.load()
            if not isinstance(saved, dict):
                self._store_loaded = True
                return
            saved_identity = saved.get("identity")
            expected_identity = self.identity.to_dict()
            # Only bind/restore state when identity matches (or legacy SDK cache has no identity).
            if saved_identity is not None and saved_identity != expected_identity:
                can_defer = (
                    not self.account_id
                    and isinstance(saved_identity, dict)
                    and bool(saved_identity.get("account_id"))
                    and (
                        not expected_identity["email"]
                        or saved_identity.get("email") == expected_identity["email"]
                    )
                )
                self._deferred_identity_reconcile = can_defer
                if can_defer and not preserve_tokens and self.tokens is None:
                    token_data = (
                        saved.get("tokens")
                        if "tokens" in saved
                        else (
                            saved if ("access_token" in saved or "refresh_token" in saved) else None
                        )
                    )
                    if isinstance(token_data, dict):
                        try:
                            loaded_tokens = TokenSet.from_dict(token_data, allow_refresh_only=True)
                            self._assert_cache_context(loaded_tokens)
                            self.tokens = loaded_tokens
                        except (ValueError, TypeError, AuthError):
                            pass
                self._scheduled_journal = {}
                self._as_needed_attempts = {}
                self._store_loaded = True
                return

            self._deferred_identity_reconcile = False
            if not preserve_tokens:
                token_data = (
                    saved.get("tokens")
                    if "tokens" in saved
                    else (saved if ("access_token" in saved or "refresh_token" in saved) else None)
                )
                if isinstance(token_data, dict):
                    try:
                        loaded_tokens = TokenSet.from_dict(token_data, allow_refresh_only=True)
                        self._assert_cache_context(loaded_tokens)
                        self.tokens = loaded_tokens
                    except (ValueError, TypeError, AuthError):
                        pass

            self._scheduled_journal = normalize_scheduled_journal(
                saved.get("dispense_journal"),
                device_tz=self._device_tz,
                legacy_last_dispense_id=saved.get("last_dispense_id"),
                legacy_dispense_attempt=saved.get("dispense_attempt"),
            )
            self._as_needed_attempts = normalize_as_needed_attempts(
                saved.get("as_needed_dispense_attempts")
            )
            prune_scheduled_journal(self._scheduled_journal, device_tz=self._device_tz)
            prune_as_needed_attempts(self._as_needed_attempts)
            self._sync_legacy_markers()
            self._store_loaded = True

    def _sync_legacy_markers(self) -> None:
        self._last_dispense_id, self._dispense_attempt = build_legacy_scheduled_markers(
            self._scheduled_journal
        )

    def build_state_snapshot(self) -> dict[str, Any]:
        """Build a sanitized snapshot of tokens, identity, and dispense journals."""
        state: dict[str, Any] = {"identity": self.identity.to_dict()}
        if self.tokens is not None:
            self._stamp_token_context(self.tokens)
            state["tokens"] = self.tokens.to_dict()
        prune_scheduled_journal(self._scheduled_journal, device_tz=self._device_tz)
        prune_as_needed_attempts(self._as_needed_attempts)
        self._sync_legacy_markers()
        if self._scheduled_journal:
            state["dispense_journal"] = dict(self._scheduled_journal)
        prn = normalize_as_needed_attempts(self._as_needed_attempts)
        if prn:
            state["as_needed_dispense_attempts"] = prn
        if self._last_dispense_id:
            state["last_dispense_id"] = self._last_dispense_id
        if self._dispense_attempt:
            state["dispense_attempt"] = self._dispense_attempt
        return state

    async def _save_state_unlocked(self) -> None:
        if not self._persist_tokens or self._deferred_identity_reconcile:
            return
        await self._store.save(self.build_state_snapshot())

    async def save_persisted_state(self) -> None:
        """Atomically persist tokens and dispense journals to the configured store."""
        if not self._persist_tokens or self._deferred_identity_reconcile:
            return
        async with self._state_lock:
            await self._save_state_unlocked()

    async def _save_as_needed_and_verify(self, expected_records: dict[str, dict[str, Any]]) -> None:
        async with self._state_lock:
            saved = await self._store.load()
            identity_dict = self.identity.to_dict()
            merged = merge_as_needed_records_for_verification(
                saved, expected_records, identity_dict, self.build_state_snapshot()
            )
            await self._store.save(merged)
            verified = await self._store.load()
            self._as_needed_attempts = verify_as_needed_readback(
                verified, expected_records, identity_dict
            )

    def is_scheduled_dispense_blocked(self, scheduled_datetime: str) -> tuple[bool, str | None]:
        """Return ``(blocked, reason)`` for a scheduled dose identifier."""
        reason = scheduled_block_reason(
            self._scheduled_journal, scheduled_datetime, device_tz=self._device_tz
        )
        return (reason is not None, reason)

    def has_unknown_scheduled_dispense(self) -> bool:
        """Return whether the scheduled-dose journal holds an unresolved start."""
        return _has_unknown_scheduled_dispense(self._scheduled_journal)

    def as_needed_dispense_block_reason(self, request_id: str) -> str | None:
        """Return the block reason for ``request_id``, or ``None`` if permitted."""
        return as_needed_block_reason(self._as_needed_attempts, request_id)

    async def mark_scheduled_start_sent(self, scheduled_datetime: str) -> None:
        """Persist ``outcome_unknown`` before sending a scheduled dispense start frame."""
        self._require_durable_storage("a scheduled dispense can start")
        async with self._state_lock:
            previous = self._scheduled_journal.get(scheduled_datetime)
            entry: dict[str, Any] = {"status": "outcome_unknown", "recorded_at": time.time()}
            exp = compute_scheduled_expiry(scheduled_datetime, device_tz=self._device_tz)
            if exp is not None:
                entry["expires_at"] = exp
            self._scheduled_journal[scheduled_datetime] = entry
            try:
                await self._save_state_unlocked()
            except asyncio.CancelledError:
                if previous is None:
                    self._scheduled_journal.pop(scheduled_datetime, None)
                else:
                    self._scheduled_journal[scheduled_datetime] = previous
                raise
            except Exception as err:
                if previous is None:
                    self._scheduled_journal.pop(scheduled_datetime, None)
                else:
                    self._scheduled_journal[scheduled_datetime] = previous
                raise DispenseJournalError(
                    "Could not persist scheduled dispense start state"
                ) from err

    async def mark_scheduled_completed(self, scheduled_datetime: str) -> None:
        """Persist a completed scheduled dispense in the journal."""
        self._require_durable_storage("completing a scheduled dispense")
        async with self._state_lock:
            previous = self._scheduled_journal.get(scheduled_datetime)
            entry: dict[str, Any] = {"status": "completed", "recorded_at": time.time()}
            exp = compute_scheduled_expiry(scheduled_datetime, device_tz=self._device_tz)
            if exp is not None:
                entry["expires_at"] = exp
            self._scheduled_journal[scheduled_datetime] = entry
            try:
                await self._save_state_unlocked()
            except BaseException as err:
                if isinstance(previous, dict) and previous.get("status") in {
                    "start_sent",
                    "outcome_unknown",
                }:
                    self._scheduled_journal[scheduled_datetime] = previous
                else:
                    fallback: dict[str, Any] = {
                        "status": "outcome_unknown",
                        "recorded_at": (
                            previous.get("recorded_at", time.time())
                            if isinstance(previous, dict)
                            else time.time()
                        ),
                    }
                    if exp is not None:
                        fallback["expires_at"] = exp
                    self._scheduled_journal[scheduled_datetime] = fallback
                if isinstance(err, asyncio.CancelledError):
                    raise
                raise DispenseJournalError(
                    "Could not persist scheduled dispense completion"
                ) from err

    async def mark_as_needed_start_sent(self, request_id: str) -> None:
        """Persist a PRN attempt as ``outcome_unknown`` with read-back verification."""
        self._require_durable_storage("a PRN dispense can start")
        if not isinstance(request_id, str) or not request_id:
            raise DispenseJournalError("A PRN request ID is required")

        async with self._as_needed_state_lock:
            prune_as_needed_attempts(self._as_needed_attempts)
            reason = as_needed_block_reason(self._as_needed_attempts, request_id)
            if reason is not None:
                raise DispenseJournalError(f"PRN dispense request is blocked: {reason}")
            self._as_needed_attempts[request_id] = {
                "status": "outcome_unknown",
                "recorded_at": time.time(),
            }
            try:
                await self._save_as_needed_and_verify(
                    {request_id: dict(self._as_needed_attempts[request_id])}
                )
            except asyncio.CancelledError:
                self._as_needed_attempts.pop(request_id, None)
                raise
            except Exception as err:
                self._as_needed_attempts.pop(request_id, None)
                raise DispenseJournalError("Could not persist the PRN dispense attempt") from err

    async def complete_as_needed_dispense(self, request_id: str) -> None:
        """Persist completion for a PRN request and clear pending hold."""
        self._require_durable_storage("completing a PRN dispense")
        if not isinstance(request_id, str) or not request_id:
            raise DispenseJournalError("A PRN request ID is required")

        async with self._as_needed_state_lock:
            existing = self._as_needed_attempts.get(request_id)
            existing_status = existing.get("status") if isinstance(existing, dict) else None
            if isinstance(existing_status, str) and existing_status in {
                "completed",
                "acknowledged",
            }:
                return
            previous_unknown = bool(
                isinstance(existing, dict) and existing.get("status") == "outcome_unknown"
            )
            self._as_needed_attempts[request_id] = {
                "status": "completed",
                "recorded_at": time.time(),
            }
            try:
                await self._save_as_needed_and_verify(
                    {request_id: dict(self._as_needed_attempts[request_id])}
                )
            except BaseException as err:
                self._as_needed_attempts[request_id] = {
                    "status": "outcome_unknown",
                    "recorded_at": (
                        existing.get("recorded_at", time.time())
                        if previous_unknown and isinstance(existing, dict)
                        else time.time()
                    ),
                }
                if isinstance(err, asyncio.CancelledError):
                    raise
                raise DispenseJournalError("Could not persist PRN dispense completion") from err

    async def acknowledge_as_needed_dispense(self) -> bool:
        """Acknowledge unresolved PRN outcomes after manual physical verification."""
        if not self._persist_tokens:
            return False
        async with self._as_needed_state_lock:
            unknowns = {
                request_id: dict(record)
                for request_id, record in self._as_needed_attempts.items()
                if record.get("status") == "outcome_unknown"
            }
            if not unknowns:
                return False
            recorded_at = time.time()
            for request_id in unknowns:
                self._as_needed_attempts[request_id] = {
                    "status": "acknowledged",
                    "recorded_at": recorded_at,
                }
            try:
                await self._save_as_needed_and_verify(
                    {
                        request_id: dict(self._as_needed_attempts[request_id])
                        for request_id in unknowns
                    }
                )
            except asyncio.CancelledError:
                self._as_needed_attempts.update(unknowns)
                raise
            except Exception as err:
                self._as_needed_attempts.update(unknowns)
                raise DispenseJournalError(
                    "Could not persist PRN dispense acknowledgement"
                ) from err
            return True

    # --- Authentication & Discovery ----------------------------------------

    def _expected_credential_context(self) -> tuple[str, str]:
        return (self.oauth_endpoint.rstrip("/"), self.oauth_client_id)

    def _assert_cache_context(self, cached: TokenSet) -> None:
        from .config import DEFAULT_OAUTH_CLIENT_ID, DEFAULT_OAUTH_ENDPOINT

        expected_endpoint, expected_client = self._expected_credential_context()
        cached_endpoint = (
            cached.oauth_endpoint.rstrip("/") if isinstance(cached.oauth_endpoint, str) else None
        )
        cached_client = cached.oauth_client_id
        if cached_endpoint is None and cached_client is None:
            if (
                expected_endpoint != DEFAULT_OAUTH_ENDPOINT
                or expected_client != DEFAULT_OAUTH_CLIENT_ID
            ):
                raise AuthError(
                    "cached credentials lack OAuth context metadata for non-default settings"
                )
            return
        if cached_endpoint != expected_endpoint or cached_client != expected_client:
            raise AuthError("cached credentials belong to a different OAuth configuration")

    def _stamp_token_context(self, tokens: TokenSet) -> None:
        endpoint, client_id = self._expected_credential_context()
        tokens.oauth_endpoint = endpoint
        tokens.oauth_client_id = client_id

    def _credentials(self) -> tuple[str, str] | None:
        if self._email and self._password:
            return self._email, self._password
        if self._use_env:
            return credentials_from_env()
        return None

    async def initialize(self) -> AsyncHeroClient:
        """Load persisted state, ensure valid authentication, and discover account if unset."""
        await self.load_persisted_state()
        await self.login()
        return self

    async def _reconcile_after_account_discovery(self, before_account_id: str | None) -> None:
        if self._deferred_identity_reconcile or (not before_account_id and self.account_id):
            self._deferred_identity_reconcile = False
            await self.load_persisted_state(force=True, preserve_tokens=True)
            await self.save_persisted_state()

    async def login(self) -> TokenSet:
        """Authenticate using explicit tokens, store, env (if enabled), or password."""
        if not self._store_loaded:
            await self.load_persisted_state()
        before_account_id = self.account_id

        if self._use_env:
            env_tokens = tokens_from_env()
            if env_tokens:
                try:
                    env_tokens._validate(allow_refresh_only=True)
                except (ValueError, OverflowError):
                    raise AuthError("Invalid token data") from None
                if env_tokens.access_token and not env_tokens.is_expired(
                    leeway=self._token_refresh_margin
                ):
                    self.tokens = env_tokens
                    await self.save_persisted_state()
                    await self._maybe_discover_account()
                    self._ensure_account_ready()
                    await self._reconcile_after_account_discovery(before_account_id)
                    return self.tokens
                if env_tokens.refresh_token:
                    self.tokens = env_tokens
                    tokens = await self.ensure_auth(force_refresh=True)
                    await self._maybe_discover_account()
                    self._ensure_account_ready()
                    await self._reconcile_after_account_discovery(before_account_id)
                    return tokens

        tokens = await self.ensure_auth()
        await self._maybe_discover_account()
        self._ensure_account_ready()
        await self._reconcile_after_account_discovery(before_account_id)
        return tokens

    async def ensure_auth(
        self,
        *,
        force_refresh: bool = False,
        force_login: bool = False,
    ) -> TokenSet:
        """Return valid tokens under a single coordinated lock."""
        if not self._store_loaded:
            await self.load_persisted_state()

        async with self._auth_lock:
            if (
                not force_refresh
                and not force_login
                and self.tokens is not None
                and self.tokens.access_token
                and not self.tokens.is_expired(leeway=self._token_refresh_margin)
            ):
                try:
                    self.tokens._validate()
                except (ValueError, OverflowError):
                    raise AuthError("Invalid token data") from None
                return self.tokens

            creds = self._credentials()
            try:
                if not force_login and self.tokens is not None and self.tokens.refresh_token:
                    refreshed = await self.oauth.refresh(self.tokens.refresh_token)
                    if not refreshed.refresh_token:
                        refreshed.refresh_token = self.tokens.refresh_token
                    self.tokens = refreshed
                elif creds is not None:
                    email, password = creds
                    self.tokens = await self.oauth.login_with_password(email, password)
                elif self.tokens is not None and not force_refresh:
                    try:
                        self.tokens._validate()
                    except (ValueError, OverflowError):
                        raise AuthError("Invalid token data") from None
                    if self.tokens.expired:
                        raise AuthError("access token expired and cannot be refreshed")
                    return self.tokens
                else:
                    raise AuthError(
                        "No credentials or tokens available. Provide email/password or tokens."
                    )
            except RateLimitError:
                raise
            except AuthError:
                if not force_login and creds is not None:
                    self.tokens = None
                    email, password = creds
                    try:
                        self.tokens = await self.oauth.login_with_password(email, password)
                    except RateLimitError:
                        raise
                    except AuthError:
                        await self.save_persisted_state()
                        raise
                else:
                    raise

            assert self.tokens is not None
            try:
                self.tokens._validate()
            except (ValueError, OverflowError):
                raise AuthError("Invalid token data") from None
            await self.save_persisted_state()
            return self.tokens

    async def execute_with_auth_retry(
        self,
        operation: Callable[[AsyncHeroClient], Awaitable[Any]],
    ) -> Any:
        """Run ``operation`` with coordinated auth and a single refresh/login retry."""
        await self.ensure_auth()
        try:
            return await operation(self)
        except RateLimitError:
            raise
        except AuthError:
            await self.ensure_auth(force_refresh=True)
            return await operation(self)

    async def discover_accounts(self) -> list[dict[str, Any]]:
        """Discover accessible Hero accounts with primary-account status fallback."""
        accounts_payload = await self.caregivers.patient_list()
        accounts = extract_discovered_accounts(accounts_payload)
        if accounts is None:
            raise HeroApiError("Hero returned an invalid account list")
        if not accounts:
            status_payload = await self.user.status()
            accounts = extract_discovered_accounts(accounts_payload, status_payload)
            if accounts is None:
                raise HeroApiError("Hero returned an invalid account list")
        return accounts

    async def _maybe_discover_account(self) -> None:
        if self.account_id:
            self._account_discovery_unresolved = False
            return
        try:
            accounts = await self.discover_accounts()
        except RateLimitError:
            raise
        except (HeroConnectionError, HeroApiError, AuthError, ValueError):
            self._account_discovery_unresolved = True
            return

        ids = [str(a["account_id"]) for a in accounts]
        if len(ids) == 1:
            self.account_id = ids[0]
            self._account_discovery_unresolved = False
        elif len(ids) > 1:
            raise AuthError("Multiple Hero accounts available; set account_id to select one")
        else:
            self._account_discovery_unresolved = True

    def _ensure_account_ready(self) -> None:
        if self.account_id or not self._account_discovery_unresolved:
            return
        raise AuthError(
            "account selection is unresolved after a failed account discovery attempt; "
            "set account_id or retry authentication"
        )

    # --- HTTP Requests -----------------------------------------------------

    async def _auth_headers(self, *, account_id: str | None = None) -> dict[str, str]:
        self._ensure_account_ready()
        tokens = await self.ensure_auth()
        selected = self.account_id if account_id is None else account_id
        return build_cloud_headers(access_token=tokens.access_token, account_id=selected, auth=True)

    async def request_json(
        self,
        method: str,
        path: str,
        *,
        base: str | None = None,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        data: Any = None,
        auth: bool = True,
        account_id: str | None = None,
        headers: dict[str, str] | None = None,
        trailing_slash: bool = True,
    ) -> Any:
        """Send an HTTPS request to HeroCloud/RTM and decode JSON response safely."""
        session = self._get_session()
        req_headers = dict(headers or {})
        url = validate_request_target(
            path,
            base=base or self.api_url,
            trusted_origins=self._trusted_origins,
            auth=auth,
            request_headers=req_headers,
            session_headers=session.headers,
            has_session_cookies=bool(len(session.cookie_jar)),
            has_session_auth=getattr(session, "_default_auth", None) is not None,
            trailing_slash=trailing_slash,
        )
        if auth:
            req_headers = {
                k: v
                for k, v in req_headers.items()
                if k.lower() not in {"authorization", "x-hero-account"}
            }
            req_headers.update(await self._auth_headers(account_id=account_id))
        else:
            base_hdrs = build_cloud_headers(
                account_id="" if account_id == "" else account_id,
                auth=False,
            )
            for k, v in base_hdrs.items():
                req_headers.setdefault(k, v)

        try:
            async with session.request(
                method,
                url,
                params=params,
                json=json_body,
                data=data,
                headers=req_headers,
                allow_redirects=False,
            ) as response:
                if response.status in (401, 403):
                    raise AuthError(f"Hero API returned HTTP {response.status}")
                if response.status == 429:
                    retry_after = parse_retry_after(response.headers.get("Retry-After"))
                    raise RateLimitError(
                        rate_limit_message(429, retry_after=retry_after, where="cloud API"),
                        retry_after=retry_after,
                    )
                if response.status >= 300:
                    raise HeroApiError(f"Hero API request failed with HTTP {response.status}")
                text = await response.text()
                if not text:
                    return None
                try:
                    return json.loads(text)
                except json.JSONDecodeError as err:
                    if "application/json" in response.headers.get("content-type", ""):
                        raise HeroApiError("Hero API returned invalid JSON") from err
                    return text
        except aiohttp.ClientError as err:
            raise HeroConnectionError("Unable to connect to Hero Cloud") from err
        except TimeoutError as err:
            raise HeroConnectionError("Hero Cloud request timed out") from err

    async def get_json(self, path: str, **kwargs: Any) -> Any:
        return await self.request_json("GET", path, **kwargs)

    async def post_json(self, path: str, body: Any = None, **kwargs: Any) -> Any:
        return await self.request_json(
            "POST", path, json_body=body if body is not None else {}, **kwargs
        )

    async def put_json(self, path: str, body: Any = None, **kwargs: Any) -> Any:
        return await self.request_json(
            "PUT", path, json_body=body if body is not None else {}, **kwargs
        )

    async def patch_json(self, path: str, body: Any = None, **kwargs: Any) -> Any:
        return await self.request_json(
            "PATCH", path, json_body=body if body is not None else {}, **kwargs
        )

    # --- Concurrent Snapshot & High-Level Dispensing -----------------------

    async def fetch_snapshot(
        self,
        *,
        today: str | None = None,
        previous_snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Concurrently fetch and normalize the full dispenser snapshot."""
        target_date = today or date.today().isoformat()
        results = await asyncio.gather(
            self.device.check_offline(),
            self.user.status(),
            self.device.last_d2d_config(),
            self.home.doses(),
            self.home.events(),
            self.insights.stats(date=target_date),
            self.meds.pills_by_schedules(),
            self.user.flags(),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException) and not isinstance(result, Exception):
                raise result
        for result in results:
            if isinstance(result, RateLimitError):
                raise result
        for result in results[:-1]:
            if isinstance(result, AuthError):
                raise result
        offline, status, config, doses, events, stats, schedules, flags = results
        for result in (offline, status, config, doses):
            if isinstance(result, BaseException):
                raise result
        validate_snapshot_payloads(offline, status, config, doses)
        assert isinstance(status, dict) and isinstance(config, dict) and isinstance(doses, dict)

        metadata = extract_device_metadata(status)
        if metadata.device_timezone:
            self.device_tz = resolve_schedule_timezone(metadata.device_timezone)

        prior = previous_snapshot or {}
        return {
            "offline": offline,
            "status": status,
            "device_metadata": metadata,
            "vacation_mode": extract_vacation_mode(flags),
            "medications": normalize_medications(config),
            "doses": doses,
            "schedules": (
                schedules
                if isinstance(schedules, dict) and not isinstance(schedules, Exception)
                else None
            ),
            "events": (events if isinstance(events, dict) else prior.get("events", {})),
            "stats": normalize_stats(stats, prior.get("stats")),
        }

    async def dispense_scheduled_ws(
        self,
        scheduled_datetime: str,
        *,
        timeout_seconds: float = 30,
        completion_timeout_seconds: float = 120,
        dry_run: bool = True,
        confirm: bool = False,
        on_start_sent: Callable[[], Awaitable[None] | None] | None = None,
    ) -> dict[str, Any]:
        """Run the low-level scheduled WebSocket state machine under ``dispense_lock``."""
        if not dry_run and not confirm:
            raise DispenseError(
                "Explicit confirmation (confirm=True, dry_run=False) is required to start dispensing"
            )
        do_start = confirm and not dry_run
        if do_start:
            if on_start_sent is None or not callable(on_start_sent):
                raise DispenseJournalError(
                    "A durable journal callback (on_start_sent) is required before starting a live dispense"
                )
            if self.has_unknown_scheduled_dispense() or self.as_needed_dispense_pending:
                raise DispenseError(
                    "Cannot start dispensing while an unresolved dispense outcome is pending"
                )
        async with self.dispense_lock:
            headers = await self._auth_headers()
            assert self.tokens is not None
            return await async_dispense_scheduled_dose(
                session=self._get_session(),
                ws_url=self.ws_url,
                headers=headers,
                access_token=self.tokens.access_token,
                account_id=self.account_id,
                scheduled_datetime=scheduled_datetime,
                timeout_seconds=timeout_seconds,
                completion_timeout_seconds=completion_timeout_seconds,
                dry_run=not do_start,
                on_start_sent=on_start_sent,
            )

    async def dispense_as_needed_ws(
        self,
        hero_pill_id: str | int,
        qty: int,
        *,
        passcode: str | None = None,
        timeout_seconds: float = 30,
        completion_timeout_seconds: float = 120,
        dry_run: bool = True,
        confirm: bool = False,
        on_start_sent: Callable[[], Awaitable[None] | None] | None = None,
    ) -> dict[str, Any]:
        """Run the low-level as-needed WebSocket state machine under ``dispense_lock``."""
        if not dry_run and not confirm:
            raise DispenseError(
                "Explicit confirmation (confirm=True, dry_run=False) is required to start dispensing"
            )
        do_start = confirm and not dry_run
        if do_start:
            if on_start_sent is None or not callable(on_start_sent):
                raise DispenseJournalError(
                    "A durable journal callback (on_start_sent) is required before starting a live dispense"
                )
            if self.has_unknown_scheduled_dispense() or self.as_needed_dispense_pending:
                raise DispenseError(
                    "Cannot start dispensing while an unresolved dispense outcome is pending"
                )
        async with self.dispense_lock:
            headers = await self._auth_headers()
            assert self.tokens is not None
            return await async_dispense_as_needed_dose(
                session=self._get_session(),
                ws_url=self.ws_url,
                headers=headers,
                access_token=self.tokens.access_token,
                account_id=self.account_id,
                hero_pill_id=hero_pill_id,
                qty=qty,
                passcode=passcode,
                timeout_seconds=timeout_seconds,
                completion_timeout_seconds=completion_timeout_seconds,
                dry_run=not do_start,
                on_start_sent=on_start_sent,
            )

    async def dispense(
        self,
        scheduled_datetime: str | None = None,
        *,
        dry_run: bool = True,
        confirm: bool = False,
        timeout_seconds: float = 30,
        completion_timeout_seconds: float = 120,
    ) -> dict[str, Any]:
        """Safety-gated scheduled dispense (defaults to ``dry_run=True`` preflight only)."""
        from datetime import datetime, timezone

        async with self.dispense_lock:
            await self._ensure_reconciled_before_dispense()
            home = await self.home.doses()
            elig = evaluate_dispense_eligibility(
                home if isinstance(home, dict) else None,
                datetime.now(timezone.utc),
                requested=scheduled_datetime,
                journal=self.dispense_journal,
                device_tz=self._device_tz,
                as_needed_dispense_pending=self.as_needed_dispense_pending,
            )
            target = scheduled_datetime or elig.scheduled_datetime
            if not elig.eligible or not target:
                return {
                    "success": False,
                    "status": "not_eligible",
                    "reason": elig.reason,
                    "scheduled_datetime": elig.scheduled_datetime,
                    "window_opens_at": (
                        elig.window_opens_at.isoformat() if elig.window_opens_at else None
                    ),
                    "window_closes_at": (
                        elig.window_closes_at.isoformat() if elig.window_closes_at else None
                    ),
                }
            do_start = confirm and not dry_run
            if do_start:
                self._require_durable_storage("a scheduled dispense can start")
            headers = await self._auth_headers()
            assert self.tokens is not None
            try:
                result = await async_dispense_scheduled_dose(
                    session=self._get_session(),
                    ws_url=self.ws_url,
                    headers=headers,
                    access_token=self.tokens.access_token,
                    account_id=self.account_id,
                    scheduled_datetime=target,
                    timeout_seconds=timeout_seconds,
                    completion_timeout_seconds=completion_timeout_seconds,
                    dry_run=not do_start,
                    on_start_sent=(lambda: self.mark_scheduled_start_sent(target))
                    if do_start
                    else None,
                )
            except DispenseOutcomeUnknown:
                raise
            if do_start and result.get("status") == "completed":
                await self.mark_scheduled_completed(target)
            return result

    async def dispense_as_needed(
        self,
        hero_pill_id: str | int,
        quantity: int = 1,
        *,
        request_id: str | None = None,
        passcode: str | None = None,
        dry_run: bool = True,
        confirm: bool = False,
        timeout_seconds: float = 30,
        completion_timeout_seconds: float = 120,
    ) -> dict[str, Any]:
        """Safety-gated as-needed (PRN) dispense (defaults to ``dry_run=True`` preflight)."""
        async with self.dispense_lock:
            await self._ensure_reconciled_before_dispense()
            req_id = request_id or str(uuid.uuid4())
            if reason := self.as_needed_dispense_block_reason(req_id):
                raise DispenseError(f"As-needed dispense blocked: {reason}")
            if self.has_unknown_scheduled_dispense():
                raise DispenseError("Scheduled dispense outcome is unknown")

            config = await self.device.last_d2d_config()
            if not isinstance(config, dict) or not isinstance(config.get("config"), dict):
                raise DispenseError("Unable to verify dispenser medication inventory")
            medications = normalize_medications(config)
            pill = find_loaded_pill(medications, hero_pill_id)
            if pill is None or not is_as_needed_enabled(pill):
                raise DispenseError("Requested medication is unavailable for as-needed dispensing")

            do_start = confirm and not dry_run
            if do_start:
                self._require_durable_storage("a PRN dispense can start")
            headers = await self._auth_headers()
            assert self.tokens is not None
            result = await async_dispense_as_needed_dose(
                session=self._get_session(),
                ws_url=self.ws_url,
                headers=headers,
                access_token=self.tokens.access_token,
                account_id=self.account_id,
                hero_pill_id=pill["hero_pill_id"],
                qty=quantity,
                passcode=passcode,
                timeout_seconds=timeout_seconds,
                completion_timeout_seconds=completion_timeout_seconds,
                dry_run=not do_start,
                on_start_sent=(lambda: self.mark_as_needed_start_sent(req_id))
                if do_start
                else None,
            )
            if result.get("status") == "completed" and do_start:
                await self.complete_as_needed_dispense(req_id)
            return result
