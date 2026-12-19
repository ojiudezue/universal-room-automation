"""Shared, target-neutral dashboard model (PLANNING_ks_native_dashboard.md D1 + §16).

Built once from the Resolver. Holds per-feature DATA (resolved entity ids, labels, slugs, paths) and per-PAGE feature
lists, keyed by the release-matrix feature keys (`release_matrix.yaml`). It never emits a card.

Today only the KS native emitter (`native/`) reads it. The v9 Lovelace emitter (`views.py`, `rooms.py`, `zones.py`,
`pages.py`) still resolves its own entities and its output is unchanged; it moves onto this layer later. Until then
`test_native_entities_subset_of_v9` guards drift: every entity the model hands the native emitter must be one the v9
document also uses (or one the resolver registered).

Entity resolution reuses the v9 helpers so the two targets cannot diverge on ids or slugs:
rooms.room_ents / rooms.short / rooms.slug, zones.zone_ents / zones.zslug, Resolver.ura_entity / Resolver.ext.
"""
from __future__ import annotations

import rooms as roomsmod
from resolve import DOOR_CLASSES
import zones as zonesmod

V9_BASE = "/ura-v9"

# Page -> features, in display order. Feature keys are the release_matrix.yaml row keys.
PAGES = {
    "home": ["home.hero", "home.modes", "home.quick_actions", "home.needs", "home.next", "home.tiles", "home.cars", "home.weather", "home.music"],
    "rooms": ["rooms.zone_header", "rooms.card", "rooms.in_use_first", "room.detail"],
    "zones": ["zones.card", "zones.detail"],
    "climate": ["climate.zone", "climate.thermostat", "climate.behaviour", "climate.saved", "climate.watch"],
    "energy": ["energy.posture", "energy.flow", "energy.kpis", "energy.ev", "energy.charts", "energy.top_draws", "energy.infra"],
    "security": ["security.summary", "security.locks", "security.garages", "security.patio", "security.cameras", "security.timeline"],
    "people": ["people.persons"],
    "health": ["health.overview", "health.devices_offline"],
    "actions": ["actions.page"],
}

# v9 page path -> native view path (§6 step 5); anything unmapped goes to "home".
V9_TO_NATIVE = {"home": "home", "actions": "home", "rooms": "rooms", "rooms-all": "rooms", "rooms-attn": "rooms",
                "climate": "climate", "energy": "energy", "energy-draws": "energy", "security": "security",
                "people": "home", "health": "home"}
# native view -> v9 page (§6 step 2)
NATIVE_TO_V9 = {"home": "home", "rooms": "rooms", "zones": "rooms", "climate": "climate", "energy": "energy", "security": "security"}


def v9_to_native(path: str) -> str:
    """Map any generated v9 path (no leading /ura-v9/) to a native view; total, defaults to home."""
    p = path.strip("/").split("/")[-1].split("?")[0]
    if p in V9_TO_NATIVE:
        return V9_TO_NATIVE[p]
    if p.startswith("room-") or p.startswith("rooms-"):
        return "rooms"
    if p.startswith("security") or p.startswith("camera"):
        return "security"
    if p.startswith("energy"):
        return "energy"
    return "home"


def v9_page(path: str) -> str:
    """The v9 nav page (views.NAV) a generated v9 view belongs to: its release-matrix `page`."""
    p = path.strip("/").split("/")[-1]
    if p.startswith(("room-", "rooms")):
        return "rooms"
    for page in ("energy", "security", "climate", "people", "health", "actions", "home"):
        if p == page or p.startswith(page + "-") or p.startswith(page + "_"):
            return page
    if p.startswith(("camera", "cam-", "devices")):
        return "security" if not p.startswith("devices") else "health"
    return p


HW_WORDS = {"dimmer", "switch", "mmwave", "lux", "pm", "ino", "inovelli", "wifi", "zigbee", "zwave", "matter", "thread", "shelly", "shellydimmer",
            "shelly1pmgen3", "shelly2pmgen3", "polyfan", "tapo", "pelonis", "kasa", "lutron", "hue", "govee", "wiz", "sonoff", "tuya", "meross", "fan", "light", "lights", "socket", "plug", "relay", "rgbw", "motion", "gen3", "smartplug", "moes"}


FIXTURE_WORDS = {"overhead", "chandelier", "sconce", "globes", "range", "cabinet", "pucks", "desk", "wall", "ceiling", "string", "shower",
                 "vanity", "mirror", "lamp", "island", "pendant", "recessed", "accent", "under", "left", "right", "center", "top", "bottom",
                 "entry", "shade", "blinds", "blind", "door", "humidity", "exhaust", "stairs", "bed", "reading", "floor", "fancy", "breakfast",
                 "chandeliers", "pendants", "downlights", "uplights", "porch", "patio", "garden", "flood", "spot", "strip", "toilet", "tub"}


