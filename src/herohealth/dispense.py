"""Sync and async WebSocket dispensing using the shared Hero state machine."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiohttp
from websockets.sync.client import connect as ws_connect

from filelock import FileLock, Timeout as FileLockTimeout

from ._storage import write_private_text
from .eligibility import DispenseEligibility, evaluate_dispense_eligibility
from .exceptions import (
    AsNeededDispenseDenied,
    DispenseError,
    DispenseJournalError,
    DispenseOutcomeUnknown,
    HeroConnectionError,
)
from .protocol import DispensePhase, DispenseStateMachine

_LOGGER = logging.getLogger(__name__)
_lock = threading.Lock()


@dataclass
class DispenseJournal:
    """Private JSON file journal for scheduled-dose idempotency.

    Fails closed with :class:`DispenseJournalError` if persisted storage is
    corrupted or unreadable.
    """

    path: Path
    lock_timeout: float = 10.0

    def _lock(self) -> FileLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return FileLock(str(self.path.parent / f"{self.path.name}.lock"), timeout=self.lock_timeout)

    def load(self) -> dict[str, Any]:
        try:
            exists = self.path.exists()
        except OSError as err:
            raise DispenseJournalError("Unable to read dispense journal") from err
        if not exists:
            return {}
        try:
            with self._lock():
                if not self.path.exists():
                    return {}
                raw = self.path.read_text(encoding="utf-8")
        except FileLockTimeout as err:
            raise DispenseJournalError("Dispense journal lock timed out") from err
        except OSError as err:
            raise DispenseJournalError("Unable to read dispense journal") from err
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as err:
            raise DispenseJournalError("Dispense journal file is corrupted") from err
        if not isinstance(data, dict):
            raise DispenseJournalError("Dispense journal must be a JSON object")
        return data

    def save(self, data: dict[str, Any]) -> None:
        try:
            payload = json.dumps(data, indent=2, default=str)
        except (TypeError, ValueError) as err:
            raise DispenseJournalError("Unable to serialize dispense journal") from err
        try:
            with self._lock():
                write_private_text(self.path, payload)
        except FileLockTimeout as err:
            raise DispenseJournalError("Dispense journal lock timed out") from err
        except OSError as err:
            raise DispenseJournalError("Unable to persist dispense journal") from err

    def mark(self, scheduled_datetime: str, status: str, **extra: Any) -> None:
        with self._lock():
            if self.path.exists():
                try:
                    raw = self.path.read_text(encoding="utf-8")
                    data = json.loads(raw)
                except (OSError, json.JSONDecodeError) as err:
                    raise DispenseJournalError("Unable to read dispense journal") from err
                if not isinstance(data, dict):
                    raise DispenseJournalError("Dispense journal must be a JSON object")
            else:
                data = {}
            data[scheduled_datetime] = {"status": status, "updated_at": time.time(), **extra}
            try:
                write_private_text(self.path, json.dumps(data, indent=2, default=str))
            except OSError as err:
                raise DispenseJournalError("Unable to persist dispense journal") from err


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
    """Run the Hero scheduled-dose WebSocket state machine synchronously.

    When ``dry_run`` is True, stop after a successful preflight (no start).
    """
    machine = DispenseStateMachine(
        mode="scheduled_dose",
        access_token=access_token,
        account_id=account_id,
        scheduled_datetime=scheduled_datetime,
        dry_run=dry_run,
    )
    with _lock:
        return _run_sync_dispense(
            machine,
            ws_url=ws_url,
            headers=headers,
            timeout_seconds=timeout_seconds,
            completion_timeout_seconds=completion_timeout_seconds,
            on_start_sent=on_start_sent,
        )


def dispense_as_needed_dose(
    *,
    ws_url: str,
    headers: dict[str, str],
    access_token: str,
    account_id: str | None,
    hero_pill_id: str | int,
    qty: int,
    passcode: str | None = None,
    timeout_seconds: float = 30,
    completion_timeout_seconds: float = 120,
    dry_run: bool = True,
    on_start_sent: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Run the Hero as-needed (PRN) WebSocket state machine synchronously."""
    machine = DispenseStateMachine(
        mode="unscheduled_dose",
        access_token=access_token,
        account_id=account_id,
        hero_pill_id=hero_pill_id,
        qty=qty,
        passcode=passcode,
        dry_run=dry_run,
    )
    with _lock:
        return _run_sync_dispense(
            machine,
            ws_url=ws_url,
            headers=headers,
            timeout_seconds=timeout_seconds,
            completion_timeout_seconds=completion_timeout_seconds,
            on_start_sent=on_start_sent,
        )


