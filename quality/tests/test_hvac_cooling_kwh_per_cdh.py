"""HVAC-HEALTH-ANOMALY D3 — weather-normalised cooling energy per zone.

Plan name `cooling_kwh_per_cdh`; built as `cooling_wh_per_cdh` (value in Wh
per cooling degree-hour) because MetricBaseline floors the std at 0.1 and the
kWh/CDH std is 0.015 (§2.5): in kWh the metric could never fire.

Drives the REAL HVACCoordinator methods (`_async_cooling_wh_per_cdh`,
`_schedule_cooling_wh_per_cdh`, `_setup_diagnostics`, `_run_decision_cycle`)
on the W1-B harness with a REAL AnomalyDetector. Only the recorder executor
read (`_cdh_read_statistics`) is replaced by a fake that serves hourly rows
from the D0 fixture (or synthetic rows) and records the `units=` it was
asked for.
"""
from __future__ import annotations

import asyncio
import importlib
import json
import os
import statistics
import sys
import types
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("homeassistant.helpers.storage")

_HERE = os.path.dirname(__file__)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import _w1b_harness as H  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "hvac_health_probe_2026_12.json"
_P = "custom_components.universal_room_automation.domain_coordinators."
TZ = ZoneInfo("America/Chicago")
METRIC = "cooling_wh_per_cdh"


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
    m["diag"] = importlib.import_module(_P + "coordinator_diagnostics")
    return m


@pytest.fixture(autouse=True)
def _local_tz():
    from homeassistant.util import dt as dt_util
    old = dt_util.get_default_time_zone()
    dt_util.set_default_time_zone(TZ)
    try:
        yield
    finally:
        dt_util.set_default_time_zone(old)


class _Mon:
    def __init__(self, temps):
        self.temps = temps
        self.cdh_coverage = {}

    def outdoor_temperature_entity(self, zone_id):
        return self.temps.get(zone_id)


class Stats:
    """Fake `_cdh_read_statistics`: {entity: [(start_ts, value)]}; kind per
    entity is 'mean' or 'change'. Records every call."""

    def __init__(self, series, kinds):
        self.series = series
        self.kinds = kinds
        self.calls: list = []

    async def __call__(self, start, end, ids):
        self.calls.append((start, end, set(ids)))
        s, e = start.timestamp(), end.timestamp()
        return {i: [{"start": t, self.kinds[i]: v} for t, v in self.series.get(i, [])
                    if s <= t < e] for i in ids}


def _rig(mods, zones=("zone_1",), *, load="sensor.ac_load", temp="sensor.outdoor",
         device_class="power", series=None, kinds=None):
    coord, hass = H.make_coord(mods, zones=zones)
    for zid in zones:
        coord._zone_manager._zones[zid].ac_load_sensor = load
    hass.states.async_set(load, "1.0", {"device_class": device_class})
    coord._health_monitor = _Mon({z: temp for z in zones})
    coord._zone_state_store = H.FakeStore()
    det = mods["diag"].AnomalyDetector(
        hass, "hvac", ["short_cycle_rate", "override_frequency", METRIC],
        minimum_samples_by_metric={METRIC: 14},
    )
    coord.anomaly_detector = det
    coord._cdh_declared = True
    st = Stats(series or {}, kinds or {load: "mean", temp: "mean"})
    coord._cdh_read_statistics = st
    return coord, hass, det, st


def _hours(day: date, value_fn):
    start = datetime(day.year, day.month, day.day, tzinfo=TZ)
    out = []
    t = start
    while t.date() == day:
        out.append((t.timestamp(), value_fn(t)))
        t = (t.astimezone(timezone.utc) + timedelta(hours=1)).astimezone(TZ)
    return out


def _synthetic(days, *, kw=1.5, f=80.0, hours=24):
    load, temp = [], []
    for d in days:
        load += _hours(d, lambda t: kw)[:hours]
        temp += _hours(d, lambda t: f)[:hours]
    return {"sensor.ac_load": load, "sensor.outdoor": temp}


# ---------------------------------------------------------------------------
# Seed (fixture) — independent oracle
# ---------------------------------------------------------------------------

