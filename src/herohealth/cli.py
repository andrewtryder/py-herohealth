"""CLI: python -m herohealth …"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date

from herohealth import __version__

from .auth import AuthError, RateLimitError, raise_if_rate_limited
from .client import HeroClient
from .exceptions import DispenseError, DispenseJournalError, DispenseOutcomeUnknown
from .util import summarize


def _print(data: object) -> None:
    print(json.dumps(data, indent=2, default=str))


def _resolve_method(client: HeroClient, dotted: str):
    obj: object = client
    for part in dotted.split("."):
        obj = getattr(obj, part)
    return obj


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="herohealth", description="HeroConnect research client")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("discover-oauth", help="Print OAuth server metadata")
    sub.add_parser("login", help="Password+PKCE or refresh-token login")
    sub.add_parser("probe", help="Unauthenticated host probes")
    sub.add_parser("whoami", help="user-status after login")
    sub.add_parser("home", help="home-screen-doses")
    sub.add_parser("device-config", help="last-d2d-config")

    call = sub.add_parser("call", help="Call a dotted client method, e.g. home.doses")
    call.add_argument("method")
    call.add_argument("--body", default=None, help="JSON body for methods that take one")
    call.add_argument("--date", default=None, help="date= for insights/stats helpers")
    call.add_argument(
        "--summary",
        action="store_true",
        help="Summarize values (keys and numbers may remain sensitive)",
    )

    disp = sub.add_parser("dispense", help="WebSocket scheduled-dose dispense")
    disp.add_argument(
        "--dry-run",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Stop after preflight, even with --confirm (default without --confirm)",
    )
    disp.add_argument(
        "--confirm",
        action="store_true",
        help="Actually send dispense_frontend_start (requires eligible time_to_take)",
    )
    disp.add_argument("--scheduled-datetime", default=None)

    prn = sub.add_parser("dispense-as-needed", help="WebSocket as-needed (PRN) dispense")
    prn.add_argument("hero_pill_id", help="Medication hero_pill_id")
    prn.add_argument("--quantity", type=int, default=1, help="Number of pills (default: 1)")
    prn.add_argument("--passcode", default=None, help="Optional dispense passcode if required")
    prn.add_argument("--request-id", default=None, help="Idempotency request identifier")
    prn.add_argument(
        "--dry-run",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Stop after preflight, even with --confirm (default without --confirm)",
    )
    prn.add_argument(
        "--confirm",
        action="store_true",
        help="Actually send dispense_frontend_start after preflight verification",
    )

    ack = sub.add_parser(
        "acknowledge-as-needed",
        help="Acknowledge an unresolved as-needed dispense outcome after physical check",
    )
    ack.add_argument("--confirm", action="store_true", required=True)

    raw = sub.add_parser("raw", help="Call an arbitrary /frontend path")
    raw.add_argument("path")
    raw.add_argument("--body", default="{}")
    raw.add_argument("--rtm", action="store_true")
    raw.add_argument("--get", action="store_true")

    args = p.parse_args(argv)

    with HeroClient() as client:
        if args.cmd == "discover-oauth":
            try:
                _print(client.oauth.discover())
            except RateLimitError as e:
                print(f"rate limited: {e}", file=sys.stderr)
                return 3
            return 0
        if args.cmd == "probe":
            import httpx

            for label, url in [
                ("cloud", client.api_url),
                ("rtm", client.rtm_url),
            ]:
                try:
                    r = httpx.get(url, timeout=30)
                    raise_if_rate_limited(r, where=label)
                    print(f"{label:12} {r.status_code} {url}")
                except RateLimitError as e:
                    print(f"rate limited: {e}", file=sys.stderr)
                    return 3
                except httpx.HTTPError as e:
                    print(f"{label:12} ERR {e}")
            # Probed separately and without echoing its URL, so the configured endpoint
            # (whose name CodeQL classifies as sensitive) is never printed.
            meta_label = "oauth_meta"
            try:
                r = httpx.get(
                    client.oauth_endpoint + "/.well-known/oauth-authorization-server", timeout=30
                )
                raise_if_rate_limited(r, where=meta_label)
                print(f"{meta_label:12} {r.status_code}")
            except RateLimitError as e:
                print(f"rate limited: {e}", file=sys.stderr)
                return 3
            except httpx.HTTPError as e:
                print(f"{meta_label:12} ERR {e}")
            return 0
        try:
            client.login()
        except RateLimitError as e:
            print(f"rate limited: {e}", file=sys.stderr)
            print(
                "Do not retry login/probe yet — use the cached token when the window clears.",
                file=sys.stderr,
            )
            return 3
        except AuthError as e:
            print(f"auth error: {e}", file=sys.stderr)
            return 1
        if args.cmd == "login":
            t = client.tokens
            assert t
            print(
                f"ok access_token len={len(t.access_token)} "
                f"refresh={bool(t.refresh_token)} "
                f"expires_at={t.expires_at} "
                f"account_id={client.account_id!r}"
            )
            return 0
        if args.cmd == "whoami":
            _print({"account_id": client.account_id, "status": client.user.status()})
            return 0
        if args.cmd == "home":
            _print(client.home.doses())
            return 0
        if args.cmd == "device-config":
            _print(client.device.last_d2d_config())
            return 0
        if args.cmd == "call":
            fn = _resolve_method(client, args.method)
            kwargs = {}
            if args.date:
                kwargs["date"] = args.date
            if not args.date and args.method in {"insights.stats", "insights.insights_list"}:
                kwargs["date"] = date.today().isoformat()
            if args.body is not None:
                result = fn(json.loads(args.body), **kwargs)
            else:
                result = fn(**kwargs)
            _print(summarize(result) if args.summary else result)
            return 0
        if args.cmd == "dispense":
            try:
                dry = args.dry_run if args.dry_run is not None else not args.confirm
                result = client.dispense(
                    args.scheduled_datetime,
                    dry_run=dry,
                    confirm=args.confirm,
                )
                _print(result)
                return 0 if result.get("success") or result.get("status") == "not_eligible" else 1
            except DispenseOutcomeUnknown as e:
                print(f"outcome_unknown: {e}", file=sys.stderr)
                return 3
            except (DispenseError, DispenseJournalError) as e:
                print(f"dispense error: {e}", file=sys.stderr)
                return 1
        if args.cmd == "dispense-as-needed":
            try:
                dry = args.dry_run if args.dry_run is not None else not args.confirm
                pill_id: str | int = (
                    int(args.hero_pill_id) if args.hero_pill_id.isdigit() else args.hero_pill_id
                )
                result = client.dispense_as_needed(
                    pill_id,
                    args.quantity,
                    request_id=args.request_id,
                    passcode=args.passcode,
                    dry_run=dry,
                    confirm=args.confirm,
                )
                _print(result)
                return 0 if result.get("success") else 1
            except DispenseOutcomeUnknown as e:
                print(f"outcome_unknown: {e}", file=sys.stderr)
                return 3
            except (DispenseError, DispenseJournalError) as e:
                print(f"dispense error: {e}", file=sys.stderr)
                return 1
        if args.cmd == "acknowledge-as-needed":
            acknowledged = client.acknowledge_as_needed_dispense()
            _print({"acknowledged": acknowledged})
            return 0
        if args.cmd == "raw":
            body = json.loads(args.body)
            if args.get:
                _print(client.get_json(args.path, base=client.rtm_url if args.rtm else None))
            else:
                _print(client.raw.call("POST", args.path, body, use_rtm=args.rtm))
            return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
