# Market scenario configs

Run knobs loaded by `market.config.load_scenario`. Project defaults (symbol, tick, starting cash) stay in [Config/](../../Config/).

Used by `SimulationRunner.from_scenario` / `register_scripted_participants` and by:

```bash
.venv/bin/python experiments/run_scenario.py baseline --session-ms 3000
```

`--session-ms` overrides `session_length_ms` for short demos (YAML default is 600,000 ms). The replay gate uses the same YAML default unless `--session-ms` is passed; `1000` is an allowed gate session.

## Shared fields

| Key | Meaning |
| --- | --- |
| `random_seed` | Seeds wake permute and per-participant RNG sub-streams |
| `starting_price` | Mark before first trade; scenario start |
| `session_length_ms` | Simulated duration. Milestone 7/8 runs end here (not on event count). Default 600000 |
| `snapshot_clock_cycles_release` | Full-book snapshot every N **scheduler clock cycles** (default **10**). Between those, the feed emits **incremental updates**. Full snapshots are also available **on demand**. Loaded into `ScenarioConfig.snapshot_clock_cycles_release` |

A **clock cycle** is one scheduler step that advances the run (process the next due event / wake batch). It is not wall-clock time and not necessarily 1 ms of simulated time.

## `participant_settings`

One scripted **buyer**, one **seller**, and one **noise** trader. Behavior stresses the exchange path; strategies will be replaced by agentic agents later. Participants observe the **live book** for now (`WakeContext`); switching observation to the market-data feed is a future-project change.

Omitted keys fall back to `default_participant_settings()` in `market.config`.

### Roles

| Role | Keys |
| --- | --- |
| `buyer` | `wake_interval_ms`, `order_quantity`, `limit_offset_ticks`, `starting_cash` (`null` → Config accounts cash) |
| `seller` | same, plus `starting_position` (funds sells; no short sales) |
| `noise` | `wake_interval_ms`, `order_quantity_min` / `order_quantity_max`, `side_buy_probability`, `starting_cash`, `starting_position` |

### `diagnostic_mode`

Selects diagnostic environments (also mirrored by named scenario files):

| Mode | Intent |
| --- | --- |
| `baseline` | Balanced flow |
| `heavy_submission` | High submit rate |
| `occasional_cancels` | Resting orders with cancels sent occasionally |
| `partial_fill_bursts` | Size mismatch bursts that produce repeated partial fills |

## Files

| File | Role |
| --- | --- |
| [baseline.yaml](baseline.yaml) | Default liquidity |
| [low_liquidity.yaml](low_liquidity.yaml) | Sparse trading |
| [heavy_submission.yaml](heavy_submission.yaml) | Diagnostic: heavy submission |
| [occasional_cancels.yaml](occasional_cancels.yaml) | Diagnostic: occasional cancels |
| [partial_fill_bursts.yaml](partial_fill_bursts.yaml) | Diagnostic: partial-fill bursts |

Benchmark narrative and a trading-tape walkthrough: [Research/project-1-milestone-report.md](../../Research/project-1-milestone-report.md).
