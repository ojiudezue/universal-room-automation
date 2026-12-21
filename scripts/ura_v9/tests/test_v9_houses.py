"""House facts from URA settings (PLANNING_wigton_lightup.md §5): Madrone byte-identical, Wigton from its own config.

Fixtures (tests/fixtures/*_inputs.json) are scrubbed, pruned generator inputs written by tests/fixtures/make_fixture.py,
which refuses to write a fixture that builds differently from the full live snapshot it came from.

  .venv-ha/bin/python -m pytest scripts/ura_v9/tests -q
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
V9 = HERE.parent
REPO = V9.parents[1]
sys.path.insert(0, str(V9))

import generate  # noqa: E402
import house as housemod  # noqa: E402

FX = HERE / "fixtures"
KEYS = ("entities", "entries", "states", "users", "opts", "devices", "areas")

# sha256 of out/ura_v9.json (json.dumps(cfg, indent=1)) and out/entity_map.json built from madrone_inputs.json by the
# generator BEFORE the house-facts refactor (develop 7b1a84e99). The refactor must reproduce them exactly; the same was
# checked on the full live 12-19 snapshot (v9, entity map and every native artefact identical).
MADRONE_V9_SHA = "c4d19eeb84c51d856ef5c9eee0c56c526b69f327cdccfdffc2d6eb8de1acdea0"
# entity map: review M1 moved the 16 URA person sensors from entity-id lookup to unique_id (R.ura_person). The same 1726
# entities resolve; only the 16 provenance strings changed ("ura entity (registry platform check)" -> "ura person <k> <suffix>").
MADRONE_MAP_SHA = "afc3acce19dd1f45945147840c9e74f0ed0af31877e803324eae56c6036bd981"

# strings that only Madrone's hard-coded hardware / people / paths produce
MADRONE_MARKERS = ["phalanxmadrone", "oji_udezue", "person.ezinne", "person.jaya", "person.ziri", "envoy_", "enpower_", "span_panel",
                   "generac", "kwikset", "konnected", "ratgdov", "cx_90", "madrone", "/ura-v9/", "Oji’s", "Garage A", "CX-90"]
ENTITY_RE = re.compile(r"\b(?:sensor|binary_sensor|switch|light|cover|lock|climate|select|number|button|weather|person|fan|media_player|camera|"
                       r"device_tracker|sun|time|input_boolean)\.[a-z0-9_]+\b")


def _ins(name):
    d = json.loads((FX / f"{name}_inputs.json").read_text())
    return tuple(d.get(k, []) for k in KEYS)


def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _E(view):
    return [o["variables"]["E"] for o in _walk(view) if isinstance(o.get("variables"), dict) and isinstance(o["variables"].get("E"), dict)]


@pytest.fixture(scope="module")
def wigton():
    cfg, R = generate.build_v9(_ins("wigton"), "wigton")
    return cfg, R


# ------------------------------------------------------------------ Madrone: byte-identical
def test_madrone_byte_identical():
    cfg, R = generate.build_v9(_ins("madrone"), "madrone")
    assert not R.missing()
    assert hashlib.sha256(json.dumps(cfg, indent=1).encode()).hexdigest() == MADRONE_V9_SHA
    assert hashlib.sha256(json.dumps(R.used_map(), indent=1, sort_keys=True).encode()).hexdigest() == MADRONE_MAP_SHA


def test_madrone_facts_come_from_settings():
    from resolve import Resolver
    R = Resolver(*_ins("madrone"), house="madrone")
    H = R.house
    assert H.weather == "weather.phalanxmadrone"              # Home entry weather_entity
    assert set(H.persons) == {"person.oji_udezue", "person.ezinne", "person.jaya", "person.ziri"}  # tracked_persons
    assert H.pages() == ["home", "actions", "rooms", "climate", "energy", "security", "people", "health"]
    assert H.cars == []  # the CX-90 is on Mazda (not a CAR_PLATFORMS integration): no Car page, Home keeps its tile


# ------------------------------------------------------------------ Wigton: built from its own URA settings
def test_wigton_resolves_everything_and_no_madrone_ids(wigton):
    cfg, R = wigton
    assert R.missing() == []
    s = json.dumps(cfg)
    for m in MADRONE_MARKERS:
        assert m not in s, m
    ents, _, states, *_ = _ins("wigton")
    known = {e["entity_id"] for e in ents} | {x["entity_id"] for x in states}
    service_calls = {"button.press", "cover.open_cover", "cover.close_cover", "select.select_option", "lock.lock"}
    unknown = sorted(set(ENTITY_RE.findall(s)) - known - service_calls)
    assert unknown == []


def test_wigton_pages_follow_its_coordinators(wigton):
    cfg, R = wigton
    top = [v["path"] for v in cfg["views"] if not v.get("subview")]
    assert top == ["home", "actions", "rooms", "climate", "car", "cameras", "people", "health"]
    # energy, HVAC, security, presence and safety are off in Wigton's Coordinator Manager: none of their pages.
    # Quick actions comes from the house's own controls (house.quick_actions), not from Security.
    paths = {v["path"] for v in cfg["views"]}
    assert not paths & {"energy", "energy-draws", "security"}
    assert not R.house.enabled("energy") and not R.house.enabled("security") and R.house.enabled("notification_manager")
    # every navigation lands on the Wigton dashboard
    navs = {o["tap_action"]["navigation_path"] for o in _walk(cfg) if isinstance(o.get("tap_action"), dict) and o["tap_action"].get("action") == "navigate"}
    assert navs and all(n.startswith("/ura-wigton-v9/") for n in navs)


def test_wigton_rooms_grouped_by_zone_manager_zones(wigton):
    cfg, R = wigton
    V = {v["path"]: v for v in cfg["views"]}
    want = {"rooms-z-back-hallway": {"Laundry", "Down Guest Bedroom", "Down Guest bedroom hallway", "Gym"},
            "rooms-z-entertainment-zone": {"Living Room", "Receiving Room", "Kitchen"},
            "rooms-z-master-suite": {"Master Bedroom", "Master Bathroom", "Study", "Study Hallway", "Formal Dining"},
            "rooms-z-upstairs-zone": {"Up Guest Bedroom", "Grandma Room", "Kelechi room", "Chinenye Room", "Game room", "Media Room"}}
    for path, names in want.items():
        rooms = next(E["rooms"] for E in _E(V[path]) if isinstance(E.get("rooms"), list) and E["rooms"] and isinstance(E["rooms"][0], dict))
        assert {r["title"] for r in rooms} == names, path
    assert R.house.zone_order[:4] == ["Back hallway", "Entertainment Zone", "Master Suite", "Upstairs Zone"]
    # Rooms header and All-rooms button count this house's rooms (Madrone's said 47)
    s = json.dumps(cfg)
    assert "of 19 in use" in s and "All 19 rooms" in s and "47 rooms" not in s


def test_wigton_climate_three_ecobees_shared_unit_once(wigton):
    cfg, _ = wigton
    clim = next(v for v in cfg["views"] if v["path"] == "climate")
    stats = [E for E in _E(clim) if "c" in E]
    assert [E["c"] for E in stats] == ["climate.master_closet_ecobee_downstairs", "climate.study_hallway_ecobee_master_suite",
                                       "climate.game_room_ecobee_upstairs"]
    assert stats[0]["zones"] == "Back hallway and Entertainment Zone"   # two zones, one thermostat, one tile


def test_wigton_people_are_tracked_persons(wigton):
    cfg, _ = wigton
    ppl = next(v for v in cfg["views"] if v["path"] == "people")
    shown = [E["p"] for E in _E(ppl) if "p" in E]
    assert list(dict.fromkeys(shown)) == ["person.omonele", "person.chienye", "person.kelechi", "person.grandmaj"]


def test_wigton_car_page_from_registry(wigton):
    cfg, R = wigton
    assert [c["platform"] for c in R.house.cars] == ["jlr_incontrol"]
    car = next(v for v in cfg["views"] if v["path"] == "car")
    hero = next(E for E in _E(car) if "range" in E)
    ents = {e["entity_id"]: e for e in _ins("wigton")[0]}
    for role, eid in hero.items():
        if role != "name" and eid:
            assert ents[eid]["platform"] == "jlr_incontrol"
            assert ents[eid]["translation_key"] == housemod.CAR_PLATFORMS["jlr_incontrol"][role]   # by registry, not id


def test_no_vehicle_integration_no_car_page():
    ents, entries, states, users, opts, devices, areas = _ins("wigton")
    ents = [e for e in ents if e["platform"] not in housemod.CAR_PLATFORMS]
    cfg, R = generate.build_v9((ents, entries, states, users, opts, devices, areas), "wigton")
    assert not R.missing()
    assert "car" not in {v["path"] for v in cfg["views"]}
    assert not any(o["variables"].get("icon") == "car" for o in _walk(cfg["views"][0]) if isinstance(o.get("variables"), dict))  # no rail button


def test_coordinator_off_page_off():
    """Turning a coordinator off in the CM entry removes its page (Madrone, energy off -> no Energy/Draws)."""
    ents, entries, states, users, opts, devices, areas = _ins("madrone")
    opts = copy.deepcopy(opts)
    cm = next(o for o in opts.values() if o.get("entry_type") == "coordinator_manager")
    cm["energy_coordinator_enabled"] = False
    cfg, R = generate.build_v9((ents, entries, states, users, opts, devices, areas), "madrone")
    paths = {v["path"] for v in cfg["views"]}
    assert "energy" not in paths and "energy-draws" not in paths
    assert "rooms" in paths and "climate" in paths


def test_coordinator_tables_match_const():
    src = (REPO / "custom_components/universal_room_automation/const.py").read_text()
    tables = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id in ("COORDINATOR_ENABLED_KEYS", "COORDINATOR_ENABLED_DEFAULTS"):
            tables[node.target.id] = ast.literal_eval(node.value)
    assert tables["COORDINATOR_ENABLED_KEYS"] == housemod.COORDINATOR_ENABLED_KEYS
    assert tables["COORDINATOR_ENABLED_DEFAULTS"] == housemod.COORDINATOR_ENABLED_DEFAULTS


def test_fixtures_hold_no_personal_data():
    for name in ("madrone", "wigton"):
        s = (FX / f"{name}_inputs.json").read_text()
        assert not re.search(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", s, re.I), f"{name}: e-mail"
        assert not re.search(r'"(latitude|longitude|gps_accuracy|entity_picture|access_token|mac_address)"', s), f"{name}: location/token attribute"
        assert "Bearer" not in s and "token=" not in s
        # coordinates: NWS entity ids (nws_<lat>_<lon>_...) and lat/lon pairs in unique ids
        assert not re.search(r"nws_\d+_\d+_\d+_\d+", s), f"{name}: NWS entity id with coordinates"
        assert not re.search(r"-?\d{2}\.\d{5,}_?-{1,2}\d{2,3}\.\d{5,}", s), f"{name}: lat/lon pair"
        # player queues and Sonos hardware ids (make_fixture drops them; guard a regeneration)
        assert '"active_queue"' not in s and "RINCON" not in s, f"{name}: player queue / Sonos id"


# ------------------------------------------------------------------ review M1 / M2: other coordinators switched on
def _wigton_with(**flags):
    ins = copy.deepcopy(list(_ins("wigton")))
    opts = ins[KEYS.index("opts")]
    for o in opts.values():
        if o.get("entry_type") == "coordinator_manager":
            o.update(flags)
    return tuple(ins)


def test_wigton_presence_on_resolves_person_sensors_by_unique_id():
    # the fixture was made with --enable=presence,safety, so it holds everything the presence-on build references
    cfg, R = generate.build_v9(_wigton_with(presence_coordinator_enabled=True), "wigton")
    assert R.missing() == []
    used = R.used_map()
    assert "sensor.house_universal_room_automation_omonele_location" in used


# ------------------------------------------------------------------ V9-WIGTON-HOME-FULL-1: Madrone's Home, fed by Wigton
def _uid(ents, uid):
    return next(e["entity_id"] for e in ents if e["platform"] == "universal_room_automation" and e["unique_id"] == uid)


def _home(cfg):
    return next(v for v in cfg["views"] if v["path"] == "home")


def _tiles(cfg, view):
    """grid-area -> (E, template JS) for every button-card tile on the view."""
    out = {}
    for o in _walk(view):
        if isinstance(o.get("template"), list) and isinstance(o.get("variables"), dict) and o.get("view_layout"):
            out[o["view_layout"]["grid-area"]] = (o["variables"]["E"], cfg["button_card_templates"][o["template"][1]]["custom_fields"]["b"])
    return out


def _known(ents, states):
    return {e["entity_id"] for e in ents} | {x["entity_id"] for x in states}


@pytest.fixture(scope="module")
def wigton_pres():
    ins = _wigton_with(presence_coordinator_enabled=True, safety_coordinator_enabled=True)
    cfg, R = generate.build_v9(ins, "wigton")
    return cfg, R, ins


def test_wigton_home_has_madrones_layout(wigton_pres):
    cfg, R, _ = wigton_pres
    lay = _home(cfg)["cards"][0]["layout"]
    assert lay["grid-template-columns"] == "64px 452px 1fr 1fr 1fr 44px"   # Madrone's columns, music strip included
    assert lay["grid-template-areas"].split("\n") == ['"rail hero needs next next music"', '"rail hero climate rooms cameras music"',
                                                      '"rail hero people cars weather music"']
    assert set(_tiles(cfg, _home(cfg))) == {"hero", "needs", "next", "climate", "rooms", "cameras", "people", "cars", "weather", "music"}


def test_wigton_home_hero_mode_pill_bound_to_unique_id_select(wigton_pres):
    cfg, R, ins = wigton_pres
    ents = ins[0]
    sel = _uid(ents, "universal_room_automation_presence_house_state_override")
    home = _home(cfg)
    opts = [o["data"]["option"] for o in _walk(home) if isinstance(o.get("data"), dict) and o.get("perform_action") == "select.select_option"]
    tgts = {o["target"]["entity_id"] for o in _walk(home) if o.get("perform_action") == "select.select_option"}
    assert opts == ["auto", "sleep", "guest", "away"] and tgts == {sel}
    hero_E, hero_js = _tiles(cfg, home)["hero"]
    assert hero_E["hs"] == _uid(ents, "universal_room_automation_presence_house_state")
    assert "if(E.safety)" in hero_js and hero_E["safety"] == _uid(ents, "universal_room_automation_safety_status")
    # quick actions only for what this house has: cameras, room lights, room blinds, guest left (no locks, garages, scripts)
    acts = [o for o in _walk(home) if (o.get("action") in ("perform-action", "navigate") and "confirmation" in o) or o.get("navigation_path") == "/ura-wigton-v9/cameras"]
    svcs = {o.get("perform_action") for o in acts}
    assert svcs == {None, "homeassistant.turn_off", "cover.close_cover", "button.press", "select.select_option"}  # Away asks first
    s = json.dumps(home)
    # garage check is on the quick actions only: Wigton's car entities carry "garage" in their ids
    assert "lock.lock" not in s and "script." not in s and "garage" not in json.dumps(acts)
    blinds = next(o for o in acts if o.get("perform_action") == "cover.close_cover")["target"]["entity_id"]
    rooms_cfg = {c for r in R.rooms() for c in r["cfg"].get("covers") or []}
    assert blinds and set(blinds) <= rooms_cfg and all(R.device_class(c) == "blind" for c in blinds)
    gl = next(o for o in acts if o.get("perform_action") == "button.press")["target"]["entity_id"]
    assert gl == _uid(ents, "universal_room_automation_guest_left")


def test_wigton_home_weather_people_rooms_cameras(wigton_pres):
    cfg, R, ins = wigton_pres
    ents = ins[0]
    T = _tiles(cfg, _home(cfg))
    wE, wjs = T["weather"]
    assert wE["inside"] == _uid(ents, "universal_room_automation_house_avg_temperature") and "Inside ${ins" in wjs
    assert "twice_daily" in wjs   # NWS: hourly + twice-daily forecasts only (supported_features 6)
    assert "Storm watch" in wjs and wE.get("inc") is None    # energy off: no inclement source
    pE, pjs = T["people"]
    assert pE["census"] == _uid(ents, "universal_room_automation_census_total_persons_on_property") and "inside_count" in pjs
    assert pE["guests"] == _uid(ents, "universal_room_automation_census_guests_around")
    rE, _ = T["rooms"]
    assert rE["rooms"] == _uid(ents, "universal_room_automation_rooms_occupied") and rE["total"] == 19
    assert rE["zones"] == ["Back hallway", "Entertainment Zone", "Master Suite", "Upstairs Zone"]
    cE, _ = T["cameras"]
    reg = {e["entity_id"]: e for e in ents}
    assert len(cE["cams"]) == 9
    for cam, _name, person, smart in cE["cams"]:
        dev = reg[cam]["device_id"]
        assert reg[person]["translation_key"] == "person_detected" and reg[person]["device_id"] == dev
        assert reg[smart]["translation_key"] == "smart_detection" and reg[smart]["device_id"] == dev
    assert [reg[b]["translation_key"] for b, _ in cE["bells"]] == ["doorbell"]
    nE, njs = T["needs"]
    assert "silent" not in njs and "Generator" not in njs and "HVAC" not in njs and "not reporting" in njs and "E.safety" in njs


def test_wigton_home_references_only_fixture_entities(wigton_pres):
    cfg, R, ins = wigton_pres
    assert R.missing() == []
    s = json.dumps(_home(cfg))
    for m in MADRONE_MARKERS:
        assert m not in s, m
    unknown = sorted(set(ENTITY_RE.findall(s)) - _known(ins[0], ins[2]) - {"select.select_option", "button.press", "cover.close_cover"})
    assert unknown == []


def test_wigton_home_presence_off_still_builds(wigton):
    cfg, R = wigton
    assert R.missing() == []
    home = _home(cfg)
    s = json.dumps(home)
    assert "select.select_option" not in s and "button.press" not in s   # no mode pill, no guest-left without presence
    T = _tiles(cfg, home)
    assert T["hero"][0]["hs"] is None and "of ${P0.length} home." in T["hero"][1]
    assert "inside_count" not in T["people"][1]   # person entities, not the census
    assert set(T) == {"hero", "needs", "next", "climate", "rooms", "cameras", "people", "cars", "weather", "music"}


def test_house_home_rebalances_without_cameras_car_or_players():
    ents, entries, states, users, opts, devices, areas = _wigton_with(presence_coordinator_enabled=True)
    ents = [e for e in ents if e["platform"] not in set(housemod.CAR_PLATFORMS) | set(housemod.CAMERA_PLATFORMS)]
    ents = [e for e in ents if not e["entity_id"].startswith("media_player.")]
    states = [s for s in states if not s["entity_id"].startswith("media_player.")]
    cfg, R = generate.build_v9((ents, entries, states, users, opts, devices, areas), "wigton")
    assert R.missing() == []
    lay = _home(cfg)["cards"][0]["layout"]
    assert lay["grid-template-columns"] == "64px 452px 1fr 1fr 1fr"
    assert lay["grid-template-areas"].split("\n") == ['"rail hero needs next next"', '"rail hero climate rooms rooms"',
                                                      '"rail hero people weather weather"']


def test_home_template_edit_fails_loudly_on_drift():
    import views
    with pytest.raises(ValueError):
        views._edit("abc", ("xyz", ""))



# ------------------------------------------------------------------ phone tab bar clears the system navigation bar
def test_phone_tab_bar_clears_system_nav(wigton):
    """Android drew back/recents over the bar's icons (12-21): every bottom-bar button pads by the bottom inset,
    and the compact page padding grows by the same amount so the last tile is not hidden."""
    cfg, _ = wigton
    hosts = [o["extra_styles"] for v in cfg["views"] for o in _walk(v)
             if isinstance(o.get("extra_styles"), str) and "bottom:0" in o["extra_styles"]]
    assert hosts
    for css in hosts:
        assert "padding-bottom:var(--safe-area-inset-bottom, env(safe-area-inset-bottom, 0px))" in css
        assert "height:calc(58px + var(--safe-area-inset-bottom" in css
    pads = [o["padding"] for v in cfg["views"] for o in _walk(v)
            if isinstance(o.get("padding"), str) and o["padding"].startswith(("10px 10px ", "12px 14px "))]
    assert pads and all("safe-area-inset-bottom" in p for p in pads)


# ------------------------------------------------------------------ charger-only Energy (no battery) gets no Energy page
def _with_cm(name, **cm):
    ins = list(_ins(name))
    opts = json.loads(json.dumps(ins[KEYS.index("opts")]))
    for v in opts.values():
        if isinstance(v, dict) and v.get("entry_type") == "coordinator_manager":
            v.update(cm)
    ins[KEYS.index("opts")] = opts
    return tuple(ins)


def test_wigton_charger_only_energy_builds_without_energy_page():
    """12-21: Energy on at Wigton for the car charger alone made the generator add Madrone's battery/solar Energy
    page, whose sensors Wigton lacks, so every save was refused (UNRESOLVED). No battery -> no Energy page."""
    cfg, R = generate.build_v9(_with_cm("wigton", energy_coordinator_enabled=True), "wigton")
    assert not R.missing()
    assert "energy" not in R.house.pages()
    assert not any(v.get("path") == "energy" for v in cfg["views"])


def test_battery_configured_keeps_energy_page():
    _, R = generate.build_v9(_with_cm("wigton", energy_coordinator_enabled=True, energy_battery_soc_entity="sensor.x"), "wigton")
    assert "energy" in R.house.pages()
