#!/usr/bin/env python3
"""Run a named scenario with scripted participants, metrics, and plots.

Usage (from the Market/ directory, with the package on PYTHONPATH or installed):

    .venv/bin/python experiments/run_scenario.py baseline
    .venv/bin/python experiments/run_scenario.py heavy_submission --session-ms 5000
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow running without an editable install when cwd is Market/.
_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from market.config import default_scenario_dir, load_scenario
from market.metrics import write_diagnostic_plots
from market.runner import SimulationRunner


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

    runner = SimulationRunner(scenario)
    runner.register_scripted_participants()
    result = runner.run()

    if not result.metrics.accounts_reconcile:
        print("ERROR: account ledger failed to reconcile", file=sys.stderr)
        return 1

    plots = write_diagnostic_plots(
        result.market_data,
        result.history,
        output_dir,
        title_prefix=name,
    )
    summary_path = output_dir / f"{name}_summary.txt"
    lines = [
        f"scenario={scenario_path}",
        f"seed={scenario.random_seed}",
        f"session_length_ms={scenario.session_length_ms}",
        f"snapshot_clock_cycles_release={scenario.snapshot_clock_cycles_release}",
        f"simulated_time={result.simulated_time}",
        *result.metrics.summary_lines(),
        "plots:",
        *[f"  {path}" for path in plots],
    ]
    summary_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
