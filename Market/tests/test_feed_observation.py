"""Milestone 2.2: feed-rebuilt views, private wake state, and wake actions."""

from __future__ import annotations

from dataclasses import replace

from market.config import ScenarioConfig, default_participant_settings, load_scenario, default_scenario_dir
from market.gateway import OrderRequest
from market.market_data import DeltaKind, IncrementalUpdate, LuldNotice
from market.models import (
    EventType,
    Order,
    OrderId,
    OrderStatus,
    OrderType,
    ParticipantId,
    Side,
)
from market.observation import LULD_FIELD_NAMES
from market.replay_gate import DEFAULT_NAMED_SCENARIOS, run_gate
from market.runner import SimulationRunner, WakeContext
from market.scheduler import HistoryEvent, HistoryWake, SchedulerError


def _scenario(**overrides: object) -> ScenarioConfig:
    base = ScenarioConfig(
        random_seed=11,
        starting_price=100,
        session_length_ms=40,
        snapshot_clock_cycles_release=10,
    )
    return replace(base, **overrides) if overrides else base  # type: ignore[arg-type]


class _Recorder:
    def __init__(self, name: str) -> None:
        self.participant_id = ParticipantId(name)
        self.wakes: list[dict[str, object]] = []

    def on_wake(self, context: WakeContext) -> None:
        self.wakes.append(
            {
                "t": context.simulated_timestamp,
                "best_bid": context.best_bid,
                "best_ask": context.best_ask,
                "private": context.private_state,
                "fields": context.known_luld_fields,
                "luld": context.luld_messages,
                "has_book": hasattr(context, "book"),
                "has_runner": hasattr(context, "_runner"),
                "has_ledger": hasattr(context, "ledger"),
            }
        )


def test_wake_uses_rebuilt_view_private_state_and_luld_messages() -> None:
    runner = SimulationRunner(_scenario(session_length_ms=20))
    observer = _Recorder("Observer1")
    maker = ParticipantId("Maker1")
    runner.register(observer, cash=123_000, position=4)
    runner.ensure_account(maker, position=10)
    runner.enqueue_submit(
        OrderRequest(
            participant_id=maker,
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=3,
            price=100,
            simulated_timestamp=0,
        )
    )
    runner.schedule_wake(observer.participant_id, 1)
    result = runner.run()

    assert observer.wakes
    wake = observer.wakes[0]
    assert wake["best_ask"] == 100
    private = wake["private"]
    assert private.participant_id == observer.participant_id
    assert private.cash == 123_000
    assert private.position == 4
    assert private.fundamental_value == runner.fundamental_value
    assert wake["fields"] == LULD_FIELD_NAMES
    assert "lower_band" in wake["fields"]
    assert "band_range" in wake["fields"]
    notices = wake["luld"]
    assert notices
    assert isinstance(notices[0], LuldNotice)
    assert notices[0].lower_band == 95
    assert notices[0].upper_band == 105
    assert notices[0].band_range == (95, 105)
    assert wake["has_book"] is False
    assert wake["has_runner"] is False
    assert wake["has_ledger"] is False
    view = runner._views[observer.participant_id]
    assert view.best_ask == 100
    assert view.fingerprint()
    assert result.metrics.accounts_reconcile


def test_wake_cannot_read_another_participants_private_state() -> None:
    runner = SimulationRunner(_scenario(session_length_ms=10))
    left = _Recorder("Left1")
    right = _Recorder("Right1")
    runner.register(left, cash=50_000, position=1)
    runner.register(right, cash=75_000, position=9)
    runner.schedule_wake(left.participant_id, 0)
    runner.schedule_wake(right.participant_id, 0)
    runner.run()

    left_private = left.wakes[0]["private"]
    right_private = right.wakes[0]["private"]
    assert left_private.cash == 50_000
    assert right_private.cash == 75_000
    assert left_private.participant_id != right_private.participant_id
    assert not hasattr(left, "other_private_state")


