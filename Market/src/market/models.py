"""Orders, trades, and exchange events.

Identifier formats use `|` as the field delimiter (see the exchange rulebook).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, NewType

OrderId = NewType("OrderId", str)
ParticipantId = NewType("ParticipantId", str)
TradeId = NewType("TradeId", str)
EventId = NewType("EventId", str)


class Side(Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(Enum):
    """Limit residuals may rest. Market residuals do not."""

    LIMIT = "limit"
    MARKET = "market"


class OrderStatus(Enum):
    REJECTED = "rejected"
    OPEN = "open"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELLED = "cancelled"


class EventType(Enum):
    SUBMIT_ORDER = "SubmitOrder"
    CANCEL_ORDER = "CancelOrder"
    ORDER_ACCEPTED = "OrderAccepted"
    ORDER_REJECTED = "OrderRejected"
    TRADE_EXECUTED = "TradeExecuted"


@dataclass
class Order:
    """Resting or incoming order fields required by the book and gateway.

    Original, executed, and remaining quantity stay distinct.
    """

    order_id: OrderId
    participant_id: ParticipantId
    side: Side
    order_type: OrderType
    price: int
    original_quantity: int
    executed_quantity: int
    remaining_quantity: int
    arrival_sequence: int
    status: OrderStatus = OrderStatus.OPEN
    # Original limit before any LULD reprice. None means the working price is the limit.
    limit_price: int | None = None


@dataclass(frozen=True)
class Trade:
    """One execution. Price is the resting order's price."""

    trade_id: TradeId
    resting_order_id: OrderId
    incoming_order_id: OrderId
    execution_price: int
    quantity: int
    simulated_timestamp: int


@dataclass(frozen=True)
class MarketEvent:
    """One exchange event. Payload shape depends on event_type."""

    event_id: EventId
    event_type: EventType
    simulated_timestamp: int
    sequence: int
    payload: dict[str, Any] = field(default_factory=dict)
