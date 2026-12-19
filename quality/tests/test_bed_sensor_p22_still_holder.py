"""BED-SENSOR-P22-STILL-HOLDER-1: the 4 h P22 rule must not drop the bed
sensor during sleep, and a bed can never hold its room forever.

Plan: docs/planning/PLANNING_bed_sensor_p22_still_holder.md (D1-D4, D2b).
Invariants: INV-BED-SLEEP (exempt in the sleep family and for 4 h after the
last sleep-family tick, below the cap), INV-BED-CAP (12 h of wall-clock since
the last OBSERVED `off` excludes in every house state, whatever unavailable /
unknown / restart sequence), INV-BED-NARROW (every non-bed input identical).

Every test drives production code: a REAL ``UniversalRoomCoordinator``
(constructed through its own ``__init__``), the production slice of
``_async_update_data`` that holds the P22 call site (stamp -> persist ->
reset_tick -> ``_p22_stuck_sensor_set`` -> promote -> label / pages; executed,
not grepped), the real ``_stuck_state_payload_provider`` /
``_async_load_stuck_state`` through a fake HA ``Store`` backend (JSON
round-trip), the real ``fan_veto.resolve_sensor_family`` over a scoped
registry fake, and the real ``AutomationHealthSensor`` properties.

Oracles are hand-derived wall-clock times; thresholds are literals (4 h,
12 h, 11.9 h), never the imported constants.

Bug classes guarded: #53 (the cap clock is persisted and read; the display
reads the producer's set), #62 (no source greps), #63 (still holder vs
bed-class: a radar is a still holder and must NOT get the exemption).
"""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
import types
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

import test_occupancy_source_follows_capability as occ
from custom_components.universal_room_automation import sensor as SEN  # noqa: E402

CO = occ.CO
# The stuck-signal helper module the loaded coordinator package uses.
SN = importlib.import_module(
    CO.__name__.rsplit(".", 1)[0] + ".domain_coordinators._stuck_signal_nm"
)
# Imported now, before any test swaps the registry helper modules (it
# imports DeviceInfo from the real device_registry at load time).
importlib.import_module(
    CO.__name__.rsplit(".", 1)[0] + ".domain_coordinators.notification_manager"
)
CONST = occ.CONST
SC = occ.SC
DOMAIN = CONST.DOMAIN

CST = timezone(timedelta(hours=-6))

# Master Bedroom shape (plan §1.2): radars in presence_sensors, the two bed
# `_slow` entities in occupancy_sensors, no motion sensors.
BED_R = "binary_sensor.bed_presence_2bd7b4_bed_occupied_right_slow"
BED_L = "binary_sensor.bed_presence_2bd7b4_bed_occupied_left_slow"
BED_STATUS = "binary_sensor.bed_presence_2bd7b4_status"
ZX = "binary_sensor.master_bedroom_zx_presence"
SCREEK = "binary_sensor.master_bedroom_screek_presence"
INOVELLI = "binary_sensor.master_bedroom_inovelli_occupancy"
# Non-bed fleet for the narrow golden.
ZK = "binary_sensor.study_a_zk_presence"
MS600 = "binary_sensor.media_matter_occupancy"
MS_BIT = "binary_sensor.media_sensor_presence_motion"
ZV = "binary_sensor.upguest_zv_presence_2"
PIR = "binary_sensor.hall_pir_motion"
LD2410 = "binary_sensor.jaya_3_presence"
ESP_OCC = "binary_sensor.other_esp_occupancy"

# entity -> (device_id, model_id, model, device_class, original_device_class)
REG = {
    BED_R: ("bedpresence", None, "BedPresenceMk1", None, "occupancy"),
    BED_L: ("bedpresence", None, "BedPresenceMk1", None, "occupancy"),
    BED_STATUS: ("bedpresence", None, "BedPresenceMk1", None, "connectivity"),
    ZX: ("zx", "ZG-204ZX", "24Ghz millimeter wave and T&H sensor", None, "occupancy"),
    SCREEK: ("screek", None, "Human_Presence_Sensor", None, "occupancy"),
    INOVELLI: ("inov", "VZM32-SN", "mmWave dimmer", None, "occupancy"),
    ZK: ("zk", "ZG-204ZK", "24Ghz human presence sensor", None, "occupancy"),
    MS600: ("ms600", "16897", "Smart Presence Sensor", None, "occupancy"),
    MS_BIT: ("msun", None, "ms600-un", None, "motion"),
    ZV: ("zv", "ZG-204ZV", "Millimeter wave motion detection", None, "occupancy"),
    PIR: ("pir", "SNZB-03P", "Motion sensor", None, "motion"),
    LD2410: ("esp1", None, "esp32-c3-devkitm-1", None, "occupancy"),
    # A board-string ESPHome device that is NOT the bed (never bed-class).
    ESP_OCC: ("esp2", None, "esp32-c3-devkitm-1", None, "occupancy"),
}

MASTER = dict(
    motion=[], presence=[ZX, SCREEK, INOVELLI], occupancy=[BED_L, BED_R],
)


# ---------------------------------------------------------------------------
# Fakes (registry, states, Store backend, presence)
# ---------------------------------------------------------------------------

def _install_registry(monkeypatch, reg=None, *, raise_on=None):
    reg = dict(REG if reg is None else reg)

    def _ent(eid):
        if raise_on is not None and eid in raise_on:
            raise RuntimeError("registry exploded")
        row = reg.get(eid)
        if row is None:
            return None
        return types.SimpleNamespace(
            device_id=f"dev::{row[0]}", device_class=row[3],
            original_device_class=row[4],
        )

    devs = {f"dev::{r[0]}": (r[1], r[2]) for r in reg.values()}
    ent_reg = types.SimpleNamespace(async_get=_ent)
    dev_reg = types.SimpleNamespace(
        async_get=lambda did: (
            types.SimpleNamespace(model_id=devs[did][0], model=devs[did][1])
            if did in devs else None
        ),
    )
    er_mod = types.ModuleType("homeassistant.helpers.entity_registry")
    er_mod.async_get = lambda hass: ent_reg
    dr_mod = types.ModuleType("homeassistant.helpers.device_registry")
    dr_mod.async_get = lambda hass: dev_reg
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.entity_registry", er_mod)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.device_registry", dr_mod)
    helpers = sys.modules.get("homeassistant.helpers")
    if helpers is not None:
        monkeypatch.setattr(helpers, "entity_registry", er_mod, raising=False)
        monkeypatch.setattr(helpers, "device_registry", dr_mod, raising=False)


class _St:
    def __init__(self, state, last_changed=None):
        self.state = state
        self.last_changed = last_changed
        self.attributes = {}


class _Disk:
    """In-memory HA Store backend: ``async_delay_save`` keeps the provider
    (HA calls it at flush time); ``flush`` JSON round-trips it to "disk"."""

    def __init__(self):
        self.files: dict = {}
        self.pending: dict = {}
        self.writes = 0
        self.schedules = 0

    def store_cls(self):
        disk = self

        class _Store:
            def __init__(self, hass, version, key):
                self.key = key

            async def async_load(self):
                raw = disk.files.get(self.key)
                return None if raw is None else json.loads(raw)

            def async_delay_save(self, data_func, delay=0):
                disk.pending[self.key] = data_func
                disk.schedules += 1

        return _Store

    def flush(self):
        for key, func in list(self.pending.items()):
            self.files[key] = json.dumps(func())
            self.writes += 1
        self.pending.clear()


