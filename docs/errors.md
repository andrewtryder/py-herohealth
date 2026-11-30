# Error handling

| Exception | When to catch |
| --- | --- |
| `RateLimitError` | HTTP 429 from OAuth or cloud calls (catch before `AuthError`) |
| `AuthError` | Missing, invalid, or expired credentials |
| `ConfigurationError` | Invalid HTTPS origins or timeout configuration |
| `ResponseValidationError` | Additive typed helpers rejecting unexpected shapes |
| `DispenseError` / `DispenseOutcomeUnknown` | Experimental dispense operations |
| `HeroError` | Broad library-specific failures |
| `httpx.HTTPStatusError` | Other HTTP failures from JSON helpers |

None of these exceptions include response bodies or token values in their messages.