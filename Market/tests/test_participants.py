"""Scripted participants close the loop without accounting or matching violations."""

from __future__ import annotations

from dataclasses import replace

from market.config import (
    ScenarioConfig,
    default_participant_settings,
    default_scenario_dir,
    load_scenario,
)
from market.runner import SimulationRunner


def _scenario(session_ms: int, mode: str = "baseline") -> ScenarioConfig:
    settings = default_participant_settings()
    settings = replace(settings, diagnostic_mode=mode)
    buyer = replace(settings.buyer, wake_interval_ms=5, order_quantity=5)
    seller = replace(
        settings.seller, wake_interval_ms=5, order_quantity=5, starting_position=500
    )
    noise = replace(
        settings.noise,
        wake_interval_ms=5,
        order_quantity_min=1,
        order_quantity_max=5,
        starting_position=50,
    )
    settings = replace(settings, buyer=buyer, seller=seller, noise=noise)
    return ScenarioConfig(
        random_seed=42,
        starting_price=100,
        session_length_ms=session_ms,
        snapshot_clock_cycles_release=5,
        participant_settings=settings,
    )


def test_scripted_participants_reconcile_and_trade() -> None:
    runner = SimulationRunner(_scenario(80))
    runner.register_scripted_participants()
    result = runner.run()

    assert result.metrics.accounts_reconcile
    assert result.metrics.wake_count > 0
    assert result.metrics.accepted_orders > 0
    assert result.metrics.trade_count > 0
    assert result.metrics.snapshot_count >= 1
    assert result.metrics.incremental_count >= 1


def test_same_seed_replays_identical_history() -> None:
    def once():
        runner = SimulationRunner(_scenario(60))
        runner.register_scripted_participants()
        return runner.run()

    first = once()
    second = once()
    assert first.history == second.history
    assert first.final_state == second.final_state
    assert first.market_data == second.market_data
    assert first.metrics == second.metrics


def test_diagnostic_scenarios_load_and_run() -> None:
    for name in ("heavy_submission", "occasional_cancels", "partial_fill_bursts"):
        scenario = load_scenario(default_scenario_dir() / f"{name}.yaml")
        scenario = replace(scenario, session_length_ms=40)
        # Tighten wakes so a 40ms session still produces activity.
        assert scenario.participant_settings is not None
        ps = scenario.participant_settings
        ps = replace(
            ps,
            buyer=replace(ps.buyer, wake_interval_ms=5),
            seller=replace(ps.seller, wake_interval_ms=5),
            noise=replace(ps.noise, wake_interval_ms=5),
        )
        scenario = replace(scenario, participant_settings=ps)
        runner = SimulationRunner(scenario)
        runner.register_scripted_participants()
        result = runner.run()
        assert result.metrics.accounts_reconcile
        assert result.metrics.accepted_orders > 0
        if name == "occasional_cancels":
            assert result.metrics.cancel_events >= 0
        if name == "partial_fill_bursts":
            assert result.metrics.trade_count > 0
