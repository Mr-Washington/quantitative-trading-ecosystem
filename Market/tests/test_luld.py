"""Decided LULD rules on the exchange path."""

from __future__ import annotations

from market.accounts import AccountLedger
from market.config import LuldSettings, load_exchange_settings
from market.gateway import Gateway, OrderRequest
from market.luld import compute_bands
from market.matching_engine import MatchingEngine
from market.models import OrderStatus, OrderType, ParticipantId, Side
from market.order_book import OrderBook


def _settings(**overrides: object) -> LuldSettings:
    base = load_exchange_settings().instrument.luld
    values = {
        "enabled": base.enabled,
        "first_reference_price": base.first_reference_price,
        "limit_state_seconds": base.limit_state_seconds,
        "pause_seconds": base.pause_seconds,
        "reference_window_minutes": base.reference_window_minutes,
        "band_percent": base.band_percent,
    }
    values.update(overrides)
    return LuldSettings(**values)  # type: ignore[arg-type]


def _gateway(
    *,
    luld: LuldSettings | None = None,
    first_reference_price: int | None = None,
    cash: int = 1_000_000,
) -> Gateway:
    settings = load_exchange_settings()
    ledger = AccountLedger(
        starting_cash=cash,
        buying_power_ratio=1,
        starting_price=100,
    )
    return Gateway(
        OrderBook(),
        MatchingEngine(),
        ledger,
        tick_size=settings.instrument.tick_size,
        symbol=settings.instrument.symbol,
        luld=luld if luld is not None else settings.instrument.luld,
        first_reference_price=first_reference_price,
    )


def _limit(
    participant: str,
    side: Side,
    price: int,
    quantity: int,
    timestamp: int,
) -> OrderRequest:
    return OrderRequest(
        participant_id=ParticipantId(participant),
        side=side,
        order_type=OrderType.LIMIT,
        quantity=quantity,
        price=price,
        simulated_timestamp=timestamp,
    )


def test_band_floor_matches_rulebook_example() -> None:
    lower, upper = compute_bands(101, 5, 1)
    assert (lower, upper) == (95, 106)


def test_default_first_reference_sets_whole_session_bands() -> None:
    gw = _gateway()
    assert gw.luld.reference_price == 100
    assert gw.luld.lower_band == 95
    assert gw.luld.upper_band == 105


def test_simulation_can_override_first_reference() -> None:
    gw = _gateway(first_reference_price=200)
    assert gw.luld.reference_price == 200
    assert gw.luld.lower_band == 190
    assert gw.luld.upper_band == 210


def test_limit_through_band_is_repriced_and_keeps_time_priority() -> None:
    gw = _gateway()
    early = ParticipantId("Buyer1")
    later = ParticipantId("Buyer2")
    seller = ParticipantId("Seller1")
    gw.ledger.ensure_account(early)
    gw.ledger.ensure_account(later)
    gw.ledger.ensure_account(seller, position=10)

    first = gw.submit(_limit("Buyer1", Side.BUY, 110, 2, 1))
    second = gw.submit(_limit("Buyer2", Side.BUY, 105, 2, 2))
    assert first.order is not None and second.order is not None
    assert first.order.price == 105
    assert first.order.limit_price == 110
    resting = gw.book.resting_orders(Side.BUY)
    assert [order.order_id for order in resting] == [
        first.order.order_id,
        second.order.order_id,
    ]

    sold = gw.submit(_limit("Seller1", Side.SELL, 105, 2, 3))
    assert sold.match is not None
    assert sold.match.trades[0].resting_order_id == first.order.order_id


def test_original_limit_is_restored_when_band_includes_it() -> None:
    gw = _gateway(luld=_settings(band_percent=5))
    buyer = ParticipantId("Buyer1")
    gw.ledger.ensure_account(buyer)
    posted = gw.submit(_limit("Buyer1", Side.BUY, 110, 1, 1))
    assert posted.order is not None
    assert posted.order.price == 105

    gw.luld.reference_price = 110.0
    gw.luld.lower_band, gw.luld.upper_band = compute_bands(110, 5, 1)
    gw.luld.sync_resting(gw.book)
    restored = gw.book.get(posted.order.order_id)
    assert restored is not None
    assert restored.price == 110
    assert restored.limit_price == 110
    assert restored.arrival_sequence == posted.order.arrival_sequence


def test_incoming_far_side_limit_is_repriced_to_the_band() -> None:
    gw = _gateway()
    gw.ledger.ensure_account(ParticipantId("Buyer1"))
    gw.ledger.ensure_account(ParticipantId("Seller1"), position=10)

    bid = gw.submit(_limit("Buyer1", Side.BUY, 90, 2, 1))
    ask = gw.submit(_limit("Seller1", Side.SELL, 110, 2, 2))
    assert bid.order is not None and ask.order is not None
    assert bid.order.price == 95
    assert bid.order.limit_price == 90
    assert ask.order.price == 105
    assert ask.order.limit_price == 110
    assert gw.book.best_bid() == 95
    assert gw.book.best_ask() == 105


def test_resting_far_side_limit_stays_after_band_move() -> None:
    gw = _gateway()
    gw.ledger.ensure_account(ParticipantId("Buyer1"))
    posted = gw.submit(_limit("Buyer1", Side.BUY, 100, 1, 1))
    assert posted.order is not None
    arrival = posted.order.arrival_sequence

    gw.luld.reference_price = 110.0
    gw.luld.lower_band, gw.luld.upper_band = compute_bands(110, 5, 1)
    gw.luld.sync_resting(gw.book)
    left = gw.book.get(posted.order.order_id)
    assert left is not None
    assert left.price == 100
    assert left.arrival_sequence == arrival
    assert gw.book.best_bid() == 100


