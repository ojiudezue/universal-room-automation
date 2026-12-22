"""ZONE-DIALOGS-CLEANUP-1 D2 + HOUSE-DIALOGS-CLEANUP-1 D4 (slice B), moved
to collapsed sections by FORM-CONDITIONAL-FIELDS-1 release 1 (D3).

The rarely-changed Zone Manager and House fields sit in each step's
collapsed ``advanced`` section (HA deprecated the profile Advanced mode):

- The keys live in the section, never at top level, whatever the flag says.
- I2: a stored value is pre-filled inside the section (one click away).
- I3: a save whose section was not sent never drops or overwrites a stored
  value (zone saves merge into the zone dict, House saves merge options),
  and a shared-thermostat sibling zone is not touched for those keys.
- Reload safety: a House save that changes one allowlisted key stays inside
  ``INTEGRATION_OPTIONS_RELOAD_SUPPRESS_KEYS`` (no reload).

Drives the REAL ``UniversalRoomAutomationOptionsFlow`` handlers with a stub
entry + MagicMock hass (same harness as the room trimmed-menu tests).
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest
import voluptuous as vol

from _room_menu_helpers import StubEntry, make_hass, render, run, schema_keys
from _forms_harness import frontend_submit
from custom_components.universal_room_automation import config_flow as cf
from custom_components.universal_room_automation.const import (
    CONF_AUTO_ENABLE_PERSON_DETECTION,
    CONF_CAMERA_PERSON_ENTITIES,
    CONF_CENSUS_BLE_CANCEL_ENABLED,
    CONF_CENSUS_CROSS_VALIDATION,
    CONF_CENSUS_DIVERGENCE_DOWNGRADE,
    CONF_CENSUS_HOLD_EXTERIOR,
    CONF_CENSUS_HOLD_INTERIOR,
    CONF_DOOR_GROUPS,
    CONF_DOOR_INTERIOR_NEIGHBOURS,
    CONF_EGRESS_CAMERAS,
    CONF_EGRESS_IDENTITY_ENABLED,
    CONF_EGRESS_IDENTITY_FAILSAFE_STRICT,
    CONF_ELECTRICITY_RATE,
    CONF_ENHANCED_CENSUS,
    CONF_ENTRY_TYPE,
    CONF_EXTERIOR_SNAPSHOT_OFFSET_S,
    CONF_FACE_RECOGNITION_ENABLED,
    CONF_GUEST_VLAN_SSID,
    CONF_HOUSE_DEVICE_POWER_SENSORS,
    CONF_KNOWN_FACE_GUESTS,
    CONF_FACE_NAME_ALIASES,
    CONF_MAIN_ENTRY_DOOR,
    CONF_OUTDOOR_DARK_LUX,
    CONF_PERIMETER_ALERT_HOURS_END,
    CONF_PERIMETER_ALERT_HOURS_START,
    CONF_PERIMETER_ALERT_NOTIFY_SERVICE,
    CONF_PERIMETER_ALERT_NOTIFY_TARGET,
    CONF_PERIMETER_CAMERAS,
    CONF_PERIMETER_ENRICHMENT_ENABLED,
    CONF_PERIMETER_ENRICHMENT_MAX_TOKENS,
    CONF_PERIMETER_ENRICHMENT_MODEL,
    CONF_PERIMETER_ENRICHMENT_PERSON_SENSORS,
    CONF_PERIMETER_ENRICHMENT_PROVIDER,
    CONF_PERIMETER_ENRICHMENT_PROVIDER_ID,
    CONF_PERIMETER_VEHICLE_HOURS_END,
    CONF_PERIMETER_VEHICLE_HOURS_START,
    CONF_PERSON_DATA_RETENTION,
    CONF_TRANSITION_DETECTION_WINDOW,
    CONF_ZONE_DESCRIPTION,
    CONF_ZONE_ENERGY_SENSORS,
    CONF_ZONE_PLAYER_MODE,
    CONF_ZONE_POWER_SENSORS,
    CONF_ZONE_ROOMS,
    CONF_ZONE_THERMOSTAT,
    ENTRY_TYPE_INTEGRATION,
    ENTRY_TYPE_ZONE,
    ENTRY_TYPE_ZONE_MANAGER,
    ZONE_PLAYER_MODE_FALLBACK,
    ZONE_PLAYER_MODE_INDEPENDENT,
)
from custom_components.universal_room_automation.domain_coordinators.energy_const import (
    CONF_ZONE_DYNAMIC_PRESET_RESET_OFFSET_GUEST,
    CONF_ZONE_DYNAMIC_PRESET_SLEEP_ENABLED,
)
from custom_components.universal_room_automation.domain_coordinators.hvac_const import (
    CONF_HVAC_AC_LOAD_SENSOR,
    CONF_HVAC_AC_RAMP_ZONE_ENABLED,
    DEFAULT_HVAC_AC_RAMP_ZONE_ENABLED,
)

ZONE = "Master Suite"
SIBLING = "Entertainment"
THERMO = "climate.zone_1"

# (step, key, non-default value) — D2 Advanced keys + O1 dead fields.
ZONE_ADVANCED = [
    ("zone_rooms", CONF_ZONE_DESCRIPTION, "a note"),
    ("zone_media", CONF_ZONE_PLAYER_MODE, ZONE_PLAYER_MODE_INDEPENDENT),
    ("zone_hvac", CONF_HVAC_AC_LOAD_SENSOR, "sensor.ac_power"),
    ("zone_hvac", CONF_HVAC_AC_RAMP_ZONE_ENABLED, not DEFAULT_HVAC_AC_RAMP_ZONE_ENABLED),
    ("zone_hvac", "hvac_thermostat_min_delta_f", 7.0),   # W1-C P2 (field range 3-10)
    ("zone_energy", CONF_ZONE_POWER_SENSORS, ["sensor.zone_power"]),
    ("zone_dynamic_preset", CONF_ZONE_DYNAMIC_PRESET_RESET_OFFSET_GUEST, False),
    ("zone_dynamic_preset", CONF_ZONE_DYNAMIC_PRESET_SLEEP_ENABLED, True),
]

# Factory-default stored zone (every Advanced key present AT its default).
ZONE_DEFAULTS = {
    CONF_ZONE_DESCRIPTION: "",
    CONF_ZONE_ROOMS: [],
    CONF_ZONE_PLAYER_MODE: ZONE_PLAYER_MODE_FALLBACK,
    CONF_ZONE_THERMOSTAT: THERMO,
    CONF_HVAC_AC_LOAD_SENSOR: "",
    CONF_HVAC_AC_RAMP_ZONE_ENABLED: DEFAULT_HVAC_AC_RAMP_ZONE_ENABLED,
    "hvac_thermostat_min_delta_f": 5.0,
    CONF_ZONE_POWER_SENSORS: [],
    CONF_ZONE_ENERGY_SENSORS: ["sensor.zone_energy"],
    CONF_ZONE_DYNAMIC_PRESET_RESET_OFFSET_GUEST: True,
    CONF_ZONE_DYNAMIC_PRESET_SLEEP_ENABLED: False,
}

# (step, key, non-default value) — D4 Advanced keys + O1 dead fields.
HOUSE_ADVANCED = [
    ("global_sensors", CONF_OUTDOOR_DARK_LUX, 123.0),
    ("global_sensors", CONF_ELECTRICITY_RATE, 0.31),
    ("energy_sensors", CONF_HOUSE_DEVICE_POWER_SENSORS, ["sensor.dev_power"]),
    ("person_tracking", CONF_PERSON_DATA_RETENTION, 30),
    ("person_tracking", CONF_TRANSITION_DETECTION_WINDOW, 60),
    ("camera_census", CONF_CENSUS_CROSS_VALIDATION, False),
    ("camera_census", CONF_CENSUS_DIVERGENCE_DOWNGRADE, False),
    ("camera_census", CONF_ENHANCED_CENSUS, False),
    ("camera_census", CONF_EGRESS_IDENTITY_FAILSAFE_STRICT, False),
    ("camera_census", CONF_CENSUS_BLE_CANCEL_ENABLED, False),
    ("camera_census", CONF_AUTO_ENABLE_PERSON_DETECTION, False),
    ("camera_census", CONF_CENSUS_HOLD_INTERIOR, 17),
    ("camera_census", CONF_CENSUS_HOLD_EXTERIOR, 11),
    # PLANNING_census_inputs_first D1 — Advanced-only door fields,
    # appended after the existing order; the three keys default to
    # empty values so `_adv` keeps them Advanced-marked.
    ("camera_census", CONF_DOOR_GROUPS, {"cam_a": "door_a"}),
    ("camera_census", CONF_DOOR_INTERIOR_NEIGHBOURS, {"door_a": ["camera.foo"]}),
    ("camera_census", CONF_MAIN_ENTRY_DOOR, "door_a"),
    ("perimeter_alerting", CONF_PERIMETER_ENRICHMENT_PROVIDER, "other"),
    ("perimeter_alerting", CONF_PERIMETER_ENRICHMENT_MODEL, "other-model"),
    ("perimeter_alerting", CONF_PERIMETER_ENRICHMENT_MAX_TOKENS, 900),
    ("perimeter_alerting", CONF_PERIMETER_ENRICHMENT_PROVIDER_ID, "prov-1"),
    ("perimeter_alerting", "crossing_vision_provider_id", "prov-2"),
    ("perimeter_alerting", CONF_PERIMETER_ENRICHMENT_PERSON_SENSORS, ["binary_sensor.p"]),
    ("perimeter_alerting", CONF_EXTERIOR_SNAPSHOT_OFFSET_S, 9),
]

# A full prior House save at factory defaults (every Advanced key present).
HOUSE_DEFAULTS = {
    CONF_OUTDOOR_DARK_LUX: cf.DEFAULT_OUTDOOR_DARK_LUX,
    CONF_ELECTRICITY_RATE: cf.DEFAULT_ELECTRICITY_RATE,
    CONF_HOUSE_DEVICE_POWER_SENSORS: [],
    CONF_PERSON_DATA_RETENTION: cf.DEFAULT_PERSON_DATA_RETENTION,
    CONF_TRANSITION_DETECTION_WINDOW: cf.DEFAULT_TRANSITION_WINDOW,
    CONF_CAMERA_PERSON_ENTITIES: ["camera.living"],
    CONF_EGRESS_CAMERAS: ["camera.front_door"],
    CONF_PERIMETER_CAMERAS: ["camera.yard"],
    CONF_FACE_RECOGNITION_ENABLED: cf.DEFAULT_FACE_RECOGNITION_ENABLED,
    CONF_EGRESS_IDENTITY_ENABLED: cf.DEFAULT_EGRESS_IDENTITY_ENABLED,
    CONF_KNOWN_FACE_GUESTS: [],
    CONF_GUEST_VLAN_SSID: "",
    CONF_CENSUS_CROSS_VALIDATION: True,
    CONF_CENSUS_DIVERGENCE_DOWNGRADE: cf.DEFAULT_CENSUS_DIVERGENCE_DOWNGRADE,
    CONF_ENHANCED_CENSUS: True,
    CONF_EGRESS_IDENTITY_FAILSAFE_STRICT: cf.DEFAULT_EGRESS_IDENTITY_FAILSAFE_STRICT,
    CONF_CENSUS_BLE_CANCEL_ENABLED: cf.DEFAULT_CENSUS_BLE_CANCEL_ENABLED,
    CONF_AUTO_ENABLE_PERSON_DETECTION: cf.DEFAULT_AUTO_ENABLE_PERSON_DETECTION,
    CONF_CENSUS_HOLD_INTERIOR: cf.DEFAULT_CENSUS_HOLD_INTERIOR_MINUTES,
    CONF_CENSUS_HOLD_EXTERIOR: cf.DEFAULT_CENSUS_HOLD_EXTERIOR_MINUTES,
    CONF_DOOR_GROUPS: {},
    CONF_DOOR_INTERIOR_NEIGHBOURS: {},
    CONF_MAIN_ENTRY_DOOR: "",
    CONF_PERIMETER_VEHICLE_HOURS_START: cf.DEFAULT_PERIMETER_VEHICLE_HOURS_START,
    CONF_PERIMETER_VEHICLE_HOURS_END: cf.DEFAULT_PERIMETER_VEHICLE_HOURS_END,
    CONF_PERIMETER_ENRICHMENT_ENABLED: cf.DEFAULT_PERIMETER_ENRICHMENT_ENABLED,
    CONF_PERIMETER_ENRICHMENT_PROVIDER: cf.DEFAULT_PERIMETER_ENRICHMENT_PROVIDER,
    CONF_PERIMETER_ENRICHMENT_PERSON_SENSORS: [],
    CONF_PERIMETER_ENRICHMENT_MODEL: cf.DEFAULT_PERIMETER_ENRICHMENT_MODEL,
    CONF_PERIMETER_ENRICHMENT_MAX_TOKENS: cf.DEFAULT_PERIMETER_ENRICHMENT_MAX_TOKENS,
    CONF_PERIMETER_ENRICHMENT_PROVIDER_ID: "",
    "crossing_vision_provider_id": "",
    CONF_EXTERIOR_SNAPSHOT_OFFSET_S: cf.DEFAULT_EXTERIOR_SNAPSHOT_OFFSET_S,
}


# --- harness ---------------------------------------------------------------

def _zm_flow(zones: dict, adv: bool = False):
    entry = StubEntry(
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_ZONE_MANAGER},
        options={"zones": {k: dict(v) for k, v in zones.items()}},
        entry_id="zm1",
    )
    hass = make_hass()

    def _update(e, **kw):
        if "options" in kw:
            e.options = kw["options"]
        if "data" in kw:
            e.data = kw["data"]
        return True

    hass.config_entries.async_update_entry = MagicMock(side_effect=_update)
    flow = cf.UniversalRoomAutomationOptionsFlow(entry)
    flow.hass = hass
    flow.context = {"show_advanced_options": adv}
    flow._selected_zone_name = ZONE
    return flow, entry


def _house_flow(options: dict, adv: bool = False):
    entry = StubEntry(
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_INTEGRATION},
        options=dict(options),
        entry_id="house1",
    )
    flow = cf.UniversalRoomAutomationOptionsFlow(entry)
    flow.hass = make_hass()
    flow.context = {"show_advanced_options": adv}
    return flow, entry


def _simple_submission(result, *, omit_sections: bool = True) -> dict:
    """What the frontend submits for an untouched form: every field's
    default, section fields nested under their section key. By default the
    collapsed section is left out (never expanded)."""
    return frontend_submit(result["data_schema"], omit_sections=omit_sections)


def _top(result) -> set:
    return schema_keys(result, top_level_only=True)


def _adv_keys(result) -> set:
    for marker, val in result["data_schema"].schema.items():
        if str(getattr(marker, "schema", marker)) == "advanced":
            return set(cf._collect_schema_defaults(val.schema))
    return set()


def _submit(flow, step, user_input):
    return run(getattr(flow, f"async_step_{step}")(dict(user_input)))


# --- D2 zone: classification ----------------------------------------------

@pytest.mark.parametrize("step,key,_val", ZONE_ADVANCED)
def test_zone_key_in_collapsed_section(step, key, _val):
    for adv in (False, True):
        flow, _ = _zm_flow({ZONE: ZONE_DEFAULTS}, adv=adv)
        res = render(flow, step)
        assert key not in _top(res), (step, key)
        assert key in _adv_keys(res), (step, key)


@pytest.mark.parametrize("step,key,val", ZONE_ADVANCED)
def test_zone_i2_non_default_value_forces_render(step, key, val):
    flow, _ = _zm_flow({ZONE: {**ZONE_DEFAULTS, key: val}}, adv=False)
    assert key in schema_keys(render(flow, step)), (step, key, val)


def test_zone_hvac_first_screen_is_thermostat_only():
    flow, _ = _zm_flow({ZONE: {CONF_ZONE_THERMOSTAT: THERMO}}, adv=False)
    res = render(flow, "zone_hvac")
    # DPM-PER-ZONE-HEAT-1 Build 2: + the collapsed "Zone comfort ranges" section.
    assert _top(res) == {CONF_ZONE_THERMOSTAT, "advanced", "zone_comfort_ranges"}
    assert "advanced_hint" not in (res.get("description_placeholders") or {})
    # W1-C P2 "Min heat/cool gap" + the two AC overrun fields.
    assert _adv_keys(res) == {
        CONF_HVAC_AC_LOAD_SENSOR, CONF_HVAC_AC_RAMP_ZONE_ENABLED,
        "hvac_thermostat_min_delta_f",
        "hvac_thermostat_hold_style",  # DPM-PER-ZONE-HEAT-1 B1: per-zone ecobee hold style
    }


def test_zone_hvac_min_delta_field_range_is_3_to_10_default_5():
    """W1-C P2 fix (D MED-2), floor lowered 5 -> 3 by WIGTON-NARROW-RANGES-1:
    the min heat/cool gap field accepts 3-10 °F, default still 5."""
    flow, _ = _zm_flow({ZONE: {CONF_ZONE_THERMOSTAT: THERMO}}, adv=True)
    res = render(flow, "zone_hvac")
    sec = next(v for m, v in res["data_schema"].schema.items()
               if str(getattr(m, "schema", m)) == "advanced")
    for marker, sel in sec.schema.schema.items():
        if str(marker) == "hvac_thermostat_min_delta_f":
            cfg = sel.config
            assert (cfg["min"], cfg["max"], cfg["step"]) == (3, 10, 1)
            assert marker.default() == 5.0
            break
    else:
        raise AssertionError("min delta field not rendered")


def test_zone_legacy_entry_i2_and_hidden():
    """Legacy ENTRY_TYPE_ZONE entries use the same rule on merged data."""
    entry = StubEntry(
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_ZONE, "zone_name": ZONE},
        options={CONF_ZONE_PLAYER_MODE: ZONE_PLAYER_MODE_FALLBACK},
        entry_id="z1",
    )
    flow = cf.UniversalRoomAutomationOptionsFlow(entry)
    flow.hass = make_hass()
    flow.context = {"show_advanced_options": False}
    flow._selected_zone_name = None
    flow._selected_zone_entry_id = None
    res = render(flow, "zone_media")
    assert CONF_ZONE_PLAYER_MODE in _adv_keys(res)
    assert CONF_ZONE_PLAYER_MODE not in _top(res)
    entry.options = {CONF_ZONE_PLAYER_MODE: ZONE_PLAYER_MODE_INDEPENDENT}
    sec = next(v for m, v in render(flow, "zone_media")["data_schema"].schema.items()
               if str(getattr(m, "schema", m)) == "advanced")
    assert cf._collect_schema_defaults(sec.schema)[CONF_ZONE_PLAYER_MODE] == \
        ZONE_PLAYER_MODE_INDEPENDENT


# --- D2 zone: I3 save guard -------------------------------------------------

ZONE_SAVE_STEPS = ["zone_rooms", "zone_media", "zone_hvac", "zone_energy",
                   "zone_dynamic_preset"]


@pytest.mark.parametrize("step", ZONE_SAVE_STEPS)
def test_zone_i3_simple_save_keeps_hidden_values(step):
    flow, entry = _zm_flow({ZONE: ZONE_DEFAULTS}, adv=False)
    sub = _simple_submission(render(flow, step))
    hidden = {k for s, k, _ in ZONE_ADVANCED if s == step}
    assert not (hidden & set(sub)), "fixture: section keys must not be submitted"
    if step == "zone_rooms":
        sub["zone_name"] = ZONE
    _submit(flow, step, sub)
    saved = entry.options["zones"][ZONE]
    for key in hidden:
        assert key in saved, (step, key)
        assert saved[key] == ZONE_DEFAULTS[key], (step, key, saved[key])


def test_zone_rooms_save_keeps_description_when_not_submitted():
    """A stored description survives a save whose form did not carry it."""
    flow, entry = _zm_flow({ZONE: {**ZONE_DEFAULTS, CONF_ZONE_DESCRIPTION: "kept"}})
    _submit(flow, "zone_rooms", {"zone_name": ZONE, "zone_is_outdoor": False})
    assert entry.options["zones"][ZONE][CONF_ZONE_DESCRIPTION] == "kept"


def test_zone_rooms_legacy_save_keeps_description_when_not_submitted():
    entry = StubEntry(
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_ZONE, "zone_name": ZONE},
        options={CONF_ZONE_DESCRIPTION: "kept"},
        entry_id="z1",
    )
    flow = cf.UniversalRoomAutomationOptionsFlow(entry)
    hass = make_hass()
    hass.config_entries.async_update_entry = MagicMock()
    flow.hass = hass
    flow.context = {"show_advanced_options": False}
    flow._selected_zone_name = None
    flow._selected_zone_entry_id = None
    _submit(flow, "zone_rooms", {"zone_name": ZONE})
    opts = hass.config_entries.async_update_entry.call_args.kwargs["options"]
    assert opts[CONF_ZONE_DESCRIPTION] == "kept"


@pytest.mark.parametrize("step", ["zone_hvac", "zone_energy", "zone_dynamic_preset"])
def test_zone_i3_sibling_hidden_values_untouched(step):
    """A shared-thermostat sibling with DIFFERENT hidden values keeps them:
    the mirror only carries keys that were on the form."""
    sib = dict(ZONE_DEFAULTS)
    for s, key, val in ZONE_ADVANCED:
        if s == step:
            sib[key] = val
    flow, entry = _zm_flow({ZONE: ZONE_DEFAULTS, SIBLING: sib}, adv=False)
    sub = _simple_submission(render(flow, step))
    _submit(flow, step, sub)
    saved_sib = entry.options["zones"][SIBLING]
    for s, key, val in ZONE_ADVANCED:
        if s == step:
            assert saved_sib[key] == val, (step, key, saved_sib[key])


def test_zone_mirror_sets_unchanged():
    assert cf.MIRROR_KEYS_ZONE_HVAC == frozenset({
        "zone_thermostat", "hvac_ac_load_sensor", "hvac_ac_ramp_zone_enabled",
        "zone_vacancy_sweep_enabled",
        "hvac_thermostat_min_delta_f",  # W1-C P2: a property of the thermostat
        "hvac_thermostat_hold_style",  # DPM-PER-ZONE-HEAT-1 B1: a property of the thermostat
        # DPM-PER-ZONE-HEAT-1 B2: per-zone comfort ranges (a property of the thermostat).
        "hvac_zone_range_home_heat", "hvac_zone_range_home_cool",
        "hvac_zone_range_sleep_heat", "hvac_zone_range_sleep_cool",
        "hvac_zone_range_away_heat", "hvac_zone_range_away_cool",
        "hvac_zone_range_vacation_heat", "hvac_zone_range_vacation_cool",
    })
    assert cf.MIRROR_KEYS_ZONE_ENERGY == frozenset({
        "zone_power_sensors", "zone_energy_sensors",
    })
    assert cf.MIRROR_KEYS_ZONE_DPM == frozenset({
        "zone_dynamic_preset_enabled", "zone_dynamic_preset_offset",
        "zone_dynamic_preset_reset_offset_guest",
        "zone_dynamic_preset_sleep_enabled",
    })
    for name in ("ROOMS", "MEDIA", "PERSONS", "CAMERAS"):
        assert getattr(cf, f"MIRROR_KEYS_ZONE_{name}") == frozenset()


# --- D4 House: classification ----------------------------------------------

@pytest.mark.parametrize("step,key,_val", HOUSE_ADVANCED)
def test_house_key_in_collapsed_section(step, key, _val):
    for adv in (False, True):
        flow, _ = _house_flow(HOUSE_DEFAULTS, adv=adv)
        res = render(flow, step)
        assert key not in _top(res), (step, key)
        assert key in _adv_keys(res), (step, key)


@pytest.mark.parametrize("step,key,val", HOUSE_ADVANCED)
def test_house_i2_non_default_value_forces_render(step, key, val):
    flow, _ = _house_flow({**HOUSE_DEFAULTS, key: val}, adv=False)
    assert key in schema_keys(render(flow, step)), (step, key, val)


def test_house_i2_value_in_entry_data_also_forces_render():
    entry = StubEntry(
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_INTEGRATION, CONF_OUTDOOR_DARK_LUX: 50.0},
        options={}, entry_id="house1",
    )
    flow = cf.UniversalRoomAutomationOptionsFlow(entry)
    flow.hass = make_hass()
    flow.context = {"show_advanced_options": False}
    assert CONF_OUTDOOR_DARK_LUX in schema_keys(render(flow, "global_sensors"))


def test_camera_census_first_screen_has_seven_fields():
    flow, _ = _house_flow({}, adv=False)
    res = render(flow, "camera_census")
    assert _top(res) - {"advanced"} == {
        CONF_CAMERA_PERSON_ENTITIES, CONF_EGRESS_CAMERAS, CONF_PERIMETER_CAMERAS,
        CONF_FACE_RECOGNITION_ENABLED, CONF_EGRESS_IDENTITY_ENABLED,
        CONF_KNOWN_FACE_GUESTS, CONF_GUEST_VLAN_SSID,
    }
    # 15 pre-cycle + 3 door fields (D1 census_inputs_first) + perimeter
    # zone sensors (v5.107.0) + face name aliases (v5.107.1) + interior
    # vision switch default (VISION-INTERIOR-SIGHTINGS-1) = 21; 14 of them in
    # the collapsed section.
    assert len(schema_keys(res)) == 21
    assert len(_adv_keys(res)) == 14


def test_camera_census_field_order():
    flow, _ = _house_flow({}, adv=True)
    order = [getattr(m, "schema", m)
             for m in render(flow, "camera_census")["data_schema"].schema]
    assert order[:7] == [
        CONF_CAMERA_PERSON_ENTITIES, CONF_EGRESS_CAMERAS, CONF_PERIMETER_CAMERAS,
        CONF_FACE_RECOGNITION_ENABLED, CONF_EGRESS_IDENTITY_ENABLED,
        CONF_KNOWN_FACE_GUESTS, CONF_GUEST_VLAN_SSID,
    ]


def test_house_steps_pass_no_advanced_hint():
    for step in ("global_sensors", "energy_sensors", "person_tracking",
                 "camera_census", "perimeter_alerting"):
        flow, _ = _house_flow(HOUSE_DEFAULTS, adv=False)
        res = render(flow, step)
        assert "advanced_hint" not in (res.get("description_placeholders") or {}), step


# --- D4 House: I3 save guard ------------------------------------------------

@pytest.mark.parametrize("step", sorted({s for s, _, _ in HOUSE_ADVANCED}))
def test_house_i3_simple_save_keeps_hidden_values(step):
    flow, _ = _house_flow(HOUSE_DEFAULTS, adv=False)
    sub = _simple_submission(render(flow, step))
    hidden = {k for s, k, _ in HOUSE_ADVANCED if s == step}
    assert not (hidden & set(sub))
    res = _submit(flow, step, sub)
    for key in hidden:
        assert key in res["data"], (step, key)
        assert res["data"][key] == HOUSE_DEFAULTS[key], (step, key)


# --- D4 House: reload safety ------------------------------------------------

_PKG = "custom_components.universal_room_automation"


def _real_ura():
    """Return the REAL integration package.

    Other test files replace ``sys.modules[_PKG]`` with a bare stub module;
    in a combined run that stub lacks ``_async_update_listener`` /
    ``INTEGRATION_OPTIONS_RELOAD_SUPPRESS_KEYS``. When the cached entry is a
    stub, import the real package against a clean module cache and then put
    the other files' entries back so their stubs are left undisturbed."""
    import importlib
    import sys

    cached = sys.modules.get(_PKG)
    if cached is not None and hasattr(cached, "_async_update_listener"):
        return cached
    saved = {k: v for k, v in sys.modules.items()
             if k == _PKG or k.startswith(_PKG + ".")}
    for k in saved:
        del sys.modules[k]
    try:
        real = importlib.import_module(_PKG)
    finally:
        for k in [k for k in sys.modules if k == _PKG or k.startswith(_PKG + ".")]:
            del sys.modules[k]
        sys.modules.update(saved)
    return real

