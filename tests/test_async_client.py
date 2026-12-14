"""Tests for AsyncHeroClient, AsyncOAuthClient, async namespaces, and sync/async parity."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any
from urllib.parse import parse_qs

import aiohttp
import pytest

from herohealth import (
    AsyncHeroClient,
    AsyncInMemorySessionStore,
    AsyncOAuthClient,
    AuthError,
    HeroApiError,
    HeroClientConfig,
    HeroConnectionError,
    RateLimitError,
    ResponseValidationError,
    TokenSet,
)
from herohealth.protocol import pkce_challenge


class FakeAsyncResponse:
    def __init__(
        self,
        status: int = 200,
        *,
        json_data: Any = None,
        text_data: str | None = None,
        headers: dict[str, str] | None = None,
        url: str = "https://id.herohealth.com/login/",
    ) -> None:
        self.status = status
        self._json = json_data
        self._text = (
            text_data
            if text_data is not None
            else (json.dumps(json_data) if json_data is not None else "")
        )
        self.headers = headers or {"content-type": "application/json"}
        self.url = url

    async def __aenter__(self) -> FakeAsyncResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def json(self, content_type: Any = None) -> Any:
        if self._json is None:
            if not self._text:
                raise ValueError("empty")
            return json.loads(self._text)
        return self._json

    async def text(self) -> str:
        return self._text


class FakeAsyncSession:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.headers: dict[str, str] = {}
        self.cookie_jar: list[Any] = []
        self.closed = False
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeAsyncResponse:
        self.calls.append((method, url, kwargs))
        return self._handler(method, url, kwargs)

    def get(self, url: str, **kwargs: Any) -> FakeAsyncResponse:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> FakeAsyncResponse:
        return self.request("POST", url, **kwargs)

    async def close(self) -> None:
        self.closed = True


async def test_async_session_ownership_and_cleanup():
    injected_cloud = FakeAsyncSession(lambda *_: FakeAsyncResponse(json_data={}))
    injected_auth = FakeAsyncSession(lambda *_: FakeAsyncResponse(json_data={}))
    async with AsyncHeroClient(
        session=injected_cloud,  # type: ignore[arg-type]
        auth_session=injected_auth,  # type: ignore[arg-type]
        account_id="acct",
        tokens=TokenSet("tok"),
    ) as client:
        assert client.ws_url == "wss://cloud.herohealth.com/ws/frontend/"
    assert injected_cloud.closed is False
    assert injected_auth.closed is False

    owned = AsyncHeroClient(account_id="acct", tokens=TokenSet("tok"))
    sess = owned._get_session()
    auth_sess = owned.oauth._get_session()
    assert isinstance(sess.cookie_jar, aiohttp.DummyCookieJar)
    assert isinstance(auth_sess.cookie_jar, aiohttp.CookieJar)
    await owned.close()
    assert sess.closed is True
    assert auth_sess.closed is True


async def test_async_oauth_discover_and_password_login():
    state: dict[str, str] = {}

    def handler(method: str, url: str, kwargs: dict[str, Any]) -> FakeAsyncResponse:
        if url.endswith("/.well-known/oauth-authorization-server"):
            return FakeAsyncResponse(json_data={"issuer": "https://id.herohealth.com"})
        if method == "GET" and url.endswith("/login/step2"):
            return FakeAsyncResponse(
                status=200,
                text_data='<input name="csrfmiddlewaretoken" value="csrf1"><input name="visitor_id" value="v1">',
                headers={"content-type": "text/html"},
                url="https://id.herohealth.com/login/step2",
            )
        if method == "GET" and "/login/" in url:
            qs = parse_qs(url.split("?", 1)[1])
            state.update({k: v[0] for k, v in qs.items()})
            return FakeAsyncResponse(
                status=302,
                headers={"Location": "https://id.herohealth.com/login/step2"},
            )
        if method == "POST" and "/login/step2" in url:
            assert kwargs["data"]["csrfmiddlewaretoken"] == "csrf1"
            assert kwargs["data"]["visitor_id"] == "v1"
            assert kwargs["allow_redirects"] is False
            return FakeAsyncResponse(
                status=302,
                headers={"Location": f"heroapp://auth?code=authcode&state={state['state']}"},
            )
        if method == "POST" and url.endswith("/o/token/"):
            data = kwargs["data"]
            assert data["grant_type"] == "authorization_code"
            assert pkce_challenge(data["code_verifier"]) == state["code_challenge"]
            return FakeAsyncResponse(
                status=200,
                json_data={"access_token": "a1", "refresh_token": "r1", "expires_in": 3600},
            )
        return FakeAsyncResponse(status=404)

    fake_sess = FakeAsyncSession(handler)
    async with AsyncOAuthClient(session=fake_sess) as oauth:  # type: ignore[arg-type]
        meta = await oauth.discover()
        assert meta["issuer"] == "https://id.herohealth.com"
        tokens = await oauth.login_with_password("user@example.invalid", "pw")
        assert tokens.access_token == "a1"
        assert tokens.refresh_token == "r1"
    assert fake_sess.closed is False


@pytest.mark.parametrize(
    ("status", "body", "exc"),
    [
        (401, {}, AuthError),
        (403, {}, AuthError),
        (429, {}, RateLimitError),
        (503, {}, HeroConnectionError),
        (400, {"error": "invalid_grant"}, AuthError),
        (400, {"error": "invalid_request"}, AuthError),
        (404, {}, HeroApiError),
    ],
)
async def test_async_oauth_error_mapping(status: int, body: dict[str, Any], exc: type[Exception]):
    sess = FakeAsyncSession(
        lambda *_: FakeAsyncResponse(status=status, json_data=body, headers={"Retry-After": "12"})
    )
    oauth = AsyncOAuthClient(session=sess)  # type: ignore[arg-type]
    with pytest.raises(exc):
        await oauth.refresh("old-refresh")


async def test_async_oauth_rejects_untrusted_redirect_and_bad_json():
    sess = FakeAsyncSession(
        lambda *_: FakeAsyncResponse(status=302, headers={"Location": "https://evil.example/steal"})
    )
    oauth = AsyncOAuthClient(session=sess)  # type: ignore[arg-type]
    with pytest.raises(AuthError, match="unexpected destination"):
        await oauth.login_with_password("u@example.invalid", "pw")

    sess2 = FakeAsyncSession(lambda *_: FakeAsyncResponse(status=200, text_data="not-json"))
    oauth2 = AsyncOAuthClient(session=sess2)  # type: ignore[arg-type]
    with pytest.raises(HeroApiError):
        await oauth2.refresh("r")


async def test_async_coordinated_refresh_and_password_fallback():
    store = AsyncInMemorySessionStore()
    refresh_calls = 0
    login_calls = 0

    class FakeOAuth:
        async def refresh(self, token: str) -> TokenSet:
            nonlocal refresh_calls
            refresh_calls += 1
            await asyncio.sleep(0.02)
            if token == "dead-refresh":
                raise AuthError("revoked")
            return TokenSet("fresh-access", "rotated-refresh", expires_at=time.time() + 3600)

        async def login_with_password(self, email: str, password: str) -> TokenSet:
            nonlocal login_calls
            login_calls += 1
            return TokenSet("pw-access", "pw-refresh", expires_at=time.time() + 3600)

        async def close(self) -> None:
            return None

    client = AsyncHeroClient(
        email="user@example.invalid",
        password="secret",
        account_id="acct",
        store=store,
        tokens=TokenSet("expired", "good-refresh", expires_at=time.time() - 10),
    )
    client.oauth = FakeOAuth()  # type: ignore[assignment]
    t1, t2 = await asyncio.gather(client.ensure_auth(), client.ensure_auth())
    assert t1.access_token == "fresh-access"
    assert t2.access_token == "fresh-access"
    assert refresh_calls == 1
    assert login_calls == 0

    # Dead refresh falls back to password login
    client.tokens = TokenSet("expired", "dead-refresh", expires_at=time.time() - 10)
    t3 = await client.ensure_auth(force_refresh=True)
    assert t3.access_token == "pw-access"
    assert login_calls == 1
    saved = await store.load()
    assert saved is not None and saved["tokens"]["access_token"] == "pw-access"


async def test_async_execute_with_auth_retry_and_dead_credential_cleanup():
    store = AsyncInMemorySessionStore()

    class FailingOAuth:
        async def refresh(self, token: str) -> TokenSet:
            raise AuthError("revoked")

        async def login_with_password(self, email: str, password: str) -> TokenSet:
            raise AuthError("bad password")

        async def close(self) -> None:
            return None

    client = AsyncHeroClient(
        email="user@example.invalid",
        password="bad",
        account_id="acct",
        store=store,
        tokens=TokenSet("valid", "refresh", expires_at=time.time() + 3600),
    )
    client.oauth = FailingOAuth()  # type: ignore[assignment]

    async def op(_c: AsyncHeroClient) -> str:
        raise AuthError("rejected")

    with pytest.raises(AuthError):
        await client.execute_with_auth_retry(op)
    saved = await store.load()
    assert saved is not None and "tokens" not in saved


async def test_async_discover_accounts_with_primary_fallback():
    def handler(method: str, url: str, kwargs: dict[str, Any]) -> FakeAsyncResponse:
        if "/caregiver-patient-list/" in url:
            return FakeAsyncResponse(json_data=[])
        if "/user-status/" in url:
            return FakeAsyncResponse(json_data={"account_id": 4242})
        return FakeAsyncResponse(status=404)

    sess = FakeAsyncSession(handler)
    client = AsyncHeroClient(
        session=sess,  # type: ignore[arg-type]
        tokens=TokenSet("tok", expires_at=time.time() + 3600),
    )
    accounts = await client.discover_accounts()
    assert accounts == [{"account_id": "4242"}]
    await client.login()
    assert client.account_id == "4242"


async def test_async_fetch_snapshot_and_namespaces():
    def handler(method: str, url: str, kwargs: dict[str, Any]) -> FakeAsyncResponse:
        if "/check-hero-offline/" in url:
            return FakeAsyncResponse(json_data={"hero_offline": False})
        if "/user-status/" in url:
            return FakeAsyncResponse(
                json_data={
                    "device_nickname": "Kitchen Hero",
                    "serial": "SER-1",
                    "device_timezone": "America/New_York",
                    "device_manifest": {"model": 2, "family": 3},
                }
            )
        if "/last-d2d-config/" in url:
            return FakeAsyncResponse(
                json_data={
                    "config": {
                        "pills": [
                            {
                                "slot": 1,
                                "name": "Med A",
                                "pill_level_enum": "LOW",
                                "hero_pill_id": 10,
                                "max_doses": 2,
                            }
                        ]
                    }
                }
            )
        if "/home-screen-doses/" in url:
            return FakeAsyncResponse(json_data={"dates": []})
        if "/get-home-screen-events/" in url:
            return FakeAsyncResponse(json_data={"today": [], "yesterday": []})
        if "/stats/" in url:
            return FakeAsyncResponse(json_data={"stats": {"doses_taken": 5}})
        if "/pills-by-schedules/" in url:
            return FakeAsyncResponse(json_data={"schedules": []})
        if "/user-flags/" in url:
            return FakeAsyncResponse(json_data={"in_vacation_mode": True})
        if "/check-app-version/" in url:
            assert "authorization" not in kwargs["headers"]
            return FakeAsyncResponse(json_data={"version": "3.14.0"})
        return FakeAsyncResponse(json_data={"ok": True})

    sess = FakeAsyncSession(handler)
    async with AsyncHeroClient(
        session=sess,  # type: ignore[arg-type]
        account_id="acct",
        tokens=TokenSet("tok", expires_at=time.time() + 3600),
    ) as client:
        snap = await client.fetch_snapshot(today="2026-10-14")
        assert snap["vacation_mode"] is True
        assert snap["medications"][0]["is_low"] is True
        assert snap["device_metadata"].model == "Model 2"
        assert snap["device_metadata"].hw_version == "Family 3"
        assert snap["device_metadata"].serial_number == "SER-1"
        assert snap["stats"]["stats"]["doses_taken"] == 5

        assert await client.device.check_app_version() == {"version": "3.14.0"}
        assert await client.user.details() == {"ok": True}
        assert await client.user.details_v4() == {"ok": True}
        assert await client.schedule.vacation_get() == {"ok": True}
        assert await client.insights.milestones() == {"ok": True}
        assert await client.settings.safety_read() == {"ok": True}
        assert await client.onboarding.pending_setup_actions() == {"ok": True}
        assert await client.raw.call("POST", "/frontend/custom/", {"a": 1}) == {"ok": True}


async def test_async_fetch_snapshot_validation_and_http_errors():
    sess_bad = FakeAsyncSession(lambda *_: FakeAsyncResponse(json_data={"bad": True}))
    client = AsyncHeroClient(
        session=sess_bad,  # type: ignore[arg-type]
        account_id="acct",
        tokens=TokenSet("tok", expires_at=time.time() + 3600),
    )
    with pytest.raises(ResponseValidationError):
        await client.fetch_snapshot()

    sess_500 = FakeAsyncSession(lambda *_: FakeAsyncResponse(status=500))
    client_500 = AsyncHeroClient(
        session=sess_500,  # type: ignore[arg-type]
        account_id="acct",
        tokens=TokenSet("tok", expires_at=time.time() + 3600),
    )
    with pytest.raises(HeroApiError):
        await client_500.home.doses()

    sess_429 = FakeAsyncSession(
        lambda *_: FakeAsyncResponse(status=429, headers={"Retry-After": "30"})
    )
    client_429 = AsyncHeroClient(
        session=sess_429,  # type: ignore[arg-type]
        account_id="acct",
        tokens=TokenSet("tok", expires_at=time.time() + 3600),
    )
    with pytest.raises(RateLimitError) as err:
        await client_429.home.doses()
    assert err.value.retry_after == 30


async def test_async_client_does_not_read_env_unless_enabled(monkeypatch):
    monkeypatch.setenv("HERO_ACCESS_TOKEN", "env-tok")
    monkeypatch.setenv("HERO_ACCOUNT_ID", "env-acct")
    client = AsyncHeroClient()
    assert client.account_id is None
    with pytest.raises(AuthError):
        await client.login()

    cfg = HeroClientConfig.from_sources(use_env=False, load_dotenv=False)
    assert cfg.account_id is None


async def test_async_client_scheduled_dispense_and_store_reload(tmp_path):
    from datetime import datetime, timezone

    from herohealth import AsyncFileSessionStore, DispenseOutcomeUnknown

    store = AsyncFileSessionStore(tmp_path / "session.json")
    now_iso = datetime.now(timezone.utc).isoformat()
    home_payload = {
        "dates": [
            {"times": [{"scheduled_datetime": now_iso, "doses": [{"state": "time_to_take"}]}]}
        ]
    }

    def handler(method: str, url: str, kwargs: dict[str, Any]) -> FakeAsyncResponse:
        if "/home-screen-doses/" in url:
            return FakeAsyncResponse(json_data=home_payload)
        return FakeAsyncResponse(json_data={"ok": True})

    sess = FakeAsyncSession(handler)

    class FakeWS:
        def __init__(self, msgs):
            self.msgs = list(msgs)
            self.sent = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self.msgs:
                raise StopAsyncIteration
            return self.msgs.pop(0)

        async def send_json(self, p):
            self.sent.append(p)

    def _m(p):
        return type("M", (), {"type": aiohttp.WSMsgType.TEXT, "data": json.dumps(p)})()

    def ws_connect_dry(*a, **kw):
        return FakeWS(
            [
                _m({"type": "response_authorization", "payload": {"status": "success"}}),
                _m(
                    {
                        "type": "dispense_frontend_preflight_status",
                        "payload": {
                            "status": True,
                            "can_dispense": True,
                            "account_id": "acct",
                            "scheduled_datetime": now_iso,
                        },
                    }
                ),
            ]
        )

    sess.ws_connect = ws_connect_dry  # type: ignore[attr-defined]
    client = AsyncHeroClient(
        email="user@example.invalid",
        password="pw",
        account_id="acct",
        store=store,
        session=sess,  # type: ignore[arg-type]
        tokens=TokenSet("tok", "ref", expires_at=9_999_999_999),
    )
    await client.initialize()
    assert (await client.dispense())["status"] == "preflight_ok"

    # Unknown outcome persists across reload
    def ws_connect_unk(*a, **kw):
        return FakeWS(
            [
                _m({"type": "response_authorization", "payload": {"status": "success"}}),
                _m({"type": "dispense_frontend_preflight_status", "payload": {"status": True}}),
                _m({"type": "dispense_frontend_started", "payload": {}}),
            ]
        )

    sess.ws_connect = ws_connect_unk  # type: ignore[attr-defined]
    with pytest.raises(DispenseOutcomeUnknown):
        await client.dispense(dry_run=False, confirm=True)

    reloaded = AsyncHeroClient(
        email="user@example.invalid",
        password="pw",
        account_id="acct",
        store=store,
        session=sess,  # type: ignore[arg-type]
    )
    await reloaded.initialize()
    blocked = await reloaded.dispense(dry_run=False, confirm=True)
    assert blocked["status"] == "not_eligible"
    assert blocked["reason"] == "dispense_outcome_unknown"
    assert reloaded.has_unknown_scheduled_dispense() is True


async def test_async_api_namespaces_and_http_verbs():
    seen: list[tuple[str, str]] = []

    def handler(method: str, url: str, kwargs: dict[str, Any]) -> FakeAsyncResponse:
        seen.append((method, url))
        return FakeAsyncResponse(json_data={"ok": True})

    sess = FakeAsyncSession(handler)
    client = AsyncHeroClient(
        session=sess,  # type: ignore[arg-type]
        account_id="acct",
        tokens=TokenSet("tok", expires_at=9_999_999_999),
    )
    await client.put_json("/frontend/test-put/", {"x": 1})
    await client.patch_json("/frontend/test-patch/", {"x": 2})
    await client.user.flags()
    await client.user.tokens()
    await client.user.session_start()
    await client.user.logout()
    await client.user.acceptance()
    await client.user.owner_details()
    await client.user.set_email({})
    await client.user.set_mobile({})
    await client.user.set_name({})
    await client.user.set_password({})
    await client.user.set_flag({})
    await client.user.signature()
    await client.user.insurance()
    await client.user.resend_activation_code()
    await client.home.viewed_interactions()
    await client.device.set_d2d_config({})
    await client.device.set_app_based_dispense({})
    await client.device.pair_by_pin({})
    await client.device.safe_pair_by_pin({})
    await client.device.reconnect()
    await client.device.init_data_transfer()
    await client.device.fw_supported_features()
    await client.device.unpaired_devices()
    await client.device.device_status_check()
    await client.device.pairing_intent()
    await client.device.fre_pairing_intent()
    await client.device.device_user_relation()
    await client.device.notification_response()
    await client.meds.config_current()
    await client.meds.config_unfinished()
    await client.meds.add_pill({})
    await client.meds.activate()
    await client.meds.d2d_pill()
    await client.meds.d2d_pin()
    await client.meds.pill_stats()
    await client.meds.taken_slots()
    await client.meds.pills_for_refill()
    await client.meds.pill_images_edit()
    await client.meds.set_parental_lock({})
    await client.meds.pill_properties_read()
    await client.meds.pill_remaining_days()
    await client.meds.pill_set_properties({})
    await client.meds.share_med_list_pdf()
    await client.meds.pill_slots_out_to_in()
    await client.meds.pill_slots_in_to_out()
    await client.schedule.d2d_schedule()
    await client.schedule.single_d2d_schedule()
    await client.schedule.safe_modify_schedule_time({})
    await client.schedule.modify_schedule_time({})
    await client.schedule.vacation_set({})
    await client.schedule.vacation_timezone({})
    await client.schedule.vacation_download()
    await client.schedule.set_adherence({})
    await client.schedule.report_adherence({})
    await client.schedule.report_multiple_adherence({})
    await client.caregivers.get_caregivers()
    await client.caregivers.invite({})
    await client.caregivers.invite_many({})
    await client.caregivers.invite_owner({})
    await client.caregivers.switch_to_admin()
    await client.caregivers.relationships()
    await client.caregivers.resend_health_connect_invite()
    await client.insights.insights_list(date="2026-10-14")
    await client.insights.report_useful({})
    await client.insights.journal()
    await client.insights.journal_preference()
    await client.insights.survey()
    await client.insights.referral_count()
    await client.insights.teammate_nudge()
    await client.settings.safety_set({})
    await client.settings.notification_prefs()
    await client.settings.set_hero_alert_prefs({})
    await client.settings.owner_push_prefs()
    await client.settings.set_refill_prompt({})
    await client.settings.set_15_min_alert_channel({})
    await client.settings.register_endpoint({})
    await client.settings.unregister_endpoints()
    await client.settings.intercom_hash()
    await client.settings.intercom_ticket({})
    await client.settings.select_provider()
    await client.onboarding.register({})
    await client.onboarding.check_email_exists({})
    await client.onboarding.confirm_email({})
    await client.onboarding.send_confirmation_email({})
    await client.onboarding.check_membership_and_pair()
    await client.onboarding.check_primary_user_details()
    await client.onboarding.pending_setup_actions_v4()
    await client.onboarding.change_email_and_resend({})
    await client.onboarding.change_primary_user_invitation_email({})
    await client.onboarding.register_as_admin_caregiver({})
    await client.onboarding.register_as_invited_caregiver({})
    await client.onboarding.register_as_invited_primary_user({})
    await client.onboarding.register_as_primary_user({})
    await client.onboarding.pill_acceptance_recommendation()
    await client.onboarding.setup_for_myself()
    await client.onboarding.setup_for_loved_one()
    await client.onboarding.setup_pairing_intent()
    await client.onboarding.setup_as_other_primary_user()
    await client.onboarding.fre_v4_create_users({})
    await client.onboarding.fre_v4_create_fre_config()
    await client.onboarding.fre_v4_verification_email_send()
    await client.onboarding.fre_v4_verification_email_verify({})
    await client.onboarding.fre_v4_confirm_email({})
    await client.onboarding.fre_v4_send_confirmation_email()
    await client.onboarding.fre_v4_check_email_confirmed()
    await client.onboarding.fre_v4_check_membership_registered()
    await client.onboarding.fre_v4_check_membership_unregistered()
    await client.onboarding.fre_v4_check_primary_user_email_exists()
    await client.onboarding.fre_v4_caregiver_add_primary_user({})
    await client.onboarding.fre_v4_caregiver_register_as_admin({})
    await client.onboarding.fre_v4_primary_register_as_admin({})
    await client.onboarding.fre_v4_primary_register_as_read_only({})
    assert len(seen) > 100


async def test_async_client_env_login_ws_wrappers_and_identity_mismatch(tmp_path, monkeypatch):
    from herohealth import AsyncFileSessionStore, DispenseError

    store = AsyncFileSessionStore(tmp_path / "env_state.json")
    await store.save(
        {
            "identity": {"email": "other@example.invalid", "account_id": "other"},
            "as_needed_dispense_attempts": {
                "req": {"status": "outcome_unknown", "recorded_at": 1.0}
            },
        }
    )
    monkeypatch.setenv("HERO_ACCESS_TOKEN", "env-access")
    monkeypatch.setenv("HERO_ACCOUNT_ID", "acct")
    client = AsyncHeroClient(
        email="user@example.invalid",
        account_id="acct",
        store=store,
        use_env=True,
        load_dotenv=False,
    )
    await client.load_persisted_state()
    assert client.as_needed_dispense_pending is False

    tokens = await client.login()
    assert tokens.access_token == "env-access"

    # Low-level WS helpers
    class FakeWS:
        def __init__(self, msgs):
            self.msgs = list(msgs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self.msgs:
                raise StopAsyncIteration
            return self.msgs.pop(0)

        async def send_json(self, p):
            return None

    def _m(p):
        return type("M", (), {"type": aiohttp.WSMsgType.TEXT, "data": json.dumps(p)})()

    sess = FakeAsyncSession(lambda *_: FakeAsyncResponse(json_data={}))
    sess.ws_connect = lambda *a, **kw: FakeWS(  # type: ignore[attr-defined]
        [
            _m({"type": "response_authorization", "payload": {"status": "success"}}),
            _m({"type": "dispense_frontend_preflight_status", "payload": {"status": True}}),
        ]
    )
    client._session = sess  # type: ignore[assignment]
    assert (await client.dispense_scheduled_ws("2026-10-14T12:00:00Z", dry_run=True))[
        "status"
    ] == "preflight_ok"

    sess.ws_connect = lambda *a, **kw: FakeWS(  # type: ignore[attr-defined]
        [
            _m({"type": "response_authorization", "payload": {"status": "success"}}),
            _m(
                {
                    "type": "dispense_frontend_preflight_status",
                    "payload": {
                        "status": True,
                        "required_passcode": False,
                        "max_unscheduled_qty": 2,
                    },
                }
            ),
        ]
    )
    assert (await client.dispense_as_needed_ws(10, 1, dry_run=True))["status"] == "preflight_ok"

    # Multi-account discovery without account_id raises AuthError
    multi_sess = FakeAsyncSession(
        lambda _m, url, _kw: FakeAsyncResponse(
            json_data=[{"account_id": "a1"}, {"account_id": "a2"}]
        )
    )
    multi = AsyncHeroClient(
        session=multi_sess,  # type: ignore[arg-type]
        tokens=TokenSet("tok", expires_at=9_999_999_999),
    )
    with pytest.raises(AuthError, match="Multiple Hero accounts"):
        await multi.login()

    # PRN blocked by scheduled unknown
    await client.mark_scheduled_start_sent("2099-10-14T12:00:00Z")
    assert client.is_scheduled_dispense_blocked("2099-10-14T12:00:00Z") == (
        True,
        "dispense_outcome_unknown",
    )
    with pytest.raises(DispenseError, match="Scheduled dispense outcome is unknown"):
        await client.dispense_as_needed(10, 1)


async def test_async_restart_with_auto_discovered_account_preserves_unknown_hold(tmp_path):
    from herohealth import AsyncFileSessionStore, DispenseOutcomeUnknown

    store = AsyncFileSessionStore(tmp_path / "persisted.json")

    def handler(_m: str, url: str, _kw: dict[str, Any]) -> FakeAsyncResponse:
        if "caregiver-patient-list" in url:
            return FakeAsyncResponse(json_data=[{"account_id": "acct-1"}])
        if "last-d2d-config" in url:
            return FakeAsyncResponse(
                json_data={"config": {"pills": [{"slot": 1, "hero_pill_id": 10, "max_doses": 2}]}}
            )
        return FakeAsyncResponse(json_data={})

    class FakeOAuth:
        async def login_with_password(self, _e: str, _p: str) -> TokenSet:
            return TokenSet("tok1", "ref1", expires_at=time.time() + 3600)

        async def refresh(self, _r: str) -> TokenSet:
            return TokenSet("tok2", "ref2", expires_at=time.time() + 3600)

        async def close(self) -> None:
            return None

    class UnfinishedWS:
        def __init__(self) -> None:
            def _m(p: dict[str, Any]) -> Any:
                return type("M", (), {"type": aiohttp.WSMsgType.TEXT, "data": json.dumps(p)})()

            self._msgs = [
                _m({"type": "response_authorization", "payload": {"status": "success"}}),
                _m(
                    {
                        "type": "dispense_frontend_preflight_status",
                        "payload": {
                            "type": "unscheduled_dose",
                            "account_id": "acct-1",
                            "hero_pill_id": 10,
                            "status": True,
                            "required_passcode": False,
                            "max_unscheduled_qty": 2,
                        },
                    }
                ),
            ]

        async def __aenter__(self) -> UnfinishedWS:
            return self

        async def __aexit__(self, *a: object) -> None:
            return None

        def __aiter__(self) -> UnfinishedWS:
            return self

        async def __anext__(self) -> Any:
            if not self._msgs:
                raise StopAsyncIteration
            return self._msgs.pop(0)

        async def send_json(self, _p: dict[str, Any]) -> None:
            return None

    sess = FakeAsyncSession(handler)
    sess.ws_connect = lambda *a, **kw: UnfinishedWS()  # type: ignore[attr-defined]

    c1 = AsyncHeroClient(
        email="user@example.invalid",
        password="pw",
        store=store,
        session=sess,  # type: ignore[arg-type]
    )
    c1.oauth = FakeOAuth()  # type: ignore[assignment]
    await c1.initialize()
    assert c1.account_id == "acct-1"
    with pytest.raises(DispenseOutcomeUnknown):
        await c1.dispense_as_needed(10, 1, request_id="req-hold", dry_run=False, confirm=True)

    # Simulate process restart WITHOUT explicit account_id
    c2 = AsyncHeroClient(
        email="user@example.invalid",
        password="pw",
        store=store,
        session=sess,  # type: ignore[arg-type]
    )
    c2.oauth = FakeOAuth()  # type: ignore[assignment]
    await c2.initialize()
    assert c2.account_id == "acct-1"
    assert c2.as_needed_dispense_pending is True
    assert c2.as_needed_dispense_block_reason("req-hold") == "as_needed_dispense_outcome_unknown"


async def test_async_execute_with_auth_retry_no_double_login_and_respects_rate_limit():
    login_calls = 0

    class FailingOAuth:
        async def refresh(self, _r: str) -> TokenSet:
            raise AuthError("revoked")

        async def login_with_password(self, _e: str, _p: str) -> TokenSet:
            nonlocal login_calls
            login_calls += 1
            raise AuthError("bad password")

        async def close(self) -> None:
            return None

    client = AsyncHeroClient(
        email="u@example.invalid",
        password="pw",
        account_id="acct",
        tokens=TokenSet("tok", "ref", expires_at=time.time() + 3600),
        store=AsyncInMemorySessionStore(),
    )
    client.oauth = FailingOAuth()  # type: ignore[assignment]

    async def op_auth_fail(_c: AsyncHeroClient) -> None:
        raise AuthError("401")

    with pytest.raises(AuthError):
        await client.execute_with_auth_retry(op_auth_fail)
    assert login_calls == 1

    # RateLimitError is never retried
    op_calls = 0

    async def op_rate_limit(_c: AsyncHeroClient) -> None:
        nonlocal op_calls
        op_calls += 1
        raise RateLimitError("slow down", retry_after=30)

    client2 = AsyncHeroClient(
        email="u@example.invalid",
        password="pw",
        account_id="acct",
        tokens=TokenSet("tok", "ref", expires_at=time.time() + 3600),
    )
    with pytest.raises(RateLimitError):
        await client2.execute_with_auth_retry(op_rate_limit)
    assert op_calls == 1


async def test_async_cancellation_and_storage_failure_safety(tmp_path):
    from herohealth import DispenseJournalError

    class FlakyStore:
        def __init__(self) -> None:
            self.data: dict[str, Any] = {}
            self.mode: str = "ok"

        async def load(self) -> dict[str, Any] | None:
            return dict(self.data)

        async def save(self, data: dict[str, Any]) -> None:
            if self.mode == "cancel":
                raise asyncio.CancelledError
            if self.mode == "fail":
                raise OSError("disk full")
            self.data = dict(data)

    store = FlakyStore()
    client = AsyncHeroClient(
        email="u@example.invalid",
        account_id="acct",
        store=store,  # type: ignore[arg-type]
        tokens=TokenSet("tok", expires_at=time.time() + 3600),
    )

    # CancelledError during start_sent rolls back in-memory start and propagates
    store.mode = "cancel"
    with pytest.raises(asyncio.CancelledError):
        await client.mark_as_needed_start_sent("req-cancel")
    assert client.as_needed_dispense_pending is False

    with pytest.raises(asyncio.CancelledError):
        await client.mark_scheduled_start_sent("2099-01-01T12:00:00+00:00")
    assert client.has_unknown_scheduled_dispense() is False

    # Persist unknown holds cleanly
    store.mode = "ok"
    await client.mark_as_needed_start_sent("req-1")
    await client.mark_scheduled_start_sent("2099-01-01T12:00:00+00:00")
    assert client.as_needed_dispense_pending is True
    assert client.has_unknown_scheduled_dispense() is True

    # Failed/cancelled completion or ack MUST preserve outcome_unknown hold
    store.mode = "fail"
    with pytest.raises(DispenseJournalError):
        await client.complete_as_needed_dispense("req-1")
    assert client.as_needed_dispense_pending is True

    with pytest.raises(DispenseJournalError):
        await client.acknowledge_as_needed_dispense()
    assert client.as_needed_dispense_pending is True

    with pytest.raises(DispenseJournalError):
        await client.mark_scheduled_completed("2099-01-01T12:00:00+00:00")
    assert client.has_unknown_scheduled_dispense() is True

    store.mode = "cancel"
    with pytest.raises(asyncio.CancelledError):
        await client.complete_as_needed_dispense("req-1")
    assert client.as_needed_dispense_pending is True
    with pytest.raises(asyncio.CancelledError):
        await client.acknowledge_as_needed_dispense()
    assert client.as_needed_dispense_pending is True
    with pytest.raises(asyncio.CancelledError):
        await client.mark_scheduled_completed("2099-01-01T12:00:00+00:00")
    assert client.has_unknown_scheduled_dispense() is True


async def test_async_fetch_snapshot_propagates_rate_limit_and_cancelled_error():
    def handler(_m: str, url: str, _kw: dict[str, Any]) -> FakeAsyncResponse:
        if "user-flags" in url:
            return FakeAsyncResponse(status=429, headers={"Retry-After": "45"})
        if "check-hero-offline" in url:
            return FakeAsyncResponse(json_data={"hero_offline": False})
        if "user-status" in url:
            return FakeAsyncResponse(json_data={"device_timezone": "America/New_York"})
        if "last-d2d-config" in url:
            return FakeAsyncResponse(json_data={"config": {"pills": []}})
        if "home-screen-doses" in url:
            return FakeAsyncResponse(json_data={"dates": []})
        return FakeAsyncResponse(json_data={})

    sess = FakeAsyncSession(handler)
    client = AsyncHeroClient(
        account_id="acct",
        session=sess,  # type: ignore[arg-type]
        tokens=TokenSet("tok", expires_at=9_999_999_999),
    )
    with pytest.raises(RateLimitError) as err:
        await client.fetch_snapshot()
    assert err.value.retry_after == 45

    # CancelledError in any subtask must propagate
    def cancel_handler(_m: str, url: str, _kw: dict[str, Any]) -> FakeAsyncResponse:
        if "user-flags" in url:
            raise asyncio.CancelledError
        return handler(_m, url, _kw)

    sess._handler = cancel_handler
    with pytest.raises(asyncio.CancelledError):
        await client.fetch_snapshot()


async def test_async_ws_requires_explicit_confirm_and_config_use_env(monkeypatch):
    from herohealth import DispenseError

    monkeypatch.setenv("HERO_ACCOUNT_ID", "env-acct")
    cfg = HeroClientConfig.from_sources(use_env=True, load_dotenv=False)
    client = AsyncHeroClient(config=cfg, tokens=TokenSet("tok", expires_at=9_999_999_999))
    assert client.account_id == "env-acct"
    assert client._use_env is True

    with pytest.raises(DispenseError, match="Explicit confirmation"):
        await client.dispense_scheduled_ws("2099-01-01T12:00:00+00:00", dry_run=False)
    with pytest.raises(DispenseError, match="Explicit confirmation"):
        await client.dispense_as_needed_ws(101, 1, dry_run=False)


async def test_async_oauth_edge_errors_and_close_propagation():
    # Redirect loop -> AuthError
    loop_sess = FakeAsyncSession(
        lambda *_a: FakeAsyncResponse(
            status=302, headers={"Location": "https://id.herohealth.com/login/"}
        )
    )
    oauth = AsyncOAuthClient(session=loop_sess)  # type: ignore[arg-type]
    with pytest.raises(AuthError, match="Too many"):
        await oauth.login_with_password("u@example.invalid", "pw")

    # Missing location on redirect -> AuthError
    no_loc = FakeAsyncSession(lambda *_a: FakeAsyncResponse(status=302, headers={}))
    with pytest.raises(AuthError, match="missing destination"):
        await AsyncOAuthClient(session=no_loc).login_with_password("u@example.invalid", "pw")  # type: ignore[arg-type]

    # Token endpoint redirect -> AuthError
    tok_redir = FakeAsyncSession(
        lambda *_a: FakeAsyncResponse(
            status=302, headers={"Location": "https://id.herohealth.com/"}
        )
    )
    with pytest.raises(AuthError, match="unexpected redirect"):
        await AsyncOAuthClient(session=tok_redir).refresh("ref")  # type: ignore[arg-type]

    # Connection/timeout errors -> HeroConnectionError
    class BrokenSess(FakeAsyncSession):
        def request(self, method: str, url: str, **kwargs: Any) -> FakeAsyncResponse:
            raise aiohttp.ClientConnectionError("down")

    with pytest.raises(HeroConnectionError):
        await AsyncOAuthClient(session=BrokenSess(lambda *_: FakeAsyncResponse())).discover()  # type: ignore[arg-type]

    class TimeoutSess(FakeAsyncSession):
        def request(self, method: str, url: str, **kwargs: Any) -> FakeAsyncResponse:
            raise TimeoutError("slow")

    with pytest.raises(HeroConnectionError, match="timed out"):
        await AsyncOAuthClient(session=TimeoutSess(lambda *_: FakeAsyncResponse())).refresh("ref")  # type: ignore[arg-type]

    # Close error propagation on owned sessions
    class BoomSess:
        closed = False

        async def close(self) -> None:
            raise RuntimeError("close boom")

    c = AsyncHeroClient(account_id="acct", tokens=TokenSet("tok"))
    c._owns_session = True
    c._session = BoomSess()  # type: ignore[assignment]
    with pytest.raises(RuntimeError, match="close boom"):
        await c.close()


async def test_async_ws_requires_on_start_sent_and_blocks_pending_outcomes(tmp_path):
    from herohealth import AsyncFileSessionStore, DispenseError, DispenseJournalError

    store = AsyncFileSessionStore(tmp_path / "ws_guard.json")
    client = AsyncHeroClient(
        account_id="acct",
        store=store,
        tokens=TokenSet("tok", expires_at=9_999_999_999),
    )

    # Live WS helpers reject missing on_start_sent callback
    with pytest.raises(DispenseJournalError, match="on_start_sent"):
        await client.dispense_scheduled_ws("2099-01-01T12:00:00+00:00", dry_run=False, confirm=True)
    with pytest.raises(DispenseJournalError, match="on_start_sent"):
        await client.dispense_as_needed_ws(101, 1, dry_run=False, confirm=True)

    # Failing on_start_sent aborts before sending dispense_frontend_start
    def _m(p: dict[str, Any]) -> Any:
        return type("M", (), {"type": aiohttp.WSMsgType.TEXT, "data": json.dumps(p)})()

    class GuardWS:
        def __init__(self, msgs: list[Any]) -> None:
            self.msgs = list(msgs)
            self.sent: list[dict[str, Any]] = []

        async def __aenter__(self) -> GuardWS:
            return self

        async def __aexit__(self, *a: object) -> None:
            return None

        def __aiter__(self) -> GuardWS:
            return self

        async def __anext__(self) -> Any:
            if not self.msgs:
                raise StopAsyncIteration
            return self.msgs.pop(0)

        async def send_json(self, p: dict[str, Any]) -> None:
            self.sent.append(p)

    ws_sched = GuardWS(
        [
            _m({"type": "response_authorization", "payload": {"status": "success"}}),
            _m({"type": "dispense_frontend_preflight_status", "payload": {"status": True}}),
        ]
    )
    sess = FakeAsyncSession(lambda *_: FakeAsyncResponse(json_data={}))
    sess.ws_connect = lambda *a, **kw: ws_sched  # type: ignore[attr-defined]
    client._session = sess  # type: ignore[assignment]

    async def fail_persist() -> None:
        raise DispenseJournalError("write failed")

    with pytest.raises(DispenseJournalError, match="write failed"):
        await client.dispense_scheduled_ws(
            "2099-01-01T12:00:00+00:00",
            dry_run=False,
            confirm=True,
            on_start_sent=fail_persist,
        )
    assert not any(m["type"] == "dispense_frontend_start" for m in ws_sched.sent)

    # Pending scheduled outcome blocks both low-level WS helpers
    await client.mark_scheduled_start_sent("2099-01-01T12:00:00+00:00")
    with pytest.raises(DispenseError, match="unresolved dispense outcome"):
        await client.dispense_scheduled_ws(
            "2099-01-01T12:00:00+00:00",
            dry_run=False,
            confirm=True,
            on_start_sent=lambda: None,
        )
    with pytest.raises(DispenseError, match="unresolved dispense outcome"):
        await client.dispense_as_needed_ws(
            101,
            1,
            dry_run=False,
            confirm=True,
            on_start_sent=lambda: None,
        )


async def test_async_direct_dispense_reconciles_deferred_identity_and_blocks_holds(tmp_path):
    from datetime import datetime, timezone

    from herohealth import AsyncFileSessionStore, DispenseJournalError

    store = AsyncFileSessionStore(tmp_path / "deferred.json")
    now_iso = datetime.now(timezone.utc).isoformat()
    await store.save(
        {
            "identity": {"email": "u@example.invalid", "account_id": "acct-1"},
            "tokens": TokenSet("tok", "ref", expires_at=9_999_999_999).to_dict(),
            "dispense_journal": {
                now_iso: {"status": "outcome_unknown", "recorded_at": time.time()}
            },
            "as_needed_dispense_attempts": {
                "prn-hold": {"status": "outcome_unknown", "recorded_at": time.time()}
            },
        }
    )

    def handler(_m: str, url: str, _kw: dict[str, Any]) -> FakeAsyncResponse:
        if "caregiver-patient-list" in url:
            return FakeAsyncResponse(json_data=[{"account_id": "acct-1"}])
        if "home-screen-doses" in url:
            return FakeAsyncResponse(
                json_data={
                    "dates": [
                        {
                            "times": [
                                {
                                    "scheduled_datetime": now_iso,
                                    "doses": [{"state": "time_to_take"}],
                                }
                            ]
                        }
                    ]
                }
            )
        return FakeAsyncResponse(json_data={})

    sess = FakeAsyncSession(handler)
    client = AsyncHeroClient(
        email="u@example.invalid",
        store=store,
        session=sess,  # type: ignore[arg-type]
    )
    await client.load_persisted_state()
    assert client._deferred_identity_reconcile is True
    with pytest.raises(DispenseJournalError, match="reconciled"):
        await client.mark_scheduled_start_sent("2099-01-01T12:00:00+00:00")

    # Calling dispense() directly (without initialize()) reconciles identity and preserves holds
    blocked = await client.dispense(dry_run=False, confirm=True)
    assert client.account_id == "acct-1"
    assert client._deferred_identity_reconcile is False
    assert client.has_unknown_scheduled_dispense() is True
    assert client.as_needed_dispense_pending is True
    assert blocked["status"] == "not_eligible"
    assert blocked["reason"] == "as_needed_dispense_outcome_unknown"
