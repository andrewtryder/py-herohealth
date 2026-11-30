"""Security and safety regressions use synthetic credentials and transports only."""

import json
import socket
from datetime import datetime, timezone

import httpx
import pytest

from herohealth import AuthError, HeroClient, TokenSet
from herohealth.auth import OAuthClient
from herohealth.eligibility import evaluate_dispense_eligibility


def test_network_guard_blocks_real_outbound_connections():
    with socket.socket() as sock, pytest.raises(RuntimeError, match="prohibited"):
        sock.connect(("127.0.0.1", 80))
    with pytest.raises(RuntimeError, match="prohibited"):
        socket.getaddrinfo("example.com", 443)
    with (
        socket.socket(type=socket.SOCK_DGRAM) as sock,
        pytest.raises(RuntimeError, match="prohibited"),
    ):
        sock.sendto(b"test", ("127.0.0.1", 80))


@pytest.mark.parametrize(
    "url",
    [
        "http://cloud.example/",
        "https://user:pass@cloud.example/",
        "https://cloud.example:invalid/",
        "https://cloud.example:0/",
        "https://cloud.example/\\@evil.example/",
    ],
)
def test_client_rejects_insecure_configured_origins(url):
    from herohealth import ConfigurationError

    with pytest.raises((ValueError, ConfigurationError)):
        HeroClient(api_url=url)
    with pytest.raises(ValueError):
        OAuthClient(issuer=url)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"base": "https://evil.example/"},
        {"base": "http://cloud.herohealth.com/"},
        {"path": "//evil.example/path"},
        {"path": "HTTPS://evil.example/path"},
        {
            "auth": False,
            "base": "https://evil.example/",
            "headers": {"Authorization": "Bearer fake"},
        },
        {"auth": False, "base": "https://evil.example/", "headers": {"Cookie": "fake=value"}},
        {"auth": False, "base": "https://evil.example/", "data": {"password": "synthetic"}},
    ],
)
def test_credentials_never_sent_to_untrusted_origins(tmp_path, kwargs):
    seen = []
    with HeroClient(token_path=tmp_path / "tokens", account_id="test") as client:
        client.tokens = TokenSet("synthetic-token")
        client._http.close()
        client._http = httpx.Client(transport=httpx.MockTransport(lambda r: seen.append(r)))
        path = kwargs.pop("path", "/test")
        with pytest.raises(ValueError):
            client.request("GET", path, **kwargs)
    assert seen == []


def test_cloud_redirect_is_not_followed_and_message_has_no_secrets(tmp_path):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            307, headers={"Location": "https://evil.example/"}, text="private-body"
        )

    with HeroClient(token_path=tmp_path / "tokens", account_id="test") as client:
        client.tokens = TokenSet("synthetic-token")
        client._http.close()
        client._http = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
        with pytest.raises(httpx.HTTPStatusError) as caught:
            client.get_json("/sensitive?token=synthetic-query")
    assert len(seen) == 1
    assert seen[0].headers["authorization"] == "Bearer synthetic-token"
    assert "private-body" not in str(caught.value)
    assert "synthetic-query" not in str(caught.value)
    assert "cloud.herohealth.com" not in str(caught.value)


@pytest.mark.parametrize("method", ["refresh", "exchange_code"])
def test_oauth_post_redirect_is_not_followed(method):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            307, headers={"Location": "https://evil.example/"}, text="private-body"
        )

    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as http:
        oauth = OAuthClient(http=http)
        with pytest.raises(AuthError) as caught:
            getattr(oauth, method)(
                *(["synthetic-refresh"] if method == "refresh" else ["code", "verifier"])
            )
    assert len(seen) == 1
    assert "private-body" not in str(caught.value)
    assert "synthetic-refresh" not in str(caught.value)


