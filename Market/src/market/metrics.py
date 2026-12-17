"""Run statistics, summaries, and Milestone 8 diagnostic plots."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from market.market_data import IncrementalUpdate, MarketDataMessage, MarketSnapshot
from market.models import EventType
from market.scheduler import HistoryEvent, HistoryWake


@dataclass(frozen=True)
class RunMetrics:
    accepted_orders: int
    rejected_orders: int
    cancel_events: int
    trade_count: int
    traded_volume: int
    partial_fills: int
    wake_count: int
    snapshot_count: int
    incremental_count: int
    final_best_bid: int | None
    final_best_ask: int | None
    final_spread: int | None
    accounts_reconcile: bool

    def summary_lines(self) -> list[str]:
        spread = "n/a" if self.final_spread is None else str(self.final_spread)
        return [
            f"accepted_orders={self.accepted_orders}",
            f"rejected_orders={self.rejected_orders}",
            f"cancel_events={self.cancel_events}",
            f"trade_count={self.trade_count}",
            f"traded_volume={self.traded_volume}",
            f"partial_fills={self.partial_fills}",
            f"wake_count={self.wake_count}",
            f"snapshots={self.snapshot_count}",
            f"incrementals={self.incremental_count}",
            f"final_bbo={self.final_best_bid}/{self.final_best_ask} spread={spread}",
            f"accounts_reconcile={self.accounts_reconcile}",
        ]


def compute_metrics(
    history: tuple[HistoryWake | HistoryEvent, ...],
    market_data: tuple[MarketDataMessage, ...],
    *,
    best_bid: int | None,
    best_ask: int | None,
    accounts_reconcile: bool,
) -> RunMetrics:
    accepted = 0
    rejected = 0
    cancels = 0
    trades = 0
    volume = 0
    partials = 0
    wakes = 0
    for row in history:
        if isinstance(row, HistoryWake):
            wakes += 1
            continue
        if row.event_type is EventType.ORDER_ACCEPTED:
            accepted += 1
            payload = dict(row.payload)
            remaining = payload.get("remaining_quantity")
            executed = payload.get("executed_quantity")
            if (
                isinstance(remaining, int)
                and isinstance(executed, int)
                and executed > 0
                and remaining > 0
            ):
                partials += 1
        elif row.event_type is EventType.ORDER_REJECTED:
            rejected += 1
        elif row.event_type is EventType.CANCEL_ORDER:
            cancels += 1
        elif row.event_type is EventType.TRADE_EXECUTED:
            trades += 1
            payload = dict(row.payload)
            qty = payload.get("quantity")
            if isinstance(qty, int):
                volume += qty

    snapshots = sum(1 for msg in market_data if isinstance(msg, MarketSnapshot))
    incrementals = sum(1 for msg in market_data if isinstance(msg, IncrementalUpdate))
    spread = None
    if best_bid is not None and best_ask is not None:
        spread = best_ask - best_bid

    return RunMetrics(
        accepted_orders=accepted,
        rejected_orders=rejected,
        cancel_events=cancels,
        trade_count=trades,
        traded_volume=volume,
        partial_fills=partials,
        wake_count=wakes,
        snapshot_count=snapshots,
        incremental_count=incrementals,
        final_best_bid=best_bid,
        final_best_ask=best_ask,
        final_spread=spread,
        accounts_reconcile=accounts_reconcile,
    )


def _series_from_snapshots(
    market_data: tuple[MarketDataMessage, ...],
) -> tuple[list[int], list[float | None], list[int | None], list[int]]:
    times: list[int] = []
    mids: list[float | None] = []
    spreads: list[int | None] = []
    depths: list[int] = []
    for msg in market_data:
        if not isinstance(msg, MarketSnapshot):
            continue
        times.append(msg.simulated_timestamp)
        if msg.best_bid is not None and msg.best_ask is not None:
            mids.append((msg.best_bid + msg.best_ask) / 2.0)
            spreads.append(msg.best_ask - msg.best_bid)
        else:
            mids.append(None)
            spreads.append(None)
        depth = 0
        if msg.bids:
            depth += msg.bids[0].remaining_quantity
        if msg.asks:
            depth += msg.asks[0].remaining_quantity
        depths.append(depth)
    return times, mids, spreads, depths


def write_diagnostic_plots(
    market_data: tuple[MarketDataMessage, ...],
    history: tuple[HistoryWake | HistoryEvent, ...],
    output_dir: Path,
    *,
    title_prefix: str = "run",
) -> list[Path]:
    """Write two or three PNG plots for a simulated run. Returns written paths."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as exc:  # pragma: no cover - optional until installed
        raise RuntimeError(
            "matplotlib is required for diagnostic plots; pip install matplotlib"
        ) from exc

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    times, mids, spreads, depths = _series_from_snapshots(market_data)
    written: list[Path] = []

    # Plot 1 — midprice and spread over simulated time
    path1 = output_dir / f"{title_prefix}_mid_spread.png"
    fig, ax_mid = plt.subplots(figsize=(9, 4))
    if times:
        ax_mid.plot(times, mids, color="#1f4e79", label="midprice")
        ax_mid.set_ylabel("midprice")
        ax_spread = ax_mid.twinx()
        ax_spread.plot(times, spreads, color="#c45c26", alpha=0.8, label="spread")
        ax_spread.set_ylabel("spread")
    ax_mid.set_xlabel("simulated time (ms)")
    ax_mid.set_title(f"{title_prefix}: midprice and spread")
    fig.tight_layout()
    fig.savefig(path1, dpi=120)
    plt.close(fig)
    written.append(path1)

    # Plot 2 — top-of-book depth from snapshots
    path2 = output_dir / f"{title_prefix}_depth.png"
    fig, ax = plt.subplots(figsize=(9, 4))
    if times:
        ax.step(times, depths, where="post", color="#2f6b3b")
    ax.set_xlabel("simulated time (ms)")
    ax.set_ylabel("top-of-book depth (bid+ask qty)")
    ax.set_title(f"{title_prefix}: top-of-book depth")
    fig.tight_layout()
    fig.savefig(path2, dpi=120)
    plt.close(fig)
    written.append(path2)

    # Plot 3 — cumulative trades and volume from the event history
    path3 = output_dir / f"{title_prefix}_volume.png"
    trade_times: list[int] = []
    cum_trades: list[int] = []
    cum_volume: list[int] = []
    t_count = 0
    v_count = 0
    for row in history:
        if not isinstance(row, HistoryEvent):
            continue
        if row.event_type is not EventType.TRADE_EXECUTED:
            continue
        t_count += 1
        payload = dict(row.payload)
        qty = payload.get("quantity")
        if isinstance(qty, int):
            v_count += qty
        trade_times.append(row.simulated_timestamp)
        cum_trades.append(t_count)
        cum_volume.append(v_count)

    fig, ax_t = plt.subplots(figsize=(9, 4))
    if trade_times:
        ax_t.plot(trade_times, cum_trades, color="#1f4e79", label="trades")
        ax_t.set_ylabel("cumulative trades")
        ax_v = ax_t.twinx()
        ax_v.plot(trade_times, cum_volume, color="#6b2f8b", label="volume")
        ax_v.set_ylabel("cumulative volume")
    ax_t.set_xlabel("simulated time (ms)")
    ax_t.set_title(f"{title_prefix}: cumulative trades and volume")
    fig.tight_layout()
    fig.savefig(path3, dpi=120)
    plt.close(fig)
    written.append(path3)

    return written
