"""Load experiments/run_scenario.py for tests without packaging experiments."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType


def load_run_scenario() -> ModuleType:
    return _load_experiment("run_scenario")


def load_run_gate() -> ModuleType:
    return _load_experiment("run_gate")


def _load_experiment(name: str) -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "experiments" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
