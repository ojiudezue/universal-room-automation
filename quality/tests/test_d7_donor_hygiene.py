"""TEST-HARNESS Wave 2 D7: donor-hygiene anchors.

A "donor" is a test file that leaves a stub / monkeypatch behind and turns a
LATER file's tests red. Each donor fixed in D7 gets one entry in
``DONOR_PROBES``: the exact symbols it used to clobber. The anchor runs, in a
fresh subprocess, ``pytest <donor> <this file>::test_probe`` — the probe runs
AFTER every donor test and asserts each listed symbol is the REAL one again.

Re-introducing the leak (e.g. reverting a donor's fixture-scoped install to an
import-time write) turns ``test_donor_leaves_no_residue[<donor>]`` red; see the
``_mutation_sandbox`` drills at the bottom.
"""
from __future__ import annotations

import importlib
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from _mutation_sandbox import apply_mutation_in_sandbox

_HERE = Path(__file__).resolve()
_TESTS = _HERE.parent
_REPO = _TESTS.parent.parent
_ENV_KEY = "URA_D7_PROBE"

# Cost gate (slice 2): every pair / residue / set anchor spawns a pytest
# subprocess (~170 s in total), too slow for the default run. They are
# opt-in: URA_D7_HYGIENE=1 runs them; the source_mutation drills (already
# opt-in) switch it on for their sandboxed anchor runs automatically. The
# in-process import_scope unit anchors below always run.
_HYGIENE_ENV = "URA_D7_HYGIENE"
_hygiene_opt_in = pytest.mark.skipif(
    os.environ.get(_HYGIENE_ENV, "").strip().lower() not in ("1", "true", "yes", "on"),
    reason=f"subprocess donor-hygiene anchor; opt in with {_HYGIENE_ENV}=1 "
    "(or run the source_mutation drills, which set it)",
)


@pytest.fixture(autouse=True)
def _d7_drills_enable_hygiene_anchors(request, monkeypatch):
    if request.node.get_closest_marker("source_mutation") is not None:
        monkeypatch.setenv(_HYGIENE_ENV, "1")
_REAL_OWNERS = ("homeassistant", "pytest_homeassistant_custom_component")

# donor file -> [(module, attr | None, kind)]
#   kind "ha"  : sys.modules[module] is the real homeassistant module and
#                attr (if given) is defined in a homeassistant.* module.
#   kind "ura" : sys.modules[module] (if present) is the real package from
#                custom_components/ (has a __file__ inside the repo) and attr
#                (if given) is defined in a custom_components.* module.
#   kind "ident": sys.modules[module] is still the SAME object it was when
#                this file was collected (after the donor's collection,
#                before the donor's tests ran) -- catches run-time
#                eviction / re-import of a real module.
DONOR_PROBES: dict[str, list[tuple[str, str | None, str]]] = {
    "test_chatter_detector.py": [
        ("homeassistant.helpers.entity_registry", "async_get", "ha"),
        ("homeassistant.core", "Event", "ha"),
        ("homeassistant.core", "HomeAssistant", "ha"),
        ("homeassistant.helpers.event", "async_track_state_change_event", "ha"),
        ("homeassistant.util.dt", "utcnow", "ha"),
    ],
    "test_identity_fusion_d2_d3_d4.py": [
        ("homeassistant.helpers.entity_registry", "async_get", "ha"),
        ("homeassistant.util.dt", "utcnow", "ha"),
    ],
    "test_appliance_coordinator_v1a.py": [
        ("homeassistant.helpers.entity_registry", "async_get", "ha"),
    ],
    "test_ac_ramp_master_option_persistence.py": [
        ("custom_components.universal_room_automation", None, "ura"),
        ("custom_components.universal_room_automation.domain_coordinators", None, "ura"),
    ],
    "test_bathroom_exhaust_occupancy_and_resend.py": [
        ("homeassistant.core", "callback", "ha"),
        ("homeassistant.core", "HomeAssistant", "ha"),
        ("homeassistant.helpers.entity_registry", "async_get", "ha"),
        ("homeassistant.helpers.event", "async_track_state_change_event", "ha"),
        ("homeassistant.util.dt", None, "ha"),
    ],
    "test_census_device_switches.py": [
        ("custom_components.universal_room_automation", None, "ura"),
        ("custom_components.universal_room_automation.domain_coordinators", None, "ura"),
        ("custom_components.universal_room_automation.transit_validator", None, "ura"),
    ],
    "test_onboarding_simplify_slice1.py": [
        ("homeassistant.helpers.entity_registry", "async_get", "ha"),
        ("homeassistant.helpers.device_registry", "async_get", "ha"),
    ],
    # Slice 2: same import-time shape as bathroom_exhaust_occupancy.
    "test_comfort_fan_away_veto_behavioral.py": [
        ("homeassistant.core", "callback", "ha"),
        ("homeassistant.core", "HomeAssistant", "ha"),
        ("homeassistant.helpers.entity_registry", "async_get", "ha"),
        ("homeassistant.helpers.event", "async_track_state_change_event", "ha"),
        ("homeassistant.util.dt", None, "ha"),
    ],
    # Review C (slice 2): collected last; installed a placeholder URA package
    # + directly loaded hvac modules for every earlier file's RUN.
    "test_zzz_v318_hvac_sensors.py": [
        ("custom_components.universal_room_automation", None, "ura"),
        ("custom_components.universal_room_automation.const", None, "ura"),
        ("custom_components.universal_room_automation.domain_coordinators", None, "ura"),
        ("custom_components.universal_room_automation.domain_coordinators.hvac_fans", None, "ura"),
        ("homeassistant.util.dt", None, "ha"),
    ],
    "test_carrier_freshness.py": [
        ("homeassistant.core", "callback", "ha"),
        ("homeassistant.core", "HomeAssistant", "ha"),
        ("homeassistant.helpers.entity_registry", "async_get", "ha"),
        ("homeassistant.helpers.event", "async_track_state_change_event", "ha"),
        ("homeassistant.util.dt", None, "ha"),
    ],
    # Parent attribute homeassistant.util.dt left on a stub (caught by the
    # generic _parent_attr_residue check in test_probe).
    "test_pc_observability_kill_switches.py": [
        ("homeassistant.util.dt", None, "ha"),
    ],
    # Borrows onboarding's _install_registries (and now its restore fixture).
    "test_room_create_prefill_filter.py": [
        ("homeassistant.helpers.entity_registry", "async_get", "ha"),
        ("homeassistant.helpers.device_registry", "async_get", "ha"),
    ],
    "test_v5_17_1_part3_seams.py": [
        ("homeassistant.util.dt", "utcnow", "ha"),
        ("homeassistant.util.dt", "now", "ha"),
        ("homeassistant.util.dt", "parse_datetime", "ha"),
    ],
    # TEST-SUITE-PARALLEL-1 (2026-11-10): the per-test URA eviction donors
    # are now scoped (import_scope around the eviction). Residue = the URA
    # package / domain_coordinators objects replaced at run time.
    "test_oc_pillar_a_handshake.py": [
        ("custom_components.universal_room_automation", None, "ident"),
        ("custom_components.universal_room_automation.domain_coordinators", None, "ident"),
    ],
    "test_oc_pillar_b_admin_surface.py": [
        ("custom_components.universal_room_automation", None, "ident"),
        ("custom_components.universal_room_automation.domain_coordinators", None, "ident"),
    ],
    "test_optimization_coordinator.py": [
        ("custom_components.universal_room_automation", None, "ident"),
        ("custom_components.universal_room_automation.domain_coordinators", None, "ident"),
    ],
    "test_hvac_fan_control.py": [
        ("custom_components.universal_room_automation", None, "ura"),
        ("custom_components.universal_room_automation.const", None, "ura"),
        ("custom_components.universal_room_automation.domain_coordinators.signals", None, "ura"),
        # The residue the conftest PRODSTUBS rescue cannot heal (setdefault
        # keeps the stub's value): EnergyConstraint = MagicMock.
        ("custom_components.universal_room_automation.domain_coordinators.signals",
         "EnergyConstraint", "ura"),
    ],
}


