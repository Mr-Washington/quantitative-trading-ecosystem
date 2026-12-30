# Exchange rulebook

Baseline rules for the Project 1 simulated exchange. This is the behavior document.

If a rule is in [Rules already decided](#rules-already-decided), an implementation must do that, and a reader should be able to predict the result. If it is in [Not permitted in v1](#not-permitted-in-v1), do not build it in this project. If it is in [Deferred to a later milestone](#deferred-to-a-later-milestone), it is planned and not specified. If it is in [Open questions](#open-questions), it is not decided, and this rulebook does not answer it.

Project-level defaults live in [Config](../Config/README.md). The Market package loads them through `market.config`.

## Predicting one order

A participant submits an order. The gateway validates it and assigns an ID.

Validation rejects an off-tick price, a non-positive price, insufficient available buying power or shares, a market buy when the ask book is empty, and a market sell when the bid book is empty, before the book changes. Off-tick means the price is not a multiple of the configured tick size. An invalid order does not change the book. The valid path is different: the matching engine matches the order, then the residual rule is applied, then accounts are updated, then events are published (`OrderAccepted`, then any `TradeExecuted`).

The incoming order matches eligible opposite-side orders until it cannot match further. A match may be a full fill, a partial fill, or a trade against more than one counterparty. The execution price is the resting order's price.

A buy limit may trade with a resting sell at or below the buyer's limit. A sell limit may trade with a resting buy at or above the seller's limit. A market buy may trade with a resting sell at or inside the band. A market sell may trade with a resting bid at or inside the band. Among eligible resting orders, a better price takes precedence. At the same price, the earlier arrival ranks first. On the bid side a higher price is better. On the ask side a lower price is better.

A market order walks the opposite book in that price-time order until its remaining quantity is gone, opposite liquidity is exhausted, or the next resting price is outside the band. Portions of one market order may execute at different resting prices. Each execution price is still the resting order's price. Market orders are never added to the book. A market buy also stops when the next share would exceed available buying power at submit time. Unfilled market quantity that cannot trade inside the band is cancelled.

If the incoming taking order would trade with that participant's own resting order, self-trade prevention cancels the resting order. The incoming order then continues to match against other liquidity.

Unfilled residual quantity of a limit order rests in the book. Unfilled residual quantity of a market order is cancelled and does not rest. After that, the live resting book must not contain prices that could immediately cross. This assumes every book change passes through the matching engine. Two resting orders that could trade with each other must not both remain in the book.

Decreasing an order's quantity keeps its FIFO queue position. Any other modification is a cancel plus a new order, so that order loses time priority.

Cancelling an order removes its remaining quantity from the book. A repeated cancel of an unknown or already-dead order is a rejection.

A trade decreases buyer cash and increases buyer holdings. It increases seller cash and decreases seller holdings. That is the pre-fee transfer. Buyer and seller position changes offset. Buyer and seller cash transfers offset before fees.

Mark-to-market is position times last trade price for the symbol, or the scenario starting price when no trade has occurred yet. How the scenario starting price is chosen may change later; the mark rule still uses whatever that configured start is until a trade exists. Equity is `(cash + mark_to_market) * buying_power_ratio`. Buying power is `equity - mark_to_market`. The ratio is configurable (`1` behaves like a cash account; `2` is 2× margin-style). Each agent starts with a configured cash endowment (default 1,000,000). Open orders reserve buying power or shares. Short sales are not represented.

On the valid path, after matching, the residual rule, and account updates, the event log publishes `OrderAccepted` first, then zero or more `TradeExecuted` events in fill order. `OrderAccepted` carries remaining quantity so consumers can tell whether anything rested; there is no separate resting event.

The instrument is the stock `JPM`. Prices are integer ticks. Tick size defaults to 1 and is configurable. Price bands use the simulation [limit-up limit-down](#limit-up-limit-down) rules. Bands apply for the whole session. An incoming limit order priced outside the band is repriced to the band and keeps its time priority. The [LULD flow](#luld-flow) diagram shows reference price, band floor, order handling, limit state, and resume.

A reader uses these rules, including the [limit-up limit-down](#limit-up-limit-down) rules, to predict the exchange path.

## Rules already decided

### Venue

- One centralized electronic exchange.
- The instrument is a stock. The symbol is `JPM`.
- The session stays continuous only. There is no opening or closing auction in this version.
- Local simulation only.

### Prices, bands, quantities, and identity

- Prices are integer ticks, not floating-point dollar values.
- Tick size defaults to 1 and is a configurable parameter.
- Off-tick means not a multiple of the configured tick size. Off-tick prices are rejected during order validation, before the book changes.
- Non-positive prices are rejected during order validation, before the book changes.
- Price bands use the simulation limit-up limit-down rules in [Limit-up limit-down](#limit-up-limit-down).
- Quantities are integer units.
- Minimum quantity and maximum quantity are configurable parameters. No values are chosen, so they do not yet constrain an order.
- An order distinguishes original quantity, executed quantity, and remaining quantity.
- Side and status use enumerations, not free strings. The trading rules use two sides: buy and sell.
- Order status labels are: `REJECTED`, `OPEN`, `PARTIALLY_FILLED`, `FILLED`, `CANCELLED`.
- The gateway assigns order IDs. Identifier formats use `|` as the field delimiter:
  - Participant ID: `{strategy_name}{n}` (for example `StatArb1`). `n` increments per agent that uses that strategy.
  - Order ID: `{participant_id}|{symbol}|{simulated_timestamp}|{sequence}`
  - Trade ID: `{original_qty}x{fill_qty}|{simulated_timestamp}|{sequence}` where `fill_qty` is this trade's executed quantity (for example `100x40|1234|7` for a buy-100 that fills 40).
  - Event ID: `{simulated_timestamp}|{sequence}`

### Clock and events

- The simulation is discrete-event. The clock is simulated. It is not wall-clock polling.
- Simulated timestamps are integer milliseconds.
- Session length is a configurable simulated duration. The default is 600,000 ms (10 minutes). Scenario files under `Market/configs/` set the run seed, starting price, and session length.
- The scheduler is a priority queue ordered by simulated timestamp, then a deterministic sequence number. The controller owns one sequence counter for wakes and exchange events.
- The clock advances to the next event.
- Simulated timestamps stay separate from real processing timestamps.
- The controller sends **wake** commands to participants. Participants decide whether to submit or cancel; they do not advance the clock.
- When multiple participants are due at the same simulated timestamp, wake order is a **seeded random permute** of those participants. The permute uses `random.Random` seeded from the run seed, with a per-participant sub-stream derived from that seed. Orders and cancels from a wake are applied before the next wake at that timestamp.
- An agent woken at time `t` may schedule a future wake only at a strictly later timestamp. Same-timestamp re-wake is not allowed.
- A minimal in-memory event log is owned by the simulation controller (pulled forward from the market-data milestone). Gateway results append into that log.
- The explicit exchange events are `SubmitOrder`, `CancelOrder`, `OrderAccepted`, `OrderRejected`, and `TradeExecuted`. There is no separate resting event.
- On the valid path, after matching, the residual rule, and account updates, publish `OrderAccepted` first, then each `TradeExecuted` in fill order.
- `OrderAccepted` means the order passed validation and entered matching. Its payload includes remaining quantity after the residual rule so a consumer can see whether quantity rested on the book.

### Lifecycle

1. Submit.
2. Validate.
3. Reject if invalid.
4. Otherwise match.
5. Apply the residual-order rule.
6. Update accounts.
7. Publish events (`OrderAccepted`, then any `TradeExecuted`).

No invalid order changes the book.

### Matching

- An incoming order matches eligible opposite-side orders until it cannot match further.
- Full fills, partial fills, and multiple counterparties are in scope.
- Execution price, in this baseline, is the resting order's price.
- A buy limit may trade with a resting sell at or below the buyer's limit, and only at or inside the band.
- A sell limit may trade with a resting buy at or above the seller's limit, and only at or inside the band.
- A market buy may trade with a resting sell at or inside the band. A market sell may trade with a resting bid at or inside the band.
- A market order stops when the next resting price is outside the band. Unfilled market quantity that cannot trade inside the band is cancelled.
- A market buy is rejected when the ask book is empty. A market sell is rejected when the bid book is empty.
- A market order walks opposite liquidity in price-time priority until filled, liquidity is exhausted, or the next resting price is outside the band. Portions may execute at different resting prices. Market orders never rest.
- A market buy also stops when the next share would cost more than remaining available buying power measured at submit time. Unfilled residual is cancelled and does not rest. Status stays `PARTIALLY_FILLED` when some quantity executed, or `CANCELLED` when none did.
- A better price takes precedence. A higher bid is better than a lower bid. A lower ask is better than a higher ask.
- At the same price, earlier arrival ranks first.
- Self-trade prevention cancels the existing resting order. The incoming taking order continues to match against other liquidity.
- Decreasing quantity keeps FIFO queue position. Any other modification is a cancel plus a new order, and it loses time priority.
- A repeated cancel of an unknown or already-dead order is a rejection.
- The same valid state and the same event sequence always produce the same outcome.

### Residual quantity and the resting book

- Unfilled residual quantity of a limit order rests in the book. A limit order that was repriced to a band rests at its current working price.
- An unfilled market order is cancelled, not left resting. A partial fill does not change that: the quantity that did not trade is cancelled. Quantity that cannot trade inside the band is cancelled the same way.
- The live resting book must not contain prices that could immediately cross, assuming every book change passes through the matching engine.
- Cancelling an order removes its remaining quantity.

### Accounts, at the level already fixed

- Buying power ratio is configurable. Ratio `1` is cash-style; ratio `2` is 2× margin-style. Other positive ratios are allowed by config.
- Mark-to-market for a symbol is `position * last_trade_price`. If no trade has occurred yet, use the scenario starting price as the mark. How that starting price is chosen may change later.
- Equity is `(cash + mark_to_market) * buying_power_ratio`.
- Buying power is `equity - mark_to_market`. With ratio `1` this equals cash. With ratio `2` it equals `2 * cash + mark_to_market`.
- Each agent starts with a configured cash endowment. The default is 1,000,000.
- Short sales are not represented. There are no brokers to borrow shares.
- The ledger tracks cash, holdings, reserved buying power, reserved shares, open orders, and fills.
- A trade decreases buyer cash and increases buyer holdings, and increases seller cash and decreases seller holdings, before fees.
- Buyer and seller position changes offset.
- Buyer and seller cash transfers offset before fees.
- Open orders reserve capacity and reduce what a participant may submit next:
  - Limit buy: reserve `price * remaining_quantity` against buying power.
  - Limit sell: reserve `remaining_quantity` shares.
  - Market buy: reserve `best_ask * quantity`. If the ask book is empty, reject the order.
  - Market sell: if the bid book is empty, reject the order.
  - On fill or cancel, release or reduce the matching reserve.
  - Market-buy walk may clear worse prices than best ask. Matching stops before spending would exceed available buying power at submit.
- Available buying power for a new buy is buying power minus reserved buying power. Available shares for a new sell are position minus reserved shares.
- Remaining quantity is never negative.
- Fill quantity never exceeds either order's remaining quantity.
- Trade quantities reconcile with executed order quantities.

### Participants and data, at the level already fixed

- Participants are basic scripted traders at first. Building them is not part of this setup step. A completed Project 1 includes one buyer, one seller, and one noise trader with settings under `Market/configs/`. They exist to exercise the exchange; agentic agents replace them later.
- Order state has one authoritative source of truth.
- Market data publishes full-book snapshots (on demand and every `snapshot_clock_cycles_release` clock cycles, default 10) and incremental updates between them. Increments are required.
- A later consumer must be able to rebuild the book from a snapshot plus updates.
- For now participants may read the live book; feed-only observation is a future-project change.
- Replay of the same inputs reproduces the same final state.
- The same configuration, seed, and initial conditions reproduce the same event history and final state.
- Milestone 7/8 runs end when simulated time reaches `session_length_ms`.

### Limit-up limit-down

These are simulation rules for this exchange. They are not a copy of NYSE or of the Limit Up-Limit Down Plan.

Bands apply for the whole session, not only during a limit state. Trading may occur at a band price. Trading may not occur below the lower band or above the upper band.

Configurable defaults:

- Band percent: 5%.
- Limit state: 15 seconds.
- Reference window: 5 minutes.
- Pause length: 5 minutes.
- First reference price: 100.

The reference price is the 5-minute rolling average of trades.

Compute the unrounded band prices from that reference:

- lower = reference × (1 − band)
- upper = reference × (1 + band)

Floor both band prices to a whole tick. Example: reference 101 and a 5% band give 95.95 and 106.05, which floor to 95 and 106. Prices are integer ticks.

Ordinary reference-price updates require at least a 1% move, and a new reference price lasts at least 30 seconds.

An incoming limit order priced outside the band is repriced to the band. It is not rejected and not cancelled. A buy limit priced above the upper band, and a sell limit priced above the upper band, are repriced to the upper band. A sell limit priced below the lower band, and a buy limit priced below the lower band, are repriced to the lower band. The order keeps its time priority. Do not add a new sequence number.

A limit that was already resting before a band change stays at its working price when that working price is now on the far side of the new band. Do not reprice or cancel it merely because the new band no longer includes it. When the band shifts, reprice a resting buy whose working price is above the new upper band down to the upper band, and reprice a resting sell whose working price is below the new lower band up to the lower band. Keep time priority. Do not add a new sequence number. Those through-band reprices keep the best bid and best offer tradable across the band shift. If the band later includes the original limit, restore that original limit. The order still keeps its time priority.

A market order trades only at or inside the band. The collar is the same as the band. There is no separate NYSE collar percentage. Unfilled market quantity that cannot trade inside the band is cancelled.

A limit state starts when the best bid is on the upper band, or the best offer is on the lower band. During a limit state, trading continues inside the band.

The first reference price is configurable. The default is 100. A simulation may override it at initialization.

If no trade occurred in the prior 5 minutes, the reference price stays constant.

If the limit state ends within 15 seconds, set a fresh reference from the 5-minute average and floor new band prices. A limit state ends before 15 seconds when the limit-state quotes are fully executed or cancelled.

If the limit state lasts the full 15 seconds, pause trading. The pause lasts 5 minutes. Pause length is configurable. During a pause, resting orders remain resting. New orders that arrive while trading is paused are cancelled. After the pause, set the reference to the 5-minute average, not a reopening auction price. Auctions stay out of scope.

Where these simulation rules simplify NYSE:

- Band prices use a whole-tick floor.
- The band percent is configurable.
- The market-order collar equals the band.
- After a pause, the reference is the 5-minute average.
- A repriced order keeps its time priority.

#### LULD flow

```mermaid
flowchart TD
  first["First reference price: configurable, default 100.<br/>A simulation may override it at initialization."]
  ref["Reference price: 5-minute rolling average of trades.<br/>If no trade occurred in the prior 5 minutes, the reference stays constant."]
  calc["lower = reference x (1 - band)<br/>upper = reference x (1 + band)"]
  floor["Floor both band prices to a whole tick"]
  bands["Bands apply for the whole session"]
  order{"Incoming order"}
  limit["Incoming limit priced outside the band"]
  reprice["Reprice to the band. Do not reject or cancel.<br/>Keep time priority. Do not add a sequence number."]
  restore["Resting far-side price stays after a band change.<br/>Through-band resting buys above the upper band<br/>and sells below the lower band are repriced.<br/>If the band later includes the original limit, restore it"]
  market["Market order"]
  stop["Trade only at or inside the band. Collar equals the band."]
  cancel["Cancel unfilled quantity that cannot trade inside the band"]
  start{"Best bid on the upper band,<br/>or best offer on the lower band?"}
  limitState["Limit state starts. Trading continues inside the band."]
  early["Ends before 15 seconds when the limit-state quotes<br/>are fully executed or cancelled"]
  exit15["Ends within 15 seconds:<br/>fresh reference from the 5-minute average,<br/>floor new band prices"]
  pause["Lasts the full 15 seconds: pause trading for 5 minutes.<br/>Pause length is configurable."]
  paused["During the pause: resting orders remain resting.<br/>New orders that arrive are cancelled."]
  resume["After the pause, set the reference to the 5-minute average,<br/>not a reopening auction price"]

  first --> ref --> calc --> floor --> bands --> order
  order --> limit --> reprice --> restore
  order --> market --> stop --> cancel
  bands --> start
  start -->|yes| limitState
  limitState --> early --> exit15
  limitState --> pause --> paused --> resume
```

## Not permitted in v1

- Live order routing, or a connection to a real venue.
- Replicating Nasdaq, or any production rulebook, in full.
- Many sophisticated order types. Iceberg, stop, peg, discretionary, and similar types are out.
- A language model inside the matching engine. Core execution rules stay ordinary deterministic code.
- Optimizing for speed before correctness.
- Building market-maker or execution agents in Project 1. Scripted traders are a later milestone of this project; autonomous trading agents are the next project.
- Short sales. There are no brokers to borrow shares.

## Deferred to a later milestone

These are intentionally later. No schedule or table is filled in here.

- Participant and account creation rules. Review later.
- Fees and position limits. They are configurable parameters and should closely follow NYSE. No NYSE fee table is copied, and no values are chosen. They still wait until the accounting path is correct. Until then, cash and position changes are the pre-fee transfers above, with no fee and no position-limit check.
- Opening or closing auctions. The session stays continuous only. Auctions stay out of scope until a later review.

Latency is named only as a later study topic. No latency model is deferred into a specified rule, because none was chosen.

## Open questions

None remain for the Project 1 LULD rules above.
