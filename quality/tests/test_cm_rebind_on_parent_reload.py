"""EC-SWITCH-RESTORE-ON-RELOAD-1 (option B): CM entities rebind after a parent reload.

PLANNING_cm_entity_restore_on_parent_reload.md. Every test here sets up the
REAL integration + Coordinator Manager entries on a real HA core (real
``async_setup_entry`` / ``async_unload_entry``, real platforms, real
``hass.config_entries.async_reload``) and drives real parent reloads.

D0 (fail closed, #62): the CM entry's switch/number/select/time entities are
enumerated from the ENTITY REGISTRY. Each is set to a non-default value through
its HA service; the coordinator/hass.data attributes that change ARE the
mapping (observed, not hand-copied). Each entity must land in exactly one of:
COORD (a coordinator attribute moved), OPTIONS (it wrote CM/parent options, the
coordinator re-reads them at setup), or the reasoned EXCLUSIONS table. Anything
else fails the test.
"""
from __future__ import annotations

import asyncio
import importlib
import re
from datetime import timedelta
from enum import Enum
from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import CoreState
from homeassistant.util import dt as dt_util

from test_sc_garage_lockout_real_ha import _real_core_globals, hass  # noqa: F401

import custom_components.universal_room_automation as ura
from custom_components.universal_room_automation import cm_rebind
from custom_components.universal_room_automation.const import COORDINATOR_ENABLED_KEYS

DOMAIN = "universal_room_automation"
_PKG = "custom_components.universal_room_automation"


@pytest.fixture(autouse=True, scope="module")
def _real_ura_package():
    """Some sibling files install a stub package under the real name
    (e.g. test_envoy_boot_decoupling). Use the REAL package for this module
    and restore sys.modules exactly afterwards (scoped, no permanent surgery)."""
    import sys

    global ura, cm_rebind
    saved = {k: v for k, v in sys.modules.items() if k == _PKG or k.startswith(_PKG + ".")}
    swapped = not hasattr(sys.modules.get(_PKG), "async_unload_entry")
    if swapped:
        for k in saved:
            del sys.modules[k]
    ura = importlib.import_module(_PKG)
    cm_rebind = importlib.import_module(_PKG + ".cm_rebind")
    try:
        yield
    finally:
        if swapped:
            for k in [k for k in sys.modules if k == _PKG or k.startswith(_PKG + ".")]:
                del sys.modules[k]
            sys.modules.update(saved)


_PLATFORMS = ("sensor", "binary_sensor", "switch", "button", "number", "select", "time", "config_flow")
_SETTABLE = ("switch", "number", "select", "time")

# Reasoned exclusions (unique_id -> why it is not set in the matrix).
EXCLUSIONS: dict[str, str] = {
    **{
        f"{DOMAIN}_{cid}_coordinator_enabled": "structural: decides which coordinators run (options-owned; a toggle reloads)"
        for cid in COORDINATOR_ENABLED_KEYS
    },
    f"{DOMAIN}_cm_house_state_override": "transient operator override; plan §12 (must not be re-asserted)",
    f"{DOMAIN}_house_state_override": "transient operator override; plan §12 (must not be re-asserted)",
    f"{DOMAIN}_presence_house_state_override": "transient operator override; plan §12 (must not be re-asserted)",
    f"{DOMAIN}_egress_identity_face_failsafe_drill": "drill; plan §12 (persisting it is wrong)",
    f"{DOMAIN}_memory_nm_conditioning": "entity is the source of truth (consumers read the entity); no coordinator copy",
    f"{DOMAIN}_show_setup_page": "display-only (v9 Setup tab visibility); the entity is the source of truth, no coordinator copy",
}

# Keys an entity moves that are bookkeeping, not its value (never compared).
IGNORED_KEYS: dict[str, str] = {
    "hvac._s10_records_gen": "S10 record generation counter; restarts at 0 on every new HVACCoordinator",
    "cm.options[hvac_temp_arrester_override_was_active]": "restart marker; read and cleared by "
    "HVACCoordinator._settle_tao_restart_marker at boot by design",
}

# HISTORICAL (build ee8e8c6ce, before the snapshot): measured with option B alone, these lose their
# value across a parent reload even WITH the CM rebind. Mechanism: between the
# new coordinators starting and the CM rebind, these switches write state
# reading the NEW coordinator's default (is_on reads the coordinator live), and
# HA's restore cache stores hass.states at entity removal
# (homeassistant/helpers/restore_state.py:251-266), so the rebind restores the
# polluted default. See the plan amendment request in the build report.
B_RESIDUAL = frozenset({
    "switch.ura_energy_coordinator_battery_aware_ev_charging",
    "switch.ura_energy_coordinator_energy_saver_pre_cool",
    "switch.ura_energy_coordinator_evse_solar_aware_charging",
    "switch.ura_energy_coordinator_evse_tou_management",
    "switch.ura_energy_coordinator_grid_arbitrage",
    "switch.ura_energy_coordinator_grid_import_cap",
    "switch.ura_energy_coordinator_load_shedding",
    "switch.ura_energy_coordinator_occupancy_weighted_prediction",
    "switch.ura_energy_coordinator_smart_battery_fill",
    "switch.ura_energy_coordinator_summer_peak_export",
})

_ISO = re.compile(r"^\d{4}-\d\d-\d\dT")


# --------------------------------------------------------------------------
# Real-setup harness
# --------------------------------------------------------------------------


class _Env:
    def __init__(self, hass, parent, cm, log):
        self.hass, self.parent, self.cm, self.log = hass, parent, cm, log

    def setups(self, kind):
        return [x for x in self.log if x[0] == kind]


