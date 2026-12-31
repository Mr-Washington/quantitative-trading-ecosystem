"""Starts and controls a simulation.

The runner owns the discrete-event clock. It never reads wall-clock time.
At each timestamp it applies scripted commands in enqueue order, then wakes
the permuted participant cohort one agent at a time. Orders and cancels from
a wake go through the gateway before the next agent at that timestamp is woken.
The run ends when the next timestamp would reach the configured session length.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from market.accounts import AccountLedger
from market.config import (
    ExchangeSettings,
    ScenarioConfig,
    default_participant_settings,
    load_exchange_settings,
    load_scenario,
)
from market.gateway import (
    CancelResult,
    Gateway,
    ModifyResult,
    OrderRequest,
    ReduceResult,
    SubmitResult,
)
from market.market_data import MarketDataFeed, MarketDataMessage
from market.matching_engine import MatchingEngine
from market.metrics import RunMetrics, compute_metrics
from market.models import (
    EventType,
    OrderId,
    OrderStatus,
    OrderType,
    ParticipantId,
    Side,
)
from market.observation import (
    LULD_FIELD_NAMES,
    OwnOrderView,
    ParticipantBookView,
    PrivateState,
)
from market.order_book import OrderBook
from market.scheduler import (
    EventLog,
    HistoryEvent,
    HistoryWake,
    Scheduler,
    SchedulerError,
    ScriptedCancel,
    ScriptedLuld,
    ScriptedSubmit,
)


class RunnerError(Exception):
    """The simulation controller rejected a run setup or clock step."""


class WakeContext:
    """What a participant can see and do while woken. It does not advance the clock.

    Observation uses this participant's feed-rebuilt book view and private state.
    The live exchange book is not on this surface.
    """

    def __init__(
        self,
        runner: SimulationRunner,
        participant_id: ParticipantId,
        simulated_timestamp: int,
        rng: random.Random,
        book_view: ParticipantBookView,
    ) -> None:
        self.simulated_timestamp = simulated_timestamp
        self.participant_id = participant_id
        self.rng = rng
        self.book_view = book_view
        self._submit = runner._deliver_submit
        self._cancel = runner._deliver_cancel
        self._decrease = runner._deliver_decrease
        self._increase = runner._deliver_increase
        self._schedule = runner.scheduler.schedule_wake
        self._private_state = runner._private_state
        self._fundamental_value = runner._participant_fundamental_value
        self._session_length_ms = runner.scenario.session_length_ms

    @property
    def best_bid(self) -> int | None:
        return self.book_view.best_bid

    @property
    def best_ask(self) -> int | None:
        return self.book_view.best_ask

    @property
    def fundamental_value(self) -> int:
        return self._fundamental_value(self.participant_id)

    @property
    def session_length_ms(self) -> int:
        return self._session_length_ms

    @property
    def private_state(self) -> PrivateState:
        return self._private_state(self.participant_id)

    @property
    def known_luld_fields(self) -> tuple[str, ...]:
        return LULD_FIELD_NAMES

    @property
    def luld_messages(self) -> tuple:
        return self.book_view.luld_messages

    @property
    def last_luld_message(self):
        return self.book_view.last_luld_message

    def depth_at(self, side: Side, price: int) -> int:
        return self.book_view.depth_at(side, price)

    def open_order_ids(self) -> list[OrderId]:
        return list(self.private_state.open_order_ids)

    def available_shares(self) -> int:
        return self.private_state.available_shares

    def submit(
        self,
        *,
        side: Side,
        order_type: OrderType,
        quantity: int,
        price: int = 0,
    ) -> SubmitResult:
        request = OrderRequest(
            participant_id=self.participant_id,
            side=side,
            order_type=order_type,
            quantity=quantity,
            price=price,
            simulated_timestamp=self.simulated_timestamp,
        )
        return self._submit(request)

    def cancel(self, order_id: OrderId) -> CancelResult:
        return self._cancel(
            self.participant_id, order_id, self.simulated_timestamp
        )

    def decrease_quantity(self, order_id: OrderId, new_remaining: int) -> ReduceResult:
        return self._decrease(
            self.participant_id,
            order_id,
            new_remaining,
            self.simulated_timestamp,
        )

    def increase_quantity(self, order_id: OrderId, new_remaining: int) -> ModifyResult:
        return self._increase(
            self.participant_id,
            order_id,
            new_remaining,
            self.simulated_timestamp,
        )

    def schedule_wake(self, timestamp: int) -> None:
        self._schedule(
            self.participant_id, timestamp, now=self.simulated_timestamp
        )


class Participant(Protocol):
    """Woken by the controller. Scripted traders in Milestone 7 implement this."""

    @property
    def participant_id(self) -> ParticipantId: ...

    def on_wake(self, context: WakeContext) -> None: ...


@dataclass(frozen=True)
class FinalState:
    simulated_time: int
    best_bid: int | None
    best_ask: int | None
    resting: tuple[tuple[str, str, int, int, str, str], ...]
    accounts: tuple[tuple[str, int, int, int, int, tuple[str, ...]], ...]
    last_trade_price: int | None
    luld_reference: float
    luld_lower: int
    luld_upper: int
    luld_limit_state: bool
    luld_paused: bool


@dataclass(frozen=True)
class RunResult:
    simulated_time: int
    history: tuple[HistoryWake | HistoryEvent, ...]
    final_state: FinalState
    market_data: tuple[MarketDataMessage, ...]
    metrics: RunMetrics


class SimulationRunner:
    """One reproducible run: scenario, seed, book, ledger, and event log."""

    def __init__(
        self,
        scenario: ScenarioConfig,
        settings: ExchangeSettings | None = None,
        *,
        config_dir: Path | None = None,
    ) -> None:
        if type(scenario.random_seed) is not int:
            raise RunnerError("random seed must be an integer")
        if type(scenario.starting_price) is not int or scenario.starting_price <= 0:
            raise RunnerError("starting price must be a positive integer")
        if type(scenario.session_length_ms) is not int or scenario.session_length_ms <= 0:
            raise RunnerError("session length must be a positive integer")
        if (
            type(scenario.snapshot_clock_cycles_release) is not int
            or scenario.snapshot_clock_cycles_release <= 0
        ):
            raise RunnerError("snapshot_clock_cycles_release must be a positive integer")

        self.scenario = scenario
        self.settings = (
            settings if settings is not None else load_exchange_settings(config_dir)
        )
        self.event_log = EventLog()
        self.scheduler = Scheduler(
            seed=scenario.random_seed,
            session_length_ms=scenario.session_length_ms,
        )
        self.book = OrderBook()
        self.ledger = AccountLedger.from_config(
            starting_price=scenario.starting_price,
            settings=self.settings,
        )
        self.gateway = Gateway(
            self.book,
            MatchingEngine(),
            self.ledger,
            tick_size=self.settings.instrument.tick_size,
            symbol=self.settings.instrument.symbol,
            event_log=self.event_log,
            luld=self.settings.instrument.luld,
            first_reference_price=scenario.luld_first_reference_price,
        )
        self.market_data = MarketDataFeed(
            self.book,
            snapshot_clock_cycles_release=scenario.snapshot_clock_cycles_release,
        )
        self.clock = 0
        self.fundamental_value = scenario.starting_price
        self._fund_rng = random.Random(f"{scenario.random_seed}|fundamental")
        self._participants: dict[ParticipantId, Participant] = {}
        self._views: dict[ParticipantId, ParticipantBookView] = {}
        self._delivered_messages = 0
        self._last_luld_notice: tuple[float, int, int, bool, bool] | None = None
        self._phase = "ready"
        self._scheduled_luld: set[int] = set()

    @classmethod
    def from_scenario(
        cls, path: Path, *, config_dir: Path | None = None
    ) -> SimulationRunner:
        return cls(load_scenario(path), config_dir=config_dir)

    def register(
        self,
        participant: Participant,
        *,
        position: int = 0,
        cash: int | None = None,
    ) -> None:
        if self._phase != "ready":
            raise RunnerError("participants can only be registered before the run")
        participant_id = participant.participant_id
        if participant_id in self._participants:
            raise RunnerError(f"duplicate participant {participant_id}")
        self.ledger.ensure_account(participant_id, cash=cash, position=position)
        self.scheduler.register(participant_id)
        self._participants[participant_id] = participant
        self._views[participant_id] = ParticipantBookView()

    def register_scripted_participants(self) -> None:
        """Register buyer, seller, and noise from scenario participant_settings."""
        from market.participants import build_scripted_participants

        settings = self.scenario.participant_settings or default_participant_settings()
        buyer, seller, noise = build_scripted_participants(settings)
        self.register(
            buyer,
            cash=settings.buyer.starting_cash,
            position=0,
        )
        self.register(
            seller,
            cash=settings.seller.starting_cash,
            position=settings.seller.starting_position,
        )
        self.register(
            noise,
            cash=settings.noise.starting_cash,
            position=settings.noise.starting_position,
        )
        self.schedule_wake(buyer.participant_id, 0)
        self.schedule_wake(seller.participant_id, 0)
        self.schedule_wake(noise.participant_id, 0)

    def register_configured_participants(self) -> None:
        """Register the multi-participant list. Each participant has an agent."""
        from market.agents import build_configured_participant

        if not self.scenario.participants:
            raise RunnerError("scenario has no multi-participant list")
        for spec in self.scenario.participants:
            participant = build_configured_participant(spec)
            self.register(
                participant,
                cash=spec.account.starting_cash,
                position=spec.account.starting_position,
            )
            self.schedule_wake(participant.participant_id, spec.first_wake_ms)

    def register_scenario_participants(self) -> None:
        """Register the configured list, or the scripted fallback when the list is absent."""
        if self.scenario.participants:
            self.register_configured_participants()
            return
        self.register_scripted_participants()

    def ensure_account(
        self,
        participant_id: ParticipantId,
        *,
        position: int = 0,
        cash: int | None = None,
    ) -> None:
        """Open a scripted account. The first call wins; the ledger ignores a second one."""
        if self._phase == "done":
            raise RunnerError("simulation run has ended")
        self.ledger.ensure_account(participant_id, cash=cash, position=position)

    def schedule_wake(self, participant_id: ParticipantId, timestamp: int) -> None:
        self.scheduler.schedule_wake(participant_id, timestamp, now=self._now())

    def enqueue_submit(self, request: OrderRequest) -> None:
        self.scheduler.enqueue(
            ScriptedSubmit(request), request.simulated_timestamp, now=self._now()
        )

    def enqueue_cancel(
        self,
        participant_id: ParticipantId,
        order_id: OrderId,
        *,
        simulated_timestamp: int,
    ) -> None:
        self.scheduler.enqueue(
            ScriptedCancel(participant_id, order_id, simulated_timestamp),
            simulated_timestamp,
            now=self._now(),
        )

    def _deliver_submit(self, request: OrderRequest) -> SubmitResult:
        """Record ``SubmitOrder``, then validate and apply it on the exchange path."""
        self.event_log.record_exchange(
            EventType.SUBMIT_ORDER,
            request.simulated_timestamp,
            {
                "participant_id": request.participant_id,
                "side": request.side.value,
                "order_type": request.order_type.value,
                "quantity": request.quantity,
                "price": request.price,
            },
        )
        result = self.gateway.submit(request)
        self.market_data.observe_submit(result)
        self._schedule_luld_deadline()
        self._publish_feed()
        return result

    def _deliver_cancel(
        self,
        participant_id: ParticipantId,
        order_id: OrderId,
        simulated_timestamp: int,
    ) -> CancelResult:
        result = self.gateway.cancel(
            participant_id, order_id, simulated_timestamp=simulated_timestamp
        )
        self.market_data.observe_cancel(result)
        self._schedule_luld_deadline()
        self._publish_feed()
        return result

    def run(self) -> RunResult:
        if self._phase != "ready":
            raise RunnerError("simulation can only be run once")
        self._phase = "running"
        self._schedule_luld_deadline()
        self.market_data.request_snapshot(0)
        self._publish_luld_if_changed()
        self._fanout_market_messages()
        session = self.scenario.session_length_ms
        previous = -1
        clock_cycle = 0
        while True:
            nxt = self.scheduler.next_timestamp()
            if nxt is None or nxt >= session:
                break
            if nxt <= previous:
                raise RunnerError("simulated clock did not advance")
            previous = nxt
            self.clock = nxt
            self._apply_luld_clock()
            self._maybe_drift_fundamental()
            for command in self.scheduler.pop_scripted(nxt):
                self._apply_command(command)
            for participant_id in self.scheduler.take_wake_cohort(nxt):
                self._publish_feed()
                self._wake(participant_id, nxt)
            clock_cycle += 1
            self.market_data.on_clock_cycle(clock_cycle, self.clock)
            self._fanout_market_messages()
        self.clock = session
        self._phase = "done"
        final = self.final_state()
        history = self.event_log.history()
        market_data = self.market_data.messages
        metrics = compute_metrics(
            history,
            market_data,
            best_bid=final.best_bid,
            best_ask=final.best_ask,
            accounts_reconcile=self.ledger.positions_and_cash_reconcile(),
        )
        return RunResult(
            simulated_time=self.clock,
            history=history,
            final_state=final,
            market_data=market_data,
            metrics=metrics,
        )

    def final_state(self) -> FinalState:
        resting: list[tuple[str, str, int, int, str, str]] = []
        for side in (Side.BUY, Side.SELL):
            for order in self.book.resting_orders(side):
                resting.append(
                    (
                        side.value,
                        str(order.order_id),
                        order.price,
                        order.remaining_quantity,
                        str(order.participant_id),
                        order.status.value,
                    )
                )
        accounts: list[tuple[str, int, int, int, int, tuple[str, ...]]] = []
        for participant_id in sorted(self.ledger.participant_ids(), key=str):
            account = self.ledger.get(participant_id)
            if account is None:
                continue
            open_ids = tuple(sorted(str(order_id) for order_id in account.open_orders))
            accounts.append(
                (
                    str(participant_id),
                    account.cash,
                    account.position,
                    account.reserved_buying_power,
                    account.reserved_shares,
                    open_ids,
                )
            )
        return FinalState(
            simulated_time=self.clock,
            best_bid=self.book.best_bid(),
            best_ask=self.book.best_ask(),
            resting=tuple(resting),
            accounts=tuple(accounts),
            last_trade_price=self.ledger.last_trade_price,
            luld_reference=self.gateway.luld.reference_price,
            luld_lower=self.gateway.luld.lower_band,
            luld_upper=self.gateway.luld.upper_band,
            luld_limit_state=self.gateway.luld.in_limit_state,
            luld_paused=self.gateway.luld.paused,
        )

    def _maybe_drift_fundamental(self) -> None:
        # Mild optional drift so scripted prices can move with a simulated fair value.
        if self._fund_rng.random() >= 0.05:
            return
        step = self._fund_rng.choice((-1, 1))
        nxt = self.fundamental_value + step
        if nxt > 0:
            self.fundamental_value = nxt

    def _apply_command(
        self, command: ScriptedSubmit | ScriptedCancel | ScriptedLuld
    ) -> None:
        if isinstance(command, ScriptedSubmit):
            self._deliver_submit(command.request)
            return
        if isinstance(command, ScriptedCancel):
            self._deliver_cancel(
                command.participant_id,
                command.order_id,
                command.simulated_timestamp,
            )
            return
        if isinstance(command, ScriptedLuld):
            self._apply_luld_clock()
            return
        raise RunnerError(f"unknown scripted command {command!r}")

    def _apply_luld_clock(self) -> None:
        changes = self.gateway.advance_time(self.clock)
        self.market_data.observe_book_changes(changes)
        self._schedule_luld_deadline()
        self._publish_feed()

    def _schedule_luld_deadline(self) -> None:
        deadline = self.gateway.luld.next_deadline()
        if deadline is None:
            return
        if deadline >= self.scenario.session_length_ms:
            return
        now = self._now()
        if now is not None and deadline <= now:
            return
        if deadline in self._scheduled_luld:
            return
        try:
            self.scheduler.enqueue(
                ScriptedLuld(deadline), deadline, now=now
            )
        except SchedulerError:
            return
        self._scheduled_luld.add(deadline)

    def _wake(self, participant_id: ParticipantId, timestamp: int) -> None:
        self.event_log.record_wake(participant_id, timestamp)
        participant = self._participants[participant_id]
        view = self._views.get(participant_id)
        if view is None:
            view = ParticipantBookView()
            self._views[participant_id] = view
            for message in self.market_data.messages:
                view.apply(message)
        context = WakeContext(
            self,
            participant_id,
            timestamp,
            self.scheduler.participant_rng(participant_id),
            view,
        )
        participant.on_wake(context)

    def _deliver_decrease(
        self,
        participant_id: ParticipantId,
        order_id: OrderId,
        new_remaining: int,
        simulated_timestamp: int,
    ) -> ReduceResult:
        resting = self.book.get(order_id)
        if (
            resting is not None
            and resting.participant_id == participant_id
            and new_remaining > resting.remaining_quantity
        ):
            increased = self._deliver_increase(
                participant_id, order_id, new_remaining, simulated_timestamp
            )
            return ReduceResult(
                accepted=increased.accepted,
                order=increased.order,
                reason=increased.reason,
                events=increased.events,
                book_changes=increased.book_changes,
            )
        result = self.gateway.reduce_quantity(
            participant_id,
            order_id,
            new_remaining,
            simulated_timestamp=simulated_timestamp,
        )
        if result.accepted:
            self.market_data.observe_reduce(result)
        self._schedule_luld_deadline()
        self._publish_feed()
        return result

    def _deliver_increase(
        self,
        participant_id: ParticipantId,
        order_id: OrderId,
        new_remaining: int,
        simulated_timestamp: int,
    ) -> ModifyResult:
        """Increase remaining quantity as cancel-and-new through the gateway."""
        resting = self.book.get(order_id)
        if (
            resting is None
            or resting.participant_id != participant_id
            or new_remaining <= resting.remaining_quantity
        ):
            modified = self.gateway.modify_quantity(
                participant_id,
                order_id,
                new_remaining,
                simulated_timestamp=simulated_timestamp,
            )
            if modified.accepted and modified.cancelled_order_id is None:
                self.market_data.observe_reduce(
                    ReduceResult(
                        accepted=modified.accepted,
                        order=modified.order,
                        reason=modified.reason,
                        events=modified.events,
                        book_changes=modified.book_changes,
                    )
                )
            self._schedule_luld_deadline()
            self._publish_feed()
            return modified

        price = (
            resting.limit_price if resting.limit_price is not None else resting.price
        )
        side = resting.side
        order_type = resting.order_type
        cancelled = self.gateway.cancel(
            participant_id, order_id, simulated_timestamp=simulated_timestamp
        )
        self.market_data.observe_cancel(cancelled)
        if not cancelled.accepted:
            self._schedule_luld_deadline()
            self._publish_feed()
            return ModifyResult(
                accepted=False,
                order=cancelled.order,
                cancelled_order_id=None,
                reason=cancelled.reason,
                events=cancelled.events,
                book_changes=cancelled.book_changes,
            )

        request = OrderRequest(
            participant_id=participant_id,
            side=side,
            order_type=order_type,
            quantity=new_remaining,
            price=price,
            simulated_timestamp=simulated_timestamp,
        )
        self.event_log.record_exchange(
            EventType.SUBMIT_ORDER,
            simulated_timestamp,
            {
                "participant_id": request.participant_id,
                "side": request.side.value,
                "order_type": request.order_type.value,
                "quantity": request.quantity,
                "price": request.price,
            },
        )
        submitted = self.gateway.submit(request)
        self.market_data.observe_submit(submitted)
        self._schedule_luld_deadline()
        self._publish_feed()
        return ModifyResult(
            accepted=submitted.accepted,
            order=submitted.order,
            cancelled_order_id=order_id,
            reason=submitted.reason,
            events=[*cancelled.events, *submitted.events],
            book_changes=(*cancelled.book_changes, *submitted.book_changes),
        )

    def _private_state(self, participant_id: ParticipantId) -> PrivateState:
        account = self.ledger.get(participant_id)
        if account is None:
            return PrivateState(
                participant_id=participant_id,
                cash=0,
                position=0,
                reserved_buying_power=0,
                reserved_shares=0,
                available_buying_power=0,
                available_shares=0,
                open_order_ids=(),
                open_orders=(),
                fundamental_value=self._participant_fundamental_value(participant_id),
            )
        view = self._views.get(participant_id)
        open_orders: list[OwnOrderView] = []
        for order_id, reserve in account.open_orders.items():
            status = OrderStatus.OPEN
            if view is not None:
                viewed = view.order_status(order_id)
                if viewed is not None:
                    status = OrderStatus(viewed)
            open_orders.append(
                OwnOrderView(
                    order_id=order_id,
                    side=reserve.side,
                    price=reserve.price,
                    remaining_quantity=reserve.remaining_quantity,
                    status=status,
                )
            )
        return PrivateState(
            participant_id=participant_id,
            cash=account.cash,
            position=account.position,
            reserved_buying_power=account.reserved_buying_power,
            reserved_shares=account.reserved_shares,
            available_buying_power=self.ledger.available_buying_power(participant_id),
            available_shares=self.ledger.available_shares(participant_id),
            open_order_ids=tuple(account.open_orders.keys()),
            open_orders=tuple(open_orders),
            fundamental_value=self._participant_fundamental_value(participant_id),
        )

    def _participant_fundamental_value(self, participant_id: ParticipantId) -> int:
        # The simulation currently keeps one fair value; a wake may know its own.
        del participant_id
        return self.fundamental_value

    def _publish_feed(self) -> None:
        self._publish_luld_if_changed()
        if self._phase == "running":
            self.market_data.flush_pending(self.clock)
        self._fanout_market_messages()

    def _publish_luld_if_changed(self) -> None:
        view = self.gateway.luld.view()
        fingerprint = (
            view.reference_price,
            view.lower_band,
            view.upper_band,
            view.limit_state,
            view.paused,
        )
        if fingerprint == self._last_luld_notice:
            return
        previous = self._last_luld_notice
        if previous is None:
            kind = "state"
        elif view.paused and not previous[4]:
            kind = "pause"
        elif previous[4] and not view.paused:
            kind = "resume"
        else:
            kind = "state"
        timestamp = self.clock
        self.market_data.publish_luld(
            simulated_timestamp=timestamp,
            kind=kind,
            reference_price=view.reference_price,
            lower_band=view.lower_band,
            upper_band=view.upper_band,
            limit_state=view.limit_state,
            paused=view.paused,
        )
        self._last_luld_notice = fingerprint

    def _fanout_market_messages(self) -> None:
        messages = self.market_data.messages
        if self._delivered_messages >= len(messages):
            return
        fresh = messages[self._delivered_messages :]
        for view in self._views.values():
            for message in fresh:
                view.apply(message)
        self._delivered_messages = len(messages)

    def _now(self) -> int | None:
        if self._phase == "done":
            raise RunnerError("simulation run has ended")
        if self._phase == "running":
            return self.clock
        return None


# Re-exported so callers can catch clock rejections without importing both modules.
__all__ = [
    "FinalState",
    "Participant",
    "RunResult",
    "RunnerError",
    "SchedulerError",
    "SimulationRunner",
    "WakeContext",
]
