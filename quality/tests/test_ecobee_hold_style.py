"""DPM-PER-ZONE-HEAT-1 Build 1 — ecobee hold style (range by default) + the
INV-EH trip-wire (D3). Plan: docs/planning/PLANNING_ecobee_hold_and_per_zone_heat.md
§3.1, D1, D3 (operator ruling O1, 2026-12-21).

Every test drives REAL production code on the shared W1-B harness (real
HVACCoordinator / OverrideArrester / PresetManager / strategy on the smoke
StubHass) with a REAL registry lookup: zone 1 is `homekit_controller` +
"ecobee Inc." WITH a Current Mode select (so Branch S is reachable and a range
hold is a choice, not a fallback); zones 2/3 are Carrier.

Oracles are hand-derived literals: summer Seasonal Baseline Home = (cool 77,
heat 70) -> wire range (70, 77); the device's OWN Home comfort is played as
71/75 (the 2026-12-21 Wigton failure shape: the unit holds its comfort, not
URA's numbers). Asymmetric on purpose: a swapped pair, the device comfort and
the baseline are three different numbers.

Falsifiable invariant (plan §6 INV-EH, Build 1 scope): an ecobee zone in
heat_cool with no §9e gate, freeze, egress, observation or unreadable state
reads URA's effective range within 2 full S1 ticks, whatever its comfort
settings are, under hold style `range`.
"""
from __future__ import annotations

import os
import sys
import types

import pytest

pytest.importorskip("homeassistant.helpers.storage")

_HERE = os.path.dirname(__file__)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import _w1b_harness as H  # noqa: E402

ZONE = "zone_1"
ENT = "climate.test_zone_1"          # ecobee over HomeKit
SEL = "select.test_zone_1_current_mode"
DEV = "dev_ecobee_1"
CAR = "climate.test_zone_2"          # Carrier
CAR_ZONE = "zone_2"
T0 = 1_800_000_000.0
REPAIR = "thermostat_not_holding"


@pytest.fixture(autouse=True, scope="module")
def _scoped():
    baseline = H.snapshot_shims()
    try:
        yield
    finally:
        H.restore_shims(baseline)


@pytest.fixture
def mods():
    return H.load_real()


@pytest.fixture
def expected_lingering_timers():
    return True


class _Reg:
    def __init__(self, entries):
        self.entries = entries

    def async_get(self, entity_id):
        return self.entries.get(entity_id)


class _DevReg:
    def __init__(self, devices):
        self.devices = devices

    def async_get(self, dev_id):
        return self.devices.get(dev_id)


def _entry(eid, platform, device_id=None, translation_key=None):
    return types.SimpleNamespace(
        entity_id=eid, platform=platform, device_id=device_id,
        domain=eid.split(".")[0], translation_key=translation_key,
    )


def _install_registry(monkeypatch, mods):
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    entries = {
        ENT: _entry(ENT, "homekit_controller", DEV),
        SEL: _entry(SEL, "homekit_controller", DEV, "ecobee_mode"),
        CAR: _entry(CAR, "ha_carrier"),
        "climate.test_zone_3": _entry("climate.test_zone_3", "ha_carrier"),
    }
    reg = _Reg(entries)
    dreg = _DevReg({DEV: types.SimpleNamespace(manufacturer="ecobee Inc.")})
    monkeypatch.setattr(er, "async_get", lambda _h: reg)
    monkeypatch.setattr(
        er, "async_entries_for_device",
        lambda r, dev, include_disabled_entities=False: [
            e for e in r.entries.values() if e.device_id == dev
        ],
    )
    monkeypatch.setattr(dr, "async_get", lambda _h: dreg)
    mods["hvac_strategy"]._test_reset_cache()


class _Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def _clock(monkeypatch, mods, t=T0):
    c = _Clock(t)
    monkeypatch.setattr(mods["hvac_strategy"], "_wall_now", c)
    return c


def _set_eco(hass, *, mode="heat_cool", low=None, high=None, sel="unknown"):
    attrs = {
        "hvac_modes": ["off", "heat", "cool", "heat_cool"],
        "target_temp_low": low if mode == "heat_cool" else None,
        "target_temp_high": high if mode == "heat_cool" else None,
        "current_temperature": 74.0,
    }
    if mode != "heat_cool":
        attrs["temperature"] = 74.0
    hass.states.async_set(ENT, mode, attrs)
    hass.states.async_set(SEL, sel, {"options": ["home", "sleep", "away"]})
    return hass.states.get(ENT)


def _rig(mods, monkeypatch, *, style=None, low=71.0, high=75.0, house="home_day"):
    """`style` None = the coordinator's own resolver (zone config; default
    `range`). Otherwise the coordinator's resolver is pinned BEFORE the
    coordinator is built (it is bound into the adapter context at init)."""
    if style is not None:
        monkeypatch.setattr(
            mods["hvac"].HVACCoordinator, "_w1c_hold_style",
            lambda self, entity_id: style,
        )
    coord, hass = H.make_coord(mods)
    _install_registry(monkeypatch, mods)
    mods["hvac_setpoint"]._test_clear_ura_setpoints()
    coord._house_state = house
    coord._zone_intelligence_enabled = False
    coord._preset_manager._current_season = "summer"
    for other in ("zone_2", "zone_3"):
        coord.zone_manager.zones[other].preset_mode = "home"
    _set_eco(hass, low=low, high=high)
    coord.zone_manager.zones[ZONE].hvac_mode = "heat_cool"
    coord._override_arrester.enabled = True
    return coord, hass


def _S(mods):
    return mods["hvac_strategy"]


def _eco(mods, hass):
    return _S(mods).strategy_for(hass, ENT)


async def _tick(coord, hass, zone_filter=None):
    coord.zone_manager.update_zone_climate_state(ZONE)
    if zone_filter is None:
        await coord._apply_house_state_presets()
    else:
        await coord._apply_house_state_presets(zone_filter=zone_filter)
    await H.drain(hass)


def _selects(hass):
    return [c[2] for c in hass.services.calls if c[0] == "select" and c[1] == "select_option"]


def _temps(hass, ent=ENT):
    return [c[2] for c in hass.services.calls
            if c[0] == "climate" and c[1] == "set_temperature" and c[2].get("entity_id") == ent]


def _calls_for(hass, ent):
    return [c for c in hass.services.calls if c[2].get("entity_id") == ent]


def _held3(eco):
    h = eco._held.get(ENT)
    return None if h is None else (h.label, h.mode, h.lo, h.hi)


def _capture_issues(monkeypatch):
    from homeassistant.helpers import issue_registry as ir
    created, deleted = [], []
    monkeypatch.setattr(ir, "async_create_issue", lambda *a, **k: created.append((a, k)))
    monkeypatch.setattr(ir, "async_delete_issue", lambda *a, **k: deleted.append(a))
    return created, deleted


