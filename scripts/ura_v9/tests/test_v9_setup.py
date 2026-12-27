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
OWNER = next(u["id"] for u in json.loads((FX / "madrone_inputs.json").read_text())["users"] if u.get("is_owner"))
MEMBERS = sorted(u["id"] for u in json.loads((FX / "madrone_inputs.json").read_text())["users"]
                 if not u.get("system_generated") and not u.get("is_owner"))
WHO = {"condition": "user", "users": [OWNER]}


def _reg(eid, uid):
    return {"entity_id": eid, "platform": "universal_room_automation", "unique_id": uid, "device_id": CM_DEV,
            "disabled_by": None, "device_class": None, "original_device_class": None, "translation_key": None}


def _ins(decisions=None, rows=None, switch=True, sw_state="on", house="madrone", dt_state="1", dt_attr=True, sa_attr=True,
         drop_rooms=(), base=None, undo=False):
    d = json.loads((FX / f"{house}_inputs.json").read_text()) if base is None else base
    if switch:
        d["entities"].append(_reg(SW, "universal_room_automation_show_setup_page"))
        d["states"].append({"entity_id": SW, "state": sw_state, "attributes": {}})
    if dt_state is not None:
        d["entities"].append(_reg(DT, "universal_room_automation_decision_training"))
        d["states"].append({"entity_id": DT, "state": dt_state, "attributes": {"decisions": decisions or {}} if dt_attr else {}})
    for s in d["states"]:
        if s["entity_id"] == SA and sa_attr:
            s["attributes"]["garage_auto_open_setup"] = rows or {}
    if undo:
        d["entities"].append(_reg("button.ura_training_garage_open_undo", "universal_room_automation_training_garage_open_undo"))
    if drop_rooms:
        d["entries"] = [e for e in d["entries"] if e.get("title") not in drop_rooms]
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
    for o in _walk(v):
        if (o.get("view_layout") or {}).get("grid-area") == area:
            return o["card"] if o.get("type") == "conditional" else o
    raise AssertionError(area)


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
    cfg, R = generate.build_v9(ins, kw.get("house", "madrone"))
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
    assert last["conditions"] == [{"condition": "state", "entity": SW, "state": "on"}, {"condition": "user", "users": [OWNER]}]
    assert last["card"]["tap_action"]["navigation_path"] == "/ura-v9/setup"
    assert all(c.get("type") != "conditional" or c["conditions"][0].get("condition") == "user" for c in wall["cards"][:-1])
    # phone/tablet: one bar per switch state, so a hidden Setup leaves no empty slot
    bars = [c for c in grid[1:3] if c.get("type") == "conditional"]
    assert [b["conditions"] for b in bars] == [[{"condition": "state", "entity": SW, "state": "on"}, WHO],
                                              [{"condition": "state", "entity": SW, "state_not": "on"}, WHO]]
    sc = [c for c in bars[0]["card"]["cards"] if c.get("type") == "conditional"
          and c["card"].get("tap_action", {}).get("navigation_path") == "/ura-v9/setup"]
    assert len(sc) == 1 and sc[0]["conditions"] == [{"condition": "user", "users": [OWNER]}]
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


# ------------------------------------------------------------------ review fix-up (B HIGH, A MEDIUM/LOW)
def _cond_true(c, state):
    """HA conditional-card state condition, as the frontend evaluates it."""
    if "state" in c:
        return state == c["state"]
    return state != c["state_not"]


@pytest.mark.parametrize("state", ["on", "off", "unavailable", "unknown"])
@pytest.mark.parametrize("user", ["owner", "member"])
def test_exactly_one_phone_bar_for_every_switch_state(state, user):
    cfg, _ = _build(**AT_75)
    grid = _view(cfg, "home")["cards"][0]["cards"]
    bars = [c for c in grid if c.get("type") == "conditional" and (c.get("view_layout") or {}).get("grid-area") == "rail"]
    assert len(bars) == 3
    uid = OWNER if user == "owner" else MEMBERS[0]

    def met(c):
        return uid in c["users"] if c["condition"] == "user" else _cond_true(c, state)
    shown = [b for b in bars if all(met(c) for c in b["conditions"])]
    assert len(shown) == 1
    has_setup = "/ura-v9/setup" in json.dumps(shown[0])
    assert has_setup is (state == "on" and user == "owner")
    # members never get the admin tabs, so their bar has no hidden (empty) slots
    if user == "member":
        assert "/ura-v9/health" not in json.dumps(shown[0])
        assert not [c for c in shown[0]["card"]["cards"] if c.get("type") == "conditional"]