# kind "ident" baseline, taken at collection time inside the probe run only.
_IDENT_AT_COLLECT: dict = {}
if os.environ.get(_ENV_KEY) in DONOR_PROBES:
    for _m, _a, _k in DONOR_PROBES[os.environ[_ENV_KEY]]:
        if _k == "ident":
            _IDENT_AT_COLLECT[_m] = importlib.import_module(_m)


def _residue(probes) -> list[str]:
    bad = []
    for modname, attr, kind in probes:
        mod = sys.modules.get(modname)
        if kind == "ident":
            if mod is not _IDENT_AT_COLLECT.get(modname):
                bad.append(f"sys.modules[{modname!r}] was replaced/evicted at run time")
            continue
        if kind == "ura":
            if mod is None:
                continue
            f = getattr(mod, "__file__", None) or ""
            # A types.ModuleType placeholder has no import spec — even after
            # the conftest PRODSTUBS rescue backfills __path__/__file__.
            spec = getattr(mod, "__spec__", None)
            if spec is None or not getattr(spec, "origin", None):
                bad.append(f"{modname} is a placeholder (no import spec)")
            elif not f or not Path(f).resolve().is_relative_to(_REPO / "custom_components"):
                bad.append(f"{modname} is a placeholder (__file__={f!r})")
            elif attr is not None:
                val = getattr(mod, attr, None)
                owner = getattr(val, "__module__", None)
                if not (isinstance(owner, str) and owner.startswith("custom_components.")):
                    bad.append(f"{modname}.{attr} is foreign: {val!r}")
            continue
        if mod is None:
            mod = importlib.import_module(modname)
        f = getattr(mod, "__file__", None) or ""
        if f"{os.sep}homeassistant{os.sep}" not in f:
            bad.append(f"sys.modules[{modname!r}] is not real HA (__file__={f!r})")
            continue
        if attr is None:
            continue
        val = getattr(mod, attr, None)
        owner = getattr(val, "__module__", None)
        # phcc legitimately patches some HA helpers (e.g. dt.utcnow).
        if not (isinstance(owner, str) and owner.startswith(_REAL_OWNERS)):
            bad.append(f"{modname}.{attr} is foreign: {val!r} (__module__={owner!r})")
    return bad


_PARENT_PREFIXES = ("custom_components", "homeassistant")


def _parent_attr_residue(prefixes=_PARENT_PREFIXES) -> list[str]:
    """Submodule attributes on a package that disagree with sys.modules.

    The import system binds ``pkg.child`` as an attribute of ``pkg``. A scope
    that pops ``pkg.child`` from sys.modules but leaves the attribute behind
    gives ``from pkg import child`` a DIFFERENT object than
    ``sys.modules['pkg.child']`` (review s1 B-LOW / A-LOW-1)."""
    bad = []
    for name, mod in list(sys.modules.items()):
        if mod is None or not any(name == p or name.startswith(p + ".") for p in prefixes):
            continue
        try:
            items = list(vars(mod).items())
        except TypeError:
            continue
        for attr, val in items:
            if not isinstance(val, types.ModuleType):
                continue
            child = f"{name}.{attr}"
            if getattr(val, "__name__", None) != child:
                continue
            if sys.modules.get(child) is not val:
                bad.append(f"{child}: parent attribute is a stale module object")
    return bad


