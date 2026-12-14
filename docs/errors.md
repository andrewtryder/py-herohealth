# Error handling

All SDK-defined exceptions inherit from `HeroError` (`RuntimeError`).

| Exception | When to catch |
| --- | --- |
| `RateLimitError` | HTTP 429 from OAuth or cloud calls (subclass of `AuthError`; catch before `AuthError`) |
| `AuthError` | Missing, invalid, rejected, or expired credentials / unresolved account |
| `HeroConnectionError` | Network failure, DNS/socket error, timeout, or 5xx from IdP/cloud/WS |
| `HeroApiError` | Unexpected 4xx status or malformed JSON response from Hero |
| `ConfigurationError` | Invalid HTTPS origins, empty client ID, or invalid timeout configuration |
| `ResponseValidationError` | Payload validation failure in snapshot or typed helpers |
| `AsNeededDispenseDenied` | PRN preflight rejected (`reason`: `as_needed_passcode_required`, `as_needed_preflight_unverified`, `as_needed_quantity_exceeds_max`) |
| `DispenseOutcomeUnknown` | Start was sent but outcome is unconfirmed — do NOT auto-retry |
| `DispenseError` | Other safety-gated dispense failures |
| `DispenseJournalError` | Corrupted, unreadable, or unverified safety-critical journal storage |
| `httpx.HTTPStatusError` | Sync `HeroClient` HTTP status failures (`>= 300`, excluding 429) |

None of these exceptions include response bodies, passwords, or token values in their messages.