def _oracle(fx, zone):
    """Independent derivation from the fixture rows (ZoneInfo local days)."""
    days = defaultdict(lambda: {"kwh": 0.0, "cdh": 0.0, "nk": 0, "nt": 0})
    for ts, v in fx["summer_hourly"][zone]["kw"]:
        d = datetime.fromtimestamp(ts, TZ).date()
        days[d]["kwh"] += v
        days[d]["nk"] += 1
    for ts, v in fx["summer_hourly"][zone]["of"]:
        d = datetime.fromtimestamp(ts, TZ).date()
        days[d]["cdh"] += max(0.0, v - 65.0)
        days[d]["nt"] += 1
    vals = [x["kwh"] * 1000 / x["cdh"] for x in days.values()
            if x["nk"] >= 22 and x["nt"] >= 22 and x["cdh"] >= 40]
    return statistics.mean(vals), statistics.pstdev(vals), len(vals)


def test_seed_matches_fixture(mods):
    fx = json.loads(FIXTURE.read_text())
    plan_mean = {"zone_1": 68.0, "zone_2": 54.0, "zone_3": 37.0}  # §2.5, Wh/CDH
    for zone in ("zone_1", "zone_2", "zone_3"):
        series = {"sensor.ac_load": [tuple(r) for r in fx["summer_hourly"][zone]["kw"]],
                  "sensor.outdoor": [tuple(r) for r in fx["summer_hourly"][zone]["of"]]}
        coord, _hass, det, _st = _rig(mods, series=series)
        asyncio.run(coord._async_cooling_wh_per_cdh("2026-09-17"))
        b = det._peek_baseline(METRIC, "zone_1")
        mean, std, n = _oracle(fx, zone)
        assert b.sample_count == n and n >= 90
        assert b.mean == pytest.approx(mean, rel=1e-9)
        assert b.variance ** 0.5 == pytest.approx(std, rel=1e-6)
        # D0 criterion: within ±5 Wh/CDH (±0.005 kWh/CDH) of the plan §2.5.
        assert abs(b.mean - plan_mean[zone]) <= 5.0, (zone, b.mean)


def test_seed_does_not_count_anomalies_today(mods):
    days = [date(2026, 7, 1) + timedelta(days=i) for i in range(40)]
    series = _synthetic(days)
    # Two wild days late in the seed window (would be z >> 4 once n >= 14).
    series["sensor.ac_load"] += _hours(date(2026, 8, 10), lambda t: 9.0)
    series["sensor.outdoor"] += _hours(date(2026, 8, 10), lambda t: 80.0)
    coord, _hass, det, _st = _rig(mods, series=series)
    asyncio.run(coord._async_cooling_wh_per_cdh("2026-08-13"))
    assert det._peek_baseline(METRIC, "zone_1").sample_count == 41
    assert det._anomalies_today.value == 0
    assert det._active_anomalies == []


def test_seed_window_excludes_pending_day(mods):
    """Seed ends the day BEFORE the day this rollover records; the pending
    day is recorded once, through the z-scored path."""
    days = [date(2026, 7, 1) + timedelta(days=i) for i in range(20)]
    coord, _hass, det, st = _rig(mods, series=_synthetic(days))
    asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-21"))  # rolls 07-20
    seed_end = st.calls[0][1]
    assert seed_end == datetime(2026, 7, 20, tzinfo=TZ)  # exclusive end = 07-19 incl.
    assert st.calls[1][0] == datetime(2026, 7, 20, tzinfo=TZ)
    assert det._peek_baseline(METRIC, "zone_1").sample_count == 20
    assert coord._cdh_last_day == {"zone_1": "2026-07-20"}


def test_restart_mid_day_no_double_emit(mods):
    days = [date(2026, 7, 1) + timedelta(days=i) for i in range(20)]
    coord, _hass, det, st = _rig(mods, series=_synthetic(days))
    asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-21"))
    n = det._peek_baseline(METRIC, "zone_1").sample_count
    saved = coord._zone_state_store.data["__short_cycles_today"]["cdh_last_day"]
    assert saved == {"zone_1": "2026-07-20"}
    # Restart the same day: a fresh coordinator restores the side-key.
    coord2, _h2, det2, st2 = _rig(mods, series=_synthetic(days))
    det2._get_baseline(METRIC, "zone_1").sample_count = n
    coord2._cdh_last_day = dict(saved)
    asyncio.run(coord2._async_cooling_wh_per_cdh("2026-07-21"))
    assert det2._peek_baseline(METRIC, "zone_1").sample_count == n
    assert st2.calls == []


