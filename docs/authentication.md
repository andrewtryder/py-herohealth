# Authentication

`HeroClient.login()` resolves credentials in this order (when `use_env=True`):

1. `HERO_ACCESS_TOKEN` / `HERO_REFRESH_TOKEN` in the environment (or `.env` when `load_dotenv=True`)
2. Cached tokens at `token_path` (refreshing if expired when a refresh token is present)
3. `HERO_USERNAME` or `HERO_EMAIL` plus `HERO_PASSWORD`

`AsyncHeroClient` defaults to `use_env=False` and `load_dotenv=False`, reading credentials from explicit constructor arguments (`email`, `password`, `tokens`) or the injected `AsyncSessionStore`.

## Coordinated refresh and cookie isolation

- `HeroClient` serializes file-cached refreshes with an `auth.lock` `FileLock` and stamps `previous_refresh_hash` on rotated refresh tokens so sibling processes sharing the same credential session can adopt a freshly rotated token while still rejecting foreign sessions.
- `AsyncHeroClient` coordinates concurrent coroutines with an `asyncio.Lock`. If a refresh grant fails with `AuthError` and email/password credentials are available, it clears the dead grant and falls back to PKCE password login once.
- Internally created `AsyncOAuthClient` sessions use a dedicated `aiohttp.CookieJar()`; internally created cloud API sessions use `aiohttp.DummyCookieJar()` so IdP cookies never leak onto cloud requests.

## Account discovery

Both sync and async clients query `/frontend/caregiver-patient-list/`. When that endpoint returns an empty list `[]`, discovery falls back to `account_id` from `/frontend/user-status/` for primary dispenser accounts. Multiple accounts require explicit `account_id` (or `HERO_ACCOUNT_ID` when `use_env=True`).
