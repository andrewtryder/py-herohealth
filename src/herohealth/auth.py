"""Observed Hero mobile authentication protocol (sync httpx and async aiohttp).

Password login is NOT the OAuth resource-owner grant. The app:
  1. GET /login/?redirect_uri=heroapp://auth&PKCE...
  2. POST email/password with action=app-login-with-otp
  3. Follows 302 to heroapp://auth?code=...
  4. Exchanges the code at /o/token/
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import aiohttp
import httpx

from ._security import https_origin
from ._storage import write_private_text
from .exceptions import AuthError, HeroApiError, HeroConnectionError, RateLimitError
from .protocol import (
    ANDROID_USER_AGENT,
    DEFAULT_CLIENT_ID,
    DEFAULT_ISSUER,
    DEFAULT_REDIRECT_URI,
    META_PATH,
    OAUTH_CREDENTIAL_ERRORS,
    build_code_exchange_form,
    build_login_form,
    build_login_url,
    build_refresh_form,
    extract_oauth_error_code,
    generate_pkce_verifier,
    parse_callback,
    parse_login_fields,
    parse_retry_after,
    pkce_challenge,
    rate_limit_message,
    validate_login_destination,
)


def raise_if_rate_limited(resp: httpx.Response, *, where: str) -> None:
    """Raise :class:`RateLimitError` when an httpx response returns HTTP 429."""
    if resp.status_code != 429:
        return
    retry_after = parse_retry_after(resp.headers.get("Retry-After"))
    raise RateLimitError(
        rate_limit_message(429, retry_after=retry_after, where=where),
        retry_after=retry_after,
    )


def _refresh_hash(refresh_token: str | None) -> str | None:
    if not refresh_token:
        return None
    return hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()


@dataclass
class TokenSet:
    """OAuth tokens and expiration time in Unix seconds.

    Treat saved token data as secret. Supports both SDK ``expires_at`` metadata
    and ``expires_in`` + ``created_at`` fields used by downstream integrations.
    """

    access_token: str = field(repr=False)
    refresh_token: str | None = field(default=None, repr=False)
    token_type: str = "Bearer"
    expires_at: float | None = None
    scope: str | None = None
    oauth_endpoint: str | None = field(default=None, repr=False)
    oauth_client_id: str | None = field(default=None, repr=False)
    raw: dict[str, Any] | None = field(default=None, repr=False)
    expires_in: int | None = None
    created_at: float | None = None
    previous_refresh_hash: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if (
            self.expires_at is None
            and self.expires_in is not None
            and self.created_at is not None
            and not isinstance(self.expires_in, bool)
            and not isinstance(self.created_at, bool)
            and math.isfinite(float(self.created_at))
            and math.isfinite(float(self.expires_in))
        ):
            self.expires_at = float(self.created_at) + float(self.expires_in)

    @property
    def expired(self) -> bool:
        """Return whether the access token is expired or within 60s of expiration."""
        return self.is_expired(leeway=60.0)

    def is_expired(self, *, leeway: float = 60.0) -> bool:
        """Return whether the access token is expired or within ``leeway`` seconds."""
        if self.expires_at is not None:
            return time.time() >= (self.expires_at - leeway)
        if self.created_at is not None and self.expires_in is not None:
            return time.time() >= (float(self.created_at) + float(self.expires_in) - leeway)
        return False

    def to_dict(self) -> dict[str, Any]:
        """Serialize token data to a JSON-compatible dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        allow_refresh_only: bool = True,
    ) -> TokenSet:
        """Construct and validate a :class:`TokenSet` from a serialized dictionary."""
        if not isinstance(data, dict):
            raise ValueError("token data must be a dictionary")
        working = dict(data)
        if "access_token" not in working and working.get("refresh_token"):
            working["access_token"] = ""
        if (
            "expires_at" not in working
            and "expires_in" in working
            and "created_at" in working
            and not isinstance(working["expires_in"], bool)
            and not isinstance(working["created_at"], bool)
        ):
            created_at = float(working["created_at"])
            expires_in = int(working["expires_in"])
            if expires_in <= 0 or not math.isfinite(created_at):
                raise ValueError("token timing is invalid")
            working["expires_at"] = created_at + expires_in
            working["expires_in"] = expires_in
            working["created_at"] = created_at
        allowed = {f.name for f in fields(cls)}
        token = cls(**{key: working[key] for key in working if key in allowed})
        token._validate(allow_refresh_only=allow_refresh_only)
        return token

    def save(self, path: Path) -> None:
        """Save tokens to a private file at ``path``."""
        try:
            write_private_text(path, json.dumps(self.to_dict(), indent=2))
        except OSError as err:
            raise AuthError("Unable to persist cached token data") from err

    @classmethod
    def load(cls, path: Path) -> TokenSet:
        """Load tokens from a saved token file."""
        try:
            try:
                raw = path.read_text()
            except OSError as err:
                raise AuthError("Unable to read cached token data") from err
            data = json.loads(raw)
            return cls.from_dict(data, allow_refresh_only=True)
        except json.JSONDecodeError:
            raise AuthError("Invalid cached token data") from None
        except (ValueError, TypeError, OverflowError):
            raise AuthError("Invalid cached token data") from None

    def _validate(self, *, allow_refresh_only: bool = False) -> None:
        if (
            not isinstance(self.access_token, str)
            or (not self.access_token.strip() and not (allow_refresh_only and self.refresh_token))
            or any(ord(char) < 32 or ord(char) == 127 for char in self.access_token)
        ):
            raise ValueError("invalid access token")
        if self.refresh_token is not None and (
            not isinstance(self.refresh_token, str)
            or (self.refresh_token == "" and not allow_refresh_only)
            or (self.refresh_token != "" and not self.refresh_token.strip())
            or any(ord(char) < 32 or ord(char) == 127 for char in self.refresh_token)
        ):
            raise ValueError("invalid refresh token")
        if self.refresh_token == "":
            self.refresh_token = None
        if not isinstance(self.token_type, str) or self.token_type.lower() != "bearer":
            raise ValueError("invalid token type")
        if self.scope is not None and not isinstance(self.scope, str):
            raise ValueError("invalid scope")
        if self.raw is not None and not isinstance(self.raw, dict):
            raise ValueError("invalid raw token data")
        if self.expires_at is not None and (
            isinstance(self.expires_at, bool)
            or not isinstance(self.expires_at, (int, float))
            or not math.isfinite(self.expires_at)
        ):
            raise ValueError("invalid expiration")

    @classmethod
    def from_token_response(cls, data: dict[str, Any], *, now: float | None = None) -> TokenSet:
        """Build tokens from an OAuth token endpoint JSON response."""
        try:
            if not isinstance(data, dict):
                raise ValueError
            issued_at = time.time() if now is None else float(now)
            if not math.isfinite(issued_at):
                raise ValueError
            expires_at = None
            expires_in_int: int | None = None
            created_at: float | None = None
            if "expires_in" in data:
                value = data["expires_in"]
                if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                    raise ValueError
                seconds = float(value)
                if not math.isfinite(seconds) or seconds < 0:
                    raise ValueError
                expires_at = issued_at + seconds
                expires_in_int = int(seconds)
                created_at = issued_at
            token = cls(
                access_token=data["access_token"],
                refresh_token=data.get("refresh_token"),
                token_type=data.get("token_type", "Bearer"),
                expires_at=expires_at,
                scope=data.get("scope"),
                raw=data,
                expires_in=expires_in_int,
                created_at=created_at,
            )
            token._validate()
            return token
        except (KeyError, TypeError, ValueError, OverflowError):
            raise AuthError("Invalid OAuth token response") from None


