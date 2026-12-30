"""Named-scenario replay gate.

The gate runs each chosen scenario twice from the same parameters and seed,
requires the same result, rebuilds the book from the first snapshot plus
increments, and calls the finished-run invariant checker. It does not trade
and does not change matching.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from market.config import ScenarioConfig, default_scenario_dir, load_scenario
from market.invariants import InvariantReport, check_run
from market.market_data import (
    IncrementalUpdate,
    MarketSnapshot,
    rebuild_book,
    resting_fingerprint,
)
from market.runner import RunResult, SimulationRunner


DEFAULT_NAMED_SCENARIOS: tuple[str, ...] = (
    "baseline",
    "low_liquidity",
    "heavy_submission",
    "occasional_cancels",
    "partial_fill_bursts",
)

# Allowed gate override. YAML files keep their own default session length.
GATE_SHORT_SESSION_MS = 1000


class ReplayGateError(Exception):
    """A named scenario could not be loaded for the gate."""


@dataclass(frozen=True)
class ScenarioGateResult:
    name: str
    seed: int
    session_length_ms: int
    yaml_session_length_ms: int
    replay_matched: bool
    feed_rebuild_matched: bool
    invariants_ok: bool
    invariant_failures: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return (
            self.replay_matched
            and self.feed_rebuild_matched
            and self.invariants_ok
        )


@dataclass(frozen=True)
class GateReport:
    scenarios: tuple[ScenarioGateResult, ...]
    session_override_ms: int | None

    @property
    def ok(self) -> bool:
        return bool(self.scenarios) and all(row.ok for row in self.scenarios)


def resolve_scenario_path(name: str) -> Path:
    """Resolve a scenario name or YAML path under Market/configs."""
    raw = Path(name)
    if not raw.suffix:
        path = default_scenario_dir() / f"{name}.yaml"
    elif raw.is_file():
        path = raw
    else:
        candidate = default_scenario_dir() / raw.name
        path = candidate if candidate.is_file() else raw
    if not path.is_file():
        raise ReplayGateError(f"unknown scenario {name}")
    return path


def load_gate_scenario(
    name: str, session_ms: int | None = None
) -> tuple[Path, ScenarioConfig, int]:
    """Load a named scenario. Session override leaves the YAML file unchanged."""
    path = resolve_scenario_path(name)
    loaded = load_scenario(path)
    yaml_session = loaded.session_length_ms
    if session_ms is not None:
        if session_ms <= 0:
            raise ReplayGateError("session_ms must be positive")
        loaded = replace(loaded, session_length_ms=session_ms)
    return path, loaded, yaml_session


def parse_scenario_list(values: list[str] | None) -> tuple[str, ...]:
    """Accept a configurable named list. Empty input uses the default set."""
    if not values:
        return DEFAULT_NAMED_SCENARIOS
    names: list[str] = []
    for value in values:
        for part in value.split(","):
            name = part.strip()
            if name:
                names.append(name)
    if not names:
        raise ReplayGateError("scenario list is empty")
    return tuple(names)


def run_once(scenario: ScenarioConfig) -> tuple[SimulationRunner, RunResult]:
    runner = SimulationRunner(scenario)
    runner.register_scripted_participants()
    result = runner.run()
    return runner, result


def results_match(
    runner: SimulationRunner,
    result: RunResult,
    replay_runner: SimulationRunner,
    replay_result: RunResult,
) -> bool:
    """Same parameters and seed must reproduce history, event log, and final state."""
    return (
        result.final_state == replay_result.final_state
        and result.history == replay_result.history
        and runner.event_log.history() == replay_runner.event_log.history()
    )


def feed_rebuild_matches(runner: SimulationRunner, result: RunResult) -> bool:
    """Rebuild from the first snapshot plus later increments and match the live book."""
    snapshots = [msg for msg in result.market_data if isinstance(msg, MarketSnapshot)]
    if not snapshots:
        return False
    start = snapshots[0]
    updates = [
        msg
        for msg in result.market_data
        if isinstance(msg, IncrementalUpdate) and msg.sequence > start.sequence
    ]
    try:
        rebuilt = rebuild_book(start, updates)
    except Exception:
        return False
    return resting_fingerprint(rebuilt) == resting_fingerprint(runner.book)


def evaluate_named_scenario(
    name: str, session_ms: int | None = None
) -> ScenarioGateResult:
    _path, scenario, yaml_session = load_gate_scenario(name, session_ms)
    runner, result = run_once(scenario)
    replay_runner, replay_result = run_once(scenario)
    first_report = check_run(runner, result)
    replay_report = check_run(replay_runner, replay_result)
    failures = _failure_names(first_report, replay_report)
    return ScenarioGateResult(
        name=Path(name).stem if name.endswith(".yaml") else name,
        seed=scenario.random_seed,
        session_length_ms=scenario.session_length_ms,
        yaml_session_length_ms=yaml_session,
        replay_matched=results_match(runner, result, replay_runner, replay_result),
        feed_rebuild_matched=feed_rebuild_matches(runner, result)
        and feed_rebuild_matches(replay_runner, replay_result),
        invariants_ok=first_report.ok and replay_report.ok,
        invariant_failures=failures,
    )


def run_gate(
    names: tuple[str, ...] | list[str] | None = None,
    session_ms: int | None = None,
) -> GateReport:
    chosen = tuple(names) if names else DEFAULT_NAMED_SCENARIOS
    return GateReport(
        scenarios=tuple(
            evaluate_named_scenario(name, session_ms=session_ms) for name in chosen
        ),
        session_override_ms=session_ms,
    )


def format_gate_report(report: GateReport) -> list[str]:
    lines = [
        f"scenarios={','.join(row.name for row in report.scenarios)}",
        (
            "session_override_ms="
            f"{report.session_override_ms if report.session_override_ms is not None else 'yaml'}"
        ),
    ]
    for row in report.scenarios:
        lines.extend(
            [
                f"scenario={row.name}",
                f"  seed={row.seed}",
                f"  session_length_ms={row.session_length_ms}",
                f"  yaml_session_length_ms={row.yaml_session_length_ms}",
                f"  replay_matched={row.replay_matched}",
                f"  feed_rebuild_matched={row.feed_rebuild_matched}",
                f"  invariants_ok={row.invariants_ok}",
            ]
        )
        if row.invariant_failures:
            lines.append("  invariant_failures=" + ",".join(row.invariant_failures))
    lines.append(f"gate_ok={report.ok}")
    return lines


def _failure_names(
    first: InvariantReport, second: InvariantReport
) -> tuple[str, ...]:
    names: list[str] = []
    for report in (first, second):
        for name in report.failed_names():
            if name not in names:
                names.append(name)
    return tuple(names)