async def _setup_env(hass, *, cm_options=None):
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry, MockModule, mock_integration, mock_platform,
    )

    await dr.async_load(hass)
    await er.async_load(hass)
    log: list[tuple] = []

    async def _setup(h, entry):
        et = entry.data.get("entry_type")
        parent_state = None
        for ce in h.config_entries.async_entries(DOMAIN):
            if ce.data.get("entry_type") == "integration":
                parent_state = ce.state
        log.append((et, parent_state))
        return await ura.async_setup_entry(h, entry)

    mock_integration(hass, MockModule(
        DOMAIN, async_setup_entry=_setup, async_unload_entry=ura.async_unload_entry,
    ))
    for p in _PLATFORMS:
        mock_platform(hass, f"{DOMAIN}.{p}", importlib.import_module(
            f"custom_components.universal_room_automation.{p}"))
    parent = MockConfigEntry(
        domain=DOMAIN, title="URA",
        data={"entry_type": "integration", "domain_coordinators_enabled": True},
    )
    parent.add_to_hass(hass)
    cm = MockConfigEntry(
        domain=DOMAIN, title="CM",
        data={"entry_type": "coordinator_manager", "integration_entry_id": parent.entry_id},
        options=cm_options if cm_options is not None else {
            "energy_coordinator_enabled": True,
            "hvac_coordinator_enabled": True,
            "notification_manager_enabled": True,
        },
    )
    cm.add_to_hass(hass)
    assert await hass.config_entries.async_setup(parent.entry_id)
    await hass.async_block_till_done()
    return _Env(hass, parent, cm, log)


async def _teardown(env):
    h = env.hass
    unsub = h.data.get(DOMAIN, {}).pop("_cm_rebind_deadline_unsub", None)
    if unsub is not None:
        unsub()
    for e in (env.cm, env.parent):
        if e.state is ConfigEntryState.LOADED:
            await h.config_entries.async_unload(e.entry_id)
    await h.async_block_till_done()


def _ec(hass):
    return hass.data[DOMAIN]["coordinator_manager"].coordinators["energy"]


_LINGER = [
    pytest.mark.parametrize("expected_lingering_tasks", [True]),
    pytest.mark.parametrize("expected_lingering_timers", [True]),
    pytest.mark.asyncio,
]


def _real(f):
    for m in reversed(_LINGER):
        f = m(f)
    return f


# --------------------------------------------------------------------------
# D0 matrix
# --------------------------------------------------------------------------


def _walk(obj, prefix, out, depth, seen):
    if id(obj) in seen or depth > 3:
        return
    seen.add(id(obj))
    d = getattr(obj, "__dict__", None)
    if not isinstance(d, dict):
        return
    for k, v in list(d.items()):
        if k == "hass":
            continue
        p = f"{prefix}.{k}"
        if isinstance(v, Enum):
            out[p] = v.value
        elif isinstance(v, (bool, int, float, str)) or v is None:
            out[p] = v
        elif isinstance(v, dict):
            for kk, vv in list(v.items())[:50]:
                if isinstance(vv, (bool, int, float, str)):
                    out[f"{p}[{kk}]"] = vv
                elif type(vv).__module__.startswith("custom_components"):
                    _walk(vv, f"{p}[{kk}]", out, depth + 1, seen)
        elif type(v).__module__.startswith("custom_components"):
            _walk(v, p, out, depth + 1, seen)


def _fingerprint(hass):
    out: dict = {}
    seen: set = set()
    for cid, c in hass.data[DOMAIN]["coordinator_manager"].coordinators.items():
        _walk(c, cid, out, 0, seen)
    for k, v in list(hass.data[DOMAIN].items()):
        if isinstance(v, (bool, int, str)) and not isinstance(v, Enum):
            out[f"D:{k}"] = v
        elif k != "coordinator_manager" and type(v).__module__.startswith("custom_components"):
            _walk(v, f"D:{k}", out, 0, seen)
    return out


def _volatile(v):
    return (isinstance(v, float) and abs(v) > 1e5) or (isinstance(v, str) and bool(_ISO.match(v)))


async def _set_non_default(hass, entity_id, domain, st):
    if domain == "switch":
        svc = "turn_off" if st.state == "on" else "turn_on"
        await hass.services.async_call("switch", svc, {"entity_id": entity_id}, blocking=True)
    elif domain == "number":
        cur = float(st.state)
        step = float(st.attributes.get("step", 1))
        nv = cur + step if cur + step <= float(st.attributes["max"]) else cur - step
        await hass.services.async_call("number", "set_value", {"entity_id": entity_id, "value": nv}, blocking=True)
    elif domain == "select":
        opt = next(o for o in st.attributes["options"] if o != st.state)
        await hass.services.async_call("select", "select_option", {"entity_id": entity_id, "option": opt}, blocking=True)
    elif domain == "time":
        await hass.services.async_call("time", "set_value", {"entity_id": entity_id, "time": "03:17:00"}, blocking=True)


