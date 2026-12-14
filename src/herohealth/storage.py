"""Persistence interface contracts and built-in session/journal stores."""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from filelock import FileLock, Timeout as FileLockTimeout

from ._storage import write_private_text
from .exceptions import DispenseJournalError


@runtime_checkable
class SyncSessionStore(Protocol):
    """Protocol for synchronous session/journal persistence backends."""

    def load(self) -> dict[str, Any] | None:
        """Load the persisted state dictionary, or ``None`` if absent."""
        ...

    def save(self, data: dict[str, Any]) -> None:
        """Atomically persist the state dictionary."""
        ...


@runtime_checkable
class AsyncSessionStore(Protocol):
    """Protocol for asynchronous session/journal persistence backends."""

    async def load(self) -> dict[str, Any] | None:
        """Load the persisted state dictionary, or ``None`` if absent."""
        ...

    async def save(self, data: dict[str, Any]) -> None:
        """Atomically persist the state dictionary."""
        ...


class InMemorySessionStore:
    """Thread-unsafe in-memory :class:`SyncSessionStore` for ephemeral clients and tests."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self._data: dict[str, Any] | None = copy.deepcopy(initial) if initial is not None else None

    def load(self) -> dict[str, Any] | None:
        return copy.deepcopy(self._data)

    def save(self, data: dict[str, Any]) -> None:
        if not isinstance(data, dict):
            raise DispenseJournalError("Session state must be a JSON object")
        self._data = copy.deepcopy(data)


class AsyncInMemorySessionStore:
    """In-memory :class:`AsyncSessionStore` for ephemeral async clients and tests."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self._data: dict[str, Any] | None = copy.deepcopy(initial) if initial is not None else None

    async def load(self) -> dict[str, Any] | None:
        return copy.deepcopy(self._data)

    async def save(self, data: dict[str, Any]) -> None:
        if not isinstance(data, dict):
            raise DispenseJournalError("Session state must be a JSON object")
        self._data = copy.deepcopy(data)


class FileSessionStore:
    """Private, atomic, file-locked JSON :class:`SyncSessionStore`.

    Corrupted or unreadable storage raises :class:`DispenseJournalError` rather
    than silently treating an unreadable safety-critical store as empty.
    """

    def __init__(self, path: Path, *, lock_timeout: float = 10.0) -> None:
        self.path = path
        self.lock_timeout = lock_timeout

    def _lock(self) -> FileLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return FileLock(str(self.path.parent / f"{self.path.name}.lock"), timeout=self.lock_timeout)

    def load(self) -> dict[str, Any] | None:
        try:
            exists = self.path.exists()
        except OSError as err:
            raise DispenseJournalError("Unable to read persisted session state") from err
        if not exists:
            return None
        try:
            with self._lock():
                if not self.path.exists():
                    return None
                raw = self.path.read_text(encoding="utf-8")
        except FileLockTimeout as err:
            raise DispenseJournalError("Session storage lock timed out") from err
        except OSError as err:
            raise DispenseJournalError("Unable to read persisted session state") from err
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as err:
            raise DispenseJournalError("Persisted session storage is corrupted") from err
        if not isinstance(parsed, dict):
            raise DispenseJournalError("Persisted session storage must be a JSON object")
        return parsed

    def save(self, data: dict[str, Any]) -> None:
        if not isinstance(data, dict):
            raise DispenseJournalError("Session state must be a JSON object")
        try:
            payload = json.dumps(data, indent=2, default=str)
        except (TypeError, ValueError) as err:
            raise DispenseJournalError("Unable to serialize session state") from err
        try:
            with self._lock():
                write_private_text(self.path, payload)
        except FileLockTimeout as err:
            raise DispenseJournalError("Session storage lock timed out") from err
        except OSError as err:
            raise DispenseJournalError("Unable to write persisted session state") from err


class AsyncFileSessionStore:
    """Non-blocking asyncio wrapper over :class:`FileSessionStore`."""

    def __init__(self, path: Path, *, lock_timeout: float = 10.0) -> None:
        self._sync = FileSessionStore(path, lock_timeout=lock_timeout)
        self._lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        return self._sync.path

    async def load(self) -> dict[str, Any] | None:
        async with self._lock:
            return await asyncio.to_thread(self._sync.load)

    async def save(self, data: dict[str, Any]) -> None:
        async with self._lock:
            await asyncio.to_thread(self._sync.save, data)
