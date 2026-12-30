"""Shared invariant checker passes a valid run and fails each hand-built violation."""

from __future__ import annotations

from collections import deque
from dataclasses import replace

from market.config import (
    ScenarioConfig,
    default_participant_settings,
    default_scenario_dir,
    load_scenario,
)
from market.gateway import OrderRequest
from market.invariants import CHECKED_INVARIANTS, check_run
from market.market_data import IncrementalUpdate
from market.models import EventType, OrderId, OrderType, ParticipantId, Side
from market.runner import RunResult, SimulationRunner
from market.scheduler import HistoryEvent


def _short_runner() -> tuple[SimulationRunner, RunResult]:
    settings = default_participant_settings()
    settings = replace(
        settings,
        buyer=replace(settings.buyer, wake_interval_ms=5, order_quantity=5),
        seller=replace(
            settings.seller,
            wake_interval_ms=5,
            order_quantity=5,
            starting_position=200,
        ),
        noise=replace(
            settings.noise,
            wake_interval_ms=5,
            order_quantity_min=1,
            order_quantity_max=5,
            starting_position=40,
        ),
    )
    runner = SimulationRunner(
        ScenarioConfig(
            random_seed=11,
            starting_price=100,
            session_length_ms=40,
            snapshot_clock_cycles_release=4,
            participant_settings=settings,
        )
    )
    runner.register_scripted_participants()
    return runner, runner.run()


def _scripted_book_runner() -> tuple[SimulationRunner, RunResult]:
    runner = SimulationRunner(
        ScenarioConfig(
            random_seed=3,
            starting_price=100,
            session_length_ms=20,
            snapshot_clock_cycles_release=5,
        )
    )
    buyer = ParticipantId("Buyer1")
    seller = ParticipantId("Seller1")
    runner.ensure_account(buyer)
    runner.ensure_account(seller, position=20)
    runner.enqueue_submit(
        OrderRequest(buyer, Side.BUY, OrderType.LIMIT, 5, 0, 99)
    )
    runner.enqueue_submit(
        OrderRequest(seller, Side.SELL, OrderType.LIMIT, 5, 1, 101)
    )
    runner.enqueue_cancel(
        buyer,
        OrderId(f"{buyer}|{runner.gateway.symbol}|0|1"),
        simulated_timestamp=2,
    )
    runner.enqueue_cancel(
        buyer,
        OrderId(f"{buyer}|{runner.gateway.symbol}|0|1"),
        simulated_timestamp=3,
    )
    runner.enqueue_submit(
        OrderRequest(
            ParticipantId("Buyer2"),
            Side.BUY,
            OrderType.LIMIT,
            1,
            4,
            0,
        )
    )
    return runner, runner.run()


def _replace_history(
    result: RunResult, history: tuple
) -> RunResult:
    return replace(result, history=history)


def _mutate_event(
    result: RunResult, event_type: EventType, **changes: object
) -> RunResult:
    history = []
    changed = False
    for row in result.history:
        if (
            not changed
            and isinstance(row, HistoryEvent)
            and row.event_type is event_type
        ):
            payload = dict(row.payload)
            payload.update(changes)
            history.append(replace(row, payload=tuple(sorted(payload.items()))))
            changed = True
        else:
            history.append(row)
    return _replace_history(result, tuple(history))


def test_checked_invariants_are_named() -> None:
    assert len(CHECKED_INVARIANTS) == 16
    assert len(set(CHECKED_INVARIANTS)) == 16


def test_valid_short_run_passes_checker() -> None:
    runner, result = _short_runner()
    report = check_run(runner, result)
    assert report.ok, report.failures


def test_valid_scripted_cancel_run_passes_checker() -> None:
    runner, result = _scripted_book_runner()
    report = check_run(runner, result)
    assert report.ok, report.failures


def test_partial_fill_then_cancel_passes_checker() -> None:
    scenario = replace(
        load_scenario(default_scenario_dir() / "occasional_cancels.yaml"),
        session_length_ms=1000,
    )
    runner = SimulationRunner(scenario)
    runner.register_scripted_participants()
    result = runner.run()
    report = check_run(runner, result)
    assert report.ok, report.failures


def test_negative_remaining_fails() -> None:
    runner, result = _scripted_book_runner()
    resting = runner.book.resting_orders(Side.SELL)[0]
    resting.remaining_quantity = -1
    report = check_run(runner, result)
    assert "remaining_quantity_non_negative" in report.failed_names()


