"""Pure HeroConnect OAuth, HTTP, discovery, and WebSocket dispense protocol."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from enum import StrEnum
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlsplit

from ._security import https_origin
from .exceptions import (
    AsNeededDispenseDenied,
    AuthError,
    DispenseError,
)

DEFAULT_CLOUD_URL = "https://cloud.herohealth.com/"
DEFAULT_RTM_URL = "https://rtm.herohealth.com/"
DEFAULT_ISSUER = "https://id.herohealth.com"
DEFAULT_REDIRECT_URI = "heroapp://auth"
DEFAULT_CLIENT_ID = "sGNw0O6padHYWwSWIon21jt1QqEYAkmZLYUps60L"

HERO_CLIENT = "HeroApp;android-33;3.8.6"
OKHTTP_USER_AGENT = "okhttp/4.9.2"
ANDROID_USER_AGENT = "Dalvik/2.1.0 (Linux; U; Android 15; sdk_gphone64_arm64 Build/AE3A.240806.036)"

META_PATH = "/.well-known/oauth-authorization-server"
WS_FRONTEND_PATH = "/ws/frontend/"

# RFC 6749 section 5.2 token endpoint error codes.
OAUTH_ERROR_CODES = frozenset(
    {
        "invalid_request",
        "invalid_client",
        "invalid_grant",
        "unauthorized_client",
        "unsupported_grant_type",
        "invalid_scope",
    }
)

# Codes that mean the presented grant or client is no longer acceptable.
OAUTH_CREDENTIAL_ERRORS = frozenset({"invalid_client", "invalid_grant", "unauthorized_client"})

CREDENTIAL_HEADERS = frozenset({"authorization", "cookie", "x-hero-account", "proxy-authorization"})


def parse_retry_after(value: str | None) -> int | None:
    """Parse an HTTP Retry-After header (seconds or HTTP-date) into non-negative seconds."""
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
    """Build a standardized rate-limit guidance message without sensitive details."""
    if retry_after is not None:
        wait = f"Retry-After={retry_after}s. Wait that long; do not retry."
    else:
        wait = (
            "No usable Retry-After header. Wait 15–60 minutes before any further "
            "Hero calls (especially IdP login). Do not re-run probe/login loops."
        )
    return f"Hero {where} returned HTTP {status} (rate limited). {wait}"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate_pkce_verifier() -> str:
    """Return an RFC 7636-compatible cryptographically secure verifier."""
    return secrets.token_urlsafe(64).rstrip("=")


def pkce_challenge(verifier: str) -> str:
    """Compute the S256 PKCE code challenge for ``verifier``."""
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
    """Extract CSRF token and optional visitor_id from Hero's login HTML."""
    parser = _LoginFieldsParser()
    parser.feed(html)
    csrf = parser.fields.get("csrfmiddlewaretoken")
    if not csrf:
        raise AuthError("Hero login page did not contain the required form")
    return csrf, parser.fields.get("visitor_id", "")


def parse_callback(location: str | None, expected_state: str) -> str:
    """Validate Hero's ``heroapp://auth`` callback and return its authorization code."""
    parsed = urlparse(location or "")
    if parsed.scheme != "heroapp" or parsed.netloc != "auth":
        raise AuthError("Hero login returned an unexpected callback")
    params = parse_qs(parsed.query)
    code = params.get("code", [None])[0]
    if not code:
        raise AuthError("Hero login did not return an authorization code")
    returned_state = params.get("state", [None])[0]
    # Observed callbacks may omit state; validate it whenever supplied.
    if returned_state is not None and returned_state != expected_state:
        raise AuthError("Hero login callback state did not match")
    return code


def validate_login_destination(location: str, expected_base_url: str) -> str:
    """Ensure credentials are only posted back to Hero's HTTPS login origin."""
    try:
        if https_origin(location) != https_origin(expected_base_url):
            raise ValueError
    except ValueError:
        raise AuthError("Hero login returned an unexpected destination") from None
    return location


def build_login_url(
    issuer: str,
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    verifier: str,
    nonce: str | None = None,
) -> str:
    """Build the Hero IdP authorization URL with PKCE S256 parameters."""
    params = {
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "response_type": "code",
        "state": state,
        "nonce": nonce or secrets.token_urlsafe(24),
        "code_challenge": pkce_challenge(verifier),
        "code_challenge_method": "S256",
    }
    return f"{issuer.rstrip('/')}/login/?{urlencode(params)}"


