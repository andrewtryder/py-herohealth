"""WebSocket scheduled-dose dispense (ported from ha-herohealth, sync)."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from websockets.sync.client import connect as ws_connect

from ._storage import write_private_text
from .exceptions import HeroError
from .eligibility import DispenseEligibility, evaluate_dispense_eligibility


class DispenseError(HeroError):
    pass


class DispenseOutcomeUnknown(DispenseError):
    """Start was sent; physical outcome is ambiguous — do not auto-retry."""


class DispensePhase(Enum):
    AUTHORIZING = "authorizing"
    PREFLIGHT_SENT = "preflight_sent"
    START_SENT = "start_sent"
    COMPLETED = "completed"


@dataclass
class DispenseJournal:
    path: Path

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text())

    def save(self, data: dict[str, Any]) -> None:
        write_private_text(self.path, json.dumps(data, indent=2, default=str))

    def mark(self, scheduled_datetime: str, status: str, **extra: Any) -> None:
        data = self.load()
        data[scheduled_datetime] = {"status": status, "updated_at": time.time(), **extra}
        self.save(data)


_lock = threading.Lock()


def dispense_scheduled_dose(
    *,
    ws_url: str,
    headers: dict[str, str],
    access_token: str,
    account_id: str | None,
    scheduled_datetime: str,
    timeout_seconds: float = 30,
    completion_timeout_seconds: float = 120,
    dry_run: bool = True,
    on_start_sent: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Run the Hero dispense WebSocket state machine.

    When ``dry_run`` is True, stop after a successful preflight (no start).
    """
    with _lock:
        return _dispense(
            ws_url=ws_url,
            headers=headers,
            access_token=access_token,
            account_id=account_id,
            scheduled_datetime=scheduled_datetime,
            timeout_seconds=timeout_seconds,
            completion_timeout_seconds=completion_timeout_seconds,
            dry_run=dry_run,
            on_start_sent=on_start_sent,
        )


