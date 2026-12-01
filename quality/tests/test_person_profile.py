"""Arc step 8 D1 + pick_media (PLANNING_identity_actions_v6.md §5.1-§5.3).

Drives the REAL People options-flow steps (``_forms_harness`` stub entries +
MagicMock hass, the pattern of the form tests), the REAL CM options-update
listener, the REAL profile sensor class and the pure ``person_profiles``
module. Oracles are written by hand from the plan, never recomputed.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import voluptuous as vol

from _forms_harness import StubEntry, make_hass, options_flow, run
from custom_components.universal_room_automation import config_flow as cf
from custom_components.universal_room_automation import person_profiles as pp
from custom_components.universal_room_automation.const import (
    CONF_ENTRY_TYPE,
    CONF_MUSIC_ON_ARRIVAL_START,
    CONF_PERSON_PROFILES,
    CONF_ROOM_MEDIA_PLAYER,
    CONF_ROOM_NAME,
    CONF_ROOM_TYPE,
    CONF_TRACKED_PERSONS,
    ENTRY_TYPE_COORDINATOR_MANAGER,
    ENTRY_TYPE_INTEGRATION,
    ENTRY_TYPE_ROOM,
    ROOM_TYPE_BATHROOM,
    ROOM_TYPE_BEDROOM,
)

DOMAIN = "universal_room_automation"
MEDIA_A = {"entity_id": "media_player.ma_kitchen", "media_content_id": "library://playlist/1",
           "media_content_type": "playlist"}
MEDIA_D = {"media_content_id": "library://playlist/day", "media_content_type": "playlist"}
MEDIA_E = {"media_content_id": "library://playlist/eve", "media_content_type": "playlist"}
MEDIA_R = {"media_content_id": "library://playlist/room", "media_content_type": "playlist"}


def _play(m):
    return {"media_content_id": m["media_content_id"], "media_content_type": m["media_content_type"]}


# ---------------------------------------------------------------------------
# Rig
# ---------------------------------------------------------------------------

def _rooms():
    return [
        StubEntry({CONF_ENTRY_TYPE: ENTRY_TYPE_ROOM, CONF_ROOM_NAME: "Master Bedroom",
                   CONF_ROOM_TYPE: ROOM_TYPE_BEDROOM, CONF_ROOM_MEDIA_PLAYER: "media_player.sonos"},
                  entry_id="r_master"),
        StubEntry({CONF_ENTRY_TYPE: ENTRY_TYPE_ROOM, CONF_ROOM_NAME: "Master Bath",
                   CONF_ROOM_TYPE: ROOM_TYPE_BATHROOM}, entry_id="r_bath"),
        StubEntry({CONF_ENTRY_TYPE: ENTRY_TYPE_ROOM, CONF_ROOM_NAME: "Kitchen",
                   CONF_ROOM_TYPE: "kitchen", CONF_ROOM_MEDIA_PLAYER: "media_player.k"},
                  entry_id="r_kitchen"),
    ]


def _hass(tracked=("Oji Udezue", "person.ezinne"), visits=None):
    hass = make_hass()
    integ = StubEntry({CONF_ENTRY_TYPE: ENTRY_TYPE_INTEGRATION,
                       CONF_TRACKED_PERSONS: list(tracked)}, entry_id="integ")
    entries = [integ, *_rooms()]
    hass.config_entries.async_entries = lambda domain=None: entries
    hass.data = {DOMAIN: {}}
    if visits is not None:
        class _DB:
            def __init__(self):
                self.calls = []

            async def get_closed_person_visits(self, since, until, limit):
                self.calls.append((since, until, limit))
                return visits
        hass.data[DOMAIN]["database"] = _DB()
    return hass


def _flow(options=None, hass=None):
    return options_flow("cm", options=options or {}, hass=hass or _hass())


def _submit_profile(flow, rooms=None, automate=None):
    ui = {}
    if rooms is not None:
        ui["my_rooms"] = rooms
    if automate is not None:
        ui["automate"] = automate
    return run(flow.async_step_people_profile(ui))


def _open_person(flow, person):
    return run(flow.async_step_people({"person": person}))


def _saved_profiles(result):
    assert result["type"] == "create_entry", result
    return result["data"][CONF_PERSON_PROFILES]


# ---------------------------------------------------------------------------
# Keying, owners, store
# ---------------------------------------------------------------------------

def test_profile_keyed_by_one_id_rule():
    """Display-name and entity-id tracked_persons address the same profile."""
    opts = {CONF_PERSON_PROFILES: {"person.oji_udezue": {"auto_music": True}}}
    assert pp.get_person_profile(opts, "Oji Udezue") == {"auto_music": True}
    assert pp.get_person_profile(opts, "person.oji_udezue") == {"auto_music": True}
    # A profile saved under a display-name key normalises to the same id.
    opts2 = {CONF_PERSON_PROFILES: {"Oji Udezue": {"auto_scene": True}}}
    assert set(pp.profiles_from_options(opts2)) == {"person.oji_udezue"}
    # The People step stores under the person.* id whatever the config form.
    flow = _flow(hass=_hass(tracked=("Oji Udezue",)))
    _open_person(flow, "person.oji_udezue")
    res = _submit_profile(flow, rooms={"rooms_bedroom": ["r_master"], "rooms_bathroom": []},
                          automate={"auto_music": False, "auto_scene": False})
    assert set(_saved_profiles(res)) == {"person.oji_udezue"}


def test_owners_derived_shared_master():
    profiles = {
        "person.oji_udezue": {"rooms_bedroom": ["r_master"], "rooms_bathroom": ["r_bath"]},
        "person.ezinne": {"rooms_bedroom": ["r_master"]},
        "person.jaya": {"rooms_bedroom": ["r_jaya"]},
    }
    assert pp.room_owners(profiles, "r_master") == {"person.oji_udezue", "person.ezinne"}
    assert pp.room_owners(profiles, "r_bath") == {"person.oji_udezue"}
    assert pp.room_owners(profiles, "r_kitchen") == set()


def test_people_save_writes_no_room_entry_field():
    """Owners are derived: a save writes ONLY the CM person_profiles key."""
    hass = _hass()
    flow = _flow(options={"other": 1}, hass=hass)
    _open_person(flow, "person.ezinne")
    res = _submit_profile(flow, rooms={"rooms_bedroom": ["r_master"]},
                          automate={"auto_music": False})
    assert set(res["data"]) == {"other", CONF_PERSON_PROFILES}
    hass.config_entries.async_update_entry.assert_not_called()


def test_room_name_maps_to_entry_id():
    m = {"Master Bedroom": "r_master", "Kitchen": "r_kitchen"}
    assert pp.room_entry_id_for_name(m, "Master Bedroom") == "r_master"
    for bad in ("unknown", "away", "", None, "Garage"):
        assert pp.room_entry_id_for_name(m, bad) is None


# ---------------------------------------------------------------------------
# Master
# ---------------------------------------------------------------------------

def test_master_defaults_on_when_unset():
    assert pp.arrival_master_on({}) is True
    assert pp.arrival_master_on(None) is True
    flow = _flow(options={})
    form = run(flow.async_step_signal_responses())
    marker = next(k for k in form["data_schema"].schema if str(k) == CONF_MUSIC_ON_ARRIVAL_START)
    assert marker.default() is True


def test_master_false_respected():
    assert pp.arrival_master_on({CONF_MUSIC_ON_ARRIVAL_START: False}) is False
    flow = _flow(options={CONF_MUSIC_ON_ARRIVAL_START: False})
    form = run(flow.async_step_signal_responses())
    marker = next(k for k in form["data_schema"].schema if str(k) == CONF_MUSIC_ON_ARRIVAL_START)
    assert marker.default() is False


# ---------------------------------------------------------------------------
# No reload
# ---------------------------------------------------------------------------

@pytest.fixture
def real_pkg():
    """The REAL URA package (its __init__), imported in a scope that is put
    back afterwards. A collection-time donor (test_domain_coordinators via
    test_anomaly_baseline_periodic_save) leaves a bare placeholder package in
    sys.modules; without this the tests only passed when an earlier file in
    the same process happened to re-import the real one (xdist parity)."""
    import importlib

    from _d7_isolation import real_package_scope
    from _sighting_rig import _is_real_ha

    def _aside(name, mod):
        if name == "custom_components" or name.startswith("custom_components."):
            return True
        return name.startswith("homeassistant") and not _is_real_ha(mod)

    with real_package_scope(_aside):
        yield importlib.import_module("custom_components.universal_room_automation")


def test_people_save_in_reload_suppress_allowlist(real_pkg):
    pkg = real_pkg
    assert "person_profiles" == CONF_PERSON_PROFILES
    assert CONF_PERSON_PROFILES in pkg.OPTIONS_RELOAD_SUPPRESS_KEYS
    assert CONF_PERSON_PROFILES in pkg._NO_LIVE_ATTR_KEYS
    applied = pkg._apply_in_place(SimpleNamespace(data={DOMAIN: {}}), None,
                                  {CONF_PERSON_PROFILES}, {CONF_PERSON_PROFILES: {}})
    assert applied == {CONF_PERSON_PROFILES}


class _CMEntry:
    def __init__(self, options):
        self.entry_id = "cm1"
        self.title = "CM"
        self.data = {CONF_ENTRY_TYPE: ENTRY_TYPE_COORDINATOR_MANAGER}
        self.options = dict(options)


def _listener_hass(cm_entry):
    hass = MagicMock()
    hass.data = {DOMAIN: {"cm_last_applied_options": {cm_entry.entry_id: dict(cm_entry.options)}}}
    hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
    return hass


def test_people_save_no_reload_real_options_update(real_pkg):
    """A real People save -> the real CM listener -> no reload, snapshot advances.

    Discriminator: the same listener reloads for a key not on the allowlist."""
    pkg = real_pkg
    cm = _CMEntry({"presence_enabled": True})
    flow = _flow(options=cm.options)
    _open_person(flow, "person.ezinne")
    res = _submit_profile(flow, rooms={"rooms_bedroom": ["r_master"]},
                          automate={"auto_music": True, "music_default": MEDIA_A})
    hass = _listener_hass(cm)
    cm.options = dict(res["data"])                      # what HA persists
    asyncio.new_event_loop().run_until_complete(pkg._async_update_listener(hass, cm))
    assert hass.async_create_task.call_count == 0
    snap = hass.data[DOMAIN]["cm_last_applied_options"]["cm1"]
    assert snap[CONF_PERSON_PROFILES] == res["data"][CONF_PERSON_PROFILES]
    # Discriminator: a non-allowlisted change reloads.
    hass2 = _listener_hass(cm)
    cm.options = {**cm.options, "presence_enabled": False}
    asyncio.new_event_loop().run_until_complete(pkg._async_update_listener(hass2, cm))
    assert hass2.async_create_task.call_count == 1


# ---------------------------------------------------------------------------
# Suggestions
# ---------------------------------------------------------------------------

def test_suggestions_never_stored():
    visits = [
        ("Ezinne", "Master Bedroom", "2026-11-01 22:00:00", "2026-11-02 06:00:00"),  # 8 h
        ("person.ezinne", "Kitchen", "2026-11-02 07:00:00", "2026-11-02 09:00:00"),   # 2 h
        ("Oji Udezue", "Study A", "2026-11-02 09:00:00", "2026-11-02 19:00:00"),      # other person
    ]
    hass = _hass(visits=visits)
    flow = _flow(hass=hass)
    form = _open_person(flow, "person.ezinne")
    assert form["type"] == "form" and form["step_id"] == "people_profile"
    assert form["description_placeholders"]["suggestions"] == (
        "Suggested rooms from the last 30 days: Master Bedroom (80%), Kitchen (20%)."
    )
    res = _submit_profile(flow, rooms={"rooms_bedroom": []}, automate={"auto_music": False})
    blob = json.dumps(res["data"])
    assert "Suggested" not in blob and "Kitchen" not in blob and "Master Bedroom" not in blob
    assert hass.data[DOMAIN]["database"].calls[0][2] == 5000


# ---------------------------------------------------------------------------
# _cond / visible
# ---------------------------------------------------------------------------

@pytest.fixture
def no_marker(monkeypatch):
    monkeypatch.setattr(cf, "_VISIBLE_MARKER_CACHE", [None])


class _StubVisibleOptional(vol.Optional):
    """HA 2026.11-shaped marker: an Optional that accepts ``visible``."""

    def __init__(self, schema, visible=None, **kw):
        super().__init__(schema, **kw)
        self.visible = visible


@pytest.fixture
def stub_marker(monkeypatch):
    monkeypatch.setattr(cf, "_VISIBLE_MARKER_CACHE", [_StubVisibleOptional])


def test_cond_helper_falls_back_without_visible(no_marker):
    m = cf._cond("music_volume", {"field": "auto_music", "value": True}, default=0.3)
    assert type(m) is vol.Optional
    assert m.default() == 0.3
    assert not hasattr(m, "visible")
    # The real venv (HA 2026.2.3) has no visible marker: detection reads None.
    cache = list(cf._VISIBLE_MARKER_CACHE)
    cf._VISIBLE_MARKER_CACHE.clear()
    try:
        assert cf._visible_marker() is None
    finally:
        cf._VISIBLE_MARKER_CACHE[:] = cache


def test_cond_helper_passes_visible(stub_marker):
    cond = [{"field": "auto_music", "value": True}, {"field": "music_vary_time", "value": True}]
    m = cf._cond("music_day", cond)
    assert isinstance(m, _StubVisibleOptional)
    assert m.visible == cond


def _section_schema(form, section):
    return form["data_schema"].schema[next(
        k for k in form["data_schema"].schema if str(k) == section)].schema


def _visible_by_field(form):
    out = {}
    for sec in ("my_rooms", "automate"):
        for k in _section_schema(form, sec).schema:
            out[str(k)] = getattr(k, "visible", "ALWAYS")
    return out


EXPECTED_VISIBLE = {
    "rooms_bedroom": "ALWAYS",
    "rooms_bathroom": "ALWAYS",
    "auto_music": "ALWAYS",
    "music_default": {"field": "auto_music", "value": True},
    "music_volume": {"field": "auto_music", "value": True},
    "music_vary_time": {"field": "auto_music", "value": True},
    "music_day": [{"field": "auto_music", "value": True},
                  {"field": "music_vary_time", "value": True}],
    "music_evening": [{"field": "auto_music", "value": True},
                      {"field": "music_vary_time", "value": True}],
    "music_vary_room": {"field": "auto_music", "value": True},
    "auto_scene": "ALWAYS",
    "welcome_scene": {"field": "auto_scene", "value": True},
}


def test_people_schema_with_marker_serializes(stub_marker):
    import voluptuous_serialize
    from homeassistant.helpers import config_validation as cv
    flow = _flow()
    form = _open_person(flow, "person.ezinne")
    assert _visible_by_field(form) == EXPECTED_VISIBLE
    # Four fields show with every toggle off (the plan's §5.2 mock lists
    # exactly these four; its "5 visible" count is a plan miscount).
    assert sum(1 for v in _visible_by_field(form).values() if v == "ALWAYS") == 4
    voluptuous_serialize.convert(form["data_schema"], custom_serializer=cv.custom_serializer)


def test_people_form_matches_live_fixture(stub_marker):
    fx = Path(__file__).parent / "fixtures" / "people_form_visible_2026_11_1.json"
    if not fx.exists():
        pytest.skip("D1 B0 live spike PENDING: fixture not recorded yet")
    live = json.loads(fx.read_text())
    form = _open_person(_flow(), "person.ezinne")
    emitted = {k: v for k, v in _visible_by_field(form).items() if v != "ALWAYS"}
    assert emitted == live


def test_people_form_visible_conditions():
    from homeassistant import data_entry_flow
    import inspect
    opt = getattr(data_entry_flow, "Optional", None)
    if opt is None or "visible" not in inspect.signature(opt.__init__).parameters:
        pytest.skip("HA < 2026.11: no visible marker in this venv")
    cache = list(cf._VISIBLE_MARKER_CACHE)
    cf._VISIBLE_MARKER_CACHE.clear()
    try:
        form = _open_person(_flow(), "person.ezinne")
        assert _visible_by_field(form) == EXPECTED_VISIBLE
    finally:
        cf._VISIBLE_MARKER_CACHE[:] = cache


def test_fallback_form_shows_every_field(no_marker):
    form = _open_person(_flow(), "person.ezinne")
    assert set(_visible_by_field(form).values()) == {"ALWAYS"}
    assert len(_visible_by_field(form)) == 11


# ---------------------------------------------------------------------------
# Save validation (review 3.1 L2), merge, toggles
# ---------------------------------------------------------------------------

def test_music_on_without_pick_rejected():
    flow = _flow()
    _open_person(flow, "person.ezinne")
    res = _submit_profile(flow, rooms={"rooms_bedroom": ["r_master"]},
                          automate={"auto_music": True})
    assert res["type"] == "form"
    assert res["errors"] == {"base": "people_music_needs_pick"}


def test_scene_on_without_scene_rejected():
    flow = _flow()
    _open_person(flow, "person.ezinne")
    res = _submit_profile(flow, rooms={"rooms_bedroom": ["r_master"]},
                          automate={"auto_scene": True})
    assert res["errors"] == {"base": "people_scene_needs_pick"}


def test_hidden_fields_dropped_keep_stored_values():
    stored = {"auto_music": True, "music_default": MEDIA_A, "music_volume": 0.5,
              "music_vary_time": True, "music_day": MEDIA_D, "rooms_bedroom": ["r_master"]}
    flow = _flow(options={CONF_PERSON_PROFILES: {"person.ezinne": stored}})
    _open_person(flow, "person.ezinne")
    # 2026.11 drops hidden fields: only the toggle comes back, turned off.
    res = _submit_profile(flow, automate={"auto_music": False})
    prof = _saved_profiles(res)["person.ezinne"]
    assert prof["auto_music"] is False
    assert prof["music_default"] == MEDIA_A and prof["music_day"] == MEDIA_D
    assert prof["music_volume"] == 0.5 and prof["rooms_bedroom"] == ["r_master"]


def test_toggle_off_ignores_stale_fields():
    base = {"auto_music": True, "music_default": MEDIA_A, "rooms_bedroom": ["r_master"],
            "music_vary_time": False, "music_day": MEDIA_D, "music_evening": MEDIA_E,
            "music_vary_room": False, "music_by_room": {"r_master": MEDIA_R}}
    assert pp.pick_media(base, "r_master", "evening") == _play(MEDIA_A)
    assert pp.pick_media(base, "r_master", "day") == _play(MEDIA_A)
    off = {**base, "auto_music": False}
    assert pp.pick_media(off, "r_master", "day") is None
    assert pp.automated_action_count(off) == 0


def test_volume_bounded_on_save():
    assert pp.merge_profile_save({}, {"music_volume": 3})["music_volume"] == 1.0
    assert pp.merge_profile_save({}, {"music_volume": 0})["music_volume"] == 0.05
    assert pp.music_volume({}) == 0.30


# ---------------------------------------------------------------------------
# pick_media (§5.3)
# ---------------------------------------------------------------------------

FULL = {"auto_music": True, "music_default": MEDIA_A, "rooms_bedroom": ["r_master"],
        "rooms_bathroom": ["r_bath"], "music_vary_time": True, "music_day": MEDIA_D,
        "music_evening": MEDIA_E, "music_vary_room": True,
        "music_by_room": {"r_master": MEDIA_R}}


def test_pick_media_precedence():
    assert pp.pick_media(FULL, "r_master", "day") == _play(MEDIA_R)      # 1 room
    assert pp.pick_media(FULL, "r_bath", "evening") == _play(MEDIA_E)    # 2 time (no room pick)
    assert pp.pick_media(FULL, "r_bath", "day") == _play(MEDIA_D)
    no_time = {**FULL, "music_vary_time": False}
    assert pp.pick_media(no_time, "r_bath", "evening") == _play(MEDIA_A)  # 3 default


def test_pick_media_room_pick_needs_toggle_and_own_room():
    assert pp.pick_media({**FULL, "music_vary_room": False}, "r_master", "day") == _play(MEDIA_D)
    stale = {**FULL, "rooms_bedroom": []}                       # room removed from My rooms
    assert pp.pick_media(stale, "r_master", "day") == _play(MEDIA_D)


def test_pick_media_blank_or_invalid_falls_through():
    p = {**FULL, "music_by_room": {"r_master": {"media_content_id": "", "media_content_type": "x"}},
         "music_day": {"media_content_id": "x"}}
    assert pp.pick_media(p, "r_master", "day") == _play(MEDIA_A)
    none = {"auto_music": True}
    assert pp.pick_media(none, "r_master", "day") is None


def test_pick_media_sleep_slot_never_plays():
    assert pp.pick_media(FULL, "r_master", "sleep") is None


def test_pick_media_drops_browse_entity_id():
    got = pp.pick_media({"auto_music": True, "music_default": MEDIA_A}, "r_x", "day")
    assert got == {"media_content_id": "library://playlist/1", "media_content_type": "playlist"}


def test_stored_pick_keeps_browse_player_for_redisplay():
    """MediaSelector (no accept) rejects a value without entity_id
    (helpers/selector.py MediaSelector.__call__, 2026.2.3): the stored pick
    keeps it, so an unchanged re-save validates."""
    from homeassistant.helpers import selector
    saved = pp.merge_profile_save({}, {"music_default": MEDIA_A})["music_default"]
    selector.MediaSelector(selector.MediaSelectorConfig())(saved)
    with pytest.raises(vol.Invalid):
        selector.MediaSelector(selector.MediaSelectorConfig())(_play(MEDIA_A))


# ---------------------------------------------------------------------------
# Rooms music step
# ---------------------------------------------------------------------------

def test_room_step_one_field_per_player_room():
    flow = _flow()
    _open_person(flow, "person.ezinne")
    res = _submit_profile(
        flow, rooms={"rooms_bedroom": ["r_master"], "rooms_bathroom": ["r_bath"]},
        automate={"auto_music": True, "music_default": MEDIA_A, "music_vary_room": True},
    )
    assert res["type"] == "form" and res["step_id"] == "people_rooms_music"
    assert [str(k) for k in res["data_schema"].schema] == ["Master Bedroom"]
    assert res["description_placeholders"]["no_speaker"] == "Master Bath has no speaker."
    done = run(flow.async_step_people_rooms_music({"Master Bedroom": MEDIA_R}))
    prof = _saved_profiles(done)["person.ezinne"]
    assert prof["music_by_room"] == {"r_master": MEDIA_R}
    assert prof["music_vary_room"] is True


def test_room_step_skipped_without_vary_room():
    flow = _flow()
    _open_person(flow, "person.ezinne")
    res = _submit_profile(flow, rooms={"rooms_bedroom": ["r_master"]},
                          automate={"auto_music": True, "music_default": MEDIA_A})
    assert res["type"] == "create_entry"


def test_bathroom_picker_lists_only_bathrooms():
    form = _open_person(_flow(), "person.ezinne")
    sch = _section_schema(form, "my_rooms").schema
    bath = next(v for k, v in sch.items() if str(k) == "rooms_bathroom")
    bed = next(v for k, v in sch.items() if str(k) == "rooms_bedroom")
    assert [o["value"] for o in bath.config["options"]] == ["r_bath"]
    assert [o["value"] for o in bed.config["options"]] == ["r_kitchen", "r_bath", "r_master"]  # by name


def test_people_menu_entry_and_person_picker():
    flow = _flow()
    assert "people" in flow._cm_menu_options()
    form = run(flow.async_step_people())
    sel = form["data_schema"].schema[next(iter(form["data_schema"].schema))]
    assert [o["value"] for o in sel.config["options"]] == ["person.oji_udezue", "person.ezinne"]


def test_no_tracked_persons_aborts():
    res = run(_flow(hass=_hass(tracked=())).async_step_people())
    assert res["type"] == "abort" and res["reason"] == "people_no_persons"


# ---------------------------------------------------------------------------
# Profile sensor
# ---------------------------------------------------------------------------

def test_profile_sensor_state_and_attributes():
    from custom_components.universal_room_automation import sensor as s
    hass = _hass()
    cm = StubEntry({CONF_ENTRY_TYPE: ENTRY_TYPE_COORDINATOR_MANAGER}, options={
        CONF_PERSON_PROFILES: {
            "person.oji_udezue": {"rooms_bedroom": ["r_master"], "auto_music": True,
                                  "music_default": MEDIA_A, "auto_scene": True,
                                  "welcome_scene": "scene.welcome"},
            "person.ezinne": {"rooms_bedroom": ["r_master"]},
        }}, entry_id="cm")
    sensors = s._person_profile_sensors(hass, cm)
    assert [x.entity_id for x in sensors] == ["sensor.ura_person_profile_oji_udezue",
                                              "sensor.ura_person_profile_ezinne"]
    oji, ez = sensors
    assert oji.native_value == 2 and ez.native_value == 0
    attrs = oji.extra_state_attributes
    assert attrs["rooms"] == ["Master Bedroom"]
    assert attrs["shared_room_owners"] == {"Master Bedroom": ["Ezinne", "Oji Udezue"]}
    assert attrs["music"] == {"music_default": "library://playlist/1"}
    assert attrs["welcome_scene"] == "scene.welcome"
    assert set(attrs) <= set(s.PersonProfileSensor._unrecorded_attributes)
    # Fresh read: a save shows with no reload.
    cm.options[CONF_PERSON_PROFILES]["person.ezinne"]["auto_scene"] = True
    assert ez.native_value == 1


def test_profile_sensor_last_arrival_action_from_engine():
    """D2 wire-in: the attribute reads the engine's last outcome."""
    from types import SimpleNamespace
    from custom_components.universal_room_automation import sensor as s
    hass = _hass()
    cm = StubEntry({CONF_ENTRY_TYPE: ENTRY_TYPE_COORDINATOR_MANAGER}, options={
        CONF_PERSON_PROFILES: {"person.oji_udezue": {"rooms_bedroom": ["r_master"]}}},
        entry_id="cm")
    oji = s._person_profile_sensors(hass, cm)[0]
    assert oji.extra_state_attributes["last_arrival_action"] is None
    hass.data.setdefault(DOMAIN, {})["music_following"] = SimpleNamespace(
        last_arrival_action=lambda p: {"outcome": "started", "person": p})
    assert oji.extra_state_attributes["last_arrival_action"] == {
        "outcome": "started", "person": "person.oji_udezue"}


