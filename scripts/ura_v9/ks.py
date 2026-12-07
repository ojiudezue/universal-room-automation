"""KIOSK-NATIVE-DASH-PORT-1 spike: build a file-only Kiosk Satellite plugin with the v9 room card
and a native dashboard template that lists every room with literal entity IDs (no slots).

Run:  .venv-ha/bin/python scripts/ura_v9/ks.py   -> scripts/ura_v9/out/ks/ura-cards-<ver>.zip
Spec: github.com/jxlarrea/kiosk-satellite-plugins docs/dashboard-cards.md, dashboard-templates.md
"""
import asyncio
import json
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from generate import ws_run  # noqa: E402
from resolve import Resolver  # noqa: E402
from rooms import room_ents, PRIMARY_TYPES, ZONE_ORDER  # noqa: E402

PLUGIN_ID = "ura-cards"
VERSION = "0.1.0"
OUT = HERE / "out" / "ks"

AMBER, AMBER_BG, TEAL, TEAL_BG, ORANGE, RED, MUTED = "#eac578", "rgba(234,197,120,.25)", "#5fc4cf", "#1f3033", "#f0a35a", "#e5645a", "#6b737a"

# Seconds left before the room lets go; whole minutes from timeout_at (KS has minutes_until, not seconds).
LEFT = "max(minutes_until(entity.attributes.timeout_at) ?? 0, 0)"
TOT = "(num(state(config.timeout_override)) ?? config.timeout) / 60"

ROOM_CARD = {
    "type": "column", "fill": True, "gap": 6, "align": "stretch",
    "tap": {"action": "navigate", "navigation_path": "=config.nav"},
    "children": [
        {"type": "row", "gap": 8, "align": "center", "children": [
            {"type": "text", "text": "=config.name ?? entity.name", "size": "=size.name", "weight": "semibold", "max_lines": 1},
            {"type": "spacer"},
            {"type": "box", "padding": [3, 9], "radius": 8,
             "fill": f"=entity.active ? '{AMBER_BG}' : 'rgba(255,255,255,.07)'",
             "child": {"type": "text", "size": 13, "weight": "semibold",
                       "color": f"=entity.active ? '{AMBER}' : '#c4cbd0'",
                       "text": "=(state(config.temp) ?? '—') + '° · ' + (state(config.hum) ?? '—') + '%'"}},
        ]},
        {"type": "row", "gap": 6, "align": "center", "children": [
            {"type": "text", "size": "=size.state", "weight": "medium",
             "color": f"=entity.active ? '{AMBER}' : skin.muted",
             "text": "=entity.active ? 'In use' : ('Empty' + (entity.attributes.last_occupied_at ? ' · ' + ago(entity.attributes.last_occupied_at) : ''))"},
            {"type": "arc", "visible": "=entity.active && entity.attributes.timeout_at != null", "size": 14, "width": 3,
             "start": 270, "sweep": 360, "color": AMBER, "track": "rgba(255,255,255,.12)", "animate": 400,
             "value": f"=clamp({LEFT} / {TOT}, 0, 1)"},
            {"type": "text", "visible": "=entity.active && entity.attributes.timeout_at != null", "size": 13, "color": AMBER,
             "text": f"={LEFT} + 'm'"},
        ]},
        {"type": "row", "gap": 6, "align": "center", "children": [
            {"type": "repeat", "items": "=config.lights", "direction": "row", "gap": 3,
             "template": {"type": "icon", "icon": "mdi:lightbulb", "size": 16,
                          "color": f"=active(item.entity) ? '{AMBER}' : '{MUTED}'"}},
            {"type": "spacer"},
            {"type": "box", "visible": "=config.auto != null && config.auto != '' && state(config.auto) != null",
             "padding": [3, 8], "radius": 8, "fill": f"=active(config.auto) ? '{TEAL_BG}' : 'rgba(200,116,12,.2)'",
             "child": {"type": "text", "size": 12, "weight": "bold", "color": f"=active(config.auto) ? '{TEAL}' : '{ORANGE}'",
                       "text": "=active(config.auto) ? 'Auto' : 'Paused'"}},
            {"type": "box", "visible": "=(num(state(config.offline)) ?? 0) > 0", "padding": [3, 8], "radius": 8,
             "fill": "rgba(217,58,58,.85)",
             "child": {"type": "row", "gap": 3, "children": [
                 {"type": "icon", "icon": "mdi:wifi-off", "size": 13, "color": "#ffffff"},
                 {"type": "text", "size": 12, "weight": "bold", "color": "#ffffff", "text": "=state(config.offline)"}]}},
        ]},
    ],
}

