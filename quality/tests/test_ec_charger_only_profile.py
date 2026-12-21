"""WIGTON-EVSE-EVIQO-1 — EC charger-only profile (battery-absent gating +
rate-plan source). Plan: docs/planning/PLANNING_ec_charger_only_profile.md.

Every test drives production code: a REAL `EnergyCoordinator` (real
`__init__`, so the real `_apply_charger_only_profile` push), the real owner
controllers, the real `_execute_service_action`, the real DP methods, the
real options-flow default method. Oracles are literals written from the plan
(entity ids, page titles, the neutral constraint values), not re-derived
from the code under test.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import ec_charger_only_golden as golden  # bootstraps the energy imports
from conftest import MockHass

from custom_components.universal_room_automation.domain_coordinators import (
    energy as em,
)
from custom_components.universal_room_automation.domain_coordinators import (
    energy_const as ecst,
)
from custom_components.universal_room_automation.domain_coordinators.energy import (
    EnergyCoordinator,
)
from custom_components.universal_room_automation.domain_coordinators.energy_pool import (
    EVChargerController,
    PoolOptimizer,
    SmartPlugController,
    SolarFollowController,
)


EV_SW = golden.EV_SW            # "switch.golden_garage_a"
EV_LIM = golden.EV_LIM          # "number.golden_garage_a_current_limit"
RESERVE = golden.RESERVE


def _charger_only_cfg(**extra) -> dict:
    """A Wigton-shaped EC option set: no Envoy, no SOC, no reserve."""
    cfg = {"energy_tou_rate_file_enabled": True}
    cfg.update(extra)
    return cfg


class _Rig:
    """A real EnergyCoordinator on a MockHass with a service-call spy."""

    def __init__(self, entity_config: dict, tou_engine=None, **coord_kw) -> None:
        self.hass = MockHass()
        self.hass.data = {"universal_room_automation": {}}
        self.calls: list[tuple] = []
        self.tasks: list = []

        async def _async_call(domain, service, data=None, blocking=False, **kw):
            self.calls.append((domain, service, dict(data or {})))
            return None

        self.hass.services = SimpleNamespace(async_call=_async_call)
        self.hass.loop = SimpleNamespace(call_soon_threadsafe=lambda *a, **k: None)
        self.hass.async_create_task = lambda coro, *a, **k: self.tasks.append(coro)
        self.hass.async_create_background_task = (
            lambda coro, *a, **k: self.tasks.append(coro)
        )
        self.hass.config_entries = SimpleNamespace(async_entries=lambda *a, **k: [])
        self.coord = EnergyCoordinator(
            self.hass, reserve_soc=20, decision_interval=5,
            entity_config=dict(entity_config),
            evse_config=golden.madrone_evse_config(),
            tou_engine=tou_engine if tou_engine is not None else golden._load_engine(),
            **coord_kw,
        )
        self.nm: list[tuple] = []

        async def _nm(**kw):
            self.nm.append((kw.get("title"), kw.get("severity")))
        self.coord._send_nm_alert = _nm

    async def drain(self) -> None:
        for _ in range(5):
            if not self.tasks:
                return
            batch = list(self.tasks)
            self.tasks.clear()
            for co in batch:
                await co

    def close(self) -> None:
        for co in self.tasks:
            co.close()
        self.tasks.clear()


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


# ---------------------------------------------------------------------------
# D1 — battery_configured derivation
# ---------------------------------------------------------------------------

def test_battery_configured_derivation():
    # Each key alone ⇒ True (literal key names: the plan §2 five plus the
    # fix-up's battery read/write + cloud-oracle keys, Review A #2 / B #6).
    for key in (
        "energy_envoy_entity",
        "energy_battery_soc_entity",
        "energy_stream_battery_soc_entity",
        "energy_cloud_battery_soc_fallback_entity",
        "energy_reserve_soc_entity",
        "energy_storage_mode_entity",
        "energy_charge_from_grid_entity",
        "energy_grid_enabled_entity",
        "energy_battery_power_entity",
        "energy_battery_capacity_entity",
        "energy_cloud_reserve_oracle_entity",
        "energy_cloud_charge_from_grid_oracle_entity",
        "energy_cloud_storage_mode_oracle_entity",
    ):
        assert ecst.battery_configured_from({key: "sensor.x"}) is True, key
        # Blank value is not configured.
        assert ecst.battery_configured_from({key: ""}) is False, key
    assert ecst.battery_configured_from({}) is False
    assert ecst.battery_configured_from(None) is False
    # Unrelated energy keys (EVSE, TOU) do not make a battery.
    assert ecst.battery_configured_from({
        "energy_evse_a_switch_entity": "switch.ev",
        "energy_tou_rate_file_enabled": True,
    }) is False


def test_battery_configured_pushed_to_every_owner_at_init():
    """Wire-in anchor for the init call of `_apply_charger_only_profile`."""
    rig = _Rig(_charger_only_cfg(energy_rate_plan_source="none"))
    try:
        c = rig.coord
        assert c.battery_configured is False
        assert c._battery._battery_configured is False
        assert c._ev._battery_configured is False
        assert c._smart_plugs._battery_configured is False
        assert c.evse_control_permitted is False
        for owner in (c._ev, c._smart_plugs, c._pool, c._solar_follow):
            assert owner._actuation_permitted is False, type(owner).__name__
    finally:
        rig.close()
    rig = _Rig(golden.madrone_entity_config())
    try:
        c = rig.coord
        assert c.battery_configured is True
        assert c.rate_plan_source == "legacy"
        assert c.evse_control_permitted is True
        for owner in (c._ev, c._smart_plugs, c._pool, c._solar_follow):
            assert owner._actuation_permitted is True
    finally:
        rig.close()


# ---------------------------------------------------------------------------
# D1 — pages
# ---------------------------------------------------------------------------

def test_charger_only_no_battery_pages():
    """Charger-only real day: zero NM pages. Discriminator in the same test:
    the same config with battery_configured forced True pages (so a dead NM
    spy cannot pass this)."""
    rec = _run(golden.run_golden_day(entity_config=_charger_only_cfg()))
    titles = [n[0] for r in rec for n in r["nm"]]
    assert titles == []
    forced = _run(golden.run_golden_day(
        entity_config=_charger_only_cfg(), force_battery_configured=True,
    ))
    forced_titles = {n[0] for r in forced for n in r["nm"]}
    assert "Envoy Offline" in forced_titles or any(
        "Battery level unknown" in (t or "") for t in forced_titles
    ), forced_titles


def test_charger_only_envoy_offline_not_paged():
    rig = _Rig(_charger_only_cfg())
    try:
        for _ in range(4):
            rig.coord._track_envoy_availability({"envoy_available": False})
        _run(rig.drain())
        assert rig.nm == []
        assert rig.coord._envoy_unavailable_count == 0
    finally:
        rig.close()


def test_madrone_envoy_offline_still_paged():
    rig = _Rig(golden.madrone_entity_config())
    try:
        for _ in range(3):
            rig.coord._track_envoy_availability({"envoy_available": False})
        _run(rig.drain())
        assert [n[0] for n in rig.nm] == ["Envoy Offline"]
    finally:
        rig.close()


def test_charger_only_battery_level_unknown_page_gated():
    """`_evaluate_untrusted_boundary_page` returns before the dwell
    bookkeeping when no battery is configured. Discriminator: with the flag
    True, a trusted tick clears the dwell anchor (bookkeeping ran)."""
    from homeassistant.util import dt as dt_util
    for configured, cleared in ((False, False), (True, True)):
        rig = _Rig(_charger_only_cfg())
        try:
            b = rig.coord._battery
            b._battery_configured = configured
            b._tick_soc_source = "envoy"     # a trusted tier
            sentinel = object()
            b._untrusted_since = sentinel
            b._evaluate_untrusted_boundary_page(dt_util.now(), "mid_peak")
            _run(rig.drain())
            assert (b._untrusted_since is None) is cleared, configured
            assert rig.nm == []
        finally:
            rig.close()


def test_charger_only_cfg_unknown_forced_page_gated():
    from homeassistant.util import dt as dt_util
    rig = _Rig(_charger_only_cfg())
    try:
        assert rig.coord._battery.page_cfg_unknown_forced(
            dt_util.now(), "peak", ["garage_a"]) is False
        assert rig.nm == []
    finally:
        rig.close()


def test_charger_only_battery_tick_pages_gated():
    """The battery-only NM tick functions return before reading anything.
    Discriminator: configured, the same queued items page."""
    for configured in (False, True):
        rig = _Rig(_charger_only_cfg())
        try:
            c = rig.coord
            c._battery_configured = configured
            c._battery._r2_tripwire_pending = [{"window_start": "w1"}]
            c._battery._r2_shortfall_pending = [{"window_start": "w2"}]
            c._storm_guard_tick()
            c._buffer_need_tripwire_tick()
            c._grid_buy_notify_tick()
            _run(rig.drain())
            titles = [n[0] for n in rig.nm]
            if configured:
                assert "Overnight grid fill not sized" in titles, titles
                assert "Overnight grid fill fell short" in titles, titles
            else:
                assert titles == []
                # Queues untouched (gate is before the drain).
                assert c._battery._r2_tripwire_pending == [{"window_start": "w1"}]
                assert c._battery._r2_shortfall_pending == [{"window_start": "w2"}]
        finally:
            rig.close()


def _gate_pair(arrange_and_fire, want_title):
    """Run the same arranged trigger with battery_configured False then True:
    False ⇒ no page; True ⇒ the named page (discriminator)."""
    for configured in (False, True):
        rig = _Rig(golden.madrone_entity_config())
        try:
            c = rig.coord
            c._battery_configured = configured
            arrange_and_fire(rig, c)
            _run(rig.drain())
            titles = [n[0] for n in rig.nm]
            if configured:
                assert any(want_title in (t or "") for t in titles), titles
            else:
                assert titles == [], titles
        finally:
            rig.close()


def test_charger_only_storm_guard_page_gated():
    def fire(rig, c):
        async def _anoop(*a, **k):
            return None
        c._emit_storm_guard_anomaly = _anoop
        c._storm_guard_entity = lambda: "switch.golden_storm_guard"
        rig.hass.set_state("switch.golden_storm_guard", "off")
        c._storm_guard_tick()
        rig.hass.set_state("switch.golden_storm_guard", "on")
        c._storm_guard_tick()
    _gate_pair(fire, "Enphase Storm Guard is on")


def test_charger_only_shortfall_notice_gated_direct():
    """The shortfall notice has its own gate (it is also called directly,
    not only through the zero-fire trip-wire)."""
    def fire(rig, c):
        c._battery._r2_shortfall_pending = [{"window_start": "w2"}]
        c._buffer_need_shortfall_notice_tick()
    _gate_pair(fire, "Overnight grid fill fell short")


def test_charger_only_grid_buy_page_gated():
    def fire(rig, c):
        c._observation_mode = False
        c._grid_buy_seeded = True
        c._battery._tick_grid_buy = {
            "leg": "zone", "alert_id": "a1", "event": "Storm", "target": 80,
        }
        c._grid_buy_notify_tick()
    _gate_pair(fire, "Battery grid charging for storm")


def test_charger_only_export_load_shed_page_gated():
    from datetime import datetime
    now = datetime(2026, 7, 14, 17, 0, tzinfo=golden._CDT)

    def fire(rig, c):
        c._export_shed = {"export_days": {now.date()}, "events": [now.date()],
                          "prev_active": False, "last_notified": None}
        c._export_load_shed_tripwire(now, (True, 50, "export"))
    _gate_pair(fire, "Load shedding on battery export days")


def test_charger_only_export_zero_fire_page_gated():
    from datetime import date

    def fire(rig, c):
        async def _anoop(*a, **k):
            return None
        c._save_export_zero_fire = _anoop
        st = {"last_closed": None, "streak": 30, "reasons": {},
              "notified": False, "pending": None, "pending_reasons": {},
              "pending_armed": False}
        _run(c._close_export_zero_fire_day(st, date(2026, 7, 14), False))
    _gate_pair(fire, "Summer peak export has not run")


def test_charger_only_fill_priority_page_gated():
    def fire(rig, c):
        c._observation_mode = False
        c._fill_priority_was_empty = True
        c._fill_priority_nm_trip_date = None
        c._ev._paused_by_fill_priority.add("garage_a")
        _run(c._check_fill_priority_nm_trip(80))
    _gate_pair(fire, "EVSE Paused for Battery Fill")


def test_charger_only_rte_not_scheduled():
    """The decision cycle's `finally` schedules the monthly RTE measure only
    when a battery is configured (drives the real `_async_decision_cycle`
    wrapper path is heavy; drive the real day harness and spy the
    measurer)."""
    for configured, want in ((False, 0), (True, 1)):
        seen = []
        real = golden.run_golden_day

        async def _go():
            from custom_components.universal_room_automation.domain_coordinators import (
                energy_rte_measure as rm,
            )
            orig = rm.RteMeasurer.maybe_schedule

            def _spy(self, now):
                seen.append(now)
            rm.RteMeasurer.maybe_schedule = _spy
            try:
                rig = _Rig(golden.madrone_entity_config())
                try:
                    rig.coord._battery_configured = configured
                    rig.coord._cycle_in_flight = False
                    async def _noop(*a, **k):
                        return None
                    rig.coord._decision_cycle_body = _noop
                    rig.coord._dtg_reconcile_tick = _noop
                    await rig.coord._async_decision_cycle()
                finally:
                    rig.close()
            finally:
                rm.RteMeasurer.maybe_schedule = orig
        _run(_go())
        assert len(seen) == want, (configured, seen)
        del real


def test_charger_only_dtg_reconcile_gated():
    """With no battery the DTG reconcile (schedule write + DTG pages) never
    runs. Discriminator: the same armed reconciler runs when configured."""
    for configured in (False, True):
        rig = _Rig(golden.madrone_entity_config())
        try:
            c = rig.coord
            c._battery_configured = configured
            called = []

            async def _reconcile(*a, **k):
                called.append("reconcile")

            async def _anoop(*a, **k):
                return None
            c._dtg = SimpleNamespace(
                configured=True, closed=False, armed_day=None,
                reconcile=_reconcile, healthy=lambda d: True,
            )
            c._restore_dtg_armed_day = _anoop
            c._save_dtg_armed_day = _anoop
            c._export_zero_fire_tripwire = _anoop
            c._dtg_tick_capture = (False, None, "none")
            _run(c._dtg_reconcile_tick())
            assert (called == ["reconcile"]) is configured, (configured, called)
        finally:
            rig.close()


# ---------------------------------------------------------------------------
# D1 — blind window
# ---------------------------------------------------------------------------

def test_charger_only_blind_window_inert():
    rig = _Rig(_charger_only_cfg())
    try:
        c = rig.coord
        # No Envoy, no SOC: both blind legs would read True.
        assert c.blind_hold_active is False
        assert c.blind_hold_active_snapshot() is False
        # A fresh True snapshot (as a DP tick would record) is ignored too.
        import time as _time
        c._blind_hold_snapshot = (True, _time.monotonic())
        assert c.blind_hold_active_snapshot() is False
        # Discriminator: the same coordinator with the flag forced True IS
        # blind (proves the gate, not a dead property / dead snapshot).
        c._battery_configured = True
        assert c.blind_hold_active_snapshot() is True
        c._blind_hold_snapshot = None
        assert c.blind_hold_active is True
    finally:
        rig.close()


def test_charger_only_day_no_blind_window_turn_off():
    rec = _run(golden.run_golden_day(entity_config=_charger_only_cfg(
        energy_rate_plan_source="builtin_pec",
    )))
    # builtin_pec keeps the EVSE TOU owner live; the blind window must not
    # add turn_offs. Every turn_off at slot A must be in mid_peak/peak.
    for r in rec:
        for c in r["calls"]:
            if c[0] == "switch" and c[1] == "turn_off" and c[2].get("entity_id") == EV_SW:
                assert r["period"] in ("mid_peak", "peak"), r


# ---------------------------------------------------------------------------
# D2 — rate plan none: EVSE / plug / pool / solar-follow owners
# ---------------------------------------------------------------------------

def _owner_hass():
    h = MockHass()
    h.set_state("switch.ga", "on", {"status": "charging"})
    h.set_state("sensor.ga_power", "7200", {"unit_of_measurement": "W"})
    h.set_state("switch.plug", "on")
    h.set_state("sensor.plug_power", "1500", {"unit_of_measurement": "W"})
    h.set_state("number.pool", "75")
    return h


_EVCFG = {"garage_a": {"switch": "switch.ga", "power": "sensor.ga_power",
                       "current_limit": "number.ga_amps"}}


def _ev():
    return EVChargerController(_owner_hass(), _EVCFG)


def _ev_off():
    e = _ev()
    e.hass.set_state("switch.ga", "off")
    return e


def _plug():
    return SmartPlugController(
        _owner_hass(), plug_entities=["switch.plug"],
        plug_config={"switch.plug": {"power": "sensor.plug_power"}},
    )


_OWNERS = {
    "ev_tou": (_ev, lambda o: o.determine_actions("peak"), "a"),
    "ev_excess": (_ev_off, lambda o: o.determine_excess_solar_actions(99, 20.0, "off_peak"), "a"),
    "ev_grid_cap": (_ev, lambda o: o.determine_grid_cap_actions(20.0, 10.0), "a"),
    "ev_drain": (_ev, lambda o: o.determine_battery_drain_actions(-5000.0, 40.0, 50), "b"),
    "ev_fill": (_ev, lambda o: o.determine_fill_priority_actions(
        50.0, 30.0, "off_peak", 95, 5.0, peak_ahead=True, is_daylight=True), "b"),
    "ev_arbitrage": (_ev, lambda o: o.determine_arbitrage_actions(True, "off_peak", "breaker"), "b"),
    "plug_tou": (_plug, lambda o: o.determine_actions("peak"), "a"),
    "plug_drain": (_plug, lambda o: o.determine_battery_drain_actions(-5000.0, 40.0, 50), "b"),
    "plug_fill": (_plug, lambda o: o.determine_fill_priority_actions(
        50.0, 30.0, "off_peak", 95, 5.0, peak_ahead=True, is_daylight=True), "b"),
    "pool_tou": (lambda: PoolOptimizer(_owner_hass(), pool_speed_entity="number.pool"),
                 lambda o: o.determine_actions("peak"), "a"),
}


@pytest.mark.parametrize("name", sorted(_OWNERS))
def test_rate_plan_none_no_evse_commands_all_owners(name):
    make, call, kind = _OWNERS[name]
    # Precondition (discriminator): the permitted owner WANTS to act.
    assert call(make()) != [], name
    o = make()
    o._actuation_permitted = False
    assert call(o) == []
    # No bookkeeping of a pause it never made.
    for attr in ("_paused_by_us", "_paused_by_grid_cap", "_paused_by_battery_drain",
                 "_paused_by_fill_priority", "_paused_by_arbitrage",
                 "_excess_solar_active"):
        assert not getattr(o, attr, set()), (name, attr)
    if kind == "b":
        # Battery owners also close on battery_configured alone.
        o2 = make()
        o2._battery_configured = False
        assert call(o2) == []


def test_rate_plan_none_solar_follow_write_amps_dropped():
    rig = _Rig(_charger_only_cfg(energy_rate_plan_source="none"))
    try:
        sf = rig.coord._solar_follow
        _run(sf._write_amps(EV_LIM, 16))
        assert rig.calls == []
        sf._actuation_permitted = True
        _run(sf._write_amps(EV_LIM, 16))
        assert rig.calls == [("number", "set_value", {"entity_id": EV_LIM, "value": 16.0})]
    finally:
        rig.close()


def test_rate_plan_none_day_no_evse_commands():
    """A full real day (incl. mid_peak + peak) under `none`: nothing reaches
    slot A. Discriminator: the same charger-only house under builtin_pec
    pauses slot A at the boundary."""
    rec = _run(golden.run_golden_day(entity_config=_charger_only_cfg(
        energy_rate_plan_source="none",
    )))
    slot_a = [c for r in rec for c in r["calls"]
              if c[2].get("entity_id") in (EV_SW, EV_LIM)]
    assert slot_a == []
    pec = _run(golden.run_golden_day(entity_config=_charger_only_cfg(
        energy_rate_plan_source="builtin_pec",
    )))
    assert any(c[:2] == ["switch", "turn_off"] and c[2].get("entity_id") == EV_SW
               for r in pec for c in r["calls"])


# ---------------------------------------------------------------------------
# D2 — the `_execute_service_action` backstop
# ---------------------------------------------------------------------------

def test_rate_plan_none_backstop_drops():
    rig = _Rig(golden.madrone_entity_config())
    try:
        c = rig.coord
        c._rate_plan_none = True
        for spec in (
            {"service": "switch.turn_off", "target": EV_SW},
            {"service": "switch.turn_on", "target": EV_SW},
            {"service": "number.set_value", "target": EV_LIM, "data": {"value": 6}},
        ):
            _run(c._execute_service_action(spec))
        assert rig.calls == []
        # Non-EVSE command still dispatched (backstop filters by target).
        _run(c._execute_service_action(
            {"service": "switch.turn_on", "target": "switch.unrelated"}))
        assert rig.calls == [("switch", "turn_on", {"entity_id": "switch.unrelated"})]
        # Permitted: the EVSE command goes out.
        rig.calls.clear()
        c._rate_plan_none = False
        _run(c._execute_service_action({"service": "switch.turn_off", "target": EV_SW}))
        assert rig.calls == [("switch", "turn_off", {"entity_id": EV_SW})]
    finally:
        rig.close()


def test_battery_not_configured_backstop_drops_battery_write():
    rig = _Rig(golden.madrone_entity_config())
    try:
        c = rig.coord
        c._battery_configured = False
        _run(c._execute_service_action(
            {"service": "number.set_value", "target": RESERVE, "data": {"value": 30}}))
        assert rig.calls == []
        c._battery_configured = True
        _run(c._execute_service_action(
            {"service": "number.set_value", "target": RESERVE, "data": {"value": 30}}))
        assert rig.calls == [("number", "set_value", {"entity_id": RESERVE, "value": 30})]
    finally:
        rig.close()


def test_force_redispatch_gated_without_battery():
    """Fresh desire on the real strategy: configured → one reserve write;
    not configured → none."""
    from homeassistant.util import dt as _dt
    for configured, n_calls in ((True, 1), (False, 0)):
        rig = _Rig(golden.madrone_entity_config())
        try:
            b = rig.coord._battery
            b._battery_configured = configured
            b._write_verifier = None
            b._desired_stamped_at = _dt.utcnow()
            b._last_reserve_level_desired = 42
            b._last_reserve_level = 80
            b._last_reserve_level_at = _dt.utcnow()
            _run(b.force_redispatch("reserve_soc"))
            sets = [c for c in rig.calls if c[:2] == ("number", "set_value")]
            assert len(sets) == n_calls, (configured, rig.calls)
        finally:
            rig.close()


# ---------------------------------------------------------------------------
# D2 — drain precedence raw service calls (bypass the backstop)
# ---------------------------------------------------------------------------

def _dp_rig(permitted: bool, charger_on: bool):
    rig = _Rig(golden.madrone_entity_config())
    rig.hass.set_state(EV_SW, "on" if charger_on else "off", {"status": "charging"})
    rig.hass.set_state(golden.EV_PW, "7200" if charger_on else "0",
                       {"unit_of_measurement": "W"})
    rig.coord._rate_plan_none = not permitted
    return rig


def test_dp_transition_gated():
    for permitted, want in ((True, [("switch", "turn_off", {"entity_id": EV_SW})]),
                            (False, [])):
        rig = _dp_rig(permitted, charger_on=True)
        try:
            dec = SimpleNamespace(transition=True, drain_target_soc=40,
                                  evse_ids_to_pause=["garage_a"])
            rig.coord._apply_dp_transition(dec)
            _run(rig.drain())
            assert rig.calls == want, permitted
            assert (("garage_a" in rig.coord._ev._paused_by_dp) is permitted)
        finally:
            rig.close()


def test_dp_transition_gated_on_battery_configured():
    rig = _dp_rig(True, charger_on=True)
    try:
        rig.coord._battery_configured = False
        rig.coord._apply_dp_transition(SimpleNamespace(
            transition=True, drain_target_soc=40, evse_ids_to_pause=["garage_a"]))
        _run(rig.drain())
        assert rig.calls == []
        assert not rig.coord._ev._paused_by_dp
    finally:
        rig.close()


def test_dp_reversion_gated():
    for permitted, want in ((True, [("switch", "turn_on", {"entity_id": EV_SW})]),
                            (False, [])):
        rig = _dp_rig(permitted, charger_on=False)
        try:
            rig.coord._ev._paused_by_dp.add("garage_a")
            rig.coord._ev._claim_pause_dispatch_owner("garage_a", "dp")
            rig.coord._apply_dp_reversion(tou_period="off_peak")
            _run(rig.drain())
            assert rig.calls == want, permitted
            # Bookkeeping drains either way (no stranded claim).
            assert "garage_a" not in rig.coord._ev._paused_by_dp
        finally:
            rig.close()


def test_dp_must_start_release_gated():
    for permitted in (True, False):
        rig = _dp_rig(permitted, charger_on=False)
        try:
            rig.coord._ev._paused_by_dp.add("garage_a")
            rig.coord._ev._claim_pause_dispatch_owner("garage_a", "dp")
            rig.coord._report_must_start_by_held = lambda held: None
            rig.coord._apply_dp_must_start_release(tou_period="off_peak")
            _run(rig.drain())
            on = [c for c in rig.calls if c == ("switch", "turn_on", {"entity_id": EV_SW})]
            assert bool(on) is permitted, (permitted, rig.calls)
        finally:
            rig.close()


def test_dp_restore_reconcile_gated():
    for permitted in (True, False):
        rig = _dp_rig(permitted, charger_on=True)
        try:
            rig.coord._ev._paused_by_dp.add("garage_a")
            rig.coord._dp_carrier = SimpleNamespace(
                state=SimpleNamespace(value="hold_only"))
            rig.coord._reconcile_dp_excess_on_restore()
            _run(rig.drain())
            off = [c for c in rig.calls if c == ("switch", "turn_off", {"entity_id": EV_SW})]
            assert bool(off) is permitted, (permitted, rig.calls)
        finally:
            rig.close()


def test_must_start_held_page_gated_under_none():
    rig = _Rig(golden.madrone_entity_config())
    try:
        rig.coord._rate_plan_none = True
        rig.coord._report_must_start_by_held([("garage_a", "tou")])
        _run(rig.drain())
        assert rig.nm == []
        rig.coord._rate_plan_none = False
        rig.coord._report_must_start_by_held([("garage_a", "tou")])
        _run(rig.drain())
        assert [n[0] for n in rig.nm] == ["Car charging start held"]
    finally:
        rig.close()


# ---------------------------------------------------------------------------
# D2 — Table C: neutral HVAC constraint
# ---------------------------------------------------------------------------

def _constraint_at(rig, period: str):
    sent = []
    import homeassistant.helpers.dispatcher as disp
    real = disp.async_dispatcher_send

    def _spy(h, signal, *args):
        if signal == "ura_energy_constraint" and args:
            sent.append(args[0])
    disp.async_dispatcher_send = _spy
    try:
        rig.coord._update_hvac_constraint(period)
    finally:
        disp.async_dispatcher_send = real
    return sent


def test_rate_plan_none_hvac_constraint_neutral_midpeak():
    rig = _Rig(_charger_only_cfg(energy_rate_plan_source="none"))
    try:
        rig.coord._hvac_constraint_mode = "coast"   # force a change-publish
        sent = _constraint_at(rig, "peak")
        assert sent, "constraint not published"
        c = sent[-1]
        assert (c.mode, c.setpoint_offset, c.max_runtime_minutes) == ("normal", 0.0, None)
        assert c.reason == "no rate plan configured"
    finally:
        rig.close()
    # Discriminator: the same house on a rate plan coasts at peak.
    rig = _Rig(_charger_only_cfg(energy_rate_plan_source="builtin_pec"))
    try:
        sent = _constraint_at(rig, "peak")
        assert sent and sent[-1].mode != "normal"
    finally:
        rig.close()


# ---------------------------------------------------------------------------
# D2 — rate-plan source resolution, engine choice, rate_file fail-closed
# ---------------------------------------------------------------------------

def test_rate_plan_source_resolution():
    assert ecst.resolve_rate_plan_source({}) == "legacy"
    assert ecst.resolve_rate_plan_source(None) == "legacy"
    assert ecst.resolve_rate_plan_source({"energy_rate_plan_source": ""}) == "legacy"
    assert ecst.resolve_rate_plan_source({"energy_rate_plan_source": "bogus"}) == "legacy"
    for v in ("legacy", "rate_file", "builtin_pec", "none"):
        assert ecst.resolve_rate_plan_source({"energy_rate_plan_source": v}) == v


def test_tou_file_enabled_for_source():
    f = ecst.tou_file_enabled_for_source
    assert f({}, True) is True
    assert f({}, False) is False
    assert f({"energy_rate_plan_source": "rate_file"}, False) is True
    assert f({"energy_rate_plan_source": "builtin_pec"}, True) is False
    assert f({"energy_rate_plan_source": "none"}, True) is False


def test_rate_plan_absent_key_is_legacy_golden():
    rig = _Rig(golden.madrone_entity_config())
    try:
        assert "energy_rate_plan_source" not in golden.madrone_entity_config()
        assert rig.coord.rate_plan_source == "legacy"
        assert rig.coord.evse_control_permitted is True
    finally:
        rig.close()


def test_rate_plan_rate_file_missing_fails_closed():
    """`rate_file` with an absent / rejected file ⇒ no rate-driven actuation
    (never PEC); with a loaded file ⇒ permitted. Engines are the real class
    in each loader state."""
    from custom_components.universal_room_automation.domain_coordinators.energy_tou import (
        TOURateEngine,
    )
    for status, permitted in (("absent", False), ("rejected", False)):
        rig = _Rig(_charger_only_cfg(energy_rate_plan_source="rate_file"),
                   tou_engine=TOURateEngine(file_status=status))
        try:
            assert rig.coord.evse_control_permitted is permitted, status
            assert rig.coord._ev._actuation_permitted is permitted
        finally:
            rig.close()
    loaded = golden._load_engine()
    assert loaded.file_status == "ok"
    rig = _Rig(_charger_only_cfg(energy_rate_plan_source="rate_file"),
               tou_engine=loaded)
    try:
        assert rig.coord.evse_control_permitted is True
    finally:
        rig.close()
    # legacy with an absent file is NOT fail-closed (PEC fallback, INV-3).
    rig = _Rig(_charger_only_cfg(), tou_engine=TOURateEngine(file_status="absent"))
    try:
        assert rig.coord.evse_control_permitted is True
    finally:
        rig.close()


# ---------------------------------------------------------------------------
# D2 — options flow default
# ---------------------------------------------------------------------------

def _flow_default(data: dict, options: dict) -> str:
    """The REAL options-flow default method on a shell (no filesystem: the
    shared rule is config-only)."""
    from custom_components.universal_room_automation import config_flow as cf
    shell = SimpleNamespace(
        _config_entry=SimpleNamespace(data=data, options=options),
    )
    flow_cls = next(
        v for v in vars(cf).values()
        if isinstance(v, type) and "_async_rate_plan_form_default" in vars(v)
    )
    return _run(flow_cls._async_rate_plan_form_default(shell))


# Orchestrator decision 2026-12-20: ONE rule for an absent key, shared by the
# runtime and the form. Oracle (literal, from the decision text):
#   battery configured -> legacy; else toggle on (default on) -> legacy;
#   else -> none.
_ABSENT_KEY_CASES = [
    ({"energy_battery_soc_entity": "sensor.soc",
      "energy_tou_rate_file_enabled": False}, "legacy"),      # battery branch
    ({"energy_tou_rate_file_enabled": True}, "legacy"),        # toggle branch
    ({}, "legacy"),                                            # toggle default on
    ({"energy_tou_rate_file_enabled": False}, "none"),         # neither
]


@pytest.mark.parametrize("cfg,want", _ABSENT_KEY_CASES)
def test_absent_key_rule_runtime_and_form_agree(cfg, want):
    assert ecst.rate_plan_source_for_absent_key(cfg) == want
    assert ecst.resolve_rate_plan_source(cfg) == want
    assert _flow_default({}, cfg) == want


def test_absent_key_unknown_stored_value_uses_the_rule():
    assert ecst.resolve_rate_plan_source(
        {"energy_rate_plan_source": "bogus",
         "energy_tou_rate_file_enabled": False}) == "none"


def test_options_flow_rate_plan_default_stored_value_wins():
    assert _flow_default(
        {}, {"energy_envoy_entity": "sensor.e",
             "energy_rate_plan_source": "builtin_pec"},
    ) == "builtin_pec"
    assert _flow_default({}, {"energy_rate_plan_source": "none"}) == "none"
    # A stored `rate_file` with the toggle off is not overridden by the rule.
    assert _flow_default({}, {"energy_rate_plan_source": "rate_file",
                              "energy_tou_rate_file_enabled": False}) == "rate_file"
    # Fix-up (Review B #1): a stored `none` meeting a battery shows legacy.
    assert _flow_default(
        {}, {"energy_envoy_entity": "sensor.e", "energy_rate_plan_source": "none"},
    ) == "legacy"


def test_absent_key_no_battery_toggle_off_runs_none_no_evse_commands():
    """Runtime: key absent + no battery + toggle off -> the EC runs `none`:
    a whole golden day sends no EVSE command and no battery command."""
    cfg = _charger_only_cfg()
    cfg.pop("energy_rate_plan_source", None)
    cfg["energy_tou_rate_file_enabled"] = False
    rig = _Rig(cfg)
    try:
        assert rig.coord.rate_plan_source == "none"
        assert rig.coord.evse_control_permitted is False
    finally:
        rig.close()
    rec = _run(golden.run_golden_day(entity_config=cfg))
    evse = [c for r in rec for c in r["calls"]
            if c[2].get("entity_id") in (EV_SW, EV_LIM)]
    assert evse == []


def test_absent_key_battery_runs_legacy():
    cfg = dict(golden.madrone_entity_config())
    cfg.pop("energy_rate_plan_source", None)
    cfg["energy_tou_rate_file_enabled"] = False
    rig = _Rig(cfg)
    try:
        assert rig.coord.rate_plan_source == "legacy"
        assert rig.coord.evse_control_permitted is True
    finally:
        rig.close()


def test_absent_key_toggle_on_no_battery_runs_legacy():
    cfg = _charger_only_cfg()
    cfg.pop("energy_rate_plan_source", None)
    cfg["energy_tou_rate_file_enabled"] = True
    rig = _Rig(cfg)
    try:
        assert rig.coord.rate_plan_source == "legacy"
        assert rig.coord.evse_control_permitted is True
    finally:
        rig.close()


def test_rate_plan_source_is_a_construction_key():
    """A change to the field must take the parent-reload path."""
    assert "energy_rate_plan_source" in ecst.EC_CONSTRUCTION_ENTITY_KEYS


# ---------------------------------------------------------------------------
# action-log kW fix
# ---------------------------------------------------------------------------

def test_actuation_log_evse_power_kw_normalised():
    """`_log_charger_actuation` reports a kW charger sensor in W (7.2 kW →
    "7200W", not "7W"). Drives the real method; reads the description the
    activity logger receives. A W sensor is the control case."""
    for state, attrs, want in (
        ("7.2", {"unit_of_measurement": "kW"}, "7200W"),
        ("7200", {"unit_of_measurement": "W"}, "7200W"),
        ("unavailable", {}, "unknown"),
    ):
        rig = _Rig(golden.madrone_entity_config())
        try:
            logged = []

            class _AL:
                async def log(self, **kw):
                    logged.append(kw)
            rig.hass.data["universal_room_automation"]["activity_logger"] = _AL()
            rig.hass.set_state(golden.EV_PW, state, attrs)
            rig.hass.set_state(EV_SW, "on")
            rig.coord._log_charger_actuation(
                "switch.turn_off", EV_SW,
                {"service": "switch.turn_off", "target": EV_SW},
            )
            _run(rig.drain())
            descs = [k["description"] for k in logged
                     if k.get("coordinator") == "energy_pool"]
            assert len(descs) == 1, logged
            assert f"power={want}" in descs[0] or want in descs[0], descs[0]
            if want == "7200W":
                assert "7W" not in descs[0].replace("7200W", "")
        finally:
            rig.close()


# ---------------------------------------------------------------------------
# D2b — Madrone golden day (INV-3)
# ---------------------------------------------------------------------------

def test_madrone_golden_day_byte_identical():
    rec = _run(golden.run_golden_day())
    assert rec == golden.load_golden()


# ---------------------------------------------------------------------------
# D2 — the real options step (show form + save)
# ---------------------------------------------------------------------------

def _energy_step(options: dict, user_input):
    import importlib
    baec = importlib.import_module("test_baec_config_flow_round_trip")
    cbcf = importlib.import_module("test_cycle_b_config_flow")
    flow = cbcf._make_options_flow(options=dict(options))
    flow.hass.data = {}
    with baec._ha_mocks_injected():
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(
                flow.async_step_coordinator_energy(user_input=user_input))
        finally:
            loop.close()


def _field_default(result, key):
    for k in result["data_schema"].schema:
        if str(k) == key:
            d = k.default
            return d() if callable(d) else d
    raise AssertionError(f"{key} not in schema")


def test_options_step_shows_rate_plan_field_with_default():
    # Bare install (no battery, toggle default ON) ⇒ legacy; toggle off ⇒ none.
    assert _field_default(_energy_step({}, None), "energy_rate_plan_source") == "legacy"
    assert _field_default(
        _energy_step({"energy_tou_rate_file_enabled": False}, None),
        "energy_rate_plan_source",
    ) == "none"
    # Envoy configured ⇒ legacy.
    assert _field_default(
        _energy_step({"energy_envoy_entity": "sensor.envoy_x"}, None),
        "energy_rate_plan_source",
    ) == "legacy"


def test_options_save_untouched_legacy_is_not_written():
    """INV-3: saving the Energy form on an install with no stored key and the
    default `legacy` leaves the key absent (no option change → no reload)."""
    res = _energy_step({"energy_envoy_entity": "sensor.envoy_x"},
                       {"energy_rate_plan_source": "legacy"})
    assert res["type"] == "create_entry", res
    assert "energy_rate_plan_source" not in res["data"]
    # A non-default choice on a battery house is written.
    res = _energy_step({"energy_reserve_soc_entity": "number.r"},
                       {"energy_rate_plan_source": "builtin_pec"})
    assert res["data"].get("energy_rate_plan_source") == "builtin_pec"
    # A stored legacy is kept as stored.
    res = _energy_step({"energy_rate_plan_source": "legacy"},
                       {"energy_rate_plan_source": "legacy"})
    assert res["data"].get("energy_rate_plan_source") == "legacy"


def test_options_save_untouched_none_default_not_written_on_bare_house():
    """Fix-up (Review A #3) + absent-key rule: with the toggle off and no
    battery the default shown is `none`, which IS what the runtime runs, so
    saving it untouched writes nothing and changes nothing. On a bare house
    with the toggle on (default) the default is `legacy`, so an explicit
    `none` differs from it and IS written (the Wigton case)."""
    off = {"energy_tou_rate_file_enabled": False}
    assert _field_default(_energy_step(off, None), "energy_rate_plan_source") == "none"
    res = _energy_step(off, {"energy_rate_plan_source": "none"})
    assert res["type"] == "create_entry", res
    assert "energy_rate_plan_source" not in res["data"]
    assert ecst.resolve_rate_plan_source(res["data"]) == "none"
    res = _energy_step({}, {"energy_rate_plan_source": "none"})
    assert res["data"].get("energy_rate_plan_source") == "none"
    res = _energy_step({}, {"energy_rate_plan_source": "builtin_pec"})
    assert res["data"].get("energy_rate_plan_source") == "builtin_pec"
    # Once a value is stored, an equal-to-default submit is kept as written.
    res = _energy_step({"energy_rate_plan_source": "rate_file"},
                       {"energy_rate_plan_source": "none"})
    assert res["data"].get("energy_rate_plan_source") == "none"


def test_options_save_rejects_none_with_battery():
    """Fix-up (Review B #1): `none` with a battery configured is a form error
    (plain-words text), not a save. Battery via a widened presence key
    (storage mode) proves the check uses `battery_configured_from`.
    Discriminator: the same `none` on a house with a stored non-default
    value and no battery saves."""
    for battery in ({"energy_reserve_soc_entity": "number.r"},
                    {"energy_storage_mode_entity": "select.sm"}):
        res = _energy_step(battery, {"energy_rate_plan_source": "none"})
        assert res["type"] == "form", res
        assert res["errors"].get("energy_rate_plan_source") == (
            "rate_plan_none_with_battery"), res["errors"]
    res = _energy_step({"energy_rate_plan_source": "builtin_pec"},
                       {"energy_rate_plan_source": "none"})
    assert res["type"] == "create_entry", res
    assert res["data"].get("energy_rate_plan_source") == "none"


def test_rate_plan_none_error_text_is_plain_words():
    import json
    import pathlib
    root = pathlib.Path(ecst.__file__).resolve().parents[1]
    want = ("A home battery needs a rate plan. Choose your rate file or the "
            "built-in plan.")
    for rel in ("strings.json", "translations/en.json"):
        data = json.loads((root / rel).read_text())
        # Same home as every other Energy-step error (step-level block).
        errs = data["options"]["step"]["coordinator_energy"]["error"]
        assert errs["rate_plan_none_with_battery"] == want, rel


# ---------------------------------------------------------------------------
# TOU period sensor attributes
# ---------------------------------------------------------------------------

def test_tou_period_sensor_exposes_profile_attributes():
    from custom_components.universal_room_automation import sensor as sensor_mod
    rig = _Rig(_charger_only_cfg(energy_rate_plan_source="none"))
    try:
        ent = sensor_mod.EnergyTOUPeriodSensor.__new__(sensor_mod.EnergyTOUPeriodSensor)
        ent.hass = SimpleNamespace(data={"universal_room_automation": {
            "coordinator_manager": SimpleNamespace(coordinators={"energy": rig.coord}),
        }})
        attrs = ent.extra_state_attributes
        assert attrs["rate_plan_source"] == "none"
        assert attrs["evse_control_permitted"] is False
        assert attrs["battery_configured"] is False
    finally:
        rig.close()


# ===========================================================================
# FIX-UP PASS (reviews A/B/C, 2026-12-20)
# ===========================================================================

PLUG = "switch.fixup_plug"


def _rig_none(**kw):
    return _Rig(_charger_only_cfg(energy_rate_plan_source="none"), **kw)


# --- item 1: `none` is not valid with a battery (runtime defence) ----------

def test_rate_plan_none_with_battery_resolves_legacy(caplog):
    """Stored `none` + a configured battery ⇒ the EC runs `legacy` (actuation
    permitted, the file toggle honoured) and logs ONE warning per EC
    construction. Discriminator: `none` without a battery stays `none`."""
    import logging
    cfg = dict(golden.madrone_entity_config(), energy_rate_plan_source="none")
    with caplog.at_level(logging.WARNING):
        rig = _Rig(cfg)
    try:
        assert rig.coord.rate_plan_source == "legacy"
        assert rig.coord.evse_control_permitted is True
        assert rig.coord._ev._actuation_permitted is True
    finally:
        rig.close()
    warns = [r for r in caplog.records
             if "rate plan 'none' is stored but a home battery" in r.getMessage()]
    assert len(warns) == 1
    assert ecst.tou_file_enabled_for_source(cfg, True) is True
    assert ecst.resolve_rate_plan_source(cfg) == "legacy"
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        rig = _rig_none()
    try:
        assert rig.coord.rate_plan_source == "none"
        assert rig.coord.evse_control_permitted is False
    finally:
        rig.close()
    assert not [r for r in caplog.records
                if "home battery is configured" in r.getMessage()]


# --- item 2: one-time discharge of URA's own holds -------------------------

_EV_OWN_SETS = ("_paused_by_us", "_paused_by_grid_cap", "_paused_by_battery_drain",
                "_paused_by_fill_priority", "_paused_by_arbitrage",
                "_paused_by_blind_window", "_paused_by_dp")


@pytest.mark.parametrize("attr", _EV_OWN_SETS)
def test_no_rate_plan_releases_own_evse_hold_once(attr):
    rig = _rig_none()
    try:
        rig.hass.set_state(EV_SW, "off")
        getattr(rig.coord._ev, attr).add("garage_a")
        sent = _run(rig.coord._release_own_holds_for_no_rate_plan())
        assert rig.calls == [("switch", "turn_on", {"entity_id": EV_SW})]
        assert sent == [EV_SW]
        assert not getattr(rig.coord._ev, attr)
        # Second tick: nothing held → nothing sent (ONE compensating call).
        rig.calls.clear()
        _run(rig.coord._release_own_holds_for_no_rate_plan())
        assert rig.calls == []
    finally:
        rig.close()


def test_own_release_never_fires_when_actuation_permitted():
    """Madrone shape (legacy): the helper is inert and keeps the hold."""
    rig = _Rig(golden.madrone_entity_config())
    try:
        rig.hass.set_state(EV_SW, "off")
        rig.coord._ev._paused_by_us.add("garage_a")
        assert _run(rig.coord._release_own_holds_for_no_rate_plan()) == []
        assert rig.calls == []
        assert rig.coord._ev._paused_by_us == {"garage_a"}
    finally:
        rig.close()


def test_own_release_skips_on_charger_and_load_shed_peer():
    rig = _rig_none()
    try:
        # Already ON: bookkeeping cleared, no command.
        rig.hass.set_state(EV_SW, "on")
        rig.coord._ev._paused_by_us.add("garage_a")
        _run(rig.coord._release_own_holds_for_no_rate_plan())
        assert rig.calls == [] and not rig.coord._ev._paused_by_us
        # Load shed also holds it: left to the load-shed release.
        rig.hass.set_state(EV_SW, "off")
        rig.coord._ev._paused_by_us.add("garage_a")
        rig.coord._ev._paused_by_load_shed.add("garage_a")
        _run(rig.coord._release_own_holds_for_no_rate_plan())
        assert rig.calls == []
        assert not rig.coord._ev._paused_by_us
        assert rig.coord._ev._paused_by_load_shed == {"garage_a"}
    finally:
        rig.close()


def test_own_release_skipped_in_observation_mode():
    rig = _rig_none()
    try:
        rig.hass.set_state(EV_SW, "off")
        rig.coord._ev._paused_by_us.add("garage_a")
        rig.coord._observation_mode = True
        _run(rig.coord._release_own_holds_for_no_rate_plan())
        assert rig.calls == []
        assert rig.coord._ev._paused_by_us == {"garage_a"}
    finally:
        rig.close()


@pytest.mark.parametrize("attr", ("_paused_by_us", "_paused_by_battery_drain",
                                  "_paused_by_fill_priority"))
def test_no_rate_plan_releases_own_plug_hold_once(attr):
    rig = _rig_none(smart_plug_entities=[PLUG])
    try:
        rig.hass.set_state(PLUG, "off")
        getattr(rig.coord._smart_plugs, attr).add(PLUG)
        sent = _run(rig.coord._release_own_holds_for_no_rate_plan())
        assert rig.calls == [("switch", "turn_on", {"entity_id": PLUG})]
        assert sent == [PLUG]
        assert not getattr(rig.coord._smart_plugs, attr)
        rig.calls.clear()
        _run(rig.coord._release_own_holds_for_no_rate_plan())
        assert rig.calls == []
    finally:
        rig.close()


def test_no_rate_plan_restores_solar_follow_throttle_once():
    """A saved pre-throttle value is written back once (raw — `_write_amps`
    stays closed); a touched bay below the sanity floor goes to the restore
    amps (48); bookkeeping is dropped."""
    rig = _rig_none()
    try:
        sf = rig.coord._solar_follow
        sf._original_amps = {"garage_a": 32.0}
        _run(rig.coord._release_own_holds_for_no_rate_plan())
        assert rig.calls == [("number", "set_value", {"entity_id": EV_LIM, "value": 32.0})]
        assert sf._original_amps == {}
        rig.calls.clear()
        _run(rig.coord._release_own_holds_for_no_rate_plan())
        assert rig.calls == []
        # Touched bay left at 6 A (below the 8 A-ish sanity floor).
        rig.hass.set_state(EV_LIM, "6")
        sf._touched = {"garage_a"}
        _run(sf.release_own_limits_no_rate_plan())
        assert rig.calls == [("number", "set_value", {"entity_id": EV_LIM, "value": 48.0})]
        assert sf._touched == set()
        # The rate-driven write path is still closed.
        rig.calls.clear()
        _run(sf._write_amps(EV_LIM, 20))
        assert rig.calls == []
    finally:
        rig.close()


def test_solar_follow_tick_releases_own_throttle_under_none():
    """Wire-in anchor for the call inside `SolarFollowController._tick_body`
    (the restore pass must never run under `none`: it would pop the saved
    value as "done" while the dropped write left the bay throttled)."""
    rig = _rig_none()
    try:
        sf = rig.coord._solar_follow
        sf._did_boot_reconcile = True
        sf._original_amps = {"garage_a": 40.0}
        _run(sf._tick())
        assert rig.calls == [("number", "set_value", {"entity_id": EV_LIM, "value": 40.0})]
        assert sf._original_amps == {}
    finally:
        rig.close()


def test_decision_tick_releases_db_restored_pause_under_none():
    """Wire-in anchor for the call in the decision tick: a real day under
    `none` with a DB-restored `_paused_by_us` (charger off) sends exactly ONE
    turn_on to slot A, on the first tick, and nothing else ever. The same
    seed at Madrone (legacy, 00:00 off-peak) never sends this first-tick
    turn_on from the release helper."""
    def _seed(coord, hass):
        hass.set_state(EV_SW, "off")
        coord._ev._paused_by_us.add("garage_a")
    rec = _run(golden.run_golden_day(
        entity_config=_charger_only_cfg(energy_rate_plan_source="none"),
        seed=_seed))
    slot_a = [(r["t"], c) for r in rec for c in r["calls"]
              if c[2].get("entity_id") in (EV_SW, EV_LIM)]
    assert slot_a == [("00:00", ["switch", "turn_on", {"entity_id": EV_SW}])]


# --- item 3: load shedding is gated under `none` ---------------------------

def _shed_ready(rig):
    c = rig.coord
    c._load_shedding_enabled = True
    c._load_shedding_sustained_minutes = 5
    c._get_effective_shedding_threshold = lambda: 1.0
    c._battery._effective_import_kw = lambda: (20.0, 20.0, 0.0)
    rig.hass.set_state("number.pool_speed", "75")
    c._pool._speed_entity = "number.pool_speed"
    return c


def test_load_shedding_never_sheds_under_none():
    """Sustained import over threshold at peak: a rate-plan house sheds the
    pool (discriminator); a `none` house sheds nothing and books nothing."""
    rig = _Rig(_charger_only_cfg(energy_rate_plan_source="builtin_pec"))
    try:
        c = _shed_ready(rig)
        c._update_load_shedding("peak")
        _run(rig.drain())
        assert c._load_shedding_active_level >= 1
        assert any(x[:2] == ("number", "set_value")
                   and x[2]["entity_id"] == "number.pool_speed"
                   for x in rig.calls), rig.calls
    finally:
        rig.close()
    rig = _rig_none()
    try:
        c = _shed_ready(rig)
        for _ in range(3):
            c._update_load_shedding("peak")
        _run(rig.drain())
        assert c._load_shedding_active_level == 0
        assert rig.calls == []
        assert not c._ev._paused_by_load_shed
    finally:
        rig.close()


def test_load_shedding_releases_active_tiers_under_none():
    """A shed restored from the DB (pool reduced + EV shed while on) is
    released FIRST through the existing restore path; the EV turn_on is
    URA's own release and gets past the backstop."""
    rig = _rig_none()
    try:
        c = _shed_ready(rig)
        from custom_components.universal_room_automation.domain_coordinators.energy_pool import (
            POOL_REDUCED_SPEED,
        )
        rig.hass.set_state("number.pool_speed", str(POOL_REDUCED_SPEED))
        c._pool._original_speed = 75
        rig.hass.set_state(EV_SW, "off")
        c._ev._paused_by_load_shed.add("garage_a")
        c._ev._load_shed_was_on_at_shed["garage_a"] = True
        c._load_shedding_active_level = 2           # pool + ev
        c._update_load_shedding("peak")
        _run(rig.drain())
        assert c._load_shedding_active_level == 0
        assert ("switch", "turn_on", {"entity_id": EV_SW}) in rig.calls
        assert ("number", "set_value", {"entity_id": "number.pool_speed",
                                        "value": 75}) in rig.calls
        assert not c._ev._paused_by_load_shed
        n = len(rig.calls)
        c._update_load_shedding("peak")
        _run(rig.drain())
        assert len(rig.calls) == n
    finally:
        rig.close()


# --- item 5: cloud settings-lag page gated without a battery ---------------

def test_cloud_settings_lag_page_gated_without_battery():
    from datetime import timedelta
    from homeassistant.util import dt as _dt
    for configured, want in ((True, 1), (False, 0)):
        rig = _Rig(golden.madrone_entity_config())
        try:
            b = rig.coord._battery
            b._battery_configured = configured
            b._cloud_lag_alert_s = 60
            b._read_cloud_settings_max_age_s = lambda now=None: 10_000.0
            fired = []
            b._fire_d2_nm = lambda **kw: fired.append(kw.get("title"))
            t0 = _dt.utcnow()
            b._evaluate_cloud_settings_lag(now=t0)
            b._evaluate_cloud_settings_lag(now=t0 + timedelta(minutes=30))
            assert len(fired) == want, (configured, fired)
        finally:
            rig.close()


# --- item 7a: backstop drops a smart-plug command under `none` -------------

def test_rate_plan_none_backstop_drops_plug_command():
    rig = _Rig(golden.madrone_entity_config(), smart_plug_entities=[PLUG])
    try:
        c = rig.coord
        c._rate_plan_none = True
        for svc in ("switch.turn_off", "switch.turn_on"):
            _run(c._execute_service_action({"service": svc, "target": PLUG}))
        assert rig.calls == []
        c._rate_plan_none = False
        _run(c._execute_service_action({"service": "switch.turn_off", "target": PLUG}))
        assert rig.calls == [("switch", "turn_off", {"entity_id": PLUG})]
    finally:
        rig.close()


# --- item 7b: battery backstop over every entity-map write key -------------

_BATTERY_WRITE_KEYS = {
    "energy_storage_mode_entity": "select.fx_storage_mode",
    "energy_reserve_soc_entity": "number.fx_reserve",
    "energy_grid_enabled_entity": "switch.fx_grid_enabled",
    "energy_charge_from_grid_entity": "switch.fx_charge_from_grid",
    "energy_cloud_reserve_oracle_entity": "number.fx_cloud_reserve",
    "energy_cloud_charge_from_grid_oracle_entity": "switch.fx_cloud_cfg",
    "energy_cloud_storage_mode_oracle_entity": "select.fx_cloud_storage_mode",
}


@pytest.mark.parametrize("conf_key", sorted(_BATTERY_WRITE_KEYS))
def test_battery_not_configured_backstop_drops_every_battery_key(conf_key):
    eid = _BATTERY_WRITE_KEYS[conf_key]
    rig = _Rig(dict(golden.madrone_entity_config(), **_BATTERY_WRITE_KEYS))
    try:
        c = rig.coord
        spec = {"service": "switch.turn_on", "target": eid}
        c._battery_configured = False
        _run(c._execute_service_action(dict(spec)))
        assert rig.calls == [], conf_key
        c._battery_configured = True
        _run(c._execute_service_action(dict(spec)))
        assert rig.calls == [("switch", "turn_on", {"entity_id": eid})]
    finally:
        rig.close()


def test_dispatch_own_release_is_narrow():
    """The explicit bypass carries only release services and never a battery
    entity: a turn_off to an EVSE under `none`, and a reserve write with no
    battery, still hit the backstop. A turn_on to the EVSE goes out."""
    rig = _Rig(golden.madrone_entity_config())
    try:
        c = rig.coord
        c._rate_plan_none = True
        c._battery_configured = False
        assert _run(c._dispatch_own_release(
            {"service": "switch.turn_off", "target": EV_SW}, reason="t")) is False
        assert _run(c._dispatch_own_release(
            {"service": "number.set_value", "target": RESERVE,
             "data": {"value": 10}}, reason="t")) is False
        assert rig.calls == []
        assert _run(c._dispatch_own_release(
            {"service": "switch.turn_on", "target": EV_SW}, reason="t")) is True
        assert rig.calls == [("switch", "turn_on", {"entity_id": EV_SW})]
    finally:
        rig.close()


def test_solar_follow_release_inert_when_actuation_permitted():
    """Madrone shape: the solar-follow release never writes and keeps the
    saved value for the normal restore pass."""
    rig = _Rig(golden.madrone_entity_config())
    try:
        sf = rig.coord._solar_follow
        sf._original_amps = {"garage_a": 32.0}
        assert _run(sf.release_own_limits_no_rate_plan()) == []
        assert rig.calls == []
        assert sf._original_amps == {"garage_a": 32.0}
    finally:
        rig.close()


def test_solar_follow_tick_under_none_keeps_failed_release_for_retry():
    """The early return after the release matters: when the release write
    fails, the saved value must stay for the next tick. Running on into the
    normal restore pass would 'restore' through the closed write path and
    drop the bookkeeping, stranding the bay throttled."""
    rig = _rig_none()
    try:
        async def _boom(*a, **k):
            raise RuntimeError("charger offline")
        rig.hass.services = SimpleNamespace(async_call=_boom)
        sf = rig.coord._solar_follow
        sf._did_boot_reconcile = True
        sf._original_amps = {"garage_a": 40.0}
        _run(sf._tick())
        assert sf._original_amps == {"garage_a": 40.0}
    finally:
        rig.close()


# ===========================================================================
# FIX-UP 2 (focused review of 9380195a2..7d89ca225)
# ===========================================================================

def _battery_failed_closed_rig(**kw):
    """A battery house on `rate_file` whose file was rejected at EC
    construction: `_rate_plan_none` True while the battery strategy runs."""
    from custom_components.universal_room_automation.domain_coordinators.energy_tou import (
        TOURateEngine,
    )
    rig = _Rig(dict(golden.madrone_entity_config(),
                    energy_rate_plan_source="rate_file"),
               tou_engine=TOURateEngine(file_status="rejected"), **kw)
    assert rig.coord._rate_plan_none is True
    assert rig.coord._battery_configured is True
    return rig


@pytest.mark.parametrize("attr", _EV_OWN_SETS)
def test_own_release_never_at_battery_house_failed_closed(attr):
    """HIGH: a restored arbitrage / drain / fill / blind-window / DP hold at
    a battery house whose rate file failed closed is NOT released raw (that
    is the mid-grid-charge breaker case); the hold stays."""
    rig = _battery_failed_closed_rig()
    try:
        rig.hass.set_state(EV_SW, "off")
        getattr(rig.coord._ev, attr).add("garage_a")
        assert _run(rig.coord._release_own_holds_for_no_rate_plan()) == []
        assert rig.calls == []
        assert getattr(rig.coord._ev, attr) == {"garage_a"}
    finally:
        rig.close()


def test_decision_tick_battery_failed_closed_never_releases_arbitrage_hold():
    """Through the real decision tick (wire-in): restored `_paused_by_arbitrage`
    at the failed-closed battery house -> no turn_on to slot A all day."""
    from custom_components.universal_room_automation.domain_coordinators.energy_tou import (
        TOURateEngine,
    )

    def _seed(coord, hass):
        hass.set_state(EV_SW, "off")
        coord._ev._paused_by_arbitrage.add("garage_a")

    rec = _run(golden.run_golden_day(
        entity_config=dict(golden.madrone_entity_config(),
                           energy_rate_plan_source="rate_file"),
        tou_engine=TOURateEngine(file_status="rejected"), seed=_seed))
    on = [c for r in rec for c in r["calls"]
          if c[:2] == ["switch", "turn_on"] and c[2].get("entity_id") == EV_SW]
    assert on == []


def test_solar_follow_release_never_at_battery_house_failed_closed():
    rig = _battery_failed_closed_rig()
    try:
        sf = rig.coord._solar_follow
        assert sf._battery_configured is True
        sf._original_amps = {"garage_a": 32.0}
        assert _run(sf.release_own_limits_no_rate_plan()) == []
        assert rig.calls == []
        assert sf._original_amps == {"garage_a": 32.0}
    finally:
        rig.close()


def test_load_shed_battery_house_failed_closed_no_own_release():
    """At the failed-closed battery house the `none` load-shed branch does
    not run: an active EV shed is NOT turned back on raw (the backstop still
    drops EVSE commands on the normal path)."""
    rig = _battery_failed_closed_rig()
    try:
        c = _shed_ready(rig)
        rig.hass.set_state(EV_SW, "off")
        c._ev._paused_by_load_shed.add("garage_a")
        c._ev._load_shed_was_on_at_shed["garage_a"] = True
        c._load_shedding_active_level = 2
        c._update_load_shedding("off_peak")
        _run(rig.drain())
        assert ("switch", "turn_on", {"entity_id": EV_SW}) not in rig.calls
    finally:
        rig.close()


def test_failed_ev_release_is_retried_next_tick():
    rig = _rig_none()
    try:
        rig.hass.set_state(EV_SW, "off")
        rig.coord._ev._paused_by_us.add("garage_a")
        good = rig.hass.services.async_call

        async def _boom(*a, **k):
            raise RuntimeError("offline")
        rig.hass.services = SimpleNamespace(async_call=_boom)
        assert _run(rig.coord._release_own_holds_for_no_rate_plan()) == []
        assert rig.coord._ev._paused_by_us == {"garage_a"}
        rig.hass.services = SimpleNamespace(async_call=good)
        assert _run(rig.coord._release_own_holds_for_no_rate_plan()) == [EV_SW]
        assert not rig.coord._ev._paused_by_us
    finally:
        rig.close()


def test_failed_plug_release_is_retried_next_tick():
    rig = _rig_none(smart_plug_entities=[PLUG])
    try:
        rig.hass.set_state(PLUG, "off")
        rig.coord._smart_plugs._paused_by_us.add(PLUG)
        good = rig.hass.services.async_call

        async def _boom(*a, **k):
            raise RuntimeError("offline")
        rig.hass.services = SimpleNamespace(async_call=_boom)
        _run(rig.coord._release_own_holds_for_no_rate_plan())
        assert rig.coord._smart_plugs._paused_by_us == {PLUG}
        rig.hass.services = SimpleNamespace(async_call=good)
        assert _run(rig.coord._release_own_holds_for_no_rate_plan()) == [PLUG]
        assert not rig.coord._smart_plugs._paused_by_us
    finally:
        rig.close()


def test_hazard_shed_held_under_none_then_released():
    """A critical safety-hazard shed at a battery-absent `none` house is held
    (the next ticks do not undo it), and released through the restore path
    once the hold window (1800 s, literal) has passed."""
    import time as _t
    rig = _rig_none()
    try:
        c = _shed_ready(rig)
        c._get_signal_config = lambda key, default=False: True
        c._pool._original_speed = None
        c._handle_safety_hazard({"severity": "critical", "hazard_type": "fire"})
        _run(rig.drain())
        top = c._load_shedding_active_level
        assert top == 4
        assert any(x[2].get("entity_id") == "number.pool_speed" for x in rig.calls)
        rig.calls.clear()
        for _ in range(3):
            c._update_load_shedding("off_peak")
        _run(rig.drain())
        assert c._load_shedding_active_level == top
        assert rig.calls == []
        from custom_components.universal_room_automation.domain_coordinators.energy_pool import (
            POOL_REDUCED_SPEED,
        )
        rig.hass.set_state("number.pool_speed", str(POOL_REDUCED_SPEED))
        c._hazard_shed_at = _t.monotonic() - 1801
        c._update_load_shedding("off_peak")
        _run(rig.drain())
        assert c._load_shedding_active_level == 0
        assert any(x[2].get("entity_id") == "number.pool_speed" for x in rig.calls)
    finally:
        rig.close()


def test_hazard_hold_boundary_literal():
    import time as _t
    rig = _rig_none()
    try:
        c = rig.coord
        c._hazard_shed_at = _t.monotonic() - 1799
        assert c._hazard_shed_held_no_rate_plan() is True
        c._hazard_shed_at = _t.monotonic() - 1801
        assert c._hazard_shed_held_no_rate_plan() is False
        assert c._hazard_shed_at is None
    finally:
        rig.close()


def test_options_save_toggle_on_to_off_keeps_submitted_legacy():
    """Form showed `legacy` (toggle on, absent key). The operator turns the
    toggle OFF and keeps `legacy` in the same save: post-save the absent key
    would be `none`, so `legacy` is WRITTEN (runtime = what was submitted)."""
    assert _field_default(_energy_step({}, None), "energy_rate_plan_source") == "legacy"
    res = _energy_step({}, {"energy_rate_plan_source": "legacy",
                            "energy_tou_rate_file_enabled": False})
    assert res["type"] == "create_entry", res
    assert res["data"].get("energy_rate_plan_source") == "legacy"
    assert ecst.resolve_rate_plan_source(res["data"]) == "legacy"


def test_options_save_toggle_off_to_on_keeps_submitted_none():
    """Form showed `none` (toggle off). The operator turns the toggle ON and
    keeps `none`: post-save the absent key would be `legacy`, so `none` is
    WRITTEN."""
    off = {"energy_tou_rate_file_enabled": False}
    assert _field_default(_energy_step(off, None), "energy_rate_plan_source") == "none"
    res = _energy_step(off, {"energy_rate_plan_source": "none",
                             "energy_tou_rate_file_enabled": True})
    assert res["type"] == "create_entry", res
    assert res["data"].get("energy_rate_plan_source") == "none"
    assert ecst.resolve_rate_plan_source(res["data"]) == "none"


def test_own_release_inert_at_no_battery_house_with_rate_plan():
    """The `none` guard alone (battery absent, `builtin_pec` = actuation
    permitted): no EV / plug release and no solar-follow write; holds stay
    for their own owners."""
    rig = _Rig(_charger_only_cfg(energy_rate_plan_source="builtin_pec"),
               smart_plug_entities=[PLUG])
    try:
        c = rig.coord
        assert c._battery_configured is False and c._rate_plan_none is False
        rig.hass.set_state(EV_SW, "off")
        rig.hass.set_state(PLUG, "off")
        c._ev._paused_by_us.add("garage_a")
        c._smart_plugs._paused_by_us.add(PLUG)
        c._solar_follow._original_amps = {"garage_a": 32.0}
        assert _run(c._release_own_holds_for_no_rate_plan()) == []
        assert _run(c._solar_follow.release_own_limits_no_rate_plan()) == []
        assert rig.calls == []
        assert c._ev._paused_by_us == {"garage_a"}
        assert c._smart_plugs._paused_by_us == {PLUG}
        assert c._solar_follow._original_amps == {"garage_a": 32.0}
    finally:
        rig.close()
