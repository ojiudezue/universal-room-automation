"""MEMORY-ALLOWLIST-MADRONE-ONLY-1: baseline rooms resolve against this
house's URA room config entries.

Oracles are hardcoded literals (the five Madrone slugs, cap 5).
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.universal_room_automation import memory_baseline as mb
from custom_components.universal_room_automation import room_entities as re_mod

DOMAIN = "universal_room_automation"
MADRONE = ("study_a", "study_b", "master_bedroom", "jaya_bedroom", "living_room")


def _entry(eid, name, temp=True, hum=True, in_options=False):
    cfg = {"room_name": name}
    if temp:
        cfg["temperature_sensor"] = f"sensor.{eid}_t"
    if hum:
        cfg["humidity_sensor"] = f"sensor.{eid}_h"
    data = {"entry_type": "room"}
    opts = {}
    (opts if in_options else data).update(cfg)
    return SimpleNamespace(entry_id=eid, data=data, options=opts)


def _hass(entries):
    hass = MagicMock()
    hass.config_entries.async_entries = lambda _d=None: list(entries)
    return hass


MADRONE_ENTRIES = [
    # Deliberately not in allowlist order, plus extra rooms with sensors.
    _entry("e_office", "Office"),
    _entry("e_lr", "Living Room", temp=False, hum=False),
    _entry("e_jaya", "Jaya Bedroom"),
    _entry("e_sa", "Study A"),
    _entry("e_mb", "Master Bedroom"),
    _entry("e_sb", "Study B"),
    _entry("e_kitchen", "Kitchen"),
]

WIGTON_ENTRIES = [
    _entry("w1", "Hall", temp=True, hum=False),
    _entry("w2", "Lounge"),
    _entry("w3", "Bedroom One", in_options=True),
    _entry("w4", "Garage", temp=False, hum=True),
    _entry("w5", "Bedroom Two"),
    _entry("w6", "Bedroom Three"),
    _entry("w7", "Snug"),
    _entry("w8", "Attic"),
]


def test_all_five_present_is_exactly_the_allowlist_in_order():
    rooms = mb.resolve_baseline_rooms(_hass(MADRONE_ENTRIES))
    assert rooms == MADRONE  # same five, same order; extras never added


def test_none_present_fills_from_rooms_with_both_sensors_capped_at_5():
    rooms = mb.resolve_baseline_rooms(_hass(WIGTON_ENTRIES))
    assert rooms == ("lounge", "bedroom_one", "bedroom_two",
                     "bedroom_three", "snug")


def test_mixed_keeps_present_names_then_fills():
    entries = [
        _entry("x1", "Kitchen"),
        _entry("x2", "Study B", temp=False, hum=False),
        _entry("x3", "Den", temp=True, hum=False),
        _entry("x4", "Living Room"),
    ]
    rooms = mb.resolve_baseline_rooms(_hass(entries))
    assert rooms == ("study_b", "living_room", "kitchen")


def test_ambiguous_slug_is_skipped():
    entries = [_entry("a", "Study A"), _entry("b", "Study-A"),
               _entry("c", "Lounge")]
    assert mb.resolve_baseline_rooms(_hass(entries)) == ("lounge",)


def test_zero_rooms_qualify_is_empty():
    entries = [_entry("z1", "Hall", hum=False), _entry("z2", "Porch", temp=False)]
    assert mb.resolve_baseline_rooms(_hass(entries)) == ()
    assert mb.resolve_baseline_rooms(_hass([])) == ()


# --- enclosing-method anchors: async_fold_samples -------------------------


class _DB:
    def __init__(self):
        self.calls = []

    async def upsert_memory_baseline(self, node, metric, value, cap):
        self.calls.append(node)


def _fold(entries, monkeypatch):
    hass = _hass(entries)
    db = _DB()
    hass.data = {DOMAIN: {"database": db}}
    state = MagicMock()
    state.state = "21.5"
    hass.states.get = lambda eid: state if eid else None
    reg = MagicMock()
    reg.async_get_entity_id = lambda d, p, uid: f"{d}.{uid}"
    monkeypatch.setattr(re_mod, "_registry", lambda _h: reg)
    re_mod.reset_counters()
    n = asyncio.new_event_loop().run_until_complete(mb.async_fold_samples(hass))
    return n, db, hass


def test_fold_wigton_never_looks_up_missing_allowlist_names(monkeypatch):
    n, db, hass = _fold(WIGTON_ENTRIES, monkeypatch)
    misses = dict(re_mod.room_entity_resolve_misses)
    assert not [k for k in misses if k[0].startswith("slug:")], misses
    assert sorted(set(db.calls)) == sorted(
        ["room:lounge", "room:bedroom_one", "room:bedroom_two",
         "room:bedroom_three", "room:snug"])
    assert n == 10  # 5 rooms x temperature+humidity (occupied state not on/off)
    assert hass.data[DOMAIN]["memory_baseline_stats"]["rooms"] == [
        "lounge", "bedroom_one", "bedroom_two", "bedroom_three", "snug"]


def test_fold_madrone_folds_exactly_the_five(monkeypatch):
    n, db, _h = _fold(MADRONE_ENTRIES, monkeypatch)
    assert list(dict.fromkeys(db.calls)) == [f"room:{s}" for s in MADRONE]
    assert not re_mod.room_entity_resolve_misses


def test_fold_zero_qualifying_rooms_no_lookups_no_miss(monkeypatch):
    n, db, _h = _fold([_entry("z1", "Hall", hum=False)], monkeypatch)
    assert n == 0
    assert db.calls == []
    assert not re_mod.room_entity_resolve_misses
    re_mod.reset_counters()
