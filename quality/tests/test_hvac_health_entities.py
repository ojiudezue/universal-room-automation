"""HVAC-HEALTH-ANOMALY D4 — adapter read verb `health_entities`.

Registry, never name guessing: the Carrier adapter takes the climate entity's
registry entry, serial = its unique_id up to the first `_`, restricts to the
SAME device and matches `unique_id == f"{serial}_{suffix}"` EXACTLY. Every
test drives the real `strategy_for(...)` → `health_entities(...)` path over a
fake entity registry (scoped monkeypatch); entity_ids are deliberately
unrelated to the suffixes so only the registry can resolve them.
"""
from __future__ import annotations

import asyncio
import importlib
import os
import sys
import types
from unittest.mock import MagicMock

import pytest

pytest.importorskip("homeassistant.helpers.storage")

_HERE = os.path.dirname(__file__)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import _w1b_harness as H  # noqa: E402

_P = "custom_components.universal_room_automation.domain_coordinators."
CLIM = "climate.living_room_thermo"
SER = "ab12cd"


@pytest.fixture(autouse=True, scope="module")
def _scoped():
    baseline = H.snapshot_shims()
    try:
        yield
    finally:
        H.restore_shims(baseline)


@pytest.fixture
def mods():
    m = H.load_real()
    m["hvac_health"] = importlib.import_module(_P + "hvac_health")
    return m


def _e(eid, uid, dev, platform="ha_carrier", disabled_by=None, entry="cfg1"):
    return types.SimpleNamespace(entity_id=eid, unique_id=uid, device_id=dev,
                                 platform=platform, disabled_by=disabled_by,
                                 config_entry_id=entry, domain=eid.split(".")[0])


class _Reg:
    def __init__(self, entries):
        self.entries = {e.entity_id: e for e in entries}

    def async_get(self, eid):
        return self.entries.get(eid)


def _install(monkeypatch, mods, entries, devices=None):
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    reg = _Reg(entries)
    monkeypatch.setattr(er, "async_get", lambda _h: reg)
    monkeypatch.setattr(
        er, "async_entries_for_device",
        lambda r, dev, include_disabled_entities=False: [
            e for e in r.entries.values() if e.device_id == dev
            and (include_disabled_entities or e.disabled_by is None)
        ],
    )
    dreg = types.SimpleNamespace(async_get=lambda d: (devices or {}).get(d))
    monkeypatch.setattr(dr, "async_get", lambda _h: dreg)
    mods["hvac_strategy"]._test_reset_cache()
    return reg


def _system(dev="dev1", serial=SER, disabled=()):
    out = [_e(CLIM, f"{serial}_zone_1_thermostat", dev)]
    names = {
        "online": "binary_sensor.alpha", "websocket_last_updated": "sensor.beta",
        "odu_status": "sensor.gamma", "idu_status": "sensor.delta",
        "static_pressure": "sensor.epsilon", "blower_speed": "sensor.zeta",
        "filter_remaining": "sensor.eta", "indoor_unit_lockout": "binary_sensor.theta",
        "outdoor_unit_lockout": "binary_sensor.iota", "line_voltage": "sensor.kappa",
        "outdoor_temperature": "sensor.lambda_",
    }
    for suf, eid in names.items():
        out.append(_e(eid, f"{serial}_{suf}", dev,
                      disabled_by=("integration" if suf in disabled else None)))
    return out, names


def _he(mods, ent=CLIM):
    S = mods["hvac_strategy"]
    hass = MagicMock()
    return S.strategy_for(hass, ent).health_entities(hass, ent)


def test_carrier_resolves_by_device_and_exact_suffix(mods, monkeypatch):
    entries, names = _system()
    # A same-suffix entity on ANOTHER device must not be picked.
    entries.append(_e("sensor.other_dev_static", f"{SER}_static_pressure_x", "dev2"))
    entries.append(_e("sensor.foreign", "zz99_online", "dev1"))
    _install(monkeypatch, mods, entries)
    he = _he(mods)
    assert he.system_serial == SER and he.device_id == "dev1"
    assert he.config_entry_id == "cfg1"
    assert he.entities == names
    assert he.disabled == ()


