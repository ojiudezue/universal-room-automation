"""CROSSING-LEDGER-HOLDERS-VISIBLE-1 (D2c) + the D1 accessor
``CrossingVisionShadow.ledger_diagnostics`` (PLANNING_census_vision_
comparison_and_ledger_availability.md).

Same REAL rig as test_crossing_ledger_wiring (real HA core, real producer,
real ledger). The ledger is made known through the REAL census_tick + eval
tick. Oracles are literals.
"""
from __future__ import annotations

from collections import Counter
from types import SimpleNamespace

import pytest

from test_crossing_ledger_wiring import make_known
from test_crossing_vision_shadow import hass, mods, rig  # noqa: F401 — fixtures


def test_ledger_diagnostics_unknown_at_boot(rig):  # noqa: F811
    d = rig.cv.ledger_diagnostics()
    assert d == {"state": "unknown", "L": None, "L_raw": None, "R": None,
                 "unknown_reason": "boot", "last_anchor": None,
                 "last_anchor_kind": None, "known_kind": None, "holders": []}


@pytest.mark.asyncio
async def test_ledger_diagnostics_known(rig):  # noqa: F811
    await make_known(rig, R=2)
    d = rig.cv.ledger_diagnostics()
    assert (d["state"], d["L"], d["L_raw"], d["R"], d["unknown_reason"],
            d["last_anchor_kind"], d["known_kind"]) == (
                "known", 2, 2, 2, None, "empty", "empty")
    assert isinstance(d["last_anchor"], str) and d["last_anchor"].endswith("+00:00")
    d["L"] = 99  # a copy: mutating it changes nothing in the producer
    assert rig.cv.ledger_diagnostics()["L"] == 2


@pytest.mark.asyncio
async def test_ledger_diagnostics_known_kind_only_while_known(rig):  # noqa: F811
    await make_known(rig, R=1)
    rig.cv._ledger.set_unknown("switch_off")
    d = rig.cv.ledger_diagnostics()
    assert (d["state"], d["unknown_reason"], d["last_anchor_kind"], d["known_kind"],
            d["L"]) == ("unknown", "switch_off", "empty", None, None)


@pytest.mark.asyncio
async def test_ledger_diagnostics_never_raises(rig):  # noqa: F811
    rig.cv._ledger = SimpleNamespace()  # every attribute read raises
    assert rig.cv.ledger_diagnostics() == {}
    rig.cv._ledger = None
    assert rig.cv.ledger_diagnostics() == {}


def test_holders_sorted_set_not_ranking(rig):  # noqa: F811
    """Top 5 by the anchor-zero ranking (dead first, then count), published
    as a SORTED set so the value changes only when the set does."""
    rig.cv._holder_counts = Counter({
        "binary_sensor.z": 50, "binary_sensor.y": 40, "binary_sensor.c": 30,
        "binary_sensor.b": 20, "binary_sensor.a": 10, "binary_sensor.q": 5,
        "binary_sensor.dead": 1,
    })
    rig.cv._holder_dead = {"binary_sensor.dead"}
    holders = rig.cv.ledger_diagnostics()["holders"]
    assert holders == ["binary_sensor.b", "binary_sensor.c", "binary_sensor.dead",
                       "binary_sensor.y", "binary_sensor.z"]
    # The same top-5 also bounds the anchor-zero page text (dead first).
    assert rig.cv._holders_text() == (
        "binary_sensor.dead (dead), binary_sensor.z, binary_sensor.y, "
        "binary_sensor.c, binary_sensor.b")
    diag = rig.cv.diag_status()["crossing_ledger"]
    assert diag["holders"] == holders
    assert diag["last_anchor_kind"] is None and diag["known_kind"] is None


def test_holders_shown_knob_bounds_both_slices(rig, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rig.C, "CROSSING_VISION_LEDGER_HOLDERS_SHOWN", 2)
    rig.cv._holder_counts = Counter({"binary_sensor.a": 3, "binary_sensor.b": 2,
                                     "binary_sensor.c": 1})
    rig.cv._ledger._held_last = ("binary_sensor.x", "binary_sensor.y", "binary_sensor.z")
    assert rig.cv.ledger_diagnostics()["holders"] == ["binary_sensor.a", "binary_sensor.b"]
    assert rig.cv.diag_status()["crossing_ledger"]["held"] == [
        "binary_sensor.x", "binary_sensor.y"]
    assert rig.cv._holders_text() == "binary_sensor.a, binary_sensor.b"


def _people_around(rig):
    # The producer lives under its hass.data key (as async_setup_crossing_
    # vision stores it); the rig builds it directly.
    rig.hass.data.setdefault(rig.C.DOMAIN, {})[rig.C.CROSSING_VISION_HASS_KEY] = rig.cv
    s = rig.mods.sensor
    entry = SimpleNamespace(entry_id="integ", data={}, options={})
    return s.URACensusPeopleAroundSensor(rig.hass, entry), s.URACensusGuestsAroundSensor(
        rig.hass, entry)


@pytest.mark.asyncio
async def test_awareness_sensor_quantized_ledger_attrs(rig):  # noqa: F811
    people, guests = _people_around(rig)
    a = people.extra_state_attributes
    assert (a["ledger_unknown_reason"], a["ledger_last_anchor_kind"]) == ("boot", None)
    assert "ledger_unknown_reason" not in guests.extra_state_attributes
    await make_known(rig, R=1)
    a = people.extra_state_attributes
    assert (a["ledger_unknown_reason"], a["ledger_last_anchor_kind"]) == (None, "empty")
    # Quantized: no volatile ledger key (holders / L / last_anchor) here.
    assert not ({"holders", "L", "last_anchor", "ledger_holders"} & set(a))


def test_ledger_attrs_unrecorded(rig):  # noqa: F811
    people, _guests = _people_around(rig)
    assert {"ledger_unknown_reason", "ledger_last_anchor_kind"} <= set(
        people._unrecorded_attributes)
    s = rig.mods.sensor
    cls = next(c for c in vars(s).values()
               if isinstance(c, type) and "crossing_vision_today"
               in getattr(c, "_unrecorded_attributes", ()))
    assert "crossing_ledger" in cls._unrecorded_attributes
