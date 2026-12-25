"""WIGTON-ECOBEE-ZONE-PRESET-MATCH-1 — select Home/Sleep/Away when the
thermostat carries the zone's numbers, else hold the zone pair and flag it.
Plan: docs/planning/PLANNING_ecobee_zone_preset_match.md §3, §6, D1.

Falsifiable invariant (plan §6 INV-PM): for a thermostat whose adapter cannot
write a preset's own numbers, under hold style `select` with a per-zone pair
for P, by the end of the full tick after the select's settle the unit's legs
equal the zone pair whatever its comfort is; and when its comfort already
equals the zone pair the hold stays a select (no set_temperature).

Rig: the shared W1-B harness (real HVACCoordinator / OverrideArrester /
PresetManager / adapters on the smoke StubHass) through the Build 1 helpers
in `test_ecobee_hold_style.py`: zone_1 = ecobee over HomeKit with a Current
Mode select; zones 2/3 = Carrier. Summer, house `home_day`.

Oracles are hand-written literals from the Wigton numbers (plan §2 F4/F6):
zone Master Suite Home = heat 70 / cool 73 -> stored (cool 73, heat 70);
the unit's own Home comfort is played as 70/75 (mismatch) or 70/73 (match).
The thermostat gap is 3 (Wigton, plan F4) unless a test says otherwise, so
the range URA writes for the pair is 70/73.
"""
from __future__ import annotations

import ast
import os
import pathlib
import sys
import time

import pytest

pytest.importorskip("homeassistant.helpers.storage")

_HERE = os.path.dirname(__file__)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import _w1b_harness as H  # noqa: E402
import test_ecobee_hold_style as E  # noqa: E402

ZONE, ENT, SEL, CAR, CAR_ZONE = E.ZONE, E.ENT, E.SEL, E.CAR, E.CAR_ZONE
T0 = E.T0
PAIR = (73.0, 70.0)            # zone Home (cool, heat)
SLEEP_PAIR = (73.0, 69.0)      # zone Sleep (cool, heat)
DEV_MATCH = (70.0, 73.0)       # unit legs (low, high) == the pair
DEV_WRONG = (70.0, 75.0)       # unit's own Home comfort at Wigton (F6)
RANGE_70_73 = {"entity_id": ENT, "target_temp_low": 70.0, "target_temp_high": 73.0}
REPAIR = "thermostat_comfort_mismatch"
DC = pathlib.Path(__file__).resolve().parents[2] / (
    "custom_components/universal_room_automation/domain_coordinators"
)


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


def _rig(mods, mp, *, style="select", gap=3.0, pair=PAIR, low=71.0, high=75.0):
    c = E._clock(mp, mods)
    mp.setattr(mods["hvac"], "_comfort_wall_now", c)
    coord, hass = E._rig(mods, mp, style=style, low=low, high=high)
    z = coord.zone_manager.zones[ZONE]
    z.thermostat_min_delta_f = gap
    if pair is not None:
        z.preset_ranges = {**(getattr(z, "preset_ranges", None) or {}), "home": pair}
    return coord, hass, c


def _eco(mods, hass):
    return E._eco(mods, hass)


def _verdict(coord, preset="home", ent=ENT):
    v = coord._comfort_verdicts.get((ent, preset))
    return None if v is None else v["verdict"]


def _repairs(created, preset="home"):
    return [(a, k) for a, k in created
            if k.get("translation_key") == REPAIR and a[2] == f"{REPAIR}_{ENT}_{preset}"]


def _nms(hass, mods):
    return [n for n in hass.data[mods["const"].DOMAIN]["notification_manager"].notes
            if n.get("hazard_type") == REPAIR]


async def _select_then_settle(coord, hass, c, dev):
    """Tick 0 selects Home; the unit moves to its comfort `dev`; the first
    full tick after the 180 s window settles and checks it."""
    await E._tick(coord, hass)
    assert E._selects(hass) == [{"entity_id": SEL, "option": "home"}]
    assert E._temps(hass) == []
    E._set_eco(hass, low=dev[0], high=dev[1])
    c.t += 200
    await E._tick(coord, hass)


# ==========================================================================
# INV-PM: match -> select stays; mismatch -> range on the same tick
# ==========================================================================


@pytest.mark.asyncio
async def test_match_selects_and_stays_select(mods, monkeypatch):
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_MATCH)
    assert _verdict(coord) == "match"
    for _ in range(2):
        c.t += 300
        await E._tick(coord, hass)
    assert E._selects(hass) == [{"entity_id": SEL, "option": "home"}]
    assert E._temps(hass) == []
    assert _verdict(coord) == "match"


@pytest.mark.asyncio
async def test_mismatch_falls_back_to_range_same_tick(mods, monkeypatch):
    created, _deleted = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    assert _verdict(coord) == "mismatch"
    assert E._temps(hass) == [RANGE_70_73]          # the same tick as the settle
    assert len(E._selects(hass)) == 1
    (a, k), = _repairs(created)
    assert k["translation_placeholders"] == {
        "thermostat": ENT, "preset": "home",
        "unit_heat": "70", "unit_cool": "75", "zone_heat": "70", "zone_cool": "73",
    }


@pytest.mark.asyncio
async def test_mismatch_repair_and_one_nm_per_day(mods, monkeypatch):
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    assert len(_nms(hass, mods)) == 1
    n = _nms(hass, mods)[0]
    assert getattr(n["severity"], "name", n["severity"]) == "HIGH"
    assert "heat 70, cool 75" in n["message"] and "heat 70, cool 73" in n["message"]
    # A second mismatching check on the SAME thermostat the same day: no NM.
    E._set_eco(hass, low=70.0, high=73.0)              # unit took the range
    coord._comfort_verdicts.clear()                    # expiry (as the recheck)
    c.t += 300
    await E._tick(coord, hass)                         # R1 re-selects
    assert len(E._selects(hass)) == 2
    E._set_eco(hass, low=DEV_WRONG[0], high=DEV_WRONG[1])
    c.t += 200
    await E._tick(coord, hass)
    assert _verdict(coord) == "mismatch"
    assert len(_nms(hass, mods)) == 1
    # Another thermostat the same day sends its own.
    zone = coord.zone_manager.zones[ZONE]
    coord._notify_comfort_mismatch(zone, "zone_x", "climate.other_ecobee", "home", {
        "device_heat": 70.0, "device_cool": 75.0, "zone_heat": 70.0, "zone_cool": 73.0})
    await H.drain(hass)
    assert len(_nms(hass, mods)) == 2


