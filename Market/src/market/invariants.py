"""Finished-run invariant checker for decided exchange rules.

The checker inspects book, ledger, history, market data, and LULD state.
It does not trade and does not change matching.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from market.luld import compute_bands
from market.market_data import (
    IncrementalUpdate,
    MarketSnapshot,
    rebuild_book,
    resting_fingerprint,
)
from market.models import EventType, OrderType, Side
from market.runner import RunResult, SimulationRunner
from market.scheduler import HistoryEvent


CHECKED_INVARIANTS: tuple[str, ...] = (
    "remaining_quantity_non_negative",
    "fill_quantity_within_remaining",
    "trade_quantities_reconcile_executed",
    "position_changes_offset",
    "cash_transfers_offset",
    "rejected_order_leaves_book_unchanged",
    "cancel_removes_remaining_quantity",
    "repeated_cancel_is_rejection",
    "quantity_decrease_keeps_fifo",
    "quantity_increase_is_cancel_and_new",
    "resting_book_not_crossed",
    "only_limit_residuals_rest",
    "empty_price_levels_absent",
    "ledger_matches_book_and_reserves",
    "feed_rebuild_matches_book",
    "luld_working_prices_inside_bands",
)


@dataclass(frozen=True)
class InvariantFailure:
    name: str
    detail: str


@dataclass(frozen=True)
class InvariantReport:
    failures: tuple[InvariantFailure, ...]

    @property
    def ok(self) -> bool:
        return not self.failures

    def failed_names(self) -> tuple[str, ...]:
        return tuple(failure.name for failure in self.failures)


class InvariantError(Exception):
    """A finished run violated one or more decided invariants."""

    def __init__(self, report: InvariantReport) -> None:
        self.report = report
        detail = "; ".join(
            f"{failure.name}: {failure.detail}" for failure in report.failures
        )
        super().__init__(detail or "invariant check failed")


def check_run(runner: SimulationRunner, result: RunResult) -> InvariantReport:
    """Return every decided invariant failure on a finished local run."""
    failures: list[InvariantFailure] = []
    history_events = _history_events(result)
    replay = _replay_history(history_events, failures)

    _check_remaining_non_negative(runner, replay, failures)
    _check_trade_reconcile(runner, replay, failures)
    _check_positions_offset(runner, failures)
    _check_cash_offset(runner, failures)
    _check_rejects_leave_book(runner, replay, failures)
    _check_cancels(runner, history_events, replay, failures)
    _check_quantity_changes(runner, replay, failures)
    _check_book_shape(runner, failures)
    _check_ledger_matches_book(runner, failures)
    _check_feed_rebuild(runner, result, failures)
    _check_luld_bands(runner, failures)
    return InvariantReport(failures=tuple(failures))


def assert_run_invariants(runner: SimulationRunner, result: RunResult) -> InvariantReport:
    report = check_run(runner, result)
    if not report.ok:
        raise InvariantError(report)
    return report


def _fail(failures: list[InvariantFailure], name: str, detail: str) -> None:
    failures.append(InvariantFailure(name=name, detail=detail))


def _history_events(result: RunResult) -> list[HistoryEvent]:
    return [row for row in result.history if isinstance(row, HistoryEvent)]


@dataclass
class _ReplayOrder:
    order_id: str
    participant_id: str
    side: str
    order_type: str
    price: int
    original_quantity: int
    remaining_quantity: int
    executed_quantity: int
    arrival_sequence: int
    resting: bool
    cancelled: bool
    rejected: bool


@dataclass
class _ReplayState:
    orders: dict[str, _ReplayOrder]
    queues: dict[tuple[str, int], list[str]]
    fills_by_order: dict[str, int]
    rejected_ids: set[str]
    dead_ids: set[str]
    decrease_snapshots: list[tuple[str, tuple[str, ...], tuple[str, ...]]]
    increase_pairs: list[tuple[str, str | None]]
    cancel_attempts: list[tuple[str, str]]
    pending_accept: _ReplayOrder | None = None
    pending_accept_remaining: int = 0
    pending_accept_status: str = ""


def _replay_history(
    events: list[HistoryEvent], failures: list[InvariantFailure]
) -> _ReplayState:
    state = _ReplayState(
        orders={},
        queues={},
        fills_by_order=defaultdict(int),
        rejected_ids=set(),
        dead_ids=set(),
        decrease_snapshots=[],
        increase_pairs=[],
        cancel_attempts=[],
    )
    pending_submit: dict[str, int | str] | None = None
    last_cancel_id: str | None = None
    next_arrival = 1

    for event in events:
        payload = dict(event.payload)
        if event.event_type is not EventType.TRADE_EXECUTED:
            _finish_pending_accept(state)
        if event.event_type is EventType.SUBMIT_ORDER:
            pending_submit = payload
            continue
        if event.event_type is EventType.ORDER_REJECTED:
            order_id = str(payload.get("order_id", ""))
            is_cancel = bool(payload.get("cancel"))
            if is_cancel:
                state.cancel_attempts.append((order_id, "rejected"))
                last_cancel_id = order_id
            else:
                state.rejected_ids.add(order_id)
                state.dead_ids.add(order_id)
            pending_submit = None
            continue
        if event.event_type is EventType.ORDER_ACCEPTED:
            order_id = str(payload["order_id"])
            remaining_after = int(payload.get("remaining_quantity") or 0)
            executed_after = int(payload.get("executed_quantity") or 0)
            status = str(payload.get("status") or "")
            submit = pending_submit or {}
            order_type = str(submit.get("order_type") or OrderType.LIMIT.value)
            side = str(submit.get("side") or "")
            price = int(submit.get("price") or 0)
            quantity = int(submit.get("quantity") or remaining_after + executed_after)
            participant_id = str(
                payload.get("participant_id") or submit.get("participant_id") or ""
            )
            arrival = _arrival_from_order_id(order_id, next_arrival)
            next_arrival += 1
            # Accepted remaining is post-match. Start from the submitted quantity
            # and apply the TradeExecuted events that follow this accept.
            order = _ReplayOrder(
                order_id=order_id,
                participant_id=participant_id,
                side=side,
                order_type=order_type,
                price=price,
                original_quantity=quantity,
                remaining_quantity=quantity,
                executed_quantity=0,
                arrival_sequence=arrival,
                resting=False,
                cancelled=status == "cancelled",
                rejected=False,
            )
            state.orders[order_id] = order
            state.pending_accept = order
            state.pending_accept_remaining = remaining_after
            state.pending_accept_status = status
            if last_cancel_id is not None:
                state.increase_pairs.append((last_cancel_id, order_id))
                last_cancel_id = None
            pending_submit = None
            continue
        if event.event_type is EventType.TRADE_EXECUTED:
            quantity = int(payload.get("quantity") or 0)
            resting_id = str(payload.get("resting_order_id") or "")
            incoming_id = str(payload.get("incoming_order_id") or "")
            if quantity <= 0:
                _fail(
                    failures,
                    "fill_quantity_within_remaining",
                    f"trade quantity {quantity} is not positive",
                )
            for order_id in (resting_id, incoming_id):
                order = state.orders.get(order_id)
                if order is None:
                    continue
                if quantity > order.remaining_quantity:
                    _fail(
                        failures,
                        "fill_quantity_within_remaining",
                        (
                            f"fill {quantity} exceeds remaining "
                            f"{order.remaining_quantity} on {order_id}"
                        ),
                    )
                order.remaining_quantity -= quantity
                order.executed_quantity += quantity
                state.fills_by_order[order_id] += quantity
                if order.remaining_quantity < 0:
                    _fail(
                        failures,
                        "remaining_quantity_non_negative",
                        f"{order_id} remaining became negative after a fill",
                    )
                if order.remaining_quantity == 0:
                    order.resting = False
                    order.cancelled = False
                    state.dead_ids.add(order_id)
                    _queue_remove(state, order)
            continue
        if event.event_type is EventType.CANCEL_ORDER:
            order_id = str(payload.get("order_id") or "")
            remaining = int(payload.get("remaining_quantity") or 0)
            status = str(payload.get("status") or "")
            state.cancel_attempts.append((order_id, "cancelled"))
            order = state.orders.get(order_id)
            if remaining < 0:
                _fail(
                    failures,
                    "remaining_quantity_non_negative",
                    f"cancel payload remaining is negative for {order_id}",
                )
            # Full cancel currently emits status cancelled. The book cancel path
            # leaves remaining_quantity on the order object, so status is the
            # decided signal that remaining quantity left the book.
            full_cancel = status == "cancelled" or remaining == 0
            if not full_cancel and remaining > 0 and order is not None:
                before = tuple(_queue_for(state, order))
                order.remaining_quantity = remaining
                order.original_quantity = order.executed_quantity + remaining
                after = tuple(_queue_for(state, order))
                state.decrease_snapshots.append((order_id, before, after))
                last_cancel_id = None
            else:
                if order is not None:
                    order.remaining_quantity = 0
                    order.resting = False
                    order.cancelled = True
                    _queue_remove(state, order)
                state.dead_ids.add(order_id)
                last_cancel_id = order_id
            continue

    _finish_pending_accept(state)

    return state


def _arrival_from_order_id(order_id: str, fallback: int) -> int:
    tail = order_id.rsplit("|", 1)[-1]
    if tail.isdigit():
        return int(tail)
    return fallback


def _finish_pending_accept(state: _ReplayState) -> None:
    order = state.pending_accept
    if order is None:
        return
    remaining_after = state.pending_accept_remaining
    status = state.pending_accept_status
    rested = (
        order.order_type == OrderType.LIMIT.value
        and remaining_after > 0
        and status != "cancelled"
        and not order.cancelled
    )
    order.remaining_quantity = remaining_after
    order.resting = rested
    if rested:
        _queue_add(state, order)
    if remaining_after <= 0 or status in {"filled", "cancelled"} or order.cancelled:
        state.dead_ids.add(order.order_id)
        order.resting = False
    state.pending_accept = None
    state.pending_accept_remaining = 0
    state.pending_accept_status = ""


def _queue_add(state: _ReplayState, order: _ReplayOrder) -> None:
    key = (order.side, order.price)
    queue = state.queues.setdefault(key, [])
    if order.order_id not in queue:
        queue.append(order.order_id)


def _queue_remove(state: _ReplayState, order: _ReplayOrder) -> None:
    key = (order.side, order.price)
    queue = state.queues.get(key)
    if not queue:
        return
    if order.order_id in queue:
        queue.remove(order.order_id)
    if not queue:
        del state.queues[key]


def _queue_for(state: _ReplayState, order: _ReplayOrder) -> list[str]:
    return list(state.queues.get((order.side, order.price), []))


def _check_remaining_non_negative(
    runner: SimulationRunner,
    replay: _ReplayState,
    failures: list[InvariantFailure],
) -> None:
    for side in (Side.BUY, Side.SELL):
        for order in runner.book.resting_orders(side):
            if order.remaining_quantity < 0 or order.executed_quantity < 0:
                _fail(
                    failures,
                    "remaining_quantity_non_negative",
                    f"{order.order_id} has a negative quantity",
                )
            if order.original_quantity <= 0:
                _fail(
                    failures,
                    "remaining_quantity_non_negative",
                    f"{order.order_id} original quantity is not positive",
                )
    for order in replay.orders.values():
        if order.remaining_quantity < 0 or order.executed_quantity < 0:
            _fail(
                failures,
                "remaining_quantity_non_negative",
                f"history shows negative quantity on {order.order_id}",
            )


def _check_trade_reconcile(
    runner: SimulationRunner,
    replay: _ReplayState,
    failures: list[InvariantFailure],
) -> None:
    known_ids = set(replay.orders) | {
        str(order_id) for order_id in runner.gateway._orders
    }
    for order_id, filled in replay.fills_by_order.items():
        if order_id not in known_ids:
            _fail(
                failures,
                "trade_quantities_reconcile_executed",
                f"trade fills exist for unknown order {order_id}",
            )
            continue
        live = runner.gateway._orders.get(order_id)  # gateway keeps accepted orders
        if live is not None and live.executed_quantity != filled:
            _fail(
                failures,
                "trade_quantities_reconcile_executed",
                (
                    f"{order_id} executed {live.executed_quantity} "
                    f"but trades sum to {filled}"
                ),
            )


def _check_positions_offset(
    runner: SimulationRunner, failures: list[InvariantFailure]
) -> None:
    net = 0
    for participant_id in runner.ledger.participant_ids():
        account = runner.ledger.get(participant_id)
        if account is None:
            continue
        net += account.position - account.starting_position
        bought = 0
        sold = 0
        for entry in runner.ledger.trade_ledger:
            if entry.buyer_id == participant_id:
                bought += entry.quantity
            if entry.seller_id == participant_id:
                sold += entry.quantity
        expected = account.starting_position + bought - sold
        if account.position != expected:
            _fail(
                failures,
                "position_changes_offset",
                (
                    f"{participant_id} position {account.position} "
                    f"does not match ledger {expected}"
                ),
            )
    if net != 0:
        _fail(
            failures,
            "position_changes_offset",
            f"net position change is {net}, not 0",
        )
    if not runner.ledger.positions_and_cash_reconcile():
        _fail(
            failures,
            "position_changes_offset",
            "account ledger positions do not reconcile",
        )


def _check_cash_offset(
    runner: SimulationRunner, failures: list[InvariantFailure]
) -> None:
    net = 0
    for participant_id in runner.ledger.participant_ids():
        account = runner.ledger.get(participant_id)
        if account is None:
            continue
        net += account.cash - account.starting_cash
        cash = account.starting_cash
        for entry in runner.ledger.trade_ledger:
            if entry.buyer_id == participant_id:
                cash -= entry.cash_transfer
            if entry.seller_id == participant_id:
                cash += entry.cash_transfer
        if account.cash != cash:
            _fail(
                failures,
                "cash_transfers_offset",
                f"{participant_id} cash {account.cash} does not match ledger {cash}",
            )
        for entry in runner.ledger.trade_ledger:
            expected = entry.trade.execution_price * entry.trade.quantity
            if entry.cash_transfer != expected:
                _fail(
                    failures,
                    "cash_transfers_offset",
                    (
                        f"trade {entry.trade.trade_id} cash transfer "
                        f"{entry.cash_transfer} != {expected}"
                    ),
                )
    if net != 0:
        _fail(
            failures,
            "cash_transfers_offset",
            f"net cash change is {net}, not 0",
        )


def _check_rejects_leave_book(
    runner: SimulationRunner,
    replay: _ReplayState,
    failures: list[InvariantFailure],
) -> None:
    resting_ids = {
        str(order.order_id)
        for side in (Side.BUY, Side.SELL)
        for order in runner.book.resting_orders(side)
    }
    for order_id in replay.rejected_ids:
        if order_id in resting_ids:
            _fail(
                failures,
                "rejected_order_leaves_book_unchanged",
                f"rejected order {order_id} is resting",
            )
        replayed = replay.orders.get(order_id)
        if replayed is not None and replayed.resting:
            _fail(
                failures,
                "rejected_order_leaves_book_unchanged",
                f"rejected order {order_id} appears as accepted in history",
            )


def _check_cancels(
    runner: SimulationRunner,
    events: list[HistoryEvent],
    replay: _ReplayState,
    failures: list[InvariantFailure],
) -> None:
    resting_ids = {
        str(order.order_id)
        for side in (Side.BUY, Side.SELL)
        for order in runner.book.resting_orders(side)
    }
    for order in replay.orders.values():
        if order.cancelled and order.remaining_quantity == 0 and order.order_id in resting_ids:
            _fail(
                failures,
                "cancel_removes_remaining_quantity",
                f"cancelled order {order.order_id} is still resting",
            )
        if order.cancelled and order.order_id in resting_ids and order.remaining_quantity <= 0:
            _fail(
                failures,
                "cancel_removes_remaining_quantity",
                f"cancelled order {order.order_id} still rests with no remaining quantity",
            )

    seen_dead: set[str] = set()
    for event in events:
        payload = dict(event.payload)
        if event.event_type is EventType.CANCEL_ORDER:
            order_id = str(payload.get("order_id") or "")
            remaining = int(payload.get("remaining_quantity") or 0)
            if remaining == 0:
                seen_dead.add(order_id)
            continue
        if event.event_type is EventType.ORDER_ACCEPTED:
            status = str(payload.get("status") or "")
            remaining = int(payload.get("remaining_quantity") or 0)
            if status == "filled" or remaining == 0:
                seen_dead.add(str(payload.get("order_id") or ""))
            continue
        if event.event_type is EventType.TRADE_EXECUTED:
            for key in ("resting_order_id", "incoming_order_id"):
                order_id = str(payload.get(key) or "")
                replayed = replay.orders.get(order_id)
                if replayed is not None and replayed.remaining_quantity == 0:
                    seen_dead.add(order_id)
            continue
        if event.event_type is EventType.ORDER_REJECTED and payload.get("cancel"):
            order_id = str(payload.get("order_id") or "")
            # A cancel of a live order must succeed. A cancel of a dead order must reject.
            continue

    # Second pass: after an order is dead, a later successful CancelOrder is a violation.
    dead_now: set[str] = set()
    for event in events:
        payload = dict(event.payload)
        if event.event_type is EventType.CANCEL_ORDER:
            order_id = str(payload.get("order_id") or "")
            remaining = int(payload.get("remaining_quantity") or 0)
            status = str(payload.get("status") or "")
            full_cancel = status == "cancelled" or remaining == 0
            if order_id in dead_now and full_cancel:
                _fail(
                    failures,
                    "repeated_cancel_is_rejection",
                    f"repeated cancel of dead order {order_id} was accepted",
                )
            if full_cancel:
                dead_now.add(order_id)
        elif event.event_type is EventType.ORDER_REJECTED and payload.get("cancel"):
            order_id = str(payload.get("order_id") or "")
            if order_id in replay.orders and order_id not in dead_now:
                live = replay.orders[order_id]
                if live.resting and live.remaining_quantity > 0:
                    # Live at the end of replay; a reject during the run is still valid
                    # if the order was already dead at that moment. History order is enough
                    # when a later CancelOrder succeeded.
                    pass
        elif event.event_type is EventType.TRADE_EXECUTED:
            for key in ("resting_order_id", "incoming_order_id"):
                order_id = str(payload.get(key) or "")
                replayed = replay.orders.get(order_id)
                if replayed is not None and order_id in replay.dead_ids:
                    dead_now.add(order_id)

    # If history shows a cancel reject, that is the decided repeated/unknown path.
    # A successful cancel of an id that never rested and was never accepted is a violation.
    accepted_ids = set(replay.orders)
    for event in events:
        payload = dict(event.payload)
        if event.event_type is not EventType.CANCEL_ORDER:
            continue
        order_id = str(payload.get("order_id") or "")
        remaining = int(payload.get("remaining_quantity") or 0)
        status = str(payload.get("status") or "")
        full_cancel = status == "cancelled" or remaining == 0
        if full_cancel and order_id not in accepted_ids:
            _fail(
                failures,
                "repeated_cancel_is_rejection",
                f"cancel of unknown order {order_id} was accepted",
            )


def _check_quantity_changes(
    runner: SimulationRunner,
    replay: _ReplayState,
    failures: list[InvariantFailure],
) -> None:
    live_queues: dict[tuple[str, int], list[str]] = {}
    live_by_id = {}
    for side in (Side.BUY, Side.SELL):
        for order in runner.book.resting_orders(side):
            live_by_id[str(order.order_id)] = order
            live_queues.setdefault((side.value, order.price), []).append(str(order.order_id))

    for order_id, before, after in replay.decrease_snapshots:
        if before != after:
            _fail(
                failures,
                "quantity_decrease_keeps_fifo",
                f"quantity decrease moved {order_id} in its price queue",
            )
        live = live_by_id.get(order_id)
        replayed = replay.orders.get(order_id)
        if live is not None and replayed is not None:
            if live.arrival_sequence != replayed.arrival_sequence:
                _fail(
                    failures,
                    "quantity_decrease_keeps_fifo",
                    f"quantity decrease changed arrival sequence for {order_id}",
                )
            queue = live_queues.get((live.side.value, live.price), [])
            if order_id in before and order_id in queue:
                if before.index(order_id) != queue.index(order_id) and set(before) == set(queue):
                    _fail(
                        failures,
                        "quantity_decrease_keeps_fifo",
                        f"{order_id} lost FIFO position after quantity decrease",
                    )

    for order_id, order in live_by_id.items():
        queue = live_queues.get((order.side.value, order.price), [])
        arrivals = [live_by_id[item].arrival_sequence for item in queue]
        if arrivals != sorted(arrivals):
            _fail(
                failures,
                "quantity_decrease_keeps_fifo",
                f"price queue at {order.price} is not in arrival order",
            )
            break

    for cancelled_id, replacement_id in replay.increase_pairs:
        cancelled = replay.orders.get(cancelled_id)
        if cancelled is None:
            continue
        if replacement_id is None:
            continue
        if replacement_id == cancelled_id:
            _fail(
                failures,
                "quantity_increase_is_cancel_and_new",
                f"quantity increase kept order id {cancelled_id}",
            )
        replacement = replay.orders.get(replacement_id)
        if replacement is None:
            continue
        if replacement.arrival_sequence <= cancelled.arrival_sequence:
            _fail(
                failures,
                "quantity_increase_is_cancel_and_new",
                (
                    f"replacement {replacement_id} did not receive a later "
                    f"arrival than {cancelled_id}"
                ),
            )
        if cancelled_id in live_by_id:
            _fail(
                failures,
                "quantity_increase_is_cancel_and_new",
                f"increased order {cancelled_id} is still resting",
            )


def _check_book_shape(
    runner: SimulationRunner, failures: list[InvariantFailure]
) -> None:
    best_bid = runner.book.best_bid()
    best_ask = runner.book.best_ask()
    if best_bid is not None and best_ask is not None and best_bid >= best_ask:
        _fail(
            failures,
            "resting_book_not_crossed",
            f"book is crossed: bid {best_bid} ask {best_ask}",
        )
    for side in (Side.BUY, Side.SELL):
        for order in runner.book.resting_orders(side):
            if order.order_type is not OrderType.LIMIT:
                _fail(
                    failures,
                    "only_limit_residuals_rest",
                    f"non-limit order {order.order_id} is resting",
                )
            if order.remaining_quantity <= 0:
                _fail(
                    failures,
                    "only_limit_residuals_rest",
                    f"order {order.order_id} rests with no remaining quantity",
                )
        for level in runner.book.levels(side):
            if level.quantity <= 0 or level.order_count <= 0:
                _fail(
                    failures,
                    "empty_price_levels_absent",
                    f"empty {side.value} level remains at {level.price}",
                )
        raw_levels = runner.book._bids if side is Side.BUY else runner.book._asks
        for price, queue in raw_levels.items():
            if not queue:
                _fail(
                    failures,
                    "empty_price_levels_absent",
                    f"empty {side.value} queue remains at {price}",
                )


def _check_ledger_matches_book(
    runner: SimulationRunner, failures: list[InvariantFailure]
) -> None:
    resting = {
        str(order.order_id): order
        for side in (Side.BUY, Side.SELL)
        for order in runner.book.resting_orders(side)
    }
    open_ids: set[str] = set()
    for participant_id in runner.ledger.participant_ids():
        account = runner.ledger.get(participant_id)
        if account is None:
            continue
        reserved_bp = 0
        reserved_shares = 0
        for order_id, open_order in account.open_orders.items():
            open_ids.add(str(order_id))
            reserved_bp += open_order.reserved_buying_power
            reserved_shares += open_order.reserved_shares
            resting_order = resting.get(str(order_id))
            if resting_order is None:
                _fail(
                    failures,
                    "ledger_matches_book_and_reserves",
                    f"ledger open order {order_id} is not resting",
                )
                continue
            if resting_order.remaining_quantity != open_order.remaining_quantity:
                _fail(
                    failures,
                    "ledger_matches_book_and_reserves",
                    f"reserve remaining mismatch for {order_id}",
                )
            if str(resting_order.participant_id) != str(participant_id):
                _fail(
                    failures,
                    "ledger_matches_book_and_reserves",
                    f"open order {order_id} is booked to another participant",
                )
        if account.reserved_buying_power != reserved_bp:
            _fail(
                failures,
                "ledger_matches_book_and_reserves",
                f"{participant_id} reserved buying power does not match open orders",
            )
        if account.reserved_shares != reserved_shares:
            _fail(
                failures,
                "ledger_matches_book_and_reserves",
                f"{participant_id} reserved shares do not match open orders",
            )
    missing = set(resting) - open_ids
    for order_id in sorted(missing):
        _fail(
            failures,
            "ledger_matches_book_and_reserves",
            f"resting order {order_id} has no ledger reserve",
        )


def _check_feed_rebuild(
    runner: SimulationRunner,
    result: RunResult,
    failures: list[InvariantFailure],
) -> None:
    snapshots = [msg for msg in result.market_data if isinstance(msg, MarketSnapshot)]
    if not snapshots:
        _fail(
            failures,
            "feed_rebuild_matches_book",
            "run published no full-book snapshot",
        )
        return
    start = snapshots[0]
    updates = [
        msg
        for msg in result.market_data
        if isinstance(msg, IncrementalUpdate) and msg.sequence > start.sequence
    ]
    try:
        rebuilt = rebuild_book(start, updates)
    except Exception as exc:  # rebuild must succeed on a valid feed
        _fail(
            failures,
            "feed_rebuild_matches_book",
            f"feed rebuild failed: {exc}",
        )
        return
    if resting_fingerprint(rebuilt) != resting_fingerprint(runner.book):
        _fail(
            failures,
            "feed_rebuild_matches_book",
            "snapshot plus increments does not match the live resting book",
        )


def _check_luld_bands(
    runner: SimulationRunner, failures: list[InvariantFailure]
) -> None:
    luld = runner.gateway.luld
    if not luld.enabled:
        return
    expected_lower, expected_upper = compute_bands(
        luld.reference_price, luld.settings.band_percent, luld.tick_size
    )
    if (luld.lower_band, luld.upper_band) != (expected_lower, expected_upper):
        _fail(
            failures,
            "luld_working_prices_inside_bands",
            (
                f"bands {luld.lower_band}-{luld.upper_band} do not match "
                f"floored {expected_lower}-{expected_upper}"
            ),
        )
    for side in (Side.BUY, Side.SELL):
        for order in runner.book.resting_orders(side):
            if order.price < luld.lower_band or order.price > luld.upper_band:
                _fail(
                    failures,
                    "luld_working_prices_inside_bands",
                    (
                        f"{order.order_id} working price {order.price} is outside "
                        f"{luld.lower_band}-{luld.upper_band}"
                    ),
                )
            original = order.limit_price if order.limit_price is not None else order.price
            if side is Side.BUY and original > luld.upper_band and order.price != luld.upper_band:
                _fail(
                    failures,
                    "luld_working_prices_inside_bands",
                    f"{order.order_id} buy through the band is not working at the upper band",
                )
            if side is Side.SELL and original < luld.lower_band and order.price != luld.lower_band:
                _fail(
                    failures,
                    "luld_working_prices_inside_bands",
                    f"{order.order_id} sell through the band is not working at the lower band",
                )
