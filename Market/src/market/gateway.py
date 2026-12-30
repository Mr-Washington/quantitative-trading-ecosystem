"""Order validation and the exchange entry path.

Invalid orders are rejected before the book changes. Valid orders match, then
accounts update, then events publish (OrderAccepted, then TradeExecuted).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from market.accounts import AccountError, AccountLedger
from market.config import ExchangeSettings, LuldSettings, load_exchange_settings
from market.luld import LuldController
from market.matching_engine import MatchResult, MatchingEngine
from market.models import (
    EventId,
    EventType,
    MarketEvent,
    Order,
    OrderId,
    OrderStatus,
    OrderType,
    ParticipantId,
    Side,
    Trade,
)
from market.order_book import OrderBook, OrderNotFoundError


class GatewayError(Exception):
    """Gateway configuration or internal failure."""


class ExchangeEventLog(Protocol):
    """Sequence source shared with the simulation controller.

    The controller owns the counter. Gateway results append through this hook.
    """

    def record_exchange(
        self,
        event_type: EventType,
        simulated_timestamp: int,
        payload: dict[str, Any],
    ) -> MarketEvent: ...


@dataclass(frozen=True)
class OrderRequest:
    """Participant intent before the gateway assigns an order ID."""

    participant_id: ParticipantId
    side: Side
    order_type: OrderType
    quantity: int
    simulated_timestamp: int
    price: int = 0


@dataclass(frozen=True)
class SubmitResult:
    accepted: bool
    order: Order | None
    reason: str | None
    match: MatchResult | None
    events: list[MarketEvent]
    book_changes: tuple[tuple[str, str, int], ...] = ()


@dataclass(frozen=True)
class CancelResult:
    accepted: bool
    order: Order | None
    reason: str | None
    events: list[MarketEvent]
    book_changes: tuple[tuple[str, str, int], ...] = ()


@dataclass(frozen=True)
class ReduceResult:
    accepted: bool
    order: Order | None
    reason: str | None
    events: list[MarketEvent]
    book_changes: tuple[tuple[str, str, int], ...] = ()


@dataclass(frozen=True)
class ModifyResult:
    """Quantity change at the gateway.

    A decrease keeps the same order and FIFO position. An increase cancels
    that order and submits a replacement, which receives a new arrival sequence.
    """

    accepted: bool
    order: Order | None
    cancelled_order_id: OrderId | None
    reason: str | None
    events: list[MarketEvent]
    book_changes: tuple[tuple[str, str, int], ...] = ()


class Gateway:
    """Validate, assign IDs, match, update accounts, and emit events.

    Symbol and tick size come from Config/instrument.yaml via ``from_config``
    or must be passed explicitly (no hardcoded instrument defaults).
    """

    def __init__(
        self,
        book: OrderBook,
        engine: MatchingEngine,
        ledger: AccountLedger,
        *,
        tick_size: int,
        symbol: str,
        event_log: ExchangeEventLog | None = None,
        luld: LuldSettings | None = None,
        first_reference_price: int | None = None,
    ) -> None:
        if tick_size <= 0:
            raise GatewayError("tick size must be positive")
        if not symbol:
            raise GatewayError("symbol is required")

        self.book = book
        self.engine = engine
        self.ledger = ledger
        self.tick_size = tick_size
        self.symbol = symbol
        self._event_log = event_log
        loaded_luld = (
            luld if luld is not None else load_exchange_settings().instrument.luld
        )
        self.luld = LuldController(
            loaded_luld,
            tick_size=tick_size,
            first_reference_price=first_reference_price,
        )
        self._next_sequence = 1
        self._next_event_sequence = 1
        self._orders: dict[OrderId, Order] = {}
        self.events: list[MarketEvent] = []

    @classmethod
    def from_config(
        cls,
        book: OrderBook,
        engine: MatchingEngine,
        ledger: AccountLedger,
        *,
        settings: ExchangeSettings | None = None,
        config_dir: Path | None = None,
    ) -> Gateway:
        """Build a gateway using Config/instrument.yaml values."""
        loaded = settings if settings is not None else load_exchange_settings(config_dir)
        return cls(
            book,
            engine,
            ledger,
            tick_size=loaded.instrument.tick_size,
            symbol=loaded.instrument.symbol,
            luld=loaded.instrument.luld,
        )

    def advance_time(self, simulated_timestamp: int) -> tuple[tuple[str, str, int], ...]:
        """Advance LULD clocks. Used by the simulation controller."""
        changes = self.luld.advance(simulated_timestamp, self.book)
        return tuple(("reprice", order_id, price) for order_id, price in changes)

    def submit(self, request: OrderRequest) -> SubmitResult:
        self.advance_time(request.simulated_timestamp)
        self.ledger.ensure_account(request.participant_id)
        rejection = self._validate_submit(request)
        if rejection is not None:
            order = self._rejected_order(request)
            events = [self._emit_rejected(order, rejection, request.simulated_timestamp)]
            return SubmitResult(
                accepted=False,
                order=order,
                reason=rejection,
                match=None,
                events=events,
            )

        order = self._accepted_order_shell(request)
        if self.luld.paused:
            order.status = OrderStatus.CANCELLED
            self._orders[order.order_id] = order
            events = [self._emit_accepted(order, request.simulated_timestamp)]
            return SubmitResult(
                accepted=True,
                order=order,
                reason=None,
                match=None,
                events=events,
            )

        if order.order_type is OrderType.LIMIT:
            working = self.luld.reprice_incoming_limit(
                order.side is Side.BUY, order.limit_price or order.price
            )
            order.price = working

        max_buy_notional = None
        if (
            request.side is Side.BUY
            and request.order_type is OrderType.MARKET
        ):
            max_buy_notional = self.ledger.available_buying_power(
                request.participant_id
            )
        bands = self.luld.view() if self.luld.enabled else None
        match = self.engine.match(
            self.book,
            order,
            simulated_timestamp=request.simulated_timestamp,
            max_buy_notional=max_buy_notional,
            lower_band=None if bands is None else bands.lower_band,
            upper_band=None if bands is None else bands.upper_band,
        )
        self._apply_match_to_accounts(match)
        self._set_post_match_status(order, match)
        self._orders[order.order_id] = order
        for trade in match.trades:
            self.luld.record_trade(request.simulated_timestamp, trade.execution_price)
        book_changes = self.luld.after_book_change(
            request.simulated_timestamp, self.book
        )

        events = [
            self._emit_accepted(order, request.simulated_timestamp),
            *[
                self._emit_trade(trade, request.simulated_timestamp)
                for trade in match.trades
            ],
        ]
        return SubmitResult(
            accepted=True,
            order=order,
            reason=None,
            match=match,
            events=events,
            book_changes=tuple(
                ("reprice", order_id, price) for order_id, price in book_changes
            ),
        )

    def cancel(
        self,
        participant_id: ParticipantId,
        order_id: OrderId,
        *,
        simulated_timestamp: int = 0,
    ) -> CancelResult:
        self.advance_time(simulated_timestamp)
        resting = self.book.get(order_id)
        if resting is None:
            reason = "order is unknown or already dead"
            events = [
                self._emit_cancel_rejected(
                    participant_id, order_id, reason, simulated_timestamp
                )
            ]
            return CancelResult(accepted=False, order=None, reason=reason, events=events)

        if resting.participant_id != participant_id:
            reason = "order is unknown or already dead"
            events = [
                self._emit_cancel_rejected(
                    participant_id, order_id, reason, simulated_timestamp
                )
            ]
            return CancelResult(accepted=False, order=None, reason=reason, events=events)

        try:
            cancelled = self.book.cancel(order_id)
        except OrderNotFoundError:
            reason = "order is unknown or already dead"
            events = [
                self._emit_cancel_rejected(
                    participant_id, order_id, reason, simulated_timestamp
                )
            ]
            return CancelResult(accepted=False, order=None, reason=reason, events=events)

        self.ledger.release_open_order(order_id)
        cancelled.status = OrderStatus.CANCELLED
        self._orders[order_id] = cancelled
        events = [self._emit_cancel_order(cancelled, simulated_timestamp)]
        book_changes = self.luld.after_book_change(simulated_timestamp, self.book)
        return CancelResult(
            accepted=True,
            order=cancelled,
            reason=None,
            events=events,
            book_changes=tuple(
                ("reprice", order_id, price) for order_id, price in book_changes
            ),
        )

    def modify_quantity(
        self,
        participant_id: ParticipantId,
        order_id: OrderId,
        new_remaining: int,
        *,
        simulated_timestamp: int = 0,
    ) -> ModifyResult:
        """Change remaining quantity.

        A strictly smaller remaining quantity keeps FIFO. A strictly larger
        remaining quantity cancels the existing order and submits a new one
        with a new arrival sequence, so the replacement loses time priority.
        """
        self.advance_time(simulated_timestamp)
        resting = self.book.get(order_id)
        if resting is None or resting.participant_id != participant_id:
            reason = "order is unknown or already dead"
            events = [
                self._emit_cancel_rejected(
                    participant_id, order_id, reason, simulated_timestamp
                )
            ]
            return ModifyResult(
                accepted=False,
                order=None,
                cancelled_order_id=None,
                reason=reason,
                events=events,
            )
        if new_remaining < 0:
            reason = "remaining quantity cannot be negative"
            events = [
                self._emit_cancel_rejected(
                    participant_id, order_id, reason, simulated_timestamp
                )
            ]
            return ModifyResult(
                accepted=False,
                order=resting,
                cancelled_order_id=None,
                reason=reason,
                events=events,
            )
        if new_remaining == resting.remaining_quantity:
            reason = "quantity modification requires a different remaining quantity"
            events = [
                self._emit_cancel_rejected(
                    participant_id, order_id, reason, simulated_timestamp
                )
            ]
            return ModifyResult(
                accepted=False,
                order=resting,
                cancelled_order_id=None,
                reason=reason,
                events=events,
            )
        if new_remaining < resting.remaining_quantity:
            reduced = self.reduce_quantity(
                participant_id,
                order_id,
                new_remaining,
                simulated_timestamp=simulated_timestamp,
            )
            return ModifyResult(
                accepted=reduced.accepted,
                order=reduced.order,
                cancelled_order_id=None,
                reason=reduced.reason,
                events=reduced.events,
                book_changes=reduced.book_changes,
            )
        return self._increase_quantity_cancel_and_new(
            participant_id,
            resting,
            new_remaining,
            simulated_timestamp=simulated_timestamp,
        )

    def reduce_quantity(
        self,
        participant_id: ParticipantId,
        order_id: OrderId,
        new_remaining: int,
        *,
        simulated_timestamp: int = 0,
    ) -> ReduceResult:
        """Decrease remaining quantity. Keeps FIFO. An increase is cancel-and-new via modify_quantity."""
        self.advance_time(simulated_timestamp)
        resting = self.book.get(order_id)
        if resting is None or resting.participant_id != participant_id:
            reason = "order is unknown or already dead"
            events = [
                self._emit_cancel_rejected(
                    participant_id, order_id, reason, simulated_timestamp
                )
            ]
            return ReduceResult(
                accepted=False, order=None, reason=reason, events=events
            )
        if new_remaining > resting.remaining_quantity:
            modified = self.modify_quantity(
                participant_id,
                order_id,
                new_remaining,
                simulated_timestamp=simulated_timestamp,
            )
            return ReduceResult(
                accepted=modified.accepted,
                order=modified.order,
                reason=modified.reason,
                events=modified.events,
                book_changes=modified.book_changes,
            )
        if new_remaining < 0 or new_remaining >= resting.remaining_quantity:
            reason = "quantity decrease requires a strictly smaller remaining quantity"
            events = [
                self._emit_cancel_rejected(
                    participant_id, order_id, reason, simulated_timestamp
                )
            ]
            return ReduceResult(
                accepted=False, order=resting, reason=reason, events=events
            )

        self.ledger.reduce_open_order_quantity(order_id, new_remaining)
        reduced = self.book.reduce_quantity(order_id, new_remaining)
        if new_remaining == 0:
            reduced.status = OrderStatus.CANCELLED
            self._orders[order_id] = reduced
            events = [self._emit_cancel_order(reduced, simulated_timestamp)]
        else:
            self._orders[order_id] = reduced
            events = [self._emit_cancel_order(reduced, simulated_timestamp)]
        book_changes = self.luld.after_book_change(simulated_timestamp, self.book)
        return ReduceResult(
            accepted=True,
            order=reduced,
            reason=None,
            events=events,
            book_changes=tuple(
                ("reprice", oid, price) for oid, price in book_changes
            ),
        )

    def _increase_quantity_cancel_and_new(
        self,
        participant_id: ParticipantId,
        resting: Order,
        new_remaining: int,
        *,
        simulated_timestamp: int,
    ) -> ModifyResult:
        """Cancel the resting order and submit a replacement at the new quantity."""
        order_id = resting.order_id
        side = resting.side
        order_type = resting.order_type
        price = (
            resting.limit_price if resting.limit_price is not None else resting.price
        )
        cancelled = self.cancel(
            participant_id, order_id, simulated_timestamp=simulated_timestamp
        )
        if not cancelled.accepted:
            return ModifyResult(
                accepted=False,
                order=cancelled.order,
                cancelled_order_id=None,
                reason=cancelled.reason,
                events=cancelled.events,
                book_changes=cancelled.book_changes,
            )

        submitted = self.submit(
            OrderRequest(
                participant_id=participant_id,
                side=side,
                order_type=order_type,
                quantity=new_remaining,
                simulated_timestamp=simulated_timestamp,
                price=price,
            )
        )
        events = [*cancelled.events, *submitted.events]
        book_changes = (*cancelled.book_changes, *submitted.book_changes)
        return ModifyResult(
            accepted=submitted.accepted,
            order=submitted.order,
            cancelled_order_id=order_id,
            reason=submitted.reason,
            events=events,
            book_changes=book_changes,
        )

    def _validate_submit(self, request: OrderRequest) -> str | None:
        if request.side not in (Side.BUY, Side.SELL):
            return f"unsupported side: {request.side}"
        if request.order_type not in (OrderType.LIMIT, OrderType.MARKET):
            return f"unsupported order type: {request.order_type}"
        if request.quantity <= 0:
            return "quantity must be positive"
        if request.order_type is OrderType.LIMIT:
            if request.price <= 0:
                return "price must be positive"
            if request.price % self.tick_size != 0:
                return "price is off-tick"

        if request.side is Side.BUY:
            if request.order_type is OrderType.MARKET and self.book.best_ask() is None:
                return "market buy rejected: ask book is empty"
            reserve_price = request.price
            if (
                request.order_type is OrderType.LIMIT
                and self.luld.enabled
                and not self.luld.paused
            ):
                working = self.luld.reprice_incoming_limit(True, request.price)
                reserve_price = max(request.price, working)
            try:
                reserve = self.ledger.required_buy_reserve(
                    order_type=request.order_type,
                    price=reserve_price,
                    quantity=request.quantity,
                    best_ask=self.book.best_ask(),
                )
            except AccountError as exc:
                return str(exc)
            if not self.ledger.can_afford_buy(request.participant_id, reserve):
                return "insufficient available buying power"
        else:
            if request.order_type is OrderType.MARKET and self.book.best_bid() is None:
                return "market sell rejected: bid book is empty"
            reserve_shares = self.ledger.required_sell_reserve(request.quantity)
            if not self.ledger.can_afford_sell(request.participant_id, reserve_shares):
                return "insufficient available shares"
        return None

    def _apply_match_to_accounts(self, match: MatchResult) -> None:
        for cancelled_id in match.self_trade_cancels:
            self.ledger.release_open_order(cancelled_id)
            cancelled = self._orders.get(cancelled_id)
            if cancelled is not None:
                cancelled.status = OrderStatus.CANCELLED

        incoming = match.incoming
        for trade in match.trades:
            resting = self._orders.get(trade.resting_order_id)
            if resting is None:
                raise GatewayError(
                    f"missing resting order {trade.resting_order_id} for trade"
                )

            if incoming.side is Side.BUY:
                buyer_id = incoming.participant_id
                seller_id = resting.participant_id
            else:
                buyer_id = resting.participant_id
                seller_id = incoming.participant_id

            self.ledger.ensure_account(buyer_id)
            self.ledger.ensure_account(seller_id)
            self.ledger.apply_trade(trade, buyer_id=buyer_id, seller_id=seller_id)
            self.ledger.reduce_open_order_on_fill(trade.resting_order_id, trade.quantity)

            if resting.remaining_quantity == 0:
                resting.status = OrderStatus.FILLED
            elif resting.executed_quantity > 0:
                resting.status = OrderStatus.PARTIALLY_FILLED

        if match.rested:
            self.ledger.register_open_order(incoming)

    def _set_post_match_status(self, order: Order, match: MatchResult) -> None:
        if order.remaining_quantity == 0:
            order.status = OrderStatus.FILLED
        elif order.executed_quantity > 0:
            order.status = OrderStatus.PARTIALLY_FILLED
            if order.order_type is OrderType.MARKET:
                # Unfilled market residual is cancelled; status stays partially filled.
                pass
        elif match.rested:
            order.status = OrderStatus.OPEN
        else:
            order.status = OrderStatus.CANCELLED

    def _accepted_order_shell(self, request: OrderRequest) -> Order:
        sequence = self._next_sequence
        self._next_sequence += 1
        order_id = OrderId(
            f"{request.participant_id}|{self.symbol}|"
            f"{request.simulated_timestamp}|{sequence}"
        )
        price = request.price if request.order_type is OrderType.LIMIT else 0
        return Order(
            order_id=order_id,
            participant_id=request.participant_id,
            side=request.side,
            order_type=request.order_type,
            price=price,
            original_quantity=request.quantity,
            executed_quantity=0,
            remaining_quantity=request.quantity,
            arrival_sequence=sequence,
            status=OrderStatus.OPEN,
            limit_price=price if request.order_type is OrderType.LIMIT else None,
        )

    def _rejected_order(self, request: OrderRequest) -> Order:
        sequence = self._next_sequence
        self._next_sequence += 1
        order_id = OrderId(
            f"{request.participant_id}|{self.symbol}|"
            f"{request.simulated_timestamp}|{sequence}"
        )
        price = request.price if request.order_type is OrderType.LIMIT else 0
        return Order(
            order_id=order_id,
            participant_id=request.participant_id,
            side=request.side,
            order_type=request.order_type,
            price=price,
            original_quantity=max(request.quantity, 0),
            executed_quantity=0,
            remaining_quantity=max(request.quantity, 0),
            arrival_sequence=sequence,
            status=OrderStatus.REJECTED,
        )

    def _emit_rejected(
        self, order: Order, reason: str, simulated_timestamp: int
    ) -> MarketEvent:
        return self._record_event(
            EventType.ORDER_REJECTED,
            simulated_timestamp,
            {
                "order_id": order.order_id,
                "participant_id": order.participant_id,
                "reason": reason,
            },
        )

    def _emit_accepted(self, order: Order, simulated_timestamp: int) -> MarketEvent:
        return self._record_event(
            EventType.ORDER_ACCEPTED,
            simulated_timestamp,
            {
                "order_id": order.order_id,
                "participant_id": order.participant_id,
                "remaining_quantity": order.remaining_quantity,
                "executed_quantity": order.executed_quantity,
                "status": order.status.value,
            },
        )

    def _emit_trade(self, trade: Trade, simulated_timestamp: int) -> MarketEvent:
        return self._record_event(
            EventType.TRADE_EXECUTED,
            simulated_timestamp,
            {
                "trade_id": trade.trade_id,
                "resting_order_id": trade.resting_order_id,
                "incoming_order_id": trade.incoming_order_id,
                "execution_price": trade.execution_price,
                "quantity": trade.quantity,
            },
        )

    def _emit_cancel_rejected(
        self,
        participant_id: ParticipantId,
        order_id: OrderId,
        reason: str,
        simulated_timestamp: int,
    ) -> MarketEvent:
        return self._record_event(
            EventType.ORDER_REJECTED,
            simulated_timestamp,
            {
                "order_id": order_id,
                "participant_id": participant_id,
                "reason": reason,
                "cancel": True,
            },
        )

    def _emit_cancel_order(
        self, order: Order, simulated_timestamp: int
    ) -> MarketEvent:
        return self._record_event(
            EventType.CANCEL_ORDER,
            simulated_timestamp,
            {
                "order_id": order.order_id,
                "participant_id": order.participant_id,
                "remaining_quantity": order.remaining_quantity,
                "status": order.status.value,
            },
        )

    def _record_event(
        self,
        event_type: EventType,
        simulated_timestamp: int,
        payload: dict,
    ) -> MarketEvent:
        if self._event_log is not None:
            event = self._event_log.record_exchange(
                event_type, simulated_timestamp, payload
            )
        else:
            sequence = self._next_event_sequence
            self._next_event_sequence += 1
            event = MarketEvent(
                event_id=EventId(f"{simulated_timestamp}|{sequence}"),
                event_type=event_type,
                simulated_timestamp=simulated_timestamp,
                sequence=sequence,
                payload=payload,
            )
        self.events.append(event)
        return event