def test_low_cdh_day_skipped(mods):
    days = [date(2026, 7, 1) + timedelta(days=i) for i in range(16)]
    series = _synthetic(days)
    series["sensor.outdoor"] += _hours(date(2026, 7, 17), lambda t: 66.25)  # CDH 30
    series["sensor.ac_load"] += _hours(date(2026, 7, 17), lambda t: 1.0)
    coord, _hass, det, _st = _rig(mods, series=series)
    coord._cdh_last_day = {"zone_1": "2026-07-16"}
    det._get_baseline(METRIC, "zone_1").sample_count = 0
    for v in [75.0] * 16:
        det.seed_observation(METRIC, "zone_1", v)
    asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-18"))
    assert det._peek_baseline(METRIC, "zone_1").sample_count == 16
    assert coord._cdh_last_day == {"zone_1": "2026-07-17"}


def test_cdh_boundary_40(mods):
    """CDH exactly 40 records; 39.96 does not (hardcoded literals)."""
    for f, recorded in ((65.0 + 40 / 24, True), (65.0 + 39.96 / 24, False)):
        d = date(2026, 7, 17)
        coord, _hass, det, _st = _rig(mods, series={
            "sensor.ac_load": _hours(d, lambda t: 1.0),
            "sensor.outdoor": _hours(d, lambda t: f)})
        coord._cdh_last_day = {"zone_1": "2026-07-16"}
        det.seed_observation(METRIC, "zone_1", 1.0)
        asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-18"))
        n = det._peek_baseline(METRIC, "zone_1").sample_count
        assert n == (2 if recorded else 1), f


def test_partial_day_skipped(mods):
    d = date(2026, 7, 17)
    for hours, recorded in ((21, False), (22, True)):
        coord, _hass, det, _st = _rig(mods, series={
            "sensor.ac_load": _hours(d, lambda t: 1.0)[:hours],
            "sensor.outdoor": _hours(d, lambda t: 85.0)})
        coord._cdh_last_day = {"zone_1": "2026-07-16"}
        det.seed_observation(METRIC, "zone_1", 1.0)
        asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-18"))
        assert det._peek_baseline(METRIC, "zone_1").sample_count == (2 if recorded else 1)


def test_value_is_wh_per_cdh(mods):
    """24 h at 1.5 kW and 80 °F: 36 kWh / 360 CDH = 100 Wh/CDH."""
    d = date(2026, 7, 17)
    coord, _hass, det, _st = _rig(mods, series=_synthetic([d]))
    coord._cdh_last_day = {"zone_1": "2026-07-16"}
    asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-18"))
    b = det._peek_baseline(METRIC, "zone_1")
    assert b.sample_count == 1 and b.mean == pytest.approx(100.0)


def test_energy_class_load_sensor(mods):
    """An energy sensor: kWh = Σ hourly `change` (the day's change in sum)."""
    d = date(2026, 7, 17)
    series = _synthetic([d])
    coord, _hass, det, _st = _rig(
        mods, series=series, device_class="energy",
        kinds={"sensor.ac_load": "change", "sensor.outdoor": "mean"})
    coord._cdh_last_day = {"zone_1": "2026-07-16"}
    asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-18"))
    assert det._peek_baseline(METRIC, "zone_1").mean == pytest.approx(100.0)
    # A power sensor's rows carry `mean`, not `change`: read as energy they
    # would give nothing (proves the branch, not a coincidence).
    coord2, _h, det2, _s = _rig(mods, series=series, device_class="power",
                                kinds={"sensor.ac_load": "change", "sensor.outdoor": "mean"})
    coord2._cdh_last_day = {"zone_1": "2026-07-16"}
    asyncio.run(coord2._async_cooling_wh_per_cdh("2026-07-18"))
    assert det2._peek_baseline(METRIC, "zone_1") is None


