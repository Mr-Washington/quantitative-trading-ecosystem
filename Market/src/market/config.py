"""Load project defaults from the repo Config/ YAML files.

Rulebook values live in Config/. Scenario knobs (seed, starting price, session
length, market-data snapshot cadence, participant settings) live in
Market/configs and are loaded by ``load_scenario``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


class ConfigError(Exception):
    """Config file missing or invalid."""


@dataclass(frozen=True)
class AccountsSettings:
    starting_cash: int
    buying_power_ratio: int
    short_sales: bool


@dataclass(frozen=True)
class LuldSettings:
    enabled: bool
    first_reference_price: int
    limit_state_seconds: int
    pause_seconds: int
    reference_window_minutes: int
    band_percent: int


@dataclass(frozen=True)
class InstrumentSettings:
    symbol: str
    tick_size: int
    luld: LuldSettings


@dataclass(frozen=True)
class ExchangeSettings:
    """Project-level settings read from Config/."""

    accounts: AccountsSettings
    instrument: InstrumentSettings


# 10 minutes. Scenario files may override this.
DEFAULT_SESSION_LENGTH_MS = 600_000

# Full-book snapshots every N scheduler clock cycles; otherwise increments.
# Also available on demand. Scenario files may override this.
DEFAULT_SNAPSHOT_CLOCK_CYCLES_RELEASE = 10

# Diagnostic modes for Milestone 8 stress / visualization environments.
DIAGNOSTIC_MODES = frozenset(
    {
        "baseline",
        "heavy_submission",
        "occasional_cancels",
        "partial_fill_bursts",
    }
)


@dataclass(frozen=True)
class BuyerSettings:
    """Scripted buyer knobs. Tuned to exercise the exchange path, not alpha."""

    wake_interval_ms: int
    order_quantity: int
    limit_offset_ticks: int
    starting_cash: int | None


@dataclass(frozen=True)
class SellerSettings:
    """Scripted seller knobs. Starting position funds sells (no short sales)."""

    wake_interval_ms: int
    order_quantity: int
    limit_offset_ticks: int
    starting_position: int
    starting_cash: int | None


@dataclass(frozen=True)
class NoiseTraderSettings:
    """One noise trader. Random side/size within bounds; stresses mixed flow."""

    wake_interval_ms: int
    order_quantity_min: int
    order_quantity_max: int
    side_buy_probability: float
    starting_cash: int | None
    starting_position: int


@dataclass(frozen=True)
class ParticipantSettings:
    """Milestone 7 scripted roles. Replaced by agentic agents in a later project."""

    buyer: BuyerSettings
    seller: SellerSettings
    noise: NoiseTraderSettings
    # baseline | heavy_submission | occasional_cancels | partial_fill_bursts
    diagnostic_mode: str


@dataclass(frozen=True)
class ParticipantAccountConfig:
    """Local account values for one participant. Not a general market rule."""

    starting_cash: int
    starting_position: int
    buying_power_ratio: int
    short_sales: bool
    source_path: Path


@dataclass(frozen=True)
class ParticipantSpec:
    """One configured participant: strategy, instance, wake, and account YAML."""

    strategy_name: str
    instance: int
    participant_id: str
    wake_interval_ms: int
    first_wake_ms: int
    account: ParticipantAccountConfig


@dataclass(frozen=True)
class ScenarioConfig:
    """Run knobs from Market/configs."""

    random_seed: int
    starting_price: int
    session_length_ms: int
    snapshot_clock_cycles_release: int = DEFAULT_SNAPSHOT_CLOCK_CYCLES_RELEASE
    participant_settings: ParticipantSettings | None = None
    # Optional initialization override for the LULD first reference price.
    luld_first_reference_price: int | None = None
    # Multi-participant list. Empty means the scripted buyer/seller/noise fallback.
    participants: tuple[ParticipantSpec, ...] = ()


def default_config_dir() -> Path:
    """Repo Config/ directory (sibling of Market/)."""
    # market/config.py -> market -> src -> Market -> repo root
    return Path(__file__).resolve().parents[3] / "Config"


def default_scenario_dir() -> Path:
    """Market/configs directory (scenario seed, starting price, session length)."""
    return Path(__file__).resolve().parents[2] / "configs"


def default_participant_settings() -> ParticipantSettings:
    """Sensible defaults that exercise matching, cancels, and partial fills."""
    return ParticipantSettings(
        buyer=BuyerSettings(
            wake_interval_ms=100,
            order_quantity=10,
            limit_offset_ticks=0,
            starting_cash=None,
        ),
        seller=SellerSettings(
            wake_interval_ms=100,
            order_quantity=10,
            limit_offset_ticks=0,
            starting_position=10_000,
            starting_cash=None,
        ),
        noise=NoiseTraderSettings(
            wake_interval_ms=50,
            order_quantity_min=1,
            order_quantity_max=20,
            side_buy_probability=0.5,
            starting_cash=None,
            starting_position=1_000,
        ),
        diagnostic_mode="baseline",
    )


def load_scenario(path: Path) -> ScenarioConfig:
    """Load scenario knobs. Omitted keys use documented defaults."""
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

    if (
        "snapshot_clock_cycles_release" in raw
        and raw["snapshot_clock_cycles_release"] is not None
    ):
        snapshot_clock_cycles_release = _require_int(
            raw["snapshot_clock_cycles_release"], "snapshot_clock_cycles_release"
        )
    else:
        snapshot_clock_cycles_release = DEFAULT_SNAPSHOT_CLOCK_CYCLES_RELEASE

    if starting_price <= 0:
        raise ConfigError("starting_price must be positive")
    if session_length_ms <= 0:
        raise ConfigError("session_length_ms must be positive")
    if snapshot_clock_cycles_release <= 0:
        raise ConfigError("snapshot_clock_cycles_release must be positive")

    if raw.get("participants") is not None and raw.get("participant_settings") is not None:
        raise ConfigError(
            "scenario cannot set both participants and participant_settings"
        )

    participant_settings = None
    participants: tuple[ParticipantSpec, ...] = ()
    if raw.get("participants") is not None:
        participants = _load_participants(raw.get("participants"), Path(path).parent)
    else:
        participant_settings = _load_participant_settings(raw.get("participant_settings"))

    luld_first_reference_price = None
    if (
        "luld_first_reference_price" in raw
        and raw["luld_first_reference_price"] is not None
    ):
        luld_first_reference_price = _require_int(
            raw["luld_first_reference_price"], "luld_first_reference_price"
        )
        if luld_first_reference_price <= 0:
            raise ConfigError("luld_first_reference_price must be positive")

    return ScenarioConfig(
        random_seed=random_seed,
        starting_price=starting_price,
        session_length_ms=session_length_ms,
        snapshot_clock_cycles_release=snapshot_clock_cycles_release,
        participant_settings=participant_settings,
        luld_first_reference_price=luld_first_reference_price,
        participants=participants,
    )


PLACEHOLDER_STRATEGIES = frozenset({"placeholder_bid", "placeholder_ask"})


def participant_id_for(strategy_name: str, instance: int) -> str:
    """Decided participant ID format: {strategy_name}{n}."""
    return f"{strategy_name}{instance}"


def load_participant_account(
    path: Path, defaults: AccountsSettings | None = None
) -> ParticipantAccountConfig:
    """Load one participant account YAML. Omitted keys use Config/accounts.yaml."""
    loaded_defaults = defaults if defaults is not None else load_exchange_settings().accounts
    account_path = Path(path)
    if not account_path.is_file():
        raise ConfigError(f"missing participant account YAML: {account_path}")
    with account_path.open(encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError(f"participant account YAML must be a mapping: {account_path}")

    starting_cash = loaded_defaults.starting_cash
    if "starting_cash" in raw and raw["starting_cash"] is not None:
        starting_cash = _require_int(raw["starting_cash"], "starting_cash")
    starting_position = 0
    if "starting_position" in raw and raw["starting_position"] is not None:
        starting_position = _require_int(raw["starting_position"], "starting_position")
    buying_power_ratio = loaded_defaults.buying_power_ratio
    if "buying_power_ratio" in raw and raw["buying_power_ratio"] is not None:
        buying_power_ratio = _require_int(raw["buying_power_ratio"], "buying_power_ratio")
    short_sales = loaded_defaults.short_sales
    if "short_sales" in raw and raw["short_sales"] is not None:
        if type(raw["short_sales"]) is not bool:
            raise ConfigError("short_sales must be a boolean")
        short_sales = raw["short_sales"]

    if starting_cash < 0:
        raise ConfigError("starting_cash cannot be negative")
    if starting_position < 0:
        raise ConfigError("starting_position cannot be negative")
    if buying_power_ratio <= 0:
        raise ConfigError("buying_power_ratio must be positive")
    if short_sales:
        raise ConfigError("short_sales must be false in v1")

    return ParticipantAccountConfig(
        starting_cash=starting_cash,
        starting_position=starting_position,
        buying_power_ratio=buying_power_ratio,
        short_sales=short_sales,
        source_path=account_path,
    )


def _load_participants(raw: object, scenario_dir: Path) -> tuple[ParticipantSpec, ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError("participants must be a non-empty list")
    defaults = load_exchange_settings().accounts
    specs: list[ParticipantSpec] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ConfigError(f"participants[{index}] must be a mapping")
        strategy_name = item.get("strategy_name")
        if not isinstance(strategy_name, str) or not strategy_name:
            raise ConfigError(f"participants[{index}].strategy_name must be a string")
        if strategy_name not in PLACEHOLDER_STRATEGIES:
            allowed = ", ".join(sorted(PLACEHOLDER_STRATEGIES))
            raise ConfigError(
                f"participants[{index}].strategy_name must be one of: {allowed}"
            )
        instance = _require_int(item.get("instance"), f"participants[{index}].instance")
        if instance <= 0:
            raise ConfigError(f"participants[{index}].instance must be positive")
        participant_id = participant_id_for(strategy_name, instance)
        if participant_id in seen:
            raise ConfigError(f"duplicate participant {participant_id}")
        seen.add(participant_id)

        wake_interval_ms = _require_int(
            item.get("wake_interval_ms"), f"participants[{index}].wake_interval_ms"
        )
        if wake_interval_ms <= 0:
            raise ConfigError(f"participants[{index}].wake_interval_ms must be positive")
        first_wake_ms = 0
        if "first_wake_ms" in item and item["first_wake_ms"] is not None:
            first_wake_ms = _require_int(
                item["first_wake_ms"], f"participants[{index}].first_wake_ms"
            )
        if first_wake_ms < 0:
            raise ConfigError(f"participants[{index}].first_wake_ms cannot be negative")

        account_yaml = item.get("account_yaml")
        if not isinstance(account_yaml, str) or not account_yaml:
            raise ConfigError(f"participants[{index}].account_yaml must be a path")
        account_path = Path(account_yaml)
        if not account_path.is_absolute():
            account_path = scenario_dir / account_path
        account = load_participant_account(account_path, defaults)
        specs.append(
            ParticipantSpec(
                strategy_name=strategy_name,
                instance=instance,
                participant_id=participant_id,
                wake_interval_ms=wake_interval_ms,
                first_wake_ms=first_wake_ms,
                account=account,
            )
        )
    return tuple(specs)


def _load_participant_settings(raw: object | None) -> ParticipantSettings:
    defaults = default_participant_settings()
    if raw is None:
        return defaults
    if not isinstance(raw, dict):
        raise ConfigError("participant_settings must be a mapping")

    diagnostic_mode = raw.get("diagnostic_mode", defaults.diagnostic_mode)
    if not isinstance(diagnostic_mode, str):
        raise ConfigError("diagnostic_mode must be a string")
    if diagnostic_mode not in DIAGNOSTIC_MODES:
        allowed = ", ".join(sorted(DIAGNOSTIC_MODES))
        raise ConfigError(f"diagnostic_mode must be one of: {allowed}")

    return ParticipantSettings(
        buyer=_load_buyer(raw.get("buyer"), defaults.buyer),
        seller=_load_seller(raw.get("seller"), defaults.seller),
        noise=_load_noise(raw.get("noise"), defaults.noise),
        diagnostic_mode=diagnostic_mode,
    )


def _load_buyer(raw: object | None, defaults: BuyerSettings) -> BuyerSettings:
    data = _role_mapping(raw, "buyer")
    return BuyerSettings(
        wake_interval_ms=_optional_positive_int(
            data, "wake_interval_ms", defaults.wake_interval_ms, "buyer"
        ),
        order_quantity=_optional_positive_int(
            data, "order_quantity", defaults.order_quantity, "buyer"
        ),
        limit_offset_ticks=_optional_non_negative_int(
            data, "limit_offset_ticks", defaults.limit_offset_ticks, "buyer"
        ),
        starting_cash=_optional_nullable_non_negative_int(
            data, "starting_cash", defaults.starting_cash, "buyer"
        ),
    )


def _load_seller(raw: object | None, defaults: SellerSettings) -> SellerSettings:
    data = _role_mapping(raw, "seller")
    return SellerSettings(
        wake_interval_ms=_optional_positive_int(
            data, "wake_interval_ms", defaults.wake_interval_ms, "seller"
        ),
        order_quantity=_optional_positive_int(
            data, "order_quantity", defaults.order_quantity, "seller"
        ),
        limit_offset_ticks=_optional_non_negative_int(
            data, "limit_offset_ticks", defaults.limit_offset_ticks, "seller"
        ),
        starting_position=_optional_positive_int(
            data, "starting_position", defaults.starting_position, "seller"
        ),
        starting_cash=_optional_nullable_non_negative_int(
            data, "starting_cash", defaults.starting_cash, "seller"
        ),
    )


def _load_noise(raw: object | None, defaults: NoiseTraderSettings) -> NoiseTraderSettings:
    data = _role_mapping(raw, "noise")
    qty_min = _optional_positive_int(
        data, "order_quantity_min", defaults.order_quantity_min, "noise"
    )
    qty_max = _optional_positive_int(
        data, "order_quantity_max", defaults.order_quantity_max, "noise"
    )
    if qty_min > qty_max:
        raise ConfigError("noise.order_quantity_min cannot exceed order_quantity_max")

    if "side_buy_probability" in data and data["side_buy_probability"] is not None:
        prob = data["side_buy_probability"]
        if type(prob) not in (int, float) or isinstance(prob, bool):
            raise ConfigError("noise.side_buy_probability must be a number")
        side_buy_probability = float(prob)
    else:
        side_buy_probability = defaults.side_buy_probability
    if not 0.0 <= side_buy_probability <= 1.0:
        raise ConfigError("noise.side_buy_probability must be in [0, 1]")

    return NoiseTraderSettings(
        wake_interval_ms=_optional_positive_int(
            data, "wake_interval_ms", defaults.wake_interval_ms, "noise"
        ),
        order_quantity_min=qty_min,
        order_quantity_max=qty_max,
        side_buy_probability=side_buy_probability,
        starting_cash=_optional_nullable_non_negative_int(
            data, "starting_cash", defaults.starting_cash, "noise"
        ),
        starting_position=_optional_non_negative_int(
            data, "starting_position", defaults.starting_position, "noise"
        ),
    )


def _role_mapping(raw: object | None, role: str) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(f"participant_settings.{role} must be a mapping")
    return raw


def _optional_positive_int(
    data: dict[str, Any], key: str, default: int, role: str
) -> int:
    if key not in data or data[key] is None:
        return default
    value = _require_int(data[key], f"{role}.{key}")
    if value <= 0:
        raise ConfigError(f"{role}.{key} must be positive")
    return value


def _optional_non_negative_int(
    data: dict[str, Any], key: str, default: int, role: str
) -> int:
    if key not in data or data[key] is None:
        return default
    value = _require_int(data[key], f"{role}.{key}")
    if value < 0:
        raise ConfigError(f"{role}.{key} cannot be negative")
    return value


def _optional_nullable_non_negative_int(
    data: dict[str, Any], key: str, default: int | None, role: str
) -> int | None:
    if key not in data:
        return default
    if data[key] is None:
        return None
    value = _require_int(data[key], f"{role}.{key}")
    if value < 0:
        raise ConfigError(f"{role}.{key} cannot be negative")
    return value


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

    luld = _load_luld(instrument_raw.get("luld"))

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
        instrument=InstrumentSettings(symbol=symbol, tick_size=tick_size, luld=luld),
    )


def _load_luld(raw: object | None) -> LuldSettings:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("instrument luld must be a mapping")
    enabled = raw.get("enabled", True)
    if type(enabled) is not bool:
        raise ConfigError("luld.enabled must be a boolean")
    first_reference_price = _luld_positive_int(raw, "first_reference_price", 100)
    limit_state_seconds = _luld_positive_int(raw, "limit_state_seconds", 15)
    pause_seconds = _luld_positive_int(raw, "pause_seconds", 300)
    reference_window_minutes = _luld_positive_int(raw, "reference_window_minutes", 5)
    band_percent = _luld_positive_int(raw, "band_percent", 5)
    return LuldSettings(
        enabled=enabled,
        first_reference_price=first_reference_price,
        limit_state_seconds=limit_state_seconds,
        pause_seconds=pause_seconds,
        reference_window_minutes=reference_window_minutes,
        band_percent=band_percent,
    )


def _luld_positive_int(raw: dict, key: str, default: int) -> int:
    if key not in raw or raw[key] is None:
        return default
    value = raw[key]
    if type(value) is not int:
        raise ConfigError(f"luld.{key} must be an integer")
    if value <= 0:
        raise ConfigError(f"luld.{key} must be positive")
    return value


def _load_yaml(path: Path) -> dict:
    if not path.is_file():
        raise ConfigError(f"missing config file: {path}")
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise ConfigError(f"config must be a mapping: {path}")
    return data