def test_probe():
    """Only meaningful inside the subprocess launched below."""
    donor = os.environ.get(_ENV_KEY)
    if not donor:
        pytest.skip("probe runs only inside test_donor_leaves_no_residue")
    assert _residue(DONOR_PROBES[donor]) == []
    assert _parent_attr_residue() == []


def _run_pair(donor: str, root: Path = _REPO) -> subprocess.CompletedProcess:
    tests = root / "quality" / "tests"
    env = {**os.environ, _ENV_KEY: donor, "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONPATH": str(root / "quality")}
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(tests / donor),
         f"{tests / _HERE.name}::test_probe", "-q", "-p", "no:cacheprovider",
         "-rA", "--tb=short"],
        cwd=root, env=env, capture_output=True, text=True, timeout=300,
    )


@_hygiene_opt_in
@pytest.mark.parametrize("donor", sorted(DONOR_PROBES))
def test_donor_leaves_no_residue(donor):
    proc = _run_pair(donor)
    out = proc.stdout + proc.stderr
    # The probe must have RUN (not skipped) and passed, and the donor's own
    # tests must still pass (a fix may not weaken the donor).
    # The probe must have RUN (not skipped) and PASSED. The donor's own
    # pass/fail is that file's business (some donors carry pre-existing,
    # order-independent failures — e.g. census_device_switches' 6, slice 2).
    assert f"PASSED quality/tests/{_HERE.name}::test_probe" in out, out[-3000:]


# donor file -> victim node ids that fail when the donor runs first (found
# with collect_order_matrix.py --find-donors / --victim). Anchor: the pair
# run in that order must be green.
DONOR_VICTIMS: dict[str, list[str]] = {
    # Run-time eviction donors (left unscoped on purpose, see the note above
    # _VICTIM_SIDE_DRILLS). Victims fixed victim-side.
    "test_oc_pillar_a_handshake.py": [
        "test_v4715_universalize_veto.py::TestD3InferenceOrchestration::test_guest_exit_fires_after_sustained_quiet",
    ],
    "test_oc_pillar_b_admin_surface.py": [
        "test_perimeter_alert_nm_routing.py::test_snapshot_id_ttl_expires",
    ],
    "test_optimization_coordinator.py": [
        "test_perimeter_alert_nm_routing.py::test_snapshot_id_ttl_expires",
    ],
    "test_perimeter_alert_nm_routing.py": [
        "test_exterior_cycle2.py::test_vehicle_in_flight_guard_dedups_fused_edges",
    ],
    # Run-time donor: pops `...domain_coordinators.presence` from sys.modules,
    # so a later `from ... import presence` yields a NEW module object. Fixed
    # victim-side (v4715 now patches the coordinator's own globals).
    # Collection-time donor; reproduced pre-fix: exactly the 9 suite names.
    "test_bathroom_exhaust_occupancy_and_resend.py": [
        "test_dp_drain_target_value_stamp.py::test_debounce_first_none_tick_holds_pause",
        "test_evse_drain_precedence_session_b2b_i.py::test_force_charge_preempts_dp_pause_release",
        "test_evse_drain_precedence_session_b2b_ii.py::test_must_start_by_arm_skipped_when_fire_at_in_past",
        "test_evse_drain_precedence_session_b2c2_fixup.py::test_transition_entry_pauses_actual_configured_evse_id",
    ],
    # Slice 2: second collection-time donor of the same 9 (bisected against
    # the full default-order prefix after bathroom_exhaust was scoped).
    "test_comfort_fan_away_veto_behavioral.py": [
        "test_dp_drain_target_value_stamp.py::test_debounce_first_none_tick_holds_pause",
        "test_evse_drain_precedence_session_b2b_i.py::test_force_charge_preempts_dp_pause_release",
        "test_evse_drain_precedence_session_b2b_ii.py::test_must_start_by_arm_skipped_when_fire_at_in_past",
        "test_evse_drain_precedence_session_b2c2_fixup.py::test_transition_entry_pauses_only_charging_evse_ids_multi_evse",
    ],
    # Reproduced pre-fix: 15 weather_manager + 4 dpm_drift_guard + 1 v5110.
    "test_identity_fusion_d2_d3_d4.py": [
        "test_v47x_weather_manager.py::TestApparentFallback::test_apparent_fallback_to_raw",
        "test_v4_7_18_dpm_drift_guard.py::TestCounterRestartResilience::test_restore_rehydrates_counter",
        "test_v5110_optimizer_hardening.py::TestD9WriteVolumeTripwire::test_rolling_window_evicts_old_timestamps",
    ],
    # Reproduced pre-fix: signals.EnergyConstraint left as MagicMock.
    "test_hvac_fan_control.py": [
        "test_v47x_weather_manager.py::TestEnergyConstraintApparentField::test_apparent_field_defaults_to_none",
    ],
    # Collect-time donor: binds an AWARE dt_util.utcnow at import, after the
    # NM files' own import-time naive write. Fixed victim-side (per-test pin).
    "test_v5_17_1_part3_seams.py": [
        "test_nm_cycle_c2_fixup.py::test_router_mute_exception_extras_promoted",
        "test_nm_cycle_c_routing_matrix.py::TestC4MuteShortcut::test_mute_expiry_auto_clears",
        "test_nm_image_delivery.py::TestD2ForceImmediateOverride::test_force_immediate_respects_silence_until",
    ],
    # Run-time donor (UNFIXED, slice 2): leaves entity_registry.async_get on a
    # registry whose lookups return None. Victims fixed victim-side (pin).
    "test_onboarding_simplify_slice1.py": [
        "test_envoy_auto_derive.py::TestValidateEnvoyConfig::test_full_pass",
        "test_ec_solar_entity_override.py::test_ec_solar_override_validation_resolves_override",
    ],
}


