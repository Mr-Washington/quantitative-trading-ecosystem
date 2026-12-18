# Project 1 — Local exchange report

Simulated JPM continuous book through milestones 1–8. Scripted participants stress the path; same seed replays the same history.

| Status | Detail |
| --- | --- |
| Milestones | **8 / 8 done** |
| Instrument | JPM |
| Benchmark session | 3,000 ms (YAML default is 600,000 ms / 10 minutes) |
| Reconcile | All five named scenarios reconciled; **0** rejected orders across those runs |

This document is the Research export of the Project 1 canvas report (trading snippet, scenarios, and benchmark metrics). The companion PDF (`project-1-milestone-report.pdf`) uses a canvas-style layout (stat cards, pills, section cards, styled tables). Regenerate it with:

```bash
Market/.venv/bin/python Research/_render_milestone_report_pdf.py
```

---

## What was built

A local discrete-event exchange: **validate → match (price-time) → update cash/positions → publish events**. The controller owns simulated time; participants only act on wake. Market data publishes full-book snapshots (on demand and every 10 clock cycles) plus required increments for rebuild. Diagnostics write mid/spread, depth, and volume plots via `Market/experiments/run_scenario.py`.

| Milestone | Title |
| --- | --- |
| 1 | Exchange rulebook |
| 2 | Order book |
| 3 | Matching engine |
| 4 | Gateway + accounts |
| 5 | Simulation controller |
| 6 | Market data + replay |
| 7 | Scripted participants |
| 8 | Diagnostics + stress |

---

## How a run works

1. **Configure** — Load scenario YAML (seed, session length, snapshot cadence, buyer/seller/noise knobs) plus project `Config/` for cash, tick, symbol.
2. **Simulate** — Register scripted agents, wake them on the seeded clock, apply submits/cancels through the gateway before the next same-timestamp wake.
3. **Inspect** — Event history, market-data feed, account reconcile, summary metrics, and three diagnostic plots. Same seed → identical replay.

Participants (one buyer, one seller, one noise trader) exist to exercise matching, cancels, and partial fills—not to demonstrate trading alpha. Agentic agents and feed-only observation are deferred to a later project.

---

## Trading activity snippet

Real event log from **baseline (seed 123)**, first ~60 ms of simulated time. Wake order at t=0 was the seeded permute: **Seller1 → Noise1 → Buyer1**. Each wake’s submits are applied before the next agent wakes.

| Seq | t (ms) | Event | Detail |
| --- | ---: | --- | --- |
| 1 | 0 | Wake | Seller1 |
| 2 | 0 | SubmitOrder | Seller1 sell 8 @ 100 |
| 3 | 0 | OrderAccepted | Seller1\|JPM\|0\|1 rests (rem=8) |
| 4 | 0 | Wake | Noise1 |
| 5 | 0 | SubmitOrder | Noise1 sell 4 @ 101 |
| 6 | 0 | OrderAccepted | Noise1\|JPM\|0\|2 rests (rem=4) |
| 7 | 0 | Wake | Buyer1 |
| 8 | 0 | SubmitOrder | Buyer1 buy 8 @ 100 |
| 9 | 0 | OrderAccepted | Buyer1\|JPM\|0\|3 filled (rem=0, exe=8) |
| 10 | 0 | TradeExecuted | 8 @ 100 · resting Seller1\|…\|1 · incoming Buyer1\|…\|3 |
| 11 | 20 | Wake | Seller1 |
| 12–13 | 20 | Submit → Accept | Seller1 sell 8 @ 100 rests |
| 14 | 20 | Wake | Buyer1 |
| 15–17 | 20 | Buy + Trade | Buyer1 lifts 8 @ 100 vs new Seller ask |
| 18–20 | 25 | Noise bid | Noise1 buy 6 @ 101 rests |
| 21–23 | 40 | Buyer bid | Buyer1 buy 8 @ 101 rests |
| 24 | 40 | Wake | Seller1 |
| 25 | 40 | SubmitOrder | Seller1 sell 8 @ 101 |
| 26 | 40 | OrderAccepted | Seller1\|JPM\|40\|8 filled (walked two bids) |
| 27 | 40 | TradeExecuted | 6 @ 101 vs Noise1 bid (exhausts that level) |
| 28 | 40 | TradeExecuted | 2 @ 101 vs Buyer1 bid (partial on remaining) |

