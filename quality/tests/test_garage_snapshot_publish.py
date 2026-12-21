"""GARAGE-SNAPSHOT-PUBLISH-1: the Security armed-state sensor publishes the
full GarageAutoController snapshot (incl. AutoOpen), unrecorded."""
from __future__ import annotations

import json

from homeassistant.helpers.json import json_bytes
from types import SimpleNamespace

import pytest

from _lockout_harness import load

import test_garage_one_step_form as F
import test_garage_auto_open_d4 as D4

const = load("const")
GA = load("domain_coordinators.security_garage_auto")


def _attrs(r):
    S = load("sensor")
    ent = S.SecurityArmedStateSensor.__new__(S.SecurityArmedStateSensor)
    ent.hass = r.w.hass
    r.sc.get_security_status = lambda: "ok"
    r.w.hass.data[const.DOMAIN]["coordinator_manager"] = SimpleNamespace(
        coordinators={"security": r.sc})
    return S, S.SecurityArmedStateSensor.extra_state_attributes.fget(ent)


@pytest.mark.asyncio
async def test_full_garage_snapshot_published():
    r = await F._ao()
    r.ctrl.door_inputs(D4.DOOR)  # populate the per-door inputs cache
    _, attrs = _attrs(r)
    assert D4.DOOR in attrs["garage_auto_car_sources"]
    assert attrs["garage_auto_open_bindings"] == {D4.P: [D4.DOOR]}
    assert attrs["garage_auto_open_setup"][D4.P]["reason"] == "no_phone"
    assert attrs["status"] == "ok"
    size = len(json_bytes(attrs))
    print(f"published attrs json bytes={size}")
    assert size < 16384


@pytest.mark.asyncio
async def test_every_snapshot_key_unrecorded():
    r = await F._ao()
    S, _ = _attrs(r)
    ctrl_keys = set(r.ctrl.snapshot())
    ao_keys = set(r.ao.snapshot())
    assert ao_keys == set(GA.AUTO_OPEN_SNAPSHOT_KEYS)
    assert ctrl_keys == set(GA.GARAGE_AUTO_SNAPSHOT_KEYS)
    assert ctrl_keys <= S.SecurityArmedStateSensor._unrecorded_attributes
    assert "garage_auto_car_sources" in S.SecurityArmedStateSensor._unrecorded_attributes


@pytest.mark.asyncio
async def test_ctrl_snapshot_raises_falls_back_to_auto_open():
    r = await F._ao()

    def boom():
        raise RuntimeError("x")

    r.ctrl.snapshot = boom
    _, attrs = _attrs(r)
    assert attrs["status"] == "ok"
    assert "garage_auto_car_sources" not in attrs
    assert attrs["garage_auto_open_bindings"] == {D4.P: [D4.DOOR]}


@pytest.mark.asyncio
async def test_both_snapshots_raise_keeps_other_attrs_and_setup():
    r = await F._ao()

    def boom():
        raise RuntimeError("x")

    r.ctrl.snapshot = boom
    r.ao.snapshot = boom
    _, attrs = _attrs(r)
    assert attrs["status"] == "ok"
    assert "garage_auto_open_bindings" not in attrs
    assert attrs["garage_auto_open_setup"][D4.P]["reason"] == "no_phone"


@pytest.mark.asyncio
async def test_loaded_snapshot_stays_bounded():
    """Fill the rings far past their published caps: the ledger and leads
    publish at most 10 rows and the whole attribute set stays well under
    HA's 16 KB attribute warning."""
    r = await F._ao()
    r.ctrl.door_inputs(D4.DOOR)
    at = r.w.now.isoformat()
    for _ in range(60):
        r.ctrl.ledger.append({"target": D4.DOOR, "service": "close_cover",
                              "at": at, "source": "garage_auto_shut_by_schedule"})
        r.ao._leads.append((D4.P, D4.DOOR, 42.5, at))
    _, attrs = _attrs(r)
    assert len(attrs["garage_auto_ledger"]) == 10
    assert len(attrs["garage_auto_open_leads"]) == 10
    size = len(json_bytes(attrs))
    print(f"loaded attrs json bytes={size}")
    assert size < 8000
