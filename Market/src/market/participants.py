"""Scripted buyer, seller, and noise trader.

These roles exercise the exchange path for Milestones 7–8. They are not alpha
strategies; agentic agents replace them in a later project. Behavior is driven
by ``participant_settings`` / ``diagnostic_mode`` from scenario YAML.
"""

from __future__ import annotations

from market.config import (
    BuyerSettings,
    NoiseTraderSettings,
    ParticipantSettings,
    SellerSettings,
)
from market.models import OrderType, ParticipantId, Side
from market.runner import WakeContext


class ScriptedBuyer:
    """Posts bids / lifts asks to create buy pressure."""

    def __init__(self, settings: BuyerSettings, *, diagnostic_mode: str) -> None:
        self.participant_id = ParticipantId("Buyer1")
        self.settings = settings
        self.diagnostic_mode = diagnostic_mode

    def on_wake(self, context: WakeContext) -> None:
        if self._maybe_cancel(context):
            self._schedule_next(context)
            return
        quantity = self.settings.order_quantity
        if self.diagnostic_mode == "partial_fill_bursts":
            quantity = max(quantity, 40)
        if self.diagnostic_mode == "heavy_submission":
            quantity = max(quantity, 20)

        ask = context.best_ask
        mark = context.fundamental_value
        if ask is not None:
            price = max(1, ask - self.settings.limit_offset_ticks)
            # Lift liquidity when offset is zero so trades actually happen.
            if self.settings.limit_offset_ticks == 0:
                price = ask
        else:
            price = max(1, mark - self.settings.limit_offset_ticks)

        context.submit(
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=quantity,
            price=price,
        )
        self._schedule_next(context)

    def _maybe_cancel(self, context: WakeContext) -> bool:
        if self.diagnostic_mode != "occasional_cancels":
            return False
        open_ids = context.open_order_ids()
        if not open_ids:
            return False
        if context.rng.random() >= 0.35:
            return False
        context.cancel(open_ids[context.rng.randrange(len(open_ids))])
        return True

    def _schedule_next(self, context: WakeContext) -> None:
        _schedule_wake(context, self.settings.wake_interval_ms)


class ScriptedSeller:
    """Posts asks / hits bids to create sell pressure."""

    def __init__(self, settings: SellerSettings, *, diagnostic_mode: str) -> None:
        self.participant_id = ParticipantId("Seller1")
        self.settings = settings
        self.diagnostic_mode = diagnostic_mode

    def on_wake(self, context: WakeContext) -> None:
        if self._maybe_cancel(context):
            self._schedule_next(context)
            return
        quantity = self.settings.order_quantity
        if self.diagnostic_mode == "partial_fill_bursts":
            # Smaller resting size than buyer takes → repeated partial fills.
            quantity = max(1, min(quantity, 8))
        if self.diagnostic_mode == "heavy_submission":
            quantity = max(quantity, 20)

        available = context.available_shares()
        if available <= 0:
            self._schedule_next(context)
            return
        quantity = min(quantity, available)

        bid = context.best_bid
        mark = context.fundamental_value
        if bid is not None:
            price = bid + self.settings.limit_offset_ticks
            if self.settings.limit_offset_ticks == 0:
                price = bid
        else:
            price = mark + self.settings.limit_offset_ticks

        context.submit(
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=quantity,
            price=max(1, price),
        )
        self._schedule_next(context)

    def _maybe_cancel(self, context: WakeContext) -> bool:
        if self.diagnostic_mode != "occasional_cancels":
            return False
        open_ids = context.open_order_ids()
        if not open_ids:
            return False
        if context.rng.random() >= 0.35:
            return False
        context.cancel(open_ids[context.rng.randrange(len(open_ids))])
        return True

    def _schedule_next(self, context: WakeContext) -> None:
        _schedule_wake(context, self.settings.wake_interval_ms)


class NoiseTrader:
    """One noise trader: random side and size within configured bounds."""

    def __init__(self, settings: NoiseTraderSettings, *, diagnostic_mode: str) -> None:
        self.participant_id = ParticipantId("Noise1")
        self.settings = settings
        self.diagnostic_mode = diagnostic_mode

    def on_wake(self, context: WakeContext) -> None:
        if self.diagnostic_mode == "occasional_cancels":
            open_ids = context.open_order_ids()
            if open_ids and context.rng.random() < 0.25:
                context.cancel(open_ids[context.rng.randrange(len(open_ids))])
                _schedule_wake(context, self.settings.wake_interval_ms)
                return

        buy = context.rng.random() < self.settings.side_buy_probability
        low = self.settings.order_quantity_min
        high = self.settings.order_quantity_max
        quantity = context.rng.randint(low, high)
        mark = context.fundamental_value
        tick = context.rng.randint(0, 2)

        if buy:
            ask = context.best_ask
            price = ask if ask is not None else max(1, mark - tick)
            if self.diagnostic_mode == "heavy_submission" and ask is not None:
                price = ask
            context.submit(
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=quantity,
                price=max(1, price),
            )
        else:
            available = context.available_shares()
            if available <= 0:
                # Flip to a bid when flat so the agent still stresses the path.
                bid_px = context.best_bid or max(1, mark - tick)
                context.submit(
                    side=Side.BUY,
                    order_type=OrderType.LIMIT,
                    quantity=quantity,
                    price=max(1, bid_px),
                )
            else:
                quantity = min(quantity, available)
                bid = context.best_bid
                price = bid if bid is not None else mark + tick
                if self.diagnostic_mode == "heavy_submission" and bid is not None:
                    price = bid
                context.submit(
                    side=Side.SELL,
                    order_type=OrderType.LIMIT,
                    quantity=quantity,
                    price=max(1, price),
                )
        _schedule_wake(context, self.settings.wake_interval_ms)


def build_scripted_participants(
    settings: ParticipantSettings,
) -> tuple[ScriptedBuyer, ScriptedSeller, NoiseTrader]:
    mode = settings.diagnostic_mode
    return (
        ScriptedBuyer(settings.buyer, diagnostic_mode=mode),
        ScriptedSeller(settings.seller, diagnostic_mode=mode),
        NoiseTrader(settings.noise, diagnostic_mode=mode),
    )


def _schedule_wake(context: WakeContext, interval_ms: int) -> None:
    nxt = context.simulated_timestamp + interval_ms
    if nxt >= context.session_length_ms:
        return
    context.schedule_wake(nxt)
