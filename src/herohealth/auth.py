"""Observed Hero mobile authentication protocol (ported from ha-herohealth).

Password login is NOT the OAuth resource-owner grant. The app:
  1. GET /login/?redirect_uri=heroapp://auth&PKCE...
  2. POST email/password with action=app-login-with-otp
  3. Follows 302 to heroapp://auth?code=...
  4. Exchanges the code at /o/token/
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import secrets
import time
from dataclasses import asdict, dataclass, field, fields
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

import httpx

from ._storage import write_private_text
from ._security import https_origin
from .exceptions import HeroError

DEFAULT_ISSUER = "https://id.herohealth.com"
DEFAULT_REDIRECT_URI = "heroapp://auth"
DEFAULT_CLIENT_ID = "sGNw0O6padHYWwSWIon21jt1QqEYAkmZLYUps60L"
ANDROID_USER_AGENT = "Dalvik/2.1.0 (Linux; U; Android 15; sdk_gphone64_arm64 Build/AE3A.240806.036)"
META_PATH = "/.well-known/oauth-authorization-server"


class AuthError(HeroError):
    """Authentication or authorization failed."""


class RateLimitError(AuthError):
    """HTTP 429 — stop and wait; do not hammer login or probes."""

    def __init__(self, message: str, *, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def parse_retry_after(value: str | None) -> int | None:
    if not value:
        return None
    value = value.strip()
    if value.isascii() and value.isdigit():
        try:
            return int(value)
        except ValueError:
            return None
    try:
        retry_at = parsedate_to_datetime(value)
        if retry_at.tzinfo is None:
            return None
        return max(0, math.ceil(retry_at.timestamp() - time.time()))
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def rate_limit_message(status: int, *, retry_after: int | None, where: str) -> str:
    if retry_after is not None:
        wait = f"Retry-After={retry_after}s. Wait that long; do not retry."
    else:
        wait = (
            "No usable Retry-After header. Wait 15–60 minutes before any further "
            "Hero calls (especially IdP login). Do not re-run probe/login loops."
        )
    return f"Hero {where} returned HTTP {status} (rate limited). {wait}"


def raise_if_rate_limited(resp: httpx.Response, *, where: str) -> None:
    if resp.status_code != 429:
        return
    retry_after = parse_retry_after(resp.headers.get("Retry-After"))
    raise RateLimitError(
        rate_limit_message(429, retry_after=retry_after, where=where),
        retry_after=retry_after,
    )


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate_pkce_verifier() -> str:
    return secrets.token_urlsafe(64).rstrip("=")


def pkce_challenge(verifier: str) -> str:
    return _b64url(hashlib.sha256(verifier.encode()).digest())


class _LoginFieldsParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.fields: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "input":
            values = {key.lower(): value or "" for key, value in attrs}
            if values.get("name") in {"csrfmiddlewaretoken", "visitor_id"}:
                self.fields[values["name"]] = values.get("value", "")


def parse_login_fields(html: str) -> tuple[str, str]:
    parser = _LoginFieldsParser()
    parser.feed(html)
    csrf = parser.fields.get("csrfmiddlewaretoken")
    if not csrf:
        raise AuthError("Hero login page did not contain the required form")
    return csrf, parser.fields.get("visitor_id", "")


def parse_callback(location: str | None, expected_state: str) -> str:
    parsed = urlparse(location or "")
    if parsed.scheme != "heroapp" or parsed.netloc != "auth":
        raise AuthError("Hero login returned an unexpected callback")
    params = parse_qs(parsed.query)
    code = params.get("code", [None])[0]
    if not code:
        raise AuthError("Hero login did not return an authorization code")
    returned_state = params.get("state", [None])[0]
    if returned_state is not None and returned_state != expected_state:
        raise AuthError("Hero login callback state did not match")
    return code


def validate_login_destination(location: str, expected_base_url: str) -> str:
    try:
        if https_origin(location) != https_origin(expected_base_url):
            raise ValueError
    except ValueError:
        raise AuthError("Hero login returned an unexpected destination") from None
    return location


@dataclass
class TokenSet:
    """OAuth tokens and expiration time in Unix seconds.

    Treat saved token files as secrets. A refresh-only cached token is accepted
    and exchanged before an authenticated request is made.
    """

    access_token: str = field(repr=False)
    refresh_token: str | None = field(default=None, repr=False)
    token_type: str = "Bearer"
    expires_at: float | None = None
    scope: str | None = None
    oauth_endpoint: str | None = field(default=None, repr=False)
    oauth_client_id: str | None = field(default=None, repr=False)
    raw: dict[str, Any] | None = field(default=None, repr=False)

    @property
    def expired(self) -> bool:
        """Return whether the access token is expired or near expiration."""
        if self.expires_at is None:
            return False
        return time.time() >= (self.expires_at - 60)

    def save(self, path: Path) -> None:
        """Save tokens to a private file at path."""
        try:
            write_private_text(path, json.dumps(asdict(self), indent=2))
        except OSError as err:
            raise AuthError("Unable to persist cached token data") from err

    @classmethod
    def load(cls, path: Path) -> "TokenSet":
        """Load tokens from a saved token file."""
        try:
            try:
                raw = path.read_text()
            except OSError as err:
                raise AuthError("Unable to read cached token data") from err
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError
            if "access_token" not in data and data.get("refresh_token"):
                data["access_token"] = ""
            allowed = {f.name for f in fields(cls)}
            token = cls(**{key: data[key] for key in data if key in allowed})
            token._validate(allow_refresh_only=True)
            return token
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
            or not self.refresh_token.strip()
            or any(ord(char) < 32 or ord(char) == 127 for char in self.refresh_token)
        ):
            raise ValueError("invalid refresh token")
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
    def from_token_response(cls, data: dict[str, Any]) -> "TokenSet":
        """Build tokens from an OAuth token response."""
        try:
            if not isinstance(data, dict):
                raise ValueError
            expires_at = None
            if "expires_in" in data:
                value = data["expires_in"]
                if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                    raise ValueError
                seconds = float(value)
                if not math.isfinite(seconds) or seconds < 0:
                    raise ValueError
                expires_at = time.time() + seconds
            token = cls(
                access_token=data["access_token"],
                refresh_token=data.get("refresh_token"),
                token_type=data.get("token_type", "Bearer"),
                expires_at=expires_at,
                scope=data.get("scope"),
                raw=data,
            )
            token._validate()
            return token
        except (KeyError, TypeError, ValueError, OverflowError):
            raise AuthError("Invalid OAuth token response") from None


class OAuthClient:
    """Sync httpx port of ha-herohealth HeroAuthClient."""

    def __init__(
        self,
        client_id: str = DEFAULT_CLIENT_ID,
        issuer: str = DEFAULT_ISSUER,
        redirect_uri: str = DEFAULT_REDIRECT_URI,
        http: httpx.Client | None = None,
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
                timeout=60.0,
                follow_redirects=False,
                headers={"User-Agent": ANDROID_USER_AGENT},
            )
        )
        self._meta: dict[str, Any] | None = None

    def close(self) -> None:
        """Close the internally created transport; borrowed clients remain open."""
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> "OAuthClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def discover(self) -> dict[str, Any]:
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
        verifier = generate_pkce_verifier()
        state = secrets.token_urlsafe(24)
        params = {
            "redirect_uri": self.redirect_uri,
            "client_id": self.client_id,
            "response_type": "code",
            "state": state,
            "nonce": secrets.token_urlsafe(24),
            "code_challenge": pkce_challenge(verifier),
            "code_challenge_method": "S256",
        }
        login_url = f"{self.issuer}/login/?{urlencode(params)}"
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
        form = {
            "csrfmiddlewaretoken": csrf,
            "visitor_id": visitor,
            "email": email,
            "password": password,
            "action": "app-login-with-otp",
        }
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
        r = self._http.post(
            f"{self.issuer}/o/token/",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
                "code_verifier": verifier,
                "client_id": self.client_id,
            },
            headers={
                "Accept": "application/json",
                "User-Agent": ANDROID_USER_AGENT,
            },
            follow_redirects=False,
        )
        raise_if_rate_limited(r, where="IdP token exchange")
        if r.status_code != 200:
            raise AuthError(f"token exchange failed: HTTP {r.status_code}")
        try:
            return TokenSet.from_token_response(r.json())
        except ValueError:
            raise AuthError("Invalid OAuth token response") from None

    def refresh(self, refresh_token: str) -> TokenSet:
        r = self._http.post(
            f"{self.issuer}/o/token/",
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": self.client_id,
            },
            headers={
                "Accept": "application/json",
                "User-Agent": ANDROID_USER_AGENT,
            },
            follow_redirects=False,
        )
        raise_if_rate_limited(r, where="IdP token refresh")
        if r.status_code != 200:
            raise AuthError(f"refresh failed: HTTP {r.status_code}")
        try:
            tokens = TokenSet.from_token_response(r.json())
        except ValueError:
            raise AuthError("Invalid OAuth token response") from None
        if not tokens.refresh_token:
            tokens.refresh_token = refresh_token
        return tokens


def credentials_from_env(env: dict[str, str] | None = None) -> tuple[str, str] | None:
    if env is None:
        env = dict(os.environ)
    email = (env.get("HERO_USERNAME") or env.get("HERO_EMAIL") or "").strip()
    password = env.get("HERO_PASSWORD") or ""
    if email and password:
        return email, password
    return None


def tokens_from_env(env: dict[str, str] | None = None) -> TokenSet | None:
    if env is None:
        env = dict(os.environ)
    access = env.get("HERO_ACCESS_TOKEN", "").strip()
    refresh = env.get("HERO_REFRESH_TOKEN", "").strip()
    if access:
        return TokenSet(access_token=access, refresh_token=refresh or None)
    if refresh:
        return TokenSet(access_token="", refresh_token=refresh)
    return None