Source: baseline event history · seed 123 · wakes tightened to 20–25 ms for a readable early window.

### Walkthrough

#### t = 0 — liquidity then a lift

Seller1 posts an ask of 8 @ 100; Noise1 posts a worse ask 4 @ 101. Both rest because nothing is on the bid yet.

Buyer1 then submits buy 8 @ 100. That is marketable against Seller1’s ask. Publish order is fixed: **OrderAccepted** (incoming fully filled) then **TradeExecuted** for 8 @ 100 — the resting order’s price.

After this print, best ask is Noise1 @ 101; Seller1’s level is gone.

#### t = 40 — one sell, two prints

By t=40 the book has resting bids: Noise1 6 @ 101 and Buyer1 8 @ 101 (price-time: Noise arrived earlier at t=25).

Seller1 sells 8 @ 101. Matching walks the bid book in price-time priority: first 6 shares vs Noise1 (level cleared), then 2 vs Buyer1 (Buyer’s bid left with rem=6).

One incoming order → two `TradeExecuted` events. That is the same residual/walk rule market and aggressive limit orders use when they cross multiple resting levels.

### What this snippet proves

Same-timestamp wakes are ordered by the seeded permute; each agent’s orders hit the live book before the next wake; accepts publish before trades; execution price is the resting price; multi-level walks emit one trade per fill.

---

## Scenarios

| Scenario | Intent | Seed | What you should see |
| --- | --- | --- | --- |
| baseline | Balanced flow | 123 | Steady wakes, trades, tight spread, no cancels |
| low_liquidity | Sparse book | 456 | Fewer wakes/orders; still reconciles |
| heavy_submission | Submit stress | 501 | Order-of-magnitude more accepts, trades, volume |
| occasional_cancels | Cancel path | 502 | Non-zero cancel events among resting orders |
| partial_fill_bursts | Size mismatch | 503 | Many partial fills; large traded volume |

---

## Benchmark results

Fresh runs with `session_length_ms` overridden to **3,000** for comparable wall time. Default YAML sessions are 600,000 ms (10 minutes). Source: `SimulationRunner` + `register_scripted_participants`.

| Scenario | Accepts | Trades | Volume | Partials | Cancels | Final BBO | OK |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| baseline | 120 | 79 | 434 | 41 | 0 | 97/98 | yes |
| low_liquidity | 24 | 16 | 42 | 0 | 0 | 99/100 | yes |
| heavy_submission | 1,200 | 896 | 11,231 | 551 | 0 | 102/103 | yes |
| occasional_cancels | 114 | 48 | 368 | 12 | 37 | 100/102 | yes |
| partial_fill_bursts | 300 | 178 | 2,808 | 77 | 0 | 102/— | yes |

### How to read the results

- **baseline vs low_liquidity:** Wider wake intervals cut activity ~5× (120 → 24 accepts) while the book still clears with spread 1 and full reconcile.
- **heavy_submission:** 10× wake rate vs baseline → 1,200 accepts and 11k+ share volume. Stresses gateway, matcher, and market-data cadence (61 snapshots / 600 increments in 3s of sim time).
- **occasional_cancels:** Only scenario with cancel events (37). Confirms cancel path updates book, reserves, and the incremental feed.
- **partial_fill_bursts:** Large aggressive sizes vs smaller resting liquidity → 77 partial fills and high volume. Final ask empty (one-sided book) is an expected end state after the burst, not an error.
- **Zero rejects across all five runs:** Scripted agents stay inside tick, quantity, and buying-power rules for this harness.

---

## Deferred (not in Project 1 completion)

Fees, position limits, LULD open questions, auctions, latency model, agentic participants, feed-only observation.

### Re-run

```bash
cd Market
.venv/bin/python experiments/run_scenario.py baseline --session-ms 3000
```
