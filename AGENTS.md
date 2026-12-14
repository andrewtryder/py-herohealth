# Hero Health SDK Agent Guidance

`py-herohealth` (published as `herohealth` on PyPI) is the canonical Python SDK and CLI for the HeroConnect cloud API and dispenser WebSocket protocol.

## Repository Scope & Development Policy

- **SDK-first rule**: All HeroConnect API endpoints, OAuth PKCE/refresh logic, account discovery, WebSocket dispensing state machines, dispensing safety rules, journal schemas, and Hero data models belong in `py-herohealth`.
- **Downstream boundary**: `ha-herohealth` is a downstream consumer of `herohealth`. Never add Home Assistant dependencies or imports to `py-herohealth`.
- **Single protocol core**: Keep protocol logic in `protocol.py`, `endpoints.py`, `eligibility.py`, `journal.py`, `models.py`, `schedule.py`, and `events.py` shared across sync (`HeroClient`) and async (`AsyncHeroClient`) transports.

## Safety & Security Rules

- Remote dispensing is safety-critical. Standalone SDK dispense operations must default to `dry_run=True` and require explicit confirmation (`confirm=True, dry_run=False`) to start.
- Never weaken preflight validation, request correlation, duplicate-request protection, unknown-outcome holds, or fail-closed journal error handling.
- Never run live dispensing or mutation endpoints during automated testing; tests must remain offline with mocked transports or `loopback`-marked local sockets.
- Never commit Hero credentials, OAuth tokens, cookies, account IDs, or personal health data.
- Never expose, print, retrieve, or commit CI/release secrets such as `RELEASE_PLEASE_TOKEN`; always retain PyPI Trusted Publishing and protected `pypi` environment approval.

## Validation

Before completing changes, run:

- `ruff check src tests .github/scripts`
- `ruff format --check src tests .github/scripts`
- `mypy src/herohealth`
- `pytest -q --cov=herohealth --cov-report=term-missing`
- `actionlint`
- `zizmor --offline .github/workflows`