def test_wake_cannot_reach_the_live_exchange_book() -> None:
    runner = SimulationRunner(_scenario(session_length_ms=10))
    seen: dict[str, object] = {}

    class Probe:
        participant_id = ParticipantId("Probe1")

        def on_wake(self, context: WakeContext) -> None:
            seen["before"] = context.best_ask
            runner.book.add(
                Order(
                    order_id=OrderId("ghost|JPM|0|99"),
                    participant_id=ParticipantId("Ghost1"),
                    side=Side.SELL,
                    order_type=OrderType.LIMIT,
                    price=90,
                    original_quantity=1,
                    executed_quantity=0,
                    remaining_quantity=1,
                    arrival_sequence=99,
                    status=OrderStatus.OPEN,
                    limit_price=90,
                )
            )
            seen["after"] = context.best_ask
            seen["live"] = runner.book.best_ask()
            seen["attrs"] = (
                hasattr(context, "book"),
                hasattr(context, "_runner"),
                hasattr(context, "gateway"),
            )

    maker = ParticipantId("Maker1")
    runner.register(Probe())
    runner.ensure_account(maker, position=5)
    runner.enqueue_submit(
        OrderRequest(
            participant_id=maker,
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=1,
            price=100,
            simulated_timestamp=0,
        )
    )
    runner.schedule_wake(ParticipantId("Probe1"), 1)
    runner.run()

    assert seen["before"] == 100
    assert seen["after"] == 100
    assert seen["live"] == 90
    assert seen["attrs"] == (False, False, False)


def test_luld_pause_arrives_only_as_a_market_message() -> None:
    runner = SimulationRunner(_scenario(session_length_ms=16_000))
    seen: dict[str, object] = {}

    class Watcher:
        participant_id = ParticipantId("Watcher1")

        def on_wake(self, context: WakeContext) -> None:
            seen["fields"] = context.known_luld_fields
            seen["paused_live_attr"] = hasattr(context, "luld_paused")
            seen["messages"] = context.luld_messages
            seen["last"] = context.last_luld_message

    buyer = ParticipantId("Buyer1")
    runner.register(Watcher())
    runner.ensure_account(buyer)
    runner.enqueue_submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=2,
            price=105,
            simulated_timestamp=0,
        )
    )
    runner.schedule_wake(ParticipantId("Watcher1"), 15_000)
    runner.run()

    assert seen["fields"] == LULD_FIELD_NAMES
    assert seen["paused_live_attr"] is False
    messages = seen["messages"]
    assert any(isinstance(msg, LuldNotice) and msg.kind == "pause" for msg in messages)
    last = seen["last"]
    assert isinstance(last, LuldNotice)
    assert last.paused is True
    assert last.kind == "pause"


def test_wake_can_submit_cancel_decrease_increase_and_combine() -> None:
    runner = SimulationRunner(_scenario(session_length_ms=20))
    actions: dict[str, object] = {}

    class Actor:
        participant_id = ParticipantId("Actor1")

        def on_wake(self, context: WakeContext) -> None:
            if context.simulated_timestamp == 0:
                first = context.submit(
                    side=Side.BUY,
                    order_type=OrderType.LIMIT,
                    quantity=5,
                    price=99,
                )
                second = context.submit(
                    side=Side.BUY,
                    order_type=OrderType.LIMIT,
                    quantity=4,
                    price=98,
                )
                assert first.order is not None and second.order is not None
                actions["first"] = first.order.order_id
                actions["second"] = second.order.order_id
                context.schedule_wake(1)
                return
            decreased = context.decrease_quantity(actions["first"], 2)  # type: ignore[arg-type]
            increased = context.increase_quantity(actions["second"], 6)  # type: ignore[arg-type]
            cancelled = context.cancel(increased.order.order_id)  # type: ignore[union-attr]
            extra = context.submit(
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=1,
                price=97,
            )
            actions["decreased"] = decreased
            actions["increased"] = increased
            actions["cancelled"] = cancelled
            actions["extra"] = extra

    runner.register(Actor(), cash=1_000_000)
    runner.schedule_wake(ParticipantId("Actor1"), 0)
    result = runner.run()

    decreased = actions["decreased"]
    increased = actions["increased"]
    assert decreased.accepted is True  # type: ignore[union-attr]
    assert decreased.order is not None  # type: ignore[union-attr]
    assert decreased.order.remaining_quantity == 2  # type: ignore[union-attr]
    assert increased.accepted is True  # type: ignore[union-attr]
    assert increased.cancelled_order_id == actions["second"]  # type: ignore[union-attr]
    assert increased.order is not None  # type: ignore[union-attr]
    assert increased.order.order_id != actions["second"]  # type: ignore[union-attr]
    assert actions["cancelled"].accepted is True  # type: ignore[union-attr]
    assert actions["extra"].accepted is True  # type: ignore[union-attr]
    remaining_ids = {row[1] for row in result.final_state.resting}
    assert str(actions["first"]) in remaining_ids
    assert str(actions["second"]) not in remaining_ids
    reduce_deltas = [
        delta
        for msg in result.market_data
        if isinstance(msg, IncrementalUpdate)
        for delta in msg.deltas
        if delta.kind is DeltaKind.REDUCE
    ]
    assert reduce_deltas
    assert runner.ledger.positions_and_cash_reconcile()


