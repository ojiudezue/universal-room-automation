"""NM alerts cycle 1 D7b: generator run graded by grid state and the weekly
exercise window (D7a: Tue/Wed 11:30-13:30 local)."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from test_arbitrage_completed_chunk_hold_precedence import (  # noqa: F401
    _mock_module,
)
from custom_components.universal_room_automation.domain_coordinators import (
    energy as energy_mod,
)
from custom_components.universal_room_automation.domain_coordinators.energy import (
    EnergyCoordinator,
)
from custom_components.universal_room_automation.domain_coordinators.energy_circuits import (
    GeneratorMonitor,
)

# Independent oracle: 2026-12-22 is a Tuesday, 2026-12-24 a Thursday.
INSIDE = datetime(2026, 12, 22, 12, 0)
OUTSIDE = datetime(2026, 12, 24, 12, 0)

TABLE = {
    "outage_in": (True, INSIDE, "critical"),
    "outage_out": (True, OUTSIDE, "critical"),
    "up_in": (False, INSIDE, "low"),
    "up_out": (False, OUTSIDE, "high"),
    "unknown_in": (None, INSIDE, "high"),
    "unknown_out": (None, OUTSIDE, "critical"),
}


def _ec(grid):
    ec = EnergyCoordinator.__new__(EnergyCoordinator)
    ec._battery = SimpleNamespace(tag="bat")
    seen = []

    def _reader(battery):
        seen.append(battery)
        return grid

    ec._write_verifier = SimpleNamespace(_grid_outage_active=_reader)
    ec._seen = seen
    return ec


@pytest.mark.parametrize("cell", sorted(TABLE))
def test_grid_cell(cell):
    grid, now, expected = TABLE[cell]
    assert _ec(grid)._grade_generator_run(now) == expected


def test_window_boundaries():
    f = energy_mod._in_generator_exercise_window
    assert f(datetime(2026, 12, 22, 11, 29)) is False
    assert f(datetime(2026, 12, 22, 11, 30)) is True
    assert f(datetime(2026, 12, 23, 13, 29)) is True
    assert f(datetime(2026, 12, 23, 13, 30)) is False
    assert f(datetime(2026, 12, 21, 12, 0)) is False   # Monday


def test_uses_existing_grid_reader():
    ec = _ec(False)
    ec._grade_generator_run(OUTSIDE)
    assert ec._seen == [ec._battery]


@pytest.mark.asyncio
async def test_graded_at_first_running_tick(monkeypatch):
    hass = MagicMock()
    hass.states.get = MagicMock(return_value=SimpleNamespace(state="Running"))
    ec = _ec(False)
    ec._generator = GeneratorMonitor(hass, "sensor.gen")
    sent = []

    async def _nm(**kw):
        sent.append(kw["severity"])

    ec._send_nm_alert = _nm
    monkeypatch.setattr(EnergyCoordinator, "_grade_generator_run",
                        lambda self, now=None: "high")
    await ec._dispatch_generator_alerts()
    await ec._dispatch_generator_alerts()
    assert sent == ["high"]            # one per run, graded
