"""Pure scheduled-dose eligibility (ported from ha-herohealth)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any

DISPENSE_EARLY_WINDOW = timedelta(minutes=30)
DISPENSE_LATE_WINDOW = timedelta(hours=6)


def parse_hero_datetime(value: str, tz: tzinfo | None = None) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00").replace(" ", "T"))
    if parsed.tzinfo:
        return parsed
    if tz is not None:
        return parsed.replace(tzinfo=tz)
    return parsed.replace(tzinfo=timezone.utc)


@dataclass(frozen=True, slots=True)
class DispenseEligibility:
    eligible: bool
    scheduled_datetime: str | None = None
    scheduled_at: datetime | None = None
    window_opens_at: datetime | None = None
    window_closes_at: datetime | None = None
    reason: str | None = None


def evaluate_dispense_eligibility(
    home: dict[str, Any] | None,
    now: datetime,
    requested: str | None = None,
    journal: Mapping[str, Any] | None = None,
    device_tz: tzinfo | None = None,
) -> DispenseEligibility:
    """Find the earliest Hero-approved dose currently inside the safety window."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    candidates: list[tuple[datetime, str]] = []
    next_scheduled: tuple[datetime, str] | None = None
    journal_blocked_reason: str | None = None

    for day in (home or {}).get("dates", []):
        if not isinstance(day, dict):
            continue
        for slot in day.get("times", []):
            if not isinstance(slot, dict):
                continue
            value = slot.get("scheduled_datetime")
            if not isinstance(value, str) or (requested and value != requested):
                continue
            try:
                scheduled = parse_hero_datetime(value, device_tz)
            except (TypeError, ValueError, AttributeError):
                continue
            if scheduled.tzinfo is None:
                scheduled = scheduled.replace(tzinfo=now.tzinfo)
            if scheduled >= now and (next_scheduled is None or scheduled < next_scheduled[0]):
                next_scheduled = (scheduled, value)
            if not any(
                isinstance(dose, dict) and dose.get("state") == "time_to_take"
                for dose in slot.get("doses", [])
            ):
                continue
            opens_at = scheduled - DISPENSE_EARLY_WINDOW
            closes_at = scheduled + DISPENSE_LATE_WINDOW
            if opens_at <= now <= closes_at:
                if journal and value in journal:
                    status = (
                        journal[value].get("status") if isinstance(journal[value], dict) else None
                    )
                    if status in {"start_sent", "outcome_unknown"}:
                        journal_blocked_reason = "dispense_outcome_unknown"
                        continue
                    if status == "completed":
                        journal_blocked_reason = "duplicate_recent_dose"
                        continue
                candidates.append((scheduled, value))
    if candidates:
        scheduled, value = min(candidates)
        return DispenseEligibility(
            True,
            value,
            scheduled,
            scheduled - DISPENSE_EARLY_WINDOW,
            scheduled + DISPENSE_LATE_WINDOW,
        )
    if journal_blocked_reason:
        return DispenseEligibility(
            False,
            scheduled_at=next_scheduled[0] if next_scheduled else None,
            reason=journal_blocked_reason,
            window_opens_at=(
                (next_scheduled[0] - DISPENSE_EARLY_WINDOW) if next_scheduled else None
            ),
            window_closes_at=(
                (next_scheduled[0] + DISPENSE_LATE_WINDOW) if next_scheduled else None
            ),
        )
    if next_scheduled:
        scheduled, _ = next_scheduled
        return DispenseEligibility(
            False,
            scheduled_datetime=next_scheduled[1],
            scheduled_at=scheduled,
            window_opens_at=scheduled - DISPENSE_EARLY_WINDOW,
            window_closes_at=scheduled + DISPENSE_LATE_WINDOW,
            reason="no_time_to_take_in_window",
        )
    return DispenseEligibility(False, reason="no_scheduled_doses")
