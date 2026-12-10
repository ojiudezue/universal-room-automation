"""HVAC-HEALTH-ANOMALY D5/D6/D7 — equipment health checks (behavioural).

Plan: docs/planning/PLANNING_hvac_health_indicators_and_anomaly_metrics.md
(D5 evaluator H1-H10, D6 airflow references, D7 entities, D8 knobs).

Every test drives the REAL ``HVACHealthMonitor`` (and, for the wire-ins, the
REAL ``HVACCoordinator`` on the shared W1-B harness). Limits are written as
hardcoded literals (one step past / one step inside), never the imported
constant, so a mutation of a constant turns a pair red.

INV-QUIET replays the D0 acceptance fixture
(quality/tests/fixtures/hvac_health_probe_2026_12.json, this house only,
pseudonymised) through the real D1 producer and the real monitor.
"""
from __future__ import annotations

import ast
import asyncio
import hashlib
import importlib
import json
import os
import re
import sys
import types
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

pytest.importorskip("homeassistant.helpers.storage")

_HERE = os.path.dirname(__file__)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import _w1b_harness as H  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
URA = ROOT / "custom_components" / "universal_room_automation"
DC = URA / "domain_coordinators"
FIXTURE = Path(__file__).parent / "fixtures" / "hvac_health_probe_2026_12.json"
_P = "custom_components.universal_room_automation.domain_coordinators."

T0 = 1_800_000_000.0  # synthetic epoch seconds
SER = "SERIALX"
ALL_SUFFIXES = (
    "online", "websocket_last_updated", "odu_status", "idu_status",
    "static_pressure", "blower_speed", "filter_remaining",
    "indoor_unit_lockout", "outdoor_unit_lockout", "line_voltage",
    "outdoor_temperature",
)


@pytest.fixture(autouse=True, scope="module")
def _scoped():
    baseline = H.snapshot_shims()
    try:
        yield
    finally:
        H.restore_shims(baseline)


@pytest.fixture
def mods():
    m = H.load_real()
    m["hvac_health"] = importlib.import_module(_P + "hvac_health")
    return m


@pytest.fixture
def expected_lingering_timers():
    return True


# ---------------------------------------------------------------------------
# Synthetic rig
# ---------------------------------------------------------------------------

