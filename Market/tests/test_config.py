"""Project Config/ values are loaded from YAML, not hardcoded in modules."""

from __future__ import annotations

import pytest

from market.accounts import AccountLedger
from market.config import (
    ConfigError,
    default_scenario_dir,
    load_exchange_settings,
    load_scenario,
)
from market.gateway import Gateway
from market.matching_engine import MatchingEngine
from market.order_book import OrderBook


def test_load_exchange_settings_matches_config_yaml() -> None:
    settings = load_exchange_settings()

    assert settings.accounts.starting_cash == 1_000_000
    assert settings.accounts.buying_power_ratio == 1
    assert settings.accounts.short_sales is False
    assert settings.instrument.symbol == "JPM"
    assert settings.instrument.tick_size == 1
    assert settings.instrument.luld.enabled is True
    assert settings.instrument.luld.first_reference_price == 100
    assert settings.instrument.luld.limit_state_seconds == 15
    assert settings.instrument.luld.pause_seconds == 300
    assert settings.instrument.luld.reference_window_minutes == 5
    assert settings.instrument.luld.band_percent == 5


def test_ledger_from_config_uses_accounts_yaml() -> None:
    settings = load_exchange_settings()
    ledger = AccountLedger.from_config(starting_price=100, settings=settings)

    assert ledger.starting_cash == settings.accounts.starting_cash
    assert ledger.buying_power_ratio == settings.accounts.buying_power_ratio
    assert ledger.starting_price == 100


def test_gateway_from_config_uses_instrument_yaml() -> None:
    settings = load_exchange_settings()
    ledger = AccountLedger.from_config(starting_price=100, settings=settings)
    gateway = Gateway.from_config(
        OrderBook(), MatchingEngine(), ledger, settings=settings
    )

    assert gateway.symbol == settings.instrument.symbol
    assert gateway.tick_size == settings.instrument.tick_size


def test_diagnostic_scenarios_load_snapshot_and_participant_settings() -> None:
    for name, mode in (
        ("heavy_submission.yaml", "heavy_submission"),
        ("occasional_cancels.yaml", "occasional_cancels"),
        ("partial_fill_bursts.yaml", "partial_fill_bursts"),
    ):
        scenario = load_scenario(default_scenario_dir() / name)
        assert scenario.snapshot_clock_cycles_release == 10
        assert scenario.participant_settings is not None
        assert scenario.participant_settings.diagnostic_mode == mode


def test_participant_settings_reject_unknown_diagnostic_mode(tmp_path) -> None:
    path = tmp_path / "bad_mode.yaml"
    path.write_text(
        "random_seed: 1\nstarting_price: 10\nparticipant_settings:\n"
        "  diagnostic_mode: not_a_mode\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="diagnostic_mode"):
        load_scenario(path)
