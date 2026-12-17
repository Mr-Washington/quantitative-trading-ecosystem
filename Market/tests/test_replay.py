"""Replay reproduces the same final state."""

from __future__ import annotations

from dataclasses import replace

from market.config import ScenarioConfig, default_participant_settings
from market.market_data import (
    IncrementalUpdate,
    MarketSnapshot,
    rebuild_book,
    resting_fingerprint,
)
from market.runner import SimulationRunner


def test_replay_reproduces_final_state_and_book_from_feed() -> None:
    settings = default_participant_settings()
    settings = replace(
        settings,
        buyer=replace(settings.buyer, wake_interval_ms=4, order_quantity=4),
        seller=replace(
            settings.seller,
            wake_interval_ms=4,
            order_quantity=4,
            starting_position=200,
        ),
        noise=replace(
            settings.noise,
            wake_interval_ms=4,
            order_quantity_min=1,
            order_quantity_max=4,
            starting_position=40,
        ),
    )
    scenario = ScenarioConfig(
        random_seed=99,
        starting_price=100,
        session_length_ms=50,
        snapshot_clock_cycles_release=4,
        participant_settings=settings,
    )

    def run_once():
        runner = SimulationRunner(scenario)
        runner.register_scripted_participants()
        result = runner.run()
        return result, resting_fingerprint(runner.book)

    first, first_book = run_once()
    second, second_book = run_once()
    assert first.final_state == second.final_state
    assert first_book == second_book
    assert first.metrics.accounts_reconcile

    start = next(m for m in first.market_data if isinstance(m, MarketSnapshot))
    updates = [
        m
        for m in first.market_data
        if isinstance(m, IncrementalUpdate) and m.sequence > start.sequence
    ]
    rebuilt = rebuild_book(start, updates)
    assert resting_fingerprint(rebuilt) == first_book
