# Market scenario configs

Run knobs loaded by `market.config.load_scenario`. Project defaults (symbol, tick, starting cash) stay in [Config/](../../Config/).

Used by `SimulationRunner` / `register_scenario_participants` (scripted fallback or the multi-participant list) and by:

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

## Multi-participant list (`participants`)

A scenario may list many participants instead of the three scripted roles. Do not set both `participants` and `participant_settings`. An omitted `participants` key keeps the scripted buyer, seller, and noise fallback.

Each list entry:

| Key | Meaning |
| --- | --- |
| `strategy_name` | Placeholder strategy at this milestone: `placeholder_bid` or `placeholder_ask` |
| `instance` | Positive instance index. Participant ID is `{strategy_name}{n}` (example `placeholder_bid1`) |
| `wake_interval_ms` | Next wake is this many milliseconds later. The controller owns the clock |
| `first_wake_ms` | Optional first wake. Default `0` |
| `account_yaml` | Path to that participant’s account YAML, relative to the scenario file unless absolute |

### Per-participant account YAML

Local test config for account creation. This is not a new general market rule. Each file starts from `Config/accounts.yaml`. Omitted keys keep those defaults. A test may override values in one participant’s file.

| Key | Default |
| --- | --- |
| `starting_cash` | `Config/accounts.yaml` `starting_cash` |
| `starting_position` | `0` |
| `buying_power_ratio` | `Config/accounts.yaml` `buying_power_ratio` (loaded; the ledger still uses the project ratio) |
| `short_sales` | `Config/accounts.yaml` `short_sales` |

Example fixture: [multi_placeholder.yaml](multi_placeholder.yaml) with account files under [accounts/](accounts/).

## `participant_settings`

One scripted **buyer**, one **seller**, and one **noise** trader. Behavior stresses the exchange path; strategies will be replaced by agentic agents later. A wake reads that participant's feed-rebuilt book view. Direct scheduler enqueue stays available for tests, LULD deadlines, and this scripted fallback.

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
| [multi_placeholder.yaml](multi_placeholder.yaml) | Milestone 2.1 multi-participant fixture (placeholder agents) |

Benchmark narrative and a trading-tape walkthrough: [Research/project-1-milestone-report.md](../../Research/project-1-milestone-report.md).
