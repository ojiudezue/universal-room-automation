"""STEP D2 + D3 + D5 — ChatterDetector tests.

Drives the production ChatterDetector directly with stubbed HA
(state-change event, hass.states, entity_registry). Fixtures come from
the D0 recorder hand-check (`PROBE_sensor_chatter_definition_handcheck.md`):
positive = ratgdo-shaped sustained sub-floor burst; negative = healthy
busy PIR with all edges above T_floor; must-exclude = camera-motion group.
"""
from __future__ import annotations

import asyncio
import importlib.util
import pathlib
import sys
import types
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_URA = _ROOT / "custom_components" / "universal_room_automation"


# ---------------------------------------------------------------------------
# Minimal HA + URA stub scaffolding so chatter_detector.py + const.py load.
# ---------------------------------------------------------------------------


def _fake_track_state_change_event(hass, entities, cb):
    """THE tracker this file asserts against — module-scope on purpose.

    Must be a single stable object we can bind by identity. Reading it back out
    of `sys.modules["homeassistant.helpers.event"]` is NOT safe: other test
    files replace that attribute (one installs a MagicMock), so a fixture that
    copies from sys.modules can copy someone else's tracker and `hass._cb`
    stays None.
    """
    hass._tracked = list(entities)
    hass._cb = cb
    return lambda: setattr(hass, "_cb", None)


def _mod(mp, name, **attrs):
    """Ensure a stub module exists and carries `attrs` — via ``mp``.

    SUITE-ORDER-POLLUTION fix (2026-08-23): ADDITIVE, not replacing. If another
    test file already installed this module (or it is the REAL HA module), keep
    it and only set the attributes THIS file needs.

    TEST-HARNESS D7 (2026-10-18): every write goes through a MonkeyPatch
    (``mp``) so it is UNDONE at teardown. The file used to write
    ``er.async_get`` / ``core.Event`` / ``core.HomeAssistant`` onto the REAL
    homeassistant modules at import time and never restore them, poisoning
    every later real-HA test in the session (the D7 donor).
    """
    m = sys.modules.get(name)
    if m is None:
        m = types.ModuleType(name)
        mp.setitem(sys.modules, name, m)
    if not hasattr(m, "__path__"):
        mp.setattr(m, "__path__", [], raising=False)  # package shape
    for k, v in attrs.items():
        mp.setattr(m, k, v, raising=False)
    return m


def _install_ha_stubs(mp):
    """Install the stubs THIS file needs, whether or not others exist.

    WAS `if "homeassistant" in sys.modules: return` — an all-or-nothing guard
    that made this file inherit whatever a previously-collected file happened
    to install. Measured 2026-08-23: when
    test_ac_ramp_master_option_persistence.py is collected first (alphabetical
    order decides), it stubs `homeassistant` with a set that lacks
    entity_registry and replaces async_track_state_change_event with a
    MagicMock — so all 15 tests here failed with
    "No module named homeassistant.helpers.entity_registry" and a null
    `hass._cb`. The file passed 18/18 alone.

    The guard has to be PER-SYMBOL, not per-package: the presence of
    `homeassistant` says nothing about whether the specific pieces this file
    needs are there.
    """
    _mod(mp, "homeassistant")
    core = _mod(mp, "homeassistant.core")

    class Event:
        def __init__(self, data, time_fired=None):
            self.data = data
            self.time_fired = time_fired

    class HomeAssistant:  # noqa: D401
        pass

    mp.setattr(core, "Event", Event, raising=False)
    mp.setattr(core, "HomeAssistant", HomeAssistant, raising=False)

    _mod(mp, "homeassistant.helpers")
    _mod(mp, "homeassistant.helpers.event",
         async_track_state_change_event=_fake_track_state_change_event)

    er = _mod(mp, "homeassistant.helpers.entity_registry")

    class _Entry:  # noqa: D401 — exported for tests via er._Entry
        def __init__(self, platform):
            self.platform = platform

    mp.setattr(er, "_Entry", _Entry, raising=False)

    class _Reg:
        def __init__(self, mapping):
            self._m = mapping
        def async_get(self, eid):
            return self._m.get(eid)

    def async_get(hass):
        return _Reg(getattr(hass, "_reg_map", {}))

    mp.setattr(er, "async_get", async_get, raising=False)

    _mod(mp, "homeassistant.util")
    _utc = lambda: datetime.now(timezone.utc)  # noqa: E731
    _mod(mp, "homeassistant.util.dt", utcnow=_utc, now=_utc)


