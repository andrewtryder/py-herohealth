# Configuration reference

`HeroClientConfig.from_sources()` resolves settings with this precedence:

1. Explicit constructor arguments
2. Process environment variables (when `use_env=True`)
3. Documented defaults

Use `HeroClient(..., load_dotenv=False)` to skip reading `.env`, or `use_env=False` to disable reading process environment variables altogether. `AsyncHeroClient` sets both `load_dotenv=False` and `use_env=False` by default.

`persist_tokens=False` disables writing refreshed tokens or journals to storage. Note that live PRN dispensing requires durable persistence (`persist_tokens=True`) and will fail closed with `DispenseJournalError` otherwise.

Cached token files record the OAuth issuer and client ID when saved. Clients with different OAuth settings cannot adopt another context's tokens from the same path.

Caller-supplied transports (`http=` / `auth_http=` for `HeroClient`; `session=` / `auth_session=` for `AsyncHeroClient`) are trusted application components and are never closed by `close()`. Restrict redirects, origins, and cookies on injected sessions yourself (e.g., an isolated `aiohttp.CookieJar()` for OAuth login).

| Variable | Purpose |
| --- | --- |
| `HERO_API_URL` | Cloud API base (HTTPS) |
| `HERO_RTM_URL` | RTM base (HTTPS) |
| `HERO_OAUTH_ENDPOINT` | Identity provider base (HTTPS) |
| `HERO_OAUTH_CLIENT_ID` | OAuth client id |
| `HERO_ACCOUNT_ID` | Account header selection |
| `HERO_EMAIL` / `HERO_USERNAME` | Login email |
| `HERO_PASSWORD` | Login password |
| `HERO_ACCESS_TOKEN` / `HERO_REFRESH_TOKEN` | Pre-issued tokens |
