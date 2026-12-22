"""Climate page with the HVAC coordinator on at a house whose URA HVAC entity ids differ from Madrone's (Wigton).

Plan: docs/planning/PLANNING_wigton_hvac_enable.md §6. HVAC entities resolve by registry unique_id on the HVAC
coordinator's device, never by entity id. Wigton: three ecobees over HomeKit (no presets on the climate entity), HVAC
zone ids zone_0..zone_2, no battery. Live attribute values below were read from Wigton on 2026-12-21.
"""
from __future__ import annotations

import copy
import json

import pytest

import generate
from resolve import Resolver
from test_v9_houses import KEYS, MADRONE_MARKERS, _E, _ins, _tiles, _uid, _walk, _wigton_with

# Wigton live 2026-12-21: HVAC zone -> (thermostat, URA zone name)
WIGTON_ZONES = {"zone_0": ("climate.master_closet_ecobee_downstairs", "Back hallway + Entertainment Zone"),
                "zone_1": ("climate.study_hallway_ecobee_master_suite", "Master Suite"),
                "zone_2": ("climate.game_room_ecobee_upstairs", "Upstairs Zone")}
P = "universal_room_automation_"


def _wigton_hvac_on(rename=False):
    """Wigton fixture with the HVAC + presence coordinators on and the zone sensors' live attributes. rename=True
    gives every URA HVAC entity a meaningless entity id (registry + states) to prove nothing is found by id."""
    ins = list(_wigton_with(hvac_coordinator_enabled=True, presence_coordinator_enabled=True))
    ents, states = ins[KEYS.index("entities")], ins[KEYS.index("states")]
    sid = {s["entity_id"]: s for s in states}
    for z, (clim, name) in WIGTON_ZONES.items():
        sid[_uid(ents, f"{P}hvac_coordinator_{z}_status")]["attributes"].update(climate_entity=clim, zone_id=z)
        sid[_uid(ents, f"{P}hvac_zone_preset_{z}")]["attributes"].update(climate_entity=clim, zone_name=name)
    if rename:
        for i, e in enumerate(e for e in ents if e["platform"] == "universal_room_automation" and e["entity_id"].split(".", 1)[1].startswith("ura_hvac")):
            new = f"{e['entity_id'].split('.', 1)[0]}.qq_{i}"
            if e["entity_id"] in sid:
                sid[e["entity_id"]]["entity_id"] = new
            e["entity_id"] = new
    return tuple(ins)


def _climate(cfg):
    return next(v for v in cfg["views"] if v["path"] == "climate")


@pytest.fixture(scope="module")
def wig():
    ins = _wigton_hvac_on()
    cfg, R = generate.build_v9(ins, "wigton")
    return cfg, R, ins


def test_wigton_hvac_on_picks_the_hvac_page(wig):
    cfg, R, ins = wig
    assert R.house.climate_style == "hvac"
    assert R.missing() == []
    T = _tiles(cfg, _climate(cfg))
    assert {"z1", "z2", "z3", "feat", "watch"} <= set(T) and "saved" not in T and "z4" not in T


def test_wigton_zone_tiles_bound_by_unique_id_with_held_range(wig):
    cfg, R, ins = wig
    ents = ins[0]
    T = _tiles(cfg, _climate(cfg))
    for i, (z, (clim, _)) in enumerate(WIGTON_ZONES.items(), 1):
        E, body = T[f"z{i}"]
        assert E["z"] == _uid(ents, f"{P}hvac_coordinator_{z}_status")
        assert E["p"] == _uid(ents, f"{P}hvac_zone_preset_{z}")
        assert E["c"] == clim   # no presets on the ecobee: the held range is read from the thermostat
        assert "<b>Holding</b>" in body and "A(E.c,'target_temp_low')" in body
        assert "preset_mode" not in body   # the preset comes from URA's sensor, never the climate entity


def test_wigton_keep_my_changes_and_behaviours_by_unique_id(wig):
    cfg, R, ins = wig
    ents = ins[0]
    clim = _climate(cfg)
    rows = [E for E in _E(clim) if "kind" in E]
    assert [E["kind"] for E in rows] == ["fast", "presets", "sweep", "prearr", "precool", "nudge", "keep", "fans"]  # no battery: no ease-off / solar covers
    keep = next(E for E in rows if E["kind"] == "keep")
    tao = _uid(ents, f"{P}hvac_temp_arrester_override")
    assert tao == "switch.ura_hvac_coordinator_temp_arrester_override" and keep["sw"] == tao
    assert keep["s1"] == _uid(ents, f"{P}hvac_coordinator_compliance") == "sensor.ura_hvac_coordinator_15_hvac_compliance"
    assert next(E for E in rows if E["kind"] == "presets")["sw"] == _uid(ents, f"{P}energy_dynamic_preset_enabled")
    watch = next(E for E in _E(clim) if "anom" in E)
    assert watch["anom"] == "sensor.ura_hvac_coordinator_10_hvac_anomaly"
    rowsw = [o["entity"] for o in _walk(clim) if o.get("entity") == tao]
    assert rowsw, "the Keep my changes switch row is on the Watch tile"
    s = json.dumps(clim)
    assert "'8 behaviours'" in json.dumps(cfg["button_card_templates"])
    for m in MADRONE_MARKERS:
        assert m not in s, m