def _run_sync_dispense(
    machine: DispenseStateMachine,
    *,
    ws_url: str,
    headers: dict[str, str],
    timeout_seconds: float,
    completion_timeout_seconds: float,
    on_start_sent: Callable[[], None] | None,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    try:
        with ws_connect(ws_url, additional_headers=headers, open_timeout=timeout_seconds) as ws:
            ws.send(json.dumps(machine.initial_frame()))
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Dispense action timed out")
                raw = ws.recv(timeout=remaining)
                outcome = machine.handle_frame(raw)
                if outcome.invoke_on_start_sent:
                    if on_start_sent:
                        try:
                            on_start_sent()
                        except DispenseJournalError:
                            raise
                        except Exception as err:
                            raise DispenseJournalError(
                                "Could not persist dispense start state"
                            ) from err
                    machine.start_sent = True
                    deadline = time.monotonic() + completion_timeout_seconds
                elif outcome.extend_completion_timeout:
                    deadline = time.monotonic() + completion_timeout_seconds
                for frame in outcome.outbound:
                    ws.send(json.dumps(frame))
                if outcome.result is not None:
                    return outcome.result
    except DispenseOutcomeUnknown:
        raise
    except DispenseJournalError:
        raise
    except DispenseError as err:
        if machine.start_sent:
            raise DispenseOutcomeUnknown(
                "Hero returned an invalid result after dispense started"
            ) from err
        raise
    except TimeoutError as err:
        if machine.start_sent:
            raise DispenseOutcomeUnknown("Dispense action timed out after start") from err
        raise DispenseError("Dispense action timed out") from err
    except Exception:
        if machine.start_sent:
            raise DispenseOutcomeUnknown("Hero WebSocket failed after dispense started") from None
        raise DispenseError("Hero WebSocket connection failed") from None


async def async_dispense_scheduled_dose(
    *,
    session: aiohttp.ClientSession,
    ws_url: str,
    headers: dict[str, str],
    access_token: str,
    account_id: str | None,
    scheduled_datetime: str,
    timeout_seconds: float = 30,
    completion_timeout_seconds: float = 120,
    dry_run: bool = True,
    on_start_sent: Callable[[], Awaitable[None] | None] | None = None,
) -> dict[str, Any]:
    """Run the Hero scheduled-dose WebSocket state machine asynchronously."""
    machine = DispenseStateMachine(
        mode="scheduled_dose",
        access_token=access_token,
        account_id=account_id,
        scheduled_datetime=scheduled_datetime,
        dry_run=dry_run,
    )
    return await _run_async_dispense(
        machine,
        session=session,
        ws_url=ws_url,
        headers=headers,
        timeout_seconds=timeout_seconds,
        completion_timeout_seconds=completion_timeout_seconds,
        on_start_sent=on_start_sent,
    )


async def async_dispense_as_needed_dose(
    *,
    session: aiohttp.ClientSession,
    ws_url: str,
    headers: dict[str, str],
    access_token: str,
    account_id: str | None,
    hero_pill_id: str | int,
    qty: int,
    passcode: str | None = None,
    timeout_seconds: float = 30,
    completion_timeout_seconds: float = 120,
    dry_run: bool = True,
    on_start_sent: Callable[[], Awaitable[None] | None] | None = None,
) -> dict[str, Any]:
    """Run the Hero as-needed (PRN) WebSocket state machine asynchronously."""
    machine = DispenseStateMachine(
        mode="unscheduled_dose",
        access_token=access_token,
        account_id=account_id,
        hero_pill_id=hero_pill_id,
        qty=qty,
        passcode=passcode,
        dry_run=dry_run,
    )
    return await _run_async_dispense(
        machine,
        session=session,
        ws_url=ws_url,
        headers=headers,
        timeout_seconds=timeout_seconds,
        completion_timeout_seconds=completion_timeout_seconds,
        on_start_sent=on_start_sent,
    )


async def _run_async_dispense(
    machine: DispenseStateMachine,
    *,
    session: aiohttp.ClientSession,
    ws_url: str,
    headers: dict[str, str],
    timeout_seconds: float,
    completion_timeout_seconds: float,
    on_start_sent: Callable[[], Awaitable[None] | None] | None,
) -> dict[str, Any]:
    try:
        async with asyncio.timeout(timeout_seconds) as timeout_scope:
            async with session.ws_connect(
                ws_url,
                headers=headers,
                timeout=aiohttp.ClientWSTimeout(ws_close=timeout_seconds),
            ) as ws:
                await ws.send_json(machine.initial_frame())
                async for message in ws:
                    if message.type != aiohttp.WSMsgType.TEXT:
                        raise DispenseError("Hero WebSocket closed before dispense completed")
                    kind, body = machine.parse_frame(message.data)
                    status_value = body.get("status")
                    _LOGGER.debug(
                        "Hero dispense WebSocket event type=%r phase=%s "
                        "has_status=%s status_success=%s has_can_dispense=%s "
                        "can_dispense_is_true=%s has_nonempty_error=%s",
                        kind,
                        machine.phase.value,
                        "status" in body,
                        status_value is True or status_value == "success",
                        "can_dispense" in body,
                        body.get("can_dispense") is True,
                        bool(body.get("error")),
                    )
                    outcome = machine.handle_frame(message.data)
                    if outcome.invoke_on_start_sent:
                        if on_start_sent:
                            try:
                                maybe_coro = on_start_sent()
                                if inspect.isawaitable(maybe_coro):
                                    await maybe_coro
                            except asyncio.CancelledError:
                                raise
                            except DispenseJournalError:
                                raise
                            except Exception as err:
                                raise DispenseJournalError(
                                    "Could not persist dispense start state"
                                ) from err
                        machine.start_sent = True
                        timeout_scope.reschedule(
                            asyncio.get_running_loop().time() + completion_timeout_seconds
                        )
                    if outcome.extend_completion_timeout:
                        timeout_scope.reschedule(
                            asyncio.get_running_loop().time() + completion_timeout_seconds
                        )
                        _LOGGER.debug(
                            "Hero dispense started; extended completion timeout to %.1f seconds",
                            completion_timeout_seconds,
                        )
                    for frame in outcome.outbound:
                        await ws.send_json(frame)
                    if outcome.result is not None:
                        return outcome.result
            if machine.start_sent:
                raise DispenseOutcomeUnknown("Hero WebSocket closed after dispense started")
            raise DispenseError("Hero WebSocket closed before dispense completed")
    except DispenseOutcomeUnknown:
        raise
    except DispenseJournalError:
        raise
    except DispenseError as err:
        if machine.start_sent:
            raise DispenseOutcomeUnknown(
                "Hero returned an invalid result after dispense started"
            ) from err
        raise
    except TimeoutError as err:
        error = "Dispense action timed out"
        if machine.start_sent:
            raise DispenseOutcomeUnknown(error) from err
        raise DispenseError(error) from err
    except aiohttp.ClientError as err:
        if machine.start_sent:
            raise DispenseOutcomeUnknown("Hero connection closed after dispense started") from err
        raise HeroConnectionError("Unable to connect to Hero dispenser") from err


def check_eligibility(
    home: dict[str, Any] | None,
    *,
    journal: dict[str, Any] | None = None,
    now: Any = None,
    as_needed_dispense_pending: bool = False,
) -> DispenseEligibility:
    """Evaluate scheduled-dose eligibility at ``now`` (defaulting to current UTC time)."""
    from datetime import datetime, timezone

    return evaluate_dispense_eligibility(
        home,
        now or datetime.now(timezone.utc),
        journal=journal,
        as_needed_dispense_pending=as_needed_dispense_pending,
    )


__all__ = [
    "AsNeededDispenseDenied",
    "DispenseError",
    "DispenseJournal",
    "DispenseJournalError",
    "DispenseOutcomeUnknown",
    "DispensePhase",
    "async_dispense_as_needed_dose",
    "async_dispense_scheduled_dose",
    "check_eligibility",
    "dispense_as_needed_dose",
    "dispense_scheduled_dose",
]
