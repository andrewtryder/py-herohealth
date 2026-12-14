"""Synchronous HTTP and WebSocket client for HeroConnect cloud + RTM APIs."""

from __future__ import annotations

import logging
import os
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from typing import Any

import httpx
from filelock import FileLock, Timeout as FileLockTimeout

from . import api, dispense as _dispense
from ._json import JSONValue
from ._security import https_origin
from .auth import (
    OAuthClient,
    TokenSet,
    _refresh_hash,
    credentials_from_env,
    raise_if_rate_limited,
    tokens_from_env,
)
from .config import DEFAULT_OAUTH_CLIENT_ID, DEFAULT_OAUTH_ENDPOINT, HeroClientConfig
from .dispense import DispenseJournal
from .eligibility import (
    evaluate_dispense_eligibility,
    find_loaded_pill,
    has_unknown_scheduled_dispense,
    is_as_needed_enabled,
)
from .exceptions import (
    AuthError,
    DispenseError,
    DispenseJournalError,
    DispenseOutcomeUnknown,
    RateLimitError,
)
from .journal import (
    as_needed_block_reason,
    compute_scheduled_expiry,
    normalize_as_needed_attempts,
    normalize_scheduled_journal,
    prune_as_needed_attempts,
    prune_scheduled_journal,
)
from .models import normalize_medications
from .protocol import (
    HERO_CLIENT,
    OKHTTP_USER_AGENT,
    WS_FRONTEND_PATH,
    extract_discovered_accounts,
    validate_request_target,
)
from .storage import FileSessionStore, SyncSessionStore

_LOGGER = logging.getLogger(__name__)