@pytest.mark.asyncio
async def test_comfort_nm_independent_of_hold_mismatch_nm(mods, monkeypatch):
    """A D3 `thermostat_not_holding` NM already sent today does not suppress
    the comfort NM (separate per-day dicts)."""
    from homeassistant.util import dt as dt_util
    coord, hass, c = _rig(mods, monkeypatch)
    coord._hold_mismatch_nm_day[ENT] = dt_util.now().date()
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    assert len(_nms(hass, mods)) == 1
    assert coord._comfort_mismatch_nm_day[ENT] == dt_util.now().date()


# ==========================================================================
# HIGH-1: the producer runs outside the S1 per-zone loop
# ==========================================================================


@pytest.mark.parametrize("hold", ["egress_pause", "row1_transient_hold", "pending_arm_hold"])
@pytest.mark.asyncio
async def test_verdict_computed_on_d7_and_row1_hold_ticks(mods, monkeypatch, hold):
    """The zone takes an S1 `continue` every tick (egress pause, row-1
    transient hold, D5 pending-arm hold): S1 writes nothing, yet the verdict
    and its Repair are produced, and a borrow-return pin in that window
    writes the zone range, not a select."""
    created, _d = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    S = E._S(mods)
    eco = _eco(mods, hass)
    # The select a borrow return / arrester pinned before the hold window.
    await eco.pin_preset(hass, ENT, "home", site="S4_arrester_revert", zone_id=ZONE,
                         reason="r", blocking=True)
    assert len(E._selects(hass)) == 1
    E._set_eco(hass, low=DEV_WRONG[0], high=DEV_WRONG[1])
    if hold == "egress_pause":
        monkeypatch.setattr(coord._egress_manager, "is_paused", lambda z: z == ZONE)
    else:
        coord._zone_intelligence_enabled = True
        if hold == "row1_transient_hold":
            monkeypatch.setattr(coord.zone_manager, "is_zone_transient_blocked",
                                lambda z: z == ZONE, raising=False)
        else:
            coord.zone_manager.zones[ZONE].hvac_pending_arm_rooms = {"Master Bedroom"}
    c.t += 200
    hass.services.calls.clear()
    await E._tick(coord, hass)
    assert E._temps(hass) == [] and E._selects(hass) == []    # S1 continued
    assert _verdict(coord) == "mismatch"
    assert len(_repairs(created)) == 1
    res = await eco.pin_preset(hass, ENT, "home", site="S7_nudge_restore", zone_id=ZONE,
                               reason="r", blocking=True)
    assert res.status is S.WriteStatus.APPLIED
    assert E._selects(hass) == []
    assert E._temps(hass) == [RANGE_70_73]


# ==========================================================================
# MEDIUM-3: one check per settle
# ==========================================================================


@pytest.mark.asyncio
async def test_new_settle_after_reselect_rechecks(mods, monkeypatch):
    """Matched select; the unit's Home is edited in the app to 70/75; the
    arrester's S4 re-select starts a fresh settle, which is checked on its
    first full tick: mismatch -> range + Repair then, not at the recheck."""
    created, _d = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_MATCH)
    assert _verdict(coord) == "match"
    await _eco(mods, hass).pin_preset(hass, ENT, "home", site="S4_arrester_revert",
                                      zone_id=ZONE, reason="r", blocking=True)
    assert len(E._selects(hass)) == 2
    E._set_eco(hass, low=DEV_WRONG[0], high=DEV_WRONG[1])
    c.t += 200
    await E._tick(coord, hass)
    assert _verdict(coord) == "mismatch"
    assert E._temps(hass) == [RANGE_70_73]
    assert len(_repairs(created)) == 1


# ==========================================================================
# Expiry: recheck period, pair change, unverifiable
# ==========================================================================


@pytest.mark.parametrize("now_right", [False, True])
@pytest.mark.asyncio
async def test_recheck_after_period_reselects_once(mods, monkeypatch, now_right):
    created, deleted = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    E._set_eco(hass, low=70.0, high=73.0)              # the unit took the range
    c.t += 300
    await E._tick(coord, hass)
    assert len(E._selects(hass)) == 1 and len(E._temps(hass)) == 1
    c.t += 86400 - 1000                                # still inside the period
    await E._tick(coord, hass)
    assert len(E._selects(hass)) == 1 and _verdict(coord) == "mismatch"
    c.t += 2000                                        # past 86400 s
    await E._tick(coord, hass)
    assert len(E._selects(hass)) == 2                  # one re-select
    dev = DEV_MATCH if now_right else DEV_WRONG
    E._set_eco(hass, low=dev[0], high=dev[1])
    c.t += 200
    await E._tick(coord, hass)
    if not now_right:
        E._set_eco(hass, low=70.0, high=73.0)          # the unit took the range
    c.t += 300
    await E._tick(coord, hass)
    assert len(E._selects(hass)) == 2
    if now_right:
        assert _verdict(coord) == "match"
        assert len(E._temps(hass)) == 1
        assert (mods["const"].DOMAIN, f"{REPAIR}_{ENT}_home") in [
            (a[1], a[2]) for a in deleted]
    else:
        assert _verdict(coord) == "mismatch"
        assert E._temps(hass)[-1] == RANGE_70_73 and len(E._temps(hass)) == 2