def _dispense(
    *,
    ws_url: str,
    headers: dict[str, str],
    access_token: str,
    account_id: str | None,
    scheduled_datetime: str,
    timeout_seconds: float,
    completion_timeout_seconds: float,
    dry_run: bool,
    on_start_sent: Callable[[], None] | None,
) -> dict[str, Any]:
    phase = DispensePhase.AUTHORIZING
    start_sent = False
    messages: list[str] = []
    deadline = time.monotonic() + timeout_seconds

    try:
        with ws_connect(ws_url, additional_headers=headers, open_timeout=timeout_seconds) as ws:
            ws.send(
                json.dumps(
                    {
                        "type": "request_authorization",
                        "payload": {"authorization_token": access_token},
                    }
                )
            )
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Dispense action timed out")
                raw = ws.recv(timeout=remaining)
                try:
                    payload = json.loads(raw)
                except (TypeError, json.JSONDecodeError) as err:
                    raise DispenseError("Hero WebSocket returned malformed data") from err
                if not isinstance(payload, dict):
                    raise DispenseError("Hero WebSocket returned malformed data")
                kind = payload.get("type")
                body = payload.get("payload", {})
                if not isinstance(body, dict):
                    raise DispenseError("Hero WebSocket returned malformed data")

                if kind == "request_ping":
                    ws.send(json.dumps({"type": "response_ping"}))
                elif kind == "dispense_frontend_message":
                    if body.get("message"):
                        messages.append(str(body["message"]))
                elif kind == "response_authorization":
                    if phase != DispensePhase.AUTHORIZING:
                        raise DispenseError(
                            f"Unexpected authorization response in phase {phase.value}"
                        )
                    if body.get("status") != "success":
                        raise DispenseError("Hero WebSocket authorization failed")
                    phase = DispensePhase.PREFLIGHT_SENT
                    ws.send(
                        json.dumps(
                            {
                                "type": "dispense_frontend_preflight_check",
                                "payload": {
                                    "type": "scheduled_dose",
                                    "account_id": account_id,
                                    "scheduled_datetime": scheduled_datetime,
                                },
                            }
                        )
                    )
                elif kind == "dispense_frontend_preflight_status":
                    if phase != DispensePhase.PREFLIGHT_SENT:
                        raise DispenseError(f"Unexpected preflight status in phase {phase.value}")
                    if (
                        ("account_id" in body and not isinstance(body["account_id"], str))
                        or (
                            "scheduled_datetime" in body
                            and not isinstance(body["scheduled_datetime"], str)
                        )
                        or body.get("error")
                    ):
                        raise DispenseError("Hero preflight check returned ambiguous data")
                    if (
                        body.get("account_id")
                        and account_id
                        and str(body.get("account_id")) != str(account_id)
                    ):
                        raise DispenseError("Preflight check account ID mismatch")
                    if body.get("scheduled_datetime") and str(
                        body.get("scheduled_datetime")
                    ) != str(scheduled_datetime):
                        raise DispenseError("Preflight check scheduled datetime mismatch")
                    if (
                        ("status" in body and not isinstance(body["status"], bool))
                        or ("can_dispense" in body and not isinstance(body["can_dispense"], bool))
                        or body.get("status") is False
                        or body.get("can_dispense") is False
                        or (body.get("status") is not True and body.get("can_dispense") is not True)
                    ):
                        raise DispenseError("Hero preflight check rejected dispensing")
                    if dry_run:
                        return {
                            "success": True,
                            "status": "preflight_ok",
                            "dry_run": True,
                            "scheduled_datetime": scheduled_datetime,
                            "messages": messages,
                            "preflight": {
                                k: body.get(k) for k in ("status", "can_dispense", "error")
                            },
                        }
                    if on_start_sent:
                        on_start_sent()
                    start_sent = True
                    phase = DispensePhase.START_SENT
                    deadline = time.monotonic() + completion_timeout_seconds
                    ws.send(
                        json.dumps(
                            {
                                "type": "dispense_frontend_start",
                                "payload": {
                                    "dispense_type": "scheduled_dose",
                                    "account_id": account_id,
                                    "scheduled_datetime": scheduled_datetime,
                                },
                            }
                        )
                    )
                elif kind == "dispense_frontend_started":
                    if phase != DispensePhase.START_SENT:
                        raise DispenseError(
                            f"Unexpected dispense started event in phase {phase.value}"
                        )
                    if "account_id" in body and not isinstance(body["account_id"], str):
                        raise DispenseError("Dispense started account ID is invalid")
                    if (
                        body.get("account_id")
                        and account_id
                        and str(body.get("account_id")) != str(account_id)
                    ):
                        raise DispenseError("Dispense started account ID mismatch")
                    deadline = time.monotonic() + completion_timeout_seconds
                elif kind == "dispense_frontend_completed":
                    if phase != DispensePhase.START_SENT:
                        raise DispenseError(
                            f"Unexpected dispense completion in phase {phase.value}"
                        )
                    if (
                        ("account_id" in body and not isinstance(body["account_id"], str))
                        or (
                            "scheduled_datetime" in body
                            and not isinstance(body["scheduled_datetime"], str)
                        )
                        or body.get("error")
                    ):
                        raise DispenseError("Hero completion returned ambiguous data")
                    if (
                        body.get("account_id")
                        and account_id
                        and str(body.get("account_id")) != str(account_id)
                    ):
                        raise DispenseError("Dispense completed account ID mismatch")
                    if body.get("scheduled_datetime") and str(
                        body.get("scheduled_datetime")
                    ) != str(scheduled_datetime):
                        raise DispenseError("Dispense completed scheduled datetime mismatch")
                    if body.get("status") is not True:
                        raise DispenseError("Hero reported dispense failure")
                    return {
                        "success": True,
                        "status": "completed",
                        "dry_run": False,
                        "scheduled_datetime": scheduled_datetime,
                        "messages": messages,
                    }
    except DispenseOutcomeUnknown:
        raise
    except DispenseError as err:
        if start_sent:
            raise DispenseOutcomeUnknown(
                "Hero returned an invalid result after dispense started"
            ) from err
        raise
    except TimeoutError as err:
        if start_sent:
            raise DispenseOutcomeUnknown("Dispense action timed out after start") from err
        raise DispenseError("Dispense action timed out") from err
    except Exception:
        if start_sent:
            raise DispenseOutcomeUnknown("Hero WebSocket failed after dispense started") from None
        raise DispenseError("Hero WebSocket connection failed") from None


def check_eligibility(
    home: dict[str, Any] | None,
    *,
    journal: dict[str, Any] | None = None,
    now: Any = None,
) -> DispenseEligibility:
    from datetime import datetime, timezone

    return evaluate_dispense_eligibility(
        home,
        now or datetime.now(timezone.utc),
        journal=journal,
    )
