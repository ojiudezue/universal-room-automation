"""D0: read-only night-anchor + restart-gap probe (PLANNING_census_vision_
comparison_and_ledger_availability.md §5 D0; gate for D2b and D2a defaults).

Run ON the HA host (stdlib only, read-only SQLite URIs; nothing is written
unless PROBE_FIXTURE_OUT names a file):

    ssh ha "python3 -" < scripts/probes/ledger_night_anchor_probe.py

Optional env: PROBE_DAYS (default 7), PROBE_SUSTAIN_S (default 1800),
PROBE_FIXTURE_OUT (path: also dump the GB1 fixture extract as JSON there,
for quality/tests/fixtures/night_anchor_gb1_2026_11_22_29.json).

Three tables:
 (i)   per night: does the §2 night anchor (L = R + G) fire; G per bedroom,
       anchor value, camera guest count at the fire, blocker when it does not.
 (ii)  dead / stream-dead (unavailable / unknown) bedroom inputs during the
       windows (they block by rule).
 (iii) per restart: gap = first post-boot census snapshot - last snapshot
       before it, and door-guard state changes inside the gap.

Attribution is by REGISTRY / CONFIG, never by entity-name text:
 * rooms, room_type, room sensor lists, door sensors: core.config_entries
   (URA room entries);
 * room occupancy entity: entity registry unique_id ``{entry_id}_occupied``;
 * residents' own rooms: CM option ``person_profiles`` (rooms_bedroom /
   rooms_bathroom, room entry_ids);
 * per-resident room: entity registry unique_id
   ``universal_room_automation_person_<id>_location`` (state = room name);
   the person entity is ``person.<id lower, spaces -> _>`` (the one
   person-id rule, ``person_ids.tracked_person_entity_id``);
 * door guard: security entry sensors + garage entities (CM options) and
   every ``door_type = egress`` room's door sensors.
Approximations (stated in the audit): bodies = census_snapshots frigate +
unifi counts (~80 s cadence); the latch is "occupied at the sample or any
on-edge since the night-set episode start"; BLE-only / override exclusion
(R4) is NOT modelled (the recorder has no per-tick occupancy source).
"""
from __future__ import annotations

import bisect
import collections
import datetime as dt
import json
import os
import sqlite3

CFG = "/config"
DAYS = int(os.environ.get("PROBE_DAYS", "7"))
SUSTAIN_S = float(os.environ.get("PROBE_SUSTAIN_S", "1800"))
GAP_RESET_S = 300.0  # a census gap longer than this breaks a sustain run
NIGHT_STATES = {"sleep"}
DOMAIN = "universal_room_automation"


def _load(name):
    with open(os.path.join(CFG, ".storage", name)) as fh:
        return json.load(fh)["data"]


entries = [e for e in _load("core.config_entries")["entries"] if e.get("domain") == DOMAIN]
ereg = _load("core.entity_registry")["entities"]
by_uid = {(e.get("platform"), e.get("unique_id")): e["entity_id"] for e in ereg}


def _opts(e):
    d = dict(e.get("data") or {})
    d.update(e.get("options") or {})
    return d


rooms = {}
cm_opts = {}
for e in entries:
    o = _opts(e)
    et = o.get("entry_type")
    if et == "room":
        sensors = []
        for k in ("motion_sensors", "presence_sensors", "occupancy_sensors"):
            v = o.get(k) or []
            sensors.extend([v] if isinstance(v, str) else list(v))
        doors = o.get("door_sensor") or []
        rooms[e["entry_id"]] = {
            "name": o.get("room_name") or e.get("title"),
            "type": o.get("room_type"),
            "sensors": sensors,
            "doors": [doors] if isinstance(doors, str) else list(doors),
            "door_type": o.get("door_type"),
            "occupied": by_uid.get((DOMAIN, f"{e['entry_id']}_occupied")),
        }
    elif et == "coordinator_manager":
        cm_opts.update(o)
    elif et in (None, "integration"):
        cm_opts.setdefault("_integration", o)

profiles = cm_opts.get("person_profiles") or {}
own = collections.defaultdict(set)  # room entry_id -> person entity ids
for pid, prof in profiles.items():
    for key in ("rooms_bedroom", "rooms_bathroom"):
        v = (prof or {}).get(key) or []
        for rid in ([v] if isinstance(v, str) else v):
            own[rid].add(pid)

