"""Same configuration, seed, and initial conditions reproduce history and final state."""

from __future__ import annotations

import inspect
import random

import pytest

from market.config import (
    DEFAULT_SESSION_LENGTH_MS,
    DEFAULT_SNAPSHOT_CLOCK_CYCLES_RELEASE,
    ConfigError,
    ScenarioConfig,
    default_participant_settings,
    default_scenario_dir,
    load_scenario,
)
from market.gateway import OrderRequest
from market.models import EventType, OrderId, OrderType, ParticipantId, Side
from market.runner import RunResult, RunnerError, SimulationRunner, WakeContext
from market.scheduler import HistoryEvent, HistoryWake, SchedulerError


def _runner(seed: int, session: int = 20) -> SimulationRunner:
    return SimulationRunner(
        ScenarioConfig(
            random_seed=seed,
            starting_price=100,
            session_length_ms=session,
        )
    )


def _limit(
    participant_id: ParticipantId,
    side: Side,
    *,
    quantity: int,
    price: int,
    simulated_timestamp: int,
) -> OrderRequest:
    return OrderRequest(
        participant_id=participant_id,
        side=side,
        order_type=OrderType.LIMIT,
        quantity=quantity,
        price=price,
        simulated_timestamp=simulated_timestamp,
    )


class _Trader:
    """Sells if the ask is empty, otherwise lifts it. Wakes again at t=1."""

    def __init__(self, name: str) -> None:
        self.participant_id = ParticipantId(name)
        self.seen: list[int | None] = []
        self.draws: list[int] = []

    def on_wake(self, context: WakeContext) -> None:
        self.seen.append(context.best_ask)
        self.draws.append(context.rng.randrange(1_000_000_000))
        if context.simulated_timestamp != 0:
            return
        context.schedule_wake(1)
        if context.best_ask is None:
            context.submit(
                side=Side.SELL,
                order_type=OrderType.LIMIT,
                quantity=4,
                price=100,
            )
            return
        context.submit(
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=4,
            price=context.best_ask,
        )


def _run_traders(
    seed: int, *, reverse: bool = False
) -> tuple[RunResult, _Trader, _Trader, SimulationRunner]:
    runner = _runner(seed, session=10)
    alpha = _Trader("Alpha1")
    beta = _Trader("Beta1")
    for trader in (beta, alpha) if reverse else (alpha, beta):
        runner.register(trader, position=4)
        runner.schedule_wake(trader.participant_id, 0)
    return runner.run(), alpha, beta, runner


def _expected_draws(seed: int, participant_id: str, count: int) -> list[int]:
    rng = random.Random(f"{seed}|{participant_id}")
    return [rng.randrange(1_000_000_000) for _ in range(count)]


def _expected_cohorts(seed: int, ids: list[str], cohorts: int) -> list[list[str]]:
    rng = random.Random(seed)
    ordered: list[list[str]] = []
    for _ in range(cohorts):
        cohort = sorted(ids)
        rng.shuffle(cohort)
        ordered.append(cohort)
    return ordered


def test_scenario_files_load_seed_price_and_session() -> None:
    baseline = load_scenario(default_scenario_dir() / "baseline.yaml")
    low = load_scenario(default_scenario_dir() / "low_liquidity.yaml")

    assert baseline.random_seed == 123
    assert baseline.starting_price == 100
    assert baseline.session_length_ms == 600_000
    assert baseline.snapshot_clock_cycles_release == DEFAULT_SNAPSHOT_CLOCK_CYCLES_RELEASE
    assert baseline.participant_settings is not None
    assert baseline.participant_settings.diagnostic_mode == "baseline"
    assert baseline.participant_settings.noise.order_quantity_max == 20
    assert low.random_seed == 456
    assert low.starting_price == 100
    assert low.session_length_ms == 600_000
    assert low.snapshot_clock_cycles_release == 10
    assert low.participant_settings is not None
    assert low.participant_settings.buyer.wake_interval_ms == 500


