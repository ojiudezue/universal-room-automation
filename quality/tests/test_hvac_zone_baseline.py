"""DPM-PER-ZONE-HEAT-1 Build 2 (D2) — per-zone comfort ranges as the ZONE
baseline, read by every baseline consumer through ONE helper
(`HVACCoordinator.zone_baseline`). Plan:
docs/planning/PLANNING_ecobee_hold_and_per_zone_heat.md §3.2-§3.6, §4.2, §5, §6, D2.

Falsifiable invariant (INV-ZB): for every reader C1-C8 the (cool, heat) pair
used for (zone Z, preset P) is `zone_baseline(Z, P)`; with no per-zone values
anywhere every reader returns today's (house) values.

Rig: the shared W1-B harness (real HVACCoordinator / OverrideArrester /
PresetManager / adapters on the smoke StubHass). zone_1 = ecobee over HomeKit
(with a Current Mode select), zones 2/3 = Carrier. Season pinned to summer:
house Home = (cool 77, heat 70). The per-zone pair is the Wigton Master
Suite Home 71/76 -> (cool 76, heat 71): asymmetric against the house pair so
a swapped tuple, the house value and the zone value are three different
numbers (plan §3.5).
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
import test_ecobee_hold_style as E  # noqa: E402

ZONE, ENT, CAR, CAR_ZONE = E.ZONE, E.ENT, E.CAR, E.CAR_ZONE
CAR3, CAR3_ZONE = "climate.test_zone_3", "zone_3"
ZPAIR = (76.0, 71.0)          # per-zone Home (cool, heat)
HOUSE_HOME = (77.0, 70.0)     # summer house Home (cool, heat), hand-derived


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


def _zone(coord, zid=ZONE):
    return coord.zone_manager.zones[zid]


def _set_pair(coord, zid=ZONE, preset="home", pair=ZPAIR):
    _zone(coord, zid).preset_ranges = {**_zone(coord, zid).preset_ranges, preset: pair}


def _rig(mods, monkeypatch, **kw):
    E._clock(monkeypatch, mods, kw.pop("t", E.T0))
    return E._rig(mods, monkeypatch, **kw)


def _pm(coord):
    return coord._preset_manager


# ==========================================================================
# The helper itself
# ==========================================================================


@pytest.mark.parametrize("preset", ["home", "sleep", "away", "vacation"])
def test_unset_is_house_baseline_all_readers(mods, monkeypatch, preset):
    """INV-ZB byte-identity: no per-zone values -> every reader returns the
    house value (hand-derived summer literals)."""
    want = {"home": (77, 70), "sleep": (76, 70), "away": (82, 60), "vacation": (85, 58)}[preset]
    coord, hass = _rig(mods, monkeypatch)
    for zid in (ZONE, CAR_ZONE, CAR3_ZONE):
        assert tuple(coord.zone_baseline(zid, preset)) == want
    # C1 arrester reference (Carrier = baseline unchanged; ecobee no-held = baseline)
    assert coord._override_arrester._baseline_resolver(CAR_ZONE, preset) == (preset, *want)
    assert coord._override_arrester._baseline_resolver(ZONE, preset) == (preset, *want)
    # C3 S10 desired
    from custom_components.universal_room_automation.domain_coordinators.preset_overrides import (
        OverrideEngine,
    )
    (lo, hi), _r = coord._s10_desired(CAR_ZONE, preset, OverrideEngine(), {})
    assert (lo, hi) == (want[1], want[0])
    # C5 ecobee effective range (wire = (heat, cool) whole degrees)
    assert E._eco(mods, hass).effective_range(ENT, preset) == (want[1], want[0])
    # C7 display
    cr = coord.zone_comfort_ranges(ZONE)
    assert cr[preset] == {"heat": want[1], "cool": want[0], "source": "house"}


def test_zone_baseline_unknown_zone_and_season_passthrough(mods, monkeypatch):
    coord, _hass = _rig(mods, monkeypatch)
    assert tuple(coord.zone_baseline("zone_99", "home")) == (77, 70)
    assert tuple(coord.zone_baseline(None, "home")) == (77, 70)
    assert tuple(coord.zone_baseline(ZONE, "home", "winter")) == (72, 70)
    _set_pair(coord)
    # Not seasonal (O3): the per-zone pair wins in every season.
    assert coord.zone_baseline(ZONE, "home", "winter") == ZPAIR
    assert coord.zone_baseline(ZONE, "sleep") == (76, 70)        # other preset: house


def test_conflicting_preset_uses_house_value(mods, monkeypatch):
    coord, _hass = _rig(mods, monkeypatch)
    _set_pair(coord)
    _zone(coord).preset_range_conflicts = ["home"]
    assert tuple(coord.zone_baseline(ZONE, "home")) == (77, 70)
    assert coord._w1c_zone_baseline(ENT, "home", zone_only=True) is None


# ==========================================================================
# C1-C8: the per-zone pair reaches every reader
# ==========================================================================


async def _c1(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord, CAR_ZONE)
    return coord._override_arrester._baseline_resolver(CAR_ZONE, "home")[1:]


async def _c1_ecobee(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord)
    return coord._override_arrester._baseline_resolver(ZONE, "home")[1:]


async def _c2(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord, CAR_ZONE)
    H.set_climate(hass, CAR, preset_mode="manual", low=60.0, high=85.0)
    arr = coord._override_arrester
    await arr.async_startup_audit(_pm(coord), "home_day")
    ep = arr._arrest_episode[CAR_ZONE]
    return (ep["expected_cool"], ep["expected_heat"])


async def _c3(mods, monkeypatch):
    from custom_components.universal_room_automation.domain_coordinators.preset_overrides import (
        OverrideEngine,
    )
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord, CAR_ZONE)
    (lo, hi), _r = coord._s10_desired(CAR_ZONE, "home", OverrideEngine(), {})
    return (hi, lo)


async def _c4(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord, CAR_ZONE)
    heat, cool = coord._predictor._resolve_baseline_range(CAR_ZONE)
    return (cool, heat)


async def _c5(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord)
    lo, hi = E._eco(mods, hass).effective_range(ENT, "home")
    return (hi, lo)


async def _c6(mods, monkeypatch):
    """Unsettled select hold (style `select`) of Home -> the zone pair."""
    coord, hass = _rig(mods, monkeypatch, style="select")
    _set_pair(coord)
    S = E._S(mods)
    eco = E._eco(mods, hass)
    eco._held[ENT] = S.Held("home", S.HELD_SELECT, None, None, E.T0, None)
    return tuple(eco.reference_setpoints(hass, ENT, "home", (99.0, 50.0)))


async def _c7(mods, monkeypatch):
    """`sensor.ura_hvac_coordinator_active_preset_overrides` resolved_ranges."""
    from custom_components.universal_room_automation import sensor as sensor_mod
    from custom_components.universal_room_automation.domain_coordinators.preset_overrides import (
        PresetOverride,
    )
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord, CAR_ZONE)
    coord._guest_mode_actuation_enabled = True
    ec = types.SimpleNamespace(_dynamic_preset_overrides={CAR_ZONE: [
        PresetOverride(source="dynamic_preset", preset="home", priority=30),
    ]})
    fake = types.SimpleNamespace(_get_ec=lambda: ec, _get_hvac=lambda: coord)
    attrs = sensor_mod.HVACActivePresetOverridesSensor.extra_state_attributes.fget(fake)
    rr = attrs["resolved_ranges"][CAR_ZONE]
    return (rr["cool_high"], None)


async def _c8(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord)
    ovs, _reason = _dpm_build(mods, coord, hass)
    return (ovs[0].cool_high, None)


def _dpm_build(mods, coord, hass, *, wire_hvac=True, offset=0.0):
    from custom_components.universal_room_automation.domain_coordinators.dynamic_preset import (
        DynamicPresetOverrideSource,
    )
    DOMAIN = mods["const"].DOMAIN
    if wire_hvac:
        hass.data[DOMAIN]["coordinator_manager"] = types.SimpleNamespace(
            coordinators={"hvac": coord})
    else:
        hass.data[DOMAIN].pop("coordinator_manager", None)
    src = DynamicPresetOverrideSource(hass=hass, get_options=lambda: {})
    from custom_components.universal_room_automation.domain_coordinators.energy_const import (
        CONF_ZONE_DYNAMIC_PRESET_OFFSET,
    )
    return src._build_overrides_with_reason(
        zone_id=ZONE, zone_data={CONF_ZONE_DYNAMIC_PRESET_OFFSET: offset},
        bucket="mild", house_state="home_day", cool_high_adjustment_f=0.0,
        resolved_pm=coord._preset_manager,
    )


_READERS = {
    "C1_arrester_reference_carrier": (_c1, ZPAIR),
    "C1_arrester_reference_ecobee": (_c1_ecobee, ZPAIR),
    "C2_startup_audit": (_c2, ZPAIR),
    "C3_s10_desired": (_c3, ZPAIR),
    "C4_predictor_baseline": (_c4, ZPAIR),
    "C5_ecobee_effective_range": (_c5, ZPAIR),
    "C6_reference_unsettled_select": (_c6, ZPAIR),
    "C7_active_overrides_resolved_range": (_c7, (76.0, None)),
    "C8_dpm_anchor": (_c8, (76.0, None)),
}


@pytest.mark.parametrize("reader", sorted(_READERS))
@pytest.mark.asyncio
async def test_zone_values_reach_every_reader(mods, monkeypatch, reader):
    fn, want = _READERS[reader]
    got = await fn(mods, monkeypatch)
    assert tuple(float(x) if x is not None else None for x in got) == want, reader


@pytest.mark.asyncio
async def test_asymmetric_pair_order(mods, monkeypatch):
    """§3.5: the zone pair (cool 76, heat 71) lands as low=71 / high=76 at
    C3 (S10 desired), C4 (predictor, (heat, cool)) and C5 (wire)."""
    from custom_components.universal_room_automation.domain_coordinators.preset_overrides import (
        OverrideEngine,
    )
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord, CAR_ZONE)
    _set_pair(coord, ZONE)
    assert coord._s10_desired(CAR_ZONE, "home", OverrideEngine(), {})[0] == (71.0, 76.0)
    assert coord._predictor._resolve_baseline_range(CAR_ZONE) == (71.0, 76.0)
    assert E._eco(mods, hass).effective_range(ENT, "home") == (71, 76)
    assert E._eco(mods, hass).preset_range_original(hass, ENT, "home") == (71, 76)


@pytest.mark.asyncio
async def test_banking_release_writes_zone_pair_heat_low(mods, monkeypatch):
    """C4 forward trace: an S11 release on a zone with no snapshot writes
    the zone baseline as (low=heat 71, high=cool 76), never (76, 71)."""
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord, CAR_ZONE)
    await coord._predictor._release_banked_zones({CAR_ZONE})
    await H.drain(hass)
    writes = E._temps(hass, CAR)
    assert writes and writes[-1]["target_temp_low"] == 71.0
    assert writes[-1]["target_temp_high"] == 76.0


# ==========================================================================
# INV-EH with per-zone values (ecobee)
# ==========================================================================


@pytest.mark.asyncio
async def test_s1_holds_the_zone_pair_on_a_range_ecobee(mods, monkeypatch):
    """Master Suite Home 71/76 on a `range` ecobee: S1 sends ONE range
    71/76 (not the house 70/77, not the device comfort 71/75), zero selects."""
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord)
    await E._tick(coord, hass)
    assert E._temps(hass) == [{"entity_id": ENT, "target_temp_low": 71.0, "target_temp_high": 76.0}]
    assert E._selects(hass) == []
    assert E._held3(E._eco(mods, hass)) == ("home", "range", 71.0, 76.0)


@pytest.mark.asyncio
async def test_wall_change_delta_against_the_zone_pair(mods, monkeypatch):
    """INV-AR: held 71/76; a wall change to 73/78 books delta 2.0 (against
    the zone pair). Against the house 70/77 it would read 3.0 on the heat
    leg, against the device comfort 71/75 3.0 on the cool leg."""
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord)
    arr = coord._override_arrester
    await E._tick(coord, hass)
    E._set_eco(hass, low=71.0, high=76.0)
    await E._tick(coord, hass)
    assert arr._resolve_reference(ZONE, "home") == ("home", 76.0, 71.0)
    E._set_eco(hass, low=73.0, high=78.0)
    arr._handle_climate_change(E._eco_event((71.0, 76.0), (73.0, 78.0)))
    await H.drain(hass, rounds=6)
    rows = [r for r in hass.data[mods["const"].DOMAIN]["activity_logger"].actions("override_detected")
            if r.get("entity_id") == ENT]
    assert len(rows) == 1
    assert rows[0]["details"]["delta_f"] == 2.0


@pytest.mark.parametrize("style,per_zone,want", [
    ("range", None, "range"),
    ("range", "home", "range"),
    ("range", "sleep", "range"),
    ("select", None, "select"),
    # WIGTON-ECOBEE-ZONE-PRESET-MATCH-1: under `select` a zone pair with no
    # comfort verdict yet (unchecked) selects; a mismatch holds the range
    # (`test_select_style_with_zone_pair_writes_range` below).
    ("select", "home", "select"),
    ("select", "sleep", "select"),   # a pair for ANOTHER preset does not force R
])
def test_style_x_per_zone_matrix(mods, monkeypatch, style, per_zone, want):
    coord, hass = _rig(mods, monkeypatch, style=style)
    if per_zone == "home":
        _set_pair(coord)
    elif per_zone == "sleep":
        _set_pair(coord, preset="sleep", pair=(75.0, 69.0))
    assert E._eco(mods, hass)._branch_for(hass, ENT, "home")[0] == want


@pytest.mark.asyncio
async def test_select_style_with_zone_pair_writes_range(mods, monkeypatch):
    """Rung 2 end to end: `select` style + per-zone Home whose comfort check
    read `mismatch` (WIGTON-ECOBEE-ZONE-PRESET-MATCH-1) -> S1 writes the
    range 71/76 and no select."""
    import time as _time
    coord, hass = _rig(mods, monkeypatch, style="select")
    _set_pair(coord)
    coord._comfort_verdicts[(ENT, "home")] = {
        "verdict": "mismatch", "checked_at": _time.time(), "issued_wall": 0.0,
        "zone": ZPAIR, "zone_cool": ZPAIR[0], "zone_heat": ZPAIR[1],
        "device_cool": 75.0, "device_heat": 71.0,
    }
    await E._tick(coord, hass)
    assert E._selects(hass) == []
    assert E._temps(hass) == [{"entity_id": ENT, "target_temp_low": 71.0, "target_temp_high": 76.0}]


@pytest.mark.asyncio
async def test_away_vacation_tie_reads_manual_until_held(mods, monkeypatch):
    """Known tie (§6): Away and Vacation hold the same pair 67/77. With
    nothing held the never-held fallback matches two presets: `select`
    style reads `manual`, `range` style reads "" (no claim, Build 1 fix-up
    2). Once S1 holds Away, `held` decides: `away`."""
    for style, want in (("select", "manual"), ("range", "")):
        coord, hass = _rig(mods, monkeypatch, style=style, low=67.0, high=77.0)
        _set_pair(coord, preset="away", pair=(77.0, 67.0))
        _set_pair(coord, preset="vacation", pair=(77.0, 67.0))
        eco = E._eco(mods, hass)
        st = hass.states.get(ENT)
        assert eco.preset_of(st, None, hass=hass, entity_id=ENT) == want, style
    await eco.pin_preset(hass, ENT, "away", site="S1", zone_id=ZONE, reason="t",
                         emit=mods["hvac_setpoint"].emit_set_preset_mode)
    await H.drain(hass)
    assert eco.preset_of(hass.states.get(ENT), None, hass=hass, entity_id=ENT) == "away"


# ==========================================================================
# C2 / E8: startup audit
# ==========================================================================


def _spy_reference(monkeypatch, mods):
    calls: list[str] = []
    S = E._S(mods)
    for cls in (S.GenericStrategy, S.EcobeeHomeKitStrategy):
        orig = cls.reference_setpoints

        def _spy(self, hass, entity_id, preset, baseline, _o=orig):
            calls.append(entity_id)
            return _o(self, hass, entity_id, preset, baseline)
        monkeypatch.setattr(cls, "reference_setpoints", _spy)
    return calls


@pytest.mark.asyncio
async def test_startup_audit_per_zone_single_reference(mods, monkeypatch):
    """Two Carrier zones in manual with different pairs: each episode is
    measured against ITS OWN pair, and `reference_setpoints` runs exactly
    once per zone."""
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord, CAR_ZONE)                                  # (76, 71)
    calls = _spy_reference(monkeypatch, mods)
    for ent in (CAR, CAR3):
        H.set_climate(hass, ent, preset_mode="manual", low=60.0, high=85.0)
    arr = coord._override_arrester
    await arr.async_startup_audit(_pm(coord), "home_day")
    ep2, ep3 = arr._arrest_episode[CAR_ZONE], arr._arrest_episode[CAR3_ZONE]
    assert (ep2["expected_cool"], ep2["expected_heat"]) == (76.0, 71.0)
    assert (ep3["expected_cool"], ep3["expected_heat"]) == (77.0, 70.0)
    assert calls.count(CAR) == 1 and calls.count(CAR3) == 1


@pytest.mark.asyncio
async def test_startup_audit_resolver_unwired(mods, monkeypatch):
    """Resolver None -> today's path: ONE house pair, `reference_setpoints`
    once per manual zone (the per-zone pair is not read)."""
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord, CAR_ZONE)
    arr = coord._override_arrester
    arr._baseline_resolver = None
    calls = _spy_reference(monkeypatch, mods)
    H.set_climate(hass, CAR, preset_mode="manual", low=60.0, high=85.0)
    await arr.async_startup_audit(_pm(coord), "home_day")
    ep2 = arr._arrest_episode[CAR_ZONE]
    assert (ep2["expected_cool"], ep2["expected_heat"]) == (77.0, 70.0)
    assert calls.count(CAR) == 1


# ==========================================================================
# Discovery: siblings, validation (§3.4)
# ==========================================================================


async def _discover(mods, zones):
    from runtime_harness import StubHass, make_coordinator_manager_entry, make_zone_manager_entry
    zm = make_zone_manager_entry(zones=zones)
    hass = StubHass(config_entries=[make_coordinator_manager_entry(), zm])
    mgr = mods["hvac_zones"].ZoneManager(hass)
    await mgr.async_discover_zones()
    return list(mgr.zones.values())


def _cfg(**pairs):
    out = {"zone_thermostat": ENT, "zone_rooms": []}
    for preset, (heat, cool) in pairs.items():
        out[f"hvac_zone_range_{preset}_heat"] = heat
        out[f"hvac_zone_range_{preset}_cool"] = cool
    return out


@pytest.mark.asyncio
async def test_discovery_fills_preset_ranges(mods):
    (z,) = await _discover(mods, {"Master Suite": _cfg(
        home=(71, 76), sleep=(69, 74), away=(67, 77), vacation=(67, 77))})
    assert z.preset_ranges == {
        "home": (76.0, 71.0), "sleep": (74.0, 69.0),
        "away": (77.0, 67.0), "vacation": (77.0, 67.0)}
    assert z.preset_range_conflicts == []


@pytest.mark.asyncio
async def test_sibling_without_keys_not_conflict(mods):
    (z,) = await _discover(mods, {
        "Master Suite": _cfg(home=(71, 76)),
        "Entertainment": {"zone_thermostat": ENT, "zone_rooms": []},
    })
    assert z.preset_ranges == {"home": (76.0, 71.0)}
    assert z.preset_range_conflicts == []


@pytest.mark.asyncio
async def test_sibling_conflict_per_preset_repair(mods, monkeypatch):
    """Two siblings with different Home pairs -> Home is a conflict (house
    value); their agreed Sleep pair is kept. The Repair names the thermostat
    and preset, and is deleted once the conflict is gone."""
    (z,) = await _discover(mods, {
        "Master Suite": _cfg(home=(71, 76), sleep=(69, 74)),
        "Entertainment": _cfg(home=(70, 76), sleep=(69, 74)),
    })
    assert z.preset_range_conflicts == ["home"]
    assert z.preset_ranges == {"sleep": (74.0, 69.0)}
    coord, hass = _rig(mods, monkeypatch)
    _zone(coord).preset_range_conflicts = ["home"]
    assert tuple(coord.zone_baseline(ZONE, "home")) == (77, 70)
    created, deleted = E._capture_issues(monkeypatch)
    coord._check_zone_comfort_repairs()
    coord._check_zone_comfort_repairs()                        # level: no re-raise
    ids = [a[2] for a, k in created if k.get("translation_key") == "zone_comfort_range_conflict"]
    assert ids == [f"zone_comfort_range_conflict_{ENT}_home"]
    (args, kw), = [(a, k) for a, k in created if k.get("translation_key") == "zone_comfort_range_conflict"]
    assert kw["translation_placeholders"] == {"thermostat": ENT, "preset": "home"}
    _zone(coord).preset_range_conflicts = []
    coord._check_zone_comfort_repairs()
    assert [a[2] for a in deleted] == [f"zone_comfort_range_conflict_{ENT}_home"]


@pytest.mark.asyncio
async def test_full_tick_evaluates_the_repairs(mods, monkeypatch):
    """Wire-in: a FULL S1 pass raises the conflict Repair; a zone-scoped
    fast run does not evaluate it."""
    coord, hass = _rig(mods, monkeypatch)
    _zone(coord).preset_range_conflicts = ["home"]
    created, _deleted = E._capture_issues(monkeypatch)
    await E._tick(coord, hass, zone_filter={ZONE})
    assert not [1 for a, k in created if k.get("translation_key") == "zone_comfort_range_conflict"]
    await E._tick(coord, hass)
    assert [a[2] for a, k in created if k.get("translation_key") == "zone_comfort_range_conflict"] == [
        f"zone_comfort_range_conflict_{ENT}_home"]


@pytest.mark.parametrize("rollout,switch,want_raised", [
    ([], True, True),
    (["zone_2"], True, False),
    (["zone_2"], False, True),   # A-M3: in the rollout but switch 01 OFF
    (["zone_2"], None, True),    # A-M3: switch 01 unresolved
])
def test_carrier_outside_rollout_repair(mods, monkeypatch, rollout, switch, want_raised):
    """O4: a Carrier zone with per-zone values the S10 rollout does not
    apply (outside it, or switch 01 not resolved True) -> Repair; applied ->
    none. The ecobee zone (range-holding) never raises it."""
    coord, hass = _rig(mods, monkeypatch)
    coord._guest_mode_actuation_enabled = switch
    _set_pair(coord, CAR_ZONE)
    _set_pair(coord, ZONE)
    monkeypatch.setattr(type(coord), "_s10_rollout_zone_ids", lambda self: frozenset(rollout))
    created, _d = E._capture_issues(monkeypatch)
    coord._check_zone_comfort_repairs()
    ids = [a[2] for a, k in created
           if k.get("translation_key") == "zone_comfort_range_carrier_outside_rollout"]
    assert ids == ([f"zone_comfort_range_carrier_outside_rollout_{CAR}"] if want_raised else [])


@pytest.mark.parametrize("pair,why", [
    ((74, 76), "gap below the 5 F min gap"),
    ((74, None), "incomplete"),
    ((70.5, 77), "not whole degrees"),
    ((50, 77), "heat below 55"),
    ((70, 99), "cool above 95"),
    (("x", 77), "not a number"),
    ((76, 71), "heat above cool (inverted pair)"),
])
@pytest.mark.asyncio
async def test_invalid_stored_pair_falls_back(mods, pair, why):
    cfg = {"zone_thermostat": ENT, "zone_rooms": [],
           "hvac_zone_range_home_heat": pair[0], "hvac_zone_range_home_cool": pair[1],
           "hvac_zone_range_sleep_heat": 69, "hvac_zone_range_sleep_cool": 74}
    (z,) = await _discover(mods, {"Master Suite": cfg})
    assert "home" not in z.preset_ranges, why
    assert z.preset_ranges == {"sleep": (74.0, 69.0)}


@pytest.mark.asyncio
async def test_gap_check_uses_the_thermostats_min_gap(mods):
    """71/77 (gap 6) is valid at min gap 5 and ignored at min gap 7."""
    cfg = _cfg(home=(71, 77))
    (z,) = await _discover(mods, {"M": dict(cfg)})
    assert z.preset_ranges == {"home": (77.0, 71.0)}
    (z,) = await _discover(mods, {"M": {**cfg, "hvac_thermostat_min_delta_f": 7}})
    assert z.preset_ranges == {}


@pytest.mark.parametrize("heat,cool,gap,err", [
    (71, 76, 5, None),
    (71, 75, 5, "zone_range_gap_too_small"),
    (71, 74, 2, None),                  # gap 3 = BASELINE_MIN_DEADBAND
    (71, 73, 2, "zone_range_gap_too_small"),
    (None, 76, 5, "zone_range_pair_incomplete"),
    (55, 65, 5, None),
    (54, 65, 5, "zone_range_out_of_bounds"),
    (80, 95, 5, None),
    (80, 96, 5, "zone_range_out_of_bounds"),
    (76, 71, 5, "zone_range_gap_too_small"),     # extreme: heat ABOVE cool (inverted)
    (73, 73, 5, "zone_range_gap_too_small"),     # heat == cool
])
def test_pair_validation_boundaries(mods, heat, cool, gap, err):
    assert mods["hvac_zones"].zone_range_pair_error(heat, cool, gap) == err


# ==========================================================================
# Form (Zone -> Thermostat, section `zone_comfort_ranges`)
# ==========================================================================


def _forms():
    import _forms_harness as h
    from test_forms_release1 import SIBLING, THERMO, ZONE as ZM_ZONE, _render, _zm_flow
    return h, SIBLING, THERMO, ZM_ZONE, _render, _zm_flow


def _flow(zones):
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow(zones)
    return h, flow, entry, ZM, SIB, THERMO, _render


def _range_keys():
    return [f"hvac_zone_range_{p}_{leg}" for p in ("home", "sleep", "away", "vacation")
            for leg in ("heat", "cool")]


def test_form_saves_flat_and_mirrors_to_sibling():
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO}, SIB: {"zone_thermostat": THERMO}})
    res = _render(flow, "zone_hvac")
    sub = h.frontend_submit(res["data_schema"])
    assert sub["zone_comfort_ranges"] == {}                    # blank = house value
    sub["zone_comfort_ranges"] = {"hvac_zone_range_home_heat": 71, "hvac_zone_range_home_cool": 76}
    h.run(flow.async_step_zone_hvac(sub))
    for name in (ZM, SIB):
        z = entry.options["zones"][name]
        assert (z["hvac_zone_range_home_heat"], z["hvac_zone_range_home_cool"]) == (71, 76), name
        assert "zone_comfort_ranges" not in z


def test_stored_values_render_as_suggested_values():
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO, "hvac_zone_range_home_heat": 71,
                                    "hvac_zone_range_home_cool": 76}})
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"])
    assert sub["zone_comfort_ranges"] == {"hvac_zone_range_home_heat": 71,
                                          "hvac_zone_range_home_cool": 76}


def test_form_clear_field_removes_from_zone_and_siblings():
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    stored = {"zone_thermostat": THERMO, "hvac_zone_range_home_heat": 71,
              "hvac_zone_range_home_cool": 76, "hvac_zone_range_sleep_heat": 69,
              "hvac_zone_range_sleep_cool": 74}
    flow, entry, _ = _zm_flow({ZM: dict(stored), SIB: dict(stored)})
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"])
    del sub["zone_comfort_ranges"]["hvac_zone_range_home_heat"]
    del sub["zone_comfort_ranges"]["hvac_zone_range_home_cool"]
    h.run(flow.async_step_zone_hvac(sub))
    for name in (ZM, SIB):
        z = entry.options["zones"][name]
        assert "hvac_zone_range_home_heat" not in z and "hvac_zone_range_home_cool" not in z, name
        assert (z["hvac_zone_range_sleep_heat"], z["hvac_zone_range_sleep_cool"]) == (69, 74), name


def test_section_not_sent_keeps_values():
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    stored = {"zone_thermostat": THERMO, "hvac_zone_range_home_heat": 71,
              "hvac_zone_range_home_cool": 76}
    flow, entry, _ = _zm_flow({ZM: dict(stored), SIB: dict(stored)})
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"], omit_sections=True)
    h.run(flow.async_step_zone_hvac(sub))
    for name in (ZM, SIB):
        z = entry.options["zones"][name]
        assert (z["hvac_zone_range_home_heat"], z["hvac_zone_range_home_cool"]) == (71, 76), name


@pytest.mark.parametrize("home,err", [
    ((71, 75), "zone_range_gap_too_small"),     # gap 4 < max(3, min gap 5)
    ((71, 76), None),
])
def test_form_rejects_gap_below_max_deadband_min_gap(home, err):
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO}})
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"])
    sub["zone_comfort_ranges"] = {"hvac_zone_range_home_heat": home[0],
                                  "hvac_zone_range_home_cool": home[1]}
    res = h.run(flow.async_step_zone_hvac(sub))
    if err is None:
        assert entry.options["zones"][ZM]["hvac_zone_range_home_cool"] == home[1]
    else:
        assert res["type"] == "form" and res["errors"] == {"base": err}
        assert "hvac_zone_range_home_heat" not in entry.options["zones"][ZM]


def test_form_gap_uses_submitted_min_gap():
    """71/77 (gap 6) passes at the stored default 5 but fails when the same
    submit raises the min gap to 7."""
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO}})
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"])
    sub["advanced"]["hvac_thermostat_min_delta_f"] = 7
    sub["zone_comfort_ranges"] = {"hvac_zone_range_home_heat": 71, "hvac_zone_range_home_cool": 77}
    res = h.run(flow.async_step_zone_hvac(sub))
    assert res["errors"] == {"base": "zone_range_gap_too_small"}


@pytest.mark.parametrize("fields", [
    {"hvac_zone_range_home_heat": 71},
    {"hvac_zone_range_home_cool": 76},
])
def test_form_pairs_both_or_neither(fields):
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO}})
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"])
    sub["zone_comfort_ranges"] = dict(fields)
    res = h.run(flow.async_step_zone_hvac(sub))
    assert res["errors"] == {"base": "zone_range_pair_incomplete"}
    assert not any(k in entry.options["zones"][ZM] for k in _range_keys())


def test_link_zone_mirrors_existing_values():
    """A zone LINKED to a thermostat whose sibling already carries per-zone
    values gets those values in the same save (the submitted, empty section
    does not clear the sibling)."""
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    sib = {"zone_thermostat": THERMO, "hvac_zone_range_home_heat": 71,
           "hvac_zone_range_home_cool": 76}
    flow, entry, _ = _zm_flow({ZM: {}, SIB: dict(sib)})
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"])
    sub["zone_thermostat"] = THERMO
    h.run(flow.async_step_zone_hvac(sub))
    for name in (ZM, SIB):
        z = entry.options["zones"][name]
        assert (z["hvac_zone_range_home_heat"], z["hvac_zone_range_home_cool"]) == (71, 76), name


# ==========================================================================
# C7 display + C8 DPM byte identity
# ==========================================================================


def test_zone_status_comfort_ranges_attr(mods, monkeypatch):
    from custom_components.universal_room_automation import sensor as sensor_mod
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord)
    hass.data[mods["const"].DOMAIN]["coordinator_manager"] = types.SimpleNamespace(
        coordinators={"hvac": coord})
    fake = types.SimpleNamespace(hass=hass, _zone_id=ZONE)
    attrs = sensor_mod.HVACZoneStatusSensor.extra_state_attributes.fget(fake)
    assert attrs["comfort_ranges"]["home"] == {"heat": 71.0, "cool": 76.0, "source": "zone"}
    assert attrs["comfort_ranges"]["sleep"] == {"heat": 70, "cool": 76, "source": "house"}
    fake2 = types.SimpleNamespace(hass=hass, _zone_id=CAR_ZONE)
    attrs2 = sensor_mod.HVACZoneStatusSensor.extra_state_attributes.fget(fake2)
    assert attrs2["comfort_ranges"]["home"]["source"] == "house"


def test_dpm_anchors_on_zone_baseline(mods, monkeypatch):
    """C8: per-zone Home cool 76 -> DPM home_high anchors on 76 (+ offset
    1 = 77). No per-zone values -> byte-identical to the PM-only path."""
    coord, hass = _rig(mods, monkeypatch)
    before, r0 = _dpm_build(mods, coord, hass, wire_hvac=False, offset=1.0)
    same, r1 = _dpm_build(mods, coord, hass, wire_hvac=True, offset=1.0)
    assert r0 is None and r1 is None
    assert [(o.cool_low, o.cool_high) for o in same] == [(o.cool_low, o.cool_high) for o in before]
    _set_pair(coord)
    ovs, _r = _dpm_build(mods, coord, hass, wire_hvac=True, offset=1.0)
    assert ovs[0].cool_high == 77.0
    assert ovs[0].cool_low == 69.0               # the retired -7 low side, untouched (N3)


def test_dpm_falls_back_to_pm_when_zone_baseline_raises(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    ref, _ = _dpm_build(mods, coord, hass, wire_hvac=False)
    monkeypatch.setattr(type(coord), "zone_baseline",
                        lambda self, *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    got, reason = _dpm_build(mods, coord, hass, wire_hvac=True)
    assert reason is None
    assert [o.cool_high for o in got] == [o.cool_high for o in ref]


# ==========================================================================
# Refresh on a Zone Manager options save (no restart)
# ==========================================================================


def _zm_entry(zones):
    from runtime_harness import make_zone_manager_entry
    return make_zone_manager_entry(zones=zones, entry_id="zm_zb")


@pytest.mark.asyncio
async def test_zm_save_applies_without_restart_and_is_not_booked(mods, monkeypatch):
    """Held 70/77 (house Home), matched. The Zone Manager save adds Home
    71/76: the next FULL pass re-holds 71/76; the arrester reference moved in
    the same pass, so the device's echo 70/77 -> 71/76 books nothing."""
    coord, hass = _rig(mods, monkeypatch, t=E.T0 + 600)
    zm = _zm_entry({"Master Suite": {"zone_thermostat": ENT, "zone_rooms": []}})
    hass.config_entries._entries.append(zm)
    arr = coord._override_arrester
    await E._tick(coord, hass)
    E._set_eco(hass, low=70.0, high=77.0)
    await E._tick(coord, hass)
    hass.services.calls.clear()
    zm.options["zones"]["Master Suite"].update(
        {"hvac_zone_range_home_heat": 71, "hvac_zone_range_home_cool": 76})
    await E._tick(coord, hass)
    assert _zone(coord).preset_ranges == {"home": (76.0, 71.0)}
    assert E._temps(hass) == [{"entity_id": ENT, "target_temp_low": 71.0, "target_temp_high": 76.0}]
    assert arr._resolve_reference(ZONE, "home") == ("home", 76.0, 71.0)
    E._set_eco(hass, low=71.0, high=76.0)
    arr._handle_climate_change(E._eco_event((70.0, 77.0), (71.0, 76.0)))
    await H.drain(hass, rounds=6)
    rows = [r for r in hass.data[mods["const"].DOMAIN]["activity_logger"].actions("override_detected")
            if r.get("entity_id") == ENT]
    assert rows == []
    assert not E._booked(arr)


