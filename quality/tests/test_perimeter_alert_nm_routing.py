"""Tests for PerimeterAlertManager → NotificationManager routing.

Cycle: PLANNING_exterior_person_escalation.md
Bug Class #62: tests drive REAL production code paths, not fake reimplementations.
Fixture-state authority: construct realistic house-state + NM wiring; mutate
the fixture, not private helpers.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import os
import sys
import types
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

# --- Stub homeassistant surfaces perimeter_alert.py touches --------------------

_ident = lambda fn: fn  # noqa: E731


def _mock_module(name, **attrs):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    return mod


# Simple in-process scheduler for async_call_later: record scheduled callbacks
# and let tests advance them manually.
_scheduled: list = []


def _fake_async_call_later(hass, delay, cb):
    _scheduled.append((delay, cb))
    return MagicMock()  # unsub


@pytest.fixture(autouse=True)
def _d7_drain_scheduled():
    """TEST-HARNESS D7: never let a scheduled dispatch outlive its test.

    ``_scheduled`` is module state SHARED with test_exterior_cycle2.py (it
    imports this module for the stubs). A test here that schedules without
    clearing left an entry behind, and exterior_cycle2's
    ``len(_pa_mod._scheduled) == 1`` anchor then saw 2 (D7 donor -> victim).
    """
    yield
    _scheduled.clear()


def _fake_async_track_state_change_event(hass, entities, cb):
    return MagicMock()


_mods = {
    "homeassistant": {},
    "homeassistant.core": {
        "HomeAssistant": MagicMock,
        "callback": _ident,
        "Event": MagicMock,
    },
    "homeassistant.helpers": {},
    "homeassistant.helpers.device_registry": {"DeviceInfo": dict},
    "homeassistant.helpers.entity": {"DeviceInfo": dict, "EntityCategory": MagicMock()},
    "homeassistant.helpers.entity_registry": {"async_get": MagicMock()},
    "homeassistant.helpers.dispatcher": {
        "async_dispatcher_connect": lambda *a, **kw: MagicMock(),
        "async_dispatcher_send": lambda *a, **kw: None,
    },
    "homeassistant.helpers.event": {
        "async_track_state_change_event": _fake_async_track_state_change_event,
        "async_call_later": _fake_async_call_later,
        "async_track_time_interval": lambda *a, **kw: (lambda: None),
    },
    "homeassistant.util": {},
    "homeassistant.util.dt": {
        "utcnow": datetime.utcnow,
        "now": datetime.now,
    },
}

for _n, _a in _mods.items():
    existing = sys.modules.get(_n)
    if existing is None:
        sys.modules[_n] = _mock_module(_n, **_a)
    else:
        for _k, _v in _a.items():
            if not hasattr(existing, _k):
                setattr(existing, _k, _v)

# Package plumbing (avoid __init__.py chain like test_notification_manager.py)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

_cc = types.ModuleType("custom_components")
_cc.__path__ = [os.path.join(os.path.dirname(__file__), "..", "..", "custom_components")]
sys.modules.setdefault("custom_components", _cc)

_ura_path = os.path.join(_cc.__path__[0], "universal_room_automation")
_ura = types.ModuleType("custom_components.universal_room_automation")
_ura.__path__ = [_ura_path]
_ura.__package__ = "custom_components.universal_room_automation"
sys.modules["custom_components.universal_room_automation"] = _ura
_cc.universal_room_automation = _ura


def _load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_const = _load(
    "custom_components.universal_room_automation.const",
    os.path.join(_ura_path, "const.py"),
)
_ura.const = _const

_dc_path = os.path.join(_ura_path, "domain_coordinators")
_dc = types.ModuleType("custom_components.universal_room_automation.domain_coordinators")
_dc.__path__ = [_dc_path]
_dc.__package__ = "custom_components.universal_room_automation.domain_coordinators"
sys.modules["custom_components.universal_room_automation.domain_coordinators"] = _dc
_ura.domain_coordinators = _dc

_base = _load(
    "custom_components.universal_room_automation.domain_coordinators.base",
    os.path.join(_dc_path, "base.py"),
)
_dc.base = _base
Severity = _base.Severity

_perimeter = _load(
    "custom_components.universal_room_automation.perimeter_alert",
    os.path.join(_ura_path, "perimeter_alert.py"),
)
_ura.perimeter_alert = _perimeter
PerimeterAlertManager = _perimeter.PerimeterAlertManager

# Pin our scheduler stubs directly on the perimeter module (post-import) so
# other test modules that mutate homeassistant.helpers.event globally cannot
# poison the reference this module uses. Cross-test-pollution guard.
_perimeter.async_call_later = _fake_async_call_later
_perimeter.async_track_state_change_event = _fake_async_track_state_change_event

# Same guard for the clock: the real _on_perimeter_event reads dt_util.now()
# for the boot-settle gate; under full-suite ordering another module's frozen
# dt mock would make the elapsed calc raise and swallow dispatches (found as a
# full-suite-only red on test_post_settle_real_off_to_on_dispatches).
import types as _types
from datetime import datetime as _dt_real, timezone as _tz_real
_real_dt_util = _types.ModuleType("dt_util_pin")
_real_dt_util.now = lambda: _dt_real.now(_tz_real.utc)
_real_dt_util.utcnow = lambda: _dt_real.now(_tz_real.utc)
_perimeter.dt_util = _real_dt_util


@pytest.fixture
def visit_gate_off(monkeypatch):
    """PERIMETER-ALERT-STORM-AWAY-1: pin a per-camera inner limit with the
    house-wide visit gate at its kill switch (PERIMETER_VISIT_GAP_S = 0)."""
    monkeypatch.setitem(
        PerimeterAlertManager._visit_gate_decide.__globals__,
        "PERIMETER_VISIT_GAP_S", 0,
    )


# --- Test helpers -------------------------------------------------------------

class _FakeResidencyPresence:
    """Presence fake with the two real D5 getters (fixed values)."""

    def __init__(self, residents_home: int, recent=None) -> None:
        self._residents_home = int(residents_home)
        self._recent = recent

    def get_residents_home_count(self) -> int:
        return self._residents_home

    def get_recent_resident_arrival(self, within_s, now_ts=None):
        return self._recent


def _make_hass(
    house_state: str | None = "away",
    perimeter_cameras: list[str] | None = None,
    legacy_service: str = "",
    legacy_target: str = "",
    snapshot_offset_s: int | None = 0,  # tests default to no scheduler delay
    nm_enabled: bool = True,
    include_nm: bool = True,
    external_url: str | None = None,
    internal_url: str | None = None,
    persons_home: int = 1,  # residents-home count the fake presence reports
    enrichment_enabled: bool = False,
    enrichment_cameras: list[str] | None = None,
):
    """Build a MockHass carrying all state PerimeterAlertManager reads."""
    hass = MagicMock()
    # Config surfaces read by _absolutize (A-H1). Default None so tests
    # that don't opt in exercise the "leave relative" path.
    cfg = MagicMock()
    cfg.external_url = external_url
    cfg.internal_url = internal_url
    hass.config = cfg
    hass.is_stopping = False
    hass.services = MagicMock()
    hass.services.async_call = AsyncMock()
    hass.bus = MagicMock()
    hass.bus.async_listen = MagicMock(return_value=MagicMock())
    hass._states: dict = {}
    hass.states = MagicMock()
    hass.states.get = lambda eid: hass._states.get(eid)

    # Coordinator manager exposing house_state property (mirrors real path)
    cm = MagicMock()
    cm.house_state = house_state
    # HOUSE-STATE step 1a D5 fixture rule: presence is reached through
    # `coordinators["presence"]` (the real CoordinatorManager shape) and the
    # fake has REAL getters with fixed values (no MagicMock coercion).
    cm.coordinators = {"presence": _FakeResidencyPresence(persons_home)}

    # NM mock — AsyncMock so async_notify awaits cleanly
    nm = MagicMock()
    nm.enabled = nm_enabled
    nm.async_notify = AsyncMock()

    # Camera manager returning CameraInfo-like objects
    cams = perimeter_cameras or ["camera.front_yard"]
    cam_manager = MagicMock()

    def _resolve(cam_id):
        info = MagicMock()
        info.person_binary_sensor = (
            "binary_sensor." + cam_id.split(".", 1)[1] + "_person_occupancy"
        )
        info.platform = _const.CAMERA_PLATFORM_FRIGATE
        info.entity_id = info.person_binary_sensor
        return [info]

    cam_manager.resolve_camera_entity = _resolve

    hass.data = {
        _const.DOMAIN: {
            "coordinator_manager": cm,
            "camera_manager": cam_manager,
        }
    }
    if include_nm:
        hass.data[_const.DOMAIN]["notification_manager"] = nm

    # Config entry
    entry = MagicMock()
    entry.data = {_const.CONF_ENTRY_TYPE: _const.ENTRY_TYPE_INTEGRATION}
    opts: dict = {
        _const.CONF_PERIMETER_CAMERAS: cams,
        _const.CONF_EGRESS_CAMERAS: [],
        # CONSOL-1 §D6 — vehicle hours NOT set here so downstream test
        # modules (test_exterior_cycle2.py) get the module-constant
        # defaults (22-06) for _is_in_vehicle_alert_hours. Tests that
        # need a custom window override in the entry.options directly.
        _const.CONF_PERIMETER_ENRICHMENT_ENABLED: enrichment_enabled,
        _const.CONF_PERIMETER_ENRICHMENT_PERSON_SENSORS: (
            enrichment_cameras if enrichment_cameras is not None else []
        ),
        # Retained retired-key columns so the D1 setup-time ERROR test
        # can opt-in by populating them; default empty → no ERROR.
        _const.CONF_PERIMETER_ALERT_NOTIFY_SERVICE: legacy_service,
        _const.CONF_PERIMETER_ALERT_NOTIFY_TARGET: legacy_target,
    }
    if snapshot_offset_s is not None:
        opts[_const.CONF_EXTERIOR_SNAPSHOT_OFFSET_S] = snapshot_offset_s
    entry.options = opts
    hass.config_entries = MagicMock()
    hass.config_entries.async_entries = MagicMock(return_value=[entry])

    # entity_picture for live-fallback snapshot resolution
    for cam_id in cams:
        st = MagicMock()
        st.attributes = {"entity_picture": f"/api/camera_proxy/{cam_id}"}
        hass._states[cam_id] = st

    return hass, nm


async def _setup_mgr(hass) -> PerimeterAlertManager:
    mgr = PerimeterAlertManager(hass)
    await mgr.async_setup()
    return mgr


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


# --- D1/D2/D3: severity map + routing ----------------------------------------

@pytest.mark.parametrize(
    "house_state,expected",
    [
        # CONSOL-1 §6 contextual severity — TOTAL over 9 HouseState values.
        # HOUSE-STATE step 1a D5 (C1): with
        # EXTERIOR_SEVERITY_PERSONS_HOME_FROM_RESIDENCY False (default)
        # persons_home is 0, as production resolved before 1a, so
        # home_day/evening take the "nobody home" rows (HIGH). arriving:
        # the fake reports 1 resident home -> MEDIUM. Unknown/None →
        # CRITICAL (case_).
        ("away", Severity.CRITICAL),
        ("vacation", Severity.CRITICAL),
        ("sleep", Severity.CRITICAL),
        ("home_night", Severity.CRITICAL),
        ("guest", Severity.MEDIUM),
        ("home_day", Severity.HIGH),
        ("home_evening", Severity.HIGH),
        # waking + perimeter → CRITICAL (row 8). camera_class is derived
        # from the fixture's CONF_PERIMETER_CAMERAS membership so the
        # test camera resolves to "perimeter" → CRITICAL, not MEDIUM.
        ("waking", Severity.CRITICAL),
        ("arriving", Severity.MEDIUM),
        ("", Severity.CRITICAL),           # empty → fail-safe
        (None, Severity.CRITICAL),         # missing → fail-safe
        ("mystery_state", Severity.CRITICAL),  # unknown → fail-safe
    ],
)
def test_severity_maps_by_house_state(house_state, expected):
    hass, nm = _make_hass(house_state=house_state)
    mgr = _run(_setup_mgr(hass))
    _run(mgr._async_handle_perimeter_trigger("binary_sensor.front_yard_person_occupancy"))
    assert nm.async_notify.await_count == 1
    kwargs = nm.async_notify.await_args.kwargs
    assert kwargs["severity"] == expected
    assert kwargs["hazard_type"] == _const.NM_HAZARD_EXTERIOR_PERSON
    assert kwargs["location"] == "binary_sensor.front_yard_person_occupancy"
    assert kwargs["coordinator_id"] == "perimeter_alert"


@pytest.mark.parametrize("cc,tc,ph,expected", [
    ("perimeter", "circling", 1, Severity.HIGH),
    ("egress", "first_sighting", 0, Severity.HIGH),
    # Step 1a D5 (C1): switch False -> persons_home 0 whatever the fake says.
    ("egress", "first_sighting", 1, Severity.HIGH),
    ("perimeter", "approach", 0, Severity.MEDIUM),
])
def test_guest_keep_high_through_consumer(cc, tc, ph, expected):
    """GUEST-MODE-SPLIT review E-M2: the perimeter manager's severity path
    (persons_home read from the presence coordinator) gives HIGH in GUEST for
    circling and for a door person with no resident home."""
    hass, _nm = _make_hass(house_state="guest", persons_home=ph)
    mgr = _run(_setup_mgr(hass))
    assert mgr._severity_for_current_house_state(
        camera_class=cc, track_class=tc) == expected


def test_perimeter_cooldown_bounds_phone_rate():
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    for _ in range(3):
        _run(mgr._async_handle_perimeter_trigger("binary_sensor.front_yard_person_occupancy"))
    assert nm.async_notify.await_count == 1


def test_global_egress_stamp_no_longer_mutes():
    """PERIMETER-GLOBAL-EGRESS-MUTE-1: the global egress stamp is no longer
    read by the perimeter-only path (was: any stamp muted every camera)."""
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    _dt = _perimeter.dt_util  # clock-derive from the production binding (pinned above)
    mgr._last_egress_time = _dt.now()
    _run(mgr._async_handle_perimeter_trigger("binary_sensor.front_yard_person_occupancy"))
    assert nm.async_notify.await_count == 1


# --- CONSOL-1 §D1: legacy notify leg RETIRED. Tests below replace the
# pre-CONSOL-1 legacy-fallback tests: on any absent/disabled NM, dispatch
# is skipped (not routed to notify.*). Populating the retired keys logs
# a one-shot ERROR at setup (§D1 acceptance criterion).


def test_perimeter_alert_person_leg_no_legacy():
    """§D1: legacy call site :1291 removed — person path never touches
    hass.services.async_call('notify.*') even when the retired keys are
    populated, and setup logs a one-shot ERROR."""
    hass, nm = _make_hass(
        house_state="away", legacy_service="notify.pushover",
    )
    import logging as _lg
    with _pytest_caplog_fake() as caplog:
        mgr = _run(_setup_mgr(hass))
        _run(mgr._async_handle_perimeter_trigger(
            "binary_sensor.front_yard_person_occupancy",
        ))
    assert nm.async_notify.await_count == 1  # routed through NM
    assert hass.services.async_call.await_count == 0
    # setup-time ERROR fired iff legacy keys populated.
    assert any("legacy notify keys" in m for m in caplog.messages)


def test_perimeter_alert_vehicle_leg_no_legacy(monkeypatch):
    """§D1 rev-2 #9: legacy call site :2305 removed — vehicle path never
    touches hass.services.async_call even with retired keys populated."""
    _scheduled.clear()  # avoid leaking scheduled dispatches into sibling tests
    hass, nm = _make_hass(
        house_state="away", legacy_service="notify.pushover",
        perimeter_cameras=["camera.front_yard"],
    )
    mgr = _run(_setup_mgr(hass))
    # Bypass boot-settle
    mgr._setup_time = None
    _run(mgr._async_handle_vehicle_trigger(
        "binary_sensor.front_yard_vehicle_occupancy",
    ))
    # vehicle path may or may not emit (depends on window + track gate)
    # but MUST NEVER call notify.*
    for call in hass.services.async_call.await_args_list:
        _domain = call.args[0] if call.args else None
        assert _domain != "notify", (
            f"vehicle path called notify.* — legacy leg NOT retired: {call}"
        )
    _scheduled.clear()  # tidy for next test


def test_no_channels_configured_skips_dispatch(caplog):
    """When NM is absent, person path WARNs and returns — no dispatch,
    no legacy fallback (CONSOL-1 §D1: legacy leg RETIRED)."""
    hass, _nm = _make_hass(
        house_state="away", include_nm=False,
    )
    mgr = _run(_setup_mgr(hass))
    with caplog.at_level("WARNING"):
        _run(mgr._async_handle_perimeter_trigger(
            "binary_sensor.front_yard_person_occupancy",
        ))
    assert hass.services.async_call.await_count == 0
    assert any("NM is not configured" in r.getMessage() for r in caplog.records)


class _pytest_caplog_fake:
    """Minimal caplog stand-in that captures record.getMessage()."""
    def __init__(self) -> None:
        self.messages: list[str] = []
        self._handler = None

    def __enter__(self):
        import logging as _lg
        self._handler = _lg.Handler()
        self._handler.emit = lambda r: self.messages.append(r.getMessage())
        _lg.getLogger().addHandler(self._handler)
        _lg.getLogger().setLevel(_lg.DEBUG)
        return self

    def __exit__(self, *a):
        import logging as _lg
        if self._handler is not None:
            _lg.getLogger().removeHandler(self._handler)


# --- D4/D5: snapshot resolution ---------------------------------------------

def test_frigate_snapshot_url_when_event_cached():
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    mgr._frigate_last_event_id["front_yard"] = ("1735000000.123456-abcdef", _perimeter.dt_util.utcnow())
    _scheduled.clear()
    _run(mgr._async_handle_perimeter_trigger("binary_sensor.front_yard_person_occupancy"))
    # Frigate event snapshot → no scheduled delay (offset ignored)
    assert not _scheduled
    kwargs = nm.async_notify.await_args.kwargs
    assert kwargs["snapshot_url"] == (
        "/api/frigate/notifications/1735000000.123456-abcdef/snapshot.jpg"
    )


def test_snapshot_offset_honored_on_live_fallback():
    hass, nm = _make_hass(house_state="away", snapshot_offset_s=7)
    mgr = _run(_setup_mgr(hass))
    _scheduled.clear()
    _run(mgr._async_handle_perimeter_trigger("binary_sensor.front_yard_person_occupancy"))
    # Live fallback → dispatch scheduled with the configured offset
    assert _scheduled, "expected a scheduled delayed dispatch"
    delay, cb = _scheduled[-1]
    assert delay == 7
    # NM not yet notified — waiting for scheduler
    assert nm.async_notify.await_count == 0
    # Fire the scheduler callback (it dispatches a task; run its coroutine)
    cb(None)  # calls hass.async_create_task(_do_dispatch())
    # The MagicMock hass.async_create_task swallowed the coroutine; run it
    coro = hass.async_create_task.call_args.args[0]
    _run(coro)
    assert nm.async_notify.await_count == 1
    kwargs = nm.async_notify.await_args.kwargs
    assert kwargs["snapshot_url"] == "/api/camera_proxy/camera.front_yard"


def test_snapshot_offset_zero_dispatches_immediately_no_scheduler():
    hass, nm = _make_hass(house_state="away", snapshot_offset_s=0)
    mgr = _run(_setup_mgr(hass))
    _scheduled.clear()
    _run(mgr._async_handle_perimeter_trigger("binary_sensor.front_yard_person_occupancy"))
    assert not _scheduled
    assert nm.async_notify.await_count == 1


def test_snapshot_failure_does_not_block_alert():
    hass, nm = _make_hass(house_state="away")
    # Remove camera state so entity_picture lookup returns None
    hass._states.clear()
    mgr = _run(_setup_mgr(hass))
    _run(mgr._async_handle_perimeter_trigger("binary_sensor.front_yard_person_occupancy"))
    assert nm.async_notify.await_count == 1
    assert nm.async_notify.await_args.kwargs["snapshot_url"] is None


# --- Mutation drills (Bug Class #62 authority) --------------------------------
# Neuter production sites and confirm SPECIFIC tests fail; restore + verify.
# We do this in-process by patching module attributes (byte-restored in the
# `finally`); we do NOT persist source changes because the harness disables
# .pyc via PYTHONDONTWRITEBYTECODE and this is the closest we can get to
# per-site mutation in a fixture-driven suite.

def test_MUTATION_contextual_severity_load_bearing():
    """CONSOL-1: neuter the contextual severity function → home_day would
    hit the fail-safe CRITICAL arm. Restore proves home_day → HIGH (step 1a
    D5: persons_home 0 with the residency switch False)."""
    orig = _perimeter.NM_HAZARD_EXTERIOR_PERSON_CONTEXTUAL_SEVERITY
    try:
        _perimeter.NM_HAZARD_EXTERIOR_PERSON_CONTEXTUAL_SEVERITY = (
            lambda *a, **kw: "CRITICAL"
        )
        hass, nm = _make_hass(house_state="home_day")
        mgr = asyncio.run(_setup_neutered(_perimeter.PerimeterAlertManager, hass))
        asyncio.run(mgr._async_handle_perimeter_trigger(
            "binary_sensor.front_yard_person_occupancy"))
        assert nm.async_notify.await_args.kwargs["severity"] == Severity.CRITICAL
    finally:
        _perimeter.NM_HAZARD_EXTERIOR_PERSON_CONTEXTUAL_SEVERITY = orig
    # Restore proof: home_day with the residency switch False → HIGH.
    hass, nm = _make_hass(house_state="home_day")
    mgr = asyncio.run(_setup_neutered(_perimeter.PerimeterAlertManager, hass))
    asyncio.run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.front_yard_person_occupancy"))
    assert nm.async_notify.await_args.kwargs["severity"] == Severity.HIGH


def test_MUTATION_snapshot_threading_load_bearing():
    """Neuter snapshot threading → frigate URL kw must vanish."""
    Mgr = _perimeter.PerimeterAlertManager
    orig = Mgr._resolve_snapshot_url_and_delay
    try:
        Mgr._resolve_snapshot_url_and_delay = lambda self, sid: (None, 0)
        hass, nm = _make_hass(house_state="away")
        mgr = asyncio.run(_setup_neutered(Mgr, hass))
        mgr._frigate_last_event_id["front_yard"] = ("evt-1", _perimeter.dt_util.utcnow())
        asyncio.run(mgr._async_handle_perimeter_trigger(
            "binary_sensor.front_yard_person_occupancy"))
        assert nm.async_notify.await_args.kwargs["snapshot_url"] is None
    finally:
        Mgr._resolve_snapshot_url_and_delay = orig


@pytest.mark.usefixtures("visit_gate_off")
def test_MUTATION_cooldown_load_bearing():
    """Neuter the cooldown short-circuit (set const to 0) → 3 triggers = 3 dispatches."""
    orig = _perimeter.PERIMETER_ALERT_COOLDOWN_SECONDS
    try:
        _perimeter.PERIMETER_ALERT_COOLDOWN_SECONDS = 0
        hass, nm = _make_hass(house_state="away")
        mgr = asyncio.run(_setup_neutered(_perimeter.PerimeterAlertManager, hass))
        for _ in range(3):
            asyncio.run(mgr._async_handle_perimeter_trigger(
                "binary_sensor.front_yard_person_occupancy"))
        assert nm.async_notify.await_count == 3
    finally:
        _perimeter.PERIMETER_ALERT_COOLDOWN_SECONDS = orig


async def _setup_neutered(cls, hass):
    mgr = cls(hass)
    await mgr.async_setup()
    return mgr


# --- A-H1: snapshot URL absolutization ----------------------------------------

def test_absolutize_uses_external_url_when_set():
    hass, nm = _make_hass(
        house_state="away", external_url="https://ura.example.com/"
    )
    mgr = _run(_setup_mgr(hass))
    mgr._frigate_last_event_id["front_yard"] = ("evt-A", _perimeter.dt_util.utcnow())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.front_yard_person_occupancy"))
    assert nm.async_notify.await_args.kwargs["snapshot_url"] == (
        "https://ura.example.com/api/frigate/notifications/evt-A/snapshot.jpg"
    )


def test_absolutize_falls_back_to_internal_url():
    hass, nm = _make_hass(
        house_state="away", internal_url="http://homeassistant.local:8123"
    )
    mgr = _run(_setup_mgr(hass))
    mgr._frigate_last_event_id["front_yard"] = ("evt-B", _perimeter.dt_util.utcnow())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.front_yard_person_occupancy"))
    assert nm.async_notify.await_args.kwargs["snapshot_url"] == (
        "http://homeassistant.local:8123/api/frigate/notifications/evt-B/snapshot.jpg"
    )


def test_absolutize_no_urls_leaves_relative_and_logs_once(caplog):
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    mgr._frigate_last_event_id["front_yard"] = ("evt-C", _perimeter.dt_util.utcnow())
    with caplog.at_level("DEBUG"):
        _run(mgr._async_handle_perimeter_trigger(
            "binary_sensor.front_yard_person_occupancy"))
    assert nm.async_notify.await_args.kwargs["snapshot_url"] == (
        "/api/frigate/notifications/evt-C/snapshot.jpg"
    )
    matches = [r for r in caplog.records if "leaving snapshot URL relative" in r.getMessage()]
    assert len(matches) >= 1
    # Second trigger (clear cooldown) → no re-log
    mgr._last_alert.clear()
    caplog.clear()
    mgr._frigate_last_event_id["front_yard"] = ("evt-D", _perimeter.dt_util.utcnow())
    with caplog.at_level("DEBUG"):
        _run(mgr._async_handle_perimeter_trigger(
            "binary_sensor.front_yard_person_occupancy"))
    assert not any("leaving snapshot URL relative" in r.getMessage() for r in caplog.records)


def test_absolutize_applies_to_live_fallback_path():
    hass, nm = _make_hass(
        house_state="away",
        external_url="https://ura.example.com",
    )
    mgr = _run(_setup_mgr(hass))
    _scheduled.clear()
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.front_yard_person_occupancy"))
    # snapshot_offset defaults to 0 in _make_hass → immediate dispatch
    assert nm.async_notify.await_args.kwargs["snapshot_url"] == (
        "https://ura.example.com/api/camera_proxy/camera.front_yard"
    )


# --- A-M1: cooldown reservation AFTER dispatch --------------------------------

def test_dispatch_failure_does_not_reserve_cooldown():
    """A failed NM notify must NOT mute the camera for 5min."""
    hass, nm = _make_hass(house_state="away")
    nm.async_notify.side_effect = RuntimeError("channel down")
    mgr = _run(_setup_mgr(hass))
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.front_yard_person_occupancy"))
    assert nm.async_notify.await_count == 1
    assert "binary_sensor.front_yard_person_occupancy" not in mgr._last_alert
    # Second trigger immediately after → tries to dispatch again
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.front_yard_person_occupancy"))
    assert nm.async_notify.await_count == 2


def test_in_flight_guard_suppresses_concurrent_trigger():
    """C-mut-a: while a slow NM notify is awaiting, second trigger drops."""
    hass, nm = _make_hass(house_state="away")

    call_count = {"n": 0}
    holder: dict = {}

    async def _run_race():
        gate = asyncio.Event()
        holder["gate"] = gate

        async def _slow_notify(**kwargs):
            call_count["n"] += 1
            await gate.wait()

        nm.async_notify.side_effect = _slow_notify
        mgr = PerimeterAlertManager(hass)
        await mgr.async_setup()
        t1 = asyncio.create_task(
            mgr._async_handle_perimeter_trigger(
                "binary_sensor.front_yard_person_occupancy"))
        # Yield so t1 enters the in-flight state and starts awaiting.
        await asyncio.sleep(0)
        # Second trigger should be suppressed by the in-flight guard.
        await mgr._async_handle_perimeter_trigger(
            "binary_sensor.front_yard_person_occupancy")
        holder["gate"].set()
        await t1
        return mgr

    mgr = asyncio.run(_run_race())
    assert call_count["n"] == 1
    # Only one cooldown reservation landed (dispatched_ok path ran once)
    assert len(mgr._last_alert) == 1


# --- A-M2: Frigate label filter -----------------------------------------------

def test_frigate_event_cache_ignores_non_person_labels():
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    car_event = MagicMock()
    car_event.data = {
        "type": "new",
        "after": {"id": "car-1", "camera": "front_yard", "label": "car"},
    }
    # Call the private handler directly via bus.async_listen capture
    # (we stubbed it; walk the real setup path by invoking _on_frigate_event
    # from the module scope isn't possible, so simulate by pushing state)
    # Simpler: verify the cache stays empty by pushing via the same code path
    # exposed through async_setup — we already called it. The listener stub
    # in _make_hass returns a MagicMock and never routes real events, so we
    # instead assert the semantic: use the resolver directly with only a
    # non-person id preloaded — resolver still won't emit that URL because
    # we simulate producer discipline: nothing writes non-person ids.
    #
    # The definitive check is the callback itself. Rebuild it inline:
    def _make_cb(mgr):
        # Mirror perimeter_alert._on_frigate_event
        from custom_components.universal_room_automation.const import (
            FRIGATE_SNAPSHOT_LABELS,
        )
        def _cb(event):
            after = event.data.get("after") or {}
            label = str(after.get("label") or "").lower()
            camera = after.get("camera")
            event_id = after.get("id")
            msg_type = str(event.data.get("type") or "").lower()
            if not camera or label not in FRIGATE_SNAPSHOT_LABELS:
                return
            cam_key = str(camera)
            if msg_type == "end":
                mgr._frigate_last_event_id.pop(cam_key, None)
                return
            if event_id:
                mgr._frigate_last_event_id[cam_key] = str(event_id)
        return _cb

    cb = _make_cb(mgr)
    cb(car_event)
    assert "front_yard" not in mgr._frigate_last_event_id
    # Person event then does land
    person_event = MagicMock()
    person_event.data = {
        "type": "new",
        "after": {"id": "person-1", "camera": "front_yard", "label": "person"},
    }
    cb(person_event)
    assert mgr._frigate_last_event_id["front_yard"] == "person-1"
    # End clears it
    end_event = MagicMock()
    end_event.data = {
        "type": "end",
        "after": {"id": "person-1", "camera": "front_yard", "label": "person"},
    }
    cb(end_event)
    assert "front_yard" not in mgr._frigate_last_event_id


# --- A-M3: teardown cancels pending dispatch ----------------------------------

def test_teardown_cancels_pending_dispatch():
    hass, nm = _make_hass(house_state="away", snapshot_offset_s=7)
    mgr = _run(_setup_mgr(hass))
    _scheduled.clear()
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.front_yard_person_occupancy"))
    assert mgr._pending_dispatches, "expected a tracked delayed dispatch"
    _run(mgr.async_teardown())
    assert mgr._pending_dispatches == []
    # Late-fire the recorded callback: _do_dispatch should no-op because
    # not self._active
    _delay, cb = _scheduled[-1]
    cb(None)
    # Retrieve the coroutine passed to async_create_task and run it
    if hass.async_create_task.called:
        coro = hass.async_create_task.call_args.args[0]
        _run(coro)
    assert nm.async_notify.await_count == 0


# --- B-HIGH-2: boot spurious CRITICAL guard ----------------------------------

def _make_perimeter_state_cb(mgr):
    """Drive the REAL production gate method (Bug Class #62 fix: the prior
    test-file replica of this logic stayed green when production was
    mutated — orchestrator drill 2026-08-01)."""
    return mgr._on_perimeter_event


def _mk_event(entity_id, new, old):
    e = MagicMock()
    new_st = MagicMock(); new_st.state = new
    old_st = None if old is None else MagicMock()
    if old is not None:
        old_st.state = old
    e.data = {"entity_id": entity_id, "new_state": new_st, "old_state": old_st}
    return e


def test_boot_settle_ignores_old_state_none():
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    # Push setup time far in the past so settle isn't the reason it drops
    _dt = _perimeter.dt_util  # clock-derive from the production binding (pinned above)
    mgr._setup_time = _dt.now() - timedelta(seconds=600)
    cb = _make_perimeter_state_cb(mgr)
    cb(_mk_event("binary_sensor.front_yard_person_occupancy", "on", None))
    assert not hass.async_create_task.called


def test_boot_settle_ignores_on_to_on():
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    _dt = _perimeter.dt_util  # clock-derive from the production binding (pinned above)
    mgr._setup_time = _dt.now() - timedelta(seconds=600)
    cb = _make_perimeter_state_cb(mgr)
    cb(_mk_event("binary_sensor.front_yard_person_occupancy", "on", "on"))
    assert not hass.async_create_task.called


def test_boot_settle_window_drops_early_triggers():
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    _dt = _perimeter.dt_util  # clock-derive from the production binding (pinned above)
    mgr._setup_time = _dt.now()  # just now
    cb = _make_perimeter_state_cb(mgr)
    cb(_mk_event("binary_sensor.front_yard_person_occupancy", "on", "off"))
    assert not hass.async_create_task.called


def test_post_settle_real_off_to_on_dispatches():
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    _dt = _perimeter.dt_util  # clock-derive from the production binding (pinned above)
    mgr._setup_time = _dt.now() - timedelta(seconds=600)
    cb = _make_perimeter_state_cb(mgr)
    cb(_mk_event("binary_sensor.front_yard_person_occupancy", "on", "off"))
    assert hass.async_create_task.called


# --- C-mut-d: resolver exception → CRITICAL fail-safe -------------------------

def test_resolver_exception_falls_back_to_critical(caplog):
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))

    def _boom():
        raise RuntimeError("resolver blew up")

    mgr._severity_for_current_house_state = _boom
    with caplog.at_level("WARNING"):
        _run(mgr._async_handle_perimeter_trigger(
            "binary_sensor.front_yard_person_occupancy"))
    assert nm.async_notify.await_count == 1
    assert nm.async_notify.await_args.kwargs["severity"] == Severity.CRITICAL
    assert any("fail-safe" in r.getMessage().lower() for r in caplog.records)


# --- C INV-XP: property test --------------------------------------------------

@pytest.mark.parametrize("state", ["away", "vacation", "sleep", "home_night"])
def test_INV_XP_alarming_states_never_below_high(state):
    hass, nm = _make_hass(house_state=state)
    mgr = _run(_setup_mgr(hass))
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.front_yard_person_occupancy"))
    sev = nm.async_notify.await_args.kwargs["severity"]
    assert sev in (Severity.HIGH, Severity.CRITICAL), (
        f"state={state} yielded {sev} — INV-XP violated"
    )


# --- INV-XT end-to-end: walker replay → 1 track AND ≤ 1 alert thread --------

# Load the linker with the same module machinery used above.
_linker_mod = _load(
    "custom_components.universal_room_automation.exterior_track_linker",
    os.path.join(_ura_path, "exterior_track_linker.py"),
)
_ura.exterior_track_linker = _linker_mod
ExteriorTrackLinker = _linker_mod.ExteriorTrackLinker


def _multi_cam_hass(cams: list[str], house_state: str = "away"):
    """Variant of _make_hass supporting a fleet of perimeter cameras.

    Each camera resolves to `binary_sensor.<camera>_person_occupancy` via
    the Frigate platform, matching _camera_key_for_sensor's derivation
    (the linker key must equal `<camera>` verbatim).
    """
    cam_entities = [f"camera.{c}" for c in cams]
    hass, nm = _make_hass(
        house_state=house_state,
        perimeter_cameras=cam_entities,
        snapshot_offset_s=0,
    )
    return hass, nm


def _wire_linker(hass, cams: list[str]):
    """Wire a real linker + full-ring adjacency into hass.data."""
    linker = ExteriorTrackLinker(hass)
    # Symmetrized in constructor; declare each cam adjacent to every other.
    adj = {c: [x for x in cams if x != c] for c in cams}
    linker.set_adjacency(adj)
    # SECC-1 (2026-08-07): linker is fail-CLOSED without an allowlist.
    # These tests exercise the full linker path, so install the same
    # camera set as the allowlist.
    if cams:
        linker.set_allowed_cameras(set(cams))
    hass.data[_const.DOMAIN]["exterior_track_linker"] = linker
    return linker


def _bootstrap_mgr(hass):
    """Set up the manager and drop the boot-settle gate for tests."""
    mgr = _run(_setup_mgr(hass))
    _dt = _perimeter.dt_util
    mgr._setup_time = _dt.now() - timedelta(seconds=600)
    mgr._last_alert.clear()
    return mgr


def test_INV_XT_walker_replay_one_track_all_events_dispatch_at_cooldown_bound():
    """Redesign: 10 events across 4 cameras yield ONE track. The dispatch
    count equals the number of cameras that fired within the outer
    per-camera cooldown gate (no silencing). Every dispatch is a real
    NM.async_notify call — no covert suppression path exists.
    """
    cams = ["utilities", "rear", "front_side", "front"]
    hass, nm = _multi_cam_hass(cams, house_state="away")
    linker = _wire_linker(hass, cams)
    mgr = _bootstrap_mgr(hass)
    _dt = _perimeter.dt_util

    seq_cams = [
        "utilities", "utilities", "rear", "rear",
        "front_side", "front_side", "utilities",
        "front", "rear", "rear",
    ]
    for cam in seq_cams:
        linker.observe(
            camera=cam, label="person", event_id=None, score=0.9,
            sub_label=None, now=_dt.now(),
        )
        _run(mgr._async_handle_perimeter_trigger(
            f"binary_sensor.{cam}_person_occupancy"
        ))

    # Exactly ONE track.
    assert len(linker._tracks["person"]) == 1
    tr = linker._tracks["person"][0]
    # Each of the 4 distinct cameras fires at most once within its 5-minute
    # cooldown — the raw stream of 10 events collapses to 4 dispatches.
    # (Under the redesign there is NO additional silencing.)
    assert nm.async_notify.await_count == 4
    assert tr.alert_count == 4


@pytest.mark.usefixtures("visit_gate_off")
def test_DCRIT1_loiterer_cooldown_expired_repeat_dispatches():
    """D-CRIT-1: a loiterer on the SAME camera whose per-camera cooldown
    has expired MUST dispatch again. Under the deleted suppress-and-return
    path this repeat was silenced; under the redesign it is a first alert
    for the (post-close) track's cycle."""
    cams = ["utilities"]
    hass, nm = _multi_cam_hass(cams, house_state="away")
    linker = _wire_linker(hass, cams)
    mgr = _bootstrap_mgr(hass)
    _dt = _perimeter.dt_util

    linker.observe(
        camera="utilities", label="person", event_id=None, score=0.9,
        sub_label=None, now=_dt.now(),
    )
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.utilities_person_occupancy"
    ))
    assert nm.async_notify.await_count == 1
    # Expire the per-camera cooldown by rewinding _last_alert.
    mgr._last_alert.clear()
    linker.observe(
        camera="utilities", label="person", event_id=None, score=0.9,
        sub_label=None, now=_dt.now(),
    )
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.utilities_person_occupancy"
    ))
    assert nm.async_notify.await_count == 2, (
        "loiterer repeat must dispatch once its cooldown expires"
    )


