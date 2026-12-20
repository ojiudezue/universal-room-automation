#!/usr/bin/env python3
"""Turn a full generator snapshot (generate.py --save-snapshot, gitignored) into a small, scrubbed test fixture.

  .venv-ha/bin/python scripts/ura_v9/tests/fixtures/make_fixture.py <snapshot.json> <house> <out.json> [--replace OLD=NEW ...]

Keeps only what the v9 generator reads, then removes personal data:
  - entities: URA platform, vehicle/camera/SPAN platforms (scanned by the generator), and every id the build references;
    registry fields the generator reads only
  - states: those entities only; no context/timestamps; person/device_tracker/zone keep friendly_name only;
    location, GPS, entity_picture (camera access tokens) and e-mail/phone-shaped attributes dropped
  - users: id, is_owner, system_generated; the owner keeps a first name (the UI says "<name>'s account only")
  - URA options: Home / Zone Manager / Coordinator Manager entries reduced to the keys house.py reads; room entries lose
    any key that looks like a credential, address or notification target
  - --replace OLD=NEW rewrites a substring everywhere (the NWS weather entity id encodes the home's coordinates)
  - --enable=presence,safety also keeps what the build references with those coordinators switched on in the Coordinator
    Manager entry (a house about to turn them on) and checks that build too; the fixture keeps the house's real flags
Then it rebuilds from the scrubbed fixture and refuses to write it unless the output is identical to the full build.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

V9 = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(V9))
import generate  # noqa: E402
import house as housemod  # noqa: E402

ENT_KEYS = ("entity_id", "platform", "unique_id", "device_id", "disabled_by", "device_class", "original_device_class", "translation_key", "config_entry_id",
            "area_id", "hidden_by", "entity_category")   # Quick actions: room by area, controls only
FX_KEYS = ("entities", "entries", "states", "users", "opts", "devices", "areas")
SCAN_PLATFORMS = {"universal_room_automation", "span_panel"} | set(housemod.CAR_PLATFORMS) | set(housemod.CAMERA_PLATFORMS)
DROP_ATTRS = {"latitude", "longitude", "gps_accuracy", "entity_picture", "access_token", "altitude", "course", "speed", "vertical_accuracy",
              "user_id", "device_trackers", "source", "ip", "ip_address", "mac", "mac_address", "host", "serial_number",
              "active_queue"}   # Music Assistant queue id = the player's hardware id (Sonos RINCON_<mac>)
PRIVATE_DOMAINS = ("person.", "device_tracker.", "zone.")
SECRETISH = re.compile(r"(token|password|passwd|secret|api_?key|apikey|webhook|phone|email|e_mail|address|recipient|chat_id|"
                       r"pushover|imessage|whatsapp|bluebubbles|_url$|^url$|host|user_key|notification_target|notify)", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"(?<![\w.])\+?\d[\d\s().-]{8,}\d(?![\w.])")
HOME_KEYS = {"entry_type", "tracked_persons", "weather_entity", "outside_temp_sensor", "outside_humidity_sensor"}
ZONE_KEYS = {"zone_rooms", "zone_thermostat", "zone_player_entity", "zone_is_outdoor", "zone_cameras", "hvac_ac_load_sensor"}
ENTITY_RE = re.compile(r"\b[a-z_]+\.[a-z0-9_]+\b")


def _bad_value(v):
    s = json.dumps(v)
    return bool(EMAIL.search(s) or PHONE.search(s) or "RINCON_" in s)   # Sonos hardware id (from the MAC), e.g. in media_content_id


def scrub_opts(opts):
    out = {}
    for eid, o in opts.items():
        t = o.get("entry_type")
        if t == "integration":
            out[eid] = {k: v for k, v in o.items() if k in HOME_KEYS}
        elif isinstance(o.get("zones"), dict):
            out[eid] = {"entry_type": t, "zones": {z: {k: v for k, v in (c or {}).items() if k in ZONE_KEYS} for z, c in o["zones"].items()}}
        elif t == "coordinator_manager":
            out[eid] = {k: v for k, v in o.items() if k == "entry_type" or k.endswith("_enabled") or k == "energy_l1_charger_entities"}
        else:
            out[eid] = {k: v for k, v in o.items() if not SECRETISH.search(k) and not _bad_value(v)}
    return out


SLIM_ATTRS = ("friendly_name", "unit_of_measurement", "device_class")


# review C1: where people are. places-integration sensors (street, city, distance), URA per-person location sensors
# and sun times (imply latitude/longitude). The build reads only their ids, never these values.
WHERE_STATE = re.compile(r"^sensor\.[a-z0-9_]*_place_[a-z0-9_]+$|^(binary_)?sensor\.[a-z0-9_]*universal_room_automation_[a-z0-9_]+_"
                         r"(location|previous_location|likely_next_room|current_path|phone_left_behind)$")
SUN_ATTRS_KEEP = ("friendly_name",)


def scrub_where(x):
    eid = x["entity_id"]
    if WHERE_STATE.match(eid):
        return {"entity_id": eid, "state": "unknown", "attributes": {k: v for k, v in x["attributes"].items() if k in SLIM_ATTRS}}
    if eid == "sun.sun":
        return {"entity_id": eid, "state": x.get("state"), "attributes": {k: v for k, v in x["attributes"].items() if k in SUN_ATTRS_KEEP}}
    return x


def scrub_state(s, ref):
    eid = s["entity_id"]
    a = s.get("attributes") or {}
    if eid not in ref:  # kept only so registry scans (cars, cameras, SPAN, URA uids) see it: name + unit are enough
        a = {k: v for k, v in a.items() if k in SLIM_ATTRS}
    if eid.startswith(PRIVATE_DOMAINS):
        # person: the HA login id (opaque) and tracker ids tie Places sensors and the places account to a person
        keep = ("friendly_name", "user_id", "device_trackers") if eid.startswith("person.") else ("friendly_name",)
        a = {k: v for k, v in a.items() if k in keep}
    else:
        a = {k: v for k, v in a.items() if k not in DROP_ATTRS and not _bad_value(v)}
    return scrub_where({"entity_id": eid, "state": s.get("state"), "attributes": a})


def replace_all(o, reps):
    s = json.dumps(o)
    for a, b in reps:
        s = s.replace(a, b)
    return json.loads(s)


def build_hash(ins, house):
    cfg, R = generate.build_v9(ins, house)
    return hashlib.sha256(json.dumps(cfg, indent=1).encode()).hexdigest(), cfg, R


def with_enabled(ins, coords):
    """The same inputs with these coordinators switched on in the Coordinator Manager entry."""
    ins = json.loads(json.dumps(list(ins)))
    for o in ins[4].values():
        if o.get("entry_type") == "coordinator_manager":
            o.update({housemod.COORDINATOR_ENABLED_KEYS[c]: True for c in coords})
    return tuple(ins)


def main():
    src, house, dst = sys.argv[1], sys.argv[2], sys.argv[3]
    enable = [c for x in sys.argv[4:] if x.startswith("--enable=") for c in x.split("=", 1)[1].split(",") if c]
    reps = [tuple(x.split("=", 1)) for x in sys.argv[4:] if "=" in x and not x.startswith("--")]
    d = json.loads(Path(src).read_text())
    d.setdefault("devices", [])
    d.setdefault("areas", [])
    ins = tuple(d[k] for k in FX_KEYS)
    full_hash, cfg, R = build_hash(ins, house)
    assert not R.missing(), R.missing()
    ref = set(ENTITY_RE.findall(json.dumps(cfg))) | set(R.used_map())
    ref |= set(R.house.quick_actions()["unplaced"])   # counted (not shown) on the Lights by room page
    if enable:
        on_cfg, on_R = build_hash(with_enabled(ins, enable), house)[1:]
        assert not on_R.missing(), on_R.missing()
        ref |= set(ENTITY_RE.findall(json.dumps(on_cfg))) | set(on_R.used_map())
    def scanned(e):
        if e["platform"] in housemod.CAMERA_PLATFORMS:
            return e["entity_id"].startswith("camera.")
        return e["platform"] in SCAN_PLATFORMS

    def slim(e):
        x = {k: e.get(k) for k in ENT_KEYS}
        # only URA (room/zone uids) and SPAN (circuit-id uids) unique ids are read; others can carry MACs or coordinates
        if e["platform"] not in ("universal_room_automation", "span_panel"):
            x["unique_id"] = hashlib.sha1(str(e.get("unique_id")).encode()).hexdigest()[:16]
        return x

    ents = [slim(e) for e in d["entities"] if scanned(e) or e["entity_id"] in ref]
    keep = {e["entity_id"] for e in ents} | ref
    states = [scrub_state(s, ref) for s in d["states"] if s["entity_id"] in keep]
    devs_needed = {e["device_id"] for e in ents if e.get("device_id") and e["platform"] in (set(housemod.CAR_PLATFORMS) | set(housemod.CAMERA_PLATFORMS))}
    # Quick actions read a referenced entity's device area (house.quick_actions): keep those devices' area_id only
    devs_area = {e["device_id"] for e in ents if e.get("device_id") and e["entity_id"] in ref}
    devices = [dict({"id": x["id"], "name": x.get("name"), "name_by_user": x.get("name_by_user")} if x["id"] in devs_needed else {"id": x["id"]},
                    **({"area_id": x.get("area_id")} if x["id"] in devs_area else {}))
               for x in d["devices"] if x["id"] in devs_needed | devs_area]
    used_areas = {e.get("area_id") for e in ents} | {x.get("area_id") for x in devices}
    areas = [{"area_id": a["area_id"], "name": a.get("name")} for a in d["areas"] if a["area_id"] in used_areas]
    users = []
    places_user = R.house.places_user()
    for u in d["users"]:
        x = {"id": u["id"], "is_owner": bool(u.get("is_owner")), "system_generated": bool(u.get("system_generated"))}
        if (u.get("is_owner") or u["id"] == places_user) and u.get("name"):
            x["name"] = u["name"].split(" ")[0]
        users.append(x)
    entries = [{"domain": e["domain"], "entry_id": e["entry_id"], "title": e["title"]} for e in d["entries"] if e["domain"] == "universal_room_automation"]
    entries += [{"domain": "places", "entry_id": e["entry_id"], "devicetracker_id": e.get("devicetracker_id")} for e in d["entries"] if e["domain"] == "places"]
    fx = dict(entities=ents, entries=entries, states=states, users=users, opts=scrub_opts(d["opts"]), devices=devices, areas=areas)
    # the same substitutions applied to the full input give the reference the scrubbed fixture must reproduce
    ref_hash = build_hash(tuple(replace_all(x, reps) for x in ins), house)[0] if reps else full_hash
    fx = replace_all(fx, reps)
    got = build_hash(tuple(fx[k] for k in FX_KEYS), house)[0]
    if got != ref_hash:
        sys.exit(f"REFUSING: scrubbed fixture builds differently ({got[:12]} != {ref_hash[:12]})")
    if enable:
        on_ref = build_hash(with_enabled(tuple(replace_all(x, reps) for x in ins), enable), house)[0]
        on_got = build_hash(with_enabled(tuple(fx[k] for k in FX_KEYS), enable), house)[0]
        if on_got != on_ref:
            sys.exit(f"REFUSING: scrubbed fixture with {','.join(enable)} on builds differently ({on_got[:12]} != {on_ref[:12]})")
    Path(dst).write_text(json.dumps(fx, separators=(",", ":"), sort_keys=False))
    print(f"wrote {dst} ({Path(dst).stat().st_size // 1024} KB) build sha256={got}")


if __name__ == "__main__":
    main()
