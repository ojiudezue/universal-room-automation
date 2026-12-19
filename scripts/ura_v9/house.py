"""House facts for ura-v9: everything house-specific the generator needs, read from that house's URA settings.

Operator 2026-12-19 (PLANNING_wigton_lightup.md §5): no per-house settings file. `--house` picks a profile that holds
only how to reach the house (URL path, ws/ssh host) plus, for Madrone, the display order the existing dashboard was
designed with. Everything else comes from the URA config entries ({**entry.data, **entry.options}, options win) and
the HA registries:

  Zone Manager entry   zones -> name, zone_rooms (room entry ids), zone_thermostat, zone_player_entity, zone_is_outdoor
  Home entry           tracked_persons, weather_entity, outside_temp_sensor, outside_humidity_sensor (const.py:182, 1722-1724)
  Coordinator Manager  <id>_coordinator_enabled / notification_manager_enabled (const.py COORDINATOR_ENABLED_KEYS,
                       defaults COORDINATOR_ENABLED_DEFAULTS; the same rule as coordinator_gate.coordinator_enabled_setting)
  Entity registry      cars (vehicle integration platform + translation_key), cameras (unifiprotect camera entities)

A page appears only when its source exists (energy off -> no Energy/Draws; no vehicle integration -> no Car page).
"""
from __future__ import annotations

# --- how to reach each house, and Madrone's designed display order (the SET still comes from URA settings)
PROFILES = {
    "madrone": {
        "url_path": "ura-v9", "title": "URA v9", "ssh": "ha", "ws": "mcp", "native": True, "out": "",
        # Display order only: the zones and persons themselves come from the Zone Manager / Home entry. The Zone
        # Manager stores zones alphabetically and tracked_persons in pick order; Madrone's dashboard was designed in
        # this order, so it is kept (byte-identical output). Houses without an order use the settings' own order.
        "zone_order": ["Back Hallway", "Master Suite", "Entertainment", "Upstairs", "Outside"],
        "person_order": ["person.oji_udezue", "person.ezinne", "person.jaya", "person.ziri"],
        # Not in URA settings: the `places` integration sensors per person (Madrone only) and dashboard-only room
        # extras (operator 2026-12-19: Master Bedroom fan LEDs are not URA room config).
        "person_place_prefix": {"person.oji_udezue": "oji", "person.ezinne": "ezinne", "person.jaya": "jaya", "person.ziri": "ziri"},
        "room_extras": {"Master Bedroom": [("light.polyfan_508s_rgb_light", "LEDs")]},
    },
    "wigton": {
        "url_path": "ura-wigton-v9", "title": "URA Wigton", "ssh": "wigton", "ws": "env", "native": False, "out": "wigton",
    },
}
DEFAULT_HOUSE = "madrone"
DEFAULT_URL_PATH = PROFILES[DEFAULT_HOUSE]["url_path"]

# Mirror of const.py COORDINATOR_ENABLED_KEYS / COORDINATOR_ENABLED_DEFAULTS (the generator runs without HA installed;
# test_house_facts.py::test_coordinator_tables_match_const keeps the two in step).
COORDINATOR_ENABLED_KEYS = {
    "presence": "presence_coordinator_enabled",
    "safety": "safety_coordinator_enabled",
    "security": "security_coordinator_enabled",
    "energy": "energy_coordinator_enabled",
    "hvac": "hvac_coordinator_enabled",
    "comfort": "comfort_coordinator_enabled",
    "music_following": "music_following_coordinator_enabled",
    "appliance": "appliance_coordinator_enabled",
    "notification_manager": "notification_manager_enabled",
}
COORDINATOR_ENABLED_DEFAULTS = {
    "presence": True, "safety": True, "security": True, "music_following": True, "energy": False, "appliance": True,
    "hvac": False, "notification_manager": False,
}

# Vehicle integrations: platform -> {role: translation_key}. Roles are picked by the registry's translation_key, never
# by the entity id. Add an integration here when a house links a car through it.
CAR_PLATFORMS = {
    "jlr_incontrol": {"range": "total_range", "fuel_range": "distance_to_empty_fuel", "fuel": "fuel_level",
                      "battery": "ev_battery", "battery_range": "ev_range", "charging": "ev_charging_status",
                      "plugged": "ev_plugged_in", "odometer": "odometer", "locked": "doors_locked", "state": "vehicle_state",
                      "location": "location", "alarm": "alarm", "service": "distance_to_service", "updated": "last_updated"},
}
CAMERA_PLATFORMS = ("unifiprotect",)


