# Observed authentication and device protocol

These notes describe the client implementation and observations from HeroConnect; the service is undocumented and may change. The Android release identified in [architecture](architecture.md) was inspected, while cloud HTTP requests send an Android-like `x-hero-client` header from an observed mobile build (`HeroApp;android-33;3.8.6`). Endpoint names alone do not prove request schemas or behavior.

## Authentication and sessions

The observed login uses an OAuth authorization-code flow with PKCE, rather than an OAuth password grant. The client generates a random verifier, sends its SHA-256 base64url challenge with `S256`, and submits the login page's CSRF field, visitor ID, and credentials (`action=app-login-with-otp`) to the identity provider. It checks the callback destination (`heroapp://auth`) and returned `state` value when present, then exchanges the code and verifier at `/o/token/`. The refresh-token grant uses the same endpoint; if the server omits a replacement refresh token, the client keeps the previous one, and RFC 6749 section 5.2 credential errors (`invalid_client`, `invalid_grant`, `unauthorized_client`) or HTTP 400 on refresh are treated as authentication failures (`AuthError`). See `herohealth.auth` and `herohealth.protocol` for the exact fields.

Cloud requests use an OAuth Bearer access token and, when selected, an `x-hero-account` header. Account discovery queries `/frontend/caregiver-patient-list/`; when that returns an empty list `[]`, primary dispenser accounts may fall back to `account_id` returned by `/frontend/user-status/`. Pass `account_id` or `HERO_ACCOUNT_ID` explicitly when a login can access multiple accounts. Access and refresh tokens are sensitive credentials.

## Device, vacation mode, and recurring schedule metadata

- **Vacation mode**: `/frontend/user-flags/` may expose an explicit boolean `in_vacation_mode` field (Android `useCorrectFlags` / `AllFeaturesContextProvider`). Missing or non-boolean values are treated as unknown (`None`).
- **Device metadata**: `/frontend/user-status/` provides `serial`, `device_nickname`, `device_model`, `device_timezone`, and `device_manifest` (`model`, `family` integer codes).
- **Recurring schedule fallback**: `/frontend/pills-by-schedules/` provides weekly `dow` + 24-hour `HH:MM` `time` entries plus `pending_changes`. `next_recurring_schedule` provides strictly informational next-dose estimation (suppressed when `pending_changes=true`; `every_x_days` without `dow` is ignored pending anchor-date confirmation) and never participates in dispense eligibility or safety checks.

## Scheduled and as-needed (PRN) dispensing

WebSocket dispensing uses `/ws/frontend/` with `request_authorization` -> `response_authorization` -> `dispense_frontend_preflight_check` -> `dispense_frontend_preflight_status` -> `dispense_frontend_start` -> `dispense_frontend_started` -> `dispense_frontend_completed`.

- **Scheduled dose (`scheduled_dose`)**: Preflight sends `{"type": "scheduled_dose", "account_id": ..., "scheduled_datetime": ...}` and start sends `{"dispense_type": "scheduled_dose", "account_id": ..., "scheduled_datetime": ...}`. Eligibility requires a `time_to_take` dose inside Hero's 30-minute-early to 6-hour-late safety window.
- **As-needed dose (`unscheduled_dose`, Android 3.14.0 APK evidence)**: Derived from signed `com.herohealth.heroconnect` v3.14.0 (build `1733738679`, `AppDispenseStateMachineContextProvider` / `createDispenseMachine` / `getDayToDayPills`). Preflight sends `{"type": "unscheduled_dose", "account_id": ..., "hero_pill_id": ...}` and expects `status`, `required_passcode`, and `max_unscheduled_qty` in `dispense_frontend_preflight_status`. Start sends `{"dispense_type": "unscheduled_dose", "account_id": ..., "hero_pill_id": ..., "qty": ..., "passcode": ...}`. Inventory identification reads `hero_pill_id`, `slot`, `stored_in_hero`, and `max_doses` from `/frontend/last-d2d-config/`.
- **Safety invariants**: Local journal persistence (`outcome_unknown`) occurs *before* transmitting `dispense_frontend_start`, and read-back verification fails closed if durable storage cannot be confirmed. A lost connection, timeout, or malformed frame after `start` raises `DispenseOutcomeUnknown` and blocks further remote dispenses until acknowledged.

## Verification boundaries

- **Offline-verified**: All OAuth flows, HTTP origin/header/redirect guards, account discovery and fallback, snapshot parsing, schedule calculations, eligibility windows, sync/async WebSocket state machines, PRN preflight denials, journal persistence/read-back verification, and failure-after-start handling are verified through offline unit and loopback socket tests.
- **Unverified against live hardware in CI**: Automated suites never call live dispensing or mutation endpoints. Live server acceptance and physical dispenser actuation for as-needed dispensing remain unverified in automated CI.

## Cryptography and remaining questions

The observed client relies on HTTPS/WSS and OAuth PKCE; the SHA-256 challenge is an OAuth proof mechanism, not encryption of medication data. No independent application-layer message signing or encryption scheme is established by these notes.