def test_cm_sensor_setup_creates_profile_sensors():
    """Wire-in anchor: the REAL CM branch of sensor.async_setup_entry adds one
    profile sensor per tracked person."""
    from custom_components.universal_room_automation import sensor as s
    hass = _hass()
    cm = StubEntry({CONF_ENTRY_TYPE: ENTRY_TYPE_COORDINATOR_MANAGER}, entry_id="cm")
    cm.async_on_unload = lambda *_a, **_k: None
    got: list = []
    run(s.async_setup_entry(hass, cm, lambda ents, *a, **k: got.extend(ents)))
    ids = [e.entity_id for e in got if isinstance(e, s.PersonProfileSensor)]
    assert ids == ["sensor.ura_person_profile_oji_udezue", "sensor.ura_person_profile_ezinne"]


# ---------------------------------------------------------------------------
# D6 episode types
# ---------------------------------------------------------------------------

def test_episode_types_registered():
    from custom_components.universal_room_automation import const as c
    assert c.ARRIVAL_MUSIC_EPISODE_TYPE == "arrival_music"
    assert c.WELCOME_SCENE_EPISODE_TYPE == "welcome_scene"
    assert {"arrival_music", "welcome_scene"} <= c.MEMORY_EPISODE_TYPES
    # D6 (D2/D3 commit): writers exist, so both are writer-backed and
    # absence-exempt (rows come only from residents arriving).
    assert {"arrival_music", "welcome_scene"} <= c.MEMORY_WRITER_BACKED_EPISODE_TYPES
    assert {"arrival_music", "welcome_scene"} <= c.MEMORY_WRITER_HEALTH_ABSENCE_EXEMPT_TYPES