def _not_holding(created, ent=ENT):
    return [a for a, k in created
            if k.get("translation_key") == REPAIR and a[2] == f"{REPAIR}_{ent}"]


def _nm(hass, mods):
    return [n for n in hass.data[mods["const"].DOMAIN]["notification_manager"].notes
            if n.get("hazard_type") == REPAIR]


def _select_held_blob(mods):
    S = _S(mods)
    h = S.Held("home", S.HELD_SELECT, None, None, T0, (71.0, 75.0))
    return {"__w1c_adapter": {ENT: {"_schema_version": 2, "held": h.to_dict(), "ranges": []}}}


# ==========================================================================
# D1 — hold style
# ==========================================================================


def test_zonestate_default_is_range(mods):
    hc = mods["hvac_const"] if "hvac_const" in mods else sys.modules[
        mods["hvac"].__name__.replace(".hvac", ".hvac_const")]
    zs = mods["hvac_zones"].ZoneState(zone_id="z", zone_name="Z", climate_entity="climate.x")
    assert zs.thermostat_hold_style == "range"
    assert hc.DEFAULT_HVAC_THERMOSTAT_HOLD_STYLE == "range"


@pytest.mark.parametrize("cfg,want", [
    ({}, "range"),
    (None, "range"),
    ({"hvac_thermostat_hold_style": "select"}, "select"),
    ({"hvac_thermostat_hold_style": "range"}, "range"),
    ({"hvac_thermostat_hold_style": "comfort"}, "range"),
    ({"hvac_thermostat_hold_style": None}, "range"),
])
def test_hold_style_from_config(mods, cfg, want):
    assert mods["hvac_zones"]._hold_style_from(cfg) == want


def test_coordinator_resolver_reads_the_owning_zone(mods, monkeypatch):
    coord, hass = H.make_coord(mods)
    coord.zone_manager.zones[ZONE].thermostat_hold_style = "select"
    assert coord._w1c_hold_style(ENT) == "select"
    assert coord._w1c_hold_style(CAR) == "range"
    assert coord._w1c_hold_style("climate.not_mapped") == "range"
    coord.zone_manager.zones[ZONE].thermostat_hold_style = "junk"
    assert coord._w1c_hold_style(ENT) == "range"


@pytest.mark.asyncio
async def test_sibling_zones_disagreeing_fall_back_to_range(mods, monkeypatch):
    """Two ZM zones on ONE thermostat: `select` + `range` -> `range`; both
    `select` -> `select` (the merge keeps an agreed value)."""
    from runtime_harness import StubHass, make_coordinator_manager_entry, make_zone_manager_entry

    async def _discover(a, b):
        zm = make_zone_manager_entry(zones={
            "A": {"zone_thermostat": ENT, "zone_rooms": [], "hvac_thermostat_hold_style": a},
            "B": {"zone_thermostat": ENT, "zone_rooms": [], "hvac_thermostat_hold_style": b},
        })
        hass = StubHass(config_entries=[make_coordinator_manager_entry(), zm])
        mgr = mods["hvac_zones"].ZoneManager(hass)
        await mgr.async_discover_zones()
        (z,) = mgr.zones.values()
        return z.thermostat_hold_style

    assert await _discover("select", "range") == "range"
    assert await _discover("select", "select") == "select"
    assert await _discover("range", "select") == "range"


@pytest.mark.asyncio
async def test_range_default_writes_numbers_not_select(mods, monkeypatch):
    """INV-EH: default style, device comfort 71/75, Home baseline 77/70 ->
    S1 sends ONE set_temperature 70/77 and ZERO selects; `held` is the
    range. (Under the bug: one select, no set_temperature.)"""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)
    await _tick(coord, hass)
    assert _selects(hass) == []
    assert _temps(hass) == [{"entity_id": ENT, "target_temp_low": 70.0, "target_temp_high": 77.0}]
    assert _held3(_eco(mods, hass)) == ("home", "range", 70.0, 77.0)


@pytest.mark.asyncio
async def test_range_style_lands_within_two_full_ticks(mods, monkeypatch):
    """INV-EH timing: the device takes the write -> by the 2nd full tick the
    legs equal the effective range and S1 writes nothing more."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)
    await _tick(coord, hass)
    _set_eco(hass, low=70.0, high=77.0)                # the device took it
    await _tick(coord, hass)
    st = hass.states.get(ENT)
    assert (st.attributes["target_temp_low"], st.attributes["target_temp_high"]) == (70.0, 77.0)
    assert len(_temps(hass)) == 1 and _selects(hass) == []
    assert _eco(mods, hass).preset_of(st, None, hass=hass, entity_id=ENT) == "home"


@pytest.mark.asyncio
async def test_select_style_byte_identical(mods, monkeypatch):
    """Style `select` (no per-zone values) = option C: ONE select of the
    comfort, no set_temperature. The whole option-C suite
    (`test_hvac_w1c_p2_ecobee_rev4.py`) runs under this style."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch, style="select")
    await _tick(coord, hass)
    assert _selects(hass) == [{"entity_id": SEL, "option": "home"}]
    assert _temps(hass) == []
    assert _held3(_eco(mods, hass)) == ("home", "select", None, None)


def test_unwired_context_keeps_the_option_c_ladder(mods, monkeypatch):
    """`AdapterContext.hold_style` None (unwired) -> today's ladder (S when
    a select exists); a wired resolver that raises or returns junk -> the
    default `range`."""
    coord, hass = _rig(mods, monkeypatch)
    S = _S(mods)
    eco = _eco(mods, hass)
    monkeypatch.setattr(S._CTX, "hold_style", None)
    assert eco._branch_for(hass, ENT, "home")[0] == S.HELD_SELECT
    monkeypatch.setattr(S._CTX, "hold_style", lambda e: "select")
    assert eco._branch_for(hass, ENT, "home")[0] == S.HELD_SELECT
    monkeypatch.setattr(S._CTX, "hold_style", lambda e: "range")
    assert eco._branch_for(hass, ENT, "home")[0] == S.HELD_RANGE

    def _boom(e):
        raise RuntimeError("x")
    monkeypatch.setattr(S._CTX, "hold_style", _boom)
    assert eco._branch_for(hass, ENT, "home")[0] == S.HELD_RANGE
    monkeypatch.setattr(S._CTX, "hold_style", lambda e: "comfort")
    assert eco._branch_for(hass, ENT, "home")[0] == S.HELD_RANGE


