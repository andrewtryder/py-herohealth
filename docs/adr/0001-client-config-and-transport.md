# ADR 0001: Explicit configuration and injectable transport

## Status

Accepted for herohealth 0.2.x.

## Context

The 0.1.x `HeroClient` constructor already accepted endpoint and cache overrides, but configuration precedence and optional `.env` loading were implicit. Downstream integrations need deterministic offline tests and clear resource ownership for HTTP clients.

## Decision

- Introduce `HeroClientConfig.from_sources()` with precedence: explicit arguments, then environment, then defaults.
- Keep the existing `HeroClient(...)` keyword arguments; they resolve through `HeroClientConfig`.
- Add optional injectable `httpx.Client` instances for cloud and OAuth traffic. Caller-owned clients are never closed by `HeroClient.close()`.
- Add additive `TypedDict` helpers in `herohealth.types` without changing return types of existing API methods.
- Serialize OAuth refresh persistence with a directory-scoped `filelock` lock when multiple clients share a cache directory.

## Consequences

- Integrators can disable `.env` loading and token persistence explicitly.
- Public method return types remain JSON-compatible mappings for forward compatibility.
- Configuration and response-validation errors are available as dedicated exception types under `HeroError`.