# ---------------------------------------------------------------------------
# §10.1 fix list (reviews A / B / C)
# ---------------------------------------------------------------------------

def _unchanged_submission(form):
    """What the frontend sends for an untouched form: each field's default
    or suggested value, run through the section's own schema (so a value the
    selector rejects raises here, as it would in HA)."""
    out = {}
    for sec in ("my_rooms", "automate"):
        sch = _section_schema(form, sec)
        vals = {}
        for k in sch.schema:
            desc = getattr(k, "description", None) or {}
            if "suggested_value" in desc:
                vals[str(k)] = desc["suggested_value"]
            elif k.default is not vol.UNDEFINED:
                vals[str(k)] = k.default()
        out[sec] = sch(vals)
    return out


def _two_bedroom_hass(names=("Master Bedroom", "Jaya Bedroom")):
    hass = _hass()
    integ = hass.config_entries.async_entries()[0]
    rooms = [
        StubEntry({CONF_ENTRY_TYPE: ENTRY_TYPE_ROOM, CONF_ROOM_NAME: n,
                   CONF_ROOM_TYPE: ROOM_TYPE_BEDROOM, CONF_ROOM_MEDIA_PLAYER: f"media_player.p{i}"},
                  entry_id=f"r_{i}")
        for i, n in enumerate(names)
    ]
    hass.config_entries.async_entries = lambda domain=None: [integ, *rooms]
    return hass