def build_login_form(
    *,
    csrf: str,
    visitor: str,
    email: str,
    password: str,
) -> dict[str, str]:
    """Build the credential POST payload for Hero's login form."""
    return {
        "csrfmiddlewaretoken": csrf,
        "visitor_id": visitor,
        "email": email,
        "password": password,
        "action": "app-login-with-otp",
    }


def build_code_exchange_form(
    *,
    code: str,
    verifier: str,
    redirect_uri: str,
    client_id: str,
) -> dict[str, str]:
    """Build the OAuth authorization_code token exchange form."""
    return {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
        "client_id": client_id,
    }


def build_refresh_form(*, refresh_token: str, client_id: str) -> dict[str, str]:
    """Build the OAuth refresh_token grant form."""
    return {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
    }


def extract_oauth_error_code(body: Any) -> str | None:
    """Return only the standardized RFC 6749 OAuth ``error`` code from a token response.

    ``error_description`` and the raw body are deliberately ignored so no
    server-provided text reaches logs or exception messages.
    """
    error = body.get("error") if isinstance(body, dict) else None
    return error if isinstance(error, str) and error in OAUTH_ERROR_CODES else None


def with_trailing_slash(path: str) -> str:
    """Append a trailing slash to relative API paths without query strings."""
    if path.startswith("http") or "?" in path or path.endswith("/"):
        return path
    return path + "/"


def build_cloud_headers(
    *,
    access_token: str | None = None,
    account_id: str | None = None,
    auth: bool = True,
) -> dict[str, str]:
    """Construct the observed Android mobile headers for HeroConnect requests."""
    headers = {
        "accept": "application/json, text/plain, */*",
        "User-Agent": OKHTTP_USER_AGENT,
        "x-hero-client": HERO_CLIENT,
    }
    if auth and access_token is not None:
        headers["authorization"] = f"Bearer {access_token}"
    if account_id:
        headers["x-hero-account"] = account_id
    return headers


def validate_request_target(
    path: str,
    *,
    base: str,
    trusted_origins: set[tuple[str, str, int]],
    auth: bool,
    request_headers: Mapping[str, str] | None = None,
    session_headers: Mapping[str, str] | None = None,
    has_session_cookies: bool = False,
    has_session_auth: bool = False,
    trailing_slash: bool = True,
) -> str:
    """Resolve and security-check a cloud/RTM request URL before sending."""
    normalized_base = base.rstrip("/") + "/"
    parsed = urlsplit(path)
    absolute = bool(parsed.scheme or parsed.netloc or path.startswith("//"))
    if trailing_slash and not absolute:
        path = with_trailing_slash(path)
    url = path if absolute else normalized_base + path.lstrip("/")
    if auth and absolute:
        raise ValueError("authenticated requests require a relative path")

    req_hdrs = request_headers or {}
    sess_hdrs = session_headers or {}
    carries_credentials = (
        auth
        or has_session_cookies
        or has_session_auth
        or any(key.lower() in CREDENTIAL_HEADERS for key in req_hdrs)
        or any(key.lower() in CREDENTIAL_HEADERS for key in sess_hdrs)
    )
    if https_origin(url) not in trusted_origins:
        raise ValueError("requests require a configured HTTPS origin")
    if carries_credentials and any(key.lower() == "host" for key in (*req_hdrs, *sess_hdrs)):
        raise ValueError("credential-bearing requests cannot override the Host header")
    return url


def extract_discovered_accounts(
    accounts_payload: Any,
    user_status_payload: Any = None,
) -> list[dict[str, Any]] | None:
    """Normalize account discovery from caregiver-patient-list and optional user-status fallback.

    Returns ``None`` if the payload shape is malformed, ``[]`` if no accounts were found
    even after fallback, or a non-empty list of account dicts each having a stripped string
    ``account_id``.
    """
    if isinstance(accounts_payload, list):
        rows = accounts_payload
    elif isinstance(accounts_payload, dict) and isinstance(accounts_payload.get("results"), list):
        rows = accounts_payload["results"]
    else:
        return None

    accounts: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        account_id = row.get("account_id")
        if not isinstance(account_id, str) or not account_id.strip():
            return None
        accounts.append({**row, "account_id": account_id.strip()})

    if accounts or len(rows) > 0:
        return accounts

    # Fallback for primary dispenser accounts where caregiver-patient-list returns []
    # but user-status reports an account_id.
    if isinstance(user_status_payload, dict):
        primary_id = user_status_payload.get("account_id")
        if isinstance(primary_id, str) and primary_id.strip():
            return [{"account_id": primary_id.strip()}]
        if isinstance(primary_id, int) and not isinstance(primary_id, bool) and primary_id > 0:
            return [{"account_id": str(primary_id)}]

    return []