def label(name: str, room: str) -> str:
    """A control label from a device's friendly name: split CamelCase, drop hardware words, model numbers and the
    room's own words (the popup already names the room). Empty when nothing human is left."""
    import re
    n = re.sub(r"[_\-]+", " ", name or "")
    n = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", n)  # KitchenGlobes, DNGuest
    room_words = {w.lower() for w in re.findall(r"[A-Za-z]+", room)} | {"bedroom", "room", "bath", "bathroom"} & {w.lower() for w in room.split()}
    words = [w for w in n.split() if w.lower() not in HW_WORDS and w.lower() not in room_words and not re.search(r"\d", w) and len(w) > 1 and not (w.isupper() and len(w) <= 3)]
    # Only fixture words survive; anything else (brands, model codes, owner names) makes the label generic.
    words = list(dict.fromkeys(w.lower() for w in words))
    if not words or any(w not in FIXTURE_WORDS for w in words):
        return ""
    out = " ".join(words)
    return out[:1].upper() + out[1:]


def labels(R, eids, room, kind):
    """One label per control; generic ("Light 2") where the device name says nothing; never two the same."""
    raw = [label(((R.state(x) or {}).get("attributes", {}) or {}).get("friendly_name") or "", room) for x in eids]
    out = []
    for i, n in enumerate(raw):
        k = kind
        if kind == "Blind":  # a cover's own device class names it (a garage door is not a blind)
            dc = R.device_class(eids[i])
            k = {"garage": "Garage door", "door": "Door", "gate": "Gate", "window": "Window", "awning": "Awning"}.get(dc, "Blind")
        if not n or len(n) > 22 or raw.count(n) > 1:
            n = k if len(eids) == 1 else f"{k} {i + 1}"
        out.append(n)
    return out


def _state(R, eid):
    return (R.state(eid) or {}).get("attributes", {}) if eid else {}


