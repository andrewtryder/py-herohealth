# Public API reference

## Clients & OAuth

| Symbol | Module | Purpose |
| --- | --- | --- |
| `HeroClient` | `herohealth` | Synchronous `httpx` + `websockets` client |
| `AsyncHeroClient` | `herohealth` | Native `asyncio` / `aiohttp` client |
| `HeroClientConfig` | `herohealth` | Explicit validated client configuration |
| `OAuthClient` | `herohealth` | Sync OAuth PKCE & refresh client |
| `AsyncOAuthClient` | `herohealth` | Async OAuth PKCE & refresh client |
| `TokenSet` | `herohealth` | OAuth token bundle (`to_dict`, `from_dict`, `is_expired`, `save`, `load`) |

## Client namespaces (available on both `HeroClient` and `AsyncHeroClient`)

| Namespace | Key methods |
| --- | --- |
| `user` | `status()`, `details()`, `details_v4()`, `flags()`, `acceptance()`, `owner_details()` |
| `home` | `doses()`, `events()`, `viewed_interactions()` |
| `device` | `check_offline()`, `last_d2d_config()`, `check_app_version()`, `fw_supported_features()` |
| `meds` | `config_current()`, `pills_by_schedules()`, `taken_slots()`, `pill_properties_read()` |
| `schedule` | `vacation_get()`, `vacation_download()`, `safe_modify_schedule_time(...)` |
| `caregivers` | `patient_list()`, `get_caregivers()`, `relationships()` |
| `insights` | `stats(date=...)`, `insights_list(date=...)`, `milestones()`, `journal()` |
| `settings` | `safety_read()`, `notification_prefs()`, `owner_push_prefs()` |
| `onboarding` | `pending_setup_actions()`, `pending_setup_actions_v4()` |
| `raw` | `call(method, path, body=None, *, use_rtm=False, params=None)` |

## High-level async & dispensing methods

- `await AsyncHeroClient.initialize()` — Load store state, authenticate/refresh, discover account.
- `await AsyncHeroClient.fetch_snapshot(today=None, previous_snapshot=None)` — Concurrently fetch and validate `offline`, `status`, `config`, `doses`, `events`, `stats`, `schedules`, `flags`.
- `await AsyncHeroClient.execute_with_auth_retry(op)` — Run an async callable with coordinated refresh and password-login fallback on `AuthError`.
- `HeroClient.dispense(...)` / `await AsyncHeroClient.dispense(...)` — Safety-gated scheduled dispense (`dry_run=True` default; requires `confirm=True, dry_run=False`).
- `HeroClient.dispense_as_needed(...)` / `await AsyncHeroClient.dispense_as_needed(...)` — Safety-gated PRN dispense (`dry_run=True` default; requires `confirm=True, dry_run=False`).
- `await AsyncHeroClient.dispense_scheduled_ws(...)` / `await AsyncHeroClient.dispense_as_needed_ws(...)` — Low-level WebSocket state machine wrappers (`dry_run=True` default; live actuation requires `confirm=True, dry_run=False`, a durable `on_start_sent` persistence callback, and no pending unresolved dispense outcome).
- `HeroClient.acknowledge_as_needed_dispense()` / `await AsyncHeroClient.acknowledge_as_needed_dispense()` — Clear unresolved PRN hold after physical verification.

## Domain, schedule, events & persistence modules

- `herohealth.models`: `AccountIdentity`, `DeviceMetadata`, `Medication`, `Dose`, `extract_device_metadata`, `extract_vacation_mode`, `is_low_medication`, `validate_snapshot_payloads`, `normalize_medications`, `normalize_stats`.
- `herohealth.eligibility`: `DISPENSE_EARLY_WINDOW`, `DISPENSE_LATE_WINDOW`, `DispenseEligibility`, `parse_hero_datetime`, `evaluate_dispense_eligibility`, `hero_pill_id_text`, `find_loaded_pill`, `is_as_needed_enabled`, `has_unknown_scheduled_dispense`.
- `herohealth.schedule`: `resolve_schedule_timezone`, `next_recurring_schedule`.
- `herohealth.events`: `TAKEN_DOSE_STATUSES`, `TRACKED_DOSE_STATUSES`, `iter_recent_dose_events`, `dose_event_status`, `dose_event_datetime`, `dose_event_medications`, `dose_event_key`, `dose_event_attributes`, `tracked_dose_events`, `latest_taken_event`, `sort_dose_events`.
- `herohealth.storage`: `SyncSessionStore`, `AsyncSessionStore`, `InMemorySessionStore`, `AsyncInMemorySessionStore`, `FileSessionStore`, `AsyncFileSessionStore`.
- `herohealth.journal`: `AS_NEEDED_DISPENSE_ATTEMPT_RETENTION_SECONDS`, normalization, pruning, block checks, and read-back verification helpers.
