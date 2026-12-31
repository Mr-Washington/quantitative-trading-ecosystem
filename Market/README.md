# Market

Project 1 simulated exchange package. Local milestones **2–8** are implemented here (milestone 1 is the research rulebook).

The discrete-event controller owns simulated time and a minimal event log. Same scenario, seed, and initial conditions reproduce the same history and final state. Same-timestamp wakes use a seeded random permute; each wake’s orders apply before the next wake. Invalid orders never change the book. Cash and positions reconcile to the trade ledger. Market data publishes full-book snapshots (on demand and every `snapshot_clock_cycles_release` cycles) plus required increments for rebuild. Scripted buyer, seller, and noise traders exercise the path; diagnostics write summaries and three plots.

Fees and position limits remain deferred. LULD runs on the exchange path from the [exchange rulebook](../Research/exchange-rulebook.md). Scripted buyer, seller, and noise stay as a fallback. A scenario may instead list many participants, each with a placeholder agent and a local account YAML. A wake observes that participant's feed-rebuilt book view and private state. LULD changes arrive as market messages. Stage 2.3 AI agents are later work. Read the rulebook before extending behavior.

Project defaults live in [Config](../Config/README.md) (`starting_cash`, `buying_power_ratio`, `symbol`, `tick_size`). Scenario knobs live in [configs/](configs/) — see [configs/README.md](configs/README.md).

## Quick start

```bash
.venv/bin/python -m pytest -q
.venv/bin/python experiments/run_scenario.py baseline --session-ms 3000
.venv/bin/python experiments/run_scenario.py heavy_submission --session-ms 2000
.venv/bin/python experiments/run_gate.py
.venv/bin/python experiments/run_gate.py --session-ms 1000
.venv/bin/python experiments/run_gate.py --scenarios baseline,occasional_cancels --session-ms 1000
```

The replay gate defaults to the YAML session length. `--session-ms 1000` is allowed for a short gate run. YAML `session_length_ms` stays 600000 unless a scenario file says otherwise.

Requires Python >= 3.11. Dependencies: PyYAML, matplotlib (see `pyproject.toml`).

## Layout

| Path | Responsibility |
| --- | --- |
| `pyproject.toml` | Package metadata; Python >= 3.11 |
| `configs/` | Scenario YAML (seed, session, snapshot cadence, participants) |
| `configs/README.md` | Scenario, `participant_settings`, and multi-participant list |
| `src/market/models.py` | Orders, trades, events |
| `src/market/config.py` | Loads `Config/` defaults and scenario YAML |
| `src/market/order_book.py` | Bids, asks, price levels |
| `src/market/matching_engine.py` | Price-time matching |
| `src/market/gateway.py` | Validation, IDs, exchange entry path |
| `src/market/accounts.py` | Cash, positions, reserves, trade ledger |
| `src/market/market_data.py` | Full snapshots, increments, LULD notices, rebuild helpers |
| `src/market/observation.py` | Per-participant rebuilt book views and private wake state |
| `src/market/scheduler.py` | Event queue and in-memory event log |
| `src/market/participants.py` | Scripted buyer, seller, noise trader (fallback) |
| `src/market/agents.py` | Placeholder agents for the multi-participant layer |
| `src/market/metrics.py` | Run statistics and diagnostic plots |
| `src/market/runner.py` | Clock, wakes, scripted and multi-participant registration, feed wiring |
| `tests/` | Book, match, gateway, accounts, config, market data, runner, replay, participants, multi-participant, feed observation, metrics |
| `src/market/luld.py` | Whole-session bands, limit state, and pause |
| `src/market/invariants.py` | Finished-run accounting, book, matching, and feed checks |
| `src/market/replay_gate.py` | Named-scenario replay, feed rebuild, and invariant gate |
| `experiments/run_scenario.py` | Named scenario: profile, book, accounts, replay, invariants |
| `experiments/run_gate.py` | Configurable named-scenario replay gate |
| `notebooks/market_analysis.ipynb` | Analysis stub |

Build order and completion lines: [Research/milestones.md](../Research/milestones.md). Post-run report: [Research/project-1-milestone-report.md](../Research/project-1-milestone-report.md).
