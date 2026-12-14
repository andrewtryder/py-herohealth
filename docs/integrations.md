# Integrations & custom persistence

`herohealth` is an independent Python SDK built for standalone Python services, third-party automation platforms, CLI tools, and downstream integrations such as Home Assistant (`ha-herohealth`).

## Custom persistence (`SyncSessionStore` & `AsyncSessionStore`)

Applications can store tokens and safety-critical dispense journals in any durable backend (SQLite, encrypted vault, Redis, or an external framework store) by implementing `SyncSessionStore` (for `HeroClient`) or `AsyncSessionStore` (for `AsyncHeroClient`):

```python
from typing import Any
from herohealth import AsyncHeroClient, AsyncSessionStore, HeroClient, SyncSessionStore

class CustomAsyncStore:
    async def load(self) -> dict[str, Any] | None:
        # Load the JSON dictionary for this account, or None if not yet created.
        ...

    async def save(self, data: dict[str, Any]) -> None:
        # Atomically persist `data` and raise DispenseJournalError on failure.
        ...

class CustomSyncStore:
    def load(self) -> dict[str, Any] | None:
        ...

    def save(self, data: dict[str, Any]) -> None:
        ...

assert isinstance(CustomAsyncStore(), AsyncSessionStore)
assert isinstance(CustomSyncStore(), SyncSessionStore)
```

Pass `store=CustomSyncStore()` to `HeroClient(...)` or `store=CustomAsyncStore()` to `AsyncHeroClient(...)`. To enforce read-back verification before physical PRN dispensing, ensure `save()` completes durably before returning and `load()` reflects the newly saved state.

## HTTP session injection (`httpx.Client` & `aiohttp.ClientSession`)

### Synchronous (`HeroClient`)

```python
import httpx
from herohealth import HeroClient

with httpx.Client(timeout=30.0, follow_redirects=False) as http:
    # Caller owns `http` lifecycle; HeroClient.close() will not close it.
    with HeroClient(http=http, account_id="acct-123") as client:
        client.login()
        doses = client.home.doses()
```

### Asynchronous (`AsyncHeroClient`)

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

## Downstream consumer: Home Assistant (`ha-herohealth`)

[`ha-herohealth`](https://github.com/andrewtryder/ha-herohealth) is one downstream consumer that installs `herohealth` from PyPI and supplies:

1. An isolated per-entry `aiohttp.ClientSession` created via `async_create_clientsession(..., cookie_jar=aiohttp.CookieJar(), auto_cleanup=False)`.
2. A Home Assistant `Store` (`hero_health.<entry_id>`) and `HAStoreAdapter` implementing `AsyncSessionStore`.
