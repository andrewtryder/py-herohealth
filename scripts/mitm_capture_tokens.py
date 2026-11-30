"""mitmproxy addon: capture Hero OAuth token responses while using the official app.

Usage:
  1. Point the phone at mitmproxy (HTTPS with mitm CA installed).
  2. mitmdump -s scripts/mitm_capture_tokens.py
  3. Open HeroConnect and log in / refresh session.
  4. Tokens are written to captures/tokens.json and you can copy
     refresh_token into .env as HERO_REFRESH_TOKEN.
"""

from __future__ import annotations

import json
from pathlib import Path

from mitmproxy import http

OUT = Path(__file__).resolve().parents[1] / "captures" / "tokens.json"


def response(flow: http.HTTPFlow) -> None:
    if "id.herohealth.com" not in flow.request.pretty_host:
        return
    if "/o/token" not in flow.request.path:
        return
    if flow.response is None or flow.response.status_code != 200:
        return
    try:
        data = json.loads(flow.response.get_text())
    except Exception:
        return
    if "access_token" not in data:
        return
    import time

    payload = {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token"),
        "token_type": data.get("token_type", "Bearer"),
        "expires_at": time.time() + float(data["expires_in"]) if "expires_in" in data else None,
        "scope": data.get("scope"),
        "raw": data,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2))
    OUT.chmod(0o600)
    print(f"[hero] wrote tokens to {OUT}")