def test_fill_exceeding_remaining_fails() -> None:
    runner, result = _short_runner()
    mutated = _mutate_event(result, EventType.TRADE_EXECUTED, quantity=10_000)
    report = check_run(runner, mutated)
    assert "fill_quantity_within_remaining" in report.failed_names()


def test_trade_executed_mismatch_fails() -> None:
    runner, result = _short_runner()
    mutated = _mutate_event(result, EventType.TRADE_EXECUTED, quantity=1)
    report = check_run(runner, mutated)
    assert "trade_quantities_reconcile_executed" in report.failed_names()


def test_position_offset_fails() -> None:
    runner, result = _short_runner()
    participant_id = runner.ledger.participant_ids()[0]
    account = runner.ledger.get(participant_id)
    assert account is not None
    account.position += 1
    report = check_run(runner, result)
    assert "position_changes_offset" in report.failed_names()


def test_cash_offset_fails() -> None:
    runner, result = _short_runner()
    participant_id = runner.ledger.participant_ids()[0]
    account = runner.ledger.get(participant_id)
    assert account is not None
    account.cash += 1
    report = check_run(runner, result)
    assert "cash_transfers_offset" in report.failed_names()


def test_rejected_order_on_book_fails() -> None:
    runner, result = _scripted_book_runner()
    rejected = next(
        row
        for row in result.history
        if isinstance(row, HistoryEvent)
        and row.event_type is EventType.ORDER_REJECTED
        and not dict(row.payload).get("cancel")
    )
    rejected_id = dict(rejected.payload)["order_id"]
    live = runner.book.resting_orders(Side.SELL)[0]
    planted = replace(
        live,
        order_id=OrderId(str(rejected_id)),
        arrival_sequence=live.arrival_sequence + 50,
    )
    runner.book.add(planted)
    report = check_run(runner, result)
    assert "rejected_order_leaves_book_unchanged" in report.failed_names()


def test_cancelled_order_still_resting_fails() -> None:
    runner, result = _scripted_book_runner()
    cancelled = next(
        row
        for row in result.history
        if isinstance(row, HistoryEvent) and row.event_type is EventType.CANCEL_ORDER
    )
    order_id = OrderId(str(dict(cancelled.payload)["order_id"]))
    seller_order = runner.book.resting_orders(Side.SELL)[0]
    restored = replace(
        seller_order,
        order_id=order_id,
        side=Side.BUY,
        price=99,
        remaining_quantity=5,
        original_quantity=5,
        executed_quantity=0,
    )
    runner.book.add(restored)
    report = check_run(runner, result)
    assert "cancel_removes_remaining_quantity" in report.failed_names()


def test_repeated_cancel_accepted_fails() -> None:
    runner, result = _scripted_book_runner()
    history = []
    converted = False
    for row in result.history:
        if (
            not converted
            and isinstance(row, HistoryEvent)
            and row.event_type is EventType.ORDER_REJECTED
            and dict(row.payload).get("cancel")
        ):
            payload = dict(row.payload)
            history.append(
                replace(
                    row,
                    event_type=EventType.CANCEL_ORDER,
                    payload=tuple(
                        sorted(
                            {
                                "order_id": payload["order_id"],
                                "participant_id": payload["participant_id"],
                                "remaining_quantity": 5,
                                "status": "cancelled",
                            }.items()
                        )
                    ),
                )
            )
            converted = True
        else:
            history.append(row)
    report = check_run(runner, _replace_history(result, tuple(history)))
    assert "repeated_cancel_is_rejection" in report.failed_names()


def _two_bid_runner() -> tuple[SimulationRunner, RunResult, str, str]:
    runner = SimulationRunner(
        ScenarioConfig(
            random_seed=5,
            starting_price=100,
            session_length_ms=10,
        )
    )
    first = ParticipantId("Buyer1")
    second = ParticipantId("Buyer2")
    runner.ensure_account(first)
    runner.ensure_account(second)
    runner.enqueue_submit(OrderRequest(first, Side.BUY, OrderType.LIMIT, 5, 0, 100))
    runner.enqueue_submit(OrderRequest(second, Side.BUY, OrderType.LIMIT, 5, 1, 100))
    result = runner.run()
    ids = [str(order.order_id) for order in runner.book.resting_orders(Side.BUY)]
    return runner, result, ids[0], ids[1]