@pytest.mark.asyncio
async def test_zm_save_gap_change_reaches_wire_range_without_restart(mods, monkeypatch):
    """WIGTON-NARROW-RANGES-1 (closes A-L3): a ZM save that changes the min
    gap reaches the ecobee wire range on the next FULL pass (no restart);
    a fast run does not refresh. 5 -> 3 sends 71/74; 3 -> 5 widens again."""
    coord, hass = _rig(mods, monkeypatch, t=E.T0 + 600)
    _zone(coord).thermostat_min_delta_f = 5.0           # as discovered
    zm = _zm_entry({"Master Suite": {"zone_thermostat": ENT, "zone_rooms": [],
                                     "hvac_thermostat_min_delta_f": 3}})
    hass.config_entries._entries.append(zm)
    wire = mods["hvac_strategy"].EcobeeHomeKitStrategy.wire_range
    await E._tick(coord, hass, zone_filter={ZONE})
    assert wire(71, 74, entity_id=ENT) == (71, 76)       # fast run: no refresh
    await E._tick(coord, hass)
    assert _zone(coord).thermostat_min_delta_f == 3.0
    assert wire(71, 74, entity_id=ENT) == (71, 74)
    assert coord.zone_manager.refresh_preset_ranges() == []   # unchanged: no-op
    zm.options["zones"]["Master Suite"]["hvac_thermostat_min_delta_f"] = 5
    assert coord.zone_manager.refresh_preset_ranges() == [ZONE]
    assert wire(71, 74, entity_id=ENT) == (71, 76)