def test_celsius_install_same_value(mods, monkeypatch):
    """R-M2a: the read asks HA to convert (units=°F / kW / kWh), so a °C or W
    install gives the same value; no hand conversion happens in URA."""
    coord, hass, _det, _st = _rig(mods)
    seen: dict = {}

    class _Inst:
        async def async_add_executor_job(self, fn, *args):
            seen["fn"] = fn
            seen["args"] = args
            return {}

    import homeassistant.components.recorder as rec
    monkeypatch.setattr(rec, "get_instance", lambda _h: _Inst())
    hass.config.components = {"recorder"}
    del coord._cdh_read_statistics  # the REAL reader
    start = datetime(2026, 7, 17, tzinfo=TZ)
    asyncio.run(coord._cdh_read_statistics(start, start + timedelta(days=1), {"a", "b"}))
    from homeassistant.components.recorder.statistics import statistics_during_period
    assert seen["fn"] is statistics_during_period
    _h, s, e, ids, period, units, types_ = seen["args"]
    assert period == "hour" and ids == {"a", "b"}
    assert units == {"temperature": "°F", "power": "kW", "energy": "kWh"}
    assert types_ == {"mean", "change"}


def test_not_declared_without_qualifying_zone(mods, monkeypatch):
    """R-M5: no zone with a load sensor + outdoor temperature → the metric
    is not declared (the sensor can never read `partial` for it)."""
    diag = mods["diag"]
    real = diag.AnomalyDetector
    for load, temp, declared in (("sensor.ac", "sensor.out", True),
                                 ("", "sensor.out", False),
                                 ("sensor.ac", None, False)):
        coord, hass = H.make_coord(mods, zones=("zone_1",))
        coord._zone_manager._zones["zone_1"].ac_load_sensor = load
        hass.states.async_set("sensor.ac", "1.0", {"device_class": "power"})
        coord._health_monitor = _Mon({"zone_1": temp})
        built: dict = {}

        def _cap(*a, **kw):
            det = real(*a, **kw)
            built["det"] = det
            return det
        monkeypatch.setattr(diag, "AnomalyDetector", _cap)
        hass.config_entries.async_entries = lambda *_a: []
        asyncio.run(coord._setup_diagnostics())
        assert (METRIC in built["det"].metric_names) is declared, (load, temp)
        assert coord._cdh_declared is declared
        if declared:
            assert built["det"]._min_samples_for(METRIC) == 14


def test_zone_without_load_sensor_reports_reason(mods):
    coord, hass = H.make_coord(mods, zones=("zone_1", "zone_2", "zone_3"))
    zs = coord._zone_manager._zones
    zs["zone_1"].ac_load_sensor = ""
    zs["zone_2"].ac_load_sensor = "sensor.ac2"
    zs["zone_3"].ac_load_sensor = "sensor.ac3"
    hass.states.async_set("sensor.ac2", "1", {"device_class": "power"})
    hass.states.async_set("sensor.ac3", "1", {"device_class": "current"})
    mon = _Mon({"zone_1": "sensor.o", "zone_2": None, "zone_3": "sensor.o"})
    coord._health_monitor = mon
    assert coord._cdh_inputs() == {}
    assert mon.cdh_coverage == {"zone_1": "no_load_sensor",
                                "zone_2": "no_outdoor_temperature",
                                "zone_3": "load_sensor_unsupported"}


# ---------------------------------------------------------------------------
# Scheduling (R-M1): background task, after start, not under the lock
# ---------------------------------------------------------------------------

def test_stats_read_not_under_decision_lock(mods):
    days = [date(2026, 7, 1) + timedelta(days=i) for i in range(3)]
    coord, hass, _det, st = _rig(mods, series=_synthetic(days))
    hass.is_running = True
    held: list = []
    real = st.__call__

    async def _probe(start, end, ids):
        held.append(coord._decision_cycle_lock.locked())
        return await real(start, end, ids)
    coord._cdh_read_statistics = _probe

    async def _scenario():
        async with coord._decision_cycle_lock:
            coord._schedule_cooling_wh_per_cdh("2026-07-04")
            assert held == []  # scheduled, not awaited inside the tick
        await coord._cdh_task
    asyncio.run(_scenario())
    assert held and not any(held)


def test_waits_for_ha_started(mods):
    coord, hass, _det, _st = _rig(mods)
    hass.is_running = False
    coord._unsub_listeners = []
    coord._schedule_cooling_wh_per_cdh("2026-07-04")
    assert coord._cdh_task is None
    listeners = hass.bus._listeners.get("homeassistant_started") or []
    assert len(listeners) == 1
    ran: list = []
    coord._async_cooling_wh_per_cdh = AsyncMock(side_effect=lambda d: ran.append(d))

    async def _fire():
        listeners[0](None)
        await coord._cdh_task
    asyncio.run(_fire())
    assert ran == ["2026-07-04"]


