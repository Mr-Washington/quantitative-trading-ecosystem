"""Simulated event queue and the run's event log.

The queue is ordered by simulated timestamp, then enqueue order for scripted
commands. Same-timestamp participant wakes are not tied by enqueue order: the
cohort is sorted by participant id and shuffled with ``random.Random(seed)``.
That permute stream is shared across cohorts in one run. Each participant also
has a sub-stream ``random.Random(f"{seed}|{participant_id}")`` that the permute
stream does not draw from.

Event-log sequence numbers are assigned when a wake or exchange event is
recorded, so the log stays in causal order. The heap's enqueue index only
breaks ties among scripted commands; it is not the event sequence.
"""

from __future__ import annotations

import heapq
import random
from dataclasses import dataclass
from typing import Any

from market.gateway import OrderRequest
from market.models import (
    EventId,
    EventType,
    MarketEvent,
    OrderId,
    ParticipantId,
)


class SchedulerError(Exception):
    """A wake or scripted command violated the simulated clock."""


def participant_substream(seed: int, participant_id: str) -> random.Random:
    """RNG for one participant, derived from the run seed and that id."""
    return random.Random(f"{seed}|{participant_id}")


@dataclass(frozen=True)
class ScriptedSubmit:
    request: OrderRequest


@dataclass(frozen=True)
class ScriptedCancel:
    participant_id: ParticipantId
    order_id: OrderId
    simulated_timestamp: int


@dataclass(frozen=True)
class ScriptedLuld:
    simulated_timestamp: int


@dataclass(frozen=True)
class HistoryWake:
    sequence: int
    simulated_timestamp: int
    participant_id: ParticipantId


@dataclass(frozen=True)
class HistoryEvent:
    event_id: str
    sequence: int
    event_type: EventType
    simulated_timestamp: int
    payload: tuple[tuple[str, int | str | bool | None], ...]


@dataclass(frozen=True)
class _LogEntry:
    wake: HistoryWake | None
    event: MarketEvent | None


class EventLog:
    """Minimal in-memory log. One counter for wakes and exchange events.

    ``SubmitOrder`` records the command delivered to the gateway. Gateway
    results (``OrderAccepted``, ``OrderRejected``, ``TradeExecuted``,
    ``CancelOrder``) append after that command. A wake is coordination on the
    simulated clock, not an exchange book event.
    """

    def __init__(self) -> None:
        self._next_sequence = 1
        self._entries: list[_LogEntry] = []

    def record_wake(
        self, participant_id: ParticipantId, simulated_timestamp: int
    ) -> HistoryWake:
        sequence = self._allocate()
        wake = HistoryWake(
            sequence=sequence,
            simulated_timestamp=simulated_timestamp,
            participant_id=participant_id,
        )
        self._entries.append(_LogEntry(wake=wake, event=None))
        return wake

    def record_exchange(
        self,
        event_type: EventType,
        simulated_timestamp: int,
        payload: dict[str, Any],
    ) -> MarketEvent:
        sequence = self._allocate()
        event = MarketEvent(
            event_id=EventId(f"{simulated_timestamp}|{sequence}"),
            event_type=event_type,
            simulated_timestamp=simulated_timestamp,
            sequence=sequence,
            payload=dict(payload),
        )
        self._entries.append(_LogEntry(wake=None, event=event))
        return event

    def history(self) -> tuple[HistoryWake | HistoryEvent, ...]:
        rows: list[HistoryWake | HistoryEvent] = []
        for entry in self._entries:
            if entry.wake is not None:
                rows.append(entry.wake)
                continue
            if entry.event is None:
                raise SchedulerError("log entry has neither a wake nor an event")
            event = entry.event
            rows.append(
                HistoryEvent(
                    event_id=str(event.event_id),
                    sequence=event.sequence,
                    event_type=event.event_type,
                    simulated_timestamp=event.simulated_timestamp,
                    payload=_freeze_payload(event.payload),
                )
            )
        return tuple(rows)

    def _allocate(self) -> int:
        sequence = self._next_sequence
        self._next_sequence += 1
        return sequence