def test_room_music_step_fields_named_by_room():
    """A1: the user sees room names, and a save maps each back to its entry_id."""
    flow = _flow(hass=_two_bedroom_hass())
    _open_person(flow, "person.ezinne")
    res = _submit_profile(
        flow, rooms={"rooms_bedroom": ["r_0", "r_1"]},
        automate={"auto_music": True, "music_default": MEDIA_A, "music_vary_room": True},
    )
    assert [str(k) for k in res["data_schema"].schema] == ["Jaya Bedroom", "Master Bedroom"]
    done = run(flow.async_step_people_rooms_music({"Master Bedroom": MEDIA_R, "Jaya Bedroom": MEDIA_D}))
    assert _saved_profiles(done)["person.ezinne"]["music_by_room"] == {"r_0": MEDIA_R, "r_1": MEDIA_D}


def test_room_music_step_same_name_rooms_get_distinct_labels():
    flow = _flow(hass=_two_bedroom_hass(names=("Den", "Den")))
    _open_person(flow, "person.ezinne")
    res = _submit_profile(
        flow, rooms={"rooms_bedroom": ["r_0", "r_1"]},
        automate={"auto_music": True, "music_default": MEDIA_A, "music_vary_room": True},
    )
    assert [str(k) for k in res["data_schema"].schema] == ["Den", "Den (2)"]
    done = run(flow.async_step_people_rooms_music({"Den": MEDIA_R, "Den (2)": MEDIA_D}))
    assert _saved_profiles(done)["person.ezinne"]["music_by_room"] == {"r_0": MEDIA_R, "r_1": MEDIA_D}


