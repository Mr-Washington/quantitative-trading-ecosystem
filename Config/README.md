# Config

Project-level settings for the simulated exchange. `Market` loads them through `market.config.load_exchange_settings` (and `AccountLedger.from_config` / `Gateway.from_config`). Do not hardcode the same defaults in engine modules.

This directory is separate from [Market/configs](../Market/configs). Those scenario files hold run seed, starting price, session length, `snapshot_clock_cycles_release`, and `participant_settings`. They do not restate these project defaults. See [Market/configs/README.md](../Market/configs/README.md).

The values here record rules from the [exchange rulebook](../Research/exchange-rulebook.md). Comments name the rule.

| File | What it records |
| --- | --- |
| [instrument.yaml](instrument.yaml) | Stock `JPM`, tick size, and LULD defaults |
| [accounts.yaml](accounts.yaml) | Buying power ratio, starting cash, mark/reserve rules, and no short sales |
| [matching.yaml](matching.yaml) | Continuous session, self-trade prevention, modification, and validation rejections |
| [limits.yaml](limits.yaml) | Minimum and maximum quantity, left unset |
| [aws.yaml](aws.yaml) | Commented stubs for a future AWS layout (region, edge, matcher, stream). No account IDs. Not used yet |