class Scheduler:
    """Priority queue of scripted commands and pending participant wakes."""

    def __init__(self, *, seed: int, session_length_ms: int) -> None:
        if type(seed) is not int:
            raise SchedulerError("seed must be an integer")
        if type(session_length_ms) is not int or session_length_ms <= 0:
            raise SchedulerError("session length must be a positive integer")
        self.seed = seed
        self.session_length_ms = session_length_ms
        self._permute_rng = random.Random(seed)
        self._rngs: dict[ParticipantId, random.Random] = {}
        self._wakes: dict[int, list[ParticipantId]] = {}
        self._heap: list[
            tuple[int, int, ScriptedSubmit | ScriptedCancel | ScriptedLuld]
        ] = []
        self._enqueue_index = 0

    def register(self, participant_id: ParticipantId) -> random.Random:
        if not isinstance(participant_id, str) or participant_id == "":
            raise SchedulerError("participant id is required")
        if participant_id in self._rngs:
            raise SchedulerError(f"duplicate participant {participant_id}")
        rng = participant_substream(self.seed, participant_id)
        self._rngs[participant_id] = rng
        return rng

    def participant_rng(self, participant_id: ParticipantId) -> random.Random:
        try:
            return self._rngs[participant_id]
        except KeyError as exc:
            raise SchedulerError(f"unknown participant {participant_id}") from exc

    def schedule_wake(
        self,
        participant_id: ParticipantId,
        timestamp: int,
        *,
        now: int | None,
    ) -> None:
        """Queue a wake. ``now`` is the caller's simulated time, or None before the run."""
        if participant_id not in self._rngs:
            raise SchedulerError(f"unknown participant {participant_id}")
        self._require_schedulable(
            timestamp,
            now=now,
            too_soon="same-timestamp re-wake is not allowed; next wake must be strictly later",
        )
        bucket = self._wakes.setdefault(timestamp, [])
        if participant_id in bucket:
            raise SchedulerError("participant already has a wake at that timestamp")
        bucket.append(participant_id)

    def enqueue(
        self,
        command: ScriptedSubmit | ScriptedCancel | ScriptedLuld,
        timestamp: int,
        *,
        now: int | None,
    ) -> None:
        self._require_schedulable(
            timestamp,
            now=now,
            too_soon="scheduled time must be strictly later than the current simulated time",
        )
        heapq.heappush(self._heap, (timestamp, self._enqueue_index, command))
        self._enqueue_index += 1

    def next_timestamp(self) -> int | None:
        wake_time = min(self._wakes) if self._wakes else None
        command_time = self._heap[0][0] if self._heap else None
        times = [stamp for stamp in (wake_time, command_time) if stamp is not None]
        if not times:
            return None
        return min(times)

    def pop_scripted(
        self, timestamp: int
    ) -> list[ScriptedSubmit | ScriptedCancel | ScriptedLuld]:
        """Scripted commands at ``timestamp``, in enqueue order."""
        if self._heap and self._heap[0][0] < timestamp:
            raise SchedulerError("scripted command left behind at an earlier timestamp")
        commands: list[ScriptedSubmit | ScriptedCancel | ScriptedLuld] = []
        while self._heap and self._heap[0][0] == timestamp:
            _, _, command = heapq.heappop(self._heap)
            commands.append(command)
        return commands

    def take_wake_cohort(self, timestamp: int) -> list[ParticipantId]:
        """Seeded permute of participants due at ``timestamp``.

        The cohort is sorted by participant id first, so registration order
        does not change the shuffle input. ``random.Random.shuffle`` then
        draws from the run's permute stream.
        """
        cohort = self._wakes.pop(timestamp, None)
        if not cohort:
            return []
        ordered = sorted(cohort, key=str)
        self._permute_rng.shuffle(ordered)
        return ordered

    def pending_wakes(self) -> dict[int, tuple[ParticipantId, ...]]:
        return {stamp: tuple(ids) for stamp, ids in self._wakes.items()}

    def _require_schedulable(
        self, timestamp: int, *, now: int | None, too_soon: str
    ) -> None:
        if type(timestamp) is not int:
            raise SchedulerError("timestamp must be an integer number of milliseconds")
        if timestamp < 0:
            raise SchedulerError("timestamp cannot be negative")
        if timestamp >= self.session_length_ms:
            raise SchedulerError("timestamp is at or beyond the session length")
        if now is not None and timestamp <= now:
            raise SchedulerError(too_soon)


def _freeze_payload(
    payload: dict[str, Any],
) -> tuple[tuple[str, int | str | bool | None], ...]:
    frozen: list[tuple[str, int | str | bool | None]] = []
    for key in sorted(payload):
        value = payload[key]
        if value is not None and type(value) not in (int, str, bool):
            raise SchedulerError(f"event payload value for {key} is not a stable scalar")
        frozen.append((key, value))
    return tuple(frozen)