def test_resting_through_band_limit_is_repriced_after_band_shift() -> None:
    buy_gw = _gateway()
    buy_gw.ledger.ensure_account(ParticipantId("Buyer1"))
    buy = buy_gw.submit(_limit("Buyer1", Side.BUY, 110, 1, 1))
    assert buy.order is not None
    assert buy.order.price == 105
    buy_arrival = buy.order.arrival_sequence

    buy_gw.luld.reference_price = 100.0
    buy_gw.luld.lower_band, buy_gw.luld.upper_band = 96, 100
    buy_gw.luld.sync_resting(buy_gw.book)
    moved_buy = buy_gw.book.get(buy.order.order_id)
    assert moved_buy is not None
    assert moved_buy.price == 100
    assert moved_buy.arrival_sequence == buy_arrival
    assert buy_gw.book.best_bid() == 100

    sell_gw = _gateway()
    sell_gw.ledger.ensure_account(ParticipantId("Seller1"), position=10)
    sell = sell_gw.submit(_limit("Seller1", Side.SELL, 90, 1, 1))
    assert sell.order is not None
    assert sell.order.price == 95
    sell_arrival = sell.order.arrival_sequence

    sell_gw.luld.reference_price = 100.0
    sell_gw.luld.lower_band, sell_gw.luld.upper_band = 96, 100
    sell_gw.luld.sync_resting(sell_gw.book)
    moved_sell = sell_gw.book.get(sell.order.order_id)
    assert moved_sell is not None
    assert moved_sell.price == 96
    assert moved_sell.arrival_sequence == sell_arrival
    assert sell_gw.book.best_ask() == 96


def test_market_order_stops_outside_band_and_cancels_residual() -> None:
    gw = _gateway()
    seller = ParticipantId("Seller1")
    buyer = ParticipantId("Buyer1")
    gw.ledger.ensure_account(seller, position=10)
    gw.ledger.ensure_account(buyer)
    gw.submit(_limit("Seller1", Side.SELL, 104, 2, 1))
    outside = gw.submit(_limit("Seller1", Side.SELL, 105, 2, 2))
    assert outside.order is not None

    gw.luld.reference_price = 100.0
    gw.luld.lower_band, gw.luld.upper_band = 95, 104
    gw.luld.sync_resting(gw.book)
    left = gw.book.get(outside.order.order_id)
    assert left is not None
    assert left.price == 105

    result = gw.submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.MARKET,
            quantity=4,
            simulated_timestamp=3,
        )
    )
    assert result.order is not None
    assert result.order.executed_quantity == 2
    assert result.order.status is OrderStatus.PARTIALLY_FILLED
    assert gw.book.best_ask() == 105


def test_limit_state_starts_on_upper_band_bid_and_ends_when_quotes_leave() -> None:
    gw = _gateway()
    gw.ledger.ensure_account(ParticipantId("Buyer1"))
    gw.ledger.ensure_account(ParticipantId("Seller1"), position=5)
    posted = gw.submit(_limit("Buyer1", Side.BUY, 105, 2, 1))
    assert gw.luld.in_limit_state is True
    assert posted.order is not None
    gw.cancel(ParticipantId("Buyer1"), posted.order.order_id, simulated_timestamp=2)
    assert gw.luld.in_limit_state is False


def test_full_limit_state_pauses_then_uses_five_minute_average() -> None:
    gw = _gateway(luld=_settings(limit_state_seconds=15, pause_seconds=300))
    gw.ledger.ensure_account(ParticipantId("Buyer1"))
    gw.ledger.ensure_account(ParticipantId("Seller1"), position=5)
    gw.submit(_limit("Buyer1", Side.BUY, 105, 2, 0))
    assert gw.luld.in_limit_state is True

    gw.advance_time(15_000)
    assert gw.luld.paused is True
    resting_before = len(gw.book)
    paused_submit = gw.submit(_limit("Seller1", Side.SELL, 100, 1, 15_001))
    assert paused_submit.accepted is True
    assert paused_submit.order is not None
    assert paused_submit.order.status is OrderStatus.CANCELLED
    assert len(gw.book) == resting_before

    gw.advance_time(15_000 + 300_000)
    assert gw.luld.paused is False
    # No trade in the window, so the reference stays constant.
    assert gw.luld.reference_price == 100


def test_no_trade_in_window_keeps_reference_constant() -> None:
    gw = _gateway()
    gw.advance_time(300_001)
    assert gw.luld.reference_price == 100


def test_ordinary_update_requires_one_percent_and_thirty_seconds() -> None:
    gw = _gateway()
    gw.ledger.ensure_account(ParticipantId("Buyer1"))
    gw.ledger.ensure_account(ParticipantId("Seller1"), position=20)
    gw.submit(_limit("Seller1", Side.SELL, 104, 1, 1))
    gw.submit(_limit("Buyer1", Side.BUY, 104, 1, 2))
    gw.advance_time(29_000)
    assert gw.luld.reference_price == 100
    # 104 is a 4% move, but the reference must last 30 seconds.
    gw.advance_time(30_000)
    assert gw.luld.reference_price == 104
