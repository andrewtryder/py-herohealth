# Configuration reference

`HeroClientConfig.from_sources()` resolves settings with this precedence:

1. Explicit constructor arguments
2. Process environment variables
3. Documented defaults

Use `HeroClient(..., load_dotenv=False)` to skip reading `.env`.

`persist_tokens=False` disables writing refreshed tokens to `token_path`. Existing cache
files may still be read during `login()` and coordinated refresh, so disable the cache path
or clear it when you must avoid loading stored credentials.

Cached token files record the OAuth issuer and client id when saved. Clients with
different OAuth settings cannot adopt another context's tokens from the same path.
Legacy caches without that metadata remain readable only with default Hero OAuth settings.

Caller-supplied `http=` and `auth_http=` clients are trusted application components.
`HeroClient` does not retry failed requests automatically and does not close injected
transports; restrict redirects, origins, and headers on those clients yourself.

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

Pass caller-owned `httpx.Client` instances through `http=` and `auth_http=`. `HeroClient.close()` does not close injected clients.
