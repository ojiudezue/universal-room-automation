"""Entity resolution for ura-v9 (plan I1/I4).

URA room entities: config entry (entry_type room) + unique_id suffix, never the entity-id string.
URA house entities: platform universal_room_automation + exact unique_id.
Non-URA entities: an explicit entity id that must exist in the live registry or states (asserted), recorded
in entity_map.json with how it was resolved.
"""
from __future__ import annotations

import re


DOOR_CLASSES = {"garage", "door", "gate"}  # covers that open a way into the house: never a one-tap or slider control


class Resolver:
    def __init__(self, entities, entries, states, users, entry_opts=None, devices=None, areas=None, house=None):
        self.entry_opts = entry_opts or {}
        self.areas = {a["area_id"]: a.get("name") or a["area_id"] for a in (areas or [])}
        self.ent = {e["entity_id"]: e for e in entities}
        self.by_uid = {(e["platform"], e["unique_id"]): e["entity_id"] for e in entities}
        self.entries = entries
        self.states = {s["entity_id"]: s for s in states}
        self.users = users
        self.devices = {d["id"]: d for d in (devices or [])}
        self._used: dict[str, str] = {}
        self._missing: list[str] = []
        self._house_name = house
        self._house = None

    # --- house facts (house.py): built on first use, so tests that build a bare Resolver get the default house
    @property
    def house(self):
        if self._house is None:
            import house as _h
            self._house = _h.House(self, self._house_name or _h.DEFAULT_HOUSE)
        return self._house

    def device(self, device_id):
        return self.devices.get(device_id) if device_id else None

    # --- areas (registry): the entity's own area, else its device's area
    def area_of(self, entity_id):
        e = self.ent.get(entity_id) or {}
        return e.get("area_id") or (self.device(e.get("device_id")) or {}).get("area_id")

    def area_name(self, area_id):
        return self.areas.get(area_id) or area_id

    def controls(self, domain, platforms=None):
        """User-facing entities of a domain from the registry (optionally only these integrations): not disabled,
        not hidden, no entity_category (config/diagnostic switches are not controls). Sorted by entity id."""
        out = []
        for eid, e in self.ent.items():
            if eid.split(".", 1)[0] != domain or (platforms is not None and e.get("platform") not in platforms):
                continue
            if e.get("disabled_by") or e.get("hidden_by") or e.get("entity_category"):
                continue
            out.append(eid)
        return sorted(out)

    # --- users
    def owner_id(self) -> str:
        return next(u["id"] for u in self.users if u.get("is_owner"))

    def _people(self):
        return [u for u in self.users if not u.get("system_generated")]

    def admin_ids(self) -> list:
        """Accounts that see the admin tabs (Health, Setup): the owner plus every HA admin, owner first.

        A second admin (Oji at Wigton, where Omonele is the owner) lost both tabs while they were owner-only (12-27).
        Group data comes from config/auth/list; a snapshot without it falls back to the owner alone."""
        owner = self.owner_id()
        return [owner] + sorted(u["id"] for u in self._people()
                                if u["id"] != owner and "system-admin" in (u.get("group_ids") or []))

    def member_ids(self) -> list:
        """Every other person account: they get a bottom bar without the admin tabs, so it has no empty slots."""
        admins = set(self.admin_ids())
        return sorted(u["id"] for u in self._people() if u["id"] not in admins)

    def owner_first_name(self, default="the owner") -> str:
        u = next((u for u in self.users if u.get("is_owner")), {})
        return (u.get("name") or "").split(" ")[0] or default

    def user_first_name(self, user_id, default="the owner") -> str:
        u = next((u for u in self.users if u["id"] == user_id), {})
        if u.get("is_owner"):
            return self.owner_first_name(default)
        return (u.get("name") or "").split(" ")[0] or default

    # --- rooms
    def room_cfg(self, entry_id):
        return self.entry_opts.get(entry_id, {})

    def rooms(self):
        """URA room config entries (data from config entries; order = title). Zone = the Zone Manager's zone_rooms
        membership (house.py), else the room's own zone field."""
        out = []
        zm = {}
        for o in self.entry_opts.values():
            if isinstance(o.get("zones"), dict):
                for z, c in o["zones"].items():
                    for rid in (c or {}).get("zone_rooms") or []:
                        zm.setdefault(rid, z)
                break
        for e in self.entries:
            if e["domain"] != "universal_room_automation":
                continue
            eid = e["entry_id"]
            if (("universal_room_automation", f"{eid}_occupied") in self.by_uid):
                cfg = self.entry_opts.get(eid, {})
                out.append({"entry_id": eid, "title": e["title"], "type": cfg.get("room_type"), "zone": zm.get(eid, cfg.get("zone")), "cfg": cfg})
        return sorted(out, key=lambda r: r["title"])

    def room(self, entry_id: str, suffix: str, required=False):
        key = ("universal_room_automation", f"{entry_id}_{suffix}")
        eid = self.by_uid.get(key)
        if eid:
            self._used[eid] = f"room {entry_id} suffix {suffix}"
        elif required:
            self._missing.append(f"room:{entry_id}:{suffix}")
        return eid

    def ura(self, unique_id: str, required=True):
        eid = self.by_uid.get(("universal_room_automation", unique_id))
        if eid:
            self._used[eid] = f"ura unique_id {unique_id}"
        elif required:
            self._missing.append(f"ura:{unique_id}")
        return eid

    def ura_person(self, person_key: str, suffix: str, required=True):
        """A URA per-person entity by its registry unique_id (universal_room_automation_person_<name>_<suffix>).

        URA builds the <name> part from the tracked person's name with mixed casing/slugging per sensor class, so
        both sides are normalised (lowercase, non-alphanumerics to "_") before comparing. Never by entity id.
        """
        def norm(s):
            return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")
        pfx, want = "universal_room_automation_person_", norm(person_key)
        for (plat, uid), eid in self.by_uid.items():
            if plat == "universal_room_automation" and isinstance(uid, str) and uid.startswith(pfx) and uid.endswith("_" + suffix):
                if norm(uid[len(pfx):-len(suffix) - 1]) == want:
                    self._used[eid] = f"ura person {person_key} {suffix}"
                    return eid
        if required:
            self._missing.append(f"ura_person:{person_key}:{suffix}")
        return None

    # --- HVAC coordinator (registry unique_ids; entity ids differ per house, e.g. Wigton's numbered "..._50_zone_0_status")
    HVAC_DEVICE_UID = "universal_room_automation_hvac_coordinator_mode"
    _HVAC_ZONE_RE = re.compile(r"^universal_room_automation_hvac_coordinator_(zone_[a-z0-9_]+?)_status$")

    def _hvac_device(self):
        eid = self.by_uid.get(("universal_room_automation", self.HVAC_DEVICE_UID))
        return (self.ent.get(eid) or {}).get("device_id") if eid else None

    def hvac_uid(self, unique_id: str):
        """Entity id of a URA HVAC coordinator entity by its exact unique_id (not recorded; callers pass the id through
        ura_entity). An enabled entity on the HVAC coordinator's device when that device is known, else None."""
        eid = self.by_uid.get(("universal_room_automation", unique_id))
        e = self.ent.get(eid) if eid else None
        if not e or e.get("disabled_by"):
            return None
        dev = self._hvac_device()
        if dev and e.get("device_id") and e["device_id"] != dev:
            return None
        return eid

    def hvac_zones(self):
        """HVAC zones from the registry: [(zone_id, status entity, preset entity or None)], ordered by the zone number.
        HVAC zone ids are the coordinator's own (Madrone zone_1..3, Wigton zone_0..2), never the house zones."""
        found = []
        for (plat, uid), _eid in self.by_uid.items():
            m = self._HVAC_ZONE_RE.match(uid) if plat == "universal_room_automation" and isinstance(uid, str) else None
            st = self.hvac_uid(uid) if m else None
            if st:
                zid = m.group(1)
                found.append((zid, st, self.hvac_uid(f"universal_room_automation_hvac_zone_preset_{zid}")))

        def key(z):
            n = re.search(r"(\d+)$", z[0])
            return (0, int(n.group(1)), z[0]) if n else (1, 0, z[0])
        return sorted(found, key=key)

    def ura_entity(self, entity_id: str, required=True, record=True):
        """A URA house-level entity named explicitly; must be a URA-platform entity in the registry."""
        e = self.ent.get(entity_id)
        if e and e["platform"] == "universal_room_automation":
            if record:
                self._used[entity_id] = f"ura entity (registry platform check)"
            return entity_id
        if required:
            self._missing.append(entity_id)
        return None

    def ext(self, entity_id: str, required=True):
        """A non-URA entity, explicit id, must exist."""
        if entity_id in self.ent or entity_id in self.states:
            self._used[entity_id] = "explicit, exists in registry/states"
            return entity_id
        if required:
            self._missing.append(entity_id)
        return None

    def state(self, entity_id):
        return self.states.get(entity_id)

    def device_class(self, entity_id):
        """Registry device class (user override, then integration's), else the state's; never from the id string."""
        e = self.ent.get(entity_id) or {}
        dc = e.get("device_class") or e.get("original_device_class")
        return dc or ((self.states.get(entity_id) or {}).get("attributes", {}) or {}).get("device_class")

    def missing(self):
        return self._missing

    def used_map(self):
        return dict(self._used)