def _pair_ids():
    return [(d, v) for d, vs in sorted(DONOR_VICTIMS.items()) for v in vs]


@_hygiene_opt_in
@pytest.mark.parametrize("donor,victim", _pair_ids())
def test_victim_green_after_donor(donor, victim):
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONPATH": str(_REPO / "quality")}
    # Run the victim's WHOLE file (some leaks only bite after the victim
    # file's own earlier tests have run) and require the named node PASSED.
    vfile = victim.split("::", 1)[0]
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", str(_TESTS / donor), str(_TESTS / vfile),
         "-q", "-p", "no:cacheprovider", "--tb=short", "-rA"],
        cwd=_REPO, env=env, capture_output=True, text=True, timeout=300,
    )
    out = proc.stdout + proc.stderr
    assert f"PASSED quality/tests/{victim}" in out, out[-3000:]


# ---------------------------------------------------------------------------
# Mutation drills: re-introduce each donor's leak in a sandbox copy -> the
# matching anchor must go RED. (source_mutation: excluded from default run.)
# ---------------------------------------------------------------------------

_DRILLS = {
    # Revert the module-scoped, undone install to a never-undone one.
    "test_chatter_detector.py": ("    yield\n    mp.undo()\n", "    yield\n"),
    # Disable the restoring fixture.
    "test_identity_fusion_d2_d3_d4.py": (
        "@pytest.fixture(autouse=True)\ndef _scope_real_ha_patches",
        "def _scope_real_ha_patches",
    ),
    "test_appliance_coordinator_v1a.py": (
        "@pytest.fixture(autouse=True)\ndef _d7_restore_entity_registry_async_get",
        "def _d7_restore_entity_registry_async_get",
    ),
    "test_ac_ramp_master_option_persistence.py": (
        "with _d7_import_scope(attrs=True) as _D7_INSTALLED:",
        "with _d7_import_scope(prefixes=()) as _D7_INSTALLED:",
    ),
    "test_census_device_switches.py": (
        "with _d7_import_scope() as _D7_INSTALLED:",
        "with _d7_import_scope(prefixes=()) as _D7_INSTALLED:",
    ),
    "test_comfort_fan_away_veto_behavioral.py": (
        "with _d7_import_scope(attrs=True) as _D7_INSTALLED:",
        "with _d7_import_scope(prefixes=()) as _D7_INSTALLED:",
    ),
    "test_carrier_freshness.py": (
        "with _d7_import_scope(attrs=True) as _D7_INSTALLED:",
        "with _d7_import_scope(prefixes=()) as _D7_INSTALLED:",
    ),
    "test_zzz_v318_hvac_sensors.py": (
        "with _d7_import_scope(attrs=True) as _D7_INSTALLED:",
        "with _d7_import_scope(prefixes=()) as _D7_INSTALLED:",
    ),
    "test_onboarding_simplify_slice1.py": (
        "@pytest.fixture(autouse=True)\ndef _d7_restore_registries",
        "def _d7_restore_registries",
    ),
    # The borrowed fixture is bound into the file's namespace: unbind it.
    "test_room_create_prefill_filter.py": (
        "_d7_restore_registries = _slice1._d7_restore_registries\n",
        "",
    ),
    "test_v5_17_1_part3_seams.py": (
        "@pytest.fixture(autouse=True)\ndef _d7_tz_aware_dt",
        "def _d7_tz_aware_dt",
    ),
    "test_pc_observability_kill_switches.py": (
        "        if saved_util is not None:\n            if saved_parent_dt is _absent:",
        "        if False:\n            if saved_parent_dt is _absent:",
    ),
    # TEST-SUITE-PARALLEL-1: un-scope the per-test eviction.
    "test_oc_pillar_a_handshake.py": (
        'with import_scope(prefixes=("custom_components",), attrs=True):',
        "with import_scope(prefixes=()):",
    ),
    "test_oc_pillar_b_admin_surface.py": (
        'with import_scope(prefixes=("custom_components",), attrs=True):',
        "with import_scope(prefixes=()):",
    ),
    "test_optimization_coordinator.py": (
        'with import_scope(prefixes=("custom_components", "homeassistant"), attrs=True):',
        "with import_scope(prefixes=()):",
    ),
    # Un-scope the import block: restore nothing on exit.
    "test_hvac_fan_control.py": (
        "with _d7_import_scope() as _D7_INSTALLED:",
        "with _d7_import_scope(prefixes=()) as _D7_INSTALLED:",
    ),
}


