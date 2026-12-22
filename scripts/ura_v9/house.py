"""House facts for ura-v9: everything house-specific the generator needs, read from that house's URA settings.

Operator 2026-12-19 (PLANNING_wigton_lightup.md §5): no per-house settings file. `--house` picks a profile that holds
only how to reach the house (URL path, ws/ssh host) plus, for Madrone, the display order the existing dashboard was
designed with. Everything else comes from the URA config entries ({**entry.data, **entry.options}, options win) and
the HA registries:

  Zone Manager entry   zones -> name, zone_rooms (room entry ids), zone_thermostat, zone_player_entity, zone_is_outdoor
  Home entry           tracked_persons, weather_entity, outside_temp_sensor, outside_humidity_sensor (const.py:182, 1722-1724)
  Coordinator Manager  <id>_coordinator_enabled / notification_manager_enabled (const.py COORDINATOR_ENABLED_KEYS,
                       defaults COORDINATOR_ENABLED_DEFAULTS; the same rule as coordinator_gate.coordinator_enabled_setting)
  Entity registry      cars (vehicle integration platform + translation_key), cameras (unifiprotect camera entities),
                       places (platform `places` + translation_key; person from the Places entry's devicetracker_id)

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
        # Places entries here follow iCloud3 trackers that no person lists, so the registry cannot tie them to a person:
        # this says whose tracker each one is (see _places). Dashboard-only room extras (operator 2026-12-19: Master
        # Bedroom fan LEDs are not URA room config).
        "places_tracker_person": {"device_tracker.phalanx_iphone": "person.oji_udezue", "device_tracker.zinny_iphone": "person.ezinne",
                                  "device_tracker.jaya_iphone": "person.jaya", "device_tracker.ziri_iphone": "person.ziri"},
        "room_extras": {"Master Bedroom": [("light.polyfan_508s_rgb_light", "LEDs")]},
    },
    "wigton": {
        "url_path": "ura-wigton-v9", "title": "URA Wigton", "ssh": "wigton", "ws": "env", "native": False, "out": "wigton",
        # The one account that sees where people are (People page places, person more-info): this person's HA login.
        # Houses without it use the owner account.
        "places_account": "person.omonele",
        # Car charger roles the registry cannot tell apart (the Eviqo MQTT bridge gives status and session duration no
        # device class or translation key). Each must be an entity of the device that owns the configured charger switch
        # (CM energy_evse_a_switch_entity) or it is dropped. car_photos: [phone, wide] images of the car it charges.
        "charger": {"status": "sensor.evipower_dfk9_status", "session_duration": "sensor.evipower_dfk9_session_duration",
                    "car_photos": ["/local/ura/range_rover_1.jpg", "/local/ura/range_rover_2.jpg", "/local/ura/range_rover_3.jpg"]},
        # Quick actions (no Security coordinator here, so the page is built from this house's own controls).
        # scripts: the house's whole-house scripts by role; each must exist in the registry or it is dropped.
        # switch_platforms / light_platforms: integrations whose switch / light entities are the room light (and fan)
        # circuits. Blinds are every cover in the registry that is not a door (resolve.DOOR_CLASSES).
        "quick_actions": {
            "scripts": {"all_lights_off": "script.wigton_qa_all_lights_off", "common_lights_off": "script.wigton_qa_common_lights_off",
                        "media_off": "script.wigton_qa_media_off", "blinds_open": "script.wigton_qa_blinds_open",
                        "blinds_close": "script.wigton_qa_blinds_close", "cool_72": "script.wigton_qa_thermostats_cool_72",
                        "eco_78": "script.wigton_qa_thermostats_eco_78", "thermostats_off": "script.wigton_qa_thermostats_off"},
            "media": ["media_player.home_theater"],
            "light_platforms": ["shelly"],
            "switch_platforms": ["shelly"],
        },
    },
}
DEFAULT_HOUSE = "madrone"
DEFAULT_URL_PATH = PROFILES[DEFAULT_HOUSE]["url_path"]

# Mirror of energy_const.py BATTERY_PRESENCE_KEYS (the generator runs without HA installed).
BATTERY_PRESENCE_KEYS = (
    "energy_envoy_entity", "energy_battery_soc_entity", "energy_stream_battery_soc_entity",
    "energy_cloud_battery_soc_fallback_entity", "energy_reserve_soc_entity", "energy_storage_mode_entity",
    "energy_charge_from_grid_entity", "energy_grid_enabled_entity", "energy_battery_power_entity",
    "energy_battery_capacity_entity", "energy_cloud_reserve_oracle_entity",
    "energy_cloud_charge_from_grid_oracle_entity", "energy_cloud_storage_mode_oracle_entity",
)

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
        self.places = _places(R, self.profile.get("places_tracker_person") or {})

    # ------------------------------------------------------------------ helpers
    def enabled(self, cid: str) -> bool:
        return self.coordinators.get(cid, False)

    def person_key(self, person_eid: str) -> str:
        return person_eid.split(".", 1)[1]

    def place(self, person_eid: str, role: str):
        """The person's Places sensor for a translation_key role (place_name, city, distance_from_home), or None."""
        return (self.places.get(person_eid) or {}).get(role)

    def places_user(self):
        """HA user id of the one account that sees where people are: the profile's places_account person's login
        (person state attribute user_id), else the owner."""
        p = self.profile.get("places_account")
        if p:
            uid = ((self._R.state(p) or {}).get("attributes") or {}).get("user_id")
            if not uid:
                raise ValueError(f"places_account {p}: no HA user linked to that person")
            u = next((u for u in self._R.users if u.get("id") == uid), None)
            if u is None or u.get("system_generated") or u.get("is_active") is False:
                raise ValueError(f"places_account {p}: linked user {uid} is missing, inactive or system-generated")
            return uid
        return self._R.owner_id()

    def room_extras(self):
        return self.profile.get("room_extras") or {}

    @property
    def climate_style(self) -> str:
        """'hvac' = the HVAC coordinator page (zone presets, behaviours); 'thermostats' = one tile per Zone Manager
        thermostat. The HVAC page needs the coordinator on AND its zone status sensors in the registry."""
        if self.enabled("hvac") and self._R.hvac_zones():
            return "hvac"
        return "thermostats" if self.thermostats else ""

    @property
    def actions_style(self) -> str:
        """'security' = the Security coordinator's quick controls (garages, locks, patio covers: Madrone's page);
        'house' = this house's own whole-house scripts, blinds, lights and thermostats (quick_actions()); '' = none."""
        if self.enabled("security"):
            return "security"
        qa = self.quick_actions()
        return "house" if (qa["scripts"] or qa["blinds"] or qa["lights"] or qa["media"]) else ""

    def quick_actions(self):
        """Controls for the house-driven Quick actions page, all from the registry (a missing entity is dropped):
          scripts  {role: script entity} from the profile
          media    media players from the profile
          blinds   [(area_id, [covers])]: every non-door cover, grouped by registry area (entity area, else device area)
          lights   [(area_id, [entities])]: light/switch entities of the profile's integrations that have an area
          unplaced  those light/switch entities with no area (cannot be put in a room; counted on the page)
        Areas are in registry name order."""
        R = self._R
        cfg = self.profile.get("quick_actions") or {}
        exists = lambda e: e in R.ent or e in R.states
        scripts = {k: v for k, v in (cfg.get("scripts") or {}).items() if exists(v)}
        media = [m for m in cfg.get("media") or [] if exists(m)]
        import resolve as _rs

        def by_area(eids):
            g, loose = {}, []
            for e in eids:
                a = R.area_of(e)
                if a:
                    g.setdefault(a, []).append(e)
                else:
                    loose.append(e)
            return sorted(g.items(), key=lambda kv: (R.area_name(kv[0]).lower(), kv[0])), loose

        covers = [c for c in R.controls("cover") if R.device_class(c) not in _rs.DOOR_CLASSES]
        blinds, _ = by_area(covers)
        lp, sp = cfg.get("light_platforms"), cfg.get("switch_platforms")
        circuits = (R.controls("light", lp) if lp else []) + (R.controls("switch", sp) if sp else [])
        lights, unplaced = by_area(circuits)
        return {"scripts": scripts, "media": media, "blinds": blinds, "lights": lights, "unplaced": unplaced}

    def area_zone(self, area_id):
        """Zone Manager zone of the URA room whose area_id is this area, else None."""
        for e in self._R.entries:
            if e.get("domain") == "universal_room_automation" and (self._R.room_cfg(e["entry_id"]) or {}).get("area_id") == area_id:
                z = self.room_zone.get(e["entry_id"])
                if z:
                    return z
        return None

    def pages(self):
        """Which v9 pages this house gets, in nav order."""
        sec = self.enabled("security")
        p = ["home"]
        if self.actions_style:
            p.append("actions")  # Madrone: the security page's quick controls; others: the house's own (quick_actions)
        p.append("rooms")
        if self.climate_style:
            p.append("climate")
        if self.enabled("energy") and (self.has_battery or self.charger):  # battery/solar view, or the charger-house view
            p.append("energy")
        if sec:
            p.append("security")
        if self.cars and not self.charger_energy:  # charger houses show the car on their Energy page
            p.append("car")
        if self.cameras and not sec:  # with security on, cameras live on the Security page
            p.append("cameras")
        if self.persons:
            p.append("people")
        p.append("health")
        return p

    @property
    def charger_energy(self) -> bool:
        """The Energy page is the charger-house view (energy on, no home battery, a charger): it also carries the car."""
        return self.charger is not None   # charger already requires energy on and no home battery

    @property
    def has_battery(self) -> bool:
        """A home battery is configured (energy_const.battery_configured_from). Wigton runs Energy for its car charger
        alone (charger-only profile, v5.109.1): it has no battery, so it gets no Energy page or energy Home tiles."""
        return any(bool(self.cm_cfg.get(k)) for k in BATTERY_PRESENCE_KEYS)

    @property
    def charger(self):
        """Charger-house Energy page source: energy on, no home battery, and a charger switch configured (CM
        energy_evse_a_switch_entity) that is in the registry. Roles come from the CM options, then from the registry
        device that owns the switch (device class), then the profile's "charger" ids checked against that device.
        None when there is no such charger."""
        if "_charger" in self.__dict__:
            return self._charger
        self._charger = None
        R, cm = self._R, self.cm_cfg
        sw = cm.get("energy_evse_a_switch_entity")
        if not (self.enabled("energy") and not self.has_battery and sw and sw in R.ent):
            return None
        dev, plat = R.ent[sw].get("device_id"), R.ent[sw].get("platform")
        sib = sorted(e["entity_id"] for e in R.ent.values() if dev and e.get("device_id") == dev and not e.get("disabled_by")
                     and e.get("platform") == plat)
        by_dc = lambda dom, dc: next((x for x in sib if x.split(".", 1)[0] == dom and R.device_class(x) == dc), None)
        prof = self.profile.get("charger") or {}
        own = lambda x: x if x and (R.ent.get(x) or {}).get("device_id") == dev and dev else None
        opt = lambda k: cm.get(k) if cm.get(k) and (cm.get(k) in R.ent or cm.get(k) in R.states) else None
        self._charger = {"switch": sw, "power": opt("energy_evse_a_entity"), "limit": opt("energy_evse_a_current_limit_entity"),
                         "today": opt("energy_evse_a_energy_today_entity"), "month": opt("energy_evse_a_energy_month_entity"),
                         "online": by_dc("binary_sensor", "connectivity"), "voltage": by_dc("sensor", "voltage"),
                         "session": by_dc("sensor", "energy"), "status": own(prof.get("status")),
                         "duration": own(prof.get("session_duration")), "photos": list(prof.get("car_photos") or [])}
        return self._charger

    @property
    def full_home(self) -> bool:
        """The designed Madrone Home (energy, security, HVAC tiles) needs all three sources; otherwise the compact Home."""
        return self.enabled("energy") and self.has_battery and self.enabled("security") and self.climate_style == "hvac"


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