loc_entities = {}
for e in ereg:
    uid = str(e.get("unique_id") or "")
    if e.get("platform") == DOMAIN and uid.startswith(f"{DOMAIN}_person_") and uid.endswith("_location"):
        raw = uid[len(f"{DOMAIN}_person_"):-len("_location")]
        loc_entities["person." + raw.lower().replace(" ", "_")] = e["entity_id"]

guard = set()
for k in ("security_entry_sensors", "security_garage_entities"):
    v = cm_opts.get(k) or cm_opts.get("_integration", {}).get(k) or []
    guard.update([v] if isinstance(v, str) else v)
for r in rooms.values():
    if r["door_type"] == "egress":
        guard.update(r["doors"])

rc = sqlite3.connect(f"file:{CFG}/home-assistant_v2.db?mode=ro", uri=True)
uc = sqlite3.connect(f"file:{CFG}/universal_room_automation/data/universal_room_automation.db?mode=ro", uri=True)
meta = {eid: m for eid, m in rc.execute("select entity_id, metadata_id from states_meta")}
T_END = dt.datetime.now().timestamp()
T0 = max(T_END - DAYS * 86400, rc.execute("select min(last_updated_ts) from states").fetchone()[0] or 0)


class S:
    def __init__(self, eid):
        m = meta.get(eid)
        self.d = [] if m is None else rc.execute(
            "select last_updated_ts, state from states where metadata_id=? and state is not null "
            "and last_updated_ts >= ? order by last_updated_ts", (m, T0 - 86400)).fetchall()
        self.t = [a for a, _ in self.d]

    def at(self, t):
        i = bisect.bisect_right(self.t, t) - 1
        return self.d[i][1] if i >= 0 else None

    def changes(self, a, b):
        i, j = bisect.bisect_right(self.t, a), bisect.bisect_right(self.t, b)
        return self.d[i:j]


house = S("sensor.ura_presence_coordinator_presence_house_state")
persons = sorted(profiles) or sorted(loc_entities)
pstate = {p: S(p) for p in persons}
ploc = {p: S(loc_entities[p]) for p in persons if p in loc_entities}
bedrooms = {rid: r for rid, r in rooms.items() if r["type"] == "bedroom"}
candidates = {rid: r for rid, r in bedrooms.items() if not own.get(rid)}
occ = {rid: S(r["occupied"]) for rid, r in bedrooms.items() if r["occupied"]}
bed_inputs = {rid: {e: S(e) for e in r["sensors"]} for rid, r in bedrooms.items()}

snaps = []
for ts, bodies, unid, ident in uc.execute(
        "select timestamp, coalesce(frigate_count,0)+coalesce(unifi_count,0), unidentified_count, "
        "identified_count from census_snapshots where zone='house' order by timestamp"):
    t = dt.datetime.fromisoformat(ts).timestamp()
    if T0 <= t <= T_END:
        snaps.append((t, bodies, unid, ident))


def episode_start(t):
    """Start of the night-set episode containing t (no exit grace modelled)."""
    start, prev = None, None
    for a, x in house.d:
        if a > t:
            break
        if x in NIGHT_STATES and prev not in NIGHT_STATES:
            start = a
        if x not in NIGHT_STATES:
            start = None
        prev = x
    return start


def night_of(t):
    return (dt.datetime.fromtimestamp(t) - dt.timedelta(hours=12)).strftime("%m-%d")


def blocker(t, bodies):
    if house.at(t) not in NIGHT_STATES:
        return "not_night"
    if any(pstate[p].at(t) != "home" for p in persons):
        return "resident_away"
    if any(not own_rooms_of(p) for p in persons):
        return "no_own_room_profile"
    if bodies:
        return "bodies"
    for rid, ins in bed_inputs.items():
        for eid, s in ins.items():
            if s.at(t) in ("unavailable", "unknown", None):
                return f"dead_bedroom_input:{eid}"
    return None


def own_rooms_of(p):
    return {rid for rid, ps in own.items() if p in ps}