@pytest.fixture(scope="module", autouse=True)
def _ha_stubs_module():
    """Install the stubs for this MODULE's lifetime and undo them after.

    TEST-HARNESS D7: was an import-time ``_install_ha_stubs()`` that never
    restored. Module scope so ``chatter_mod`` (module scope) imports the
    detector against these stubs, exactly as the import-time install did.
    """
    mp = pytest.MonkeyPatch()
    _install_ha_stubs(mp)
    yield
    mp.undo()


@pytest.fixture(autouse=True)
def _stubs_win_at_run_time(_ha_stubs_module, monkeypatch):
    """Re-assert this file's HA stubs immediately before EVERY test.

    SUITE-ORDER-POLLUTION fix 3 (2026-08-23). `_install_ha_stubs()` runs at
    IMPORT time. Pytest imports every test module during COLLECTION, before any
    test runs — so a module imported AFTER this one can overwrite shared
    attributes on the same stub modules. The one that bit us is
    `homeassistant.helpers.entity_registry.async_get`: production resolves it at
    CALL time (`chatter_detector.py:292`, an in-function import), so whatever
    was written LAST is what the detector sees. With a foreign `async_get`, the
    provenance lookup returns nothing, the entity is never scored, and
    `chattering_entities()` comes back empty — 9 tests asserting the entity IS
    flagged.

    Import-time installation cannot win a last-writer-wins race. Run-time
    re-assertion can. `_mod()` is additive, so this only re-sets the attributes
    THIS file owns and does not clobber other files' stubs.
    """
    _install_ha_stubs(monkeypatch)
    yield


def _spec_load(name, path):
    if name in sys.modules:
        del sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


# Stub the URA package + const so chatter_detector's relative imports resolve.
def _install_ura_package():
    if "test_ura_pkg" in sys.modules:
        return
    pkg = types.ModuleType("test_ura_pkg")
    pkg.__path__ = [str(_URA)]
    sys.modules["test_ura_pkg"] = pkg
    # Load const under this package name.
    _spec_load("test_ura_pkg.const", str(_URA / "const.py"))
    # domain_coordinators subpackage.
    dc = types.ModuleType("test_ura_pkg.domain_coordinators")
    dc.__path__ = [str(_URA / "domain_coordinators")]
    sys.modules["test_ura_pkg.domain_coordinators"] = dc
    # Empty sensor_capability stub (best-effort provider = None).
    cap_stub = types.ModuleType("test_ura_pkg.domain_coordinators.sensor_capability")
    cap_stub.get_capability = lambda hass, eid: None
    sys.modules["test_ura_pkg.domain_coordinators.sensor_capability"] = cap_stub
    # Also register under the real package name path used at runtime — the
    # detector imports `from .sensor_capability import get_capability`
    # relatively; when we load the detector module under this test package
    # the relative import resolves to test_ura_pkg.domain_coordinators.*.


_install_ura_package()


@pytest.fixture(scope="module")
def chatter_mod(_ha_stubs_module):
    mod = _spec_load(
        "test_ura_pkg.domain_coordinators.chatter_detector",
        str(_URA / "domain_coordinators" / "chatter_detector.py"),
    )
    # SUITE-ORDER-POLLUTION fix 2 (2026-08-23). chatter_detector.py line 52 does
    # `from homeassistant.helpers.event import async_track_state_change_event`
    # at MODULE level, so the name is bound into the module namespace at FIRST
    # import and never re-reads the source module afterwards.
    #
    # Pytest imports every test module during COLLECTION, before running any
    # test. So whichever file first causes this module to load decides that
    # binding — and patching `homeassistant.helpers.event` later (as the stub
    # installer does) cannot rebind an already-imported name. Alone, our stub
    # wins the race and all 18 pass; in the full suite another file wins and 15
    # fail with `hass._cb is None`, because the detector registered its listener
    # against someone else's tracker.
    #
    # Rebinding on the PRODUCTION MODULE OBJECT is order-independent: it is the
    # namespace the detector actually calls through (line 398).
    mod.async_track_state_change_event = _fake_track_state_change_event
    return mod


