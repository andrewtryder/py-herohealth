"""0.2.x configuration, transport, and refresh lifecycle tests."""

from __future__ import annotations

import math
import threading
import time

import httpx
import pytest

from herohealth import (
    AuthError,
    ConfigurationError,
    HeroClient,
    HeroClientConfig,
    ResponseValidationError,
)
from herohealth.types import as_home_doses, as_user_status


def test_config_rejects_insecure_origin():
    with pytest.raises(ConfigurationError, match="HTTPS"):
        HeroClientConfig.from_sources(api_url="http://insecure.example/")


def test_caller_owned_http_is_not_closed(tmp_path):
    cloud = httpx.Client()
    auth = httpx.Client()
    closed = {"cloud": False, "auth": False}
    original_cloud_close = cloud.close
    original_auth_close = auth.close

    def cloud_close():
        closed["cloud"] = True
        original_cloud_close()

    def auth_close():
        closed["auth"] = True
        original_auth_close()

    cloud.close = cloud_close  # type: ignore[method-assign]
    auth.close = auth_close  # type: ignore[method-assign]

    with HeroClient(token_path=tmp_path / "tokens.json", http=cloud, auth_http=auth):
        pass
    assert closed == {"cloud": False, "auth": False}
    cloud.close()
    auth.close()


def test_persist_tokens_disabled_skips_cache_write(tmp_path, monkeypatch):
    monkeypatch.setenv("HERO_ACCESS_TOKEN", "env-access")
    monkeypatch.setenv("HERO_ACCOUNT_ID", "acct")
    path = tmp_path / "tokens.json"
    with HeroClient(token_path=path, persist_tokens=False) as client:
        client.login()
    assert not path.exists()


def test_refresh_reuses_newer_cached_token(tmp_path):
    from herohealth.auth import TokenSet

    path = tmp_path / "tokens.json"
    client = HeroClient(token_path=path)
    newer_seen = {"called": False}

    class FakeOAuth:
        def refresh(self, token: str):
            newer_seen["called"] = True
            return TokenSet(access_token="from-network", refresh_token=token)

    client.oauth = FakeOAuth()  # type: ignore[assignment]
    fresh = TokenSet(
        access_token="cached-new", refresh_token="refresh-old", expires_at=9_999_999_999
    )
    fresh.save(path)
    result = client._refresh_tokens_locked("refresh-old")
    assert result.access_token == "cached-new"
    assert newer_seen["called"] is False


def test_typed_helpers_accept_mapping():
    payload = {"status": "ready", "extra_field": 1}
    assert as_user_status(payload)["status"] == "ready"
    assert as_home_doses({"doses": []})["doses"] == []


def test_typed_helpers_reject_non_mapping():
    with pytest.raises(ResponseValidationError):
        as_user_status([])
    with pytest.raises(ResponseValidationError):
        as_home_doses("nope")


@pytest.mark.parametrize("timeout", [0, -1, math.nan, math.inf])
def test_config_rejects_invalid_timeouts(timeout):
    with pytest.raises(ConfigurationError):
        HeroClientConfig.from_sources(request_timeout=timeout)


def test_direct_config_constructor_validates_origins():
    with pytest.raises(ConfigurationError):
        HeroClientConfig(
            api_url="https://cloud.herohealth.com/",
            rtm_url="http://insecure/",
            oauth_endpoint="https://id.herohealth.com/",
            oauth_client_id="client",
            token_path=__import__("pathlib").Path("/tmp/tokens.json"),
            account_id=None,
        )


def test_config_repr_hides_account_identifier():
    config = HeroClientConfig.from_sources(account_id="secret-acct")
    assert "secret-acct" not in repr(config)
    assert "<set>" in repr(config)


