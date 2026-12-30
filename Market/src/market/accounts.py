"""Positions, cash, reserves, and trade-ledger reconciliation.

Fees and position limits are deferred until accounting is correct.
Short sales are not represented.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from market.config import ExchangeSettings, load_exchange_settings
from market.models import Order, OrderId, OrderType, ParticipantId, Side, Trade


class AccountError(Exception):
    """Account or reserve operation failed."""


@dataclass
class OpenOrderReserve:
    """Capacity reserved for one live open order."""

    order_id: OrderId
    side: Side
    order_type: OrderType
    price: int
    remaining_quantity: int
    reserved_buying_power: int
    reserved_shares: int


@dataclass
class Account:
    cash: int
    position: int
    reserved_buying_power: int = 0
    reserved_shares: int = 0
    open_orders: dict[OrderId, OpenOrderReserve] = field(default_factory=dict)
    starting_cash: int = 0
    starting_position: int = 0


@dataclass(frozen=True)
class TradeLedgerEntry:
    """One pre-fee transfer recorded for reconciliation."""

    trade: Trade
    buyer_id: ParticipantId
    seller_id: ParticipantId
    cash_transfer: int
    quantity: int


class AccountLedger:
    """Cash, holdings, open-order reserves, and the trade ledger.

    Project defaults for cash and buying-power ratio come from Config/.
    ``starting_price`` is a scenario mark (not in Config/) and is required.
    """

    def __init__(
        self,
        *,
        starting_cash: int,
        buying_power_ratio: int,
        starting_price: int,
    ) -> None:
        if starting_cash < 0:
            raise AccountError("starting cash cannot be negative")
        if buying_power_ratio <= 0:
            raise AccountError("buying power ratio must be positive")
        if starting_price <= 0:
            raise AccountError("starting price must be positive")

        self.starting_cash = starting_cash
        self.buying_power_ratio = buying_power_ratio
        self.starting_price = starting_price
        self._accounts: dict[ParticipantId, Account] = {}
        self._last_trade_price: int | None = None
        self._trade_ledger: list[TradeLedgerEntry] = []

    @classmethod
    def from_config(
        cls,
        *,
        starting_price: int,
        settings: ExchangeSettings | None = None,
        config_dir: Path | None = None,
    ) -> AccountLedger:
        """Build a ledger using Config/accounts.yaml values."""
        loaded = settings if settings is not None else load_exchange_settings(config_dir)
        return cls(
            starting_cash=loaded.accounts.starting_cash,
            buying_power_ratio=loaded.accounts.buying_power_ratio,
            starting_price=starting_price,
        )

    @property
    def last_trade_price(self) -> int | None:
        return self._last_trade_price

    @property
    def trade_ledger(self) -> list[TradeLedgerEntry]:
        return list(self._trade_ledger)

    def ensure_account(
        self,
        participant_id: ParticipantId,
        *,
        cash: int | None = None,
        position: int = 0,
    ) -> Account:
        existing = self._accounts.get(participant_id)
        if existing is not None:
            return existing
        start_cash = self.starting_cash if cash is None else cash
        if start_cash < 0:
            raise AccountError("cash cannot be negative")
        if position < 0:
            raise AccountError("short sales are not represented")
        account = Account(
            cash=start_cash,
            position=position,
            starting_cash=start_cash,
            starting_position=position,
        )
        self._accounts[participant_id] = account
        return account

    def get(self, participant_id: ParticipantId) -> Account | None:
        return self._accounts.get(participant_id)

    def participant_ids(self) -> list[ParticipantId]:
        return list(self._accounts)

    def mark_price(self) -> int:
        if self._last_trade_price is not None:
            return self._last_trade_price
        return self.starting_price

    def mark_to_market(self, participant_id: ParticipantId) -> int:
        account = self._require(participant_id)
        return account.position * self.mark_price()

    def equity(self, participant_id: ParticipantId) -> int:
        account = self._require(participant_id)
        return (account.cash + self.mark_to_market(participant_id)) * self.buying_power_ratio

    def buying_power(self, participant_id: ParticipantId) -> int:
        return self.equity(participant_id) - self.mark_to_market(participant_id)

    def available_buying_power(self, participant_id: ParticipantId) -> int:
        account = self._require(participant_id)
        return self.buying_power(participant_id) - account.reserved_buying_power

    def available_shares(self, participant_id: ParticipantId) -> int:
        account = self._require(participant_id)
        return account.position - account.reserved_shares

    def required_buy_reserve(
        self,
        *,
        order_type: OrderType,
        price: int,
        quantity: int,
        best_ask: int | None,
    ) -> int:
        if quantity <= 0:
            raise AccountError("quantity must be positive")
        if order_type is OrderType.LIMIT:
            if price <= 0:
                raise AccountError("limit price must be positive")
            return price * quantity
        if best_ask is None:
            raise AccountError("market buy requires a non-empty ask book")
        return best_ask * quantity

    def required_sell_reserve(self, quantity: int) -> int:
        if quantity <= 0:
            raise AccountError("quantity must be positive")
        return quantity

    def can_afford_buy(self, participant_id: ParticipantId, reserve_amount: int) -> bool:
        return self.available_buying_power(participant_id) >= reserve_amount

    def can_afford_sell(self, participant_id: ParticipantId, shares: int) -> bool:
        return self.available_shares(participant_id) >= shares

    def apply_trade(
        self,
        trade: Trade,
        *,
        buyer_id: ParticipantId,
        seller_id: ParticipantId,
    ) -> TradeLedgerEntry:
        if trade.quantity <= 0:
            raise AccountError("trade quantity must be positive")
        if trade.execution_price <= 0:
            raise AccountError("execution price must be positive")

        buyer = self._require(buyer_id)
        seller = self._require(seller_id)
        cash_transfer = trade.execution_price * trade.quantity

        buyer.cash -= cash_transfer
        buyer.position += trade.quantity
        seller.cash += cash_transfer
        seller.position -= trade.quantity
        if seller.position < 0:
            raise AccountError("short sales are not represented")

        self._last_trade_price = trade.execution_price
        entry = TradeLedgerEntry(
            trade=trade,
            buyer_id=buyer_id,
            seller_id=seller_id,
            cash_transfer=cash_transfer,
            quantity=trade.quantity,
        )
        self._trade_ledger.append(entry)
        return entry

    def reduce_open_order_on_fill(self, order_id: OrderId, fill_qty: int) -> None:
        """Release reserve for a fill against a tracked open order."""
        if fill_qty <= 0:
            raise AccountError("fill quantity must be positive")
        for account in self._accounts.values():
            open_order = account.open_orders.get(order_id)
            if open_order is None:
                continue
            if fill_qty > open_order.remaining_quantity:
                raise AccountError("fill exceeds open order remaining quantity")

            if open_order.reserved_buying_power:
                per_share = open_order.price
                release_bp = per_share * fill_qty
                if release_bp > open_order.reserved_buying_power:
                    raise AccountError("buy reserve underflow on fill")
                open_order.reserved_buying_power -= release_bp
                account.reserved_buying_power -= release_bp

            if open_order.reserved_shares:
                if fill_qty > open_order.reserved_shares:
                    raise AccountError("sell reserve underflow on fill")
                open_order.reserved_shares -= fill_qty
                account.reserved_shares -= fill_qty

            open_order.remaining_quantity -= fill_qty
            if open_order.remaining_quantity == 0:
                del account.open_orders[order_id]
            return
        # Incoming fills often hit before the incoming order is opened; ignore.

    def reduce_open_order_quantity(self, order_id: OrderId, new_remaining: int) -> None:
        """Release reserve for a quantity decrease. Zero remaining releases the order."""
        if new_remaining < 0:
            raise AccountError("remaining quantity cannot be negative")
        for account in self._accounts.values():
            open_order = account.open_orders.get(order_id)
            if open_order is None:
                continue
            if new_remaining >= open_order.remaining_quantity:
                raise AccountError("quantity decrease requires a smaller remaining quantity")
            delta = open_order.remaining_quantity - new_remaining
            if open_order.reserved_buying_power:
                release_bp = open_order.price * delta
                if release_bp > open_order.reserved_buying_power:
                    raise AccountError("buy reserve underflow on quantity decrease")
                open_order.reserved_buying_power -= release_bp
                account.reserved_buying_power -= release_bp
            if open_order.reserved_shares:
                if delta > open_order.reserved_shares:
                    raise AccountError("sell reserve underflow on quantity decrease")
                open_order.reserved_shares -= delta
                account.reserved_shares -= delta
            open_order.remaining_quantity = new_remaining
            if new_remaining == 0:
                del account.open_orders[order_id]
            return

    def release_open_order(self, order_id: OrderId) -> bool:
        """Release all reserves for an open order. Returns whether it was tracked."""
        for account in self._accounts.values():
            open_order = account.open_orders.pop(order_id, None)
            if open_order is None:
                continue
            account.reserved_buying_power -= open_order.reserved_buying_power
            account.reserved_shares -= open_order.reserved_shares
            if account.reserved_buying_power < 0 or account.reserved_shares < 0:
                raise AccountError("reserve underflow on release")
            return True
        return False

    def register_open_order(self, order: Order) -> OpenOrderReserve:
        """Reserve capacity for a resting (or still-open) order."""
        if order.remaining_quantity <= 0:
            raise AccountError("cannot register an order with no remaining quantity")
        account = self._require(order.participant_id)
        if order.order_id in account.open_orders:
            raise AccountError(f"order {order.order_id} is already open")

        reserved_bp = 0
        reserved_shares = 0
        if order.side is Side.BUY:
            if order.order_type is OrderType.MARKET:
                raise AccountError("market orders do not rest or keep open reserves")
            reserved_bp = _buy_reserve_price(order) * order.remaining_quantity
            account.reserved_buying_power += reserved_bp
        else:
            reserved_shares = order.remaining_quantity
            available = account.position - account.reserved_shares
            if reserved_shares > available:
                raise AccountError("insufficient available shares to reserve")
            account.reserved_shares += reserved_shares

        open_order = OpenOrderReserve(
            order_id=order.order_id,
            side=order.side,
            order_type=order.order_type,
            price=_buy_reserve_price(order) if order.side is Side.BUY else order.price,
            remaining_quantity=order.remaining_quantity,
            reserved_buying_power=reserved_bp,
            reserved_shares=reserved_shares,
        )
        account.open_orders[order.order_id] = open_order
        return open_order

    def positions_and_cash_reconcile(self) -> bool:
        """True when balances and positions match the trade ledger offsets."""
        net_position = 0
        net_cash_delta = 0
        for account in self._accounts.values():
            net_position += account.position - account.starting_position
            net_cash_delta += account.cash - account.starting_cash

        if net_position != 0 or net_cash_delta != 0:
            return False

        expected_position: dict[ParticipantId, int] = {
            pid: acct.starting_position for pid, acct in self._accounts.items()
        }
        expected_cash: dict[ParticipantId, int] = {
            pid: acct.starting_cash for pid, acct in self._accounts.items()
        }
        for entry in self._trade_ledger:
            expected_position[entry.buyer_id] = (
                expected_position.get(entry.buyer_id, 0) + entry.quantity
            )
            expected_position[entry.seller_id] = (
                expected_position.get(entry.seller_id, 0) - entry.quantity
            )
            expected_cash[entry.buyer_id] = (
                expected_cash.get(entry.buyer_id, 0) - entry.cash_transfer
            )
            expected_cash[entry.seller_id] = (
                expected_cash.get(entry.seller_id, 0) + entry.cash_transfer
            )

        for participant_id, account in self._accounts.items():
            if account.position != expected_position.get(participant_id, 0):
                return False
            if account.cash != expected_cash.get(participant_id, 0):
                return False
        return True

    def _require(self, participant_id: ParticipantId) -> Account:
        account = self._accounts.get(participant_id)
        if account is None:
            raise AccountError(f"unknown participant {participant_id}")
        return account


def _buy_reserve_price(order: Order) -> int:
    """Reserve enough for the original limit and the current working price.

    A through-band reprice must not free buying power. A far-side buy that is
    repriced up to the lower band must reserve the working price it can pay.
    """
    reserved = order.price
    if order.limit_price is not None:
        reserved = max(reserved, order.limit_price)
    return reserved