@pytest.fixture(scope="module")
def const_mod():
    return sys.modules["test_ura_pkg.const"]


# ---------------------------------------------------------------------------
# Fake HA + coordinator scaffolding.
# ---------------------------------------------------------------------------


class _FakeState:
    def __init__(self, state, last_changed=None):
        self.state = state
        self.last_changed = last_changed
        self.attributes = {}


class _FakeStates:
    def __init__(self):
        self._m = {}
    def get(self, eid):
        return self._m.get(eid)
    def set(self, eid, state):
        self._m[eid] = _FakeState(state)


class _FakeHass:
    def __init__(self):
        self.states = _FakeStates()
        self._tracked = None
        self._cb = None
        self._reg_map = {}


class _FakeEntry:
    def __init__(self, motion=None, mmwave=None, occupancy=None,
                 room_name="testroom"):
        self.data = {
            "room_name": room_name,
            "motion_sensors": motion or [],
            "presence_sensors": mmwave or [],
            "occupancy_sensors": occupancy or [],
        }
        self.options = {}


class _FakeCoordinator:
    def __init__(self, hass, entry, boot_settled=True):
        self.hass = hass
        self.entry = entry
        self._boot = boot_settled
    def _d2_boot_settle_done(self):
        return self._boot


def _make(chatter_mod, motion=None, mmwave=None, occupancy=None,
          integration_map=None, boot_settled=True, room_name="testroom"):
    hass = _FakeHass()
    if integration_map:
        # Register entity-registry entries so provider inference sees the
        # integration platform (camera-family guard).
        from homeassistant.helpers.entity_registry import _Entry  # type: ignore
        for eid, plat in integration_map.items():
            hass._reg_map[eid] = _Entry(plat)
    entry = _FakeEntry(motion=motion, mmwave=mmwave, occupancy=occupancy,
                       room_name=room_name)
    coord = _FakeCoordinator(hass, entry, boot_settled=boot_settled)
    det = chatter_mod.ChatterDetector(coord)
    return coord, det, hass


def _fire_edges(hass, entity_id, times, state="on"):
    """Fire N alternating state edges at the given monotonically-increasing times."""
    from homeassistant.core import Event  # type: ignore
    for i, t in enumerate(times):
        val = "on" if (i % 2 == 0) else "off"
        # Set new state before invoking callback (detector reads via arg).
        st = _FakeState(val)
        hass.states._m[entity_id] = st
        ev = Event({"entity_id": entity_id, "new_state": st}, time_fired=t)
        hass._cb(ev)


# ---------------------------------------------------------------------------
# Positive fixture: ratgdo-shaped sustained sub-floor burst.
# ---------------------------------------------------------------------------


def test_ratgdo_shaped_sensor_flagged_chatter_after_burst(chatter_mod, const_mod):
    """Positive D0 fixture: ratgdo-shaped 2.5s sustained cadence -> chatter.

    T_floor for opener/ratgdo = 3.0s; K = 20; window = 600s.
    A sensor emitting one edge every 2.5s (below 3.0s floor) for 25 edges
    accumulates >= 20 sub-floor events well within the window.
    """
    eid = "binary_sensor.ratgdov25i_dbfe2a_motion"
    coord, det, hass = _make(chatter_mod, motion=[eid])
    det.async_register_listeners()
    # Verify the classifier accepted it (ratgdo provider inferred from eid).
    assert eid in det._entity_to_meta, (
        "ratgdo-shaped entity_id should classify in-scope via provider "
        "inference"
    )
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # Recalibrated: T_floor=1.0s unified. Cadence 0.7s < 1.0s -> every
    # interval is a sub-floor impossibility event. 15 edges >= K=10.
    times = [base + timedelta(seconds=0.7 * i) for i in range(15)]
    _fire_edges(hass, eid, times)
    flagged = det.chattering_entities()
    assert eid in flagged, (
        f"ratgdo-shaped burst should be flagged; flagged={flagged}, "
        f"sub_floor_events={len(det._sub_floor_events.get(eid, ()))}, "
        f"K={const_mod.CHATTER_BURST_K}"
    )


