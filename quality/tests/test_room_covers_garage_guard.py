"""Tests for ROOM-COVERS-NO-GARAGE-DOOR-GUARD-1.

Verifies the room-tier cover automation refuses to open/close covers whose
``device_class`` is ``garage`` or ``gate`` (Security-owned) at every
writer path, and that a co-resident shade in the same room still actuates.

Two guard sites are exercised so a per-site mutation drill can neuter
either independently:

  1. ``automation._get_available_covers``  — filters garage/gate covers
     out of the pre-computed list handed to every writer path.
  2. ``automation._send_covers_with_verify`` — defence-in-depth at the
     choke point in case a direct caller bypasses the pre-filter.

Mutation drill (per Tier-1 build brief):
  * Neuter guard at (1): edit ``_get_available_covers`` to remove the
    ``is_security_owned_cover`` skip → ``test_get_available_covers_filters_garage_and_gate``
    goes red. Restore + clear ``__pycache__`` to recover green.
  * Neuter guard at (2): edit ``_send_covers_with_verify`` to remove the
    ``is_security_owned_cover`` filter block →
    ``test_send_covers_with_verify_refuses_garage_direct`` goes red.
"""
from __future__ import annotations

import asyncio
import importlib
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Scoped (census-p2 full run, 2026-11-14): unscoped, the module-level
# ``_install_stub_entity_registry()`` below wrote ``async_get`` onto the REAL
# ``homeassistant.helpers.entity_registry`` at collection time and never
# restored it, so every later real-hass test saw this file's fake registry
# (victims: test_census_awareness_surface authority-switch default,
# test_crossing_ledger_wiring registry tests). Same fix as 75bd75e1: enter an
# attrs-restoring import scope for the import-time stubs, exit it after
# cover_ownership loads, and re-install them for this file's tests only.
from _d7_isolation import import_scope as _d7_import_scope, reinstall as _d7_reinstall  # noqa: E402

_D7_SCOPE = _d7_import_scope(attrs=True)
_D7_INSTALLED = _D7_SCOPE.__enter__()

# Reuse the module-level HA-shim scaffolding from test_cover_verify.
# Importing it registers the stub modules in sys.modules and loads the
# real ``automation`` + ``const`` under ``custom_components.universal_room_automation``.
import test_cover_verify as _cv  # noqa: F401,E402  (side effects)

_automation = sys.modules["custom_components.universal_room_automation.automation"]
RoomAutomation = _automation.RoomAutomation


# ---------------------------------------------------------------------------
# State/registry shim: extends _FakeState with a device_class attribute.
# ---------------------------------------------------------------------------

class _FakeState:
    def __init__(self, state: str, device_class: str | None = None):
        self.state = state
        self.attributes = {"device_class": device_class} if device_class else {}


class _FakeStates:
    def __init__(self):
        self._map: dict[str, _FakeState] = {}

    def set(self, entity_id: str, state: str, device_class: str | None = None):
        self._map[entity_id] = _FakeState(state, device_class)
        # Mirror into the registry stub so the choke-point registry-only
        # guard also sees the device_class.
        _REGISTRY_DEVICE_CLASS[entity_id] = device_class

    def get(self, entity_id: str):
        return self._map.get(entity_id)


_REGISTRY_DEVICE_CLASS: dict[str, str | None] = {}


def _install_stub_entity_registry():
    """Register a fake entity_registry backed by ``_REGISTRY_DEVICE_CLASS``.

    ``cover_ownership.is_security_owned_cover_by_registry`` (used at the
    ``_send_covers_with_verify`` choke point) consults the registry
    exclusively so it doesn't perturb scripted state sequences. Tests
    populate ``_REGISTRY_DEVICE_CLASS`` per entity_id.
    """
    er_mod = sys.modules.get("homeassistant.helpers.entity_registry")
    if er_mod is None:
        import types
        er_mod = types.ModuleType("homeassistant.helpers.entity_registry")
        sys.modules["homeassistant.helpers.entity_registry"] = er_mod

    class _Entry:
        def __init__(self, device_class):
            self.device_class = device_class
            self.original_device_class = device_class

    class _Reg:
        def async_get(self, entity_id):
            dc = _REGISTRY_DEVICE_CLASS.get(entity_id)
            return _Entry(dc) if dc is not None else None

    def _async_get(_hass):
        return _Reg()

    er_mod.async_get = _async_get


