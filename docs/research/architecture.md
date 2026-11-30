# HeroConnect architecture notes

**Artifact:** `com.herohealth.heroconnect` 3.10.1 (minSdk 30, targetSdk 36)
**APK SHA-256 (base):** `86f7ee7ea1505cb66f4932889a0f0114c06247c204c8da59f6ac8689b1f2d84d`
**Engine:** jadx-headless-mcp 0.7.1 via REA

## Observation vs inference

| Kind | Claim |
|------|--------|
| Observed | React Native bundle at `assets/index.android.bundle`; ~29k DEX classes |
| Observed | `BuildConfig` exposes `API_URL`, `API_RTM_URL`, `API_COMMERCE_URL`, `API_DRUGS_URL`, `API_REFILL_URL`, `OAUTH_ENDPOINT`, `OAUTH_CLIENT_ID`, etc. |
| Observed | Host strings in DEX: `https://cloud.herohealth.com/`, `https://rtm.herohealth.com/`, `https://id.herohealth.com/`, `https://app.herohealth.com/`, `https://commerce.herohealth.com/`, `https://drugs.herohealth.com/`, `https://fill.herohealth.com/` |
| Observed | Many `/frontend/...` path strings (pairing, d2d config, dispense-related) in the RN bundle |
| Observed | `OkClientFactory.createNewNetworkModuleClient` builds OkHttp with 0 ms connect/read/write timeouts and `ReactCookieJarContainer` |
| Observed | No `react-native-tcp` / SoftAP-style local device TCP stack in the APK inventory we searched |
| Inferred | App ↔ Hero cloud over HTTPS; dispenser likely has its own cloud link (“D2D” APIs are cloud device-config, not phone↔device sockets) |
| Observed | Full URL values in `BuildConfig` (see `buildconfig_urls.md`) |

## Host mapping (confirmed from BuildConfig)

| BuildConfig field | URL |
|-------------------|-----|
| `API_URL` | `https://cloud.herohealth.com/` |
| `API_RTM_URL` | `https://rtm.herohealth.com/` |
| `API_COMMERCE_URL` | `https://commerce.herohealth.com/` |
| `API_DRUGS_URL` | `https://drugs.herohealth.com/` |
| `API_REFILL_URL` | `https://fill.herohealth.com/` |
| `OAUTH_ENDPOINT` | `https://id.herohealth.com/` |
| `OAUTH_CLIENT_ID` | `sGNw0O6padHYWwSWIon21jt1QqEYAkmZLYUps60L` |
| `APP_DISPENSE_SHARE_URL` | `https://herohealth.com/dispense-share/` |

## Auth

- Native: `net.openid.appauth` + `com.rnappauth.RNAppAuthModule`
- Plan: OIDC/OAuth against `OAUTH_ENDPOINT` with `OAUTH_CLIENT_ID`, then Bearer (and possibly cookies) on `/frontend/*`

## OkHttp factory (decompiled)

```java
// com.herohealth.heroconnect.util.OkClientFactory
public OkHttpClient createNewNetworkModuleClient() {
    return new OkHttpClient.Builder()
        .connectTimeout(0L, TimeUnit.MILLISECONDS)
        .readTimeout(0L, TimeUnit.MILLISECONDS)
        .writeTimeout(0L, TimeUnit.MILLISECONDS)
        .cookieJar(new ReactCookieJarContainer())
        .build();
}
```

A leftover interceptor lambda only logs TLS handshake chain (`logServedChain`); it is not attached in the builder body above. **No CertificatePinner in this method.**

## Emulation approach (Python)

1. Prefer **HTTPS client** (`httpx`) over raw TCP.
2. Capture one authenticated session with mitmproxy → store under `captures/`.
3. Implement login/token refresh from capture + AppAuth discovery.
4. Replay read-only endpoints first (`user-status`, `user-details`, `home-screen-doses`) before any dispense/config mutations.

## Safety

This controls a medication dispenser. Do not automate dispense or schedule changes until request schemas and safety gates are fully understood from capture.
