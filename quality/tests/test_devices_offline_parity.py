"""URA-V9-DASHBOARD-1 D1.3 — `sensor.ura_coordinator_manager_devices_offline`.

The sensor and the NM health reply (`house_status.health`) read ONE helper
(`house_status.offline_rollup`). Parity is checked on the same fixture, plus
registry-device grouping. Expected numbers are hand-counted from the fixture.
"""
from __future__ import annotations

import importlib
import types
from unittest.mock import MagicMock

import pytest

from custom_components.universal_room_automation.const import DOMAIN

hs = importlib.import_module("custom_components.universal_room_automation.house_status")
sensor_mod = importlib.import_module("custom_components.universal_room_automation.sensor")


class _St:
    def __init__(self, state, attrs=None):
        self.state = state
        self.attributes = attrs or {}


# entity -> device_id (None = in the registry but no device; absent = not registered)
_ENT_DEVICE = {
    "light.k1": "dev_shelly",
    "light.k2": "dev_shelly",          # same device as k1
    "sensor.k_temp": "dev_zigbee",
    "switch.k_loose": None,            # no device
    "fan.den": "dev_shelly",           # same device, other room
}

_UID_TO_EID = {
    "E1_unavailable_entities": "sensor.kitchen_diag_weird",   # registry, not slug
    "E2_unavailable_entities": "sensor.den_diag_weird",
    "E3_unavailable_entities": "sensor.office_diag_weird",
    # E4 (Garage) has no sensor registered -> not reporting
}


@pytest.fixture
def fixture_hass(monkeypatch):
    class _Reg:
        def async_get_entity_id(self, domain, platform, uid):
            return _UID_TO_EID.get(uid)

        def async_get(self, eid):
            if eid in _ENT_DEVICE:
                return types.SimpleNamespace(device_id=_ENT_DEVICE[eid])
            return None

    class _DReg:
        def async_get(self, dev_id):
            return {
                "dev_shelly": types.SimpleNamespace(name="Shelly Pro", name_by_user="Kitchen relay"),
                "dev_zigbee": types.SimpleNamespace(name="Aqara TH", name_by_user=None),
            }.get(dev_id)

    # Patch only the registry getters on the REAL helper modules (scoped by
    # monkeypatch); no sys.modules surgery.
    from homeassistant.helpers import device_registry as real_dr
    from homeassistant.helpers import entity_registry as real_er
    from homeassistant.helpers import issue_registry as real_ir
    monkeypatch.setattr(real_er, "async_get", lambda hass: _Reg())
    monkeypatch.setattr(real_dr, "async_get", lambda hass: _DReg())
    monkeypatch.setattr(real_ir, "async_get", lambda hass: types.SimpleNamespace(issues={}))

    states = {
        "sensor.kitchen_diag_weird": _St("5", {
            "actuator_count": 3,
            "unavailable_entities": [
                "light.k1", "light.k2", "sensor.k_temp", "switch.k_loose", "binary_sensor.k_unreg",
            ],
        }),
        "sensor.den_diag_weird": _St("1", {"actuator_count": 1, "unavailable_entities": ["fan.den"]}),
        "sensor.office_diag_weird": _St("0", {"actuator_count": 0, "unavailable_entities": []}),
        # slug decoy that a name-guesser would read
        "sensor.garage_unavailable_entities": _St("9", {"actuator_count": 9}),
    }
    hass = MagicMock()
    hass.states.get = lambda eid: states.get(eid)
    hass.data = {DOMAIN: {}}
    rooms = [
        types.SimpleNamespace(entry_id="E1", title="Kitchen", data={"entry_type": "room"}),
        types.SimpleNamespace(entry_id="E2", title="Den", data={"entry_type": "room"}),
        types.SimpleNamespace(entry_id="E3", title="Office", data={"entry_type": "room"}),
        types.SimpleNamespace(entry_id="E4", title="Garage", data={"entry_type": "room"}),
        types.SimpleNamespace(entry_id="Z", title="ZM", data={"entry_type": "zone_manager"}),
    ]
    hass.config_entries.async_entries = lambda domain: rooms
    return hass


def _sensor_read(hass):
    """Drive the REAL sensor methods with a minimal `self`."""
    from custom_components.universal_room_automation import sensor as sensor_mod
    cls = sensor_mod.DevicesOfflineSensor
    fake = types.SimpleNamespace(hass=hass, _roll={})
    cls._recompute(fake)
    return cls.native_value.fget(fake), cls.extra_state_attributes.fget(fake)