def g_now(t, ep):
    out = {}
    for rid, r in candidates.items():
        s = occ.get(rid)
        if s is None:
            out[r["name"]] = 0
            continue
        located = [p for p, s2 in ploc.items() if s2.at(t) == r["name"]]
        on = s.at(t) == "on" or any(x == "on" for _, x in s.changes(ep or t, t))
        out[r["name"]] = 1 if (on and not located) else 0
    return out


print(f"window {dt.datetime.fromtimestamp(T0):%Y-%m-%d %H:%M} -> {dt.datetime.fromtimestamp(T_END):%Y-%m-%d %H:%M}"
      f"  sustain {SUSTAIN_S:.0f}s  residents {persons}")
print("bedrooms", {r["name"]: r["occupied"] for r in bedrooms.values()})
print("candidates", [r["name"] for r in candidates.values()], " own", {rooms[k]["name"]: sorted(v) for k, v in own.items() if k in rooms})

print("\n(i) night anchor")
fires, blocks = {}, collections.defaultdict(collections.Counter)
run_start, last_t = None, None
for t, bodies, unid, ident in snaps:
    b = blocker(t, bodies)
    if b is None:
        if run_start is not None and t - last_t > GAP_RESET_S:
            run_start = None
        run_start = t if run_start is None else run_start
        last_t = t
        n = night_of(t)
        if t - run_start >= SUSTAIN_S and n not in fires:
            ep = episode_start(t)
            G = g_now(t, ep)
            fires[n] = (t, G, len(persons) + sum(G.values()), unid, ident)
    else:
        run_start = None
        if house.at(t) in NIGHT_STATES:
            blocks[night_of(t)][b.split(":")[0]] += 1
nights = sorted({night_of(t) for t, *_ in snaps})
print("night | fire | G per candidate | anchor L=R+G | camera guests | blockers (samples)")
for n in nights:
    if n in fires:
        t, G, val, unid, ident = fires[n]
        print(f"{n} | {dt.datetime.fromtimestamp(t):%H:%M} | {G} | {val} | {unid} | -")
    else:
        print(f"{n} | no | - | - | - | {dict(blocks.get(n, {}))}")
print(f"fired {len(fires)} of {len(nights)} nights")

print("\n(ii) dead / unknown bedroom inputs inside night windows (sample counts)")
dead = collections.Counter()
for t, *_ in snaps:
    if house.at(t) in NIGHT_STATES:
        for rid, ins in bed_inputs.items():
            for eid, s in ins.items():
                if s.at(t) in ("unavailable", "unknown", None):
                    dead[(rooms[rid]["name"], eid)] += 1
for (room, eid), c in sorted(dead.items()):
    print(f"{room} | {eid} | {c}")
if not dead:
    print("none")

print("\n(iii) restarts: census gap and door-guard changes in it")
gs = {e: S(e) for e in sorted(guard)}
print("guard set", sorted(guard), " not in recorder:", sorted(e for e in guard if e not in meta))
starts = []
ev = rc.execute("select event_type_id from event_types where event_type='homeassistant_start'").fetchone()
if ev:
    starts = [r[0] for r in rc.execute(
        "select time_fired_ts from events where event_type_id=? and time_fired_ts >= ? order by time_fired_ts",
        (ev[0], T0))]
times = [s[0] for s in snaps]
print("boot | gap_s | guard changes in gap")
for b in starts:
    i = bisect.bisect_left(times, b)
    before = times[i - 1] if i > 0 else None
    after = times[i] if i < len(times) else None
    if before is None or after is None:
        print(f"{dt.datetime.fromtimestamp(b):%m-%d %H:%M} | n/a | n/a")
        continue
    ch = sum(len(s.changes(before, after)) for s in gs.values())
    print(f"{dt.datetime.fromtimestamp(b):%m-%d %H:%M} | {after - before:.0f} | {ch}")

out = os.environ.get("PROBE_FIXTURE_OUT")
if out:
    fx = {
        "window": [T0, T_END],
        "house_state": house.d,
        "persons": {p: pstate[p].d for p in persons},
        "locations": {p: s.d for p, s in ploc.items()},
        "bedroom_occupancy": {rooms[rid]["name"]: s.d for rid, s in occ.items()},
        "candidates": [r["name"] for r in candidates.values()],
        "census": snaps,
        "fires": {n: list(v) for n, v in fires.items()},
    }
    with open(out, "w") as fh:
        json.dump(fx, fh)
    print("fixture ->", out)
