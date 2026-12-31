"""Full-book snapshots, incremental updates, and rebuild-from-feed helpers.

Full snapshots are emitted on demand and every ``snapshot_clock_cycles_release``
scheduler clock cycles. Between those releases the feed emits incremental
book deltas. LULD changes are published as market messages. A consumer rebuilds
the resting book from a snapshot plus updates.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Sequence

from market.gateway import CancelResult, SubmitResult
from market.models import Order, OrderId, OrderStatus, OrderType, ParticipantId, Side
from market.order_book import OrderBook


class MarketDataError(Exception):
    """Market-data feed or rebuild failure."""


class DeltaKind(Enum):
    ADD = "add"
    REMOVE = "remove"
    FILL = "fill"
    REPRICE = "reprice"
    REDUCE = "reduce"


@dataclass(frozen=True)
class RestingOrderView:
    order_id: str
    participant_id: str
    side: str
    price: int
    original_quantity: int
    executed_quantity: int
    remaining_quantity: int
    arrival_sequence: int
    status: str
    limit_price: int | None = None


@dataclass(frozen=True)
class TradeView:
    trade_id: str
    resting_order_id: str
    incoming_order_id: str
    execution_price: int
    quantity: int
    simulated_timestamp: int


@dataclass(frozen=True)
class MarketSnapshot:
    sequence: int
    simulated_timestamp: int
    clock_cycle: int
    best_bid: int | None
    best_ask: int | None
    bids: tuple[RestingOrderView, ...]
    asks: tuple[RestingOrderView, ...]
    recent_trades: tuple[TradeView, ...]


@dataclass(frozen=True)
class BookDelta:
    kind: DeltaKind
    order_id: str
    order: RestingOrderView | None = None
    fill_quantity: int | None = None


@dataclass(frozen=True)
class IncrementalUpdate:
    sequence: int
    simulated_timestamp: int
    clock_cycle: int
    deltas: tuple[BookDelta, ...]


@dataclass(frozen=True)
class LuldNotice:
    """LULD market message. Participants learn LULD changes only from these."""

    sequence: int
    simulated_timestamp: int
    clock_cycle: int
    kind: str
    reference_price: float
    lower_band: int
    upper_band: int
    limit_state: bool
    paused: bool

    @property
    def band_range(self) -> tuple[int, int]:
        return (self.lower_band, self.upper_band)


MarketDataMessage = MarketSnapshot | IncrementalUpdate | LuldNotice


def order_view(order: Order) -> RestingOrderView:
    return RestingOrderView(
        order_id=str(order.order_id),
        participant_id=str(order.participant_id),
        side=order.side.value,
        price=order.price,
        original_quantity=order.original_quantity,
        executed_quantity=order.executed_quantity,
        remaining_quantity=order.remaining_quantity,
        arrival_sequence=order.arrival_sequence,
        status=order.status.value,
        limit_price=order.limit_price,
    )


def order_from_view(view: RestingOrderView) -> Order:
    return Order(
        order_id=OrderId(view.order_id),
        participant_id=ParticipantId(view.participant_id),
        side=Side(view.side),
        order_type=OrderType.LIMIT,
        price=view.price,
        original_quantity=view.original_quantity,
        executed_quantity=view.executed_quantity,
        remaining_quantity=view.remaining_quantity,
        arrival_sequence=view.arrival_sequence,
        status=OrderStatus(view.status),
        limit_price=view.limit_price,
    )


def capture_snapshot(
    book: OrderBook,
    *,
    sequence: int,
    simulated_timestamp: int,
    clock_cycle: int,
    recent_trades: Sequence[TradeView] = (),
) -> MarketSnapshot:
    return MarketSnapshot(
        sequence=sequence,
        simulated_timestamp=simulated_timestamp,
        clock_cycle=clock_cycle,
        best_bid=book.best_bid(),
        best_ask=book.best_ask(),
        bids=tuple(order_view(order) for order in book.resting_orders(Side.BUY)),
        asks=tuple(order_view(order) for order in book.resting_orders(Side.SELL)),
        recent_trades=tuple(recent_trades),
    )


def apply_snapshot(snapshot: MarketSnapshot) -> OrderBook:
    """Build a resting book that matches the snapshot's bids and asks."""
    book = OrderBook()
    # Arrival order across the book must respect arrival_sequence, not side order.
    orders = sorted(
        [*snapshot.bids, *snapshot.asks],
        key=lambda view: view.arrival_sequence,
    )
    for view in orders:
        if view.remaining_quantity <= 0:
            continue
        book.add(order_from_view(view))
    return book