@pytest.mark.asyncio
async def test_zm_save_clear_returns_to_house_and_fast_run_skips(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch, t=E.T0 + 600)
    zm = _zm_entry({"Master Suite": {"zone_thermostat": ENT, "zone_rooms": [],
                                     "hvac_zone_range_home_heat": 71,
                                     "hvac_zone_range_home_cool": 76}})
    hass.config_entries._entries.append(zm)
    await E._tick(coord, hass, zone_filter={ZONE})
    assert _zone(coord).preset_ranges == {}                      # fast run: no refresh
    await E._tick(coord, hass)
    assert _zone(coord).preset_ranges == {"home": (76.0, 71.0)}
    for k in ("hvac_zone_range_home_heat", "hvac_zone_range_home_cool"):
        del zm.options["zones"]["Master Suite"][k]
    assert coord.zone_manager.refresh_preset_ranges() == [ZONE]
    assert _zone(coord).preset_ranges == {}
    assert tuple(coord.zone_baseline(ZONE, "home")) == (77, 70)
    assert coord.zone_manager.refresh_preset_ranges() == []


def test_refresh_sibling_conflict_and_repair(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    zm = _zm_entry({"A": _cfg(home=(71, 76)), "B": _cfg(home=(70, 76))})
    hass.config_entries._entries.append(zm)
    assert coord.zone_manager.refresh_preset_ranges() == [ZONE]
    assert _zone(coord).preset_range_conflicts == ["home"]
    assert _zone(coord).preset_ranges == {}


def test_refresh_unset_is_byte_identical(mods, monkeypatch):
    """No per-zone keys in config: nothing changes, and a zone whose
    thermostat no entry names keeps its state."""
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord, CAR_ZONE)
    hass.config_entries._entries.append(
        _zm_entry({"Master Suite": {"zone_thermostat": ENT, "zone_rooms": []}}))
    assert coord.zone_manager.refresh_preset_ranges() == []
    assert _zone(coord).preset_ranges == {}
    assert _zone(coord, CAR_ZONE).preset_ranges == {"home": ZPAIR}