def test_suffix_collision_not_matched(mods, monkeypatch):
    entries = [_e(CLIM, f"{SER}_zone_1_thermostat", "dev1"),
               _e("binary_sensor.ou_online", f"{SER}_outdoor_unit_online", "dev1")]
    _install(monkeypatch, mods, entries)
    he = _he(mods)
    assert "online" not in he.entities
    assert he.entities == {}


def test_other_device_same_uid_not_matched(mods, monkeypatch):
    entries = [_e(CLIM, f"{SER}_zone_1_thermostat", "dev1"),
               _e("binary_sensor.elsewhere", f"{SER}_online", "dev2")]
    _install(monkeypatch, mods, entries)
    assert _he(mods).entities == {}


def test_disabled_reported(mods, monkeypatch):
    entries, names = _system(disabled=("indoor_unit_lockout", "line_voltage"))
    _install(monkeypatch, mods, entries)
    he = _he(mods)
    assert set(he.disabled) == {"indoor_unit_lockout", "line_voltage"}
    assert "indoor_unit_lockout" not in he.entities
    assert "line_voltage" not in he.entities
    assert he.entities["outdoor_unit_lockout"] == names["outdoor_unit_lockout"]


def test_generic_returns_empty(mods, monkeypatch):
    entries = [_e("climate.acme", "acme_zone_1_thermostat", "dev9", platform="acme_thermo"),
               _e("binary_sensor.acme_on", "acme_online", "dev9", platform="acme_thermo")]
    _install(monkeypatch, mods, entries)
    he = _he(mods, "climate.acme")
    assert he.empty and he.entities == {}


def test_ecobee_returns_empty(mods, monkeypatch):
    entries = [_e("climate.eco", "eco_zone_thermostat", "deve", platform="homekit_controller")]
    _install(monkeypatch, mods, entries,
             devices={"deve": types.SimpleNamespace(manufacturer="ecobee Inc.")})
    assert _he(mods, "climate.eco").empty


def test_registry_miss_returns_empty(mods, monkeypatch):
    _install(monkeypatch, mods, [])
    assert _he(mods, "climate.missing").empty


def test_renamed_entity_id_still_resolves(mods, monkeypatch):
    entries, names = _system()
    renamed = [e if e.unique_id != f"{SER}_online"
               else _e("binary_sensor.renamed_by_user", e.unique_id, e.device_id)
               for e in entries]
    _install(monkeypatch, mods, renamed)
    assert _he(mods).entities["online"] == "binary_sensor.renamed_by_user"


def test_enable_entity_picked_up_without_restart(mods, monkeypatch):
    """M-5: enabling a disabled lockout reaches the monitor through the
    registry-updated event (and the per-tick re-check), no restart."""
    entries, names = _system(disabled=("outdoor_unit_lockout",))
    reg = _install(monkeypatch, mods, entries)
    HH = mods["hvac_health"]
    S = mods["hvac_strategy"]
    hass = MagicMock()
    hass.states.get.return_value = None
    mon = HH.HVACHealthMonitor(
        hass, resolve_fn=lambda c: S.strategy_for(hass, c).health_entities(hass, c),
        notify_fn=lambda *a: None)
    mon.set_zones({"zone_1": CLIM})
    mon.resolve()
    sys_ = next(iter(mon.systems.values()))
    assert "outdoor_unit_lockout" not in sys_.entities
    assert mon.coverage(0)["zone_1"]["H2"] == "entity_disabled"
    # Operator enables the entity (registry update, ha_carrier reloads).
    lock = reg.entries[names["outdoor_unit_lockout"]]
    lock.disabled_by = None
    ev = types.SimpleNamespace(data={"action": "update",
                                     "entity_id": names["outdoor_unit_lockout"]})
    mon._on_registry_event(ev)
    sys_ = next(iter(mon.systems.values()))
    assert sys_.entities["outdoor_unit_lockout"] == names["outdoor_unit_lockout"]
    assert sys_.disabled == ()
    assert mon.coverage(0)["zone_1"]["H2"] == "ok"