class OAuthClient:
    """Synchronous httpx OAuth PKCE/password and refresh client."""

    def __init__(
        self,
        client_id: str = DEFAULT_CLIENT_ID,
        issuer: str = DEFAULT_ISSUER,
        redirect_uri: str = DEFAULT_REDIRECT_URI,
        http: httpx.Client | None = None,
        request_timeout: float = 60.0,
    ) -> None:
        self.client_id = client_id
        https_origin(issuer)
        self.issuer = issuer.rstrip("/")
        self.redirect_uri = redirect_uri
        # Cookie jar required across GET login HTML -> POST credentials.
        self._owns_http = http is None
        self._http = (
            http
            if http is not None
            else httpx.Client(
                timeout=request_timeout,
                follow_redirects=False,
                headers={"User-Agent": ANDROID_USER_AGENT},
            )
        )
        self._meta: dict[str, Any] | None = None

    def close(self) -> None:
        """Close the internally created transport; borrowed clients remain open."""
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> OAuthClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def discover(self) -> dict[str, Any]:
        """Fetch OAuth authorization server metadata from the IdP."""
        if self._meta is None:
            r = self._http.get(self.issuer + META_PATH, follow_redirects=False)
            raise_if_rate_limited(r, where="IdP discovery")
            if r.status_code != 200:
                raise httpx.HTTPStatusError(
                    f"OAuth discovery failed (HTTP {r.status_code})",
                    request=r.request,
                    response=r,
                )
            try:
                metadata = r.json()
                if not isinstance(metadata, dict):
                    raise ValueError
            except ValueError:
                raise AuthError("Invalid OAuth discovery response") from None
            self._meta = metadata
        return self._meta

    def login_with_password(self, email: str, password: str) -> TokenSet:
        """Authenticate using email/password via Hero's PKCE login form."""
        verifier = generate_pkce_verifier()
        state = secrets.token_urlsafe(24)
        login_url = build_login_url(
            self.issuer,
            client_id=self.client_id,
            redirect_uri=self.redirect_uri,
            state=state,
            verifier=verifier,
        )
        for _ in range(6):
            r = self._http.get(
                login_url,
                follow_redirects=False,
                headers={
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "User-Agent": ANDROID_USER_AGENT,
                },
            )
            raise_if_rate_limited(r, where="IdP login page")
            if r.status_code not in (301, 302, 303, 307, 308):
                break
            location = r.headers.get("Location")
            if not location:
                raise AuthError("Hero login redirect missing destination")
            login_url = validate_login_destination(urljoin(login_url, location), self.issuer)
        else:
            raise AuthError("Too many Hero login redirects")
        if r.status_code != 200:
            raise AuthError(f"Hero login page returned HTTP {r.status_code}")
        post_url = validate_login_destination(str(r.url), self.issuer)
        csrf, visitor = parse_login_fields(r.text)
        form = build_login_form(csrf=csrf, visitor=visitor, email=email, password=password)
        # Do not follow the heroapp:// redirect automatically.
        r2 = self._http.post(
            post_url,
            data=form,
            follow_redirects=False,
            headers={
                "Origin": self.issuer,
                "Referer": post_url,
                "User-Agent": ANDROID_USER_AGENT,
            },
        )
        raise_if_rate_limited(r2, where="IdP login submit")
        if r2.status_code not in (302, 303):
            raise AuthError(f"Hero rejected the supplied credentials (HTTP {r2.status_code})")
        code = parse_callback(r2.headers.get("Location"), state)
        return self.exchange_code(code, verifier)

    def exchange_code(self, code: str, verifier: str) -> TokenSet:
        """Exchange an authorization code and PKCE verifier for OAuth tokens."""
        return self._token_request(
            build_code_exchange_form(
                code=code,
                verifier=verifier,
                redirect_uri=self.redirect_uri,
                client_id=self.client_id,
            ),
            where="IdP token exchange",
            failure_prefix="token exchange failed",
        )

    def refresh(self, refresh_token: str) -> TokenSet:
        """Exchange a refresh token for a fresh :class:`TokenSet`."""
        tokens = self._token_request(
            build_refresh_form(refresh_token=refresh_token, client_id=self.client_id),
            where="IdP token refresh",
            failure_prefix="refresh failed",
        )
        if not tokens.refresh_token:
            tokens.refresh_token = refresh_token
        elif tokens.refresh_token != refresh_token:
            tokens.previous_refresh_hash = _refresh_hash(refresh_token)
        return tokens

    def refresh_access_token(self, refresh_token: str) -> TokenSet:
        """Alias for :meth:`refresh`."""
        return self.refresh(refresh_token)

    def _token_request(
        self,
        data: dict[str, str],
        *,
        where: str,
        failure_prefix: str,
    ) -> TokenSet:
        r = self._http.post(
            f"{self.issuer}/o/token/",
            data=data,
            headers={
                "Accept": "application/json",
                "User-Agent": ANDROID_USER_AGENT,
            },
            follow_redirects=False,
        )
        raise_if_rate_limited(r, where=where)
        if r.status_code != 200:
            raise AuthError(f"{failure_prefix}: HTTP {r.status_code}")
        try:
            return TokenSet.from_token_response(r.json())
        except ValueError:
            raise AuthError("Invalid OAuth token response") from None


