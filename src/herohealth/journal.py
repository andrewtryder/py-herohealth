"""Dispense journal schemas, retention rules, legacy migration, and verification."""

from __future__ import annotations

import time
from collections.abc import Mapping
from datetime import tzinfo
from typing import Any

from .eligibility import DISPENSE_LATE_WINDOW, parse_hero_datetime
from .exceptions import DispenseJournalError

AS_NEEDED_DISPENSE_ATTEMPT_RETENTION_SECONDS = 48 * 60 * 60
SCHEDULED_FALLBACK_RETENTION_SECONDS = 48 * 60 * 60

SCHEDULED_STATUSES = frozenset({"start_sent", "outcome_unknown", "completed"})
AS_NEEDED_STATUSES = frozenset({"outcome_unknown", "completed", "acknowledged"})
AS_NEEDED_HANDLED_STATUSES = frozenset({"completed", "acknowledged"})


def compute_scheduled_expiry(
    scheduled_datetime: str,
    device_tz: tzinfo | None = None,
) -> float | None:
    """Compute the expiration timestamp for a scheduled-dose journal entry."""
    try:
        parsed = parse_hero_datetime(scheduled_datetime, tz=device_tz)
        if parsed.tzinfo is None:
            return None
        return parsed.timestamp() + DISPENSE_LATE_WINDOW.total_seconds()
    except (TypeError, ValueError, AttributeError):
        return None


def normalize_scheduled_journal(
    raw: Any,
    *,
    device_tz: tzinfo | None = None,
    legacy_last_dispense_id: Any = None,
    legacy_dispense_attempt: Any = None,
) -> dict[str, dict[str, Any]]:
    """Normalize persisted scheduled-dose records and migrate legacy markers."""
    journal: dict[str, dict[str, Any]] = {}
    if isinstance(raw, dict):
        for sched_str, entry in raw.items():
            if not isinstance(sched_str, str) or not isinstance(entry, dict):
                continue
            status = entry.get("status")
            if not isinstance(status, str) or status not in SCHEDULED_STATUSES:
                continue
            recorded_at_raw = entry.get("recorded_at", 0)
            recorded_at = (
                float(recorded_at_raw)
                if isinstance(recorded_at_raw, (int, float))
                and not isinstance(recorded_at_raw, bool)
                else 0.0
            )
            record: dict[str, Any] = {
                "status": status,
                "recorded_at": recorded_at,
            }
            exp_raw = entry.get("expires_at")
            if isinstance(exp_raw, (int, float)) and not isinstance(exp_raw, bool):
                record["expires_at"] = float(exp_raw)
            else:
                exp = compute_scheduled_expiry(sched_str, device_tz=device_tz)
                if exp is not None:
                    record["expires_at"] = exp
            journal[sched_str] = record

    if isinstance(legacy_last_dispense_id, str) and legacy_last_dispense_id not in journal:
        rec: dict[str, Any] = {"status": "completed", "recorded_at": time.time()}
        exp = compute_scheduled_expiry(legacy_last_dispense_id, device_tz=device_tz)
        if exp is not None:
            rec["expires_at"] = exp
        journal[legacy_last_dispense_id] = rec

    if (
        isinstance(legacy_dispense_attempt, dict)
        and legacy_dispense_attempt.get("state") == "outcome_unknown"
        and isinstance(legacy_dispense_attempt.get("scheduled_datetime"), str)
    ):
        sched = legacy_dispense_attempt["scheduled_datetime"]
        if sched not in journal:
            rec = {"status": "outcome_unknown", "recorded_at": time.time()}
            exp = compute_scheduled_expiry(sched, device_tz=device_tz)
            if exp is not None:
                rec["expires_at"] = exp
            journal[sched] = rec

    return journal


