# Config

Project-level settings for the simulated exchange. `Market` loads them through `market.config.load_exchange_settings` (and `AccountLedger.from_config` / `Gateway.from_config`). Do not hardcode the same defaults in engine modules.

This directory is separate from [Market/configs](../Market/configs). Scenario files hold **run** knobs: seed, starting price, `session_length_ms`, `snapshot_clock_cycles_release`, and `participant_settings`. They do not restate these project defaults. See [Market/configs/README.md](../Market/configs/README.md).

The values here record rules from the [exchange rulebook](../Research/exchange-rulebook.md). Comments in the YAML name the rule.

| File | What it records | Loaded today |
| --- | --- | --- |
| [instrument.yaml](instrument.yaml) | Stock `JPM`, tick size, and LULD defaults | Symbol and tick size (LULD still deferred in code) |
| [accounts.yaml](accounts.yaml) | Buying power ratio, starting cash, mark/reserve rules, no short sales | Yes |
| [matching.yaml](matching.yaml) | Continuous session, self-trade prevention, modification, validation rejections | Documented defaults; matching behavior lives in code/rulebook |
| [limits.yaml](limits.yaml) | Minimum and maximum quantity | Left unset (no quantity-bound enforcement yet) |
| [aws.yaml](aws.yaml) | Commented stubs for a future AWS layout | Not used |

Related: [root README](../README.md), [Market](../Market/README.md), [Project 1 report](../Research/project-1-milestone-report.md).
