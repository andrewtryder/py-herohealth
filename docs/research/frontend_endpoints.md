# `/frontend/` paths seen in RN bundle

Glued minified strings were split on `/frontend/`. Confirm method (GET/POST), host (`cloud` vs `rtm`), and JSON body via capture.

## Pairing / onboarding

- `/frontend/fre/check-membership-and-pair`
- `/frontend/fre/pairing-intent`
- `/frontend/fre/v4/pairing-intent`
- `/frontend/fre/v4/device-status-check/`
- `/frontend/fre/v4/unpaired-devices`
- `/frontend/pair-by-pin`
- `/frontend/safe-pair-by-pin`
- `/frontend/setup-new-hero/pairing-intent`
- `/frontend/reconnect`

## Device / schedule (“D2D”)

- `/frontend/last-d2d-config`
- `/frontend/set-d2d-config`
- `/frontend/set-app-based-dispense`
- `/frontend/user-config-d2d-schedule`
- `/frontend/user-config-d2d-safe-modify-schedule-time`
- `/frontend/user-config-single-d2d-schedule`
- `/frontend/user-config-d2d-pill/` (prefix in bundle)
- `/frontend/init-data-transfer`
- `/frontend/fw-supported-features/`

## Session / user

- `/frontend/register`
- `/frontend/logout`
- `/frontend/user-status`
- `/frontend/user-details`
- `/frontend/v4/user-details`
- `/frontend/get-user-tokens`
- `/frontend/session-start`
- `/frontend/home-screen-doses`
- `/frontend/get-home-screen-events`

Full longer list lives in analysis transcripts; expand here as captures confirm each call.
