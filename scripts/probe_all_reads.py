#!/usr/bin/env python3
"""Live-probe every read / session_soft endpoint from endpoint_inventory.json."""

from __future__ import annotations

import json
import sys
import time
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from herohealth import HeroClient
from herohealth.auth import AuthError, RateLimitError
from herohealth.util import summarize

ROOT = Path(__file__).resolve().parents[1]

INVENTORY = ROOT / "docs" / "research" / "endpoint_inventory.json"
OUT = ROOT / "captures" / "probe_reads.json"
# Space out probes — blasting ~60 endpoints is what triggers cloud/IdP 429s.
PROBE_DELAY_S = 0.4

PARAMIZED = {
    "/frontend/stats/": {"date": date.today().isoformat(), "view": "overview", "mode": "weekly"},
    "/frontend/insights/insights-list/": {"date": date.today().isoformat(), "period": "weekly"},
}


def _try(client: HeroClient, method: str, path: str, params: dict | None):
    if method == "GET":
        return client.request("GET", path, params=params)
    return client.request("POST", path, json={}, params=params)


def main() -> int:
    load_dotenv(ROOT / ".env")
    inventory = json.loads(INVENTORY.read_text())
    candidates = [
        e
        for e in inventory["endpoints"]
        if e.get("live_probe") and e["tag"] in ("read", "session_soft")
    ]
    results: list[dict] = []
    method_fixes: dict[str, str] = {}
    try:
        with HeroClient() as client:
            client.login()
            for entry in candidates:
                path = entry["path"]
                params = PARAMIZED.get(path)
                t0 = time.perf_counter()
                method = "GET"
                try:
                    r = _try(client, "GET", path, params)
                    if r.status_code == 429:
                        raise RateLimitError(
                            f"cloud probe hit 429 on {path}; stopping",
                            retry_after=None,
                        )
                    if r.status_code in (404, 405, 400):
                        r2 = _try(client, "POST", path, params)
                        if r2.status_code == 429:
                            raise RateLimitError(
                                f"cloud probe hit 429 on POST {path}; stopping",
                                retry_after=None,
                            )
                        if r2.status_code < r.status_code or (
                            r.status_code >= 400 and r2.status_code < 400
                        ):
                            r = r2
                            method = "POST"
                            method_fixes[path] = "POST"
                    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
                    shape = None
                    if r.content:
                        try:
                            shape = summarize(r.json())
                        except Exception:
                            shape = {"_non_json": True, "bytes": len(r.content)}
                    ok = r.status_code < 400
                    results.append(
                        {
                            "path": path,
                            "method": method,
                            "status": r.status_code,
                            "ms": elapsed_ms,
                            "ok": ok,
                            "shape": shape,
                        }
                    )
                    flag = "OK" if ok else f"HTTP{r.status_code}"
                    print(f"{flag:8} {method:4} {path} ({elapsed_ms}ms)")
                except RateLimitError:
                    raise
                except Exception as err:
                    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
                    results.append(
                        {
                            "path": path,
                            "method": method,
                            "status": None,
                            "ms": elapsed_ms,
                            "ok": False,
                            "error": type(err).__name__,
                        }
                    )
                    print(f"ERR      {method:4} {path}: {type(err).__name__}")
                time.sleep(PROBE_DELAY_S)
    except RateLimitError as err:
        print(f"RATE LIMITED — stop all Hero traffic: {err}", file=sys.stderr)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(
            json.dumps(
                {
                    "stopped": "rate_limited",
                    "error": str(err),
                    "partial_results": results,
                },
                indent=2,
            )
        )
        return 3
    except AuthError as err:
        print(f"auth failed: {err}", file=sys.stderr)
        return 1

    OUT.parent.mkdir(parents=True, exist_ok=True)
    summary = {
        "total": len(results),
        "ok": sum(1 for r in results if r.get("ok")),
        "failed": sum(1 for r in results if not r.get("ok")),
        "method_fixes": method_fixes,
        "results": results,
    }
    OUT.write_text(json.dumps(summary, indent=2))
    print(f"\n{summary['ok']}/{summary['total']} OK → {OUT}")
    if method_fixes:
        print("POST preferred for:")
        for path in sorted(method_fixes):
            print(f"  {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
