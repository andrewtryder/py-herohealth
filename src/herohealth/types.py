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
    """Partial user-status payload; additional server fields may appear."""

    status: Any
    account_id: NotRequired[str]


class ScheduledDose(TypedDict, total=False):
    scheduled_datetime: str
    time_to_take: NotRequired[bool]
    can_dispense: NotRequired[bool]


class HomeDosesResponse(TypedDict, total=False):
    doses: NotRequired[list[ScheduledDose]]
    results: NotRequired[list[ScheduledDose]]


class MedicationConfig(TypedDict, total=False):
    pills: NotRequired[list[dict[str, Any]]]


class DeviceConfig(TypedDict, total=False):
    config: NotRequired[dict[str, Any]]


def as_user_status(value: Any) -> UserStatus:
    from .exceptions import ResponseValidationError

    if not isinstance(value, dict):
        raise ResponseValidationError("expected a mapping for user status")
    return value  # type: ignore[return-value]


def as_home_doses(value: Any) -> HomeDosesResponse:
    from .exceptions import ResponseValidationError

    if not isinstance(value, dict):
        raise ResponseValidationError("expected a mapping for home doses")
    return value  # type: ignore[return-value]