def prune_scheduled_journal(
    journal: dict[str, dict[str, Any]],
    *,
    now_ts: float | None = None,
    device_tz: tzinfo | None = None,
) -> None:
    """Prune expired scheduled-dose records in place."""
    now = time.time() if now_ts is None else now_ts
    to_delete: list[str] = []
    for sched_str, entry in journal.items():
        if not isinstance(entry, dict):
            continue
        expire_ts = entry.get("expires_at")
        if expire_ts is None:
            expire_ts = compute_scheduled_expiry(sched_str, device_tz=device_tz)
            if expire_ts is not None:
                entry["expires_at"] = expire_ts
        if isinstance(expire_ts, (int, float)) and not isinstance(expire_ts, bool):
            if now > expire_ts:
                to_delete.append(sched_str)
        else:
            recorded_at = entry.get("recorded_at", 0)
            if (
                isinstance(recorded_at, (int, float))
                and not isinstance(recorded_at, bool)
                and recorded_at > 0
                and now > recorded_at + SCHEDULED_FALLBACK_RETENTION_SECONDS
            ):
                to_delete.append(sched_str)
    for key in to_delete:
        journal.pop(key, None)


def build_legacy_scheduled_markers(
    journal: Mapping[str, Mapping[str, Any]],
) -> tuple[str | None, dict[str, str] | None]:
    """Derive ``last_dispense_id`` and ``dispense_attempt`` from the scheduled journal."""
    completed = [
        (v.get("recorded_at", 0), k)
        for k, v in journal.items()
        if isinstance(v, Mapping) and v.get("status") == "completed"
    ]
    last_dispense_id = max(completed)[1] if completed else None

    unknowns = [
        (v.get("recorded_at", 0), k)
        for k, v in journal.items()
        if isinstance(v, Mapping) and v.get("status") in {"start_sent", "outcome_unknown"}
    ]
    if unknowns:
        latest_unknown = max(unknowns)[1]
        dispense_attempt: dict[str, str] | None = {
            "state": "outcome_unknown",
            "scheduled_datetime": latest_unknown,
        }
    else:
        dispense_attempt = None
    return last_dispense_id, dispense_attempt


def scheduled_block_reason(
    journal: dict[str, dict[str, Any]],
    scheduled_datetime: str,
    *,
    now_ts: float | None = None,
    device_tz: tzinfo | None = None,
) -> str | None:
    """Check whether a scheduled dose is blocked by completed or unknown state."""
    prune_scheduled_journal(journal, now_ts=now_ts, device_tz=device_tz)
    entry = journal.get(scheduled_datetime)
    if not entry:
        return None
    status = entry.get("status")
    if status == "completed":
        return "duplicate_recent_dose"
    if status in {"start_sent", "outcome_unknown"}:
        return "dispense_outcome_unknown"
    return None


def normalize_as_needed_attempts(value: object) -> dict[str, dict[str, Any]]:
    """Copy only valid PRN status/timestamp records from stored data."""
    if not isinstance(value, dict):
        return {}
    normalized: dict[str, dict[str, Any]] = {}
    for request_id, record in value.items():
        if not isinstance(request_id, str) or not isinstance(record, dict):
            continue
        status = record.get("status")
        if not isinstance(status, str) or status not in AS_NEEDED_STATUSES:
            continue
        recorded_at = record.get("recorded_at")
        if not isinstance(recorded_at, (int, float)) or isinstance(recorded_at, bool):
            # Preserve malformed timestamps conservatively for one fresh retention
            # window; outcome_unknown records never expire automatically anyway.
            recorded_at = time.time()
        normalized[request_id] = {
            "status": status,
            "recorded_at": float(recorded_at),
        }
    return normalized


def prune_as_needed_attempts(
    attempts: dict[str, dict[str, Any]],
    *,
    now_ts: float | None = None,
) -> None:
    """Retain handled PRN request IDs for 48 hours; never expire ``outcome_unknown``."""
    now = time.time() if now_ts is None else now_ts
    for request_id, record in list(attempts.items()):
        if not isinstance(record, dict):
            continue
        status = record.get("status")
        if not isinstance(status, str) or status not in AS_NEEDED_HANDLED_STATUSES:
            continue
        recorded_at = record.get("recorded_at")
        if not isinstance(recorded_at, (int, float)) or isinstance(recorded_at, bool):
            continue
        if now > recorded_at + AS_NEEDED_DISPENSE_ATTEMPT_RETENTION_SECONDS:
            attempts.pop(request_id, None)


