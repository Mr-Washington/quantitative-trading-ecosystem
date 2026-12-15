"""Load project defaults from the repo Config/ YAML files.

Rulebook values live in Config/. Scenario knobs (seed, starting price, session
length) live in Market/configs and are loaded by ``load_scenario``.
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


# 10 minutes. Scenario files may override this.
DEFAULT_SESSION_LENGTH_MS = 600_000


@dataclass(frozen=True)
class ScenarioConfig:
    """Run knobs from Market/configs. Participant settings stay unset until Milestone 7."""

    random_seed: int
    starting_price: int
    session_length_ms: int


def default_config_dir() -> Path:
    """Repo Config/ directory (sibling of Market/)."""
    # market/config.py -> market -> src -> Market -> repo root
    return Path(__file__).resolve().parents[3] / "Config"


def default_scenario_dir() -> Path:
    """Market/configs directory (scenario seed, starting price, session length)."""
    return Path(__file__).resolve().parents[2] / "configs"


def load_scenario(path: Path) -> ScenarioConfig:
    """Load seed, starting price, and session length. Other keys are ignored."""
    raw = _load_yaml(Path(path))
    try:
        random_seed = _require_int(raw["random_seed"], "random_seed")
        starting_price = _require_int(raw["starting_price"], "starting_price")
    except KeyError as exc:
        raise ConfigError(f"scenario missing {exc}") from exc

    if "session_length_ms" in raw and raw["session_length_ms"] is not None:
        session_length_ms = _require_int(raw["session_length_ms"], "session_length_ms")
    else:
        session_length_ms = DEFAULT_SESSION_LENGTH_MS

    if starting_price <= 0:
        raise ConfigError("starting_price must be positive")
    if session_length_ms <= 0:
        raise ConfigError("session_length_ms must be positive")

    return ScenarioConfig(
        random_seed=random_seed,
        starting_price=starting_price,
        session_length_ms=session_length_ms,
    )


def _require_int(value: object, name: str) -> int:
    # bool is a subclass of int; reject it so YAML true/false cannot pass as a count.
    if type(value) is not int:
        raise ConfigError(f"{name} must be an integer")
    return value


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