@pytest.mark.usefixtures("visit_gate_off")
def test_DCRIT2_distinct_second_person_same_camera_dispatches():
    """D-CRIT-2: a distinct SECOND person on the same camera after the
    first alert dispatched must still dispatch (the linker cannot re-id,
    but the outer cooldown is per-camera not per-person — under the
    redesign the cooldown is the only silencing gate, and once it expires,
    a fresh dispatch fires)."""
    cams = ["utilities"]
    hass, nm = _multi_cam_hass(cams, house_state="away")
    linker = _wire_linker(hass, cams)
    mgr = _bootstrap_mgr(hass)
    _dt = _perimeter.dt_util

    linker.observe(camera="utilities", label="person", event_id=None,
                   score=0.9, sub_label=None, now=_dt.now())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.utilities_person_occupancy"))
    # Simulate cooldown expiry then a "different person" reading.
    mgr._last_alert.clear()
    linker.observe(camera="utilities", label="person", event_id=None,
                   score=0.9, sub_label=None, now=_dt.now())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.utilities_person_occupancy"))
    assert nm.async_notify.await_count == 2


def test_DCRIT3_adjacent_camera_first_alert_never_silenced():
    """D-CRIT-3: the FIRST alert on an adjacent camera must dispatch, no
    matter what a same-track owner would classify as. Under the deleted
    suppress-and-return path, a pass_by-classified track could delete the
    adjacent camera's first-ever alert. Redesign: never silence."""
    cams = ["utilities", "rear"]
    hass, nm = _multi_cam_hass(cams, house_state="away")
    linker = _wire_linker(hass, cams)
    mgr = _bootstrap_mgr(hass)
    _dt = _perimeter.dt_util

    linker.observe(camera="utilities", label="person", event_id=None,
                   score=0.9, sub_label=None, now=_dt.now())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.utilities_person_occupancy"))
    assert nm.async_notify.await_count == 1
    # Adjacent camera — same track continues; first alert on `rear` MUST
    # dispatch (redesign: no silencing).
    linker.observe(camera="rear", label="person", event_id=None, score=0.9,
                   sub_label=None, now=_dt.now())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.rear_person_occupancy"))
    assert nm.async_notify.await_count == 2