def test_room_music_step_redisplays_stored_pick_by_name():
    stored = {"auto_music": True, "music_default": MEDIA_A, "music_vary_room": True,
              "rooms_bedroom": ["r_master"], "music_by_room": {"r_master": MEDIA_A}}
    flow = _flow(options={CONF_PERSON_PROFILES: {"person.ezinne": stored}})
    _open_person(flow, "person.ezinne")
    res = _submit_profile(flow, rooms={"rooms_bedroom": ["r_master"]},
                          automate={"auto_music": True, "music_default": MEDIA_A,
                                    "music_vary_room": True})
    key = next(iter(res["data_schema"].schema))
    assert str(key) == "Master Bedroom" and key.description == {"suggested_value": MEDIA_A}


def test_deleted_room_default_does_not_block_submit():
    """B1: a deleted room in the stored profile neither blocks the untouched
    Submit nor survives the save."""
    stored = {"rooms_bedroom": ["r_master", "r_gone"], "rooms_bathroom": ["r_bath", "r_gone"]}
    flow = _flow(options={CONF_PERSON_PROFILES: {"person.ezinne": stored}})
    form = _open_person(flow, "person.ezinne")
    sub = _unchanged_submission(form)          # raises if a default is not an option
    assert sub["my_rooms"] == {"rooms_bedroom": ["r_master"], "rooms_bathroom": ["r_bath"]}
    prof = _saved_profiles(run(flow.async_step_people_profile(sub)))["person.ezinne"]
    assert prof["rooms_bedroom"] == ["r_master"] and prof["rooms_bathroom"] == ["r_bath"]