class DispensePhase(StrEnum):
    """Protocol state machine phases for safety-gated WebSocket dispensing."""

    AUTHORIZING = "authorizing"
    PREFLIGHT_SENT = "preflight_sent"
    START_SENT = "start_sent"
    COMPLETED = "completed"


def validate_as_needed_args(
    hero_pill_id: Any,
    qty: Any,
    account_id: str | None,
) -> None:
    """Validate input arguments for an as-needed dispense request."""
    if type(qty) is not int or qty <= 0:
        raise DispenseError("As-needed quantity must be a positive integer")
    if isinstance(hero_pill_id, bool) or not isinstance(hero_pill_id, (str, int)):
        raise DispenseError("As-needed dispense requires a pill ID")
    if (isinstance(hero_pill_id, str) and not hero_pill_id.strip()) or (
        isinstance(hero_pill_id, int) and hero_pill_id <= 0
    ):
        raise DispenseError("As-needed dispense requires a pill ID")
    if not account_id:
        raise DispenseError("As-needed dispense requires an account ID")


def check_as_needed_correlations(
    body: dict[str, Any],
    expected_fields: dict[str, Any],
    stage: str,
) -> None:
    """Ensure any echoed correlation fields match the active as-needed dispense request."""
    labels = {
        "type": "dispense type",
        "dispense_type": "dispense type",
        "account_id": "account ID",
        "hero_pill_id": "pill ID",
    }
    for field_name, expected in expected_fields.items():
        if field_name in body and str(body[field_name]) != str(expected):
            raise DispenseError(f"{stage} {labels[field_name]} mismatch")


def validate_as_needed_preflight(
    body: dict[str, Any],
    qty: int,
    *,
    passcode: str | None = None,
) -> None:
    """Strictly validate Hero's ``dispense_frontend_preflight_status`` for PRN dispensing."""
    has_passcode = isinstance(passcode, str) and bool(passcode.strip())
    if body.get("required_passcode") is True:
        if not has_passcode:
            raise AsNeededDispenseDenied(
                "as_needed_passcode_required",
                "Hero requires a passcode for this as-needed dispense",
            )
    elif body.get("required_passcode") is not False:
        raise AsNeededDispenseDenied(
            "as_needed_preflight_unverified",
            "Hero as-needed preflight omitted a verified passcode requirement",
        )
    if body.get("status") is not True:
        raise AsNeededDispenseDenied(
            "as_needed_preflight_unverified",
            "Hero as-needed preflight did not explicitly approve dispensing",
        )
    max_qty = body.get("max_unscheduled_qty")
    if type(max_qty) is not int or max_qty <= 0:
        raise AsNeededDispenseDenied(
            "as_needed_preflight_unverified",
            "Hero as-needed preflight did not provide a safe quantity limit",
        )
    if qty > max_qty:
        raise AsNeededDispenseDenied(
            "as_needed_quantity_exceeds_max",
            "Requested as-needed quantity exceeds Hero's allowed maximum",
        )


@dataclass
class DispenseStepOutcome:
    """Result of feeding one incoming WebSocket frame to :class:`DispenseStateMachine`."""

    outbound: list[dict[str, Any]] = field(default_factory=list)
    invoke_on_start_sent: bool = False
    extend_completion_timeout: bool = False
    result: dict[str, Any] | None = None


