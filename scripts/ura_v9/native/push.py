"""Push the native target to one kiosk over the KS Remote API (§8 production push, Master only).

Only the commands in ALLOWED are ever sent. Never: setDefaultNativeDashboard, open/closeNativeDashboard, haNavigate,
loadUrl, loadStartUrl, reload, restartApp, fleet*, /api/settings, installUpdate. `dashboardPut` saves a document and
`dashboardPreview` draws offscreen; neither changes the screen today. Once `ura-wall` is the panel's start dashboard
(D4), a put DOES change what the panel shows, so a push is all-or-nothing: plugin install + enable must both succeed
before any document is saved, and any failure raises PushError (the caller exits non-zero).

Token: KS_MASTER_TOKEN, else read from KS_ENV_FILE (default ~/Code/homelab-automation/.env). Never printed.
Quiet window: no call between 06:55 and 10:40 local (Master benchmarks). A push checks it ONCE at the start and then
runs to completion, so it never stops half-way at 06:55; single calls (previews) check it each time.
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
ALLOWED = frozenset({"installPlugin", "enablePlugin", "listPlugins", "dashboardCreate", "dashboardPut", "dashboardGet", "dashboardList",
                     "dashboardPreview", "dashboardSettings", "nativeDashboardUsage", "dashboardDelete", "dashboardPluginCards"})
OWN_DASHBOARDS = frozenset({"ura-wall", "ura-wall-probe"})
QUIET = (datetime.time(6, 55), datetime.time(10, 40))
PUSH_MARGIN_MIN = 10   # a push does not start within this many minutes of the quiet window (it takes ~1 min)
PLUGIN_ID = "ura-cards"


class PushError(RuntimeError):
    pass


def in_quiet_window(now: datetime.time | None = None, margin_min: int = 0) -> bool:
    now = now or datetime.datetime.now().time()
    start = (datetime.datetime.combine(datetime.date(2000, 1, 1), QUIET[0]) - datetime.timedelta(minutes=margin_min)).time()
    return start <= now < QUIET[1]


def _token():
    t = os.environ.get("KS_MASTER_TOKEN")
    if t:
        return t
    env = Path(os.environ.get("KS_ENV_FILE", Path.home() / "Code/homelab-automation/.env"))
    for line in env.read_text().splitlines():
        if line.startswith("KS_MASTER_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise PushError("KS_MASTER_TOKEN not found")


def check_command(cmd, body=None):
    if cmd not in ALLOWED:
        raise PushError(f"KS command {cmd} is not allowed by this build")
    if cmd == "dashboardDelete" and (body or {}).get("id") not in OWN_DASHBOARDS:
        raise PushError("dashboardDelete only for dashboards this build created")


def call(cmd, body=None, panel="master", timeout=90, check_window=True):
    check_command(cmd, body)
    if check_window and in_quiet_window():
        raise PushError(f"KS quiet window {QUIET[0]:%H:%M}-{QUIET[1]:%H:%M}: no KS calls now")
    req = urllib.request.Request(f"{PANELS[panel]}/api/commands/{cmd}", data=json.dumps(body or {}).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _ok(r, what):
    if not (isinstance(r, dict) and r.get("ok")):
        raise PushError(f"{what} failed: {(r or {}).get('error') if isinstance(r, dict) else r!r}")
    return r


def plugin_state(panel="master", _call=None):
    """(version, enabled, sha256) of ura-cards on the panel, (None, False, None) when absent."""
    _call = _call or call
    r = _ok(_call("listPlugins", panel=panel, check_window=False), "listPlugins")
    p = next((p for p in r.get("data", []) if p.get("id") == PLUGIN_ID), None)
    return (p.get("version"), bool(p.get("enabled")), p.get("sha256")) if p else (None, False, None)


def manifest_card_types(zip_bytes: bytes) -> list[str]:
    import io
    import zipfile
    m = json.loads(zipfile.ZipFile(io.BytesIO(zip_bytes)).read("kiosk-satellite-plugin.json"))
    return [f"plugin:{m['id']}/{c['key']}" for c in (m.get("dashboard") or {}).get("cards", [])]


def registry_gaps(zip_bytes: bytes, panel="master", _call=None) -> list[str]:
    """Card types the package declares that the panel's dashboardPluginCards does not list."""
    _call = _call or call
    r = _ok(_call("dashboardPluginCards", panel=panel, check_window=False), "dashboardPluginCards")
    have = {c.get("type") for c in r.get("data", [])}
    return [t for t in manifest_card_types(zip_bytes) if t not in have]


