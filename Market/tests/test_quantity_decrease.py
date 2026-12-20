"""Gateway quantity decrease keeps FIFO; an increase is cancel-and-new."""

from __future__ import annotations

from market.accounts import AccountLedger
from market.config import load_exchange_settings
from market.gateway import Gateway, OrderRequest
from market.matching_engine import MatchingEngine
from market.models import OrderType, ParticipantId, Side
from market.order_book import OrderBook


def _gateway() -> Gateway:
    settings = load_exchange_settings()
    ledger = AccountLedger(
        starting_cash=1_000_000,
        buying_power_ratio=1,
        starting_price=100,
    )
    return Gateway(
        OrderBook(),
        MatchingEngine(),
        ledger,
        tick_size=settings.instrument.tick_size,
        symbol=settings.instrument.symbol,
        luld=settings.instrument.luld,
    )


def test_gateway_quantity_decrease_keeps_fifo() -> None:
    gw = _gateway()
    first = ParticipantId("Buyer1")
    second = ParticipantId("Buyer2")
    seller = ParticipantId("Seller1")
    gw.ledger.ensure_account(first)
    gw.ledger.ensure_account(second)
    gw.ledger.ensure_account(seller, position=10)

    earlier = gw.submit(
        OrderRequest(first, Side.BUY, OrderType.LIMIT, 5, 1, 100)
    )
    later = gw.submit(
        OrderRequest(second, Side.BUY, OrderType.LIMIT, 5, 2, 100)
    )
    assert earlier.order is not None and later.order is not None

    reduced = gw.reduce_quantity(
        first, earlier.order.order_id, 2, simulated_timestamp=3
    )
    assert reduced.accepted is True
    resting = gw.book.resting_orders(Side.BUY)
    assert [order.order_id for order in resting] == [
        earlier.order.order_id,
        later.order.order_id,
    ]
    assert resting[0].remaining_quantity == 2
    account = gw.ledger.get(first)
    assert account is not None
    assert account.reserved_buying_power == 200

    fill = gw.submit(
        OrderRequest(seller, Side.SELL, OrderType.LIMIT, 2, 4, 100)
    )
    assert fill.match is not None
    assert fill.match.trades[0].resting_order_id == earlier.order.order_id


def test_quantity_increase_cancels_and_loses_fifo() -> None:
    gw = _gateway()
    first = ParticipantId("Buyer1")
    second = ParticipantId("Buyer2")
    seller = ParticipantId("Seller1")
    gw.ledger.ensure_account(first)
    gw.ledger.ensure_account(second)
    gw.ledger.ensure_account(seller, position=10)

    earlier = gw.submit(
        OrderRequest(first, Side.BUY, OrderType.LIMIT, 3, 1, 100)
    )
    later = gw.submit(
        OrderRequest(second, Side.BUY, OrderType.LIMIT, 3, 2, 100)
    )
    assert earlier.order is not None and later.order is not None
    original_id = earlier.order.order_id
    original_sequence = earlier.order.arrival_sequence

    increased = gw.modify_quantity(
        first, original_id, 5, simulated_timestamp=3
    )
    assert increased.accepted is True
    assert increased.cancelled_order_id == original_id
    assert increased.order is not None
    assert increased.order.order_id != original_id
    assert increased.order.arrival_sequence > original_sequence
    assert increased.order.remaining_quantity == 5
    assert gw.book.get(original_id) is None

    resting = gw.book.resting_orders(Side.BUY)
    assert [order.order_id for order in resting] == [
        later.order.order_id,
        increased.order.order_id,
    ]
    account = gw.ledger.get(first)
    assert account is not None
    assert account.reserved_buying_power == 500

    fill = gw.submit(
        OrderRequest(seller, Side.SELL, OrderType.LIMIT, 3, 4, 100)
    )
    assert fill.match is not None
    assert fill.match.trades[0].resting_order_id == later.order.order_id
