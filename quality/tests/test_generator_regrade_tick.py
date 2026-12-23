"""NM alerts cycle 1 review C H1: the REAL `_decision_cycle_body` calls
`_dispatch_generator_alerts` (enclosing-method anchor for the tick call)."""
from __future__ import annotations

import pytest

from test_ev_fill_priority_repause_band import _cycle  # noqa: F401
from test_ec_degraded_data_p1 import clock, mono  # noqa: F401


class _Gen:
    def __init__(self):
        self.n = 0

    def check_alerts(self):
        self.n += 1
        return [{"type": "generator_running", "message": "m",
                 "severity": "critical"}]


@pytest.mark.asyncio
async def test_tick_dispatches_graded_generator_alert(clock, mono):
    c, _ev, _plugs, _hass = _cycle(clock)
    c._generator = _Gen()
    from types import SimpleNamespace
    c._circuits = SimpleNamespace(check_anomalies=lambda: [])
    sent = []

    async def _nm(**kw):
        sent.append((kw.get("hazard_type"), kw.get("severity")))

    c._send_nm_alert = _nm
    c._grade_generator_run = lambda now=None: "low"
    await c._decision_cycle_body()
    assert c._generator.n == 1
    assert ("generator", "low") in sent
