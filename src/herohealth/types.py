"""Additive typing helpers for observed HeroConnect JSON shapes."""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict


class OAuthTokenResponse(TypedDict, total=False):
    access_token: str
    refresh_token: str
    token_type: str
    expires_in: str | int | float
    scope: str


class AccountRecord(TypedDict, total=False):
    account_id: str


class PatientListResponse(TypedDict, total=False):
    results: list[AccountRecord]


class UserStatus(TypedDict, total=False):
    """Partial user-status mapping observed in captures; fields are not exhaustively validated."""

    status: Any
    account_id: NotRequired[str]


class ScheduledDose(TypedDict, total=False):
    scheduled_datetime: str
    time_to_take: NotRequired[bool]
    can_dispense: NotRequired[bool]


class HomeDosesResponse(TypedDict, total=False):
    """Partial home-doses mapping; either ``doses`` or ``results`` may carry dose rows."""

    doses: NotRequired[list[ScheduledDose]]
    results: NotRequired[list[ScheduledDose]]


class MedicationConfig(TypedDict, total=False):
    pills: NotRequired[list[dict[str, Any]]]


class DeviceConfig(TypedDict, total=False):
    config: NotRequired[dict[str, Any]]


def as_user_status(value: Any) -> UserStatus:
    """Return a dict view for user-status JSON without deep field validation."""
    from .exceptions import ResponseValidationError

    if not isinstance(value, dict):
        raise ResponseValidationError("expected a mapping for user status")
    return value  # type: ignore[return-value]


def as_home_doses(value: Any) -> HomeDosesResponse:
    """Return a dict view for home-doses JSON without deep field validation."""
    from .exceptions import ResponseValidationError

    if not isinstance(value, dict):
        raise ResponseValidationError("expected a mapping for home doses")
    return value  # type: ignore[return-value]