def test_devices_offline_parity(fixture_hass):
    state, attrs = _sensor_read(fixture_hass)
    health = {f.label: f.value for f in hs.health(fixture_hass).fields}
    # NM reply (unchanged text) on the same fixture.
    assert health["Kitchen"] == "5 unavailable (3 actuators)"
    assert health["Den"] == "1 unavailable (1 actuators)"
    assert "Office" not in health and "Garage" not in health
    assert health["rooms reporting"] == "3/4"
    # Sensor state = offline ENTITIES = the sum the NM reply lists.
    nm_total = sum(int(v.split()[0]) for k, v in health.items() if k in ("Kitchen", "Den"))
    assert state == nm_total == 6
    assert attrs["rooms_reporting"] == 3 and attrs["room_count"] == 4


def test_devices_offline_grouped_by_registry_device(fixture_hass):
    _state, attrs = _sensor_read(fixture_hass)
    rooms = {r["room"]: r for r in attrs["rooms"]}
    assert set(rooms) == {"Kitchen", "Den"}
    k = rooms["Kitchen"]["devices"]
    assert k == [
        {"device_id": "dev_shelly", "name": "Kitchen relay", "entities": ["light.k1", "light.k2"]},
        {"device_id": "dev_zigbee", "name": "Aqara TH", "entities": ["sensor.k_temp"]},
        {"device_id": None, "name": None, "entities": ["switch.k_loose"]},
        {"device_id": None, "name": None, "entities": ["binary_sensor.k_unreg"]},
    ]
    assert rooms["Den"]["devices"] == [
        {"device_id": "dev_shelly", "name": "Kitchen relay", "entities": ["fan.den"]},
    ]
    # dev_shelly (once, across two rooms) + dev_zigbee + 2 loose entities.
    assert attrs["device_count"] == 4


def test_devices_offline_registry_failure_is_unknown(monkeypatch, fixture_hass):
    def _boom(hass):
        raise RuntimeError("no registry")

    from homeassistant.helpers import entity_registry as real_er
    monkeypatch.setattr(real_er, "async_get", _boom)
    state, attrs = _sensor_read(fixture_hass)
    assert state is None
    assert attrs["rooms"] == []
    assert {f.label: f.value for f in hs.health(fixture_hass).fields}["rooms"] == "unknown"


@pytest.mark.asyncio
async def test_devices_offline_registered_under_cm_entry(monkeypatch):
    """Wire-in anchor for the setup call site: the REAL
    `sensor.async_setup_entry` CM branch adds a DevicesOfflineSensor."""
    from unittest.mock import AsyncMock
    from custom_components.universal_room_automation import aggregation as agg_mod

    monkeypatch.setattr(agg_mod, "async_setup_cm_hosted_aggregation_sensors", AsyncMock())
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    entry = MagicMock()
    entry.data = {"entry_type": "coordinator_manager"}
    entry.options = {}
    entry.entry_id = "cm"
    added: list = []
    await sensor_mod.async_setup_entry(hass, entry, lambda ents, *a, **k: added.extend(ents))
    hits = [e for e in added if type(e).__name__ == "DevicesOfflineSensor"]
    assert len(hits) == 1


def test_devices_offline_rooms_attribute_unrecorded():
    assert sensor_mod.DevicesOfflineSensor._unrecorded_attributes == frozenset({"rooms"})


def test_devices_offline_unknown_while_no_room_reports(fixture_hass):
    """Startup: 4 rooms, none of their sensors has a state yet -> None, not 0."""
    fixture_hass.states.get = lambda eid: None
    state, attrs = _sensor_read(fixture_hass)
    assert state is None
    assert attrs["room_count"] == 4 and attrs["rooms_reporting"] == 0


def test_devices_offline_zero_rooms_is_zero(fixture_hass):
    """No room entries at all -> a real 0 (nothing can be offline)."""
    fixture_hass.config_entries.async_entries = lambda domain: []
    state, _ = _sensor_read(fixture_hass)
    assert state == 0


def test_devices_offline_sensor_identity_and_cm_device():
    from custom_components.universal_room_automation import sensor as sensor_mod
    hass = MagicMock()
    s = sensor_mod.DevicesOfflineSensor(hass, MagicMock())
    assert s.unique_id == f"{DOMAIN}_devices_offline"
    assert s._attr_name == "Devices Offline"
    assert s.device_info["identifiers"] == {(DOMAIN, "coordinator_manager")}