# Drills whose anchor is a donor->victim pair (the reviewer-C shape:
# neuter the donor fix -> the victim goes red).
# Slice 2 round 3 retired the pair drills of bathroom_exhaust_occupancy and
# comfort_fan_away_veto_behavioral: dp_drain / evse now pin the dt object
# production reads (victim-side, needed for the full-suite order), so
# neutering either donor no longer turns the pair red. Both donors stay
# anchored by their residue drills (_DRILLS).
# D7-PERIMETER-PAIR-DRILL-STALE-1 (2026-12-16) retired the
# perimeter_alert_nm_routing pair drill: the victim
# (test_exterior_cycle2.py::test_vehicle_in_flight_guard_dedups_fused_edges)
# now clears the shared ``_pa_mod._scheduled`` itself before its anchor
# (xdist parity, victim-side), so neutering the donor's teardown clear can no
# longer turn the pair red (baseline_rc=0, mutated_rc=0 at every gate since
# v5.108.56). The donor clear stays as defense in depth (no residue drill;
# not currently load-bearing: neutering it left the donor + the three other
# files importing its module state green, review 12-16), and the
# DONOR_VICTIMS pair run (test_victim_green_after_donor) still anchors order
# safety.
_PAIR_DRILLS = {
    "test_identity_fusion_d2_d3_d4.py": (
        "@pytest.fixture(autouse=True)\ndef _scope_real_ha_patches",
        "def _scope_real_ha_patches",
    ),
    "test_hvac_fan_control.py": (
        "with _d7_import_scope() as _D7_INSTALLED:",
        "with _d7_import_scope(prefixes=()) as _D7_INSTALLED:",
    ),
}


@pytest.mark.source_mutation
@pytest.mark.parametrize("donor", sorted(_PAIR_DRILLS))
def test_drill_donor_fix_neutered_victim_goes_red(donor):
    swap_from, swap_to = _PAIR_DRILLS[donor]
    victim = DONOR_VICTIMS[donor][0]
    apply_mutation_in_sandbox(
        _TESTS / donor,
        swap_from=swap_from,
        swap_to=swap_to,
        anchor_test_file=_HERE,
        anchor_test_name=f"test_victim_green_after_donor[{donor}-{victim}]",
        expect="KILLED",
        timeout=600,
    )


@pytest.mark.source_mutation
@pytest.mark.parametrize("donor", sorted(_DRILLS))
def test_drill_donor_leak_reintroduced_goes_red(donor):
    swap_from, swap_to = _DRILLS[donor]
    apply_mutation_in_sandbox(
        _TESTS / donor,
        swap_from=swap_from,
        swap_to=swap_to,
        anchor_test_file=_HERE,
        anchor_test_name=f"test_donor_leaves_no_residue[{donor}]",
        expect="KILLED",
        timeout=600,
    )


# ---------------------------------------------------------------------------
# Beneficiary fixes: files that passed only because a donor's leak happened
# to suit them (exposed once the donor was scoped). Drill: undo the fix in a
# sandbox copy -> the file's own anchor goes RED when run alone.
# ---------------------------------------------------------------------------

_SELF_DRILLS = {
    "test_safeword_window.py": (
        "remaining = nm._perimeter_silence_until - _now()",
        "remaining = nm._perimeter_silence_until - datetime.utcnow()",
        "test_duke_45m_parses",
    ),
}


@pytest.mark.source_mutation
@pytest.mark.parametrize("target", sorted(_SELF_DRILLS))
def test_drill_beneficiary_fix_reverted_goes_red(target):
    swap_from, swap_to, anchor = _SELF_DRILLS[target]
    apply_mutation_in_sandbox(
        _TESTS / target,
        swap_from=swap_from,
        swap_to=swap_to,
        anchor_test_file=_TESTS / target,
        anchor_test_name=anchor,
        expect="KILLED",
        timeout=600,
    )


# Victim-side fixes anchored by a donor->victim pair: revert the victim's fix
# in a sandbox copy -> the pair goes RED.
_V4715_FIX = (
    'with _patch.dict(PresenceCoordinator._run_inference.__globals__, '
    '{"dt_util": _mock_dt}):'
)
_V4715_REVERT = (
    "from custom_components.universal_room_automation.domain_coordinators "
    "import presence as _pm\n        with _patch.object(_pm, 'dt_util', _mock_dt):"
)
def _unpin_nm_clock(src: str) -> str:
    return src.replace(
        "@pytest.fixture(autouse=True)\ndef _d7_naive_nm_clock",
        "def _d7_naive_nm_clock",
    )


# Slice 2 retired the victim-side drills for test_envoy_auto_derive,
# test_ec_solar_entity_override and test_nm_cycle_c2_fixup: their donors
# (onboarding_simplify_slice1, v5_17_1_part3_seams) are now fixed donor-side,
# so reverting the victim's own fix no longer turns the pair red. The pair
# is anchored by the donors' residue drills instead; the victim-side fixes
# stay as defense in depth.
#
# The per-test URA eviction donors (oc_pillar_a/b, optimization_coordinator)
# were left unscoped in slice 2 because their eviction HEALED collection-time
# stubs for later files. TEST-SUITE-PARALLEL-1 (2026-11-10) scoped them: under
# -n 6 --dist loadfile the heal only happened on whichever worker ran them,
# so serial and parallel failure sets disagreed. The victims exposed are fixed
# individually (see docs/planning/AUDIT_test_suite_parallel_2026_11.md).
_VICTIM_SIDE_DRILLS = {
    # TEST-SUITE-PARALLEL-1 (2026-11-10) retired the perimeter_alert_nm_routing,
    # sleep_fans_and_flash and v4715_universalize_veto drills: their donors
    # (oc_pillar_a/b) are now scoped donor-side, so reverting the victim's own
    # fix no longer turns the pair red. The donors are anchored by residue
    # drills (_DRILLS); the victim-side fixes stay as defense in depth.
    "test_nm_cycle_c_routing_matrix.py": (_unpin_nm_clock, "test_v5_17_1_part3_seams.py"),
    "test_nm_image_delivery.py": (_unpin_nm_clock, "test_v5_17_1_part3_seams.py"),
}


