"""CLI dispatch must respect dry-run and never repeat mutating calls."""

import pytest

from herohealth import __version__, cli


def test_cli_version_does_not_construct_client(monkeypatch, capsys):
    calls = []

    def unexpected(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("HeroClient must not be constructed for --version")

    monkeypatch.setattr(cli, "HeroClient", unexpected)
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert f"herohealth {__version__}" in capsys.readouterr().out
    assert calls == []


@pytest.mark.parametrize(
    ("arguments", "expected_dry_run", "expected_confirm"),
    [
        ([], True, False),
        (["--confirm"], False, True),
        (["--confirm", "--dry-run"], True, True),
        (["--dry-run", "--confirm"], True, True),
        (["--no-dry-run"], False, False),
    ],
)
def test_dispense_flags(monkeypatch, arguments, expected_dry_run, expected_confirm):
    calls = []

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def login(self):
            pass

        def dispense(self, scheduled_datetime, *, dry_run, confirm):
            calls.append((dry_run, confirm))
            return {"success": True}

    monkeypatch.setattr(cli, "HeroClient", FakeClient)
    assert cli.main(["dispense", *arguments]) == 0
    assert calls == [(expected_dry_run, expected_confirm)]


def test_call_does_not_retry_after_type_error(monkeypatch):
    calls = []

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def login(self):
            pass

        def mutate(self):
            calls.append(True)
            raise TypeError("failure after mutation")

    monkeypatch.setattr(cli, "HeroClient", FakeClient)
    with pytest.raises(TypeError, match="failure after mutation"):
        cli.main(["call", "mutate"])
    assert calls == [True]


def test_probe_stops_after_rate_limit(monkeypatch, capsys):
    import httpx

    class FakeClient:
        api_url = "https://cloud.example/"
        rtm_url = "https://rtm.example/"
        oauth_endpoint = "https://id.example"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    urls = []

    def get(url, *, timeout):
        urls.append(url)
        return httpx.Response(429, headers={"Retry-After": "30"})

    monkeypatch.setattr(cli, "HeroClient", FakeClient)
    monkeypatch.setattr(httpx, "get", get)
    assert cli.main(["probe"]) == 3
    assert urls == ["https://cloud.example/"]
    assert "rate limited" in capsys.readouterr().err


def test_basic_commands_and_raw_dispatch(monkeypatch, capsys):
    from types import SimpleNamespace
    from herohealth import TokenSet

    calls = []

    class FakeClient:
        account_id = "account"
        rtm_url = "https://rtm.example/"
        tokens = TokenSet("access", "refresh")
        oauth = SimpleNamespace(discover=lambda: {"issuer": "example"})
        user = SimpleNamespace(status=lambda: {"status": "ready"})
        home = SimpleNamespace(doses=lambda: {"doses": []})
        device = SimpleNamespace(last_d2d_config=lambda: {"config": True})
        insights = SimpleNamespace(stats=lambda **kwargs: kwargs)
        raw = SimpleNamespace(call=lambda *args, **kwargs: calls.append((args, kwargs)) or "ok")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def login(self):
            pass

        def get_json(self, path, **kwargs):
            calls.append((path, kwargs))
            return "ok"

    monkeypatch.setattr(cli, "HeroClient", FakeClient)
    for command in [
        ["discover-oauth"],
        ["login"],
        ["whoami"],
        ["home"],
        ["device-config"],
        ["call", "insights.stats", "--summary"],
        ["call", "insights.stats", "--date", "2026-01-01"],
        ["raw", "/test", "--get", "--rtm"],
        ["raw", "/test", "--body", '{"a":1}'],
    ]:
        assert cli.main(command) == 0
    assert calls[0] == ("/test", {"base": "https://rtm.example/"})
    assert calls[1] == (("POST", "/test", {"a": 1}), {"use_rtm": False})
    assert "issuer" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("error", "exit_code"),
    [
        ("auth", 1),
        ("rate", 3),
        ("dispense", 1),
        ("unknown", 3),
    ],
)
def test_cli_reports_errors(monkeypatch, capsys, error, exit_code):
    from herohealth import AuthError, DispenseError, DispenseOutcomeUnknown, RateLimitError

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def login(self):
            if error == "auth":
                raise AuthError("no credentials")
            if error == "rate":
                raise RateLimitError("wait")

        def dispense(self, *args, **kwargs):
            if error == "unknown":
                raise DispenseOutcomeUnknown("unknown")
            raise DispenseError("failed")

    monkeypatch.setattr(cli, "HeroClient", FakeClient)
    assert cli.main(["dispense"]) == exit_code
    assert capsys.readouterr().err


def test_cli_discover_oauth_rate_limit_and_not_eligible(monkeypatch, capsys):
    from herohealth import RateLimitError

    class FakeOAuth:
        def discover(self):
            raise RateLimitError("slow down", retry_after=10)

    class FakeClient:
        oauth = FakeOAuth()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def login(self):
            pass

        def dispense(self, *_args, **_kwargs):
            return {"success": False, "status": "not_eligible"}

    monkeypatch.setattr(cli, "HeroClient", FakeClient)
    assert cli.main(["discover-oauth"]) == 3
    assert "rate limited" in capsys.readouterr().err
    assert cli.main(["dispense"]) == 0
