"""URA-V9-DASHBOARD-1 D1.1 — `decision_summary` on the HVAC zone status sensor.

Driven through the REAL `HVACZoneStatusSensor.extra_state_attributes` (wire-in
anchor) over the REAL `HVACCoordinator` + `ZoneManager` (fast-occupancy
harness). Expected sentences are hand-written literals (not built from the
wording table) and times are hardcoded local clock strings: T0 = 15:00 UTC =
10:00 America/Chicago (CDT).
"""
from __future__ import annotations

import os
import sys
import types
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("homeassistant.helpers.storage")

_HERE = os.path.dirname(__file__)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import _w1b_harness as H  # noqa: E402
from test_hvac_fast_occupancy_response import (  # noqa: E402
    S,
    T0,
    _Clock,
    _drain,
    _exit_setup,
    _setup,
    _writes,
)

ZONE = "zone_1"
ENT = "climate.test_zone_1"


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


@pytest.fixture(autouse=True)
def _chicago():
    from homeassistant.util import dt as real_dt
    with patch.object(real_dt, "DEFAULT_TIME_ZONE", ZoneInfo("America/Chicago")):
        yield


@pytest.fixture
def expected_lingering_timers():
    return True


def _summary(mods, hass, coord, zone_id=ZONE):
    """The REAL sensor property (wire-in), minimal `self`."""
    from custom_components.universal_room_automation import sensor as sensor_mod

    DOMAIN = mods["const"].DOMAIN
    hass.data.setdefault(DOMAIN, {})["coordinator_manager"] = types.SimpleNamespace(
        coordinators={"hvac": coord},
    )
    fake_self = types.SimpleNamespace(hass=hass, _zone_id=zone_id)
    attrs = sensor_mod.HVACZoneStatusSensor.extra_state_attributes.fget(fake_self)
    assert "decision_summary" in attrs
    return attrs["decision_summary"]


@pytest.fixture
def borrow_row(mods):
    """Scoped registry row (restored after): the composer reads the live
    borrow through `hvac_excursion.live_token_for`."""
    ex = mods["hvac_excursion"]
    saved = dict(ex._rows)
    placed: list[str] = []

    def _place(kind, caller_site, started):
        tok = ex.ExcursionToken(
            zone_id=ZONE, excursion_id="x1", kind=ex.EXCURSION_KIND(kind),
            started_ts=started.timestamp(), started_iso=started.isoformat(),
            pre_preset="home", pre_target_low=68.0, pre_target_high=76.0,
            intended_mode="heat_cool", duration_s=3600, caller_site=caller_site,
        )
        ex._rows[ZONE] = tok
        placed.append(ZONE)
        return tok

    from homeassistant.util import dt as real_dt
    # The registry's staleness clock follows the test clock.
    with patch.object(ex, "_now", side_effect=lambda: real_dt.utcnow().timestamp()):
        yield _place
    ex._rows.clear()
    ex._rows.update(saved)


# ---------------------------------------------------------------------------
# Home / Away / Sleep / vacation
# ---------------------------------------------------------------------------


def test_hvac_decision_summary_cases_home_in_use(mods):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        assert _summary(mods, hass, coord) == "Home; in use: bed1."


def test_home_empty_shows_absolute_away_time(mods):
    """Evidence ends T0, bedroom hold 240 s, grace 10 min -> Away due
    T0+840 s = 10:14 local. Absolute clock time, never "in N min"."""
    with _Clock(T0) as clk:
        coord, hass, coords, _ = _exit_setup(mods, clk, grace=10)
        coords["bed1"].active = False
        clk.t = T0 + S(seconds=300)
        coord.zone_manager.update_room_conditions(house_state="home_day")
        s = _summary(mods, hass, coord)
    assert s == "Home; no room in use, Away at 10:14 if it stays empty."


def test_home_empty_without_due_time(mods):
    with _Clock(T0) as clk:
        coord, hass, coords, _ = _exit_setup(mods, clk, grace=10)
        coords["bed1"].active = False
        clk.t = T0 + S(seconds=3000)                     # past the due time
        coord.zone_manager.update_room_conditions(house_state="home_day")
        assert _summary(mods, hass, coord) == "Home; no room in use."


@pytest.mark.asyncio
async def test_away_since_is_the_real_s1_away_write(mods):
    """Drive the REAL S1 path to an away write at T0+545 (10:09 local); the
    stamp lands at that APPLIED write and the summary names it. A second,
    later away re-issue must not move it."""
    with _Clock(T0) as clk:
        coord, hass, coords, _ = _setup(
            mods, rooms={ZONE: [("bed1", "bedroom", {"occupied": False, "ev": T0, "active": True})]},
            presets={"zone_1": "home", "zone_2": "home", "zone_3": "home"},
        )
        coord.zone_manager.update_room_conditions(house_state="home_day")
        coords["bed1"].active = False
        clk.t = T0 + S(seconds=545)
        coord.zone_manager.update_room_conditions(house_state="home_day")
        await coord._apply_house_state_presets()
        await _drain(hass)
        assert len(_writes(hass, ENT, "away")) == 1
        # The thermostat now reads away (what the adapter read sees).
        H.set_climate(hass, ENT, preset_mode="away", hold_activity="away")
        coord.zone_manager.zones[ZONE].preset_mode = "away"
        assert _summary(mods, hass, coord) == "Away since 10:09; no one in this zone."
        # A later tick with the zone still reading away keeps the stamp.
        clk.t = T0 + S(seconds=700)
        await coord._apply_house_state_presets()
        await _drain(hass)
        assert len(_writes(hass, ENT, "away")) == 1
        assert _summary(mods, hass, coord) == "Away since 10:09; no one in this zone."


