# Learning topics

Study notes for Project 1. None of this is implemented code.

## Market microstructure

Bid, ask, spread, limit versus market, partial fills, price-time priority, depth, tick size, liquidity, slippage, and market impact.

The baseline rules that fix some of these words are in the [rulebook](exchange-rulebook.md). Tick size defaults to 1 and is configurable. Slippage and market impact are concepts to study, not measured behaviors of this exchange yet.

## Order-book structures

Price-indexed sides, a FIFO queue at each price, and an order-ID index for cancellation.

Practical check: several orders at one price, a partial fill, cancel one order, and the remaining priority is preserved.

## Event-driven simulation

Event queue, simulated time versus wall clock, millisecond timestamps, sequence numbers, causal order, and seeded random number generators (`random.Random` with per-participant sub-streams). Same-timestamp participant wakes use a seeded random permute; orders from a wake apply before the next wake. Next wake after `t` must be strictly later than `t`. Session length defaults to 10 minutes and is configurable. Latency is a later topic. No latency rule is decided.

Practical check: two traders at the same simulated time under one seed replay identically; a second seed may change wake order and outcomes.

## Accounts

Cash and position ledgers, buyer and seller accounting, reservations and buying power, and realized versus unrealized P&L.

A trade decreases buyer cash and increases buyer holdings. It increases seller cash and decreases seller holdings. That statement is before fees. Fees and position limits are deferred. When they are set, they are configurable and aligned with NYSE. No schedule is chosen.

Buying power ratio is configurable (`1` cash-style, `2` margin-style). Equity is `(cash + mark_to_market) * ratio`; buying power is equity minus mark-to-market. Mark uses last trade price, or scenario starting price before any trade. Agents start with configured cash (default 1,000,000). Open orders reserve buying power or shares; available capacity is buying power or position minus those reserves. Short sales are not represented. Details: [rulebook accounts](exchange-rulebook.md#accounts-at-the-level-already-fixed).

## Market data

Best bid and offer, trades, quotes, full-book depth snapshots, incremental updates, event sourcing, and replay. The feed is the persistence/rebuild surface. For Project 1, participants may still observe the **live book**; moving them onto the feed is a future-project change.

Record accepted orders, rejected orders, cancellations, executions, book changes, and simulation events. Records use stable IDs and simulated timestamps. Simulated timestamps stay separate from real processing timestamps.

Full snapshots are on demand and every `snapshot_clock_cycles_release` scheduler clock cycles (default 10). Incremental updates are required between those snapshots. A consumer must be able to rebuild the book from a snapshot plus updates.

## Reliability

Unit and integration tests, invariants, property-based tests, deterministic fixtures, randomized sequences, profiling, stress tests, and experiment configuration with reproducibility.

The invariants to enforce are listed in [data models and invariants](data-models-and-invariants.md).
