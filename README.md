# herohealth

[![PyPI](https://img.shields.io/pypi/v/herohealth)](https://pypi.org/project/herohealth/)
[![Python](https://img.shields.io/pypi/pyversions/herohealth)](https://pypi.org/project/herohealth/)
[![CI](https://github.com/andrewtryder/py-herohealth/actions/workflows/ci.yml/badge.svg)](https://github.com/andrewtryder/py-herohealth/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/andrewtryder/py-herohealth/blob/main/LICENSE)
[![Typed](https://img.shields.io/badge/typing-PEP%20561-blue)](https://peps.python.org/pep-0561/)
[![Status](https://img.shields.io/badge/status-alpha-orange)](https://pypi.org/project/herohealth/)

An unofficial Python SDK and command-line interface for the Hero Health smart medication dispenser and HeroConnect cloud API.

Access your HeroConnect account, retrieve medication configurations and scheduled doses, inspect device metadata, and integrate with automation platforms using synchronous (`HeroClient`) or native asynchronous (`AsyncHeroClient`) Python interfaces.

**[PyPI](https://pypi.org/project/herohealth/)** · **[Source code](https://github.com/andrewtryder/py-herohealth)** · **[Changelog](https://github.com/andrewtryder/py-herohealth/blob/main/CHANGELOG.md)** · **[Report an issue](https://github.com/andrewtryder/py-herohealth/issues)**

## Features

- **Sync & Native Async Clients** — `HeroClient` (`httpx`) for scripts/CLI and `AsyncHeroClient` (`aiohttp`) for asyncio applications and integrations.
- **Authentication & Token Lifecycle** — PKCE OAuth login, coordinated token refresh, isolated auth cookies, and primary-account discovery fallback.
- **Medication & Device Data** — Retrieve slot configurations, low-medication levels, vacation mode, device metadata/timezone, recurring schedules, and recent dose activity.
- **Safety-Gated Dispensing** — Scheduled and as-needed (PRN) WebSocket dispensing with `dry_run=True` defaults, preflight validation, duplicate protection, and unknown-outcome holds.
- **Pluggable Persistence** — Built-in file-backed and in-memory stores plus `SyncSessionStore` / `AsyncSessionStore` protocols for custom backends.
- **HTTP Session Injection** — Pass caller-owned `httpx.Client` or `aiohttp.ClientSession` instances with explicit lifecycle ownership.
- **Command-line Interface** — `herohealth` CLI for login, status, scheduled doses, device config, and guarded dispense preflight.
- **Python Typing** — Full PEP 561 type annotations (`py.typed`) and `mypy` validation.

## Installation

Install from PyPI:

```sh
pip install herohealth
```

Requires Python 3.12, 3.13, or 3.14.

For local development:

```sh
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
```

Copy [`.env.example`](https://github.com/andrewtryder/py-herohealth/blob/main/.env.example) when configuring credentials locally. Environment variables take precedence over `.env`.

## Quick start

### Synchronous client

```python
from herohealth import HeroClient

with HeroClient() as hero:
    hero.login()
    print(hero.user.status())
    print(hero.home.doses())
    print(hero.device.last_d2d_config())
```

### Asynchronous client

```python
import asyncio
from herohealth import AsyncHeroClient, AsyncFileSessionStore
from pathlib import Path

async def main() -> None:
    store = AsyncFileSessionStore(Path.home() / ".cache" / "herohealth" / "session.json")
    async with AsyncHeroClient(
        email="your-email@example.com",
        password="your-password",
        store=store,
    ) as hero:
        await hero.initialize()
        snapshot = await hero.fetch_snapshot()
        print(snapshot["medications"])

asyncio.run(main())
```

`AsyncHeroClient` avoids implicit `.env` loading, environment variable reads, and filesystem persistence unless explicitly configured.

### HTTP session injection and custom persistence

Downstream integrations can inject their own `aiohttp.ClientSession` (for example, Home Assistant's managed session with an isolated `aiohttp.CookieJar()`) and implement `AsyncSessionStore` (`load()` / `save()`). Caller-owned sessions are never closed by `AsyncHeroClient.close()`.

See the [integrations guide](https://github.com/andrewtryder/py-herohealth/blob/main/docs/integrations.md) and [API reference](https://github.com/andrewtryder/py-herohealth/blob/main/docs/api-reference.md) for full examples.

## Common operations

| Operation | Sync (`HeroClient`) | Async (`AsyncHeroClient`) |
| --- | --- | --- |
| Authenticate / load state | `hero.login()` | `await hero.initialize()` |
| Fetch full snapshot | — | `await hero.fetch_snapshot()` |
| Retrieve user status | `hero.user.status()` | `await hero.user.status()` |
| Retrieve scheduled doses | `hero.home.doses()` | `await hero.home.doses()` |
| Retrieve slot configuration | `hero.device.last_d2d_config()` | `await hero.device.last_d2d_config()` |
| Scheduled dispense (preflight) | `hero.dispense()` | `await hero.dispense()` |
| As-needed dispense (preflight) | `hero.dispense_as_needed(pill_id, 1)` | `await hero.dispense_as_needed(pill_id, 1)` |
| Acknowledge unknown PRN | `hero.acknowledge_as_needed_dispense()` | `await hero.acknowledge_as_needed_dispense()` |

## Command-line interface

```sh
herohealth --version
herohealth login
herohealth whoami
herohealth home
herohealth device-config
herohealth call home.doses
herohealth dispense                  # dry-run preflight only
herohealth dispense-as-needed 123    # dry-run preflight only
```

Command output may contain sensitive personal or health information. Do not publish or share unredacted output.

## Safety considerations

Medication and device-control operations are experimental, are not clinically validated, and must not be relied upon as the sole mechanism for medication management.

- Standalone SDK `dispense()` and `dispense_as_needed()` default to `dry_run=True` (preflight only). Live actuation requires `confirm=True` and `dry_run=False`.
- Durable journal records are written **before** transmitting a WebSocket start frame; corrupted or unreadable journals fail closed (`DispenseJournalError`).
- An interrupted or unconfirmed dispense raises `DispenseOutcomeUnknown` and blocks further remote dispensing until manually verified and acknowledged. Never automatically retry an ambiguous physical dispense.

## Error handling

```python
from herohealth import (
    AsNeededDispenseDenied,
    AuthError,
    DispenseError,
    DispenseJournalError,
    DispenseOutcomeUnknown,
    HeroApiError,
    HeroClient,
    HeroConnectionError,
    RateLimitError,
)

with HeroClient() as hero:
    try:
        hero.login()
        result = hero.dispense()  # dry_run=True preflight by default
    except RateLimitError as err:
        print(f"Rate limited; wait {err.retry_after or 900}s before retrying.")
    except AuthError:
        print("Authentication failed; check credentials or tokens.")
    except DispenseOutcomeUnknown:
        print("Start was sent but outcome is unconfirmed; inspect dispenser before retrying.")
    except AsNeededDispenseDenied as err:
        print(f"PRN preflight denied: {err.reason}")
    except (DispenseError, DispenseJournalError) as err:
        print(f"Dispense blocked: {err}")
    except (HeroConnectionError, HeroApiError) as err:
        print(f"Hero API request failed: {err}")
```

Catch `RateLimitError` before `AuthError` (it is a subclass), and catch `DispenseOutcomeUnknown` and `AsNeededDispenseDenied` before `DispenseError`. Requests are never retried automatically after HTTP 429.

## Downstream consumers

- **[ha-herohealth](https://github.com/andrewtryder/ha-herohealth)** — Official Home Assistant custom integration consuming `herohealth` from PyPI for config flows, coordinator polling, entities, and safety-gated HA services.

## Documentation

- [Usage guide](https://github.com/andrewtryder/py-herohealth/blob/main/docs/usage.md)
- [API reference](https://github.com/andrewtryder/py-herohealth/blob/main/docs/api-reference.md)
- [Authentication](https://github.com/andrewtryder/py-herohealth/blob/main/docs/authentication.md)
- [Configuration](https://github.com/andrewtryder/py-herohealth/blob/main/docs/configuration.md)
- [Error handling](https://github.com/andrewtryder/py-herohealth/blob/main/docs/errors.md)
- [Third-party & HA integrations](https://github.com/andrewtryder/py-herohealth/blob/main/docs/integrations.md)
- [Migration guide (0.3.0)](https://github.com/andrewtryder/py-herohealth/blob/main/docs/migration-0.3.md)
- [Architecture decision records](https://github.com/andrewtryder/py-herohealth/tree/main/docs/adr)
- [Protocol research](https://github.com/andrewtryder/py-herohealth/tree/main/docs/research)
- [Contributing guide](https://github.com/andrewtryder/py-herohealth/blob/main/CONTRIBUTING.md)
- [Security policy](https://github.com/andrewtryder/py-herohealth/blob/main/SECURITY.md)

## License

Released under the [MIT License](https://github.com/andrewtryder/py-herohealth/blob/main/LICENSE).

---

herohealth is an unofficial community project and is not affiliated with, endorsed by, or supported by Hero Health.