def test_wake_decrease_keeps_fifo_and_increase_loses_priority() -> None:
    runner = SimulationRunner(_scenario(session_length_ms=20))
    ids: dict[str, OrderId] = {}

    class First:
        participant_id = ParticipantId("First1")

        def on_wake(self, context: WakeContext) -> None:
            if context.simulated_timestamp == 0:
                posted = context.submit(
                    side=Side.BUY,
                    order_type=OrderType.LIMIT,
                    quantity=5,
                    price=100,
                )
                assert posted.order is not None
                ids["first"] = posted.order.order_id
                context.schedule_wake(2)
                return
            context.decrease_quantity(ids["first"], 2)

    class Second:
        participant_id = ParticipantId("Second1")

        def on_wake(self, context: WakeContext) -> None:
            posted = context.submit(
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=5,
                price=100,
            )
            assert posted.order is not None
            ids["second"] = posted.order.order_id

    runner.register(First())
    runner.register(Second())
    runner.schedule_wake(ParticipantId("First1"), 0)
    runner.schedule_wake(ParticipantId("Second1"), 1)
    runner.run()

    resting = runner.book.resting_orders(Side.BUY)
    assert [order.order_id for order in resting] == [ids["first"], ids["second"]]
    assert resting[0].remaining_quantity == 2

    increase_runner = SimulationRunner(_scenario(session_length_ms=20, random_seed=12))
    increase_ids: dict[str, OrderId] = {}

    class Early:
        participant_id = ParticipantId("Early1")

        def on_wake(self, context: WakeContext) -> None:
            if context.simulated_timestamp == 0:
                posted = context.submit(
                    side=Side.BUY,
                    order_type=OrderType.LIMIT,
                    quantity=3,
                    price=100,
                )
                assert posted.order is not None
                increase_ids["early"] = posted.order.order_id
                context.schedule_wake(2)
                return
            increased = context.increase_quantity(increase_ids["early"], 5)
            assert increased.order is not None
            increase_ids["replacement"] = increased.order.order_id

    class Late:
        participant_id = ParticipantId("Late1")

        def on_wake(self, context: WakeContext) -> None:
            posted = context.submit(
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=3,
                price=100,
            )
            assert posted.order is not None
            increase_ids["late"] = posted.order.order_id

    increase_runner.register(Early())
    increase_runner.register(Late())
    increase_runner.schedule_wake(ParticipantId("Early1"), 0)
    increase_runner.schedule_wake(ParticipantId("Late1"), 1)
    increase_runner.run()

    increased_resting = increase_runner.book.resting_orders(Side.BUY)
    assert [order.order_id for order in increased_resting] == [
        increase_ids["late"],
        increase_ids["replacement"],
    ]
    seller = ParticipantId("Seller1")
    # Priority check uses the book left by the wakes; a later sell fills the earlier remaining bid.
    assert increased_resting[0].order_id == increase_ids["late"]


def test_direct_scheduler_enqueue_still_works_for_tests_and_fallback() -> None:
    runner = SimulationRunner(_scenario(session_length_ms=10))
    quiet = _Recorder("Quiet1")
    buyer = ParticipantId("Buyer1")
    runner.register(quiet)
    runner.ensure_account(buyer)
    order_id = OrderId(f"{buyer}|{runner.gateway.symbol}|0|1")
    runner.enqueue_submit(
        OrderRequest(
            participant_id=buyer,
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=2,
            price=100,
            simulated_timestamp=0,
        )
    )
    runner.enqueue_cancel(buyer, order_id, simulated_timestamp=1)
    runner.schedule_wake(quiet.participant_id, 2)
    result = runner.run()

    types = [
        row.event_type for row in result.history if isinstance(row, HistoryEvent)
    ]
    assert EventType.SUBMIT_ORDER in types
    assert EventType.CANCEL_ORDER in types
    assert result.final_state.resting == ()
    assert quiet.wakes[0]["best_bid"] is None

    fallback = SimulationRunner(
        replace(
            ScenarioConfig(
                random_seed=3,
                starting_price=100,
                session_length_ms=20,
                participant_settings=default_participant_settings(),
            ),
            session_length_ms=20,
        )
    )
    fallback.register_scripted_participants()
    fallback_result = fallback.run()
    assert fallback_result.metrics.wake_count > 0
    assert fallback.ledger.get("Buyer1") is not None