class Rig:
    """One system, one zone; every input live at T0."""

    def __init__(self, mods, *, suffixes=ALL_SUFFIXES, disabled=(), alerts=True,
                 reload_ineffective=False, store=None, zone="zone_2", heat_pump=False):
        self.HH = mods["hvac_health"]
        S = mods["hvac_strategy"]
        self.t = T0
        self.notes: list = []
        self.rows: list = []
        self.alerts = alerts
        self.reload_ineffective = reload_ineffective
        self.borrow: set = set()
        self.stale: set = set()
        self.zone = zone
        self.climate = f"climate.{zone}"
        ents = {s: f"sensor.x_{s}" for s in suffixes}
        self.he = S.HealthEntities(system_serial=SER, device_id="dev_x",
                                   config_entry_id="entry_x", entities=ents,
                                   disabled=tuple(disabled), heat_pump=heat_pump)

        async def _store_event(ev):
            self.rows.append(ev)
            return 1

        self.mon = self.HH.HVACHealthMonitor(
            None,
            resolve_fn=lambda _c: self.he,
            notify_fn=lambda *a: self.notes.append(a),
            store_event_fn=_store_event,
            alerts_enabled_fn=lambda: self.alerts,
            reload_ineffective_today_fn=lambda: self.reload_ineffective,
            borrow_live_fn=lambda z: z in self.borrow,
            climate_stale_fn=lambda z: z in self.stale,
            zone_name_fn=lambda z: "Upstairs",
            local_day_fn=lambda ts: str(int(ts // 86400)),
            now_fn=lambda: self.t,
            store=store,
        )
        self.mon.set_zones({zone: self.climate})
        self.mon.resolve()
        self.mon._setup_at = T0 - 100_000  # boot grace long past
        base = {"online": "on", "idu_status": "off", "odu_status": "off",
                "static_pressure": "0.015", "blower_speed": "0", "filter_remaining": "80",
                "indoor_unit_lockout": "off", "outdoor_unit_lockout": "off",
                "line_voltage": "240"}
        for s, v in base.items():
            if s in ents:
                self.feed(s, v, T0 - 7200)
        self.climate_sample(T0 - 7200, state="heat_cool", action="idle", temp=70.0,
                            low=68.0, high=76.0)
        self.ws(T0)

    def feed(self, suffix, value, t):
        self.mon.ingest(f"sensor.x_{suffix}", value, t, t)

    def ws(self, t):
        if "websocket_last_updated" in self.he.entities:
            self.feed("websocket_last_updated", datetime.fromtimestamp(
                t, tz=timezone.utc).isoformat(), t)

    def climate_sample(self, t, *, state="heat_cool", action="idle", temp=70.0,
                       low=68.0, high=76.0, setpoint=None, preset="home"):
        self.mon.ingest_climate(self.zone, self.HH.ClimateSample(
            state, action, temp, low, high, setpoint, preset), t, t)

    def at(self, t, *, keep_live=True):
        """Evaluate at time t (websocket refreshed unless told not to)."""
        self.t = t
        if keep_live:
            self.ws(t)
        asyncio.run(self.mon.async_evaluate(t))

    def raised(self):
        return sorted(k.split("|")[1] for k, e in self.mon.episodes.items() if e.raised)

    def row_types(self):
        return [r.type for r in self.rows]


# ---------------------------------------------------------------------------
# Fire / quiet pairs (one step past / one step inside the limit)
# ---------------------------------------------------------------------------

def test_h1_fires_past_limit(mods):
    r = Rig(mods)
    r.feed("online", "off", T0)
    r.at(T0 + 3600)
    assert r.raised() == ["H1"]
    assert r.row_types() == ["hvac.health.h1"]


def test_h1_quiet_inside_limit(mods):
    r = Rig(mods)
    r.feed("online", "off", T0)
    r.at(T0 + 3599)
    assert r.raised() == [] and r.rows == []


def test_h1_counts_unavailable_as_offline(mods):
    r = Rig(mods)
    r.feed("online", "unavailable", T0)
    r.at(T0 + 3600)
    assert r.raised() == ["H1"]


def test_h2_fires_past_limit(mods):
    r = Rig(mods)
    r.feed("outdoor_unit_lockout", "on", T0)
    r.at(T0 + 1)
    assert r.raised() == ["H2"]
    assert r.rows[0].payload["unit"] == "outdoor"


def test_h2_quiet_inside_limit(mods):
    r = Rig(mods)
    r.feed("outdoor_unit_lockout", "off", T0)
    r.at(T0 + 1)
    assert r.raised() == []


def _heat_call_idu_off(r, t):
    r.climate_sample(t, action="heating", temp=66.0, low=70.0, high=76.0)
    r.feed("idu_status", "off", t)


def test_h3_fires_past_limit(mods):
    r = Rig(mods)
    _heat_call_idu_off(r, T0)
    r.at(T0 + 600)
    assert r.raised() == ["H3"]


def test_h3_quiet_inside_limit(mods):
    r = Rig(mods)
    _heat_call_idu_off(r, T0)
    r.at(T0 + 599)
    assert r.raised() == []


def _stage_then_blower(r, rpm, t_stage=T0, dt=10):
    r.feed("idu_status", "low", t_stage)
    r.feed("blower_speed", "500", t_stage + 1)
    r.feed("blower_speed", rpm, t_stage + dt)


def test_h4_fires_past_limit(mods):
    r = Rig(mods)
    _stage_then_blower(r, "99")
    r.at(T0 + 10 + 300)
    assert r.raised() == ["H4"]


def test_h4_quiet_inside_limit(mods):
    r = Rig(mods)
    _stage_then_blower(r, "99")
    r.at(T0 + 10 + 299)
    assert r.raised() == []
    r2 = Rig(mods)
    _stage_then_blower(r2, "100")
    r2.at(T0 + 10 + 300)
    assert r2.raised() == []


def _h5(r, vals):
    r.mon.references[SER] = {"heat_low": 0.02}
    r.feed("idu_status", "low", T0)
    for i, v in enumerate(vals):
        r.feed("static_pressure", v, T0 + 60 * (i + 1))


def test_h5_fires_past_limit(mods):
    r = Rig(mods)
    _h5(r, ["0.0251", "0.0252", "0.0253"])  # median 0.0252 > 0.02 x 1.25
    r.at(T0 + 300)
    assert r.raised() == ["H5"]
    assert r.rows[0].expected_mean == pytest.approx(0.025)


def test_h5_quiet_inside_limit(mods):
    r = Rig(mods)
    _h5(r, ["0.0249", "0.0250", "0.0248"])
    r.at(T0 + 300)
    assert r.raised() == []


def test_h5_needs_three_readings(mods):
    r = Rig(mods)
    _h5(r, ["0.04", "0.05"])
    r.at(T0 + 300)
    assert r.raised() == []


def test_h6_fires_past_limit(mods):
    r = Rig(mods)
    r.feed("filter_remaining", "10", T0)
    r.at(T0 + 1)
    assert r.raised() == ["H6"]


def test_h6_quiet_inside_limit(mods):
    r = Rig(mods)
    r.feed("filter_remaining", "11", T0)
    r.at(T0 + 1)
    assert r.raised() == []


def _firing(r, t, action="heating"):
    """The equipment really runs (so H3 stays quiet)."""
    if action == "heating":
        r.feed("idu_status", "low", t)
    else:
        r.feed("odu_status", "Stage 1", t)


def _h7(r, *, temp_then=65.9, temp_now=65.9, dur=3600, action="heating",
        state="heat", setpoint=70.0, preset="home"):
    _firing(r, T0, action)
    r.climate_sample(T0, state=state, action=action, temp=temp_then, low=None,
                     high=None, setpoint=setpoint, preset=preset)
    if temp_now != temp_then:
        r.climate_sample(T0 + dur - 30, state=state, action=action, temp=temp_now,
                         low=None, high=None, setpoint=setpoint, preset=preset)
    r.at(T0 + dur)


def test_h7_fires_past_limit(mods):
    """Heat-mode zone 4.1 °F under its 70 °F setting, furnace running the
    whole hour, temperature flat for 61 min → raises."""
    r = Rig(mods)
    _h7(r, dur=3660)
    assert r.raised() == ["H7"]
    assert "below its heat setting (70 °F)" in r.mon.problem_details()[0]
    assert r.mon.problems() == ["Upstairs: can't hold temperature"]


def test_h7_quiet_inside_limit(mods):
    r = Rig(mods)
    _h7(r, temp_then=66.0, temp_now=66.0, dur=3660)  # exactly at band - 4
    assert r.raised() == []
    r2 = Rig(mods)
    _h7(r2, dur=3599)
    assert r2.raised() == []


def test_h7_single_setpoint_band(mods):
    """Cool mode: band (-inf, temperature]; 80.1 above a 76 setting."""
    r = Rig(mods)
    _h7(r, state="cool", action="cooling", setpoint=76.0, temp_then=80.1,
        temp_now=80.1, dur=3600)
    assert r.raised() == ["H7"]


def test_h7_quiet_at_measured_running_fall(mods):
    """§2.4b: a running summer hour above 81 °F always fell >= 0.62 °F/h."""
    r = Rig(mods)
    _h7(r, state="cool", action="cooling", setpoint=76.0, temp_then=81.0,
        temp_now=80.38, dur=3600)
    assert r.raised() == []


def test_h7_requires_unit_running_whole_hour(mods):
    r = Rig(mods)
    _firing(r, T0)
    r.climate_sample(T0, state="heat", action="heating", temp=65.0, low=None,
                     high=None, setpoint=70.0)
    r.climate_sample(T0 + 1200, state="heat", action="idle", temp=65.0, low=None,
                     high=None, setpoint=70.0)
    r.climate_sample(T0 + 1500, state="heat", action="heating", temp=65.0,
                     low=None, high=None, setpoint=70.0)
    r.at(T0 + 3700)
    assert r.raised() == []


def test_h7_band_change_restarts_clock(mods):
    r = Rig(mods)
    _firing(r, T0)
    r.climate_sample(T0, state="heat", action="heating", temp=64.0, setpoint=69.0,
                     low=None, high=None)
    r.climate_sample(T0 + 1800, state="heat", action="heating", temp=64.0,
                     setpoint=70.0, low=None, high=None)
    r.at(T0 + 3700)
    assert r.raised() == []  # 1900 s since the band change
    r.at(T0 + 1800 + 3600)
    assert r.raised() == ["H7"]


def test_h7_quiet_in_away_and_during_borrow(mods):
    r = Rig(mods)
    _h7(r, dur=3660, preset="away")
    assert r.raised() == []
    r2 = Rig(mods)
    r2.borrow.add(r2.zone)
    _h7(r2, dur=3660)
    assert r2.raised() == []


def test_h8_fires_past_limit(mods):
    for v in ("219", "255"):
        r = Rig(mods)
        r.feed("line_voltage", v, T0)
        r.at(T0 + 600)
        assert r.raised() == ["H8"], v


def test_h8_quiet_inside_limit(mods):
    for v, dt in (("220", 600), ("254", 600), ("219", 599)):
        r = Rig(mods)
        r.feed("line_voltage", v, T0)
        r.at(T0 + dt)
        assert r.raised() == [], (v, dt)


def test_h8_range_a_attribute_only(mods):
    """R-L3: 253 V is outside Range A (228-252) → attribute only."""
    r = Rig(mods)
    r.feed("line_voltage", "253", T0)
    r.at(T0 + 3600)
    assert r.mon.state() == "ok"
    assert r.mon.systems_attr()[0]["line_voltage_range_a"] == "outside"
    r.feed("line_voltage", "252", T0 + 3601)
    assert r.mon.systems_attr()[0]["line_voltage_range_a"] == "inside"


def test_h9_fires_past_limit(mods):
    r = Rig(mods)
    for i in range(4):
        r.mon.note_short_run(r.zone, T0 + 600 * i, "heating")
    r.at(T0 + 1800)
    assert r.raised() == ["H9"]


def test_h9_quiet_inside_limit(mods):
    r = Rig(mods)
    for i in range(3):
        r.mon.note_short_run(r.zone, T0 + 600 * i, "heating")
    r.mon.note_short_run(r.zone, T0 - 3601 + 1800, "heating")  # outside the hour
    r.at(T0 + 1800)
    assert r.raised() == []


def test_h9_counts_only_short_runs(mods, monkeypatch):
    """Through the REAL D1 producer: 4 heating runs of 299 s in an hour
    raise H9; 4 runs of 300 s (not short at the heat threshold) do not."""
    for secs, expect in ((299, ["H9"]), (300, [])):
        coord, hass = H.make_coord(mods)
        r = Rig(mods, zone="zone_1")
        coord._health_monitor = r.mon
        _drive_runs(coord, mods, monkeypatch, "climate.test_zone_1", 4, secs, T0)
        r.at(T0 + 4 * (secs + 60))
        assert r.raised() == expect, secs


def test_h10_display_only_no_row_no_nm(mods):
    r = Rig(mods)
    _firing(r, T0)
    r.climate_sample(T0, state="heat", action="heating", temp=69.0, setpoint=70.0,
                     low=None, high=None)
    r.at(T0 + 5401)
    assert r.mon.state() == "problem"
    assert "heating for 1 h 30 min" in r.mon.problem_details()[0]
    assert r.mon.problems() == ["Upstairs: running far too long"]
    assert r.rows == [] and r.notes == []
    r2 = Rig(mods)
    _firing(r2, T0)
    r2.climate_sample(T0, state="heat", action="heating", temp=69.0, setpoint=70.0,
                      low=None, high=None)
    r2.at(T0 + 5399)
    assert r2.mon.state() == "ok"


# ---------------------------------------------------------------------------
# INV-GATE
# ---------------------------------------------------------------------------

def test_gate_stands_down_when_offline(mods):
    """Blower 0 rpm with a stage running while `online` = off → only H1."""
    r = Rig(mods)
    _stage_then_blower(r, "0")
    r.feed("online", "off", T0 + 20)
    r.at(T0 + 3700)
    assert r.raised() == ["H1"]


def test_h4_requires_reading_after_stage_start(mods):
    r = Rig(mods)
    r.feed("blower_speed", "0", T0 - 100)
    r.feed("idu_status", "low", T0)
    r.at(T0 + 900)
    assert r.raised() == []


def test_h3_requires_live_system(mods):
    r = Rig(mods)
    _heat_call_idu_off(r, T0)
    r.ws(T0)
    r.at(T0 + 900, keep_live=False)  # websocket 900 s old > 300
    assert r.raised() == []
    r.ws(T0 + 600)
    r.at(T0 + 900, keep_live=False)  # websocket 300 s old -> live
    assert r.raised() == ["H3"]


def test_unchanged_value_is_current_while_system_live(mods):
    """IDU `off` unchanged for an hour on a live system can raise H3."""
    r = Rig(mods)
    r.climate_sample(T0, action="heating", temp=66.0, low=70.0, high=76.0)
    r.at(T0 + 3600)
    assert r.raised() == ["H3"]


def test_unreadable_input_holds(mods):
    r = Rig(mods)
    r.feed("line_voltage", "unavailable", T0)
    r.at(T0 + 3600)
    assert r.raised() == []


def test_outage_does_not_clear_or_repage_raised_episode(mods):
    r = Rig(mods)
    r.feed("outdoor_unit_lockout", "on", T0)
    r.at(T0 + 1)
    assert r.raised() == ["H2"] and len(r.notes) == 1
    r.feed("online", "unavailable", T0 + 10)
    for k in range(1, 40):  # > 1800 s of outage
        r.at(T0 + 10 + 300 * k)
    assert "H2" in r.raised()
    r.feed("online", "on", T0 + 12_000)
    r.at(T0 + 12_100)
    assert "H2" in r.raised()
    assert [x for x in r.row_types() if x == "hvac.health.h2"] == ["hvac.health.h2"]
    assert len([n for n in r.notes if n[2] == "hvac_health_h2"]) == 1


def test_clear_after_1800s_false(mods):
    r = Rig(mods)
    r.feed("filter_remaining", "10", T0)
    r.at(T0 + 1)
    r.feed("filter_remaining", "100", T0 + 2)
    r.at(T0 + 300)
    r.at(T0 + 300 + 1799)
    assert r.raised() == ["H6"]
    r.at(T0 + 300 + 1800)
    assert r.raised() == []


def test_h6_one_alert_per_downward_crossing(mods):
    r = Rig(mods)
    r.feed("filter_remaining", "10", T0)
    r.at(T0 + 1)
    r.feed("filter_remaining", "5", T0 + 10)
    r.at(T0 + 5000)
    assert len(r.notes) == 1
    # Replaced (100), then low again -> a new crossing pages again.
    r.feed("filter_remaining", "100", T0 + 6000)
    r.at(T0 + 6001)
    r.at(T0 + 6001 + 1800)
    r.feed("filter_remaining", "10", T0 + 9000)
    r.at(T0 + 9001)
    assert len([n for n in r.notes if n[2] == "hvac_health_h6"]) == 2


# ---------------------------------------------------------------------------
# NM rules: kill switch, cap, grouping, reload-ineffective, boot grace
# ---------------------------------------------------------------------------

def test_kill_switch_blocks_nm_only(mods):
    r = Rig(mods, alerts=False)
    r.feed("outdoor_unit_lockout", "on", T0)
    r.at(T0 + 1)
    assert r.notes == []
    assert r.row_types() == ["hvac.health.h2"]
    assert r.mon.state() == "problem"


def test_cap_six_per_day(mods):
    r = Rig(mods)
    raised = []
    for i in range(8):
        raised.append({"key": f"k{i}", "check": "H2", "system": r.mon.systems[SER],
                       "zone_id": None, "verdict": r.HH.Verdict("true", unit="indoor"),
                       "now": T0, "text": "x"})
    out = r.mon.plan_notifications(raised, T0)
    assert len(out) == 6
    assert r.mon.plan_notifications(raised[:1], T0) == []
    assert len(r.mon.plan_notifications(raised[:1], T0 + 86400)) == 1


def _two_system_rig(mods):
    r = Rig(mods)
    S = mods["hvac_strategy"]
    he2 = S.HealthEntities(system_serial="SERIALY", device_id="dev_y",
                           config_entry_id="entry_x",
                           entities={s: f"sensor.y_{s}" for s in ALL_SUFFIXES})
    r.mon._resolve_fn = lambda c: r.he if c == r.climate else he2
    r.mon.set_zones({r.zone: r.climate, "zone_9": "climate.zone_9"})
    r.mon.resolve()
    for s, v in (("online", "on"), ("idu_status", "off"), ("odu_status", "off")):
        r.mon.ingest(f"sensor.y_{s}", v, T0 - 7200, T0 - 7200)
    return r


def test_h1_grouped_one_nm(mods):
    r = _two_system_rig(mods)
    r.feed("online", "off", T0)
    r.mon.ingest("sensor.y_online", "off", T0 + 1500, T0 + 1500)
    r.at(T0 + 3600)
    r.at(T0 + 1500 + 3600)
    assert sorted(r.row_types()) == ["hvac.health.h1", "hvac.health.h1"]
    assert len([n for n in r.notes if n[2] == "hvac_health_h1"]) == 1


def test_h1_same_tick_joins_one_nm(mods):
    r = _two_system_rig(mods)
    r.feed("online", "off", T0)
    r.mon.ingest("sensor.y_online", "off", T0, T0)
    r.at(T0 + 3600)
    assert len(r.rows) == 2
    h1 = [n for n in r.notes if n[2] == "hvac_health_h1"]
    assert len(h1) == 1 and " and " in h1[0][1]


def test_h1_nm_skipped_after_reload_ineffective(mods):
    r = Rig(mods, reload_ineffective=True)
    r.feed("online", "off", T0)
    r.at(T0 + 3600)
    assert r.row_types() == ["hvac.health.h1"]
    assert r.notes == []


def test_boot_grace(mods):
    r = Rig(mods)
    r.mon._setup_at = T0
    r.feed("outdoor_unit_lockout", "on", T0)
    r.at(T0 + 899)
    assert r.raised() == []
    r.at(T0 + 900)
    assert r.raised() == ["H2"]


# ---------------------------------------------------------------------------
# Event contract (review M-2)
# ---------------------------------------------------------------------------

def test_event_fields_match_contract(mods):
    from custom_components.universal_room_automation.domain_coordinators.anomaly_event import (
        AnomalySeverity, AnomalyType,
    )
    r = Rig(mods)
    r.feed("line_voltage", "214", T0)
    r.at(T0 + 600)
    ev = r.rows[0]
    assert ev.coordinator == "hvac"
    assert ev.type == "hvac.health.h8"
    assert ev.severity == AnomalySeverity.ALERT
    assert ev.anomaly_type == AnomalyType.REGIME_SHIFT
    assert ev.observed_value == 214.0
    assert ev.expected_mean == 220.0
    assert ev.expected_std == 0.0 and ev.z_score == 0.0
    assert ev.entity_id == "sensor.x_line_voltage"
    assert ev.detected_at == datetime.fromtimestamp(T0 + 600, tz=timezone.utc).isoformat()
    assert set(ev.payload) == {"system_serial", "zone_ids", "stage", "unit", "check"}
    # Categorical only: no numeric value in the payload.
    for v in ev.payload.values():
        assert not isinstance(v, (int, float)) or isinstance(v, bool), ev.payload
    assert ev.recovery_at is None
    r2 = Rig(mods)
    r2.feed("filter_remaining", "9", T0)
    r2.at(T0 + 1)
    assert r2.rows[0].anomaly_type == AnomalyType.POINT_IN_TIME


# ---------------------------------------------------------------------------
# Persistence (INV-RESTART, R-L5)
# ---------------------------------------------------------------------------

class _Store:
    def __init__(self, data=None, raise_on_load=False):
        self.data = data
        self.raise_on_load = raise_on_load
        self.saves: list = []

    async def async_load(self):
        if self.raise_on_load:
            raise ValueError("corrupt json")
        return self.data

    async def async_save(self, data):
        self.saves.append(json.loads(json.dumps(data)))
        self.data = self.saves[-1]

    def async_delay_save(self, fn, delay=0):
        self.saves.append(json.loads(json.dumps(fn())))
        self.data = self.saves[-1]


def test_restart_does_not_repage_standing_condition(mods):
    store = _Store()
    r = Rig(mods, store=store)
    r.feed("filter_remaining", "8", T0)
    r.at(T0 + 1)
    assert len(r.notes) == 1 and len(r.rows) == 1
    # Rebuild: a new monitor's REAL async_setup restores the Store, the
    # condition still holds.
    r2 = Rig(mods, store=_Store(store.data))
    asyncio.run(r2.mon.async_setup({r2.zone: r2.climate}))
    r2.feed("filter_remaining", "8", T0 + 100)
    r2.at(T0 + 2000)
    assert r2.raised() == ["H6"]
    assert r2.notes == [] and r2.rows == []


def test_cap_survives_restart(mods):
    store = _Store()
    r = Rig(mods, store=store)
    raised = [{"key": f"k{i}", "check": "H2", "system": r.mon.systems[SER],
               "zone_id": None, "verdict": r.HH.Verdict("true", unit="indoor"),
               "now": T0, "text": "x"} for i in range(6)]
    assert len(r.mon.plan_notifications(raised, T0)) == 6
    asyncio.run(r.mon.async_save())
    r2 = Rig(mods, store=_Store(store.data))
    asyncio.run(r2.mon.async_setup({r2.zone: r2.climate}))
    assert r2.mon.plan_notifications(raised[:1], T0 + 10) == []


def test_corrupt_store_starts_empty_with_warning(mods, caplog):
    r = Rig(mods, store=_Store(raise_on_load=True))
    with caplog.at_level("WARNING"):
        asyncio.run(r.mon.async_setup({r.zone: r.climate}))
    assert r.mon.episodes == {} and r.mon.references == {}
    assert any("starting empty" in rec.message for rec in caplog.records)


def test_store_prunes_unresolved_serials(mods):
    blob = {"version": 1,
            "episodes": {f"{SER}|H6": {"raised_at": T0, "observed": 8, "text": "a"},
                         "GONE|H6": {"raised_at": T0, "observed": 8, "text": "b"}},
            "filter_latch": {SER: True, "GONE": True},
            "references": {SER: {"heat_low": 0.02}, "GONE": {"heat_low": 0.03}},
            "capture": {"GONE": {"cool_1": {"runs": 2, "readings": [0.01]}}},
            "nm_day": "1", "nm_count": 2}
    r = Rig(mods, store=_Store(blob))
    asyncio.run(r.mon.async_setup({r.zone: r.climate}))
    assert list(r.mon.episodes) == [f"{SER}|H6"]
    assert r.mon.references == {SER: {"heat_low": 0.02}}
    assert r.mon.capture == {}
    assert r.mon.nm_count == 2


# ---------------------------------------------------------------------------
# Teardown (R-L2)
# ---------------------------------------------------------------------------

def test_teardown_unsubscribes_all(mods, monkeypatch):
    HH = mods["hvac_health"]
    S = mods["hvac_strategy"]
    unsubbed: list = []
    hass = MagicMock()
    hass.states.get.return_value = None
    hass.bus.async_listen.return_value = lambda: unsubbed.append("registry")
    import homeassistant.helpers.event as hev
    monkeypatch.setattr(hev, "async_track_state_change_event",
                        lambda h, ids, cb: (lambda: unsubbed.append(("state", tuple(ids)))))
    he = S.HealthEntities(system_serial=SER, device_id="d", config_entry_id="e",
                          entities={"online": "binary_sensor.o"})
    store = _Store()
    mon = HH.HVACHealthMonitor(hass, resolve_fn=lambda c: he,
                               notify_fn=lambda *a: None, store=store)
    asyncio.run(mon.async_setup({"zone_1": "climate.z1"}))
    # A refresh that changes the entity set unsubscribes the old listener.
    he2 = S.HealthEntities(system_serial=SER, device_id="d", config_entry_id="e",
                           entities={"online": "binary_sensor.o2"})
    mon._resolve_fn = lambda c: he2
    mon.refresh()
    assert ("state", ("binary_sensor.o", "climate.z1")) in unsubbed
    asyncio.run(mon.async_teardown())
    assert "registry" in unsubbed
    assert ("state", ("binary_sensor.o2", "climate.z1")) in unsubbed
    assert store.saves, "final Store flush on teardown"


# ---------------------------------------------------------------------------
# D6 — reference capture, freeze, re-baseline
# ---------------------------------------------------------------------------

def _run_stage(r, stage_value, start, readings, *, minutes=12):
    r.feed("idu_status", stage_value, start)
    for i, v in enumerate(readings):
        r.feed("static_pressure", str(v), start + 60 * (i + 1))
    r.feed("idu_status", "off", start + 60 * minutes)


def test_reference_frozen(mods):
    r = Rig(mods)
    t = T0
    for k in range(5):
        _run_stage(r, "low", t, [0.020, 0.021, 0.022])
        t += 3600
    ref = r.mon.references[SER]["heat_low"]
    assert ref == pytest.approx(0.022, abs=1e-6)
    for k in range(5):
        _run_stage(r, "low", t, [0.030, 0.031, 0.032])
        t += 3600
    assert r.mon.references[SER]["heat_low"] == ref


def test_short_run_not_a_qualifying_capture_run(mods):
    r = Rig(mods)
    t = T0
    for k in range(5):
        _run_stage(r, "low", t, [0.020, 0.021, 0.022], minutes=9)  # < 10 min
        t += 3600
    assert "heat_low" not in r.mon.references.get(SER, {})


def test_rebaseline_button_clears_and_recaptures(mods):
    coord, _hass = H.make_coord(mods)
    r = Rig(mods)
    coord._health_monitor = r.mon
    t = T0
    for k in range(5):
        _run_stage(r, "low", t, [0.020, 0.021, 0.022])
        t += 3600
    assert "heat_low" in r.mon.references[SER]
    coord.rebaseline_airflow()
    assert r.mon.references == {}
    assert coord.get_health_status()["coverage"]["Upstairs"]["H5_stages"] == {}
    for k in range(5):
        _run_stage(r, "low", t, [0.030, 0.031, 0.032])
        t += 3600
    assert r.mon.references[SER]["heat_low"] == pytest.approx(0.032, abs=1e-6)


# ---------------------------------------------------------------------------
# INV-QUIET — replay the D0 fixture through the real D1 producer + monitor
# ---------------------------------------------------------------------------

def _drive_runs(coord, mods, monkeypatch, entity, n, secs, start):
    cur = {"t": start}
    monkeypatch.setattr(mods["hvac"], "dt_util", types.SimpleNamespace(
        now=lambda: datetime.fromtimestamp(cur["t"], tz=timezone.utc)))
    coord._short_cycles_today_date = ""
    t = start
    for _ in range(n):
        for old, new, dt in (("idle", "heating", 0), ("heating", "idle", secs)):
            t += dt
            cur["t"] = t
            coord._on_zone_climate_state_change(_ev(entity, old, new))
        t += 60


def _ev(entity, old_action, new_action, state="heat_cool"):
    ev = MagicMock()
    ev.data = {
        "entity_id": entity,
        "new_state": types.SimpleNamespace(state=state, attributes={"hvac_action": new_action}),
        "old_state": types.SimpleNamespace(state=state, attributes={"hvac_action": old_action}),
    }
    return ev


def _replay(mods, monkeypatch, *, tick=300):
    S = mods["hvac_strategy"]
    HH = mods["hvac_health"]
    fx = json.loads(FIXTURE.read_text())
    coord, _hass = H.make_coord(mods)
    zmap = {f"climate.test_zone_{z[-1]}": z for z in fx["zones"]}
    notes: list = []
    rows: list = []
    clock = {"t": fx["meta"]["window_start"]}

    def resolve(climate):
        z = zmap[climate]
        sk = fx["zones"][z]["system"]
        return S.HealthEntities(system_serial=sk, device_id="dev_" + sk,
                                config_entry_id="entry",
                                entities={s: f"{sk}.{s}" for s in fx["systems"][sk]["series"]})

    async def _store_event(ev):
        rows.append(ev)

    mon = HH.HVACHealthMonitor(
        None, resolve_fn=resolve, notify_fn=lambda *a: notes.append((clock["t"],) + a),
        store_event_fn=_store_event, zone_name_fn=lambda z: z,
        local_day_fn=lambda ts: datetime.fromtimestamp(ts).date().isoformat(),
        now_fn=lambda: clock["t"],
    )
    mon.set_zones({c: c for c in []})
    mon.set_zones({z: c for c, z in zmap.items()})
    mon.resolve()
    mon._setup_at = clock["t"] - 10_000
    coord._health_monitor = mon
    monkeypatch.setattr(mods["hvac"], "dt_util", types.SimpleNamespace(
        now=lambda: datetime.fromtimestamp(clock["t"], tz=timezone.utc)))
    coord._short_cycles_today_date = ""
    events = []
    for sk, s in fx["systems"].items():
        for suf, rws in s["series"].items():
            for lc, lu, lr, v in rws:
                events.append((lu, 0, f"{sk}.{suf}", v, lc, lr))
    for z, zz in fx["zones"].items():
        for lc, lu, lr, st, act, T, lo, hi, tmp, pre in zz["climate"]:
            events.append((lu, 1, z, (st, act, T, lo, hi, tmp, pre), lc, lr))
    events.sort(key=lambda e: (e[0], e[1]))
    prev: dict = {}
    i = 0
    t = fx["meta"]["window_start"]
    end = fx["meta"]["window_end"]
    while t <= end:
        while i < len(events) and events[i][0] <= t:
            ts, kind, key, v, lc, lr = events[i]
            i += 1
            clock["t"] = ts
            if kind == 0:
                mon.ingest(key, v, lc, lr)
                continue
            st, act, T, lo, hi, tmp, pre = v
            mon.ingest_climate(key, HH.ClimateSample(st, act, T, lo, hi, tmp, pre), ts, lr)
            ent = f"climate.test_zone_{key[-1]}"
            old = prev.get(key)
            new_state = types.SimpleNamespace(state=st, attributes={"hvac_action": act})
            ev = MagicMock()
            ev.data = {"entity_id": ent, "new_state": new_state, "old_state": old}
            coord._on_zone_climate_state_change(ev)  # REAL D1 producer → H9 ring
            prev[key] = new_state
        clock["t"] = t
        asyncio.run(mon.async_evaluate(t))
        t += tick
    return mon, rows, notes


def test_replay_fixture_only_h1_dec08(mods, monkeypatch):
    mon, rows, notes = _replay(mods, monkeypatch)
    types_ = sorted(r.type for r in rows)
    assert types_ == ["hvac.health.h1"] * 3, types_
    days = {datetime.fromtimestamp(
        datetime.fromisoformat(r.detected_at).timestamp()).strftime("%m-%d") for r in rows}
    assert days == {"12-08"}
    assert [n[3] for n in notes] == ["hvac_health_h1"]
    assert {r.payload["system_serial"] for r in rows} == {"sys_a", "sys_b", "sys_c"}


def test_reference_capture_matches_fixture(mods, monkeypatch):
    """D6: references from the fixture's first qualifying runs are within
    ±10 % of the plan §2.3 p95 (stages with n >= 40 samples)."""
    mon, _rows, _notes = _replay(mods, monkeypatch, tick=3600)
    p95 = {  # plan §2.3, psi (this house's acceptance fixture)
        ("sys_a", "heat_low"): 0.0257, ("sys_a", "cool_1"): 0.0101,
        ("sys_b", "heat_low"): 0.0173, ("sys_b", "cool_1"): 0.0098,
        ("sys_b", "cool_2"): 0.0137,
        ("sys_c", "heat_low"): 0.0217, ("sys_c", "cool_1"): 0.0069,
    }
    for (sk, stage), want in p95.items():
        got = mon.references[sk][stage]
        assert abs(got - want) / want <= 0.10, (sk, stage, got, want)


# ---------------------------------------------------------------------------
# Wire-in anchors (enclosing method drives the call)
# ---------------------------------------------------------------------------

def _heavy_patches(coord):
    zm = coord.zone_manager
    return [
        patch.object(zm, "update_all_zones"),
        patch.object(zm, "update_room_conditions"),
        patch.object(coord, "_drain_hvac_degraded_room_events", new=AsyncMock()),
        patch.object(coord, "_check_carrier_freshness", new=AsyncMock()),
        patch.object(coord._egress_manager, "async_tick", new=AsyncMock()),
        patch.object(coord, "_apply_house_state_presets", new=AsyncMock(return_value=False)),
        patch.object(coord._override_arrester, "check_ac_reset", new=AsyncMock()),
        patch.object(coord._fan_controller, "update", new=AsyncMock()),
        patch.object(coord._cover_controller, "update", new=AsyncMock()),
        patch.object(coord._predictor, "update", new=AsyncMock()),
        patch.object(coord, "_record_anomaly_observations", new=AsyncMock()),
        patch.object(coord, "async_save_zone_state", new=AsyncMock()),
        patch.object(coord, "_emit_and_reset_short_cycles", new=AsyncMock()),
    ]


def test_decision_cycle_runs_health_evaluation(mods):
    """Wire-in: `_run_decision_cycle` evaluates the monitor (a standing
    lockout raises → one row + one NM)."""
    coord, hass = H.make_coord(mods)
    r = Rig(mods, zone="zone_1")
    r.feed("outdoor_unit_lockout", "on", T0)
    r.t = T0 + 5
    coord._health_monitor = r.mon
    coord._startup_audit_done = True
    ps = _heavy_patches(coord)
    for p in ps:
        p.start()
    try:
        asyncio.run(coord._run_decision_cycle())
    finally:
        for p in ps:
            p.stop()
    assert r.row_types() == ["hvac.health.h2"]
    assert coord.get_health_status()["state"] == "problem"


def test_d1_producer_feeds_h9_ring(mods, monkeypatch):
    """Wire-in: the REAL short-cycle producer's short-run branch appends to
    the monitor's H9 ring through the REAL `_health_note_short_run`."""
    coord, _hass = H.make_coord(mods)
    r = Rig(mods, zone="zone_1")
    coord._health_monitor = r.mon
    _drive_runs(coord, mods, monkeypatch, "climate.test_zone_1", 2, 120, T0)
    assert [m for _t, m in r.mon.short_runs["zone_1"]] == ["heating", "heating"]


def test_zones_updated_refreshes_health_systems(mods):
    """Wire-in: `_handle_zm_zones_updated` re-resolves the monitor."""
    coord, _hass = H.make_coord(mods)
    r = Rig(mods, zone="zone_1")
    coord._health_monitor = r.mon
    seen: list = []
    r.mon._resolve_fn = lambda c: (seen.append(c), r.he)[1]
    coord._zone_manager._zones.pop("zone_3")
    coord._handle_zm_zones_updated({"deleted_zone_name": "Zone 3", "deleted_zone_id": None})
    assert sorted(seen) == ["climate.test_zone_1", "climate.test_zone_2"]
    assert set(r.mon._zones) == {"zone_1", "zone_2"}


def test_teardown_tears_down_monitor(mods):
    coord, _hass = H.make_coord(mods)
    mon = MagicMock()
    mon.async_teardown = AsyncMock()
    coord._health_monitor = mon
    coord._zone_state_store = H.FakeStore()
    asyncio.run(coord.async_teardown())
    mon.async_teardown.assert_awaited_once()


def test_health_sensor_reads_coordinator_status(mods):
    coord, _hass = H.make_coord(mods)
    r = Rig(mods, zone="zone_1")
    coord._health_monitor = r.mon
    r.feed("filter_remaining", "7", T0)
    r.at(T0 + 1)
    st = coord.get_health_status()
    assert st["state"] == "problem"
    assert st["problems"] == ["Upstairs: filter low"]
    assert st["problem_details"] == ["Filter life is at 7 %. Replace the filter."]
    assert st["last_raised"] == datetime.fromtimestamp(T0 + 1, tz=timezone.utc).isoformat()
    assert st["coverage"]["Upstairs"]["H6"] == "ok"


def test_health_notify_is_high(mods):
    coord, hass = H.make_coord(mods)
    seen: list = []
    coord._s10_notify = lambda **kw: seen.append(kw)
    coord._health_notify("t", "m", "hvac_health_h2")
    assert seen == [{"title": "t", "message": "m", "hazard_type": "hvac_health_h2",
                     "severity": "HIGH"}]


# ---------------------------------------------------------------------------
# D7 entities (real class bodies)
# ---------------------------------------------------------------------------

def test_switch_restores_state(mods):
    from test_restore_guard_52_sweep import _load_class
    Sw = _load_class("HVACHealthAlertsSwitch")
    hvac = types.SimpleNamespace(health_alerts_enabled=True)
    sw = Sw(MagicMock(), MagicMock())
    sw._get_hvac = lambda: hvac
    sw.async_write_ha_state = lambda: None
    sw.async_on_remove = lambda *_a: None

    async def _last():
        return types.SimpleNamespace(state="off")
    sw.async_get_last_state = _last
    asyncio.run(sw.async_added_to_hass())
    assert hvac.health_alerts_enabled is False and sw.is_on is False
    asyncio.run(sw.async_turn_on())
    assert hvac.health_alerts_enabled is True
    # unavailable never coerces the default ON (Bug Class #52)
    sw2 = Sw(MagicMock(), MagicMock())
    hv2 = types.SimpleNamespace(health_alerts_enabled=None)
    sw2._get_hvac = lambda: hv2
    sw2.async_on_remove = lambda *_a: None

    async def _unav():
        return types.SimpleNamespace(state="unavailable")
    sw2.async_get_last_state = _unav
    asyncio.run(sw2.async_added_to_hass())
    assert hv2.health_alerts_enabled is True


def _class_node(path: Path, name: str):
    tree = ast.parse(path.read_text())
    return next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)


def test_unrecorded_attrs(mods):
    node = _class_node(URA / "sensor.py", "HVACHealthSensor")
    ns: dict = {"AggregationEntity": type("A", (), {}), "SensorEntity": type("B", (), {}),
                "EntityCategory": MagicMock(), "callback": lambda f: f,
                "HomeAssistant": MagicMock, "ConfigEntry": MagicMock,
                "DOMAIN": "universal_room_automation",
                "_hvac_device_info": lambda: None}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "sensor_health", "exec"), ns)
    cls = ns["HVACHealthSensor"]
    assert cls._unrecorded_attributes == frozenset(
        {"systems", "coverage", "references", "problem_details"})
    sen = cls.__new__(cls)
    sen.hass = MagicMock()
    hvac = MagicMock()
    hvac.get_health_status.return_value = {"state": "ok", "problems": [], "systems": []}
    sen.hass.data = {"universal_room_automation": {
        "coordinator_manager": types.SimpleNamespace(coordinators={"hvac": hvac})}}
    assert sen.native_value == "ok"
    assert sen.extra_state_attributes == {"problems": [], "systems": []}