class DispenseStateMachine:
    """Transport-agnostic state machine for scheduled and as-needed Hero WebSocket dispensing."""

    def __init__(
        self,
        *,
        mode: str,
        access_token: str,
        account_id: str | None,
        scheduled_datetime: str | None = None,
        hero_pill_id: str | int | None = None,
        qty: int | None = None,
        passcode: str | None = None,
        dry_run: bool = True,
    ) -> None:
        if mode not in {"scheduled_dose", "unscheduled_dose"}:
            raise ValueError(f"Unsupported dispense mode: {mode}")
        self.mode = mode
        self.access_token = access_token
        self.account_id = account_id
        self.scheduled_datetime = scheduled_datetime
        self.hero_pill_id = hero_pill_id
        self.qty = qty
        self.passcode = passcode
        self.dry_run = dry_run
        self.phase = DispensePhase.AUTHORIZING
        self.start_sent = False
        self.completion_timeout_extended = False
        self.messages: list[str] = []

        if mode == "scheduled_dose":
            self.preflight_payload: dict[str, Any] = {
                "type": "scheduled_dose",
                "account_id": account_id,
                "scheduled_datetime": scheduled_datetime,
            }
            self.start_payload: dict[str, Any] = {
                "dispense_type": "scheduled_dose",
                "account_id": account_id,
                "scheduled_datetime": scheduled_datetime,
            }
            self.correlation_fields: dict[str, Any] = {
                "account_id": account_id,
                "scheduled_datetime": scheduled_datetime,
            }
        else:
            validate_as_needed_args(hero_pill_id, qty, account_id)
            assert hero_pill_id is not None and qty is not None
            self.preflight_payload = {
                "type": "unscheduled_dose",
                "account_id": account_id,
                "hero_pill_id": hero_pill_id,
            }
            self.start_payload = {
                "dispense_type": "unscheduled_dose",
                "account_id": account_id,
                "hero_pill_id": hero_pill_id,
                "qty": qty,
                "passcode": passcode,
            }
            self.correlation_fields = {
                "type": "unscheduled_dose",
                "dispense_type": "unscheduled_dose",
                "account_id": account_id,
                "hero_pill_id": hero_pill_id,
            }

    def initial_frame(self) -> dict[str, Any]:
        """Return the opening authorization frame to send upon connect."""
        return {
            "type": "request_authorization",
            "payload": {"authorization_token": self.access_token},
        }

    def parse_frame(self, raw: str | bytes) -> tuple[str | None, dict[str, Any]]:
        """Decode and validate a raw WebSocket text frame."""
        try:
            payload = json.loads(raw)
        except (TypeError, json.JSONDecodeError) as err:
            raise DispenseError("Hero WebSocket returned malformed data") from err
        if not isinstance(payload, dict):
            raise DispenseError("Hero WebSocket returned malformed data")
        kind = payload.get("type")
        body = payload.get("payload", {})
        if not isinstance(body, dict):
            raise DispenseError("Hero WebSocket returned malformed data")
        return (kind if isinstance(kind, str) else None), body

    def handle_frame(self, raw: str | bytes) -> DispenseStepOutcome:
        """Process one incoming WebSocket frame and return outbound frames / terminal result."""
        kind, body = self.parse_frame(raw)

        if kind == "request_ping":
            return DispenseStepOutcome(outbound=[{"type": "response_ping"}])

        if kind == "dispense_frontend_message":
            if body.get("message"):
                self.messages.append(str(body["message"]))
            return DispenseStepOutcome()

        if kind == "response_authorization":
            if self.phase != DispensePhase.AUTHORIZING:
                raise DispenseError(
                    f"Unexpected authorization response in phase {self.phase.value}"
                )
            if body.get("status") != "success":
                raise DispenseError("Hero WebSocket authorization failed")
            self.phase = DispensePhase.PREFLIGHT_SENT
            return DispenseStepOutcome(
                outbound=[
                    {
                        "type": "dispense_frontend_preflight_check",
                        "payload": self.preflight_payload,
                    }
                ]
            )

        if kind == "dispense_frontend_preflight_status":
            if self.phase != DispensePhase.PREFLIGHT_SENT:
                raise DispenseError(f"Unexpected preflight status in phase {self.phase.value}")
            self._validate_preflight(body)
            if self.dry_run:
                return DispenseStepOutcome(result=self._preflight_result(body))
            self.phase = DispensePhase.START_SENT
            return DispenseStepOutcome(
                outbound=[
                    {
                        "type": "dispense_frontend_start",
                        "payload": self.start_payload,
                    }
                ],
                invoke_on_start_sent=True,
            )

        if kind == "dispense_frontend_started":
            if self.phase != DispensePhase.START_SENT:
                raise DispenseError(
                    f"Unexpected dispense started event in phase {self.phase.value}"
                )
            self._validate_started(body)
            extend = not self.completion_timeout_extended
            self.completion_timeout_extended = True
            return DispenseStepOutcome(extend_completion_timeout=extend)

        if kind == "dispense_frontend_completed":
            if self.phase != DispensePhase.START_SENT:
                raise DispenseError(f"Unexpected dispense completion in phase {self.phase.value}")
            self._validate_completed(body)
            self.phase = DispensePhase.COMPLETED
            return DispenseStepOutcome(result=self._completed_result())

        return DispenseStepOutcome()

    def _validate_preflight(self, body: dict[str, Any]) -> None:
        if self.mode == "unscheduled_dose":
            assert self.qty is not None
            check_as_needed_correlations(body, self.correlation_fields, "Preflight check")
            validate_as_needed_preflight(body, self.qty, passcode=self.passcode)
            return

        if (
            ("account_id" in body and not isinstance(body["account_id"], str))
            or ("scheduled_datetime" in body and not isinstance(body["scheduled_datetime"], str))
            or body.get("error")
        ):
            raise DispenseError("Hero preflight check returned ambiguous data")
        if (
            body.get("account_id")
            and self.account_id
            and str(body["account_id"]) != str(self.account_id)
        ):
            raise DispenseError("Preflight check account ID mismatch")
        if body.get("scheduled_datetime") and str(body["scheduled_datetime"]) != str(
            self.scheduled_datetime
        ):
            raise DispenseError("Preflight check scheduled datetime mismatch")
        if (
            ("status" in body and not isinstance(body["status"], bool))
            or ("can_dispense" in body and not isinstance(body["can_dispense"], bool))
            or body.get("status") is False
            or body.get("can_dispense") is False
            or (body.get("status") is not True and body.get("can_dispense") is not True)
        ):
            raise DispenseError("Hero preflight check rejected dispensing")

    def _validate_started(self, body: dict[str, Any]) -> None:
        if self.mode == "unscheduled_dose":
            check_as_needed_correlations(body, self.correlation_fields, "Dispense started")
            if "status" in body and body["status"] is not True:
                raise DispenseError("Hero reported dispense failure")
            return

        if "account_id" in body and not isinstance(body["account_id"], str):
            raise DispenseError("Dispense started account ID is invalid")
        if (
            body.get("account_id")
            and self.account_id
            and str(body["account_id"]) != str(self.account_id)
        ):
            raise DispenseError("Dispense started account ID mismatch")

    def _validate_completed(self, body: dict[str, Any]) -> None:
        if self.mode == "unscheduled_dose":
            check_as_needed_correlations(body, self.correlation_fields, "Dispense completed")
            if body.get("status") is not True:
                raise DispenseError("Hero reported dispense failure")
            return

        if (
            ("account_id" in body and not isinstance(body["account_id"], str))
            or ("scheduled_datetime" in body and not isinstance(body["scheduled_datetime"], str))
            or body.get("error")
        ):
            raise DispenseError("Hero completion returned ambiguous data")
        if (
            body.get("account_id")
            and self.account_id
            and str(body["account_id"]) != str(self.account_id)
        ):
            raise DispenseError("Dispense completed account ID mismatch")
        if body.get("scheduled_datetime") and str(body["scheduled_datetime"]) != str(
            self.scheduled_datetime
        ):
            raise DispenseError("Dispense completed scheduled datetime mismatch")
        if body.get("status") is not True:
            raise DispenseError("Hero reported dispense failure")

    def _preflight_result(self, body: dict[str, Any]) -> dict[str, Any]:
        if self.mode == "unscheduled_dose":
            return {
                "success": True,
                "status": "preflight_ok",
                "dry_run": True,
                "hero_pill_id": self.hero_pill_id,
                "quantity": self.qty,
                "messages": list(self.messages),
                "preflight": {
                    k: body.get(k)
                    for k in ("status", "required_passcode", "max_unscheduled_qty", "error")
                },
            }
        return {
            "success": True,
            "status": "preflight_ok",
            "dry_run": True,
            "scheduled_datetime": self.scheduled_datetime,
            "messages": list(self.messages),
            "preflight": {k: body.get(k) for k in ("status", "can_dispense", "error")},
        }

    def _completed_result(self) -> dict[str, Any]:
        if self.mode == "unscheduled_dose":
            return {
                "success": True,
                "status": "completed",
                "dry_run": False,
                "hero_pill_id": self.hero_pill_id,
                "quantity": self.qty,
                "messages": list(self.messages),
            }
        return {
            "success": True,
            "status": "completed",
            "dry_run": False,
            "scheduled_datetime": self.scheduled_datetime,
            "messages": list(self.messages),
        }
