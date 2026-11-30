"""429 / Retry-After messaging."""

from __future__ import annotations

import httpx

from herohealth.auth import RateLimitError, parse_retry_after, raise_if_rate_limited


def test_parse_retry_after_seconds():
    assert parse_retry_after("120") == 120
    assert parse_retry_after(None) is None
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0
    assert parse_retry_after("not-a-date") is None
    assert parse_retry_after("²") is None


def test_raise_if_rate_limited():
    resp = httpx.Response(
        429, headers={"Retry-After": "90"}, request=httpx.Request("GET", "https://x")
    )
    try:
        raise_if_rate_limited(resp, where="cloud API")
        assert False, "expected RateLimitError"
    except RateLimitError as err:
        assert err.retry_after == 90
        assert "Retry-After=90s" in str(err)


def test_discovery_raises_rate_limit():
    from herohealth.auth import OAuthClient

    def handler(request):
        return httpx.Response(429, headers={"Retry-After": "60"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        try:
            OAuthClient(http=http).discover()
        except RateLimitError as err:
            assert err.retry_after == 60
        else:
            raise AssertionError("discovery did not propagate rate limit")


def test_parse_retry_after_http_date_rounds_up(monkeypatch):
    from datetime import datetime, timezone
    from email.utils import format_datetime

    now = 1_900_000_000.25
    monkeypatch.setattr("herohealth.auth.time.time", lambda: now)
    retry_at = datetime.fromtimestamp(1_900_000_060, tz=timezone.utc)
    assert parse_retry_after(format_datetime(retry_at, usegmt=True)) == 60