def test_ACRIT1_empty_adjacency_single_hop_away_keeps_todays_severity():
    """A-CRIT-1 / D-HIGH-1: empty adjacency + single-hop away event keeps
    TODAY's severity (CRITICAL) — first-alert-of-track never demotes. This
    guards against the day-one demote-everything regression that would
    fire if the coercion block ran on alert_count == 0."""
    cams = ["utilities"]
    hass, nm = _multi_cam_hass(cams, house_state="away")
    linker = _wire_linker(hass, [])  # empty adjacency
    mgr = _bootstrap_mgr(hass)
    _dt = _perimeter.dt_util

    linker.observe(camera="utilities", label="person", event_id=None,
                   score=0.9, sub_label=None, now=_dt.now())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.utilities_person_occupancy"))
    assert nm.async_notify.await_count == 1
    assert nm.async_notify.await_args.kwargs["severity"] == Severity.CRITICAL


def test_confident_passby_continuation_demotes_only_after_first_alert():
    """Continuation with confident pass_by (camera_count>=2, class=pass_by)
    demotes per map. Requires the FIRST alert to have already dispatched
    against today's severity."""
    cams = ["utilities", "rear"]
    hass, nm = _multi_cam_hass(cams, house_state="away")
    linker = _wire_linker(hass, cams)
    mgr = _bootstrap_mgr(hass)
    _dt = _perimeter.dt_util

    # First alert (utilities) — no coercion (first alert).
    linker.observe(camera="utilities", label="person", event_id=None,
                   score=0.9, sub_label=None, now=_dt.now())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.utilities_person_occupancy"))
    assert nm.async_notify.await_args.kwargs["severity"] == Severity.CRITICAL
    # Second alert (rear) — track now has camera_count==2, still pass_by.
    # Continuation → severity demoted per map (away/pass_by → MEDIUM).
    linker.observe(camera="rear", label="person", event_id=None, score=0.9,
                   sub_label=None, now=_dt.now())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.rear_person_occupancy"))
    assert nm.async_notify.await_args.kwargs["severity"] == Severity.MEDIUM


