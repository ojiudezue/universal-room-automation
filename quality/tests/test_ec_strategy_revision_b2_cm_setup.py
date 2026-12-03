"""EC strategy revision build 2, Review C fix-up finding 3: the REAL
coordinator-manager ``async_setup_entry`` drops the retired very_poor
options key BEFORE it seeds the last-applied snapshot and BEFORE it
registers the update listener, so the cleanup write can never reach the
listener (no CM reload; MEMORY: parent-entry reload watchdog hazard).

Harness: the real package under real homeassistant modules (fixture copied
from test_camera_twin_health_setup_wirein.py; sys.modules restored
exactly). The stub ``async_update_entry`` mimics HA: an options change
notifies every listener already registered on the entry.
"""
from __future__ import annotations

import asyncio
import importlib

import pytest

pytest.importorskip("homeassistant.helpers.frame")

from runtime_harness import StubConfigEntry, StubHass  # noqa: E402


@pytest.fixture(autouse=True)
def _real_homeassistant_modules():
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


def _run_cm_setup(monkeypatch, options):
    from unittest.mock import MagicMock
    init_mod = importlib.import_module("custom_components.universal_room_automation")
    const = importlib.import_module("custom_components.universal_room_automation.const")
    cth = importlib.import_module(
        "custom_components.universal_room_automation.domain_coordinators.camera_twin_health")

    async def _noop_owner(hass):
        return None
    monkeypatch.setattr(cth, "async_setup_camera_twin_health", _noop_owner)
    dr_mod = importlib.import_module("homeassistant.helpers.device_registry")
    er_mod = importlib.import_module("homeassistant.helpers.entity_registry")
    monkeypatch.setattr(dr_mod, "async_get", lambda _h: MagicMock())
    monkeypatch.setattr(er_mod, "async_get", lambda _h: MagicMock())
    wd = importlib.import_module(
        "custom_components.universal_room_automation.domain_coordinators._loop_stall_watchdog")
    monkeypatch.setattr(wd, "install", lambda _hass: None)

    hass = StubHass()
    entry = StubConfigEntry("cm", const.ENTRY_TYPE_COORDINATOR_MANAGER, data={},
                            options=dict(options))
    entry.async_on_unload = lambda _unsub: None
    events: list = []
    reloads: list = []

    real_update = hass.config_entries.async_update_entry

    def _update(e, **kw):
        if "options" in kw and e is entry:
            events.append(("update", dict(kw["options"])))
            if dict(kw["options"]) != dict(e.options):
                for _l in list(e._update_listeners):
                    events.append(("listener_fired",))
        return real_update(e, **kw)
    hass.config_entries.async_update_entry = _update

    real_add = entry.add_update_listener

    def _add(listener):
        events.append(("listener_registered",))
        return real_add(listener)
    entry.add_update_listener = _add

    async def _done():
        return True

    def _reload(entry_id):
        # Recorded at call time (the listener wraps it in an untracked task
        # that asyncio.run may cancel before it runs).
        reloads.append(entry_id)
        return _done()
    hass.config_entries.async_reload = _reload

    async def _forward(_entry, _platforms):
        return True
    hass.config_entries.async_forward_entry_setups = _forward
    ok = asyncio.run(init_mod.async_setup_entry(hass, entry))
    return init_mod, const, hass, entry, events, reloads, ok


def test_cm_setup_drops_retired_key_before_seed_and_listener(monkeypatch):
    init_mod, const, hass, entry, events, reloads, ok = _run_cm_setup(
        monkeypatch, {"energy_offpeak_drain_very_poor": 40,
                      "energy_offpeak_drain_poor": 30})
    assert ok is True
    # The cleanup write happened, and before the listener registered.
    assert events[0] == ("update", {"energy_offpeak_drain_poor": 30})
    assert ("listener_registered",) in events
    assert events.index(("update", {"energy_offpeak_drain_poor": 30})) < events.index(
        ("listener_registered",))
    # The write reached no listener.
    assert ("listener_fired",) not in events
    assert entry.options == {"energy_offpeak_drain_poor": 30}
    # The snapshot was seeded AFTER the drop (no stale key in it).
    snap = hass.data[const.DOMAIN]["cm_last_applied_options"]["cm"]
    assert snap == {"energy_offpeak_drain_poor": 30}


def test_cm_stale_key_causes_no_reload(monkeypatch):
    """A later listener fire (any options event) diffs against the post-drop
    snapshot: empty diff → no reload. A snapshot seeded before the drop
    would carry the stale key → non-allowlisted diff → reload."""
    init_mod, const, hass, entry, events, reloads, ok = _run_cm_setup(
        monkeypatch, {"energy_offpeak_drain_very_poor": 40,
                      "energy_offpeak_drain_poor": 30})
    assert ok is True
    asyncio.run(init_mod._async_update_listener(hass, entry))
    assert reloads == []


def test_cm_setup_clean_entry_writes_nothing(monkeypatch):
    _i, _c, _h, entry, events, _r, ok = _run_cm_setup(
        monkeypatch, {"energy_offpeak_drain_poor": 30})
    assert ok is True
    assert [e for e in events if e[0] == "update"] == []
