#!/usr/bin/env python3
"""ura-v9 dashboard generator (plan: docs/planning/PLANNING_ura_v9_dashboard_build.md, D2/D3).

Builds a storage-mode Lovelace config from the live HA registries (never name guessing for URA room entities:
room entities resolve by config entry + unique_id suffix) and saves it with a hash guard.

  python3 scripts/ura_v9/generate.py --dry-run          # write JSON to scripts/ura_v9/out/
  python3 scripts/ura_v9/generate.py --save             # save to the ura-v9 dashboard (hash guard)
  python3 scripts/ura_v9/generate.py --save --force     # overwrite a UI-edited config
  python3 scripts/ura_v9/generate.py --house wigton --snapshot scripts/ura_v9/tests/fixtures/wigton_inputs.json --dry-run

--house (house.py PROFILES) picks the dashboard URL path and how to reach the house; every other house fact is read
from that house's URA config entries and registries (house.House). Non-default houses write to out/<house>/ and
build v9 only (no KS native panel).

Token: URA_V9_HA_TOKEN env var, else the home-assistant MCP env in .mcp.json (local only, never committed). Houses
whose profile says ws=env need URA_V9_HA_URL (e.g. http://host:8123) and URA_V9_HA_TOKEN.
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
import house as housemod  # noqa: E402
from resolve import Resolver  # noqa: E402

URL_PATH = housemod.DEFAULT_URL_PATH   # set per --house in main()
TITLE = housemod.PROFILES[housemod.DEFAULT_HOUSE]["title"]
HOUSE = housemod.DEFAULT_HOUSE


def ha_conn():
    tok = os.environ.get("URA_V9_HA_TOKEN")
    if housemod.PROFILES[HOUSE]["ws"] == "env":
        url = os.environ.get("URA_V9_HA_URL")
        if not url or not tok:
            sys.exit(f"--house {HOUSE}: set URA_V9_HA_URL and URA_V9_HA_TOKEN (or use --snapshot)")
        return url.rstrip("/") + "/api/websocket", tok
    # URA_MCP_JSON lets a git worktree (which has no .mcp.json) read the main checkout's copy.
    cfg = json.load(open(os.environ.get("URA_MCP_JSON") or (REPO / ".mcp.json")))["mcpServers"]["home-assistant"]["env"]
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


SNAP_DIR = OUT / "snapshots"   # gitignored: a snapshot holds every HA state and the user list


async def load_inputs(snapshot=None, save_snapshot=False):
    """Registries, states, users and URA config-entry options: live (ws + ssh), or from a snapshot file (offline)."""
    if snapshot:
        d = json.loads(Path(snapshot).read_text())
        return d["entities"], d["entries"], d["states"], d["users"], d["opts"], d.get("devices", []), d.get("areas", [])
    reg = await ws_run([{"type": "config/entity_registry/list"}, {"type": "config_entries/get"},
                        {"type": "get_states"}, {"type": "config/auth/list"}, {"type": "config/device_registry/list"},
                        {"type": "config/area_registry/list"}])
    import subprocess
    raw = subprocess.run(["ssh", housemod.PROFILES[HOUSE]["ssh"], "cat /config/.storage/core.config_entries"],
                         capture_output=True, text=True, check=True).stdout
    stored = json.loads(raw)["data"]["entries"]
    opts = {e["entry_id"]: {**e.get("data", {}), **e.get("options", {})} for e in stored if e["domain"] == "universal_room_automation"}
    # Places entries: the tracker each follows (entry data), which ties its sensors to a person (house._places)
    follows = {e["entry_id"]: {**e.get("data", {}), **e.get("options", {})}.get("devicetracker_id") for e in stored if e["domain"] == "places"}
    for e in reg[1]["result"]:
        if e.get("entry_id") in follows:
            e["devicetracker_id"] = follows[e["entry_id"]]
    ins = (reg[0]["result"], reg[1]["result"], reg[2]["result"], reg[3]["result"], opts, reg[4]["result"], reg[5]["result"])
    if save_snapshot:
        import time
        SNAP_DIR.mkdir(parents=True, exist_ok=True)
        p = SNAP_DIR / f"ha_inputs_{HOUSE}_{time.strftime('%Y%m%d_%H%M%S')}.json"
        p.write_text(json.dumps(dict(zip(("entities", "entries", "states", "users", "opts", "devices", "areas"), ins))))
        print(f"WARNING: {p} holds every HA state and the HA user list. It is gitignored; do not copy it anywhere shared.")
    return ins


def build_v9(ins, house=housemod.DEFAULT_HOUSE):
    """Offline core of the v9 build: inputs -> (config, resolver). Pure (no HA, no files); tests call it."""
    R = Resolver(*ins, house=house)
    views.TEMPLATES.clear()  # module-level template registry: one build per call
    cfg = views.build(R)
    cfg = views.rebase(cfg, R.house.url_path)
    cfg = scale_fonts(cfg)
    return cfg, R


async def save_v9(cfg, force, out=None):
    state_file = (out or OUT) / ".last_saved_hash"
    r = await ws_run([{"type": "lovelace/dashboards/list"}])
    if URL_PATH not in [d["url_path"] for d in r[0]["result"]]:
        r = await ws_run([{"type": "lovelace/dashboards/create", "url_path": URL_PATH, "title": TITLE, "mode": "storage",
                           "require_admin": False, "show_in_sidebar": True, "icon": "mdi:home-heart"}])
        print("created", r[0].get("success"), r[0].get("error"))
        if not r[0].get("success"):
            sys.exit(6)
    else:
        live = (await ws_run([{"type": "lovelace/config", "url_path": URL_PATH}]))[0].get("result")
        if live and not force:
            # fail closed (review B M3): no hash file means we cannot tell a UI edit from our own last save
            if not state_file.exists():
                print(f"REFUSING: {state_file} is missing, so a UI edit cannot be ruled out (use --force).")
                sys.exit(3)
            if chash(live) != state_file.read_text().strip():
                print(f"REFUSING: live {URL_PATH} config was edited since the last generator save (use --force).")
                sys.exit(3)
    r = await ws_run([{"type": "lovelace/config/save", "url_path": URL_PATH, "config": cfg}])
    print("save", r[0].get("success"), r[0].get("error"))
    if not r[0].get("success"):
        sys.exit(6)  # review B M2: never stamp the hash after a failed save
    live = (await ws_run([{"type": "lovelace/config", "url_path": URL_PATH}]))[0].get("result")
    state_file.write_text(chash(live))


async def main():
    """One command builds every target (PLANNING_ks_native_dashboard.md §16 rule 1):
    v9 Lovelace (desktop, tablet, phone: one document, three breakpoints) and KS native (plugin + one document per
    panel). --save releases both: v9 to HA FIRST, then native to the panel. A native failure (unresolved entity, the
    KS quiet window, a panel error) never blocks the v9 save: it prints a warning and the run exits 4 after v9 is saved.
    --only is for debugging and says so."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", action="store_true", help="release: save v9 to HA, then push native to the panel")
    ap.add_argument("--force", action="store_true", help="v9: overwrite a UI-edited config")
    ap.add_argument("--force-plugin", action="store_true", help="native: reinstall the plugin even when unchanged")
    ap.add_argument("--ignore-quiet-window", action="store_true",
                    help="native: push inside the 06:55-10:40 KS quiet window (operator 12-19: silent pushes need not wait)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", choices=["v9", "native"], help="debug: build (and with --save, release) one target only")
    ap.add_argument("--panel", default="master")
    ap.add_argument("--ks-version", help="KS version the panel runs (default native.caps.PANEL_KS_VERSION)")
    ap.add_argument("--in-use-first", action="store_true", help="native T1 option (a): rooms twice with card visibility")
    ap.add_argument("--probe", action="store_true", help="native: also push/preview ura-wall-probe (popup layouts)")
    ap.add_argument("--preview", action="store_true", help="native: dashboardPreview every view into out/native/previews")
    ap.add_argument("--snapshot", help="read HA inputs from this JSON instead of live")
    ap.add_argument("--save-snapshot", action="store_true", help="also write the live HA inputs to out/snapshots/ (gitignored)")
    ap.add_argument("--house", default=housemod.DEFAULT_HOUSE, choices=sorted(housemod.PROFILES),
                    help="which house: picks the dashboard URL path and ws/ssh host; all other facts come from its URA settings")
    a = ap.parse_args()
    global URL_PATH, TITLE, HOUSE
    HOUSE = a.house
    prof = housemod.PROFILES[HOUSE]
    URL_PATH, TITLE = prof["url_path"], prof["title"]
    out_dir = OUT / prof["out"] if prof["out"] else OUT
    if not prof["native"] and a.only != "v9":
        if a.only == "native":
            sys.exit(f"--house {HOUSE} has no KS native panel")
        a.only = "v9"   # no KS wall panel at this house: v9 only, without the --only warning
    elif a.only:
        print(f"WARNING: --only {a.only}: one target only. Releases go through the full build (no --only).")

    import fcntl
    OUT.mkdir(exist_ok=True)
    lock_dir = Path.home() / ".cache" / "ura_v9"   # one lock for every checkout and worktree (review B M4)
    lock_dir.mkdir(parents=True, exist_ok=True)
    lockf = open(lock_dir / "generate.lock", "w")
    try:
        fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)  # two runs must not interleave out/ files or the push hash
    except BlockingIOError:
        print("REFUSING: another generate.py run holds ~/.cache/ura_v9/generate.lock")
        sys.exit(5)

    ins = await load_inputs(a.snapshot, a.save_snapshot)
    cfg, R = build_v9(ins, HOUSE)
    missing = R.missing()
    if missing:  # before any write: out/ura_v9.json must never hold null entity refs (review A H1)
        print("UNRESOLVED:", missing)
        sys.exit(2)
    if a.only != "native":
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "ura_v9.json").write_text(json.dumps(cfg, indent=1))
        (out_dir / "entity_map.json").write_text(json.dumps(R.used_map(), indent=1, sort_keys=True))
    print(f"v9[{HOUSE} /{URL_PATH}]: views={len(cfg['views'])} entities={len(R.used_map())} pages={','.join(R.house.pages())}")
    native_err = None
    art = None
    if a.only != "v9":
        import native.build as nb
        try:
            art = nb.build(Resolver(*ins, house=HOUSE), cfg, R.used_map(), a)
        except nb.NativeBuildError as e:
            native_err = str(e)
    if a.save and a.only != "native":
        await save_v9(cfg, a.force, out_dir)  # v9 first: a panel problem never holds back the v9 release
    if art and a.save and not native_err:
        from native import push
        try:
            nb.release(art, a)
        except (push.PushError, OSError) as e:  # OSError covers URLError / timeouts / refused connections
            native_err = f"native push failed: {e}"
    if art and a.preview and not native_err:
        nb.preview_all(art, a)
    if native_err:
        print("\n" + "!" * 78 + f"\nNATIVE NOT RELEASED: {native_err}\n" + ("v9 WAS saved.\n" if a.save and a.only != "native" else "") + "!" * 78)
        sys.exit(4)


if __name__ == "__main__":
    asyncio.run(main())
