"""Entity resolution for ura-v9 (plan I1/I4).

URA room entities: config entry (entry_type room) + unique_id suffix, never the entity-id string.
URA house entities: platform universal_room_automation + exact unique_id.
Non-URA entities: an explicit entity id that must exist in the live registry or states (asserted), recorded
in entity_map.json with how it was resolved.
"""
from __future__ import annotations


DOOR_CLASSES = {"garage", "door", "gate"}  # covers that open a way into the house: never a one-tap or slider control


class Resolver:
    def __init__(self, entities, entries, states, users, entry_opts=None):
        self.entry_opts = entry_opts or {}
        self.ent = {e["entity_id"]: e for e in entities}
        self.by_uid = {(e["platform"], e["unique_id"]): e["entity_id"] for e in entities}
        self.entries = entries
        self.states = {s["entity_id"]: s for s in states}
        self.users = users
        self._used: dict[str, str] = {}
        self._missing: list[str] = []

    # --- users
    def owner_id(self) -> str:
        return next(u["id"] for u in self.users if u.get("is_owner"))

    # --- rooms
    def room_cfg(self, entry_id):
        return self.entry_opts.get(entry_id, {})

    def rooms(self):
        """URA room config entries (data from config entries; order = title)."""
        out = []
        for e in self.entries:
            if e["domain"] != "universal_room_automation":
                continue
            eid = e["entry_id"]
            if (("universal_room_automation", f"{eid}_occupied") in self.by_uid):
                cfg = self.entry_opts.get(eid, {})
                out.append({"entry_id": eid, "title": e["title"], "type": cfg.get("room_type"), "zone": cfg.get("zone"), "cfg": cfg})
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

    def ura_entity(self, entity_id: str, required=True):
        """A URA house-level entity named explicitly; must be a URA-platform entity in the registry."""
        e = self.ent.get(entity_id)
        if e and e["platform"] == "universal_room_automation":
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