def test_refresh_gap_uses_sibling_min_gap(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    hass.config_entries._entries.append(_zm_entry({
        "A": _cfg(home=(71, 77)),
        "B": {**_cfg(home=(71, 77)), "hvac_thermostat_min_delta_f": 7}}))
    coord.zone_manager.refresh_preset_ranges()
    assert _zone(coord).preset_ranges == {}


def test_refresh_reads_legacy_zone_entry(mods, monkeypatch):
    from runtime_harness import StubConfigEntry
    from custom_components.universal_room_automation.const import ENTRY_TYPE_ZONE
    coord, hass = _rig(mods, monkeypatch)
    hass.config_entries._entries.append(StubConfigEntry(
        entry_id="legacy_eco", entry_type=ENTRY_TYPE_ZONE, options=_cfg(home=(71, 76))))
    assert coord.zone_manager.refresh_preset_ranges() == [ZONE]
    assert _zone(coord).preset_ranges == {"home": (76.0, 71.0)}


@pytest.mark.asyncio
async def test_carrier_zm_save_moves_s10_target_and_reference_together(mods, monkeypatch):
    from custom_components.universal_room_automation.domain_coordinators.preset_overrides import (
        OverrideEngine,
    )
    coord, hass = _rig(mods, monkeypatch)
    zm = _zm_entry({"Z2": {"zone_thermostat": CAR, "zone_rooms": [],
                           "hvac_zone_range_home_heat": 71, "hvac_zone_range_home_cool": 76}})
    hass.config_entries._entries.append(zm)
    await E._tick(coord, hass)
    assert coord._s10_desired(CAR_ZONE, "home", OverrideEngine(), {})[0] == (71.0, 76.0)
    assert coord._override_arrester._resolve_reference(CAR_ZONE, "home") == ("home", 76.0, 71.0)


# ==========================================================================
# Fix-up: D-HIGH-1 stale S10 restore on a live-original adapter (ecobee)
# ==========================================================================


def _rollout(hass, zones=(ZONE,)):
    cm = next(e for e in hass.config_entries.async_entries() if "zones" not in (e.options or {}))
    cm.options = {**(cm.options or {}), "hvac_s10_rollout_zone_ids": list(zones)}


async def _s10_edit_then_move_baseline(mods, monkeypatch, coord, hass):
    """S10 edits Home 70/77 -> 72/76 (snapshot 70/77 captured), then the
    zone's Home moves to per-zone 68/75."""
    coord._zone_state_store = H.FakeStore()
    _rollout(hass)
    await E._tick(coord, hass)
    E._set_eco(hass, low=70.0, high=77.0)
    coord.zone_manager.update_zone_climate_state(ZONE)
    coord._zones_written_this_cycle.clear()
    coord.set_custom_ranges_enabled(True, source="user")
    real = coord._s10_desired
    monkeypatch.setattr(coord, "_s10_desired",
                        lambda z, p, e, o: ((72.0, 76.0), "preset_range_dpm"))
    await coord._async_apply_preset_overrides()
    await H.drain(hass)
    snap = coord._s10_snapshots[ZONE]["home"]
    assert (snap["low"], snap["high"]) == (70.0, 77.0)
    E._set_eco(hass, low=72.0, high=76.0)
    monkeypatch.setattr(coord, "_s10_desired", real)
    _set_pair(coord, pair=(75.0, 68.0))


@pytest.mark.parametrize("how", ["switch_off", "out_of_rollout"])
@pytest.mark.asyncio
async def test_s10_restore_follows_live_zone_baseline_not_snapshot(mods, monkeypatch, how):
    coord, hass = _rig(mods, monkeypatch, t=E.T0 + 600)
    await _s10_edit_then_move_baseline(mods, monkeypatch, coord, hass)
    eco = E._eco(mods, hass)
    if how == "switch_off":
        coord.set_custom_ranges_enabled(False, source="user")
    else:
        _rollout(hass, zones=())
    hass.services.calls.clear()
    await coord._async_apply_preset_overrides()
    await H.drain(hass)
    assert eco._ranges == {}
    assert eco.effective_range(ENT, "home") == (68, 75)
    assert E._temps(hass)[-1] == {"entity_id": ENT, "target_temp_low": 68.0, "target_temp_high": 75.0}
    E._set_eco(hass, low=68.0, high=75.0)
    await E._tick(coord, hass)
    assert coord.zone_comfort_ranges(ZONE)["home"]["heat"] == 68.0
    assert eco.effective_range(ENT, "home") == (68, 75)


@pytest.mark.asyncio
async def test_s10_restore_drops_entry_persisted_from_stale_replay(mods, monkeypatch):
    """An entry an older build stored by replaying a stale snapshot (no
    snapshot left) is dropped on the first restore pass; S1 then re-holds
    the zone baseline."""
    coord, hass = _rig(mods, monkeypatch, t=E.T0 + 600)
    eco = E._eco(mods, hass)
    S = E._S(mods)
    await E._tick(coord, hass)
    E._set_eco(hass, low=70.0, high=77.0)
    season = S._ctx_season()
    eco._ranges[(ENT, "home", season)] = (72.0, 76.0)
    coord.set_custom_ranges_enabled(False, source="user")
    await coord._async_apply_preset_overrides()
    assert eco._ranges == {}
    _set_pair(coord, pair=(75.0, 68.0))
    hass.services.calls.clear()
    await E._tick(coord, hass)
    assert E._temps(hass) == [{"entity_id": ENT, "target_temp_low": 68.0, "target_temp_high": 75.0}]


@pytest.mark.asyncio
async def test_s10_forget_keeps_rollout_zone_while_on(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch, t=E.T0 + 600)
    eco = E._eco(mods, hass)
    season = E._S(mods)._ctx_season()
    eco._ranges[(ENT, "home", season)] = (72.0, 76.0)
    _rollout(hass)
    coord.set_custom_ranges_enabled(True, source="user")
    coord._s10_forget_live_ranges(coord._s10_rollout_zone_ids())
    assert eco._ranges == {(ENT, "home", season): (72.0, 76.0)}
    coord._guest_mode_actuation_enabled = None
    coord._s10_forget_live_ranges(frozenset())
    assert eco._ranges != {}


def test_carrier_is_not_live_original(mods, monkeypatch):
    coord, hass = _rig(mods, monkeypatch)
    S = E._S(mods)
    assert S.strategy_for(hass, CAR).preset_range_original_is_live() is False
    assert S.strategy_for(hass, CAR).forget_preset_ranges(CAR) == 0
    assert E._eco(mods, hass).preset_range_original_is_live() is True


# ==========================================================================
# Fix-up: relink rules (A-H1, A-M1, A-M2, C-G1, C-G2)
# ==========================================================================

OTHER = "climate.other_thermostat"
_HOME = {"hvac_zone_range_home_heat": 71, "hvac_zone_range_home_cool": 76}
_SLEEP = {"hvac_zone_range_sleep_heat": 69, "hvac_zone_range_sleep_cool": 74}


def _relink(zones, *, typed=None, keep_section=True):
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow(zones)
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"])
    sub["zone_thermostat"] = OTHER
    if typed is not None:
        sub["zone_comfort_ranges"] = {**sub.get("zone_comfort_ranges", {}), **typed}
    if not keep_section:
        sub.pop("zone_comfort_ranges", None)
    res = h.run(flow.async_step_zone_hvac(sub))
    return res, entry.options["zones"], ZM, SIB, THERMO


def _ranges_of(z):
    return {k: v for k, v in z.items() if k.startswith("hvac_zone_range_")}


def test_relink_to_thermostat_with_values_copies_and_old_untouched():
    _h, SIB, THERMO, ZM, _r, _f = _forms()
    zones = {ZM: {"zone_thermostat": THERMO, **_HOME, **_SLEEP},
             SIB: {"zone_thermostat": THERMO, **_HOME, **_SLEEP},
             "Far": {"zone_thermostat": OTHER, "hvac_zone_range_home_heat": 70,
                     "hvac_zone_range_home_cool": 75}}
    res, out, ZM, SIB, _ = _relink(zones)
    assert _ranges_of(out[ZM]) == {"hvac_zone_range_home_heat": 70, "hvac_zone_range_home_cool": 75}
    assert _ranges_of(out[SIB]) == {**_HOME, **_SLEEP}           # old thermostat unchanged
    assert _ranges_of(out["Far"]) == {"hvac_zone_range_home_heat": 70, "hvac_zone_range_home_cool": 75}


def test_relink_to_thermostat_without_values_clears_and_old_untouched():
    _h, SIB, THERMO, ZM, _r, _f = _forms()
    zones = {ZM: {"zone_thermostat": THERMO, **_HOME},
             SIB: {"zone_thermostat": THERMO, **_HOME},
             "Far": {"zone_thermostat": OTHER}}
    res, out, ZM, SIB, _ = _relink(zones)
    assert _ranges_of(out[ZM]) == {}
    assert _ranges_of(out[SIB]) == _HOME
    assert _ranges_of(out["Far"]) == {}


def test_relink_sibling_lacking_a_preset_clears_that_preset():
    _h, SIB, THERMO, ZM, _r, _f = _forms()
    zones = {ZM: {"zone_thermostat": THERMO, **_HOME, **_SLEEP},
             SIB: {"zone_thermostat": THERMO, **_HOME, **_SLEEP},
             "Far": {"zone_thermostat": OTHER, **_HOME}}
    res, out, ZM, SIB, _ = _relink(zones)
    assert _ranges_of(out[ZM]) == _HOME
    assert _ranges_of(out[SIB]) == {**_HOME, **_SLEEP}


def test_relink_typed_values_win_and_mirror_to_new_siblings_only():
    _h, SIB, THERMO, ZM, _r, _f = _forms()
    zones = {ZM: {"zone_thermostat": THERMO, **_HOME},
             SIB: {"zone_thermostat": THERMO, **_HOME},
             "Far": {"zone_thermostat": OTHER, "hvac_zone_range_home_heat": 70,
                     "hvac_zone_range_home_cool": 75}}
    typed = {"hvac_zone_range_home_heat": 72, "hvac_zone_range_home_cool": 78}
    res, out, ZM, SIB, _ = _relink(zones, typed=typed)
    assert _ranges_of(out[ZM]) == typed
    assert _ranges_of(out["Far"]) == typed
    assert _ranges_of(out[SIB]) == _HOME


def test_relink_typed_values_are_validated():
    _h, SIB, THERMO, ZM, _r, _f = _forms()
    zones = {ZM: {"zone_thermostat": THERMO}, "Far": {"zone_thermostat": OTHER}}
    res, out, ZM, SIB, _ = _relink(
        zones, typed={"hvac_zone_range_sleep_heat": 72, "hvac_zone_range_sleep_cool": 74})
    assert res["type"] == "form"
    assert res["errors"] == {"base": "zone_range_gap_too_small"}
    assert res["description_placeholders"]["preset"] == "Sleep"
    assert out[ZM].get("zone_thermostat") == THERMO              # nothing saved


def test_relink_section_not_sent_follows_new_thermostat():
    _h, SIB, THERMO, ZM, _r, _f = _forms()
    zones = {ZM: {"zone_thermostat": THERMO, **_HOME},
             "Far": {"zone_thermostat": OTHER, **_SLEEP}}
    res, out, ZM, SIB, _ = _relink(zones, keep_section=False)
    assert _ranges_of(out[ZM]) == _SLEEP


def test_unlink_mirror_never_writes_ranges_to_old_siblings():
    """A-H1 at the helper: an unlink mirror to the OLD thermostat's zones
    carries the thermostat key etc., never a range key."""
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO},
                               SIB: {"zone_thermostat": THERMO}})
    import custom_components.universal_room_automation.config_flow as cf
    flow._auto_mirror_to_siblings(
        entry, ZM, {"zone_thermostat": OTHER, **_HOME}, cf.MIRROR_KEYS_ZONE_HVAC,
        old_thermostat=THERMO,
    )
    assert _ranges_of(entry.options["zones"][SIB]) == {}


