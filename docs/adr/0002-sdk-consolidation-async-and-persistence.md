# ADR 0002: SDK consolidation, native async client, and persistence contracts

## Status

Accepted for `herohealth` 0.3.x.

## Context

`ha-herohealth` previously maintained an independent `aiohttp`-based HeroConnect API, OAuth PKCE client, WebSocket dispense state machine, eligibility/schedule rules, and persistence logic alongside `py-herohealth`. That duplication caused protocol fixes, safety improvements, and new capabilities (such as as-needed/PRN dispensing, vacation mode, device metadata extraction, and primary-account discovery fallback) to diverge between the two repositories.

## Decision

1. **One-directional dependency**: `ha-herohealth -> herohealth -> HeroConnect API`. All Hero-specific protocol, authentication, discovery, WebSocket dispensing, safety eligibility, schedule fallback, dose-event normalization, and journal schemas live canonically in `py-herohealth`.
2. **Zero Home Assistant coupling**: `py-herohealth` has no dependency on or imports from `homeassistant`.
3. **Dual transport with shared protocol core**:
   - Retain synchronous `HeroClient` (`httpx` + `websockets.sync`) and the `herohealth` CLI without breaking existing interfaces.
   - Add native `AsyncHeroClient` and `AsyncOAuthClient` (`aiohttp.ClientSession` for HTTP and `ws_connect`), compatible with Home Assistant's `aiohttp==3.14.3` and `httpx==0.28.1` constraints (`aiohttp>=3.14.0,<4`, `httpx>=0.28.1,<1`).
   - Extract all OAuth form/callback/PKCE/RFC-6749 error parsing, endpoint paths (`endpoints.py`), header/origin validation, account discovery, and the WebSocket dispense state machine (`DispenseStateMachine` in `protocol.py`) into shared pure modules so sync and async clients execute the exact same protocol logic.
4. **Separated persistence rules and mechanisms**:
   - Define `SyncSessionStore` and `AsyncSessionStore` `Protocol` contracts plus built-in `InMemorySessionStore`, `AsyncInMemorySessionStore`, `FileSessionStore`, and `AsyncFileSessionStore`.
   - Keep journal schemas, 48-hour PRN deduplication, non-expiring `outcome_unknown` safeguards, legacy marker migration, and read-back verification helpers in `herohealth.journal`.
   - Downstream consumers (such as `ha-herohealth` with Home Assistant's `Store`) inject a thin store adapter and an isolated `aiohttp.ClientSession`.
5. **Independent release cycles**: `py-herohealth` publishes to PyPI via Release Please; `ha-herohealth` pins an exact `herohealth==X.Y.Z` release in `manifest.json`, `pyproject.toml`, and `uv.lock`.

## Consequences

- Protocol fixes, new device features, and dispensing safety logic are implemented and tested once in `py-herohealth`.
- Third-party Python developers and asyncio applications gain a first-class async client (`AsyncHeroClient`) with session injection, pluggable storage, and explicit configuration without implicit `.env` or disk side effects.
- Corrupted safety-critical journal files raise `DispenseJournalError` rather than silently resetting to an empty journal.
