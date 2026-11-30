import os
import time

import httpx
import pytest

from herohealth import AuthError, HeroClient, RateLimitError, TokenSet
from herohealth.auth import OAuthClient, parse_callback, pkce_challenge


def test_pkce_and_callback():
    assert pkce_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk") == (
        "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    )
    assert parse_callback("heroapp://auth?code=abc&state=ok", "ok") == "abc"
    with pytest.raises(AuthError):
        parse_callback("heroapp://auth?code=abc&state=bad", "ok")


def test_refresh_keeps_existing_refresh_token():
    def handler(request):
        assert b"grant_type=refresh_token" in request.content
        return httpx.Response(200, json={"access_token": "new", "expires_in": 3600})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        token = OAuthClient(http=http).refresh("refresh")
    assert token.access_token == "new"
    assert token.refresh_token == "refresh"
    assert not token.expired


def test_cloud_headers_and_rate_limit(tmp_path):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    with HeroClient(token_path=tmp_path / "token", account_id="acct") as client:
        client.tokens = TokenSet("secret")
        client._http.close()
        client._http = httpx.Client(transport=httpx.MockTransport(handler))
        assert client.home.doses() == {"ok": True}
        assert requests[0].url.path == "/frontend/home-screen-doses/"
        assert requests[0].headers["authorization"] == "Bearer secret"
        assert requests[0].headers["x-hero-account"] == "acct"
        with pytest.raises(ValueError):
            client.request("GET", "https://elsewhere.example/")


def test_expired_token_without_refresh_rejected(tmp_path):
    with HeroClient(token_path=tmp_path / "token") as client:
        client.tokens = TokenSet("old", expires_at=time.time() - 1)
        with pytest.raises(AuthError):
            client.ensure_auth()


def test_discovery_propagates_rate_limit(tmp_path, monkeypatch):
    with HeroClient(token_path=tmp_path / "token") as client:
        client.account_id = None

        def limited():
            raise RateLimitError("limited")

        monkeypatch.setattr(client.caregivers, "patient_list", limited)
        with pytest.raises(RateLimitError):
            client._maybe_discover_account()


def test_dispense_refuses_when_another_client_holds_lock(tmp_path):
    from filelock import FileLock
    from herohealth import DispenseError

    with HeroClient(token_path=tmp_path / "tokens.json") as client:
        with FileLock(str(tmp_path / "dispense.lock")):
            with pytest.raises(DispenseError, match="in progress"):
                client.dispense(confirm=True, dry_run=False)


def test_password_login_performs_pkce_exchange():
    from urllib.parse import parse_qs

    state = {}

    def handler(request):
        if request.method == "GET" and request.url.path == "/login/":
            state.update(dict(request.url.params))
            return httpx.Response(200, text='<input name="csrfmiddlewaretoken" value="csrf">')
        form = parse_qs(request.content.decode())
        if request.url.path == "/login/":
            assert form["email"] == ["person@example.test"]
            assert form["password"] == ["example-password"]
            assert form["csrfmiddlewaretoken"] == ["csrf"]
            return httpx.Response(
                302, headers={"Location": f"heroapp://auth?code=code&state={state['state']}"}
            )
        assert request.url.path == "/o/token/"
        assert form["grant_type"] == ["authorization_code"]
        assert pkce_challenge(form["code_verifier"][0]) == state["code_challenge"]
        return httpx.Response(
            200, json={"access_token": "access", "refresh_token": "refresh", "expires_in": 3600}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        token = OAuthClient(http=http).login_with_password(
            "person@example.test", "example-password"
        )
    assert token.access_token == "access"
    assert token.refresh_token == "refresh"


def test_tokens_are_replaced_with_private_permissions(tmp_path):
    import os
    import stat

    path = tmp_path / "tokens.json"
    path.write_text("old data")
    path.chmod(0o644)
    TokenSet("new-token", refresh_token="new-refresh").save(path)
    assert TokenSet.load(path).access_token == "new-token"
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    else:
        assert path.is_file()
        assert "new-token" in path.read_text(encoding="utf-8")


def test_empty_account_discovery_blocks_requests(tmp_path, monkeypatch):
    from herohealth import AuthError

    monkeypatch.setenv("HERO_ACCESS_TOKEN", "env-token")
    monkeypatch.delenv("HERO_ACCOUNT_ID", raising=False)
    with HeroClient(token_path=tmp_path / "tokens.json", account_id="acct") as client:
        monkeypatch.setattr(client.caregivers, "patient_list", lambda: {"results": []})
        client.account_id = None
        client._maybe_discover_account()
        assert client._account_discovery_unresolved
        with pytest.raises(AuthError, match="unresolved"):
            client.ensure_auth()


def test_multiple_accounts_require_explicit_selection(tmp_path, monkeypatch):
    from herohealth import AuthError

    monkeypatch.delenv("HERO_ACCOUNT_ID", raising=False)
    with HeroClient(token_path=tmp_path / "tokens") as client:
        monkeypatch.setattr(
            client.caregivers,
            "patient_list",
            lambda: [{"account_id": "acct-a"}, {"account_id": "acct-b"}],
        )
        with pytest.raises(AuthError, match="HERO_ACCOUNT_ID"):
            client._maybe_discover_account()


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission model required")
def test_unreadable_cache_raises_auth_error(tmp_path):
    from herohealth import AuthError

    path = tmp_path / "tokens.json"
    path.write_text('{"access_token": "cached"}')
    path.chmod(0o000)
    try:
        with pytest.raises(AuthError, match="Unable to read cached token data"):
            TokenSet.load(path)
    finally:
        path.chmod(0o600)


def test_client_loads_dotenv_from_working_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("HERO_ACCOUNT_ID", "existing")
    monkeypatch.delenv("HERO_ACCOUNT_ID")
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("HERO_ACCOUNT_ID=example-account\n")
    with HeroClient(token_path=tmp_path / "tokens.json") as client:
        assert client.account_id == "example-account"


def test_explicit_empty_environment_does_not_read_process_environment(monkeypatch):
    from herohealth.auth import credentials_from_env, tokens_from_env

    monkeypatch.setenv("HERO_USERNAME", "other@example.test")
    monkeypatch.setenv("HERO_PASSWORD", "other-password")
    monkeypatch.setenv("HERO_ACCESS_TOKEN", "other-token")
    assert credentials_from_env({}) is None
    assert tokens_from_env({}) is None


def test_password_whitespace_is_preserved():
    from herohealth.auth import credentials_from_env

    assert credentials_from_env(
        {"HERO_USERNAME": " person@example.test ", "HERO_PASSWORD": " secret "}
    ) == ("person@example.test", " secret ")


def test_token_repr_does_not_expose_credentials():
    token = TokenSet("example-access", "example-refresh", raw={"secret": "example-raw"})
    displayed = repr(token)
    assert "example-access" not in displayed
    assert "example-refresh" not in displayed
    assert "example-raw" not in displayed
    assert token.access_token == "example-access"
