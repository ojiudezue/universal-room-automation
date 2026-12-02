"""PRESENCE-DIAG-SENSOR-FROZEN-1: PresenceDiagnosticSensor must re-write its
state on every SIGNAL_PRESENCE_ENTITIES_UPDATE (it was a boot snapshot), and
drop the listener when the entity is removed.

Behavioural: drives the real async_added_to_hass with a minimal in-test
dispatcher (signal -> list of callbacks, connect returns an unsubscribe);
asserts the written attributes change between signals.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from homeassistant.helpers import dispatcher as ha_dispatcher

from custom_components.universal_room_automation import aggregation

from custom_components.universal_room_automation.const import DOMAIN
from custom_components.universal_room_automation.domain_coordinators.signals import (
    SIGNAL_PRESENCE_ENTITIES_UPDATE,
)
from custom_components.universal_room_automation.sensor import (
    PresenceDiagnosticSensor,
)


class _Bus:
    def __init__(self):
        self.subs = {}

    def connect(self, hass, signal, target):
        self.subs.setdefault(signal, []).append(target)

        def _unsub():
            self.subs[signal].remove(target)

        return _unsub

    def send(self, signal):
        for cb in list(self.subs.get(signal, [])):
            cb()


@pytest.fixture
def bus(monkeypatch):
    b = _Bus()
    monkeypatch.setattr(ha_dispatcher, "async_dispatcher_connect", b.connect)
    monkeypatch.setattr(aggregation, "_get_room_coordinators", lambda h: [object()])
    return b


def _veto(scope):
    return SimpleNamespace(fired=True, confidence=0.5, reason="r", scope=scope)


async def _make():
    hass = MagicMock()
    hass.data = {}
    presence = SimpleNamespace(_last_veto_decision=_veto("house"))
    hass.data[DOMAIN] = {"coordinator_manager": SimpleNamespace(
        coordinators={"presence": presence}
    )}
    ent = PresenceDiagnosticSensor(hass, MagicMock())
    ent.entity_id = "sensor.ura_presence_coordinator_presence_diagnostics"
    writes = []
    ent.async_write_ha_state = lambda: writes.append(
        (ent.native_value, ent.extra_state_attributes["last_veto_decision"]["scope"])
    )
    await ent.async_added_to_hass()
    writes.clear()
    return ent, presence, writes


@pytest.mark.asyncio
async def test_presence_diag_rewrites_on_each_presence_refresh(bus):
    ent, presence, writes = await _make()
    bus.send(SIGNAL_PRESENCE_ENTITIES_UPDATE)
    presence._last_veto_decision = _veto("zone_2")
    bus.send(SIGNAL_PRESENCE_ENTITIES_UPDATE)
    assert writes == [("house", "house"), ("zone_2", "zone_2")]
    ent._call_on_remove_callbacks()


@pytest.mark.asyncio
async def test_presence_diag_listener_removed_on_entity_removal(bus):
    ent, presence, writes = await _make()
    assert len(bus.subs[SIGNAL_PRESENCE_ENTITIES_UPDATE]) == 1
    ent._call_on_remove_callbacks()
    assert bus.subs[SIGNAL_PRESENCE_ENTITIES_UPDATE] == []
    bus.send(SIGNAL_PRESENCE_ENTITIES_UPDATE)
    assert writes == []



@pytest.mark.asyncio
async def test_presence_diag_attrs_all_unrecorded(bus):
    """Review M1: every attribute this sensor publishes stays out of the
    recorder (it now writes ~3/min). Drift guard: a new attribute must be
    added to _unrecorded_attributes too."""
    ent, _presence, _writes = await _make()
    attrs = ent.extra_state_attributes
    assert "zone_verdicts" in attrs and "last_veto_decision" in attrs
    assert set(attrs) <= PresenceDiagnosticSensor._unrecorded_attributes
    ent._call_on_remove_callbacks()
