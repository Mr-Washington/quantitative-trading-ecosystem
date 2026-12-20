"""Cash and position invariants: buyer/seller offsets and trade-ledger reconcile."""

from __future__ import annotations

from market.accounts import AccountLedger
from market.config import ExchangeSettings, load_exchange_settings
from market.gateway import Gateway, OrderRequest
from market.matching_engine import MatchingEngine
from market.models import EventType, OrderType, ParticipantId, Side
from market.order_book import OrderBook

# Scenario mark only. Cash / BP / symbol / tick come from Config/.
_SCENARIO_STARTING_PRICE = 100


def _settings() -> ExchangeSettings:
    return load_exchange_settings()


def _gateway(
    *,
    settings: ExchangeSettings | None = None,
    starting_cash: int | None = None,
    buying_power_ratio: int | None = None,
    starting_price: int = _SCENARIO_STARTING_PRICE,
    tick_size: int | None = None,
    symbol: str | None = None,
) -> Gateway:
    loaded = settings if settings is not None else _settings()
    ledger = AccountLedger(
        starting_cash=(
            loaded.accounts.starting_cash if starting_cash is None else starting_cash
        ),
        buying_power_ratio=(
            loaded.accounts.buying_power_ratio
            if buying_power_ratio is None
            else buying_power_ratio
        ),
        starting_price=starting_price,
    )
    return Gateway(
        OrderBook(),
        MatchingEngine(),
        ledger,
        tick_size=loaded.instrument.tick_size if tick_size is None else tick_size,
        symbol=loaded.instrument.symbol if symbol is None else symbol,
    )


def test_full_fill_transfers_cash_and_position() -> None:
    settings = _settings()
    gw = _gateway(settings=settings)
    cash = settings.accounts.starting_cash
    buyer = ParticipantId("Buyer1")
    seller = ParticipantId("Seller1")
    gw.ledger.ensure_account(buyer)
    gw.ledger.ensure_account(seller, position=10)

    sell = gw.submit(
        OrderRequest(
            participant_id=seller,
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=10,
            price=100,
            simulated_timestamp=1,
        )
    )
    assert sell.accepted is True
    assert sell.match is not None and sell.match.rested is True

    buy = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=10,
            price=100,
            simulated_timestamp=2,
        )
    )
    assert buy.accepted is True
    assert buy.match is not None
    assert len(buy.match.trades) == 1
    assert buy.match.trades[0].execution_price == 100
    assert buy.match.trades[0].quantity == 10

    buyer_acct = gw.ledger.get(buyer)
    seller_acct = gw.ledger.get(seller)
    assert buyer_acct is not None and seller_acct is not None
    assert buyer_acct.cash == cash - 1_000
    assert buyer_acct.position == 10
    assert seller_acct.cash == cash + 1_000
    assert seller_acct.position == 0
    assert gw.ledger.positions_and_cash_reconcile()


def test_buyer_and_seller_position_changes_offset() -> None:
    settings = _settings()
    gw = _gateway(settings=settings)
    cash = settings.accounts.starting_cash
    buyer = ParticipantId("Buyer1")
    seller = ParticipantId("Seller1")
    gw.ledger.ensure_account(buyer)
    gw.ledger.ensure_account(seller, position=20)

    gw.submit(
        OrderRequest(
            participant_id=seller,
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=7,
            price=100,
            simulated_timestamp=1,
        )
    )
    gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=7,
            price=100,
            simulated_timestamp=2,
        )
    )

    buyer_acct = gw.ledger.get(buyer)
    seller_acct = gw.ledger.get(seller)
    assert buyer_acct is not None and seller_acct is not None
    assert (buyer_acct.position - 0) + (seller_acct.position - 20) == 0
    assert (buyer_acct.cash - cash) + (seller_acct.cash - cash) == 0
    assert gw.ledger.positions_and_cash_reconcile()


def test_partial_fill_and_resting_residual_reconcile() -> None:
    settings = _settings()
    gw = _gateway(settings=settings)
    cash = settings.accounts.starting_cash
    buyer = ParticipantId("Buyer1")
    seller = ParticipantId("Seller1")
    gw.ledger.ensure_account(buyer)
    gw.ledger.ensure_account(seller, position=4)

    gw.submit(
        OrderRequest(
            participant_id=seller,
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=4,
            price=100,
            simulated_timestamp=1,
        )
    )
    result = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=10,
            price=105,
            simulated_timestamp=2,
        )
    )
    assert result.accepted is True
    assert result.match is not None
    assert result.match.rested is True
    assert result.order is not None
    assert result.order.remaining_quantity == 6

    buyer_acct = gw.ledger.get(buyer)
    assert buyer_acct is not None
    assert buyer_acct.position == 4
    assert buyer_acct.cash == cash - 400
    assert buyer_acct.reserved_buying_power == 105 * 6
    assert gw.ledger.positions_and_cash_reconcile()


def test_cancel_releases_buy_reserve() -> None:
    gw = _gateway()
    buyer = ParticipantId("Buyer1")
    gw.ledger.ensure_account(buyer)

    submitted = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=5,
            price=100,
            simulated_timestamp=1,
        )
    )
    assert submitted.accepted is True
    assert submitted.order is not None
    buyer_acct = gw.ledger.get(buyer)
    assert buyer_acct is not None
    assert buyer_acct.reserved_buying_power == 500

    cancelled = gw.cancel(
        buyer, submitted.order.order_id, simulated_timestamp=2
    )
    assert cancelled.accepted is True
    assert buyer_acct.reserved_buying_power == 0
    assert submitted.order.order_id not in gw.book
    assert gw.ledger.positions_and_cash_reconcile()


def test_buying_power_ratio_two() -> None:
    # Explicit override for the ratio-2 case; not a Config default.
    gw = _gateway(buying_power_ratio=2, starting_cash=1000)
    trader = ParticipantId("Trader1")
    gw.ledger.ensure_account(trader, cash=1000, position=0)
    # equity = (1000 + 0) * 2 = 2000; buying power = 2000 - 0 = 2000
    assert gw.ledger.buying_power(trader) == 2000
    assert gw.ledger.available_buying_power(trader) == 2000


def test_valid_path_events_order() -> None:
    gw = _gateway()
    buyer = ParticipantId("Buyer1")
    seller = ParticipantId("Seller1")
    gw.ledger.ensure_account(buyer)
    gw.ledger.ensure_account(seller, position=3)

    gw.submit(
        OrderRequest(
            participant_id=seller,
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=3,
            price=100,
            simulated_timestamp=1,
        )
    )
    result = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=3,
            price=100,
            simulated_timestamp=2,
        )
    )
    assert [e.event_type for e in result.events] == [
        EventType.ORDER_ACCEPTED,
        EventType.TRADE_EXECUTED,
    ]
    assert result.events[0].payload["remaining_quantity"] == 0