def _raise_for_async_auth_status(status: int, headers: Any) -> None:
    if status in (401, 403):
        raise AuthError("Hero authentication was rejected")
    if status == 429:
        retry_after = parse_retry_after(headers.get("Retry-After"))
        raise RateLimitError(
            rate_limit_message(429, retry_after=retry_after, where="IdP"),
            retry_after=retry_after,
        )
    if status >= 500:
        raise HeroConnectionError("Hero authentication service is temporarily unavailable")
    if status >= 400:
        raise HeroApiError("Hero authentication request was rejected")


class AsyncOAuthClient:
    """Native asynchronous aiohttp OAuth PKCE/password and refresh client."""

    def __init__(
        self,
        *,
        client_id: str = DEFAULT_CLIENT_ID,
        issuer: str = DEFAULT_ISSUER,
        redirect_uri: str = DEFAULT_REDIRECT_URI,
        session: aiohttp.ClientSession | None = None,
        request_timeout: float = 60.0,
    ) -> None:
        self.client_id = client_id
        https_origin(issuer)
        self.issuer = issuer.rstrip("/")
        self.redirect_uri = redirect_uri
        self._request_timeout = request_timeout
        self._owns_session = session is None
        self._session = session
        self._meta: dict[str, Any] | None = None

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                cookie_jar=aiohttp.CookieJar(),
                timeout=aiohttp.ClientTimeout(total=self._request_timeout),
                headers={"User-Agent": ANDROID_USER_AGENT},
            )
        return self._session

    async def close(self) -> None:
        """Close the internally created aiohttp session; borrowed sessions stay open."""
        if self._owns_session and self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    async def __aenter__(self) -> AsyncOAuthClient:
        self._get_session()
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()

    async def discover(self) -> dict[str, Any]:
        """Fetch OAuth authorization server metadata from the IdP."""
        if self._meta is None:
            session = self._get_session()
            try:
                async with session.get(
                    self.issuer + META_PATH,
                    allow_redirects=False,
                ) as response:
                    _raise_for_async_auth_status(response.status, response.headers)
                    if response.status != 200:
                        raise HeroApiError(f"OAuth discovery failed (HTTP {response.status})")
                    try:
                        metadata = await response.json(content_type=None)
                    except (aiohttp.ClientError, ValueError, TypeError) as err:
                        raise AuthError("Invalid OAuth discovery response") from err
                    if not isinstance(metadata, dict):
                        raise AuthError("Invalid OAuth discovery response")
                    self._meta = metadata
            except aiohttp.ClientError as err:
                raise HeroConnectionError("Unable to connect to Hero authentication") from err
            except TimeoutError as err:
                raise HeroConnectionError("Hero authentication timed out") from err
        return self._meta

    async def login_with_password(self, email: str, password: str) -> TokenSet:
        """Authenticate using email/password via Hero's PKCE login form."""
        verifier = generate_pkce_verifier()
        state = secrets.token_urlsafe(24)
        login_url = build_login_url(
            self.issuer,
            client_id=self.client_id,
            redirect_uri=self.redirect_uri,
            state=state,
            verifier=verifier,
        )
        session = self._get_session()
        try:
            html: str | None = None
            post_url = login_url
            for _ in range(6):
                async with session.get(
                    login_url,
                    allow_redirects=False,
                    headers={
                        "Accept": (
                            "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
                        ),
                        "User-Agent": ANDROID_USER_AGENT,
                    },
                ) as response:
                    if response.status in (301, 302, 303, 307, 308):
                        location = response.headers.get("Location")
                        if not location:
                            raise AuthError("Hero login redirect missing destination")
                        login_url = validate_login_destination(
                            urljoin(login_url, location), self.issuer
                        )
                        continue
                    _raise_for_async_auth_status(response.status, response.headers)
                    if response.status != 200:
                        raise HeroApiError("Hero login page returned an unexpected response")
                    post_url = validate_login_destination(str(response.url), self.issuer)
                    html = await response.text()
                    break
            else:
                raise AuthError("Too many Hero login redirects")

            assert html is not None
            csrf, visitor = parse_login_fields(html)
            form = build_login_form(csrf=csrf, visitor=visitor, email=email, password=password)
            async with session.post(
                post_url,
                data=form,
                allow_redirects=False,
                headers={
                    "Origin": self.issuer,
                    "Referer": post_url,
                    "User-Agent": ANDROID_USER_AGENT,
                },
            ) as response:
                if response.status not in (302, 303):
                    _raise_for_async_auth_status(response.status, response.headers)
                    raise AuthError("Hero rejected the supplied credentials")
                callback_location = response.headers.get("Location")
            code = parse_callback(callback_location, state)
            return await self.exchange_code(code, verifier)
        except aiohttp.ClientError as err:
            raise HeroConnectionError("Unable to connect to Hero authentication") from err
        except TimeoutError as err:
            raise HeroConnectionError("Hero authentication timed out") from err

    async def exchange_code(self, code: str, verifier: str) -> TokenSet:
        """Exchange an authorization code and PKCE verifier for OAuth tokens."""
        return await self._token_request(
            build_code_exchange_form(
                code=code,
                verifier=verifier,
                redirect_uri=self.redirect_uri,
                client_id=self.client_id,
            )
        )

    async def refresh(self, refresh_token: str) -> TokenSet:
        """Exchange a refresh token for a fresh :class:`TokenSet`."""
        tokens = await self._token_request(
            build_refresh_form(refresh_token=refresh_token, client_id=self.client_id)
        )
        if not tokens.refresh_token:
            tokens.refresh_token = refresh_token
        elif tokens.refresh_token != refresh_token:
            tokens.previous_refresh_hash = _refresh_hash(refresh_token)
        return tokens

    async def refresh_access_token(self, refresh_token: str) -> TokenSet:
        """Alias for :meth:`refresh`."""
        return await self.refresh(refresh_token)

    async def _token_request(self, data: dict[str, str]) -> TokenSet:
        session = self._get_session()
        try:
            async with session.post(
                f"{self.issuer}/o/token/",
                data=data,
                allow_redirects=False,
                headers={
                    "Accept": "application/json",
                    "User-Agent": ANDROID_USER_AGENT,
                },
            ) as response:
                if response.status in (301, 302, 303, 307, 308):
                    raise AuthError("Hero token endpoint returned an unexpected redirect")
                if response.status == 400:
                    try:
                        err_body = await response.json(content_type=None)
                    except (aiohttp.ClientError, ValueError, TypeError):
                        err_body = None
                    error_code = extract_oauth_error_code(err_body)
                    if (
                        error_code in OAUTH_CREDENTIAL_ERRORS
                        or data.get("grant_type") == "refresh_token"
                    ):
                        # RFC 6749 section 5.2: expired, revoked, or rotated grants
                        # report HTTP 400 invalid_grant; surface as AuthError.
                        raise AuthError("Hero rejected the stored authorization grant")
                _raise_for_async_auth_status(response.status, response.headers)
                payload: dict[str, Any] = await response.json(content_type=None)
            return TokenSet.from_token_response(payload)
        except aiohttp.ClientError as err:
            raise HeroConnectionError("Unable to connect to Hero authentication") from err
        except TimeoutError as err:
            raise HeroConnectionError("Hero authentication timed out") from err
        except ValueError as err:
            raise HeroApiError("Hero token response was invalid") from err


