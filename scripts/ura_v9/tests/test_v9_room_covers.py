"""v9 room page: garage doors, doors and gates are never in the one-tap blinds controls (review A1, v9 side)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rooms  # noqa: E402
from resolve import Resolver  # noqa: E402


def _page(covers_states):
    R = Resolver([], [], [{"entity_id": e, "state": "closed", "attributes": {"device_class": dc}} for e, dc in covers_states],
                 [{"id": "o", "is_owner": True}])
    e = dict(name="G", slug="g", occ="binary_sensor.g", lights=[], fans=[], covers=[c for c, _ in covers_states], hold_occ=None, hold_vac=None,
             manual=None, auto=None, climate=None, media=None, timeout=300, sleep=[None, None], adj=[], type="garage", zone="")
    return rooms.room_page(R, e, "o")


def _actions(v, eid):
    """Every action that targets eid (as entity or in entity_id)."""
    out = []
    for o in _walk(v):
        if isinstance(o, dict) and "action" in o:
            t = o.get("entity") or (o.get("target") or {}).get("entity_id")
            if t == eid or (isinstance(t, list) and eid in t) or (isinstance(t, str) and eid in t):
                out.append(o)
    return out


def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def test_garage_door_only_opens_its_dialog():
    v = _page([("cover.gd", "garage"), ("cover.sh", "shade")])
    acts = _actions(v, "cover.gd")
    assert acts and all(a["action"] == "more-info" for a in acts), acts
    s = json.dumps(v)
    # the blinds controls still act on the shade, and only on it
    assert "cover.close_cover" in s and all("cover.gd" not in json.dumps(a) for a in _actions(v, "cover.sh") if a["action"] == "perform-action")


def test_gate_and_door_classes_too():
    for dc in ("door", "gate"):
        acts = _actions(_page([("cover.x", dc)]), "cover.x")
        assert acts and all(a["action"] == "more-info" for a in acts), (dc, acts)


def test_blinds_unchanged_without_doors():
    s = json.dumps(_page([("cover.a", "shade"), ("cover.b", "blind")]))
    assert "cover.close_cover" in s and "cover.open_cover" in s


def _room(covers, cover_type="shade", feats=255, fans=()):
    st = [{"entity_id": c, "state": "closed", "attributes": {"device_class": "shade", "supported_features": feats, "current_tilt_position": 0}} for c in covers]
    st += [{"entity_id": f, "state": "off", "attributes": {"friendly_name": f.split(".")[1]}} for f in fans]
    R = Resolver([], [], st, [{"id": "o", "is_owner": True}])
    e = dict(name="M", slug="m", occ="binary_sensor.m", lights=[], fans=list(fans), covers=list(covers), hold_occ=None, hold_vac=None,
             manual=None, auto=None, climate=None, media=None, timeout=300, sleep=[None, None], adj=[], type="bedroom", zone="",
             cover_type=cover_type)
    return rooms.room_page(R, e, "o")


def test_tilt_room_offers_cells_and_up_down():
    """cover_type tilt + tilt-capable blinds: cells (tilt, URA's command) AND up/down; the quick button closes the cells."""
    s = json.dumps(_room(["cover.mb"], "tilt"))
    for svc in ("cover.open_cover_tilt", "cover.close_cover_tilt", "cover.open_cover", "cover.close_cover"):
        assert svc in s, svc
    quick = [a for a in _actions(_room(["cover.mb"], "tilt"), "cover.mb") if a.get("perform_action") == "cover.close_cover_tilt"]
    assert quick, "quick blinds button must close the cells in a tilt room"


def test_tilt_needs_tilt_support():
    """cover_type tilt but the blind cannot tilt (features without 16|32): plain up/down row only."""
    s = json.dumps(_room(["cover.x"], "tilt", feats=15))
    assert "cover.open_cover_tilt" not in s and "cover.close_cover_tilt" not in s and "cover.close_cover" in s


def test_shade_room_unchanged():
    s = json.dumps(_room(["cover.x"], "shade"))
    assert "cover.open_cover_tilt" not in s and "cover.close_cover_tilt" not in s


def test_both_fans_shown():
    v = _room([], fans=["fan.dreo", "fan.ceiling"])
    for f in ("fan.dreo", "fan.ceiling"):
        quick = [a for a in _actions(v, f) if a["action"] == "toggle"]
        rows_ = [o for o in _walk(v) if isinstance(o, dict) and o.get("entity") == f and (o.get("tap_action") or {}).get("action") == "toggle"]
        assert quick and rows_, (f, quick, rows_)   # a quick button AND its own control row
