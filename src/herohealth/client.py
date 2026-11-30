"""HTTP client for Hero cloud + RTM APIs (Android protocol headers)."""

from __future__ import annotations

import os
from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from filelock import FileLock, Timeout as FileLockTimeout

from . import api
from ._json import JSONValue
from ._security import https_origin
from .auth import (
    AuthError,
    OAuthClient,
    RateLimitError,
    TokenSet,
    credentials_from_env,
    raise_if_rate_limited,
    tokens_from_env,
)
from .config import DEFAULT_OAUTH_CLIENT_ID, DEFAULT_OAUTH_ENDPOINT, HeroClientConfig

HERO_CLIENT = "HeroApp;android-33;3.8.6"
OKHTTP_USER_AGENT = "okhttp/4.9.2"


def _with_trailing_slash(path: str) -> str:
    if path.startswith("http") or "?" in path or path.endswith("/"):
        return path
    return path + "/"


class HeroClient:
    """Authenticated HeroConnect cloud client.

    Auth options (first match wins on ``login()``):
      1. ``HERO_ACCESS_TOKEN`` / ``HERO_REFRESH_TOKEN`` in env or ``.env``
      2. Cached ``~/.cache/herohealth/tokens.json`` (refresh if expired)
      3. Password+PKCE via ``HERO_USERNAME``/``HERO_EMAIL`` + ``HERO_PASSWORD``

    Args:
        api_url: Cloud API base URL; defaults to ``HERO_API_URL`` or Hero's cloud.
        rtm_url: RTM base URL; defaults to ``HERO_RTM_URL`` or Hero's RTM service.
        oauth_endpoint: Identity service base URL; defaults to ``HERO_OAUTH_ENDPOINT``.
        oauth_client_id: OAuth client ID, overriding the environment and default.
        token_path: Location of the token cache and dispense lock/journal directory.
        account_id: Account header value; falls back to ``HERO_ACCOUNT_ID``.
        config: Pre-resolved configuration object, overriding other settings.
        http: Optional caller-owned cloud HTTP client.
        auth_http: Optional caller-owned OAuth HTTP client.
        load_dotenv: Load ``.env`` from the working directory when ``config`` is omitted.
        persist_tokens: Persist refreshed tokens to ``token_path`` when true.
        request_timeout: Timeout (seconds) for internally created HTTP clients.

    Configured service origins must use HTTPS. Use as a context manager or call
    :meth:`close` to release internally owned HTTP connections.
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
        load_dotenv: bool = True,
        persist_tokens: bool = True,
        request_timeout: float = 60.0,
    ) -> None:
        self.config = config or HeroClientConfig.from_sources(
            api_url=api_url,
            rtm_url=rtm_url,
            oauth_endpoint=oauth_endpoint,
            oauth_client_id=oauth_client_id,
            token_path=token_path,
            account_id=account_id,
            load_dotenv=load_dotenv,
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
        self._persist_tokens = self.config.persist_tokens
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
                "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 15; sdk_gphone64_arm64 Build/AE3A.240806.036)"
            },
        )
        self.oauth = OAuthClient(
            client_id=self.oauth_client_id,
            issuer=self.oauth_endpoint,
            http=self._auth_http,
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
        return self.api_url.replace("https://", "wss://").rstrip("/") + "/ws/frontend/"

    def dispense(
        self,
        scheduled_datetime: str | None = None,
        *,
        dry_run: bool = True,
        confirm: bool = False,
    ) -> dict:
        """WebSocket dispense. Defaults to dry-run (preflight only).

        Pass ``confirm=True`` (and not dry_run) to send dispense_frontend_start
        when eligibility shows ``time_to_take``.
        """
        from .dispense import DispenseError

        # Serialize the eligibility read, journal update, and start across processes
        # sharing a cache directory. Never send a start if the lock is unavailable.
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        lock = FileLock(str(self.token_path.parent / "dispense.lock"), timeout=1)
        try:
            with lock:
                return self._dispense_locked(scheduled_datetime, dry_run=dry_run, confirm=confirm)
        except FileLockTimeout as err:
            raise DispenseError("another dispense operation is in progress") from err

    def _dispense_locked(
        self,
        scheduled_datetime: str | None,
        *,
        dry_run: bool,
        confirm: bool,
    ) -> dict[str, Any]:
        from datetime import datetime, timezone

        from .dispense import (
            DispenseJournal,
            DispenseOutcomeUnknown,
            check_eligibility,
            dispense_scheduled_dose,
        )

        self.ensure_auth()
        assert self.tokens
        home = self.home.doses()
        journal_path = self.token_path.parent / "dispense_journal.json"
        journal = DispenseJournal(journal_path)
        elig = check_eligibility(home if isinstance(home, dict) else None, journal=journal.load())
        target = scheduled_datetime or elig.scheduled_datetime
        if scheduled_datetime and scheduled_datetime != elig.scheduled_datetime:
            raise ValueError("scheduled_datetime must match the eligible dose")
        if not elig.eligible or not target:
            return {
                "success": False,
                "status": "not_eligible",
                "reason": elig.reason,
                "scheduled_datetime": elig.scheduled_datetime,
                "window_opens_at": elig.window_opens_at.isoformat()
                if elig.window_opens_at
                else None,
                "window_closes_at": elig.window_closes_at.isoformat()
                if elig.window_closes_at
                else None,
            }
        do_start = confirm and not dry_run

        def _mark_start() -> None:
            journal.mark(target, "start_sent", at=datetime.now(timezone.utc).isoformat())

        headers = {
            "accept": "application/json, text/plain, */*",
            "User-Agent": OKHTTP_USER_AGENT,
            "x-hero-client": HERO_CLIENT,
            **self._auth_headers(),
        }
        try:
            result = dispense_scheduled_dose(
                ws_url=self.ws_url,
                headers=headers,
                access_token=self.tokens.access_token,
                account_id=self.account_id,
                scheduled_datetime=target,
                dry_run=not do_start,
                on_start_sent=_mark_start if do_start else None,
            )
        except DispenseOutcomeUnknown as err:
            journal.mark(target, "outcome_unknown", error=str(err))
            raise
        if result.get("status") == "completed":
            journal.mark(target, "completed")
        return result

    # --- auth ---------------------------------------------------------------

    def _expected_credential_context(self) -> tuple[str, str]:
        return (
            self.oauth_endpoint.rstrip("/"),
            self.oauth_client_id,
        )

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
        if requested_refresh != cached.refresh_token:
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
        """Authenticate using environment tokens, the cache, or credentials.

        Raises AuthError if credentials are missing or rejected and
        RateLimitError on HTTP 429. Cached tokens are sensitive.
        """
        del interactive  # password flow replaces browser PKCE
        env_tokens = tokens_from_env()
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

        creds = credentials_from_env()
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

    def _maybe_discover_account(self) -> None:
        if self.account_id:
            self._account_discovery_unresolved = False
            return
        try:
            accounts = self.caregivers.patient_list()
        except RateLimitError:
            raise
        except (httpx.HTTPError, ValueError):
            self._account_discovery_unresolved = True
            return
        ids: list[str] = []
        if isinstance(accounts, list):
            rows = accounts
        elif isinstance(accounts, dict):
            rows = accounts.get("results", [])
        else:
            rows = []
        if not isinstance(rows, list):
            self._account_discovery_unresolved = True
            return
        for row in rows:
            if not isinstance(row, dict):
                self._account_discovery_unresolved = True
                return
            account = row.get("account_id")
            if not isinstance(account, str) or not account.strip():
                self._account_discovery_unresolved = True
                return
            ids.append(account)
        if len(ids) == 1:
            self.account_id = ids[0]
            self._account_discovery_unresolved = False
        elif len(ids) > 1:
            requested = os.getenv("HERO_ACCOUNT_ID", "").strip()
            if requested:
                if requested in ids:
                    self.account_id = requested
                else:
                    raise AuthError("HERO_ACCOUNT_ID does not match any discovered account")
            else:
                raise AuthError(
                    "Multiple Hero accounts available; set HERO_ACCOUNT_ID to select one"
                )
        elif len(ids) == 0 and not os.getenv("HERO_ACCOUNT_ID", "").strip():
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

    def __enter__(self) -> "HeroClient":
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
        """Send a request and return its raw response without status checking.

        Requests are restricted to configured HTTPS origins. Authenticated
        requests require a relative path; account and bearer headers are
        supplied automatically.
        Redirects are returned to the caller and are never followed here.
        """
        base = (base or self.api_url).rstrip("/") + "/"
        parsed = urlsplit(path)
        absolute = bool(parsed.scheme or parsed.netloc or path.startswith("//"))
        if trailing_slash and not absolute:
            path = _with_trailing_slash(path)
        url = path if absolute else base + path.lstrip("/")
        if auth and absolute:
            raise ValueError("authenticated requests require a relative path")
        hdrs = dict(headers or {})
        carries_credentials = auth or any(
            key.lower() in {"authorization", "cookie", "x-hero-account", "proxy-authorization"}
            for key in hdrs
        )
        carries_credentials = (
            carries_credentials
            or bool(self._http.cookies)
            or (self._http.auth is not None)
            or any(
                key.lower() in {"authorization", "cookie", "x-hero-account", "proxy-authorization"}
                for key in self._http.headers
            )
        )
        if https_origin(url) not in self._trusted_origins:
            raise ValueError("requests require a configured HTTPS origin")
        if carries_credentials and any(
            key.lower() == "host" for key in (*hdrs, *self._http.headers)
        ):
            raise ValueError("credential-bearing requests cannot override the Host header")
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
