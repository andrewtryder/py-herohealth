#!/usr/bin/env python3
"""Snapshot → +1min schedule shift → restore. Inspect unfinished pill draft (no activate)."""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from herohealth import HeroClient
from herohealth.auth import AuthError, RateLimitError
from herohealth.util import summarize

ROOT = Path(__file__).resolve().parents[1]


def _shift_hhmm(time_str: str, delta_minutes: int) -> str:
    hour, minute = map(int, time_str.split(":")[:2])
    total = (hour * 60 + minute + delta_minutes) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def _count_times(cfg: object) -> dict[str, int]:
    counts: dict[str, int] = {}
    if not isinstance(cfg, dict):
        return counts
    for p in (cfg.get("config") or {}).get("pills") or []:
        if not isinstance(p, dict):
            continue
        for ps in p.get("pill_schedules") or []:
            if isinstance(ps, dict) and ps.get("time"):
                t = str(ps["time"])
                counts[t] = counts.get(t, 0) + 1
    return counts


def _patch_with_retry(client: HeroClient, body: dict, *, attempts: int = 8) -> object:
    last_err: Exception | None = None
    for i in range(attempts):
        try:
            return client.schedule.safe_modify_schedule_time(body)
        except RateLimitError:
            raise
        except Exception as err:
            last_err = err
            msg = str(err)
            if "pending_structural_changes_exist" in msg and i + 1 < attempts:
                time.sleep(3.0 + i)
                continue
            raise
    assert last_err
    raise last_err


def main() -> int:
    load_dotenv(ROOT / ".env")
    snap_dir = ROOT / "captures" / "snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    try:
        with HeroClient() as client:
            client.login()
            config = client.device.last_d2d_config()
            pills_sched = client.meds.pills_by_schedules()
            unfinished_before = client.meds.config_unfinished()

            snap_path = snap_dir / f"{ts}.json"
            snap_path.write_text(
                json.dumps(
                    {
                        "ts": ts,
                        "account_id": client.account_id,
                        "last_d2d_config": config,
                        "pills_by_schedules": pills_sched,
                        "unfinished": unfinished_before,
                        "time_counts": _count_times(config),
                    },
                    indent=2,
                    default=str,
                )
            )
            snap_path.chmod(0o600)
            print(f"snapshot → {snap_path}")
            print("time_counts before:", _count_times(config))

            # Prefer a daily evening slot (many pills share one schedule time).
            choice = None
            if isinstance(config, dict):
                for pill in (config.get("config") or {}).get("pills") or []:
                    if not isinstance(pill, dict):
                        continue
                    for ps in pill.get("pill_schedules") or []:
                        if not isinstance(ps, dict):
                            continue
                        t = ps.get("time")
                        dow = ps.get("dow")
                        if t and dow and str(t) == "19:00":
                            choice = (str(t), str(dow))
                            break
                    if choice:
                        break
            if not choice and isinstance(config, dict):
                for pill in (config.get("config") or {}).get("pills") or []:
                    if not isinstance(pill, dict):
                        continue
                    for ps in pill.get("pill_schedules") or []:
                        if isinstance(ps, dict) and ps.get("time") and ps.get("dow"):
                            choice = (str(ps["time"]), str(ps["dow"]))
                            break
                    if choice:
                        break

            if not choice:
                print("schedule lab: SKIPPED (no schedule time/dow found)")
            else:
                old_t, dow = choice
                new_t = _shift_hhmm(old_t, 1)
                shift = {"old_time": old_t, "new_time": new_t, "dow": dow}
                restore = {"old_time": new_t, "new_time": old_t, "dow": dow}
                print(f"schedule lab: PATCH {old_t} -> {new_t} (dow={dow!r})")
                try:
                    _patch_with_retry(client, shift)
                    mid = client.device.last_d2d_config()
                    print("time_counts mid:", _count_times(mid))
                    time.sleep(1.0)
                    _patch_with_retry(client, restore)
                    after = client.device.last_d2d_config()
                    before_counts = _count_times(config)
                    after_counts = _count_times(after)
                    print("time_counts after:", after_counts)
                    if before_counts == after_counts:
                        print("schedule lab: RESTORED OK")
                    else:
                        print(
                            f"schedule lab: MISMATCH before={before_counts} after={after_counts}",
                            file=sys.stderr,
                        )
                        _patch_with_retry(client, restore)
                        return 3
                except Exception as err:
                    print(f"schedule lab: ERROR {err}", file=sys.stderr)
                    try:
                        _patch_with_retry(client, restore)
                        after = client.device.last_d2d_config()
                        if _count_times(config) == _count_times(after):
                            print("schedule lab: emergency restore OK")
                            # continue to unfinished checks
                        else:
                            print(
                                "schedule lab: emergency restore left mismatch "
                                f"{_count_times(after)}",
                                file=sys.stderr,
                            )
                            return 3
                    except Exception as err2:
                        print(f"schedule lab: restore failed: {err2}", file=sys.stderr)
                        return 4

            print("unfinished draft: inspecting (will NOT activate / add_pill)")
            print("unfinished shape:", json.dumps(summarize(unfinished_before), indent=2))
            print(
                "unfinished draft: SKIPPED add_pill "
                "(no proven delete API; do not activate unfinished drafts)"
            )
            unfinished_after = client.meds.config_unfinished()
            print(
                "unfinished unchanged:",
                summarize(unfinished_before) == summarize(unfinished_after),
            )
            print("reversible lab completed.")
            return 0
    except RateLimitError as err:
        print(f"RATE LIMITED — stop all Hero traffic: {err}", file=sys.stderr)
        return 3
    except AuthError as err:
        print(f"auth failed: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