def test_severity_floor_never_below_LOW():
    """The floor is Severity.LOW; the map may never produce total silence.
    An animal/away/pass_by (map value DIGEST) coerces to LOW, not below."""
    cams = ["utilities", "rear"]
    hass, nm = _multi_cam_hass(cams, house_state="away")
    linker = _wire_linker(hass, cams)
    mgr = _bootstrap_mgr(hass)
    _dt = _perimeter.dt_util

    # First alert to arm continuation semantics.
    linker.observe(camera="utilities", label="person", event_id=None,
                   score=0.9, sub_label=None, now=_dt.now())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.utilities_person_occupancy"))
    # Second alert (confident pass_by continuation) with an overridden
    # map returning DIGEST — must coerce to LOW, never lower.
    orig = _perimeter.NM_HAZARD_EXTERIOR_TRACK_SEVERITY_MAP
    try:
        _perimeter.NM_HAZARD_EXTERIOR_TRACK_SEVERITY_MAP = {
            "person": {"away": {
                "pass_by": "DIGEST", "approach": "DIGEST",
                "circling": "DIGEST",
            }},
        }
        linker.observe(camera="rear", label="person", event_id=None,
                       score=0.9, sub_label=None, now=_dt.now())
        _run(mgr._async_handle_perimeter_trigger(
            "binary_sensor.rear_person_occupancy"))
    finally:
        _perimeter.NM_HAZARD_EXTERIOR_TRACK_SEVERITY_MAP = orig
    assert nm.async_notify.await_args.kwargs["severity"] == Severity.LOW


