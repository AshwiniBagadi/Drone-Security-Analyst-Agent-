from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ["scenario_a_normal", "scenario_b_security", "scenario_c_edge_cases"]


@pytest.fixture(scope="session")
def data_dir() -> Path:
    return ROOT / "data"
