# herohealth

An unofficial Python client for the Hero Health HeroConnect cloud API. It is based on observed Android behavior and may break when the service changes. Python 3.12–3.14 are supported.

```sh
pip install herohealth
```

Set `HERO_USERNAME` (or `HERO_EMAIL`) and `HERO_PASSWORD`, or `HERO_ACCESS_TOKEN` / `HERO_REFRESH_TOKEN`, in your environment. The client caches tokens at `~/.cache/herohealth/tokens.json`; pass `token_path=Path(...)` to choose a different location. Protect this file like a password. Set `HERO_ACCOUNT_ID` when accessing a specific account. A `.env` in the current working directory is also loaded; existing environment variables take precedence.

```python
from herohealth import HeroClient

with HeroClient() as hero:
    hero.login()
    print(hero.user.status())
    print(hero.home.doses())
```

```python
from herohealth import HeroClient

with HeroClient() as hero:
    print(hero.device.last_d2d_config())
    print(hero.meds.config_current())
```

The `herohealth` command offers `login`, `whoami`, `home`, and other commands. Responses and `--summary` output may contain sensitive health data. Mutation methods can affect real medication schedules and devices. Dispense defaults to preflight; a live start requires explicit confirmation. Never retry a dispense whose outcome is unknown without checking the device and account first. Dispense attempts sharing a token-cache directory are serialized, and an interrupted start remains blocked in the local journal. Use the same cache directory for all clients controlling an account; separate machines or directories cannot coordinate.

Requests time out after 60 seconds. The high-level API methods raise `RateLimitError` on HTTP 429 and does not automatically retry; wait for `Retry-After` or, if absent or invalid, 15–60 minutes before further requests. The low-level `request()` method returns the raw response, so callers must check its status themselves. This is independent research and is not affiliated with Hero Health. See [research and protocol status](docs/research/README.md), [contributing](CONTRIBUTING.md), and the [changelog](CHANGELOG.md).

Library-specific authentication and dispense errors inherit from `HeroError`; `RateLimitError` remains an `AuthError`. Other HTTP failures from the high-level helpers raise `httpx.HTTPStatusError`. The low-level `request()` returns a raw response without checking its status.
