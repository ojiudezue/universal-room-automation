"""PERIMETER-VISIT-SWALLOWS-NEW-ARRIVAL-1 D2 (M5): a car follow-up rides the
exterior_person hazard, so the real NotificationManager starts no repeat
chain (`repeat_skipped_one_per_visit`) and the [audit] row carries
route_reason `visit_followup_vehicle`.

The kwargs below are the exact car follow-up kwargs that
test_perimeter_visit_followup.py::test_vehicle_followup_founding_case pins on
the perimeter side (title, severity, hazard_type, location, route_reason);
this file drives them through the real NM chain with the fake clock / DB of
test_nm_repeat_home_cap.
"""
from __future__ import annotations

import pytest

from test_nm_repeat_home_cap import _Rig  # noqa: E402

from custom_components.universal_room_automation.domain_coordinators import (
    notification_manager as nm_mod,
)
from custom_components.universal_room_automation.domain_coordinators.notification_manager import (
    AlertState,
)
from custom_components.universal_room_automation.domain_coordinators.base import Severity

SKIP = "repeat_skipped_one_per_visit"
CAR_FOLLOWUP = dict(
    coordinator_id="perimeter_alert",
    severity=Severity.CRITICAL,
    title="Perimeter Alert — Car arrived at Front Side PTZ",
    message=("Car arrived at Front Side PTZ at 08:10 during the visit that "
             "started at G5 Bullet 08:05."),
    hazard_type="exterior_person",
    location="front_side_ptz",
    snapshot_url=None,
    snapshot_path=None,
    route_reason="visit_followup_vehicle",
)


@pytest.fixture(autouse=True)
def _nm_pins(monkeypatch):
    # Same scoping as test_nm_exterior_person_no_repeat: the repeat engine for
    # non-life-safety CRITICALs runs only under NM_REPEAT_LIFE_SAFETY_ONLY
    # False, and the D4 home-awake quiet push is off. Literal gap.
    monkeypatch.setattr(nm_mod, "NM_REPEAT_LIFE_SAFETY_ONLY", False)
    monkeypatch.setattr(nm_mod, "NM_HOME_AWAKE_STATES", frozenset())
    monkeypatch.setattr(nm_mod, "PERIMETER_VISIT_GAP_S", 900)
    yield


@pytest.mark.asyncio
async def test_vehicle_followup_no_repeat_chain(monkeypatch):
    rig = _Rig(monkeypatch, "away")
    await rig.nm.async_notify(**CAR_FOLLOWUP)
    skipped = rig.rows(SKIP)
    assert len(skipped) == 1
    assert rig.nm.alert_state == AlertState.COOLDOWN
    assert rig.nm._repeat_unsub is None
    assert 300 not in rig.delays
    audit = rig.rows("visit_followup_vehicle")
    assert len(audit) >= 1
    assert all(r.get("hazard_type") in (None, "exterior_person") for r in audit)
