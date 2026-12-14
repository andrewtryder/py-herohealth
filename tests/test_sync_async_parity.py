"""Parameterized behavioral contract tests ensuring HeroClient and AsyncHeroClient parity."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

import aiohttp
import httpx
import pytest

from herohealth import (
    AsyncFileSessionStore,
    AsyncHeroClient,
    AsyncInMemorySessionStore,
    AuthError,
    DispenseError,
    DispenseJournalError,
    DispenseOutcomeUnknown,
    HeroClient,
    InMemorySessionStore,
    RateLimitError,
    TokenSet,
)


class _SyncMockTransport:
    def __init__(self, handler: Any) -> None:
        self._handler = handler

    def make_client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self._handler))


class _AsyncResponse:
    def __init__(
        self,
        status: int = 200,
        *,
        json_data: Any = None,
        text_data: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self._json = json_data
        self._text = (
            text_data
            if text_data is not None
            else (json.dumps(json_data) if json_data is not None else "")
        )
        self.headers = headers or {"content-type": "application/json"}
        self.url = "https://cloud.herohealth.com/"

    async def __aenter__(self) -> _AsyncResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def json(self, content_type: Any = None) -> Any:
        if self._json is None:
            return json.loads(self._text)
        return self._json

    async def text(self) -> str:
        return self._text


class _AsyncSessionStub:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.headers: dict[str, str] = {}
        self.cookie_jar: list[Any] = []
        self.closed = False
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.ws_connect_impl: Any = None

    def request(self, method: str, url: str, **kwargs: Any) -> _AsyncResponse:
        self.calls.append((method, url, kwargs))
        return self._handler(method, url, kwargs)

    def get(self, url: str, **kwargs: Any) -> _AsyncResponse:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> _AsyncResponse:
        return self.request("POST", url, **kwargs)

    def ws_connect(self, *args: Any, **kwargs: Any) -> Any:
        assert self.ws_connect_impl is not None
        return self.ws_connect_impl(*args, **kwargs)

    async def close(self) -> None:
        self.closed = True


class _SyncWS:
    def __init__(self, inbound: list[dict[str, Any]]) -> None:
        self._inbound = [json.dumps(m) for m in inbound]
        self.sent: list[dict[str, Any]] = []

    def __enter__(self) -> _SyncWS:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def send(self, data: str) -> None:
        self.sent.append(json.loads(data))

    def recv(self, timeout: float | None = None) -> str:
        if not self._inbound:
            raise TimeoutError("no more messages")
        return self._inbound.pop(0)


class _AsyncWS:
    def __init__(self, inbound: list[dict[str, Any]]) -> None:
        self._inbound = [
            type("Msg", (), {"type": aiohttp.WSMsgType.TEXT, "data": json.dumps(m)})()
            for m in inbound
        ]
        self.sent: list[dict[str, Any]] = []

    async def __aenter__(self) -> _AsyncWS:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    def __aiter__(self) -> _AsyncWS:
        return self

    async def __anext__(self) -> Any:
        if not self._inbound:
            raise StopAsyncIteration
        return self._inbound.pop(0)

    async def send_json(self, payload: dict[str, Any]) -> None:
        self.sent.append(payload)


def _scheduled_frames(
    *,
    dry_run: bool,
    complete: bool = True,
    scheduled_datetime: str = "2099-01-01T12:00:00+00:00",
    account_id: str = "acct-1",
) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = [
        {"type": "response_authorization", "payload": {"status": "success"}},
        {
            "type": "dispense_frontend_preflight_status",
            "payload": {"status": True, "can_dispense": True, "account_id": account_id},
        },
    ]
    if not dry_run:
        frames.append({"type": "dispense_frontend_started", "payload": {"account_id": account_id}})
        if complete:
            frames.append(
                {
                    "type": "dispense_frontend_completed",
                    "payload": {
                        "status": True,
                        "account_id": account_id,
                        "scheduled_datetime": scheduled_datetime,
                    },
                }
            )
    return frames


def _prn_frames(
    *, dry_run: bool, complete: bool = True, account_id: str = "acct-1"
) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = [
        {"type": "response_authorization", "payload": {"status": "success"}},
        {
            "type": "dispense_frontend_preflight_status",
            "payload": {
                "type": "unscheduled_dose",
                "account_id": account_id,
                "hero_pill_id": 101,
                "status": True,
                "required_passcode": False,
                "max_unscheduled_qty": 3,
            },
        },
    ]
    if not dry_run:
        frames.append(
            {
                "type": "dispense_frontend_started",
                "payload": {
                    "dispense_type": "unscheduled_dose",
                    "account_id": account_id,
                    "hero_pill_id": 101,
                },
            }
        )
        if complete:
            frames.append(
                {
                    "type": "dispense_frontend_completed",
                    "payload": {
                        "dispense_type": "unscheduled_dose",
                        "account_id": account_id,
                        "hero_pill_id": 101,
                        "status": True,
                    },
                }
            )
    return frames


@pytest.mark.parametrize("mode", ["sync", "async"])
async def test_parity_headers_account_override_and_target_validation(mode: str, tmp_path: Path):
    seen: list[tuple[str, dict[str, str]]] = []

    if mode == "sync":

        def sync_handler(req: httpx.Request) -> httpx.Response:
            seen.append((str(req.url), dict(req.headers)))
            return httpx.Response(200, json={"ok": True})

        http = _SyncMockTransport(sync_handler).make_client()
        with HeroClient(
            token_path=tmp_path / "tokens.json",
            account_id="acct-1",
            http=http,
            use_env=False,
            load_dotenv=False,
        ) as client:
            client.tokens = TokenSet("tok", expires_at=9_999_999_999)
            assert client.user.status(account_id="acct-2") == {"ok": True}
            assert client.device.check_app_version() == {"ok": True}
            with pytest.raises(ValueError, match="relative path"):
                client.get_json("https://evil.example/steal")
            with pytest.raises(ValueError, match="HTTPS origin"):
                client.get_json("https://evil.example/steal", auth=False)
            with pytest.raises(ValueError, match="Host header"):
                client.get_json("/frontend/user-status/", headers={"Host": "evil.example"})
        http.close()
    else:

        def async_handler(_m: str, url: str, kw: dict[str, Any]) -> _AsyncResponse:
            seen.append((url, dict(kw.get("headers") or {})))
            return _AsyncResponse(json_data={"ok": True})

        sess = _AsyncSessionStub(async_handler)
        async with AsyncHeroClient(
            account_id="acct-1",
            session=sess,  # type: ignore[arg-type]
            tokens=TokenSet("tok", expires_at=9_999_999_999),
        ) as client:
            assert await client.user.status(account_id="acct-2") == {"ok": True}
            assert await client.device.check_app_version() == {"ok": True}
            with pytest.raises(ValueError, match="relative path"):
                await client.get_json("https://evil.example/steal")
            with pytest.raises(ValueError, match="HTTPS origin"):
                await client.get_json("https://evil.example/steal", auth=False)
            with pytest.raises(ValueError, match="Host header"):
                await client.get_json("/frontend/user-status/", headers={"Host": "evil.example"})

    assert seen[0][0] == "https://cloud.herohealth.com/frontend/user-status/"
    assert seen[0][1]["authorization"] == "Bearer tok"
    assert seen[0][1]["x-hero-account"] == "acct-2"
    assert "authorization" not in seen[1][1]


@pytest.mark.parametrize("mode", ["sync", "async"])
async def test_parity_account_discovery_and_rate_limit(mode: str, tmp_path: Path):
    def make_payload(url: str) -> tuple[int, Any, dict[str, str]]:
        if "caregiver-patient-list" in url:
            return 200, {"results": []}, {}
        if "user-status" in url:
            return 200, {"account_id": 4242}, {}
        return 404, {}, {}

    if mode == "sync":
        http = _SyncMockTransport(
            lambda req: httpx.Response(
                make_payload(str(req.url))[0], json=make_payload(str(req.url))[1]
            )
        ).make_client()
        with HeroClient(
            token_path=tmp_path / "t.json", http=http, use_env=False, load_dotenv=False
        ) as client:
            client.tokens = TokenSet("tok", expires_at=9_999_999_999)
            assert client.discover_accounts() == [{"account_id": "4242"}]

            client._http.close()
            client._http = _SyncMockTransport(
                lambda _req: httpx.Response(429, headers={"Retry-After": "15"})
            ).make_client()
            with pytest.raises(RateLimitError) as err:
                client.discover_accounts()
            assert err.value.retry_after == 15
        http.close()
    else:
        sess = _AsyncSessionStub(
            lambda _m, url, _kw: _AsyncResponse(
                status=make_payload(url)[0], json_data=make_payload(url)[1]
            )
        )
        async with AsyncHeroClient(
            session=sess,  # type: ignore[arg-type]
            tokens=TokenSet("tok", expires_at=9_999_999_999),
        ) as client:
            assert await client.discover_accounts() == [{"account_id": "4242"}]

            sess._handler = lambda *_a: _AsyncResponse(status=429, headers={"Retry-After": "15"})
            with pytest.raises(RateLimitError) as err:
                await client.discover_accounts()
            assert err.value.retry_after == 15


@pytest.mark.parametrize("mode", ["sync", "async"])
async def test_parity_dispense_safety_defaults_duplicate_and_cross_mode_blocking(
    mode: str, tmp_path: Path
):
    now_iso = datetime.now(timezone.utc).isoformat()
    home_payload = {
        "dates": [
            {"times": [{"scheduled_datetime": now_iso, "doses": [{"state": "time_to_take"}]}]}
        ]
    }
    config_payload = {
        "config": {
            "pills": [{"slot": 1, "hero_pill_id": 101, "max_doses": 3, "stored_in_hero": True}]
        }
    }

    if mode == "sync":
        store = InMemorySessionStore()

        def handler(req: httpx.Request) -> httpx.Response:
            if "home-screen-doses" in str(req.url):
                return httpx.Response(200, json=home_payload)
            return httpx.Response(200, json=config_payload)

        http = _SyncMockTransport(handler).make_client()
        with HeroClient(
            token_path=tmp_path / "tok.json",
            account_id="acct-1",
            store=store,
            http=http,
            use_env=False,
            load_dotenv=False,
        ) as client:
            client.tokens = TokenSet("tok", expires_at=9_999_999_999)

            # Dry-run is default
            with patch(
                "herohealth.dispense.ws_connect",
                return_value=_SyncWS(_scheduled_frames(dry_run=True)),
            ):
                res = client.dispense()
            assert res["status"] == "preflight_ok"

            # Confirm without dry_run=False stays dry-run
            with patch(
                "herohealth.dispense.ws_connect",
                return_value=_SyncWS(_scheduled_frames(dry_run=True)),
            ):
                res2 = client.dispense(confirm=True)
            assert res2["status"] == "preflight_ok"

            # Confirmed scheduled dispense completes and blocks duplicate
            with patch(
                "herohealth.dispense.ws_connect",
                return_value=_SyncWS(_scheduled_frames(dry_run=False, scheduled_datetime=now_iso)),
            ):
                done = client.dispense(confirm=True, dry_run=False)
            assert done["status"] == "completed"
            assert client.dispense(confirm=True, dry_run=False)["reason"] == "duplicate_recent_dose"

            # PRN dry-run default, then live PRN with unknown outcome blocks scheduled and other PRNs
            with patch(
                "herohealth.dispense.ws_connect", return_value=_SyncWS(_prn_frames(dry_run=True))
            ):
                prn_dry = client.dispense_as_needed(101, 1)
            assert prn_dry["status"] == "preflight_ok"

            with patch(
                "herohealth.dispense.ws_connect",
                return_value=_SyncWS(_prn_frames(dry_run=False, complete=False)),
            ):
                with pytest.raises(DispenseOutcomeUnknown):
                    client.dispense_as_needed(
                        101, 1, request_id="prn-1", confirm=True, dry_run=False
                    )

            assert (
                client.dispense(confirm=True, dry_run=False)["reason"]
                == "as_needed_dispense_outcome_unknown"
            )
            with pytest.raises(DispenseError, match="as_needed_dispense_outcome_unknown"):
                client.dispense_as_needed(101, 1, request_id="prn-2", confirm=True, dry_run=False)
            assert client.acknowledge_as_needed_dispense() is True
            assert client.acknowledge_as_needed_dispense() is False
        http.close()
    else:
        store = AsyncInMemorySessionStore()

        def async_handler(_m: str, url: str, _kw: dict[str, Any]) -> _AsyncResponse:
            if "home-screen-doses" in url:
                return _AsyncResponse(json_data=home_payload)
            return _AsyncResponse(json_data=config_payload)

        sess = _AsyncSessionStub(async_handler)
        async with AsyncHeroClient(
            account_id="acct-1",
            store=store,
            session=sess,  # type: ignore[arg-type]
            tokens=TokenSet("tok", expires_at=9_999_999_999),
        ) as client:
            sess.ws_connect_impl = lambda *_a, **_kw: _AsyncWS(_scheduled_frames(dry_run=True))
            res = await client.dispense()
            assert res["status"] == "preflight_ok"

            res2 = await client.dispense(confirm=True)
            assert res2["status"] == "preflight_ok"

            sess.ws_connect_impl = lambda *_a, **_kw: _AsyncWS(
                _scheduled_frames(dry_run=False, scheduled_datetime=now_iso)
            )
            done = await client.dispense(confirm=True, dry_run=False)
            assert done["status"] == "completed"
            assert (await client.dispense(confirm=True, dry_run=False))[
                "reason"
            ] == "duplicate_recent_dose"

            sess.ws_connect_impl = lambda *_a, **_kw: _AsyncWS(_prn_frames(dry_run=True))
            prn_dry = await client.dispense_as_needed(101, 1)
            assert prn_dry["status"] == "preflight_ok"

            sess.ws_connect_impl = lambda *_a, **_kw: _AsyncWS(
                _prn_frames(dry_run=False, complete=False)
            )
            with pytest.raises(DispenseOutcomeUnknown):
                await client.dispense_as_needed(
                    101, 1, request_id="prn-1", confirm=True, dry_run=False
                )

            assert (await client.dispense(confirm=True, dry_run=False))[
                "reason"
            ] == "as_needed_dispense_outcome_unknown"
            with pytest.raises(DispenseError, match="as_needed_dispense_outcome_unknown"):
                await client.dispense_as_needed(
                    101, 1, request_id="prn-2", confirm=True, dry_run=False
                )
            assert await client.acknowledge_as_needed_dispense() is True
            assert await client.acknowledge_as_needed_dispense() is False


@pytest.mark.parametrize("mode", ["sync", "async"])
async def test_parity_account_scoping_and_ephemeral_fail_closed(mode: str, tmp_path: Path):
    future_iso = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    home_payload = {
        "dates": [
            {"times": [{"scheduled_datetime": future_iso, "doses": [{"state": "time_to_take"}]}]}
        ]
    }
    config_payload = {
        "config": {
            "pills": [{"slot": 1, "hero_pill_id": 101, "max_doses": 3, "stored_in_hero": True}]
        }
    }

    if mode == "sync":
        # persist_tokens=False without custom store fails closed on live dispense
        http = _SyncMockTransport(
            lambda req: httpx.Response(
                200, json=home_payload if "home-screen-doses" in str(req.url) else config_payload
            )
        ).make_client()
        with HeroClient(
            token_path=tmp_path / "tok.json",
            account_id="acct-a",
            persist_tokens=False,
            http=http,
            use_env=False,
            load_dotenv=False,
        ) as ephem:
            ephem.tokens = TokenSet("tok", expires_at=9_999_999_999)
            with pytest.raises(DispenseJournalError):
                ephem.dispense(confirm=True, dry_run=False)
            with pytest.raises(DispenseJournalError):
                ephem.dispense_as_needed(101, 1, confirm=True, dry_run=False)

        with HeroClient(
            token_path=tmp_path / "tok.json",
            account_id="acct-a",
            persist_tokens=False,
            store=InMemorySessionStore(),
            http=http,
            use_env=False,
            load_dotenv=False,
        ) as ephem_mem:
            ephem_mem.tokens = TokenSet("tok", expires_at=9_999_999_999)
            with pytest.raises(DispenseJournalError):
                ephem_mem.dispense(confirm=True, dry_run=False)
            with pytest.raises(DispenseJournalError):
                ephem_mem.dispense_as_needed(101, 1, confirm=True, dry_run=False)

        # Shared directory: account A hold does not block account B
        with HeroClient(
            token_path=tmp_path / "shared.json",
            account_id="acct-a",
            http=http,
            use_env=False,
            load_dotenv=False,
        ) as client_a:
            client_a.tokens = TokenSet("tok", expires_at=9_999_999_999)
            with patch(
                "herohealth.dispense.ws_connect",
                return_value=_SyncWS(
                    _prn_frames(dry_run=False, complete=False, account_id="acct-a")
                ),
            ):
                with pytest.raises(DispenseOutcomeUnknown):
                    client_a.dispense_as_needed(
                        101, 1, request_id="req-a", confirm=True, dry_run=False
                    )

        with HeroClient(
            token_path=tmp_path / "shared.json",
            account_id="acct-b",
            http=http,
            use_env=False,
            load_dotenv=False,
        ) as client_b:
            client_b.tokens = TokenSet("tok", expires_at=9_999_999_999)
            with patch(
                "herohealth.dispense.ws_connect",
                return_value=_SyncWS(
                    _prn_frames(dry_run=False, complete=True, account_id="acct-b")
                ),
            ):
                res_b = client_b.dispense_as_needed(
                    101, 1, request_id="req-b", confirm=True, dry_run=False
                )
            assert res_b["status"] == "completed"
        http.close()
    else:
        sess = _AsyncSessionStub(
            lambda _m, url, _kw: _AsyncResponse(
                json_data=home_payload if "home-screen-doses" in url else config_payload
            )
        )
        # Implicit in-memory store (no store/token_path/config) fails closed on live dispense
        async with AsyncHeroClient(
            account_id="acct-a",
            session=sess,  # type: ignore[arg-type]
            tokens=TokenSet("tok", expires_at=9_999_999_999),
        ) as ephem:
            with pytest.raises(DispenseJournalError):
                await ephem.dispense(confirm=True, dry_run=False)
            with pytest.raises(DispenseJournalError):
                await ephem.dispense_as_needed(101, 1, confirm=True, dry_run=False)

        # File-backed store preserves identity-scoped isolation
        store_a = AsyncFileSessionStore(tmp_path / "async_a.json")
        async with AsyncHeroClient(
            account_id="acct-a",
            email="a@example.invalid",
            store=store_a,
            session=sess,  # type: ignore[arg-type]
            tokens=TokenSet("tok", expires_at=9_999_999_999),
        ) as client_a:
            sess.ws_connect_impl = lambda *_a, **_kw: _AsyncWS(
                _prn_frames(dry_run=False, complete=False, account_id="acct-a")
            )
            with pytest.raises(DispenseOutcomeUnknown):
                await client_a.dispense_as_needed(
                    101, 1, request_id="req-a", confirm=True, dry_run=False
                )

        async with AsyncHeroClient(
            account_id="acct-b",
            email="b@example.invalid",
            store=store_a,
            session=sess,  # type: ignore[arg-type]
            tokens=TokenSet("tok", expires_at=9_999_999_999),
        ) as client_b:
            await client_b.load_persisted_state()
            assert client_b.as_needed_dispense_pending is False


@pytest.mark.parametrize("mode", ["sync", "async"])
async def test_parity_refresh_rotation_hash_and_missing_refresh_error(mode: str, tmp_path: Path):
    from herohealth.auth import AsyncOAuthClient, OAuthClient

    if mode == "sync":
        http = _SyncMockTransport(
            lambda _req: httpx.Response(
                200,
                json={"access_token": "acc-2", "refresh_token": "ref-2", "expires_in": 3600},
            )
        ).make_client()
        with OAuthClient(http=http) as oauth:
            tok = oauth.refresh_access_token("ref-1")
            assert tok.access_token == "acc-2"
            assert tok.refresh_token == "ref-2"
            assert tok.previous_refresh_hash is not None
        http.close()

        with HeroClient(token_path=tmp_path / "tok.json", use_env=False, load_dotenv=False) as c:
            c.tokens = TokenSet("old", expires_at=0)
            with pytest.raises(AuthError, match="cannot be refreshed"):
                c.ensure_auth()
    else:
        sess = _AsyncSessionStub(
            lambda *_a: _AsyncResponse(
                json_data={"access_token": "acc-2", "refresh_token": "ref-2", "expires_in": 3600}
            )
        )
        async with AsyncOAuthClient(session=sess) as oauth:  # type: ignore[arg-type]
            tok = await oauth.refresh_access_token("ref-1")
            assert tok.access_token == "acc-2"
            assert tok.refresh_token == "ref-2"
            assert tok.previous_refresh_hash is not None

        async with AsyncHeroClient(account_id="acct") as c:
            c.tokens = TokenSet("old", expires_at=0)
            with pytest.raises(AuthError, match="cannot be refreshed"):
                await c.ensure_auth()


async def test_concurrent_load_persisted_state_and_protocol_correlations(tmp_path: Path):
    from herohealth.protocol import DispenseStateMachine

    loads = 0

    class CountingStore:
        async def load(self) -> dict[str, Any] | None:
            nonlocal loads
            loads += 1
            await asyncio.sleep(0.01)
            return {
                "identity": {"email": "u@example.invalid", "account_id": "acct"},
                "tokens": TokenSet("tok", expires_at=9_999_999_999).to_dict(),
                "as_needed_dispense_attempts": {
                    "req-1": {"status": "outcome_unknown", "recorded_at": time.time()}
                },
            }

        async def save(self, data: dict[str, Any]) -> None:
            return None

    c = AsyncHeroClient(
        email="u@example.invalid",
        account_id="acct",
        store=CountingStore(),  # type: ignore[arg-type]
    )
    await asyncio.gather(
        c.load_persisted_state(), c.load_persisted_state(), c.load_persisted_state()
    )
    assert loads == 1
    assert c.as_needed_dispense_pending is True

    # DispenseStateMachine correlation and error checks on started/completed
    m = DispenseStateMachine(
        mode="scheduled_dose",
        access_token="t",
        account_id="acct",
        scheduled_datetime="2099-01-01T12:00:00Z",
        dry_run=False,
    )
    m.handle_frame(json.dumps({"type": "response_authorization", "payload": {"status": "success"}}))
    m.handle_frame(
        json.dumps(
            {
                "type": "dispense_frontend_preflight_status",
                "payload": {"status": True, "account_id": "acct"},
            }
        )
    )
    with pytest.raises(DispenseError, match="account ID mismatch"):
        m.handle_frame(
            json.dumps({"type": "dispense_frontend_started", "payload": {"account_id": "wrong"}})
        )
    with pytest.raises(DispenseError, match="ambiguous data"):
        m.handle_frame(
            json.dumps({"type": "dispense_frontend_completed", "payload": {"error": "jammed"}})
        )
    with pytest.raises(DispenseError, match="datetime mismatch"):
        m.handle_frame(
            json.dumps(
                {
                    "type": "dispense_frontend_completed",
                    "payload": {"status": True, "scheduled_datetime": "other"},
                }
            )
        )
    with pytest.raises(DispenseError, match="dispense failure"):
        m.handle_frame(
            json.dumps({"type": "dispense_frontend_completed", "payload": {"status": False}})
        )