def test_login_redirect_to_untrusted_origin_is_not_followed():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(302, headers={"Location": "https://evil.example/login"})

    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as http:
        with pytest.raises(AuthError):
            OAuthClient(http=http).login_with_password("test@example.invalid", "synthetic-password")
    assert len(seen) == 1
    assert b"synthetic-password" not in seen[0].content


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {},
        {"access_token": ""},
        {"access_token": 3},
        {"access_token": "a", "expires_in": "NaN"},
        {"access_token": "a", "expires_in": "inf"},
        {"access_token": "a", "expires_in": -1},
        {"access_token": "a", "expires_in": True},
        {"access_token": "a", "refresh_token": 42},
        {"access_token": "a", "token_type": "other"},
        {"access_token": "synthetic\nheader"},
        {"access_token": "a", "refresh_token": "synthetic\rheader"},
    ],
)
def test_malformed_token_response_is_rejected(data):
    with pytest.raises(AuthError, match="Invalid OAuth token response"):
        TokenSet.from_token_response(data)


@pytest.mark.parametrize(
    "data",
    [
        [],
        {},
        {"access_token": 7},
        {"access_token": "a", "expires_at": "bad"},
        {"access_token": "a", "expires_at": float("nan")},
        {"access_token": "a", "refresh_token": []},
    ],
)
def test_malformed_cached_tokens_rejected(tmp_path, data):
    path = tmp_path / "tokens"
    path.write_text(json.dumps(data))
    with pytest.raises(AuthError, match="Invalid cached token data"):
        TokenSet.load(path)


def test_refresh_only_cache_is_accepted(tmp_path):
    path = tmp_path / "tokens"
    path.write_text(json.dumps({"refresh_token": "synthetic-refresh"}))
    tokens = TokenSet.load(path)
    assert tokens.access_token == ""
    assert tokens.refresh_token == "synthetic-refresh"


def test_invalid_environment_token_is_rejected_before_caching(tmp_path, monkeypatch):
    monkeypatch.setenv("HERO_ACCESS_TOKEN", "synthetic\ninvalid")
    with HeroClient(token_path=tmp_path / "tokens", account_id="acct") as client:
        with pytest.raises(AuthError, match="Invalid token data"):
            client.login()
    assert not (tmp_path / "tokens").exists()