def test_button_press_rebaselines(mods):
    node = _class_node(URA / "button.py", "HVACRebaselineAirflowButton")
    import logging
    ns: dict = {"ButtonEntity": object, "EntityCategory": MagicMock(),
                "HomeAssistant": MagicMock, "ConfigEntry": MagicMock,
                "DOMAIN": "universal_room_automation",
                "_LOGGER": logging.getLogger("t")}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "button_h", "exec"), ns)
    cls = ns["HVACRebaselineAirflowButton"]
    b = cls.__new__(cls)
    hvac = MagicMock()
    b.hass = MagicMock()
    b.hass.data = {"universal_room_automation": {
        "coordinator_manager": types.SimpleNamespace(coordinators={"hvac": hvac})}}
    asyncio.run(b.async_press())
    hvac.rebaseline_airflow.assert_called_once_with()


# ---------------------------------------------------------------------------
# INV-PORT — no house ids in runtime code or in these tests
# ---------------------------------------------------------------------------

def test_no_house_ids_in_runtime_code():
    """The fixture carries sha256 of every serial / device id / entity id of
    this house; no token of the runtime files (or of the D3-D7 tests) hashes
    to one, and nothing looks like a Carrier serial."""
    fx = json.loads(FIXTURE.read_text())
    bad_hashes = set(fx["house_id_hashes"])
    assert len(bad_hashes) >= 30
    files = [DC / "hvac_health.py", DC / "hvac_strategy.py", DC / "hvac_const.py",
             DC / "hvac.py", URA / "sensor.py", URA / "switch.py", URA / "button.py",
             Path(__file__), Path(__file__).parent / "test_hvac_health_entities.py",
             Path(__file__).parent / "test_hvac_cooling_kwh_per_cdh.py"]
    serial_like = re.compile(r"\b\d{4}w\d{6}\b", re.IGNORECASE)
    for f in files:
        text = f.read_text()
        assert not serial_like.search(text), f
        tokens = set(re.findall(r"[A-Za-z0-9_.\-]+", text))
        tokens |= {p for t in tokens for p in t.split(".")}
        hits = {t for t in tokens if hashlib.sha256(t.encode()).hexdigest() in bad_hashes}
        assert not hits, (f.name, sorted(hits))