# ---------------------------------------------------------------------------
# Negative fixture: healthy busy PIR (all edges above T_floor).
# ---------------------------------------------------------------------------


def test_healthy_busy_pir_not_flagged_despite_high_transition_rate(chatter_mod):
    """Negative D0 fixture: PIR firing every 10s (above 2.0s floor) -> healthy.

    Discriminator: raw transition rate is HIGH (60 edges over 10 min) but
    sub-floor event count is ZERO -> INV-CHATTER-2 holds.
    """
    eid = "binary_sensor.hallway_pir"
    coord, det, hass = _make(chatter_mod, motion=[eid])
    det.async_register_listeners()
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    times = [base + timedelta(seconds=10 * i) for i in range(60)]
    _fire_edges(hass, eid, times)
    assert eid not in det.chattering_entities(), (
        "Healthy busy PIR (10s cadence >> 2.0s floor) must NOT be flagged"
    )
    assert len(det._sub_floor_events.get(eid, ())) == 0


def test_isolated_sub_floor_artifacts_below_K_not_flagged(chatter_mod):
    """Negative D0 fixture: 4 isolated sub-floor artifacts / 7d -> healthy.

    Below CHATTER_BURST_K = 20; INV-CHATTER-2 holds.
    """
    eid = "binary_sensor.master_bathroom_motion"
    coord, det, hass = _make(chatter_mod, motion=[eid])
    det.async_register_listeners()
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # 4 sub-floor pairs interspersed with legitimate 30s cadence.
    times = []
    t = base
    for i in range(4):
        times.append(t)
        times.append(t + timedelta(seconds=0.5))  # sub-floor pair
        t += timedelta(seconds=30)
    _fire_edges(hass, eid, times)
    assert eid not in det.chattering_entities()


# ---------------------------------------------------------------------------
# M-MED-2 provenance-gate: camera-motion group MUST be denied.
# ---------------------------------------------------------------------------


def test_camera_motion_group_denied_by_provenance_gate(chatter_mod):
    """M-MED-2: binarygroup_camera_motion_zone1 must classify as camera-family.

    The 14,216 sub-0.5s events in the D0 fixture are working AS DESIGNED
    (inference at frame cadence); the physics criterion does not apply.
    Classifier fires camera-family DENY BEFORE the (kind, provider) allow.
    """
    eid = "binary_sensor.binarygroup_camera_motion_zone1"
    coord, det, hass = _make(chatter_mod, motion=[eid])
    det.async_register_listeners()
    # Must NOT be in the tracked map at all — never scored.
    assert eid not in det._entity_to_meta, (
        f"camera-motion group must be silent-denied; found in _entity_to_meta"
    )
    # Even if edges are simulated by bypassing the classifier, the burst
    # of 100 sub-0.5s events (matching D0 shape) must produce ZERO
    # promotions because the detector never subscribed to it.
    assert eid not in det.chattering_entities()


def test_mislabeled_frigate_entity_denied_by_integration_fallback(chatter_mod):
    """Camera-family fallback: an entity from `frigate` integration is denied.

    Simulates a bare device_class=motion entity whose entity_id lacks
    the `camera_` substring but whose integration platform is `frigate`
    -> the integration-domain guard fires BEFORE the (kind, provider)
    allow-list.
    """
    eid = "binary_sensor.foo_motion"
    coord, det, hass = _make(
        chatter_mod, motion=[eid],
        integration_map={eid: "frigate"},
    )
    det.async_register_listeners()
    assert eid not in det._entity_to_meta


def test_pir_provider_tag_scored_normally(chatter_mod):
    """Positive control for the classifier: `_pir` substring -> in-scope."""
    eid = "binary_sensor.foo_pir"
    coord, det, hass = _make(chatter_mod, motion=[eid])
    det.async_register_listeners()
    assert eid in det._entity_to_meta


# ---------------------------------------------------------------------------
# Boot-settle gate.
# ---------------------------------------------------------------------------


