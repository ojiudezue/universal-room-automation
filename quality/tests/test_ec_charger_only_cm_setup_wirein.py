"""WIGTON-EVSE-EVIQO-1 fix-up (Review C 7c): wiring anchor for the rate-plan
source at the REAL coordinator-manager ``async_setup_entry`` engine build.

The engine build in the integration entry's ``async_setup_entry`` asks
``tou_file_enabled_for_source`` whether to read the rate file. This test
drives the REAL setup (integration entry + CM entry carrying the energy
options) to the engine build and records the ``enabled`` argument:

* source ``none`` (no battery), toggle ON -> ``enabled=False`` (no file I/O);
* key absent (``legacy``) -> ``enabled=True`` (discriminator);
* ``rate_file`` with the toggle OFF -> ``enabled=True``.

Neutering the ``tou_file_enabled_for_source`` call in ``__init__.py`` (the
toggle alone decides) makes the ``none`` case pass True -> RED.

Harness: the real package under real homeassistant modules (fixture copied
from ``test_ec_strategy_revision_b2_cm_setup.py``; sys.modules restored
exactly).
"""
from __future__ import annotations

import asyncio
import importlib

import pytest

pytest.importorskip("homeassistant.helpers.frame")

from runtime_harness import StubConfigEntry, StubHass  # noqa: E402

@pytest.fixture(autouse=True)
def _real_homeassistant_modules():
    """Swap hand-made homeassistant stubs for the real modules and re-import
    the URA package fresh; restore EXACTLY what was there afterwards:
    `sys.modules` entries AND the submodule attributes on every parent
    package (`import a.b.c as m` resolves through those attributes, so a
    stale binding makes a later test patch a popped copy of a class)."""
    import sys
    import types
    from unittest.mock import Mock

    def _stub(mod):
        f = getattr(mod, "__file__", None)
        return isinstance(mod, Mock) or not (isinstance(f, str) and f.endswith(".py"))

    pkg = "custom_components.universal_room_automation"

    def _ours(n):
        return n == pkg or n.startswith(pkg + ".")

    def _ha(n):
        return n == "homeassistant" or n.startswith("homeassistant.")

    def _scoped(n):
        return _ha(n) or n == "custom_components" or n.startswith("custom_components.")

    # Parent-attribute snapshot: for every scoped module, its module-valued
    # attributes (the submodule bindings the import system writes).
    attr_snap = {}
    for n, m in list(sys.modules.items()):
        if _scoped(n) and isinstance(m, types.ModuleType) and not isinstance(m, Mock):
            attr_snap[n] = (m, {k: v for k, v in vars(m).items()
                                if isinstance(v, types.ModuleType)})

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
        for n, (m, attrs) in attr_snap.items():
            d = vars(m)
            for k in [k for k, v in d.items()
                      if isinstance(v, types.ModuleType) and k not in attrs]:
                try:
                    delattr(m, k)
                except Exception:  # noqa: BLE001
                    pass
            for k, v in attrs.items():
                if d.get(k) is not v:
                    try:
                        setattr(m, k, v)
                    except Exception:  # noqa: BLE001
                        pass


class _Reached(BaseException):
    pass


def _engine_enabled_arg(monkeypatch, tmp_path, extra_cm_options):
    """Run the REAL integration-entry setup up to the TOU engine build and
    return the `enabled` argument it passes to
    `TOURateEngine.async_from_json_file`. The recorder raises a
    BaseException sentinel (setup's `except Exception` cannot swallow it),
    so setup stops exactly at the engine build."""
    init_mod = importlib.import_module("custom_components.universal_room_automation")
    const = importlib.import_module("custom_components.universal_room_automation.const")
    tou = importlib.import_module(
        "custom_components.universal_room_automation.domain_coordinators.energy_tou")
    wd = importlib.import_module(
        "custom_components.universal_room_automation.domain_coordinators._loop_stall_watchdog")
    monkeypatch.setattr(wd, "install", lambda _hass: None)
    seen = []

    async def _recorder(cls, hass, config_dir, filename, enabled=True):
        seen.append((filename, enabled))
        raise _Reached()

    monkeypatch.setattr(tou.TOURateEngine, "async_from_json_file",
                        classmethod(_recorder))
    cm_options = {"energy_coordinator_enabled": True,
                  "energy_tou_rate_file_enabled": True}
    cm_options.update(extra_cm_options)
    cm = StubConfigEntry("cm", const.ENTRY_TYPE_COORDINATOR_MANAGER, data={},
                         options=cm_options)
    integ = StubConfigEntry(
        "integ", const.ENTRY_TYPE_INTEGRATION,
        data={const.CONF_DOMAIN_COORDINATORS_ENABLED: True},
    )
    for _e in (integ, cm):
        _e.async_on_unload = lambda _unsub: None
    hass = StubHass(config_entries=[integ, cm], config_dir=str(tmp_path))
    with pytest.raises(_Reached):
        asyncio.run(init_mod.async_setup_entry(hass, integ))
    assert len(seen) == 1, seen
    return seen[0]


def test_setup_rate_plan_none_does_not_read_rate_file(monkeypatch, tmp_path):
    """Source `none` (no battery) with the file toggle ON: the real setup
    asks the engine NOT to read the file."""
    filename, enabled = _engine_enabled_arg(
        monkeypatch, tmp_path, {"energy_rate_plan_source": "none"})
    assert enabled is False
    assert filename == "universal_room_automation/tou_rates.json"


def test_setup_legacy_reads_rate_file(monkeypatch, tmp_path):
    """Discriminator: same harness with the key absent (`legacy`) passes the
    toggle through (True), so `False` above is the source gate."""
    _f, enabled = _engine_enabled_arg(monkeypatch, tmp_path, {})
    assert enabled is True


def test_setup_rate_file_source_reads_file_even_with_toggle_off(
    monkeypatch, tmp_path,
):
    """`rate_file` always reads the file, whatever the legacy toggle says."""
    _f, enabled = _engine_enabled_arg(
        monkeypatch, tmp_path,
        {"energy_rate_plan_source": "rate_file",
         "energy_tou_rate_file_enabled": False})
    assert enabled is True
