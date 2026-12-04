"""RESTORE-STATE-HA2026-11-COMPAT-1 (Review A/B LOW-2): the R1+R2 merge
force-off flag is discharged by the REAL Coordinator Manager unload, so a flag
the merged switch never consumed cannot force OFF a later reload."""

from __future__ import annotations

import asyncio
import importlib

import pytest

pytest.importorskip("homeassistant.helpers.frame")

from runtime_harness import StubConfigEntry, StubHass  # noqa: E402


@pytest.fixture(autouse=True)
def _real_homeassistant_modules():
    """Swap hand-made homeassistant stubs for the real modules and re-import
    the URA package fresh; restore exactly what was there afterwards."""
    import sys
    from unittest.mock import Mock

    def _stub(mod):
        f = getattr(mod, "__file__", None)
        return isinstance(mod, Mock) or not (isinstance(f, str) and f.endswith(".py"))

    pkg = "custom_components.universal_room_automation"

    def _ours(n):
        return n == pkg or n.startswith(pkg + ".")

    def _ha(n):
        return n == "homeassistant" or n.startswith("homeassistant.")

    saved = {n: m for n, m in sys.modules.items()
             if (_ha(n) and _stub(m)) or _ours(n)}
    for n in saved:
        sys.modules.pop(n, None)
    before = set(sys.modules)
    try:
        importlib.import_module("homeassistant.helpers.event")
        importlib.import_module(pkg)
        yield
    finally:
        for n in set(sys.modules) - before:
            if _ha(n) or _ours(n):
                sys.modules.pop(n, None)
        sys.modules.update(saved)


def _unload_cm(hass):
    init_mod = importlib.import_module("custom_components.universal_room_automation")
    const = importlib.import_module("custom_components.universal_room_automation.const")
    entry = StubConfigEntry("cm", const.ENTRY_TYPE_COORDINATOR_MANAGER, data={})

    async def _unload_platforms(_entry, _platforms):
        return True

    hass.config_entries.async_unload_platforms = _unload_platforms
    return asyncio.run(init_mod.async_unload_entry(hass, entry))


def test_cm_unload_discharges_r1r2_merge_force_off_flag():
    hass = StubHass()
    # Literal key, not the module constant: a renamed constant must go RED.
    hass.data["universal_room_automation"] = {
        "_r1r2_merge_force_off": True, "keep_me": 1}
    assert _unload_cm(hass) is True
    assert "_r1r2_merge_force_off" not in hass.data["universal_room_automation"]
    assert hass.data["universal_room_automation"]["keep_me"] == 1


def test_cm_unload_without_flag_is_noop():
    hass = StubHass()
    hass.data["universal_room_automation"] = {"keep_me": 1}
    assert _unload_cm(hass) is True
    assert hass.data["universal_room_automation"] == {"keep_me": 1}
