"""Shared fixtures. Every test uses a throw-away data folder so nothing touches the real one."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("WEREPAIR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WEREPAIR_DEMO_DELAY", "0.02")
    from werepair.core import platform
    platform.data_dir.cache_clear()
    yield
    platform.data_dir.cache_clear()


@pytest.fixture
def cim():
    return json.loads((FIXTURES / "windows" / "cim.json").read_text())


@pytest.fixture
def text_outputs():
    return json.loads((FIXTURES / "windows" / "text_outputs.json").read_text())


@pytest.fixture
def demo_sections():
    from werepair.collectors.registry import demo_scan_data
    return {k: v["data"] for k, v in demo_scan_data()["sections"].items()}


@pytest.fixture
def demo_scan():
    """A full scan document built from the demo data."""
    from werepair.collectors.base import run_collectors
    from werepair.collectors.registry import demo_collectors
    from werepair.core.scanner import build_scan
    from werepair.rules import default_engine
    results = run_collectors(demo_collectors(delay=0))
    scan = build_scan(results, default_engine(), 1_764_400_000.0, demo=True)
    scan["id"] = 1
    return scan
