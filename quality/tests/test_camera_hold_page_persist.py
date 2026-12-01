"""CAMERA-STREAM-RECOVERY-LOW-MISSING-1: the S2 hold-page latch survives a
restart, so an outage that spans a restart still gets its LOW "streams
again" note.

Live miss (11-20/21): camera paged HIGH, HA restarted mid-outage at 02:27Z,
camera back 03:07Z, no LOW, because the tracker's ``_hold_paged`` and the
stuck-signal notified set were RAM only.

Drives the REAL room tick (``_apply_camera_stream_health_tick`` ->
``_fire_camera_hold_pages``), the REAL ``send_page_and_mark`` /
``fire_stuck_signal_ex`` / ``fire_stuck_signal_recovered`` and the REAL
``HoldPagedStore``; only HA's ``Store`` (in-memory), the NotificationManager
and the NM kill-switch read are faked. A "restart" = a fresh hass + room
coordinator + store object, the module latch flushed
(``reset_latches_for_tests``), the persisted bytes kept.
"""

from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import _provenance_harness  # noqa: F401 — bootstrap homeassistant mocks
from _provenance_harness import make_hass

from custom_components.universal_room_automation.const import (
    CONF_ROOM_NAME,
    DOMAIN,
)
from custom_components.universal_room_automation.coordinator import (
    UniversalRoomCoordinator,
)
from custom_components.universal_room_automation.domain_coordinators import (
    _stuck_signal_nm,
)
from custom_components.universal_room_automation.domain_coordinators import (
    camera_stream_health as csh,
)
from custom_components.universal_room_automation.domain_coordinators.sensor_exclusion import (  # noqa: E501
    SensorExclusionSet,
)

ROOM = "Upstairs Hallway"
PANEL = "binary_sensor.up_hallway_panel_person_occupancy"
PANEL_CAM = "camera.up_hallway_panel"
ZV = "binary_sensor.upstairs_hallway_motion_presence_2"
T0 = datetime(2026, 11, 20, 22, 0, 0)
STORE_KEY = "universal_room_automation.camera_hold_paged"  # literal, not imported


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


class _Registry:
    def __init__(self, entries):
        self._by_id = {e.entity_id: e for e in entries}
        self.entities = self

    def async_get(self, entity_id):
        return self._by_id.get(entity_id)

    def get_entries_for_device_id(self, device_id, include_disabled=False):
        return [e for e in self._by_id.values() if e.device_id == device_id]


def _entry(eid, device_id, platform="frigate"):
    return SimpleNamespace(
        entity_id=eid, device_id=device_id, platform=platform, disabled_by=None,
    )


def _registry(with_panel=True):
    entries = [_entry(ZV, "dev_zv", platform="mqtt")]
    if with_panel:
        entries += [_entry(PANEL, "dev_panel"), _entry(PANEL_CAM, "dev_panel")]
    return _Registry(entries)


def _st(value):
    return SimpleNamespace(state=value, attributes={}, last_changed=None)


class _Disk:
    """The persisted bytes (survive a restart) + an in-memory HA Store."""

    def __init__(self):
        self.files: dict = {}
        self.saves = 0
        self.load_raises = False
        disk = self

        class _Store:
            def __init__(self, hass, version, key):
                self.key = key

            async def async_load(self):
                if disk.load_raises:
                    raise ValueError("corrupt json")
                return copy.deepcopy(disk.files.get(self.key))

            def async_delay_save(self, data_func, delay=0):
                disk.saves += 1
                disk.files[self.key] = copy.deepcopy(data_func())

        self.Store = _Store


class _NM:
    def __init__(self):
        self.sent: list = []

    async def async_notify(self, **kw):
        # Severity may be the real enum or test_stuck_signal_watchdog's
        # string stub (it installs one when it is collected first).
        sev = kw["severity"]
        self.sent.append(
            (str(getattr(sev, "name", sev)).upper(), kw["title"], kw["message"]),
        )
        return True