def test_task_cancelled_at_teardown(mods):
    coord, hass, _det, _st = _rig(mods)
    hass.is_running = True
    gate = asyncio.Event

    async def _scenario():
        blocker = gate()

        async def _never(start, end, ids):
            await blocker.wait()
            return {}
        coord._cdh_read_statistics = _never
        coord._schedule_cooling_wh_per_cdh("2026-07-04")
        task = coord._cdh_task
        await asyncio.sleep(0)
        assert not task.done()
        await coord.async_teardown()
        await asyncio.sleep(0)
        return task
    task = asyncio.run(_scenario())
    assert task.cancelled()


def test_decision_cycle_hinge_schedules_the_task(mods, monkeypatch):
    """Wire-in: the daily hinge in `_run_decision_cycle` schedules the D3
    task for the day being rolled (enclosing-method anchor)."""
    coord, hass, _det, _st = _rig(mods)
    hass.is_running = True
    ran: list = []

    async def _body(day):
        ran.append(day)
    coord._async_cooling_wh_per_cdh = _body
    coord._last_daily_reset = None
    monkeypatch.setattr(mods["hvac_const"], "HVAC_CDH_RECORD_DELAY_S", -10**9)
    coord._startup_audit_done = True
    from test_hvac_health import _heavy_patches
    ps = _heavy_patches(coord)
    for p in ps:
        p.start()
    try:
        async def _go():
            await coord._run_decision_cycle()
            await coord._cdh_task
        asyncio.run(_go())
    finally:
        for p in ps:
            p.stop()
    from homeassistant.util import dt as dt_util
    assert ran == [dt_util.now().date().isoformat()]


def test_record_path_writes_row_for_outlier(mods):
    """A recorded (not seeded) outlier day z-scores and writes one row."""
    d = date(2026, 7, 17)
    coord, _hass, det, _st = _rig(mods, series=_synthetic([d], kw=6.0))
    coord._cdh_last_day = {"zone_1": "2026-07-16"}
    for v in [100.0, 102.0, 98.0, 101.0, 99.0] * 4:
        det.seed_observation(METRIC, "zone_1", v)
    rows: list = []

    async def _store(ev):
        rows.append(ev)
    det.store_event = _store
    asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-18"))
    assert [r.type for r in rows] == ["hvac.cooling_wh_per_cdh"]
    assert rows[0].observed_value == pytest.approx(400.0)
    assert rows[0].payload["zone_id"] == "zone_1"


def test_non_carrier_zone_uses_house_outdoor_temperature(mods):
    """Orchestrator scope addition (portability): a zone whose adapter gives
    no outdoor temperature (ecobee / generic) falls back to the house
    CONF_OUTSIDE_TEMP_SENSOR (the REAL hvac_covers lookup), declares the
    metric and feeds it."""
    d = date(2026, 7, 17)
    series = _synthetic([d])
    series["sensor.house_out"] = series.pop("sensor.outdoor")
    coord, hass, det, _st = _rig(
        mods, series=series,
        kinds={"sensor.ac_load": "mean", "sensor.house_out": "mean"})
    coord._health_monitor = _Mon({})  # adapter resolved no outdoor temperature
    integ = types.SimpleNamespace(
        data={"entry_type": "integration", "outside_temp_sensor": "sensor.house_out"},
        options={})
    hass.config_entries.async_entries = lambda *_a: [integ]
    # A-L3: without a state_class there are no long-term statistics.
    hass.states.async_set("sensor.house_out", "70", {"device_class": "temperature"})
    assert coord._cdh_inputs() == {}
    assert coord._health_monitor.cdh_coverage == {"zone_1": "no_statistics"}
    hass.states.async_set("sensor.house_out", "70", {"device_class": "temperature",
                                                     "state_class": "measurement"})
    assert coord._cdh_inputs() == {
        "zone_1": ("sensor.ac_load", "sensor.house_out", "power")}
    coord._cdh_last_day = {"zone_1": "2026-07-16"}
    asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-18"))
    assert det._peek_baseline(METRIC, "zone_1").mean == pytest.approx(100.0)
    # Neither source → no_outdoor_temperature.
    hass.config_entries.async_entries = lambda *_a: []
    assert coord._cdh_inputs() == {}
    assert coord._health_monitor.cdh_coverage == {"zone_1": "no_outdoor_temperature"}



