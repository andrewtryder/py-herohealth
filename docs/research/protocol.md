# Observed authentication and device protocol

These notes describe the client implementation and observations from HeroConnect; the service is undocumented and may change. The Android release identified in [architecture](architecture.md) was inspected, while the client sends an Android-like `x-hero-client` value from an earlier observed version. Endpoint names alone do not prove request schemas or behavior.

## Authentication and sessions

The observed login uses an OAuth authorization-code flow with PKCE, rather than an OAuth password grant. The client generates a random verifier, sends its SHA-256 base64url challenge with `S256`, and submits the login page's CSRF field, visitor ID and credentials to the identity provider. It checks the callback destination and a returned state value when one is present, then exchanges the code and verifier at `/o/token/`. The refresh-token grant uses the same endpoint; if the server omits a replacement refresh token, the client keeps the previous one. See `herohealth.auth` for the exact fields.

Cloud requests use an OAuth Bearer access token and, when selected, an `x-hero-account` header. Account discovery is best effort; pass `account_id` or `HERO_ACCOUNT_ID` explicitly when a login can access multiple accounts. Access and refresh tokens are sensitive credentials. The default cache is private to the user and should not be shared or committed.

## Device and medication data

The client accesses device configuration, medication lists, doses and adherence-related operations through `/frontend/` cloud routes. The [endpoint inventory](endpoint_inventory.json) contains extracted route names and research tags. A route's presence is not evidence that its body, side effects or response are fully understood. In particular, configuration, schedule, adherence and onboarding mutations may affect a real account or dispenser.

The optional scheduled-dose flow uses `/ws/frontend/`, sends authorization and a preflight message, and can send a start message after local eligibility checks and explicit confirmation. A lost connection after start leaves the physical result unknown. The local journal and lock are only coordinated among clients sharing the same cache directory; they cannot prevent operations from other devices or installations.

## Cryptography and remaining questions

The observed client relies on HTTPS/WSS and OAuth PKCE; the SHA-256 challenge is an OAuth proof mechanism, not encryption of medication data. No independent application-layer message signing or encryption scheme is established by these notes. The precise dispenser-to-cloud protocol, comprehensive error semantics, multi-account behavior and complete mutation contracts remain open research questions. Do not treat missing evidence as proof that a protocol feature does not exist.