# ==========================================================================
# Fix-up: form details (G, A-L1, A-L2, C-G11..G15, nan/inf)
# ==========================================================================


def test_form_shows_house_values_and_names_the_preset(mods, monkeypatch):
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO}})
    coord, _hass = _rig(mods, monkeypatch)
    coord._preset_manager._current_season = "summer"
    flow.hass.data = {mods["const"].DOMAIN: {"coordinator_manager": (
        types.SimpleNamespace(coordinators={"hvac": coord}))}}
    res = _render(flow, "zone_hvac")
    ph = res["description_placeholders"]
    assert ph["house_home"] == "70 heat / 77 cool"
    assert ph["house_away"] == "60 heat / 82 cool"
    sub = h.frontend_submit(res["data_schema"])
    sub["zone_comfort_ranges"] = {"hvac_zone_range_away_heat": 67}
    res = h.run(flow.async_step_zone_hvac(sub))
    assert res["errors"] == {"base": "zone_range_pair_incomplete"}
    assert res["description_placeholders"]["preset"] == "Away"


def test_form_house_values_not_available_without_hvac():
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO}})
    flow.hass.data = {}
    ph = _render(flow, "zone_hvac")["description_placeholders"]
    assert ph["house_sleep"] == "not available"


def test_first_error_wins_in_preset_order():
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO}})
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"])
    sub["zone_comfort_ranges"] = {
        "hvac_zone_range_home_heat": 71, "hvac_zone_range_home_cool": 72,     # gap
        "hvac_zone_range_sleep_heat": 69,                                     # incomplete
    }
    res = h.run(flow.async_step_zone_hvac(sub))
    assert res["errors"] == {"base": "zone_range_gap_too_small"}
    assert res["description_placeholders"]["preset"] == "Home"