class _Presence:
    def __init__(self, house_state=None, settled=True):
        self.house_state = house_state
        self._boot_settle_done = settled


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


_WORLDS: list = []


@pytest.fixture(autouse=True)
def _close_scheduled_tasks():
    """Close any NM coroutine a test did not run (no never-awaited noise)."""
    yield
    for w in _WORLDS:
        w.drain_tasks()
    _WORLDS.clear()


class World:
    """One room coordinator + its states / presence / Store / NM capture."""

    def __init__(self, monkeypatch, *, conf=None, caps=None, disk=None,
                 presence=None, reg=None, raise_on=None, entry_id="E_master",
                 flush_each_tick=False):
        self.mp = monkeypatch
        _install_registry(monkeypatch, reg, raise_on=raise_on)
        from homeassistant.helpers import storage
        self.disk = disk or _Disk()
        monkeypatch.setattr(storage, "Store", self.disk.store_cls())
        self.conf = dict(MASTER if conf is None else conf)
        self.states: dict = {}
        self.presence = presence or _Presence("sleep")
        self.tasks: list = []
        self.caps = caps
        self.entry_id = entry_id
        # True: delayed saves are written after every tick (HA writes a
        # delayed save 60 s after it is scheduled, calling the provider
        # then), so a later change that schedules no save is NOT on disk.
        self.flush_each_tick = flush_each_tick
        self.c = self._build()
        _WORLDS.append(self)

    def _build(self):
        import homeassistant.helpers.frame as _frame
        hass = MagicMock()
        hass.data = {}
        entry = MagicMock()
        data = {
            "room_name": "Master Bedroom", "room_type": "bedroom",
            CONST.CONF_ROOM_NAME: "Master Bedroom",
            CONST.CONF_MOTION_SENSORS: list(self.conf.get("motion", [])),
            CONST.CONF_MMWAVE_SENSORS: list(self.conf.get("presence", [])),
            CONST.CONF_OCCUPANCY_SENSORS: list(self.conf.get("occupancy", [])),
        }
        if self.caps:
            data[CONST.CONF_SENSOR_CAPABILITIES] = dict(self.caps)
        entry.data = data
        entry.options = {}
        entry.entry_id = self.entry_id
        with patch.object(_frame, "report_usage", lambda *a, **k: None):
            c = CO.UniversalRoomCoordinator(hass, entry)
        mgr = types.SimpleNamespace(coordinators={"presence": self.presence})
        hass.data = {DOMAIN: {"coordinator_manager": mgr}}
        hass.states.get = lambda eid: self.states.get(eid)
        hass.config_entries.async_entries = lambda domain=None: []

        def _task(coro):
            self.tasks.append(coro)
            return MagicMock()

        hass.async_create_task = _task
        return c

    # -- lifecycle ------------------------------------------------------
    def restart(self):
        """HA stop (pending delayed saves are written) + a fresh coordinator
        that loads the stuck Store BEFORE its first tick (first refresh)."""
        self.disk.flush()
        self.drain_tasks()
        self.c = self._build()
        _run(self.c._async_load_stuck_state())

    def drain_tasks(self):
        for coro in self.tasks:
            coro.close()
        self.tasks.clear()

    # -- one room tick (production slice) -------------------------------
    def tick(self, now, **readings):
        for eid, st in readings.items():
            if st is None:
                self.states.pop(eid, None)
                continue
            if isinstance(st, _St):
                self.states[eid] = st
                continue
            prev = self.states.get(eid)
            # HA keeps last_changed while the state string is unchanged.
            if prev is None or prev.state != st:
                self.states[eid] = _St(st, now)
        ns = dict(vars(CO))
        ns.update(
            self=self.c, now=now, room_name="Master Bedroom",
            motion_sensors=list(self.conf.get("motion", [])),
            mmwave_sensors=list(self.conf.get("presence", [])),
            occupancy_sensors=list(self.conf.get("occupancy", [])),
        )
        with patch.object(CO.dt_util, "now", return_value=now):
            exec(_P22_SLICE, ns)
        if self.flush_each_tick:
            self.disk.flush()
        return set(self.c._p22_last_tick_set)


_P22_SLICE = occ._slice(
    "        # === Fix #9: Stuck sensor detection (before detection + trigger tracking) ===",
    "        # STUCK-SENSOR-1 D1: reset per-tick exclusion set BEFORE the D2",
)


def _h(x):
    return timedelta(hours=x)


def _m(x):
    return timedelta(minutes=x)


def _s(x):
    return timedelta(seconds=x)


def run(w, start, end, step=_s(30), house=None, **readings):
    """Ticks from ``start`` to ``end`` inclusive; ``house`` (callable t ->
    state or a value) sets the presence house state before each tick.
    Returns the last tick's P22 set."""
    t = start
    last = set()
    while t <= end:
        if house is not None:
            w.presence.house_state = house(t) if callable(house) else house
        last = w.tick(t, **readings)
        t += step
    return last


def p22_has(w, eid):
    return "p22_continuous" in w.c._exclusion_set.clients_for(eid)


D16 = datetime(2026, 12, 16, 0, 0, tzinfo=CST)


def night_house(t):
    """Recorder night (plan §2): home_night 21:00, sleep 22:00, waking 06:00,
    home_day 06:01 (local)."""
    hm = (t.hour, t.minute)
    if hm >= (22, 0) or hm < (6, 0):
        return "sleep"
    if hm == (6, 0):
        return "waking"
    if hm >= (21, 0):
        return "home_night"
    return "home_day"


# ===========================================================================
# D1 — registry class
# ===========================================================================

def test_bed_family_by_registry_model():
    assert SC.family_for_model(None, "BedPresenceMk1") == "bed_pressure"
    # The board string is shared by many ESPHome devices: never a bed key.
    assert SC.family_for_model(None, "esp32-c3-devkitm-1") == "unknown"
    assert SC.family_for_model(None, "esp32-c3") == "unknown"
    assert SC.family_for_model("", "BedPresence") == "unknown"


def test_bed_family_golden_only_bed_changes():
    """Every live (model_id, model) pair keeps its family except the
    BedPresenceMk1 record (and the earlier S3b ms600-un change): a token or
    prefix rule that caught other ESPHome boards turns this RED."""
    from pathlib import Path
    fixture = Path(__file__).parent / "fixtures" / "s3b_live_device_models.json"
    data = json.loads(fixture.read_text())
    changed = {}
    for row in data["pairs"]:
        got = SC.family_for_model(row["model_id"], row["model"])
        if got != row["family_develop"]:
            changed[row["model"]] = got
    assert changed == {"BedPresenceMk1": "bed_pressure", "ms600-un": "generic_radar"}


def _cap(kind, source="conf_list"):
    return SC.SensorCapability(
        kind=kind, trust_class="witness", failure_mode="unknown", source=source,
    )