def test_freeze_and_composition_still_win_under_select(mods, monkeypatch):
    """Rungs 1 and 3 sit above the style rung: under `select`, freeze or a
    stored composition still hold a range."""
    coord, hass = _rig(mods, monkeypatch, style="select")
    S = _S(mods)
    eco = _eco(mods, hass)
    assert eco._branch_for(hass, ENT, "home")[0] == S.HELD_SELECT
    eco._ranges[(ENT, "home", "summer")] = (71.0, 76.0)
    assert eco._branch_for(hass, ENT, "home")[0] == S.HELD_RANGE
    eco._ranges.clear()
    coord._freeze_active = True
    assert eco._branch_for(hass, ENT, "home")[0] == S.HELD_RANGE


@pytest.mark.asyncio
async def test_vacation_rung_range_style(mods, monkeypatch):
    """Vacation numbers equal to Away's: `select` style selects `away`
    (ruling 5); `range` style holds the range 60/82."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)
    hc = sys.modules[type(coord._preset_manager).__module__]
    monkeypatch.setitem(hc.SEASONAL_DEFAULTS["summer"], "vacation", (82, 60))
    eco = _eco(mods, hass)
    await eco.hold_preset(hass, ENT, "vacation", site="S1", zone_id=ZONE, reason="r")
    assert _selects(hass) == []
    assert _temps(hass) == [{"entity_id": ENT, "target_temp_low": 60.0, "target_temp_high": 82.0}]
    assert _held3(eco) == ("vacation", "range", 60.0, 82.0)


@pytest.mark.parametrize("site,preset,lo,hi", [
    ("S4_arrester_revert", "home", 70.0, 77.0),
    ("S7_nudge_restore", "home", 70.0, 77.0),
    ("A10_auto_return", "sleep", 70.0, 76.0),
    ("S11_banking_release", "home", 70.0, 77.0),
    ("S13_preheat_return", "home", 70.0, 77.0),
    ("egress_resume", "away", 60.0, 82.0),
    ("S9_boot_ramp_audit", "home", 70.0, 77.0),
])
@pytest.mark.asyncio
async def test_pin_sites_range_under_range_style(mods, monkeypatch, site, preset, lo, hi):
    """Every non-S1 pin (S4/S7/A10/S11/S13/egress/S9 call `pin_preset`)
    writes the effective range under the default style — never a select."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)
    S = _S(mods)
    res = await _eco(mods, hass).pin_preset(
        hass, ENT, preset, site=site, zone_id=ZONE, reason="r", blocking=True,
    )
    assert res.status is S.WriteStatus.APPLIED
    assert _selects(hass) == []
    assert _temps(hass) == [{"entity_id": ENT, "target_temp_low": lo, "target_temp_high": hi}]


