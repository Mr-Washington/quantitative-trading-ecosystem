# Market

Proposed layout for the Project 1 exchange. This is a starting tree, not a rigid rule.

Milestones 2–5 are implemented: order book, matching engine, gateway validation, account ledger, and the simulation controller (`src/market/order_book.py`, `matching_engine.py`, `gateway.py`, `accounts.py`, `scheduler.py`, `runner.py`, `models.py`, `config.py`). The controller owns the discrete-event clock and a minimal event log. The same scenario, seed, and initial conditions reproduce the same event history and final state. Same-timestamp wakes are a seeded random permute; each wake's orders are applied before the next wake. Invalid orders are rejected before the book changes. Cash and positions reconcile to the trade ledger. Fees, position limits, and LULD remain deferred. Read [the exchange rulebook](../Research/exchange-rulebook.md) before extending behavior. Project defaults live in [Config](../Config/README.md) and are loaded by `market.config` (`starting_cash`, `buying_power_ratio`, `symbol`, `tick_size`). Scenario knobs live in `configs/` (seed, starting price, `session_length_ms`, `snapshot_clock_cycles_release`, `participant_settings`). See [configs/README.md](configs/README.md).

Milestones 6–8 are implemented: market-data feed (`market_data.py`), scripted participants (`participants.py`), and metrics/plots (`metrics.py`). Full-book snapshots publish on demand and every `snapshot_clock_cycles_release` clock cycles; increments publish between them and are required for rebuild. `register_scripted_participants()` wires one buyer, one seller, and one noise trader from scenario settings. Runs end on `session_length_ms`. Diagnostics: `experiments/run_scenario.py` prints a summary and writes three plots. Participants may use the live book for now; feed-only observation is a future-project change.

## Layout

| Path | Responsibility |
| --- | --- |
| `pyproject.toml` | Package metadata only. Python >= 3.11. It does not claim a simulation runs. |
| `configs/baseline.yaml` | Baseline scenario: seed, session, snapshot cadence, participants |
| `configs/low_liquidity.yaml` | Sparse-trading scenario knobs |
| `configs/heavy_submission.yaml` | Milestone 8 diagnostic: heavy submission |
| `configs/occasional_cancels.yaml` | Milestone 8 diagnostic: occasional cancels |
| `configs/partial_fill_bursts.yaml` | Milestone 8 diagnostic: partial-fill bursts |
| `configs/README.md` | Scenario and `participant_settings` documentation |
| `src/market/models.py` | Orders, trades, events |
| `src/market/config.py` | Loads project defaults from `Config/` |
| `src/market/order_book.py` | Bids, asks, price levels |
| `src/market/matching_engine.py` | Matching rules |
| `src/market/gateway.py` | Order validation |
| `src/market/accounts.py` | Positions and cash |
| `src/market/market_data.py` | Quotes, depth, trade feed |
| `src/market/scheduler.py` | Simulated event queue and in-memory event log |
| `src/market/participants.py` | Simple scripted traders |
| `src/market/metrics.py` | Market statistics |
| `src/market/runner.py` | Discrete-event clock and participant wakes |
| `tests/test_order_book.py` | Book invariants, once a book exists |
| `tests/test_matching.py` | Price-time and fill invariants |
| `tests/test_accounts.py` | Cash and position invariants |
| `tests/test_gateway.py` | Validation rejects without mutating the book |
| `tests/test_config.py` | Config YAML values drive ledger/gateway defaults |
| `tests/test_market_data.py` | Rebuild-the-book invariant |
| `tests/test_runner.py` | Replay, wake order, and session length |
| `tests/test_replay.py` | Replay reproduces the same final state |
| `experiments/run_scenario.py` | Run a named scenario after the engine exists |
| `notebooks/market_analysis.ipynb` | Analysis stub. Analysis comes after the engine exists |

Behavior, when it is written, belongs in the milestones in [Research/milestones.md](../Research/milestones.md). The order book comes before matching. Fees and position limits come after accounting is correct.