def _listener_reloads(pre: dict, post: dict) -> bool:
    """Drive the real integration branch of ``_async_update_listener``.

    Returns True when it schedules a reload. The per-key dispatch is stubbed
    to succeed (fresh-read keys are vacuous there anyway)."""
    ura = _real_ura()

    hass = MagicMock()
    hass.data = {ura.DOMAIN: {"integration_last_applied_options": {"house1": dict(pre)}}}
    entry = MagicMock()
    entry.entry_id = "house1"
    entry.title = "URA"
    entry.data = {CONF_ENTRY_TYPE: ENTRY_TYPE_INTEGRATION}
    entry.options = dict(post)
    orig = ura._dispatch_integration_key_signals
    ura._dispatch_integration_key_signals = lambda h, e, keys: set(keys)
    try:
        run(ura._async_update_listener(hass, entry))
    finally:
        ura._dispatch_integration_key_signals = orig
    reloaded = hass.async_create_task.called
    if reloaded:
        hass.async_create_task.call_args.args[0].close()
    return reloaded


@pytest.mark.parametrize("step,key,val", [
    ("camera_census", CONF_KNOWN_FACE_GUESTS, ["Ojini"]),
    ("camera_census", CONF_FACE_NAME_ALIASES, ["Oji=oji_udezue"]),
    # VISION-INTERIOR-SIGHTINGS-1: the switch default, changed to off.
    ("camera_census", "interior_vision_enabled", False),
    ("perimeter_alerting", CONF_PERIMETER_ENRICHMENT_ENABLED, True),
])
def test_house_simple_save_one_allowlisted_key_does_not_reload(step, key, val):
    ura = _real_ura()

    assert key in ura.INTEGRATION_OPTIONS_RELOAD_SUPPRESS_KEYS
    flow, _ = _house_flow(HOUSE_DEFAULTS, adv=False)
    sub = _simple_submission(render(flow, step), omit_sections=False)
    if key in sub.get("advanced", {}):
        sub["advanced"][key] = val  # the field lives in the section
    else:
        sub[key] = val
    post = _submit(flow, step, sub)["data"]
    changed = {k for k in HOUSE_DEFAULTS.keys() | post.keys()
               if HOUSE_DEFAULTS.get(k) != post.get(k)}
    assert changed == {key}, sorted(changed)
    assert changed <= ura.INTEGRATION_OPTIONS_RELOAD_SUPPRESS_KEYS
    assert _listener_reloads(HOUSE_DEFAULTS, post) is False