def test_range_error_keeps_other_submitted_fields():
    """A-L2: the re-rendered form carries the submitted thermostat, the
    advanced fields and the range values, not the stored ones."""
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO,
                                    "hvac_thermostat_min_delta_f": 5}})
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"])
    sub["advanced"]["hvac_thermostat_min_delta_f"] = 8
    sub["zone_comfort_ranges"] = {"hvac_zone_range_home_heat": 71,
                                  "hvac_zone_range_home_cool": 77}
    res = h.run(flow.async_step_zone_hvac(sub))
    assert res["errors"] == {"base": "zone_range_gap_too_small"}
    again = h.frontend_submit(res["data_schema"])
    assert again["advanced"]["hvac_thermostat_min_delta_f"] == 8
    assert again["zone_comfort_ranges"] == {"hvac_zone_range_home_heat": 71,
                                            "hvac_zone_range_home_cool": 77}


@pytest.mark.parametrize("gap,heat,cool,err", [
    (3, 72, 75, None),                        # WIGTON-NARROW-RANGES-1: 3 F accepted
    (3, 72, 74, "zone_range_gap_too_small"),  # below the 3 F gap
    (5, 72, 75, "zone_range_gap_too_small"),  # the default 5 F gap still rejects
    (2, 72, 75, None),                        # stored 2 clamps to 3 (A-L1), not raw
    (2, 72, 74, "zone_range_gap_too_small"),
])
def test_form_gap_reads_through_min_delta_from(gap, heat, cool, err):
    """A-L1 + WIGTON-NARROW-RANGES-1: the form validates a per-zone pair
    against the STORED gap read through `_min_delta_from` (floor 3)."""
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO,
                                    "hvac_thermostat_min_delta_f": gap}})
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"], omit_sections=True)
    sub["zone_comfort_ranges"] = {"hvac_zone_range_home_heat": heat,
                                  "hvac_zone_range_home_cool": cool}
    res = h.run(flow.async_step_zone_hvac(sub))
    if err is None:
        assert res["type"] != "form", res.get("errors")  # saved, back to the menu
        assert _ranges_of(entry.options["zones"][ZM]) == {
            "hvac_zone_range_home_heat": heat, "hvac_zone_range_home_cool": cool}
    else:
        assert res["errors"] == {"base": err}


