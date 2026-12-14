"""Tests for domain models, recurring schedule calculations, and recent dose events."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from herohealth import AccountIdentity, Dose, Medication, ResponseValidationError
from herohealth.events import (
    dose_event_attributes,
    dose_event_datetime,
    dose_event_key,
    dose_event_medications,
    dose_event_status,
    iter_recent_dose_events,
    latest_taken_event,
    sort_dose_events,
    tracked_dose_events,
)
from herohealth.models import (
    extract_device_metadata,
    extract_vacation_mode,
    is_low_medication,
    normalize_medications,
    normalize_stats,
    validate_snapshot_payloads,
)
from herohealth.schedule import next_recurring_schedule, resolve_schedule_timezone


def test_account_identity_and_device_metadata():
    ident = AccountIdentity(email=" User@Example.com ", account_id=" 123 ")
    assert ident.to_dict() == {"email": "user@example.com", "account_id": "123"}
    assert AccountIdentity.from_dict(ident.to_dict()) == ident
    assert AccountIdentity.from_dict("bad") is None

    meta = extract_device_metadata(
        {
            "device_nickname": "Bedroom Hero",
            "device_model": "Hero dispenser",
            "serial": " SN99 ",
            "device_timezone": "America/New_York",
            "device_manifest": {"model": 4, "family": 2},
        }
    )
    assert meta.name == "Bedroom Hero"
    assert meta.model == "Model 4"
    assert meta.hw_version == "Family 2"
    assert meta.serial_number == "SN99"
    assert meta.device_timezone == "America/New_York"

    assert extract_vacation_mode({"in_vacation_mode": True}) is True
    assert extract_vacation_mode({"in_vacation_mode": "yes"}) is None
    assert extract_vacation_mode(None) is None


def test_medication_levels_and_snapshot_validation():
    assert is_low_medication("LOW", 0.9) is True
    assert is_low_medication("HIGH", 0.1) is False
    assert is_low_medication(None, 0.2) is True
    assert is_low_medication(None, 0.5) is False
    assert is_low_medication(None, "empty") is True
    assert is_low_medication(None, "bad") is False

    med = Medication.from_api(
        {
            "slot": 1,
            "name": "Vitamin D",
            "pill_type": "pill",
            "pill_level_enum": "LOW",
            "pill_level_calculated": 0.1,
            "exact_pill_count": 3,
            "hero_pill_id": 55,
            "max_doses": 2,
            "stored_in_hero": True,
        }
    )
    assert med.is_low is True
    assert Dose("2026-10-14T08:00:00Z", ["time_to_take"], ["Vitamin D"]).has_time_to_take is True

    validate_snapshot_payloads({}, {}, {"config": {"pills": []}}, {"dates": []})
    with pytest.raises(ResponseValidationError):
        validate_snapshot_payloads([], {}, {"config": {}}, {"dates": []})
    with pytest.raises(ResponseValidationError):
        validate_snapshot_payloads({}, {}, {"config": "bad"}, {"dates": []})

    normalized = normalize_medications(
        {"config": {"pills": [{"slot": 1, "pill_level_enum": "LOW"}]}}
    )
    assert normalized[0]["is_low"] is True
    assert normalize_stats({"stats": "bad"}) == {"stats": {}}
    assert normalize_stats(None, {"stats": {"doses_taken": 2}}) == {"stats": {"doses_taken": 2}}


def test_schedule_timezone_and_recurring_fallback():
    ny = resolve_schedule_timezone("America/New_York")
    assert ny == ZoneInfo("America/New_York")
    assert resolve_schedule_timezone("Invalid/Zone", fallback_tz=timezone.utc) == timezone.utc

    payload = {
        "pending_changes": False,
        "schedules": [
            {"schedule_id": "1", "dow": "Mon, Wed, Fri", "time": "08:00"},
            {"schedule_id": "2", "dow": "Mon", "time": "bad"},
            {"schedule_id": "3", "every_x_days": 3, "time": "09:00"},
        ],
    }
    # Monday 2026-10-12 09:00 NY -> next is Wednesday 2026-10-14 08:00 NY
    now = datetime(2026, 10, 12, 9, 0, tzinfo=ny)
    nxt = next_recurring_schedule(payload, now, ny)
    assert nxt == datetime(2026, 10, 14, 8, 0, tzinfo=ny)

    # Pending changes suppresses fallback
    assert next_recurring_schedule({**payload, "pending_changes": True}, now, ny) is None


def test_dose_event_helpers():
    payload = {
        "today": [
            {
                "event_id": 10,
                "status": "TAKEN",
                "status_display": "Taken",
                "actual_datetime": "2026-10-14T08:05:00+00:00",
                "scheduled_datetime": "2026-10-14T08:00:00+00:00",
                "pills": [{"name": "Aspirin"}],
            },
            {
                "status": "skipped",
                "scheduled_datetime": "2026-10-14T07:00:00+00:00",
                "pills": [{"name": "Vitamin C"}],
            },
        ],
        "yesterday": [
            {"status": "ignored_other", "scheduled_datetime": "2026-10-13T08:00:00+00:00"}
        ],
    }
    assert len(iter_recent_dose_events(payload)) == 3
    tracked = tracked_dose_events(payload)
    assert len(tracked) == 2
    assert dose_event_status(tracked[0]) == "taken"
    assert dose_event_medications(tracked[0]) == ["Aspirin"]
    assert dose_event_key(tracked[0]) == ("event_id", "10")
    assert dose_event_key(tracked[1])[0] == "skipped"
    attrs = dose_event_attributes(tracked[0])
    assert attrs["medications"] == ["Aspirin"]
    dt, source = dose_event_datetime(tracked[0])
    assert dt is not None and source == "actual"

    latest = latest_taken_event(payload)
    assert latest is not None and latest[0]["event_id"] == 10
    ordered = sort_dose_events(tracked)
    assert dose_event_status(ordered[0]) == "skipped"

    # Malformed and edge-case inputs for events, schedule, and models
    assert iter_recent_dose_events("bad") == []
    assert iter_recent_dose_events({"today": "bad", "yesterday": ["bad"]}) == []
    assert dose_event_datetime({"actual_datetime": "not-a-date"}) == (None, None)
    assert dose_event_medications({"pills": "bad"}) == []
    assert dose_event_medications({"pills": ["bad", {"name": ""}]}) == []
    assert latest_taken_event({"today": [{"status": "taken"}]}) is None
    assert (
        sort_dose_events(
            [{"status": "taken"}, {"status": "taken", "actual_datetime": "2026-10-14T08:00:00Z"}]
        )[0].get("actual_datetime")
        is None
    )

    assert next_recurring_schedule("bad", datetime.now(timezone.utc)) is None
    assert next_recurring_schedule({"schedules": []}, datetime.now(timezone.utc)) is None
    assert next_recurring_schedule(
        {"schedules": ["bad", {"dow": 123, "time": "08:00"}, {"dow": "Mon", "time": "08:00"}]},
        datetime(2026, 10, 12, 8, 0, tzinfo=timezone.utc),
    ) == datetime(2026, 10, 19, 8, 0, tzinfo=timezone.utc)

    assert extract_device_metadata("bad").name == "Hero Dispenser"
    assert (
        extract_device_metadata({"device_manifest": {"model": "not-int"}}).model == "Hero dispenser"
    )
    with pytest.raises(ResponseValidationError):
        validate_snapshot_payloads({}, {}, {"config": {"pills": "bad"}}, {"dates": []})
    with pytest.raises(ResponseValidationError):
        validate_snapshot_payloads({}, {}, {"config": {"pills": []}}, {"dates": "bad"})
    assert normalize_stats("bad", "also-bad") == {}
