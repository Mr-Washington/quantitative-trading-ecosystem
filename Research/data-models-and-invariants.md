# Data models and invariants

Starting entities only. Add a field when a feature requires it. Do not add fields in advance.

Identifier formats are decided in the [rulebook](exchange-rulebook.md#prices-bands-quantities-and-identity). Fields use `|` as the delimiter.

## Entities

### Order

- Order ID (`{participant_id}|{symbol}|{simulated_timestamp}|{sequence}`)
- Participant ID (`{strategy_name}{n}`)
- Side
- Order type (limit or market)
- Price
- Original quantity
- Executed quantity
- Remaining quantity
- Status (`REJECTED`, `OPEN`, `PARTIALLY_FILLED`, `FILLED`, `CANCELLED`)
- Arrival sequence

Original quantity, executed quantity, and remaining quantity stay distinct. Side, order type, and status are enumerations, not free strings. Only limit orders rest in the book.

### Trade

- Trade ID (`{original_qty}x{fill_qty}|{simulated_timestamp}|{sequence}`; `fill_qty` is this trade's quantity)
- Resting order ID
- Incoming order ID
- Execution price
- Quantity
- Simulated timestamp

The baseline execution price is the resting order's price.

### OrderBook

- Bid levels
- Ask levels
- Active-order index

Concrete structure and Milestone 2 APIs are below under [Order book structure](#order-book-structure).

### Account

- Cash balance
- Position
- Reserved buying power
- Reserved shares
- Open orders
- Buying power ratio (from config)

Mark-to-market is `position * last_trade_price`, or scenario starting price if no trade yet. Equity is `(cash + mark_to_market) * buying_power_ratio`. Buying power is `equity - mark_to_market`. Starting cash defaults to 1,000,000 per agent. Reserve rules are in the [rulebook](exchange-rulebook.md#accounts-at-the-level-already-fixed).

### MarketEvent

- Event ID (`{simulated_timestamp}|{sequence}`)
- Event type
- Simulated timestamp
- Sequence number
- Payload

The explicit exchange event types are `SubmitOrder`, `CancelOrder`, `OrderAccepted`, `OrderRejected`, and `TradeExecuted`. There is no separate resting event. On the valid path, publish `OrderAccepted` (with remaining quantity) before any `TradeExecuted`. Controller **wake** commands coordinate participants on the simulated clock; they are not exchange book events.

### MarketSnapshot

- Best bid
- Best ask
- Depth: **full book** (every price level with resting quantity / order queue needed to rebuild)
- Recent trades
- Market timestamp

Full snapshots are published on demand and every `snapshot_clock_cycles_release` scheduler clock cycles (default 10). Between full snapshots the feed publishes **incremental updates**. Rebuild requires snapshot plus increments.

### SimulationConfig

- Random seed
- Starting price
- Session length in simulated milliseconds (default 600,000 = 10 minutes); Milestone 7/8 stop condition
- `snapshot_clock_cycles_release` (default 10)
- Participant settings (buyer / seller / noise / `diagnostic_mode`; see `Market/configs/README.md`)

The symbol is `JPM`. Tick size defaults to 1 and lives in `Config/`, not in scenario files. Scenario files under `Market/configs/` set seed, starting price, session length, snapshot cadence, and participant settings. Project defaults are in `Config/`.

## Order book structure

Milestone 2 design. Correctness first. Standard library only. No execution in this milestone.

The book is the authoritative store of resting limit orders. Market-order residuals never enter it. Status labels and identifier formats are decided in the [rulebook](exchange-rulebook.md); Milestone 2/3 code may still use opaque ints until the gateway milestone adopts the string formats.

### Internal layout

| Field | Shape | Role |
| --- | --- | --- |
| `orders_by_id` | `dict[OrderId, Order]` | Active-order index. O(1) find and cancel. Holds original, executed, and remaining quantity, side, price, arrival sequence, and participant ID. |
| `bids` | `dict[int, deque[OrderId]]` | Bid price → FIFO queue of order IDs. Higher price is better. |
| `asks` | `dict[int, deque[OrderId]]` | Ask price → FIFO queue of order IDs. Lower price is better. |
| `best_bid` | `int` or `None` | Cached best bid price. Updated on add, cancel, and level depletion. |
| `best_ask` | `int` or `None` | Cached best ask price. Updated on add, cancel, and level depletion. |

Empty price levels are deleted. The live book never shows a zero-quantity level.

```mermaid
flowchart TB
  subgraph index [Active index]
    OrdersById["orders_by_id: OrderId to Order"]
  end
  subgraph bidSide [Bids]
    BidLevel["price to deque of OrderIds"]
    BestBid["best_bid"]
  end
  subgraph askSide [Asks]
    AskLevel["price to deque of OrderIds"]
    BestAsk["best_ask"]
  end
  OrdersById -.-> BidLevel
  OrdersById -.-> AskLevel
  BidLevel --> BestBid
  AskLevel --> BestAsk
```

### Why this shape

- Price–time priority maps directly: the best price key plus the head of that price's deque is the earliest eligible resting order at that price.
- Cancel by ID uses `orders_by_id`, then removes that ID from the price queue.
- Quantity decrease mutates `remaining_qty` on the `Order` in place and leaves the ID in the deque, so FIFO position is kept.
- Market orders never enter `bids` or `asks`.

### Milestone 2 public operations

No matching and no trade creation.

| Operation | Behavior |
| --- | --- |
| `add(order)` | Limit orders only. Insert the order ID at the tail of the price queue. Update the active index and BBO. |
| `cancel(order_id)` | Remove remaining quantity from the book. Reject if the order is unknown or already dead. |
| `reduce_quantity(order_id, new_remaining)` | Decrease only. Keep queue position. Reject an increase or any change that is not a pure quantity decrease (those are cancel-plus-new at the caller). |
| `get(order_id)` | Return the order from the active index, or indicate missing. |
| `best_bid()` / `best_ask()` | Return the cached best prices, or empty when that side has no levels. |
| `depth_at(side, price)` | Quantity at one price level. Helper for later market data. |
| Level / book snapshot helpers | Enough for later complete snapshots. Not a full market-data feed in Milestone 2. |

### Book-local invariants

- Remaining quantity is never negative.
- Cancel clears the order from both `orders_by_id` and its price queue.
- Empty levels are removed.
- Only limit residuals rest.

A non-crossed live book is a matching-engine post-condition after match and the residual rule (Milestone 3). The book alone does not enforce that every caller path avoids crosses; every book-changing path is assumed to go through matching once the engine exists. See the [rulebook](exchange-rulebook.md#residual-quantity-and-the-resting-book) and [exchange operations](exchange-operations.md).

## Invariants future tests must enforce

- No negative remaining quantity.
- Fill quantity never exceeds either order's remaining quantity.
- Limit-order price constraints are respected.
- Better-priced eligible orders execute first.
- Earlier eligible orders execute first at the same price.
- Cancelling an order removes its remaining quantity.
- Trade quantities reconcile with executed order quantities.
- Buyer and seller position changes offset.
- Buyer and seller cash transfers offset before fees.
- Replay reproduces the same final state.

Also required later, still without specified cases:

- Rejection paths
- Empty books
- Repeated cancellation requests
- Multiple orders at one price
- Simultaneous events with identical simulated timestamps (decided policy: seeded random permute of participant wakes; apply that wake's submits/cancels before the next same-`t` wake — see [scheduler and runner](exchange-operations.md#scheduler-and-runner))

The test modules in `Market/tests/` name the invariant they will protect. They do not contain tests yet.
