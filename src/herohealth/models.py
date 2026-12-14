"""Typed domain models and payload normalization for HeroConnect responses."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .exceptions import ResponseValidationError


@dataclass(frozen=True, slots=True)
class AccountIdentity:
    """Normalized non-secret identity metadata binding persisted state to an account."""

    email: str = ""
    account_id: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "email", self.email.strip().lower())
        object.__setattr__(self, "account_id", (self.account_id or "").strip())

    def to_dict(self) -> dict[str, str]:
        """Serialize to the canonical persisted identity dictionary."""
        return {"email": self.email, "account_id": self.account_id}

    @classmethod
    def from_dict(cls, data: Any) -> AccountIdentity | None:
        """Parse an identity mapping, returning ``None`` if invalid."""
        if not isinstance(data, dict):
            return None
        email = data.get("email")
        account_id = data.get("account_id")
        if not isinstance(email, str) or not isinstance(account_id, str):
            return None
        return cls(email=email, account_id=account_id)


@dataclass(frozen=True, slots=True)
class DeviceMetadata:
    """Normalized hardware and timezone metadata extracted from ``user-status``."""

    name: str = "Hero Dispenser"
    model: str = "Hero dispenser"
    hw_version: str | None = None
    serial_number: str | None = None
    device_timezone: str | None = None


@dataclass(slots=True)
class Medication:
    """Typed representation of a dispenser medication slot."""

    slot: int
    name: str | None
    pill_type: str | None
    pill_level_enum: str | None
    pill_level_calculated: str | float | None
    exact_pill_count: int | None
    updated_at: str | None
    hero_pill_id: str | int | None = None
    max_doses: int | None = None
    stored_in_hero: bool | None = None
    is_low: bool = False

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Medication:
        """Build a :class:`Medication` from a ``last-d2d-config`` pill entry."""
        level_enum = data.get("pill_level_enum")
        level_calc = data.get("pill_level_calculated")
        return cls(
            slot=int(data.get("slot", 0)),
            name=data.get("name"),
            pill_type=data.get("pill_type"),
            pill_level_enum=level_enum,
            pill_level_calculated=level_calc,
            exact_pill_count=data.get("exact_pill_count"),
            updated_at=data.get("updated_at"),
            hero_pill_id=data.get("hero_pill_id"),
            max_doses=data.get("max_doses"),
            stored_in_hero=data.get("stored_in_hero"),
            is_low=is_low_medication(level_enum, level_calc),
        )


@dataclass(slots=True)
class Dose:
    """Typed representation of one scheduled dose slot."""

    scheduled_datetime: str
    states: list[str]
    medications: list[str]

    @property
    def has_time_to_take(self) -> bool:
        """Return whether Hero currently marks any dose in this slot ``time_to_take``."""
        return "time_to_take" in self.states


def is_low_medication(level_enum: str | None, calculated: str | float | None) -> bool:
    """Classify Hero medication levels without overriding an explicit enum state."""
    normalized_enum = (level_enum or "").strip().lower()
    known_low = {"low", "alert", "empty"}
    known_not_low = {"high", "medium", "mid", "midlow"}

    if normalized_enum in known_low:
        return True
    if normalized_enum in known_not_low:
        return False

    normalized_calculated = str(calculated or "").strip().lower()
    if normalized_calculated in known_low:
        return True
    try:
        return float(calculated) < 0.25  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


def extract_vacation_mode(flags: Any) -> bool | None:
    """Extract explicit boolean ``in_vacation_mode`` from ``/frontend/user-flags/``."""
    if not isinstance(flags, dict):
        return None
    value = flags.get("in_vacation_mode")
    return value if isinstance(value, bool) else None


def extract_device_metadata(status: Any) -> DeviceMetadata:
    """Extract normalized device metadata from a ``/frontend/user-status/`` payload."""
    if not isinstance(status, dict):
        return DeviceMetadata()

    manifest = status.get("device_manifest")
    model = status.get("device_model")
    if not model or not isinstance(model, str) or model == "Hero dispenser":
        model_code = manifest.get("model") if isinstance(manifest, dict) else None
        if type(model_code) is int:
            model = f"Model {model_code}"
        elif not model or not isinstance(model, str):
            model = "Hero dispenser"

    hw_version = None
    family_code = manifest.get("family") if isinstance(manifest, dict) else None
    if type(family_code) is int:
        hw_version = f"Family {family_code}"

    serial = status.get("serial")
    serial_number = serial.strip() if isinstance(serial, str) and serial.strip() else None

    raw_name = status.get("device_nickname")
    name = raw_name if isinstance(raw_name, str) and raw_name else "Hero Dispenser"

    raw_tz = status.get("device_timezone")
    device_timezone = raw_tz.strip() if isinstance(raw_tz, str) and raw_tz.strip() else None

    return DeviceMetadata(
        name=name,
        model=model,
        hw_version=hw_version,
        serial_number=serial_number,
        device_timezone=device_timezone,
    )


def validate_snapshot_payloads(
    offline: Any,
    status: Any,
    config: Any,
    doses: Any,
) -> None:
    """Validate required snapshot payloads before normalizing into state."""
    for name, value in (
        ("offline", offline),
        ("status", status),
        ("config", config),
        ("doses", doses),
    ):
        if not isinstance(value, dict):
            raise ResponseValidationError(f"Hero returned invalid {name} data")
    if not isinstance(config.get("config"), dict):
        raise ResponseValidationError("Hero returned invalid config data")
    if "pills" in config["config"] and not isinstance(config["config"]["pills"], list):
        raise ResponseValidationError("Hero returned invalid config data")
    if "dates" in doses and not isinstance(doses["dates"], list):
        raise ResponseValidationError("Hero returned invalid doses data")


def normalize_medications(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Return normalized medication dicts annotated with ``is_low``."""
    pills = config.get("config", {}).get("pills", [])
    return [
        {
            **pill,
            "is_low": is_low_medication(
                pill.get("pill_level_enum"),
                pill.get("pill_level_calculated"),
            ),
        }
        for pill in pills
        if isinstance(pill, dict)
    ]


def normalize_stats(stats: Any, fallback: Any = None) -> dict[str, Any]:
    """Normalize the stats payload, preserving a fallback dict on malformed responses."""
    clean_stats = (
        stats if isinstance(stats, dict) else (fallback if isinstance(fallback, dict) else {})
    )
    if not isinstance(clean_stats, dict):
        return {}
    if "stats" in clean_stats and not isinstance(clean_stats["stats"], dict):
        return {"stats": {}}
    return clean_stats