def build(R, panel="master"):
    """The model: {"house", "rooms", "zones", "hvac", "energy", "security", "pages", "paths"}."""
    U, X = R.ura_entity, R.ext
    house = dict(
        hs=U("sensor.ura_presence_coordinator_presence_house_state"),
        sel=U("select.ura_presence_coordinator_house_state_override"),
        guest_left=U("button.ura_presence_coordinator_guest_left"),
        wx=X("weather.phalanxmadrone"), sun=X("sun.sun"),
        inside=U("sensor.universal_room_automation_house_avg_temperature"),
        rooms=U("sensor.universal_room_automation_rooms_occupied"),
        census=U("sensor.universal_room_automation_total_persons_on_property"),
        guests=U("sensor.ura_census_guests_around"),
        nm=U("sensor.ura_notification_manager_nm_alert_state"),
        gen=U("sensor.ura_energy_coordinator_generator_status"),
        anom=U("sensor.ura_hvac_coordinator_hvac_anomaly"),
        offline=U("sensor.ura_coordinator_manager_devices_offline", required=False),
        persons=[X(p) for p in ("person.oji_udezue", "person.ezinne", "person.jaya", "person.ziri")],
        script_lights_off="script.ura_qa_common_areas_off",
        script_blinds_close="script.ura_qa_all_blinds_close",
        modes=[("auto", "Auto"), ("sleep", "Sleep"), ("guest", "Guest"), ("away", "Away")],
    )
    energy = dict(
        bs=U("sensor.ura_energy_coordinator_battery_strategy"), tou=U("sensor.ura_energy_coordinator_tou_period"),
        cost=U("sensor.ura_energy_coordinator_energy_cost_today"), saved=U("sensor.ura_energy_coordinator_energy_savings_total_today"),
        sit=U("sensor.ura_energy_coordinator_energy_situation"), inc=U("sensor.ura_energy_coordinator_inclement_state"),
        evs=U("sensor.ura_energy_coordinator_ev_charging_status"), net=U("sensor.ura_energy_coordinator_net_consumption"),
        pv=X("sensor.envoy_482543015950_current_power_production"), bd=X("sensor.envoy_482543015950_current_battery_discharge"),
        soc=X("sensor.envoy_482543015950_battery"), grid=X("binary_sensor.enpower_482348004678_grid_status"),
        l1=X("sensor.span_panel_current_power"), l2=X("sensor.span_panel_current_power_2"),
        imp=U("sensor.ura_energy_coordinator_energy_import_today"), exp=U("sensor.ura_energy_coordinator_energy_export_today"),
        cyc=U("sensor.ura_energy_coordinator_energy_cost_this_cycle"), solt=X("sensor.solar_production_today"),
        bcg=U("sensor.ura_energy_coordinator_battery_charged_from_grid_today"), bcs=U("sensor.ura_energy_coordinator_battery_charged_from_sun_today"),
        cx_range=X("sensor.garage_a_2025_cx_90_phev_preferred_fuel_distance_remaining"),
        cx_soc=X("sensor.garage_a_2025_cx_90_phev_preferred_charge_level"),
        cx_fuel=X("sensor.garage_a_2025_cx_90_phev_preferred_fuel_remaining_percentage"),
    )
    security = dict(
        arm=U("sensor.ura_security_coordinator_security_armed_state"), opn=U("sensor.ura_security_coordinator_security_open_entries"),
        locks=[(X("lock.doorlock_kwikset_zwave_frontentry"), "Front door"), (X("lock.garage_hallway_doorlock_kwikset916_zwave_garagehallway"), "Garage hallway"),
               (X("lock.master_bedroom_lock"), "Master (passage)")],
        garages=[(X("cover.konnected_f0f5bd523b00_garage_door"), "Garage A"), (X("cover.ratgdov25i_dbfe2a_door"), "Garage B")],
        patio=[(X(f"cover.patio_{i}"), f"Patio {i}") for i in range(1, 6)],
    )
    security["lock_all"] = [security["locks"][0][0], security["locks"][1][0]]  # v9 lock-all: front + garage hallway (views.py:308)

    hvac = []
    warnings = []
    for n in (1, 2, 3):
        z = U(f"sensor.ura_hvac_coordinator_zone_{n}_status")
        p = U(f"sensor.ura_hvac_coordinator_hvac_zone_preset_zone_{n}")
        clim = _state(R, z).get("climate_entity")
        name = _state(R, p).get("zone_name") or f"Zone {n}"
        if not clim or not _state(R, p).get("zone_name"):
            # B4: read from live attributes; right after an HA restart these can be missing and the build degrades quietly
            warnings.append(f"HVAC zone {n}: status/preset attributes missing (climate_entity={clim!r}); thermostat popup or name falls back")
        hvac.append(dict(n=n, status=z, preset=p, climate=X(clim, required=False) if clim else None,
                         name=name, short=name.replace("Entertainment + Master Suite", "Main + Master").replace("Back Hallway", "Back Hall")))

    # Rooms and zones: the v9 resolvers, one record per room.
    allr = R.rooms()
    pairs = [(r, roomsmod.room_ents(R, r)) for r in allr]
    order = list(roomsmod.ZONE_ORDER)
    if panel == "master":  # Master Suite first on the Master panel (§8)
        order.remove("Master Suite")
        order.insert(0, "Master Suite")
    zs = zonesmod.zones(R, pairs, order)
    rooms = []
    for r, e in pairs:
        e = dict(e)
        e["title"] = r["title"]
        e["zone"] = r["zone"] or ""
        e["primary"] = r["type"] in roomsmod.PRIMARY_TYPES
        e["v9_path"] = f"{V9_BASE}/room-{e['slug']}"
        e["popup"] = f"#room-{e['slug']}"
        # lights + night lights can name the same entity twice (v9 keeps both); one control each here
        for k in ("lights", "fans", "covers"):
            e[k] = list(dict.fromkeys(e[k]))
        e["light_names"] = labels(R, e["lights"], e["name"], "Light")
        e["light_kinds"] = [roomsmod.light_kind(R, x) for x in e["lights"]]
        e["extras"] = [dict(x, kind=roomsmod.light_kind(R, x["entity"])) for x in e.get("extras") or []]
        e["fan_names"] = labels(R, e["fans"], e["name"], "Fan")
        e["cover_names"] = labels(R, e["covers"], e["name"], "Blind")
        e["cover_is_door"] = [R.device_class(c) in DOOR_CLASSES for c in e["covers"]]
        # tilt rooms (room cover_type tilt + tilt-capable blinds, same rule as the v9 room page): cells controls too
        e["tilt_blinds"] = [c for c, d in zip(e["covers"], e["cover_is_door"]) if not d] if roomsmod.tilt_blinds(R, e, [c for c, d in zip(e["covers"], e["cover_is_door"]) if not d]) else []
        rooms.append(e)
    zones = []
    for z, E in zs.items():
        # v9 builds a zone page for every zone except Outside (rooms.py pills); Outside's hold goes to v9 Rooms
        v9p = f"{V9_BASE}/rooms" if E["outdoor"] or z == "Outside" else f"{V9_BASE}/rooms-z-{E['slug']}"
        zones.append(dict(E, v9_path=v9p, popup=f"#zone-{E['slug']}",
                          room_slugs=[x["slug"] for x in E["rooms"]]))
    # Rooms without a zone (the garages today) form a group of their own, after the zones.
    loose = [e for e in rooms if not e["zone"]]
    groups = [(z["name"], z) for z in zones] + ([("Garages", None)] if loose else [])
    return dict(warnings=warnings, panel=panel, house=house, energy=energy, security=security, hvac=hvac, rooms=rooms, zones=zones,
                loose=loose, groups=groups, pages=PAGES, native_to_v9=NATIVE_TO_V9)


def entity_ids(obj, out=None):
    """Every HA entity id inside a model fragment (for drift tests)."""
    import re
    out = set() if out is None else out
    if isinstance(obj, dict):
        for v in obj.values():
            entity_ids(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            entity_ids(v, out)
    elif isinstance(obj, str) and re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", obj) and not obj.startswith(("script.", "ura-")):
        out.add(obj)
    return out
