"""Milestone 2.1: multi-participant config, placeholder agents, scripted fallback."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from market.config import (
    ConfigError,
    default_scenario_dir,
    load_exchange_settings,
    load_scenario,
)
from market.runner import RunnerError, SimulationRunner
from market.scheduler import HistoryWake


MULTI_SCENARIO = default_scenario_dir() / "multi_placeholder.yaml"


def _wake_order(result) -> tuple[tuple[int, str], ...]:
    return tuple(
        (row.simulated_timestamp, str(row.participant_id))
        for row in result.history
        if isinstance(row, HistoryWake)
    )


def test_multi_participant_config_loads_and_registers() -> None:
    scenario = load_scenario(MULTI_SCENARIO)
    assert len(scenario.participants) > 3
    names = {spec.strategy_name for spec in scenario.participants}
    assert names == {"placeholder_bid", "placeholder_ask"}
    assert scenario.participant_settings is None

    account_paths = [spec.account.source_path for spec in scenario.participants]
    assert len(account_paths) == len(scenario.participants)
    assert len({path.resolve() for path in account_paths}) == len(account_paths)
    for spec, path in zip(scenario.participants, account_paths, strict=True):
        assert path.is_file()
        assert spec.participant_id == f"{spec.strategy_name}{spec.instance}"

    runner = SimulationRunner(scenario)
    runner.register_configured_participants()
    defaults = load_exchange_settings().accounts
    for spec in scenario.participants:
        account = runner.ledger.get(spec.participant_id)
        assert account is not None
        assert spec.account.starting_cash == defaults.starting_cash
        assert spec.account.buying_power_ratio == defaults.buying_power_ratio
        assert spec.account.short_sales is defaults.short_sales
        assert account.starting_cash == spec.account.starting_cash
        assert account.starting_position == spec.account.starting_position
        participant = runner._participants[spec.participant_id]
        assert hasattr(participant, "agent")


def test_account_yaml_override_changes_that_participant_only(tmp_path: Path) -> None:
    scenario_dir = tmp_path / "configs"
    accounts_dir = scenario_dir / "accounts"
    accounts_dir.mkdir(parents=True)
    source_dir = default_scenario_dir()
    scenario_dir.joinpath("multi_placeholder.yaml").write_text(
        (source_dir / "multi_placeholder.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    for name in (
        "placeholder_bid1.yaml",
        "placeholder_bid2.yaml",
        "placeholder_ask1.yaml",
        "placeholder_ask2.yaml",
    ):
        accounts_dir.joinpath(name).write_text(
            (source_dir / "accounts" / name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    accounts_dir.joinpath("placeholder_bid2.yaml").write_text(
        "starting_cash: 250000\nstarting_position: 7\n",
        encoding="utf-8",
    )

    scenario = load_scenario(scenario_dir / "multi_placeholder.yaml")
    by_id = {spec.participant_id: spec for spec in scenario.participants}
    defaults = load_exchange_settings().accounts
    assert by_id["placeholder_bid1"].account.starting_cash == defaults.starting_cash
    assert by_id["placeholder_bid2"].account.starting_cash == 250_000
    assert by_id["placeholder_bid2"].account.starting_position == 7

    runner = SimulationRunner(scenario)
    runner.register_configured_participants()
    bid1 = runner.ledger.get("placeholder_bid1")
    bid2 = runner.ledger.get("placeholder_bid2")
    assert bid1 is not None and bid2 is not None
    assert bid1.starting_cash == defaults.starting_cash
    assert bid2.starting_cash == 250_000
    assert bid2.starting_position == 7


def test_duplicate_participant_ids_fail(tmp_path: Path) -> None:
    path = tmp_path / "dup.yaml"
    account = tmp_path / "account.yaml"
    account.write_text("starting_position: 0\n", encoding="utf-8")
    path.write_text(
        "random_seed: 1\nstarting_price: 100\nsession_length_ms: 20\n"
        "participants:\n"
        "  - strategy_name: placeholder_bid\n"
        "    instance: 1\n"
        "    wake_interval_ms: 10\n"
        f"    account_yaml: {account.name}\n"
        "  - strategy_name: placeholder_bid\n"
        "    instance: 1\n"
        "    wake_interval_ms: 10\n"
        f"    account_yaml: {account.name}\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="duplicate participant placeholder_bid1"):
        load_scenario(path)


def test_scripted_fallback_still_loads_and_registers() -> None:
    scenario = load_scenario(default_scenario_dir() / "baseline.yaml")
    assert scenario.participants == ()
    assert scenario.participant_settings is not None
    runner = SimulationRunner(replace(scenario, session_length_ms=20))
    runner.register_scenario_participants()
    for participant_id in ("Buyer1", "Seller1", "Noise1"):
        assert runner.ledger.get(participant_id) is not None


def test_same_seed_reproduces_wake_order() -> None:
    scenario = load_scenario(MULTI_SCENARIO)

    def once():
        runner = SimulationRunner(scenario)
        runner.register_configured_participants()
        return runner.run()

    first = once()
    second = once()
    assert _wake_order(first) == _wake_order(second)
    assert _wake_order(first)
    assert first.history == second.history


def test_short_multi_participant_run_finishes() -> None:
    scenario = replace(load_scenario(MULTI_SCENARIO), session_length_ms=200)
    runner = SimulationRunner(scenario)
    runner.register_scenario_participants()
    result = runner.run()
    assert result.metrics.wake_count > 0
    assert result.metrics.accounts_reconcile
    assert runner.ledger.get("placeholder_bid1") is not None
    assert runner.ledger.get("placeholder_ask2") is not None


def test_register_configured_requires_the_participant_list() -> None:
    scenario = load_scenario(default_scenario_dir() / "baseline.yaml")
    runner = SimulationRunner(replace(scenario, session_length_ms=20))
    with pytest.raises(RunnerError, match="no multi-participant list"):
        runner.register_configured_participants()