@pytest.mark.source_mutation
@pytest.mark.parametrize("target", sorted(_VICTIM_SIDE_DRILLS))
def test_drill_victim_fix_reverted_pair_goes_red(target):
    mutator, donor = _VICTIM_SIDE_DRILLS[target]
    victim = next(v for v in DONOR_VICTIMS[donor] if v.startswith(target))
    apply_mutation_in_sandbox(
        _TESTS / target,
        mutator=mutator,
        anchor_test_file=_HERE,
        anchor_test_name=f"test_victim_green_after_donor[{donor}-{victim}]",
        expect="KILLED",
        timeout=600,
    )


# ---------------------------------------------------------------------------
# import_scope unit anchors (slice 2: review s1 B-LOW / A-LOW-1 / A-LOW-2).
# A throwaway on-disk package stands in for a real one that outlives the
# scope; nothing under custom_components / homeassistant is touched.
# ---------------------------------------------------------------------------


@pytest.fixture
def _d7_tmp_pkg(tmp_path, monkeypatch):
    name = f"d7pkg_{os.getpid()}_{id(tmp_path)}"
    pkg = tmp_path / name
    pkg.mkdir()
    (pkg / "__init__.py").write_text("TABLE = {'a': 1}\n")
    (pkg / "child.py").write_text("X = 1\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    parent = importlib.import_module(name)
    yield name, parent
    for k in [k for k in sys.modules if k == name or k.startswith(name + ".")]:
        del sys.modules[k]


def test_import_scope_removes_parent_attr_of_popped_child(_d7_tmp_pkg):
    from _d7_isolation import import_scope

    name, parent = _d7_tmp_pkg
    with import_scope(prefixes=(name,)):
        importlib.import_module(f"{name}.child")
        assert getattr(parent, "child", None) is sys.modules[f"{name}.child"]
    assert f"{name}.child" not in sys.modules
    assert "child" not in vars(parent)
    assert _parent_attr_residue(prefixes=(name,)) == []


def test_import_scope_restores_parent_attr_of_replaced_child(_d7_tmp_pkg):
    from _d7_isolation import import_scope

    name, parent = _d7_tmp_pkg
    real = importlib.import_module(f"{name}.child")
    with import_scope(prefixes=(name,)):
        stub = types.ModuleType(f"{name}.child")
        sys.modules[f"{name}.child"] = stub
        parent.child = stub
    assert sys.modules[f"{name}.child"] is real
    assert parent.child is real


def _diverge_then_reimport(name, parent):
    """SUITE-ORDER-POLLUTION-1 shape: the parent attribute is the REAL child
    while sys.modules holds a collection-time STUB; a test inside the scope
    pops the stub and imports the real child afresh (new object, parent attr
    rebound to it)."""
    real = importlib.import_module(f"{name}.child")
    stub = types.ModuleType(f"{name}.child")
    sys.modules[f"{name}.child"] = stub
    assert parent.child is real
    return real, stub


def test_import_scope_parent_attr_returns_to_its_own_original_not_the_stub(_d7_tmp_pkg):
    from _d7_isolation import import_scope

    name, parent = _d7_tmp_pkg
    real, stub = _diverge_then_reimport(name, parent)
    with import_scope(prefixes=(name,)):
        del sys.modules[f"{name}.child"]
        fresh = importlib.import_module(f"{name}.child")
        assert fresh is not real and parent.child is fresh
    assert sys.modules[f"{name}.child"] is stub
    assert parent.child is real


def test_attrs_scope_repinning_the_real_child_leaves_parent_on_real_not_stub(_d7_tmp_pkg):
    """The exact live shape (_sighting_rig.import_real_modules): inside an
    attrs=True scope the block pins sys.modules[child] (and the parent attr)
    to the REAL module the parent already held. On exit sys.modules must go
    back to the stub, but the parent attribute must stay the real module --
    before the fix it was set to the stub, which is what broke
    ``from homeassistant.util import dt`` for every later file in a worker."""
    from _d7_isolation import import_scope

    name, parent = _d7_tmp_pkg
    real, stub = _diverge_then_reimport(name, parent)
    with import_scope(prefixes=(name,), attrs=True):
        sys.modules[f"{name}.child"] = real
        parent.child = real
    assert sys.modules[f"{name}.child"] is stub
    assert parent.child is real


def test_parent_attr_residue_detects_stale_child(_d7_tmp_pkg):
    name, _parent = _d7_tmp_pkg
    importlib.import_module(f"{name}.child")
    del sys.modules[f"{name}.child"]
    assert _parent_attr_residue(prefixes=(name,)) == [
        f"{name}.child: parent attribute is a stale module object"
    ]


def test_import_scope_guard_flags_in_place_mutation(_d7_tmp_pkg):
    from _d7_isolation import import_scope

    name, parent = _d7_tmp_pkg
    with pytest.raises(RuntimeError, match=rf"{name}\.TABLE"):
        with import_scope(prefixes=(name,), guard=True):
            parent.TABLE["b"] = 2
    # Reported, not undone (the documented limit).
    assert parent.TABLE == {"a": 1, "b": 2}
    # guard off (the default): silent, as documented.
    with import_scope(prefixes=(name,)):
        parent.TABLE["c"] = 3


def test_real_package_scope_restores_rebound_parent_attr(_d7_tmp_pkg):
    """The 2026-10-20 bill-cycle shape: a stub child is set aside, the real
    child is imported (rebinding the parent attribute), and on exit both
    sys.modules AND the parent attribute point at the stub again."""
    from _d7_isolation import real_package_scope

    name, parent = _d7_tmp_pkg
    stub = types.ModuleType(f"{name}.child")  # no __spec__ -> a stub
    sys.modules[f"{name}.child"] = stub
    parent.child = stub
    with real_package_scope(
        lambda n, m: n == f"{name}.child" and m.__spec__ is None,
        prefixes=(name,),
    ):
        real = importlib.import_module(f"{name}.child")
        assert real is not stub and real.X == 1
        assert parent.child is real
    assert sys.modules[f"{name}.child"] is stub
    assert parent.child is stub


def test_file_scope_restores_attr_write_on_existing_module(_d7_tmp_pkg):
    """A test that rebinds a function on a pre-existing module
    (``ha_er.async_get = fake``) gets it put back when the file ends."""
    from _d7_isolation import file_scope

    name, parent = _d7_tmp_pkg
    original = parent.TABLE
    gen = file_scope(prefixes=(name,))
    next(gen)
    parent.TABLE = {"fake": True}
    parent.ADDED = 1
    sys.modules[f"{name}.extra"] = types.ModuleType(f"{name}.extra")
    with pytest.raises(StopIteration):
        next(gen)
    assert parent.TABLE is original
    assert not hasattr(parent, "ADDED")
    assert f"{name}.extra" not in sys.modules


_ISOLATION = _TESTS / "_d7_isolation.py"


@pytest.mark.source_mutation
def test_drill_parent_attr_restore_neutered_goes_red():
    apply_mutation_in_sandbox(
        _ISOLATION,
        swap_from="        _restore_parent_attrs(before, after, parents_before)\n",
        swap_to="",
        anchor_test_file=_HERE,
        anchor_test_name="test_import_scope_removes_parent_attr_of_popped_child",
        expect="KILLED",
        timeout=600,
    )


@pytest.mark.source_mutation
def test_drill_guard_neutered_goes_red():
    apply_mutation_in_sandbox(
        _ISOLATION,
        swap_from="        if mutated:\n",
        swap_to="        if False:\n",
        anchor_test_file=_HERE,
        anchor_test_name="test_import_scope_guard_flags_in_place_mutation",
        expect="KILLED",
        timeout=600,
    )


# ---------------------------------------------------------------------------
# Multi-donor sets (slice 2): the victim fails only when ALL the listed files
# precede it (delta-debugged minimal set, default order). Anchor: run the set
# then the victim's whole file; the named node must PASS.
# ---------------------------------------------------------------------------

MULTI_DONOR_VICTIMS: dict[tuple[str, ...], list[str]] = {
    # ddmin over the 75-file default-order prefix -> these 4. Pre-fix: the
    # 10 identity_fusion suite failures (fresh-BLE / face legs judged
    # stale against a foreign clock). Fixed donor: test_carrier_freshness.
    # ddmin over the 35-file reduced prefix -> these 2. Pre-fix: the 6
    # v47x_dynamic_preset suite failures (re-imported dynamic_preset bound
    # the stub dt left on homeassistant.util). Fixed donor: pc_observability.
    (
        "test_optimizer_reserve_hard_deny.py",
        "test_pc_observability_kill_switches.py",
    ): [
        "test_v47x_dynamic_preset.py::TestWinterGateCalendarBoundary::test_jan_is_winter",
    ],
    # Exposed once the eviction donors were scoped (presence no longer
    # re-imported fresh): presence.py imported under a stub dt by one of
    # these. Fixed VICTIM-side (fs4 pins presence's own dt_util).
    (
        "test_fan_policy_oracle.py",
        "test_fan_sweep_trio.py",
        "test_hvac_excursion_d1_auto_release.py",
    ): [
        "test_identity_fusion_d2_d3_d4.py::test_fs4_person_sighting_emit_gated_under_suppression",
    ],
    # Second identity_fusion set (after carrier_freshness was fixed), ddmin
    # over a 76-file reduced prefix. Fixed donor: hvac_vacancy_sweep (frozen
    # clock left on the REAL dt via hvac's dt_util).
    (
        "test_hvac_evidence_clock.py",
        "test_hvac_excursion_d1_auto_release.py",
        "test_hvac_excursion_d1_observability.py",
        "test_hvac_vacancy_sweep_manual_on_guard.py",
    ): [
        "test_identity_fusion_d2_d3_d4.py::test_d2_ble_only_attaches_with_ble_provenance",
    ],
    (
        "test_bathroom_exhaust_occupancy_and_resend.py",
        "test_carrier_freshness.py",
        "test_census_ble_cancel_unrecognized.py",
        "test_census_device_switches.py",
    ): [
        "test_identity_fusion_d2_d3_d4.py::test_d2_ble_only_attaches_with_ble_provenance",
        "test_identity_fusion_d2_d3_d4.py::test_rev5_single_use_removes_arriving_legs_on_attach",
    ],
}


def _multi_ids():
    return [(d, v) for d, vs in MULTI_DONOR_VICTIMS.items() for v in vs]


def _run_set_then_victim(donors, victim) -> str:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONPATH": str(_REPO / "quality")}
    vfile = victim.split("::", 1)[0]
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", *[str(_TESTS / d) for d in donors],
         str(_TESTS / vfile), "-q", "-p", "no:cacheprovider", "--tb=short", "-rA"],
        cwd=_REPO, env=env, capture_output=True, text=True, timeout=300,
    )
    return proc.stdout + proc.stderr


