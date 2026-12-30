"""Limit-up limit-down state for the simulated exchange.

Rules live in Research/exchange-rulebook.md. This module tracks the reference
price, bands, limit state, and pause. It does not match orders.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from market.config import LuldSettings
from market.order_book import OrderBook


# Ordinary reference updates: rulebook constants, not extra config knobs.
ORDINARY_MOVE_FRACTION = 0.01
ORDINARY_MIN_DURATION_MS = 30_000


@dataclass(frozen=True)
class BandView:
    reference_price: float
    lower_band: int
    upper_band: int
    limit_state: bool
    paused: bool


class LuldController:
    """Whole-session bands, limit state, and pause."""

    def __init__(
        self,
        settings: LuldSettings,
        *,
        tick_size: int,
        first_reference_price: int | None = None,
    ) -> None:
        if tick_size <= 0:
            raise ValueError("tick size must be positive")
        reference = (
            settings.first_reference_price
            if first_reference_price is None
            else first_reference_price
        )
        if reference <= 0:
            raise ValueError("first reference price must be positive")

        self.settings = settings
        self.tick_size = tick_size
        self.reference_price = float(reference)
        self.lower_band, self.upper_band = compute_bands(
            self.reference_price, settings.band_percent, tick_size
        )
        self._trades: list[tuple[int, int]] = []
        self._reference_set_at = 0
        self._limit_state_started_at: int | None = None
        self._limit_state_side: str | None = None
        self._pause_until: int | None = None
        self.now = 0

    @property
    def enabled(self) -> bool:
        return self.settings.enabled

    @property
    def paused(self) -> bool:
        return self._pause_until is not None and self.now < self._pause_until

    @property
    def in_limit_state(self) -> bool:
        return self._limit_state_started_at is not None and not self.paused

    def view(self) -> BandView:
        return BandView(
            reference_price=self.reference_price,
            lower_band=self.lower_band,
            upper_band=self.upper_band,
            limit_state=self.in_limit_state,
            paused=self.paused,
        )

    def record_trade(self, timestamp: int, price: int) -> None:
        self._trades.append((timestamp, price))

    def advance(self, timestamp: int, book: OrderBook) -> list[tuple[str, int]]:
        """Move LULD time forward. Returns (order_id, new_price) reprices."""
        if timestamp < self.now:
            timestamp = self.now
        self.now = timestamp
        changes: list[tuple[str, int]] = []
        if not self.enabled:
            return changes

        if self._pause_until is not None and timestamp >= self._pause_until:
            self._pause_until = None
            self._limit_state_started_at = None
            self._limit_state_side = None
            self._refresh_reference_from_window(timestamp)
            changes.extend(self.sync_resting(book))

        if self._limit_state_started_at is not None and self._pause_until is None:
            elapsed = timestamp - self._limit_state_started_at
            if elapsed >= self.settings.limit_state_seconds * 1000:
                self._limit_state_started_at = None
                self._limit_state_side = None
                self._pause_until = timestamp + self.settings.pause_seconds * 1000
                return changes
            if self._limit_state_quotes_gone(book):
                self._end_limit_state(timestamp, book, changes)
                return changes
            return changes

        if self.paused:
            return changes

        self._maybe_ordinary_update(timestamp)
        changes.extend(self.sync_resting(book))
        self._maybe_start_limit_state(timestamp, book)
        return changes

    def after_book_change(self, timestamp: int, book: OrderBook) -> list[tuple[str, int]]:
        """Re-evaluate limit state after a submit, cancel, or quantity decrease."""
        self.now = max(self.now, timestamp)
        changes: list[tuple[str, int]] = []
        if not self.enabled or self.paused:
            return changes
        if self._limit_state_started_at is not None:
            if self._limit_state_quotes_gone(book):
                self._end_limit_state(timestamp, book, changes)
            return changes
        self._maybe_ordinary_update(timestamp)
        changes.extend(self.sync_resting(book))
        self._maybe_start_limit_state(timestamp, book)
        return changes

    def sync_resting(self, book: OrderBook) -> list[tuple[str, int]]:
        """Reprice through-band resting limits, or restore the original limit.

        A resting far-side price stays where it is when a later band move no
        longer includes it. Arrival sequence is unchanged.
        """
        changes: list[tuple[str, int]] = []
        if not self.enabled:
            return changes
        for side_orders in (book.resting_orders(side) for side in _both_sides()):
            for order in list(side_orders):
                target = self._working_price(order)
                if target != order.price:
                    book.reprice(order.order_id, target)
                    changes.append((str(order.order_id), target))
        return changes

    def reprice_incoming_limit(self, side_is_buy: bool, price: int) -> int:
        """Clamp an incoming limit to the current band on both sides."""
        if not self.enabled or self.paused:
            return price
        if price > self.upper_band:
            return self.upper_band
        if price < self.lower_band:
            return self.lower_band
        return price

    def next_deadline(self) -> int | None:
        """Next simulated time when LULD state may change without an order."""
        if not self.enabled:
            return None
        deadlines: list[int] = []
        if self._pause_until is not None:
            deadlines.append(self._pause_until)
        elif self._limit_state_started_at is not None:
            deadlines.append(
                self._limit_state_started_at + self.settings.limit_state_seconds * 1000
            )
        else:
            ordinary_at = self._reference_set_at + ORDINARY_MIN_DURATION_MS
            if ordinary_at > self.now:
                deadlines.append(ordinary_at)
            window_ms = self.settings.reference_window_minutes * 60_000
            for trade_ts, _price in self._trades:
                expires = trade_ts + window_ms + 1
                if expires > self.now:
                    deadlines.append(expires)
        future = [stamp for stamp in deadlines if stamp > self.now]
        return min(future) if future else None

    def _working_price(self, order: object) -> int:
        from market.models import Order, Side

        assert isinstance(order, Order)
        original = order.limit_price if order.limit_price is not None else order.price
        if self.lower_band <= original <= self.upper_band:
            return original
        if order.side is Side.BUY and order.price > self.upper_band:
            return self.upper_band
        if order.side is Side.SELL and order.price < self.lower_band:
            return self.lower_band
        return order.price

    def _maybe_start_limit_state(self, timestamp: int, book: OrderBook) -> None:
        if self._limit_state_started_at is not None or self.paused:
            return
        best_bid = book.best_bid()
        best_ask = book.best_ask()
        if best_bid is not None and best_bid == self.upper_band:
            self._limit_state_started_at = timestamp
            self._limit_state_side = "upper"
            return
        if best_ask is not None and best_ask == self.lower_band:
            self._limit_state_started_at = timestamp
            self._limit_state_side = "lower"

    def _limit_state_quotes_gone(self, book: OrderBook) -> bool:
        if self._limit_state_side == "upper":
            return book.best_bid() != self.upper_band
        if self._limit_state_side == "lower":
            return book.best_ask() != self.lower_band
        return True

    def _end_limit_state(
        self,
        timestamp: int,
        book: OrderBook,
        changes: list[tuple[str, int]],
    ) -> None:
        self._limit_state_started_at = None
        self._limit_state_side = None
        self._refresh_reference_from_window(timestamp)
        changes.extend(self.sync_resting(book))
        self._maybe_start_limit_state(timestamp, book)

    def _refresh_reference_from_window(self, timestamp: int) -> None:
        average = self._window_average(timestamp)
        if average is None:
            # No trade in the prior window: the reference stays constant.
            self._reference_set_at = timestamp
            return
        self.reference_price = average
        self.lower_band, self.upper_band = compute_bands(
            self.reference_price, self.settings.band_percent, self.tick_size
        )
        self._reference_set_at = timestamp

    def _maybe_ordinary_update(self, timestamp: int) -> None:
        if timestamp - self._reference_set_at < ORDINARY_MIN_DURATION_MS:
            return
        average = self._window_average(timestamp)
        if average is None:
            return
        if self.reference_price <= 0:
            return
        move = abs(average - self.reference_price) / self.reference_price
        if move < ORDINARY_MOVE_FRACTION:
            return
        self.reference_price = average
        self.lower_band, self.upper_band = compute_bands(
            self.reference_price, self.settings.band_percent, self.tick_size
        )
        self._reference_set_at = timestamp

    def _window_average(self, timestamp: int) -> float | None:
        window_ms = self.settings.reference_window_minutes * 60_000
        prices = [
            price
            for trade_ts, price in self._trades
            if timestamp - window_ms <= trade_ts <= timestamp
        ]
        if not prices:
            return None
        return sum(prices) / len(prices)


def compute_bands(
    reference: float, band_percent: int | float, tick_size: int
) -> tuple[int, int]:
    fraction = float(band_percent) / 100.0
    lower = math.floor(reference * (1.0 - fraction) / tick_size) * tick_size
    upper = math.floor(reference * (1.0 + fraction) / tick_size) * tick_size
    return int(lower), int(upper)


def _both_sides():
    from market.models import Side

    return (Side.BUY, Side.SELL)