@pytest.mark.asyncio
async def test_pair_change_expires_verdict(mods, monkeypatch):
    """(a) mismatch -> range; the zone's pair changes to the unit's own
    70/75: the verdict expires and the next tick selects again (then it
    matches). (b) a matched select whose pair changes is checked against the
    new pair in the same pass."""
    coord, hass, c = _rig(mods, monkeypatch, gap=3.0)
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    E._set_eco(hass, low=70.0, high=73.0)
    c.t += 300
    await E._tick(coord, hass)
    assert len(E._selects(hass)) == 1
    coord.zone_manager.zones[ZONE].preset_ranges = {"home": (75.0, 70.0)}
    c.t += 300
    await E._tick(coord, hass)
    assert len(E._selects(hass)) == 2
    E._set_eco(hass, low=DEV_WRONG[0], high=DEV_WRONG[1])
    c.t += 200
    await E._tick(coord, hass)
    assert _verdict(coord) == "match"
    n_temps = len(E._temps(hass))
    # (b) now change the pair under the matched select.
    coord.zone_manager.zones[ZONE].preset_ranges = {"home": PAIR}
    c.t += 300
    await E._tick(coord, hass)
    assert _verdict(coord) == "mismatch"
    assert E._temps(hass)[n_temps:] == [RANGE_70_73]


@pytest.mark.asyncio
async def test_unverifiable_clears_on_first_heat_cool_tick(mods, monkeypatch):
    """Select issued while the unit is in `heat` (no legs, no settle). Past
    the 900 s deadline: `unverifiable`, no Repair, the range is deferred
    (mode). The unit reaches heat_cool: the zone range lands that tick; on
    the next full tick (heat_cool, the select no longer the hold) the verdict
    expires and S1 re-selects once."""
    created, _d = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    E._set_eco(hass, mode="heat")
    coord.zone_manager.zones[ZONE].hvac_mode = "heat"
    await E._tick(coord, hass)
    assert E._selects(hass) == [{"entity_id": SEL, "option": "home"}]
    c.t += 899
    await E._tick(coord, hass)
    assert _verdict(coord) is None                      # 1 s inside the deadline
    c.t += 2
    await E._tick(coord, hass)
    assert _verdict(coord) == "unverifiable"
    assert _repairs(created) == [] and _nms(hass, mods) == []
    assert E._temps(hass) == []                         # deferred: not heat_cool
    E._set_eco(hass, low=72.0, high=77.0)               # heat_cool, B1-filled legs
    coord.zone_manager.zones[ZONE].hvac_mode = "heat_cool"
    c.t += 300
    await E._tick(coord, hass)
    assert E._temps(hass) == [RANGE_70_73]
    E._set_eco(hass, low=70.0, high=73.0)
    c.t += 300
    await E._tick(coord, hass)
    assert _verdict(coord) is None
    assert len(E._selects(hass)) == 2


# ==========================================================================
# MEDIUM-1: restart
# ==========================================================================


@pytest.mark.parametrize("settled,age", [
    ((70.0, 73.0), 5000.0),     # persisted matching settle
    ((70.0, 75.0), 5000.0),     # persisted mismatching settle
    (None, 5000.0),             # persisted unsettled select past the deadline
])
@pytest.mark.asyncio
async def test_restart_ignores_rehydrated_settle(mods, monkeypatch, settled, age):
    coord, hass, c = _rig(mods, monkeypatch, low=70.0, high=73.0)
    S = E._S(mods)
    h = S.Held("home", S.HELD_SELECT, None, None, T0 - age, settled)
    coord._rehydrate_w1c_adapter({"__w1c_adapter": {
        ENT: {"_schema_version": 2, "held": h.to_dict(), "ranges": []}}})
    eco = _eco(mods, hass)
    assert eco._held[ENT].from_storage is True
    assert eco.device_comfort(hass, ENT, "home") is None
    coord._note_comfort_matches()
    assert _verdict(coord) is None                      # unchecked
    await E._tick(coord, hass)
    assert E._selects(hass) == [{"entity_id": SEL, "option": "home"}]   # R2
    assert eco._held[ENT].from_storage is False


# ==========================================================================
# MEDIUM-4: S10's step-(3) downgrade respects the §9e gates
# ==========================================================================


@pytest.mark.parametrize("gate_c", [True, False])
@pytest.mark.asyncio
async def test_s10_downgrade_respects_gate_c(mods, monkeypatch, gate_c):
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    E._set_eco(hass, low=70.0, high=73.0)
    assert _eco(mods, hass)._held[ENT].mode == "range"
    coord._comfort_verdicts.clear()                    # the verdict expired
    coord._guest_mode_actuation_enabled = True
    arr = coord._override_arrester
    if gate_c:
        arr._grace_timers[ZONE] = lambda: None          # arrester grace window
    hass.services.calls.clear()
    coord._zones_written_this_cycle.discard(ZONE)      # a later S10 pass
    zone = coord.zone_manager.zones[ZONE]
    await coord._s10_write_one(ZONE, zone, "home", (70.0, 73.0),
                               "preset_range_dpm", "S10_preset_range", "apply")
    await H.drain(hass)
    arr._grace_timers.pop(ZONE, None)
    if gate_c:
        assert E._selects(hass) == []
        assert _eco(mods, hass)._held[ENT].mode == "range"
    else:
        assert E._selects(hass) == [{"entity_id": SEL, "option": "home"}]


# ==========================================================================
# Rung order, pin sites, gates
# ==========================================================================


def _seed(coord, verdict, preset="home", pair=PAIR):
    coord._comfort_verdicts[(ENT, preset)] = {
        "verdict": verdict, "checked_at": time.time() + 10**9, "issued_wall": 0.0,
        "zone": pair, "zone_cool": pair[0], "zone_heat": pair[1],
        "device_cool": pair[0], "device_heat": pair[1],
    }


def test_stored_composition_beats_match_under_select(mods, monkeypatch):
    coord, hass, c = _rig(mods, monkeypatch)
    S = E._S(mods)
    eco = _eco(mods, hass)
    _seed(coord, "match")
    assert eco._branch_for(hass, ENT, "home")[0] == S.HELD_SELECT
    eco._ranges[(ENT, "home", "summer")] = (69.0, 74.0)
    assert eco._branch_for(hass, ENT, "home")[0] == S.HELD_RANGE