def test_is_p22_bed_class_matrix():
    occ_cap = _cap("occupancy")
    for fam in ("zigbee_zk_zx", "ld24xx", "generic_radar"):
        assert SC.is_p22_bed_class(occ_cap, fam, "occupancy") is False
        assert SC.is_p22_bed_class(_cap("mmwave"), fam, "occupancy") is False
    assert SC.is_p22_bed_class(occ_cap, "bed_pressure", "occupancy") is True
    assert SC.is_p22_bed_class(occ_cap, "bed_pressure", "connectivity") is False
    assert SC.is_p22_bed_class(occ_cap, "bed_pressure", None) is False
    assert SC.is_p22_bed_class(occ_cap, "unknown", "occupancy") is False
    assert SC.is_p22_bed_class(None, "bed_pressure", "occupancy") is False
    # Override decides: kind bed (on a radar too), kind pir on the bed.
    assert SC.is_p22_bed_class(_cap("bed", "override"), "zigbee_zk_zx", None) is True
    assert SC.is_p22_bed_class(_cap("pir", "override"), "bed_pressure", "occupancy") is False


def test_is_still_holder_bed_family():
    assert SC.is_still_holder(_cap("occupancy"), "bed_pressure") is True
    assert SC.is_still_holder(_cap("occupancy"), "unknown") is False
    # Override still decides both ways.
    assert SC.is_still_holder(_cap("pir", "override"), "bed_pressure") is False
    # Its sole consumer: the bed stays tolerance 0 (not motion class).
    assert SC.is_p22_motion_class(_cap("occupancy"), "bed_pressure") is False


def test_bed_class_resolved_by_registry_not_name(monkeypatch):
    """Coordinator resolver: both `_slow` entities are bed-class, the
    device's connectivity `_status` is not, a radar is not, and a non-bed
    ESPHome board entity is not (no entity-id test anywhere)."""
    w = World(monkeypatch, conf=dict(
        motion=[], presence=[ZX],
        occupancy=[BED_L, BED_R, BED_STATUS, ESP_OCC, "binary_sensor.unregistered"],
    ))
    assert w.c._p22_bed_class(BED_R) is True
    assert w.c._p22_bed_class(BED_L) is True
    assert w.c._p22_bed_class(BED_STATUS) is False
    assert w.c._p22_bed_class(ZX) is False
    assert w.c._p22_bed_class(ESP_OCC) is False
    # A registry miss is "unresolved" (None) and is not cached.
    assert w.c._p22_bed_class("binary_sensor.unregistered") is None
    assert "binary_sensor.unregistered" not in w.c._p22_bed_registry_cache
    # Not a room input at all -> not bed-class.
    assert w.c._p22_bed_class("binary_sensor.elsewhere") is False


# ===========================================================================
# D2 — exemption, house-state gate, cap
# ===========================================================================

@pytest.mark.parametrize("hs", ["sleep", "waking", "home_night"])
def test_p22_bed_exempt_in_sleep_family(monkeypatch, hs):
    w = World(monkeypatch, presence=_Presence(hs))
    t0 = D16 + _h(22)
    run(w, t0, t0 + _h(5), step=_m(5), **{BED_R: "on"})
    assert not p22_has(w, BED_R)
    assert w.c._p22_bed_exempt == {BED_R: t0}
    assert BED_R not in w.c._p22_last_tick_set


@pytest.mark.parametrize("hs", ["home_day", "home_evening", "away", "guest", "unknown"])
def test_p22_bed_excluded_outside_sleep_family(monkeypatch, hs):
    w = World(monkeypatch, presence=_Presence(hs))
    t0 = D16 + _h(8)
    run(w, t0, t0 + _h(3) + _m(59), step=_m(1), **{BED_R: "on"})
    assert not p22_has(w, BED_R)                     # 3:59
    w.tick(t0 + _h(4), **{BED_R: "on"})
    assert p22_has(w, BED_R)                         # 4:00 (>=)
    assert w.c._p22_bed_exempt == {}


def test_p22_bed_house_state_none_not_exempt(monkeypatch):
    w = World(monkeypatch, presence=_Presence(None))
    t0 = D16 + _h(22)
    run(w, t0, t0 + _h(4), step=_m(5), **{BED_R: "on"})
    assert p22_has(w, BED_R)
    assert w.c._p22_bed_exempt == {}
    assert w.c._p22_hold_last_seen is None           # None never stamps


@pytest.mark.parametrize("age,excluded", [
    (_h(11.9), False), (_h(12) - _s(30), False), (_h(12), True),
])
def test_p22_bed_cap_boundary(monkeypatch, age, excluded):
    w = World(monkeypatch, presence=_Presence("sleep"))
    t0 = D16 + _h(20)
    run(w, t0, t0 + age - _m(10), step=_m(10), **{BED_R: "on"})
    w.tick(t0 + age, **{BED_R: "on"})
    assert p22_has(w, BED_R) is excluded
    assert (BED_R in w.c._p22_bed_capped) is excluded


def _sequence(w, t0, *, off_at=None):
    """Plan HIGH-1(d): bed on at t0; unavailable 90 s at t0+3 h; restart at
    t0+8 h (two ticks with no state, unavailable 100 s, boot settle, on);
    unavailable again at t0+11 h. House pinned sleep. Optional single
    `off` tick at ``off_at``."""
    w.presence.house_state = "sleep"
    t = t0
    end = t0 + _h(8)
    while t < end:
        if t0 + _h(3) <= t < t0 + _h(3) + _s(90):
            st = "unavailable"
        elif off_at is not None and off_at <= t < off_at + _s(30):
            st = "off"
        else:
            st = "on"
        w.tick(t, **{BED_R: st})
        t += _s(30)
    # Restart at t0+8 h.
    w.restart()
    w.presence.house_state = None
    w.presence._boot_settle_done = False
    w.tick(t, **{BED_R: None})
    t += _s(30)
    w.tick(t, **{BED_R: None})
    t += _s(30)
    stop = t + _s(100)
    while t < stop:
        w.tick(t, **{BED_R: "unavailable"})
        t += _s(30)
    w.presence._boot_settle_done = True
    w.presence.house_state = "sleep"
    return t


def _continue(w, t, until, t_unavail=None):
    last = None
    while t <= until:
        st = "on"
        if t_unavail is not None and t_unavail <= t < t_unavail + _s(90):
            st = "unavailable"
        w.tick(t, **{BED_R: st})
        last = t
        t += _s(30)
    return last


def test_p22_bed_cap_clock_survives_unavailable_and_restart(monkeypatch):
    w = World(monkeypatch)
    t0 = D16 + _h(20)
    t = _sequence(w, t0)
    _continue(w, t, t0 + _h(11.9), t_unavail=t0 + _h(11))
    assert not p22_has(w, BED_R)                      # held at 11.9 h
    w.tick(t0 + _h(12), **{BED_R: "on"})
    assert p22_has(w, BED_R)                          # 12 h since last off
    assert BED_R in w.c._p22_bed_capped
    names = [getattr(c, "cr_code", None) and c.cr_code.co_name for c in w.tasks]
    assert "_fire_p22_bed_cap_nm" in names
    w.drain_tasks()