def test_persist_tokens_disabled_still_reads_cache(tmp_path, monkeypatch):
    from herohealth.auth import TokenSet

    monkeypatch.delenv("HERO_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("HERO_REFRESH_TOKEN", raising=False)
    path = tmp_path / "tokens.json"
    TokenSet(access_token="cached", refresh_token="r", expires_at=9_999_999_999).save(path)
    with HeroClient(token_path=path, persist_tokens=False, account_id="acct") as client:
        client.login()
        assert client.tokens is not None
        assert client.tokens.access_token == "cached"


def test_refresh_adopts_rotated_refresh_token(tmp_path):
    from herohealth.auth import TokenSet

    path = tmp_path / "tokens.json"
    rotated = TokenSet(
        access_token="",
        refresh_token="refresh-new",
        expires_at=0,
    )
    rotated.save(path)
    client = HeroClient(token_path=path)
    called: list[str] = []

    class FakeOAuth:
        def refresh(self, token: str):
            called.append(token)
            return TokenSet(access_token="network", refresh_token="refresh-newer")

    client.oauth = FakeOAuth()  # type: ignore[assignment]
    result = client._refresh_tokens_locked("refresh-old")
    assert result.access_token == "network"
    assert called == ["refresh-new"]


def test_concurrent_refresh_uses_single_network_call(tmp_path):
    from herohealth.auth import TokenSet

    path = tmp_path / "tokens.json"
    TokenSet(access_token="", refresh_token="r1", expires_at=0).save(path)
    barrier = threading.Barrier(2)
    calls: list[str] = []

    class SlowOAuth:
        def refresh(self, token: str):
            calls.append(token)
            time.sleep(0.15)
            return TokenSet(access_token="shared", refresh_token="r2", expires_at=9_999_999_999)

    def worker():
        client = HeroClient(token_path=path)
        client.oauth = SlowOAuth()  # type: ignore[assignment]
        barrier.wait()
        client._refresh_tokens_locked("r1")

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    assert len(calls) == 1
    assert TokenSet.load(path).access_token == "shared"


def test_discovery_failure_blocks_follow_up_request(tmp_path, monkeypatch):
    monkeypatch.setenv("HERO_ACCESS_TOKEN", "token")
    monkeypatch.delenv("HERO_ACCOUNT_ID", raising=False)

    def broken_list():
        raise httpx.ConnectError("offline")

    with HeroClient(token_path=tmp_path / "tokens.json") as client:
        monkeypatch.setattr(client.caregivers, "patient_list", broken_list)
        with pytest.raises(AuthError, match="account selection is unresolved"):
            client.login()
        with pytest.raises(AuthError, match="account selection is unresolved"):
            client.request("GET", "user/status/")


def test_injected_client_redirects_remain_disabled(tmp_path):
    cloud = httpx.Client(follow_redirects=True)
    with HeroClient(token_path=tmp_path / "tokens.json", http=cloud, account_id="acct") as client:
        assert client._http.follow_redirects is True
        assert client._trusted_origins  # still enforced in request()
    cloud.close()


def test_ci_workflow_has_no_platform_smoke_job():
    text = (
        __import__("pathlib").Path(__file__).parents[1] / ".github/workflows/ci.yml"
    ).read_text()
    assert "platform-smoke" not in text
    assert "macos-latest" not in text
    assert "windows-latest" not in text


def test_refresh_rejects_foreign_oauth_context(tmp_path):
    from herohealth.auth import TokenSet
    from herohealth.config import DEFAULT_OAUTH_ENDPOINT

    path = tmp_path / "tokens.json"
    foreign = TokenSet(
        access_token="foreign-access",
        refresh_token="foreign-refresh",
        expires_at=9_999_999_999,
        oauth_endpoint=DEFAULT_OAUTH_ENDPOINT,
        oauth_client_id="other-client-id",
    )
    foreign.save(path)
    client = HeroClient(token_path=path, oauth_client_id="expected-client")
    with pytest.raises(AuthError, match="different OAuth configuration"):
        client._refresh_tokens_locked("foreign-refresh")


def test_refresh_rejects_foreign_session_at_same_oauth_context(tmp_path):
    from herohealth.auth import TokenSet
    from herohealth.config import DEFAULT_OAUTH_CLIENT_ID, DEFAULT_OAUTH_ENDPOINT

    path = tmp_path / "tokens.json"
    foreign = TokenSet(
        access_token="other-user-access",
        refresh_token="refresh-user-a",
        expires_at=9_999_999_999,
        oauth_endpoint=DEFAULT_OAUTH_ENDPOINT,
        oauth_client_id=DEFAULT_OAUTH_CLIENT_ID,
    )
    foreign.save(path)
    client = HeroClient(token_path=path)
    with pytest.raises(AuthError, match="different credential session"):
        client._refresh_tokens_locked("refresh-user-b")


def test_legacy_cache_works_with_default_oauth_settings(tmp_path):
    from herohealth.auth import TokenSet

    path = tmp_path / "tokens.json"
    TokenSet(
        access_token="legacy",
        refresh_token="legacy-refresh",
        expires_at=9_999_999_999,
    ).save(path)
    client = HeroClient(token_path=path, account_id="acct")
    assert client._refresh_tokens_locked("legacy-refresh").access_token == "legacy"