class House:
    def __init__(self, R, name: str = DEFAULT_HOUSE):
        if name not in PROFILES:
            raise ValueError(f"unknown house {name!r} (known: {', '.join(PROFILES)})")
        self.name = name
        self.profile = PROFILES[name]
        self.url_path = self.profile["url_path"]
        self.title = self.profile["title"]
        opts = R.entry_opts or {}
        self.home_cfg = _by_type(opts, "integration")
        self.zm_cfg = next((o for o in opts.values() if isinstance(o.get("zones"), dict)), {})
        self.cm_cfg = _by_type(opts, "coordinator_manager")
        self._R = R

        # zones (Zone Manager), display order: profile order first (Madrone), then the Zone Manager's own order
        zcfg = self.zm_cfg.get("zones") or {}
        prof = self.profile.get("zone_order") or []
        order = [z for z in prof] + [z for z in zcfg if z not in prof]
        self.zone_order = order + [None, ""]
        self.zones_cfg = zcfg
        self.outdoor_zones = {z for z, c in zcfg.items() if (c or {}).get("zone_is_outdoor")}
        self.room_zone = {}  # room entry id -> zone name (Zone Manager zone_rooms)
        for z, c in zcfg.items():
            for rid in (c or {}).get("zone_rooms") or []:
                self.room_zone.setdefault(rid, z)

        # thermostats: one per distinct zone_thermostat, in zone order, with the zones it serves
        self.thermostats = []
        for z in order:
            t = (zcfg.get(z) or {}).get("zone_thermostat")
            if not t:
                continue
            hit = next((x for x in self.thermostats if x["entity"] == t), None)
            if hit:
                hit["zones"].append(z)
            else:
                self.thermostats.append({"entity": t, "zones": [z]})

        # people (Home entry tracked_persons), display order: profile order first
        tracked = list(self.home_cfg.get("tracked_persons") or [])
        porder = self.profile.get("person_order") or []
        self.persons = [p for p in porder if p in tracked] + [p for p in tracked if p not in porder]

        # weather / outside (Home entry)
        self.weather = self.home_cfg.get("weather_entity")
        self.outside_temp = self.home_cfg.get("outside_temp_sensor")
        self.outside_humidity = self.home_cfg.get("outside_humidity_sensor")

        self.coordinators = {cid: bool(self.cm_cfg.get(k, COORDINATOR_ENABLED_DEFAULTS.get(cid, False)))
                             for cid, k in COORDINATOR_ENABLED_KEYS.items()}
        self.cars = _cars(R)
        self.cameras = _cameras(R)

    # ------------------------------------------------------------------ helpers
    def enabled(self, cid: str) -> bool:
        return self.coordinators.get(cid, False)

    def person_key(self, person_eid: str) -> str:
        return person_eid.split(".", 1)[1]

    def place_prefix(self, person_eid: str):
        return (self.profile.get("person_place_prefix") or {}).get(person_eid)

    def room_extras(self):
        return self.profile.get("room_extras") or {}

    @property
    def climate_style(self) -> str:
        """'hvac' = the HVAC coordinator page (zone presets, behaviours); 'thermostats' = one tile per Zone Manager
        thermostat. The HVAC page needs the coordinator on AND its zone status sensors in the registry."""
        if self.enabled("hvac") and self._R.ura_entity("sensor.ura_hvac_coordinator_zone_1_status", required=False, record=False):
            return "hvac"
        return "thermostats" if self.thermostats else ""

    def pages(self):
        """Which v9 pages this house gets, in nav order."""
        sec = self.enabled("security")
        p = ["home"]
        if sec:
            p.append("actions")  # garages, locks, patio covers: the security page's quick controls
        p.append("rooms")
        if self.climate_style:
            p.append("climate")
        if self.enabled("energy"):
            p.append("energy")
        if sec:
            p.append("security")
        if self.cars:
            p.append("car")
        if self.cameras and not sec:  # with security on, cameras live on the Security page
            p.append("cameras")
        if self.persons:
            p.append("people")
        p.append("health")
        return p

    @property
    def full_home(self) -> bool:
        """The designed Madrone Home (energy, security, HVAC tiles) needs all three sources; otherwise the compact Home."""
        return self.enabled("energy") and self.enabled("security") and self.climate_style == "hvac"


def _by_type(opts, t):
    return next((o for o in opts.values() if o.get("entry_type") == t), {})


def _live(R, eid):
    s = R.state(eid)
    return bool(s) and s.get("state") not in (None, "unavailable")


def _dev_name(R, device_id, fallback):
    d = R.device(device_id) or {}
    return (d.get("name_by_user") or d.get("name") or fallback or "").strip()


def _cars(R):
    """One record per vehicle device of a known vehicle integration (registry platform), roles by translation_key."""
    out = {}
    for e in R.ent.values():
        roles = CAR_PLATFORMS.get(e.get("platform"))
        if not roles or e.get("disabled_by") or not e.get("device_id"):
            continue
        car = out.setdefault(e["device_id"], {"device_id": e["device_id"], "platform": e["platform"], "roles": {}, "entities": []})
        if not _live(R, e["entity_id"]):
            continue
        car["entities"].append(e["entity_id"])
        for role, tk in roles.items():
            if e.get("translation_key") == tk:
                car["roles"].setdefault(role, e["entity_id"])
    cars = []
    for c in out.values():
        if not c["entities"]:
            continue
        c["name"] = _dev_name(R, c["device_id"], "Car")
        cars.append(c)
    return cars


def _cameras(R):
    """Enabled camera entities of the camera NVR integrations, one per device (registry, never the id)."""
    seen, out = set(), []
    for e in R.ent.values():
        if e.get("platform") not in CAMERA_PLATFORMS or not e["entity_id"].startswith("camera.") or e.get("disabled_by"):
            continue
        if not R.state(e["entity_id"]):
            continue
        dev = e.get("device_id") or e["entity_id"]
        if dev in seen:
            continue
        seen.add(dev)
        fn = ((R.state(e["entity_id"]) or {}).get("attributes", {}) or {}).get("friendly_name")
        out.append((e["entity_id"], " ".join(_dev_name(R, e.get("device_id"), fn).split())))
    return out
