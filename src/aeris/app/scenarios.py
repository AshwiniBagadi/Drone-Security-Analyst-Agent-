"""The simulated scenarios the dashboard can replay. The run id is the scenario file name."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Scenario:
    key: str  # short label shown in the selector
    run_id: str
    title: str


SCENARIOS: tuple[Scenario, ...] = (
    Scenario("A", "scenario_a_normal", "Normal monitoring"),
    Scenario("B", "scenario_b_security", "Security incidents"),
    Scenario("C", "scenario_c_edge_cases", "Edge cases and inconsistent inputs"),
)
ALL = "All"


def run_ids_for(selection: str) -> list[str]:
    """``"A"``/``"B"``/``"C"`` -> that run; ``"All"`` -> every scenario run."""
    if selection == ALL:
        return [s.run_id for s in SCENARIOS]
    for s in SCENARIOS:
        if s.key == selection:
            return [s.run_id]
    raise ValueError(f"unknown scenario selection: {selection!r}")