class HeroClient:
    """Synchronous authenticated HeroConnect cloud client.

    Auth options (first match wins on ``login()``):
      1. ``HERO_ACCESS_TOKEN`` / ``HERO_REFRESH_TOKEN`` in env or ``.env`` (when ``use_env=True``)
      2. Cached ``~/.cache/herohealth/tokens.json`` (refresh if expired)
      3. Password+PKCE via ``HERO_USERNAME``/``HERO_EMAIL`` + ``HERO_PASSWORD``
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
        config: HeroClientConfig | None = None,
        http: httpx.Client | None = None,
        auth_http: httpx.Client | None = None,
        store: SyncSessionStore | None = None,
        load_dotenv: bool = True,
        use_env: bool = True,
        persist_tokens: bool = True,
        request_timeout: float = 60.0,
        device_tz: tzinfo | None = None,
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
        self._trusted_origins = {https_origin(self.api_url), https_origin(self.rtm_url)}
        self.oauth_client_id = self.config.oauth_client_id
        self.token_path = self.config.token_path
        self.account_id = self.config.account_id
        self._use_env = self.config.use_env
        self._persist_tokens = self.config.persist_tokens
        self._store: SyncSessionStore | None = store
        self._device_tz: tzinfo | None = device_tz
        self._account_discovery_unresolved = False
        self.tokens: TokenSet | None = None
        self._owns_http = http is None
        self._owns_auth_http = auth_http is None
        timeout = self.config.request_timeout
        self._http = http or httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            headers={
                "accept": "application/json, text/plain, */*",
                "User-Agent": OKHTTP_USER_AGENT,
                "x-hero-client": HERO_CLIENT,
            },
        )
        self._auth_http = auth_http or httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            headers={
                "User-Agent": (
                    "Dalvik/2.1.0 (Linux; U; Android 15; sdk_gphone64_arm64 Build/AE3A.240806.036)"
                )
            },
        )
        self.oauth = OAuthClient(
            client_id=self.oauth_client_id,
            issuer=self.oauth_endpoint,
            http=self._auth_http,
            request_timeout=timeout,
        )
        self.user = api.UserAPI(self)
        self.home = api.HomeAPI(self)
        self.device = api.DeviceAPI(self)
        self.meds = api.MedicationAPI(self)
        self.schedule = api.ScheduleAPI(self)
        self.caregivers = api.CaregiverAPI(self)
        self.insights = api.InsightsAPI(self)
        self.settings = api.SettingsAPI(self)
        self.onboarding = api.OnboardingAPI(self)
        self.raw = api.RawAPI(self)

    @property
    def ws_url(self) -> str:
        """Return the WebSocket endpoint derived from the API URL."""
        return self.api_url.replace("https://", "wss://").rstrip("/") + WS_FRONTEND_PATH

    @contextmanager
    def _dispense_file_lock(self) -> Iterator[None]:
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        lock = FileLock(str(self.token_path.parent / "dispense.lock"), timeout=1)
        try:
            with lock:
                yield
        except FileLockTimeout as err:
            raise DispenseError("another dispense operation is in progress") from err

    def dispense(
        self,
        scheduled_datetime: str | None = None,
        *,
        dry_run: bool = True,
        confirm: bool = False,
        timeout_seconds: float = 30,
        completion_timeout_seconds: float = 120,
    ) -> dict[str, Any]:
        """WebSocket scheduled-dose dispense. Defaults to dry-run (preflight only).

        Pass ``confirm=True`` and ``dry_run=False`` to send ``dispense_frontend_start``
        when eligibility shows ``time_to_take``.
        """
        with self._dispense_file_lock():
            return self._dispense_locked(
                scheduled_datetime,
                dry_run=dry_run,
                confirm=confirm,
                timeout_seconds=timeout_seconds,
                completion_timeout_seconds=completion_timeout_seconds,
            )

    def _account_scope_key(self) -> str:
        return (self.account_id or "").strip() or "__default__"

    def _require_durable_storage(self, action: str) -> None:
        if not self._persist_tokens:
            raise DispenseJournalError(f"Persistent storage is required before {action}")

    def _prn_store(self) -> SyncSessionStore:
        if self._store is not None:
            return self._store
        return FileSessionStore(self.token_path.parent / "as_needed_journal.json")

    def _scheduled_journal_path(self) -> Path:
        return self.token_path.parent / "dispense_journal.json"

    def _load_scheduled_journal(self) -> dict[str, dict[str, Any]]:
        scope_key = self._account_scope_key()
        if self._store is not None:
            saved = self._store.load()
            if not isinstance(saved, dict):
                return {}
            accounts = saved.get("accounts")
            if isinstance(accounts, dict):
                acct_data = accounts.get(scope_key)
                raw = acct_data.get("dispense_journal") if isinstance(acct_data, dict) else None
            else:
                raw = saved.get("dispense_journal")
            journal = normalize_scheduled_journal(raw, device_tz=self._device_tz)
            prune_scheduled_journal(journal, device_tz=self._device_tz)
            return journal

        raw_file = DispenseJournal(self._scheduled_journal_path()).load()
        accounts = raw_file.get("accounts")
        if isinstance(accounts, dict):
            raw_scoped = accounts.get(scope_key)
            if not isinstance(raw_scoped, dict):
                raw_scoped = {k: v for k, v in raw_file.items() if k != "accounts"}
        else:
            raw_scoped = raw_file
        journal = normalize_scheduled_journal(raw_scoped, device_tz=self._device_tz)
        prune_scheduled_journal(journal, device_tz=self._device_tz)
        return journal

    def _mark_scheduled_journal(self, scheduled_datetime: str, status: str, **extra: Any) -> None:
        self._require_durable_storage("a scheduled dispense can be recorded")
        scope_key = self._account_scope_key()
        now_ts = time.time()
        entry: dict[str, Any] = {"status": status, "recorded_at": now_ts, **extra}
        exp = compute_scheduled_expiry(scheduled_datetime, device_tz=self._device_tz)
        if exp is not None:
            entry["expires_at"] = exp

        if self._store is not None:
            saved = self._store.load()
            state = dict(saved) if isinstance(saved, dict) else {}
            accounts = state.get("accounts")
            accounts_map = dict(accounts) if isinstance(accounts, dict) else {}
            acct_state = (
                dict(accounts_map[scope_key])
                if isinstance(accounts_map.get(scope_key), dict)
                else {}
            )
            journal = normalize_scheduled_journal(
                acct_state.get("dispense_journal"), device_tz=self._device_tz
            )
            journal[scheduled_datetime] = entry
            prune_scheduled_journal(journal, device_tz=self._device_tz)
            acct_state["dispense_journal"] = journal
            accounts_map[scope_key] = acct_state
            state["accounts"] = accounts_map
            self._store.save(state)
            return

        journal_file = DispenseJournal(self._scheduled_journal_path())
        raw_file = journal_file.load()
        accounts = raw_file.get("accounts")
        accounts_map = dict(accounts) if isinstance(accounts, dict) else {}
        existing_scoped = accounts_map.get(scope_key)
        if not isinstance(existing_scoped, dict):
            existing_scoped = {k: v for k, v in raw_file.items() if k != "accounts"}
        journal = normalize_scheduled_journal(existing_scoped, device_tz=self._device_tz)
        journal[scheduled_datetime] = entry
        prune_scheduled_journal(journal, device_tz=self._device_tz)
        accounts_map[scope_key] = journal
        journal_file.save({"accounts": accounts_map})

    def _load_prn_attempts(self) -> dict[str, dict[str, Any]]:
        saved = self._prn_store().load()
        if not saved:
            return {}
        scope_key = self._account_scope_key()
        accounts = saved.get("accounts")
        if isinstance(accounts, dict):
            acct_data = accounts.get(scope_key)
            if isinstance(acct_data, dict):
                raw = acct_data.get("as_needed_dispense_attempts")
            else:
                raw = saved.get("as_needed_dispense_attempts")
        else:
            raw = saved.get("as_needed_dispense_attempts")
        attempts = normalize_as_needed_attempts(raw)
        prune_as_needed_attempts(attempts)
        return attempts

    def _save_prn_attempts(
        self,
        attempts: dict[str, dict[str, Any]],
        *,
        verify_keys: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        prune_as_needed_attempts(attempts)
        scope_key = self._account_scope_key()
        store = self._prn_store()
        saved = store.load()
        state = dict(saved) if isinstance(saved, dict) else {}
        accounts = state.get("accounts")
        accounts_map = dict(accounts) if isinstance(accounts, dict) else {}
        acct_state = (
            dict(accounts_map[scope_key]) if isinstance(accounts_map.get(scope_key), dict) else {}
        )
        acct_state["as_needed_dispense_attempts"] = dict(attempts)
        accounts_map[scope_key] = acct_state
        state["accounts"] = accounts_map
        state.pop("as_needed_dispense_attempts", None)
        store.save(state)
        if verify_keys:
            reloaded = store.load()
            if not isinstance(reloaded, dict):
                raise DispenseJournalError("PRN storage verification failed")
            reloaded_accts = reloaded.get("accounts")
            if not isinstance(reloaded_accts, dict) or not isinstance(
                reloaded_accts.get(scope_key), dict
            ):
                raise DispenseJournalError("PRN storage verification failed")
            reloaded_attempts = reloaded_accts[scope_key].get("as_needed_dispense_attempts")
            if not isinstance(reloaded_attempts, dict):
                raise DispenseJournalError("PRN storage verification failed")
            for req_id, expected in verify_keys.items():
                if reloaded_attempts.get(req_id) != expected:
                    raise DispenseJournalError("PRN storage verification failed")

    def _dispense_locked(
        self,
        scheduled_datetime: str | None,
        *,
        dry_run: bool,
        confirm: bool,
        timeout_seconds: float,
        completion_timeout_seconds: float,
    ) -> dict[str, Any]:
        self.ensure_auth()
        assert self.tokens
        home = self.home.doses()
        scheduled_journal = self._load_scheduled_journal()
        prn_attempts = self._load_prn_attempts()
        elig = evaluate_dispense_eligibility(
            home if isinstance(home, dict) else None,
            datetime.now(timezone.utc),
            requested=scheduled_datetime,
            journal=scheduled_journal,
            device_tz=self._device_tz,
            as_needed_dispense_pending=bool(
                any(r.get("status") == "outcome_unknown" for r in prn_attempts.values())
            ),
        )
        target = scheduled_datetime or elig.scheduled_datetime
        if not elig.eligible or not target:
            return {
                "success": False,
                "status": "not_eligible",
                "reason": elig.reason,
                "scheduled_datetime": elig.scheduled_datetime,
                "window_opens_at": elig.window_opens_at.isoformat()
                if elig.window_opens_at
                else None,
                "window_closes_at": (
                    elig.window_closes_at.isoformat() if elig.window_closes_at else None
                ),
            }
        do_start = confirm and not dry_run
        if do_start:
            self._require_durable_storage("a scheduled dispense can start")

        def _mark_start() -> None:
            self._mark_scheduled_journal(
                target, "start_sent", at=datetime.now(timezone.utc).isoformat()
            )

        headers = {
            "accept": "application/json, text/plain, */*",
            "User-Agent": OKHTTP_USER_AGENT,
            "x-hero-client": HERO_CLIENT,
            **self._auth_headers(),
        }
        try:
            result = _dispense.dispense_scheduled_dose(
                ws_url=self.ws_url,
                headers=headers,
                access_token=self.tokens.access_token,
                account_id=self.account_id,
                scheduled_datetime=target,
                timeout_seconds=timeout_seconds,
                completion_timeout_seconds=completion_timeout_seconds,
                dry_run=not do_start,
                on_start_sent=_mark_start if do_start else None,
            )
        except DispenseOutcomeUnknown as err:
            try:
                self._mark_scheduled_journal(target, "outcome_unknown", error=str(err))
            except DispenseJournalError as jerr:
                _LOGGER.warning("Failed to update scheduled outcome_unknown note: %s", jerr)
            raise
        if do_start and result.get("status") == "completed":
            self._mark_scheduled_journal(target, "completed")
        return result

    def dispense_as_needed(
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
        """Safety-gated as-needed (PRN) WebSocket dispense. Defaults to ``dry_run=True``."""
        with self._dispense_file_lock():
            return self._dispense_as_needed_locked(
                hero_pill_id,
                quantity,
                request_id=request_id,
                passcode=passcode,
                dry_run=dry_run,
                confirm=confirm,
                timeout_seconds=timeout_seconds,
                completion_timeout_seconds=completion_timeout_seconds,
            )

    def _dispense_as_needed_locked(
        self,
        hero_pill_id: str | int,
        quantity: int,
        *,
        request_id: str | None,
        passcode: str | None,
        dry_run: bool,
        confirm: bool,
        timeout_seconds: float,
        completion_timeout_seconds: float,
    ) -> dict[str, Any]:
        self.ensure_auth()
        assert self.tokens
        req_id = request_id or str(uuid.uuid4())
        attempts = self._load_prn_attempts()
        if reason := as_needed_block_reason(attempts, req_id):
            raise DispenseError(f"As-needed dispense blocked: {reason}")
        scheduled_journal = self._load_scheduled_journal()
        if has_unknown_scheduled_dispense(scheduled_journal):
            raise DispenseError("Scheduled dispense outcome is unknown")

        config = self.device.last_d2d_config()
        if not isinstance(config, dict) or not isinstance(config.get("config"), dict):
            raise DispenseError("Unable to verify dispenser medication inventory")
        medications = normalize_medications(config)
        pill = find_loaded_pill(medications, hero_pill_id)
        if pill is None or not is_as_needed_enabled(pill):
            raise DispenseError("Requested medication is unavailable for as-needed dispensing")

        do_start = confirm and not dry_run
        if do_start:
            self._require_durable_storage("a PRN dispense can start")

        def _mark_start() -> None:
            current = self._load_prn_attempts()
            if reason := as_needed_block_reason(current, req_id):
                raise DispenseJournalError(f"PRN dispense request is blocked: {reason}")
            record = {"status": "outcome_unknown", "recorded_at": time.time()}
            current[req_id] = record
            self._save_prn_attempts(current, verify_keys={req_id: record})

        headers = {
            "accept": "application/json, text/plain, */*",
            "User-Agent": OKHTTP_USER_AGENT,
            "x-hero-client": HERO_CLIENT,
            **self._auth_headers(),
        }
        result = _dispense.dispense_as_needed_dose(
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
            on_start_sent=_mark_start if do_start else None,
        )
        if do_start and result.get("status") == "completed":
            current = self._load_prn_attempts()
            record = {"status": "completed", "recorded_at": time.time()}
            current[req_id] = record
            self._save_prn_attempts(current, verify_keys={req_id: record})
        return result

    def acknowledge_as_needed_dispense(self) -> bool:
        """Acknowledge unresolved PRN outcomes after manual physical verification."""
        if not self._persist_tokens and self._store is None:
            return False
        with self._dispense_file_lock():
            attempts = self._load_prn_attempts()
            unknowns = [
                req_id
                for req_id, record in attempts.items()
                if record.get("status") == "outcome_unknown"
            ]
            if not unknowns:
                return False
            now_ts = time.time()
            expected: dict[str, dict[str, Any]] = {}
            for req_id in unknowns:
                record = {"status": "acknowledged", "recorded_at": now_ts}
                attempts[req_id] = record
                expected[req_id] = record
            self._save_prn_attempts(attempts, verify_keys=expected)
            return True

    # --- auth ---------------------------------------------------------------

    def _expected_credential_context(self) -> tuple[str, str]:
        return (self.oauth_endpoint.rstrip("/"), self.oauth_client_id)

    def _assert_cache_context(self, cached: TokenSet) -> None:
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

    def _assert_cache_session(self, cached: TokenSet, *, requested_refresh: str | None) -> None:
        """Reject cache adopt when the caller's refresh token is for a different session."""
        if not requested_refresh or not cached.refresh_token:
            return
        if requested_refresh == cached.refresh_token:
            return
        req_hash = _refresh_hash(requested_refresh)
        if cached.previous_refresh_hash and req_hash == cached.previous_refresh_hash:
            return
        raise AuthError("cached credentials belong to a different credential session")

    def _stamp_token_context(self) -> None:
        if self.tokens is None:
            return
        endpoint, client_id = self._expected_credential_context()
        self.tokens.oauth_endpoint = endpoint
        self.tokens.oauth_client_id = client_id

    def _save_tokens(self) -> None:
        if not self._persist_tokens or self.tokens is None:
            return
        self._stamp_token_context()
        if self.token_path.exists():
            cached = TokenSet.load(self.token_path)
            self._assert_cache_context(cached)
            if (
                self.tokens.expires_at is not None
                and cached.expires_at is not None
                and cached.expires_at > self.tokens.expires_at
                and not cached.expired
            ):
                self.tokens = cached
                return
        self.tokens.save(self.token_path)

    @contextmanager
    def _auth_refresh_lock(self) -> Iterator[None]:
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        lock = FileLock(str(self.token_path.parent / "auth.lock"), timeout=30)
        try:
            with lock:
                yield
        except FileLockTimeout as err:
            raise AuthError("another client is refreshing credentials") from err

    def _refresh_tokens_locked(self, refresh_token: str) -> TokenSet:
        with self._auth_refresh_lock():
            if self.token_path.exists():
                cached = TokenSet.load(self.token_path)
                self._assert_cache_context(cached)
                if cached.access_token and not cached.expired:
                    self._assert_cache_session(cached, requested_refresh=refresh_token)
                    self.tokens = cached
                    return cached
                if cached.refresh_token:
                    refresh_token = cached.refresh_token
            self.tokens = self.oauth.refresh(refresh_token)
            if (
                self.tokens.refresh_token
                and self.tokens.refresh_token != refresh_token
                and not self.tokens.previous_refresh_hash
            ):
                self.tokens.previous_refresh_hash = _refresh_hash(refresh_token)
            self._stamp_token_context()
            if self.token_path.exists():
                existing = TokenSet.load(self.token_path)
                self._assert_cache_context(existing)
                if (
                    self.tokens.expires_at is not None
                    and existing.expires_at is not None
                    and existing.expires_at > self.tokens.expires_at
                    and not existing.expired
                ):
                    self.tokens = existing
                    return self.tokens
            if self._persist_tokens and self.tokens is not None:
                self.tokens.save(self.token_path)
            return self.tokens

    def login(self, *, interactive: bool = False) -> TokenSet:
        """Authenticate using environment tokens, the cache, or credentials."""
        del interactive
        env_tokens = tokens_from_env() if self._use_env else None
        if env_tokens:
            try:
                env_tokens._validate(allow_refresh_only=True)
            except (ValueError, OverflowError):
                raise AuthError("Invalid token data") from None
        if env_tokens and env_tokens.access_token and not env_tokens.expired:
            self.tokens = env_tokens
            self._save_tokens()
            self._maybe_discover_account()
            self._ensure_account_ready()
            return self.tokens
        if env_tokens and env_tokens.refresh_token:
            self.tokens = self._refresh_tokens_locked(env_tokens.refresh_token)
            self._maybe_discover_account()
            self._ensure_account_ready()
            return self.tokens
        if self.token_path.exists():
            cached = TokenSet.load(self.token_path)
            self._assert_cache_context(cached)
            if cached.refresh_token and (not cached.access_token or cached.expired):
                self.tokens = self._refresh_tokens_locked(cached.refresh_token)
                self._maybe_discover_account()
                self._ensure_account_ready()
                return self.tokens
            if cached.access_token and not cached.expired:
                self.tokens = cached
                self._maybe_discover_account()
                self._ensure_account_ready()
                return self.tokens

        creds = credentials_from_env() if self._use_env else None
        if creds:
            email, password = creds
            self.tokens = self.oauth.login_with_password(email, password)
            self._save_tokens()
            self._maybe_discover_account()
            self._ensure_account_ready()
            return self.tokens

        raise AuthError(
            "No credentials or tokens available. Set HERO_USERNAME/HERO_EMAIL + "
            "HERO_PASSWORD in .env, or provide HERO_REFRESH_TOKEN."
        )

    def discover_accounts(self) -> list[dict[str, Any]] | None:
        """Discover accounts from caregiver-patient-list with primary-account status fallback."""
        accounts_payload = self.caregivers.patient_list()
        accounts = extract_discovered_accounts(accounts_payload)
        if accounts is None:
            return None
        if not accounts and self.tokens is not None:
            status_payload = self.user.status()
            return extract_discovered_accounts(accounts_payload, status_payload)
        return accounts

    def _maybe_discover_account(self) -> None:
        if self.account_id:
            self._account_discovery_unresolved = False
            return
        try:
            accounts = self.discover_accounts()
        except RateLimitError:
            raise
        except (httpx.HTTPError, ValueError):
            self._account_discovery_unresolved = True
            return
        if accounts is None:
            self._account_discovery_unresolved = True
            return
        ids = [str(row["account_id"]) for row in accounts]
        requested = os.getenv("HERO_ACCOUNT_ID", "").strip() if self._use_env else ""
        if len(ids) == 1:
            self.account_id = ids[0]
            self._account_discovery_unresolved = False
        elif len(ids) > 1:
            if requested:
                if requested in ids:
                    self.account_id = requested
                else:
                    raise AuthError("HERO_ACCOUNT_ID does not match any discovered account")
            else:
                raise AuthError(
                    "Multiple Hero accounts available; set HERO_ACCOUNT_ID to select one"
                )
        elif len(ids) == 0 and not requested:
            self._account_discovery_unresolved = True
        else:
            self._account_discovery_unresolved = False

    def _ensure_account_ready(self) -> None:
        if self.account_id or not self._account_discovery_unresolved:
            return
        raise AuthError(
            "account selection is unresolved after a failed account discovery attempt; "
            "set HERO_ACCOUNT_ID or retry authentication"
        )

    def ensure_auth(self) -> TokenSet:
        """Return valid tokens, logging in or refreshing as needed."""
        if self.tokens is None:
            tokens = self.login()
            self._ensure_account_ready()
            return tokens
        try:
            self.tokens._validate(allow_refresh_only=True)
        except (ValueError, OverflowError):
            raise AuthError("Invalid token data") from None
        if self.tokens.refresh_token and (not self.tokens.access_token or self.tokens.expired):
            self.tokens = self._refresh_tokens_locked(self.tokens.refresh_token)
        if self.tokens.expired:
            raise AuthError("access token expired and cannot be refreshed")
        if not self.tokens.access_token:
            raise AuthError("missing access_token")
        self._ensure_account_ready()
        return self.tokens

    def close(self) -> None:
        """Close internally owned HTTP clients and release their connections."""
        first: BaseException | None = None
        if self._owns_http:
            try:
                self._http.close()
            except Exception as err:
                first = err
        if self._owns_auth_http:
            try:
                self._auth_http.close()
            except Exception as err:
                if first is None:
                    first = err
        self.oauth.close()
        if first is not None:
            raise first

    def __enter__(self) -> HeroClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    # --- HTTP ---------------------------------------------------------------

    def _auth_headers(self, *, account_id: str | None = None) -> dict[str, str]:
        tokens = self.ensure_auth()
        headers = {"authorization": f"Bearer {tokens.access_token}"}
        selected = self.account_id if account_id is None else account_id
        if selected:
            headers["x-hero-account"] = selected
        return headers

    def request(
        self,
        method: str,
        path: str,
        *,
        base: str | None = None,
        params: dict[str, Any] | None = None,
        json: Any = None,
        data: Any = None,
        auth: bool = True,
        account_id: str | None = None,
        headers: dict[str, str] | None = None,
        trailing_slash: bool = True,
    ) -> httpx.Response:
        """Send a request and return its raw response without status checking."""
        hdrs = dict(headers or {})
        url = validate_request_target(
            path,
            base=base or self.api_url,
            trusted_origins=self._trusted_origins,
            auth=auth,
            request_headers=hdrs,
            session_headers=self._http.headers,
            has_session_cookies=bool(self._http.cookies),
            has_session_auth=self._http.auth is not None,
            trailing_slash=trailing_slash,
        )
        if auth:
            hdrs = {
                key: value
                for key, value in hdrs.items()
                if key.lower() not in {"authorization", "x-hero-account"}
            }
            hdrs.update(self._auth_headers(account_id=account_id))
        return self._http.request(
            method, url, params=params, json=json, data=data, headers=hdrs, follow_redirects=False
        )

    def get_json(self, path: str, **kwargs: Any) -> JSONValue:
        """Send GET; raise RateLimitError on 429 or httpx.HTTPStatusError on errors."""
        r = self.request("GET", path, **kwargs)
        return self._response_value(r, expect_json=True)

    def post_json(self, path: str, body: Any = None, **kwargs: Any) -> JSONValue:
        """Send POST; raise RateLimitError on 429 or httpx.HTTPStatusError on errors."""
        r = self.request("POST", path, json=body if body is not None else {}, **kwargs)
        return self._response_value(r)

    def put_json(self, path: str, body: Any = None, **kwargs: Any) -> JSONValue:
        """Send PUT; raise RateLimitError on 429 or httpx.HTTPStatusError on errors."""
        r = self.request("PUT", path, json=body if body is not None else {}, **kwargs)
        return self._response_value(r)

    def patch_json(self, path: str, body: Any = None, **kwargs: Any) -> JSONValue:
        """Send PATCH; raise RateLimitError on 429 or httpx.HTTPStatusError on errors."""
        r = self.request("PATCH", path, json=body if body is not None else {}, **kwargs)
        return self._response_value(r)

    @classmethod
    def _response_value(cls, response: httpx.Response, *, expect_json: bool = False) -> JSONValue:
        cls._raise(response)
        if not response.content:
            return None
        if expect_json or "application/json" in response.headers.get("content-type", ""):
            return response.json()
        return response.text

    @staticmethod
    def _raise(r: httpx.Response) -> None:
        raise_if_rate_limited(r, where="cloud API")
        if r.status_code >= 300:
            raise httpx.HTTPStatusError(
                f"Hero API returned HTTP {r.status_code}",
                request=r.request,
                response=r,
            )
