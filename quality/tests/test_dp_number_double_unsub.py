"""DP-NUMBER-DOUBLE-UNSUB-1: deferred-push number knobs unsubscribe once.

Four number entities wait for their coordinator through a dispatcher
listener. The callback unsubscribes after a successful push; the same
unsub was ALSO registered with ``async_on_remove``, so removing the entity
called it a second time and HA logged ``Unable to remove unknown
dispatcher``. The fix reuses the B-M7 ``_safe_unsub`` guard.

These tests drive the real entities' ``async_added_to_hass`` and HA's real
``Entity._call_on_remove_callbacks`` (what removal / add-abort runs). Only
``async_dispatcher_connect`` is replaced, by a recorder that counts unsub
calls (HA's real dispatcher logs the warning on the 2nd call; we assert the
cause: the unsub is called exactly once). Scoped via monkeypatch.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("homeassistant.helpers.dispatcher")

import homeassistant.helpers.dispatcher as ha_dispatcher  # noqa: E402

from custom_components.universal_room_automation.const import DOMAIN  # noqa: E402
from custom_components.universal_room_automation import number as num  # noqa: E402

_CLIMATE = "climate.test_zone_1"


def _entry():
    return SimpleNamespace(data={}, options={}, entry_id="e1")


def _peak(hass):
    return num.PeakBufferTargetNumber(hass, _entry(), 80, 30, 95)


def _lead(hass):
    return num.ArbitrageChargeLeadTimeNumber(hass, _entry())


def _kwh(hass):
    cls = num._hvac_zone_kwh_threshold_factory(
        zone_id="zone_1", zone_name="Zone 1", climate_entity=_CLIMATE,
    )
    ent = cls(hass, _entry())

    async def _no_last_state():
        return None

    ent.async_get_last_state = _no_last_state
    return ent


def _dp(hass):
    return num._build_dp_numbers()[0](hass, _entry())


CASES = [
    pytest.param(_peak, id="peak_buffer_target"),
    pytest.param(_lead, id="arbitrage_lead_time"),
    pytest.param(_kwh, id="hvac_zone_kwh_threshold"),
    pytest.param(_dp, id="dp_factory"),
]


class _Dispatcher:
    """Stands in for async_dispatcher_connect; counts unsub calls."""

    def __init__(self):
        self.listeners = []  # [callback, unsub_count]

    def connect(self, hass, signal, target):
        rec = [target, 0]
        self.listeners.append(rec)

        def _unsub():
            rec[1] += 1

        return _unsub

    def fire(self):
        for target, count in list(self.listeners):
            if count == 0:
                target()


def _install_manager(hass):
    zone = SimpleNamespace(climate_entity=_CLIMATE, kwh_rate_threshold=None)
    hvac = SimpleNamespace(_zone_manager=SimpleNamespace(zones={"zone_1": zone}))
    manager = SimpleNamespace(coordinators={"energy": MagicMock(), "hvac": hvac})
    hass.data[DOMAIN]["coordinator_manager"] = manager
    return manager


async def _add_deferred(monkeypatch, build):
    disp = _Dispatcher()
    monkeypatch.setattr(ha_dispatcher, "async_dispatcher_connect", disp.connect)
    hass = SimpleNamespace(data={DOMAIN: {}})  # no manager -> first push fails
    ent = build(hass)
    await ent.async_added_to_hass()
    assert len(disp.listeners) == 1, "expected one deferred-push listener"
    return hass, ent, disp


@pytest.mark.asyncio
@pytest.mark.parametrize("build", CASES)
async def test_deferred_push_then_remove_unsubscribes_once(monkeypatch, build):
    hass, ent, disp = await _add_deferred(monkeypatch, build)

    manager = _install_manager(hass)
    disp.fire()
    pushed = bool(manager.coordinators["energy"].method_calls) or (
        manager.coordinators["hvac"]._zone_manager.zones["zone_1"].kwh_rate_threshold
        is not None
    )
    assert pushed, "deferred push did not land on the signal"
    assert disp.listeners[0][1] == 1, "callback should unsub after a good push"

    ent._call_on_remove_callbacks()  # entity removal
    assert disp.listeners[0][1] == 1, (
        "unsub called again on removal -> HA 'Unable to remove unknown dispatcher'"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("build", CASES)
async def test_remove_before_ready_still_unsubscribes(monkeypatch, build):
    """No push ever lands: removal must drop the listener exactly once."""
    hass, ent, disp = await _add_deferred(monkeypatch, build)
    ent._call_on_remove_callbacks()
    assert disp.listeners[0][1] == 1
    # A later fire after removal pushes nothing.
    manager = _install_manager(hass)
    disp.fire()
    assert manager.coordinators["energy"].method_calls == []
