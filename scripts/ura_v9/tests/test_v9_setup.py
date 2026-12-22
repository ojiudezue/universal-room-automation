"""DECISION-TRAINING-MODE-1 D5: the v9 Setup page, its conditional nav button and the hide / show controls.

Inputs are the scrubbed Madrone fixture plus the three D5 registry entries (Show-setup switch, decision-training
sensor; the Security armed-state sensor is already in the fixture) and their live-shaped states. The page's real
button-card JS runs in node, so the hero, the sections and the >= 75 % hide gate are checked as rendered.

  .venv-ha/bin/python -m pytest scripts/ura_v9/tests/test_v9_setup.py -q
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import generate  # noqa: E402

FX = HERE / "fixtures"
KEYS = ("entities", "entries", "states", "users", "opts", "devices", "areas")
SW = "switch.ura_coordinator_manager_show_setup_page"
DT = "sensor.ura_decision_training"
SA = "sensor.ura_security_coordinator_security_armed_state"
CM_DEV = "0a839889cb5ac3f42d2edc47ce2ab92a"


def _reg(eid, uid):
    return {"entity_id": eid, "platform": "universal_room_automation", "unique_id": uid, "device_id": CM_DEV,
            "disabled_by": None, "device_class": None, "original_device_class": None, "translation_key": None}


def _ins(decisions=None, rows=None, switch=True, sw_state="on"):
    d = json.loads((FX / "madrone_inputs.json").read_text())
    if switch:
        d["entities"].append(_reg(SW, "universal_room_automation_show_setup_page"))
        d["states"].append({"entity_id": SW, "state": sw_state, "attributes": {}})
    d["entities"].append(_reg(DT, "universal_room_automation_decision_training"))
    d["states"].append({"entity_id": DT, "state": "1", "attributes": {"decisions": decisions or {}}})
    for s in d["states"]:
        if s["entity_id"] == SA:
            s["attributes"]["garage_auto_open_setup"] = rows or {}
    return tuple(d.get(k, []) for k in KEYS), {s["entity_id"]: s for s in d["states"]}


def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _view(cfg, path):
    return next(v for v in cfg["views"] if v["path"] == path)


def _area(cfg, area):
    v = _view(cfg, "setup")
    return next(o for o in _walk(v) if (o.get("view_layout") or {}).get("grid-area") == area and "template" in o)


def _node(body, card, states):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    states = {k: v for k, v in states.items() if k in (SW, DT, SA)}
    js = ("const window={};const hass={config:{time_zone:'UTC'}};const variables=" + json.dumps(card["variables"])
          + ";const states=" + json.dumps(states) + ";const entity=null;process.stdout.write(String((function(){" + body + "})()));")
    return subprocess.run([node], input=js, capture_output=True, text=True, check=True).stdout


def _render(cfg, area, states):
    card = _area(cfg, area)
    body = cfg["button_card_templates"][card["template"][1]]["custom_fields"]["b"].strip()[3:-3]
    return _node(body, card, states)


def _hide_display(cfg, states):
    card = _area(cfg, "hide")
    tmpl = next(x["display"] for x in card["styles"]["card"] if "display" in x)
    return _node(tmpl.strip()[3:-3], card, states)


def _build(**kw):
    ins, states = _ins(**kw)
    cfg, R = generate.build_v9(ins, "madrone")
    assert not R.missing()
    return cfg, states


# Garage decision / setup rows, live-shaped (decision_calibration.result + security_garage_auto.setup_rows).
def _g(point=None, health="not_opted_in", steps=None, complete=None, moves=()):
    return {"garage_open": {"state": "operator_accepted" if point else "training", "point_t": point, "health": health,
                            "basis": "default" if point else None, "setup_steps": {"drive_in": steps or {}},
                            "setup_complete": complete, "refit_moves": list(moves)}}


def _row(name, status):
    return {"line": f"{name}: {'ready' if status == 'ready' else 'needs its car linked'}", "status": status, "reason": None}


# 7 static verdicts (all done/quiet) + garage items. 1 ready + 1 pending person, auto-open acting, guided fit open,
# house fit not started: 12 items, 9 done = 75 %.
AT_75 = dict(decisions=_g(0.8, "ok", {"oji": {"done": True}, "ezinne": {"done": False}}, False),
             rows={"oji": _row("Oji", "ready"), "ezinne": _row("Ezinne", "pending")})
# Same, auto-open not yet turned on: 8 of 12 = 66 %.
BELOW_75 = dict(decisions=_g(None, "not_opted_in"), rows={"oji": _row("Oji", "ready"), "ezinne": _row("Ezinne", "pending")})
ALL_DONE = dict(decisions=_g(0.82, "ok", {"oji": {"done": True}}, True), rows={"oji": _row("Oji", "ready")})


# ------------------------------------------------------------------ nav
def _rail_setup(cfg, path="home"):
    out = []
    for o in _walk(_view(cfg, path)["cards"][0]["cards"][0]):
        if o.get("type") == "conditional" and (o["card"].get("tap_action") or {}).get("navigation_path") == "/ura-v9/setup":
            out.append(o)
    return out


def _navs(o):
    return [x for x in _walk(o) if x.get("type") == "custom:button-card"
            and ((x.get("tap_action") or {}).get("navigation_path") or "").startswith("/ura-v9/")]


def test_nav_button_is_conditional_on_the_switch():
    cfg, _ = _build(**AT_75)
    grid = _view(cfg, "home")["cards"][0]["cards"]
    wall = grid[0]
    # wall rail: Setup is the LAST slot (after the exit button) and wrapped in the state condition
    last = wall["cards"][-1]
    assert last["type"] == "conditional"
    assert last["conditions"] == [{"condition": "state", "entity": SW, "state": "on"}]
    assert last["card"]["tap_action"]["navigation_path"] == "/ura-v9/setup"
    assert all(c.get("type") != "conditional" or c["conditions"][0].get("condition") == "user" for c in wall["cards"][:-1])
    # phone/tablet: one bar per switch state, so a hidden Setup leaves no empty slot
    bars = [c for c in grid[1:3] if c.get("type") == "conditional"]
    assert [b["conditions"] for b in bars] == [[{"condition": "state", "entity": SW, "state": "on"}],
                                              [{"condition": "state", "entity": SW, "state": "off"}]]
    on, off = (_navs(b["card"]) for b in bars)
    assert [c["tap_action"]["navigation_path"] for c in on][-1] == "/ura-v9/setup"
    assert "/ura-v9/setup" not in [c["tap_action"]["navigation_path"] for c in off]
    n_on, n_off = len(bars[0]["card"]["cards"]), len(bars[1]["card"]["cards"])
    assert n_on == n_off + 1
    assert f"width:calc(100vw / {n_off})" in json.dumps(bars[1]) and f"100vw / {n_on}" not in json.dumps(bars[1])
    assert all(b["view_layout"]["grid-area"] == "rail" for b in bars)


def test_single_or_odd_last_section_spans_full_width():
    cfg, st = _build(**AT_75)
    html = _render(cfg, "secs", st)
    assert re.search(r'data-sec="security" style="grid-column:1/-1;', html)
    dec = _g(None, "not_opted_in")
    dec["away_mode"] = {"point_t": None, "health": "not_opted_in"}
    cfg, st = _build(decisions=dec, rows={})
    html = _render(cfg, "secs", st)
    assert 'data-sec="security" style="border-radius' in html and 'data-sec="other" style="border-radius' in html


def test_no_setup_page_or_button_without_the_switch():
    cfg, _ = _build(switch=False, **AT_75)
    assert "setup" not in [v["path"] for v in cfg["views"]]
    assert "/ura-v9/setup" not in json.dumps(cfg)


def test_setup_view_exists_with_switch():
    cfg, _ = _build(**AT_75)
    assert _view(cfg, "setup")["title"] == "Setup"


# ------------------------------------------------------------------ sections
def test_sections_omitted_when_nothing_to_set_up():
    cfg, st = _build(**AT_75)
    html = _render(cfg, "secs", st)
    secs = re.findall(r'data-sec="(\w+)"', html)
    assert secs == ["security"]          # Rooms / House / Presence: all done or no training; Zones: no items
    assert "No training needed · 1" in html   # Perimeter alerts folds inside Security
    assert "Security <span" in html and "· 3</span>" in html   # count: 3 items still open in Security


def test_sections_follow_scope_order():
    dec = _g(None, "not_opted_in")
    dec["away_mode"] = {"point_t": None, "health": "not_opted_in"}
    cfg, st = _build(decisions=dec, rows={})
    secs = re.findall(r'data-sec="(\w+)"', _render(cfg, "secs", st))
    assert secs == ["security", "other"]


def test_rooms_section_hidden_and_lists_quiet_items_at_100():
    cfg, st = _build(**ALL_DONE)
    html = _render(cfg, "secs", st)
    assert "data-sec" not in html
    assert "What URA learned and checked" in html and "Lights on when dark" in html


# ------------------------------------------------------------------ hero + progress
def test_headline_at_100():
    cfg, st = _build(**ALL_DONE)
    html = _render(cfg, "hero", st)
    assert "URA is set up." in html
    assert ">set up<" in html and "%</span>" not in html   # the ring shows the check, not a percentage


def test_headline_below_100_is_not_set_up():
    cfg, st = _build(**AT_75)
    html = _render(cfg, "hero", st)
    assert "URA is set up." not in html
    assert "Garage auto-open is on. Confirm a few arrivals." in html
    assert ">75<" in html


@pytest.mark.parametrize("kw,headline", [
    (dict(decisions=_g(), rows={}), "Start with who drives."),
    (dict(decisions=_g(), rows={"oji": _row("Oji", "asks first")}), "Start with who drives."),
    (dict(decisions=_g(), rows={"oji": _row("Oji", "ready")}), "Drivers are linked. Turn on garage auto-open next."),
    (dict(decisions=_g(0.82, "drifting", {"oji": {"done": True}}, True), rows={"oji": _row("Oji", "ready")}),
     "Nearly done. The garage is fine-tuning itself."),
])
def test_hero_follows_prototype_states(kw, headline):
    cfg, st = _build(**kw)
    assert headline in _render(cfg, "hero", st)


# ------------------------------------------------------------------ hide / show
def test_hide_control_shows_at_75():
    cfg, st = _build(**AT_75)
    assert _hide_display(cfg, st) == "block"
    card = _area(cfg, "hide")
    assert card["tap_action"]["perform_action"] == "switch.turn_off"
    assert card["tap_action"]["target"] == {"entity_id": SW}


def test_hide_control_hidden_below_75():
    cfg, st = _build(**BELOW_75)
    assert ">66<" in _render(cfg, "hero", st)
    assert _hide_display(cfg, st) == "none"


def test_hide_control_shows_at_100():
    cfg, st = _build(**ALL_DONE)
    assert _hide_display(cfg, st) == "block"


def test_health_has_show_setup_row_while_off():
    cfg, _ = _build(**AT_75)
    hits = [o for o in _walk(_view(cfg, "health")) if o.get("type") == "conditional"
            and o["conditions"] == [{"condition": "state", "entity": SW, "state": "off"}] and o["card"].get("entity") == SW]
    assert len(hits) == 1
    assert hits[0]["card"]["entity"] == SW and hits[0]["card"]["variables"]["label"] == "Show setup page"
    cfg2, _ = _build(switch=False, **AT_75)
    assert SW not in json.dumps(_view(cfg2, "health"))