def test_perimeter_save_with_retired_keys_reloads_once():
    """Plan review finding 3: an entry still holding the 4 retired keys
    reloads on its first perimeter save (the pop changes them). Accepted,
    pre-existing, one-time."""
    pre = {
        **HOUSE_DEFAULTS,
        CONF_PERIMETER_ALERT_NOTIFY_SERVICE: "notify.x",
        CONF_PERIMETER_ALERT_NOTIFY_TARGET: "t",
        CONF_PERIMETER_ALERT_HOURS_START: 22,
        CONF_PERIMETER_ALERT_HOURS_END: 6,
    }
    flow, _ = _house_flow(pre, adv=False)
    sub = _simple_submission(render(flow, "perimeter_alerting"))
    post = _submit(flow, "perimeter_alerting", sub)["data"]
    assert _listener_reloads(pre, post) is True
    # Second save from the cleaned state does not reload.
    flow, _ = _house_flow(post, adv=False)
    sub = _simple_submission(render(flow, "perimeter_alerting"))
    sub[CONF_PERIMETER_ENRICHMENT_ENABLED] = True
    post2 = _submit(flow, "perimeter_alerting", sub)["data"]
    assert _listener_reloads(post, post2) is False


# --- shared helper: vol.All back-reference ----------------------------------