@pytest.mark.asyncio
async def test_build1_range_held_reasserts_to_zone_pair(mods, monkeypatch):
    """R3: a range held at 70/77 whose effective pair moves (a baseline edit
    to cool 76 / heat 71) is re-held by S1 at 71/76 — the zone reads `home`
    (legs = held), `hold_needs_reassert` says the device no longer carries
    URA's numbers. Build 2 re-points this at the per-zone pair."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)                     # device comfort 71/75
    await _tick(coord, hass)                                  # S1 holds 70/77
    assert _held3(_eco(mods, hass)) == ("home", "range", 70.0, 77.0)
    _set_eco(hass, low=70.0, high=77.0)                       # the device took it
    hass.services.calls.clear()
    await _tick(coord, hass)
    assert _temps(hass) == []                                 # holding, matched
    assert coord.zone_manager.zones[ZONE].preset_mode == "home"
    S = _S(mods)
    real = S._CTX.baseline
    monkeypatch.setattr(
        S._CTX, "baseline",
        lambda p: (76, 71) if p == "home" else real(p),
    )
    await _tick(coord, hass)
    assert _temps(hass) == [{"entity_id": ENT, "target_temp_low": 71.0, "target_temp_high": 76.0}]
    assert _selects(hass) == []


@pytest.mark.asyncio
async def test_carrier_ignores_hold_style(mods, monkeypatch):
    """Carrier never reads the hold style: identical calls under `range`
    and `select`, and the resolver is never asked about a Carrier entity."""
    asked: list[str] = []

    def _spy(self, entity_id):
        asked.append(entity_id)
        return style_now[0]
    style_now = ["range"]
    monkeypatch.setattr(mods["hvac"].HVACCoordinator, "_w1c_hold_style", _spy)
    out = {}
    for style in ("range", "select"):
        style_now[0] = style
        coord, hass = _rig(mods, monkeypatch)
        H.set_climate(hass, CAR, preset_mode="away", hold_activity="away")
        coord.zone_manager.zones[CAR_ZONE].preset_mode = "away"
        await coord._apply_house_state_presets()
        await H.drain(hass)
        car = _S(mods).strategy_for(hass, CAR)
        await car.pin_preset(hass, CAR, "sleep", site="S4", zone_id=CAR_ZONE, reason="r",
                             emit=mods["hvac_setpoint"].emit_set_preset_mode)
        out[style] = [(d, s, dict(data)) for d, s, data in _calls_for(hass, CAR)]
    assert out["range"] == out["select"]
    assert out["range"]                                       # the S1 write happened
    assert CAR not in asked


# ==========================================================================
# D1 / E14 — rehydrated select holds
# ==========================================================================


def test_rehydrated_select_held_kept_under_range_but_not_a_reference(mods, monkeypatch):
    """Fix-up B-HIGH-1: the persisted select hold is KEPT under `range` (so
    the zone reads `home`, not `manual`) but its settled device comfort is
    never the reference: the arrester measures against the baseline."""
    _clock(monkeypatch, mods, T0 + 600)
    coord, hass = _rig(mods, monkeypatch)
    S = _S(mods)
    saves: list[str] = []
    monkeypatch.setattr(S._CTX, "on_change", saves.append)
    coord._rehydrate_w1c_adapter(_select_held_blob(mods))
    eco = _eco(mods, hass)
    h = eco._held[ENT]
    assert (h.label, h.mode, h.settled) == ("home", "select", (71.0, 75.0))
    assert saves == []
    st = hass.states.get(ENT)
    assert eco.preset_of(st, None, hass=hass, entity_id=ENT) == ""     # no claim, never manual
    assert coord._override_arrester._baseline_resolver(ZONE, "home") == ("home", 77, 70)


def test_rehydrated_select_held_kept_under_select(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch, style="select")
    S = _S(mods)
    saves: list[str] = []
    monkeypatch.setattr(S._CTX, "on_change", saves.append)
    coord._rehydrate_w1c_adapter(_select_held_blob(mods))
    h = _eco(mods, hass)._held[ENT]
    assert (h.label, h.mode, h.settled) == ("home", "select", (71.0, 75.0))
    assert saves == []


def test_rehydrated_range_held_kept_under_range(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    S = _S(mods)
    h = S.Held("home", S.HELD_RANGE, 70.0, 77.0, T0, None)
    coord._rehydrate_w1c_adapter(
        {"__w1c_adapter": {ENT: {"_schema_version": 2, "held": h.to_dict(), "ranges": []}}})
    assert _held3(_eco(mods, hass)) == ("home", "range", 70.0, 77.0)


@pytest.mark.asyncio
async def test_reference_ignores_stale_select_under_immune_hold(mods, monkeypatch):
    """Completeness M4: a select `held` (settled at the device's 71/75)
    persisted by option C, restored under `range` with an immune hold
    active (gate a/b). The arrester reference is the Seasonal Baseline
    (77, 70), never the stale settled (75, 71); S1 writes nothing while the
    gate holds; once it clears, the range lands on the next tick."""
    _clock(monkeypatch, mods, T0 + 600)
    coord, hass = _rig(mods, monkeypatch)
    created, _deleted = _capture_issues(monkeypatch)
    arr = coord._override_arrester
    monkeypatch.setattr(arr, "_is_hold_immune", lambda z: z == ZONE)
    coord._rehydrate_w1c_adapter(_select_held_blob(mods))
    assert arr._baseline_resolver(ZONE, "home") == ("home", 77, 70)
    for _ in range(4):
        await _tick(coord, hass)
    assert _temps(hass) == [] and _selects(hass) == []
    assert _not_holding(created) == []                        # gated: quiet
    monkeypatch.setattr(arr, "_is_hold_immune", lambda z: False)
    await _tick(coord, hass)
    assert _temps(hass) == [{"entity_id": ENT, "target_temp_low": 70.0, "target_temp_high": 77.0}]
    assert _selects(hass) == []


@pytest.mark.asyncio
async def test_reference_uses_settled_when_select_style_keeps_it(mods, monkeypatch):
    """Discriminator for the test above: under `select` the restored hold
    is kept and the reference IS the settled device comfort (75, 71)."""
    _clock(monkeypatch, mods, T0 + 600)
    coord, hass = _rig(mods, monkeypatch, style="select")
    coord._rehydrate_w1c_adapter(_select_held_blob(mods))
    assert coord._override_arrester._baseline_resolver(ZONE, "home") == ("home", 75.0, 71.0)


# ==========================================================================
# D3 — the trip-wire
# ==========================================================================


@pytest.mark.asyncio
async def test_mismatch_tripwire_raises_after_n_full_ticks(mods, monkeypatch):
    """The unit keeps its own comfort 71/75 whatever URA writes: full ticks
    1 and 2 count quietly, tick 3 raises ONE Repair + ONE HIGH NM; ticks 4
    and 5 add neither."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)
    created, _deleted = _capture_issues(monkeypatch)
    for _ in range(2):
        await _tick(coord, hass)
    assert _not_holding(created) == [] and _nm(hass, mods) == []
    await _tick(coord, hass)
    assert len(_not_holding(created)) == 1
    notes = _nm(hass, mods)
    assert len(notes) == 1 and notes[0]["severity"].name == "HIGH"
    for _ in range(2):
        await _tick(coord, hass)
    assert len(_not_holding(created)) == 1 and len(_nm(hass, mods)) == 1


@pytest.mark.parametrize("gate", [
    "tao", "immune", "grace", "borrow", "freeze", "observation",
    "unreadable", "mode_cool",
])
@pytest.mark.asyncio
async def test_tripwire_quiet_under_gate(mods, monkeypatch, gate):
    """Each excusing condition alone keeps the trip-wire silent over 5 full
    ticks of mismatch (positive control: the test above raises at 3)."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)
    created, _deleted = _capture_issues(monkeypatch)
    arr = coord._override_arrester
    if gate == "tao":
        arr._temp_arrester_override_active = True
    elif gate == "immune":
        monkeypatch.setattr(arr, "_is_hold_immune", lambda z: z == ZONE)
    elif gate == "grace":
        arr._grace_timers[ZONE] = lambda: None
    elif gate == "arrester_disabled":
        arr.enabled = False
    elif gate == "borrow":
        arr._nudge_in_flight.add(ZONE)
    elif gate == "freeze":
        coord._freeze_active = True
    elif gate == "observation":
        coord._observation_mode = True
    elif gate == "unreadable":
        hass.states.async_set(ENT, "unavailable", {})
    elif gate == "mode_cool":
        _set_eco(hass, mode="cool")
    for _ in range(5):
        await _tick(coord, hass)
    assert _not_holding(created) == []
    assert _nm(hass, mods) == []


@pytest.mark.asyncio
async def test_tripwire_clears(mods, monkeypatch):
    """A matched tick deletes the Repair and resets the count: two more
    mismatches stay quiet, the third raises again (no second NM the same
    local day)."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)
    created, deleted = _capture_issues(monkeypatch)
    for _ in range(3):
        await _tick(coord, hass)
    assert len(_not_holding(created)) == 1
    _set_eco(hass, low=70.0, high=77.0)                       # unit now holds URA's range
    await _tick(coord, hass)
    assert [a for a in deleted if a[2] == f"{REPAIR}_{ENT}"]
    _set_eco(hass, low=71.0, high=75.0)                       # back to its own comfort
    for _ in range(2):
        await _tick(coord, hass)
    assert len(_not_holding(created)) == 1
    await _tick(coord, hass)
    assert len(_not_holding(created)) == 2
    assert len(_nm(hass, mods)) == 1


@pytest.mark.asyncio
async def test_fast_runs_never_count(mods, monkeypatch):
    """Zone-scoped fast runs are not full ticks: 5 of them raise nothing."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)
    created, _deleted = _capture_issues(monkeypatch)
    for _ in range(5):
        await _tick(coord, hass, zone_filter={ZONE})
    assert _not_holding(created) == []


@pytest.mark.asyncio
async def test_heat_cool_sweep_does_not_clear_the_not_holding_repair(mods, monkeypatch):
    """The heat_cool precondition's key=None sweep (every range write in
    heat_cool) must not delete `thermostat_not_holding` — only a matched
    trip-wire tick does."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)
    created, deleted = _capture_issues(monkeypatch)
    for _ in range(4):
        await _tick(coord, hass)
    assert len(_temps(hass)) == 4                             # S1 wrote every tick
    assert [a for a in deleted if a[2] == f"{REPAIR}_{ENT}"] == []


@pytest.mark.parametrize("platform_ent", [CAR, "climate.not_in_registry"])
def test_carrier_never_counts(mods, monkeypatch, platform_ent):
    """Carrier / Generic: the verb returns False, counts nothing and never
    evaluates `gated`."""
    coord, hass = _rig(mods, monkeypatch)
    created, _deleted = _capture_issues(monkeypatch)
    strat = _S(mods).strategy_for(hass, platform_ent)
    assert not isinstance(strat, _S(mods).EcobeeHomeKitStrategy)
    evaluated: list[int] = []

    def _gated():
        evaluated.append(1)
        return False
    for _ in range(6):
        assert strat.note_hold_mismatch(
            hass, platform_ent, "home", matched=False, gated=_gated, full_tick=True,
        ) is False
    assert evaluated == []
    assert created == []