def test_boot_settle_gate_suppresses_flagging(chatter_mod):
    eid = "binary_sensor.ratgdo_x_motion"
    coord, det, hass = _make(chatter_mod, motion=[eid], boot_settled=False)
    det.async_register_listeners()
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # Recalibrated: T_floor=1.0s unified. Cadence 0.7s < 1.0s -> every
    # interval is a sub-floor impossibility event. 15 edges >= K=10.
    times = [base + timedelta(seconds=0.7 * i) for i in range(15)]
    _fire_edges(hass, eid, times)
    assert eid not in det.chattering_entities(), (
        "Boot-settle gate must suppress flagging while _d2_boot_settle_done "
        "returns False"
    )
    # Release boot-settle; more edges should flag it.
    coord._boot = True
    more = [times[-1] + timedelta(seconds=0.7 * (i + 1)) for i in range(15)]
    _fire_edges(hass, eid, more)
    assert eid in det.chattering_entities()


# ---------------------------------------------------------------------------
# Unavailable/unknown transitions ignored.
# ---------------------------------------------------------------------------


def test_unavailable_transitions_not_counted(chatter_mod):
    """Guard: `unavailable`/`unknown` transitions are a separate fault class."""
    eid = "binary_sensor.ratgdo_x_motion"
    coord, det, hass = _make(chatter_mod, motion=[eid])
    det.async_register_listeners()
    from homeassistant.core import Event  # type: ignore
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # Alternate unavailable / unknown so the same-value dedup guard is NOT
    # what's suppressing chatter — this isolates the unavailable/unknown
    # early-return specifically.
    for i in range(50):
        val = "unavailable" if (i % 2 == 0) else "unknown"
        st = _FakeState(val)
        hass.states._m[eid] = st
        ev = Event({"entity_id": eid, "new_state": st},
                   time_fired=base + timedelta(seconds=0.5 * i))
        hass._cb(ev)
    assert eid not in det.chattering_entities()


# ---------------------------------------------------------------------------
# D3 — auto-release after quiet window.
# ---------------------------------------------------------------------------


def test_chatter_auto_release_after_quiet_window(chatter_mod, const_mod):
    """D3: quiet CHATTER_RELEASE_QUIET_S + available -> released."""
    eid = "binary_sensor.ratgdo_x_motion"
    coord, det, hass = _make(chatter_mod, motion=[eid])
    det.async_register_listeners()
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # Recalibrated: T_floor=1.0s unified. Cadence 0.7s < 1.0s -> every
    # interval is a sub-floor impossibility event. 15 edges >= K=10.
    times = [base + timedelta(seconds=0.7 * i) for i in range(15)]
    _fire_edges(hass, eid, times)
    assert eid in det.chattering_entities()
    # Mark entity available; advance beyond quiet window.
    hass.states._m[eid] = _FakeState("on")
    after = times[-1] + timedelta(seconds=const_mod.CHATTER_RELEASE_QUIET_S + 1)
    released = det.check_release(after)
    assert eid in released
    assert eid not in det.chattering_entities()


def test_chatter_release_skipped_when_unavailable(chatter_mod, const_mod):
    eid = "binary_sensor.ratgdo_x_motion"
    coord, det, hass = _make(chatter_mod, motion=[eid])
    det.async_register_listeners()
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # Recalibrated: T_floor=1.0s unified. Cadence 0.7s < 1.0s -> every
    # interval is a sub-floor impossibility event. 15 edges >= K=10.
    times = [base + timedelta(seconds=0.7 * i) for i in range(15)]
    _fire_edges(hass, eid, times)
    assert eid in det.chattering_entities()
    hass.states._m[eid] = _FakeState("unavailable")
    after = times[-1] + timedelta(seconds=const_mod.CHATTER_RELEASE_QUIET_S + 1)
    released = det.check_release(after)
    assert released == set(), "quiet-on-dead-hardware != stability"
    assert eid in det.chattering_entities()


# ---------------------------------------------------------------------------
# L-LOW-B subscribe teardown lifecycle.
# ---------------------------------------------------------------------------