class _Room:
    """Bare room coordinator: REAL tracker, REAL tick + page + attach methods
    bound from UniversalRoomCoordinator."""

    def __init__(self, nm, registry):
        self.states: dict = {}
        self.tasks: list = []
        self.hass = make_hass()
        self.hass.states.get = lambda eid: self.states.get(eid)
        self.hass.data = {DOMAIN: {"notification_manager": nm}}
        self.hass.async_create_task = lambda coro, *a, **k: (
            self.tasks.append(coro) or MagicMock()
        )
        self.registry = registry
        self.entry = MagicMock()
        self.entry.data = {"room_name": ROOM, CONF_ROOM_NAME: ROOM}
        self.entry.options = {}
        self._exclusion_set = SensorExclusionSet(room_name=ROOM)
        self._camera_stream_health = csh.CameraInputStreamHealth(ROOM)
        self._camera_stream_prev_dead = frozenset()
        self._camera_stream_prev_expired = frozenset()
        self._camera_stream_rechecking = False
        for name in (
            "_apply_camera_stream_health_tick", "_notify_substrate_stream_flips",
            "camera_input_stream_dead", "camera_stream_dead",
            "camera_input_stream_hold_expired", "camera_stream_hold_expired",
            "_camera_override_person_sensors", "_substrate_edge_wants_refresh",
            "_fire_camera_hold_pages", "camera_input_stream_unavailable_held",
            "camera_input_room_quarantined", "_camera_stream_page_policy",
            "_camera_stream_page_key", "_async_attach_camera_hold_store",
        ):
            setattr(self, name, getattr(UniversalRoomCoordinator, name).__get__(self))
        self.hass.data[DOMAIN]["entry_room"] = self

    def _camera_stream_registry(self):
        return self.registry

    def _get_room_area(self):
        return None

    def boot(self):
        _run(self._async_attach_camera_hold_store())

    def tick(self, now, cam):
        self.states.update({PANEL: _st("on"), PANEL_CAM: _st(cam), ZV: _st("off")})
        self._exclusion_set.reset_tick()
        self._apply_camera_stream_health_tick(now, ROOM, [ZV], [PANEL], [])
        while self.tasks:
            _run(self.tasks.pop(0))


@pytest.fixture
def rig(monkeypatch):
    from homeassistant.helpers import storage

    disk = _Disk()
    monkeypatch.setattr(storage, "Store", disk.Store)
    monkeypatch.setattr(_stuck_signal_nm, "_kill_switch_on", lambda hass: True)
    for name, val in (
        ("CAMERA_INPUT_STREAM_HEALTH_ENABLED", True),
        ("CAMERA_INPUT_STREAM_DEAD_GRACE_S", 120.0),
        ("CAMERA_INPUT_STREAM_DEAD_NM_AFTER_S", 1800.0),
        ("CAMERA_INPUT_STREAM_DEAD_HOLD_MAX_S", 900.0),
        ("CAMERA_INPUT_STREAM_DEAD_CENSUS_HOLD_MAX_S", 900.0),
    ):
        monkeypatch.setattr(csh._const, name, val)
    _stuck_signal_nm.reset_latches_for_tests()
    yield disk
    _stuck_signal_nm.reset_latches_for_tests()


def _restart(disk_nm=None, registry=None):
    """HA restart: process RAM gone (module latch flushed), disk kept."""
    _stuck_signal_nm.reset_latches_for_tests()
    nm = disk_nm or _NM()
    room = _Room(nm, registry or _registry())
    room.boot()
    return room, nm


def _sev(nm):
    return [s for s, _t, _m in nm.sent]


def _page_high(disk):
    nm = _NM()
    room = _Room(nm, _registry())
    room.boot()
    room.tick(T0, "unavailable")
    room.tick(T0 + timedelta(seconds=900), "unavailable")
    assert _sev(nm) == ["HIGH"]
    assert disk.files[STORE_KEY]["rooms"][ROOM]  # latch persisted
    return room, nm