def test_omitted_session_length_defaults_to_ten_minutes(tmp_path) -> None:
    path = tmp_path / "no_session.yaml"
    path.write_text("random_seed: 1\nstarting_price: 50\n", encoding="utf-8")

    loaded = load_scenario(path)

    assert loaded.session_length_ms == DEFAULT_SESSION_LENGTH_MS
    assert DEFAULT_SESSION_LENGTH_MS == 600_000
    assert loaded.snapshot_clock_cycles_release == DEFAULT_SNAPSHOT_CLOCK_CYCLES_RELEASE
    assert loaded.participant_settings == default_participant_settings()


def test_scenario_rejects_bad_values(tmp_path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(
        "random_seed: 1\nstarting_price: 0\nsession_length_ms: 10\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="starting_price"):
        load_scenario(path)

    path.write_text(
        "random_seed: 1\nstarting_price: 10\nsession_length_ms: 0\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="session_length_ms"):
        load_scenario(path)

    path.write_text(
        "random_seed: 1\nstarting_price: 10\nsnapshot_clock_cycles_release: 0\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="snapshot_clock_cycles_release"):
        load_scenario(path)

    path.write_text("starting_price: 10\nsession_length_ms: 10\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="random_seed"):
        load_scenario(path)


def test_replay_matches_history_and_final_state() -> None:
    first, alpha, beta, runner = _run_traders(7)
    second, alpha_again, beta_again, runner_again = _run_traders(7)

    assert first == second
    assert first.simulated_time == 10
    assert runner.ledger.positions_and_cash_reconcile()
    assert runner_again.ledger.positions_and_cash_reconcile()
    assert alpha.draws == alpha_again.draws == _expected_draws(7, "Alpha1", 2)
    assert beta.draws == beta_again.draws == _expected_draws(7, "Beta1", 2)

    sequences = [row.sequence for row in first.history]
    assert sequences == list(range(1, len(sequences) + 1))
    for row in first.history:
        assert row.simulated_timestamp < 10
        if isinstance(row, HistoryEvent):
            assert row.event_id == f"{row.simulated_timestamp}|{row.sequence}"

    wakes = [row for row in first.history if isinstance(row, HistoryWake)]
    cohort_0, cohort_1 = _expected_cohorts(7, ["Alpha1", "Beta1"], 2)
    assert [wake.participant_id for wake in wakes if wake.simulated_timestamp == 0] == cohort_0
    assert [wake.participant_id for wake in wakes if wake.simulated_timestamp == 1] == cohort_1

    seen = {"Alpha1": alpha, "Beta1": beta}
    assert seen[wakes[0].participant_id].seen[0] is None
    assert seen[wakes[1].participant_id].seen[0] == 100
    wake_at = [index for index, row in enumerate(first.history) if isinstance(row, HistoryWake)]
    between = first.history[wake_at[0] + 1 : wake_at[1]]
    assert any(
        isinstance(row, HistoryEvent) and row.event_type is EventType.ORDER_ACCEPTED
        for row in between
    )

    assert first.final_state.best_bid is None
    assert first.final_state.best_ask is None
    assert first.final_state.last_trade_price == 100
    assert {account[2] for account in first.final_state.accounts} == {0, 8}
    start_cash = runner.ledger.starting_cash
    assert {account[1] for account in first.final_state.accounts} == {
        start_cash - 400,
        start_cash + 400,
    }
    trades = [
        row
        for row in first.history
        if isinstance(row, HistoryEvent) and row.event_type is EventType.TRADE_EXECUTED
    ]
    assert len(trades) == 1


def test_registration_order_does_not_change_wake_permute() -> None:
    forward, _, _, _ = _run_traders(7)
    backward, _, _, _ = _run_traders(7, reverse=True)

    assert forward.history == backward.history
    assert forward.final_state == backward.final_state


def test_different_seeds_can_change_wake_order_and_history() -> None:
    histories: dict[tuple[str, ...], tuple] = {}
    for seed in range(16):
        result, _, _, _ = _run_traders(seed)
        order = tuple(
            row.participant_id
            for row in result.history
            if isinstance(row, HistoryWake) and row.simulated_timestamp == 0
        )
        histories.setdefault(order, result.history)

    assert len(histories) >= 2
    distinct = list(histories.values())
    assert distinct[0] != distinct[1]


def test_scripted_commands_apply_before_same_timestamp_wakes() -> None:
    class Watch:
        def __init__(self, name: str) -> None:
            self.participant_id = ParticipantId(name)
            self.asks: list[int | None] = []

        def on_wake(self, context: WakeContext) -> None:
            self.asks.append(context.best_ask)

    runner = _runner(1, session=5)
    seller = ParticipantId("Seller1")
    runner.ensure_account(seller, position=10)
    runner.enqueue_submit(
        _limit(seller, Side.SELL, quantity=10, price=100, simulated_timestamp=0)
    )
    left = Watch("Left1")
    right = Watch("Right1")
    runner.register(left)
    runner.register(right)
    runner.schedule_wake(left.participant_id, 0)
    runner.schedule_wake(right.participant_id, 0)

    result = runner.run()

    assert left.asks == [100]
    assert right.asks == [100]
    assert isinstance(result.history[0], HistoryEvent)
    assert result.history[0].event_type is EventType.SUBMIT_ORDER
    assert result.final_state.best_ask == 100
    assert result.final_state.resting[0][4] == "Seller1"


def test_scripted_orders_at_one_timestamp_keep_enqueue_order() -> None:
    runner = _runner(1, session=5)
    first = ParticipantId("A1")
    second = ParticipantId("B1")
    runner.enqueue_submit(
        _limit(first, Side.BUY, quantity=1, price=100, simulated_timestamp=0)
    )
    runner.enqueue_submit(
        _limit(second, Side.BUY, quantity=1, price=100, simulated_timestamp=0)
    )

    result = runner.run()

    assert [row[4] for row in result.final_state.resting] == ["A1", "B1"]
    assert result.final_state.best_bid == 100


def test_same_timestamp_rewake_is_rejected() -> None:
    runner = _runner(1, session=20)

    class Quiet:
        def __init__(self) -> None:
            self.participant_id = ParticipantId("Alpha1")

        def on_wake(self, context: WakeContext) -> None:
            return None

    quiet = Quiet()
    runner.register(quiet)
    runner.schedule_wake(quiet.participant_id, 5)
    with pytest.raises(SchedulerError, match="same-timestamp"):
        runner.scheduler.schedule_wake(quiet.participant_id, 5, now=5)
    with pytest.raises(SchedulerError, match="same-timestamp"):
        runner.scheduler.schedule_wake(quiet.participant_id, 4, now=5)
    with pytest.raises(SchedulerError, match="already has a wake"):
        runner.schedule_wake(quiet.participant_id, 5)
    with pytest.raises(SchedulerError, match="session"):
        runner.schedule_wake(quiet.participant_id, 20)
    assert runner.scheduler.pending_wakes() == {5: (quiet.participant_id,)}

    class Boom:
        def __init__(self) -> None:
            self.participant_id = ParticipantId("Boom1")

        def on_wake(self, context: WakeContext) -> None:
            context.schedule_wake(context.simulated_timestamp)

    boom_runner = _runner(1, session=20)
    boom = Boom()
    boom_runner.register(boom)
    boom_runner.schedule_wake(boom.participant_id, 0)
    with pytest.raises(SchedulerError, match="same-timestamp"):
        boom_runner.run()


def test_session_stops_at_configured_length() -> None:
    runner = _runner(1, session=10)
    buyer = ParticipantId("Buyer1")
    runner.enqueue_submit(
        _limit(buyer, Side.BUY, quantity=1, price=100, simulated_timestamp=9)
    )
    with pytest.raises(SchedulerError, match="session"):
        runner.enqueue_submit(
            _limit(buyer, Side.BUY, quantity=1, price=100, simulated_timestamp=10)
        )

    result = runner.run()

    assert result.simulated_time == 10
    assert result.final_state.best_bid == 100
    assert all(row.simulated_timestamp < 10 for row in result.history)
    with pytest.raises(RunnerError, match="once"):
        runner.run()


def test_scripted_submit_cancel_and_repeat_cancel() -> None:
    def build() -> SimulationRunner:
        runner = _runner(3, session=20)
        buyer = ParticipantId("Buyer1")
        order_id = OrderId(f"{buyer}|{runner.gateway.symbol}|0|1")
        runner.enqueue_submit(
            _limit(buyer, Side.BUY, quantity=10, price=100, simulated_timestamp=0)
        )
        runner.enqueue_cancel(buyer, order_id, simulated_timestamp=1)
        runner.enqueue_cancel(buyer, order_id, simulated_timestamp=2)
        return runner

    first_runner = build()
    second_runner = build()
    first = first_runner.run()
    second = second_runner.run()

    assert first == second
    assert first.final_state.resting == ()
    assert first.final_state.best_bid is None
    assert first_runner.ledger.positions_and_cash_reconcile()
    types = [
        row.event_type for row in first.history if isinstance(row, HistoryEvent)
    ]
    assert types == [
        EventType.SUBMIT_ORDER,
        EventType.ORDER_ACCEPTED,
        EventType.CANCEL_ORDER,
        EventType.ORDER_REJECTED,
    ]
    accepted = next(
        row
        for row in first.history
        if isinstance(row, HistoryEvent) and row.event_type is EventType.ORDER_ACCEPTED
    )
    assert dict(accepted.payload)["order_id"] == f"{ParticipantId('Buyer1')}|JPM|0|1"
    account = first.final_state.accounts[0]
    assert account[1] == first_runner.ledger.starting_cash
    assert account[3] == 0
    assert account[5] == ()


def test_invalid_scripted_order_does_not_change_the_book() -> None:
    def build() -> SimulationRunner:
        runner = _runner(1, session=5)
        seller = ParticipantId("Seller1")
        runner.enqueue_submit(
            _limit(seller, Side.SELL, quantity=1, price=100, simulated_timestamp=0)
        )
        return runner

    first_runner = build()
    second_runner = build()
    first = first_runner.run()
    second = second_runner.run()

    assert first == second
    assert len(first_runner.book) == 0
    assert first.final_state.resting == ()
    assert first.final_state.best_bid is None
    assert first.final_state.best_ask is None
    rejected = [
        row
        for row in first.history
        if isinstance(row, HistoryEvent) and row.event_type is EventType.ORDER_REJECTED
    ]
    assert len(rejected) == 1
    assert dict(rejected[0].payload)["reason"] == "insufficient available shares"
    assert first_runner.ledger.positions_and_cash_reconcile()


def test_baseline_scenario_ends_at_configured_session() -> None:
    def build() -> SimulationRunner:
        runner = SimulationRunner.from_scenario(default_scenario_dir() / "baseline.yaml")
        runner.enqueue_submit(
            _limit(
                ParticipantId("Buyer1"),
                Side.BUY,
                quantity=1,
                price=100,
                simulated_timestamp=0,
            )
        )
        return runner

    first_runner = build()
    second_runner = build()
    first = first_runner.run()
    second = second_runner.run()

    assert first == second
    assert first.simulated_time == 600_000
    assert first.final_state.best_bid == 100
    assert first_runner.scenario.random_seed == 123
    assert first_runner.ledger.starting_price == 100
    assert first_runner.gateway.symbol == "JPM"
    assert first_runner.ledger.positions_and_cash_reconcile()


def test_controller_does_not_read_wall_clock() -> None:
    import market.runner as runner_mod
    import market.scheduler as scheduler_mod

    source = inspect.getsource(runner_mod) + inspect.getsource(scheduler_mod)
    assert "time.time" not in source
    assert "time.monotonic" not in source
    assert "datetime" not in source
