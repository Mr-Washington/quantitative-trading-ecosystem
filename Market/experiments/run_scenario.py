#!/usr/bin/env python3
"""Run a named scenario, profile it, show book and accounts, replay, and explain.

Usage (from the Market/ directory, with the package on PYTHONPATH or installed):

    .venv/bin/python experiments/run_scenario.py baseline
    .venv/bin/python experiments/run_scenario.py heavy_submission --session-ms 5000
"""

from __future__ import annotations

import argparse
import cProfile
import pstats
import sys
from io import StringIO
from pathlib import Path

# Allow running without an editable install when cwd is Market/.
_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from market.config import ScenarioConfig, default_scenario_dir, load_scenario
from market.invariants import check_run
from market.metrics import write_diagnostic_plots
from market.models import Side
from market.runner import FinalState, RunResult, SimulationRunner
from market.scheduler import HistoryEvent, HistoryWake


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "scenario",
        help="Scenario name (baseline) or path to a YAML file under configs/",
    )
    parser.add_argument(
        "--session-ms",
        type=int,
        default=None,
        help="Optional override for session_length_ms (useful for short demos)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory for plots and summary (default: experiments/output/<name>)",
    )
    args = parser.parse_args(argv)

    scenario_path = Path(args.scenario)
    if not scenario_path.suffix:
        scenario_path = default_scenario_dir() / f"{args.scenario}.yaml"
    elif not scenario_path.is_file():
        candidate = default_scenario_dir() / scenario_path.name
        if candidate.is_file():
            scenario_path = candidate

    scenario = load_scenario(scenario_path)
    if args.session_ms is not None:
        if args.session_ms <= 0:
            parser.error("--session-ms must be positive")
        from dataclasses import replace

        scenario = replace(scenario, session_length_ms=args.session_ms)

    name = scenario_path.stem
    output_dir = args.output_dir or (
        Path(__file__).resolve().parent / "output" / name
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    profile_path = output_dir / f"{name}_profile.txt"
    profiler = cProfile.Profile()
    profiler.enable()
    runner, result = _run_once(scenario)
    profiler.disable()
    _write_profile(profiler, profile_path)

    if not result.metrics.accounts_reconcile:
        print("ERROR: account ledger failed to reconcile", file=sys.stderr)
        return 1

    replay_runner, replay_result = _run_once(scenario)
    replay_matched = (
        result.final_state == replay_result.final_state
        and result.history == replay_result.history
        and runner.event_log.history() == replay_runner.event_log.history()
    )
    invariant_report = check_run(runner, result)
    invariants_ok = invariant_report.ok

    plots = write_diagnostic_plots(
        result.market_data,
        result.history,
        output_dir,
        title_prefix=name,
    )
    book_lines = _book_lines(runner)
    account_lines = _account_lines(runner)
    explanation = _explanation(
        name=name,
        scenario=scenario,
        result=result,
        replay_matched=replay_matched,
        invariants_ok=invariants_ok,
        profile_path=profile_path,
    )
    explanation_path = output_dir / f"{name}_explanation.txt"
    explanation_path.write_text(explanation, encoding="utf-8")

    summary_path = output_dir / f"{name}_summary.txt"
    lines = [
        f"scenario={scenario_path}",
        f"seed={scenario.random_seed}",
        f"session_length_ms={scenario.session_length_ms}",
        f"snapshot_clock_cycles_release={scenario.snapshot_clock_cycles_release}",
        f"simulated_time={result.simulated_time}",
        *result.metrics.summary_lines(),
        f"profile={profile_path}",
        f"replay_matched={replay_matched}",
        f"invariants_ok={invariants_ok}",
        f"explanation={explanation_path}",
        "book:",
        *book_lines,
        "accounts:",
        *account_lines,
        "plots:",
        *[f"  {path}" for path in plots],
    ]
    summary_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n".join(lines))
    if not replay_matched:
        print("ERROR: replay did not match the first final state", file=sys.stderr)
        return 1
    if not invariants_ok:
        detail = "; ".join(
            f"{failure.name}: {failure.detail}"
            for failure in invariant_report.failures
        )
        print(f"ERROR: invariant check failed: {detail}", file=sys.stderr)
        return 1
    return 0


def _run_once(scenario: ScenarioConfig) -> tuple[SimulationRunner, RunResult]:
    runner = SimulationRunner(scenario)
    runner.register_scripted_participants()
    result = runner.run()
    return runner, result


def _write_profile(profiler: cProfile.Profile, path: Path) -> None:
    stream = StringIO()
    stats = pstats.Stats(profiler, stream=stream)
    stats.sort_stats("cumulative")
    stats.print_stats(40)
    path.write_text(stream.getvalue(), encoding="utf-8")


def _book_lines(runner: SimulationRunner) -> list[str]:
    lines = [
        f"  best_bid={runner.book.best_bid()} best_ask={runner.book.best_ask()}",
        (
            "  luld "
            f"reference={runner.gateway.luld.reference_price} "
            f"lower={runner.gateway.luld.lower_band} "
            f"upper={runner.gateway.luld.upper_band} "
            f"limit_state={runner.gateway.luld.in_limit_state} "
            f"paused={runner.gateway.luld.paused}"
        ),
    ]
    for side in (Side.BUY, Side.SELL):
        for order in runner.book.resting_orders(side):
            lines.append(
                "  "
                f"{side.value} {order.order_id} px={order.price} "
                f"qty={order.remaining_quantity} seq={order.arrival_sequence}"
            )
    if len(lines) == 2:
        lines.append("  (empty)")
    return lines


def _account_lines(runner: SimulationRunner) -> list[str]:
    lines: list[str] = []
    for participant_id in sorted(runner.ledger.participant_ids(), key=str):
        account = runner.ledger.get(participant_id)
        if account is None:
            continue
        lines.append(
            "  "
            f"{participant_id} cash={account.cash} position={account.position} "
            f"reserved_bp={account.reserved_buying_power} "
            f"reserved_shares={account.reserved_shares} "
            f"open={len(account.open_orders)}"
        )
    return lines


def _explanation(
    *,
    name: str,
    scenario: ScenarioConfig,
    result: RunResult,
    replay_matched: bool,
    invariants_ok: bool,
    profile_path: Path,
) -> str:
    trades = [
        row
        for row in result.history
        if isinstance(row, HistoryEvent) and row.event_type.value == "TradeExecuted"
    ]
    wakes = sum(1 for row in result.history if isinstance(row, HistoryWake))
    final: FinalState = result.final_state
    return "\n".join(
        [
            f"Scenario {name} ran with seed {scenario.random_seed} "
            f"for {scenario.session_length_ms} ms.",
            f"The controller recorded {wakes} wakes and {len(trades)} trades.",
            f"Final book: best bid {final.best_bid}, best ask {final.best_ask}.",
            f"LULD reference {final.luld_reference}, bands "
            f"{final.luld_lower}-{final.luld_upper}, "
            f"limit_state={final.luld_limit_state}, paused={final.luld_paused}.",
            f"Accounts reconciled: {result.metrics.accounts_reconcile}.",
            f"Replay of the same config and seed matched the first final state: "
            f"{replay_matched}.",
            f"Invariant checker reported no violation: {invariants_ok}.",
            f"A profile of the local run was written before any speed work: {profile_path}.",
            "Each accepted order was validated, matched in price-time order, "
            "then accounts and events were updated. Quantity decrease keeps FIFO; "
            "other modifications stay cancel-and-new.",
            "",
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