async def _run_matrix(env, reload_coro_factory):
    """Return (mismatched entity ids, report) after the given reload."""
    from homeassistant.helpers import entity_registry as er

    hass, cm, parent = env.hass, env.cm, env.parent
    reg = er.async_get(hass)
    for e in er.async_entries_for_config_entry(reg, cm.entry_id):
        if e.disabled_by is not None:
            reg.async_update_entity(e.entity_id, disabled_by=None)
    assert await hass.config_entries.async_reload(cm.entry_id)
    await hass.async_block_till_done()

    ents = [e for e in er.async_entries_for_config_entry(reg, cm.entry_id) if e.domain in _SETTABLE]
    assert len(ents) > 100, "registry enumeration collapsed"
    raw: dict[str, dict] = {}
    optmap: dict[str, dict] = {}
    unmapped: list[str] = []
    for e in ents:
        if e.unique_id in EXCLUSIONS:
            continue
        st = hass.states.get(e.entity_id)
        if st is None or st.state == "unavailable":
            unmapped.append(f"{e.entity_id} (state {st.state if st else None})")
            continue
        before = _fingerprint(hass)
        bopts = (dict(cm.options), dict(parent.options))
        await _set_non_default(hass, e.entity_id, e.domain, st)
        await hass.async_block_till_done()
        after = _fingerprint(hass)
        raw[e.entity_id] = {k: after[k] for k in after if before.get(k) != after[k] and not _volatile(after[k])}
        od = {("cm", k): v for k, v in cm.options.items() if bopts[0].get(k) != v}
        od.update({("parent", k): v for k, v in parent.options.items() if bopts[1].get(k) != v})
        optmap[e.entity_id] = od
    # A key moved by 3+ different entities is shared churn (DB read counters,
    # NM token buckets), not a value an entity drives.
    hits: dict[str, int] = {}
    for d in raw.values():
        for k in d:
            hits[k] = hits.get(k, 0) + 1
    coord: dict[str, list[str]] = {}
    for eid, d in raw.items():
        keys = [k for k in d if hits[k] < 3]
        if keys:
            coord[eid] = keys
        elif optmap[eid]:
            pass
        else:
            unmapped.append(f"{eid} (no coordinator or options change)")
    assert not unmapped, "D0 fails closed; map or exclude:\n" + "\n".join(unmapped)

    shown = {e.entity_id: hass.states.get(e.entity_id).state for e in ents if hass.states.get(e.entity_id)}
    oracle = _fingerprint(hass)
    want_opts = {("cm", k): v for k, v in cm.options.items()}
    want_opts.update({("parent", k): v for k, v in parent.options.items()})

    await reload_coro_factory()
    await hass.async_block_till_done()

    new = _fingerprint(hass)
    bad: dict[str, list] = {}
    for eid in raw:
        problems = [(k, oracle.get(k), new.get(k)) for k in coord.get(eid, [])
                    if k not in IGNORED_KEYS and new.get(k) != oracle.get(k)]
        for (src, k) in optmap[eid]:
            cur = (cm.options if src == "cm" else parent.options).get(k)
            if f"{src}.options[{k}]" not in IGNORED_KEYS and cur != want_opts[(src, k)]:
                problems.append((f"{src}.options[{k}]", want_opts[(src, k)], cur))
        s = hass.states.get(eid)
        if s is None or s.state != shown[eid]:
            problems.append(("SHOWN", shown[eid], s.state if s else None))
        if problems:
            bad[eid] = problems
    return bad, {"coord": len(coord), "options": len(raw) - len(coord), "excluded": len(ents) - len(raw)}