def test_record_waits_for_last_hour_compile(mods, monkeypatch):
    """A-L2: before midnight + HVAC_CDH_RECORD_DELAY_S the task is not
    started; it is armed with async_call_later and starts when it fires."""
    coord, hass, _det, _st = _rig(mods)
    hass.is_running = True
    from homeassistant.util import dt as dt_util
    today = dt_util.now().date().isoformat()
    monkeypatch.setattr(mods["hvac_const"], "HVAC_CDH_RECORD_DELAY_S", 10**9)
    armed: list = []
    import homeassistant.helpers.event as hev
    monkeypatch.setattr(hev, "async_call_later",
                        lambda h, d, cb: (armed.append((d, cb)), lambda: None)[1])
    ran: list = []

    async def _body(day):
        ran.append(day)
    coord._async_cooling_wh_per_cdh = _body
    coord._schedule_cooling_wh_per_cdh(today)
    assert coord._cdh_task is None and len(armed) == 1 and armed[0][0] > 0
    monkeypatch.setattr(mods["hvac_const"], "HVAC_CDH_RECORD_DELAY_S", -10**9)

    async def _fire():
        armed[0][1](None)
        await coord._cdh_task
    asyncio.run(_fire())
    assert ran == [today]


def test_recent_partial_day_is_retried_not_skipped(mods):
    """A-L2: a recent day with too few hours does not advance cdh_last_day;
    once complete it is recorded."""
    d = date(2026, 7, 17)
    short = {"sensor.ac_load": _hours(d, lambda t: 1.5)[:20],
             "sensor.outdoor": _hours(d, lambda t: 80.0)}
    coord, _hass, det, st = _rig(mods, series=short)
    coord._cdh_last_day = {"zone_1": "2026-07-16"}
    asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-18"))
    assert coord._cdh_last_day == {"zone_1": "2026-07-16"}
    st.series = _synthetic([d])
    asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-18"))
    assert coord._cdh_last_day == {"zone_1": "2026-07-17"}
    assert det._peek_baseline(METRIC, "zone_1").sample_count == 1


def test_old_partial_day_is_skipped(mods):
    d = date(2026, 7, 10)
    series = _synthetic([date(2026, 7, 11) + timedelta(days=i) for i in range(7)])
    series["sensor.ac_load"] += _hours(d, lambda t: 1.5)[:20]
    series["sensor.outdoor"] += _hours(d, lambda t: 80.0)
    coord, _hass, det, _st = _rig(mods, series=series)
    coord._cdh_last_day = {"zone_1": "2026-07-09"}
    asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-18"))
    assert coord._cdh_last_day == {"zone_1": "2026-07-17"}
    assert det._peek_baseline(METRIC, "zone_1").sample_count == 7


def test_no_progress_when_baselines_not_loaded(mods):
    """B-L2: a failed load_baselines this boot → no seed, no cdh_last_day."""
    days = [date(2026, 7, 1) + timedelta(days=i) for i in range(5)]
    coord, _hass, det, st = _rig(mods, series=_synthetic(days))
    det._baselines_loaded = False
    asyncio.run(coord._async_cooling_wh_per_cdh("2026-07-07"))
    assert coord._cdh_last_day == {} and st.calls == []


def test_cdh_once_listener_not_on_unsub_list(mods):
    """B-L1: the STARTED once-listener is kept off _unsub_listeners and
    dropped when it fires."""
    coord, hass, _det, _st = _rig(mods)
    hass.is_running = False
    coord._unsub_listeners = []
    coord._schedule_cooling_wh_per_cdh("2026-07-04")
    assert coord._cdh_wait_unsub is not None
    assert coord._unsub_listeners == []
    coord._async_cooling_wh_per_cdh = AsyncMock()

    async def _fire():
        coord._on_ha_started_cdh(None)
        await coord._cdh_task
    asyncio.run(_fire())
    assert coord._cdh_wait_unsub is None
