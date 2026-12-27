"""OPTIMIZER-META-NEVER-PAGES-1 (2026-11-04): META findings never page NM.

Drives the real ``OptimizationCoordinator._notify_if_severe`` with a
signature-binding fake NM (same harness as test_nm_notify_signature_sites).
Mutation anchor: delete the META guard in ``_notify_if_severe`` →
test_meta_critical_does_not_page goes RED.
"""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

import test_notification_manager  # noqa: F401  (order-hardening, see sibling)
from test_nm_notify_signature_sites import _BindingNM, DOMAIN

from custom_components.universal_room_automation.domain_coordinators.optimization import (
    OptimizationCoordinator, OptimizationFinding, OptimizationDimension,
)


def _coord(nm):
    coord = OptimizationCoordinator.__new__(OptimizationCoordinator)
    coord.hass = SimpleNamespace(data={DOMAIN: {"notification_manager": nm}})
    coord._notify_dedup_state = {}
    coord._notify_dedup_just_set = set()
    return coord


def _finding(dimension, severity, key):
    return OptimizationFinding(
        timestamp=datetime.utcnow().isoformat(),
        level="house", target_id="house",
        dimension=dimension, severity=severity,
        confidence=0.95, score=0.0,
        description=(
            "findings_recent is truncated (0 of 20 shown)... running blind"
        ),
        payload={"source": "llm"},
        dedup_key=(key, "house"),
    )


@pytest.mark.asyncio
async def test_meta_critical_does_not_page():
    nm = _BindingNM()
    await _coord(nm)._notify_if_severe(
        _finding(OptimizationDimension.META, "critical", "llm_meta_c"))
    assert nm.bound == []


@pytest.mark.asyncio
async def test_meta_high_does_not_page(monkeypatch):
    # Review L2: force the HIGH->digest defer gate OFF (as if an operator
    # had allowlisted "meta"), so only the META guard can stop the page.
    from custom_components.universal_room_automation.domain_coordinators import (
        _nm_cycle_a,
    )
    monkeypatch.setattr(
        _nm_cycle_a, "should_defer_high_to_digest", lambda hass, f: False)
    nm = _BindingNM()
    await _coord(nm)._notify_if_severe(
        _finding(OptimizationDimension.META, "high", "llm_meta_h"))
    assert nm.bound == []


@pytest.mark.asyncio
@pytest.mark.parametrize("dim", ["meta", "META"])
async def test_meta_string_dimension_does_not_page(dim):
    nm = _BindingNM()
    await _coord(nm)._notify_if_severe(_finding(dim, "critical", "llm_meta_s"))
    assert nm.bound == []


@pytest.mark.asyncio
async def test_non_meta_critical_still_pages():
    nm = _BindingNM()
    await _coord(nm)._notify_if_severe(
        _finding(OptimizationDimension.SENSOR_HEALTH, "critical", "sh_c"))
    assert len(nm.bound) == 1


# Behavioural replacement for the former source-grep
# test_nm_cycle_a2_knob_surface.py::test_optimizer_consumer_wired_to_should_defer_helper
# (its fixed 3000-char window broke when the META guard landed above the gate).
@pytest.mark.asyncio
@pytest.mark.parametrize("defer,expected_pages", [(True, 0), (False, 1)])
async def test_high_finding_honours_should_defer_helper(
    monkeypatch, defer, expected_pages,
):
    from custom_components.universal_room_automation.domain_coordinators import (
        _nm_cycle_a,
    )
    calls = []

    def _fake(hass, finding):
        calls.append(finding)
        return defer

    monkeypatch.setattr(_nm_cycle_a, "should_defer_high_to_digest", _fake)
    nm = _BindingNM()
    f = _finding(OptimizationDimension.SENSOR_HEALTH, "high", "sh_h")
    await _coord(nm)._notify_if_severe(f)
    assert calls == [f]
    assert len(nm.bound) == expected_pages


# ---------------------------------------------------------------------------
# OPTIMIZER-META-NEVER-PAGES-1 residual (2026-12-27): LLM findings are capped
# at HIGH for paging. The real defer gate (no allowlist configured) is used.
# ---------------------------------------------------------------------------

def _llm(dimension, severity, key):
    f = _finding(dimension, severity, key)
    f.created_by = "tier2_llm"  # literal, not the imported const
    return f


@pytest.mark.asyncio
async def test_llm_critical_sensor_health_takes_high_route_not_page():
    nm = _BindingNM()
    coord = _coord(nm)
    f = _llm(OptimizationDimension.SENSOR_HEALTH, "critical", "llm_sh_c")
    await coord._notify_if_severe(f)
    assert nm.bound == []
    # Stored severity untouched: the object handed to persistence is unchanged.
    assert f.severity == "critical"
    # Deferred before the dedup latch, exactly like any other digest HIGH.
    assert coord._notify_dedup_state == {}


@pytest.mark.asyncio
async def test_llm_critical_allowlisted_pages_as_high(monkeypatch):
    from custom_components.universal_room_automation.domain_coordinators import (
        _nm_cycle_a,
    )
    seen = []

    def _fake(hass, finding):
        seen.append(finding.severity)
        return False  # as if sensor_health were allowlisted

    monkeypatch.setattr(_nm_cycle_a, "should_defer_high_to_digest", _fake)
    nm = _BindingNM()
    f = _llm(OptimizationDimension.SENSOR_HEALTH, "critical", "llm_sh_a")
    await _coord(nm)._notify_if_severe(f)
    assert seen == ["high"]
    assert len(nm.bound) == 1
    assert nm.bound[0].arguments["severity"].name == "HIGH"
    assert f.severity == "critical"


@pytest.mark.asyncio
async def test_deterministic_critical_still_pages_immediately():
    nm = _BindingNM()
    f = _finding(OptimizationDimension.SENSOR_HEALTH, "critical", "t1_sh_c")
    assert f.created_by == "tier1"
    await _coord(nm)._notify_if_severe(f)
    assert len(nm.bound) == 1


@pytest.mark.asyncio
async def test_llm_meta_critical_still_never_pages(monkeypatch):
    from custom_components.universal_room_automation.domain_coordinators import (
        _nm_cycle_a,
    )
    monkeypatch.setattr(
        _nm_cycle_a, "should_defer_high_to_digest", lambda hass, f: False)
    nm = _BindingNM()
    await _coord(nm)._notify_if_severe(
        _llm(OptimizationDimension.META, "critical", "llm_meta_c2"))
    assert nm.bound == []


def test_llm_sensor_health_rows_not_swallowed_by_stuck_sensor_suppressor():
    coord = _coord(_BindingNM())
    coord._sensor_health_last_persisted = {}
    first = _llm(OptimizationDimension.SENSOR_HEALTH, "medium", "llm_sh_p")
    second = _llm(OptimizationDimension.SENSOR_HEALTH, "critical", "llm_sh_p")
    assert coord._filter_repeat_sensor_health([first]) == [first]
    assert coord._filter_repeat_sensor_health([second]) == [second]
    # Deterministic repeats are still suppressed (unchanged behaviour).
    t1a = _finding(OptimizationDimension.SENSOR_HEALTH, "high", "t1_p")
    t1b = _finding(OptimizationDimension.SENSOR_HEALTH, "high", "t1_p")
    assert coord._filter_repeat_sensor_health([t1a]) == [t1a]
    assert coord._filter_repeat_sensor_health([t1b]) == []