def test_wigton_hvac_page_survives_renamed_entity_ids():
    ins = _wigton_hvac_on(rename=True)
    cfg, R = generate.build_v9(ins, "wigton")
    assert R.missing() == [] and R.house.climate_style == "hvac"
    T = _tiles(cfg, _climate(cfg))
    want = [_uid(ins[0], f"{P}hvac_coordinator_{z}_status") for z in WIGTON_ZONES]
    assert all(w.startswith("sensor.qq_") for w in want)
    assert [T[f"z{i}"][0]["z"] for i in (1, 2, 3)] == want
    assert "ura_hvac_coordinator" not in json.dumps(_climate(cfg))


def test_wigton_hvac_off_keeps_thermostat_tiles():
    cfg, R = generate.build_v9(_wigton_with(hvac_coordinator_enabled=False), "wigton")
    assert R.house.climate_style == "thermostats"
    assert not [E for E in _E(_climate(cfg)) if "kind" in E]


def test_wigton_zone_pages_find_zone_0():
    # zones.py used to try HVAC zones 1..6 only, so Wigton's zone_0 thermostat (two house zones) had no HVAC zone
    import zones
    ins = _wigton_hvac_on()
    R = Resolver(*ins, house="wigton")
    zcfg = next(o for o in R.entry_opts.values() if isinstance(o.get("zones"), dict))["zones"]
    z0 = _uid(ins[0], f"{P}hvac_coordinator_zone_0_status")
    got = {z: zones.zone_ents(R, z, zcfg[z], []) for z in ("Back hallway", "Entertainment Zone", "Master Suite", "Upstairs Zone")}
    assert (got["Back hallway"]["hz"], got["Back hallway"]["hst"]) == (1, z0)
    assert (got["Entertainment Zone"]["hz"], got["Entertainment Zone"]["hst"]) == (1, z0)
    assert got["Master Suite"]["hz"] == 2 and got["Upstairs Zone"]["hz"] == 3
    assert got["Upstairs Zone"]["hpre"] == _uid(ins[0], f"{P}hvac_zone_preset_zone_2")


def _bare(entities, states=()):
    return Resolver(entities, [], list(states), [{"id": "u", "is_owner": True}])


def _e(eid, uid, dev="hv", **kw):
    return {"entity_id": eid, "unique_id": P + uid, "platform": "universal_room_automation", "device_id": dev, **kw}


def test_hvac_zones_registry_rules():
    ents = [_e("sensor.a", "hvac_coordinator_mode"),
            _e("sensor.b", "hvac_coordinator_zone_10_status"), _e("sensor.c", "hvac_coordinator_zone_2_status"),
            _e("sensor.d", "hvac_zone_preset_zone_2"),
            _e("sensor.e", "hvac_coordinator_zone_3_status", disabled_by="user"),        # disabled: not a zone
            _e("sensor.f", "hvac_coordinator_zone_4_status", dev="other"),               # another device: not a zone
            _e("sensor.g", "hvac_coordinator_zone_intelligence")]                        # not a zone status
    R = _bare(ents)
    assert R.hvac_zones() == [("zone_2", "sensor.c", "sensor.d"), ("zone_10", "sensor.b", None)]   # numeric order


def test_madrone_climate_still_has_every_behaviour():
    cfg, R = generate.build_v9(_ins("madrone"), "madrone")
    rows = [E["kind"] for E in _E(_climate(cfg)) if "kind" in E]
    assert rows == ["fast", "presets", "sweep", "prearr", "precool", "nudge", "ease", "keep", "fans", "covers"]
    assert "saved" in _tiles(cfg, _climate(cfg))
    assert not any("c" in E for E in _E(_climate(cfg)) if "z" in E)   # Carrier has presets: no held-range variant


def test_behaviour_row_dropped_when_its_switch_is_absent():
    ins = _wigton_hvac_on()
    ents = ins[0]
    ents[:] = [e for e in ents if e["unique_id"] != f"{P}hvac_fan_control"]
    cfg, R = generate.build_v9(ins, "wigton")
    assert R.missing() == []
    assert [E["kind"] for E in _E(_climate(cfg)) if "kind" in E] == ["fast", "presets", "sweep", "prearr", "precool", "nudge", "keep"]