def apply_incremental(book: OrderBook, update: IncrementalUpdate) -> None:
    for delta in update.deltas:
        _apply_delta(book, delta)


def rebuild_book(
    snapshot: MarketSnapshot,
    updates: Iterable[IncrementalUpdate],
) -> OrderBook:
    """Rebuild the resting book from a full snapshot plus later increments."""
    book = apply_snapshot(snapshot)
    for update in updates:
        apply_incremental(book, update)
    return book


def resting_fingerprint(book: OrderBook) -> tuple[tuple[str, str, int, int, int], ...]:
    """Comparable resting state: side, id, price, remaining, arrival."""
    rows: list[tuple[str, str, int, int, int]] = []
    for side in (Side.BUY, Side.SELL):
        for order in book.resting_orders(side):
            rows.append(
                (
                    side.value,
                    str(order.order_id),
                    order.price,
                    order.remaining_quantity,
                    order.arrival_sequence,
                )
            )
    return tuple(rows)


def _apply_delta(book: OrderBook, delta: BookDelta) -> None:
    order_id = OrderId(delta.order_id)
    if delta.kind is DeltaKind.ADD:
        if delta.order is None:
            raise MarketDataError("add delta requires an order view")
        if order_id in book:
            raise MarketDataError(f"add for order already resting: {order_id}")
        book.add(order_from_view(delta.order))
        return
    if delta.kind is DeltaKind.REMOVE:
        if order_id not in book:
            return
        book.cancel(order_id)
        return
    if delta.kind is DeltaKind.REPRICE:
        if delta.order is None:
            raise MarketDataError("reprice delta requires an order view")
        if order_id not in book:
            return
        book.reprice(order_id, delta.order.price)
        return
    if delta.kind is DeltaKind.REDUCE:
        if delta.order is None:
            raise MarketDataError("reduce delta requires an order view")
        if order_id not in book:
            return
        book.reduce_quantity(order_id, delta.order.remaining_quantity)
        return
    if delta.kind is DeltaKind.FILL:
        if delta.fill_quantity is None or delta.fill_quantity <= 0:
            raise MarketDataError("fill delta requires a positive fill_quantity")
        if order_id not in book:
            return
        book.apply_fill(order_id, delta.fill_quantity)
        return
    raise MarketDataError(f"unknown delta kind: {delta.kind}")