def test_login_refreshes_cache_with_no_access_token_field(tmp_path, monkeypatch):
    for name in ("HERO_ACCESS_TOKEN", "HERO_REFRESH_TOKEN", "HERO_ACCOUNT_ID"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / "tokens"
    path.write_text(json.dumps({"refresh_token": "synthetic-refresh"}))
    with HeroClient(token_path=path, account_id="acct") as client:
        monkeypatch.setattr(client.oauth, "refresh", lambda token: TokenSet("fresh", token))
        assert client.login().access_token == "fresh"
        assert TokenSet.load(path).refresh_token == "synthetic-refresh"


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        {"dates": {}},
        {"dates": [None]},
        {"dates": [{"times": None}]},
        {"dates": [{"times": [None]}]},
        {"dates": [{"times": [{"scheduled_datetime": "bad", "doses": []}]}]},
        {"dates": [{"times": [{"scheduled_datetime": "2026-01-01", "doses": [None]}]}]},
    ],
)
def test_malformed_home_data_never_eligible(bad):
    result = evaluate_dispense_eligibility(bad, datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert not result.eligible
    assert result.reason == "invalid_home_data"


def test_malformed_second_slot_cannot_be_ignored():
    home = {
        "dates": [
            {
                "times": [
                    {
                        "scheduled_datetime": "2026-01-01T00:00:00Z",
                        "doses": [{"state": "time_to_take"}],
                    },
                    {"scheduled_datetime": "bad", "doses": []},
                ]
            }
        ]
    }
    assert not evaluate_dispense_eligibility(
        home, datetime(2026, 1, 1, tzinfo=timezone.utc)
    ).eligible


def test_public_client_mocked_password_login_and_read(tmp_path, monkeypatch):
    from urllib.parse import parse_qs

    for name in ("HERO_ACCESS_TOKEN", "HERO_REFRESH_TOKEN", "HERO_ACCOUNT_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HERO_USERNAME", "test@example.invalid")
    monkeypatch.setenv("HERO_PASSWORD", "synthetic-password")
    received = []
    state = {}

    def auth_handler(request):
        received.append(request)
        if request.method == "GET":
            state.update(dict(request.url.params))
            return httpx.Response(200, text='<input name="csrfmiddlewaretoken" value="csrf">')
        form = parse_qs(request.content.decode())
        if request.url.path == "/login/":
            assert form["password"] == ["synthetic-password"]
            return httpx.Response(
                302, headers={"Location": f"heroapp://auth?code=code&state={state['state']}"}
            )
        assert form["grant_type"] == ["authorization_code"]
        return httpx.Response(
            200,
            json={
                "access_token": "synthetic-access",
                "refresh_token": "synthetic-refresh",
                "expires_in": 3600,
            },
        )

    def cloud_handler(request):
        received.append(request)
        assert request.headers["authorization"] == "Bearer synthetic-access"
        if request.url.path == "/frontend/caregiver-patient-list/":
            return httpx.Response(200, json=[{"account_id": "acct"}])
        assert request.url.path == "/frontend/home-screen-doses/"
        assert request.headers["x-hero-account"] == "acct"
        return httpx.Response(200, json={"dates": []})

    with HeroClient(token_path=tmp_path / "tokens") as client:
        client._auth_http.close()
        client._auth_http = httpx.Client(transport=httpx.MockTransport(auth_handler))
        client.oauth._http = client._auth_http
        client._http.close()
        client._http = httpx.Client(transport=httpx.MockTransport(cloud_handler))
        assert client.login().access_token == "synthetic-access"
        assert client.home.doses() == {"dates": []}
    assert [request.method for request in received] == ["GET", "POST", "POST", "GET", "GET"]
    assert TokenSet.load(tmp_path / "tokens").refresh_token == "synthetic-refresh"


@pytest.mark.parametrize(
    "accounts",
    [
        {"results": None},
        {"results": "not-a-list"},
        [{"account_id": "acct"}, None],
        [{"account_id": "acct"}, {"account_id": 23}],
        [{"account_id": "acct"}, {"account_id": ""}],
    ],
)
def test_malformed_account_discovery_does_not_select_an_account(tmp_path, monkeypatch, accounts):
    monkeypatch.delenv("HERO_ACCOUNT_ID", raising=False)
    with HeroClient(token_path=tmp_path / "tokens") as client:
        monkeypatch.setattr(client.caregivers, "patient_list", lambda: accounts)
        client._maybe_discover_account()
        assert client.account_id is None
        assert client._account_discovery_unresolved


@pytest.mark.parametrize(
    "payload",
    [
        {"status": True, "can_dispense": False},
        {"status": False, "can_dispense": True},
        {"status": "true"},
        {"can_dispense": 1},
        {"status": True, "error": "device error"},
        {"status": True, "account_id": []},
        {"status": True, "scheduled_datetime": 42},
    ],
)
def test_conflicting_preflight_cannot_authorize_start(payload):
    from unittest.mock import patch
    from herohealth.dispense import DispenseError, dispense_scheduled_dose
    from test_dispense_ws import FakeWS

    fake = FakeWS(
        [
            {"type": "response_authorization", "payload": {"status": "success"}},
            {"type": "dispense_frontend_preflight_status", "payload": payload},
        ]
    )
    with patch("herohealth.dispense.ws_connect", return_value=fake):
        with pytest.raises(DispenseError, match="preflight"):
            dispense_scheduled_dose(
                ws_url="wss://example.invalid/",
                headers={},
                access_token="fake",
                account_id="acct",
                scheduled_datetime="date",
                dry_run=False,
            )
    assert all(message["type"] != "dispense_frontend_start" for message in fake.sent)


def test_login_follows_only_same_origin_page_redirect():
    state = {}
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path == "/login/":
            state.update(dict(request.url.params))
            return httpx.Response(302, headers={"Location": "/form/"})
        if request.url.path == "/form/" and request.method == "GET":
            return httpx.Response(200, text='<input name="csrfmiddlewaretoken" value="csrf">')
        if request.url.path == "/form/":
            return httpx.Response(
                302, headers={"Location": f"heroapp://auth?code=code&state={state['state']}"}
            )
        return httpx.Response(200, json={"access_token": "synthetic-access"})

    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as http:
        assert (
            OAuthClient(http=http)
            .login_with_password("test@example.invalid", "synthetic")
            .access_token
            == "synthetic-access"
        )
    assert [str(request.url.host) for request in seen] == ["id.herohealth.com"] * 4
    assert [request.method for request in seen] == ["GET", "GET", "POST", "POST"]


@pytest.mark.parametrize(
    "location",
    [
        "http://id.herohealth.com/form",
        "https://user@id.herohealth.com/form",
        "https://id.herohealth.com:444/form",
        "//other.example/form",
    ],
)
def test_login_rejects_untrusted_page_redirects(location):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(302, headers={"Location": location})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(AuthError, match="unexpected destination"):
            OAuthClient(http=http).login_with_password("user", "secret")
    assert len(seen) == 1


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not-json"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"expires_in": 10}),
    ],
)
@pytest.mark.parametrize("method", ["refresh", "exchange_code"])
def test_invalid_oauth_http_response_never_becomes_token(response, method):
    with httpx.Client(transport=httpx.MockTransport(lambda _: response)) as http:
        oauth = OAuthClient(http=http)
        with pytest.raises(AuthError, match="Invalid OAuth token response"):
            getattr(oauth, method)(*(["refresh"] if method == "refresh" else ["code", "verifier"]))