@_hygiene_opt_in
@pytest.mark.parametrize(
    "donors,victim", _multi_ids(),
    ids=[f"{d[0]}+{len(d) - 1}-{v}" for d, v in _multi_ids()],
)
def test_victim_green_after_donor_set(donors, victim):
    out = _run_set_then_victim(donors, victim)
    assert f"PASSED quality/tests/{victim}" in out, out[-3000:]


# Round 3: identity_fusion now pins camera_census's own clock (victim-side,
# needed for the full-suite order), so neutering the hvac_vacancy_sweep or
# carrier_freshness donor fix no longer reds its set -- both drills retired.
# carrier_freshness keeps its residue drill; hvac_vacancy_sweep's per-test
# clock restore is defense in depth without a discriminating anchor.
_MULTI_DRILLS = {
    # No pc_observability entry: once test_optimization_coordinator's
    # eviction (imported by optimizer_reserve_hard_deny) was scoped,
    # dynamic_preset is no longer re-imported, so this pair stopped
    # discriminating its parent-attr leak. The generic _parent_attr_residue
    # probe still anchors it (residue drill).
}


@pytest.mark.source_mutation
@pytest.mark.parametrize("donor", sorted(_MULTI_DRILLS))
def test_drill_multi_donor_fix_neutered_victim_goes_red(donor):
    swap_from, swap_to = _MULTI_DRILLS[donor]
    donors, victims = next(
        (d, v) for d, v in MULTI_DONOR_VICTIMS.items() if donor in d
    )
    apply_mutation_in_sandbox(
        _TESTS / donor,
        swap_from=swap_from,
        swap_to=swap_to,
        anchor_test_file=_HERE,
        anchor_test_name=f"test_victim_green_after_donor_set[{donors[0]}+{len(donors) - 1}-{victims[0]}]",
        expect="KILLED",
        timeout=600,
    )