def _places(R, tracker_person):
    """person entity id -> {translation_key: entity id} for the `places` integration. Each Places config entry follows
    one tracker (entry data devicetracker_id, carried on the entries list by generate.load_inputs). The person is that
    tracker when it is a person entity, else the person whose device_trackers attribute lists it, else the profile's
    places_tracker_person. Entities tie to their entry by config_entry_id; never by entity id."""
    follows = {e["entry_id"]: e.get("devicetracker_id") for e in R.entries if e.get("domain") == "places"}
    followed = set(follows.values())   # only trackers a Places entry follows matter here
    owner_of = {}
    for eid, s in R.states.items():
        if eid.split(".", 1)[0] == "person":
            for t in (s.get("attributes") or {}).get("device_trackers") or []:
                if t in owner_of and owner_of[t] != eid and t in followed:
                    raise ValueError(f"tracker {t} is listed on two persons ({owner_of[t]}, {eid}); places cannot be assigned")
                owner_of.setdefault(t, eid)
    out, entry_of = {}, {}
    for e in sorted(R.ent.values(), key=lambda e: e["entity_id"]):
        if e.get("platform") != "places" or e.get("disabled_by") or not e.get("translation_key"):
            continue
        t = follows.get(e.get("config_entry_id"))
        if not t:
            continue
        person = t if t.split(".", 1)[0] == "person" else owner_of.get(t) or tracker_person.get(t)
        if person:
            entry_of.setdefault(person, e.get("config_entry_id"))
            if entry_of[person] != e.get("config_entry_id"):
                raise ValueError(f"{person} has more than one Places entry; keep one")
            out.setdefault(person, {}).setdefault(e["translation_key"], e["entity_id"])
    return out
