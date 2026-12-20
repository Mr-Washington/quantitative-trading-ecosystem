"""Gateway validation: invalid orders never change the book."""

from __future__ import annotations

from market.accounts import AccountLedger
from market.config import load_exchange_settings
from market.gateway import Gateway, OrderRequest
from market.matching_engine import MatchingEngine
from market.models import EventType, OrderStatus, OrderType, ParticipantId, Side
from market.order_book import OrderBook

_SCENARIO_STARTING_PRICE = 100
# Tight cash for rejection / reserve tests; not the Config starting_cash default.
_TEST_CASH = 1_000


def _gateway(*, tick_size: int | None = None) -> Gateway:
    settings = load_exchange_settings()
    book = OrderBook()
    ledger = AccountLedger(
        starting_cash=_TEST_CASH,
        buying_power_ratio=settings.accounts.buying_power_ratio,
        starting_price=_SCENARIO_STARTING_PRICE,
    )
    return Gateway(
        book,
        MatchingEngine(),
        ledger,
        tick_size=settings.instrument.tick_size if tick_size is None else tick_size,
        symbol=settings.instrument.symbol,
    )


def test_off_tick_price_rejected_book_unchanged() -> None:
    gw = _gateway(tick_size=5)
    buyer = ParticipantId("Buyer1")
    gw.ledger.ensure_account(buyer)

    result = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=1,
            price=102,
            simulated_timestamp=1,
        )
    )

    assert result.accepted is False
    assert result.reason == "price is off-tick"
    assert result.order is not None
    assert result.order.status is OrderStatus.REJECTED
    assert len(gw.book) == 0
    assert result.events[0].event_type is EventType.ORDER_REJECTED


def test_non_positive_price_rejected_book_unchanged() -> None:
    gw = _gateway()
    buyer = ParticipantId("Buyer1")
    gw.ledger.ensure_account(buyer)

    result = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=1,
            price=0,
            simulated_timestamp=1,
        )
    )

    assert result.accepted is False
    assert result.reason == "price must be positive"
    assert len(gw.book) == 0


def test_insufficient_buying_power_rejected() -> None:
    gw = _gateway()
    buyer = ParticipantId("Buyer1")
    gw.ledger.ensure_account(buyer, cash=100)

    result = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=3,
            price=100,
            simulated_timestamp=1,
        )
    )

    assert result.accepted is False
    assert result.reason == "insufficient available buying power"
    assert len(gw.book) == 0


def test_insufficient_shares_rejected() -> None:
    gw = _gateway()
    seller = ParticipantId("Seller1")
    gw.ledger.ensure_account(seller, position=2)

    result = gw.submit(
        OrderRequest(
            participant_id=seller,
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=5,
            price=100,
            simulated_timestamp=1,
        )
    )

    assert result.accepted is False
    assert result.reason == "insufficient available shares"
    assert len(gw.book) == 0


def test_market_buy_on_empty_ask_book_rejected() -> None:
    gw = _gateway()
    buyer = ParticipantId("Buyer1")
    gw.ledger.ensure_account(buyer)

    result = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.MARKET,
            quantity=1,
            simulated_timestamp=1,
        )
    )

    assert result.accepted is False
    assert result.reason == "market buy rejected: ask book is empty"
    assert len(gw.book) == 0


def test_market_sell_on_empty_bid_book_rejected() -> None:
    gw = _gateway()
    seller = ParticipantId("Seller1")
    gw.ledger.ensure_account(seller, position=5)

    result = gw.submit(
        OrderRequest(
            participant_id=seller,
            side=Side.SELL,
            order_type=OrderType.MARKET,
            quantity=1,
            simulated_timestamp=1,
        )
    )

    assert result.accepted is False
    assert result.reason == "market sell rejected: bid book is empty"
    assert len(gw.book) == 0
    assert result.events[0].event_type is EventType.ORDER_REJECTED


def test_market_buy_walk_stops_at_available_buying_power() -> None:
    gw = _gateway()
    buyer = ParticipantId("Buyer1")
    seller = ParticipantId("Seller1")
    gw.ledger.ensure_account(buyer, cash=_TEST_CASH)
    gw.ledger.ensure_account(seller, position=20)

    assert gw.submit(
        OrderRequest(
            participant_id=seller,
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=5,
            price=100,
            simulated_timestamp=1,
        )
    ).accepted
    assert gw.submit(
        OrderRequest(
            participant_id=seller,
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=5,
            price=105,
            simulated_timestamp=2,
        )
    ).accepted

    result = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.MARKET,
            quantity=10,
            simulated_timestamp=3,
        )
    )

    assert result.accepted is True
    assert result.order is not None
    assert result.match is not None
    # Reserve used best ask (100)*10 = 1000. Second ask is inside the default band.
    # Cap fills while spend stays within available BP: 5@100 + 4@105 = 920.
    assert result.order.executed_quantity == 9
    assert result.order.remaining_quantity == 1
    assert result.order.status is OrderStatus.PARTIALLY_FILLED
    assert gw.ledger.get(buyer) is not None
    assert gw.ledger.get(buyer).cash == 80
    assert gw.ledger.positions_and_cash_reconcile() is True
    assert result.events[0].event_type is EventType.ORDER_ACCEPTED
    assert all(e.event_type is EventType.TRADE_EXECUTED for e in result.events[1:])


def test_reserves_block_second_buy() -> None:
    gw = _gateway()
    buyer = ParticipantId("Buyer1")
    gw.ledger.ensure_account(buyer, cash=_TEST_CASH)

    first = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=8,
            price=100,
            simulated_timestamp=1,
        )
    )
    assert first.accepted is True
    assert len(gw.book) == 1

    second = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=3,
            price=100,
            simulated_timestamp=2,
        )
    )
    assert second.accepted is False
    assert second.reason == "insufficient available buying power"
    assert len(gw.book) == 1


def test_repeated_cancel_rejected() -> None:
    gw = _gateway()
    buyer = ParticipantId("Buyer1")
    gw.ledger.ensure_account(buyer, cash=_TEST_CASH)

    submitted = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=1,
            price=100,
            simulated_timestamp=1,
        )
    )
    assert submitted.order is not None
    first = gw.cancel(buyer, submitted.order.order_id, simulated_timestamp=2)
    assert first.accepted is True
    assert len(gw.book) == 0

    second = gw.cancel(buyer, submitted.order.order_id, simulated_timestamp=3)
    assert second.accepted is False
    assert second.reason == "order is unknown or already dead"


def test_limit_rests_when_valid() -> None:
    settings = load_exchange_settings()
    gw = _gateway()
    buyer = ParticipantId("Buyer1")
    gw.ledger.ensure_account(buyer, cash=_TEST_CASH)

    result = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=2,
            price=100,
            simulated_timestamp=7,
        )
    )

    assert result.accepted is True
    assert result.order is not None
    assert result.order.order_id == f"Buyer1|{settings.instrument.symbol}|7|1"
    assert result.match is not None and result.match.rested is True
    assert gw.book.best_bid() == 100
    assert result.events[0].event_type is EventType.ORDER_ACCEPTED
    assert result.events[0].payload["remaining_quantity"] == 2
