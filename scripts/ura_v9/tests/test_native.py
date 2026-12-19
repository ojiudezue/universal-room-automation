"""KS native target + release matrix (PLANNING_ks_native_dashboard.md D1, D3, D5, §16).

Runs on the committed generator outputs (scripts/ura_v9/out/native/*, written by `generate.py`), no HA needed:
  .venv-ha/bin/python -m pytest scripts/ura_v9/tests -q
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
V9 = HERE.parent
sys.path.insert(0, str(V9))

import model  # noqa: E402
from native import cards as C  # noqa: E402
from native import caps, emit, plugin  # noqa: E402

OUT = V9 / "out" / "native"
DOC = json.loads((OUT / "ura-wall.master.json").read_text())
PROBE = json.loads((OUT / "ura-wall-probe.json").read_text())
REF = json.loads((OUT / "v9_ref.json").read_text())
FILES = plugin.files(model.NATIVE_TO_V9, emit.HA_BASE)
MATRIX = yaml.safe_load((V9 / "release_matrix.yaml").read_text())
SPECS = C.card_specs(model.NATIVE_TO_V9, emit.HA_BASE)


def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)


def all_cards(doc):
    for v in doc["views"]:
        for s in v["sections"]:
            for c in s["cards"]:
                yield c
                for cc in c.get("cards", []):  # popup contents
                    yield cc
    for d in doc.get("docks", []):
        yield from d["cards"]


# ------------------------------------------------------------------ D1 plugin limits
def test_card_json_under_64kb():
    for name, body in FILES.items():
        if name.startswith("assets/cards/") or name.startswith("assets/skins/"):
            assert len(body.encode()) <= 64 * 1024, name


def test_plugin_card_count_le_16():
    m = json.loads(FILES["kiosk-satellite-plugin.json"])
    assert 1 <= len(m["dashboard"]["cards"]) <= 16
    assert len({c["key"] for c in m["dashboard"]["cards"]}) == len(m["dashboard"]["cards"])
    assert all(re.fullmatch(r"[a-z][a-z0-9-]*", c["key"]) for c in m["dashboard"]["cards"])
    assert all(len(c["name"]) <= 40 and len(c.get("description", "")) <= 120 for c in m["dashboard"]["cards"])
    assert all(len(c.get("settings", [])) <= 24 for c in m["dashboard"]["cards"])


def test_every_text_block_has_max_lines():
    for key, _, tmpl in SPECS:
        for b in walk(tmpl):
            if b.get("type") == "text":
                assert isinstance(b.get("max_lines"), int) and b["max_lines"] >= 1, (key, b.get("text"))
                assert isinstance(b.get("size"), str) and "size." in b["size"], (key, b.get("text"), "size must come from size.*")


def test_no_jinja_in_templates():
    for key, _, tmpl in SPECS:
        assert "{{" not in json.dumps(tmpl), key


def test_doc_uses_only_known_plugin_cards():
    keys = {k for k, _, _ in SPECS}
    for c in all_cards(DOC):
        t = c["type"]
        if t.startswith("plugin:"):
            assert t.split("/", 1)[0] == f"plugin:{C.PLUGIN_ID}" and t.split("/", 1)[1] in keys, t


def test_settings_keys_not_reserved():
    reserved = {"type", "grid_options", "visibility", "tap_action", "hold_action", "double_tap_action", "view_layout", "layout_options", "background_color"}
    for key, m, _ in SPECS:
        for s in m.get("settings", []):
            assert s["key"] not in reserved and re.fullmatch(r"[a-z0-9_]+", s["key"]), (key, s["key"])


# ------------------------------------------------------------------ D3 navigation maps
def _urls(doc):
    for b in walk(doc):
        if b.get("action") == "url":
            yield b["url_path"]


def test_hold_urls_match_v9_paths():
    paths = set(REF["paths"])
    seen = 0
    for u in _urls(DOC):
        assert u.startswith(emit.HA_BASE + "/ura-v9/"), u
        assert u.split("/ura-v9/", 1)[1] in paths, u
        seen += 1
    assert seen > 50  # every room and zone card carries one
    for v9 in model.NATIVE_TO_V9.values():
        assert v9 in paths


def test_ha_exit_maps_every_native_view():
    exit_tmpl = next(t for k, _, t in SPECS if k == "ha-exit")
    expr = exit_tmpl["tap"]["url_path"]
    for v in DOC["views"]:
        assert f"view.path == '{v['path']}'" in expr, v["path"]


def test_v9_to_native_map_total():
    views = {v["path"] for v in DOC["views"]}
    for p in REF["paths"]:
        assert model.v9_to_native(p) in views, p
    assert model.v9_to_native("no-such-page") == "home"


def test_room_tap_falls_back_without_popup():
    e = {"occ": "binary_sensor.x_occupied", "name": "X", "t": None, "h": None, "tov": None, "timeout": 300, "auto": None, "off": None,
         "egress": None, "egress_cfg": False, "lights": [], "v9_path": "/ura-v9/room-x", "popup": "#room-x"}
    assert emit.room_card(e, ver="2026.12.4")["tap_action"]["action"] == "url"
    assert emit.room_card(e, ver="2026.12.5")["tap_action"] == {"action": "navigate", "navigation_path": "#room-x"}


def test_caps_has():
    assert caps.has("popup", "2026.12.5") and not caps.has("popup", "2026.12.4")
    assert not caps.has("list_sort", "2099.1.1")
    with pytest.raises(KeyError):
        caps.has("nope", "2026.12.5")


# ------------------------------------------------------------------ D5 drift guard
EXPR_RE = re.compile(r"""(?:state|attr|entity|active|name|icon|text)\(\s*["']([a-z_]+\.[a-z0-9_]+)["']""")
JINJA_RE = re.compile(r"""(?:states|state_attr|is_state)\(\s*'([a-z_]+\.[a-z0-9_]+)'""")
EID_RE = re.compile(r"[a-z_]+\.[a-z0-9_]+")
ENTITY_KEYS = {"entity", "temp", "hum", "timeout_override", "auto", "offline", "egress", "motion", "presence", "cam", "next", "tmin", "tmax",
               "select", "rooms", "inside", "weather", "nm", "gen", "anom", "strategy", "tou", "sub_entity", "range", "charge", "fuel", "status",
               "pv", "l1", "l2", "soc", "battery", "net", "grid", "preset", "open", "mode", "hvac"}


def native_entities(doc):
    ids = set()
    for b in walk(doc):
        for k, v in b.items():
            if k in ENTITY_KEYS and isinstance(v, str) and EID_RE.fullmatch(v):
                ids.add(v)
            if k == "entity_id":
                ids.update([v] if isinstance(v, str) else v)
            if isinstance(v, str):
                ids.update(EXPR_RE.findall(v))
                ids.update(JINJA_RE.findall(v))
    return ids


def test_native_entities_subset_of_v9():
    ids = native_entities(DOC) | native_entities(PROBE)
    assert len(ids) > 200
    extra = sorted(ids - set(REF["entities"]))
    assert not extra, extra


def test_drift_guard_catches_typo_in_jinja():
    bad = json.loads(json.dumps(DOC))
    bad["views"][0]["sections"][0]["cards"].append({"type": "markdown", "content": "{{ states('sensor.ura_presence_coordinator_presense_house_state') }}"})
    assert "sensor.ura_presence_coordinator_presense_house_state" in native_entities(bad) - set(REF["entities"])


def test_drift_guard_catches_typo_in_expression():
    bad = json.loads(json.dumps(DOC))
    bad["views"][0]["sections"][0]["cards"].append({"type": "x", "name": "=state(\"sensor.not_a_real_entity\")"})
    assert "sensor.not_a_real_entity" in native_entities(bad) - set(REF["entities"])


# ------------------------------------------------------------------ §16 release matrix
STATUSES = {"full", "summary", "link", "none"}
BLOCKERS = {"list_sort", "list_filter", "chart_card", "history_access", "per_user_condition", "html_card", "popup_page_depth", "design"}


def _status(cell):
    return cell if isinstance(cell, str) else cell["status"]


def test_release_matrix_complete():
    feats = MATRIX["features"]
    targets = MATRIX["targets"]
    assert targets == ["native", "desktop", "tablet", "phone"]
    assert re.fullmatch(r"\d{4}\.\d+\.\d+", MATRIX["ks_version_seen"])
    for k, row in feats.items():
        assert row["page"] in model.PAGES, k
        for t in targets:
            assert t in row, (k, t)
            s = _status(row[t])
            assert s in STATUSES, (k, t, s)
            if s != "full":
                assert isinstance(row[t], dict) and row[t].get("why"), (k, t, "non-full needs why")
            if t == "native" and s != "full":
                assert row[t].get("blocked_on") in BLOCKERS, (k, row[t].get("blocked_on"))
    # model pages <-> matrix rows, both directions
    model_feats = {f for fs in model.PAGES.values() for f in fs}
    assert model_feats == set(feats), (model_feats ^ set(feats))
    # every v9 page maps to a matrix row; every native view maps to rows
    pages = {row["page"] for row in feats.values()}
    for p in REF["paths"]:
        assert model.v9_page(p) in pages, p
    nv = MATRIX["native_views"]
    assert set(nv) == {v["path"] for v in DOC["views"]}
    for view, fs in nv.items():
        for f in fs:
            assert f in feats and _status(feats[f]["native"]) != "none", (view, f)
    # a native `none` row must not be carried by a native view
    carried = {f for fs in nv.values() for f in fs}
    for k, row in feats.items():
        if _status(row["native"]) in ("full", "summary"):
            assert k in carried, f"{k} is {_status(row['native'])} on native but no native view carries it"
    non_full = [k for k, r in feats.items() if _status(r["native"]) != "full"]
    print(f"\nrelease matrix: {len(non_full)} of {len(feats)} native rows not full: " + ", ".join(non_full))


def test_tilt_room_popup_has_cells_and_up_down():
    """Tilt rooms (e['tilt_blinds']): the room popup carries Open/Close cells (tilt) and Up/Down for those blinds (operator 12-19)."""
    from native import emit
    e = dict(name="M", popup="#room-m", occ="binary_sensor.m", lights=[], light_names=[], fans=[], fan_names=[],
             covers=["cover.mb"], cover_names=["Blind"], cover_is_door=[False], tilt_blinds=["cover.mb"],
             auto=None, hold_occ=None, hold_vac=None, manual=None, t=None, h=None, v9_path="/ura-v9/room-m",
             tov=None, tmo=None, cam=None, egress=None, motion=None, presence=None, nxt=None, off=None, timeout=300, tmin=None, tmax=None,
             who=None, tsm=None, hocc=None, hmax=None, media=None, slug="m", type="bedroom", zone="", primary=True)
    s = json.dumps(emit.room_popup(e, "2026.12.5"))
    for svc in ("cover.open_cover_tilt", "cover.close_cover_tilt", "cover.open_cover", "cover.close_cover"):
        assert svc in s, svc
    e2 = dict(e, tilt_blinds=[])
    assert "cover.open_cover_tilt" not in json.dumps(emit.room_popup(e2, "2026.12.5"))
