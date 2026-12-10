"""HVAC-HEALTH-ANOMALY D5 — a raised health check lands as ONE anomaly_log
row through the REAL ``AnomalyDetector.store_event`` → real
``UniversalRoomDatabase.save_anomaly_event`` (schema from database.py, not a
hand-copied DDL), with the metric values in the metric columns and the
context_json categorical only (review M-2)."""

from __future__ import annotations

import asyncio
import importlib
import json
import sqlite3
import sys
from unittest.mock import MagicMock

from test_db_write_worker_boot_race import ura_db  # noqa: F401,E402
from test_unload_symmetry_shutdown_db_hygiene import (  # noqa: E402
    _hermetic_db_modules,  # noqa: F401
    _make_db,
)

_P = "custom_components.universal_room_automation.domain_coordinators."
T0 = 1_800_000_000.0


def test_health_row_through_real_store_event(tmp_path):
    cdiag = sys.modules[_P + "coordinator_diagnostics"]
    HH = importlib.import_module(_P + "hvac_health")
    S = importlib.import_module(_P + "hvac_strategy")
    db = _make_db(str(tmp_path), is_stopping=False)
    hass = MagicMock()
    hass.data = {cdiag.DOMAIN: {"database": db}}
    det = cdiag.AnomalyDetector(hass, "hvac", ["short_cycle_rate"])
    he = S.HealthEntities(system_serial="SER", device_id="d", config_entry_id="e",
                          entities={s: f"sensor.x_{s}" for s in (
                              "online", "websocket_last_updated",
                              "outdoor_unit_lockout", "indoor_unit_lockout")})
    notes: list = []
    mon = HH.HVACHealthMonitor(None, resolve_fn=lambda c: he,
                               notify_fn=lambda *a: notes.append(a),
                               store_event_fn=det.store_event,
                               zone_name_fn=lambda z: "Upstairs",
                               local_day_fn=lambda t: "d1", now_fn=lambda: T0)
    mon.set_zones({"zone_2": "climate.z2"})
    mon.resolve()
    mon._setup_at = T0 - 100_000
    mon.ingest("sensor.x_online", "on", T0 - 60, T0 - 60)
    mon.ingest("sensor.x_websocket_last_updated", T0, T0, T0)
    mon.ingest("sensor.x_indoor_unit_lockout", "off", T0 - 60, T0 - 60)
    mon.ingest("sensor.x_outdoor_unit_lockout", "on", T0 - 30, T0 - 30)

    async def _scenario():
        await db.initialize()
        await db.start_write_worker()
        try:
            await mon.async_evaluate(T0)
            await mon.async_evaluate(T0 + 300)  # standing: no second row
        finally:
            await db.stop_write_worker()

    asyncio.new_event_loop().run_until_complete(_scenario())
    conn = sqlite3.connect(db.db_file)
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM anomaly_log WHERE coordinator_id='hvac'").fetchall()
    finally:
        conn.close()
    assert len(rows) == 1
    row = dict(rows[0])
    assert row["metric_name"] == "hvac.health.h2"
    assert row["observed_value"] == 1.0
    assert row["expected_mean"] == 0.0
    ctx = json.loads(row["context_json"])
    assert ctx["check"] == "H2" and ctx["unit"] == "outdoor"
    assert not any(isinstance(v, float) for v in ctx.values())
    assert len(notes) == 1 and notes[0][2] == "hvac_health_h2"
