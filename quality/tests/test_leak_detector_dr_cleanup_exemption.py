"""Leak detector exempts ONLY HA's device-registry cleanup Debouncer timer."""
from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from homeassistant.helpers.debounce import Debouncer

from _leak_exemptions import is_ha_device_registry_cleanup_timer as _exempt


def _handle_for(fn):
    deb = Debouncer(MagicMock(), logging.getLogger(__name__), cooldown=10, immediate=False, function=fn)
    return SimpleNamespace(_callback=deb._on_debounce, _args=())


def _named(module, name):
    def f():
        return None
    f.__module__, f.__name__ = module, name
    return f


def test_ha_device_registry_cleanup_timer_is_exempt():
    assert _exempt(
        _handle_for(_named("homeassistant.helpers.device_registry", "_async_cleanup")))


@pytest.mark.parametrize("module,name", [
    ("custom_components.universal_room_automation.coordinator", "_async_cleanup"),
    ("homeassistant.helpers.device_registry", "_something_else"),
    ("homeassistant.helpers.entity_registry", "_async_cleanup"),
])
def test_other_debouncers_are_not_exempt(module, name):
    assert not _exempt(_handle_for(_named(module, name)))


def test_plain_timer_is_not_exempt():
    loop = asyncio.new_event_loop()
    try:
        h = loop.call_later(10, lambda: None)
        assert not _exempt(h)
        h.cancel()
    finally:
        loop.close()



# Wire-in anchor: the REAL conftest detector judges a probe in a subprocess (same
# mechanism and rationale as test_leak_detector_selfcheck.py).
from test_leak_detector_selfcheck import _run_probe  # noqa: E402

_PROBE = '''
import asyncio, logging
from types import SimpleNamespace
import pytest
from homeassistant.helpers.debounce import Debouncer

def _f():
    return None
_f.__module__, _f.__name__ = {module!r}, "_async_cleanup"

@pytest.mark.asyncio
async def test_pending_debouncer_cooldown():
    hass = SimpleNamespace(loop=asyncio.get_running_loop())
    deb = Debouncer(hass, logging.getLogger("probe"), cooldown=600, immediate=False, function=_f)
    deb.async_schedule_call()  # leaves a call_later cooldown timer pending
'''


def test_real_detector_ignores_pending_ha_device_registry_cleanup():
    rc, out = _run_probe(_PROBE.format(module="homeassistant.helpers.device_registry"))
    assert rc == 0, out


def test_real_detector_still_fails_a_pending_ura_debouncer():
    rc, out = _run_probe(_PROBE.format(module="custom_components.universal_room_automation.coordinator"))
    assert rc != 0 and "Failed: Lingering timer after test" in out, out


def test_non_debouncer_owner_with_matching_function_is_not_exempt():
    class _Other:
        function = _named("homeassistant.helpers.device_registry", "_async_cleanup")

        def fire(self):
            return None
    assert not _exempt(SimpleNamespace(_callback=_Other().fire, _args=()))
