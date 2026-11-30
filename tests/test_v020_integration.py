"""0.2.x configuration, transport, and refresh lifecycle tests."""

from __future__ import annotations

import httpx
import pytest

from herohealth import ConfigurationError, HeroClient, HeroClientConfig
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
