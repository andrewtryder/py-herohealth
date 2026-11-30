# API reference (supported reads)

| Interface | Method | Notes |
| --- | --- | --- |
| Auth | `HeroClient.login()` | Environment, cache, or password |
| Auth | `HeroClient.ensure_auth()` | Refresh when needed |
| User | `user.status()` | Observed account status JSON |
| Home | `home.doses()` | Scheduled dose payload |
| Medication | `meds.config_current()` | Medication configuration |
| Device | `device.last_d2d_config()` | Device configuration snapshot |

Experimental wrappers on `HeroClient` surface additional observed endpoints without stability guarantees. See `docs/research/` for protocol notes.