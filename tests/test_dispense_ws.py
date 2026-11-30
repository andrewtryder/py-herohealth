"""Offline WebSocket dispense state-machine tests with a fake socket."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from herohealth.dispense import DispenseError, dispense_scheduled_dose


class FakeWS:
    def __init__(self, inbound: list[dict]) -> None:
        self._inbound = [json.dumps(m) for m in inbound]
        self.sent: list[dict] = []
        self._i = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def send(self, data: str) -> None:
        self.sent.append(json.loads(data))

    def recv(self, timeout: float | None = None) -> str:
        if self._i >= len(self._inbound):
            raise TimeoutError("no more messages")
        msg = self._inbound[self._i]
        self._i += 1
        return msg


def _flow(*, dry_run: bool, complete: bool = True) -> list[dict]:
    msgs = [
        {"type": "response_authorization", "payload": {"status": "success"}},
        {
            "type": "dispense_frontend_preflight_status",
            "payload": {
                "status": True,
                "can_dispense": True,
                "account_id": "acc",
                "scheduled_datetime": "2026-10-14 12:00:00",
            },
        },
    ]
    if dry_run:
        return msgs
    msgs.append({"type": "dispense_frontend_started", "payload": {"account_id": "acc"}})
    if complete:
        msgs.append(
            {
                "type": "dispense_frontend_completed",
                "payload": {
                    "status": True,
                    "account_id": "acc",
                    "scheduled_datetime": "2026-10-14 12:00:00",
                },
            }
        )
    return msgs


def test_dry_run_stops_at_preflight():
    fake = FakeWS(_flow(dry_run=True))
    with patch("herohealth.dispense.ws_connect", return_value=fake):
        result = dispense_scheduled_dose(
            ws_url="wss://example/ws",
            headers={},
            access_token="tok",
            account_id="acc",
            scheduled_datetime="2026-10-14 12:00:00",
            dry_run=True,
        )
    assert result["status"] == "preflight_ok"
    assert result["dry_run"] is True
    types = [m["type"] for m in fake.sent]
    assert "request_authorization" in types
    assert "dispense_frontend_preflight_check" in types
    assert "dispense_frontend_start" not in types


def test_confirm_completes():
    fake = FakeWS(_flow(dry_run=False, complete=True))
    marked = []
    with patch("herohealth.dispense.ws_connect", return_value=fake):
        result = dispense_scheduled_dose(
            ws_url="wss://example/ws",
            headers={},
            access_token="tok",
            account_id="acc",
            scheduled_datetime="2026-10-14 12:00:00",
            dry_run=False,
            on_start_sent=lambda: marked.append(True),
        )
    assert result["status"] == "completed"
    assert marked == [True]
    assert any(m["type"] == "dispense_frontend_start" for m in fake.sent)


def test_preflight_reject():
    fake = FakeWS(
        [
            {"type": "response_authorization", "payload": {"status": "success"}},
            {"type": "dispense_frontend_preflight_status", "payload": {"status": False}},
        ]
    )
    with patch("herohealth.dispense.ws_connect", return_value=fake):
        with pytest.raises(DispenseError, match="preflight"):
            dispense_scheduled_dose(
                ws_url="wss://example/ws",
                headers={},
                access_token="tok",
                account_id="acc",
                scheduled_datetime="2026-10-14 12:00:00",
                dry_run=True,
            )


@pytest.mark.loopback
def test_real_websocket_preflight():
    import threading

    from websockets.sync.server import serve

    def handler(ws):
        assert json.loads(ws.recv())["type"] == "request_authorization"
        ws.send(json.dumps({"type": "response_authorization", "payload": {"status": "success"}}))
        assert json.loads(ws.recv())["type"] == "dispense_frontend_preflight_check"
        ws.send(
            json.dumps({"type": "dispense_frontend_preflight_status", "payload": {"status": True}})
        )

    with serve(handler, "127.0.0.1", 0) as server:
        port = server.socket.getsockname()[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = dispense_scheduled_dose(
                ws_url=f"ws://127.0.0.1:{port}",
                headers={"x-test": "value"},
                access_token="test-token",
                account_id="test-account",
                scheduled_datetime="2026-10-14 12:00:00",
                dry_run=True,
            )
            assert result["status"] == "preflight_ok"
        finally:
            server.shutdown()
            thread.join(timeout=5)


@pytest.mark.parametrize(
    ("messages", "error"),
    [
        (
            [{"type": "response_authorization", "payload": {"status": "failed"}}],
            "authorization failed",
        ),
        (
            [{"type": "dispense_frontend_preflight_status", "payload": {"status": True}}],
            "Unexpected preflight",
        ),
        ([{"type": "dispense_frontend_started", "payload": {}}], "Unexpected dispense started"),
        (
            [{"type": "dispense_frontend_completed", "payload": {}}],
            "Unexpected dispense completion",
        ),
        ([{"type": "response_authorization", "payload": []}], "malformed"),
        (
            [
                {"type": "response_authorization", "payload": {"status": "success"}},
                {
                    "type": "dispense_frontend_preflight_status",
                    "payload": {"status": True, "account_id": "wrong"},
                },
            ],
            "account ID mismatch",
        ),
        (
            [
                {"type": "response_authorization", "payload": {"status": "success"}},
                {
                    "type": "dispense_frontend_preflight_status",
                    "payload": {"status": True, "scheduled_datetime": "wrong"},
                },
            ],
            "datetime mismatch",
        ),
    ],
)
def test_invalid_messages_before_start_are_rejected(messages, error):
    fake = FakeWS(messages)
    with patch("herohealth.dispense.ws_connect", return_value=fake):
        with pytest.raises(DispenseError, match=error):
            dispense_scheduled_dose(
                ws_url="wss://example",
                headers={},
                access_token="token",
                account_id="acc",
                scheduled_datetime="date",
                dry_run=False,
            )
    assert not any(m["type"] == "dispense_frontend_start" for m in fake.sent)


def test_timeout_after_start_is_unknown():
    from herohealth import DispenseOutcomeUnknown

    fake = FakeWS(_flow(dry_run=False, complete=False))
    with patch("herohealth.dispense.ws_connect", return_value=fake):
        with pytest.raises(DispenseOutcomeUnknown, match="timed out after start"):
            dispense_scheduled_dose(
                ws_url="wss://example",
                headers={},
                access_token="token",
                account_id="acc",
                scheduled_datetime="2026-10-14 12:00:00",
                dry_run=False,
            )


def test_ping_and_message_are_handled():
    fake = FakeWS(
        [
            {"type": "request_ping"},
            {"type": "dispense_frontend_message", "payload": {"message": "ready"}},
            *_flow(dry_run=True),
        ]
    )
    with patch("herohealth.dispense.ws_connect", return_value=fake):
        result = dispense_scheduled_dose(
            ws_url="wss://example",
            headers={},
            access_token="token",
            account_id="acc",
            scheduled_datetime="2026-10-14 12:00:00",
        )
    assert result["messages"] == ["ready"]
    assert fake.sent[1]["type"] == "response_ping"