def push(zip_path: Path, docs: list[dict], version: str, panel="master", force_plugin=False, state_dir: Path | None = None, _call=None,
         ignore_quiet_window=False):
    """Install the plugin when its bytes changed or it is not installed+enabled at this version, then save each doc.

    Raises PushError on: the quiet window (checked once, with a margin), a failed install or enable (no document is
    saved after that), a failed dashboardCreate or dashboardPut. The plugin hash is recorded only after install AND
    enable both succeed, so a half-done install is retried next run.
    """
    _call = _call or call
    # ignore_quiet_window: operator 2026-12-19 "Wall panel deploys don't need to respect quiet hours if basically
    # silent". Opt-in per run (--ignore-quiet-window); the default still honours the window. The push only saves
    # documents and installs/enables the plugin (no wake, reload or navigate), so it is silent.
    if not ignore_quiet_window and in_quiet_window(margin_min=PUSH_MARGIN_MIN):
        raise PushError(f"KS quiet window {QUIET[0]:%H:%M}-{QUIET[1]:%H:%M} (with a {PUSH_MARGIN_MIN} min margin): push not started")
    out = {}
    data = zip_path.read_bytes()
    h = hashlib.sha256(data).hexdigest()
    hf = (state_dir or zip_path.parent) / f".pushed_plugin_{panel}"
    have_v, enabled, have_sha = plugin_state(panel, _call)
    # the panel's own sha256 counts as well as the local hash file: a clean checkout has no hash file, and KS refuses
    # to reinstall the same bytes (400 "This package is already installed", 12-22)
    same_bytes = have_sha == h or (hf.exists() and hf.read_text().strip() == h)
    unchanged = same_bytes and have_v == version and enabled
    if force_plugin or not unchanged:
        if hf.exists():
            hf.unlink()  # forget the old hash first: a failure below must lead to a retry, not a skip
        _ok(_call("installPlugin", {"data": base64.b64encode(data).decode(), "trusted": True}, panel, check_window=False), "installPlugin")
        out["installPlugin"] = True
        _ok(_call("enablePlugin", {"id": PLUGIN_ID}, panel, check_window=False), "enablePlugin")
        out["enablePlugin"] = True
        hf.write_text(h)
    else:
        out["plugin"] = f"unchanged {version}, enabled"
    # 12-22: the panel listed ura-cards 0.4.4 as installed+enabled with kpi in its manifest, but kpi was missing from
    # dashboardPluginCards, so every kpi drew as a grey box with its type name. Reinstalling the same bytes is refused,
    # so "unchanged" said nothing about it. Check the card registry itself before saving any document.
    missing = sorted(set(registry_gaps(data, panel, _call)))
    if missing:
        raise PushError(f"panel card registry is missing {missing} although {PLUGIN_ID} {version} is installed and enabled; "
                        "no document saved. Installing any plugin package (a version bump) rebuilt it on 12-22")
    have = {d["id"] for d in _ok(_call("dashboardList", panel=panel, check_window=False), "dashboardList").get("data", [])}
    for d in docs:
        if d["id"] not in have:
            _ok(_call("dashboardCreate", {"title": d["title"]}, panel, check_window=False), f"dashboardCreate {d['id']}")
        _ok(_call("dashboardPut", {"doc": d}, panel, check_window=False), f"dashboardPut {d['id']}")
        out[f"dashboardPut {d['id']}"] = True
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
