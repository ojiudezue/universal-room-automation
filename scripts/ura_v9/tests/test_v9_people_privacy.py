"""People view: the person more-info dialog (zone, map, history) opens only for the owner (plan 5.2; review A C1)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pages  # noqa: E402
from resolve import Resolver  # noqa: E402


def _walk(o, gate=None):
    if isinstance(o, dict):
        if o.get("type") == "conditional":
            gate = o.get("conditions")
        yield o, gate
        for v in o.values():
            yield from _walk(v, gate)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v, gate)


def test_person_more_info_is_owner_only():
    users = [{"id": "o", "is_owner": True}, {"id": "kiosk"}, {"id": "guest"}]
    states = [{"entity_id": p[0], "state": "not_home", "attributes": {}} for p in pages.PERSONS]
    R = Resolver([], [], states, users)
    view = pages.people(R)
    opened = [(o, g) for o, g in _walk(view)
              if isinstance(o.get("tap_action"), dict) and str(o["tap_action"].get("entity", "")).startswith("person.")
              or isinstance(o.get("hold_action"), dict) and str(o["hold_action"].get("entity", "")).startswith("person.")]
    assert opened, "expected person tiles"
    for card, gate in opened:
        assert gate == [{"condition": "user", "users": ["o"]}], f"person more-info not owner-gated: {card.get('tap_action')} gate={gate}"
    # every non-owner account still gets a tile for each person (no blank slot)
    others = [g for _, g in _walk(view) if g and g[0].get("users") == ["kiosk", "guest"]]
    assert others
