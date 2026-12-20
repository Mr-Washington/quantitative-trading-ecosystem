# Quantitative Trading Ecosystem

Project 1 is the simulated exchange (local, discrete-event, deterministic). Later projects can use that exchange for autonomous market makers, quantitative trading agents, execution algorithms, and AI-driven strategy research.

**Status:** Local milestones **1–8 are done** — rulebook, order book, matching, gateway/accounts, simulation controller, market-data feed + rebuild, scripted participants, and diagnostics/stress scenarios.

The [Market](Market/README.md) package implements the full Project 1 path: validate → match (price-time) → update cash/positions → publish events; full-book snapshots plus increments; one buyer, one seller, and one noise trader; named scenarios with metrics, plots, a profile, replay, and an explanation. Fees and position limits remain deferred. LULD simulation rules are in the [exchange rulebook](Research/exchange-rulebook.md#limit-up-limit-down) and run on the exchange path. Agentic agents and feed-only observation are later work.

## Quick start

```bash
cd Market
.venv/bin/python -m pytest -q
.venv/bin/python experiments/run_scenario.py baseline --session-ms 3000
```

Scenario configs live under `Market/configs/` (`baseline`, `low_liquidity`, `heavy_submission`, `occasional_cancels`, `partial_fill_bursts`). See [Market/configs/README.md](Market/configs/README.md).

## Docs

- [Research](Research/README.md) — purpose, architecture, rulebook, milestones, and study notes
- [Project 1 milestone report](Research/project-1-milestone-report.md) ([PDF](Research/project-1-milestone-report.pdf)) — runs, trading snippet, scenarios, and benchmark results
- [Config](Config/README.md) — project-level settings (`Market` loads them via `market.config`)
- [Market](Market/README.md) — exchange implementation and package layout
- Future expansion: [AWS architecture](Research/aws-architecture.md), [future milestones](Research/future-milestones.md), [possible improvements](Research/possible-improvements.md)
