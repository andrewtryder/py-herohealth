# Integrations & custom persistence

`herohealth` is designed for Home Assistant (`ha-herohealth`), third-party automation platforms, standalone Python services, and CLI tools.

## Home Assistant (`ha-herohealth`)

[`ha-herohealth`](https://github.com/andrewtryder/ha-herohealth) consumes `herohealth` from PyPI as an exact pinned dependency and supplies:

1. An isolated per-entry `aiohttp.ClientSession` created via `async_create_clientsession(..., cookie_jar=aiohttp.CookieJar(), auto_cleanup=False)`.
2. A thin `AsyncSessionStore` adapter wrapping Home Assistant's atomic per-entry `Store` (`hero_health.<entry_id>`).

## Custom `AsyncSessionStore` example

Downstream applications can store tokens and safety-critical dispense journals in any durable backend (SQLite, encrypted vault, Redis, HA `Store`) by implementing `AsyncSessionStore`:

```python
from typing import Any
from herohealth import AsyncHeroClient, AsyncSessionStore

class CustomStore:
    async def load(self) -> dict[str, Any] | None:
        # Load the JSON dictionary for this account, or None if not yet created.
        ...

    async def save(self, data: dict[str, Any]) -> None:
        # Atomically persist `data` and raise DispenseJournalError on failure.
        ...

assert isinstance(CustomStore(), AsyncSessionStore)
```

To enforce read-back verification before physical PRN dispensing, ensure `save()` completes durably before returning and `load()` reflects the newly saved state.

## Injected `aiohttp.ClientSession`

```python
import aiohttp
from herohealth import AsyncHeroClient

async def run(session: aiohttp.ClientSession) -> None:
    # Caller owns `session` lifecycle; AsyncHeroClient.close() will not close it.
    async with AsyncHeroClient(
        email="user@example.com",
        password="secret",
        account_id="acct-123",
        session=session,
        auth_session=session,
    ) as client:
        await client.initialize()
        snapshot = await client.fetch_snapshot()
```

Note: When sharing one `aiohttp.ClientSession` for both `session` and `auth_session`, ensure it uses an isolated `aiohttp.CookieJar()` dedicated to this Hero account rather than a shared application cookie jar.