def test_schema_walkers_treat_vol_all_as_leaf():
    """vol.All keeps a back-reference to its parent schema in ``.schema``;
    the walker must not recurse into it (the weather-comfort form has a
    vol.All offset field)."""
    schema = vol.Schema({
        vol.Optional("offset", default=1.0): vol.All(
            vol.Coerce(float), vol.Range(min=0.0, max=3.0)),
        vol.Optional("flag", default=True): bool,
    })
    assert cf._collect_schema_defaults(schema) == {"offset": 1.0, "flag": True}


# --- LOW-1 (Bug Class #63): cleared text field vs non-empty default ---------

@pytest.mark.parametrize("value,default,expected", [
    ("", "llmvision", True),
    ("", "gpt-4o-mini", True),
    ("", "", False),
    ("", None, False),
    ("", vol.UNDEFINED, False),
    (None, "llmvision", False),
    ("llmvision", "llmvision", False),
    ("openai", "llmvision", True),
])
def test_value_is_non_default_empty_string(value, default, expected):
    assert cf._value_is_non_default(value, default) is expected


# --- PERIMETER-FP D1 (v5.107.0): zone-sensor field save semantics --------

_ZS = "perimeter_zone_sensors"


def test_zone_sensors_untouched_empty_not_added():
    """An untouched empty list must not appear as a NEW options key (it would
    turn an otherwise reload-suppressed census save into a reload)."""
    flow, _ = _house_flow({}, adv=True)
    res = _submit(flow, "camera_census", {_ZS: []})
    assert _ZS not in res["data"]


def test_zone_sensors_set_and_cleared_round_trip():
    z = ["binary_sensor.utilities_ptz_property_person_occupancy"]
    flow, _ = _house_flow({}, adv=True)
    res = _submit(flow, "camera_census", {_ZS: z})
    assert res["data"][_ZS] == z
    flow2, _ = _house_flow({_ZS: z}, adv=False)
    assert _ZS in _adv_keys(render(flow2, "camera_census"))  # in the section
    res2 = _submit(flow2, "camera_census", {_ZS: []})
    assert res2["data"][_ZS] == []  # clearing an existing list is kept
