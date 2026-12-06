#!/usr/bin/env python3
"""ura-v9 dashboard generator (plan: docs/planning/PLANNING_ura_v9_dashboard_build.md, D2/D3).

Builds a storage-mode Lovelace config from the live HA registries (never name guessing for URA room entities:
room entities resolve by config entry + unique_id suffix) and saves it with a hash guard.

  python3 scripts/ura_v9/generate.py --dry-run          # write JSON to scripts/ura_v9/out/
  python3 scripts/ura_v9/generate.py --save             # save to the ura-v9 dashboard (hash guard)
  python3 scripts/ura_v9/generate.py --save --force     # overwrite a UI-edited config

Token: URA_V9_HA_TOKEN env var, else the home-assistant MCP env in .mcp.json (local only, never committed).
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
OUT = HERE / "out"
sys.path.insert(0, str(HERE))
import views  # noqa: E402
from resolve import Resolver  # noqa: E402

URL_PATH = "ura-v9"
TITLE = "URA v9"


def ha_conn():
    tok = os.environ.get("URA_V9_HA_TOKEN")
    cfg = json.load(open(REPO / ".mcp.json"))["mcpServers"]["home-assistant"]["env"]
    url = cfg["HOMEASSISTANT_URL"].rstrip("/") + "/api/websocket"
    return url, tok or cfg["HOMEASSISTANT_TOKEN"]


async def ws_run(msgs):
    import aiohttp
    url, tok = ha_conn()
    out = []
    async with aiohttp.ClientSession() as s, s.ws_connect(url, max_msg_size=0) as ws:
        await ws.receive_json()
        await ws.send_json({"type": "auth", "access_token": tok})
        await ws.receive_json()
        for i, m in enumerate(msgs, 1):
            await ws.send_json(dict(m, id=i))
            while True:
                r = await ws.receive_json()
                if r.get("id") == i:
                    out.append(r)
                    break
    return out


FONT_FLOOR_PX = 14      # smallest text on any view (glanceable detail lines)
FONT_BASE = 1.12        # detail/body text (<=14 px in the design) at the 1280 wall width; operator: bigger where it fits
FONT_BASE_MID = 1.05    # 15-19 px labels and titles
# >= 20 px display numbers/headlines stay at design size at 1280 (they already read across a room)
FONT_MAX_SCALE = 1.5    # cap relative to the design size on large screens
_FS = re.compile(r'font-size:\s*(\d+(?:\.\d+)?)px')


def _fs(m):
    n = float(m.group(1))
    k = FONT_BASE if n <= 14 else (FONT_BASE_MID if n < 20 else 1.0)
    lo = max(round(n * k, 1), FONT_FLOOR_PX)
    hi = max(lo, round(n * FONT_MAX_SCALE, 1))
    return f"font-size:clamp({lo:g}px, {n * k / 12.8:.3f}vw, {hi:g}px)"


def scale_fonts(o):
    """Every px font size becomes a viewport-scaled clamp: design size at 1280 wide, never under FONT_FLOOR_PX,
    growing with width up to FONT_MAX_SCALE. One pass over the generated config, so no template carries its own rule."""
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            if k == "font-size" and isinstance(v, str) and re.fullmatch(r"\d+(?:\.\d+)?px", v):
                out[k] = _fs(re.match(r"(\d+(?:\.\d+)?)px", v)).split(":", 1)[1]
            else:
                out[k] = scale_fonts(v)
        return out
    if isinstance(o, list):
        return [scale_fonts(v) for v in o]
    if isinstance(o, str) and "font-size" in o:
        return _FS.sub(_fs, o)
    return o


def chash(cfg) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    reg = await ws_run([{"type": "config/entity_registry/list"}, {"type": "config_entries/get"},
                        {"type": "get_states"}, {"type": "config/auth/list"}])
    import subprocess
    raw = subprocess.run(["ssh", "ha", "cat /config/.storage/core.config_entries"], capture_output=True, text=True, check=True).stdout
    opts = {e["entry_id"]: {**e.get("data", {}), **e.get("options", {})} for e in json.loads(raw)["data"]["entries"]
            if e["domain"] == "universal_room_automation"}
    R = Resolver(reg[0]["result"], reg[1]["result"], reg[2]["result"], reg[3]["result"], opts)
    cfg = views.build(R)
    cfg = scale_fonts(cfg)
    missing = R.missing()
    OUT.mkdir(exist_ok=True)
    (OUT / "ura_v9.json").write_text(json.dumps(cfg, indent=1))
    (OUT / "entity_map.json").write_text(json.dumps(R.used_map(), indent=1, sort_keys=True))
    if missing:
        print("UNRESOLVED:", missing)
        sys.exit(2)
    print(f"views={len(cfg['views'])} entities={len(R.used_map())}")
    if not a.save:
        return
    state_file = OUT / ".last_saved_hash"
    r = await ws_run([{"type": "lovelace/dashboards/list"}])
    if URL_PATH not in [d["url_path"] for d in r[0]["result"]]:
        r = await ws_run([{"type": "lovelace/dashboards/create", "url_path": URL_PATH, "title": TITLE, "mode": "storage",
                           "require_admin": False, "show_in_sidebar": True, "icon": "mdi:home-heart"}])
        print("created", r[0].get("success"), r[0].get("error"))
    else:
        live = (await ws_run([{"type": "lovelace/config", "url_path": URL_PATH}]))[0].get("result")
        if live and state_file.exists() and chash(live) != state_file.read_text().strip() and not a.force:
            print("REFUSING: live ura-v9 config was edited since the last generator save (use --force).")
            sys.exit(3)
    r = await ws_run([{"type": "lovelace/config/save", "url_path": URL_PATH, "config": cfg}])
    print("save", r[0].get("success"), r[0].get("error"))
    live = (await ws_run([{"type": "lovelace/config", "url_path": URL_PATH}]))[0].get("result")
    state_file.write_text(chash(live))


if __name__ == "__main__":
    asyncio.run(main())