def test_blank_keys_are_not_saved():
    """C-G11: a blank pair leaves no key (not even an empty string)."""
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO}})
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"])
    sub["zone_comfort_ranges"] = {"hvac_zone_range_home_heat": "",
                                  "hvac_zone_range_home_cool": None}
    h.run(flow.async_step_zone_hvac(sub))
    assert _ranges_of(entry.options["zones"][ZM]) == {}


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_form_nan_inf_is_an_error_not_a_raise(bad):
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO}})
    sub = h.frontend_submit(_render(flow, "zone_hvac")["data_schema"])
    sub["zone_comfort_ranges"] = {"hvac_zone_range_home_heat": bad,
                                  "hvac_zone_range_home_cool": 76}
    res = h.run(flow.async_step_zone_hvac(sub))
    assert res["type"] == "form" and res["errors"]["base"] == "zone_range_pair_incomplete"


def test_clear_only_save_reports_siblings_mirrored(monkeypatch):
    """C-G15: a save whose only change is clearing a pair still counts the
    siblings it cleared as mirrored."""
    h, SIB, THERMO, ZM, _render, _zm_flow = _forms()
    flow, entry, _ = _zm_flow({ZM: {"zone_thermostat": THERMO, **_HOME},
                               SIB: {"zone_thermostat": THERMO, **_HOME}})
    got = flow._auto_mirror_to_siblings(
        entry, ZM, {}, frozenset(_HOME) | {"zone_thermostat"},
        clear_keys=frozenset(_HOME),
    )
    assert got == [SIB]
    assert _ranges_of(entry.options["zones"][SIB]) == {}


def test_legacy_zone_entry_save_clears_key():
    """Legacy ENTRY_TYPE_ZONE save path: a cleared pair is not in the saved
    options; the other pair is kept."""
    import _forms_harness as h
    from custom_components.universal_room_automation.const import (
        CONF_ENTRY_TYPE, ENTRY_TYPE_ZONE,
    )
    flow = h.options_flow("zm")
    flow._config_entry = h.StubEntry(
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_ZONE},
        options={"zone_thermostat": "climate.legacy", **_HOME, **_SLEEP},
        entry_id="legacy1",
    )
    flow._selected_zone_name = None
    flow._selected_zone_entry_id = None
    res = h.run(flow.async_step_zone_hvac(None))
    sub = h.frontend_submit(res["data_schema"])
    for k in _HOME:
        sub["zone_comfort_ranges"].pop(k, None)
    res = h.run(flow.async_step_zone_hvac(sub))
    assert res["type"] == "create_entry"
    assert _ranges_of(res["data"]) == _SLEEP