@pytest.mark.parametrize("site", [
    "S4_arrester_revert", "S7_nudge_restore", "A10_auto_return",
    "S11_banking_release", "S13_preheat_return", "egress_resume", "S9_boot_ramp_audit",
])
@pytest.mark.parametrize("verdict", ["match", "mismatch"])
@pytest.mark.asyncio
async def test_pin_sites_follow_verdict(mods, monkeypatch, site, verdict):
    coord, hass, c = _rig(mods, monkeypatch, low=70.0, high=73.0)
    S = E._S(mods)
    _seed(coord, verdict)
    res = await _eco(mods, hass).pin_preset(hass, ENT, "home", site=site, zone_id=ZONE,
                                            reason="r", blocking=True)
    assert res.status is S.WriteStatus.APPLIED
    if verdict == "match":
        assert E._selects(hass) == [{"entity_id": SEL, "option": "home"}]
        assert E._temps(hass) == []
    else:
        assert E._selects(hass) == []
        assert E._temps(hass) == [RANGE_70_73]


@pytest.mark.asyncio
async def test_gate_blocks_recheck_reselect(mods, monkeypatch):
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    E._set_eco(hass, low=70.0, high=73.0)
    c.t += 300
    await E._tick(coord, hass)
    arr = coord._override_arrester
    monkeypatch.setattr(arr, "_corrective_writes_suppressed", lambda z: z == ZONE)  # gate a/b
    c.t += 86400 + 10
    await E._tick(coord, hass)
    assert _verdict(coord) is None                      # expired ...
    assert len(E._selects(hass)) == 1                   # ... but no re-select
    monkeypatch.setattr(arr, "_corrective_writes_suppressed", lambda z: False)
    c.t += 300
    await E._tick(coord, hass)
    assert len(E._selects(hass)) == 2


@pytest.mark.asyncio
async def test_wall_change_under_matched_select_is_override_not_mismatch(mods, monkeypatch):
    created, _d = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_MATCH)
    eco = _eco(mods, hass)
    E._set_eco(hass, low=72.0, high=75.0)
    st = hass.states.get(ENT)
    assert eco.preset_of(st, None, hass=hass, entity_id=ENT) == "manual"
    coord._override_arrester._handle_climate_change(E._eco_event((70.0, 73.0), (72.0, 75.0)))
    await H.drain(hass, rounds=6)
    rows = [r for r in hass.data[mods["const"].DOMAIN]["activity_logger"].actions("override_detected")
            if r.get("entity_id") == ENT]
    assert len(rows) == 1
    assert rows[0]["details"]["delta_f"] == 2.0         # vs the settled 70/73
    coord._note_comfort_matches()
    assert _verdict(coord) == "match"
    assert _repairs(created) == []


# ==========================================================================
# Capability, byte-identity
# ==========================================================================


@pytest.mark.asyncio
async def test_capability_not_brand_decides(mods, monkeypatch):
    """The SAME ecobee adapter class reporting it can write preset numbers ->
    no verdict, no display block, no Repair, even with a mismatching settle."""
    created, _d = E._capture_issues(monkeypatch)
    monkeypatch.setattr(E._S(mods).EcobeeHomeKitStrategy, "can_write_preset_numbers",
                        lambda self: True)
    coord, hass, c = _rig(mods, monkeypatch)
    await E._tick(coord, hass)
    E._set_eco(hass, low=DEV_WRONG[0], high=DEV_WRONG[1])
    c.t += 200
    await E._tick(coord, hass)
    assert coord._comfort_verdicts == {}
    assert "device" not in coord.zone_comfort_ranges(ZONE)["home"]
    assert coord.zone_comfort_checks_today(ZONE) is None
    assert _repairs(created) == [] and _nms(hass, mods) == []


@pytest.mark.asyncio
async def test_range_style_byte_identical(mods, monkeypatch):
    """Style `range` + own pair: the range is written, no select, no verdict,
    no display block (Build 2 behaviour)."""
    coord, hass, c = _rig(mods, monkeypatch, style="range")
    await E._tick(coord, hass)
    assert E._selects(hass) == []
    assert E._temps(hass) == [RANGE_70_73]
    E._set_eco(hass, low=70.0, high=73.0)
    c.t += 300
    await E._tick(coord, hass)
    assert coord._comfort_verdicts == {}
    assert coord.zone_comfort_ranges(ZONE)["home"] == {"heat": 70.0, "cool": 73.0, "source": "zone"}
    assert coord.zone_comfort_checks_today(ZONE) is None


@pytest.mark.asyncio
async def test_carrier_generic_no_verdict(mods, monkeypatch):
    coord, hass, c = _rig(mods, monkeypatch)
    S = E._S(mods)
    car = coord.zone_manager.zones[CAR_ZONE]
    car.preset_ranges = {"home": PAIR}
    assert S.strategy_for(hass, CAR).can_write_preset_numbers() is True
    assert S.GenericStrategy().can_write_preset_numbers() is False
    assert S.GenericStrategy().device_comfort(hass, CAR, "home") is None
    coord._note_comfort_matches()
    assert not any(k[0] == CAR for k in coord._comfort_verdicts)
    assert coord.zone_comfort_checks_today(CAR_ZONE) is None
    assert "device" not in coord.zone_comfort_ranges(CAR_ZONE)["home"]


@pytest.mark.asyncio
async def test_raw_pair_compared_not_wire_range(mods, monkeypatch):
    """Zone gap 3 but the thermostat min gap left at 5: URA's own range for
    the pair would be widened to 70/75, yet the unit comfort 70/73 MATCHES
    the raw pair 70/73 (the device's comfort is bounded by its own Min
    Delta, not URA's gap)."""
    coord, hass, c = _rig(mods, monkeypatch, gap=5.0)
    await _select_then_settle(coord, hass, c, DEV_MATCH)
    assert _verdict(coord) == "match"
    assert E._temps(hass) == []