def test_inv_port_check_is_not_vacuous():
    fx = json.loads(FIXTURE.read_text())
    # The fixture's own pseudonymised keys are not house ids, and a planted
    # house-like token would be caught by the serial pattern.
    assert hashlib.sha256(b"sys_a").hexdigest() not in fx["house_id_hashes"]
    planted = "x " + "1234" + "w" + "567890" + " y"
    assert re.search(r"\b\d{4}w\d{6}\b", planted)


# ---------------------------------------------------------------------------
# Fix-up round (reviews A / B)
# ---------------------------------------------------------------------------

def test_handlers_are_callbacks(mods):
    """B-HIGH: listeners run on the event loop, never in the executor."""
    from homeassistant.core import HassJobType, get_hassjob_callable_job_type
    r = Rig(mods)
    assert get_hassjob_callable_job_type(r.mon._on_state_event) is HassJobType.Callback
    assert get_hassjob_callable_job_type(r.mon._on_registry_event) is HassJobType.Callback
    coord, _h = H.make_coord(mods)
    for name in ("_on_ha_started_cdh", "_on_cdh_delay_elapsed",
                 "_on_ha_started_release_boot_settle", "_on_zone_climate_state_change"):
        assert get_hassjob_callable_job_type(getattr(coord, name)) is HassJobType.Callback, name


