#!/usr/bin/env python3
"""Run the named-scenario replay gate.

Usage (from the Market/ directory, with the package on PYTHONPATH or installed):

    python3 experiments/run_gate.py
    python3 experiments/run_gate.py --session-ms 1000
    python3 experiments/run_gate.py --scenarios baseline,occasional_cancels --session-ms 1000
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow running without an editable install when cwd is Market/.
_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from market.replay_gate import (
    ReplayGateError,
    format_gate_report,
    parse_scenario_list,
    run_gate,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenarios",
        action="append",
        default=None,
        help=(
            "Named scenarios, comma-separated or repeated. "
            "Default: baseline,low_liquidity,heavy_submission,"
            "occasional_cancels,partial_fill_bursts"
        ),
    )
    parser.add_argument(
        "--session-ms",
        type=int,
        default=None,
        help=(
            "Optional override for session_length_ms. "
            "Omit to keep each scenario YAML value. 1000 is allowed."
        ),
    )
    args = parser.parse_args(argv)

    try:
        names = parse_scenario_list(args.scenarios)
        if args.session_ms is not None and args.session_ms <= 0:
            parser.error("--session-ms must be positive")
        report = run_gate(names, session_ms=args.session_ms)
    except ReplayGateError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print("\n".join(format_gate_report(report)))
    if not report.ok:
        print("ERROR: named-scenario replay gate failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