def test_retyped_bathroom_dropped_on_save():
    """B1: r_master is a bedroom; stored as a bathroom (it was retyped), it is
    dropped from the bathroom default and from the save, kept as a bedroom."""
    stored = {"rooms_bedroom": ["r_master"], "rooms_bathroom": ["r_master"]}
    flow = _flow(options={CONF_PERSON_PROFILES: {"person.ezinne": stored}})
    form = _open_person(flow, "person.ezinne")
    sub = _unchanged_submission(form)
    assert sub["my_rooms"]["rooms_bathroom"] == []
    prof = _saved_profiles(run(flow.async_step_people_profile(sub)))["person.ezinne"]
    assert prof["rooms_bathroom"] == [] and prof["rooms_bedroom"] == ["r_master"]


def test_dangling_room_dropped_when_rooms_section_absent():
    """B1 save half: even with no rooms section submitted, a dangling id goes."""
    stored = {"rooms_bedroom": ["r_master", "r_gone"]}
    flow = _flow(options={CONF_PERSON_PROFILES: {"person.ezinne": stored}})
    _open_person(flow, "person.ezinne")
    prof = _saved_profiles(_submit_profile(flow, automate={"auto_music": False}))["person.ezinne"]
    assert prof["rooms_bedroom"] == ["r_master"]


