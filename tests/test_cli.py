"""CLI dispatch must respect dry-run and never repeat mutating calls."""

import pytest

from herohealth import cli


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