@pytest.mark.asyncio
async def test_away_since_restamps_after_non_s1_home(mods):
    """Review A-LOW: S1 away at 10:09, a non-S1 writer (pre-arrival) puts the
    zone on home, S1 sends it away again at 10:20 -> "since 10:20", not 10:09."""
    with _Clock(T0) as clk:
        coord, hass, coords, _ = _setup(
            mods, rooms={ZONE: [("bed1", "bedroom", {"occupied": False, "ev": T0, "active": True})]},
            presets={"zone_1": "home", "zone_2": "home", "zone_3": "home"},
        )
        coord.zone_manager.update_room_conditions(house_state="home_day")
        coords["bed1"].active = False
        clk.t = T0 + S(seconds=545)
        coord.zone_manager.update_room_conditions(house_state="home_day")
        await coord._apply_house_state_presets()
        await _drain(hass)
        z = coord.zone_manager.zones[ZONE]
        z.preset_mode = "away"
        H.set_climate(hass, ENT, preset_mode="away", hold_activity="away")
        assert _summary(mods, hass, coord) == "Away since 10:09; no one in this zone."
        # Non-S1 writer sets home; S1's last applied write is still away.
        z.preset_mode = "home"
        H.set_climate(hass, ENT, preset_mode="home", hold_activity="home")
        clk.t = T0 + S(seconds=1200)                      # 10:20
        coord.zone_manager.update_room_conditions(house_state="home_day")
        await coord._apply_house_state_presets()
        await _drain(hass)
        assert len(_writes(hass, ENT, "away")) == 2
        z.preset_mode = "away"
        H.set_climate(hass, ENT, preset_mode="away", hold_activity="away")
        assert _summary(mods, hass, coord) == "Away since 10:20; no one in this zone."


@pytest.mark.asyncio
async def test_non_s1_home_drops_stamp_without_s1_write(mods):
    """Stamp 10:00; a non-S1 writer puts the zone on home and S1 has nothing
    to write (room in use, target home). The tick still drops the stamp, so a
    later away the thermostat reaches on its own shows no stale time."""
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        coord._zone_away_since[ZONE] = T0
        coord.zone_manager.zones[ZONE].preset_mode = "home"
        await coord._apply_house_state_presets()
        await _drain(hass)
        assert _writes(hass, ENT) == []
        H.set_climate(hass, ENT, preset_mode="away", hold_activity="away")
        assert _summary(mods, hass, coord) == "Away; no one in this zone."


@pytest.mark.asyncio
async def test_away_stamp_pruned_when_zone_removed(mods):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        coord._zone_away_since["zone_gone"] = T0
        coord._zone_away_since[ZONE] = T0
        coord.zone_manager.zones[ZONE].preset_mode = "away"
        await coord._apply_house_state_presets()
        await _drain(hass)
        assert "zone_gone" not in coord._zone_away_since


@pytest.mark.asyncio
async def test_s1_home_write_clears_away_stamp(mods):
    """The zone reads away (stamped 10:00); someone is in it, S1 writes home,
    which clears the stamp at the write site. If the thermostat then reads
    away with no S1 away write, the old time must not be shown."""
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        z = coord.zone_manager.zones[ZONE]
        z.preset_mode = "away"
        H.set_climate(hass, ENT, preset_mode="away", hold_activity="away")
        coord._zone_away_since[ZONE] = T0
        await coord._apply_house_state_presets()
        await _drain(hass)
        assert len(_writes(hass, ENT, "home")) == 1
        assert _summary(mods, hass, coord) == "Away; no one in this zone."


def test_away_without_stamp_has_no_invented_time(mods):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        H.set_climate(hass, ENT, preset_mode="away", hold_activity="away")
        assert _summary(mods, hass, coord) == "Away; no one in this zone."


def test_sleep(mods):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        H.set_climate(hass, ENT, preset_mode="sleep", hold_activity="sleep")
        assert _summary(mods, hass, coord) == "Sleep settings for the night."


def test_vacation(mods):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        H.set_climate(hass, ENT, preset_mode="vacation", hold_activity="vacation")
        assert _summary(mods, hass, coord) == "Vacation settings."


# ---------------------------------------------------------------------------
# Manual / unreadable / adapter read
# ---------------------------------------------------------------------------


def test_manual_hold(mods):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        H.set_climate(hass, ENT, preset_mode="manual", hold_activity="manual")
        assert _summary(mods, hass, coord) == (
            "Manual hold on the thermostat; URA is not changing it."
        )


