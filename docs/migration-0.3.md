# Migrating to herohealth 0.3.0

`herohealth` 0.3.0 consolidates all HeroConnect protocol, authentication, safety, and async capabilities into the canonical SDK while remaining backward-compatible with 0.2.x synchronous callers.

## What changed

- **Native async client**: Added `AsyncHeroClient` and `AsyncOAuthClient` built on `aiohttp` with full API namespace parity, concurrent `fetch_snapshot()`, `execute_with_auth_retry()`, `dispense()`, `dispense_as_needed()`, and `acknowledge_as_needed_dispense()`.
- **As-needed (PRN) dispensing**: Added `dispense_as_needed()` / `acknowledge_as_needed_dispense()` to both `HeroClient` and `AsyncHeroClient`, plus `herohealth dispense-as-needed` and `herohealth acknowledge-as-needed` CLI subcommands.
- **Pluggable persistence**: Added `SyncSessionStore` and `AsyncSessionStore` protocols alongside `InMemorySessionStore`, `AsyncInMemorySessionStore`, `FileSessionStore`, and `AsyncFileSessionStore`.
- **Unified exceptions**: `AuthError`, `RateLimitError`, `HeroConnectionError`, `HeroApiError`, `DispenseError`, `AsNeededDispenseDenied`, `DispenseOutcomeUnknown`, and `DispenseJournalError` all inherit from `HeroError` and are exported from top-level `herohealth`.
- **Fail-closed journals**: `DispenseJournal` and `FileSessionStore` now raise `DispenseJournalError` instead of `json.JSONDecodeError` or treating corrupted files as empty.
- **Dependency alignment**: `httpx` lower bound relaxed to `>=0.28.1,<1` and `aiohttp>=3.14.0,<4` added for native async HTTP/WebSocket and Home Assistant compatibility.
- **Configuration flag**: `HeroClientConfig.from_sources(..., use_env=False)` disables reading process environment variables as well as `.env` files.

## Upgrade notes for 0.2.x users

- Existing `HeroClient(...)`, `HeroClientConfig`, `TokenSet`, `OAuthClient`, `HeroClient.dispense()`, and `herohealth` CLI commands retain their signatures and default `dry_run=True` behavior.
- Callers catching `json.JSONDecodeError` around `DispenseJournal.load()` should catch `DispenseJournalError` instead.
- Async consumers migrating from `run_in_executor` wrappers should switch to `AsyncHeroClient` (which defaults to `load_dotenv=False`, `use_env=False`).