def test_oauth_client_ownership():
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200))) as borrowed:
        with OAuthClient(http=borrowed):
            pass
        assert not borrowed.is_closed
    oauth = OAuthClient()
    oauth.close()
    assert oauth._http.is_closed


def test_injected_default_auth_and_cookies_cannot_leak(tmp_path):
    seen = []
    with HeroClient(token_path=tmp_path / "tokens") as client:
        client._http.close()
        client._http = httpx.Client(
            transport=httpx.MockTransport(lambda req: seen.append(req)),
            headers={"Authorization": "Bearer synthetic"},
        )
        with pytest.raises(ValueError):
            client.request("GET", "https://evil.example", auth=False)
        client._http.headers.pop("Authorization")
        client._http.cookies.set("session", "synthetic", domain=".example")
        with pytest.raises(ValueError):
            client.request("GET", "https://evil.example", auth=False)
    assert not seen


@pytest.mark.parametrize("value", [None, {}, {"status": []}, {"status": "uncertain"}])
def test_unknown_journal_entry_blocks_eligible_dose(value):
    home = {
        "dates": [
            {
                "times": [
                    {
                        "scheduled_datetime": "2026-01-01T00:00:00Z",
                        "doses": [{"state": "time_to_take"}],
                    }
                ]
            }
        ]
    }
    result = evaluate_dispense_eligibility(
        home, datetime(2026, 1, 1, tzinfo=timezone.utc), journal={"2026-01-01T00:00:00Z": value}
    )
    assert result.reason == "invalid_journal"
    assert not result.eligible


def test_invalid_data_after_websocket_start_has_unknown_outcome():
    from unittest.mock import patch
    from herohealth import DispenseOutcomeUnknown
    from herohealth.dispense import dispense_scheduled_dose
    from test_dispense_ws import FakeWS

    fake = FakeWS(
        [
            {"type": "response_authorization", "payload": {"status": "success"}},
            {"type": "dispense_frontend_preflight_status", "payload": {"status": True}},
            {
                "type": "dispense_frontend_completed",
                "payload": {"status": True, "error": "contradiction"},
            },
        ]
    )
    with patch("herohealth.dispense.ws_connect", return_value=fake):
        with pytest.raises(DispenseOutcomeUnknown):
            dispense_scheduled_dose(
                ws_url="wss://example.invalid/",
                headers={},
                access_token="fake",
                account_id="acct",
                scheduled_datetime="date",
                dry_run=False,
            )
    assert any(message["type"] == "dispense_frontend_start" for message in fake.sent)