def test_h1_subtick_flap_restarts_clock(mods):
    """A-H1 repro: off T, tick T+60, on T+3000, off T+3060, tick T+3700 →
    only 640 s continuous: must NOT raise; raises 3600 s after T+3060."""
    r = Rig(mods)
    r.feed("online", "off", T0)
    r.at(T0 + 60)
    r.feed("online", "on", T0 + 3000)
    r.feed("online", "off", T0 + 3060)
    r.at(T0 + 3700)
    assert r.raised() == []
    r.at(T0 + 3060 + 3599)
    assert r.raised() == []
    r.at(T0 + 3060 + 3600)
    assert r.raised() == ["H1"]


def test_h8_subtick_flap_restarts_clock(mods):
    r = Rig(mods)
    r.feed("line_voltage", "210", T0)
    r.at(T0 + 60)
    r.feed("line_voltage", "240", T0 + 300)
    r.feed("line_voltage", "210", T0 + 330)
    r.at(T0 + 700)
    assert r.raised() == []


def test_clear_clock_restarts_on_subtick_blip(mods):
    """A LOW: a raised episode whose condition comes back and goes away
    between two ticks restarts its clear clock at the data time."""
    r = Rig(mods)
    r.feed("filter_remaining", "10", T0)
    r.at(T0 + 1)
    r.feed("filter_remaining", "100", T0 + 2)
    r.at(T0 + 300)                                # clear clock starts
    r.feed("filter_remaining", "9", T0 + 1000)    # blip back (sub-tick)
    r.feed("filter_remaining", "100", T0 + 1100)
    r.at(T0 + 300 + 1800)                         # 1100 s since the blip
    assert r.raised() == ["H6"]
    r.at(T0 + 1100 + 1800)
    assert r.raised() == []


