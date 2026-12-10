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


ENTRY_ID = "entry_up_hallway"  # the room's config entry_id (store key)


def _cfg_entries(*ids):
    return [SimpleNamespace(entry_id=i, data={"entry_type": "room"}) for i in ids]


class _Room:
    """Bare room coordinator: REAL tracker, REAL tick + page + attach methods
    bound from UniversalRoomCoordinator."""

    def __init__(self, nm, registry, entry_id=ENTRY_ID, live_ids=None):
        self.states: dict = {}
        self.tasks: list = []
        self.hass = make_hass()
        self.hass.states.get = lambda eid: self.states.get(eid)
        self.hass.data = {DOMAIN: {"notification_manager": nm}}
        if nm is None:
            self.hass.data[DOMAIN].pop("notification_manager")
        self.hass.async_create_task = lambda coro, *a, **k: (
            self.tasks.append(coro) or MagicMock()
        )
        self.registry = registry
        self.entry = MagicMock()
        self.entry.data = {"room_name": ROOM, CONF_ROOM_NAME: ROOM}
        self.entry.entry_id = entry_id
        ids = [entry_id] if live_ids is None else live_ids
        self.hass.config_entries.async_entries = (
            lambda domain=None: _cfg_entries(*ids)
        )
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


def _restart(disk_nm=None, registry=None, **room_kw):
    """HA restart: process RAM gone (module latch flushed), disk kept."""
    _stuck_signal_nm.reset_latches_for_tests()
    nm = disk_nm or _NM()
    room = _Room(nm, registry or _registry(), **room_kw)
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
    assert disk.files[STORE_KEY]["rooms"][ENTRY_ID]  # latch persisted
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
                                     {"rooms": {ENTRY_ID: {"dev_panel": ["x"]}}}])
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


# ----------------------------------------------------------------------
# Fix-up (reviews A + B). Invariant: a persisted latch can delay or drop a
# LOW, but can never suppress a HIGH page for a fresh outage.
# ----------------------------------------------------------------------


def _two_rooms_one_hass(nm, reg_a, reg_b):
    """Two rooms (entries A, B) in ONE hass, both watching the panel."""
    a = _Room(nm, reg_a, entry_id="entry_a", live_ids=["entry_a", "entry_b"])
    b = _Room(nm, reg_b, entry_id="entry_b", live_ids=["entry_a", "entry_b"])
    b.hass = a.hass
    b.states = a.states
    b.tasks = a.tasks
    return a, b


def _tick_both(a, b, now, cam):
    a.states.update({PANEL: _st("on"), PANEL_CAM: _st(cam), ZV: _st("off")})
    for r in (a, b):
        r._exclusion_set.reset_tick()
        r._apply_camera_stream_health_tick(now, ROOM, [ZV], [PANEL], [])
    while a.tasks:
        _run(a.tasks.pop(0))


def test_boot_low_before_nm_ready_keeps_latch_and_retries(rig):
    """A-MEDIUM: the camera is back on the first post-restart tick but NM is
    not set up yet. The LOW cannot be handed off, so the latch stays (RAM,
    store, notified set); once NM is up the next tick sends exactly one LOW
    and clears it."""
    _page_high(rig)
    _stuck_signal_nm.reset_latches_for_tests()
    room = _Room(None, _registry())
    room.boot()
    t = T0 + timedelta(hours=5)
    room.tick(t, "streaming")
    # Seen live: the latch leaves the store (D-HIGH-1); the retry is RAM only.
    assert rig.files[STORE_KEY]["rooms"] == {}
    assert _stuck_signal_nm.stuck_signal_notified(
        csh.NM_KIND_HOLD_RELEASED, (PANEL_CAM,),
    )
    nm = _NM()
    room.hass.data[DOMAIN]["notification_manager"] = nm
    room.tick(t + timedelta(seconds=30), "streaming")
    room.tick(t + timedelta(seconds=60), "streaming")
    assert _sev(nm) == ["LOW"]
    assert rig.files[STORE_KEY]["rooms"] == {}


class _DroppingNM(_NM):
    """NM up but drops the notification before delivery (boot-settle)."""

    def __init__(self):
        super().__init__()
        self.drop = True

    async def async_notify(self, **kw):
        if self.drop:
            return False
        return await super().async_notify(**kw)


def test_nm_dropped_low_is_retried(rig):
    """A-MEDIUM: NM present but returns False (dropped before delivery):
    the latch is kept and the LOW goes out on a later tick."""
    _page_high(rig)
    nm = _DroppingNM()
    room, _ = _restart(disk_nm=nm)
    t = T0 + timedelta(hours=5)
    room.tick(t, "streaming")
    assert nm.sent == []
    assert rig.files[STORE_KEY]["rooms"] == {}  # owed LOW is RAM only
    nm.drop = False
    room.tick(t + timedelta(seconds=30), "streaming")
    assert _sev(nm) == ["LOW"]
    assert rig.files[STORE_KEY]["rooms"] == {}


def test_pending_low_then_fresh_outage_still_pages_high(rig):
    """Invariant: a LOW waiting on NM (camera seen live) must not mute the
    HIGH of the camera's NEXT outage."""
    _page_high(rig)
    nm = _DroppingNM()
    room, _ = _restart(disk_nm=nm)
    t = T0 + timedelta(hours=5)
    room.tick(t, "streaming")  # LOW dropped -> pending
    room.tick(t + timedelta(seconds=10), "unavailable")  # dead again (NM still drops)
    room.tick(t + timedelta(seconds=200), "unavailable")  # past the grace
    nm.drop = False  # NM healthy again
    room.tick(t + timedelta(seconds=1000), "unavailable")  # past the hold cap
    room.tick(t + timedelta(seconds=1030), "unavailable")
    assert _sev(nm) == ["HIGH"]  # the fresh outage pages; stale LOW dropped


