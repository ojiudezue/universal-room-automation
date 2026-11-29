"""Leak-detector exemptions for HA-internal timers (used by conftest)."""
from __future__ import annotations


def is_ha_device_registry_cleanup_timer(handle) -> bool:
    """HA's OWN device-registry cleanup Debouncer cooldown, not a URA leak.

    ``dr.async_load()`` wires ``debounced_cleanup`` (homeassistant/helpers/
    device_registry.py, Debouncer(function=_async_cleanup, cooldown=CLEANUP_DELAY)).
    Its cooldown timer can still be pending when a test that loads the device
    registry tears down; whether it is depends on run timing (2026-11-29:
    test_crossing_ledger_wiring::test_g7_own_camera_route_for_unresolved_input
    errored in 1 of 3 serial runs and in xdist runs with and without the compile
    cache; never alone). Exempted by owner identity only — any other timer,
    including every URA Debouncer, still fails the detector."""
    owner = getattr(getattr(handle, "_callback", None), "__self__", None)
    if owner is None or type(owner).__name__ != "Debouncer":
        return False
    fn = getattr(owner, "function", None)
    return (getattr(fn, "__module__", "") == "homeassistant.helpers.device_registry"
            and getattr(fn, "__name__", "") == "_async_cleanup")