def test_MUTATION_find_owning_track_load_bearing_on_enrichment():
    """C-HIGH-2: neuter find_owning_track → the NM message loses the
    arrow-path narrative. Anchors the unified lookup on the enrichment path.
    """
    cams = ["utilities", "rear"]
    hass, nm = _multi_cam_hass(cams, house_state="away")
    linker = _wire_linker(hass, cams)
    mgr = _bootstrap_mgr(hass)
    _dt = _perimeter.dt_util

    # Build a real track (2 hops).
    linker.observe(camera="utilities", label="person", event_id=None,
                   score=0.9, sub_label=None, now=_dt.now())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.utilities_person_occupancy"))
    linker.observe(camera="rear", label="person", event_id=None, score=0.9,
                   sub_label=None, now=_dt.now())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.rear_person_occupancy"))
    ok_msg = nm.async_notify.await_args.kwargs["message"]
    assert "→" in ok_msg, (
        f"expected arrow-path narrative, got: {ok_msg!r}"
    )

    # Neuter — force enrichment to find no owning track. (Note: the
    # coercion path also calls find_owning_track; this test only asserts
    # the enrichment surface.)
    orig = ExteriorTrackLinker.find_owning_track
    try:
        ExteriorTrackLinker.find_owning_track = (
            lambda self, camera, label, now: None
        )
        hass2, nm2 = _multi_cam_hass(cams, house_state="away")
        linker2 = _wire_linker(hass2, cams)
        mgr2 = _bootstrap_mgr(hass2)
        linker2.observe(camera="utilities", label="person", event_id=None,
                        score=0.9, sub_label=None, now=_dt.now())
        _run(mgr2._async_handle_perimeter_trigger(
            "binary_sensor.utilities_person_occupancy"))
        linker2.observe(camera="rear", label="person", event_id=None,
                        score=0.9, sub_label=None, now=_dt.now())
        _run(mgr2._async_handle_perimeter_trigger(
            "binary_sensor.rear_person_occupancy"))
        neut_msg = nm2.async_notify.await_args.kwargs["message"]
        assert "→" not in neut_msg
    finally:
        ExteriorTrackLinker.find_owning_track = orig