@pytest.mark.parametrize("stale_key", [ROOM, "entry_deleted"])
def test_orphan_latch_never_mutes_fresh_high(rig, stale_key):
    """INVARIANT (B-M1): a persisted latch can delay or drop a LOW, but can
    never suppress a HIGH page for a fresh outage. A stored latch keyed by
    the old room NAME (pre-fix-up file) or by a deleted room's entry_id is
    an orphan: dropped at load (store rewritten), never seeded, so the
    camera's next outage still pages HIGH."""
    rig.files[STORE_KEY] = {
        "rooms": {stale_key: {"dev_panel": [PANEL_CAM, PANEL_CAM]}},
    }
    room, nm = _restart()
    assert not _stuck_signal_nm.stuck_signal_notified(
        csh.NM_KIND_HOLD_RELEASED, (PANEL_CAM,),
    )
    assert rig.files[STORE_KEY]["rooms"] == {}  # orphan pruned on disk
    t = T0 + timedelta(hours=5)
    room.tick(t, "unavailable")
    room.tick(t + timedelta(seconds=900), "unavailable")
    assert _sev(nm) == ["HIGH"]


def test_store_load_rearms_twin_owner_adoption(rig):
    """B-M2: the owner may have run its one-shot adoption sweep before any
    room loaded the store. Seeding a persisted page re-arms the sweep, so
    the owner adopts the already-sent page (else its next HIGH is muted)."""
    _page_high(rig)
    _stuck_signal_nm.reset_latches_for_tests()
    room = _Room(_NM(), _registry())
    owner = SimpleNamespace(_adoption_sweep_due=False)
    room.hass.data[DOMAIN][csh.TWIN_HEALTH_DATA_KEY] = owner
    room.boot()
    assert owner._adoption_sweep_due is True


def test_two_rooms_one_camera_one_prunes_single_low(rig):
    """A-LOW gap: rooms A and B both latch the panel's page. After a
    restart B no longer watches it (prunes its latch without clearing the
    shared notified entry, since A still holds it); A sees it stream and
    exactly one LOW goes out overall."""
    nm = _NM()
    a, b = _two_rooms_one_hass(nm, _registry(), _registry())
    _run(a._async_attach_camera_hold_store())
    _run(b._async_attach_camera_hold_store())
    _tick_both(a, b, T0, "unavailable")
    _tick_both(a, b, T0 + timedelta(seconds=900), "unavailable")
    assert _sev(nm) == ["HIGH"]
    assert set(rig.files[STORE_KEY]["rooms"]) == {"entry_a", "entry_b"}
    # restart: B's config dropped the panel
    _stuck_signal_nm.reset_latches_for_tests()
    nm2 = _NM()
    a, b = _two_rooms_one_hass(nm2, _registry(), _registry(with_panel=False))
    _run(a._async_attach_camera_hold_store())
    _run(b._async_attach_camera_hold_store())
    t = T0 + timedelta(hours=5)
    # B prunes first (sorted tick order irrelevant: drive B alone first)
    b.states.update({PANEL: _st("on"), PANEL_CAM: _st("unavailable"), ZV: _st("off")})
    b._exclusion_set.reset_tick()
    b._apply_camera_stream_health_tick(t, ROOM, [ZV], [PANEL], [])
    assert set(rig.files[STORE_KEY]["rooms"]) == {"entry_a"}
    assert _stuck_signal_nm.stuck_signal_notified(
        csh.NM_KIND_HOLD_RELEASED, (PANEL_CAM,),
    )
    _tick_both(a, b, t + timedelta(seconds=30), "streaming")
    _tick_both(a, b, t + timedelta(seconds=60), "streaming")
    assert _sev(nm2) == ["LOW"]


def test_owed_low_then_restart_then_fresh_outage_pages_high(rig):
    """D-HIGH-1 INVARIANT: a LOW owed (camera seen live, NM declined) when HA
    restarts must not leave a restored latch that mutes the next outage's
    HIGH. The owed LOW is lost (allowed); the fresh outage pages HIGH."""
    _page_high(rig)
    nm = _DroppingNM()
    room, _ = _restart(disk_nm=nm)
    t = T0 + timedelta(hours=5)
    room.tick(t, "streaming")  # LOW declined -> owed, RAM only
    room.tick(t + timedelta(seconds=30), "streaming")  # retry, declined again
    assert nm.sent == []
    room2, nm2 = _restart()  # restart while the LOW is owed
    t2 = t + timedelta(hours=3)
    room2.tick(t2, "unavailable")
    room2.tick(t2 + timedelta(seconds=200), "unavailable")  # past the grace
    room2.tick(t2 + timedelta(seconds=1000), "unavailable")  # past the hold cap
    room2.tick(t2 + timedelta(seconds=1030), "unavailable")
    assert _sev(nm2) == ["HIGH"]


def test_owed_low_retry_costs_no_store_write_per_tick(rig):
    """D-MED-1: an owed-LOW retry window of many ticks does not rewrite the
    Store each tick."""
    _page_high(rig)
    nm = _DroppingNM()
    room, _ = _restart(disk_nm=nm)
    t = T0 + timedelta(hours=5)
    room.tick(t, "streaming")  # recovery observed: latch leaves the store
    saves = rig.saves
    for i in range(1, 21):
        room.tick(t + timedelta(seconds=30 * i), "streaming")
    assert nm.sent == []
    assert rig.saves == saves
    nm.drop = False
    room.tick(t + timedelta(seconds=30 * 21), "streaming")
    assert _sev(nm) == ["LOW"]  # the retry still delivers
