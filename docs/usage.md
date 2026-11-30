# Usage and configuration

`HeroClient` is synchronous and can be used as a context manager. The public entry points include `HeroClient`, `TokenSet`, `HeroError`, `AuthError`, `RateLimitError`, `DispenseError`, `DispenseOutcomeUnknown`, and `summarize`.

Authentication checks environment tokens first, then a token cache, then username and password. Set `HERO_ACCESS_TOKEN` and optionally `HERO_REFRESH_TOKEN`, or `HERO_USERNAME` (or `HERO_EMAIL`) and `HERO_PASSWORD`. Copy [`.env.example`](../.env.example) when learning the variable names locally. The current directory's `.env` is loaded without overriding existing environment values. A refresh-only cache is supported. Tokens are sensitive; use a private cache directory and pass `token_path=Path(...)` when needed.

`HERO_ACCOUNT_ID` selects the account when more than one is visible after login. Without it, discovery selects a single account automatically; multiple accounts raise `AuthError` until `HERO_ACCOUNT_ID` is set.

Endpoint overrides (`HERO_API_URL`, `HERO_RTM_URL`, and `HERO_OAUTH_ENDPOINT`) must use HTTPS. Authenticated requests use the configured origins; redirects are restricted.

On Linux and macOS the default token cache is written with private POSIX mode bits (`0o600`). On Windows, inheritance follows directory ACLs; configure an appropriately restricted cache directory.

Supported CPython versions are 3.12–3.14. CI runs the full dependency matrix on Ubuntu; additional macOS and Windows smoke jobs exercise token, CLI, and local socket tests.

Read-only examples include `hero.user.status()`, `hero.home.doses()`, `hero.device.last_d2d_config()`, and `hero.meds.config_current()`. Service JSON is returned as received and has no guaranteed schema. Other wrappers are experimental; their names do not prove protocol behavior. See the separate [research notes](https://github.com/andrewtryder/py-herohealth/tree/main/docs/research) for evidence and uncertainty.

`RateLimitError` is an `AuthError` and provides `retry_after` in seconds when usable. Catch it before `AuthError`; stop requests and wait for that duration, or 15–60 minutes if unavailable. Other high-level HTTP failures raise `httpx.HTTPStatusError`; raw `request()` returns the response without checking status. Errors in authentication and dispensing inherit from `HeroError`, while HTTP errors retain their httpx types. No operation is automatically retried after a rate limit.

Mutations and dispensing are experimental and may affect medication schedules or devices. Dispensing defaults to preflight; a live start requires `confirm=True` and `dry_run=False`. An unknown outcome must be checked with the device and account before further action. The lock and journal coordinate only clients sharing the same cache directory; separate hosts or cache directories do not coordinate.