def test_per_tick_recheck_picks_up_enable(mods, monkeypatch):
    entries, names = _system(disabled=("line_voltage",))
    reg = _install(monkeypatch, mods, entries)
    HH = mods["hvac_health"]
    S = mods["hvac_strategy"]
    hass = MagicMock()
    hass.states.get.return_value = None
    mon = HH.HVACHealthMonitor(
        hass, resolve_fn=lambda c: S.strategy_for(hass, c).health_entities(hass, c),
        notify_fn=lambda *a: None, now_fn=lambda: 1000.0)
    mon.set_zones({"zone_1": CLIM})
    mon.resolve()
    reg.entries[names["line_voltage"]].disabled_by = None
    mon.evaluate(1000.0)
    assert next(iter(mon.systems.values())).entities["line_voltage"] == names["line_voltage"]


def test_systems_deduped_by_device(mods, monkeypatch):
    entries, _names = _system()
    entries.append(_e("climate.second_zone", f"{SER}_zone_2_thermostat", "dev1"))
    _install(monkeypatch, mods, entries)
    HH = mods["hvac_health"]
    S = mods["hvac_strategy"]
    hass = MagicMock()
    mon = HH.HVACHealthMonitor(
        hass, resolve_fn=lambda c: S.strategy_for(hass, c).health_entities(hass, c),
        notify_fn=lambda *a: None)
    mon.set_zones({"zone_1": CLIM, "zone_2": "climate.second_zone"})
    mon.resolve()
    assert len(mon.systems) == 1
    assert next(iter(mon.systems.values())).zone_ids == ["zone_1", "zone_2"]


def test_coordinator_resolver_goes_through_adapter(mods, monkeypatch):
    """Wire-in: `_setup_health_monitor` builds the monitor with the adapter
    verb (no name guessing)."""
    entries, names = _system()
    _install(monkeypatch, mods, entries)
    coord, hass = H.make_coord(mods, zones=("zone_1",))
    coord._zone_manager._zones["zone_1"].climate_entity = CLIM
    import homeassistant.helpers.event as hev
    monkeypatch.setattr(hev, "async_track_state_change_event",
                        lambda h, ids, cb: (lambda: None))
    hass.bus = MagicMock()
    hass.bus.async_listen.return_value = lambda: None

    class _St:
        async def async_load(self):
            return None

        async def async_save(self, d):
            return None

        def async_delay_save(self, f, d=0):
            return None

    HH = mods["hvac_health"]
    monkeypatch.setattr(HH.HVACHealthMonitor, "_get_store", lambda self: _St())
    asyncio.run(coord._setup_health_monitor())
    mon = coord._health_monitor
    assert mon is not None
    assert next(iter(mon.systems.values())).entities == names
    assert mon.outdoor_temperature_entity("zone_1") == names["outdoor_temperature"]


@pytest.mark.parametrize("options,expected", [
    (["Gas Heat Only", "System in Control"], False),
    (["Gas Heat Only", "Heat Pump Only", "System in Control"], True),
    (None, None),
])
def test_heat_pump_from_heat_source_options(mods, monkeypatch, options, expected):
    """A-M1: ha_carrier offers an outdoor-only heat source only for a heat
    pump outdoor unit (select.py HeatSourceSelect): 3 options = heat pump."""
    entries, _names = _system()
    entries.append(_e("select.some_heat_source", f"{SER}_heat_source", "dev1"))
    _install(monkeypatch, mods, entries)
    S = mods["hvac_strategy"]
    hass = MagicMock()
    st = None if options is None else types.SimpleNamespace(attributes={"options": options})
    hass.states.get = lambda eid: st if eid == "select.some_heat_source" else None
    he = S.strategy_for(hass, CLIM).health_entities(hass, CLIM)
    assert he.heat_pump is expected