def test_retyped_bathroom_dropped_when_rooms_section_absent():
    """B1 save half, bathroom list: a retyped room goes even unseen by the form."""
    stored = {"rooms_bedroom": ["r_master"], "rooms_bathroom": ["r_bath", "r_master"]}
    flow = _flow(options={CONF_PERSON_PROFILES: {"person.ezinne": stored}})
    _open_person(flow, "person.ezinne")
    prof = _saved_profiles(_submit_profile(flow, automate={"auto_music": False}))["person.ezinne"]
    assert prof["rooms_bathroom"] == ["r_bath"] and prof["rooms_bedroom"] == ["r_master"]


def test_uri_pick_redisplay_saves_unchanged(monkeypatch):
    """A5: a pasted-URI pick (no entity_id) redisplays in the URI field, not
    the MediaSelector, so an untouched Submit validates and keeps it."""
    import importlib
    # The module the flow's call-time ``from .const import`` resolves.
    c = importlib.import_module(cf.__package__ + ".const")
    monkeypatch.setattr(c, "PEOPLE_MUSIC_URI_FALLBACK_ENABLED", True)
    uri = {"media_content_id": "spotify://playlist/x", "media_content_type": c.PEOPLE_MUSIC_URI_CONTENT_TYPE}
    stored = {"auto_music": True, "music_default": uri, "rooms_bedroom": ["r_master"]}
    flow = _flow(options={CONF_PERSON_PROFILES: {"person.ezinne": stored}})
    form = _open_person(flow, "person.ezinne")
    sub = _unchanged_submission(form)          # raises vol.Invalid if the pick sits in the selector
    assert "music_default" not in sub["automate"]
    assert sub["automate"]["music_default_uri"] == "spotify://playlist/x"
    prof = _saved_profiles(run(flow.async_step_people_profile(sub)))["person.ezinne"]
    assert prof["music_default"] == uri


def test_uri_pick_kept_when_uri_field_off():
    """A5/A3: with the URI field off the URI pick is not on screen, so its
    absence from the submission is not a clear."""
    uri = {"media_content_id": "spotify://playlist/x", "media_content_type": "music"}
    stored = {"auto_music": True, "music_default": uri, "rooms_bedroom": ["r_master"]}
    flow = _flow(options={CONF_PERSON_PROFILES: {"person.ezinne": stored}})
    form = _open_person(flow, "person.ezinne")
    sub = _unchanged_submission(form)
    prof = _saved_profiles(run(flow.async_step_people_profile(sub)))["person.ezinne"]
    assert prof["music_default"] == uri


# Picks made through the MediaSelector carry the browse player.
MEDIA_D_SEL = {**MEDIA_D, "entity_id": "media_player.ma_kitchen"}
MEDIA_E_SEL = {**MEDIA_E, "entity_id": "media_player.ma_kitchen"}
STORED_TIME = {"auto_music": True, "music_default": MEDIA_A, "music_vary_time": True,
               "music_day": MEDIA_D_SEL, "music_evening": MEDIA_E_SEL, "rooms_bedroom": ["r_master"],
               "auto_scene": False, "welcome_scene": "scene.welcome"}


def _save_time(automate, rooms=None):
    flow = _flow(options={CONF_PERSON_PROFILES: {"person.ezinne": dict(STORED_TIME)}})
    _open_person(flow, "person.ezinne")
    return _saved_profiles(_submit_profile(flow, rooms=rooms, automate=automate))["person.ezinne"]


def test_cleared_pick_clears_when_section_present():
    """A3: the section came back, the field was on screen, its key is absent:
    the user cleared it."""
    prof = _save_time({"auto_music": True, "music_default": MEDIA_A, "music_vary_time": True,
                       "music_evening": MEDIA_E_SEL})
    assert "music_day" not in prof and prof["music_evening"] == MEDIA_E_SEL


def test_hidden_pick_kept_when_its_toggle_is_off():
    """A3: vary_time off hides Day/Evening; their absence keeps them."""
    prof = _save_time({"auto_music": True, "music_default": MEDIA_A, "music_vary_time": False})
    assert prof["music_day"] == MEDIA_D_SEL and prof["music_evening"] == MEDIA_E_SEL
    # Welcome scene hidden (auto_scene off) is kept too.
    assert prof["welcome_scene"] == "scene.welcome"


def test_hidden_pick_kept_when_master_toggle_off():
    """A3, the first conjunct: vary_time on but auto_music off still hides it."""
    prof = _save_time({"auto_music": False, "music_vary_time": True})
    assert prof["music_day"] == MEDIA_D_SEL and prof["music_default"] == MEDIA_A


def test_pick_kept_when_section_not_submitted():
    """A3: no automate section in the submit = nothing on screen to clear."""
    prof = _save_time(None, rooms={"rooms_bedroom": ["r_master"]})
    assert prof["music_day"] == MEDIA_D_SEL and prof["music_default"] == MEDIA_A


def test_cleared_welcome_scene_refused_when_scene_on():
    flow = _flow(options={CONF_PERSON_PROFILES: {"person.ezinne": {
        **STORED_TIME, "auto_scene": True}}})
    _open_person(flow, "person.ezinne")
    res = _submit_profile(flow, automate={"auto_music": False, "auto_scene": True})
    assert res["errors"] == {"base": "people_scene_needs_pick"}


def test_toggle_read_from_stored_when_not_submitted():
    """A3: a toggle absent from the submission reads its stored value."""
    got = pp.cleared_pick_keys(STORED_TIME, {"music_default": MEDIA_A}, section_present=True)
    assert got == frozenset({"music_day", "music_evening"})


# Review C M2-M6: save-time normalization through the real People step.