def test_p22_bed_cap_clock_saved_when_only_it_changes(monkeypatch):
    """Bug Class #53 on the dirty gate: the bed's class resolves late (a
    registry error for the first 10 min), so its cap clock is set on a tick
    where nothing else persisted changes. The snapshot must still schedule
    a save, or a restart + the boot unavailable window loses the clock and
    the 4 h rule restarts. House home_day (no hold stamp)."""
    broken = {BED_R}
    w = World(monkeypatch, presence=_Presence("home_day"), raise_on=broken,
              flush_each_tick=True)
    t0 = D16 + _h(8)
    run(w, t0, t0 + _m(10) - _s(30), **{BED_R: "on"})
    assert w.c._p22_bed_cap_since == {}
    broken.clear()                                   # registry heals
    run(w, t0 + _m(10), t0 + _h(1), **{BED_R: "on"})
    assert w.c._p22_bed_cap_since == {BED_R: t0 + _m(10)}
    w.restart()
    w.presence._boot_settle_done = False
    w.presence.house_state = None
    t = t0 + _h(1) + _s(30)
    while t < t0 + _h(1) + _s(130):
        w.tick(t, **{BED_R: "unavailable"})
        t += _s(30)
    w.presence._boot_settle_done = True
    w.presence.house_state = "home_day"
    run(w, t, t0 + _m(10) + _h(4) - _s(30), **{BED_R: "on"})
    assert not p22_has(w, BED_R)
    w.tick(t0 + _m(10) + _h(4), **{BED_R: "on"})
    assert p22_has(w, BED_R)                         # 4 h on the cap clock


def test_p22_bed_cap_clock_reset_only_by_off(monkeypatch):
    """Same sequence with one real `off` at t0+6 h: excluded at
    t0+6 h+12 h (+ the off tick), not before."""
    w = World(monkeypatch)
    t0 = D16 + _h(20)
    off_at = t0 + _h(6)
    t = _sequence(w, t0, off_at=off_at)
    restart_on = off_at + _s(30)          # first `on` after the off tick
    _continue(w, t, restart_on + _h(12) - _s(30))
    assert not p22_has(w, BED_R)
    w.tick(restart_on + _h(12), **{BED_R: "on"})
    assert p22_has(w, BED_R)


def test_p22_bed_reconnects_never_hold_past_cap(monkeypatch):
    """ESPHome reconnects every 3 h (unavailable 90 s), no restart. House
    pinned sleep: excluded at 12 h, never later. House None: excluded at 4 h
    (None is not exempt; the 4 h rule reads the cap clock)."""
    for hs, at in (("sleep", _h(12)), (None, _h(4))):
        w = World(monkeypatch, presence=_Presence(hs))
        t0 = D16 + _h(20)
        t = t0
        first = None
        while t <= t0 + _h(13):
            # Reconnects at 2:40, 5:40, 8:40, 11:40 (90 s each).
            dt = (t - t0) + _m(20)
            off = dt >= _h(3) and (dt % _h(3)) < _s(90)
            w.tick(t, **{BED_R: "unavailable" if off else "on"})
            if first is None and p22_has(w, BED_R):
                first = t - t0
            t += _s(30)
        assert first == at, (hs, first)
        w.drain_tasks()


def test_p22_radar_unchanged_in_sleep(monkeypatch):
    """A still-holder RADAR is not bed-class: excluded at 4 h in sleep as on
    develop, and it gets no cap clock (discriminates `is_still_holder`)."""
    w = World(monkeypatch, presence=_Presence("sleep"))
    t0 = D16 + _h(22)
    run(w, t0, t0 + _h(4) - _s(30), **{ZX: "on", BED_R: "on"})
    assert not p22_has(w, ZX)
    w.tick(t0 + _h(4), **{ZX: "on", BED_R: "on"})
    assert p22_has(w, ZX)
    assert not p22_has(w, BED_R)
    assert set(w.c._p22_bed_cap_since) == {BED_R}


def test_p22_bed_cap_kill_switch(monkeypatch):
    # Cap 0 and cap 3 h (< 4 h): the bed is excluded at 4 h in sleep.
    for cap in (0.0, 3.0):
        monkeypatch.setattr(CONST, "STUCK_P22_BED_MAX_HOURS", cap)
        w = World(monkeypatch, presence=_Presence("sleep"))
        t0 = D16 + _h(22)
        run(w, t0, t0 + _h(4), step=_m(5), **{BED_R: "on"})
        assert p22_has(w, BED_R), cap
        assert w.c._p22_bed_capped == set()
    # No cap-clock effect: an unavailable reset at 1 h moves the exclusion
    # to 1 h 1.5 min + 4 h, exactly as develop.
    monkeypatch.setattr(CONST, "STUCK_P22_BED_MAX_HOURS", 3.0)
    w = World(monkeypatch, presence=_Presence("home_day"))
    t0 = D16 + _h(8)
    t = t0
    while t <= t0 + _h(4, ) + _m(30):
        st = "unavailable" if t0 + _h(1) <= t < t0 + _h(1) + _s(90) else "on"
        w.tick(t, **{BED_R: st})
        t += _s(30)
    assert not p22_has(w, BED_R)
    # Comparand is the INSTANCE threshold: instance 13 h, const 4 h, cap 12 h
    # -> kill switch -> plain P22 at 13 h, so at 12.5 h not excluded.
    monkeypatch.setattr(CONST, "STUCK_P22_BED_MAX_HOURS", 12.0)
    w = World(monkeypatch, presence=_Presence("sleep"))
    w.c._stuck_sensor_hours = 13.0
    t0 = D16 + _h(20)
    run(w, t0, t0 + _h(12.5), step=_m(10), **{BED_R: "on"})
    assert not p22_has(w, BED_R)
    assert w.c._p22_bed_capped == set()


def test_p22_bed_fail_closed_on_error(monkeypatch):
    """A registry exception during class resolution: not bed-class, so the
    bed keeps today's answer (excluded at 4 h in sleep)."""
    w = World(monkeypatch, presence=_Presence("sleep"), raise_on={BED_R})
    t0 = D16 + _h(22)
    run(w, t0, t0 + _h(4), step=_m(5), **{BED_R: "on"})
    assert p22_has(w, BED_R)
    assert w.c._p22_bed_exempt == {}


def test_p22_bed_exempt_dutycycle_not_promoted(monkeypatch):
    """Plan LOW-3: an exempt bed falls through to the duty-cycle loop and is
    NOT promoted (Master Bedroom has no corroborator), with house sleep and
    with house None (where `_d2_house_state_allows` fails OPEN)."""
    for hs in ("sleep", None):
        w = World(monkeypatch, presence=_Presence(hs))
        integ = MagicMock()
        integ.data = {
            CONST.CONF_ENTRY_TYPE: CONST.ENTRY_TYPE_INTEGRATION,
            CONST.CONF_STUCK_SENSOR_DUTYCYCLE_MIN_TICKS: 3,
        }
        integ.options = {}
        w.c.hass.config_entries.async_entries = lambda domain=None: [integ]
        t0 = D16 + _h(22)
        t = t0
        dc_seen = False
        while t <= t0 + _h(4) + _m(5):
            p22 = w.tick(t, **{BED_R: "on"})
            dc = w.c._detect_duty_cycle_stuck(
                now=t, motion_sensors=[], mmwave_sensors=MASTER["presence"],
                occupancy_sensors=MASTER["occupancy"], room_name="Master Bedroom",
            )
            for s in dc:
                if s in p22:
                    continue
                dc_seen = dc_seen or s == BED_R
                assert w.c._promote_dutycycle_to_exclusion(s, t) is False
            t += _m(5)
        assert dc_seen, hs
        if hs == "sleep":
            assert BED_R not in w.c._p22_last_tick_set
        w.drain_tasks()