def test_quantity_decrease_fifo_loss_fails() -> None:
    runner, result, first_id, second_id = _two_bid_runner()
    reduced = runner.gateway.reduce_quantity(
        ParticipantId("Buyer1"),
        OrderId(first_id),
        2,
        simulated_timestamp=result.simulated_time,
    )
    assert reduced.accepted
    queue = runner.book._bids[100]
    runner.book._bids[100] = deque(reversed(list(queue)))
    report = check_run(runner, result)
    assert "quantity_decrease_keeps_fifo" in report.failed_names()


def test_quantity_increase_keeping_id_fails() -> None:
    runner, result, first_id, _second_id = _two_bid_runner()
    original = runner.book.get(OrderId(first_id))
    assert original is not None
    increased = runner.gateway.modify_quantity(
        ParticipantId("Buyer1"),
        OrderId(first_id),
        8,
        simulated_timestamp=result.simulated_time,
    )
    assert increased.accepted
    original.remaining_quantity = 8
    original.original_quantity = 8
    runner.book.add(original)
    history = list(result.history)
    history.append(
        HistoryEvent(
            event_id="10|900",
            sequence=900,
            event_type=EventType.CANCEL_ORDER,
            simulated_timestamp=10,
            payload=(
                ("order_id", first_id),
                ("participant_id", "Buyer1"),
                ("remaining_quantity", 0),
                ("status", "cancelled"),
            ),
        )
    )
    history.append(
        HistoryEvent(
            event_id="10|901",
            sequence=901,
            event_type=EventType.SUBMIT_ORDER,
            simulated_timestamp=10,
            payload=(
                ("order_type", "limit"),
                ("participant_id", "Buyer1"),
                ("price", 100),
                ("quantity", 8),
                ("side", "buy"),
            ),
        )
    )
    history.append(
        HistoryEvent(
            event_id="10|902",
            sequence=902,
            event_type=EventType.ORDER_ACCEPTED,
            simulated_timestamp=10,
            payload=(
                ("executed_quantity", 0),
                ("order_id", first_id),
                ("participant_id", "Buyer1"),
                ("remaining_quantity", 8),
                ("status", "open"),
            ),
        )
    )
    report = check_run(runner, _replace_history(result, tuple(history)))
    assert "quantity_increase_is_cancel_and_new" in report.failed_names()


def test_crossed_book_fails() -> None:
    runner, result = _scripted_book_runner()
    ask = runner.book.resting_orders(Side.SELL)[0]
    bid = replace(
        ask,
        order_id=OrderId("Cross1|JPM|9|99"),
        participant_id=ParticipantId("Cross1"),
        side=Side.BUY,
        price=ask.price,
        arrival_sequence=99,
    )
    runner.book.add(bid)
    report = check_run(runner, result)
    assert "resting_book_not_crossed" in report.failed_names()


def test_market_residual_resting_fails() -> None:
    runner, result = _scripted_book_runner()
    resting = runner.book.resting_orders(Side.SELL)[0]
    resting.order_type = OrderType.MARKET
    report = check_run(runner, result)
    assert "only_limit_residuals_rest" in report.failed_names()


def test_empty_price_level_fails() -> None:
    runner, result = _scripted_book_runner()
    runner.book._asks[150] = deque()
    report = check_run(runner, result)
    assert "empty_price_levels_absent" in report.failed_names()


def test_ledger_book_mismatch_fails() -> None:
    runner, result = _scripted_book_runner()
    seller = runner.ledger.get(ParticipantId("Seller1"))
    assert seller is not None
    seller.open_orders.clear()
    report = check_run(runner, result)
    assert "ledger_matches_book_and_reserves" in report.failed_names()


def test_feed_rebuild_mismatch_fails() -> None:
    runner, result = _short_runner()
    trimmed = tuple(
        msg for msg in result.market_data if not isinstance(msg, IncrementalUpdate)
    )
    report = check_run(runner, replace(result, market_data=trimmed))
    assert "feed_rebuild_matches_book" in report.failed_names()


def test_luld_price_outside_band_fails() -> None:
    runner, result = _scripted_book_runner()
    resting = runner.book.resting_orders(Side.SELL)[0]
    runner.book.reprice(resting.order_id, runner.gateway.luld.lower_band - 1)
    report = check_run(runner, result)
    assert "luld_working_prices_inside_bands" in report.failed_names()


def test_luld_far_side_resting_price_is_allowed() -> None:
    runner, result = _scripted_book_runner()
    resting = runner.book.resting_orders(Side.SELL)[0]
    runner.book.reprice(resting.order_id, runner.gateway.luld.upper_band + 1)
    report = check_run(runner, result)
    assert "luld_working_prices_inside_bands" not in report.failed_names()