_install_stub_entity_registry()

# Re-import cover_ownership after the entity_registry stub is in place.
if "custom_components.universal_room_automation.cover_ownership" in sys.modules:
    importlib.reload(
        sys.modules["custom_components.universal_room_automation.cover_ownership"]
    )
else:
    _cv._load("cover_ownership")

_D7_SCOPE.__exit__(None, None, None)


@pytest.fixture(scope="module", autouse=True)
def _d7_module_stubs():
    """Re-install this file's import-time stubs for its tests only, then
    restore (TEST-SUITE-POLLUTION-AND-STALE-DRILLS-1 pattern)."""
    yield from _d7_reinstall(_D7_INSTALLED)


@pytest.fixture(autouse=True)
def _pin_registry_stub(monkeypatch):
    """Other test files replace the shared entity_registry stub; pin ours on
    the cover_ownership module for every test so the registry-only choke
    point reads the garage device_class regardless of suite order."""
    import types as _types

    class _E:
        def __init__(self, dc):
            self.device_class = dc
            self.original_device_class = dc

    class _R:
        def async_get(self, entity_id):
            dc = _REGISTRY_DEVICE_CLASS.get(entity_id)
            return _E(dc) if dc is not None else None

    stub = _types.SimpleNamespace(async_get=lambda _h: _R())
    co = sys.modules["custom_components.universal_room_automation.cover_ownership"]
    monkeypatch.setattr(co, "er", stub)
    # The automation module may hold helpers bound to an EARLIER load of
    # cover_ownership (suite-order dependent); pin the stub in their globals.
    for fn_name in ("is_security_owned_cover", "is_security_owned_cover_by_registry",
                    "is_security_owned_or_configured_cover"):
        fn = getattr(_automation, fn_name, None)
        if fn is not None and "er" in fn.__globals__:
            monkeypatch.setitem(fn.__globals__, "er", stub)
    yield


def _make_automation(covers, fake_states):
    hass = MagicMock()
    hass.states = fake_states
    hass.services = MagicMock()
    hass.services.async_call = AsyncMock(return_value=None)
    hass.async_create_task = lambda coro: asyncio.ensure_future(coro)
    hass.data = {}

    coordinator = MagicMock()
    entry = MagicMock()
    entry.data = {"room_name": "Garage A", "covers": covers}
    entry.options = {}
    coordinator.entry = entry

    config = {"room_name": "Garage A", "covers": covers}
    automation = RoomAutomation(hass, config, coordinator)
    automation._config_entry = entry
    return automation, hass


# ---------------------------------------------------------------------------
# Guard site 1: _get_available_covers
# ---------------------------------------------------------------------------

def test_get_available_covers_filters_garage_and_gate():
    """Garage + gate covers are dropped from the available list; shade stays."""
    garage = "cover.konnected_f0f5bd523b00_garage_door"
    gate = "cover.driveway_gate"
    shade = "cover.garage_a_shade"
    states = _FakeStates()
    states.set(garage, "closed", device_class="garage")
    states.set(gate, "closed", device_class="gate")
    states.set(shade, "closed", device_class="shade")

    automation, _hass = _make_automation([garage, gate, shade], states)
    available = automation._get_available_covers()

    assert available == [shade]


def test_get_available_covers_logs_garage_skip_once(caplog):
    """A garage cover is INFO-logged the first time it's skipped, not on repeats."""
    import logging
    garage = "cover.garage_door"
    shade = "cover.window_shade"
    states = _FakeStates()
    states.set(garage, "closed", device_class="garage")
    states.set(shade, "closed", device_class="shade")

    automation, _hass = _make_automation([garage, shade], states)

    with caplog.at_level(logging.INFO,
                        logger="custom_components.universal_room_automation.automation"):
        automation._get_available_covers()
        automation._get_available_covers()
        automation._get_available_covers()

    skip_logs = [
        r for r in caplog.records
        if "skipping Security-owned cover" in r.getMessage() and garage in r.getMessage()
    ]
    assert len(skip_logs) == 1, f"expected one INFO skip log, got {len(skip_logs)}"


