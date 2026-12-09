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