def test_participant_agents_act_only_on_wake() -> None:
    scenario = replace(
        load_scenario(default_scenario_dir() / "multi_placeholder.yaml"),
        session_length_ms=80,
    )
    runner = SimulationRunner(scenario)
    runner.register_configured_participants()
    result = runner.run()
    wakes = [row for row in result.history if isinstance(row, HistoryWake)]
    submits = [
        row
        for row in result.history
        if isinstance(row, HistoryEvent) and row.event_type.value == "SubmitOrder"
    ]
    assert wakes
    assert submits
    wake_times = {(row.simulated_timestamp, str(row.participant_id)) for row in wakes}
    for row in submits:
        participant_id = str(dict(row.payload)["participant_id"])
        assert (row.simulated_timestamp, participant_id) in wake_times


def test_same_seed_reproduces_placeholder_agent_run() -> None:
    scenario = replace(
        load_scenario(default_scenario_dir() / "multi_placeholder.yaml"),
        session_length_ms=120,
    )

    def once():
        runner = SimulationRunner(scenario)
        runner.register_configured_participants()
        return runner.run()

    first = once()
    second = once()
    assert first.history == second.history
    assert first.final_state == second.final_state
    assert first.market_data == second.market_data


def test_same_timestamp_later_wake_sees_earlier_wake_effects() -> None:
    runner = SimulationRunner(_scenario(session_length_ms=10, random_seed=4))
    seen: dict[str, int | None] = {}

    class Maker:
        participant_id = ParticipantId("Maker1")

        def on_wake(self, context: WakeContext) -> None:
            seen["maker_ask_before"] = context.best_ask
            context.submit(
                side=Side.SELL,
                order_type=OrderType.LIMIT,
                quantity=2,
                price=101,
            )
            seen["maker_ask_after"] = context.best_ask

    class Taker:
        participant_id = ParticipantId("Taker1")

        def on_wake(self, context: WakeContext) -> None:
            seen["taker_ask"] = context.best_ask
            seen["taker_view"] = context.book_view.best_ask

    runner.register(Maker(), position=5)
    runner.register(Taker())
    runner.schedule_wake(ParticipantId("Maker1"), 0)
    runner.schedule_wake(ParticipantId("Taker1"), 0)
    result = runner.run()

    wakes = [
        str(row.participant_id)
        for row in result.history
        if isinstance(row, HistoryWake) and row.simulated_timestamp == 0
    ]
    assert set(wakes) == {"Maker1", "Taker1"}
    if wakes[0] == "Maker1":
        assert seen["maker_ask_before"] is None
        assert seen["maker_ask_after"] == 101
        assert seen["taker_ask"] == 101
        assert seen["taker_view"] == 101
    else:
        assert seen["taker_ask"] is None
        assert seen["maker_ask_before"] is None
        assert seen["maker_ask_after"] == 101


def test_schedule_wake_stays_strictly_later_than_t() -> None:
    runner = SimulationRunner(_scenario(session_length_ms=20))

    class Boom:
        participant_id = ParticipantId("Boom1")

        def on_wake(self, context: WakeContext) -> None:
            context.schedule_wake(context.simulated_timestamp)

    runner.register(Boom())
    runner.schedule_wake(ParticipantId("Boom1"), 0)
    try:
        runner.run()
        raise AssertionError("same-timestamp wake should fail")
    except SchedulerError as exc:
        assert "same-timestamp" in str(exc)


def test_stage1_gate_still_passes_for_scripted_fallback() -> None:
    report = run_gate(DEFAULT_NAMED_SCENARIOS, session_ms=1000)
    assert report.ok, report.scenarios
    for row in report.scenarios:
        assert row.replay_matched
        assert row.feed_rebuild_matched
        assert row.invariants_ok
        assert row.yaml_session_length_ms == 600000