# ---------------------------------------------------------------------------
# Guard site 2: _send_covers_with_verify (defence-in-depth choke point)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_send_covers_with_verify_refuses_garage_direct():
    """A garage cover handed directly to the choke point is not sent."""
    garage = "cover.garage_door"
    shade = "cover.window_shade"
    states = _FakeStates()
    states.set(garage, "open", device_class="garage")
    # Shade already at target ("open") so verify passes on first attempt
    # — we only care that exactly one service call was made and only for
    # the shade (garage was filtered before dispatch).
    states.set(shade, "open", device_class="shade")

    automation, hass = _make_automation([garage, shade], states)
    with patch("asyncio.sleep", new=AsyncMock()):
        success, failed = await automation._send_covers_with_verify(
            [garage, shade], "open_cover",
        )

    assert success is True
    assert failed == []
    # Exactly one service call — for the shade, NOT the garage.
    assert hass.services.async_call.call_count == 1
    called_entity = hass.services.async_call.call_args_list[0].args[2]["entity_id"]
    assert called_entity == shade


@pytest.mark.asyncio
async def test_send_covers_with_verify_all_garage_is_noop():
    """A batch of only garage covers is a no-op success, zero service calls."""
    garage_a = "cover.garage_a_door"
    garage_b = "cover.garage_b_door"
    states = _FakeStates()
    states.set(garage_a, "closed", device_class="garage")
    states.set(garage_b, "closed", device_class="garage")

    automation, hass = _make_automation([garage_a, garage_b], states)
    with patch("asyncio.sleep", new=AsyncMock()):
        success, failed = await automation._send_covers_with_verify(
            [garage_a, garage_b], "close_cover",
        )

    assert success is True
    assert failed == []
    assert hass.services.async_call.call_count == 0


# ---------------------------------------------------------------------------
# End-to-end: shade in a garage room still actuates on entry/exit/timed paths.
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_shade_in_garage_room_still_actuates_via_available():
    """The shade survives filtering and reaches the service call."""
    garage = "cover.garage_door"
    shade = "cover.garage_shade"
    states = _FakeStates()
    states.set(garage, "open", device_class="garage")
    # Shade already at target so the verify loop passes first try.
    states.set(shade, "open", device_class="shade")

    automation, hass = _make_automation([garage, shade], states)
    available = automation._get_available_covers()
    assert available == [shade]

    with patch("asyncio.sleep", new=AsyncMock()):
        success, failed = await automation._send_covers_with_verify(
            available, "open_cover",
        )
    assert success is True
    assert failed == []
    assert hass.services.async_call.call_count == 1
    assert hass.services.async_call.call_args_list[0].args[2]["entity_id"] == shade


# ---------------------------------------------------------------------------
# Review LOW: AI rules must not move a garage door either.
# ---------------------------------------------------------------------------


def _ai_rule_harness(device_class):
    """Drive the REAL coordinator._execute_rule_action on a minimal self."""
    import types

    coord_mod = importlib.import_module(
        "custom_components.universal_room_automation.coordinator"
    )
    hass = MagicMock()
    st = MagicMock()
    st.attributes = {"device_class": device_class}
    hass.states.get = MagicMock(return_value=st)
    hass.services.async_call = AsyncMock()
    self_ns = types.SimpleNamespace(
        hass=hass,
        _AI_RULE_ALLOWED_DOMAINS=coord_mod.UniversalRoomCoordinator._AI_RULE_ALLOWED_DOMAINS,
    )
    return coord_mod.UniversalRoomCoordinator._execute_rule_action, self_ns, hass


def test_ai_rule_cannot_open_a_garage_door():
    fn, self_ns, hass = _ai_rule_harness("garage")
    action = {"domain": "cover", "service": "open_cover",
              "target": {"entity_id": "cover.garage_door"}, "rule_id": "r1"}
    asyncio.get_event_loop().run_until_complete(fn(self_ns, action, "Garage A"))
    hass.services.async_call.assert_not_called()


def test_ai_rule_can_still_open_a_shade():
    fn, self_ns, hass = _ai_rule_harness("shade")
    action = {"domain": "cover", "service": "open_cover",
              "target": {"entity_id": "cover.shade"}, "rule_id": "r2"}
    asyncio.get_event_loop().run_until_complete(fn(self_ns, action, "Study A"))
    hass.services.async_call.assert_awaited_once()


# ---------------------------------------------------------------------------
# GARAGE-ARRIVE-DEPART-AUTO-1 D1: configured-first guards + same-device block.
# ---------------------------------------------------------------------------