def test_chatter_detector_unsubscribe_called_on_teardown(chatter_mod):
    """L-LOW-B: async_teardown calls the stored unsub exactly once.

    Bug Class #38 discipline: the async_track_state_change_event return
    is stored as self._chatter_unsub and released from async_teardown.
    """
    eid = "binary_sensor.ratgdo_x_motion"
    coord, det, hass = _make(chatter_mod, motion=[eid])
    det.async_register_listeners()
    assert det._chatter_unsub is not None
    assert hass._cb is not None
    asyncio.get_event_loop().run_until_complete(det.async_teardown())
    assert det._chatter_unsub is None
    assert hass._cb is None, (
        "L-LOW-B VIOLATED: state-change subscription survived teardown"
    )


# ---------------------------------------------------------------------------
# Fix-up round 2026-08-19 acceptance fixtures.
# ---------------------------------------------------------------------------


def test_recalibration_invisoutlet_shape_flagged_at_K10(chatter_mod, const_mod):
    """D-HIGH-1: K=20 MISSED invisoutlet (13 bursts). K=10 catches it.

    Fixture: 13 sub-1.0s edges over ~10s. With K=10 they cross.
    """
    assert const_mod.CHATTER_BURST_K == 10, (
        "D-HIGH-1 recalibration: K must be 10, not 20"
    )
    assert const_mod.DEFAULT_CHATTER_T_FLOOR_S == 1.0
    assert const_mod.CHATTER_OBSERVATION_WINDOW_S == 300.0
    eid = "binary_sensor.invisoutlet_b7d0_motion"
    coord, det, hass = _make(chatter_mod, motion=[eid])
    det.async_register_listeners()
    assert eid in det._entity_to_meta
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # 13 sub-floor intervals: 14 edges at 0.7s cadence.
    times = [base + timedelta(seconds=0.7 * i) for i in range(14)]
    _fire_edges(hass, eid, times)
    assert eid in det.chattering_entities(), (
        f"K=10 should flag invisoutlet-shape; sub_floor_events="
        f"{len(det._sub_floor_events.get(eid, ()))}"
    )


def test_recalibration_meross_healthy_night_not_flagged(chatter_mod):
    """D-HIGH-1 negative regression sentinel: Meross healthy = worst
    burst 7 in 5min @T_floor=1.0s. Must NOT quarantine (7 < K=10).
    """
    eid = "binary_sensor.meross_jaya_presence"
    coord, det, hass = _make(chatter_mod, mmwave=[eid])
    det.async_register_listeners()
    assert eid in det._entity_to_meta, (
        "Meross-shape mmwave must classify in-scope"
    )
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # 7 sub-floor bursts (worst observed healthy) interleaved with
    # longer healthy intervals. 8 edges at 0.5s = 7 sub-floor events.
    times = [base + timedelta(seconds=0.5 * i) for i in range(8)]
    _fire_edges(hass, eid, times)
    assert eid not in det.chattering_entities(), (
        f"Meross healthy burst=7 must stay below K=10; got "
        f"{len(det._sub_floor_events.get(eid, ()))} sub-floor events"
    )


def test_d_high_2_boot_transient_no_instant_quarantine_on_restart(
    chatter_mod, const_mod,
):
    """D-HIGH-2: boot-window sub-floor edges MUST NOT persist across
    boot-settle release. Pre-fix, _sub_floor_events deque appended
    BEFORE the boot-settle gate; first post-settle edge saw len>=K ->
    instant quarantine.
    """
    eid = "binary_sensor.ratgdo_x_motion"
    coord, det, hass = _make(chatter_mod, motion=[eid], boot_settled=False)
    det.async_register_listeners()
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # BOOT-WINDOW flurry: 30 sub-1.0s edges. Under the pre-fix bug these
    # populate _sub_floor_events; under the fix they drop entirely.
    boot_times = [base + timedelta(seconds=0.3 * i) for i in range(30)]
    _fire_edges(hass, eid, boot_times)
    assert len(det._sub_floor_events.get(eid, ())) == 0, (
        "D-HIGH-2 VIOLATED: boot-window edges leaked into "
        "_sub_floor_events (would cause instant post-settle quarantine)"
    )
    # Release boot-settle. One motion edge post-settle -> should NOT
    # instant-quarantine (prev_ts also gated -> no fake short interval).
    coord._boot = True
    _fire_edges(
        hass, eid, [boot_times[-1] + timedelta(seconds=10)],
    )
    assert eid not in det.chattering_entities(), (
        "D-HIGH-2 VIOLATED: single post-settle edge quarantined; boot "
        "transient survived the gate"
    )


