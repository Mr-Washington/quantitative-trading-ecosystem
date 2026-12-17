"""Diagnostics produce summaries and plots for a simulated run."""

from __future__ import annotations

from dataclasses import replace

from market.config import ScenarioConfig, default_participant_settings
from market.metrics import write_diagnostic_plots
from market.runner import SimulationRunner


def test_write_diagnostic_plots(tmp_path) -> None:
    settings = default_participant_settings()
    settings = replace(
        settings,
        buyer=replace(settings.buyer, wake_interval_ms=5),
        seller=replace(settings.seller, wake_interval_ms=5, starting_position=100),
        noise=replace(settings.noise, wake_interval_ms=5, starting_position=20),
    )
    runner = SimulationRunner(
        ScenarioConfig(
            random_seed=3,
            starting_price=100,
            session_length_ms=40,
            snapshot_clock_cycles_release=5,
            participant_settings=settings,
        )
    )
    runner.register_scripted_participants()
    result = runner.run()

    paths = write_diagnostic_plots(
        result.market_data,
        result.history,
        tmp_path,
        title_prefix="diag",
    )
    assert len(paths) == 3
    for path in paths:
        assert path.is_file()
        assert path.stat().st_size > 0
    assert result.metrics.trade_count >= 0
    for line in result.metrics.summary_lines():
        assert "=" in line