CFG_GARAGE = "cover.side_opener_no_class"   # configured SC garage, no device_class
GARAGE_DEV_BUTTON = "button.opener_a_toggle"
GARAGE_DEV_SWITCH = "switch.opener_a_relay"
OTHER_BUTTON = "button.doorbell_chime"


def _cm_entry(garages):
    entry = MagicMock()
    entry.data = {"entry_type": "coordinator_manager"}
    entry.options = {"security_garage_entities": list(garages)}
    return entry


def _device_registry_stub(monkeypatch):
    """Registry stub with device_id + siblings, pinned on cover_ownership."""
    import types as _types

    devices = {
        CFG_GARAGE: "dev_opener", GARAGE_DEV_BUTTON: "dev_opener",
        GARAGE_DEV_SWITCH: "dev_opener", OTHER_BUTTON: "dev_bell",
    }

    class _E:
        def __init__(self, eid):
            self.entity_id = eid
            self.device_id = devices.get(eid)
            self.device_class = None
            self.original_device_class = None

    class _R:
        def async_get(self, eid):
            return _E(eid) if eid in devices else None

    reg = _R()
    stub = _types.SimpleNamespace(
        async_get=lambda _h: reg,
        async_entries_for_device=lambda r, did, include_disabled_entities=False: [
            _E(e) for e, d in devices.items() if d == did
        ],
    )
    co = sys.modules["custom_components.universal_room_automation.cover_ownership"]
    monkeypatch.setattr(co, "er", stub)


def _run_rule(domain, service, entity, garages=(CFG_GARAGE,)):
    fn, self_ns, hass = _ai_rule_harness(None)
    hass.config_entries.async_entries = lambda *a, **k: [_cm_entry(garages)]
    action = {"domain": domain, "service": service,
              "target": {"entity_id": entity}, "rule_id": "rg"}
    out = asyncio.get_event_loop().run_until_complete(fn(self_ns, action, "Garage A"))
    return out, hass


def test_room_rule_cannot_move_garage_device_entity(monkeypatch):
    _device_registry_stub(monkeypatch)
    for domain, service, ent in (
        ("button", "press", GARAGE_DEV_BUTTON),
        ("switch", "turn_on", GARAGE_DEV_SWITCH),
    ):
        out, hass = _run_rule(domain, service, ent)
        assert out == "security_cover", (domain, ent)
        hass.services.async_call.assert_not_called()
    # A button on an unrelated device still fires.
    out, hass = _run_rule("button", "press", OTHER_BUTTON)
    assert out != "security_cover"
    hass.services.async_call.assert_awaited_once()


def test_configured_garage_without_garage_device_class_still_guarded(monkeypatch):
    """The configured-first check: a configured SC garage whose device_class
    is not garage is blocked at the rule executor AND at both room-cover
    sites (the device-class-only check failed open)."""
    _device_registry_stub(monkeypatch)
    out, hass = _run_rule("cover", "open_cover", CFG_GARAGE)
    assert out == "security_cover"
    hass.services.async_call.assert_not_called()
    # Not configured -> a plain cover (no garage class) moves.
    out, hass = _run_rule("cover", "open_cover", CFG_GARAGE, garages=())
    assert out != "security_cover"


def test_room_covers_skip_configured_garage_without_class():
    shade = "cover.garage_shade"
    states = _FakeStates()
    states.set(CFG_GARAGE, "closed", device_class=None)
    states.set(shade, "open", device_class="shade")
    automation, hass = _make_automation([CFG_GARAGE, shade], states)
    hass.config_entries.async_entries = lambda *a, **k: [_cm_entry([CFG_GARAGE])]
    assert automation._get_available_covers() == [shade]


@pytest.mark.asyncio
async def test_send_covers_refuses_configured_garage_without_class():
    states = _FakeStates()
    states.set(CFG_GARAGE, "open", device_class=None)
    automation, hass = _make_automation([CFG_GARAGE], states)
    hass.config_entries.async_entries = lambda *a, **k: [_cm_entry([CFG_GARAGE])]
    with patch("asyncio.sleep", new=AsyncMock()):
        success, failed = await automation._send_covers_with_verify(
            [CFG_GARAGE], "close_cover",
        )
    assert success is True and failed == []
    assert hass.services.async_call.call_count == 0