def test_d_med_1_z2m_numeric_id_scored_via_device_class_fallback(chatter_mod):
    """D-MED-1: numeric-id Z2M entities (e.g.
    binary_sensor.0x00158d..._occupancy) don't substring-match the
    provider heuristics. Fallback resolves via integration platform
    (mqtt / zha) + device_class -> in-scope.
    """
    eid = "binary_sensor.0x00158d0001abcdef_occupancy"
    coord, det, hass = _make(
        chatter_mod, mmwave=[eid],
        integration_map={eid: "mqtt"},
    )
    # Set device_class via the fake state (chatter_detector's fallback
    # reads state.attributes.get('device_class') when registry misses).
    st = _FakeState("off")
    st.attributes = {"device_class": "occupancy"}
    hass.states._m[eid] = st
    det.async_register_listeners()
    assert eid in det._entity_to_meta, (
        "D-MED-1 VIOLATED: numeric-id Z2M occupancy classifier escape — "
        "device_class=occupancy on mqtt platform must resolve in-scope"
    )
    # And it can actually be quarantined.
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    times = [base + timedelta(seconds=0.5 * i) for i in range(14)]
    _fire_edges(hass, eid, times)
    assert eid in det.chattering_entities()


def test_d2_low_2_operator_t_floor_override_takes_effect_live(chatter_mod):
    """D2-LOW-2 fix-up (2026-08-19): T_floor operator override reads
    LIVE in _on_edge at scoring time — no room reload required.

    Fixture: sensor registered with the default 1.0s floor. Fire 8 edges
    at 0.5s cadence (all sub-1.0s => 7 sub-floor events, below K=10 by
    default -> would eventually flag if window filled).
    Then flip the operator T_floor to 5.0s LIVE. Fire more 0.5s edges;
    they still count as sub-floor under the new threshold and K=10
    crosses. Assert the entity IS flagged AFTER the flip WITHOUT any
    re-registration of listeners.

    A T_floor baked into _entity_to_meta at registration would prevent
    the live effect and this test would time out (never flag).
    """
    from test_ura_pkg.domain_coordinators import _nm_cycle_a as nm_a  # type: ignore
    orig = getattr(nm_a, "nm_cycle_a_knob", None)
    try:
        # Start with the default: no override -> knob helper returns default.
        current = {"t_floor_override": None}

        def _knob(hass, key, default):
            if key == "chatter_t_floor_s" and current["t_floor_override"] is not None:
                return current["t_floor_override"]
            return default

        nm_a.nm_cycle_a_knob = _knob
        eid = "binary_sensor.foo_pir"
        coord, det, hass = _make(chatter_mod, motion=[eid])
        det.async_register_listeners()
        # Sanity: at default T_floor=1.0s, edges at 0.5s cadence ARE
        # sub-floor. Fire only 5 edges (4 sub-floor events, below K=10)
        # so the sensor is NOT yet quarantined.
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        times = [base + timedelta(seconds=0.5 * i) for i in range(5)]
        _fire_edges(hass, eid, times)
        assert eid not in det.chattering_entities()
        # Now flip the operator override to 5.0s LIVE. Fire 7 more
        # edges at 0.5s: with the new 5.0s floor every one is sub-floor.
        # Combined with the earlier 4, sub-floor count crosses K=10 without
        # any re-registration of listeners.
        current["t_floor_override"] = 5.0
        more = [times[-1] + timedelta(seconds=0.5 * (i + 1)) for i in range(7)]
        _fire_edges(hass, eid, more)
        assert eid in det.chattering_entities(), (
            "D2-LOW-2 VIOLATED: T_floor override did not take effect live; "
            "baked into _entity_to_meta at registration time"
        )
    finally:
        if orig is not None:
            nm_a.nm_cycle_a_knob = orig