def test_preset_comes_from_adapter_not_zone_cache(mods):
    """The cached ZoneState.preset_mode says home; the thermostat (read via
    `preset_of_for`) says manual -> manual. And the adapter projection wins
    over the raw attribute: patch the adapter to project 'sleep'."""
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        coord.zone_manager.zones[ZONE].preset_mode = "home"
        H.set_climate(hass, ENT, preset_mode="manual", hold_activity="manual")
        assert _summary(mods, hass, coord).startswith("Manual hold")
        H.set_climate(hass, ENT, preset_mode="home", hold_activity="home")
        with patch.object(mods["hvac_strategy"], "preset_of_for", return_value="sleep"):
            assert _summary(mods, hass, coord) == "Sleep settings for the night."


def test_unreadable_thermostat(mods):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        hass.states.async_set(ENT, "unavailable", {})
        assert _summary(mods, hass, coord) == (
            "Thermostat is not reporting; URA is holding its changes."
        )


def test_preset_unreadable(mods):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        H.set_climate(hass, ENT, preset_mode="", hold_activity="home")
        assert _summary(mods, hass, coord) == "Thermostat preset can't be read right now."


def test_missing_input_gives_no_sentence(mods):
    """No climate state at all, and an unmapped preset -> None."""
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        coord.zone_manager.zones[ZONE].climate_entity = "climate.does_not_exist"
        assert _summary(mods, hass, coord) is None
        coord.zone_manager.zones[ZONE].climate_entity = ENT
        H.set_climate(hass, ENT, preset_mode="eco_custom", hold_activity="eco_custom")
        assert _summary(mods, hass, coord) is None
        assert coord.zone_decision_summary("zone_99") is None


# ---------------------------------------------------------------------------
# Borrows, egress, pending-arm, energy
# ---------------------------------------------------------------------------


def test_live_borrow_pre_arrival(mods, borrow_row):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        borrow_row("banking", "S12_pre_arrival", T0 - S(minutes=20))   # 09:40
        assert _summary(mods, hass, coord) == "Getting ready for an arrival since 09:40."


def test_live_borrow_banking(mods, borrow_row):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        borrow_row("banking", "S12_pre_cool", T0 - S(minutes=5))
        assert _summary(mods, hass, coord) == "Pre-cooling on cheap energy since 09:55."


def test_live_borrow_nudge(mods, borrow_row):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        borrow_row("nudge", "S5_nudge", T0 - S(minutes=1))
        # A nudge leaves the thermostat in manual; the borrow is the reason.
        H.set_climate(hass, ENT, preset_mode="manual", hold_activity="manual")
        assert _summary(mods, hass, coord) == "Easing the AC since 09:59 to save energy."


def test_live_borrow_preheat(mods, borrow_row):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        borrow_row("preheat", "S13_pre_heat", T0 - S(minutes=30))
        assert _summary(mods, hass, coord) == "Pre-heating since 09:30 before the rate rises."


def test_stale_borrow_row_is_ignored(mods, borrow_row):
    """A row past its stale bound is not live -> falls through to Home."""
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        borrow_row("nudge", "S5_nudge", T0 - S(hours=3))
        assert _summary(mods, hass, coord) == "Home; in use: bed1."


def test_egress_pause(mods):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        coord._egress_manager._paused_by_egress[ZONE] = {"mode": "heat_cool"}
        try:
            assert _summary(mods, hass, coord) == "Paused while a door is open."
        finally:
            coord._egress_manager._paused_by_egress.pop(ZONE, None)


def test_pending_arm_hold(mods):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        z = coord.zone_manager.zones[ZONE]
        z.hvac_pending_arm_rooms = ["bed1"]
        z.pending_hold_since = T0 - S(minutes=2)            # 09:58
        assert _summary(mods, hass, coord) == (
            "Holding the setting since 09:58 while bed1 confirms someone is staying."
        )
        # Rooms pending but no spell open -> not this case.
        z.pending_hold_since = None
        assert _summary(mods, hass, coord) == "Home; in use: bed1."
        # A spell stamp but no pending room -> not this case either.
        z.hvac_pending_arm_rooms = []
        z.pending_hold_since = T0 - S(minutes=2)
        assert _summary(mods, hass, coord) == "Home; in use: bed1."


def test_energy_precool(mods):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        coord._predictor._energy_precool_zones = {ZONE}
        assert _summary(mods, hass, coord) == "Pre-cooling on cheap energy."


def test_runtime_limited(mods):
    with _Clock(T0) as clk:
        coord, hass, _coords, _ = _exit_setup(mods, clk)
        coord.zone_manager.zones[ZONE].runtime_exceeded = True
        assert _summary(mods, hass, coord) == "Run time is capped to save energy."


def test_decision_summary_attribute_is_unrecorded(mods):
    from custom_components.universal_room_automation import sensor as sensor_mod
    assert sensor_mod.HVACZoneStatusSensor._unrecorded_attributes == frozenset(
        {"decision_summary"}
    )
