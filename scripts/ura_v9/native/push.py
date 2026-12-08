"""Push the native target to one kiosk over the KS Remote API (§8 production push, Master only).

Only the commands below are ever sent. Never: setDefaultNativeDashboard, open/closeNativeDashboard, haNavigate,
loadUrl, loadStartUrl, reload, restartApp, fleet*, /api/settings, installUpdate. Nothing here changes what the panel
shows; `dashboardPut` saves a document and `dashboardPreview` draws offscreen.

Token: KS_MASTER_TOKEN, else read from KS_ENV_FILE (default ~/Code/homelab-automation/.env). Never printed.
Quiet window: no call between 06:55 and 10:40 local (Master benchmarks).
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import json
import os
import urllib.request
from pathlib import Path

PANELS = {"master": "http://192.168.12.116:2324"}
ALLOWED = {"installPlugin", "enablePlugin", "listPlugins", "dashboardCreate", "dashboardPut", "dashboardGet", "dashboardList",
           "dashboardPreview", "dashboardSettings", "nativeDashboardUsage", "dashboardDelete", "dashboardPluginCards"}
OWN_DASHBOARDS = {"ura-wall", "ura-wall-probe"}
QUIET = (datetime.time(6, 55), datetime.time(10, 40))


def _token():
    t = os.environ.get("KS_MASTER_TOKEN")
    if t:
        return t
    env = Path(os.environ.get("KS_ENV_FILE", Path.home() / "Code/homelab-automation/.env"))
    for line in env.read_text().splitlines():
        if line.startswith("KS_MASTER_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("KS_MASTER_TOKEN not found")


def call(cmd, body=None, panel="master", timeout=90):
    if cmd not in ALLOWED:
        raise SystemExit(f"KS command {cmd} is not allowed by this build")
    now = datetime.datetime.now().time()
    if QUIET[0] <= now < QUIET[1]:
        raise SystemExit(f"KS quiet window {QUIET[0]:%H:%M}-{QUIET[1]:%H:%M}: no KS calls now ({now:%H:%M})")
    if cmd == "dashboardDelete" and (body or {}).get("id") not in OWN_DASHBOARDS:
        raise SystemExit("dashboardDelete only for dashboards this build created")
    req = urllib.request.Request(f"{PANELS[panel]}/api/commands/{cmd}", data=json.dumps(body or {}).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def installed_version(panel="master", plugin_id="ura-cards"):
    r = call("listPlugins", panel=panel)
    return next((p.get("version") for p in r.get("data", []) if p.get("id") == plugin_id), None)


def push(zip_path: Path, docs: list[dict], version: str, panel="master", force_plugin=False, state_dir: Path | None = None):
    """installPlugin only when the plugin bytes changed (hash kept beside the ZIP), then dashboardPut each document."""
    out = {}
    data = zip_path.read_bytes()
    h = hashlib.sha256(data).hexdigest()
    hf = (state_dir or zip_path.parent) / f".pushed_plugin_{panel}"
    if force_plugin or not hf.exists() or hf.read_text().strip() != h or installed_version(panel) != version:
        r = call("installPlugin", {"data": base64.b64encode(data).decode(), "trusted": True}, panel)
        out["installPlugin"] = r.get("ok"), r.get("error")
        r = call("enablePlugin", {"id": "ura-cards"}, panel)
        out["enablePlugin"] = r.get("ok"), r.get("error")
        if out["installPlugin"][0]:
            hf.write_text(h)
    have = {d["id"] for d in call("dashboardList", panel=panel).get("data", [])}
    for d in docs:
        if d["id"] not in have:
            call("dashboardCreate", {"title": d["title"]}, panel)
        r = call("dashboardPut", {"doc": d}, panel)
        out[f"dashboardPut {d['id']}"] = r.get("ok"), r.get("error")
    return out


def preview(dash, view, png: Path, panel="master", width=1280, height=720, dark=True, tries=4):
    import time
    import urllib.error
    for i in range(tries):  # right after installPlugin the kiosk answers 400 for a few seconds
        try:
            r = call("dashboardPreview", {"id": dash, "view": view, "width": width, "height": height, "dark": dark}, panel)
            break
        except urllib.error.HTTPError as e:
            if i == tries - 1:
                return {"ok": False, "error": f"HTTP {e.code}: {e.read()[:300]!r}"}
            time.sleep(4)
    if not r.get("ok"):
        return r
    d = r["data"]
    png.parent.mkdir(parents=True, exist_ok=True)
    png.write_bytes(base64.b64decode(d.pop("image")))
    png.with_suffix(".json").write_text(json.dumps(d, indent=1))
    return d