def test_d_med_2_operator_burst_k_override_takes_effect(chatter_mod):
    """D-MED-2: monkey-patch the nm_cycle_a_knob helper on the imported
    _nm_cycle_a module (used by _effective_burst_k / _effective_t_floor
    at read time) and confirm the operator override overrides the default.
    """
    from test_ura_pkg.domain_coordinators import _nm_cycle_a as nm_a  # type: ignore
    orig = getattr(nm_a, "nm_cycle_a_knob", None)
    try:
        nm_a.nm_cycle_a_knob = lambda hass, key, default: (
            5 if key == "chatter_burst_k" else default
        )
        eid = "binary_sensor.foo_pir"
        coord, det, hass = _make(chatter_mod, motion=[eid])
        det.async_register_listeners()
        assert det._effective_burst_k() == 5, (
            f"Operator override not read: got {det._effective_burst_k()}"
        )
        # And with K=5, an 8-edge sub-1.0s burst (7 sub-floor events) flags.
        # Actually 8 edges = 7 intervals -> 7 sub-floor >= 5.
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        times = [base + timedelta(seconds=0.5 * i) for i in range(8)]
        _fire_edges(hass, eid, times)
        assert eid in det.chattering_entities()
    finally:
        if orig is not None:
            nm_a.nm_cycle_a_knob = orig


def _install_nm_cycle_a_stub():
    """Ensure the _nm_cycle_a stub module exists so the operator-override
    test can monkey-patch it. Called at module import time."""
    name = "test_ura_pkg.domain_coordinators._nm_cycle_a"
    if name in sys.modules:
        return
    m = types.ModuleType(name)
    m.nm_cycle_a_knob = lambda hass, key, default: default
    m.chatter_mode_option = lambda hass: "shadow"  # S3a resolver
    sys.modules[name] = m


_install_nm_cycle_a_stub()


def test_entity_to_kind_rebuilt_on_reregister(chatter_mod):
    """Feed re-review LOW: _entity_to_meta rebuilds per setup, no caching."""
    eid_a = "binary_sensor.a_pir"
    eid_b = "binary_sensor.b_pir"
    coord, det, hass = _make(chatter_mod, motion=[eid_a])
    det.async_register_listeners()
    assert set(det._entity_to_meta.keys()) == {eid_a}
    # Simulate config change: replace sensor A with B, re-register.
    coord.entry.data["motion_sensors"] = [eid_b]
    det.async_register_listeners()
    assert set(det._entity_to_meta.keys()) == {eid_b}, (
        "_entity_to_meta must rebuild on re-register; stale sensor a leaked"
    )


def test_opener_device_motion_is_exempt_from_chatter(chatter_mod, monkeypatch):
    """GARAGE-ARRIVE-DEPART-AUTO-1 review fix (a): a garage opener's own motion
    entity (GDO blaQ: real motion as ~3 s pulses) is never scored as chatter
    once its device carries an SC-configured garage cover. The device decision
    is the registry helper's (cover_ownership.is_on_security_garage_device);
    another motion sensor in the same room is still scored."""
    opener = "binary_sensor.gdo_blaq_motion"
    other = "binary_sensor.garage_mmwave_motion"
    seen = []
    stub = types.ModuleType("test_ura_pkg.cover_ownership")
    stub.configured_security_garages = lambda hass: ["cover.gdo_blaq_door"]

    def _on_dev(hass, eid, garages):
        seen.append((eid, tuple(garages)))
        return eid == opener

    stub.is_on_security_garage_device = _on_dev
    monkeypatch.setitem(sys.modules, "test_ura_pkg.cover_ownership", stub)
    coord, det, hass = _make(chatter_mod, motion=[opener, other])
    det.async_register_listeners()
    assert opener not in det._entity_to_meta
    assert other in det._entity_to_meta
    assert (opener, ("cover.gdo_blaq_door",)) in seen


def test_no_configured_garages_keeps_scoring_opener_motion(chatter_mod, monkeypatch):
    opener = "binary_sensor.gdo_blaq_motion"
    stub = types.ModuleType("test_ura_pkg.cover_ownership")
    stub.configured_security_garages = lambda hass: []
    stub.is_on_security_garage_device = lambda *a: True
    monkeypatch.setitem(sys.modules, "test_ura_pkg.cover_ownership", stub)
    coord, det, hass = _make(chatter_mod, motion=[opener])
    det.async_register_listeners()
    assert opener in det._entity_to_meta