NON_BED = [ZX, SCREEK, INOVELLI, ZK, MS600, MS_BIT, ZV, PIR, LD2410, ESP_OCC]


def _develop_oracle(on_since, now, seen, settled, thr=4.0):
    """The develop P22 rule, written independently: run age >= 4 h AND boot
    settled AND seen live-on since boot."""
    return {
        s for s, since in on_since.items()
        if (now - since).total_seconds() >= thr * 3600 and settled and s in seen
    }


def test_p22_non_bed_byte_identical_golden(monkeypatch):
    """A recorded tick sequence over the non-bed fleet (radars, ZV, PIR,
    ESPHome boards), every house state incl. None, with a bed in the same
    room: each tick's P22 set restricted to non-bed inputs equals the develop
    rule, and no non-bed input ever gets a cap clock or an exemption."""
    conf = dict(motion=[ZV, PIR, MS_BIT], presence=[ZX, SCREEK, INOVELLI, ZK, LD2410],
                occupancy=[MS600, ESP_OCC, BED_R])
    w = World(monkeypatch, conf=conf, presence=_Presence("sleep"))
    t0 = D16 + _h(18)
    houses = ["home_evening", "home_night", "sleep", None, "waking", "home_day",
              "away", "guest", "unknown"]
    # Deterministic pattern: each input on except periodic offs.
    period = {e: (i + 2) for i, e in enumerate(NON_BED)}
    on_since: dict = {}
    off_start: dict = {}
    seen: set = set()
    motion_class = {ZV, PIR}   # S1 off-gap tolerance 10 s (develop rule)
    t = t0
    k = 0
    while t <= t0 + _h(14):
        w.presence.house_state = houses[(k // 40) % len(houses)]
        readings = {BED_R: "on"}
        for e in NON_BED:
            hr = int((t - t0).total_seconds() // 3600)
            off = (hr % period[e] == 0) and ((t - t0).total_seconds() % 3600) < 60
            readings[e] = "off" if off else "on"
        got = w.tick(t, **readings)
        # Oracle bookkeeping for tolerance-0 inputs (motion-class ZV / PIR
        # use the S1 tolerance: their 60 s offs exceed 10 s, so same pops).
        for e in NON_BED:
            if readings[e] == "on":
                on_since.setdefault(e, t)
                off_start.pop(e, None)
                seen.add(e)
            elif e in motion_class:
                # Develop S1: the off stretch pops the run once it has
                # lasted >= 10 s (offs here are 60 s, so the run restarts
                # at the next on edge).
                off_start.setdefault(e, t)
                if (t - off_start[e]).total_seconds() >= 10:
                    on_since.pop(e, None)
            else:
                on_since.pop(e, None)
        expect = _develop_oracle(on_since, t, seen, True)
        assert got & set(NON_BED) == expect, (t, w.presence.house_state)
        assert not (set(w.c._p22_bed_cap_since) & set(NON_BED))
        assert not (set(w.c._p22_bed_exempt) & set(NON_BED))
        t += _s(30)
        k += 1
    w.drain_tasks()


# ===========================================================================
# D2b — post-sleep grace
# ===========================================================================

def test_p22_bed_grace_lie_in_held_to_0959_dropped_1001(monkeypatch):
    w = World(monkeypatch)
    start = D16 + _h(23)
    run(w, start, D16 + _h(24 + 9, ) + _m(59), house=night_house, **{BED_R: "on"})
    assert not p22_has(w, BED_R)
    assert BED_R in w.c._p22_bed_exempt                  # held at 09:59
    run(w, D16 + _h(24 + 9) + _m(59) + _s(30), D16 + _h(24 + 10) + _m(1),
        house=night_house, **{BED_R: "on"})
    assert p22_has(w, BED_R)                             # dropped at 10:01
    assert w.c._p22_bed_capped == set()
    names = [c.cr_code.co_name for c in w.tasks]
    assert "_fire_stuck_sensor_nm" in names
    assert "_fire_p22_bed_cap_nm" not in names
    w.drain_tasks()


def test_p22_bed_grace_cap_wins_0900(monkeypatch):
    w = World(monkeypatch)
    start = D16 + _h(21)
    run(w, start, D16 + _h(24 + 8) + _m(59) + _s(30), house=night_house,
        **{BED_R: "on"})
    assert not p22_has(w, BED_R)                         # held 08:59:30
    w.presence.house_state = "home_day"
    w.tick(D16 + _h(24 + 9), **{BED_R: "on"})
    assert p22_has(w, BED_R)                             # 12 h cap at 09:00
    assert BED_R in w.c._p22_bed_capped
    assert "_fire_p22_bed_cap_nm" in [c.cr_code.co_name for c in w.tasks]
    w.drain_tasks()


def test_p22_bed_stuck_home_day_after_restart_excluded(monkeypatch):
    """Bed on since 07:00 (after the house woke), last hold tick 06:00:30.
    Restart at 14:00, unavailable 100 s, then on: excluded at the first live
    check after boot settle (grace ended ~10:00:30, cap-clock age 7 h >= 4 h).
    Develop would have held it ~4 h more (run clock reset by the restart)."""
    w = World(monkeypatch)
    run(w, D16 + _h(5), D16 + _h(6) + _m(59) + _s(30), house=night_house,
        **{BED_R: "off"})
    run(w, D16 + _h(7), D16 + _h(14) - _s(30), house=night_house,
        **{BED_R: "on"})
    w.restart()
    w.presence._boot_settle_done = False
    w.presence.house_state = None
    t = D16 + _h(14)
    while t < D16 + _h(14) + _s(100):
        w.tick(t, **{BED_R: "unavailable"})
        assert not p22_has(w, BED_R)       # boot guard: not before settle + live on
        t += _s(30)
    assert w.c._p22_bed_cap_since == {BED_R: D16 + _h(7)}
    w.presence._boot_settle_done = True
    w.presence.house_state = "home_day"
    w.tick(t, **{BED_R: "on"})
    assert p22_has(w, BED_R)
    w.drain_tasks()


def test_p22_bed_grace_fail_closed_no_stamp(monkeypatch):
    # (a) a store with no `hold_last_seen` after a restart into home_day.
    w = World(monkeypatch)
    run(w, D16 + _h(2), D16 + _h(7) - _s(30), house=night_house, **{BED_R: "on"})
    w.disk.flush()
    for key, raw in list(w.disk.files.items()):
        d = json.loads(raw)
        d.pop("hold_last_seen", None)
        w.disk.files[key] = json.dumps(d)
    w.disk.pending.clear()
    w.drain_tasks()
    w.c = w._build()
    _run(w.c._async_load_stuck_state())
    w.presence.house_state = "home_day"
    w.tick(D16 + _h(7) + _m(5), **{BED_R: "on"})
    assert w.c._p22_hold_last_seen is None
    assert p22_has(w, BED_R)                 # cap-clock age 5 h, no grace
    # (b) a stored stamp older than 4 h -> no grace.
    w2 = World(monkeypatch)
    run(w2, D16 + _h(1), D16 + _h(2), house="sleep", **{BED_R: "on"})
    run(w2, D16 + _h(2) + _s(30), D16 + _h(7), house="home_day", **{BED_R: "on"})
    assert p22_has(w2, BED_R)                # stamp 02:00 -> grace to 06:00
    # (c) house None at every tick: never stamps, never exempt.
    w3 = World(monkeypatch, presence=_Presence(None))
    run(w3, D16, D16 + _h(4), step=_m(5), **{BED_R: "on"})
    assert w3.c._p22_hold_last_seen is None and p22_has(w3, BED_R)
    for x in (w, w2, w3):
        x.drain_tasks()


def test_p22_bed_grace_restart_does_not_extend(monkeypatch):
    """Lie-in with a restart at 08:00 (after waking): the restored stamp keeps
    the grace on the real transition: held at 09:59, dropped at 10:01."""
    w = World(monkeypatch)
    run(w, D16 + _h(23), D16 + _h(24 + 8) - _s(30), house=night_house,
        **{BED_R: "on"})
    w.restart()
    w.presence._boot_settle_done = False
    w.presence.house_state = None
    t = D16 + _h(24 + 8)
    while t < D16 + _h(24 + 8) + _s(100):
        w.tick(t, **{BED_R: "unavailable"})
        t += _s(30)
    w.presence._boot_settle_done = True
    run(w, t, D16 + _h(24 + 9) + _m(59), house="home_day", **{BED_R: "on"})
    assert not p22_has(w, BED_R)
    run(w, D16 + _h(24 + 9) + _m(59) + _s(30), D16 + _h(24 + 10) + _m(1),
        house="home_day", **{BED_R: "on"})
    assert p22_has(w, BED_R)
    w.drain_tasks()


def test_p22_hold_last_seen_persisted(monkeypatch):
    """Payload carries the exact stamp and the cap clock; restore reads
    both; the dirty gate saves a stamp that moved with nothing else."""
    w = World(monkeypatch)
    run(w, D16 + _h(22), D16 + _h(22) + _m(5), house="sleep", **{BED_R: "on"})
    w.disk.flush()
    # 20 more minutes of sleep ticks, bed steady on: only the stamp moves.
    run(w, D16 + _h(22) + _m(5) + _s(30), D16 + _h(22) + _m(25), house="sleep",
        **{BED_R: "on"})
    w.disk.flush()
    raw = json.loads(next(iter(w.disk.files.values())))
    assert raw["hold_last_seen"] == (D16 + _h(22) + _m(25)).isoformat()
    assert raw["bed_cap_since"] == {BED_R: (D16 + _h(22)).isoformat()}
    w.drain_tasks()
    w.c = w._build()
    _run(w.c._async_load_stuck_state())
    assert w.c._p22_hold_last_seen == D16 + _h(22) + _m(25)
    assert w.c._p22_bed_cap_since == {BED_R: D16 + _h(22)}


# ===========================================================================
# D3 — cap trip-wire page
# ===========================================================================

def _run_pages(w, monkeypatch, today):
    """Run the scheduled NM coroutines through the REAL fire_stuck_signal
    with a recording NM and DB; returns (nm calls, anomaly rows)."""
    sn = SN
    calls, rows = [], []

    class _NM:
        async def async_notify(self, **kw):
            calls.append(kw)
            return True

    class _DB:
        async def save_anomaly_event(self, ev):
            rows.append(ev)

    w.c.hass.data[DOMAIN]["notification_manager"] = _NM()
    w.c.hass.data[DOMAIN]["database"] = _DB()
    with patch.object(sn.dt_util, "now", return_value=today):
        for coro in w.tasks:
            _run(coro)
    w.tasks.clear()
    return calls, rows


def test_p22_bed_cap_pages_once_per_day(monkeypatch):
    sn = SN
    sn.reset_latches_for_tests()
    try:
        w = World(monkeypatch, presence=_Presence("sleep"))
        t0 = D16 + _h(10)
        run(w, t0, t0 + _h(12), step=_m(10), **{BED_R: "on"})
        calls, rows = _run_pages(w, monkeypatch, t0 + _h(12))
        cap_calls = [c for c in calls if c["location"] == "p22_bed_cap"]
        assert len(cap_calls) == 1
        assert cap_calls[0]["severity"].name == "HIGH"
        assert [r.type for r in rows].count("p22_bed_cap") == 1
        # Next tick: none.
        w.tick(t0 + _h(12) + _m(10), **{BED_R: "on"})
        calls, rows = _run_pages(w, monkeypatch, t0 + _h(12) + _m(10))
        assert [c for c in calls if c["location"] == "p22_bed_cap"] == []
        # Next local day, run still on: one more.
        nd = D16 + _h(24 + 0) + _m(5)
        run(w, t0 + _h(12) + _m(20), nd, step=_m(10), **{BED_R: "on"})
        calls, rows = _run_pages(w, monkeypatch, nd)
        assert len([c for c in calls if c["location"] == "p22_bed_cap"]) == 1
    finally:
        sn.reset_latches_for_tests()


def test_p22_bed_daytime_exclusion_not_cap_page(monkeypatch):
    sn = SN
    sn.reset_latches_for_tests()
    try:
        w = World(monkeypatch, presence=_Presence("home_day"))
        t0 = D16 + _h(8)
        run(w, t0, t0 + _h(5), step=_m(10), **{BED_R: "on"})
        assert p22_has(w, BED_R)
        calls, _rows = _run_pages(w, monkeypatch, t0 + _h(5))
        kinds = {c["location"] for c in calls}
        assert kinds == {"continuous"}
    finally:
        sn.reset_latches_for_tests()


# ===========================================================================
# D4 — display reads the producer's per-tick set
# ===========================================================================

def _health(w, now):
    sen = SEN
    ent = object.__new__(sen.AutomationHealthSensor)
    ent.coordinator = w.c
    ent.hass = MagicMock()
    with patch.object(sen.dt_util, "now", return_value=now):
        return ent.native_value, dict(ent.extra_state_attributes or {})


def _health_ready(w):
    c = w.c
    c._failsafe_fired = False
    c.data = {"occupied": True}
    c._occupancy_first_detected = None
    c._all_sensors_unavailable_since = None
    c._became_occupied_time = None
    c.automation = None


def test_automation_health_hides_exempt_bed(monkeypatch):
    w = World(monkeypatch, presence=_Presence("sleep"))
    _health_ready(w)
    t0 = D16 + _h(22)
    run(w, t0, t0 + _h(5), step=_m(5), **{BED_R: "on"})
    state, attrs = _health(w, t0 + _h(5))
    assert state != "stuck_sensor"
    assert attrs["stuck_sensors"] == []
    assert attrs["p22_bed_exempt"] == [
        {"entity_id": BED_R, "on_since": t0.isoformat()},
    ]
    # Stale case: the bed reads off next tick -> the exemption list empties.
    w.tick(t0 + _h(5) + _s(30), **{BED_R: "off"})
    _state, attrs = _health(w, t0 + _h(5) + _s(30))
    assert attrs["p22_bed_exempt"] == []
    w.drain_tasks()


def test_automation_health_still_shows_stuck_radar(monkeypatch):
    w = World(monkeypatch, presence=_Presence("sleep"))
    _health_ready(w)
    t0 = D16 + _h(22)
    run(w, t0, t0 + _h(5), step=_m(5), **{BED_R: "on", ZX: "on"})
    state, attrs = _health(w, t0 + _h(5))
    assert state == "stuck_sensor"
    assert [e["entity_id"] for e in attrs["stuck_sensors"]] == [ZX]
    assert attrs["stuck_sensor_count"] == 1
    w.drain_tasks()


def test_automation_health_reads_producer_set_parity(monkeypatch):
    """Two cases where the old wall-clock re-derivation disagreed with the
    producer: exactly 4 h (`>=`) shows stuck; past 4 h before boot settle
    does not."""
    w = World(monkeypatch, presence=_Presence("home_day"))
    _health_ready(w)
    t0 = D16 + _h(8)
    run(w, t0, t0 + _h(4), step=_m(10), **{ZX: "on"})
    state, attrs = _health(w, t0 + _h(4))
    assert state == "stuck_sensor"
    assert attrs["stuck_sensors"] == [{"entity_id": ZX, "on_since": t0.isoformat()}]
    w2 = World(monkeypatch, presence=_Presence("home_day", settled=False))
    _health_ready(w2)
    run(w2, t0, t0 + _h(5), step=_m(10), **{ZX: "on"})
    state, attrs = _health(w2, t0 + _h(5))
    assert state != "stuck_sensor" and attrs["stuck_sensors"] == []
    for x in (w, w2):
        x.drain_tasks()


def test_automation_health_shows_cap_added_bed(monkeypatch):
    """P22 run clock reset by an unavailable tick at 11 h; the cap adds the
    bed at 12 h and the sensor shows the cap-clock start."""
    w = World(monkeypatch, presence=_Presence("sleep"))
    _health_ready(w)
    t0 = D16 + _h(20)
    _continue(w, t0, t0 + _h(12), t_unavail=t0 + _h(11))
    assert BED_R in w.c._p22_bed_capped
    state, attrs = _health(w, t0 + _h(12))
    assert state == "stuck_sensor"
    assert attrs["stuck_sensors"] == [{"entity_id": BED_R, "on_since": t0.isoformat()}]
    w.drain_tasks()


# ===========================================================================
# Fix-up (reviews A / B / C, 2026-12-19)
# ===========================================================================

UNREG = "binary_sensor.unregistered_bed_pad"


def _task_names(w):
    return [c.cr_code.co_name for c in w.tasks]


def test_p22_bed_cap_single_high_page_and_latch(monkeypatch):
    """A-L1 + M5: across several capped ticks exactly ONE task is scheduled,
    the HIGH cap page (no MEDIUM continuous page); the coordinator latch
    clears at the local day rollover and the cap pages once more."""
    w = World(monkeypatch, presence=_Presence("sleep"))
    t0 = D16 + _h(10)
    run(w, t0, t0 + _h(12) + _m(30), step=_m(10), **{BED_R: "on"})
    assert BED_R in w.c._p22_bed_capped
    assert _task_names(w) == ["_fire_p22_bed_cap_nm"]
    assert w.c._stuck_sensor_kinds[BED_R] == "continuous"
    run(w, t0 + _h(12) + _m(40), D16 + _h(24) - _m(10), step=_m(10), **{BED_R: "on"})
    assert _task_names(w) == ["_fire_p22_bed_cap_nm"]
    w.tick(D16 + _h(24) + _m(5), **{BED_R: "on"})
    assert _task_names(w) == ["_fire_p22_bed_cap_nm", "_fire_p22_bed_cap_nm"]


def test_p22_bed_exempt_in_grace_never_dutycycle_promoted(monkeypatch):
    """B-M1: a bed room WITH a motion corroborator (PIR off for hours), in
    the post-sleep grace (house home_day), bed on-ratio 100 %: the exempt
    bed is not promoted, while the same predicates pass for a non-exempt
    name (control)."""
    conf = dict(motion=[PIR], presence=[ZX], occupancy=[BED_R])
    w = World(monkeypatch, conf=conf)
    integ = MagicMock()
    integ.data = {
        CONST.CONF_ENTRY_TYPE: CONST.ENTRY_TYPE_INTEGRATION,
        CONST.CONF_STUCK_SENSOR_DUTYCYCLE_MIN_TICKS: 3,
    }
    integ.options = {}
    w.c.hass.config_entries.async_entries = lambda domain=None: [integ]
    t = D16 + _h(1)
    flagged = False
    while t <= D16 + _h(7):
        w.presence.house_state = night_house(t)
        w.tick(t, **{BED_R: "on", PIR: "off", ZX: "off"})
        dc = w.c._detect_duty_cycle_stuck(
            now=t, motion_sensors=[PIR], mmwave_sensors=[ZX],
            occupancy_sensors=[BED_R], room_name="Master Bedroom",
        )
        if t >= D16 + _h(6) + _m(30):
            assert w.presence.house_state == "home_day"
            assert BED_R in w.c._p22_bed_exempt
            flagged = flagged or BED_R in dc
            assert w.c._promote_dutycycle_to_exclusion(BED_R, t) is False
            assert w.c._promote_dutycycle_to_exclusion("binary_sensor.x", t) is True
        t += _m(5)
    assert flagged


def test_p22_persist_quantum_bounds_store_saves(monkeypatch):
    """M1: during sleep with the bed steady on, only the hold stamp moves;
    the dirty gate floors it to 300 s, so ticks inside one quantum schedule
    no save and crossing the boundary schedules exactly one."""
    w = World(monkeypatch, presence=_Presence("sleep"))
    # The save is scheduled before this tick's P22 evaluation, so a tick
    # sees the stamp written by the previous tick.
    run(w, D16 + _h(22), D16 + _h(22) + _m(10) + _s(30), **{BED_R: "on"})
    before = w.disk.schedules
    run(w, D16 + _h(22) + _m(11), D16 + _h(22) + _m(15), **{BED_R: "on"})
    assert w.disk.schedules == before              # 9 ticks inside one quantum
    w.tick(D16 + _h(22) + _m(15) + _s(30), **{BED_R: "on"})
    assert w.disk.schedules == before + 1          # boundary crossed (22:15:00 stamp)


def test_p22_bed_override_on_unregistered_entity(monkeypatch):
    """M2 / C-M2: an explicit `kind: bed` override is honoured with no
    registry entry at all."""
    w = World(monkeypatch, conf=dict(motion=[], presence=[], occupancy=[UNREG]),
              caps={UNREG: {"kind": "bed"}}, presence=_Presence("sleep"))
    assert w.c._p22_bed_class(UNREG) is True
    t0 = D16 + _h(22)
    run(w, t0, t0 + _h(5), step=_m(5), **{UNREG: "on"})
    assert not p22_has(w, UNREG)
    assert w.c._p22_bed_cap_since == {UNREG: t0}


def test_p22_bed_class_error_mid_run_keeps_clock(monkeypatch):
    """M2: class resolution erroring mid-run (clock already set) keeps the
    clock; after the registry heals the cap counts from the original start."""
    broken: set = set()
    w = World(monkeypatch, presence=_Presence("sleep"), raise_on=broken)
    t0 = D16 + _h(20)
    run(w, t0, t0 + _h(1), step=_m(10), **{BED_R: "on"})
    broken.add(BED_R)
    w.c._p22_bed_registry_cache.clear()      # force a fresh (failing) lookup
    run(w, t0 + _h(1) + _m(10), t0 + _h(2), step=_m(10), **{BED_R: "on"})
    assert w.c._p22_bed_cap_since == {BED_R: t0}
    broken.clear()
    run(w, t0 + _h(2) + _m(10), t0 + _h(12), step=_m(10), **{BED_R: "on"})
    assert BED_R in w.c._p22_bed_capped


def test_p22_bed_upgrade_store_without_cap_clock(monkeypatch):
    """M3: a Store written before this cycle (no bed_cap_since) with a run
    clock 11 h old: the cap still fires within 1 h of the restart."""
    disk = _Disk()
    restart_at = D16 + _h(7)
    disk.files["stuck_state_E_master"] = json.dumps({
        "sensor_on_since": {BED_R: (restart_at - _h(11)).isoformat()},
        "stuck_sensor_fired": [], "stuck_excluded_fired": [],
        "fired_date": "2026-12-15",
    })
    w = World(monkeypatch, disk=disk, presence=_Presence("sleep"))
    _run(w.c._async_load_stuck_state())
    run(w, restart_at, restart_at + _h(1), step=_m(5), **{BED_R: "on"})
    assert BED_R in w.c._p22_bed_capped


def test_p22_bed_clock_pruned_when_removed_or_reclassified(monkeypatch):
    """M4: an input removed from the room lists, or reclassified (override
    `kind: pir`), loses its cap clock and it leaves the payload."""
    for how in ("removed", "reclassified"):
        w = World(monkeypatch, presence=_Presence("sleep"))
        t0 = D16 + _h(22)
        run(w, t0, t0 + _m(10), step=_m(5), **{BED_R: "on", BED_L: "on"})
        assert set(w.c._p22_bed_cap_since) == {BED_R, BED_L}
        if how == "removed":
            w.c.entry.data[CONST.CONF_OCCUPANCY_SENSORS] = [BED_L]
            w.conf["occupancy"] = [BED_L]
        else:
            w.c.entry.data[CONST.CONF_SENSOR_CAPABILITIES] = {BED_R: {"kind": "pir"}}
        w.tick(t0 + _m(15), **{BED_R: "on", BED_L: "on"})
        w.disk.flush()
        payload = json.loads(w.disk.files["stuck_state_E_master"])
        assert set(payload["bed_cap_since"]) == {BED_L}, how


def test_p22_bed_rule_error_fails_to_plain_p22(monkeypatch):
    """M6: an exception inside the bed rule returns the plain P22 set with
    empty exempt / capped / start."""
    w = World(monkeypatch, presence=_Presence("sleep"))
    t0 = D16 + _h(22)
    run(w, t0, t0 + _h(4) - _m(5), step=_m(5), **{BED_R: "on"})

    def _boom(_s):
        raise RuntimeError("state read exploded")

    # Raises inside the per-bed loop, after its run start was recorded.
    w.c._p22_reads_on = _boom
    got = w.tick(t0 + _h(4), **{BED_R: "on"})
    assert got == {BED_R}
    assert w.c._p22_bed_exempt == {} and w.c._p22_bed_capped == set()
    assert w.c._p22_bed_start == {}


def test_p22_future_hold_stamp_gives_no_grace(monkeypatch):
    """M7: a restored hold stamp 1 h in the future gives no grace."""
    disk = _Disk()
    now = D16 + _h(12)
    disk.files["stuck_state_E_master"] = json.dumps({
        "sensor_on_since": {}, "bed_cap_since": {BED_R: (now - _h(5)).isoformat()},
        "hold_last_seen": (now + _h(1)).isoformat(),
        "stuck_sensor_fired": [], "stuck_excluded_fired": [], "fired_date": "x",
    })
    w = World(monkeypatch, disk=disk, presence=_Presence("home_day"))
    _run(w.c._async_load_stuck_state())
    w.tick(now, **{BED_R: "on"})
    assert p22_has(w, BED_R)


def test_p22_cap_page_hours_use_cap_aware_start(monkeypatch):
    """M8: run clock reset by an unavailable tick at 11 h; the cap page
    reports 12 h (cap-aware start), not ~1 h."""
    w = World(monkeypatch, presence=_Presence("sleep"))
    t0 = D16 + _h(20)
    _continue(w, t0, t0 + _h(12), t_unavail=t0 + _h(11))
    caps = [c for c in w.tasks if c.cr_code.co_name == "_fire_p22_bed_cap_nm"]
    assert len(caps) == 1
    assert abs(caps[0].cr_frame.f_locals["hours"] - 12.0) < 0.01


def test_p22_kill_switch_at_cap_equal_threshold(monkeypatch):
    """M9: cap == threshold (4.0) is the kill switch: excluded at 4 h in
    sleep, no exemption."""
    monkeypatch.setattr(CONST, "STUCK_P22_BED_MAX_HOURS", 4.0)
    w = World(monkeypatch, presence=_Presence("sleep"))
    t0 = D16 + _h(22)
    run(w, t0, t0 + _h(4), step=_m(5), **{BED_R: "on"})
    assert p22_has(w, BED_R)
    assert w.c._p22_bed_exempt == {}
    assert w.c._p22_bed_capped == set()      # killed: no cap additions


def test_p22_stale_capped_does_not_repage(monkeypatch):
    """M10: after a capped tick the bed goes off and on again and reaches
    the plain 4 h rule in home_day; the cap set is per tick, so no cap
    page (only the continuous one)."""
    w = World(monkeypatch, presence=_Presence("sleep"))
    t0 = D16 + _h(20)
    run(w, t0, t0 + _h(12), step=_m(10), **{BED_R: "on"})
    assert BED_R in w.c._p22_bed_capped
    w.drain_tasks()
    w.tick(t0 + _h(12) + _m(5), **{BED_R: "off"})
    w.c._stuck_sensor_fired.clear()
    w.presence.house_state = "home_day"
    run(w, t0 + _h(12) + _m(10), t0 + _h(16) + _m(10), step=_m(10), **{BED_R: "on"})
    assert p22_has(w, BED_R)
    assert w.c._p22_bed_capped == set()
    assert _task_names(w) == ["_fire_stuck_sensor_nm"]
