"""A consumer can rebuild the book from a snapshot plus updates."""

from __future__ import annotations

from dataclasses import replace

from market.config import ScenarioConfig, default_participant_settings
from market.gateway import OrderRequest
from market.market_data import (
    IncrementalUpdate,
    MarketSnapshot,
    rebuild_book,
    resting_fingerprint,
)
from market.models import OrderType, ParticipantId, Side
from market.runner import SimulationRunner, WakeContext


def _short_scenario(**overrides: object) -> ScenarioConfig:
    base = ScenarioConfig(
        random_seed=7,
        starting_price=100,
        session_length_ms=500,
        snapshot_clock_cycles_release=3,
        participant_settings=default_participant_settings(),
    )
    return replace(base, **overrides) if overrides else base  # type: ignore[arg-type]


def test_full_feed_rebuild_matches_final_book() -> None:
    runner = SimulationRunner(
        _short_scenario(session_length_ms=30, snapshot_clock_cycles_release=5)
    )
    seller = ParticipantId("Maker1")
    buyer = ParticipantId("Taker1")
    runner.ensure_account(seller, position=50)
    runner.ensure_account(buyer)
    for i, price in enumerate((100, 101, 102)):
        runner.enqueue_submit(
            OrderRequest(
                participant_id=seller,
                side=Side.SELL,
                order_type=OrderType.LIMIT,
                quantity=5,
                price=price,
                simulated_timestamp=i,
            )
        )
    runner.enqueue_submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=7,
            price=101,
            simulated_timestamp=5,
        )
    )
    result = runner.run()

    snapshots = [m for m in result.market_data if isinstance(m, MarketSnapshot)]
    increments = [m for m in result.market_data if isinstance(m, IncrementalUpdate)]
    assert snapshots
    assert increments
    start = snapshots[0]
    assert start.clock_cycle == 0
    updates = [m for m in increments if m.sequence > start.sequence]
    rebuilt = rebuild_book(start, updates)
    assert resting_fingerprint(rebuilt) == resting_fingerprint(runner.book)
    assert result.metrics.accounts_reconcile


def test_on_demand_and_periodic_snapshots() -> None:
    runner = SimulationRunner(
        _short_scenario(session_length_ms=25, snapshot_clock_cycles_release=5)
    )
    seller = ParticipantId("Seller1")
    runner.ensure_account(seller, position=10)
    for t in range(8):
        runner.enqueue_submit(
            OrderRequest(
                participant_id=seller,
                side=Side.SELL,
                order_type=OrderType.LIMIT,
                quantity=1,
                price=100 + t,
                simulated_timestamp=t,
            )
        )
    result = runner.run()
    snapshots = [m for m in result.market_data if isinstance(m, MarketSnapshot)]
    assert snapshots[0].clock_cycle == 0
    assert any(s.clock_cycle == 5 for s in snapshots)
    assert result.metrics.snapshot_count >= 2


def test_cancel_is_reflected_in_rebuild() -> None:
    runner = SimulationRunner(
        _short_scenario(session_length_ms=20, snapshot_clock_cycles_release=10)
    )
    order_id_holder: dict[str, object] = {}

    class Canceller:
        participant_id = ParticipantId("Canceller1")

        def on_wake(self, context: WakeContext) -> None:
            if context.simulated_timestamp == 0:
                result = context.submit(
                    side=Side.SELL,
                    order_type=OrderType.LIMIT,
                    quantity=2,
                    price=105,
                )
                assert result.accepted and result.order is not None
                order_id_holder["id"] = result.order.order_id
                context.schedule_wake(1)
                return
            context.cancel(order_id_holder["id"])  # type: ignore[arg-type]

    runner.register(Canceller(), position=10)
    runner.schedule_wake(ParticipantId("Canceller1"), 0)
    result = runner.run()
    start = next(m for m in result.market_data if isinstance(m, MarketSnapshot))
    updates = [
        m
        for m in result.market_data
        if isinstance(m, IncrementalUpdate) and m.sequence > start.sequence
    ]
    rebuilt = rebuild_book(start, updates)
    assert resting_fingerprint(rebuilt) == resting_fingerprint(runner.book)
    assert order_id_holder["id"] not in runner.book
    assert result.metrics.cancel_events >= 1
