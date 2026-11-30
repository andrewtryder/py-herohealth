"""Public API and HTTP behavior without contacting Hero services."""

import json

import httpx
import pytest

from herohealth import (
    AuthError,
    DispenseError,
    DispenseOutcomeUnknown,
    HeroClient,
    HeroError,
    RateLimitError,
    TokenSet,
    __version__,
    summarize,
)


def test_public_api_and_instantiation(tmp_path):
    assert __version__
    assert issubclass(RateLimitError, AuthError)
    assert issubclass(AuthError, HeroError)
    assert issubclass(DispenseOutcomeUnknown, DispenseError)
    assert issubclass(DispenseError, HeroError)
    assert issubclass(HeroError, RuntimeError)
    with HeroClient(token_path=tmp_path / "tokens.json") as client:
        assert client.api_url.endswith("/")
        assert client.home and client.user


def test_endpoint_paths_auth_headers_and_payloads(tmp_path):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    with HeroClient(token_path=tmp_path / "tokens", account_id="account") as client:
        client.tokens = TokenSet("token")
        client._http.close()
        client._http = httpx.Client(transport=httpx.MockTransport(handler))
        assert client.user.status(account_id="other") == {"ok": True}
        assert client.home.doses() == {"ok": True}
        assert client.device.check_app_version() == {"ok": True}
        assert client.user.set_name({"name": "example"}) == {"ok": True}
        assert requests[0].headers["x-hero-account"] == "other"
        assert requests[1].headers["authorization"] == "Bearer token"
        assert requests[1].url.path == "/frontend/home-screen-doses/"
        assert "authorization" not in requests[2].headers
        assert requests[3].method == "POST"
        assert json.loads(requests[3].read()) == {"name": "example"}


@pytest.mark.parametrize("method", ["get_json", "post_json", "put_json", "patch_json"])
def test_json_helpers_preserve_http_status_error(tmp_path, method):
    with HeroClient(token_path=tmp_path / "tokens") as client:
        client._http.close()
        client._http = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(500)))
        with pytest.raises(httpx.HTTPStatusError):
            getattr(client, method)("/test", auth=False)


@pytest.mark.parametrize("method", ["get_json", "post_json", "put_json", "patch_json"])
def test_json_helpers_raise_rate_limit(tmp_path, method):
    with HeroClient(token_path=tmp_path / "tokens") as client:
        client._http.close()
        client._http = httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(429, headers={"Retry-After": "20"})
            )
        )
        with pytest.raises(RateLimitError) as error:
            getattr(client, method)("/test", auth=False)
        assert error.value.retry_after == 20


def test_summary_describes_shape_without_copying_strings():
    assert summarize({"items": ["secret", "other"], "count": 2}) == {
        "items": ["str(len=6)", "...(+1)"],
        "count": 2,
    }
    assert summarize([], depth=1) == []
    assert summarize(None) is None
    assert summarize("secret", depth=-1) == "str"


def test_login_uses_environment_token_and_discovers_single_account(tmp_path, monkeypatch):
    monkeypatch.setenv("HERO_ACCESS_TOKEN", "access")
    monkeypatch.delenv("HERO_ACCOUNT_ID", raising=False)
    with HeroClient(token_path=tmp_path / "tokens") as client:
        monkeypatch.setattr(client.caregivers, "patient_list", lambda: [{"account_id": "only"}])
        assert client.login().access_token == "access"
        assert client.account_id == "only"
        assert TokenSet.load(client.token_path).access_token == "access"


def test_login_uses_cached_token(tmp_path, monkeypatch):
    monkeypatch.delenv("HERO_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("HERO_REFRESH_TOKEN", raising=False)
    token_path = tmp_path / "tokens"
    TokenSet("cached").save(token_path)
    with HeroClient(token_path=token_path, account_id="selected") as client:
        assert client.login().access_token == "cached"
        assert client.ensure_auth().access_token == "cached"


def test_login_refreshes_cached_token(tmp_path, monkeypatch):
    monkeypatch.delenv("HERO_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("HERO_REFRESH_TOKEN", raising=False)
    token_path = tmp_path / "tokens"
    TokenSet("", refresh_token="refresh").save(token_path)
    with HeroClient(token_path=token_path, account_id="selected") as client:
        monkeypatch.setattr(client.oauth, "refresh", lambda value: TokenSet("new", value))
        assert client.login().access_token == "new"
        assert TokenSet.load(token_path).access_token == "new"


def test_dispense_confirm_and_journal_prevent_repeat(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from herohealth import dispense

    target = datetime.now(timezone.utc).isoformat()
    home = {
        "dates": [{"times": [{"scheduled_datetime": target, "doses": [{"state": "time_to_take"}]}]}]
    }
    calls = []

    def fake_dispense(**kwargs):
        calls.append(kwargs["dry_run"])
        if kwargs["on_start_sent"]:
            kwargs["on_start_sent"]()
        return {"status": "completed" if not kwargs["dry_run"] else "preflight_ok"}

    monkeypatch.setattr(dispense, "dispense_scheduled_dose", fake_dispense)
    with HeroClient(token_path=tmp_path / "tokens", account_id="selected") as client:
        client.tokens = TokenSet("token")
        monkeypatch.setattr(client.home, "doses", lambda: home)
        assert client.dispense()["status"] == "preflight_ok"
        assert client.dispense(confirm=True, dry_run=False)["status"] == "completed"
        assert client.dispense(confirm=True, dry_run=False)["reason"] == "duplicate_recent_dose"
        assert calls == [True, False]


def test_dispense_unknown_outcome_blocks_another_start(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from herohealth import dispense

    target = datetime.now(timezone.utc).isoformat()
    home = {
        "dates": [{"times": [{"scheduled_datetime": target, "doses": [{"state": "time_to_take"}]}]}]
    }
    calls = []

    def unknown(**kwargs):
        calls.append(True)
        kwargs["on_start_sent"]()
        raise DispenseOutcomeUnknown("lost connection")

    monkeypatch.setattr(dispense, "dispense_scheduled_dose", unknown)
    with HeroClient(token_path=tmp_path / "tokens", account_id="selected") as client:
        client.tokens = TokenSet("token")
        monkeypatch.setattr(client.home, "doses", lambda: home)
        with pytest.raises(DispenseOutcomeUnknown):
            client.dispense(confirm=True, dry_run=False)
        assert client.dispense(confirm=True, dry_run=False)["reason"] == "dispense_outcome_unknown"
        assert calls == [True]
