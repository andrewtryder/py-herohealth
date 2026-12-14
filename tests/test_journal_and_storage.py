"""Tests for storage backends, journal persistence, legacy migration, and fail-closed checks."""

from __future__ import annotations

import pytest

from herohealth import (
    AsyncFileSessionStore,
    AsyncInMemorySessionStore,
    DispenseJournalError,
    FileSessionStore,
    InMemorySessionStore,
    TokenSet,
)
from herohealth.dispense import DispenseJournal
from herohealth.journal import (
    AS_NEEDED_DISPENSE_ATTEMPT_RETENTION_SECONDS,
    as_needed_block_reason,
    build_legacy_scheduled_markers,
    merge_as_needed_records_for_verification,
    normalize_as_needed_attempts,
    normalize_scheduled_journal,
    prune_as_needed_attempts,
    prune_scheduled_journal,
    scheduled_block_reason,
    verify_as_needed_readback,
)


def test_sync_file_and_memory_stores_fail_closed_on_corruption(tmp_path):
    mem = InMemorySessionStore()
    assert mem.load() is None
    mem.save({"a": 1})
    assert mem.load() == {"a": 1}
    with pytest.raises(DispenseJournalError):
        mem.save(["not-a-dict"])  # type: ignore[arg-type]

    path = tmp_path / "state.json"
    fs = FileSessionStore(path)
    assert fs.load() is None
    fs.save({"identity": {"email": "a", "account_id": "1"}})
    assert fs.load() == {"identity": {"email": "a", "account_id": "1"}}

    path.write_text("{corrupt", encoding="utf-8")
    with pytest.raises(DispenseJournalError, match="corrupted"):
        fs.load()

    path.write_text("[]", encoding="utf-8")
    with pytest.raises(DispenseJournalError, match="JSON object"):
        fs.load()

    jpath = tmp_path / "dispense_journal.json"
    jpath.write_text("{bad", encoding="utf-8")
    with pytest.raises(DispenseJournalError, match="corrupted"):
        DispenseJournal(jpath).load()


async def test_async_file_and_memory_stores(tmp_path):
    mem = AsyncInMemorySessionStore()
    assert await mem.load() is None
    await mem.save({"k": "v"})
    assert await mem.load() == {"k": "v"}

    path = tmp_path / "async_state.json"
    afs = AsyncFileSessionStore(path)
    assert await afs.load() is None
    await afs.save({"hello": "world"})
    assert await afs.load() == {"hello": "world"}

    path.write_text("{bad", encoding="utf-8")
    with pytest.raises(DispenseJournalError):
        await afs.load()


def test_tokenset_ha_dict_compatibility():
    now = 1_700_000_000.0
    t = TokenSet.from_dict(
        {
            "access_token": "acc",
            "refresh_token": "ref",
            "expires_in": 3600,
            "created_at": now,
        }
    )
    assert t.expires_at == now + 3600
    assert t.to_dict()["access_token"] == "acc"

    with pytest.raises(ValueError):
        TokenSet.from_dict({"access_token": "acc", "expires_in": 0, "created_at": now})


def test_scheduled_journal_migration_and_pruning():
    now = 2_000_000_000.0
    journal = normalize_scheduled_journal(
        {"2099-01-01T10:00:00+00:00": {"status": "completed", "recorded_at": now}},
        legacy_last_dispense_id="2099-01-02T10:00:00+00:00",
        legacy_dispense_attempt={
            "state": "outcome_unknown",
            "scheduled_datetime": "2099-01-03T10:00:00+00:00",
        },
    )
    assert journal["2099-01-02T10:00:00+00:00"]["status"] == "completed"
    assert journal["2099-01-03T10:00:00+00:00"]["status"] == "outcome_unknown"

    last_id, attempt = build_legacy_scheduled_markers(journal)
    assert last_id is not None
    assert attempt == {
        "state": "outcome_unknown",
        "scheduled_datetime": "2099-01-03T10:00:00+00:00",
    }
    assert (
        scheduled_block_reason(journal, "2099-01-03T10:00:00+00:00") == "dispense_outcome_unknown"
    )
    assert scheduled_block_reason(journal, "2099-01-01T10:00:00+00:00") == "duplicate_recent_dose"

    prune_scheduled_journal(journal, now_ts=5_000_000_000.0)
    assert journal == {}


def test_prn_journal_retention_and_readback_verification():
    now = 2_000_000.0
    attempts = normalize_as_needed_attempts(
        {
            "done": {"status": "completed", "recorded_at": now},
            "unk": {"status": "outcome_unknown", "recorded_at": now},
            "bad": {"status": ["invalid"], "recorded_at": now},
        }
    )
    assert set(attempts) == {"done", "unk"}
    assert (
        as_needed_block_reason(attempts, "done", now_ts=now + 10) == "duplicate_as_needed_dispense"
    )
    assert (
        as_needed_block_reason(attempts, "new-req", now_ts=now + 10)
        == "as_needed_dispense_outcome_unknown"
    )
    prune_as_needed_attempts(
        attempts, now_ts=now + AS_NEEDED_DISPENSE_ATTEMPT_RETENTION_SECONDS + 1
    )
    # completed expired after 48h, outcome_unknown NEVER expires
    assert "done" not in attempts
    assert "unk" in attempts

    identity = {"email": "u@example.invalid", "account_id": "a"}
    expected = {"req1": {"status": "outcome_unknown", "recorded_at": now}}
    merged = merge_as_needed_records_for_verification(
        None, expected, identity, {"identity": identity}
    )
    verified = verify_as_needed_readback(merged, expected, identity)
    assert verified == expected

    with pytest.raises(DispenseJournalError, match="different session identity"):
        verify_as_needed_readback(
            {"identity": {"email": "other", "account_id": "a"}}, expected, identity
        )
    with pytest.raises(DispenseJournalError, match="did not match"):
        verify_as_needed_readback(
            {
                "identity": identity,
                "as_needed_dispense_attempts": {
                    "req1": {"status": "completed", "recorded_at": now}
                },
            },
            expected,
            identity,
        )
