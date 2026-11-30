#!/usr/bin/env python3
"""Development-only, read-only smoke test for the live Hero protocol."""

from __future__ import annotations

import sys
from collections.abc import Mapping
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from herohealth import HeroClient
from herohealth.auth import AuthError

ROOT = Path(__file__).resolve().parents[1]


class LiveSmokeError(Exception):
    pass


def _list_at(mapping: object, key: str) -> list:
    return (
        mapping.get(key, [])
        if isinstance(mapping, Mapping) and isinstance(mapping.get(key), list)
        else []
    )


def structural_counts(config: object, doses: object) -> tuple[int, int, int]:
    configured_slots = len(
        _list_at(config.get("config", {}) if isinstance(config, Mapping) else {}, "pills")
    )
    slots_returned = 0
    dose_groups = 0
    for day in _list_at(doses, "dates"):
        for slot in _list_at(day, "times"):
            slots_returned += 1
            dose_groups += len(_list_at(slot, "doses"))
    return slots_returned, configured_slots, dose_groups


def main() -> int:
    load_dotenv(ROOT / ".env")
    try:
        with HeroClient() as client:
            client.login()
            accounts = client.caregivers.patient_list()
            if isinstance(accounts, list):
                n_accounts = len(accounts)
            elif isinstance(accounts, Mapping):
                n_accounts = len(accounts.get("results", []))
            else:
                n_accounts = 0
            offline = client.device.check_offline()
            client.user.status()
            config = client.device.last_d2d_config()
            doses = client.home.doses()
            events = client.home.events()
            stats = client.insights.stats(date=date.today().isoformat())
            schedules = client.meds.pills_by_schedules()
            extras: dict[str, str] = {}
            for label, fn in [
                ("safety", client.settings.safety_read),
                ("prefs", client.settings.notification_prefs),
                ("caregivers", client.caregivers.get_caregivers),
                ("unfinished", client.meds.config_unfinished),
            ]:
                try:
                    extras[label] = type(fn()).__name__
                except Exception as err:
                    extras[label] = f"ERR:{type(err).__name__}"
            slots, configured_slots, dose_groups = structural_counts(config, doses)
            elig = client.dispense(dry_run=True, confirm=False)
        print("Authentication: OK")
        print(f"Accounts: {n_accounts}")
        print(f"Account id set: {bool(client.account_id)}")
        print("Status: OK")
        print(f"Offline check type: {type(offline).__name__}")
        print(f"Slots returned: {slots}")
        print(f"Configured slots: {configured_slots}")
        print(f"Dose groups: {dose_groups}")
        print(f"Events type: {type(events).__name__}")
        print(f"Stats type: {type(stats).__name__}")
        print(f"Schedules type: {type(schedules).__name__}")
        for k, v in extras.items():
            print(f"Extra {k}: {v}")
        print(f"Dispense eligibility: {elig.get('status')} reason={elig.get('reason')}")
        print("Read-only smoke test completed successfully.")
        return 0
    except AuthError:
        print("Live smoke test failed: Hero authentication failed.", file=sys.stderr)
        return 1
    except Exception as err:
        print(f"Live smoke test failed: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