@pytest.mark.asyncio
async def test_verdict_keyed_by_held_label_not_target(mods, monkeypatch):
    """A Sleep select (an arrester pin) settles while S1's target is Home:
    the check is (thermostat, sleep) against the zone's Sleep pair."""
    coord, hass, c = _rig(mods, monkeypatch)
    z = coord.zone_manager.zones[ZONE]
    z.preset_ranges = {"home": PAIR, "sleep": SLEEP_PAIR}
    await _eco(mods, hass).pin_preset(hass, ENT, "sleep", site="S4_arrester_revert",
                                      zone_id=ZONE, reason="r", blocking=True)
    E._set_eco(hass, low=69.0, high=73.0)
    c.t += 200
    coord.zone_manager.update_zone_climate_state(ZONE)
    coord._note_comfort_matches()
    assert _verdict(coord, "sleep") == "match"
    assert coord._comfort_verdicts[(ENT, "sleep")]["zone"] == SLEEP_PAIR
    assert _verdict(coord, "home") is None


@pytest.mark.asyncio
async def test_device_comfort_is_pure_read(mods, monkeypatch):
    coord, hass, c = _rig(mods, monkeypatch)
    eco = _eco(mods, hass)
    await eco.pin_preset(hass, ENT, "home", site="S4_arrester_revert", zone_id=ZONE,
                         reason="r", blocking=True)
    E._set_eco(hass, low=70.0, high=75.0)
    c.t += 200
    n_calls = len(hass.services.calls)
    dc = eco.device_comfort(hass, ENT, "home")
    assert (dc.cool, dc.heat, dc.settled, dc.issued_wall, dc.age_s) == (None, None, False, T0, 200.0)
    assert eco._held[ENT].settled is None                # did not settle it
    assert eco.device_comfort(hass, ENT, "sleep") is None
    eco.preset_of(hass.states.get(ENT), None, hass=hass, entity_id=ENT)   # the settle
    dc = eco.device_comfort(hass, ENT, "home")
    assert (dc.heat, dc.cool) == (70.0, 75.0)            # (heat, cool) -> named
    assert len(hass.services.calls) == n_calls


@pytest.mark.asyncio
async def test_comfort_checks_display(mods, monkeypatch):
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    dev = coord.zone_comfort_ranges(ZONE)["home"]["device"]
    assert (dev["heat"], dev["cool"], dev["verdict"]) == (70.0, 75.0, "mismatch")
    assert dev["checked_at"].startswith("2027-01-15T08:")   # T0 + 200 s, UTC
    assert coord.zone_comfort_checks_today(ZONE) == 1
    coord._comfort_verdicts.clear()                    # expired (recheck)
    await _eco(mods, hass).pin_preset(hass, ENT, "home", site="S4_arrester_revert",
                                      zone_id=ZONE, reason="r", blocking=True)
    E._set_eco(hass, low=DEV_WRONG[0], high=DEV_WRONG[1])
    c.t += 200
    await E._tick(coord, hass)
    assert coord.zone_comfort_checks_today(ZONE) == 2


# ==========================================================================
# Lints (supplemental to the behaviour tests above)
# ==========================================================================


def _calls_named(tree, name):
    out = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for n in ast.walk(fn):
            if isinstance(n, ast.Attribute) and n.attr == name and not isinstance(n.ctx, ast.Store):
                out.append(fn.name)
    return out


def test_lint_ctx_comfort_select_ok_single_reader():
    tree = ast.parse((DC / "hvac_strategy.py").read_text())
    readers = [
        fn.name for fn in ast.walk(tree)
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
        for n in ast.walk(fn)
        if isinstance(n, ast.Attribute) and n.attr == "comfort_select_ok"
        and isinstance(n.value, ast.Name) and n.value.id == "_CTX"
    ]
    assert set(readers) == {"_ctx_comfort_select_ok"}


def test_lint_device_comfort_single_caller():
    callers = []
    for p in DC.parent.rglob("*.py"):
        tree = ast.parse(p.read_text())
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for n in ast.walk(fn):
                if (
                    isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "device_comfort"
                ):
                    callers.append((p.name, fn.name))
    assert callers == [("hvac.py", "_note_comfort_matches")]


# ==========================================================================
# Display wiring + style change
# ==========================================================================


def _zone_status_attrs(coord, zone_id):
    import types
    from custom_components.universal_room_automation import sensor as sensor_mod
    from custom_components.universal_room_automation.const import DOMAIN
    fake = types.SimpleNamespace(
        hass=types.SimpleNamespace(data={DOMAIN: {
            "coordinator_manager": types.SimpleNamespace(coordinators={"hvac": coord})}}),
        _zone_id=zone_id,
    )
    return sensor_mod.HVACZoneStatusSensor.extra_state_attributes.fget(fake)


@pytest.mark.asyncio
async def test_zone_status_sensor_shows_device_block_and_checks(mods, monkeypatch):
    """E11 reaches the zone status sensor: `comfort_ranges.home.device` and
    `comfort_checks_today` on the ecobee zone; neither on a Carrier zone."""
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    attrs = _zone_status_attrs(coord, ZONE)
    assert attrs["comfort_ranges"]["home"]["device"]["verdict"] == "mismatch"
    assert attrs["comfort_checks_today"] == 1
    car = _zone_status_attrs(coord, CAR_ZONE)
    assert "comfort_checks_today" not in car


@pytest.mark.asyncio
async def test_style_change_to_range_drops_verdicts(mods, monkeypatch):
    """A mismatch Repair under `select`; the thermostat is switched to style
    `range`: the next full pass drops the verdict and deletes the Repair."""
    created, deleted = E._capture_issues(monkeypatch)
    style = {"v": "select"}
    coord, hass, c = _rig(mods, monkeypatch, style=None)
    monkeypatch.setattr(type(coord), "_w1c_hold_style", lambda self, e: style["v"])
    S = E._S(mods)
    monkeypatch.setattr(S._CTX, "hold_style", lambda e: style["v"])
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    assert _verdict(coord) == "mismatch" and len(_repairs(created)) == 1
    style["v"] = "range"
    c.t += 300
    await E._tick(coord, hass)
    assert coord._comfort_verdicts == {}
    assert (mods["const"].DOMAIN, f"{REPAIR}_{ENT}_home") in [(a[1], a[2]) for a in deleted]


