# Usage and configuration

`herohealth` provides both a synchronous client (`HeroClient`, powered by `httpx` and `websockets`) and a native asynchronous client (`AsyncHeroClient`, powered by `aiohttp`). Both share the exact same HeroConnect endpoints, OAuth PKCE protocol, eligibility windows, journal schemas, and WebSocket dispense state machine.

## Synchronous usage

```python
from herohealth import HeroClient

with HeroClient() as hero:
    hero.login()
    status = hero.user.status()
    doses = hero.home.doses()
```

By default, `HeroClient()` checks `HERO_ACCESS_TOKEN` / `HERO_REFRESH_TOKEN`, then the private token cache (`~/.cache/herohealth/tokens.json`), then `HERO_USERNAME`/`HERO_EMAIL` + `HERO_PASSWORD`. Pass `load_dotenv=False, use_env=False, persist_tokens=False` to disable environment/`.env` reads and disk writes.

## Native asynchronous usage

```python
import asyncio
from herohealth import AsyncHeroClient, AsyncInMemorySessionStore

async def main() -> None:
    async with AsyncHeroClient(
        email="user@example.com",
        password="secret",
        store=AsyncInMemorySessionStore(),
    ) as hero:
        await hero.initialize()
        snapshot = await hero.fetch_snapshot()
        print(snapshot["device_metadata"], snapshot["vacation_mode"])

asyncio.run(main())
```

`AsyncHeroClient` defaults to `load_dotenv=False` and `use_env=False` so library consumers never pick up ambient process environment variables or `.env` files unexpectedly.

## Safety-gated dispensing

- **Scheduled doses**: `hero.dispense()` / `await hero.dispense()` evaluates `evaluate_dispense_eligibility()` (30 minutes before to 6 hours after `scheduled_datetime`, requiring `time_to_take`) and defaults to `dry_run=True` (preflight only). Pass `confirm=True, dry_run=False` for live actuation.
- **As-needed (PRN) doses**: `hero.dispense_as_needed(hero_pill_id, quantity)` / `await hero.dispense_as_needed(hero_pill_id, quantity)` checks fresh dispenser inventory (`find_loaded_pill`, `is_as_needed_enabled`) and Hero's strict preflight response (`status`, `required_passcode`, `max_unscheduled_qty`). Defaults to `dry_run=True`; live actuation requires `confirm=True, dry_run=False` and durable persistence.
- **Low-level WebSocket helpers**: `AsyncHeroClient.dispense_scheduled_ws(...)` and `AsyncHeroClient.dispense_as_needed_ws(...)` also default to `dry_run=True` and require explicit `confirm=True, dry_run=False` to transmit `dispense_frontend_start`.
- **Unknown outcomes**: If communication drops or times out after `dispense_frontend_start` is sent, the SDK persists `outcome_unknown` and raises `DispenseOutcomeUnknown`. Further remote dispenses are blocked until physically verified and cleared (`acknowledge_as_needed_dispense()` for PRN).

Supported CPython versions are 3.12–3.14. CI runs the full minimum and latest dependency matrix on Ubuntu only.