def test_blank_media_pick_clears():                                      # M2
    stored = {"music_default": MEDIA_A, "rooms_bedroom": ["r_master"]}
    flow = _flow(options={CONF_PERSON_PROFILES: {"person.ezinne": stored}})
    _open_person(flow, "person.ezinne")
    prof = _saved_profiles(_submit_profile(
        flow, automate={"auto_music": False, "music_default": {}}))["person.ezinne"]
    assert "music_default" not in prof


def test_welcome_scene_needs_scene_prefix_and_blank_clears():           # M3
    stored = {"welcome_scene": "scene.welcome", "rooms_bedroom": ["r_master"]}
    for value in ("light.kitchen", ""):
        flow = _flow(options={CONF_PERSON_PROFILES: {"person.ezinne": dict(stored)}})
        _open_person(flow, "person.ezinne")
        prof = _saved_profiles(_submit_profile(
            flow, automate={"auto_scene": False, "welcome_scene": value}))["person.ezinne"]
        assert "welcome_scene" not in prof, value
    flow = _flow()
    _open_person(flow, "person.ezinne")
    prof = _saved_profiles(_submit_profile(
        flow, automate={"auto_scene": True, "welcome_scene": "scene.evening"}))["person.ezinne"]
    assert prof["welcome_scene"] == "scene.evening"


def test_toggles_coerced_to_bool():                                      # M4
    flow = _flow()
    _open_person(flow, "person.ezinne")
    prof = _saved_profiles(_submit_profile(
        flow, rooms={"rooms_bedroom": ["r_master"]},
        automate={"auto_music": "yes", "music_default": MEDIA_A, "music_vary_time": 1,
                  "auto_scene": 0}))["person.ezinne"]
    assert prof["auto_music"] is True and prof["music_vary_time"] is True
    assert prof["auto_scene"] is False


def test_by_room_normalized_and_filtered():                              # M5
    got = pp.merge_profile_save({}, {"music_by_room": {
        "r_a": {**MEDIA_R, "media_content_id": "  library://playlist/room  ", "extra": 1},
        "r_b": {"media_content_id": "", "media_content_type": "playlist"},
        "r_c": None,
    }})["music_by_room"]
    assert got == {"r_a": MEDIA_R}
    assert pp.merge_profile_save({"music_by_room": {"r_a": MEDIA_R}},
                                 {"music_by_room": ["r_a"]})["music_by_room"] == {}
    # Through the real room step: a blank room pick is not stored.
    flow = _flow()
    _open_person(flow, "person.ezinne")
    _submit_profile(flow, rooms={"rooms_bedroom": ["r_master"]},
                    automate={"auto_music": True, "music_default": MEDIA_A, "music_vary_room": True})
    done = run(flow.async_step_people_rooms_music({"Master Bedroom": {}}))
    assert _saved_profiles(done)["person.ezinne"]["music_by_room"] == {}


def test_rooms_saved_sorted_and_unique():                                # M6
    flow = _flow()
    _open_person(flow, "person.ezinne")
    prof = _saved_profiles(_submit_profile(
        flow, rooms={"rooms_bedroom": ["r_master", "r_kitchen", "r_master"]},
        automate={"auto_music": False}))["person.ezinne"]
    assert prof["rooms_bedroom"] == ["r_kitchen", "r_master"]


def test_profile_sensors_distinct_unique_ids():                          # M7 + L1
    from custom_components.universal_room_automation import sensor as s
    cm = StubEntry({CONF_ENTRY_TYPE: ENTRY_TYPE_COORDINATOR_MANAGER}, entry_id="cm")
    a, b = s._person_profile_sensors(_hass(), cm)
    assert a.unique_id == "universal_room_automation_person_profile_oji_udezue"
    assert b.unique_id == "universal_room_automation_person_profile_ezinne"
    assert b.name == "Person Profile Ezinne"                            # L1: sensor label


def test_people_picker_label_from_id_rule():                             # L1
    form = run(_flow().async_step_people())
    sel = form["data_schema"].schema[next(iter(form["data_schema"].schema))]
    assert [o["label"] for o in sel.config["options"]] == ["Oji Udezue", "Ezinne"]


def test_profile_sensor_drops_deleted_room():                  # B3 + L2
    from custom_components.universal_room_automation import sensor as s
    cm = StubEntry({CONF_ENTRY_TYPE: ENTRY_TYPE_COORDINATOR_MANAGER}, options={
        CONF_PERSON_PROFILES: {"person.ezinne": {"rooms_bedroom": ["r_master", "r_gone"],
                                                 "rooms_bathroom": ["r_bath"]}}}, entry_id="cm")
    ez = s._person_profile_sensors(_hass(), cm)[1]
    attrs = ez.extra_state_attributes
    assert attrs["rooms"] == ["Master Bath", "Master Bedroom"]
    assert attrs["shared_room_owners"] == {}


def test_profile_sensors_dedupe_name_and_entity_forms():                 # L3
    from custom_components.universal_room_automation import sensor as s
    cm = StubEntry({CONF_ENTRY_TYPE: ENTRY_TYPE_COORDINATOR_MANAGER}, entry_id="cm")
    got = s._person_profile_sensors(_hass(tracked=("Ezinne", "person.ezinne")), cm)
    assert [x.entity_id for x in got] == ["sensor.ura_person_profile_ezinne"]


def test_room_named_home_never_matches():                                # L4
    m = {"Home": "r_home", "Den": "r_den"}
    assert pp.room_entry_id_for_name(m, " Home ") is None
    assert pp.room_entry_id_for_name(m, "away") is None
    assert pp.room_entry_id_for_name(m, " Den ") == "r_den"


def test_volume_bad_value_falls_back():                                  # L6
    assert pp.music_volume({"music_volume": "loud"}) == 0.30
    assert pp.music_volume({"music_volume": None}) == 0.30
