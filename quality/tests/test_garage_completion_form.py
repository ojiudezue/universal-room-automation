"""Garage completion B2a/B2b/B2c: the People form's "My garage" section on the
REAL options flow (forms harness): round trip through merge_profile_save,
registry validation of profile phone trackers (never names), the unknown
bound-door error, and the section's strings."""

from __future__ import annotations

import json
import pathlib
from types import SimpleNamespace

import pytest

from _forms_harness import StubEntry, make_hass, options_flow, run, walk
from custom_components.universal_room_automation.const import (
    CONF_ENTRY_TYPE, CONF_PERSON_PROFILES, CONF_TRACKED_PERSONS, ENTRY_TYPE_INTEGRATION,
)

DOOR_A = "cover.ratgdo_garage_a"
IC3 = "device_tracker.jaya_iphone"
APP = "device_tracker.jaya_phone_app"
ROUTER = "device_tracker.jaya_laptop"
P = "person.jaya"
URA = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "universal_room_automation"


class _Reg:
    def __init__(self, e):
        self.e = e

    def async_get(self, k):
        return self.e.get(k)


@pytest.fixture
def reg(monkeypatch):
    from homeassistant.helpers import entity_registry as er
    fake = _Reg({
        IC3: SimpleNamespace(platform="icloud3"),
        APP: SimpleNamespace(platform="mobile_app"),
        ROUTER: SimpleNamespace(platform="unifi"),
    })
    monkeypatch.setattr(er, "async_get", lambda hass: fake)
    return fake


def _flow(options=None):
    hass = make_hass()
    integ = StubEntry({CONF_ENTRY_TYPE: ENTRY_TYPE_INTEGRATION, CONF_TRACKED_PERSONS: [P]},
                      entry_id="integ")
    hass.config_entries.async_entries = lambda domain=None: [integ]
    hass.data = {"universal_room_automation": {}}
    hass.states.get = lambda eid: (
        SimpleNamespace(attributes={"friendly_name": "Garage A"}) if eid == DOOR_A else None)
    flow = options_flow("cm", options={"security_garage_entities": [DOOR_A], **(options or {})},
                        hass=hass)
    run(flow.async_step_people({"person": P}))
    return flow


def test_my_garage_section_renders_with_the_configured_doors():
    form = run(_flow().async_step_people_profile(None))
    assert form["type"] == "form"
    keys = walk(form["data_schema"])
    assert {"garage_doors", "in_car_entities", "car_bluetooth", "phone_trackers"} <= set(keys)


def test_people_form_saves_garage_fields_and_drops_a_non_phone_tracker(reg):
    res = run(_flow().async_step_people_profile({
        "my_garage": {"garage_doors": [DOOR_A], "car_bluetooth": ["BMW iX"],
                      "in_car_entities": ["sensor.jaya_iphone_bluetooth_connection"],
                      "phone_trackers": [IC3, ROUTER, APP]},
    }))
    assert res["type"] == "create_entry", res
    prof = res["data"][CONF_PERSON_PROFILES][P]
    assert prof["garage_doors"] == [DOOR_A]
    assert prof["car_bluetooth"] == ["BMW iX"]
    assert prof["in_car_entities"] == ["sensor.jaya_iphone_bluetooth_connection"]
    # Registry platform decides: icloud3 + mobile_app kept, the unifi one dropped.
    assert prof["phone_trackers"] == [IC3, APP]


def test_people_form_clears_garage_fields_on_an_empty_submit(reg):
    flow = _flow(options={CONF_PERSON_PROFILES: {P: {
        "garage_doors": [DOOR_A], "car_bluetooth": ["BMW"], "phone_trackers": [IC3]}}})
    res = run(flow.async_step_people_profile({
        "my_garage": {"garage_doors": [], "car_bluetooth": [], "phone_trackers": []},
    }))
    prof = res["data"][CONF_PERSON_PROFILES][P]
    assert "garage_doors" not in prof and "car_bluetooth" not in prof
    assert "phone_trackers" not in prof


def test_people_form_refuses_an_unknown_bound_door(reg):
    res = run(_flow().async_step_people_profile({
        "my_garage": {"garage_doors": ["cover.gone"]},
    }))
    assert res["type"] == "form"
    assert res["errors"] == {"base": "people_garage_door_unknown"}


def test_people_form_refuses_to_widen_when_every_bound_door_is_stale(reg):
    """Review A7 (#63 unset vs empty): the form default drops a stale bound
    door, so an untouched re-save would store "unset" = EVERY door. Refused:
    the error names the stale door, the stale (fail-closed) binding stays,
    and the person is still saved once a real door is picked."""
    flow = _flow(options={CONF_PERSON_PROFILES: {P: {
        "garage_doors": ["cover.gone"], "car_bluetooth": ["BMW"]}}})
    res = run(flow.async_step_people_profile({
        "my_garage": {"garage_doors": [], "car_bluetooth": ["BMW iX"]},
    }))
    assert res["type"] == "form"
    assert res["errors"] == {"base": "people_garage_doors_stale"}
    assert res["description_placeholders"]["stale_doors"] == "cover.gone"
    # Re-shown with the stale binding kept (not widened), the other edit kept.
    res2 = run(flow.async_step_people_profile({
        "my_garage": {"garage_doors": [DOOR_A], "car_bluetooth": ["BMW iX"]},
    }))
    assert res2["type"] == "create_entry", res2
    prof = res2["data"][CONF_PERSON_PROFILES][P]
    assert prof["garage_doors"] == [DOOR_A] and prof["car_bluetooth"] == ["BMW iX"]
    # A person with NO binding clearing the field is still "unset" (every door).
    flow2 = _flow(options={CONF_PERSON_PROFILES: {P: {"car_bluetooth": ["BMW"]}}})
    res3 = run(flow2.async_step_people_profile({"my_garage": {"garage_doors": []}}))
    assert res3["type"] == "create_entry"
    assert "garage_doors" not in res3["data"][CONF_PERSON_PROFILES][P]


def test_strings_carry_the_garage_section_and_error():
    for path in (URA / "strings.json", URA / "translations" / "en.json"):
        data = json.loads(path.read_text())
        sec = data["options"]["step"]["people_profile"]["sections"]["my_garage"]
        for key in ("garage_doors", "in_car_entities", "car_bluetooth", "phone_trackers"):
            assert sec["data"][key] and sec["data_description"][key], (path, key)
        assert data["options"]["error"]["people_garage_door_unknown"]
        assert "{stale_doors}" in data["options"]["error"]["people_garage_doors_stale"]
        step = data["options"]["step"]["coordinator_security"]
        for key in ("garage_auto_open_turn_on", "garage_shut_by_time", "garage_shut_by_clear"):
            assert step["data"][key] and step["data_description"][key], (path, key)
        assert step["error"]["garage_turn_on_failed"]
        assert step["error"]["garage_turn_on_needs_person"]
        assert data["options"]["step"]["coordinator_security_garage"]["title"]
