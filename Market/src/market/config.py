"""Load project defaults from the repo Config/ YAML files.

Rulebook values live in Config/. Scenario-only knobs (for example starting
price) are not defined there and must be supplied by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml


class ConfigError(Exception):
    """Config file missing or invalid."""


@dataclass(frozen=True)
class AccountsSettings:
    starting_cash: int
    buying_power_ratio: int
    short_sales: bool


@dataclass(frozen=True)
class InstrumentSettings:
    symbol: str
    tick_size: int


@dataclass(frozen=True)
class ExchangeSettings:
    """Project-level settings read from Config/."""

    accounts: AccountsSettings
    instrument: InstrumentSettings


def default_config_dir() -> Path:
    """Repo Config/ directory (sibling of Market/)."""
    # market/config.py -> market -> src -> Market -> repo root
    return Path(__file__).resolve().parents[3] / "Config"


def load_exchange_settings(config_dir: Path | None = None) -> ExchangeSettings:
    root = Path(config_dir) if config_dir is not None else default_config_dir()
    if not root.is_dir():
        raise ConfigError(f"config directory not found: {root}")

    accounts_raw = _load_yaml(root / "accounts.yaml")
    instrument_raw = _load_yaml(root / "instrument.yaml")

    try:
        starting_cash = int(accounts_raw["starting_cash"])
        buying_power_ratio = int(accounts_raw["buying_power_ratio"])
        short_sales = bool(accounts_raw["short_sales"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ConfigError(f"invalid accounts.yaml: {exc}") from exc

    try:
        symbol = str(instrument_raw["symbol"])
        tick_size = int(instrument_raw["tick_size"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ConfigError(f"invalid instrument.yaml: {exc}") from exc

    if starting_cash < 0:
        raise ConfigError("starting_cash cannot be negative")
    if buying_power_ratio <= 0:
        raise ConfigError("buying_power_ratio must be positive")
    if not symbol:
        raise ConfigError("symbol is required")
    if tick_size <= 0:
        raise ConfigError("tick_size must be positive")
    if short_sales:
        raise ConfigError("short_sales must be false in v1")

    return ExchangeSettings(
        accounts=AccountsSettings(
            starting_cash=starting_cash,
            buying_power_ratio=buying_power_ratio,
            short_sales=short_sales,
        ),
        instrument=InstrumentSettings(symbol=symbol, tick_size=tick_size),
    )


def _load_yaml(path: Path) -> dict:
    if not path.is_file():
        raise ConfigError(f"missing config file: {path}")
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise ConfigError(f"config must be a mapping: {path}")
    return data
