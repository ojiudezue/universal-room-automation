"""FRIGATE-FACE-MISLABEL-OJI-1 D1 site 1b: the sighting consumers inherit the
face home rule through ``PersonCensus.face_person_would_be_vetoed`` (stamped
as ``census_would_veto`` at emit).

Kept apart from test_face_trust_home_rule.py because the sighting rig imports
the REAL modules in a module-scoped ``import_scope`` (the stub-harness tests
there must not run inside it). Drives the REAL producer: the Frigate face
bridge emit, ``_describe_target`` (the "where is X" reply, notification
class) and ``interior_tick`` named placement (display). Hand oracles.
"""

from __future__ import annotations

import time

import pytest

from test_interior_vision_records import (  # noqa: F401 (fixtures)
    JAYA,
    MAS_F,
    R,
    _rec,
    _set,
    hass,
    mods,
    rig,
)


def _jaya_sighting(rig):
    sightings = [s for s in rig.sightings if s.slug == JAYA]
    assert sightings
    return sightings[-1]


@pytest.mark.asyncio
async def test_sighting_reply_not_named_when_zone(rig):
    """person.jaya reads a named zone: the sighting carries the census veto
    and the where-is reply refuses to place her (develop: raw not_home only,
    so a zone reading was named)."""
    rig.hass.states.async_set("person.jaya", "StatZon1")
    _set(rig, {MAS_F: 1}, {MAS_F: "on"})
    await R.face(rig, "master_hallway", "Jaya")
    assert _jaya_sighting(rig).census_would_veto is True
    room, _header, refusal = rig.producer._describe_target("jaya", time.time())
    assert room is None and refusal


@pytest.mark.asyncio
async def test_sighting_reply_named_when_home(rig):
    """The discriminator: the same face with person.jaya home is not vetoed."""
    rig.hass.states.async_set("person.jaya", "home")
    _set(rig, {MAS_F: 1}, {MAS_F: "on"})
    await R.face(rig, "master_hallway", "Jaya")
    assert _jaya_sighting(rig).census_would_veto is False


@pytest.mark.asyncio
async def test_interior_placement_skips_zone_person(rig):
    """Interior named placement: a zone-reading resident's face is counted
    as an unnamed body, never named."""
    rig.hass.states.async_set("person.jaya", "StatZon2")
    _set(rig, {MAS_F: 1}, {MAS_F: "on"})
    await R.face(rig, "master_hallway", "Jaya")
    rig.producer.interior_tick()
    rec = _rec(rig, "Master Hallway")
    assert (rec.named, rec.unnamed) == ((), 1)