# Victim-side fix anchored by a multi-donor set: revert the victim's fix in a
# sandbox copy -> the set anchor goes RED.
# FACE-ARRIVAL-REBUILD-1 D5: the only entry pinned the victim-side clock fix
# inside `test_fs4_presence_get_face_for_camera_gated_under_suppression`; the
# re-pointed `test_fs4_person_sighting_emit_gated_under_suppression` reads no
# presence clock, so there is no victim fix left to revert. The multi-donor
# set above still runs the re-pointed test after its donors.
_MULTI_VICTIM_DRILLS: dict = {}


@pytest.mark.source_mutation
@pytest.mark.parametrize("victim", sorted(_MULTI_VICTIM_DRILLS))
def test_drill_victim_fix_reverted_set_goes_red(victim):
    swap_from, swap_to = _MULTI_VICTIM_DRILLS[victim]
    donors = next(d for d, vs in MULTI_DONOR_VICTIMS.items() if victim in vs)
    apply_mutation_in_sandbox(
        _TESTS / victim.split("::", 1)[0],
        swap_from=swap_from,
        swap_to=swap_to,
        anchor_test_file=_HERE,
        anchor_test_name=f"test_victim_green_after_donor_set[{donors[0]}+{len(donors) - 1}-{victim}]",
        expect="KILLED",
        timeout=600,
    )


# ---------------------------------------------------------------------------
# Slice 2 round 3 helper anchors (in-process, default run).
# ---------------------------------------------------------------------------


def test_other_dt_modules_returns_parent_attr_when_it_diverges(monkeypatch):
    from _d7_isolation import other_dt_modules

    util = types.ModuleType("homeassistant.util")
    primary = types.ModuleType("homeassistant.util.dt")
    parent_dt = types.ModuleType("homeassistant.util.dt")
    util.dt = parent_dt
    monkeypatch.setitem(sys.modules, "homeassistant.util", util)
    monkeypatch.setitem(sys.modules, "homeassistant.util.dt", primary)
    assert other_dt_modules() == [parent_dt]
    util.dt = primary
    assert other_dt_modules() == []


def test_restore_clocks_after_test_undoes_set_now_writes():
    from _d7_isolation import restore_clocks_after_test

    def _orig_now():
        return "orig-now"

    def _orig_utcnow():
        return "orig-utcnow"

    clock = types.SimpleNamespace(now=_orig_now, utcnow=_orig_utcnow)
    owner = types.SimpleNamespace(dt_util=clock)
    mock = types.SimpleNamespace(now=_orig_now, utcnow=_orig_utcnow)
    mp = pytest.MonkeyPatch()
    restore_clocks_after_test(
        mp, {"_automation_dt_util": clock, "_x_mod": owner, "_dt_mock": mock},
    )
    for c in (clock, mock):
        c.now = lambda: "frozen"
        c.utcnow = lambda: "frozen"
    mp.undo()
    assert clock.now is _orig_now
    assert clock.utcnow is _orig_utcnow
    # Review B (slice 2): _set_now also writes the file's own _dt_mock.
    assert mock.now is _orig_now
    assert mock.utcnow is _orig_utcnow


@pytest.mark.source_mutation
def test_drill_restore_clocks_neutered_goes_red():
    apply_mutation_in_sandbox(
        _ISOLATION,
        swap_from="                monkeypatch.setattr(t, attr, getattr(t, attr))\n",
        swap_to="                pass\n",
        anchor_test_file=_HERE,
        anchor_test_name="test_restore_clocks_after_test_undoes_set_now_writes",
        expect="KILLED",
        timeout=600,
    )


@pytest.mark.source_mutation
def test_drill_other_dt_modules_neutered_goes_red():
    apply_mutation_in_sandbox(
        _ISOLATION,
        swap_from="    return [parent] if parent is not None and parent is not primary else []\n",
        swap_to="    return []\n",
        anchor_test_file=_HERE,
        anchor_test_name="test_other_dt_modules_returns_parent_attr_when_it_diverges",
        expect="KILLED",
        timeout=600,
    )