@pytest.mark.asyncio
async def test_carrier_zone_in_manual_never_raises(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    created, _deleted = _capture_issues(monkeypatch)
    H.set_climate(hass, CAR, preset_mode="manual", hold_activity="manual")
    for _ in range(4):
        coord.zone_manager.update_zone_climate_state(CAR_ZONE)
        await coord._apply_house_state_presets()
        await H.drain(hass)
    assert _not_holding(created, CAR) == []
    assert coord.zone_manager.zones[CAR_ZONE].preset_mode == "manual"   # mismatch every tick


@pytest.mark.asyncio
async def test_s1_calls_note_hold_mismatch(mods, monkeypatch):
    """Wire-in anchor (E15): a FULL S1 pass calls the verb once per zone with
    the resolved target and `full_tick=True`; a zone-scoped fast run does
    not call it."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)
    S = _S(mods)
    seen: list[tuple] = []
    orig = S.EcobeeHomeKitStrategy.note_hold_mismatch

    def _spy(self, hass_, entity_id, preset, *, matched, gated, full_tick):
        seen.append((entity_id, preset, matched, full_tick))
        return orig(self, hass_, entity_id, preset, matched=matched, gated=gated,
                    full_tick=full_tick)
    monkeypatch.setattr(S.EcobeeHomeKitStrategy, "note_hold_mismatch", _spy)
    await _tick(coord, hass)
    assert seen == [(ENT, "home", False, True)]
    seen.clear()
    await _tick(coord, hass, zone_filter={ZONE})
    assert seen == []


@pytest.mark.asyncio
async def test_s1_target_is_the_vacancy_away(mods, monkeypatch):
    """The verb receives S1's RESOLVED target: house `away` -> `away`."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch, house="away")
    S = _S(mods)
    seen: list[str] = []
    orig = S.EcobeeHomeKitStrategy.note_hold_mismatch

    def _spy(self, hass_, entity_id, preset, **kw):
        seen.append(preset)
        return orig(self, hass_, entity_id, preset, **kw)
    monkeypatch.setattr(S.EcobeeHomeKitStrategy, "note_hold_mismatch", _spy)
    await _tick(coord, hass)
    assert seen == ["away"]


# ==========================================================================
# D1 — the Zone -> Thermostat field (advanced section, mirrored)
# ==========================================================================


def test_hold_style_field_defaults_range_saves_flat_and_mirrors_to_sibling():
    """The real `async_step_zone_hvac`: the selector renders with default
    `range`; a `select` submit is stored flat on the edited zone AND on the
    sibling zone sharing the thermostat."""
    import _forms_harness as h
    from test_forms_release1 import SIBLING, THERMO, ZONE as ZM_ZONE, _render, _zm_flow
    from custom_components.universal_room_automation.const import CONF_ZONE_THERMOSTAT
    zones = {ZM_ZONE: {CONF_ZONE_THERMOSTAT: THERMO}, SIBLING: {CONF_ZONE_THERMOSTAT: THERMO}}
    flow, entry, _ = _zm_flow(zones)
    res = _render(flow, "zone_hvac")
    sub = h.frontend_submit(res["data_schema"])
    assert sub["advanced"]["hvac_thermostat_hold_style"] == "range"
    sub["advanced"]["hvac_thermostat_hold_style"] = "select"
    h.run(flow.async_step_zone_hvac(sub))
    for name in (ZM_ZONE, SIBLING):
        z = entry.options["zones"][name]
        assert z["hvac_thermostat_hold_style"] == "select", name
        assert "advanced" not in z


@pytest.mark.parametrize("style,want", [("select", "select"), (None, "range")])
@pytest.mark.asyncio
async def test_legacy_zone_entry_reads_the_hold_style(mods, style, want):
    """The legacy ENTRY_TYPE_ZONE discovery path reads the field too (Bug
    Class #33: both discovery paths)."""
    from runtime_harness import StubConfigEntry, StubHass, make_coordinator_manager_entry
    from custom_components.universal_room_automation.const import ENTRY_TYPE_ZONE
    opts = {"zone_thermostat": ENT, "zone_rooms": []}
    if style is not None:
        opts["hvac_thermostat_hold_style"] = style
    hass = StubHass(config_entries=[
        make_coordinator_manager_entry(),
        StubConfigEntry(entry_id="legacy_zone", entry_type=ENTRY_TYPE_ZONE, options=opts),
    ])
    mgr = mods["hvac_zones"].ZoneManager(hass)
    await mgr.async_discover_zones()
    (z,) = mgr.zones.values()
    assert z.thermostat_hold_style == want


# ==========================================================================
# D3 — verb-level boundaries
# ==========================================================================


def _verb(eco, hass, matched=False, gated=False, full_tick=True):
    return eco.note_hold_mismatch(
        hass, ENT, "home", matched=matched, gated=gated, full_tick=full_tick,
    )


def test_verb_returns_true_once_per_episode(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    _capture_issues(monkeypatch)
    eco = _eco(mods, hass)
    assert [_verb(eco, hass) for _ in range(5)] == [False, False, True, False, False]
    assert _verb(eco, hass, matched=True) is False
    assert [_verb(eco, hass) for _ in range(3)] == [False, False, True]


def test_verb_counts_full_ticks_only(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    _capture_issues(monkeypatch)
    eco = _eco(mods, hass)
    assert [_verb(eco, hass, full_tick=False) for _ in range(5)] == [False] * 5
    assert eco._hold_mismatch.get(ENT) is None
    assert [_verb(eco, hass, gated=True) for _ in range(5)] == [False] * 5
    assert eco._hold_mismatch.get(ENT) is None
    assert [_verb(eco, hass, gated=lambda: True) for _ in range(5)] == [False] * 5
    assert [_verb(eco, hass) for _ in range(3)] == [False, False, True]


def test_verb_gated_tick_neither_counts_nor_clears(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    _capture_issues(monkeypatch)
    eco = _eco(mods, hass)
    _verb(eco, hass)
    _verb(eco, hass)
    assert _verb(eco, hass, matched=True, gated=True) is False
    assert eco._hold_mismatch.get(ENT) == 2
    assert _verb(eco, hass) is True


def test_knob_zero_turns_the_tripwire_off(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    created, _deleted = _capture_issues(monkeypatch)
    hc = sys.modules[type(coord).__module__ + "_const"]
    monkeypatch.setattr(hc, "ECOBEE_HOLD_MISMATCH_TICKS", 0)
    eco = _eco(mods, hass)
    assert [_verb(eco, hass) for _ in range(6)] == [False] * 6
    assert _not_holding(created) == []


@pytest.mark.asyncio
async def test_helper_gates_egress_pause(mods, monkeypatch):
    """S1 skips an egress-paused zone before the call; the helper still
    treats a pause as an excuse (direct calls)."""
    coord, hass = _rig(mods, monkeypatch)
    created, _deleted = _capture_issues(monkeypatch)
    monkeypatch.setattr(coord._egress_manager, "is_paused", lambda z: z == ZONE)
    zone = coord.zone_manager.zones[ZONE]
    for _ in range(4):
        coord._note_hold_mismatch(ZONE, zone, "home")
    assert _not_holding(created) == []
    monkeypatch.setattr(coord._egress_manager, "is_paused", lambda z: False)
    for _ in range(3):
        coord._note_hold_mismatch(ZONE, zone, "home")
    assert len(_not_holding(created)) == 1


# ==========================================================================
# Fix-up round 1 (B-HIGH-1, B-HIGH-2, D-MEDIUM-1)
# ==========================================================================


@pytest.mark.asyncio
async def test_arrester_off_raises_after_n(mods, monkeypatch):
    """B-HIGH-2: arrester off is NOT an excuse. The device keeps its own
    71/75 (reads `manual`, so gate d keeps S1 off): tick 3 raises the
    Repair and the NM."""
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)
    created, _deleted = _capture_issues(monkeypatch)
    coord._override_arrester.enabled = False
    for _ in range(2):
        await _tick(coord, hass)
    assert _not_holding(created) == []
    await _tick(coord, hass)
    assert len(_not_holding(created)) == 1
    assert len(_nm(hass, mods)) == 1


@pytest.mark.asyncio
async def test_arrester_off_rehydrated_select_held_writes_range_within_two_ticks(mods, monkeypatch):
    """B-HIGH-1, arrester OFF: a persisted select hold settled at the
    device comfort 71/75 (baseline Home 70/77). The zone reads `home`, R1
    re-holds the range on the first full tick; by tick 2 the legs are
    URA's and nothing more is written. (Dropping the hold made the zone
    read `manual` and gate d refused S1 forever.)"""
    _clock(monkeypatch, mods, T0 + 600)
    coord, hass = _rig(mods, monkeypatch)
    created, _deleted = _capture_issues(monkeypatch)
    coord._override_arrester.enabled = False
    coord._rehydrate_w1c_adapter(_select_held_blob(mods))
    await _tick(coord, hass)
    assert _temps(hass) == [{"entity_id": ENT, "target_temp_low": 70.0, "target_temp_high": 77.0}]
    assert _selects(hass) == []
    _set_eco(hass, low=70.0, high=77.0)
    await _tick(coord, hass)
    assert len(_temps(hass)) == 1
    assert _held3(_eco(mods, hass)) == ("home", "range", 70.0, 77.0)
    assert _not_holding(created) == []


@pytest.mark.asyncio
async def test_arrester_on_rehydrated_select_held_no_booking(mods, monkeypatch):
    """B-HIGH-1, arrester ON: the startup audit and the first tick book
    no override and no compromise for the restored select hold, and the
    range lands on the first full tick."""
    _clock(monkeypatch, mods, T0 + 600)
    coord, hass = _rig(mods, monkeypatch)
    arr = coord._override_arrester
    coord._rehydrate_w1c_adapter(_select_held_blob(mods))
    await arr.async_startup_audit(coord._preset_manager, "home_day")
    await H.drain(hass)
    assert not arr._override_active.get(ZONE)
    assert not arr._compromise_active.get(ZONE)
    assert ZONE not in arr._grace_timers
    await _tick(coord, hass)
    assert _temps(hass) == [{"entity_id": ENT, "target_temp_low": 70.0, "target_temp_high": 77.0}]
    assert not arr._override_active.get(ZONE)
    assert not arr._compromise_active.get(ZONE)


@pytest.mark.asyncio
async def test_select_style_no_held_reads_manual_and_audit_books(mods, monkeypatch):
    """Option C unchanged: style `select`, nothing held, device 71/75 vs
    baseline 70/77 -> `manual`, and the startup audit books a revert.
    Also the discriminator for the no-booking tests under `range`."""
    _clock(monkeypatch, mods, T0 + 600)
    coord, hass = _rig(mods, monkeypatch, style="select")
    eco = _eco(mods, hass)
    assert eco.preset_of(hass.states.get(ENT), None, hass=hass, entity_id=ENT) == "manual"
    arr = coord._override_arrester
    await arr.async_startup_audit(coord._preset_manager, "home_day")
    await H.drain(hass)
    assert arr._override_active.get(ZONE)


def test_in_memory_select_held_not_a_reference_after_reload_or_style_change(mods, monkeypatch):
    """D-LOW-1 / runtime style change: a select hold left in memory (a CM
    reload keeps the adapter instance) is the reference only while the
    style is `select`; flip the zone's style to `range` and the same hold
    stops being one, with no rehydrate."""
    _clock(monkeypatch, mods, T0 + 600)
    coord, hass = _rig(mods, monkeypatch)
    S = _S(mods)
    _eco(mods, hass)._held[ENT] = S.Held("home", S.HELD_SELECT, None, None, T0, (71.0, 75.0))
    zone = coord.zone_manager.zones[ZONE]
    zone.thermostat_hold_style = "select"
    assert coord._override_arrester._baseline_resolver(ZONE, "home") == ("home", 75.0, 71.0)
    zone.thermostat_hold_style = "range"
    assert coord._override_arrester._baseline_resolver(ZONE, "home") == ("home", 77, 70)


@pytest.mark.asyncio
async def test_zm_options_save_flips_style_without_restart(mods, monkeypatch):
    """D-MEDIUM-1: the ZM entry's zone config is re-read on every full
    pass. `select` -> the next tick selects; edit it to `range` -> the
    next tick writes the range. No rediscovery, no restart."""
    from runtime_harness import make_zone_manager_entry
    _clock(monkeypatch, mods)
    coord, hass = _rig(mods, monkeypatch)
    zm = make_zone_manager_entry(
        zones={"Eco": {"zone_thermostat": ENT, "zone_rooms": [],
                       "hvac_thermostat_hold_style": "select"}},
        entry_id="zm_eco",
    )
    hass.config_entries._entries.append(zm)
    await _tick(coord, hass)
    assert coord.zone_manager.zones[ZONE].thermostat_hold_style == "select"
    assert _selects(hass) == [{"entity_id": SEL, "option": "home"}]
    assert _temps(hass) == []
    zm.options["zones"]["Eco"]["hvac_thermostat_hold_style"] = "range"
    await _tick(coord, hass)
    assert coord.zone_manager.zones[ZONE].thermostat_hold_style == "range"
    assert _temps(hass) == [{"entity_id": ENT, "target_temp_low": 70.0, "target_temp_high": 77.0}]


@pytest.mark.asyncio
async def test_zm_refresh_sibling_disagreement_is_range_and_fast_run_skips(mods, monkeypatch):
    from runtime_harness import make_zone_manager_entry
    coord, hass = _rig(mods, monkeypatch)
    coord.zone_manager.zones[ZONE].thermostat_hold_style = "select"
    zm = make_zone_manager_entry(
        # The `select` sibling comes LAST so a last-wins read (no sibling
        # rule) would yield `select`: only the rule gives `range`.
        zones={"A": {"zone_thermostat": ENT, "zone_rooms": []},
               "B": {"zone_thermostat": ENT, "zone_rooms": [], "hvac_thermostat_hold_style": "select"}},
        entry_id="zm_eco",
    )
    hass.config_entries._entries.append(zm)
    await _tick(coord, hass, zone_filter={ZONE})
    assert coord.zone_manager.zones[ZONE].thermostat_hold_style == "select"   # fast run: no refresh
    assert coord.zone_manager.refresh_hold_styles() == [ZONE]
    assert coord.zone_manager.zones[ZONE].thermostat_hold_style == "range"
    assert coord.zone_manager.refresh_hold_styles() == []


def test_zm_refresh_reads_legacy_zone_entry(mods, monkeypatch):
    """The refresh reads a legacy ENTRY_TYPE_ZONE entry for a thermostat no
    ZM zone claims (Bug Class #33: both discovery paths)."""
    from runtime_harness import StubConfigEntry
    from custom_components.universal_room_automation.const import ENTRY_TYPE_ZONE
    coord, hass = _rig(mods, monkeypatch)
    hass.config_entries._entries.append(StubConfigEntry(
        entry_id="legacy_eco", entry_type=ENTRY_TYPE_ZONE,
        options={"zone_thermostat": ENT, "hvac_thermostat_hold_style": "select"},
    ))
    assert coord.zone_manager.refresh_hold_styles() == [ZONE]
    assert coord.zone_manager.zones[ZONE].thermostat_hold_style == "select"


# ==========================================================================
# Fix-up round 2 — first enable: nothing held under `range` = no claim
# (operator ruling 2026-12-21). The harness's summer Home baseline is
# 70/77; the device comfort 71/75 plays the Wigton 70/75-vs-72/77 shape.
# ==========================================================================


def _eco_event(old, new):
    from datetime import datetime, timedelta, timezone

    def _st(low, high):
        return types.SimpleNamespace(entity_id=ENT, state="heat_cool", attributes={
            "target_temp_low": low, "target_temp_high": high,
            "hvac_modes": ["off", "heat", "cool", "heat_cool"]})
    o = _st(*old)
    o.last_updated = datetime.now(timezone.utc) - timedelta(seconds=1)
    n = _st(*new)
    n.last_updated = datetime.now(timezone.utc)
    return types.SimpleNamespace(
        data={"entity_id": ENT, "new_state": n, "old_state": o},
        context=types.SimpleNamespace(user_id=None, parent_id=None, id="ctx"))


def _booked(arr):
    return bool(arr._override_active.get(ZONE)) or ZONE in arr._grace_timers \
        or bool(arr._compromise_active.get(ZONE))


@pytest.mark.asyncio
async def test_first_enable_no_held_arrester_on_books_nothing_and_writes_range(mods, monkeypatch):
    _clock(monkeypatch, mods, T0 + 600)
    coord, hass = _rig(mods, monkeypatch)
    arr = coord._override_arrester
    eco = _eco(mods, hass)
    assert ENT not in eco._held
    assert eco.preset_of(hass.states.get(ENT), None, hass=hass, entity_id=ENT) == ""
    await arr.async_startup_audit(coord._preset_manager, "home_day")
    await H.drain(hass)
    assert not _booked(arr)
    await _tick(coord, hass)
    assert _temps(hass) == [{"entity_id": ENT, "target_temp_low": 70.0, "target_temp_high": 77.0}]
    assert _selects(hass) == []
    assert _held3(eco) == ("home", "range", 70.0, 77.0)
    assert not _booked(arr)


@pytest.mark.asyncio
async def test_first_enable_no_held_arrester_off_writes_range(mods, monkeypatch):
    """Gate d (arrester off) refuses only a `manual` zone; a no-claim zone
    is written on the first full tick."""
    _clock(monkeypatch, mods, T0 + 600)
    coord, hass = _rig(mods, monkeypatch)
    coord._override_arrester.enabled = False
    await _tick(coord, hass)
    assert _temps(hass) == [{"entity_id": ENT, "target_temp_low": 70.0, "target_temp_high": 77.0}]
    assert _held3(_eco(mods, hass)) == ("home", "range", 70.0, 77.0)


@pytest.mark.asyncio
async def test_after_first_write_a_human_change_is_booked(mods, monkeypatch):
    """Control: once the range write stamped `held`, a person's 70/77 ->
    74/77 at the wall reads `manual` and the arrester books it."""
    _clock(monkeypatch, mods, T0 + 600)
    coord, hass = _rig(mods, monkeypatch)
    arr = coord._override_arrester
    await _tick(coord, hass)
    _set_eco(hass, low=70.0, high=77.0)
    await _tick(coord, hass)
    assert not _booked(arr)
    _set_eco(hass, low=74.0, high=77.0)
    assert _eco(mods, hass).preset_of(
        hass.states.get(ENT), None, hass=hass, entity_id=ENT) == "manual"
    arr._handle_climate_change(_eco_event((70.0, 77.0), (74.0, 77.0)))
    await H.drain(hass, rounds=6)
    assert _booked(arr)


@pytest.mark.parametrize("style,want", [("range", ""), ("select", "manual")])
def test_no_claim_read_is_range_style_only(mods, monkeypatch, style, want):
    coord, hass = _rig(mods, monkeypatch, style=style)
    eco = _eco(mods, hass)
    assert eco.preset_of(hass.states.get(ENT), None, hass=hass, entity_id=ENT) == want


def test_no_claim_read_unwired_context_is_manual(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    S = _S(mods)
    monkeypatch.setattr(S._CTX, "hold_style", None)
    eco = _eco(mods, hass)
    assert eco.preset_of(hass.states.get(ENT), None, hass=hass, entity_id=ENT) == "manual"


@pytest.mark.asyncio
async def test_first_enable_no_claim_waits_for_immune_hold_then_writes(mods, monkeypatch):
    """Fix-up 3: a person's hold always wins. Nothing held, immune hold
    active (gate a/b) -> no write over 3 full ticks; the hold expires ->
    the range is written on the next full tick."""
    _clock(monkeypatch, mods, T0 + 600)
    coord, hass = _rig(mods, monkeypatch)
    arr = coord._override_arrester
    monkeypatch.setattr(arr, "_is_hold_immune", lambda z: z == ZONE)
    for _ in range(3):
        await _tick(coord, hass)
    assert _temps(hass) == [] and _selects(hass) == []
    monkeypatch.setattr(arr, "_is_hold_immune", lambda z: False)
    await _tick(coord, hass)
    assert _temps(hass) == [{"entity_id": ENT, "target_temp_low": 70.0, "target_temp_high": 77.0}]


@pytest.mark.parametrize("gate", ["tao", "grace", "borrow"])
@pytest.mark.asyncio
async def test_first_enable_no_claim_waits_for_each_gate(mods, monkeypatch, gate):
    """Gates (a/b) TAO, (c) grace, (e) borrow each hold the first write."""
    _clock(monkeypatch, mods, T0 + 600)
    coord, hass = _rig(mods, monkeypatch)
    arr = coord._override_arrester
    if gate == "tao":
        arr._temp_arrester_override_active = True
    elif gate == "grace":
        arr._grace_timers[ZONE] = lambda: None
    else:
        arr._nudge_in_flight.add(ZONE)
    await _tick(coord, hass)
    assert _temps(hass) == []


def test_is_no_claim_verb(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    S = _S(mods)
    eco = _eco(mods, hass)
    assert eco.is_no_claim(hass, ENT, "") is True
    assert eco.is_no_claim(hass, ENT, "home") is False
    eco._held[ENT] = S.Held("home", S.HELD_RANGE, 70.0, 77.0, T0, None)
    assert eco.is_no_claim(hass, ENT, "") is False
    assert S.strategy_for(hass, CAR).is_no_claim(hass, CAR, "") is False


# ==========================================================================
# Framing C test gaps (fix-up 4)
# ==========================================================================


def _hold_style_selector(schema):
    for key, val in schema.schema.items():
        inner = getattr(val, "schema", None)
        if inner is None:
            continue
        inner = getattr(inner, "schema", inner)
        for k2, v2 in inner.items():
            if str(k2) == "hvac_thermostat_hold_style":
                return k2, v2
    raise AssertionError("hold-style selector not found")


def _zm_hvac_flow(stored):
    from test_forms_release1 import SIBLING, THERMO, ZONE as ZM_ZONE, _zm_flow
    from custom_components.universal_room_automation.const import CONF_ZONE_THERMOSTAT
    z = {CONF_ZONE_THERMOSTAT: THERMO}
    if stored is not None:
        z["hvac_thermostat_hold_style"] = stored
    flow, entry, _ = _zm_flow({ZM_ZONE: dict(z), SIBLING: dict(z)})
    return flow, entry, ZM_ZONE


def test_stored_select_is_the_form_default_and_survives_another_edit():
    """C-1: stored `select` renders as the default, and a save that edits a
    different field keeps it (never silently flipped to `range`)."""
    import _forms_harness as h
    from test_forms_release1 import _render
    flow, entry, zname = _zm_hvac_flow("select")
    res = _render(flow, "zone_hvac")
    key, _sel = _hold_style_selector(res["data_schema"])
    assert key.default() == "select"
    sub = h.frontend_submit(res["data_schema"])
    assert sub["advanced"]["hvac_thermostat_hold_style"] == "select"
    sub["advanced"]["hvac_ac_load_sensor"] = "sensor.ac_power"
    h.run(flow.async_step_zone_hvac(sub))
    z = entry.options["zones"][zname]
    assert z["hvac_ac_load_sensor"] == "sensor.ac_power"
    assert z["hvac_thermostat_hold_style"] == "select"


def test_hold_style_selector_offers_exactly_range_and_select():
    """C-2: the selector offers both styles, in order, with the translation key."""
    from test_forms_release1 import _render
    flow, _entry, _z = _zm_hvac_flow(None)
    res = _render(flow, "zone_hvac")
    key, sel = _hold_style_selector(res["data_schema"])
    cfg = sel.config
    assert list(cfg["options"]) == ["range", "select"]
    assert cfg["translation_key"] == "hvac_thermostat_hold_style"
    assert key.default() == "range"


def test_refresh_zm_zone_wins_over_legacy_entry(mods, monkeypatch):
    """C-3: a ZM zone (`range`) and a legacy entry (`select`) on one
    thermostat -> the ZM value wins (discovery's rule)."""
    from runtime_harness import StubConfigEntry, make_zone_manager_entry
    from custom_components.universal_room_automation.const import ENTRY_TYPE_ZONE
    coord, hass = _rig(mods, monkeypatch)
    coord.zone_manager.zones[ZONE].thermostat_hold_style = "select"
    hass.config_entries._entries.append(make_zone_manager_entry(
        zones={"Eco": {"zone_thermostat": ENT, "zone_rooms": [],
                       "hvac_thermostat_hold_style": "range"}},
        entry_id="zm_eco",
    ))
    hass.config_entries._entries.append(StubConfigEntry(
        entry_id="legacy_eco", entry_type=ENTRY_TYPE_ZONE,
        options={"zone_thermostat": ENT, "hvac_thermostat_hold_style": "select"},
    ))
    assert coord.zone_manager.refresh_hold_styles() == [ZONE]
    assert coord.zone_manager.zones[ZONE].thermostat_hold_style == "range"


def test_flush_entity_clears_the_tripwire_state(mods, monkeypatch):
    """C-4: a profile switch (`flush_entity`) forgets the trip-wire count
    and the raised latch."""
    coord, hass = _rig(mods, monkeypatch)
    _capture_issues(monkeypatch)
    eco = _eco(mods, hass)
    assert [_verb(eco, hass) for _ in range(3)] == [False, False, True]
    assert eco._hold_mismatch.get(ENT) == 3 and ENT in eco._hold_mismatch_raised
    eco.flush_entity(ENT)
    assert ENT not in eco._hold_mismatch
    assert ENT not in eco._hold_mismatch_raised


def test_is_no_claim_wrapper_fails_closed_to_false(mods, monkeypatch):
    """C-5: a raising strategy -> `_w1c_is_no_claim` is False (S1 takes its
    normal path; never a spurious gate skip)."""
    coord, hass = _rig(mods, monkeypatch)
    hvac = mods["hvac"]

    class _Boom:
        def is_no_claim(self, *a, **k):
            raise RuntimeError("x")
    monkeypatch.setattr(hvac, "_w1c_strategy", lambda h, e: _Boom())
    assert hvac._w1c_is_no_claim(hass, ENT, "") is False