class MarketDataFeed:
    """Publishes snapshots and increments from the live book and gateway results."""

    def __init__(self, book: OrderBook, *, snapshot_clock_cycles_release: int) -> None:
        if (
            type(snapshot_clock_cycles_release) is not int
            or snapshot_clock_cycles_release <= 0
        ):
            raise MarketDataError("snapshot_clock_cycles_release must be a positive int")
        self.book = book
        self.snapshot_clock_cycles_release = snapshot_clock_cycles_release
        self._messages: list[MarketDataMessage] = []
        self._pending: list[BookDelta] = []
        self._recent_trades: list[TradeView] = []
        self._next_sequence = 1
        self._clock_cycle = 0

    @property
    def messages(self) -> tuple[MarketDataMessage, ...]:
        return tuple(self._messages)

    @property
    def clock_cycle(self) -> int:
        return self._clock_cycle

    def request_snapshot(self, simulated_timestamp: int) -> MarketSnapshot:
        """On-demand full-book snapshot. Clears pending increments."""
        self._pending.clear()
        return self._publish_snapshot(simulated_timestamp, self._clock_cycle)

    def observe_submit(self, result: SubmitResult) -> None:
        if not result.accepted or result.match is None or result.order is None:
            return
        match = result.match
        for order_id in match.self_trade_cancels:
            self._pending.append(
                BookDelta(kind=DeltaKind.REMOVE, order_id=str(order_id))
            )
        for trade in match.trades:
            trade_view = TradeView(
                trade_id=str(trade.trade_id),
                resting_order_id=str(trade.resting_order_id),
                incoming_order_id=str(trade.incoming_order_id),
                execution_price=trade.execution_price,
                quantity=trade.quantity,
                simulated_timestamp=trade.simulated_timestamp,
            )
            self._recent_trades.append(trade_view)
            if self.book.get(trade.resting_order_id) is None:
                self._pending.append(
                    BookDelta(
                        kind=DeltaKind.REMOVE,
                        order_id=str(trade.resting_order_id),
                    )
                )
            else:
                self._pending.append(
                    BookDelta(
                        kind=DeltaKind.FILL,
                        order_id=str(trade.resting_order_id),
                        fill_quantity=trade.quantity,
                    )
                )
        if match.rested:
            self._pending.append(
                BookDelta(
                    kind=DeltaKind.ADD,
                    order_id=str(match.incoming.order_id),
                    order=order_view(match.incoming),
                )
            )
        self.observe_book_changes(result.book_changes)

    def observe_cancel(self, result: CancelResult) -> None:
        if not result.accepted or result.order is None:
            return
        self._pending.append(
            BookDelta(kind=DeltaKind.REMOVE, order_id=str(result.order.order_id))
        )
        self.observe_book_changes(result.book_changes)

    def flush_pending(self, simulated_timestamp: int) -> IncrementalUpdate | None:
        """Publish pending increments so consumers can update before the next wake.

        Snapshot cadence is unchanged: this only flushes already-observed deltas.
        """
        if not self._pending:
            return None
        before = len(self._messages)
        self._flush_increments(simulated_timestamp, self._clock_cycle)
        if len(self._messages) == before:
            return None
        published = self._messages[-1]
        if not isinstance(published, IncrementalUpdate):
            raise MarketDataError("flush_pending published a non-increment")
        return published

    def publish_luld(
        self,
        *,
        simulated_timestamp: int,
        kind: str,
        reference_price: float,
        lower_band: int,
        upper_band: int,
        limit_state: bool,
        paused: bool,
    ) -> LuldNotice:
        """Publish one LULD market message. Does not change LULD rules."""
        notice = LuldNotice(
            sequence=self._allocate(),
            simulated_timestamp=simulated_timestamp,
            clock_cycle=self._clock_cycle,
            kind=kind,
            reference_price=reference_price,
            lower_band=lower_band,
            upper_band=upper_band,
            limit_state=limit_state,
            paused=paused,
        )
        self._messages.append(notice)
        return notice

    def observe_reduce(self, result) -> None:
        if not result.accepted or result.order is None:
            return
        if result.order.remaining_quantity <= 0 or result.order.order_id not in self.book:
            self._pending.append(
                BookDelta(kind=DeltaKind.REMOVE, order_id=str(result.order.order_id))
            )
        else:
            self._pending.append(
                BookDelta(
                    kind=DeltaKind.REDUCE,
                    order_id=str(result.order.order_id),
                    order=order_view(result.order),
                )
            )
        self.observe_book_changes(result.book_changes)

    def observe_book_changes(
        self, changes: tuple[tuple[str, str, int], ...]
    ) -> None:
        for kind, order_id, _price in changes:
            if kind != "reprice":
                continue
            order = self.book.get(OrderId(order_id))
            if order is None:
                continue
            self._pending.append(
                BookDelta(
                    kind=DeltaKind.REPRICE,
                    order_id=str(order.order_id),
                    order=order_view(order),
                )
            )

    def on_clock_cycle(self, clock_cycle: int, simulated_timestamp: int) -> None:
        """Advance the feed clock. Snapshot every N cycles; else flush increments.

        On a snapshot cycle, pending increments are flushed first so a consumer
        that started from an earlier snapshot does not lose those deltas, then
        a full-book snapshot is published as a resync point.
        """
        if type(clock_cycle) is not int or clock_cycle <= 0:
            raise MarketDataError("clock_cycle must be a positive int")
        self._clock_cycle = clock_cycle
        self._flush_increments(simulated_timestamp, clock_cycle)
        if clock_cycle % self.snapshot_clock_cycles_release == 0:
            self._publish_snapshot(simulated_timestamp, clock_cycle)

    def _flush_increments(self, simulated_timestamp: int, clock_cycle: int) -> None:
        if not self._pending:
            return
        deltas = tuple(self._pending)
        self._pending.clear()
        sequence = self._allocate()
        self._messages.append(
            IncrementalUpdate(
                sequence=sequence,
                simulated_timestamp=simulated_timestamp,
                clock_cycle=clock_cycle,
                deltas=deltas,
            )
        )

    def _publish_snapshot(
        self, simulated_timestamp: int, clock_cycle: int
    ) -> MarketSnapshot:
        sequence = self._allocate()
        snapshot = capture_snapshot(
            self.book,
            sequence=sequence,
            simulated_timestamp=simulated_timestamp,
            clock_cycle=clock_cycle,
            recent_trades=self._recent_trades[-32:],
        )
        self._messages.append(snapshot)
        return snapshot

    def _allocate(self) -> int:
        sequence = self._next_sequence
        self._next_sequence += 1
        return sequence