def test_reload_adopts_orphan_comfort_repair(mods, monkeypatch):
    """A CM reload builds a coordinator with an empty RAM set: its first
    Repair evaluation deletes a registered comfort-mismatch issue it no
    longer wants (prefix adoption)."""
    import types
    from homeassistant.helpers import issue_registry as ir
    created, deleted = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    dom = mods["const"].DOMAIN
    orphan = f"{REPAIR}_{ENT}_home"
    monkeypatch.setattr(ir, "async_get", lambda _h: types.SimpleNamespace(
        issues={(dom, orphan): object()}))
    coord.__dict__.pop("_zone_range_repairs", None)
    coord._check_zone_comfort_repairs()
    assert (dom, orphan) in [(a[1], a[2]) for a in deleted]


def test_unwired_style_with_pair_keeps_range(mods, monkeypatch):
    """Rung 2 asks the comfort question only under style `select`: an
    unwired style context (None) with a zone pair still holds the range
    (Build 2), even when the comfort answer would allow a select."""
    coord, hass, c = _rig(mods, monkeypatch)
    S = E._S(mods)
    eco = _eco(mods, hass)
    monkeypatch.setattr(S._CTX, "hold_style", None)
    monkeypatch.setattr(S._CTX, "comfort_select_ok", lambda e, p: True)
    assert eco._branch_for(hass, ENT, "home")[0] == S.HELD_RANGE


# ==========================================================================
# Review fix-up (A/B v5.109.16)
# ==========================================================================


def _observe(coord, hass, c, low, high, *, mode="heat_cool", at=None):
    """The unit reports a new state at wall time `at` (default: now); the
    arrester's state listener reads it, as HA's state_changed would."""
    import types
    old = hass.states.get(ENT)
    E._set_eco(hass, mode=mode, low=low, high=high)
    new = hass.states.get(ENT)
    new.last_updated = float(c.t if at is None else at)
    coord._override_arrester._handle_climate_change(types.SimpleNamespace(
        data={"entity_id": ENT, "new_state": new, "old_state": old},
        context=types.SimpleNamespace(user_id=None, parent_id=None, id="ctx")))


@pytest.mark.asyncio
async def test_cm_reload_inside_settle_window_reselects_and_checks(mods, monkeypatch):
    """B-M1: a CM reload 60 s after the select (inside the echo window)
    rehydrates the hold `from_storage`; the next tick re-selects (R2) and
    that select is checked."""
    coord, hass, c = _rig(mods, monkeypatch)
    eco = _eco(mods, hass)
    await E._tick(coord, hass)
    assert len(E._selects(hass)) == 1
    c.t += 60
    blob = {"__w1c_adapter": {ENT: {"_schema_version": 2,
                                    "held": eco._held[ENT].to_dict(), "ranges": []}}}
    coord._rehydrate_w1c_adapter(blob)
    E._set_eco(hass, low=DEV_WRONG[0], high=DEV_WRONG[1])
    await E._tick(coord, hass)
    assert len(E._selects(hass)) == 2                   # R2 re-select
    c.t += 200
    await E._tick(coord, hass)
    assert _verdict(coord) == "mismatch"
    assert E._temps(hass)[-1] == RANGE_70_73


@pytest.mark.asyncio
async def test_person_dial_change_in_window_is_not_a_mismatch(mods, monkeypatch):
    """B-M2: the unit lands on its comfort 70/73 at t+1; a person sets 72/76
    at t+60. The settle is not taken as the unit's comfort: verdict
    `unverifiable` (ambiguous), no range write over the person, no Repair,
    no notice."""
    created, _d = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    await E._tick(coord, hass)
    t = c.t
    _observe(coord, hass, c, 70.0, 73.0, at=t + 1)
    _observe(coord, hass, c, 72.0, 76.0, at=t + 60)
    await H.drain(hass)
    c.t = t + 300
    await E._tick(coord, hass)
    v = coord._comfort_verdicts[(ENT, "home")]
    assert (v["verdict"], v.get("reason")) == ("unverifiable", "ambiguous")
    assert E._temps(hass) == []
    assert len(E._selects(hass)) == 1
    assert _repairs(created) == [] and _nms(hass, mods) == []


@pytest.mark.asyncio
async def test_transient_landing_pair_is_not_ambiguous(mods, monkeypatch):
    """Plan F1: Master Suite passes 63/71 at t+0 and lands 70/73 at t+2 —
    both inside the landing grace: a clean match."""
    coord, hass, c = _rig(mods, monkeypatch)
    await E._tick(coord, hass)
    t = c.t
    _observe(coord, hass, c, 63.0, 71.0, at=t)
    _observe(coord, hass, c, 70.0, 73.0, at=t + 2)
    await H.drain(hass)
    c.t = t + 300
    await E._tick(coord, hass)
    assert _verdict(coord) == "match"


@pytest.mark.asyncio
async def test_mode_filled_settle_is_not_checked(mods, monkeypatch):
    """A-L1: the select is issued while the unit is in `cool`; the
    heat_cool enforcer later switches it, filling both legs from one
    setpoint. That settle is `unverifiable` (mode_filled): no Repair, no
    notice."""
    created, _d = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    E._set_eco(hass, mode="cool")
    await E._tick(coord, hass)
    assert len(E._selects(hass)) == 1
    c.t += 120
    await E._tick(coord, hass)
    E._set_eco(hass, low=72.0, high=77.0)              # enforcer-filled legs
    c.t += 200
    await E._tick(coord, hass)
    v = coord._comfort_verdicts[(ENT, "home")]
    assert (v["verdict"], v.get("reason")) == ("unverifiable", "mode_filled")
    assert _repairs(created) == [] and _nms(hass, mods) == []