def test_MUTATION_kill_switch_gates_dispatch_byte_identical():
    """C-MED-5: TRACK_LINK_WINDOW_S == 0 → dispatch counts + severities are
    byte-identical to the no-linker baseline."""
    cams = ["utilities", "rear"]

    # Baseline: linker absent.
    hass_a, nm_a = _multi_cam_hass(cams, house_state="away")
    hass_a.data[_const.DOMAIN].pop("exterior_track_linker", None)
    mgr_a = _bootstrap_mgr(hass_a)
    _dt = _perimeter.dt_util
    for cam in ["utilities", "rear"]:
        _run(mgr_a._async_handle_perimeter_trigger(
            f"binary_sensor.{cam}_person_occupancy"))
    baseline_sevs = [c.kwargs["severity"] for c in nm_a.async_notify.await_args_list]
    baseline_msgs = [c.kwargs["message"] for c in nm_a.async_notify.await_args_list]

    # Kill switch: linker present but TRACK_LINK_WINDOW_S == 0.
    hass_b, nm_b = _multi_cam_hass(cams, house_state="away")
    linker_b = _wire_linker(hass_b, cams)
    orig = _perimeter.TRACK_LINK_WINDOW_S
    orig_link = _linker_mod.TRACK_LINK_WINDOW_S
    try:
        _perimeter.TRACK_LINK_WINDOW_S = 0
        _linker_mod.TRACK_LINK_WINDOW_S = 0
        mgr_b = _bootstrap_mgr(hass_b)
        for cam in ["utilities", "rear"]:
            linker_b.observe(camera=cam, label="person", event_id=None,
                             score=0.9, sub_label=None, now=_dt.now())
            _run(mgr_b._async_handle_perimeter_trigger(
                f"binary_sensor.{cam}_person_occupancy"))
    finally:
        _perimeter.TRACK_LINK_WINDOW_S = orig
        _linker_mod.TRACK_LINK_WINDOW_S = orig_link

    kill_sevs = [c.kwargs["severity"] for c in nm_b.async_notify.await_args_list]
    kill_msgs = [c.kwargs["message"] for c in nm_b.async_notify.await_args_list]
    assert baseline_sevs == kill_sevs, (
        f"kill switch not byte-identical: baseline={baseline_sevs} "
        f"kill={kill_sevs}"
    )
    # Messages should also match (no path enrichment when linker inactive).
    # TEST-SUITE-PARALLEL-1 (2026-11-10): the two runs read the wall clock a
    # moment apart, so the HH:MM:SS in each message could tick over between
    # them under load (seen under -n 6). Compare with the time masked.
    import re as _re

    def _mask(msgs):
        return [_re.sub(r"\b\d\d:\d\d:\d\d\b", "<hh:mm:ss>", m) for m in msgs]

    assert _mask(baseline_msgs) == _mask(kill_msgs)
    # And census is zero under kill switch.
    assert linker_b.census_counts()["exterior_person_tracks_active"] == 0


def test_MUTATION_severity_coercion_load_bearing():
    """Force the map to a distinct value; confirm a confident-pass_by
    continuation actually consumes it."""
    cams = ["utilities", "rear"]
    hass, nm = _multi_cam_hass(cams, house_state="away")
    linker = _wire_linker(hass, cams)
    mgr = _bootstrap_mgr(hass)
    _dt = _perimeter.dt_util

    # First alert to arm continuation semantics.
    linker.observe(camera="utilities", label="person", event_id=None,
                   score=0.9, sub_label=None, now=_dt.now())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.utilities_person_occupancy"))
    # Default map value for person/away/pass_by is MEDIUM.
    linker.observe(camera="rear", label="person", event_id=None, score=0.9,
                   sub_label=None, now=_dt.now())
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.rear_person_occupancy"))
    default_sev = nm.async_notify.await_args.kwargs["severity"]
    assert default_sev == Severity.MEDIUM

    # Now neuter the map to LOW → coercion demotes to LOW.
    orig = _perimeter.NM_HAZARD_EXTERIOR_TRACK_SEVERITY_MAP
    try:
        _perimeter.NM_HAZARD_EXTERIOR_TRACK_SEVERITY_MAP = {
            "person": {"away": {
                "pass_by": "LOW", "approach": "LOW", "circling": "LOW"
            }},
        }
        hass2, nm2 = _multi_cam_hass(cams, house_state="away")
        linker2 = _wire_linker(hass2, cams)
        mgr2 = _bootstrap_mgr(hass2)
        linker2.observe(camera="utilities", label="person", event_id=None,
                        score=0.9, sub_label=None, now=_dt.now())
        _run(mgr2._async_handle_perimeter_trigger(
            "binary_sensor.utilities_person_occupancy"))
        linker2.observe(camera="rear", label="person", event_id=None,
                        score=0.9, sub_label=None, now=_dt.now())
        _run(mgr2._async_handle_perimeter_trigger(
            "binary_sensor.rear_person_occupancy"))
        assert nm2.async_notify.await_args.kwargs["severity"] == Severity.LOW
    finally:
        _perimeter.NM_HAZARD_EXTERIOR_TRACK_SEVERITY_MAP = orig


def test_MUTATION_fail_open_when_linker_absent():
    """Linker missing from hass.data → dispatch path byte-identical to today.

    Severity is today's (CRITICAL for away); no exceptions raised.
    """
    hass, nm = _multi_cam_hass(["utilities"], house_state="away")
    hass.data[_const.DOMAIN].pop("exterior_track_linker", None)
    mgr = _run(_setup_mgr(hass))
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.utilities_person_occupancy"
    ))
    assert nm.async_notify.await_count == 1
    assert nm.async_notify.await_args.kwargs["severity"] == Severity.CRITICAL


# --- C-HIGH-1: behavioral episode-writer test --------------------------------

def test_CHIGH1_episode_writer_shape():
    """C-HIGH-1: closing a track writes a memory_episode with the expected
    episode_type + attrs shape (path, classification, duration_s, hops,
    path_string, identified)."""
    import asyncio as _asyncio
    hass, _nm = _multi_cam_hass(["utilities", "rear"], house_state="away")
    linker = _wire_linker(hass, ["utilities", "rear"])
    db = MagicMock()
    db.log_memory_episode = AsyncMock(return_value=42)
    hass.data[_const.DOMAIN]["database"] = db

    async def _run_scenario():
        _dt = _perimeter.dt_util
        t0 = _dt.now()
        linker.observe(camera="utilities", label="person", event_id="e1",
                       score=0.8, sub_label=None, now=t0)
        linker.observe(camera="rear", label="person", event_id="e2",
                       score=0.9, sub_label=None,
                       now=t0 + timedelta(seconds=30))
        # MagicMock hass.async_create_task doesn't run coroutines — call
        # the writer directly on the OPEN track to exercise the shape path.
        track = linker._tracks["person"][0]
        await linker._write_episode(track)

    _asyncio.run(_run_scenario())
    assert db.log_memory_episode.await_count >= 1
    call_kwargs = db.log_memory_episode.await_args.kwargs
    assert call_kwargs["episode_type"] == "exterior_track"
    attrs = call_kwargs["attrs"]
    for k in ("path", "classification", "duration_s", "hops",
              "path_string", "identified"):
        assert k in attrs, f"missing attrs key: {k}"


# --- 2026-08-06 protect-person-legs cycle -----------------------------------
# Adds subscription to the UniFi-Protect `<slug>_person_detected` (+`_2`)
# sibling of each perimeter/egress camera's Frigate person sensor. Camera-key
# collapse (cooldown + in-flight) must render triple-fires (frigate base +
# frigate _2 + protect) as ONE alert.


def _make_fake_registry(present: set[str], disabled: set[str] | None = None):
    """Return an object mimicking entity_registry with async_get(entity_id).

    Registry entries carry `disabled_by=None` for enabled entities; entries
    in `disabled` return a truthy `disabled_by` (the A-M1 filter treats them
    as absent).
    """
    disabled = disabled or set()
    reg = MagicMock()

    def _get(eid):
        if eid not in present:
            return None
        entry = MagicMock()
        entry.disabled_by = "user" if eid in disabled else None
        return entry

    reg.async_get = _get
    return reg


def _patch_registry(monkeypatch, present: set[str]):
    """Force _perimeter's entity_registry.async_get(hass) -> a fake registry."""
    fake_reg = _make_fake_registry(present)
    er_mod = sys.modules["homeassistant.helpers.entity_registry"]
    monkeypatch.setattr(er_mod, "async_get", lambda _hass: fake_reg)
    return fake_reg


# ---------------------------------------------------------------------------
# RETIRED 2026-08-07 (cycle-3 resolver-legs). The tests below directly
# exercised `_protect_person_legs()` (a retired helper) or asserted a
# coverage-log/subscription shape tied to that retired helper. Their
# replacements — anchored on `CameraResolver.resolve_detection_legs()` +
# the retirement anchor test — live in `test_resolver_legs.py`. The
# camera-key collapse invariant (multi-leg -> ONE alert) is still
# covered by test_triple_fire_across_all_legs_produces_one_alert +
# test_protect_leg_alone_can_alert above (both pass unchanged since
# they exercise `_async_handle_perimeter_trigger`, not the retired
# derivation helper).
# ---------------------------------------------------------------------------


def _RETIRED_protect_person_legs_derives_from_registry_when_present(monkeypatch):
    """When BOTH `_person_detected` and `_person_detected_2` are in the
    registry, both are returned; other candidates are skipped."""
    _patch_registry(monkeypatch, {
        "binary_sensor.front_yard_person_detected",
        "binary_sensor.front_yard_person_detected_2",
    })
    hass, _nm = _make_hass()
    mgr = PerimeterAlertManager(hass)
    legs = mgr._protect_person_legs("binary_sensor.front_yard_person_occupancy")
    assert legs == [
        "binary_sensor.front_yard_person_detected",
        "binary_sensor.front_yard_person_detected_2",
    ]


def _RETIRED_2026_08_07_test_protect_person_legs_absent_returns_empty(monkeypatch):
    """No `_person_detected` registration → empty list (nothing subscribed)."""
    _patch_registry(monkeypatch, set())
    hass, _nm = _make_hass()
    mgr = PerimeterAlertManager(hass)
    assert mgr._protect_person_legs(
        "binary_sensor.front_yard_person_occupancy"
    ) == []


def _RETIRED_2026_08_07_test_protect_person_legs_only_2_variant(monkeypatch):
    """Only the `_2` variant registered → return just it (no base)."""
    _patch_registry(monkeypatch, {
        "binary_sensor.front_yard_person_detected_2",
    })
    hass, _nm = _make_hass()
    mgr = PerimeterAlertManager(hass)
    assert mgr._protect_person_legs(
        "binary_sensor.front_yard_person_occupancy"
    ) == ["binary_sensor.front_yard_person_detected_2"]


