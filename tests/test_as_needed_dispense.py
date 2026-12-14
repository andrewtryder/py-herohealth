"""Sync and async as-needed (PRN) dispensing, preflight, and inventory validation tests."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest

from herohealth import (
    AsNeededDispenseDenied,
    AsyncHeroClient,
    AsyncInMemorySessionStore,
    DispenseError,
    DispenseJournalError,
    DispenseOutcomeUnknown,
    HeroClient,
    HeroConnectionError,
    TokenSet,
)
from herohealth.cli import main as cli_main
from herohealth.dispense import async_dispense_as_needed_dose, dispense_as_needed_dose
from herohealth.eligibility import (
    evaluate_dispense_eligibility,
    find_loaded_pill,
    has_unknown_scheduled_dispense,
    hero_pill_id_text,
    is_as_needed_enabled,
)


class FakeSyncWS:
    def __init__(self, inbound: list[dict]) -> None:
        self._inbound = [json.dumps(m) for m in inbound]
        self.sent: list[dict] = []

    def __enter__(self) -> FakeSyncWS:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def send(self, data: str) -> None:
        self.sent.append(json.loads(data))

    def recv(self, timeout: float | None = None) -> str:
        if not self._inbound:
            raise TimeoutError("no more messages")
        return self._inbound.pop(0)


class FakeAsyncWS:
    def __init__(self, messages: list[Any], *, fail_on_start: bool = False) -> None:
        self.messages = list(messages)
        self.sent: list[dict] = []
        self.closed = 0
        self.fail_on_start = fail_on_start

    async def __aenter__(self) -> FakeAsyncWS:
        return self

    async def __aexit__(self, *args: object) -> None:
        self.closed += 1

    def __aiter__(self) -> FakeAsyncWS:
        return self

    async def __anext__(self) -> Any:
        if not self.messages:
            raise StopAsyncIteration
        return self.messages.pop(0)

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)
        if self.fail_on_start and payload["type"] == "dispense_frontend_start":
            raise aiohttp.ClientConnectionError("closed")


class FakeWSSession:
    def __init__(self, ws: FakeAsyncWS) -> None:
        self.ws = ws

    def ws_connect(self, *_args: object, **_kwargs: object) -> FakeAsyncWS:
        return self.ws


def _ws_msg(payload: dict) -> Any:
    return type("Message", (), {"type": aiohttp.WSMsgType.TEXT, "data": json.dumps(payload)})()


def _prn_flow(
    *, dry_run: bool = False, preflight_overrides: dict | None = None, complete: bool = True
):
    preflight = {
        "type": "unscheduled_dose",
        "account_id": "acc",
        "hero_pill_id": 123,
        "status": True,
        "required_passcode": False,
        "max_unscheduled_qty": 3,
    }
    if preflight_overrides:
        preflight.update(preflight_overrides)
    msgs = [
        {"type": "response_authorization", "payload": {"status": "success"}},
        {"type": "dispense_frontend_preflight_status", "payload": preflight},
    ]
    if not dry_run:
        msgs.append(
            {
                "type": "dispense_frontend_started",
                "payload": {
                    "dispense_type": "unscheduled_dose",
                    "account_id": "acc",
                    "hero_pill_id": 123,
                },
            }
        )
        if complete:
            msgs.append(
                {
                    "type": "dispense_frontend_completed",
                    "payload": {
                        "dispense_type": "unscheduled_dose",
                        "account_id": "acc",
                        "hero_pill_id": 123,
                        "status": True,
                    },
                }
            )
    return msgs


def test_sync_and_async_prn_dry_run_and_confirm():
    fake_sync = FakeSyncWS(_prn_flow(dry_run=True))
    with patch("herohealth.dispense.ws_connect", return_value=fake_sync):
        res = dispense_as_needed_dose(
            ws_url="wss://example/ws",
            headers={},
            access_token="tok",
            account_id="acc",
            hero_pill_id=123,
            qty=2,
            dry_run=True,
        )
    assert res["status"] == "preflight_ok"
    assert res["dry_run"] is True
    assert res["quantity"] == 2
    assert not any(m["type"] == "dispense_frontend_start" for m in fake_sync.sent)

    fake_sync_live = FakeSyncWS(_prn_flow(dry_run=False))
    started = []
    with patch("herohealth.dispense.ws_connect", return_value=fake_sync_live):
        res_live = dispense_as_needed_dose(
            ws_url="wss://example/ws",
            headers={},
            access_token="tok",
            account_id="acc",
            hero_pill_id=123,
            qty=2,
            dry_run=False,
            on_start_sent=lambda: started.append(True),
        )
    assert res_live["status"] == "completed"
    assert started == [True]
    assert fake_sync_live.sent[-1]["payload"]["qty"] == 2


async def test_async_prn_preflight_denials_and_timeout_extension():
    for overrides, expected_reason in [
        ({"required_passcode": True}, "as_needed_passcode_required"),
        ({"required_passcode": "yes"}, "as_needed_preflight_unverified"),
        ({"status": False}, "as_needed_preflight_unverified"),
        ({"max_unscheduled_qty": 0}, "as_needed_preflight_unverified"),
        ({"max_unscheduled_qty": True}, "as_needed_preflight_unverified"),
        ({"max_unscheduled_qty": 1}, "as_needed_quantity_exceeds_max"),
    ]:
        ws = FakeAsyncWS(
            [_ws_msg(m) for m in _prn_flow(dry_run=True, preflight_overrides=overrides)]
        )
        with pytest.raises(AsNeededDispenseDenied) as caught:
            await async_dispense_as_needed_dose(
                session=FakeWSSession(ws),  # type: ignore[arg-type]
                ws_url="wss://example/ws",
                headers={},
                access_token="tok",
                account_id="acc",
                hero_pill_id=123,
                qty=2,
                dry_run=False,
            )
        assert caught.value.reason == expected_reason
        assert not any(m["type"] == "dispense_frontend_start" for m in ws.sent)

    # Explicit passcode allowed when required_passcode=True
    ws_pass = FakeAsyncWS(
        [
            _ws_msg(m)
            for m in _prn_flow(dry_run=False, preflight_overrides={"required_passcode": True})
        ]
    )
    res = await async_dispense_as_needed_dose(
        session=FakeWSSession(ws_pass),  # type: ignore[arg-type]
        ws_url="wss://example/ws",
        headers={},
        access_token="tok",
        account_id="acc",
        hero_pill_id=123,
        qty=2,
        passcode="1234",
        dry_run=False,
    )
    assert res["status"] == "completed"
    assert ws_pass.sent[-1]["payload"]["passcode"] == "1234"


async def test_async_prn_outcomes_unknown_and_journal_error():
    # Connection error on start send -> DispenseOutcomeUnknown
    ws_fail = FakeAsyncWS([_ws_msg(m) for m in _prn_flow(dry_run=False)], fail_on_start=True)
    with pytest.raises(DispenseOutcomeUnknown):
        await async_dispense_as_needed_dose(
            session=FakeWSSession(ws_fail),  # type: ignore[arg-type]
            ws_url="wss://example/ws",
            headers={},
            access_token="tok",
            account_id="acc",
            hero_pill_id=123,
            qty=1,
            dry_run=False,
        )

    # Connection error before connect -> HeroConnectionError
    class BadSession:
        def ws_connect(self, *_a: object, **_kw: object):
            raise aiohttp.ClientConnectionError("offline")

    with pytest.raises(HeroConnectionError):
        await async_dispense_as_needed_dose(
            session=BadSession(),  # type: ignore[arg-type]
            ws_url="wss://example/ws",
            headers={},
            access_token="tok",
            account_id="acc",
            hero_pill_id=123,
            qty=1,
            dry_run=False,
        )

    # DispenseJournalError in on_start_sent aborts before sending start
    ws_abort = FakeAsyncWS([_ws_msg(m) for m in _prn_flow(dry_run=False)])

    async def fail_journal() -> None:
        raise DispenseJournalError("disk full")

    with pytest.raises(DispenseJournalError):
        await async_dispense_as_needed_dose(
            session=FakeWSSession(ws_abort),  # type: ignore[arg-type]
            ws_url="wss://example/ws",
            headers={},
            access_token="tok",
            account_id="acc",
            hero_pill_id=123,
            qty=1,
            dry_run=False,
            on_start_sent=fail_journal,
        )
    assert not any(m["type"] == "dispense_frontend_start" for m in ws_abort.sent)


def test_inventory_validation_and_eligibility_helpers():
    assert hero_pill_id_text(12) == "12"
    assert hero_pill_id_text("abc") == "abc"
    assert hero_pill_id_text(" abc ") is None
    assert hero_pill_id_text(True) is None
    assert hero_pill_id_text(0) is None

    meds = [
        {"slot": 1, "hero_pill_id": 101, "max_doses": 2, "stored_in_hero": True},
        {"slot": 2, "hero_pill_id": 102, "max_doses": 0, "stored_in_hero": True},
        {"slot": 3, "hero_pill_id": 103, "max_doses": 2, "stored_in_hero": False},
    ]
    pill = find_loaded_pill(meds, "101")
    assert pill is not None and is_as_needed_enabled(pill)
    assert not is_as_needed_enabled(meds[1])
    assert find_loaded_pill(meds, "103") is None
    assert (
        find_loaded_pill([{"slot": 1, "hero_pill_id": 1}, {"slot": 1, "hero_pill_id": 2}], 1)
        is None
    )

    from datetime import datetime, timezone

    elig = evaluate_dispense_eligibility(
        {"dates": []},
        datetime.now(timezone.utc),
        as_needed_dispense_pending=True,
    )
    assert not elig.eligible and elig.reason == "as_needed_dispense_outcome_unknown"
    assert has_unknown_scheduled_dispense({"t": {"status": "outcome_unknown"}}) is True


async def test_async_client_prn_end_to_end_with_journal_and_ack(monkeypatch):
    store = AsyncInMemorySessionStore()
    client = AsyncHeroClient(
        account_id="acc",
        store=store,
        tokens=TokenSet("tok", expires_at=9_999_999_999),
    )

    async def fake_config() -> dict:
        return {"config": {"pills": [{"slot": 1, "hero_pill_id": 123, "max_doses": 3}]}}

    monkeypatch.setattr(client.device, "last_d2d_config", fake_config)

    ws_dry = FakeAsyncWS([_ws_msg(m) for m in _prn_flow(dry_run=True)])
    client._session = FakeWSSession(ws_dry)  # type: ignore[assignment]
    res_dry = await client.dispense_as_needed(123, 1)
    assert res_dry["status"] == "preflight_ok"

    # Confirm succeeds and deduplicates request_id
    ws_live = FakeAsyncWS([_ws_msg(m) for m in _prn_flow(dry_run=False)])
    client._session = FakeWSSession(ws_live)  # type: ignore[assignment]
    res_live = await client.dispense_as_needed(
        123, 1, request_id="req-1", dry_run=False, confirm=True
    )
    assert res_live["status"] == "completed"
    with pytest.raises(DispenseError, match="duplicate_as_needed_dispense"):
        await client.dispense_as_needed(123, 1, request_id="req-1", dry_run=False, confirm=True)

    # Unknown outcome blocks until acknowledged
    ws_unk = FakeAsyncWS([_ws_msg(m) for m in _prn_flow(dry_run=False, complete=False)])
    client._session = FakeWSSession(ws_unk)  # type: ignore[assignment]
    with pytest.raises(DispenseOutcomeUnknown):
        await client.dispense_as_needed(123, 1, request_id="req-2", dry_run=False, confirm=True)
    assert client.as_needed_dispense_pending is True
    with pytest.raises(DispenseError, match="as_needed_dispense_outcome_unknown"):
        await client.dispense_as_needed(123, 1, request_id="req-3", dry_run=False, confirm=True)
    assert await client.acknowledge_as_needed_dispense() is True
    assert client.as_needed_dispense_pending is False


def test_sync_client_prn_and_cli(tmp_path, monkeypatch):
    from herohealth import dispense as dispense_mod

    token_path = tmp_path / "tokens.json"
    TokenSet("tok", expires_at=9_999_999_999).save(token_path)

    with HeroClient(token_path=token_path, account_id="acc") as client:
        monkeypatch.setattr(
            client.device,
            "last_d2d_config",
            lambda: {"config": {"pills": [{"slot": 1, "hero_pill_id": 123, "max_doses": 3}]}},
        )
        monkeypatch.setattr(
            dispense_mod,
            "dispense_as_needed_dose",
            lambda **kw: (
                (kw["on_start_sent"]() if kw.get("on_start_sent") else None)
                or {"success": True, "status": "preflight_ok" if kw["dry_run"] else "completed"}
            ),
        )
        assert client.dispense_as_needed(123, 1)["status"] == "preflight_ok"
        assert (
            client.dispense_as_needed(123, 1, request_id="r1", dry_run=False, confirm=True)[
                "status"
            ]
            == "completed"
        )

        def fail_after_start(**kw):
            kw["on_start_sent"]()
            raise DispenseOutcomeUnknown("lost")

        monkeypatch.setattr(dispense_mod, "dispense_as_needed_dose", fail_after_start)
        with pytest.raises(DispenseOutcomeUnknown):
            client.dispense_as_needed(123, 1, request_id="r2", dry_run=False, confirm=True)
        assert client.acknowledge_as_needed_dispense() is True
        assert client.acknowledge_as_needed_dispense() is False

    # CLI dispense-as-needed and acknowledge-as-needed
    monkeypatch.setenv("HERO_ACCESS_TOKEN", "tok")
    monkeypatch.setenv("HERO_ACCOUNT_ID", "acc")
    with (
        patch.object(
            HeroClient,
            "dispense_as_needed",
            return_value={"success": True, "status": "preflight_ok"},
        ),
    ):
        assert cli_main(["dispense-as-needed", "123", "--quantity", "1"]) == 0
    with patch.object(HeroClient, "dispense_as_needed", side_effect=DispenseOutcomeUnknown("lost")):
        assert cli_main(["dispense-as-needed", "123", "--confirm"]) == 3
    with patch.object(HeroClient, "dispense_as_needed", side_effect=DispenseError("denied")):
        assert cli_main(["dispense-as-needed", "123"]) == 1
    assert cli_main(["acknowledge-as-needed", "--confirm"]) == 0


async def test_dispense_protocol_validation_timeouts_and_journal_abort():
    from herohealth.dispense import async_dispense_scheduled_dose
    from herohealth.protocol import DispenseStateMachine, parse_retry_after

    # parse_retry_after HTTP-date and invalid inputs
    assert parse_retry_after(None) is None
    assert parse_retry_after("not-a-date") is None
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0

    # Sync/async non-journal error in on_start_sent aborts BEFORE sending dispense_frontend_start
    ws_sync = FakeSyncWS(_prn_flow(dry_run=False))
    with patch("herohealth.dispense.ws_connect", return_value=ws_sync):
        with pytest.raises(DispenseJournalError, match="Could not persist"):
            dispense_as_needed_dose(
                ws_url="wss://example/ws",
                headers={},
                access_token="tok",
                account_id="acc",
                hero_pill_id=123,
                qty=1,
                dry_run=False,
                on_start_sent=lambda: (_ for _ in ()).throw(OSError("io boom")),
            )
    assert not any(m["type"] == "dispense_frontend_start" for m in ws_sync.sent)

    ws_async = FakeAsyncWS([_ws_msg(m) for m in _prn_flow(dry_run=False)])

    async def broken_cb() -> None:
        raise RuntimeError("storage boom")

    with pytest.raises(DispenseJournalError, match="Could not persist"):
        await async_dispense_as_needed_dose(
            session=FakeWSSession(ws_async),  # type: ignore[arg-type]
            ws_url="wss://example/ws",
            headers={},
            access_token="tok",
            account_id="acc",
            hero_pill_id=123,
            qty=1,
            dry_run=False,
            on_start_sent=broken_cb,
        )
    assert not any(m["type"] == "dispense_frontend_start" for m in ws_async.sent)

    # Non-TEXT WebSocket frame fails closed
    non_text = type("Message", (), {"type": aiohttp.WSMsgType.BINARY, "data": b"123"})()
    ws_bin = FakeAsyncWS([non_text])
    with pytest.raises(DispenseError, match="closed before dispense completed"):
        await async_dispense_scheduled_dose(
            session=FakeWSSession(ws_bin),  # type: ignore[arg-type]
            ws_url="wss://example/ws",
            headers={},
            access_token="tok",
            account_id="acc",
            scheduled_datetime="2026-10-14 12:00:00",
            dry_run=True,
        )

    # Timeout during connect/recv before start raises DispenseError, after start raises DispenseOutcomeUnknown
    class SlowWS(FakeAsyncWS):
        async def __anext__(self) -> Any:
            import asyncio

            await asyncio.sleep(1.0)
            raise StopAsyncIteration

    with pytest.raises(DispenseError, match="timed out"):
        await async_dispense_scheduled_dose(
            session=FakeWSSession(SlowWS([])),  # type: ignore[arg-type]
            ws_url="wss://example/ws",
            headers={},
            access_token="tok",
            account_id="acc",
            scheduled_datetime="2026-10-14 12:00:00",
            timeout_seconds=0.01,
            dry_run=True,
        )

    # DispenseStateMachine validation edge cases
    with pytest.raises(ValueError, match="Unsupported dispense mode"):
        DispenseStateMachine(mode="invalid", access_token="t", account_id="a")
    with pytest.raises(DispenseError, match="positive integer"):
        DispenseStateMachine(
            mode="unscheduled_dose", access_token="t", account_id="a", hero_pill_id=1, qty=0
        )
    with pytest.raises(DispenseError, match="pill ID"):
        DispenseStateMachine(
            mode="unscheduled_dose", access_token="t", account_id="a", hero_pill_id=True, qty=1
        )
    with pytest.raises(DispenseError, match="account ID"):
        DispenseStateMachine(
            mode="unscheduled_dose", access_token="t", account_id=None, hero_pill_id=1, qty=1
        )