def test_h3_off_on_heat_pump_and_unknown(mods):
    """A-M1: heat pump (or unknown equipment) never pages H3."""
    for hp, cov in ((True, "not_applicable_heat_pump"), (None, "equipment_unknown")):
        r = Rig(mods, heat_pump=hp)
        _heat_call_idu_off(r, T0)
        r.at(T0 + 3600)
        assert r.raised() == [], hp
        assert r.mon.coverage(T0)["Upstairs"]["H3"] == cov


def test_heat_pump_heating_stage_not_mixed_into_cooling(mods):
    """A-M1: ODU staged while the zone heats maps to heat_odu_N, not cool_N."""
    r = Rig(mods, heat_pump=True)
    r.climate_sample(T0, action="heating", temp=66.0, low=70.0, high=76.0)
    r.feed("odu_status", "Stage 1", T0 + 1)
    assert r.mon.systems[SER].stage == "heat_odu_1"
    r.climate_sample(T0 + 100, action="cooling", temp=80.0, low=70.0, high=76.0)
    assert r.mon.systems[SER].stage == "cool_1"


def test_only_resolved_zones_are_watched(mods):
    """A-L1: a zone whose climate resolves no health system is not watched."""
    r = Rig(mods)
    S = mods["hvac_strategy"]
    r.mon._resolve_fn = lambda c: r.he if c == r.climate else S.HealthEntities()
    r.mon.set_zones({r.zone: r.climate, "zone_eco": "climate.eco"})
    r.mon.resolve()
    assert "climate.eco" not in r.mon.watched_entities()
    assert r.climate in r.mon.watched_entities()