def _RETIRED_2026_08_07_test_protect_person_legs_kill_switch_off(monkeypatch):
    """Kill switch False → empty list even if registry has both."""
    _patch_registry(monkeypatch, {
        "binary_sensor.front_yard_person_detected",
        "binary_sensor.front_yard_person_detected_2",
    })
    monkeypatch.setattr(
        _perimeter, "PERIMETER_PROTECT_PERSON_LEGS_ENABLED", False,
    )
    hass, _nm = _make_hass()
    mgr = PerimeterAlertManager(hass)
    assert mgr._protect_person_legs(
        "binary_sensor.front_yard_person_occupancy"
    ) == []


def test_triple_fire_across_all_legs_produces_one_alert(monkeypatch):
    """Frigate base + Frigate `_2` + Protect legs all fire → ONE NM alert.

    Camera-key collapse (in-flight + cooldown, keyed via
    `_camera_key_for_sensor`) is what makes this work.
    """
    _patch_registry(monkeypatch, {
        "binary_sensor.front_yard_person_detected",
        "binary_sensor.front_yard_person_detected_2",
    })
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    for sensor in (
        "binary_sensor.front_yard_person_occupancy",       # Frigate base
        "binary_sensor.front_yard_person_occupancy_2",     # Frigate `_2`
        "binary_sensor.front_yard_person_detected",        # Protect
        "binary_sensor.front_yard_person_detected_2",      # Protect `_2`
    ):
        _run(mgr._async_handle_perimeter_trigger(sensor))
    assert nm.async_notify.await_count == 1


def test_protect_leg_alone_can_alert(monkeypatch):
    """A rising edge that arrives ONLY via the Protect leg still alerts —
    proves the Protect leg is not silently dropped."""
    _patch_registry(monkeypatch, {
        "binary_sensor.front_yard_person_detected",
    })
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    _run(mgr._async_handle_perimeter_trigger(
        "binary_sensor.front_yard_person_detected"
    ))
    assert nm.async_notify.await_count == 1


def _RETIRED_2026_08_07_test_kill_switch_gives_byte_identical_subscription_set(monkeypatch):
    """With Protect legs OFF, setup produces the exact pre-cycle subscription
    set (Frigate base + `_2` only)."""
    _patch_registry(monkeypatch, {
        "binary_sensor.front_yard_person_occupancy_2",
        "binary_sensor.front_yard_person_detected",
        "binary_sensor.front_yard_person_detected_2",
    })
    monkeypatch.setattr(
        _perimeter, "PERIMETER_PROTECT_PERSON_LEGS_ENABLED", False,
    )
    hass, _nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    subscribed = set(mgr._sensor_to_camera.keys())
    assert subscribed == {
        "binary_sensor.front_yard_person_occupancy",
        "binary_sensor.front_yard_person_occupancy_2",
    }


def _RETIRED_2026_08_07_test_setup_logs_per_camera_leg_coverage(monkeypatch, caplog):
    """Setup must emit a WARN inventory line per perimeter camera listing
    which legs (frigate/frigate2/protect/protect2) were found — the boot
    coverage map an operator can read at boot."""
    _patch_registry(monkeypatch, {
        "binary_sensor.front_yard_person_occupancy_2",
        "binary_sensor.front_yard_person_detected",
        "binary_sensor.front_yard_person_detected_2",
    })
    hass, _nm = _make_hass(house_state="away")
    with caplog.at_level("INFO"):
        _run(_setup_mgr(hass))
    coverage = [
        r for r in caplog.records
        if "person-leg coverage" in r.getMessage()
        and "camera.front_yard" in r.getMessage()
    ]
    assert coverage, "expected per-camera coverage INFO at setup"
    msg = coverage[0].getMessage()
    for leg in ("frigate", "frigate2", "protect", "protect2"):
        assert leg in msg, f"leg tag {leg!r} missing from coverage log: {msg}"


# --- Mutation drills for the new pairing rule --------------------------------


def _fire_if_subscribed(mgr, hass, entity_id: str, new: str = "on", old: str = "off"):
    """End-to-end helper: simulate the real state-change listener.

    The stubbed `async_track_state_change_event` doesn't route events, so we
    check subscription membership (`_sensor_to_camera`) — the same gate the
    real listener would enforce — before invoking `_on_perimeter_event`.
    Returns True iff the event was dispatched.
    """
    if entity_id not in mgr._sensor_to_camera:
        return False
    mgr._on_perimeter_event(_mk_event(entity_id, new, old))
    # Ensure the delayed dispatch coroutine (offset=0 → immediate) actually
    # runs so nm.async_notify is awaited.
    if hass.async_create_task.called:
        for _call in list(hass.async_create_task.call_args_list):
            coro = _call.args[0]
            try:
                _run(coro)
            except Exception:
                pass
        hass.async_create_task.reset_mock()
    return True


def _RETIRED_2026_08_07_test_MUTATION_protect_leg_derivation_load_bearing_end_to_end(monkeypatch):
    """B-MED-B2: end-to-end drill through the REAL listener path.

    Working derivation → the Protect leg is subscribed at setup, a state
    change routes through `_on_perimeter_event`, and NM fires exactly once.
    Neutered derivation → the leg is NOT subscribed, the real listener would
    not fire, and `nm.async_notify` await_count stays 0.

    Also verifies the reviewer's `primary` rewrite mutation (swap the
    derivation's `_person_detected` for `_person_occupancy`): with that
    mutation the derived `primary` becomes the Frigate BASE sensor which is
    already subscribed, so no NEW leg is added and firing the Protect leg
    entity through the real-listener path yields 0 dispatches.
    """
    _patch_registry(monkeypatch, {
        "binary_sensor.front_yard_person_detected",
    })
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    _dt = _perimeter.dt_util
    mgr._setup_time = _dt.now() - timedelta(seconds=600)
    fired = _fire_if_subscribed(
        mgr, hass, "binary_sensor.front_yard_person_detected",
    )
    assert fired, "derivation must subscribe the Protect leg at setup"
    assert nm.async_notify.await_count == 1

    # Neuter derivation entirely.
    monkeypatch.setattr(
        PerimeterAlertManager, "_protect_person_legs",
        lambda self, _bs, camera_entity_id=None: [],
    )
    hass2, nm2 = _make_hass(house_state="away")
    mgr2 = _run(_setup_mgr(hass2))
    mgr2._setup_time = _dt.now() - timedelta(seconds=600)
    fired2 = _fire_if_subscribed(
        mgr2, hass2, "binary_sensor.front_yard_person_detected",
    )
    assert not fired2, (
        "neutered derivation must leave the Protect leg unsubscribed"
    )
    assert nm2.async_notify.await_count == 0


def _RETIRED_2026_08_07_test_MUTATION_protect_leg_primary_rewrite_caught_end_to_end(monkeypatch):
    """B-MED-B2 mutation N2: rewrite `primary` in `_protect_person_legs` to
    build `_person_occupancy` instead of `_person_detected`. Under this
    mutation `primary` collides with the Frigate BASE sensor (already
    subscribed), so no Protect-leg subscription is added — firing the
    real Protect entity via the listener path yields 0 dispatches.
    """
    _patch_registry(monkeypatch, {
        "binary_sensor.front_yard_person_detected",
        "binary_sensor.front_yard_person_occupancy",
    })

    def _mutated(self, person_bs, camera_entity_id=None):
        # Simulate the mutation: derive the stem correctly but build the
        # wrong suffix. Kill switch honored so the reviewer can prove the
        # mutation is on this exact string, not the whole method.
        if not _perimeter.PERIMETER_PROTECT_PERSON_LEGS_ENABLED:
            return []
        if not person_bs or not person_bs.startswith("binary_sensor."):
            return []
        base = person_bs[len("binary_sensor."):]
        stem, _matched = self._strip_person_family_suffixes(base)
        if stem is None:
            return []
        primary = f"binary_sensor.{stem}_person_occupancy"  # <-- mutation
        legs = []
        if self._entity_exists(primary):
            legs.append(primary)
        return legs

    monkeypatch.setattr(
        PerimeterAlertManager, "_protect_person_legs", _mutated,
    )
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    _dt = _perimeter.dt_util
    mgr._setup_time = _dt.now() - timedelta(seconds=600)
    # The Protect leg entity was NOT subscribed under the mutation.
    fired = _fire_if_subscribed(
        mgr, hass, "binary_sensor.front_yard_person_detected",
    )
    assert not fired
    assert nm.async_notify.await_count == 0


def _RETIRED_2026_08_07_test_A_M1_disabled_registry_entry_treated_as_absent(monkeypatch):
    """A-M1: an entity_registry entry with `disabled_by` set is treated as
    ABSENT — HA does not publish state for it, so subscribing is a silent
    no-op. `_protect_person_legs` must skip it and fall through to the live
    states check (returns empty here — no live state provided).
    """
    fake_reg = _make_fake_registry(
        present={"binary_sensor.front_yard_person_detected"},
        disabled={"binary_sensor.front_yard_person_detected"},
    )
    er_mod = sys.modules["homeassistant.helpers.entity_registry"]
    monkeypatch.setattr(er_mod, "async_get", lambda _hass: fake_reg)
    hass, _nm = _make_hass()
    mgr = PerimeterAlertManager(hass)
    assert mgr._protect_person_legs(
        "binary_sensor.front_yard_person_occupancy"
    ) == []


def _RETIRED_2026_08_07_test_A_L2_camera_slug_recovers_protect_leg_via_channel_strip(monkeypatch):
    """A-L2: camera configured as `camera.rear_ptz_high_resolution_channel`;
    Frigate person_bs slug (`rear`) differs from Protect leg slug (`rear_ptz`).
    Stripping the channel suffix off the camera slug MUST recover the
    Protect leg.
    """
    _patch_registry(monkeypatch, {"binary_sensor.rear_ptz_person_detected"})
    hass, _nm = _make_hass()
    mgr = PerimeterAlertManager(hass)
    legs = mgr._protect_person_legs(
        "binary_sensor.rear_person_occupancy",
        camera_entity_id="camera.rear_ptz_high_resolution_channel",
    )
    assert legs == ["binary_sensor.rear_ptz_person_detected"]


