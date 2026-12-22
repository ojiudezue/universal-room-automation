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
    ("select", "home", "range"),     # rung 2: the device cannot carry the zone pair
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
    """Rung 2 end to end: `select` style + per-zone Home -> S1 writes the
    range 71/76 and no select."""
    coord, hass = _rig(mods, monkeypatch, style="select")
    _set_pair(coord)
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


@pytest.mark.parametrize("rollout,want_raised", [([], True), (["zone_2"], False)])
def test_carrier_outside_rollout_repair(mods, monkeypatch, rollout, want_raised):
    """O4: a Carrier zone with per-zone values outside the S10 rollout ->
    Repair; inside the rollout -> none. The ecobee zone (range-holding) with
    per-zone values never raises it."""
    coord, hass = _rig(mods, monkeypatch)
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
