"""Project Config/ values are loaded from YAML, not hardcoded in modules."""

from __future__ import annotations

from market.accounts import AccountLedger
from market.config import load_exchange_settings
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