def test_oauth_discovery_caches_valid_metadata():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"issuer": "https://id.herohealth.com"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        oauth = OAuthClient(http=http)
        assert oauth.discover()["issuer"] == "https://id.herohealth.com"
        assert oauth.discover()["issuer"] == "https://id.herohealth.com"
    assert len(seen) == 1


@pytest.mark.parametrize(
    "response", [httpx.Response(200, json=[]), httpx.Response(200, text="bad")]
)
def test_oauth_discovery_rejects_malformed_metadata(response):
    with httpx.Client(transport=httpx.MockTransport(lambda _: response)) as http:
        with pytest.raises(AuthError, match="Invalid OAuth discovery response"):
            OAuthClient(http=http).discover()


def test_oauth_discovery_http_errors_do_not_include_body_or_url():
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(500, text="synthetic-private-data"))
    ) as http:
        with pytest.raises(httpx.HTTPStatusError) as caught:
            OAuthClient(http=http).discover()
    assert "synthetic-private-data" not in str(caught.value)
    assert "herohealth.com" not in str(caught.value)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(302),
        httpx.Response(302, headers={"Location": "/login/"}),
        httpx.Response(500, text="synthetic-secret"),
    ],
)
def test_login_page_failures_are_bounded_and_safe(response):
    seen = []

    def handler(request):
        seen.append(request)
        return response

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(AuthError) as caught:
            OAuthClient(http=http).login_with_password("user", "synthetic-password")
    assert len(seen) <= 6
    assert "synthetic-password" not in str(caught.value)
    assert "synthetic-secret" not in str(caught.value)


def test_refresh_only_in_memory_token_is_refreshed(tmp_path, monkeypatch):
    with HeroClient(token_path=tmp_path / "tokens", account_id="acct") as client:
        client.tokens = TokenSet("", refresh_token="synthetic-refresh")
        monkeypatch.setattr(
            client.oauth, "refresh", lambda token: TokenSet("synthetic-access", token)
        )
        assert client.ensure_auth().access_token == "synthetic-access"
        assert TokenSet.load(client.token_path).refresh_token == "synthetic-refresh"


def test_refresh_only_token_is_not_retried_when_refresh_is_expired(tmp_path, monkeypatch):
    calls = []
    with HeroClient(token_path=tmp_path / "tokens", account_id="acct") as client:
        client.tokens = TokenSet("", refresh_token="synthetic-refresh")

        def refresh(token):
            calls.append(token)
            return TokenSet("synthetic-access", token, expires_at=1)

        monkeypatch.setattr(client.oauth, "refresh", refresh)
        with pytest.raises(AuthError, match="expired"):
            client.ensure_auth()
    assert calls == ["synthetic-refresh"]


def test_untrusted_base_rejected_before_token_refresh(tmp_path, monkeypatch):
    with HeroClient(token_path=tmp_path / "tokens") as client:
        client.tokens = TokenSet("", refresh_token="synthetic-refresh")
        calls = []
        monkeypatch.setattr(client.oauth, "refresh", lambda token: calls.append(token))
        with pytest.raises(ValueError):
            client.request("GET", "/path", base="https://evil.example/")
    assert not calls


def test_authenticated_request_rejects_host_override_and_duplicate_auth(tmp_path):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    with HeroClient(token_path=tmp_path / "tokens", account_id="acct") as client:
        client.tokens = TokenSet("synthetic-token")
        client._http.close()
        client._http = httpx.Client(transport=httpx.MockTransport(handler))
        with pytest.raises(ValueError, match="Host"):
            client.request("GET", "/test", headers={"Host": "evil.example"})
        client.get_json(
            "/test", headers={"Authorization": "Bearer wrong", "X-Hero-Account": "wrong"}
        )
    assert len(seen) == 1
    assert seen[0].headers.get_list("authorization") == ["Bearer synthetic-token"]
    assert seen[0].headers.get_list("x-hero-account") == ["acct"]
