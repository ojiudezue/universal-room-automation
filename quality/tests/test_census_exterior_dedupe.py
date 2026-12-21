"""Property census: a camera on BOTH the egress and the perimeter list is one
camera (operator 2026-12-21: camera.doorbell_lite is a door camera and an
outside camera). Drives the real ``PersonCensus._calculate_property_census``;
only the config-list read and the camera manager are stubbed."""
from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock

import pytest

from custom_components.universal_room_automation.camera_census import PersonCensus
from custom_components.universal_room_automation.const import (
    CONF_EGRESS_CAMERAS,
    CONF_PERIMETER_CAMERAS,
)

BOTH = "binary_sensor.doorbell_lite_person_occupancy"
EGRESS_ONLY = "binary_sensor.front_door_person"
PERIM_ONLY = "binary_sensor.driveway_person"


class _St:
    def __init__(self, state):
        self.state = state


class _States:
    def __init__(self, m):
        self._m = {k: _St(v) for k, v in m.items()}

    def get(self, eid):
        return self._m.get(eid)


def _census(lists, states, cross_validation=True):
    hass = MagicMock()
    hass.states = _States(states)
    cm = MagicMock()
    cm.get_platform_for_camera = lambda eid: "frigate"
    census = PersonCensus(hass, cm)
    census._get_integration_camera_list = lambda key: list(lists.get(key, []))
    census._is_cross_validation_enabled = lambda: cross_validation
    return census


@pytest.mark.asyncio
async def test_camera_on_both_lists_counts_once_with_cross_validation():
    c = _census(
        {CONF_EGRESS_CAMERAS: [EGRESS_ONLY, BOTH], CONF_PERIMETER_CAMERAS: [BOTH, PERIM_ONLY]},
        {BOTH: "on", EGRESS_ONLY: "off", PERIM_ONLY: "off"},
    )
    res = await c._calculate_property_census(datetime(2026, 12, 21, 12, 0))
    assert res.total_persons == 1
    assert res.unidentified_count == 1


@pytest.mark.asyncio
async def test_distinct_cameras_on_each_list_still_both_count():
    c = _census(
        {CONF_EGRESS_CAMERAS: [EGRESS_ONLY, BOTH], CONF_PERIMETER_CAMERAS: [BOTH, PERIM_ONLY]},
        {BOTH: "on", EGRESS_ONLY: "on", PERIM_ONLY: "on"},
    )
    res = await c._calculate_property_census(datetime(2026, 12, 21, 12, 0))
    assert res.total_persons == 3