def test_restart_mid_outage_sends_exactly_one_low(rig):
    """(a) HIGH, restart mid-outage, camera still dead through the new run's
    grace (no LOW, no second HIGH), then streams -> exactly one LOW, and the
    store is cleared."""
    _page_high(rig)
    room, nm = _restart()
    t = T0 + timedelta(hours=4)
    room.tick(t, "unavailable")  # boot tick: re-stamped, inside the grace
    room.tick(t + timedelta(seconds=60), "unavailable")
    room.tick(t + timedelta(seconds=1000), "unavailable")  # past the hold cap
    assert nm.sent == []
    room.tick(t + timedelta(seconds=1030), "streaming")
    assert _sev(nm) == ["LOW"]
    assert PANEL_CAM in nm.sent[0][2]
    room.tick(t + timedelta(seconds=1060), "streaming")
    assert _sev(nm) == ["LOW"]
    assert rig.files[STORE_KEY]["rooms"] == {}


def test_restart_then_camera_back_on_first_tick_sends_low(rig):
    """(a') the live case: the camera is back by the first post-restart
    tick -> one LOW on that tick."""
    _page_high(rig)
    room, nm = _restart()
    room.tick(T0 + timedelta(hours=5), "streaming")
    assert _sev(nm) == ["LOW"]


def test_restart_unknown_reading_is_not_a_recovery(rig):
    """A restored latch recovers only on a LIVE reading: `unknown` (no
    opinion) keeps it."""
    _page_high(rig)
    room, nm = _restart()
    room.tick(T0 + timedelta(hours=5), "unknown")
    assert nm.sent == []
    room.tick(T0 + timedelta(hours=5, seconds=30), "streaming")
    assert _sev(nm) == ["LOW"]


def test_no_restart_path_unchanged(rig):
    """(b) no restart: one HIGH, one LOW on streaming, store cleared, and
    no write on a tick that changes no latch."""
    room, nm = _page_high(rig)
    saves = rig.saves
    room.tick(T0 + timedelta(seconds=1200), "unavailable")
    assert rig.saves == saves  # no per-tick write
    room.tick(T0 + timedelta(seconds=1230), "streaming")
    assert _sev(nm) == ["HIGH", "LOW"]
    assert rig.files[STORE_KEY]["rooms"] == {}
    assert rig.saves == saves + 1


@pytest.mark.parametrize("payload", [None, "garbage", {"rooms": 7},
                                     {"rooms": {ROOM: {"dev_panel": ["x"]}}}])
def test_corrupt_or_empty_store_starts_empty(rig, payload):
    """(c) missing / malformed store: no crash, nothing seeded (no LOW on a
    live camera), and the normal page path still works."""
    if payload is not None:
        rig.files[STORE_KEY] = payload
    room, nm = _restart()
    room.tick(T0, "streaming")
    assert nm.sent == []
    room.tick(T0 + timedelta(seconds=60), "unavailable")
    room.tick(T0 + timedelta(seconds=960), "unavailable")
    assert _sev(nm) == ["HIGH"]


def test_unreadable_store_starts_empty(rig):
    """(c) a raising load: no crash, empty."""
    rig.load_raises = True
    room, nm = _restart()
    room.tick(T0, "streaming")
    assert nm.sent == []
    assert room._camera_stream_health._hold_paged == {}


def test_restored_latch_suppresses_second_high(rig):
    """The re-seeded notified set: a second room-run HIGH for the same
    camera after restart reads ALREADY_SENT (no duplicate page)."""
    _page_high(rig)
    room, nm = _restart()
    tr = room._camera_stream_health
    tr._hold_paged.clear()  # force the room to re-offer the page
    tr._hold_restored.clear()
    t = T0 + timedelta(hours=4)
    room.tick(t, "unavailable")
    room.tick(t + timedelta(seconds=900), "unavailable")
    assert nm.sent == []


def test_restored_latch_for_unwatched_camera_is_dropped(rig):
    """The room no longer lists the panel after restart: its restored latch
    is dropped silently (no LOW it cannot vouch for) and the shared
    notified entry is cleared, so a later outage can page again."""
    _page_high(rig)
    room, nm = _restart(registry=_registry(with_panel=False))
    room.tick(T0 + timedelta(hours=5), "streaming")
    assert nm.sent == []
    assert rig.files[STORE_KEY]["rooms"] == {}
    assert not _stuck_signal_nm.stuck_signal_notified(
        csh.NM_KIND_HOLD_RELEASED, (PANEL_CAM,),
    )
