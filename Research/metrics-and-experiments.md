# Metrics and experiments

Future collection until Milestone 8. Scenario files and participant knobs are reserved under `Market/configs/`.

## Market quality

- Bid-ask spread
- Midprice
- Depth at the best quotes
- Trading volume
- Price volatility

## Exchange performance

- Events per second
- Matching operations per event
- Memory
- Runtime by scenario

Real processing latency is recorded separately from simulated time. That separation is decided. A latency model of the market is not.

## Order outcomes

- Accepted and rejected orders
- Cancellation rate
- Fill rate
- Partial fills
- Order-to-trade ratio

## Milestone 8 visualization (decided)

Ship **two or three plots** from a simulated run, each highlighting different statistics (for example market quality vs order outcomes vs run activity). Pair plots with short textual summaries. A named scenario must be runnable, inspectable, replayable, and explainable.

## Scenarios and diagnostic environments

| Scenario file | Role |
| --- | --- |
| `baseline.yaml` | Default liquidity |
| `low_liquidity.yaml` | Sparse trading |
| `heavy_submission.yaml` | Heavy order submission |
| `occasional_cancels.yaml` | Cancels sent occasionally |
| `partial_fill_bursts.yaml` | Bursts that produce repeated partial fills |

Also cover price shocks when diagnostics exist. Profile before optimizing.

Scripted participants are configured to drive these environments (`participant_settings.diagnostic_mode`). They are infrastructure stress tools, not strategy research. Agentic agents replace them later.

## Strategy evaluation across seeds

A single seed fixes wake permute and other RNG draws, so one run is replayable but not enough to rank strategies. Future experiment harnesses should:

- Sweep **many seeds** under the same configuration and scenario
- Report a **distribution of P&amp;L** (and supporting order/market metrics) per strategy
- Keep each individual run fully replayable from its stored seed

Same-timestamp agent wake order is a seeded random permute (milestone 5); multi-seed spreads are how strategy comparison stays honest about that randomness.

## What each experiment stores

- Configuration
- Random seed (per run; the sweep records the seed set)
- Software version
- Event log
- Summary metrics (per run; aggregate distribution across the seed sweep)

Changing a parameter must change behavior in an explainable way.