def test_h3_and_h9_wording(mods):
    """A-L4: plan wording."""
    r = Rig(mods)
    _heat_call_idu_off(r, T0)
    r.at(T0 + 600)
    assert r.mon.problem_details()[0].endswith("Zone 66 °F, set to 70 °F.")
    r2 = Rig(mods)
    for i in range(4):
        r2.mon.note_short_run(r2.zone, T0 + 600 * i, "heating")
    r2.at(T0 + 1800)
    assert "each run under 5 min" in r2.mon.problem_details()[0]


def test_problems_attribute_is_stable_across_ticks(mods):
    """B-L3: a standing problem does not change the RECORDED attribute."""
    r = Rig(mods)
    r.feed("online", "off", T0)
    r.at(T0 + 3600)
    first = (list(r.mon.problems()), list(r.mon.problem_details()))
    r.at(T0 + 3900)
    assert r.mon.problems() == first[0]
    assert r.mon.problem_details() != first[1]


def test_boot_settle_once_listener_not_on_unsub_list(mods):
    """B-L1 (pre-existing twin): the boot-settle STARTED once-listener is
    not on _unsub_listeners and is dropped when it fires."""
    coord, hass = H.make_coord(mods)
    coord._boot_settle_started_unsub = lambda: None
    coord._on_ha_started_release_boot_settle(None)
    assert coord._boot_settle_started_unsub is None


def test_paused_time_dropped_when_run_restarts(mods):
    """A-H1: when the run restarts, time frozen during an earlier pause is
    not subtracted from the new run (paused_s resets with the anchor)."""
    r = Rig(mods)
    r.feed("line_voltage", "210", T0)
    r.at(T0 + 60)                                  # TRUE, anchor T0
    for t in range(400, 4800, 300):
        r.at(T0 + t, keep_live=False)              # websocket stale -> HOLD
    r.feed("line_voltage", "240", T0 + 4900)
    r.feed("line_voltage", "210", T0 + 4910)       # run restarts
    r.at(T0 + 4910 + 600)
    assert r.raised() == ["H8"]