@pytest.mark.asyncio
async def test_recheck_expiry_rechecks_the_held_select(mods, monkeypatch):
    """A-L2: a mismatch while a §9e gate keeps the select held (no range
    write). At the 24 h recheck the same held comfort is checked again:
    still a mismatch, Repair kept — never silently 'unchecked'."""
    created, deleted = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    arr = coord._override_arrester
    await E._tick(coord, hass)
    assert len(E._selects(hass)) == 1
    monkeypatch.setattr(arr, "_corrective_writes_suppressed", lambda z: z == ZONE)
    E._set_eco(hass, low=DEV_WRONG[0], high=DEV_WRONG[1])
    c.t += 200
    await E._tick(coord, hass)
    assert _verdict(coord) == "mismatch" and E._temps(hass) == []
    first = coord._comfort_verdicts[(ENT, "home")]["checked_at"]
    c.t += 86400 + 10
    await E._tick(coord, hass)
    v = coord._comfort_verdicts.get((ENT, "home"))
    assert v is not None and v["verdict"] == "mismatch" and v["checked_at"] > first
    assert coord._w1c_comfort_select_ok(ENT, "home") is False


@pytest.mark.asyncio
async def test_checks_today_per_thermostat_and_capability(mods, monkeypatch):
    """A-L3 / B-L3: two zones on one thermostat show the same count; an
    adapter that cannot report a device comfort shows none (capability)."""
    import types
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_MATCH)       # select stays held
    coord.zone_manager.zones["zone_sib"] = types.SimpleNamespace(climate_entity=ENT)
    try:
        assert coord.zone_comfort_checks_today(ZONE) == 1
        assert coord.zone_comfort_checks_today("zone_sib") == 1
    finally:
        coord.zone_manager.zones.pop("zone_sib", None)
    monkeypatch.setattr(E._S(mods).EcobeeHomeKitStrategy, "can_report_device_comfort",
                        lambda self: False)
    assert coord.zone_comfort_checks_today(ZONE) is None
    coord._comfort_verdicts.clear()
    coord._comfort_last_checked.clear()
    coord._note_comfort_matches()
    assert coord._comfort_verdicts == {}


@pytest.mark.asyncio
async def test_off_heat_cool_after_window_then_filled_is_not_checked(mods, monkeypatch):
    """A-L1: the select is issued in heat_cool, the unit drops to `cool`
    after the echo window before any settle, then comes back with legs
    filled from one setpoint: `unverifiable` (mode_filled), no Repair."""
    created, _d = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    await E._tick(coord, hass)
    E._set_eco(hass, mode="cool")
    c.t += 200
    await E._tick(coord, hass)
    E._set_eco(hass, low=72.0, high=77.0)
    c.t += 300
    await E._tick(coord, hass)
    v = coord._comfort_verdicts[(ENT, "home")]
    assert (v["verdict"], v.get("reason")) == ("unverifiable", "mode_filled")
    assert _repairs(created) == []


# ==========================================================================
# Review C (mutation) gaps
# ==========================================================================


@pytest.mark.asyncio
async def test_one_check_per_settle_across_full_passes(mods, monkeypatch):
    """A settled, matching select is checked ONCE: later full passes keep
    `checked_at` and do not inflate `comfort_checks_today`."""
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_MATCH)
    first = coord._comfort_verdicts[(ENT, "home")]["checked_at"]
    for _ in range(3):
        c.t += 300
        await E._tick(coord, hass)
    assert coord._comfort_verdicts[(ENT, "home")]["checked_at"] == first
    assert coord.zone_comfort_checks_today(ZONE) == 1


@pytest.mark.asyncio
async def test_no_nm_on_match(mods, monkeypatch):
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_MATCH)
    assert _verdict(coord) == "match"
    assert _nms(hass, mods) == []


@pytest.mark.asyncio
async def test_nm_once_per_thermostat_per_day_across_presets(mods, monkeypatch):
    """Home mismatches, then a Sleep select mismatches the same day: one NM
    (keyed by thermostat), though both get a Repair."""
    created, _d = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    coord.zone_manager.zones[ZONE].preset_ranges = {"home": PAIR, "sleep": SLEEP_PAIR}
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    assert len(_nms(hass, mods)) == 1
    await _eco(mods, hass).pin_preset(hass, ENT, "sleep", site="S4_arrester_revert",
                                      zone_id=ZONE, reason="r", blocking=True)
    E._set_eco(hass, low=66.0, high=78.0)
    c.t += 200
    coord.zone_manager.update_zone_climate_state(ZONE)
    coord._note_comfort_matches()
    await H.drain(hass)
    assert _verdict(coord, "sleep") == "mismatch"
    assert len(_nms(hass, mods)) == 1


@pytest.mark.asyncio
async def test_nm_dedup_stamp_keyed_by_thermostat(mods, monkeypatch):
    """Two mismatch notices for one thermostat the same day from two zone
    ids (siblings): one NM."""
    coord, hass, c = _rig(mods, monkeypatch)
    zone = coord.zone_manager.zones[ZONE]
    v = {"device_heat": 70.0, "device_cool": 75.0, "zone_heat": 70.0, "zone_cool": 73.0}
    coord._notify_comfort_mismatch(zone, ZONE, ENT, "home", v)
    coord._notify_comfort_mismatch(zone, "zone_sib", ENT, "sleep", v)
    await H.drain(hass)
    assert len(_nms(hass, mods)) == 1


@pytest.mark.asyncio
async def test_held_select_without_own_pair_is_not_checked(mods, monkeypatch):
    """The zone carries its own Home pair only; a Sleep select settles: no
    Sleep check, no Repair, no NM."""
    created, _d = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    coord.zone_manager.zones[ZONE].preset_ranges = {"home": PAIR}
    await _eco(mods, hass).pin_preset(hass, ENT, "sleep", site="S4_arrester_revert",
                                      zone_id=ZONE, reason="r", blocking=True)
    E._set_eco(hass, low=66.0, high=78.0)
    c.t += 200
    coord.zone_manager.update_zone_climate_state(ZONE)
    coord._note_comfort_matches()
    await H.drain(hass)
    assert (ENT, "sleep") not in coord._comfort_verdicts
    assert _repairs(created, "sleep") == [] and _nms(hass, mods) == []