@_real
async def test_d0_exposure_matrix_parent_reload(hass, monkeypatch, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        polled = _inject_window(monkeypatch, hass, env.cm.entry_id)
        bad, counts = await _run_matrix(env, lambda: hass.config_entries.async_reload(env.parent.entry_id))
        print("D0 parent-reload (polls injected:", polled, ") counts", counts, "mismatched", bad)
        assert polled and polled[0] > 100
        assert counts["coord"] >= 90
        assert bad == {}
    finally:
        await _teardown(env)


@_real
async def test_d0_kill_switch_off_reproduces_pre_fix_exposure(hass, monkeypatch, expected_lingering_tasks, expected_lingering_timers):
    monkeypatch.setattr(cm_rebind, "CM_REBIND_ON_PARENT_RELOAD_ENABLED", False)
    env = await _setup_env(hass)
    try:
        bad, _ = await _run_matrix(env, lambda: hass.config_entries.async_reload(env.parent.entry_id))
        print("D0 pre-fix mismatched", len(bad), sorted(bad))
        # Rebind is load-bearing: without it far more entities lose their value,
        # including HVAC/presence switches the rebind fixes.
        assert B_RESIDUAL < set(bad)
        assert "switch.ura_hvac_coordinator_20_override_arrester" in bad
        assert "switch.ura_presence_coordinator_guest_detection" in bad
        assert len(bad) >= 30
    finally:
        await _teardown(env)


@_real
async def test_d0_cm_only_reload_loses_nothing(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        bad, _ = await _run_matrix(env, lambda: hass.config_entries.async_reload(env.cm.entry_id))
        assert bad == {}
    finally:
        await _teardown(env)


# --------------------------------------------------------------------------
# Wigton repro: evse_tou_management off -> construction-key save
# --------------------------------------------------------------------------

EVSE_TOU = "switch.ura_energy_coordinator_evse_tou_management"
ARRESTER = "switch.ura_hvac_coordinator_20_override_arrester"


@_real
async def test_wigton_repro_evse_tou_stays_off_after_construction_key_save(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        await hass.services.async_call("switch", "turn_off", {"entity_id": EVSE_TOU}, blocking=True)
        await hass.async_block_till_done()
        old_ec = _ec(hass)
        assert old_ec._ev_tou_enabled is False
        hass.config_entries.async_update_entry(
            env.cm, options={**env.cm.options, "energy_utility_meter_entity": "sensor.meter_x"})
        await hass.async_block_till_done()
        assert len(env.setups("integration")) == 2, "construction-key save must reload the parent"
        new_ec = _ec(hass)
        assert new_ec is not old_ec
        assert new_ec._ev_tou_enabled is False
        assert hass.states.get(EVSE_TOU).state == "off"
    finally:
        await _teardown(env)


@_real
async def test_construction_key_save_rebinds_hvac_switch(hass, expected_lingering_tasks, expected_lingering_timers):
    """Same real save path as Wigton, on a class B does fix."""
    env = await _setup_env(hass)
    try:
        await hass.services.async_call("switch", "turn_off", {"entity_id": ARRESTER}, blocking=True)
        await hass.async_block_till_done()
        old = hass.data[DOMAIN]["coordinator_manager"].coordinators["hvac"]
        assert old._preset_manager._arrester._enabled is False
        hass.config_entries.async_update_entry(
            env.cm, options={**env.cm.options, "energy_utility_meter_entity": "sensor.meter_x"})
        await hass.async_block_till_done()
        new = hass.data[DOMAIN]["coordinator_manager"].coordinators["hvac"]
        assert new is not old
        assert new._preset_manager._arrester._enabled is False
        assert hass.states.get(ARRESTER).state == "off"
    finally:
        await _teardown(env)


# --------------------------------------------------------------------------
# D1 hook behaviour
# --------------------------------------------------------------------------


@_real
async def test_d1_rebind_runs_after_parent_loaded_and_never_reloads_parent(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        n_int, n_cm = len(env.setups("integration")), len(env.setups("coordinator_manager"))
        assert await hass.config_entries.async_reload(env.parent.entry_id)
        await hass.async_block_till_done()
        assert len(env.setups("integration")) == n_int + 1  # the rebind never reloads the parent
        cm_setups = env.setups("coordinator_manager")
        assert len(cm_setups) == n_cm + 1
        assert cm_setups[-1][1] is ConfigEntryState.LOADED  # started after parent LOADED
        stats = hass.data[DOMAIN]["cm_rebind_stats"]
        assert (stats["parent_setups_after_unload"], stats["rebinds_scheduled"], stats["rebinds_completed"]) == (1, 1, 1)
        assert "cm_rebind_pending" not in hass.data[DOMAIN]
    finally:
        await _teardown(env)


@_real
async def test_d1_cold_setup_no_rebind(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        # Cold boot: every CM setup ran inside the parent setup, none after it.
        assert env.setups("coordinator_manager")
        assert all(st is ConfigEntryState.SETUP_IN_PROGRESS for _, st in env.setups("coordinator_manager"))
        assert "cm_rebind_stats" not in hass.data[DOMAIN]
        assert "cm_rebind_pending" not in hass.data[DOMAIN]
    finally:
        await _teardown(env)


@_real
async def test_d1_back_to_back_parent_reloads_one_rebind_each(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        n_cm = len(env.setups("coordinator_manager"))
        for _ in range(2):
            assert await hass.config_entries.async_reload(env.parent.entry_id)
            await hass.async_block_till_done()
        assert len(env.setups("coordinator_manager")) == n_cm + 2
        stats = hass.data[DOMAIN]["cm_rebind_stats"]
        assert (stats["rebinds_scheduled"], stats["rebinds_completed"]) == (2, 2)
    finally:
        await _teardown(env)


@_real
async def test_d1_cm_reload_in_flight_rebind_still_runs_last(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        n_cm = len(env.setups("coordinator_manager"))
        await asyncio.gather(
            hass.config_entries.async_reload(env.cm.entry_id),
            hass.config_entries.async_reload(env.parent.entry_id),
        )
        await hass.async_block_till_done()
        log = env.log
        last_int = max(i for i, x in enumerate(log) if x[0] == "integration")
        last_cm = max(i for i, x in enumerate(log) if x[0] == "coordinator_manager")
        assert last_cm > last_int  # a CM setup happened after the new coordinators
        assert len(env.setups("coordinator_manager")) >= n_cm + 2
        assert hass.data[DOMAIN]["cm_rebind_stats"]["rebinds_completed"] == 1
    finally:
        await _teardown(env)


@_real
async def test_d1_flag_set_while_cm_reloading(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        async with env.cm.setup_lock:  # CM "mid-reload": state is still LOADED but locked
            cm_rebind.mark_cm_rebind_pending(hass)
            assert hass.data[DOMAIN]["cm_rebind_pending"] is True
        hass.data[DOMAIN].pop("cm_rebind_pending")
        env.cm.mock_state(hass, ConfigEntryState.SETUP_IN_PROGRESS)
        cm_rebind.mark_cm_rebind_pending(hass)
        assert hass.data[DOMAIN]["cm_rebind_pending"] is True  # LOADED is never tested
        env.cm.mock_state(hass, ConfigEntryState.LOADED)
        hass.data[DOMAIN].pop("cm_rebind_pending")
    finally:
        await _teardown(env)


@_real
async def test_d1_cm_disabled_no_flag_no_rebind(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        assert await hass.config_entries.async_set_disabled_by(env.cm.entry_id, ConfigEntryDisabler.USER)
        await hass.async_block_till_done()
        n_cm = len(env.setups("coordinator_manager"))
        assert await hass.config_entries.async_reload(env.parent.entry_id)
        await hass.async_block_till_done()
        assert len(env.setups("coordinator_manager")) == n_cm
        assert "cm_rebind_pending" not in hass.data[DOMAIN]
        assert hass.data[DOMAIN].get("cm_rebind_stats", {}).get("parent_setups_after_unload", 0) == 0
        # Disabled between parent unload and setup: the setup-end gate refuses too.
        hass.data[DOMAIN]["cm_rebind_pending"] = True
        assert cm_rebind.maybe_schedule_cm_rebind(hass, coordinators_started=True) is False
        st = hass.data[DOMAIN]["cm_rebind_stats"]
        assert (st["rebinds_scheduled"], st["rebinds_skipped_cm_unavailable"]) == (0, 1)
    finally:
        await _teardown(env)


@pytest.mark.asyncio
async def test_d1_cm_entry_missing_no_flag(hass):
    cm_rebind.mark_cm_rebind_pending(hass)  # no URA entries at all
    assert "cm_rebind_pending" not in hass.data.get(DOMAIN, {})
    hass.data.setdefault(DOMAIN, {})["cm_rebind_pending"] = True
    hass.data[DOMAIN]["coordinator_manager"] = object()
    assert cm_rebind.maybe_schedule_cm_rebind(hass, coordinators_started=True) is False
    assert "cm_rebind_pending" not in hass.data[DOMAIN]


@_real
async def test_d1_no_rebind_when_coordinators_failed_to_start(hass, monkeypatch, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        from custom_components.universal_room_automation.domain_coordinators import manager as mgr
        monkeypatch.setattr(mgr.CoordinatorManager, "async_start", AsyncMock(side_effect=RuntimeError("boom")))
        n_cm = len(env.setups("coordinator_manager"))
        assert await hass.config_entries.async_reload(env.parent.entry_id)
        await hass.async_block_till_done()
        assert len(env.setups("coordinator_manager")) == n_cm
        stats = hass.data[DOMAIN]["cm_rebind_stats"]
        assert (stats["parent_setups_after_unload"], stats["rebinds_skipped_no_coordinators"], stats["rebinds_scheduled"]) == (1, 1, 0)
        assert "cm_rebind_pending" not in hass.data[DOMAIN]
    finally:
        await _teardown(env)


@_real
async def test_d1_master_switch_off_no_rebind(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        hass.config_entries.async_update_entry(env.parent, options={"domain_coordinators_enabled": False})
        await hass.async_block_till_done()
        assert "coordinator_manager" not in hass.data[DOMAIN]
        stats = hass.data[DOMAIN]["cm_rebind_stats"]
        assert stats["rebinds_scheduled"] == 0
        assert stats["rebinds_skipped_no_coordinators"] == stats["parent_setups_after_unload"] >= 1
    finally:
        await _teardown(env)


@_real
async def test_d1_no_rebind_when_stopping(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        hass.data[DOMAIN]["cm_rebind_pending"] = True
        prev = hass.state
        hass.set_state(CoreState.stopping)
        try:
            assert cm_rebind.maybe_schedule_cm_rebind(hass, coordinators_started=True) is False
        finally:
            hass.set_state(prev)
        st = hass.data[DOMAIN]["cm_rebind_stats"]
        assert (st["rebinds_scheduled"], st["rebinds_skipped_stopping"]) == (0, 1)
        assert st["parent_setups_after_unload"] == 1
        assert "cm_rebind_pending" not in hass.data[DOMAIN]
    finally:
        await _teardown(env)


@_real
async def test_d1_parent_setup_failure_drops_flag_snapshot_listeners(hass, monkeypatch, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        n_listen = hass.bus.async_listeners().get("call_service", 0)
        monkeypatch.setattr(ura, "_async_register_presence_services", AsyncMock(side_effect=RuntimeError("boom")))
        await hass.config_entries.async_reload(env.parent.entry_id)
        await hass.async_block_till_done()
        assert env.parent.state is ConfigEntryState.SETUP_ERROR
        assert "cm_rebind_pending" not in hass.data[DOMAIN]
        assert "cm_rebind_snapshot" not in hass.data[DOMAIN]
        assert hass.bus.async_listeners().get("call_service", 0) == n_listen
    finally:
        hass.data[DOMAIN].pop("cm_rebind_pending", None)
        await _teardown(env)


# --------------------------------------------------------------------------
# D3 trip-wire + counters
# --------------------------------------------------------------------------


@_real
async def test_d3_tripwire_fires_when_rebind_does_not_complete(hass, monkeypatch, expected_lingering_tasks, expected_lingering_timers):
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    env = await _setup_env(hass)
    try:
        async def _no_rebind(_h, _eid, _seq):
            return None

        monkeypatch.setattr(cm_rebind, "_async_run_rebind", _no_rebind)
        nm = AsyncMock()
        hass.data[DOMAIN]["notification_manager"] = nm
        assert await hass.config_entries.async_reload(env.parent.entry_id)
        await hass.async_block_till_done()
        hass.data[DOMAIN]["notification_manager"] = nm
        stats = hass.data[DOMAIN]["cm_rebind_stats"]
        t0 = dt_util.utcnow()
        async_fire_time_changed(hass, t0 + timedelta(seconds=29))
        await hass.async_block_till_done()
        assert stats["rebind_misses"] == 0
        async_fire_time_changed(hass, t0 + timedelta(seconds=31))
        await hass.async_block_till_done()
        assert stats["rebind_misses"] == 1
        assert nm.async_notify.await_count == 1
        assert nm.async_notify.await_args.kwargs["hazard_type"] == "cm_rebind_missed"
    finally:
        await _teardown(env)


@_real
async def test_d3_no_tripwire_when_rebind_completes(hass, expected_lingering_tasks, expected_lingering_timers):
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    env = await _setup_env(hass)
    try:
        assert await hass.config_entries.async_reload(env.parent.entry_id)
        await hass.async_block_till_done()
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
        await hass.async_block_till_done()
        assert hass.data[DOMAIN]["cm_rebind_stats"]["rebind_misses"] == 0
    finally:
        await _teardown(env)


@_real
async def test_d3_counters_survive_cm_reload(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        assert await hass.config_entries.async_reload(env.parent.entry_id)
        await hass.async_block_till_done()
        stats = hass.data[DOMAIN]["cm_rebind_stats"]
        snap = dict(stats)
        assert await hass.config_entries.async_reload(env.cm.entry_id)
        await hass.async_block_till_done()
        assert hass.data[DOMAIN]["cm_rebind_stats"] == snap
    finally:
        await _teardown(env)


# --------------------------------------------------------------------------
# Hold (plan §5 rule 6, option (b)) + four save paths + sensor attribute
# --------------------------------------------------------------------------

from homeassistant.helpers.dispatcher import async_dispatcher_send  # noqa: E402

SIG_UPDATE = "ura_energy_entities_update"
SIG_READY = "ura_energy_coordinator_ready"


def _entity(hass, eid):
    return hass.data["switch"].get_entity(eid)


async def _evse_on(hass):
    await hass.services.async_call("switch", "turn_on", {"entity_id": EVSE_TOU}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(EVSE_TOU).state == "on"


async def _poll_cm_entities(hass, cm_entry_id):
    """Inject a poll tick: what the 30 s platform poll does to each entity."""
    from homeassistant.helpers import entity_registry as er

    n = 0
    for e in er.async_entries_for_config_entry(er.async_get(hass), cm_entry_id):
        comp = hass.data.get(e.domain)
        ent = comp.get_entity(e.entity_id) if comp is not None else None
        if ent is not None and ent.should_poll and ent.hass is not None:
            await ent.async_update_ha_state(True)
            n += 1
    return n


def _inject_window(monkeypatch, hass, cm_entry_id, before=None):
    """Run polls (and an optional action) inside the window: after the new
    coordinators exist, before the CM rebind removes the entities."""
    orig = cm_rebind._async_run_rebind
    polled = []

    async def _wrapped(h, eid, seq):
        if before is not None:
            await before()
        polled.append(await _poll_cm_entities(h, cm_entry_id))
        await orig(h, eid, seq)

    monkeypatch.setattr(cm_rebind, "_async_run_rebind", _wrapped)
    return polled


POLLED_SAMPLE = {
    EVSE_TOU: "off",
    "switch.ura_energy_coordinator_observation_mode": "on",
    "switch.ura_hvac_coordinator_45_solar_cover_management": "off",
    "switch.ura_hvac_coordinator_31_fast_room_response": "off",
    "switch.ura_presence_coordinator_guest_detection": "off",
}


@_real
async def test_d1_snapshot_survives_poll_in_window(hass, monkeypatch, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        for eid, val in POLLED_SAMPLE.items():
            await hass.services.async_call("switch", f"turn_{val}", {"entity_id": eid}, blocking=True)
        await hass.async_block_till_done()
        polled = _inject_window(monkeypatch, hass, env.cm.entry_id)
        assert await hass.config_entries.async_reload(env.parent.entry_id)
        await hass.async_block_till_done()
        assert polled and polled[0] >= 5
        assert {e: hass.states.get(e).state for e in POLLED_SAMPLE} == POLLED_SAMPLE
        assert _ec(hass)._ev_tou_enabled is False
        assert hass.data[DOMAIN]["cm_rebind_stats"]["snapshot_reasserted"] >= len(POLLED_SAMPLE)
    finally:
        await _teardown(env)


@_real
async def test_d1_toggle_during_window_survives_rebind(hass, monkeypatch, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        await _evse_on(hass)

        async def _toggle():
            await hass.services.async_call("switch", "turn_off", {"entity_id": EVSE_TOU}, blocking=True)

        _inject_window(monkeypatch, hass, env.cm.entry_id, before=_toggle)
        assert await hass.config_entries.async_reload(env.parent.entry_id)
        await hass.async_block_till_done()
        # The snapshot said "on"; the operator's in-window "off" wins.
        assert _ec(hass)._ev_tou_enabled is False
        assert hass.states.get(EVSE_TOU).state == "off"
    finally:
        await _teardown(env)


@_real
async def test_d1_snapshot_not_consumed_while_parent_reload_pending(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        await _evse_on(hass)
        cm_rebind.mark_cm_rebind_pending(hass)
        hass.states.async_set(EVSE_TOU, "off")  # window pollution
        assert cm_rebind.reassert_cm_snapshot(hass) == 0  # parent reload still pending
        assert hass.states.get(EVSE_TOU).state == "off"
        assert "cm_rebind_snapshot" in hass.data[DOMAIN]
        hass.data[DOMAIN].pop("cm_rebind_pending")
        assert cm_rebind.reassert_cm_snapshot(hass) >= 1
        assert hass.states.get(EVSE_TOU).state == "on"
        assert "cm_rebind_snapshot" not in hass.data[DOMAIN]
    finally:
        await _teardown(env)


@_real
async def test_d1_second_parent_unload_keeps_first_snapshot(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        await _evse_on(hass)
        cm_rebind.mark_cm_rebind_pending(hass)
        hass.states.async_set(EVSE_TOU, "off")  # window pollution
        cm_rebind.mark_cm_rebind_pending(hass)
        assert hass.data[DOMAIN]["cm_rebind_snapshot"]["states"][EVSE_TOU][0] == "on"
    finally:
        cm_rebind._drop_snapshot(hass)
        hass.data[DOMAIN].pop("cm_rebind_pending", None)
        await _teardown(env)


@_real
async def test_d1_kill_switch_off_sets_nothing(hass, monkeypatch, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        monkeypatch.setattr(cm_rebind, "CM_REBIND_ON_PARENT_RELOAD_ENABLED", False)
        cm_rebind.mark_cm_rebind_pending(hass)
        assert "cm_rebind_pending" not in hass.data[DOMAIN]
        assert "cm_rebind_snapshot" not in hass.data[DOMAIN]
    finally:
        await _teardown(env)


@_real
async def test_d1_skipped_rebind_drops_snapshot(hass, monkeypatch, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        cm_rebind.mark_cm_rebind_pending(hass)
        assert "_cm_rebind_snapshot_cleanups" in hass.data[DOMAIN]
        assert cm_rebind.maybe_schedule_cm_rebind(hass, coordinators_started=False) is False
        assert "cm_rebind_snapshot" not in hass.data[DOMAIN]
        assert "_cm_rebind_snapshot_cleanups" not in hass.data[DOMAIN]
    finally:
        await _teardown(env)


@_real
async def test_d3_deadline_keyed_to_schedule_sequence(hass, expected_lingering_tasks, expected_lingering_timers):
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    env = await _setup_env(hass)
    try:
        stats = cm_rebind.cm_rebind_stats(hass)
        stats["rebinds_completed"], stats["last_completed_seq"] = 1, 1
        cm_rebind._arm_deadline(hass, 2)  # rebind #2 scheduled; #1's late completion must not satisfy it
        stats["rebinds_completed"] = 2  # e.g. an unrelated completion counted
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
        await hass.async_block_till_done()
        assert stats["rebind_misses"] == 1
    finally:
        await _teardown(env)


@_real
async def test_d3_deadline_check_skips_when_stopping(hass, expected_lingering_tasks, expected_lingering_timers):
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    env = await _setup_env(hass)
    try:
        cm_rebind._arm_deadline(hass, 1)
        prev = hass.state
        hass.set_state(CoreState.stopping)
        try:
            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
            await hass.async_block_till_done()
        finally:
            hass.set_state(prev)
        assert cm_rebind.cm_rebind_stats(hass)["rebind_misses"] == 0
    finally:
        await _teardown(env)


async def _path_cm_listener(env):
    env.hass.config_entries.async_update_entry(
        env.cm, options={**env.cm.options, "energy_utility_meter_entity": "sensor.meter_x"})


async def _path_cm_save_and_reload(env):
    hass = env.hass
    res = await hass.config_entries.options.async_init(env.cm.entry_id)
    flow = hass.config_entries.options._progress[res["flow_id"]]
    flow._cm_save_and_reload(dict(env.cm.options), turn_master_on=False)
    hass.config_entries.options.async_abort(res["flow_id"])


async def _path_integration_self_reload(env):
    env.hass.config_entries.async_update_entry(
        env.parent, options={**env.parent.options, "ura_test_unsuppressed_key": 1})


async def _path_direct(env):
    await env.hass.config_entries.async_reload(env.parent.entry_id)


@pytest.mark.parametrize("path", [
    _path_cm_listener, _path_cm_save_and_reload, _path_integration_self_reload, _path_direct,
], ids=["cm_listener", "cm_save_and_reload", "integration_self_reload", "direct"])
@_real
async def test_d1_all_four_parent_reload_paths(hass, path, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        await hass.services.async_call("switch", "turn_off", {"entity_id": EVSE_TOU}, blocking=True)
        await hass.async_block_till_done()
        old_ec = _ec(hass)
        n_int = len(env.setups("integration"))
        await path(env)
        await hass.async_block_till_done()
        assert len(env.setups("integration")) == n_int + 1
        assert _ec(hass) is not old_ec
        assert _ec(hass)._ev_tou_enabled is False
        assert hass.states.get(EVSE_TOU).state == "off"
    finally:
        await _teardown(env)


@_real
async def test_d3_counters_shown_on_setup_duration_sensor(hass, expected_lingering_tasks, expected_lingering_timers):
    from homeassistant.helpers import entity_registry as er

    env = await _setup_env(hass)
    try:
        assert await hass.config_entries.async_reload(env.parent.entry_id)
        await hass.async_block_till_done()
        eid = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_setup_duration_seconds")
        ent = hass.data["sensor"].get_entity(eid)
        attrs = ent.extra_state_attributes
        assert attrs["cm_rebind"]["rebinds_scheduled"] == 1
        assert attrs["cm_rebind"]["rebinds_completed"] == 1
    finally:
        await _teardown(env)


# --------------------------------------------------------------------------
# Fix-up 2: scope, target resolution, staleness, HA stop, restore-cache fallback
# --------------------------------------------------------------------------


@_real
async def test_snapshot_scope_excludes_sensors_and_binary_sensors(hass, expected_lingering_tasks, expected_lingering_timers):
    from homeassistant.helpers import entity_registry as er

    env = await _setup_env(hass)
    try:
        ents = er.async_entries_for_config_entry(er.async_get(hass), env.cm.entry_id)
        sensor = next(e.entity_id for e in ents if e.domain == "sensor" and hass.states.get(e.entity_id))
        bsensor = next(e.entity_id for e in ents if e.domain == "binary_sensor" and hass.states.get(e.entity_id))
        cm_rebind.mark_cm_rebind_pending(hass)
        snap = hass.data[DOMAIN]["cm_rebind_snapshot"]["states"]
        assert sensor not in snap and bsensor not in snap
        assert {e.split(".", 1)[0] for e in snap} <= {"switch", "number", "select", "time"}
        assert EVSE_TOU in snap
        hass.states.async_set(sensor, "fresh_value_x")
        hass.states.async_set(bsensor, "on")
        await hass.async_block_till_done()
        seen = []
        unsub = hass.bus.async_listen(
            "state_changed",
            lambda ev: seen.append(ev.data["entity_id"]) if ev.data["entity_id"] in (sensor, bsensor) else None,
        )
        hass.data[DOMAIN].pop("cm_rebind_pending")
        cm_rebind.reassert_cm_snapshot(hass)
        await hass.async_block_till_done()
        unsub()
        assert seen == []
        assert hass.states.get(sensor).state == "fresh_value_x"
    finally:
        await _teardown(env)


@_real
async def test_snapshot_only_restore_entities(hass, expected_lingering_tasks, expected_lingering_timers):
    """A number that is not a RestoreEntity (options-sourced) is never snapshotted."""
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers.restore_state import RestoreEntity

    env = await _setup_env(hass)
    try:
        cm_rebind.mark_cm_rebind_pending(hass)
        snap = hass.data[DOMAIN]["cm_rebind_snapshot"]["states"]
        plain = [
            e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), env.cm.entry_id)
            if e.domain == "number" and hass.states.get(e.entity_id)
            and not isinstance(hass.data["number"].get_entity(e.entity_id), RestoreEntity)
        ]
        assert plain
        assert not set(plain) & set(snap)
    finally:
        cm_rebind._drop_pending(hass)
        await _teardown(env)


@_real
async def test_operator_touch_by_device_id_in_window(hass, monkeypatch, expected_lingering_tasks, expected_lingering_timers):
    from homeassistant.helpers import entity_registry as er

    env = await _setup_env(hass)
    try:
        reg = er.async_get(hass)
        cm_rebind.mark_cm_rebind_pending(hass)
        snap = hass.data[DOMAIN]["cm_rebind_snapshot"]["states"]
        # HA's device targeting skips config/diagnostic/hidden entities, so
        # pick one it would actually reach.
        target = next(
            eid for eid in snap
            if (r := reg.async_get(eid)).entity_category is None and r.hidden_by is None and r.device_id
        )
        dev = reg.async_get(target).device_id
        # The bus event a device-targeted service call fires (not executed:
        # it would toggle every switch on that device).
        hass.bus.async_fire("call_service", {
            "domain": target.split(".")[0], "service": "turn_off", "service_data": {"device_id": dev},
        })
        await hass.async_block_till_done()
        assert target not in snap
    finally:
        cm_rebind._drop_pending(hass)
        await _teardown(env)


@_real
async def test_stale_snapshot_not_reasserted(hass, monkeypatch, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        await _evse_on(hass)
        cm_rebind.mark_cm_rebind_pending(hass)
        hass.data[DOMAIN].pop("cm_rebind_pending")
        hass.data[DOMAIN]["cm_rebind_snapshot"]["ts"] -= 601  # older than 600 s
        hass.states.async_set(EVSE_TOU, "off")
        assert cm_rebind.reassert_cm_snapshot(hass) == 0
        assert hass.states.get(EVSE_TOU).state == "off"
        assert "cm_rebind_snapshot" not in hass.data[DOMAIN]
    finally:
        await _teardown(env)


@_real
async def test_fresh_snapshot_just_inside_bound_reasserted(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        await _evse_on(hass)
        cm_rebind.mark_cm_rebind_pending(hass)
        hass.data[DOMAIN].pop("cm_rebind_pending")
        hass.data[DOMAIN]["cm_rebind_snapshot"]["ts"] -= 599
        hass.states.async_set(EVSE_TOU, "off")
        assert cm_rebind.reassert_cm_snapshot(hass) >= 1
        assert hass.states.get(EVSE_TOU).state == "on"
    finally:
        await _teardown(env)


@_real
async def test_ha_stop_in_window_dumps_snapshot(hass, monkeypatch, expected_lingering_tasks, expected_lingering_timers):
    from homeassistant.helpers import restore_state as rs

    env = await _setup_env(hass)
    try:
        await _evse_on(hass)
        cm_rebind.mark_cm_rebind_pending(hass)
        hass.states.async_set(EVSE_TOU, "off")  # window pollution
        dumped = []
        data = rs.async_get(hass)

        async def _dump():
            dumped.append(hass.states.get(EVSE_TOU).state)

        monkeypatch.setattr(data, "async_dump_states", _dump)
        hass.bus.async_fire("homeassistant_stop")
        await hass.async_block_till_done()
        assert dumped and dumped[-1] == "on"
        assert "cm_rebind_snapshot" not in hass.data[DOMAIN]
    finally:
        hass.data[DOMAIN].pop("cm_rebind_pending", None)
        await _teardown(env)


@_real
async def test_second_unload_falls_back_to_restore_cache(hass, expected_lingering_tasks, expected_lingering_timers):
    from homeassistant.core import State
    from homeassistant.helpers import restore_state as rs

    env = await _setup_env(hass)
    try:
        hass.states.async_set(EVSE_TOU, "unavailable")  # mid CM setup
        rs.async_get(hass).last_states[EVSE_TOU] = rs.StoredState(State(EVSE_TOU, "off"), None, dt_util.utcnow())
        cm_rebind.mark_cm_rebind_pending(hass)
        assert hass.data[DOMAIN]["cm_rebind_snapshot"]["states"][EVSE_TOU][0] == "off"
    finally:
        cm_rebind._drop_pending(hass)
        await _teardown(env)


@_real
async def test_reassert_skips_entity_removed_from_registry(hass, expected_lingering_tasks, expected_lingering_timers):
    env = await _setup_env(hass)
    try:
        await _evse_on(hass)
        cm_rebind.mark_cm_rebind_pending(hass)
        hass.data[DOMAIN].pop("cm_rebind_pending")
        await hass.config_entries.async_unload(env.cm.entry_id)  # consumes; re-mark below
        await hass.async_block_till_done()
        hass.data[DOMAIN]["cm_rebind_snapshot"] = {"ts": __import__("time").monotonic(),
                                                    "states": {"switch.ura_ghost_x": ("on", {})}}
        cm_rebind.reassert_cm_snapshot(hass)
        assert hass.states.get("switch.ura_ghost_x") is None
    finally:
        await _teardown(env)