MANIFEST = {
    "schemaVersion": 1, "apiVersion": 1, "id": PLUGIN_ID, "name": "URA cards", "version": VERSION,
    "minAndroidSdk": 24, "minAppVersion": "2026.12.3",
    "description": "Universal Room Automation cards for native dashboards: room occupancy with a countdown ring.",
    "author": "URA", "license": "Apache-2.0",
    "capabilities": ["dashboard.card", "dashboard.template"], "settings": [],
    "dashboard": {
        "cards": [{
            "key": "room", "name": "URA room", "icon": "mdi:door", "group": "information",
            "description": "Occupancy, countdown to let go, temperature, lights and automation state.",
            "template": "cards/room.json", "size": {"columns": 6, "rows": 2},
            "settings": [
                {"key": "entity", "type": "entity", "name": "Occupied sensor", "domains": ["binary_sensor"]},
                {"key": "name", "type": "text", "name": "Name"},
                {"key": "temp", "type": "entity", "name": "Temperature", "domains": ["sensor"]},
                {"key": "hum", "type": "entity", "name": "Humidity", "domains": ["sensor"]},
                {"key": "timeout_override", "type": "entity", "name": "Timeout knob", "domains": ["number"]},
                {"key": "timeout", "type": "number", "name": "Timeout (s)", "min": 30, "max": 7200, "step": 30, "default": 300},
                {"key": "auto", "type": "entity", "name": "Automation switch", "domains": ["switch"]},
                {"key": "offline", "type": "entity", "name": "Offline count", "domains": ["sensor"]},
                {"key": "lights", "type": "entities", "name": "Lights"},
                {"key": "nav", "type": "text", "name": "Open on tap", "placeholder": "/ura-v9/rooms"},
            ],
        }],
        "templates": [{"key": "ura-rooms", "name": "URA rooms", "template": "templates/ura-rooms.json",
                       "description": "Every URA room as a room card, in use first is not possible natively: by zone."}],
    },
}


def room_card(e):
    c = {"type": f"plugin:{PLUGIN_ID}/room", "entity": e["occ"], "name": e["name"],
         "timeout": int(e["timeout"] or 300), "nav": f"/ura-v9/room-{e['slug']}",
         "lights": [{"entity": x} for x in e["lights"]][:12],
         "grid_options": {"columns": 6, "rows": 2}}
    for k, src in (("temp", "t"), ("hum", "h"), ("timeout_override", "tov"), ("auto", "auto"), ("offline", "off")):
        if e.get(src):
            c[k] = e[src]
    return c


async def main():
    reg = await ws_run([{"type": "config/entity_registry/list"}, {"type": "config_entries/get"},
                        {"type": "get_states"}, {"type": "config/auth/list"}])
    raw = subprocess.run(["ssh", "ha", "cat /config/.storage/core.config_entries"], capture_output=True, text=True, check=True).stdout
    opts = {e["entry_id"]: {**e.get("data", {}), **e.get("options", {})} for e in json.loads(raw)["data"]["entries"]
            if e["domain"] == "universal_room_automation"}
    R = Resolver(reg[0]["result"], reg[1]["result"], reg[2]["result"], reg[3]["result"], opts)
    rooms = [r for r in R.rooms() if (r["zone"] or "") != "Outside"]
    by_zone = {}
    for r in rooms:
        by_zone.setdefault(r["zone"] or "Other", []).append(room_ents(R, r))
    order = [z for z in ZONE_ORDER if z in by_zone] + [z for z in by_zone if z not in ZONE_ORDER]
    sections = []
    for z in order:
        es = sorted(by_zone[z], key=lambda e: (e["type"] not in PRIMARY_TYPES, e["name"]))
        sections.append({"cards": [{"type": "heading", "heading": z}] + [room_card(e) for e in es if e.get("occ")]})
    tmpl = {"icon": "mdi:home-heart", "screen": [1280, 800], "slots": {},
            "views": [{"path": "rooms", "title": "Rooms", "icon": "mdi:floor-plan", "max_columns": 4, "sections": sections}]}
    OUT.mkdir(parents=True, exist_ok=True)
    files = {"kiosk-satellite-plugin.json": json.dumps(MANIFEST, indent=1, ensure_ascii=False),
             "assets/cards/room.json": json.dumps(ROOM_CARD, indent=1, ensure_ascii=False),
             "assets/templates/ura-rooms.json": json.dumps(tmpl, indent=1, ensure_ascii=False),
             "LICENSE": "Apache-2.0\n"}
    for name, body in files.items():
        p = OUT / "src" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    z = OUT / f"{PLUGIN_ID}-{VERSION}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in files.items():
            zf.writestr(name, body)
    sizes = {n: len(b.encode()) for n, b in files.items()}
    print(z, z.stat().st_size, "bytes;", sizes, "; rooms", sum(len(s["cards"]) - 1 for s in sections), "sections", len(sections))


if __name__ == "__main__":
    asyncio.run(main())
