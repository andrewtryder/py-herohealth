# Current status of reverse engineering

- **Observed working:** OAuth authorization code with PKCE, token refresh, cloud reads, and Android-like headers. Endpoint details and evidence are in the inventory and architecture notes.
- **Partial:** account selection, mutation schemas, rate limits, and WebSocket dispense behavior. The client defaults to dispense preflight and requires explicit confirmation for a live start; an interrupted start can have an unknown outcome.
- **Unknown:** full endpoint contracts, direct device protocol and complete error semantics. Behavior may change without notice. No comprehensive live-device validation is claimed.

HTTP 429 should stop further requests; respect `Retry-After` when present. This library does not automatically retry medication or authentication operations.
