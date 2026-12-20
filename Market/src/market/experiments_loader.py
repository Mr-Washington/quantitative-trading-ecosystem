"""Load experiments/run_scenario.py for tests without packaging experiments."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType


def load_run_scenario() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "experiments" / "run_scenario.py"
    spec = importlib.util.spec_from_file_location("run_scenario", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
