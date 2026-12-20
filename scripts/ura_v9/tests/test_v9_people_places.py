"""People page Places tiles (card WIGTON-PEOPLE-PLACES-1): each person's `places` sensors come from the entity registry
(platform places + translation_key, tied to a person through the Places entry's devicetracker_id), for any house; only
the house's places account sees them. Madrone's output stays byte-identical (test_v9_houses.py SHA pins)."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import generate  # noqa: E402
import pages  # noqa: E402
from resolve import Resolver  # noqa: E402

KEYS = ("entities", "entries", "states", "users", "opts", "devices", "areas")


def _ins(name):
    d = json.loads((HERE / "fixtures" / f"{name}_inputs.json").read_text())
    return [copy.deepcopy(d.get(k, [])) for k in KEYS]


def _person_tiles(view):
    """(gate users, E, OWNER) for every person tile on the People view."""
    out = []

    def walk(o):
        if isinstance(o, dict):
            if o.get("type") == "conditional" and isinstance(o.get("card"), dict):
                v = o["card"].get("variables") or {}
                if str((v.get("E") or {}).get("p") or "").startswith("person."):
                    out.append((o["conditions"][0]["users"], v["E"], v.get("OWNER")))
            for x in o.values():
                walk(x)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    walk(view)
    return out


def _tiles(R):
    view = pages.people(R)
    tiles = _person_tiles(view)
    assert tiles, "no person tiles found"
    return view, tiles


def _places_ent(eid, key, entry):
    return {"entity_id": eid, "platform": "places", "unique_id": eid + "-u", "device_id": None, "disabled_by": None,
            "device_class": None, "original_device_class": None, "translation_key": key, "config_entry_id": entry}


def test_madrone_places_follow_the_registry():
    R = Resolver(*_ins("madrone"), house="madrone")
    got = {E["p"]: (E["pname"], E["pcity"], E["pdist"]) for _, E, _ in _tiles(R)[1]}
    assert got["person.oji_udezue"] == ("sensor.oji_place_place_name", "sensor.oji_place_city", "sensor.oji_place_distance_from_home")
    assert got["person.ziri"] == ("sensor.ziri_place_place_name", "sensor.ziri_place_city", "sensor.ziri_place_distance_from_home")
    owner = R.owner_id()
    assert all(o == owner for _, _, o in _tiles(R)[1])


def test_wigton_places_tiles_for_omonele_only_and_her_account():
    R = Resolver(*_ins("wigton"), house="wigton")
    view, tiles = _tiles(R)
    by = {}
    for users, E, owner in tiles:
        by.setdefault(E["p"], []).append((users, E, owner))
    om = by["person.omonele"]
    assert all(E["pname"] == "sensor.omonele_place_place_name" and E["pcity"] == "sensor.omonele_place_city"
               and E["pdist"] == "sensor.omonele_place_distance_from_home" for _, E, _ in om)
    for p in ("person.chienye", "person.kelechi", "person.grandmaj"):
        assert all(E["pname"] is None and E["pcity"] is None and E["pdist"] is None for _, E, _ in by[p]), p
    # the address shows only on Omonele's login (not the owner, not the wall account)
    assert {o for _, _, o in tiles} == {"wigton-omonele"}
    gated = [u for u, E, _ in tiles if E["p"] == "person.omonele"]
    assert ["wigton-omonele"] in gated
    assert all("wigton-omonele" not in u for u in gated if u != ["wigton-omonele"])
    assert "Omonele’s account only" in json.dumps(view, ensure_ascii=False)


def test_wigton_full_build_resolves_places():
    cfg, R = generate.build_v9(tuple(_ins("wigton")), "wigton")
    assert not R.missing()
    assert "sensor.omonele_place_distance_from_home" in R.used_map()


def test_tracker_listed_by_person_ties_to_that_person_only():
    ents, entries, states, users, opts, devices, areas = _ins("wigton")
    # a second Places entry following a phone tracker that Chienye's person lists; a disabled sensor is ignored
    for s in states:
        if s["entity_id"] == "person.chienye":
            s["attributes"]["device_trackers"] = ["device_tracker.phone_c"]
    entries.append({"domain": "places", "entry_id": "pl-c", "devicetracker_id": "device_tracker.phone_c"})
    ents += [_places_ent("sensor.where_c_name", "place_name", "pl-c"), _places_ent("sensor.where_c_town", "city", "pl-c"),
             dict(_places_ent("sensor.where_c_dist", "distance_from_home", "pl-c"), disabled_by="user")]
    # an entry following a tracker no person lists (and no profile mapping): ties to nobody
    entries.append({"domain": "places", "entry_id": "pl-x", "devicetracker_id": "device_tracker.stray"})
    ents.append(_places_ent("sensor.where_x_name", "place_name", "pl-x"))
    R = Resolver(ents, entries, states, users, opts, devices, areas, house="wigton")
    assert R.house.places["person.chienye"] == {"place_name": "sensor.where_c_name", "city": "sensor.where_c_town"}
    assert set(R.house.places) == {"person.omonele", "person.chienye"}
    assert "sensor.where_x_name" not in json.dumps(pages.people(R))


def test_places_account_without_linked_user_fails_loudly():
    ents, entries, states, users, opts, devices, areas = _ins("wigton")
    for s in states:
        if s["entity_id"] == "person.omonele":
            s["attributes"].pop("user_id")
    R = Resolver(ents, entries, states, users, opts, devices, areas, house="wigton")
    with pytest.raises(ValueError, match="places_account"):
        pages.people(R)


def test_places_account_with_dangling_user_fails_loudly():
    ents, entries, states, users, opts, devices, areas = _ins("wigton")
    for s in states:
        if s["entity_id"] == "person.omonele":
            s["attributes"]["user_id"] = "no-such-user"
    R = Resolver(ents, entries, states, users, opts, devices, areas, house="wigton")
    with pytest.raises(ValueError, match="missing, inactive or system-generated"):
        pages.people(R)


def _health_gates(o, acc):
    if isinstance(o, dict):
        c = o.get("card")
        if o.get("type") == "conditional" and isinstance(c, dict) and "/health" in json.dumps(c.get("tap_action") or {}):
            acc.append(o["conditions"][0]["users"])
        for x in o.values():
            _health_gates(x, acc)
    elif isinstance(o, list):
        for x in o:
            _health_gates(x, acc)
    return acc


@pytest.mark.parametrize("presence", [False, True])
def test_owner_tools_stay_with_the_real_owner_on_wigton_people(presence):
    R = Resolver(*_ins("wigton"), house="wigton")
    R.house.coordinators["presence"] = presence
    assert R.owner_id() != R.house.places_user()
    gates = _health_gates(pages.people(R), [])
    assert gates and all(g == [R.owner_id()] for g in gates), gates


def test_two_places_entries_for_one_person_fail_loudly():
    ents, entries, states, users, opts, devices, areas = _ins("wigton")
    ents.append(_places_ent("sensor.dup_name", "place_name", "dup-entry"))
    entries.append({"entry_id": "dup-entry", "domain": "places", "devicetracker_id": "person.omonele"})
    R = Resolver(ents, entries, states, users, opts, devices, areas, house="wigton")
    with pytest.raises(ValueError, match="more than one Places entry"):
        R.house.places


def test_tracker_on_two_persons_only_fails_when_places_follows_it():
    ents, entries, states, users, opts, devices, areas = _ins("wigton")
    persons = [s for s in states if s["entity_id"].startswith("person.")][:2]
    for s in persons:
        s["attributes"].setdefault("device_trackers", []).append("device_tracker.shared_stray")
    R = Resolver(ents, entries, states, users, opts, devices, areas, house="wigton")
    assert "person.omonele" in R.house.places          # unrelated shared tracker: no error
    entries.append({"entry_id": "stray-entry", "domain": "places", "devicetracker_id": "device_tracker.shared_stray"})
    R = Resolver(ents, entries, states, users, opts, devices, areas, house="wigton")
    with pytest.raises(ValueError, match="listed on two persons"):
        R.house.places