def credentials_from_env(env: dict[str, str] | None = None) -> tuple[str, str] | None:
    """Read email/username and password credentials from environment variables."""
    if env is None:
        env = dict(os.environ)
    email = (env.get("HERO_USERNAME") or env.get("HERO_EMAIL") or "").strip()
    password = env.get("HERO_PASSWORD") or ""
    if email and password:
        return email, password
    return None


def tokens_from_env(env: dict[str, str] | None = None) -> TokenSet | None:
    """Read access/refresh tokens from environment variables."""
    if env is None:
        env = dict(os.environ)
    access = env.get("HERO_ACCESS_TOKEN", "").strip()
    refresh = env.get("HERO_REFRESH_TOKEN", "").strip()
    if access:
        return TokenSet(access_token=access, refresh_token=refresh or None)
    if refresh:
        return TokenSet(access_token="", refresh_token=refresh)
    return None


__all__ = [
    "ANDROID_USER_AGENT",
    "AsyncOAuthClient",
    "AuthError",
    "DEFAULT_CLIENT_ID",
    "DEFAULT_ISSUER",
    "DEFAULT_REDIRECT_URI",
    "META_PATH",
    "OAuthClient",
    "RateLimitError",
    "TokenSet",
    "credentials_from_env",
    "generate_pkce_verifier",
    "parse_callback",
    "parse_login_fields",
    "parse_retry_after",
    "pkce_challenge",
    "raise_if_rate_limited",
    "rate_limit_message",
    "tokens_from_env",
    "validate_login_destination",
]
