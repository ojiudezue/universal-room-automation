"""DECISION-TRAINING-MODE-1 D5: the Coordinator Manager "Show setup page" switch.

Runs in a CLEAN interpreter (subprocess) against the REAL Home Assistant package and the REAL URA switch module
(same reason as test_nm_panel_entities.py: fake-HA modules mutate ``homeassistant.*`` in a full-suite process).

Covers: registration by the CM entry's switch platform (wire-in), entity_id / unique_id / name, default ON,
restore of on / off, ignore of unavailable / unknown, and toggle.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

_SCRIPT = textwrap.dedent(r'''
    import asyncio, sys, logging
    logging.disable(logging.CRITICAL)
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    sys.path.insert(0, ROOT)
    from homeassistant.helpers.restore_state import RestoreEntity
    from custom_components.universal_room_automation import switch as sw
    from custom_components.universal_room_automation.const import (
        CONF_ENTRY_TYPE, ENTRY_TYPE_COORDINATOR_MANAGER, ENTRY_TYPE_INTEGRATION, DOMAIN)

    async def _noop(self):
        return None
    RestoreEntity.async_added_to_hass = _noop

    async def setup(entry_type):
        hass = MagicMock(); hass.data = {DOMAIN: {}}
        entry = SimpleNamespace(data={CONF_ENTRY_TYPE: entry_type}, options={}, entry_id="e1")
        added = []
        await sw.async_setup_entry(hass, entry, lambda ents, *a, **k: added.extend(ents))
        return [e for e in added if e.unique_id == "universal_room_automation_show_setup_page"]

    def fresh(last):
        ent = sw.ShowSetupPageSwitch(MagicMock(), SimpleNamespace(data={}, options={}))
        async def _last():
            return None if last is None else SimpleNamespace(state=last)
        ent.async_get_last_state = _last
        writes = []
        ent.async_write_ha_state = lambda: writes.append(ent.is_on)
        return ent, writes

    async def main():
        case = CASE
        if case == "registered":
            hits = await setup(ENTRY_TYPE_COORDINATOR_MANAGER)
            assert len(hits) == 1, hits
            s = hits[0]
            assert type(s).__name__ == "ShowSetupPageSwitch"
            assert s.name == "Show setup page", s.name
            assert s.device_info["identifiers"] == {(DOMAIN, "coordinator_manager")}
            assert s.device_info["name"] == "URA: Coordinator Manager"
            assert s.is_on is True
        elif case == "not_on_integration":
            assert await setup(ENTRY_TYPE_INTEGRATION) == []
        elif case == "default":
            s, w = fresh(None)
            await s.async_added_to_hass()
            assert s.is_on is True and w == []
        elif case == "restore_off":
            s, _ = fresh("off")
            await s.async_added_to_hass()
            assert s.is_on is False
        elif case == "restore_on":
            s, _ = fresh("on")
            s._is_on = False
            await s.async_added_to_hass()
            assert s.is_on is True
        elif case == "restore_ignores":
            for bad in ("unavailable", "unknown", "garbage"):
                s, _ = fresh(bad)
                await s.async_added_to_hass()
                assert s.is_on is True, bad
        elif case == "toggle":
            s, w = fresh(None)
            await s.async_turn_off()
            assert s.is_on is False and w == [False]
            await s.async_turn_on()
            assert s.is_on is True and w == [False, True]
        print("OK")

    asyncio.run(main())
''')



@pytest.mark.parametrize("case", ["registered", "not_on_integration", "default", "restore_off", "restore_on",
                                  "restore_ignores", "toggle"])
def test_show_setup_page_switch(case):
    src = _SCRIPT.replace("ROOT", repr(ROOT)).replace("CASE", repr(case))
    r = subprocess.run([sys.executable, "-c", src], capture_output=True, text=True, cwd=ROOT,
                       env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, timeout=300)
    assert r.returncode == 0 and r.stdout.strip().endswith("OK"), r.stdout[-2000:] + r.stderr[-4000:]
