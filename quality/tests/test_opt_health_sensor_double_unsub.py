"""OPT-HEALTH-SENSOR-DOUBLE-UNSUB-1: optimizer sensors unsubscribe once.

_OptimizerCMSensorBase and RoomOptimizationHealthSensor stored their
SIGNAL_OPTIMIZER_FINDING_EMITTED unsub on ``_signal_unsubs`` (drained by
``async_will_remove_from_hass``) AND registered it with ``async_on_remove``.
HA's removal runs the on-remove callbacks and then
``async_will_remove_from_hass``, so the unsub ran twice and HA's dispatcher
logged ``Unable to remove unknown dispatcher``.

These tests drive the real ``async_added_to_hass`` against HA's REAL
dispatcher connect/remove functions (which only need ``hass.data``, so a
lightweight hass is used), then the real removal order
(``_call_on_remove_callbacks`` then ``async_will_remove_from_hass``). The
real ``async_dispatcher_connect`` is wrapped (monkeypatch, scoped) only to
count unsub calls; the warning itself is HA's own, asserted through caplog.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("homeassistant.helpers.dispatcher")

import homeassistant.helpers.dispatcher as ha_dispatcher  # noqa: E402

from custom_components.universal_room_automation import sensor as sen  # noqa: E402
from custom_components.universal_room_automation.const import DOMAIN  # noqa: E402
from custom_components.universal_room_automation.domain_coordinators.signals import (  # noqa: E402
    SIGNAL_OPTIMIZER_FINDING_EMITTED,
)

_WARNING = "Unable to remove unknown dispatcher"


class _Counter:
    def __init__(self, real):
        self.real = real
        self.calls = []  # unsub call counts, one per connect

    def connect(self, hass, signal, target):
        real_unsub = self.real(hass, signal, target)
        idx = len(self.calls)
        self.calls.append(0)

        def _unsub():
            self.calls[idx] += 1
            real_unsub()

        return _unsub


def _cm_sensor(hass):
    entry = SimpleNamespace(data={}, options={}, entry_id="cm1")
    return sen.OptimizerStatusSensor(hass, entry)


def _room_sensor(hass):
    coord = MagicMock()
    coord.hass = hass
    coord.entry = SimpleNamespace(data={"room_name": "Den"}, options={},
                                  entry_id="room1")
    ent = sen.RoomOptimizationHealthSensor(coord)
    ent.hass = hass
    return ent


def _listeners(hass):
    return dict(hass.data[ha_dispatcher.DATA_DISPATCHER].get(
        SIGNAL_OPTIMIZER_FINDING_EMITTED, {}))


async def _add_then_remove(monkeypatch, caplog, build):
    hass = SimpleNamespace(data={DOMAIN: {}})
    counter = _Counter(ha_dispatcher.async_dispatcher_connect)
    monkeypatch.setattr(ha_dispatcher, "async_dispatcher_connect",
                        counter.connect)
    ent = build(hass)
    ent.async_write_ha_state = MagicMock()
    await ent.async_added_to_hass()
    assert len(counter.calls) == 1, "expected one finding-signal listener"

    # Listener is live before removal and drives a state write.
    (target,) = _listeners(hass)
    target()
    assert ent.async_write_ha_state.call_count == 1

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        # HA Entity.__async_remove_impl order.
        ent._call_on_remove_callbacks()
        await ent.async_will_remove_from_hass()
    return hass, ent, counter


@pytest.mark.asyncio
async def test_cm_base_sensor_unsubscribes_once(monkeypatch, caplog):
    hass, ent, counter = await _add_then_remove(monkeypatch, caplog,
                                                _cm_sensor)
    assert counter.calls == [1], "unsub ran twice on removal"
    assert _WARNING not in caplog.text
    assert ent._signal_unsubs == []
    assert _listeners(hass) == {}, "listener still registered"


@pytest.mark.asyncio
async def test_room_health_sensor_unsubscribes_once(monkeypatch, caplog):
    hass, ent, counter = await _add_then_remove(monkeypatch, caplog,
                                                _room_sensor)
    assert counter.calls == [1], "unsub ran twice on removal"
    assert _WARNING not in caplog.text
    assert ent._signal_unsubs == []
    assert _listeners(hass) == {}, "listener still registered"
