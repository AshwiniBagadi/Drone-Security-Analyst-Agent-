"""Scaffold smoke tests: package layout and import structure only (no business logic)."""

import importlib

import pytest

STAGES = [
    "aeris.ingestion",
    "aeris.perception",
    "aeris.reasoning",
    "aeris.storage",
    "aeris.alerts",
    "aeris.agent",
    "aeris.llm",
]


def test_package_version():
    import aeris

    assert aeris.__version__ == "0.1.0"


@pytest.mark.parametrize("module", STAGES)
def test_stage_modules_import(module):
    assert importlib.import_module(module).__doc__


def test_pydantic_v2_available():
    import pydantic

    assert int(pydantic.VERSION.split(".")[0]) >= 2
