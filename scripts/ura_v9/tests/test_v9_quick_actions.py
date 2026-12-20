"""Quick actions for a house without the Security coordinator (V9-WIGTON-QUICK-ACTIONS): the page is house-driven.

Madrone (Security on) keeps its garage/patio/locks page byte-identical (test_v9_houses.test_madrone_byte_identical).
Wigton (Security off) gets whole-house scripts, blinds by registry area, lights by zone and area, thermostats.

  .venv-ha/bin/python -m pytest scripts/ura_v9/tests -q
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import generate  # noqa: E402
import house as housemod  # noqa: E402
from resolve import Resolver  # noqa: E402

KEYS = ("entities", "entries", "states", "users", "opts", "devices", "areas")


def _ins(name):
    d = json.loads((HERE / "fixtures" / f"{name}_inputs.json").read_text())
    return [copy.deepcopy(d.get(k, [])) for k in KEYS]


def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _views(cfg):
    return {v["path"]: v for v in cfg["views"]}


def _taps(view):
    return [o["tap_action"] for o in _walk(view) if isinstance(o.get("tap_action"), dict)]


def _groups(view):
    """Quick-action group tiles: title -> E."""
    return {o["variables"]["E"]["t"]: o["variables"]["E"] for o in _walk(view)
            if isinstance(o.get("variables"), dict) and isinstance(o["variables"].get("E"), dict) and "k" in o["variables"]["E"]}


@pytest.fixture(scope="module")
def wig():
    return generate.build_v9(_ins("wigton"), "wigton")


# ------------------------------------------------------------------ the gate
def test_wigton_gets_actions_second_without_security(wig):
    cfg, R = wig
    assert not R.house.enabled("security")
    assert R.house.actions_style == "house"
    top = [v["path"] for v in cfg["views"] if not v.get("subview")]
    assert top[:2] == ["home", "actions"]
    # the rail lists it second as well
    rail = [o["tap_action"]["navigation_path"] for o in _walk(_views(cfg)["home"]) if isinstance(o.get("tap_action"), dict)
            and str(o["tap_action"].get("navigation_path", "")).startswith("/ura-wigton-v9/")]
    assert rail.index("/ura-wigton-v9/actions") < rail.index("/ura-wigton-v9/rooms")


def test_madrone_keeps_the_security_actions_page():
    R = Resolver(*_ins("madrone"), house="madrone")
    assert R.house.actions_style == "security"
    assert R.house.pages()[:2] == ["home", "actions"]


def test_no_quick_action_content_means_no_page():
    ins = _ins("wigton")
    qa_ids = set()
    R = Resolver(*ins, house="wigton")
    qa = R.house.quick_actions()
    qa_ids |= set(qa["scripts"].values()) | set(qa["media"]) | set(qa["unplaced"])
    for _, es in qa["blinds"] + qa["lights"]:
        qa_ids |= set(es)
    ins[0] = [e for e in ins[0] if e["entity_id"] not in qa_ids]
    ins[2] = [s for s in ins[2] if s["entity_id"] not in qa_ids]
    cfg, R2 = generate.build_v9(tuple(ins), "wigton")
    assert R2.house.actions_style == ""
    assert "actions" not in R2.house.pages()
    assert not {"actions", "actions-blinds", "actions-lights"} & set(_views(cfg))
    assert R2.missing() == []


# ------------------------------------------------------------------ the page
def test_wigton_groups_and_counts(wig):
    cfg, R = wig
    V = _views(cfg)
    g = _groups(V["actions"])
    assert set(g) == {"Whole house", "Blinds", "Lights", "Thermostats"}
    assert len(g["Blinds"]["ids"]) == 35                      # every overkiz blind (no door covers here)
    assert all(e.startswith("cover.") for e in g["Blinds"]["ids"])
    assert g["Thermostats"]["ids"] == ["climate.master_closet_ecobee_downstairs", "climate.study_hallway_ecobee_master_suite",
                                       "climate.game_room_ecobee_upstairs"]
    lights = g["Lights"]["ids"]
    assert len(lights) == 76 and all(e.split(".")[0] in ("light", "switch") for e in lights)
    performs = {t.get("perform_action") for t in _taps(V["actions"])}
    for s in ("script.wigton_qa_all_lights_off", "script.wigton_qa_common_lights_off", "script.wigton_qa_media_off",
              "script.wigton_qa_blinds_open", "script.wigton_qa_blinds_close", "script.wigton_qa_thermostats_cool_72",
              "script.wigton_qa_thermostats_eco_78", "script.wigton_qa_thermostats_off"):
        assert s in performs, s
    assert any(o.get("entity") == "media_player.home_theater" for o in _walk(V["actions"]))
    assert "actions-blinds" in V and "actions-lights" in V and V["actions-blinds"]["subview"]


def test_blinds_grouped_by_registry_area(wig):
    cfg, R = wig
    caps = [o["variables"]["E"]["t"] for o in _walk(_views(cfg)["actions-blinds"])
            if isinstance(o.get("variables"), dict) and isinstance(o["variables"].get("E"), dict) and "t" in o["variables"]["E"]]
    assert "Gym · 5" in caps and "Living Room · 4" in caps and "Kelechi room · 3" in caps
    assert len(caps) == 15
    # every per-room open/close names exactly that area's covers
    gym = [t for t in _taps(_views(cfg)["actions-blinds"]) if t.get("confirmation", {}).get("text") == "Open the Gym blinds?"]
    assert len(gym) == 1 and len(gym[0]["target"]["entity_id"]) == 5


def test_area_comes_from_registry_not_the_entity_id():
    """Move one cover to another area in the registry: it moves rooms, whatever its entity id says."""
    ins = _ins("wigton")
    R = Resolver(*ins, house="wigton")
    a_gym = next(a for a, cs in R.house.quick_actions()["blinds"] if "cover.all_house_gym_left_1" in cs)
    other = next(a for a, cs in R.house.quick_actions()["blinds"] if a != a_gym)
    for e in ins[0]:
        if e["entity_id"] == "cover.all_house_gym_left_1":
            e["area_id"] = other
    qa = Resolver(*ins, house="wigton").house.quick_actions()
    got = dict(qa["blinds"])
    assert "cover.all_house_gym_left_1" in got[other] and "cover.all_house_gym_left_1" not in got[a_gym]


def test_device_area_is_used_when_the_entity_has_none():
    ents = [{"entity_id": "cover.x", "platform": "p", "unique_id": "1", "device_id": "d1", "area_id": None},
            {"entity_id": "cover.y", "platform": "p", "unique_id": "2", "device_id": "d2", "area_id": "kitchen"}]
    R = Resolver(ents, [], [], [{"id": "o", "is_owner": True}], {}, [{"id": "d1", "area_id": "study"}, {"id": "d2", "area_id": "study"}],
                 [{"area_id": "study", "name": "Study"}, {"area_id": "kitchen", "name": "Kitchen"}], house="wigton")
    assert R.area_of("cover.x") == "study"       # device area
    assert R.area_of("cover.y") == "kitchen"     # the entity's own area wins


def test_lights_grouped_by_zone_then_room(wig):
    cfg, R = wig
    caps = [o["variables"]["E"]["t"] for o in _walk(_views(cfg)["actions-lights"])
            if isinstance(o.get("variables"), dict) and isinstance(o["variables"].get("E"), dict) and "t" in o["variables"]["E"]]
    text = json.dumps(_views(cfg)["actions-lights"], ensure_ascii=False)
    # zone captions in Zone Manager order, then the areas no URA room is in
    order = [text.index(z) for z in ("Back hallway · ", "Entertainment Zone · ", "Master Suite · ", "Upstairs Zone · ", "Other rooms · ")]
    assert order == sorted(order)
    assert "Master Bathroom" in caps and "Kitchen" in caps
    assert "20 with no room in HA are not listed" in text


def test_controls_skip_config_hidden_and_disabled_entities():
    ents = [{"entity_id": f"switch.s{i}", "platform": "shelly", "unique_id": str(i), "area_id": "a", **kw}
            for i, kw in enumerate([{}, {"entity_category": "config"}, {"hidden_by": "user"}, {"disabled_by": "user"}])]
    ents.append({"entity_id": "switch.other", "platform": "unifi", "unique_id": "9", "area_id": "a"})
    R = Resolver(ents, [], [], [{"id": "o", "is_owner": True}], house="wigton")
    assert R.controls("switch", ["shelly"]) == ["switch.s0"]


# ------------------------------------------------------------------ confirmations
def test_moving_blinds_or_many_lights_always_asks(wig):
    cfg, _ = wig
    V = _views(cfg)
    checked = 0
    for path in ("actions", "actions-blinds", "actions-lights"):
        for t in _taps(V[path]):
            svc = t.get("perform_action") or ""
            if t.get("action") == "toggle" and path == "actions-lights":
                continue                                   # one circuit: a plain toggle
            if svc.startswith(("cover.", "homeassistant.turn_off", "script.wigton_qa_")) or (t.get("action") == "toggle" and path == "actions-blinds"):
                assert t.get("confirmation", {}).get("text"), (path, svc or t)
                checked += 1
    assert checked >= 8 + 15 * 2 + 35 + 4


# ------------------------------------------------------------------ a missing entity is dropped, not hard-coded
def test_entity_absent_from_registry_is_dropped():
    ins = _ins("wigton")
    gone = {"script.wigton_qa_media_off", "cover.all_house_study_1", "media_player.home_theater"}
    ins[0] = [e for e in ins[0] if e["entity_id"] not in gone]
    ins[2] = [s for s in ins[2] if s["entity_id"] not in gone]
    cfg, R = generate.build_v9(tuple(ins), "wigton")
    assert R.missing() == []
    s = json.dumps([v for v in cfg["views"] if v["path"].startswith("actions")])
    for e in gone:
        assert e not in s, e
    assert "script.wigton_qa_all_lights_off" in s and "cover.all_house_study_2" in s
    assert "Media off" not in s


def test_door_covers_are_never_blinds():
    """A garage door / gate cover (registry device class) is not a blind: never one-tap from Quick actions."""
    ents = [{"entity_id": "cover.shade", "platform": "p", "unique_id": "1", "area_id": "a", "device_class": "shade"},
            {"entity_id": "cover.shade_two", "platform": "p", "unique_id": "2", "area_id": "a", "device_class": "garage"},
            {"entity_id": "cover.gate", "platform": "p", "unique_id": "3", "area_id": "a", "original_device_class": "gate"}]
    R = Resolver(ents, [], [], [{"id": "o", "is_owner": True}], house="wigton")
    assert R.house.quick_actions()["blinds"] == [("a", ["cover.shade"])]
