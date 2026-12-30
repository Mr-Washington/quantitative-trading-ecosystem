"""Named scenario writes a profile, shows book and accounts, replays, and explains."""

from __future__ import annotations

from pathlib import Path

from market.experiments_loader import load_run_scenario


def test_named_scenario_profiles_replays_and_explains(tmp_path: Path) -> None:
    run_scenario = load_run_scenario()
    output = tmp_path / "baseline"
    code = run_scenario.main(
        ["baseline", "--session-ms", "400", "--output-dir", str(output)]
    )
    assert code == 0
    profile = output / "baseline_profile.txt"
    explanation = output / "baseline_explanation.txt"
    summary = output / "baseline_summary.txt"
    assert profile.is_file()
    assert "function calls" in profile.read_text(encoding="utf-8")
    text = explanation.read_text(encoding="utf-8")
    assert "Replay of the same config and seed matched" in text
    assert "profile of the local run was written" in text
    summary_text = summary.read_text(encoding="utf-8")
    assert "book:" in summary_text
    assert "accounts:" in summary_text
    assert "replay_matched=True" in summary_text
    assert "invariants_ok=True" in summary_text
    assert "Invariant checker reported no violation" in text