@pytest.mark.asyncio
async def test_deadline_unverifiable_kept_while_that_select_is_held(mods, monkeypatch):
    """A select that missed the 900 s deadline: when the unit reaches
    heat_cool with legs while that select is still the hold, the verdict is
    neither cleared nor re-checked from the late settle (checked_at and the
    no-reason deadline verdict are kept)."""
    created, _d = E._capture_issues(monkeypatch)
    coord, hass, c = _rig(mods, monkeypatch)
    E._set_eco(hass, mode="heat")
    coord.zone_manager.zones[ZONE].hvac_mode = "heat"
    await E._tick(coord, hass)
    c.t += 901
    await E._tick(coord, hass)
    v0 = dict(coord._comfort_verdicts[(ENT, "home")])
    assert v0["verdict"] == "unverifiable" and "reason" not in v0
    E._set_eco(hass, low=72.0, high=77.0)
    c.t += 300
    coord.zone_manager.update_zone_climate_state(ZONE)
    coord._note_comfort_matches()
    v = coord._comfort_verdicts.get((ENT, "home"))
    assert v == v0
    assert _repairs(created) == []


@pytest.mark.parametrize("dev,expect", [
    ((70.5, 73.0), "match"),       # heat +0.5
    ((69.5, 73.0), "match"),       # heat -0.5
    ((70.0, 73.5), "match"),       # cool +0.5
    ((70.0, 72.5), "match"),       # cool -0.5
    ((70.6, 73.0), "mismatch"),    # heat only, just over
    ((70.0, 73.6), "mismatch"),    # cool only, just over
    ((71.0, 73.0), "mismatch"),    # heat only, 1 F
])
@pytest.mark.asyncio
async def test_tolerance_boundary_each_leg(mods, monkeypatch, dev, expect):
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, dev)
    assert _verdict(coord) == expect


@pytest.mark.parametrize("gate", ["a_b", "e", "verdict_raises", "gate_raises"])
@pytest.mark.asyncio
async def test_s10_downgrade_other_gates_and_fail_closed(mods, monkeypatch, gate):
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    E._set_eco(hass, low=70.0, high=73.0)
    coord._comfort_verdicts.clear()
    coord._guest_mode_actuation_enabled = True
    pm = coord._preset_manager
    real = pm.manual_guard_verdict
    if gate in ("a_b", "e"):
        def _v(z, _g=gate):
            out = dict(real(z))
            snap = dict(out.get("gate_snapshot", {}) or {})
            snap.update({"arrester_wired": True, "a_b": False, "c": False, "e": False})
            snap[_g] = z == ZONE
            out["gate_snapshot"] = snap
            return out
        monkeypatch.setattr(pm, "manual_guard_verdict", _v)
    elif gate == "verdict_raises":
        def _boom(z):
            raise RuntimeError("x")
        monkeypatch.setattr(pm, "manual_guard_verdict", _boom)
    else:
        def _boom2(self, z, g):
            raise RuntimeError("x")
        monkeypatch.setattr(type(coord), "_reassert_refused", _boom2)
    hass.services.calls.clear()
    coord._zones_written_this_cycle.discard(ZONE)
    await coord._s10_write_one(ZONE, coord.zone_manager.zones[ZONE], "home", (70.0, 73.0),
                               "preset_range_dpm", "S10_preset_range", "apply")
    await H.drain(hass)
    assert E._selects(hass) == []


def test_ctx_comfort_select_ok_fails_closed(mods, monkeypatch):
    S = E._S(mods)
    monkeypatch.setattr(S._CTX, "comfort_select_ok", None)
    assert S._ctx_comfort_select_ok(ENT, "home") is None
    def _boom(e, p):
        raise RuntimeError("x")
    monkeypatch.setattr(S._CTX, "comfort_select_ok", _boom)
    assert S._ctx_comfort_select_ok(ENT, "home") is None
    monkeypatch.setattr(S._CTX, "comfort_select_ok", lambda e, p: "yes")
    assert S._ctx_comfort_select_ok(ENT, "home") is None


def test_w1c_comfort_select_ok_fails_closed(mods, monkeypatch):
    coord, hass, c = _rig(mods, monkeypatch)
    class _Bad:
        def get(self, k):
            raise RuntimeError("x")
    coord._comfort_verdicts = _Bad()
    assert coord._w1c_comfort_select_ok(ENT, "home") is False


@pytest.mark.asyncio
async def test_recheck_zero_never_rechecks(mods, monkeypatch):
    monkeypatch.setattr(mods["hvac_const"], "THERMOSTAT_COMFORT_RECHECK_S", 0)
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    E._set_eco(hass, low=70.0, high=73.0)
    c.t += 86400 * 10
    await E._tick(coord, hass)
    assert _verdict(coord) == "mismatch" and len(E._selects(hass)) == 1


@pytest.mark.asyncio
async def test_recheck_boundary_inclusive(mods, monkeypatch):
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_WRONG)
    E._set_eco(hass, low=70.0, high=73.0)
    at = coord._comfort_verdicts[(ENT, "home")]["checked_at"]
    c.t = at + 86400 - 1
    coord._note_comfort_matches()
    assert _verdict(coord) == "mismatch"
    c.t = at + 86400
    coord._note_comfort_matches()
    assert _verdict(coord) is None


@pytest.mark.asyncio
async def test_match_is_not_rechecked_by_time(mods, monkeypatch):
    coord, hass, c = _rig(mods, monkeypatch)
    await _select_then_settle(coord, hass, c, DEV_MATCH)
    first = coord._comfort_verdicts[(ENT, "home")]["checked_at"]
    c.t += 90000
    await E._tick(coord, hass)
    assert coord._comfort_verdicts[(ENT, "home")]["checked_at"] == first
    assert len(E._selects(hass)) == 1


@pytest.mark.asyncio
async def test_checks_today_rolls_over_by_day(mods, monkeypatch):
    import datetime as _dt
    from homeassistant.util import dt as dt_util
    coord, hass, c = _rig(mods, monkeypatch)
    yesterday = dt_util.now().date() - _dt.timedelta(days=1)
    coord._comfort_checks_today[ENT] = (yesterday, 5)
    assert coord.zone_comfort_checks_today(ZONE) == 0
    await _select_then_settle(coord, hass, c, DEV_MATCH)
    assert coord.zone_comfort_checks_today(ZONE) == 1