def has_pending_as_needed_dispense(attempts: Mapping[str, Any]) -> bool:
    """Return whether any PRN request still has an unknown outcome."""
    return any(
        isinstance(record, Mapping) and record.get("status") == "outcome_unknown"
        for record in attempts.values()
    )


def as_needed_block_reason(
    attempts: dict[str, dict[str, Any]],
    request_id: str,
    *,
    now_ts: float | None = None,
) -> str | None:
    """Return the reason a PRN request ID cannot be started, or ``None`` if clear."""
    prune_as_needed_attempts(attempts, now_ts=now_ts)
    record = attempts.get(request_id)
    if record:
        status = record.get("status") if isinstance(record, dict) else None
        if status == "outcome_unknown":
            return "as_needed_dispense_outcome_unknown"
        if isinstance(status, str) and status in AS_NEEDED_HANDLED_STATUSES:
            return "duplicate_as_needed_dispense"
    if has_pending_as_needed_dispense(attempts):
        return "as_needed_dispense_outcome_unknown"
    return None


def merge_as_needed_records_for_verification(
    saved: Any,
    expected_records: dict[str, dict[str, Any]],
    identity: dict[str, str],
    fallback_snapshot: dict[str, Any],
) -> dict[str, Any]:
    """Merge PRN attempt transitions into persisted state while preserving sibling fields."""
    empty_storage = saved is None or saved == {}
    if empty_storage:
        state = dict(fallback_snapshot)
        persisted_records: dict[str, dict[str, Any]] = {}
    elif not isinstance(saved, dict) or saved.get("identity") != identity:
        raise DispenseJournalError("PRN storage verification found a different session identity")
    else:
        state = dict(saved)
        persisted_records = normalize_as_needed_attempts(saved.get("as_needed_dispense_attempts"))

    prune_as_needed_attempts(persisted_records)

    for request_id, expected in expected_records.items():
        existing = persisted_records.get(request_id)
        status = expected.get("status")
        if not empty_storage and status == "outcome_unknown":
            if existing is not None or any(
                record.get("status") == "outcome_unknown" for record in persisted_records.values()
            ):
                raise DispenseJournalError("A PRN dispense request is already pending or handled")
        elif not empty_storage and status == "acknowledged":
            if not existing or existing.get("status") != "outcome_unknown":
                raise DispenseJournalError("The PRN attempt is no longer awaiting acknowledgement")
        elif (
            not empty_storage and existing and existing.get("status") in AS_NEEDED_HANDLED_STATUSES
        ):
            raise DispenseJournalError("The PRN dispense request has already been handled")
        persisted_records[request_id] = dict(expected)

    prune_as_needed_attempts(persisted_records)
    if persisted_records:
        state["as_needed_dispense_attempts"] = persisted_records
    else:
        state.pop("as_needed_dispense_attempts", None)
    return state


def verify_as_needed_readback(
    verified: Any,
    expected_records: dict[str, dict[str, Any]],
    identity: dict[str, str],
) -> dict[str, dict[str, Any]]:
    """Verify read-back storage matches expected PRN records and identity."""
    if not isinstance(verified, dict) or verified.get("identity") != identity:
        raise DispenseJournalError("PRN storage verification found a different session identity")
    verified_records = verified.get("as_needed_dispense_attempts")
    if not isinstance(verified_records, dict):
        raise DispenseJournalError("PRN storage verification did not find the attempt journal")
    for request_id, expected in expected_records.items():
        actual = verified_records.get(request_id)
        if (
            not isinstance(actual, dict)
            or set(actual) != {"status", "recorded_at"}
            or actual != expected
        ):
            raise DispenseJournalError("PRN storage verification did not match the saved attempt")
    return normalize_as_needed_attempts(verified_records)