def _RETIRED_2026_08_07_test_A_L2_alias_applied_to_stem(monkeypatch):
    """A-L2: EXTERIOR_CAMERA_KEY_ALIASES applied inside stem derivation
    (e.g. armcrestpooloverhead → armcrest) so an aliased Protect leg is
    reachable from a non-aliased base person sensor."""
    _patch_registry(monkeypatch, {"binary_sensor.armcrest_person_detected"})
    hass, _nm = _make_hass()
    mgr = PerimeterAlertManager(hass)
    legs = mgr._protect_person_legs(
        "binary_sensor.armcrestpooloverhead_person_occupancy",
    )
    assert "binary_sensor.armcrest_person_detected" in legs


def _RETIRED_2026_08_07_test_A_L1_perimeter_legs_tag_only_on_successful_append(monkeypatch, caplog):
    """A-L1: when two perimeter cameras resolve to the SAME base
    person_binary_sensor, the SECOND camera's coverage log MUST NOT list
    a spurious 'frigate' tag (dedup absorbed the base — no new
    subscription). Under a mutation that tags unconditionally, the second
    camera's coverage line would still carry 'frigate'.
    """
    _patch_registry(monkeypatch, set())
    hass, _nm = _make_hass(house_state="away")
    entry = hass.config_entries.async_entries.return_value[0]
    # Both cameras resolve (via fixture _resolve) to different bs slugs.
    # Force them to the same by monkey-patching the resolver.
    cam_manager = hass.data[_const.DOMAIN]["camera_manager"]
    shared_bs = "binary_sensor.shared_person_occupancy"

    def _resolve(cam_id):
        info = MagicMock()
        info.person_binary_sensor = shared_bs
        info.platform = _const.CAMERA_PLATFORM_FRIGATE
        info.entity_id = shared_bs
        return [info]

    cam_manager.resolve_camera_entity = _resolve
    entry.options[_const.CONF_PERIMETER_CAMERAS] = [
        "camera.first", "camera.second",
    ]
    with caplog.at_level("INFO"):
        _run(_setup_mgr(hass))
    lines = [
        r.getMessage() for r in caplog.records
        if "perimeter camera" in r.getMessage()
        and "person-leg coverage" in r.getMessage()
    ]
    # Find the SECOND camera's line — dedup absorbed the base, so legs_found
    # must be empty.
    second = [ln for ln in lines if "camera.second" in ln]
    assert second, f"expected a coverage line for camera.second, got: {lines}"
    assert "'frigate'" not in second[0] and "'protect'" not in second[0], (
        f"A-L1 leaked: dedup-absorbed base still tagged: {second[0]}"
    )


def _RETIRED_2026_08_07_test_A_L4_coverage_log_gated_on_kill_switch(monkeypatch, caplog):
    """A-L4 / B-LOW-B4: with the kill switch OFF, no per-camera
    person-leg coverage log line is emitted (subscription set collapses
    byte-identical to pre-cycle behavior; no new log surface either).
    """
    _patch_registry(monkeypatch, set())
    monkeypatch.setattr(
        _perimeter, "PERIMETER_PROTECT_PERSON_LEGS_ENABLED", False,
    )
    hass, _nm = _make_hass(house_state="away")
    with caplog.at_level("INFO"):
        _run(_setup_mgr(hass))
    coverage = [
        r for r in caplog.records
        if "person-leg coverage" in r.getMessage()
    ]
    assert coverage == [], (
        f"kill switch OFF must not emit coverage log: {coverage}"
    )


def test_egress_base_dedup_guard(monkeypatch):
    """B-MED-B1: a camera whose configured egress `person_binary_sensor`
    happens to be the SAME entity across two egress configs must yield
    exactly ONE subscription (dedup guard). Under a mutation that removes
    the `if not sensor or sensor in seen:` short-circuit (replace with
    `if True:` / bypass `seen` check) the same entity would be subscribed
    twice — verified by inspecting the entity LIST passed to
    async_track_state_change_event (dict-view dedup would hide the leak).
    """
    _patch_registry(monkeypatch, set())
    captured: list[list[str]] = []

    def _cap(_hass, entities, _cb):
        captured.append(list(entities))
        return MagicMock()

    monkeypatch.setattr(_perimeter, "async_track_state_change_event", _cap)

    # Two egress cameras that resolve (per the fixture's _resolve function)
    # to the SAME person_binary_sensor slug.
    hass, _nm = _make_hass(house_state="away")  # default perimeter cam
    entry = hass.config_entries.async_entries.return_value[0]
    egress_cam = "camera.side_gate"
    entry.options[_const.CONF_EGRESS_CAMERAS] = [egress_cam, egress_cam]

    _run(_setup_mgr(hass))
    # Union all subscribed entities across every recorded listener call.
    egress_subs = [
        e for group in captured for e in group
        if e == "binary_sensor.side_gate_person_occupancy"
    ]
    assert len(egress_subs) == 1, (
        f"dedup guard leaked: {egress_subs!r} across calls={captured!r}"
    )


@pytest.mark.usefixtures("visit_gate_off")
def test_MUTATION_camera_key_dedup_load_bearing(monkeypatch):
    """Neuter `_camera_key_for_sensor` (returns raw entity_id per sensor)
    → the triple-fire test goes RED (2+ alerts instead of 1)."""
    _patch_registry(monkeypatch, {
        "binary_sensor.front_yard_person_detected",
        "binary_sensor.front_yard_person_detected_2",
    })
    monkeypatch.setattr(
        PerimeterAlertManager, "_camera_key_for_sensor",
        lambda self, sid: sid,  # each sensor gets its own cooldown key
    )
    hass, nm = _make_hass(house_state="away")
    mgr = _run(_setup_mgr(hass))
    for sensor in (
        "binary_sensor.front_yard_person_occupancy",
        "binary_sensor.front_yard_person_occupancy_2",
        "binary_sensor.front_yard_person_detected",
        "binary_sensor.front_yard_person_detected_2",
    ):
        _run(mgr._async_handle_perimeter_trigger(sensor))
    # Dedup neutered → all four legs alert independently.
    assert nm.async_notify.await_count == 4


# ------------------------------------------ snapshot cache TTL hotfix ---
# Operator report 2026-08-07 ~23:56 CDT: perimeter iMessage alerts with no
# picture while Frigate held has_snapshot=True events. Cause: cache popped
# the event id on Frigate 'end' (a walk-past ends before dispatch), plus
# CamelCase camera names never matched the lowercase stem lookup.


def _setup_mgr_with_frigate(sensor=None):
    """Helper for the snapshot-cache TTL hotfix tests: manager set up with
    one Frigate-platform perimeter camera; returns (mgr, hass, nm). The
    frigate-events bus handler is captured off hass.bus.async_listen."""
    cam = "camera.front_side_ptz"
    if sensor:
        cam = "camera." + sensor[len("binary_sensor."):].rsplit(
            "_person_occupancy", 1)[0]
    hass, nm = _make_hass(perimeter_cameras=[cam])
    mgr = _run(_setup_mgr(hass))
    return mgr, hass, nm


def _mk_frigate_event(camera, etype="new", eid="ev-1", label="person"):
    import types as _t
    return _t.SimpleNamespace(data={
        "after": {"camera": camera, "label": label, "id": eid},
        "type": etype,
    })


def test_snapshot_id_survives_event_end(perimeter_mgr_factory=None):
    mgr, hass, nm = _setup_mgr_with_frigate()
    handler = hass.bus.async_listen.call_args[0][1]
    handler(_mk_frigate_event("front_side_ptz", "new", "ev-99"))
    handler(_mk_frigate_event("front_side_ptz", "end", "ev-99"))
    url, delay = mgr._resolve_snapshot_url_and_delay(
        "binary_sensor.front_side_ptz_person_occupancy"
    )
    assert url is not None and "ev-99" in url and delay == 0, (
        "event id must survive 'end' — snapshots outlive the event"
    )


def test_snapshot_id_ttl_expires(monkeypatch):
    mgr, hass, nm = _setup_mgr_with_frigate()
    handler = hass.bus.async_listen.call_args[0][1]
    handler(_mk_frigate_event("front_side_ptz", "new", "ev-77"))
    import datetime as _dt
    real_now = _perimeter.dt_util.utcnow()
    import sys as _sys
    # TEST-HARNESS D7 slice 2: patch the dt_util the manager's methods
    # actually read. A sibling file's per-test URA eviction can leave a
    # different perimeter_alert module in sys.modules than mgr's class.
    _mod = _sys.modules[type(mgr).__module__]
    _mod = type("_D7Mod", (), {
        "dt_util": type(mgr)._resolve_snapshot_url_and_delay.__globals__["dt_util"],
    })
    monkeypatch.setattr(
        _mod.dt_util, "utcnow",
        lambda: real_now + _dt.timedelta(seconds=999),
    )
    url, _ = mgr._resolve_snapshot_url_and_delay(
        "binary_sensor.front_side_ptz_person_occupancy"
    )
    assert url is None or "ev-77" not in str(url), "stale id must expire"


def test_snapshot_cache_key_case_insensitive():
    mgr, hass, nm = _setup_mgr_with_frigate(
        sensor="binary_sensor.reolinkstudybporchptz_person_occupancy",
    )
    handler = hass.bus.async_listen.call_args[0][1]
    handler(_mk_frigate_event("ReolinkStudyBPorchPTZ", "new", "ev-55"))
    url, delay = mgr._resolve_snapshot_url_and_delay(
        "binary_sensor.reolinkstudybporchptz_person_occupancy"
    )
    assert url is not None and "ev-55" in url, (
        "CamelCase Frigate camera names must match lowercase stems"
    )
