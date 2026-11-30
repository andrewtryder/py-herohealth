"""Offline eligibility tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from herohealth.eligibility import evaluate_dispense_eligibility


def test_eligible_time_to_take():
    now = datetime(2026, 10, 14, 12, 0, tzinfo=timezone.utc)
    scheduled = "2026-10-14 12:00:00"
    home = {
        "dates": [
            {
                "date": "2026-10-14",
                "times": [
                    {
                        "scheduled_datetime": scheduled,
                        "doses": [{"state": "time_to_take"}],
                    }
                ],
            }
        ]
    }
    elig = evaluate_dispense_eligibility(home, now)
    assert elig.eligible
    assert elig.scheduled_datetime == scheduled


def test_blocks_completed_journal():
    now = datetime(2026, 10, 14, 12, 0, tzinfo=timezone.utc)
    scheduled = "2026-10-14 12:00:00"
    home = {
        "dates": [
            {
                "times": [
                    {
                        "scheduled_datetime": scheduled,
                        "doses": [{"state": "time_to_take"}],
                    }
                ]
            }
        ]
    }
    elig = evaluate_dispense_eligibility(home, now, journal={scheduled: {"status": "completed"}})
    assert not elig.eligible
    assert elig.reason == "duplicate_recent_dose"


def test_outside_window():
    now = datetime(2026, 10, 14, 12, 0, tzinfo=timezone.utc)
    scheduled = (now + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    home = {
        "dates": [
            {
                "times": [
                    {
                        "scheduled_datetime": scheduled,
                        "doses": [{"state": "time_to_take"}],
                    }
                ]
            }
        ]
    }
    elig = evaluate_dispense_eligibility(home, now)
    assert not elig.eligible


def test_interrupted_start_blocks_retry():
    now = datetime(2026, 10, 14, 12, 0, tzinfo=timezone.utc)
    scheduled = "2026-10-14 12:00:00"
    home = {
        "dates": [
            {"times": [{"scheduled_datetime": scheduled, "doses": [{"state": "time_to_take"}]}]}
        ]
    }
    elig = evaluate_dispense_eligibility(home, now, journal={scheduled: {"status": "start_sent"}})
    assert not elig.eligible
    assert elig.reason == "dispense_outcome_unknown"
