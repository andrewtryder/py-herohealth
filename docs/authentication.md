# Authentication

`HeroClient.login()` resolves credentials in this order:

1. `HERO_ACCESS_TOKEN` / `HERO_REFRESH_TOKEN` in the environment (or `.env` when enabled)
2. Cached tokens at `token_path` (refresh when expired when a refresh token is present)
3. `HERO_USERNAME` or `HERO_EMAIL` plus `HERO_PASSWORD`

Refresh operations that write to a shared cache directory are serialized with an `auth.lock` file alongside the token cache. Clients sharing that directory reuse a fresher cached access token instead of overwriting it with an older refresh response.

Set `persist_tokens=False` on `HeroClient` when tokens should remain in memory only for the session.