def test_comfort_ranges_conflict_flag(mods, monkeypatch):
    """C-G14: a conflicting preset shows the house value with conflict=True."""
    coord, hass = _rig(mods, monkeypatch)
    _zone(coord).preset_range_conflicts = ["home"]
    cr = coord.zone_comfort_ranges(ZONE)
    assert cr["home"] == {"heat": 70, "cool": 77, "source": "house", "conflict": True}
    assert "conflict" not in cr["sleep"]


# ==========================================================================
# Fix-up: discovery greens (C-G3..G10)
# ==========================================================================


def test_same_pair_one_leg_difference_is_conflict(mods):
    zp = mods["hvac_zones"]
    assert zp._same_pair((71, 76), (71.0, 76.0)) is True
    assert zp._same_pair((71, 76), (71, 77)) is False
    assert zp._same_pair((71, 76), (70, 76)) is False


@pytest.mark.parametrize("order", ["strict_first", "strict_last"])
@pytest.mark.asyncio
async def test_sibling_min_gap_max_both_orders(mods, order):
    a = _cfg(home=(71, 77))
    b = {**_cfg(home=(71, 77)), "hvac_thermostat_min_delta_f": 7}
    zones = {"A": b, "B": a} if order == "strict_first" else {"A": a, "B": b}
    (z,) = await _discover(mods, zones)
    assert z.preset_ranges == {}


@pytest.mark.asyncio
async def test_zm_and_legacy_claim_same_thermostat_zm_wins(mods):
    from runtime_harness import (
        StubConfigEntry, StubHass, make_coordinator_manager_entry, make_zone_manager_entry,
    )
    from custom_components.universal_room_automation.const import ENTRY_TYPE_ZONE
    zm = make_zone_manager_entry(zones={"M": _cfg(home=(71, 76))})
    legacy = StubConfigEntry(entry_id="lg", entry_type=ENTRY_TYPE_ZONE,
                             options=_cfg(home=(70, 75)))
    hass = StubHass(config_entries=[make_coordinator_manager_entry(), zm, legacy])
    mgr = mods["hvac_zones"].ZoneManager(hass)
    await mgr.async_discover_zones()
    (z,) = mgr.zones.values()
    assert z.preset_ranges == {"home": (76.0, 71.0)}
    assert z.preset_range_conflicts == []


@pytest.mark.asyncio
async def test_legacy_zone_entry_discovery(mods):
    from runtime_harness import StubConfigEntry, StubHass, make_coordinator_manager_entry
    from custom_components.universal_room_automation.const import ENTRY_TYPE_ZONE
    legacy = StubConfigEntry(entry_id="lg", entry_type=ENTRY_TYPE_ZONE,
                             options=_cfg(home=(71, 76)))
    hass = StubHass(config_entries=[make_coordinator_manager_entry(), legacy])
    mgr = mods["hvac_zones"].ZoneManager(hass)
    await mgr.async_discover_zones()
    (z,) = mgr.zones.values()
    assert z.preset_ranges == {"home": (76.0, 71.0)}


@pytest.mark.parametrize("pair", [(81, 90), (60, 64), (float("nan"), 76), (71, float("inf"))])
@pytest.mark.asyncio
async def test_read_time_bounds_and_non_finite(mods, pair):
    (z,) = await _discover(mods, {"M": _cfg(home=pair)})
    assert z.preset_ranges == {}


# ==========================================================================
# Fix-up: B-M orphaned Repairs across a CM reload
# ==========================================================================


def test_repairs_orphaned_across_reload_are_deleted(mods, monkeypatch):
    from homeassistant.helpers import issue_registry as ir
    coord, hass = _rig(mods, monkeypatch)
    _zone(coord).preset_range_conflicts = ["home"]
    created, deleted = E._capture_issues(monkeypatch)
    coord._check_zone_comfort_repairs()
    iid = f"zone_comfort_range_conflict_{ENT}_home"
    assert [a[2] for a, k in created] == [iid]
    DOMAIN = mods["const"].DOMAIN
    reg = types.SimpleNamespace(issues={
        (DOMAIN, iid): object(),
        (DOMAIN, "zone_comfort_range_carrier_outside_rollout_climate.gone"): object(),
        (DOMAIN, "thermostat_not_holding_x"): object(),
        ("other", f"zone_comfort_range_conflict_{ENT}_home"): object(),
    })
    monkeypatch.setattr(ir, "async_get", lambda h: reg)
    coord2, hass2 = _rig(mods, monkeypatch)               # a CM reload: new instance
    coord2.hass = hass
    coord2._check_zone_comfort_repairs()
    assert sorted(a[2] for a in deleted) == sorted([
        iid, "zone_comfort_range_carrier_outside_rollout_climate.gone"])


def test_reload_keeps_still_wanted_repair(mods, monkeypatch):
    from homeassistant.helpers import issue_registry as ir
    coord, hass = _rig(mods, monkeypatch)
    _zone(coord).preset_range_conflicts = ["home"]
    iid = f"zone_comfort_range_conflict_{ENT}_home"
    created, deleted = E._capture_issues(monkeypatch)
    monkeypatch.setattr(ir, "async_get", lambda h: types.SimpleNamespace(
        issues={(mods["const"].DOMAIN, iid): object()}))
    coord._check_zone_comfort_repairs()
    assert deleted == []


# ==========================================================================
# Fix-up: D-MED-2 DPM Sleep anchored on the zone's own Sleep pair
# ==========================================================================


def _dpm_sleep(mods, coord, hass, adj=0.0):
    from custom_components.universal_room_automation.domain_coordinators.dynamic_preset import (
        DynamicPresetOverrideSource,
    )
    from custom_components.universal_room_automation.domain_coordinators.energy_const import (
        CONF_ZONE_DYNAMIC_PRESET_OFFSET, CONF_ZONE_DYNAMIC_PRESET_SLEEP_ENABLED,
    )
    hass.data[mods["const"].DOMAIN]["coordinator_manager"] = types.SimpleNamespace(
        coordinators={"hvac": coord})
    src = DynamicPresetOverrideSource(hass=hass, get_options=lambda: {})
    ovs, _r = src._build_overrides_with_reason(
        zone_id=ZONE, zone_data={CONF_ZONE_DYNAMIC_PRESET_OFFSET: 0.0,
                                 CONF_ZONE_DYNAMIC_PRESET_SLEEP_ENABLED: True},
        bucket="hot", house_state="home_night", cool_high_adjustment_f=adj,
        resolved_pm=coord._preset_manager,
    )
    return {o.preset: o for o in ovs}


def test_dpm_sleep_anchors_on_own_sleep_pair(mods, monkeypatch):
    """April repro: per-zone Sleep 66/73. DPM Sleep stays 73-based (no
    Home-derived 74 floor); adjustment layered on top."""
    coord, hass = _rig(mods, monkeypatch)
    _set_pair(coord, preset="sleep", pair=(73.0, 66.0))
    assert _dpm_sleep(mods, coord, hass)["sleep"].cool_high == 73.0
    assert _dpm_sleep(mods, coord, hass, adj=-1.0)["sleep"].cool_high == 72.0


def test_dpm_sleep_unset_is_byte_identical(mods, monkeypatch):
    """No own Sleep pair: wired == the PM-only path (the old rule
    max(74, home_high - 1)); with an own Home pair 76 -> max(74, 75) = 75;
    an own Sleep pair in sibling conflict is ignored."""
    coord, hass = _rig(mods, monkeypatch)
    wired = _dpm_sleep(mods, coord, hass)["sleep"].cool_high
    unwired = _dpm_sleep(mods, types.SimpleNamespace(
        _preset_manager=coord._preset_manager), hass)["sleep"].cool_high
    assert wired == unwired
    _set_pair(coord, pair=(76.0, 71.0))
    assert _dpm_sleep(mods, coord, hass)["sleep"].cool_high == 75.0
    _set_pair(coord, preset="sleep", pair=(73.0, 66.0))
    _zone(coord).preset_range_conflicts = ["sleep"]
    assert _dpm_sleep(mods, coord, hass)["sleep"].cool_high == 75.0
