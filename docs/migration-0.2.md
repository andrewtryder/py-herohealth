# Migrating to 0.2.x

## Compatible

- `HeroClient` constructor keyword arguments remain supported.
- API modules (`client.user`, `client.home`, and so on) are unchanged.
- Method return values remain plain JSON-compatible mappings.

## Additive

- `HeroClientConfig`, `ConfigurationError`, `ResponseValidationError`
- `herohealth.types` narrowing helpers (`as_user_status`, `as_home_doses`, ...)
- `load_dotenv`, `persist_tokens`, `request_timeout`, and injectable HTTP clients on `HeroClient`

## Behavior changes

- Multiple visible accounts without `HERO_ACCOUNT_ID` now raise `AuthError` during discovery.
- Refresh persistence is serialized when clients share a cache directory.

## Recommended updates

- Replace bare `except HeroError` handlers with explicit `ConfigurationError` / `AuthError` handling where configuration is assembled programmatically.
- Use `persist_tokens=False` for short-lived automation that should not write token files.