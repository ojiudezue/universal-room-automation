"""Dimmer + colour light controls and dashboard-only room extras (operator 2026-12-19)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rooms  # noqa: E402
from native import emit  # noqa: E402
from resolve import Resolver  # noqa: E402

PILL_VER = "2026.12.5"
EXTRA = "light.polyfan_508s_rgb_light"


def _R(lights):
    """lights: {entity_id: supported_color_modes}."""
    states = [{"entity_id": x, "state": "on", "attributes": {"supported_color_modes": m, "brightness": 102, "rgb_color": [255, 0, 0]}}
              for x, m in lights.items()]
    return Resolver([], [], states, [{"id": "o", "is_owner": True}])


def _e(lights, name="G", extras=None):
    return dict(name=name, slug="g", occ="binary_sensor.g", lights=list(lights), fans=[], covers=[], hold_occ=None, hold_vac=None,
                manual=None, auto=None, climate=None, media=None, timeout=300, sleep=[None, None], adj=[], type="bedroom", zone="",
                extras=extras or [])


def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _sliders(v, eid):
    return [o for o in _walk(v) if o.get("type") == "tile" and o.get("entity") == eid
            and {"type": "light-brightness"} in (o.get("features") or [])]


def _swatches(v, eid):
    return [o for o in _walk(v) if o.get("type") == "custom:button-card" and o.get("entity") == eid
            and o.get("tap_action") == {"action": "more-info", "entity": eid} and "rgb_color" in json.dumps(o)]


def _row(v, eid):
    return [o for o in _walk(v) if o.get("type") == "custom:button-card" and o.get("entity") == eid and o.get("tap_action") == {"action": "toggle"}]


def test_light_kind_from_color_modes():
    R = _R({"light.a": ["onoff"], "light.b": ["brightness"], "light.c": ["color_temp"], "light.d": ["hs", "color_temp"], "light.e": ["rgbww"]})
    assert [rooms.light_kind(R, x) for x in ("light.a", "light.b", "light.c", "light.d", "light.e")] == ["onoff", "dim", "dim", "colour", "colour"]
    assert rooms.light_kind(R, "switch.x") == "onoff"


def test_dimmable_light_is_one_compact_tile():
    """Dimmable: one core tile, slider inline beside the name, tap toggles, hold more-info (12-19 visual review)."""
    v = rooms.room_page(_R({"light.d": ["brightness"]}), _e(["light.d"]), "o")
    sl = _sliders(v, "light.d")
    assert len(sl) == 1 and sl[0]["features_position"] == "inline" and sl[0]["vertical"] is False
    assert sl[0]["tap_action"] == {"action": "toggle"} and sl[0]["hold_action"] == {"action": "more-info"}
    assert not _row(v, "light.d") and not _swatches(v, "light.d")   # no separate row or swatch


def test_colour_light_compact_tile_hold_opens_colour_picker():
    v = rooms.room_page(_R({"light.c": ["hs"]}), _e(["light.c"]), "o")
    sl = _sliders(v, "light.c")
    assert len(sl) == 1 and sl[0]["hold_action"] == {"action": "more-info"} and sl[0]["features_position"] == "inline"


def test_onoff_light_unchanged():
    R = _R({"light.o": ["onoff"]})
    v = rooms.room_page(R, _e(["light.o"]), "o")
    assert not _sliders(v, "light.o") and not _swatches(v, "light.o")
    assert _row(v, "light.o") == [rooms.ctl_row("light.o", "Light", "light")]


def test_native_pill_slider_for_dimmable_switch_for_onoff():
    e = dict(_e(["light.d", "light.c", "light.o"]), light_names=["D", "C", "O"], light_kinds=["dim", "colour", "onoff"], popup="#room-g",
             v9_path="/x", t=None, h=None, tov=None, off=None, egress=None, motion=None, presence=None, cam=None, nxt=None, tmin=None, tmax=None,
             fan_names=[], cover_names=[], cover_is_door=[])
    pills = {c["entity"]: c for c in emit.room_popup(e, PILL_VER)["cards"] if c.get("type") == "pill"}
    assert pills["light.d"]["button_type"] == "slider" and "hold_action" not in pills["light.d"]
    assert pills["light.c"]["button_type"] == "slider" and pills["light.c"]["hold_action"] == {"action": "more-info", "entity": "light.c"}
    assert pills["light.o"]["button_type"] == "switch"


def _master_R():
    states = [{"entity_id": "light.m1", "state": "off", "attributes": {"supported_color_modes": ["onoff"]}},
              {"entity_id": EXTRA, "state": "on", "attributes": {"supported_color_modes": ["rgb"], "rgb_color": [0, 0, 255]}}]
    entries = [{"entry_id": "m", "domain": "universal_room_automation", "title": "Master Bedroom",
                "data": {"entry_type": "room", "room_name": "Master Bedroom", "lights": ["light.m1"]}, "options": {}}]
    return Resolver([], entries, states, [{"id": "o", "is_owner": True}])


def test_master_bedroom_extra_in_page_and_popup_not_in_lights():
    R = _master_R()
    r = {"entry_id": "m", "title": "Master Bedroom", "type": "bedroom", "zone": "Master Suite", "cfg": {"lights": ["light.m1"]}}
    e = rooms.room_ents(R, r)
    assert e["lights"] == ["light.m1"]
    assert e["extras"] == [{"entity": EXTRA, "label": "LEDs"}]
    v = rooms.room_page(R, e, "o")
    assert _sliders(v, EXTRA) and "LEDs" in json.dumps(v)   # compact colour tile (12-19 visual review)
    ne = dict(e, light_names=["Light"], light_kinds=["onoff"], extras=[dict(e["extras"][0], kind="colour")], popup="#room-x", v9_path="/x",
              fan_names=[], cover_names=[], cover_is_door=[], egress=None)
    pop = emit.room_popup(ne, PILL_VER)
    pills = {c["entity"]: c for c in pop["cards"] if c.get("type") == "pill"}
    assert pills[EXTRA]["name"] == "LEDs" and pills[EXTRA]["button_type"] == "slider"
    assert EXTRA not in json.dumps(pop["cards"][0]["lights"])   # the room card's light count list


def test_extra_skipped_when_missing():
    R = Resolver([], [], [], [{"id": "o", "is_owner": True}])
    r = {"entry_id": "m", "title": "Master Bedroom", "type": "bedroom", "zone": "", "cfg": {}}
    assert rooms.room_ents(R, r)["extras"] == []


def test_rows_cap_is_seven():
    lights = {f"light.l{i}": ["onoff"] for i in range(3)}
    e = dict(_e(list(lights)), fans=["fan.a", "fan.b"], auto="switch.auto",
             extras=[{"entity": "light.x", "label": "X"}], covers=["cover.s"])
    R = _R(lights)
    v = rooms.room_page(R, e, "o")
    stacks = [o for o in _walk(v) if o.get("type") == "vertical-stack" and o.get("card_mod") == {"style": "#root { gap: 6px; }"}]
    assert len(stacks[0]["cards"]) == 7
