"""HVAC-ANOMALY-BLIND-1 residual A (D4) — behavioural ctor twin of
test_v465_observability_gap.py::test_all_coordinators_pass_suppression_set_to_anomaly_detector.

Runs each coordinator's REAL setup method (HVAC `_setup_diagnostics`, the
others' `async_setup`) until it constructs its AnomalyDetector, then asserts
the detector it built carries the module's `*_UNWIRED_METRICS` declaration
(and still the suppression set). The capture wraps the REAL AnomalyDetector
class, so the assertion reads `det._unwired_metric_names` off a real detector;
setup is stopped right after construction by a BaseException sentinel so no
listener/timer side effects run.

Drill: delete the `unwired_metric_names=` kwarg at any ONE ctor site → exactly
that parametrized case goes RED.
"""
from __future__ import annotations

import asyncio
import os
import sys
from unittest.mock import MagicMock

import pytest

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

_HERE = os.path.dirname(__file__)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import _anomaly_noop_scenario as NOOP  # noqa: E402

_P = "custom_components.universal_room_automation.domain_coordinators."
# Suite-order hygiene: see _anomaly_noop_scenario.import_isolated.
(diag, hvac_mod, hvac_const, mf_mod, presence_mod, safety_mod, security_mod) = (
    NOOP.import_isolated(
        _P + "coordinator_diagnostics", _P + "hvac", _P + "hvac_const",
        _P + "music_following", _P + "presence", _P + "safety", _P + "security",
    )
)
assert diag is NOOP._diag()


@pytest.fixture(autouse=True)
def _isolated_modules(monkeypatch):
    NOOP.reinstall(monkeypatch)

_REAL_DETECTOR = diag.AnomalyDetector


class _Built(BaseException):
    """Stops setup right after the detector is constructed."""

    def __init__(self, det):
        super().__init__("detector built")
        self.det = det


def _capturing_detector(*args, **kwargs):
    raise _Built(_REAL_DETECTOR(*args, **kwargs))


def _hass():
    hass = MagicMock()
    hass.data = {"universal_room_automation": {}}
    hass.config_entries.async_entries.return_value = []
    hass.is_running = True
    return hass


def _setup_call(site):
    hass = _hass()
    if site == "hvac":
        coord = hvac_mod.HVACCoordinator.__new__(hvac_mod.HVACCoordinator)
        coord.hass = hass
        return coord._setup_diagnostics()
    if site == "security":
        return security_mod.SecurityCoordinator(hass).async_setup()
    if site == "safety":
        return safety_mod.SafetyCoordinator(hass).async_setup()
    if site == "music_following":
        return mf_mod.MusicFollowingCoordinator(hass).async_setup()
    if site == "presence":
        return presence_mod.PresenceCoordinator(hass).async_setup()
    raise KeyError(site)


# (module owning the constant the ctor site reads, constant name, a REAL metric
# of that coordinator used as a non-empty probe, suppression constant).
# The probe matters: three coordinators declare an EMPTY set, and an empty set
# is indistinguishable from "kwarg missing" (the ctor default) — Bug Class #63.
# Patching the constant to a non-empty probe makes the kwarg load-bearing.
_SITES = {
    # HVAC-HEALTH-ANOMALY D2: comfort_deviation_hours is no longer declared;
    # the probe is a REAL declared HVAC metric.
    "hvac": (hvac_mod, "HVAC_UNWIRED_METRICS", "override_frequency",
             hvac_const.HVAC_SUPPRESSED_FROM_PERSISTENCE),
    "security": (security_mod, "SECURITY_UNWIRED_METRICS", "alert_trigger_frequency",
                 security_mod.SECURITY_SUPPRESSED_FROM_PERSISTENCE),
    "safety": (safety_mod, "SAFETY_UNWIRED_METRICS", "active_hazard_count",
               safety_mod.SAFETY_SUPPRESSED_FROM_PERSISTENCE),
    "music_following": (mf_mod, "MUSIC_FOLLOWING_UNWIRED_METRICS", "cooldown_frequency",
                        mf_mod.MUSIC_FOLLOWING_SUPPRESSED_FROM_PERSISTENCE),
    "presence": (presence_mod, "PRESENCE_UNWIRED_METRICS", "census_count",
                 presence_mod.PRESENCE_SUPPRESSED_FROM_PERSISTENCE),
}


@pytest.mark.parametrize("site", sorted(_SITES))
def test_coordinator_builds_detector_with_unwired_declaration(site, monkeypatch):
    # Each setup imports `from .coordinator_diagnostics import AnomalyDetector`
    # at call time; patch the module object that import will resolve to.
    mod_name = diag.__name__
    targets = {id(diag): diag}
    live = sys.modules.get(mod_name)
    if live is not None:
        targets[id(live)] = live
    for m in targets.values():
        monkeypatch.setattr(m, "AnomalyDetector", _capturing_detector)
    # music_following binds the class at module import (top-level import).
    monkeypatch.setattr(mf_mod, "AnomalyDetector", _capturing_detector)

    owner, const_name, probe_metric, suppressed = _SITES[site]
    probe = frozenset({probe_metric})
    monkeypatch.setattr(owner, const_name, probe)

    with pytest.raises(_Built) as built:
        asyncio.run(_setup_call(site))
    det = built.value.det
    assert probe_metric in det.metric_names
    assert det._unwired_metric_names == probe
    assert det._suppressed_metric_names == suppressed


def test_expected_declarations():
    """The declarations themselves (plan D4)."""
    # ANOMALY-METRIC-DISPOSITION-1 (2026-11-06) undeclared
    # egress_pause_frequency and entry_anomaly_score.
    # HVAC-HEALTH-ANOMALY D2: comfort_deviation_hours dropped -> empty.
    assert hvac_const.HVAC_UNWIRED_METRICS == frozenset()
    assert security_mod.SECURITY_UNWIRED_METRICS == frozenset()
    assert presence_mod.PRESENCE_UNWIRED_METRICS == frozenset()
    assert safety_mod.SAFETY_UNWIRED_METRICS == frozenset()
    assert mf_mod.MUSIC_FOLLOWING_UNWIRED_METRICS == frozenset()


def test_hvac_ctor_passes_the_empty_unwired_set(monkeypatch):
    """HVAC-HEALTH-ANOMALY D2: with the constant empty, the HVAC ctor still
    passes it (the real, unpatched declaration reaches the detector)."""
    mod_name = diag.__name__
    targets = {id(diag): diag}
    live = sys.modules.get(mod_name)
    if live is not None:
        targets[id(live)] = live
    for m in targets.values():
        monkeypatch.setattr(m, "AnomalyDetector", _capturing_detector)
    with pytest.raises(_Built) as built:
        asyncio.run(_setup_call("hvac"))
    det = built.value.det
    assert det._unwired_metric_names == frozenset()
    assert list(det.metric_names) == ["short_cycle_rate", "override_frequency"]
    assert det._suppressed_metric_names == frozenset()
