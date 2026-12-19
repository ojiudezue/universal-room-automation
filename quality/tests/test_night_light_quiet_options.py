"""NIGHT-LIGHT-QUIET-HOURS-1 D2 — per-room toggle + start time in the
Lighting behaviour options step. Drives the real options-flow step and feeds
its saved data to the real quiet predicate.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from _room_menu_helpers import make_flow, render, run, schema_keys
from custom_components.universal_room_automation.const import (
    CONF_NIGHT_LIGHT_QUIET_ENABLED,
    CONF_NIGHT_LIGHT_QUIET_START,
    CONF_NIGHT_LIGHTS,
    ROOM_TYPE_BEDROOM,
)
from custom_components.universal_room_automation.lighting.resolver import (
    night_light_quiet_active,
)

STEP = "options_lighting_behaviour"
AT_0320 = datetime(2026, 12, 18, 3, 20, tzinfo=timezone.utc)
NL = {CONF_NIGHT_LIGHTS: ["light.night"]}


def _submit(flow, user_input):
    return run(getattr(flow, f"async_step_{STEP}")(dict(user_input)))


def _defaults(result):
    out = {}
    for marker in result["data_schema"].schema:
        key = getattr(marker, "schema", marker)
        d = getattr(marker, "default", None)
        out[key] = d() if callable(d) else d
    return out


def test_options_nlq_round_trip_set():
    flow = make_flow(ROOM_TYPE_BEDROOM, options=dict(NL))
    rendered = render(flow, STEP)
    keys = schema_keys(rendered, top_level_only=True)
    assert CONF_NIGHT_LIGHT_QUIET_ENABLED in keys
    assert CONF_NIGHT_LIGHT_QUIET_START in keys
    d = _defaults(rendered)
    assert d[CONF_NIGHT_LIGHT_QUIET_ENABLED] is False
    assert d[CONF_NIGHT_LIGHT_QUIET_START] == "01:00:00"

    res = _submit(flow, {CONF_NIGHT_LIGHT_QUIET_ENABLED: True,
                         CONF_NIGHT_LIGHT_QUIET_START: "01:00:00"})
    data = res["data"]
    assert data[CONF_NIGHT_LIGHT_QUIET_ENABLED] is True
    assert data[CONF_NIGHT_LIGHT_QUIET_START] == "01:00:00"
    assert night_light_quiet_active(data, AT_0320, "sleep") is True

    flow2 = make_flow(ROOM_TYPE_BEDROOM, options=data)
    d2 = _defaults(render(flow2, STEP))
    assert d2[CONF_NIGHT_LIGHT_QUIET_ENABLED] is True
    assert d2[CONF_NIGHT_LIGHT_QUIET_START] == "01:00:00"


def test_options_nlq_toggle_off_disables():
    stored = {**NL, CONF_NIGHT_LIGHT_QUIET_ENABLED: True,
              CONF_NIGHT_LIGHT_QUIET_START: "01:00:00"}
    assert night_light_quiet_active(stored, AT_0320, "sleep") is True
    flow = make_flow(ROOM_TYPE_BEDROOM, options=stored)
    res = _submit(flow, {CONF_NIGHT_LIGHT_QUIET_ENABLED: False,
                         CONF_NIGHT_LIGHT_QUIET_START: "01:00:00"})
    assert res["data"][CONF_NIGHT_LIGHT_QUIET_ENABLED] is False
    assert night_light_quiet_active(res["data"], AT_0320, "sleep") is False


def test_options_nlq_bad_time_fails_open():
    for bad in ("25:99", "", None, "1am", 3):
        cfg = {CONF_NIGHT_LIGHT_QUIET_ENABLED: True, CONF_NIGHT_LIGHT_QUIET_START: bad}
        assert night_light_quiet_active(cfg, AT_0320, "sleep") is False, bad


def test_options_nlq_hidden_without_night_lights():
    flow = make_flow(ROOM_TYPE_BEDROOM)
    keys = schema_keys(render(flow, STEP))
    assert CONF_NIGHT_LIGHT_QUIET_ENABLED not in keys
    assert CONF_NIGHT_LIGHT_QUIET_START not in keys
    # A hidden field keeps its stored value on save.
    stored = {CONF_NIGHT_LIGHT_QUIET_ENABLED: True, CONF_NIGHT_LIGHT_QUIET_START: "02:00:00"}
    res = _submit(make_flow(ROOM_TYPE_BEDROOM, options=stored), {})
    assert res["data"][CONF_NIGHT_LIGHT_QUIET_ENABLED] is True
    assert res["data"][CONF_NIGHT_LIGHT_QUIET_START] == "02:00:00"


def test_options_nlq_translations_present():
    base = Path(__file__).resolve().parents[2] / "custom_components" / "universal_room_automation"
    for rel in ("strings.json", "translations/en.json"):
        step = json.loads((base / rel).read_text())["options"]["step"][STEP]
        assert step["data"][CONF_NIGHT_LIGHT_QUIET_ENABLED] == "Quiet night lights"
        assert step["data"][CONF_NIGHT_LIGHT_QUIET_START] == "Quiet from"
        assert step["data_description"][CONF_NIGHT_LIGHT_QUIET_ENABLED]
        assert step["data_description"][CONF_NIGHT_LIGHT_QUIET_START]


# ---------------------------------------------------------------------------
# D3 — Automation Health attributes (the entity that already exposes
# sleep_gate_restores_today, sensor.py AutomationHealthSensor)
# ---------------------------------------------------------------------------


def test_nlq_automation_health_attributes():
    from types import SimpleNamespace
    from unittest.mock import patch

    from test_recorder_churn_diag_sensors import T0, _health, _read, sen

    ent, c = _health()
    c.automation = SimpleNamespace(
        _sleep_motion_count=0, _service_calls_today=0, _service_failures_today=0,
        _sg_roll_counters=lambda: None, _nlq_suppressed_today=3,
        night_light_quiet_status=lambda: "active",
    )
    with patch.object(sen.dt_util, "now", return_value=T0):
        _s, attrs = _read(ent)
    assert attrs["night_light_quiet"] == "active"
    assert attrs["night_light_quiet_suppressed_today"] == 3
    assert "night_light_quiet_suppressed_today" in sen.AutomationHealthSensor._unrecorded_attributes
    c.automation = None
    with patch.object(sen.dt_util, "now", return_value=T0):
        _s, attrs = _read(ent)
    assert attrs["night_light_quiet"] == "off"
    assert attrs["night_light_quiet_suppressed_today"] == 0
