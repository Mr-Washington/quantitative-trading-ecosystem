"""Per-participant feed-rebuilt book views and private wake state.

Each participant keeps its own copy of the public book, rebuilt from snapshot
plus increments. A wake exposes that participant's private account state.
Other participants' private state and the live exchange book stay hidden.
"""

from __future__ import annotations

from dataclasses import dataclass

from market.market_data import (
    IncrementalUpdate,
    LuldNotice,
    MarketDataMessage,
    MarketSnapshot,
    RestingOrderView,
    apply_incremental,
    apply_snapshot,
    order_view,
    resting_fingerprint,
)
from market.models import OrderId, OrderStatus, ParticipantId, Side
from market.order_book import OrderBook


# Field names a participant may know. Values arrive only as LULD market messages.
LULD_FIELD_NAMES: tuple[str, ...] = (
    "reference_price",
    "lower_band",
    "upper_band",
    "band_range",
    "limit_state",
    "paused",
)


class ObservationError(Exception):
    """A participant view could not apply a market message."""


@dataclass(frozen=True)
class OwnOrderView:
    """One of this participant's open orders, from private account state."""

    order_id: OrderId
    side: Side
    price: int
    remaining_quantity: int
    status: OrderStatus


@dataclass(frozen=True)
class PrivateState:
    """What a wake may show about this participant. Not another participant."""

    participant_id: ParticipantId
    cash: int
    position: int
    reserved_buying_power: int
    reserved_shares: int
    available_buying_power: int
    available_shares: int
    open_order_ids: tuple[OrderId, ...]
    open_orders: tuple[OwnOrderView, ...]
    fundamental_value: int


class ParticipantBookView:
    """One participant's public book, rebuilt from published market messages."""

    def __init__(self) -> None:
        self._book = OrderBook()
        self._applied_sequence = 0
        self._luld_messages: list[LuldNotice] = []
        self._has_snapshot = False

    @property
    def best_bid(self) -> int | None:
        return self._book.best_bid()

    @property
    def best_ask(self) -> int | None:
        return self._book.best_ask()

    @property
    def applied_sequence(self) -> int:
        return self._applied_sequence

    @property
    def luld_messages(self) -> tuple[LuldNotice, ...]:
        return tuple(self._luld_messages)

    @property
    def last_luld_message(self) -> LuldNotice | None:
        if not self._luld_messages:
            return None
        return self._luld_messages[-1]

    def depth_at(self, side: Side, price: int) -> int:
        return self._book.depth_at(side, price)

    def resting_orders(self, side: Side) -> tuple[RestingOrderView, ...]:
        return tuple(order_view(order) for order in self._book.resting_orders(side))

    def order_status(self, order_id: OrderId) -> str | None:
        order = self._book.get(order_id)
        if order is None:
            return None
        return order.status.value

    def fingerprint(self) -> tuple[tuple[str, str, int, int, int], ...]:
        return resting_fingerprint(self._book)

    def apply(self, message: MarketDataMessage) -> None:
        """Apply one published market message. Earlier sequences are ignored."""
        sequence = message.sequence
        if sequence <= self._applied_sequence:
            return
        if isinstance(message, MarketSnapshot):
            self._book = apply_snapshot(message)
            self._has_snapshot = True
        elif isinstance(message, IncrementalUpdate):
            if not self._has_snapshot:
                raise ObservationError("increment arrived before a snapshot")
            apply_incremental(self._book, message)
        elif isinstance(message, LuldNotice):
            self._luld_messages.append(message)
        else:
            raise ObservationError(f"unknown market message {type(message)!r}")
        self._applied_sequence = sequence
