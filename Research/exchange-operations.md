# Exchange operations

How an order moves through the Project 1 exchange. Behavior rules live in the [rulebook](exchange-rulebook.md). Component placement lives in [architecture.md](architecture.md). This document walks the pipeline so later milestones can be designed in chunks.

Do not invent answers to [open questions](exchange-rulebook.md#open-questions) here. Where a step depends on an undecided rule, the gap is named and left open.

## Lifecycle overview

From the rulebook:

1. Submit.
2. Validate.
3. Reject if invalid.
4. Otherwise match.
5. Apply the residual-order rule.
6. Update accounts.
7. Publish events.

No invalid order changes the book.

## Invalid path

```mermaid
sequenceDiagram
  participant P as Participant
  participant S as Scheduler
  participant G as Gateway
  participant B as OrderBook
  participant E as EventLog
  P->>S: SubmitOrder
  S->>G: deliver
  G->>G: validate
  G->>E: OrderRejected
  Note over B: book unchanged
```

The gateway rejects before the book changes. Decided rejection cases include off-tick prices, non-positive prices, a market buy when the ask book is empty, and a market sell when the bid book is empty. Minimum and maximum quantity become constraints only after values are chosen in config. A repeated cancel of an unknown or already-dead order is also a rejection.

## Valid path

```mermaid
sequenceDiagram
  participant P as Participant
  participant S as Scheduler
  participant G as Gateway
  participant M as MatchingEngine
  participant B as OrderBook
  participant A as Accounts
  participant E as EventLog
  P->>S: SubmitOrder
  S->>G: deliver
  G->>G: validate tick qty side reserves
  G->>M: accepted order with ID
  loop while eligible opposite liquidity
    M->>B: peek best opposite
    M->>B: consume fill qty or STP cancel resting
    M->>A: apply pre-fee cash and holdings
  end
  M->>B: rest limit residual or cancel market residual
  M->>A: adjust reserves open orders
  M->>E: OrderAccepted
  loop each fill in order
    M->>E: TradeExecuted
  end
```

Publish order on the valid path is fixed: after matching, the residual rule, and account updates, emit `OrderAccepted` first, then each `TradeExecuted` in fill order. `OrderAccepted` includes remaining quantity; there is no separate resting event.

## Per-component operations

### Gateway

**Does:** validate the incoming request; assign an order ID; reject invalid requests; forward a valid order to matching.

**Must not:** mutate the order book on a reject; invent matching decisions.

Decided validation before the book changes:

- Off-tick prices (not a multiple of configured tick size).
- Non-positive prices.
- Insufficient available buying power or available shares after existing reserves.
- Market buy when the ask book is empty.
- Market sell when the bid book is empty.

Later, once configured: minimum and maximum quantity. Identifier formats are in the [rulebook](exchange-rulebook.md#prices-bands-quantities-and-identity).

### Matching engine

**Does:** walk eligible opposite-side resting orders until the incoming order cannot match further; produce trades; apply self-trade prevention; apply the residual rule; drive account updates and event publication on the valid path.

**Must not:** leave a live resting book that immediately crosses; rest unfilled market quantity; keep a private copy of resting order state apart from the book.

Decided matching rules:

- Full fills, partial fills, and multiple counterparties are in scope.
- Execution price is the resting order's price.
- A buy limit trades with resting sells at or below the buyer's limit. A sell limit trades with resting buys at or above the seller's limit.
- A market buy trades with a resting sell at or inside the band. A market sell trades with a resting bid at or inside the band. The order walks the opposite book in price-time priority until filled, liquidity is exhausted, or the next resting price is outside the band. Portions may execute at different resting prices. Market orders never rest. Unfilled market quantity that cannot trade inside the band is cancelled.
- A market buy also stops when the next share would exceed available buying power measured at submit. The gateway passes that budget into matching.
- Better price first. Higher bid is better. Lower ask is better. At the same price, earlier arrival ranks first.
- Self-trade prevention cancels the resting order. The incoming taking order continues against other liquidity.

An unfilled market residual is cancelled and does not rest. If some quantity executed, status stays `PARTIALLY_FILLED`.

### Order book

**Does:** hold resting limit liquidity; support add, find, cancel, quantity decrease, and best bid/ask reporting.

**Must not:** rest market-order residuals; keep empty price levels; own matching policy (that belongs to the engine).

Decided book rules that callers must respect:

- Unfilled limit residual rests.
- Cancelling removes remaining quantity.
- Decreasing quantity keeps FIFO queue position.
- Any other modification is cancel plus a new order (caller responsibility; the book does not reinterpret price or side changes as in-place edits).

Structure and M2 APIs are in [data-models-and-invariants.md](data-models-and-invariants.md#order-book-structure).

### Accounts

**Does:** apply pre-fee cash and holdings transfers on each trade; compute mark-to-market, equity, and buying power; reserve and release buying power or shares for open orders; track open orders for later submit checks.

**Must not:** apply fees or position limits in v1 until accounting is correct (those are deferred). Represent short sales.

Decided transfers: a trade decreases buyer cash and increases buyer holdings; it increases seller cash and decreases seller holdings. Buyer and seller position changes offset. Buyer and seller cash transfers offset before fees.

Decided buying power:

- Mark-to-market is `position * last_trade_price`, or scenario starting price if no trade yet.
- Equity is `(cash + mark_to_market) * buying_power_ratio`.
- Buying power is `equity - mark_to_market`.
- Agents start with configured cash (default 1,000,000).

Decided reserves:

- Limit buy: `price * remaining_quantity` against buying power.
- Limit sell: `remaining_quantity` shares.
- Market buy: `best_ask * quantity`; reject if the ask book is empty.
- Market sell: reject if the bid book is empty.
- Fill or cancel releases or reduces the matching reserve.
- Available buying power = buying power − reserved buying power. Available shares = position − reserved shares.
- Market-buy walk is capped to available buying power at submit so cash cannot go negative under ratio `1`.

### Event log and market data

**Does:** record explicit events; publish **full-book** snapshots and **incremental updates** so a consumer can rebuild the book from a snapshot plus updates.

Explicit event types: `SubmitOrder`, `CancelOrder`, `OrderAccepted`, `OrderRejected`, `TradeExecuted`. No separate resting event.

Valid-path publish order: `OrderAccepted`, then each `TradeExecuted` in fill order. `OrderAccepted` payload includes remaining quantity after the residual rule.

**Snapshot cadence (decided):**
- A **clock cycle** is one scheduler step that advances the run.
- Emit a full-book snapshot every `snapshot_clock_cycles_release` clock cycles (default 10; scenario YAML → `ScenarioConfig`).
- Full snapshots are also available **on demand**.
- Between full snapshots, emit incremental updates. Increments are required for Milestone 6 completion.

Replay of the same inputs must reproduce the same final state. Same configuration, seed, and initial conditions reproduce the same event history and final state.

### Scheduler and runner

**Does:** hold a priority queue ordered by simulated timestamp, then a deterministic sequence number; advance the clock to the next event; send **wake** commands to participants; coordinate their resulting `SubmitOrder` / `CancelOrder` with the exchange path; own a minimal in-memory event log for the run.

**Clock and session (decided):**

- Timestamps are integer milliseconds.
- A run ends when simulated time reaches the configured session length. Default session length is 600,000 ms (10 minutes), set per scenario under `Market/configs/`.
- RNG is `random.Random` from the run seed, with a per-participant sub-stream derived from that seed.
- The controller owns one sequence counter for wakes and exchange events.

**Same-timestamp participant wakes (decided):**

- When more than one participant is due at the same simulated timestamp, the controller builds the wake order with a **seeded random permute** of those participants (derived from the run seed). The same seed reproduces the same permute and thus the same event history.
- For each wake in that order: the participant may submit or cancel; those requests are validated and applied on the exchange path **before** the next participant at that timestamp is woken. Later same-`t` agents therefore see the book effects of earlier wakes.
- Sequence numbers still totally order the queue after the permute assigns wake (and follow-on submit/cancel) events. Agents do not own the clock; they only react when woken and may schedule a future wake.
- A next wake after time `t` must be strictly later than `t`. Same-timestamp re-wake is rejected.

**Must not:** poll wall-clock time as the exchange clock; conflate simulated timestamps with real processing timestamps; wake the next same-`t` agent before the current agent's submits/cancels have been applied.

## Cancel path

A cancel request is scheduled like a submit. The gateway or matching path looks up the order. If the order is unknown or already dead, the cancel is rejected. If it is live, remaining quantity is removed from the book and accounts/open-order state are updated as that milestone defines. No new trade is created by a cancel alone.

## Milestone chunk boundaries

Use these cuts when designing or implementing one piece at a time:

| Chunk | What can stand alone | What it still needs from later chunks |
| --- | --- | --- |
| Milestone 2 — Order book | Add, find, cancel, reduce quantity, best bid/ask | No execution; matching does not call it yet |
| Milestone 3 — Matching | Drive the book via match, STP, and residual rule; emit trade outcomes in tests | Gateway validation and live accounts can stay stubs or test harnesses |
| Milestone 4 — Gateway and accounts | Reject invalid orders before book changes; reconcile cash and holdings to trades | Scheduler and market data still optional |
| Milestone 5 — Simulation controller | Deterministic event queue and replayable runs | Full participant set and rich market data can wait |
| Milestone 6 — Market data | Full snapshots + required increments rebuildable from the log | Scripted traders optional |
| Milestone 7–8 — Participants and diagnostics | Close the loop and explain runs | Depends on the path above being correct |

Milestone 2 can implement book operations without matching. Milestone 3 drives the book via match and residual. Milestone 4 adds validation and the ledger. Milestone 5 wires simulated time.