def test_second_admin_sees_health_and_setup():
    """Wigton 12-27: Oji is an HA admin but not the owner and lost both tabs. Every admin gets them."""
    ins, _ = _ins(**AT_75)
    second = MEMBERS[0]
    for u in ins[3]:
        if u["id"] == second:
            u["group_ids"] = ["system-admin"]
    cfg, _ = generate.build_v9(ins, "madrone")
    wall = _view(cfg, "home")["cards"][0]["cards"][0]
    gated = [c for c in wall["cards"] if c.get("type") == "conditional"]
    assert gated and all({"condition": "user", "users": [OWNER, second]} in c["conditions"] for c in gated)
    others = [m for m in MEMBERS if m != second]
    grid = _view(cfg, "home")["cards"][0]["cards"]
    member_bar = [c for c in grid if c.get("type") == "conditional" and c["conditions"] == [{"condition": "user", "users": others}]]
    assert len(member_bar) == 1


def test_no_members_means_no_audience_condition():
    ins, _ = _ins(**AT_75)
    ins = (ins[0], ins[1], ins[2], [u for u in ins[3] if u.get("is_owner") or u.get("system_generated")]) + tuple(ins[4:])
    cfg, _ = generate.build_v9(ins, "madrone")
    grid = _view(cfg, "home")["cards"][0]["cards"]
    bars = [c for c in grid if c.get("type") == "conditional" and (c.get("view_layout") or {}).get("grid-area") == "rail"]
    assert [b["conditions"] for b in bars] == [[{"condition": "state", "entity": SW, "state": "on"}],
                                              [{"condition": "state", "entity": SW, "state_not": "on"}]]


@pytest.mark.parametrize("kw", [dict(dt_state="unavailable"), dict(dt_state="unknown"), dict(dt_state=None), dict(dt_attr=False),
                                dict(sa_attr=False, decisions=_g(), rows=None)])
def test_data_unavailable_is_not_set_up(kw):
    cfg, st = _build(**dict(dict(decisions=_g(0.82, "ok", {"oji": {"done": True}}, True), rows={"oji": _row("Oji", "ready")}), **kw))
    html = _render(cfg, "hero", st)
    assert "Setup data unavailable." in html
    assert "URA is set up." not in html and "%</span>" not in html and "No one is on the garage list" not in html
    assert _hide_display(cfg, st) == "none"
    assert _render(cfg, "secs", st) == _render(cfg, "secs", st) and "data-sec" not in _render(cfg, "secs", st)


def test_room_rows_need_the_room():
    cfg, st = _build(**ALL_DONE)
    assert "Study A entry lights" in _render(cfg, "secs", st)
    cfg, st = _build(drop_rooms=("Study A",), **ALL_DONE)
    html = _render(cfg, "secs", st)
    assert "Study A entry lights" not in html and "Master Closet light level" in html


def test_lights_rows_carry_the_audited_figures():
    cfg, st = _build(**ALL_DONE)
    html = _render(cfg, "secs", st)
    assert "2 of 273 turn-ons were undone" in html     # AUDIT_lights_on_darkness_s0.md
    assert "0.7% turned back on within 2 minutes" in html   # AUDIT_training_candidates.md R2


def test_wigton_charger_house_has_nothing_to_set_up():
    cfg, st = _build(house="wigton", decisions={}, rows={})
    assert "setup" in [v["path"] for v in cfg["views"]]
    html = _render(cfg, "hero", st)
    assert "Nothing to set up at this house yet." in html and "URA is set up." not in html
    secs = _render(cfg, "secs", st)
    for t in ("Lights on when dark", "Study A", "Perimeter alerts", "Away mode", "99.3%"):
        assert t not in html + secs
    assert _hide_display(cfg, st) == "none"


def test_hide_and_undo_are_owner_only():
    v = _view(_build(**AT_75)[0], "setup")
    hide = next(o for o in _walk(v) if o.get("type") == "conditional" and (o.get("view_layout") or {}).get("grid-area") == "hide")
    assert hide["conditions"] == [{"condition": "user", "users": [OWNER]}]
    v = _view(_build(undo=True, **AT_75)[0], "setup")
    u = [o for o in _walk(v) if o.get("type") == "conditional" and "button.ura_training_garage_open_undo" in json.dumps(o)]
    assert u and u[-1]["conditions"] == [{"condition": "user", "users": [OWNER]}]
    assert u[-1]["card"]["tap_action"]["target"] == {"entity_id": "button.ura_training_garage_open_undo"}


def test_null_point_never_prints_null():
    cfg, st = _build(decisions=_g("x", "ok", {"oji": {"done": True}}, True), rows={"oji": _row("Oji", "ready")})
    assert "null" not in _render(cfg, "secs", st) and "NaN" not in _render(cfg, "secs", st)


def test_set_up_headline_has_no_dead_button():
    cfg, st = _build(**ALL_DONE)
    assert "Review what was learned" not in _render(cfg, "hero", st)
