"""Named-scenario replay gate reconciles replay, feed rebuild, and invariants."""

from __future__ import annotations

from market.config import default_scenario_dir, load_scenario
from market.experiments_loader import load_run_gate
from market.replay_gate import (
    DEFAULT_NAMED_SCENARIOS,
    GATE_SHORT_SESSION_MS,
    ReplayGateError,
    load_gate_scenario,
    parse_scenario_list,
    run_gate,
)


def test_default_named_set() -> None:
    assert DEFAULT_NAMED_SCENARIOS == (
        "baseline",
        "low_liquidity",
        "heavy_submission",
        "occasional_cancels",
        "partial_fill_bursts",
    )
    assert parse_scenario_list(None) == DEFAULT_NAMED_SCENARIOS
    assert GATE_SHORT_SESSION_MS == 1000


def test_gate_accepts_a_different_named_list() -> None:
    names = parse_scenario_list(["baseline,low_liquidity"])
    assert names == ("baseline", "low_liquidity")
    report = run_gate(names, session_ms=400)
    assert [row.name for row in report.scenarios] == ["baseline", "low_liquidity"]
    assert report.ok, report.scenarios


def test_default_gate_at_1000_ms_session() -> None:
    report = run_gate(session_ms=GATE_SHORT_SESSION_MS)
    assert [row.name for row in report.scenarios] == list(DEFAULT_NAMED_SCENARIOS)
    for row in report.scenarios:
        assert row.session_length_ms == 1000
        assert row.yaml_session_length_ms == 600000
        assert row.replay_matched
        assert row.feed_rebuild_matched
        assert row.invariants_ok
    assert report.ok, report.scenarios


def test_yaml_default_session_length_is_unchanged() -> None:
    before = {
        name: load_scenario(default_scenario_dir() / f"{name}.yaml").session_length_ms
        for name in DEFAULT_NAMED_SCENARIOS
    }
    assert set(before.values()) == {600000}
    _path, overridden, yaml_session = load_gate_scenario(
        "baseline", session_ms=GATE_SHORT_SESSION_MS
    )
    assert overridden.session_length_ms == 1000
    assert yaml_session == 600000
    after = {
        name: load_scenario(default_scenario_dir() / f"{name}.yaml").session_length_ms
        for name in DEFAULT_NAMED_SCENARIOS
    }
    assert after == before
    for name in DEFAULT_NAMED_SCENARIOS:
        text = (default_scenario_dir() / f"{name}.yaml").read_text(encoding="utf-8")
        assert "session_length_ms: 600000" in text


def test_unknown_scenario_is_rejected() -> None:
    try:
        load_gate_scenario("not_a_named_scenario")
    except ReplayGateError as exc:
        assert "unknown scenario" in str(exc)
    else:
        raise AssertionError("unknown scenario should fail")


def test_run_gate_command_accepts_named_list(capsys) -> None:
    run_gate_mod = load_run_gate()
    code = run_gate_mod.main(
        ["--scenarios", "baseline,partial_fill_bursts", "--session-ms", "1000"]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert "scenarios=baseline,partial_fill_bursts" in captured.out
    assert "session_override_ms=1000" in captured.out
    assert "replay_matched=True" in captured.out
    assert "feed_rebuild_matched=True" in captured.out
    assert "invariants_ok=True" in captured.out
    assert "gate_ok=True" in captured.out
    assert "yaml_session_length_ms=600000" in captured.out
