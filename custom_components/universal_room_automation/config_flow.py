"""Config flow for Universal Room Automation v3.6.24."""
# v4.5.2 D1: PEP 563 deferred annotation evaluation. See automation.py
# for rationale.
from __future__ import annotations

#
# Universal Room Automation vv4.5.0.4
# Build: 2026-01-05
# File: config_flow.py
# v3.3.3: Added manage_zones to integration options menu
# v3.3.3: Zone configuration accessible from integration entry
# v3.3.1: Added music_following and zone_media options steps
# v3.3.1: Fixed person_tracking missing from strings.json
# v3.2.4: CONF_SCANNER_AREAS replaces CONF_PHONE_TRACKER for person tracking
#

import asyncio
import json
import logging
import re
import time
import uuid
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers import entity_registry as er
from homeassistant.const import CONF_NAME

try:  # Bathroom-exhaust intelligence cycle: hoisted from function-local so the
    # cycle_b test harness (which strips HA mocks after config_flow import)
    # doesn't ModuleNotFoundError when async_step_climate is later invoked
    # under a torn-down mock tree. Pre-existing `fan_recheck_advanced` section
    # uses still import it function-local; keep that pattern there.
    from homeassistant.data_entry_flow import section as _ha_section
except Exception:  # noqa: BLE001 — tests may mock without data_entry_flow
    def _ha_section(schema, options=None):  # type: ignore[no-redef]
        return schema

_LOGGER = logging.getLogger(__name__)


from typing import Any, Final  # noqa: E402

# FORM-CONDITIONAL-FIELDS-1 release 1 (D2/D3): HA deprecated the profile
# "Advanced mode" (it always reads True until it is removed in 2027.6).
# Rarely-changed fields now live in a collapsed section keyed ``advanced``
# on each step. A section's fields arrive as a nested dict, so every
# submit handler on such a step flattens first (``_flatten_sections``).
ADVANCED_SECTION: Final = "advanced"


def _advanced_section(fields: dict):
    """A collapsed ``advanced`` section holding ``fields``."""
    return _ha_section(vol.Schema(fields), {"collapsed": True})


def _is_section(val) -> bool:
    """True when ``val`` is HA's ``data_entry_flow.section``.

    The ``_ha_section`` fallback (no HA) returns the bare inner schema,
    which this cannot see; ``test_section_key_collisions_none`` asserts the
    real class is in use so a mocked harness fails loudly.
    """
    return isinstance(_ha_section, type) and isinstance(val, _ha_section)


def _schema_items(schema) -> dict:
    items = getattr(schema, "schema", schema)
    return items if isinstance(items, dict) else {}


def _section_keys(schema) -> list[str]:
    """Section keys of ``schema``, or the names when given a list/tuple."""
    if isinstance(schema, (list, tuple, set, frozenset)):
        return [str(k) for k in schema]
    return [
        str(getattr(marker, "schema", marker))
        for marker, val in _schema_items(schema).items()
        if _is_section(val)
    ]


# GARAGE-ONE-STEP-TURN-ON-1 D2: the Security step's garage section key and the
# value of the "<name>'s iPhone" pick that means "none".
GARAGE_ADVANCED_SECTION = "garage_advanced"


GARAGE_CAR_LABEL_SUFFIX = ": Inside-garage car cameras (optional — URA finds these)"


def _garage_car_label(door_label: str) -> str:
    """Form key of a door's inside-garage car-camera override field."""
    return f"{door_label}{GARAGE_CAR_LABEL_SUFFIX}"


def _garage_car_derived_line(flow: Any, by_label: dict[str, str]) -> str:
    """The car cameras URA currently uses per door, read from the running
    GarageAutoController's last inputs (same idea as the People step's
    ``garage_derived`` line). Empty when nothing is running yet."""
    try:
        dom = (getattr(getattr(flow, "hass", None), "data", None) or {}).get(DOMAIN) or {}
        mgr = dom.get("coordinator_manager")
        sec = mgr.coordinators.get("security") if mgr is not None else None
        ga = getattr(sec, "garage_auto", None)
        cache = getattr(ga, "_inputs_cache", None) or {}
    except Exception:  # noqa: BLE001
        return ""
    lines = []
    for label, door in by_label.items():
        res = cache.get(door)
        if res is None and ga is not None:
            try:
                res = ga.door_inputs(door)  # resolve now when not yet cached
            except Exception:  # noqa: BLE001
                res = None
        car = getattr(res, "car", None)
        if car is None:
            continue
        cams = ", ".join(getattr(car, "cameras", None) or []) or "none found"
        lines.append(f"{label}: {cams} ({getattr(car, 'source', '?')})")
    return ("Car cameras in use now - " + "; ".join(lines) + ".") if lines else ""
GARAGE_PHONE_PICK_NONE = "none"
# One-step plan §5 item 3: one-tap car-Bluetooth pick on People -> garage
# overrides (form-only key; the pick is saved into car_bluetooth).
PEOPLE_CAR_BT_PICK = "car_bluetooth_pick"


def _garage_open_is_off(flow: Any) -> bool:
    """True only when the calibrator reports ``garage_open`` state ``off``.
    No calibrator / unregistered / any other state = False (tick hidden)."""
    from .domain_coordinators.decision_calibration import OFF as _CAL_OFF  # noqa: PLC0415

    cal = (getattr(getattr(flow, "hass", None), "data", None) or {}).get(
        DOMAIN, {}
    ).get("decision_calibrator")
    if cal is None:
        return False
    try:
        return cal.result("garage_open").state == _CAL_OFF
    except Exception:  # noqa: BLE001
        return False


async def _garage_one_step_context(flow) -> dict:
    """D2.1: per-resident summary lines and the iCloud3 iPhone picks.

    Lines come from the ONE derivation (``garage_derive``). A pick is offered
    only to a resident with no derivable phone and no explicit phone, and
    only for iCloud3 iPhones joined to their tracker through the device
    identifier. Never raises: a missing registry / producer shows nothing.
    """
    out: dict = {"lines": [], "picks": {}}
    try:
        from homeassistant.helpers import device_registry as dr
        from homeassistant.helpers import entity_registry as er
        from homeassistant.util import dt as _dt_util

        from .const import CONF_GARAGE_OPEN_REQUIRED_SIGNALS, GARAGE_OPEN_REQUIRED_SIGNALS
        from .domain_coordinators.security_lock_regime import is_resident
        from .garage_derive import (
            async_icloud3_index, derive_person_inputs, icloud3_pick_options,
            icloud3_used_phone_trackers, setup_status, summary_line,
            trackers_on_any_person,
        )
        from .person_ids import display_of
        from .person_profiles import get_person_profile, phone_trackers, profiles_from_options

        hass = flow.hass
        opts = dict(flow._config_entry.options or {})
        now = _dt_util.utcnow()
        reg = er.async_get(hass)
        dom = (getattr(hass, "data", None) or {}).get(DOMAIN) or {}
        prod = dom.get("arrival_approach")
        residents = sorted(
            st.entity_id for st in hass.states.async_all("person")
            if is_resident(getattr(st, "entity_id", None), opts)
        )
        required = opts.get(CONF_GARAGE_OPEN_REQUIRED_SIGNALS, GARAGE_OPEN_REQUIRED_SIGNALS)
        need_pick = []
        for p in residents:
            prof = get_person_profile(opts, p) or {}
            d = prod.derived(p) if prod is not None else None
            if d is None:
                d = derive_person_inputs(hass, p, prof, opts, {}, reg=reg, now=now)
            status, reason = setup_status(d, required=required or ())
            out["lines"].append(summary_line(hass, d, status, reason))
            if not d.phones and not phone_trackers(prof):
                need_pick.append((p, list(getattr(d, "login_candidates", None) or [])))
        if need_pick:
            # D-LOW-1: never offer a tracker another person already owns
            # (on a person.* or in a profile).
            taken = (icloud3_used_phone_trackers(profiles_from_options(opts))
                     | trackers_on_any_person(hass))
            index = await async_icloud3_index(hass, now)
            ic3 = icloud3_pick_options(reg, dr.async_get(hass), index, taken)
            for p, login in need_pick:
                # D-HIGH-1: a phone on the person's HA login is offered, never
                # assumed; it counts only once picked here.
                mine = []
                for tid in login:
                    if tid in taken:
                        continue
                    st = hass.states.get(tid)
                    fname = (getattr(st, "attributes", None) or {}).get("friendly_name") or tid
                    mine.append({"value": tid, "label": f"{fname} (HA app, {display_of(p)}'s login)"})
                options = [*mine, *ic3]
                if options:
                    out["picks"][f"{display_of(p)}'s phone"] = {
                        "person": p,
                        "options": [*options, {"value": GARAGE_PHONE_PICK_NONE,
                                               "label": "none"}],
                    }
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Garage one-step: setup context unavailable", exc_info=True)
    return out


def _flatten_sections(user_input, schema) -> tuple[dict, frozenset]:
    """Pop every section dict out of ``user_input`` and merge its keys up.

    ``schema`` is the step schema (sections found by type) or an explicit
    list of section keys. A section key that is absent or not a dict is
    dropped. A section key wins over a same-named top-level key
    (collisions are prevented at build time; logged here at debug, never
    raised). Returns ``(flat, present)``: ``present`` is the set of section
    keys whose dict was in the raw submit (the clear-on-absent rule).
    """
    raw = dict(user_input or {})
    keys = _section_keys(schema)
    flat = {k: v for k, v in raw.items() if k not in keys}
    present: set = set()
    for sk in keys:
        inner = raw.get(sk)
        if not isinstance(inner, dict):
            continue
        present.add(sk)
        for k, v in inner.items():
            if k in flat:
                _LOGGER.debug(
                    "section %s: key %s collides with a top-level key", sk, k,
                )
            flat[k] = v
    return flat, frozenset(present)


_VISIBLE_MARKER_CACHE: list = []  # [marker class or None], resolved once


def _visible_marker():
    """HA 2026.11 ``data_entry_flow.Optional`` when it takes ``visible``.

    Checked once with ``inspect.signature`` and cached. None on older HA
    (the 2026.2.3 test venv has no such marker), in which case ``_cond``
    falls back to a plain ``vol.Optional`` and every field shows.
    """
    if not _VISIBLE_MARKER_CACHE:
        marker = None
        try:
            import inspect
            from homeassistant import data_entry_flow as _def
            cand = getattr(_def, "Optional", None)
            if cand is not None and "visible" in inspect.signature(cand.__init__).parameters:
                marker = cand
        except Exception:  # noqa: BLE001 — feature detect only
            marker = None
        _VISIBLE_MARKER_CACHE.append(marker)
    return _VISIBLE_MARKER_CACHE[0]


def _cond(key: str, cond, default=vol.UNDEFINED, description=None):
    """An optional field shown only while ``cond`` holds (arc step 8 §5.2).

    ``cond`` is a FieldCondition dict or a list of them (ANDed), each naming
    a field in the same section. On HA with the ``visible`` marker the field
    is hidden (and HA drops its value) when the condition fails; otherwise
    it is a plain ``vol.Optional`` and the step description says "used when
    X is on". Readers apply toggle-off semantics either way.
    """
    kwargs: dict = {}
    if default is not vol.UNDEFINED:
        kwargs["default"] = default
    if description is not None:
        kwargs["description"] = description
    marker = _visible_marker()
    if marker is not None:
        return marker(key, visible=cond, **kwargs)
    return vol.Optional(key, **kwargs)


def _absent_field_defaults(schema, user_input) -> dict:
    """Create-flow backfill (FORM-CONDITIONAL-FIELDS-1 §3, release 1 = case a).

    For every section whose dict was absent (or not a dict) in the raw
    ``user_input`` (never expanded), return its inner fields' marker
    ``default=`` values. ``suggested_value`` is never read, and a field
    cleared inside a present section is never filled.
    """
    raw = user_input or {}
    out: dict = {}
    for marker, val in _schema_items(schema).items():
        if not _is_section(val):
            continue
        if isinstance(raw.get(str(getattr(marker, "schema", marker))), dict):
            continue
        for k, d in _collect_schema_defaults(val.schema).items():
            if d is not vol.UNDEFINED:
                out[k] = d
    return out


# Natural phrasing per room type for the trimmed-menu hint.
_ROOM_TYPE_PHRASE: Final = {
    "generic": "a room",
    "utility": "a utility room",
    "infrastructure": "an equipment room",
}


def _room_type_phrase(label: str) -> str:
    label = label or "room"
    if label in _ROOM_TYPE_PHRASE:
        return _ROOM_TYPE_PHRASE[label]
    article = "an" if label[:1].lower() in "aeiou" else "a"
    return f"{article} {label}"


def room_menu_hint(room_type_label: str, trimmed: bool) -> str:
    """Hint line for the room options menu (ROOM-TYPE-TRIMMED-MENU-1 D8.3)."""
    if trimmed:
        return (
            f"Showing the settings {_room_type_phrase(room_type_label)} "
            "usually needs. Pick More settings for the rest."
        )
    return ""


def _value_is_non_default(value, factory_default) -> bool:
    """True when a stored value differs from the factory default.

    ROOM-TYPE-TRIMMED-MENU-1 D3: lists/dicts are "in use" iff non-empty;
    a factory default that is absent (UNDEFINED/None) means any non-empty
    stored value is in use; a stored "" is in use only when the factory
    default is a non-empty string; otherwise plain inequality.
    """
    if isinstance(value, (list, tuple, set, dict)):
        return bool(value)
    if value == "" and isinstance(factory_default, str) and factory_default:
        # Bug Class #63: a cleared text field whose factory default is a
        # non-empty string changes runtime behaviour, so it is "in use".
        return True
    if value is None or value == "" or value is vol.UNDEFINED:
        return False
    if factory_default is vol.UNDEFINED or factory_default is None:
        return True
    return value != factory_default


def guess_room_type_from_area(area_name: str | None) -> str:
    """S2: guess a room type from an HA area name via ROOM_TYPE_AREA_KEYWORDS.

    First lowercase-substring match wins; no match -> generic.
    """
    lname = (area_name or "").lower()
    for keyword, room_type in ROOM_TYPE_AREA_KEYWORDS:
        if keyword in lname:
            return room_type
    return ROOM_TYPE_GENERIC


def room_type_defaults(room_type: str) -> dict:
    """Fields the single-room chain derives from the room TYPE when the
    operator does not change them: timeout (room_setup), wet room and
    guest room (room_class defaults). Shared by both create paths."""
    seed = ROOM_TYPE_FEATURE_DEFAULTS.get(room_type, {})
    return {
        CONF_OCCUPANCY_TIMEOUT: ROOM_TYPE_TIMEOUTS.get(
            room_type, DEFAULT_OCCUPANCY_TIMEOUT
        ),
        CONF_WET_ROOM: bool(seed.get(CONF_WET_ROOM, False)),
        CONF_ROOM_IS_GUEST_ROOM: False,
    }


def area_sensor_defaults(prefill: dict) -> dict:
    """What sensors_confirm stores when submitted unchanged.

    Multi-select buckets carry the ranked list (or ``[]``); single-entity
    buckets carry the top guess and are ABSENT when there is no guess
    (an untouched empty single selector submits nothing).
    """
    out = {
        CONF_MOTION_SENSORS: list(prefill.get("motion") or []),
        CONF_MMWAVE_SENSORS: [],
        CONF_OCCUPANCY_SENSORS: list(prefill.get("occupancy") or []),
    }
    for key, bucket in (
        (CONF_TEMPERATURE_SENSOR, "temperature"),
        (CONF_HUMIDITY_SENSOR, "humidity"),
        (CONF_ILLUMINANCE_SENSOR, "illuminance"),
        (CONF_DOOR_SENSORS, "door"),
        (CONF_WATER_LEAK_SENSOR, "water"),
    ):
        guess = prefill.get(bucket) or []
        if guess:
            out[key] = guess[0]
    return out


def area_device_defaults(prefill: dict) -> dict:
    """What devices_confirm stores when submitted unchanged."""
    return {
        CONF_LIGHTS: list(prefill.get("lights") or []),
        CONF_AUTO_SWITCHES: list(prefill.get("switches") or []),
        CONF_FANS: list(prefill.get("fans") or []),
        CONF_HUMIDITY_FANS: [],
        CONF_COVERS: list(prefill.get("covers") or []),
    }


def build_area_room_data(
    *, name: str, room_type: str, area_id: str, prefill: dict
) -> dict:
    """S2 shared builder (plan-review finding 4): area -> room data.

    PURE. Returns the room working data the single-room chain holds at
    room_summary when every pre-filled screen is submitted unchanged.
    The single chain reads its form defaults from the SAME helpers
    (``room_type_defaults`` / ``area_sensor_defaults`` /
    ``area_device_defaults``), so bulk-vs-single parity is structural.
    Finalisation (type seed, light capability, entry framing) is shared
    via ``ConfigFlow._finalize_room_data``.
    """
    data = {
        CONF_ROOM_NAME: name,
        CONF_ROOM_TYPE: room_type,
        CONF_AREA_ID: area_id,
    }
    data.update(room_type_defaults(room_type))
    data.update(area_sensor_defaults(prefill))
    data.update(area_device_defaults(prefill))
    return data


# S2 form field (not stored): the picked HA areas.
BULK_AREAS_FIELD: Final = "areas"

_ENTITY_ID_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")


def room_data_entity_ids(data: dict) -> list[str]:
    """Every entity_id a room data dict will write (INV-A review list)."""
    out: list[str] = []
    for value in data.values():
        values = value if isinstance(value, (list, tuple)) else [value]
        for v in values:
            if isinstance(v, str) and _ENTITY_ID_RE.match(v) and v not in out:
                out.append(v)
    return out

# CONFIG-FLOW-SLOW-ONBOARDING-1: diagnostic entry/exit timing on every
# async_step_* handler. See _cflow_timing.py for gate + log format.
from ._cflow_timing import instrument_flow  # noqa: E402


def _outdoor_light_suggestion(hass):
    """Slice B' REV 2.4: return an enabled `illuminance`-platform entity
    to pre-fill CONF_OUTDOOR_LIGHT_SENSOR when unset. Safe on any
    exception (returns None → form field shows nothing suggested)."""
    try:
        from .lighting.darkness import discover_outdoor_illuminance_suggestion
        return discover_outdoor_illuminance_suggestion(hass)
    except Exception:  # noqa: BLE001
        return None

from .const import (
    DOMAIN,
    CONF_DOMAIN_COORDINATORS_ENABLED,
    # v3.0.0 Entry types
    ENTRY_TYPE_INTEGRATION,
    ENTRY_TYPE_ROOM,
    ENTRY_TYPE_ZONE,
    ENTRY_TYPE_ZONE_MANAGER,
    ENTRY_TYPE_COORDINATOR_MANAGER,
    CONF_ENTRY_TYPE,
    CONF_INTEGRATION_ENTRY_ID,
    CONF_OVERRIDE_NOTIFICATIONS,
    # Basic setup
    CONF_ROOM_NAME,
    CONF_ROOM_TYPE,
    CONF_AREA_ID,
    CONF_OCCUPANCY_TIMEOUT,
    CONF_OCCUPANCY_DEBOUNCE,
    # v4.7.2 D4: Per-room guest designation
    CONF_ROOM_IS_GUEST_ROOM,
    CONF_ROOM_GUEST_OCCUPANCY_THRESHOLD_MIN,
    ROOM_TYPE_BEDROOM,
    ROOM_TYPE_CLOSET,
    ROOM_TYPE_BATHROOM,
    ROOM_TYPE_MEDIA_ROOM,
    ROOM_TYPE_GARAGE,
    ROOM_TYPE_UTILITY,
    ROOM_TYPE_COMMON_AREA,
    ROOM_TYPE_GENERIC,
    ROOM_TYPE_INFRASTRUCTURE,
    ROOM_TYPE_HALLWAY,
    ROOM_MENU_STEPS_ALL,
    ROOM_MENU_STEPS_BY_TYPE,
    DEFAULT_OCCUPANCY_TIMEOUT,
    DEFAULT_OCCUPANCY_DEBOUNCE,
    ROOM_TYPE_TIMEOUTS,
    # Integration-level config
    CONF_OUTSIDE_TEMP_SENSOR,
    CONF_OUTSIDE_HUMIDITY_SENSOR,
    CONF_WEATHER_ENTITY,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_ELECTRICITY_RATE_SENSOR,
    # v3.2.0: Person tracking
    CONF_TRACKED_PERSONS,
    CONF_PERSON_DATA_RETENTION,
    CONF_TRANSITION_DETECTION_WINDOW,
    DEFAULT_PERSON_DATA_RETENTION,
    DEFAULT_TRANSITION_WINDOW,
    # v3.1.6: Energy setup
    CONF_SOLAR_EXPORT_SENSOR,
    CONF_GRID_IMPORT_SENSOR,
    CONF_GRID_IMPORT_SENSOR_2,
    CONF_BATTERY_LEVEL_SENSOR,
    CONF_WHOLE_HOUSE_POWER_SENSOR,
    CONF_WHOLE_HOUSE_ENERGY_SENSOR,
    CONF_WHOLE_HOUSE_POWER_SENSORS,
    CONF_WHOLE_HOUSE_ENERGY_SENSORS,
    CONF_ZONE_POWER_SENSORS,
    CONF_ZONE_ENERGY_SENSORS,
    CONF_HOUSE_DEVICE_POWER_SENSORS,
    CONF_HOUSE_DEVICE_ENERGY_SENSORS,
    CONF_DELIVERY_RATE,
    CONF_EXPORT_REIMBURSEMENT_RATE,
    DEFAULT_DELIVERY_RATE,
    DEFAULT_EXPORT_REIMBURSEMENT_RATE,
    # Sensors
    CONF_MOTION_SENSORS,
    CONF_MMWAVE_SENSORS,
    CONF_OCCUPANCY_SENSORS,
    CONF_PHONE_TRACKER,  # DEPRECATED in v3.2.4 - kept for migration
    CONF_SCANNER_AREAS,  # v3.2.4: Scanner areas for sparse scanner homes
    CONF_DISABLE_CAMERA_PRESENCE,  # v4.7.16 D4: per-room camera-presence opt-out
    CONF_ROOM_CAMERAS,  # 2026-08-01 room-camera fusion cycle (D1)
    CONF_SENSOR_CAPABILITIES,  # SENSOR-CAPABILITY-1 (D4)
    CONF_RADAR_SETTINGS,  # URA-SENSOR-TUNING-1 Phase A (Rev 2)
    DEFAULT_DISABLE_CAMERA_PRESENCE,
    CONF_DOOR_SENSORS,
    CONF_DOOR_TYPE,
    CONF_WINDOW_SENSORS,
    CONF_IS_EGRESS_WINDOW,
    DEFAULT_IS_EGRESS_WINDOW,
    CONF_TEMPERATURE_SENSOR,
    CONF_HUMIDITY_SENSOR,
    CONF_ILLUMINANCE_SENSOR,
    DOOR_TYPE_INTERIOR,
    DOOR_TYPE_EGRESS,
    # Devices
    CONF_LIGHTS,
    CONF_LIGHT_CAPABILITIES,
    CONF_FANS,
    CONF_HUMIDITY_FANS,
    # Fan-noise mitigation D1: per-room adjacency for the Layer-1 BLE
    # corroboration ladder. Empty list is safe (L2 simply does not
    # fire; L1 + L3 still work).
    CONF_ADJACENT_ROOMS,
    # Fan-noise Mode-2 (room-tier fan-pause + clean recheck) per-room
    # opt-ins. Master + each room default OFF; operator pins the
    # rooms where Mode-2 is the live failure mode (Exercise + Jaya +
    # Ziri first).
    CONF_ROOM_FAN_RECHECK_ENABLED,
    DEFAULT_ROOM_FAN_RECHECK_ENABLED,
    CONF_FAN_RECHECK_L2_ALLOWED,
    DEFAULT_FAN_RECHECK_L2_ALLOWED,
    CONF_FAN_RECHECK_TRUST_SENSORS_OK,
    DEFAULT_FAN_RECHECK_TRUST_SENSORS_OK,
    CONF_COVERS,
    CONF_COVER_TYPE,
    CONF_AUTO_SWITCHES,
    CONF_MANUAL_SWITCHES,
    LIGHT_CAPABILITY_BASIC,
    LIGHT_CAPABILITY_BRIGHTNESS,
    LIGHT_CAPABILITY_FULL,
    COVER_TYPE_SHADE,
    COVER_TYPE_TILT,
    # v3.2.2.5: Night lights
    CONF_NIGHT_LIGHTS,
    CONF_NIGHT_LIGHTS_BY_DAY,
    DEFAULT_NIGHT_LIGHTS_BY_DAY,
    CONF_NIGHT_LIGHT_QUIET_ENABLED,
    CONF_NIGHT_LIGHT_QUIET_START,
    DEFAULT_NIGHT_LIGHT_QUIET_ENABLED,
    DEFAULT_NIGHT_LIGHT_QUIET_START,
    CONF_NIGHT_LIGHT_SLEEP_BRIGHTNESS,
    CONF_NIGHT_LIGHT_SLEEP_COLOR,
    CONF_NIGHT_LIGHT_SLEEP_HUE,
    DEFAULT_NIGHT_LIGHT_SLEEP_HUE,
    NIGHT_LIGHT_SLEEP_HUE_RED,
    NIGHT_LIGHT_SLEEP_HUE_WARM_WHITE,
    CONF_NIGHT_LIGHT_DAY_BRIGHTNESS,
    CONF_NIGHT_LIGHT_DAY_COLOR,
    DEFAULT_NIGHT_LIGHT_SLEEP_BRIGHTNESS,
    DEFAULT_NIGHT_LIGHT_SLEEP_COLOR,
    DEFAULT_NIGHT_LIGHT_DAY_BRIGHTNESS,
    DEFAULT_NIGHT_LIGHT_DAY_COLOR,
    # Automation behavior
    CONF_ENTRY_LIGHT_ACTION,
    CONF_EXIT_LIGHT_ACTION,
    CONF_FLAP_SENSITIVITY,
    CONF_ILLUMINANCE_THRESHOLD,
    CONF_LIGHT_BRIGHTNESS_PCT,
    CONF_LIGHT_TRANSITION_ON,
    CONF_LIGHT_TRANSITION_OFF,
    # Slice B' (v5.103.28) role pickers + darkness fallback UI
    CONF_LIGHTS_ON_ENTRY,
    CONF_LIGHTS_ON_ENTRY_DARK_ONLY,
    CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY,
    CONF_LIGHT_EVENING_BRIGHTNESS_PCT,
    CONF_LIGHT_EVENING_COLOR_KELVIN,
    CONF_LIGHT_SCENE_DAY,
    CONF_LIGHT_SCENE_EVENING,
    CONF_LIGHT_SCENE_SLEEP,
    CONF_NIGHT_LIGHT_EVENING_BRIGHTNESS,
    CONF_NIGHT_LIGHT_EVENING_COLOR,
    CONF_AWAY_TURN_OFF_LEAVE_ON,
    CONF_LIGHT_MANUAL_ON_HOLD_S,
    CONF_LIGHT_MANUAL_OFF_COOLDOWN_S,
    DEFAULT_LIGHT_MANUAL_ON_HOLD_S,
    DEFAULT_LIGHT_MANUAL_OFF_COOLDOWN_S,
    CONF_LIGHT_DARK_USE_SUN_FALLBACK,
    CONF_LIGHT_DARK_LUX_SOURCE,
    CONF_OUTDOOR_LIGHT_SENSOR,
    CONF_OUTDOOR_DARK_LUX,
    DEFAULT_OUTDOOR_DARK_LUX,
    CONF_EXIT_COVER_ACTION,
    CONF_SUNRISE_OFFSET,
    CONF_SUNSET_OFFSET,
    CONF_TIMED_CLOSE_ENABLED,
    CONF_COVER_HVAC_MANAGED,
    # v3.6.39: New cover config
    CONF_COVER_OPEN_MODE,
    COVER_OPEN_NONE,
    COVER_OPEN_ON_ENTRY,
    COVER_OPEN_AT_TIME,
    COVER_OPEN_ON_ENTRY_AFTER_TIME,
    COVER_OPEN_AT_TIME_OR_ON_ENTRY,
    CONF_COVER_OPEN_TIME_SOURCE,
    TIME_SOURCE_SUNRISE,
    TIME_SOURCE_SPECIFIC_HOUR,
    CONF_COVER_OPEN_HOUR,
    DEFAULT_COVER_OPEN_HOUR,
    CONF_COVER_CLOSE_TIME_SOURCE,
    TIME_SOURCE_SUNSET,
    CONF_COVER_CLOSE_HOUR,
    DEFAULT_COVER_CLOSE_HOUR,
    LIGHT_ACTION_NONE,
    LIGHT_ACTION_TURN_ON,
    LIGHT_ACTION_TURN_ON_IF_DARK,
    LIGHT_ACTION_TURN_OFF,
    LIGHT_ACTION_LEAVE_ON,
    COVER_ACTION_NONE,
    COVER_ACTION_ALWAYS,
    COVER_ACTION_AFTER_SUNSET,
    DEFAULT_DARK_THRESHOLD,
    DEFAULT_LIGHT_BRIGHTNESS,
    DEFAULT_LIGHT_TRANSITION_ON,
    DEFAULT_LIGHT_TRANSITION_OFF,
    DEFAULT_SUNRISE_OFFSET,
    DEFAULT_SUNSET_OFFSET,
    # Climate & Fans
    CONF_CLIMATE_ENTITY,
    CONF_HVAC_COORDINATION_ENABLED,
    CONF_TARGET_TEMP_COOL,
    CONF_TARGET_TEMP_HEAT,
    CONF_COMFORT_FAN_AWAY_VETO_ENABLED,
    DEFAULT_COMFORT_FAN_AWAY_VETO_ENABLED,
    CONF_FAN_CONTROL_ENABLED,
    # HVAC Batch D: the per-room Fan Mode (replaces the two toggles above).
    CONF_ROOM_FAN_MODE,
    FAN_MODE_FOLLOW_THERMOSTAT,
    FAN_MODE_LABELS,
    FAN_MODE_OFF,
    FAN_MODE_ROOM_TEMPERATURE,
    fan_mode_options,
    room_fan_mode,
    room_in_hvac_zone,
    CONF_FAN_TEMP_THRESHOLD,
    CONF_FAN_SPEED_LOW_TEMP,
    CONF_FAN_SPEED_MED_TEMP,
    CONF_FAN_SPEED_HIGH_TEMP,
    CONF_HUMIDITY_FAN_THRESHOLD,
    CONF_HUMIDITY_FAN_TIMEOUT,
    CONF_HUMIDITY_FAN_MAX_RUNTIME,
    CONF_HVAC_VACANCY_HOLD,
    CONF_HVAC_VACANCY_HOLD_NIGHT,
    CONF_HVAC_SKIP_ENTRY_WAIT,
    DEFAULT_HVAC_SKIP_ENTRY_WAIT,
    DEFAULT_TARGET_TEMP_COOL,
    DEFAULT_TARGET_TEMP_HEAT,
    DEFAULT_FAN_TEMP_THRESHOLD,
    DEFAULT_FAN_SPEED_LOW,
    DEFAULT_FAN_SPEED_MED,
    DEFAULT_FAN_SPEED_HIGH,
    DEFAULT_HUMIDITY_THRESHOLD,
    DEFAULT_HUMIDITY_FAN_TIMEOUT,
    DEFAULT_HUMIDITY_FAN_MAX_RUNTIME,
    # Bathroom-exhaust intelligence cycle
    CONF_HUMIDITY_FAN_CONTROL_ENABLED,
    DEFAULT_HUMIDITY_FAN_CONTROL_ENABLED,
    CONF_WET_ROOM,
    CONF_BLE_HOLD_CAP_ENABLED,
    ROOM_TYPE_BLE_HOLD_CAP_DEFAULT,
    ROOM_TYPE_FEATURE_DEFAULTS,
    ROOM_TYPE_AREA_KEYWORDS,
    AUTODETECT_NAME_DENYLIST,
    AUTODETECT_NAME_DENYLIST_PREFILL,
    PREFILL_DETRITUS_TOKEN_RE,
    CONF_HUMIDITY_FAN_SPIKE_ENABLED,
    CONF_HUMIDITY_FAN_SPIKE_DELTA_PCT,
    CONF_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S,
    CONF_HUMIDITY_FAN_SPIKE_BASELINE_MODE,
    HUMIDITY_FAN_SPIKE_MODE_EMA,
    HUMIDITY_FAN_SPIKE_MODE_WINDOW_MIN,
    DEFAULT_HUMIDITY_FAN_SPIKE_DELTA_PCT,
    DEFAULT_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S,
    DEFAULT_HUMIDITY_FAN_SPIKE_BASELINE_MODE,
    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_ENABLED,
    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S,
    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S,
    DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
    DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S,
    DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S,
    CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_ENABLED,
    CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_S,
    DEFAULT_HUMIDITY_FAN_OCCUPANCY_DWELL_S,
    # Sleep protection
    CONF_SLEEP_PROTECTION_ENABLED,
    CONF_SLEEP_START_HOUR,
    CONF_SLEEP_END_HOUR,
    CONF_SLEEP_BYPASS_MOTION,
    CONF_SLEEP_BLOCK_COVERS,
    CONF_FAN_SLEEP_POLICY,
    DEFAULT_FAN_SLEEP_POLICY,
    DEFAULT_SLEEP_START,
    DEFAULT_SLEEP_END,
    DEFAULT_SLEEP_BYPASS_COUNT,
    # Energy
    CONF_POWER_SENSORS,
    CONF_ENERGY_SENSOR,
    CONF_ENERGY_SENSORS,
    CONF_ELECTRICITY_RATE,
    CONF_NOTIFY_DAILY_ENERGY,
    DEFAULT_ELECTRICITY_RATE,
    # Notifications
    CONF_NOTIFY_SERVICE,
    CONF_NOTIFY_TARGET,
    CONF_NOTIFY_LEVEL,
    NOTIFY_LEVEL_OFF,
    NOTIFY_LEVEL_ERRORS,
    NOTIFY_LEVEL_IMPORTANT,
    NOTIFY_LEVEL_ALL,
    # v3.1.0: Zone and shared space
    CONF_ZONE,
    CONF_ZONE_NAME,
    CONF_ZONE_ROOMS,
    CONF_ZONE_DESCRIPTION,
    CONF_ZONE_IS_OUTDOOR,  # v5.7.0 WS-A4
    DEFAULT_ZONE_IS_OUTDOOR,  # v5.7.0 WS-A4
    CONF_ZONE_THERMOSTAT,
    CONF_SHARED_SPACE,
    CONF_SHARED_SPACE_AUTO_OFF_HOUR,
    CONF_SHARED_SPACE_AUTO_OFF_CUTOFF_HOUR,
    CONF_SHARED_SPACE_WARNING,
    CONF_WATER_LEAK_SENSOR,
    CONF_ALERT_LIGHTS,
    CONF_ALERT_LIGHT_COLOR,
    ALERT_COLOR_AMBER,
    ALERT_COLOR_RED,
    ALERT_COLOR_BLUE,
    ALERT_COLOR_GREEN,
    ALERT_COLOR_WHITE,
    DEFAULT_SHARED_SPACE_AUTO_OFF_HOUR,
    DEFAULT_SHARED_SPACE_AUTO_OFF_CUTOFF_HOUR,
    # v3.3.1: Music following
    CONF_ROOM_MEDIA_PLAYER,
    CONF_MUSIC_FOLLOWING_ENABLED,
    # v5.10.0 D11: per-room speaker loudness calibration.
    CONF_ROOM_MEDIA_VOLUME_SCALE,
    DEFAULT_ROOM_MEDIA_VOLUME_SCALE,
    MIN_ROOM_MEDIA_VOLUME_SCALE,
    MAX_ROOM_MEDIA_VOLUME_SCALE,
    CONF_ZONE_PLAYER_ENTITY,
    CONF_ZONE_PLAYER_MODE,
    ZONE_PLAYER_MODE_INDEPENDENT,
    ZONE_PLAYER_MODE_AGGREGATE,
    ZONE_PLAYER_MODE_FALLBACK,
    # v3.5.0: Camera Census
    CONF_CAMERA_PERSON_ENTITIES,
    CONF_EGRESS_CAMERAS,
    CONF_PERIMETER_CAMERAS,
    CONF_PERIMETER_ZONE_SENSORS,
    # PLANNING_census_inputs_first D1 (2026-10-05): door-event quality
    CONF_DOOR_GROUPS,
    CONF_DOOR_INTERIOR_NEIGHBOURS,
    CONF_MAIN_ENTRY_DOOR,
    CONF_CENSUS_CROSS_VALIDATION,
    CONF_CENSUS_DIVERGENCE_DOWNGRADE,
    DEFAULT_CENSUS_DIVERGENCE_DOWNGRADE,
    CONF_AUTO_ENABLE_PERSON_DETECTION,
    DEFAULT_AUTO_ENABLE_PERSON_DETECTION,
    # v3.5.1: Perimeter Alerting
    CONF_PERIMETER_ALERT_HOURS_START,
    CONF_PERIMETER_ALERT_HOURS_END,
    CONF_PERIMETER_ALERT_NOTIFY_SERVICE,
    CONF_PERIMETER_ALERT_NOTIFY_TARGET,
    CONF_PERIMETER_VEHICLE_HOURS_START,
    CONF_PERIMETER_VEHICLE_HOURS_END,
    DEFAULT_PERIMETER_VEHICLE_HOURS_START,
    DEFAULT_PERIMETER_VEHICLE_HOURS_END,
    CONF_PERIMETER_ENRICHMENT_ENABLED,
    CONF_PERIMETER_ENRICHMENT_PROVIDER,
    CONF_PERIMETER_ENRICHMENT_PERSON_SENSORS,
    CONF_PERIMETER_ENRICHMENT_MODEL,
    CONF_PERIMETER_ENRICHMENT_MAX_TOKENS,
    CONF_PERIMETER_ENRICHMENT_PROVIDER_ID,
    CONF_CROSSING_VISION_PROVIDER_ID,
    DEFAULT_PERIMETER_ENRICHMENT_ENABLED,
    DEFAULT_PERIMETER_ENRICHMENT_PROVIDER,
    DEFAULT_PERIMETER_ENRICHMENT_PERSON_SENSORS,
    DEFAULT_PERIMETER_ENRICHMENT_MODEL,
    DEFAULT_PERIMETER_ENRICHMENT_MAX_TOKENS,
    DEFAULT_PERIMETER_ALERT_START,
    DEFAULT_PERIMETER_ALERT_END,
    CONF_EXTERIOR_SNAPSHOT_OFFSET_S,
    DEFAULT_EXTERIOR_SNAPSHOT_OFFSET_S,
    MIN_EXTERIOR_SNAPSHOT_OFFSET_S,
    MAX_EXTERIOR_SNAPSHOT_OFFSET_S,
    # v3.5.2: Face Recognition
    CONF_FACE_RECOGNITION_ENABLED,
    DEFAULT_FACE_RECOGNITION_ENABLED,
    # v3.10.0: Automation Chaining
    CONF_AUTOMATION_CHAINS,
    AUTOMATION_CHAIN_TRIGGERS_M1,
    # v3.12.0: M2 Coordinator Signal Triggers
    CHAIN_GROUP_OCCUPANCY,
    CHAIN_GROUP_LIGHT,
    CHAIN_GROUP_HOUSE_STATE,
    CHAIN_GROUP_COORDINATOR,
    # v3.12.0: M3 AI NL Rules
    CONF_AI_RULES,
    CONF_AI_RULE_TRIGGER,
    CONF_AI_RULE_PERSON,
    CONF_AI_RULE_DESCRIPTION,
    AI_RULE_TRIGGER_OPTIONS,
    AI_RULE_PARSING_PROMPT,
    CONF_AUTO_DEVICES,
    CONF_MANUAL_DEVICES,
    # v3.10.1: Census v2
    CONF_ENHANCED_CENSUS,
    # EXTERIOR-GUEST-FACE-FASTFOLLOW-1 D1 kill switch (default OFF).
    CONF_EGRESS_IDENTITY_ENABLED,
    CONF_INTERIOR_VISION_ENABLED,
    DEFAULT_INTERIOR_VISION_ENABLED,
    CONF_KNOWN_FACE_GUESTS,
    DEFAULT_KNOWN_FACE_GUESTS,
    CONF_FACE_NAME_ALIASES,
    DEFAULT_FACE_NAME_ALIASES,
    CONF_EGRESS_IDENTITY_FAILSAFE_STRICT,
    DEFAULT_EGRESS_IDENTITY_FAILSAFE_STRICT,
    DEFAULT_EGRESS_IDENTITY_ENABLED,
    CONF_CENSUS_HOLD_INTERIOR,
    CONF_CENSUS_HOLD_EXTERIOR,
    CONF_CENSUS_BLE_CANCEL_ENABLED,
    DEFAULT_CENSUS_BLE_CANCEL_ENABLED,
    DEFAULT_CENSUS_HOLD_INTERIOR_MINUTES,
    DEFAULT_CENSUS_HOLD_EXTERIOR_MINUTES,
    CONF_GUEST_VLAN_SSID,
    DEFAULT_GUEST_VLAN_SSID,
    # v4.6.3 D10: Per-coordinator anomaly sensitivity dropdowns
    # Note: CONF_ENERGY_ANOMALY_SENSITIVITY removed — energy uses cross-check
    # detection (separate path), not AnomalyDetector.  See C7 fix.
    CONF_PRESENCE_ANOMALY_SENSITIVITY,
    CONF_SAFETY_ANOMALY_SENSITIVITY,
    CONF_HVAC_ANOMALY_SENSITIVITY,
    CONF_SECURITY_ANOMALY_SENSITIVITY,
    CONF_MUSIC_ANOMALY_SENSITIVITY,
    DEFAULT_ANOMALY_SENSITIVITY,
    ANOMALY_SENSITIVITY_OPTIONS,
)


# =============================================================================
# Zone Delete Flow — module-level confirm-name gate (extracted for test authority)
# =============================================================================
def _check_zone_confirm_name(typed: str | None, zone_name: str) -> bool:
    """Return True if operator-typed input matches the zone name.

    Extracted from ``async_step_zone_delete_confirm`` so BOTH the
    production step AND the test suite call the SAME helper (fix-up T3
    / C-CRIT-3: a hand-copied inline predicate is un-testable — a
    silent inline mutation of the compare would leave the suite green).

    Comparison rules (fix-up C-LOW-3):
      - ``None`` inputs never match
      - Whitespace-trim both sides
      - Case-fold both sides (case-insensitive)
      - NFC-normalize both sides so pre-composed vs decomposed
        Unicode (e.g. combining accents) is treated as equal

    The confirm gate is defensive — a mismatch is safe (form re-renders
    with an error), a false-positive match is destructive (zone gets
    deleted). Keep the predicate conservative.
    """
    import unicodedata
    if typed is None or not isinstance(zone_name, str):
        return False
    left = unicodedata.normalize("NFC", str(typed)).strip().casefold()
    right = unicodedata.normalize("NFC", zone_name).strip().casefold()
    return bool(left) and left == right


# =============================================================================
# ROOM-ZONE-FIELD-NO-SYNC-1 — propagate room CONF_ZONE → ZM CONF_ZONE_ROOMS
# =============================================================================
def _sync_room_zone_to_zm(hass, room_entry, old_zone: str | None = None) -> bool:
    """Reconcile a room's CONF_ZONE assignment into the Zone-Manager entry.

    Authority: ``room.CONF_ZONE`` is the user-facing source of truth
    (operator selects the zone from the room setup form). The per-zone
    ``CONF_ZONE_ROOMS`` list stored on the Zone-Manager entry's
    ``options["zones"][<zone_name>]`` dict is a DERIVED index consumed by
    presence.py (:3044/:3081) and hvac_zones.py (:270/:373). Without this
    propagation, saving a room's zone leaves the ZM index stale and the
    room shows as unzoned on any zone-side enumeration.

    Behavior (all idempotent — zero ``async_update_entry`` calls when the
    ZM already reflects the room's assignment):
      - room_entry_id UPSERTED into ``zones[new_zone][CONF_ZONE_ROOMS]``
        when ``new_zone`` is a non-empty string that exists in ZM.
      - room_entry_id REMOVED from ``zones[old_zone][CONF_ZONE_ROOMS]``
        when ``old_zone`` is a non-empty string and differs from
        ``new_zone`` (a zone change moves the room).
      - room_entry_id REMOVED from EVERY OTHER zone's list (defensive
        dedup — a room belongs to at most one zone by design; see the
        design note at :486 "CONF_ZONE_ROOMS is per-house-zone by
        design").
      - Empty / None ``new_zone`` removes the room from every zone.

    Returns True if a ZM write was issued, False on no-op / no ZM.

    Note on reload storms: writes to the ZM entry fire the standard
    update-listener → reload chain (identical risk profile to the
    existing zone_rooms save path at :8189/:8214 which already
    writes ZM options in the same shape). A single combined
    async_update_entry per ZM entry is used, matching the prior-art
    recipe.
    """
    try:
        if room_entry is None:
            return False
        if room_entry.data.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_ROOM:
            return False
        room_id = room_entry.entry_id
        new_zone_raw = (
            room_entry.options.get(CONF_ZONE)
            or room_entry.data.get(CONF_ZONE)
            or ""
        )
        new_zone = new_zone_raw.strip() if isinstance(new_zone_raw, str) else ""
        old_zone_norm = old_zone.strip() if isinstance(old_zone, str) else ""

        # Find the ZM entry.
        zm_entry = None
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE_MANAGER:
                zm_entry = entry
                break
        if zm_entry is None:
            return False

        merged = {**zm_entry.data, **zm_entry.options}
        zones = merged.get("zones", {}) or {}
        # Deep-copy zone dicts + their CONF_ZONE_ROOMS lists so we mutate
        # a new structure and can diff for idempotence.
        new_zones: dict = {}
        changed = False
        for zn, zcfg in zones.items():
            zcfg_copy = dict(zcfg or {})
            rooms_list = list(zcfg_copy.get(CONF_ZONE_ROOMS, []) or [])
            # Remove from any zone that is NOT the new_zone (handles
            # old_zone removal + defensive dedup in a single sweep).
            if zn != new_zone and room_id in rooms_list:
                rooms_list = [r for r in rooms_list if r != room_id]
                changed = True
            # Upsert into new_zone.
            if new_zone and zn == new_zone and room_id not in rooms_list:
                rooms_list.append(room_id)
                changed = True
            zcfg_copy[CONF_ZONE_ROOMS] = rooms_list
            new_zones[zn] = zcfg_copy

        if not changed:
            return False

        # Guard: don't create a ZM zone that doesn't exist — if the
        # operator picked a zone that isn't in the ZM (shouldn't happen
        # via the dropdown, but possible via manual .storage edits), log
        # and skip the upsert. The removal sweep above is still valid.
        if new_zone and new_zone not in new_zones:
            _LOGGER.warning(
                "ROOM-ZONE-FIELD-NO-SYNC-1: room %s assigned to zone %r "
                "which is not present in ZM entry — skipping upsert; "
                "removal sweep still applied.",
                room_id, new_zone,
            )

        hass.config_entries.async_update_entry(
            zm_entry,
            options={**zm_entry.options, "zones": new_zones},
        )
        _LOGGER.info(
            "ROOM-ZONE-FIELD-NO-SYNC-1: synced room %s zone %r → %r into "
            "ZM CONF_ZONE_ROOMS (old_zone=%r)",
            room_id, old_zone_norm, new_zone, old_zone_norm,
        )
        return True
    except Exception:  # noqa: BLE001 — never break room save / setup
        _LOGGER.exception(
            "ROOM-ZONE-FIELD-NO-SYNC-1: sync failed for room "
            "entry_id=%s (swallowed)",
            getattr(room_entry, "entry_id", None),
        )
        return False


# =============================================================================
# ROOM-NAME-UNIQUE-1: shared duplicate-name check for CREATE + RENAME paths.
# Case-insensitive, whitespace-trimmed. `exclude_entry_id` lets the options
# (rename) path skip the room being renamed so renaming to your OWN name or
# a case-only variant of it is allowed.
# =============================================================================
def _room_name_collides(room_entries, name: str, exclude_entry_id: str | None = None) -> bool:
    """Return True iff `name` (trimmed, case-insensitive) matches ANOTHER room.

    `room_entries` is the iterable of room config entries produced by
    `_get_all_room_entries()` on either flow class (create + rename share
    the same collision predicate).
    """
    needle = (name or "").strip().lower()
    if not needle:
        return False
    for entry in room_entries:
        if exclude_entry_id is not None and getattr(entry, "entry_id", None) == exclude_entry_id:
            continue
        other = (entry.data.get(CONF_ROOM_NAME, "") or "").strip().lower()
        if other == needle:
            return True
    return False


# =============================================================================
# Bathroom-exhaust intelligence cycle — climate-fans form validation
# =============================================================================
def _fan_mode_selector(in_hvac_zone: bool):
    """HVAC Batch D: the "Fan mode" dropdown — only the modes possible for the
    room ("Follow thermostat" needs an HVAC zone)."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                {"value": m, "label": FAN_MODE_LABELS[m]}
                for m in fan_mode_options(in_hvac_zone)
            ],
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _zone_name_has_thermostat(hass, zone_name) -> bool:
    """HVAC Batch D (initial room flow, no entry id yet): does the room's
    chosen zone have a thermostat? At setup `_sync_room_zone_to_zm` adds the
    new room to that zone's `zone_rooms`, which makes it an HVAC-zone room
    (`const.room_in_hvac_zone`). Never raises."""
    if not zone_name:
        return False
    try:
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_ZONE_MANAGER:
                continue
            merged = {**entry.data, **entry.options}
            cfg = (merged.get("zones") or {}).get(zone_name) or {}
            if cfg.get(CONF_ZONE_THERMOSTAT):
                return True
    except Exception:  # noqa: BLE001
        return False
    return False


def _validate_climate_fans_form(user_input: dict) -> str | None:
    """Cross-field validation for the "Climate & Fans" step.

    Returns a translation-key suitable error string for `errors["base"]`, or
    None if the form is valid. Validates:
      D8 — comfort-range low ≤ high (low > high is rejected; low == high
            is a legal degenerate range with zero in-range band).
      D5 — presence-runtime cap ≤ humidity-fan max-runtime.
    """
    heat = user_input.get(CONF_TARGET_TEMP_HEAT)
    cool = user_input.get(CONF_TARGET_TEMP_COOL)
    if heat is not None and cool is not None:
        try:
            if float(heat) > float(cool):
                return "comfort_range_inverted"
        except (TypeError, ValueError):
            pass
    cap_s = user_input.get(CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S)
    max_runtime = user_input.get(CONF_HUMIDITY_FAN_MAX_RUNTIME)
    if cap_s is not None and max_runtime is not None:
        try:
            if int(cap_s) > int(max_runtime):
                return "presence_runtime_cap_above_max"
        except (TypeError, ValueError):
            pass
    # HVAC-DEMAND-KNOBS-AND-OBS-GAPS-1 D1/D2 (v5.103.8): per-room HVAC
    # vacancy hold monotonicity — if BOTH day and night are explicitly
    # supplied, reject night < day. A blank field falls through to the
    # room-type table default and is not part of this cross-check
    # (the resolver still applies a runtime clamp against the resolved
    # day value with a one-shot log — never a silent inversion).
    hold_day = user_input.get(CONF_HVAC_VACANCY_HOLD)
    hold_night = user_input.get(CONF_HVAC_VACANCY_HOLD_NIGHT)
    if hold_day not in (None, "") and hold_night not in (None, ""):
        try:
            if int(hold_night) < int(hold_day):
                return "hvac_hold_night_below_day"
        except (TypeError, ValueError):
            pass
    return None


# =============================================================================
# v4.7.5 — Zone name validation
# =============================================================================
# The canonical merge in hvac_zones.py:788 produces labels of the form
# `"<existing> + <new>"` joined by the literal `" + "`. The lazy canonical
# resolution in energy.py splits merged labels back on `" + "`. A real zone
# name containing the literal `" + "` substring would collide with the
# separator (Bug Class #47 sub-class). Reject at config-flow validate time.
_ZONE_NAME_PLUS_SEPARATOR_RE = re.compile(r"\s\+\s")

# MENU-ZONE-PICKER-1 (v5.100.4): menu-option key prefix for the dynamic
# zone picker. HA routes a menu selection to async_step_<key>; zone keys are
# dynamic, so they carry this prefix and are dispatched via OptionsFlow.__getattr__.
_ZONE_PICK_PREFIX = "zpick_"

# APPLIANCE-MGMT-REFINE-1 v1b: menu-option key prefix for the dynamic
# appliance-record picker (add/edit/remove). Same __getattr__ dispatch
# pattern as _ZONE_PICK_PREFIX — record indexes are dynamic, so they
# carry this prefix and route to `async_step_appliance_form`.
_APPLIANCE_PICK_PREFIX = "apick_"
# Sentinel index in the menu for "add a new record" — routes to the
# add branch of `async_step_appliance_form`.
_APPLIANCE_ADD_KEY = "apick_new"

# CM-COORDINATORS-ADD-ONE-BY-ONE-1: dynamic menu keys for the CM
# "Add a coordinator" / "Remove a coordinator" pickers (same __getattr__
# dispatch pattern as the zone / appliance pickers).
_COORD_ADD_PREFIX = "addc_"
_COORD_REMOVE_PREFIX = "remc_"
from .const import COORDINATOR_LABELS as _COORDINATOR_LABELS  # noqa: E402


# EC-OPTIONS-CLEAR-FIELD-NOOP-1 fix-up (2026-10-14): module-level
# clear-field map for the Energy Coordinator options step. Every key in
# ``EC_ROLE_KEY_SET`` (energy_const.py :2228) must be clearable — the
# hourly ``_scan_ec_role_entities`` repair scanner (__init__.py :915)
# raises ``ec_role_entity_<key>`` for ANY role whose configured entity
# is unavailable, and the Repairs issue tells the operator to clear the
# field. If a role key is NOT in this map it cannot be cleared through
# the UI and the Repairs issue is unfixable. The clear-apply loop in
# ``async_step_coordinator_energy`` ``.pop()``s the matching stored key
# on save, so the field falls back exactly as a never-set one does.
# Exposed at module level so tests can assert full coverage.
# CONF values are stable string literals (changing one is a schema
# break). Keeping the map at module scope avoids a package-level import
# of ``domain_coordinators`` which pulls Home Assistant and breaks the
# test-harness loader. Two tests in test_ec_options_clear_field_noop.py
# anchor the invariants against the real CONF_* names in energy_const:
# ``test_clear_map_covers_every_ec_role_key`` (every EC_ROLE_KEY_SET
# key is in the map) and ``test_clear_map_literals_are_real_energy_
# conf_keys`` (every literal here matches an actual CONF_ENERGY_* value,
# so typos trip immediately).
_EC_OPTIONS_CLEAR_FIELD_ENTRIES: tuple[tuple[str, str, str], ...] = (
    # Grid import / export counters (original two choices, pre-fix-up).
    ("grid_import", "energy_grid_import_entity", "Clear grid import entity"),
    ("grid_export", "energy_grid_export_entity", "Clear grid export entity"),
    # Enpower local-write controls.
    ("storage_mode", "energy_storage_mode_entity", "Clear battery storage-mode select"),
    ("reserve_soc", "energy_reserve_soc_entity", "Clear battery reserve-SOC number"),
    ("grid_enabled", "energy_grid_enabled_entity", "Clear grid-enabled switch"),
    ("charge_from_grid", "energy_charge_from_grid_entity", "Clear charge-from-grid switch"),
    # Solcast forecast entities.
    ("solcast_today", "energy_solcast_today_entity", "Clear Solcast forecast today"),
    ("solcast_tomorrow", "energy_solcast_tomorrow_entity", "Clear Solcast forecast tomorrow"),
    ("solcast_remaining", "energy_solcast_remaining_entity", "Clear Solcast forecast remaining today"),
    ("solcast_day_3", "energy_solcast_day_3_entity", "Clear Solcast forecast day 3"),
    # Weather entity (role-keyed; raised by the scanner if the entity is dead).
    ("weather", "energy_weather_entity", "Clear weather entity"),
    # EVSE power sensors (per-charger live power).
    ("evse_a_power", "energy_evse_a_entity", "Clear EVSE A power sensor"),
    ("evse_b_power", "energy_evse_b_entity", "Clear EVSE B power sensor"),
    # EVSE control + telemetry roles.
    ("evse_a_switch", "energy_evse_a_switch_entity", "Clear EVSE A switch"),
    ("evse_b_switch", "energy_evse_b_switch_entity", "Clear EVSE B switch"),
    ("evse_a_energy_today", "energy_evse_a_energy_today_entity", "Clear EVSE A energy today"),
    ("evse_b_energy_today", "energy_evse_b_energy_today_entity", "Clear EVSE B energy today"),
    ("evse_a_energy_month", "energy_evse_a_energy_month_entity", "Clear EVSE A energy this month"),
    ("evse_b_energy_month", "energy_evse_b_energy_month_entity", "Clear EVSE B energy this month"),
    ("evse_a_current_limit", "energy_evse_a_current_limit_entity", "Clear EVSE A current-limit number"),
    ("evse_b_current_limit", "energy_evse_b_current_limit_entity", "Clear EVSE B current-limit number"),
    ("evse_a_span_breaker", "energy_evse_a_span_breaker", "Clear EVSE A SPAN breaker switch"),
    ("evse_b_span_breaker", "energy_evse_b_span_breaker", "Clear EVSE B SPAN breaker switch"),
    # L1 charger list (multi-select natively clearable; still exposed
    # here so the scanner's repair issue has a UI-reachable fix path).
    ("l1_chargers", "energy_l1_charger_entities", "Clear L1 charger list"),
    ("l1_circuit_power", "energy_l1_circuit_power_entity", "Clear L1 circuit power sensor"),
    # Cloud oracles / fallback / stamp.
    ("cloud_reserve_oracle", "energy_cloud_reserve_oracle_entity", "Clear cloud reserve-floor oracle"),
    ("cloud_charge_from_grid_oracle", "energy_cloud_charge_from_grid_oracle_entity", "Clear cloud charge-from-grid oracle"),
    ("cloud_storage_mode_oracle", "energy_cloud_storage_mode_oracle_entity", "Clear cloud storage-mode oracle"),
    ("cloud_battery_soc_fallback", "energy_cloud_battery_soc_fallback_entity", "Clear cloud battery-SOC fallback"),
    ("cloud_last_success", "energy_cloud_last_success_entity", "Clear cloud last-success stamp"),
    # Solar-follow grid power inputs. The *_fallback field points at the
    # retired Envoy MQTT stream on this install (2026-10-14 live repair
    # issue ``ec_role_entity_energy_solar_follow_grid_fallback_entity``);
    # clearing it here is the operator's documented fix.
    ("solar_follow_grid", "energy_solar_follow_grid_entity", "Clear solar-follow grid power entity"),
    ("solar_follow_grid_fallback", "energy_solar_follow_grid_fallback_entity", "Clear solar-follow grid power fallback"),
    # Drain-precedence live house-load mains readings.
    ("dp_span_r1", "energy_dp_span_r1_entity", "Clear SPAN R1 mains reading"),
    ("dp_span_r2", "energy_dp_span_r2_entity", "Clear SPAN R2 mains reading"),
    # Pool pump role entities.
    ("pool_speed", "energy_pool_speed_entity", "Clear pool pump speed number"),
    ("pool_power", "energy_pool_power_entity", "Clear pool pump power sensor"),
    # Generator status.
    ("generator", "energy_generator_entity", "Clear generator status sensor"),
)

# Choice -> CONF key mapping consumed by the step's save handler.
_EC_OPTIONS_CLEAR_FIELD_MAP: dict[str, str] = {
    choice: conf for choice, conf, _label in _EC_OPTIONS_CLEAR_FIELD_ENTRIES
}

# Settings step each coordinator is added through. None = one-screen
# confirm (no required settings).
_COORDINATOR_ADD_STEP = {
    "presence": None,
    "safety": "coordinator_safety",
    "security": "coordinator_security",
    "energy": "coordinator_energy",
    "hvac": "coordinator_hvac_settings",
    "music_following": None,
    "appliance": None,
    "notification_manager": "coordinator_notifications",
}
# Settings menu entries shown for an added coordinator.
_COORDINATOR_MENU_STEPS = {
    "presence": ["coordinator_presence"],
    "safety": ["coordinator_safety"],
    # Garage completion B1b: approach cameras per garage door (own page: one
    # field per configured door, keyed by the door's name).
    "security": ["coordinator_security", "coordinator_security_garage"],
    "energy": ["coordinator_energy"],
    "hvac": ["coordinator_hvac"],
    "music_following": ["coordinator_music_following"],
    "appliance": ["coordinator_appliance"],
    "notification_manager": [
        "coordinator_notifications",
        # NM Cycle A-2 — rung-2 knobs for Cycle-A noise reduction.
        "coordinator_notifications_volume",
        # NM Cycle C-2 — per-person routing matrix etc.
        "coordinator_notifications_routing",
    ],
}
# Coordinators that read Presence; adding one also adds Presence.
_COORDINATOR_NEEDS_PRESENCE = ("hvac", "security")


# =============================================================================
# v4.7.5 — Option C auto-mirror: per-step MIRROR_KEYS_*
#
# When two house zones share a thermostat (e.g., "Entertainment" and "Master
# Suite" both → climate.studyb_zone_1), saving a per-zone editor form mirrors
# the *shared-thermostat-tied* fields to the sibling house zones. Per-house
# zone-only fields (rooms, media, persons, cameras) are intentionally NOT
# mirrored — Entertainment has different rooms than Master Suite.
#
# Mirror sets are deliberately scoped per step. See PLANNING_v4.7.5 §D4 for
# the rationale. Any new shared-thermostat-tied CONF added later MUST be
# enumerated here AND its editor step MUST call _auto_mirror_to_siblings.
#
# Imported lazily inside the helper to avoid bumping module-load cost.
# =============================================================================

# zone_rooms: NONE — CONF_ZONE_ROOMS is per-house-zone by design.
MIRROR_KEYS_ZONE_ROOMS: frozenset[str] = frozenset()

# zone_media: NONE — media_player + mode are per-house-zone.
MIRROR_KEYS_ZONE_MEDIA: frozenset[str] = frozenset()

# zone_persons: NONE — per-house-zone (bedrooms have different sleepers).
MIRROR_KEYS_ZONE_PERSONS: frozenset[str] = frozenset()

# zone_cameras: NONE — per-house-zone.
MIRROR_KEYS_ZONE_CAMERAS: frozenset[str] = frozenset()

# zone_hvac: thermostat + AC ramp fields tie to the shared physical equipment.
# Note: CONF_HVAC_AC_LOAD_SENSOR/CONF_HVAC_AC_RAMP_ZONE_ENABLED are imported
# lazily inside the step body; the string keys are the persisted names.
MIRROR_KEYS_ZONE_HVAC: frozenset[str] = frozenset({
    "zone_thermostat",
    "hvac_ac_load_sensor",
    "hvac_ac_ramp_zone_enabled",
    "zone_vacancy_sweep_enabled",  # tied to thermostat-level cooling decisions
    "hvac_thermostat_min_delta_f",  # W1-C P2: a property of the thermostat
    "hvac_thermostat_hold_style",  # DPM-PER-ZONE-HEAT-1: a property of the thermostat
    # DPM-PER-ZONE-HEAT-1 Build 2: per-zone comfort ranges (HVAC zone ==
    # thermostat), `hvac_const.HVAC_ZONE_RANGE_ALL_KEYS`.
    "hvac_zone_range_home_heat",
    "hvac_zone_range_home_cool",
    "hvac_zone_range_sleep_heat",
    "hvac_zone_range_sleep_cool",
    "hvac_zone_range_away_heat",
    "hvac_zone_range_away_cool",
    "hvac_zone_range_vacation_heat",
    "hvac_zone_range_vacation_cool",
})

# zone_energy: physical AC sub-circuit power/energy sensors are tied to the
# same thermostat's load.
MIRROR_KEYS_ZONE_ENERGY: frozenset[str] = frozenset({
    "zone_power_sensors",
    "zone_energy_sensors",
})

# zone_dynamic_preset: DPM drives the shared thermostat's setpoint. Only the
# 4 active knobs mirror to siblings.
# v5.11.x cleanup — bucket cells were UI-stripped in v4.7.18 D1; this drops
# them from sibling mirror too. Constants remain in energy_const.py for
# options-dict restore.
MIRROR_KEYS_ZONE_DPM: frozenset[str] = frozenset({
    "zone_dynamic_preset_enabled",
    "zone_dynamic_preset_offset",
    "zone_dynamic_preset_reset_offset_guest",
    "zone_dynamic_preset_sleep_enabled",
})


def strip_own_area(scanner_areas, area_id) -> list:
    """Drop the room's own area from CONF_SCANNER_AREAS.

    HA's AreaSelectorConfig has no exclude option (entity/device/multiple
    only), so the own area can be picked; it is meaningless (Tier 1 already
    matches it) and any non-empty list demotes the room off direct BLE.
    """
    areas = list(scanner_areas or [])
    if not area_id:
        return areas
    return [a for a in areas if a != area_id]


@instrument_flow
class UniversalRoomAutomationConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Universal Room Automation v3.0.0."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._data = {}
        self._integration_data = None  # Stores integration config if creating first time
        self._energy_data = None  # Stores energy config
        self._integration_entry_id = None  # ID of existing integration entry

    def _find_integration_entry(self):
        """Find existing integration entry if one exists."""
        for entry in self._async_current_entries():
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_INTEGRATION:
                return entry
        return None

    def _find_zone_manager_entry(self):
        """Find the Zone Manager entry if one exists (v3.6.0)."""
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE_MANAGER:
                return entry
        return None

    async def async_step_user(self, user_input=None):
        """Entry point - routes to integration or entry type selection."""
        # Find existing integration entry
        integration_entry = self._find_integration_entry()
        
        if integration_entry:
            # Integration exists → Show entry type selection menu
            self._integration_entry_id = integration_entry.entry_id
            return await self.async_step_entry_type_select()
        else:
            # First time → Create integration first
            return await self.async_step_integration_config()
    
    async def async_step_entry_type_select(self, user_input=None):
        """Let user choose what type of entry to add."""
        return self.async_show_menu(
            step_id="entry_type_select",
            # Phase 2 S2: "Add rooms from areas" (visible menu change for
            # existing installs; no stored key changes — INV-B).
            menu_options=["add_room", "rooms_from_areas", "add_zone", "add_coordinator"],
        )

    async def async_step_add_room(self, user_input=None):
        """Route to room setup."""
        return await self.async_step_room_setup()
    
    async def async_step_add_zone(self, user_input=None):
        """Route to zone setup."""
        return await self.async_step_zone_setup()
    
    async def async_step_add_coordinator(self, user_input=None):
        """Route to coordinator enable flow (v3.6.0).

        Domain coordinators are enabled via the integration options flow,
        not by creating a separate config entry.
        """
        return self.async_abort(reason="coordinator_use_options")
    
    async def async_step_reconfigure(self, user_input=None):
        """Handle reconfigure flow - redirect to options flow."""
        # Reconfigure should use the options flow
        # This prevents the empty dialog issue
        return self.async_abort(reason="reconfigure_use_options")
    
    def _get_mobile_app_targets(self) -> list[dict]:
        """Get mobile_app notification targets as dropdown options."""
        targets = [{"label": "None", "value": ""}]
        
        if "notify" in self.hass.services.async_services():
            for service_name in self.hass.services.async_services()["notify"].keys():
                if service_name.startswith("mobile_app_"):
                    # Extract friendly name from mobile_app_xxx
                    device_name = service_name.replace("mobile_app_", "").replace("_", " ").title()
                    targets.append({
                        "label": device_name,
                        "value": f"notify.{service_name}"
                    })
        
        # If no mobile apps found, add generic option
        if len(targets) == 1:
            targets.append({"label": "No mobile apps found", "value": ""})
        
        return targets
    
    def _get_all_room_entries(self) -> list:
        """Get all room config entries."""
        return [
            entry for entry in self.hass.config_entries.async_entries(DOMAIN)
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ROOM
        ]
    
    def _get_all_zone_entries(self) -> list:
        """Get all zone config entries."""
        return [
            entry for entry in self.hass.config_entries.async_entries(DOMAIN)
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE
        ]

    def _get_area_entities(self, area_id: str, domain: str, device_class: str | list[str] | None = None) -> list[str]:
        """Get entities in an area by domain, with device area_id fallback.

        v3.6.24: Area entity discovery for config UX pre-population.
        Uses entity_registry direct area_id first, then falls back to
        device_registry area_id (matching presence coordinator pattern).
        """
        if not area_id:
            return []

        from homeassistant.helpers import entity_registry as er, device_registry as dr

        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)

        # Normalize device_class to a set for matching
        if device_class is None:
            dc_set = None
        elif isinstance(device_class, str):
            dc_set = {device_class}
        else:
            dc_set = set(device_class)

        # ONBOARDING-SIMPLIFY-1 (D1): additive filters ONLY. This helper
        # feeds 14 existing callers that consume the FULL list as
        # multi-select defaults; SHRINKING semantics beyond disabled /
        # diagnostic / helper platforms would silently drop real entities
        # from those defaults. Dedup + ranking live in the sibling helper
        # `_rank_area_candidates` and are called ONLY from the new
        # sensors_confirm / devices_confirm steps (Slice 2 wire-in).
        _EXCLUDED_PLATFORMS = {"template", "group", "helper", "input_boolean",
                               "input_number", "input_select", "input_text",
                               "input_datetime", "input_button", "counter",
                               "timer", "schedule"}

        # ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (D1): shared production
        # regex compiled once in const.py.
        _prefill_token_re = PREFILL_DETRITUS_TOKEN_RE

        results = []
        for entry in ent_reg.entities.values():
            # Domain filter
            if entry.domain != domain:
                continue
            # Skip disabled/hidden entities
            if entry.disabled_by is not None:
                continue
            # D1 additive: skip DIAGNOSTIC / CONFIG entity_category
            if entry.entity_category is not None:
                continue
            # D1 additive: skip user-hidden
            if entry.hidden_by is not None:
                continue
            # D1 additive: skip helper / template / group platforms
            if entry.platform in _EXCLUDED_PLATFORMS:
                continue
            # ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (D1): skip URA's own
            # entities — a room must never pre-fill with URA domain
            # switches / sensors (Wigton House symptom 2026-10-10).
            if entry.platform == DOMAIN:
                continue
            # ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (D1): name-token
            # backstop regex. Whole-word match on object_id. See
            # AUTODETECT_NAME_DENYLIST_PREFILL in const.py.
            if _prefill_token_re is not None:
                try:
                    object_id = entry.entity_id.split(".", 1)[1]
                except IndexError:
                    object_id = entry.entity_id
                if _prefill_token_re.search(object_id):
                    continue
            # Device class filter
            if dc_set is not None:
                if entry.original_device_class not in dc_set and entry.device_class not in dc_set:
                    continue
            # Area match: entity area_id first, then device area_id fallback
            entity_area = entry.area_id
            if not entity_area and entry.device_id:
                device = dev_reg.async_get(entry.device_id)
                if device:
                    entity_area = device.area_id
            if entity_area == area_id:
                results.append(entry.entity_id)

        return sorted(results)

    def _rank_area_candidates(
        self,
        entity_ids: list[str],
        actuator_device_ids: set[str] | None = None,
        *,
        dedup: bool = True,
    ) -> list[str]:
        """Rank + dedup auto-detected area candidates for confirm steps.

        ONBOARDING-SIMPLIFY-1 (D1). PURE helper — reads registry / state,
        never writes. Called ONLY by the new sensors_confirm /
        devices_confirm steps (wired in Slice 2). Does NOT mutate the
        return contract of `_get_area_entities`.

        Ranking ladder (order = tuple order; lower value = ranked earlier):
          1. Entity's OWN area_id set (not inherited from device area).
          2. Device NOT shared with any known room actuator device.
          3. Entity name NOT matching AUTODETECT_NAME_DENYLIST.
          4. entity_id ascii sort (deterministic tiebreak).

        Dedup key = ``(device_id, registry.original_device_class or
        registry.device_class)``. Live-state ``device_class`` is a ranking
        tiebreak ONLY (state may be ``unknown`` at flow time — registry is
        stable). The `_2`-suffix collapse is a natural consequence for
        CLASSED entities: `sensor.foo_temp` and `sensor.foo_temp_2` share
        device_id + same registry `original_device_class="temperature"` ->
        same dedup key -> single winner.

        **Classless-entity guard (F3):** when the resolved class is None
        (typical for `light.*`, `fan.*`, `cover.*`), collapsing on
        `device_id` alone would shrink a 4-light bar to 1. In that case
        the entity_id is folded into the dedup key so N entities on one
        device_id STAY N. Same guard for device_id-less registrations.
        """
        if not entity_ids:
            return []

        actuator_device_ids = actuator_device_ids or set()

        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(self.hass)

        # P5 (Tier-3 fix-up): dedup is only safe on SINGLE-select buckets
        # (temperature / humidity / illuminance / door — one winner per
        # room). For MULTI-select buckets (motion, occupancy, covers,
        # lights, fans) an FP2 with 4 same-class zones on ONE device_id
        # must pre-fill all 4 — collapsing to a single winner silently
        # loses siblings. When `dedup=False` we RANK ONLY.

        def _score(eid: str) -> tuple:
            reg = ent_reg.async_get(eid)
            if reg is None:
                # Unregistered — rank last, deterministic.
                return (1, 1, 1, eid)
            # Rung 1: own area_id set (0 = better).
            own_area = 0 if reg.area_id else 1
            # Rung 2: device NOT shared with a known actuator (0 = better).
            shared = 1 if (reg.device_id and reg.device_id in actuator_device_ids) else 0
            # Rung 3: denylist name match (1 = worse; last).
            lname = eid.lower()
            denyed = 1 if any(tok in lname for tok in AUTODETECT_NAME_DENYLIST) else 0
            # Rung 4: entity_id sort tiebreak.
            # (F4: dropped inert `disabled_by` rung — upstream
            # `_get_area_entities` already excludes disabled_by is not None,
            # so this ranker never sees a disabled entry.)
            return (own_area, shared, denyed, eid)

        # P5: rank-only path for multi-select buckets — never collapse.
        if not dedup:
            return sorted(entity_ids, key=_score)

        # Dedup by registry-stable key. Winner within a group = lowest score.
        groups: dict[tuple, tuple[tuple, str]] = {}
        for eid in entity_ids:
            reg = ent_reg.async_get(eid)
            if reg is None:
                key = ("__unreg__", eid)  # unique — never collapses
            else:
                dc = reg.original_device_class or reg.device_class
                if reg.device_id is None or dc is None:
                    # F3: no device OR no registry class -> can't safely
                    # dedup (would collapse 4-light bar into 1). Keep
                    # entity_id in the key so N entities stay N.
                    key = (reg.device_id, dc, eid)
                else:
                    key = (reg.device_id, dc)
            score = _score(eid)
            existing = groups.get(key)
            if existing is None or score < existing[0]:
                groups[key] = (score, eid)

        winners = sorted(groups.values(), key=lambda pair: pair[0])
        return [eid for _score, eid in winners]

    def _actuator_device_ids(self) -> set[str]:
        """T1 (Tier-3 fix-up): collect device_ids for entities the operator
        has already confirmed as room actuators (lights, switches, fans,
        covers). The `_rank_area_candidates` shared-actuator rung (rung 2)
        needs this set to demote sensors that live on the SAME device_id
        as a room actuator (typical Zigbee multi-endpoint case).

        Returns an empty set until actuators are confirmed — sensors_confirm
        runs BEFORE devices_confirm, so the sensor step sees {}; the
        devices_confirm step sees the confirmed sensor set's actuators.
        The helper reads only registry, never state.
        """
        eids: list[str] = []
        for k in (CONF_LIGHTS, CONF_AUTO_SWITCHES, CONF_FANS, CONF_COVERS):
            v = self._data.get(k)
            if isinstance(v, list):
                eids.extend(v)
            elif isinstance(v, str) and v:
                eids.append(v)
        if not eids:
            return set()
        try:
            from homeassistant.helpers import entity_registry as er
            ent_reg = er.async_get(self.hass)
        except Exception:  # pragma: no cover - defensive
            return set()
        out: set[str] = set()
        for eid in eids:
            reg = ent_reg.async_get(eid)
            if reg is not None and reg.device_id:
                out.add(reg.device_id)
        return out

    def _detect_weather_entity(self) -> str | None:
        """ONBOARDING-SIMPLIFY-1 (D5-thin): auto-detect a weather entity.

        Prefers the sole `weather.*` when exactly one is registered; else
        returns the alphabetically-first `weather.*` entity_id as a
        pre-filled hint. Returns None when no weather entity exists. The
        CONF field is REUSED (`CONF_WEATHER_ENTITY`, const.py:1124; already
        wired at async_step_integration_config).
        """
        try:
            from homeassistant.helpers import entity_registry as er
            ent_reg = er.async_get(self.hass)
            weather_ids = sorted(
                entry.entity_id
                for entry in ent_reg.entities.values()
                if entry.domain == "weather"
                and entry.disabled_by is None
                and entry.hidden_by is None
            )
        except Exception:  # pragma: no cover - defensive
            _LOGGER.debug("weather auto-detect: registry read failed", exc_info=True)
            return None
        if not weather_ids:
            return None
        return weather_ids[0]

    def _detect_light_capabilities(self, entity_ids: list[str]) -> str:
        """Auto-detect light capabilities from supported_features.

        v3.6.24: Reads supported_features from entity states.
        SUPPORT_COLOR (16) → full, SUPPORT_COLOR_TEMP (2) → brightness,
        SUPPORT_BRIGHTNESS (1) → brightness, else → basic.
        """
        if not entity_ids:
            return LIGHT_CAPABILITY_BASIC

        best = LIGHT_CAPABILITY_BASIC
        for eid in entity_ids:
            state = self.hass.states.get(eid)
            if state is None:
                continue
            features = state.attributes.get("supported_features", 0) or 0
            if features & 16:  # SUPPORT_COLOR
                return LIGHT_CAPABILITY_FULL  # Can't get better than full
            if features & 2:  # SUPPORT_COLOR_TEMP
                best = LIGHT_CAPABILITY_BRIGHTNESS
            elif features & 1 and best == LIGHT_CAPABILITY_BASIC:  # SUPPORT_BRIGHTNESS
                best = LIGHT_CAPABILITY_BRIGHTNESS
        return best

    def _all_person_entities(self) -> list[str]:
        """Phase 2 S1: every ``person.*`` entity, for the People pre-fill."""
        try:
            return sorted(self.hass.states.async_entity_ids("person") or [])
        except Exception:  # noqa: BLE001
            _LOGGER.debug("person pre-fill: state read failed", exc_info=True)
            return []

    async def async_step_integration_config(self, user_input=None):
        """Configure integration-level settings (global sensors, default notifications).

        Weather, People and Phone for alerts are on the first screen; the
        other 8 fields sit in the collapsed ``advanced`` section. An
        un-expanded section's defaults are merged back on submit
        (FORM-CONDITIONAL-FIELDS-1 §3 shape 3). The energy screen always
        follows (§13 row 69).
        """
        if user_input is not None:
            schema = self._integration_config_schema()
            flat, _present = _flatten_sections(user_input, schema)
            user_input = {**_absent_field_defaults(schema, user_input), **flat}
            # §13 row 70: the legacy alert sender (aggregation.py
            # `_process_alerts`) only fires when CONF_NOTIFY_SERVICE is set
            # and calls that service directly; CONF_NOTIFY_TARGET alone
            # sends nothing. The service field is in the collapsed section,
            # so when it is blank use the chosen phone's notify service. An
            # entered service is never overwritten.
            if not user_input.get(CONF_NOTIFY_SERVICE):
                phone = user_input.get(CONF_NOTIFY_TARGET)
                if isinstance(phone, str) and phone.startswith("notify."):
                    user_input[CONF_NOTIFY_SERVICE] = phone
            # Store integration config for later
            self._integration_data = user_input
            # v3.1.6: Route to energy setup next
            return await self.async_step_energy_setup()

        return self.async_show_form(
            step_id="integration_config",
            data_schema=self._integration_config_schema(),
        )

    def _integration_config_schema(self):
        """Full (unfiltered) House form schema. Shown fields first."""
        # Get available notify services for default notifications
        notify_services = []
        if "notify" in self.hass.services.async_services():
            for service_name in self.hass.services.async_services()["notify"].keys():
                notify_services.append({
                    "label": f"notify.{service_name}",
                    "value": f"notify.{service_name}"
                })
        
        if not notify_services:
            notify_services.append({
                "label": "No notify services configured",
                "value": ""
            })
        
        notify_levels = [
            {"label": "Off", "value": NOTIFY_LEVEL_OFF},
            {"label": "Errors Only", "value": NOTIFY_LEVEL_ERRORS},
            {"label": "Important Events", "value": NOTIFY_LEVEL_IMPORTANT},
            {"label": "All Events", "value": NOTIFY_LEVEL_ALL},
        ]

        mobile_targets = [
            t["value"] for t in self._get_mobile_app_targets() if t.get("value")
        ]
        # S1: pre-fill the phone when exactly one mobile app exists.
        phone_guess = mobile_targets[0] if len(mobile_targets) == 1 else None

        return vol.Schema({
            # --- Shown in Simple mode (S1) ---
            # ONBOARDING-SIMPLIFY-1 (D5-thin): pre-fill sole `weather.*`
            # if present; alphabetical-first otherwise. Operator can still
            # clear or change it. REUSE — CONF_WEATHER_ENTITY exists.
            vol.Optional(
                CONF_WEATHER_ENTITY,
                description={"suggested_value": self._detect_weather_entity()},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="weather")
            ),
            # v3.2.0: Person Tracking. Phase 2 S1: pre-filled with every
            # person (was empty); the operator can untick.
            vol.Optional(
                CONF_TRACKED_PERSONS, default=self._all_person_entities()
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="person",
                    multiple=True
                )
            ),
            vol.Optional(
                CONF_NOTIFY_TARGET,
                description=(
                    {"suggested_value": phone_guess} if phone_guess else None
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=self._get_mobile_app_targets(), mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            # --- Collapsed section; defaults merged back when not expanded ---
            vol.Optional(ADVANCED_SECTION): _advanced_section({
            vol.Optional(CONF_OUTSIDE_TEMP_SENSOR): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
            ),
            vol.Optional(CONF_OUTSIDE_HUMIDITY_SENSOR): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="humidity")
            ),
            vol.Optional(CONF_SOLAR_PRODUCTION_SENSOR): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power")
            ),
            vol.Optional(CONF_PERSON_DATA_RETENTION, default=DEFAULT_PERSON_DATA_RETENTION): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0,
                    max=365,
                    step=1,
                    unit_of_measurement="days",
                    mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Optional(CONF_TRANSITION_DETECTION_WINDOW, default=DEFAULT_TRANSITION_WINDOW): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=30,
                    max=300,
                    step=10,
                    unit_of_measurement="seconds",
                    mode=selector.NumberSelectorMode.SLIDER
                )
            ),
            # Default electricity rate (Required with a default: when the
            # section is not expanded, the default is merged back on submit).
            vol.Required(CONF_ELECTRICITY_RATE, default=DEFAULT_ELECTRICITY_RATE): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.01, max=1.00, step=0.01,
                    unit_of_measurement="USD/kWh",
                    mode=selector.NumberSelectorMode.BOX
                )
            ),
            # Default Notifications
            vol.Optional(CONF_NOTIFY_SERVICE): selector.SelectSelector(
                selector.SelectSelectorConfig(options=notify_services, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(CONF_NOTIFY_LEVEL, default=NOTIFY_LEVEL_ERRORS): selector.SelectSelector(
                selector.SelectSelectorConfig(options=notify_levels, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            }),
        })

    async def _mint_house_now(self) -> None:
        """P1 (Tier-3 fix-up): mint the House entry via the internal
        `flow.async_init(source="integration_create")` pattern BEFORE any
        room is committed. This closes the D-CRIT-1 dead path: a first run
        must never end with zero config entries even if the operator never
        adds a room (the `no_occupancy_sensors` guard can otherwise reject
        forever). Idempotent: no-op when `_integration_data` is None or
        when a House entry already exists in this flow's context.
        """
        if self._integration_data is None:
            return
        # Idempotency: if already minted (this flow) don't double-mint.
        if self._integration_entry_id is not None:
            return
        combined = {
            CONF_ENTRY_TYPE: ENTRY_TYPE_INTEGRATION,
            **self._integration_data,
        }
        if self._energy_data:
            combined.update(self._energy_data)
        # async_init does NOT terminate the parent flow — spawns a
        # sibling internal flow that runs async_step_integration_create.
        await self.hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": "integration_create"},
            data=combined,
        )
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_INTEGRATION:
                self._integration_entry_id = entry.entry_id
                break
        # Clear staged integration/energy data — the House is now durable
        # in the registry; do NOT re-mint at room_summary.
        self._integration_data = None
        self._energy_data = None

    async def async_step_energy_setup(self, user_input=None):
        """Configure integration-level energy sensors for predictions and tracking."""
        if user_input is not None:
            # Store energy config and merge with integration data
            self._energy_data = user_input
            # P1 (Tier-3): mint House NOW so a first run that never
            # commits a room still leaves an integration entry behind.
            await self._mint_house_now()
            return await self.async_step_add_first_room()
        
        # v4.2.0: Removed 6 dead fields (grid_import_sensor, grid_import_sensor_2,
        # solar_export_sensor, battery_level_sensor, delivery_rate,
        # export_reimbursement_rate) — all superseded by Envoy auto-derivation on CM
        # or TOU rate files. Constants kept for backward compat with stored configs.
        data_schema = vol.Schema({
            # Whole house monitoring (v4.1.0: multiple sensors)
            vol.Optional(CONF_WHOLE_HOUSE_POWER_SENSORS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power", multiple=True)
            ),
            vol.Optional(CONF_WHOLE_HOUSE_ENERGY_SENSORS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="energy", multiple=True)
            ),
            # Standalone device sensors (EV chargers, pool pumps, water heaters)
            vol.Optional(CONF_HOUSE_DEVICE_POWER_SENSORS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power", multiple=True)
            ),
            vol.Optional(CONF_HOUSE_DEVICE_ENERGY_SENSORS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="energy", multiple=True)
            ),
        })
        
        return self.async_show_form(
            step_id="energy_setup",
            data_schema=data_schema,
        )

    async def async_step_add_first_room(self, user_input=None):
        """P1 (Tier-3 fix-up): after energy_setup the House has already been
        minted (see `_mint_house_now`). Present a menu so 'Skip — add rooms
        later' is a REACHABLE branch (D-CRIT-1 escape) rather than a dead
        path buried behind the room-setup occupancy guard.

        Phase 2 S2: "Set up rooms from areas" is the first choice; the
        one-room path (skip_to_room) stays for homes without areas.
        """
        return self.async_show_menu(
            step_id="add_first_room",
            menu_options=["rooms_from_areas", "skip_to_room", "skip_rooms_later"],
        )

    async def async_step_skip_rooms_later(self, user_input=None):
        """P1 (Tier-3): Skip branch. The House is minted eagerly in
        `_mint_house_now` at the end of `async_step_energy_setup`, so by
        the time this step is reachable the House entry already exists in
        the registry. Guard `_integration_data is not None` for callers
        that bypass energy_setup (defensive belt-and-braces)."""
        await self._mint_house_now()
        # FIX-1 (MEDIUM): use a dedicated abort reason with reassuring
        # copy under config.abort.rooms_skipped in strings/en.json — the
        # step's own config.step block does NOT render on abort, so the
        # generic "not_supported" reason previously read as "install
        # failed" even though the House entry was already created.
        return self.async_abort(reason="rooms_skipped")

    async def async_step_skip_to_room(self, user_input=None):
        """Route to single-room setup (add_first_room menu)."""
        return await self.async_step_room_setup()

    # ============================================================================
    # ONBOARDING-SIMPLIFY-1 phase 2 — S2: rooms from areas, in bulk
    #   rooms_from_areas (pick areas) -> rooms_review (read-only list) ->
    #   one internal `room_bulk_create` flow per room, created one by one
    #   (each awaits its own setup; no parent-entry reload is triggered).
    # Partial failure: a failing room is logged and listed; rooms before
    # and after it are still created. Re-running is safe: a room whose
    # name already exists is skipped ("Already set up").
    # ============================================================================

    def _area_names(self) -> dict[str, str]:
        """``{area_id: name}`` from the HA area registry (empty on error)."""
        try:
            from homeassistant.helpers import area_registry as ar
            return {
                area.id: area.name
                for area in ar.async_get(self.hass).async_list_areas()
            }
        except Exception:  # noqa: BLE001
            _LOGGER.debug("area list: registry read failed", exc_info=True)
            return {}

    def _area_has_occupancy(self, area_id: str) -> bool:
        """True when the area holds at least one motion or occupancy sensor."""
        return bool(
            self._get_area_entities(area_id, "binary_sensor", "motion")
            or self._get_area_entities(area_id, "binary_sensor", "occupancy")
        )

    def _area_prefill(self, area_id: str | None) -> dict:
        """Ranked area candidates per bucket (registry reads only).

        Shared by sensors_confirm / devices_confirm (form defaults) and the
        bulk path (``build_area_room_data``). Dedup discipline per P5:
        multi-select buckets rank only, single-entity buckets dedup. T1:
        real actuator device_ids feed the shared-actuator rung.
        """
        if not area_id:
            return {}
        actuators = self._actuator_device_ids()

        def _multi(domain, dc=None):
            return self._rank_area_candidates(
                self._get_area_entities(area_id, domain, dc),
                actuator_device_ids=actuators, dedup=False,
            )

        def _single(domain, dc=None):
            return self._rank_area_candidates(
                self._get_area_entities(area_id, domain, dc),
                actuator_device_ids=actuators, dedup=True,
            )

        return {
            "motion": _multi("binary_sensor", "motion"),
            "occupancy": _multi("binary_sensor", "occupancy"),
            "temperature": _single("sensor", "temperature"),
            "humidity": _single("sensor", "humidity"),
            "illuminance": _single("sensor", "illuminance"),
            # CONF_DOOR_SENSORS renders as a single-entity selector here.
            "door": _single("binary_sensor", ["door", "opening"]),
            # P7 (Tier-3): area water-leak sensor pre-fill (safety path).
            "water": _single("binary_sensor", ["moisture", "water_leak"]),
            "lights": _multi("light"),
            "fans": _multi("fan"),
            "covers": _multi("cover"),
            # P7 (Tier-3): switch-only rooms (a relay as the only actuator).
            "switches": _multi("switch"),
        }

    def _finalize_room_data(self, data: dict) -> dict:
        """Shared create-time finalisation for single and bulk rooms.

        1. D2/D9 SOFT seed from ROOM_TYPE_FEATURE_DEFAULTS (keys already
           present are NOT overwritten — explicit-False wins).
        2. P2: light capability auto-detected from the confirmed lights.
        3. Entry framing (entry type + House link).
        """
        for _k, _v in ROOM_TYPE_FEATURE_DEFAULTS.get(
            data.get(CONF_ROOM_TYPE), {}
        ).items():
            if _k not in data:
                data[_k] = _v
        lights = data.get(CONF_LIGHTS) or []
        if lights:
            data[CONF_LIGHT_CAPABILITIES] = self._detect_light_capabilities(lights)
        return {
            CONF_ENTRY_TYPE: ENTRY_TYPE_ROOM,
            CONF_INTEGRATION_ENTRY_ID: self._integration_entry_id,
            **data,
        }

    def _plan_bulk_rooms(self, area_ids: list[str]) -> list[dict]:
        """One plan row per picked area: create / no_motion / exists."""
        names = self._area_names()
        existing = self._get_all_room_entries()
        planned: list[str] = []
        plan: list[dict] = []
        for area_id in area_ids:
            name = (names.get(area_id) or str(area_id)).strip()
            row = {"area_id": area_id, "name": name, "status": "create", "data": None}
            if _room_name_collides(existing, name) or name.lower() in planned:
                row["status"] = "exists"
            else:
                prefill = self._area_prefill(area_id)
                if not (prefill.get("motion") or prefill.get("occupancy")):
                    row["status"] = "no_motion"
                else:
                    row["data"] = build_area_room_data(
                        name=name,
                        room_type=guess_room_type_from_area(name),
                        area_id=area_id,
                        prefill=prefill,
                    )
                    planned.append(name.lower())
            plan.append(row)
        return plan

    @staticmethod
    def _bulk_review_text(plan: list[dict]) -> str:
        """Read-only review list. INV-A: every entity that will be written
        is listed — it walks the exact data that will be stored."""
        lines: list[str] = []
        for row in plan:
            if row["status"] == "exists":
                lines.append(f"- **{row['name']}**: Already set up.")
            elif row["status"] == "no_motion":
                lines.append(
                    f"- **{row['name']}**: Not added: no motion sensor in this area."
                )
            else:
                data = row["data"]
                kind = str(data.get(CONF_ROOM_TYPE, ROOM_TYPE_GENERIC)).replace("_", " ")
                ents = ", ".join(room_data_entity_ids(data)) or "none"
                lines.append(f"- **{row['name']}** ({kind}): {ents}")
        return "\n".join(lines) if lines else "No areas picked."

    async def async_step_rooms_from_areas(self, user_input=None):
        """S2 "Set up rooms": pick HA areas. Areas with a motion or
        occupancy sensor (and no room of the same name) are pre-ticked."""
        if user_input is not None:
            self._bulk_area_ids = list(user_input.get(BULK_AREAS_FIELD) or [])
            return await self.async_step_rooms_review()

        names = self._area_names()
        existing = self._get_all_room_entries()
        pre_ticked = [
            area_id
            for area_id, name in sorted(names.items(), key=lambda kv: kv[1])
            if not _room_name_collides(existing, name)
            and self._area_has_occupancy(area_id)
        ]
        data_schema = vol.Schema({
            vol.Optional(BULK_AREAS_FIELD, default=pre_ticked): selector.AreaSelector(
                selector.AreaSelectorConfig(multiple=True)
            ),
        })
        hint = (
            "Areas with a motion sensor are ticked."
            if pre_ticked
            else "No area has a motion sensor yet. Put sensors in HA areas first."
        )
        return self.async_show_form(
            step_id="rooms_from_areas",
            data_schema=data_schema,
            description_placeholders={"name": hint},
        )

    async def async_step_rooms_review(self, user_input=None):
        """S2 "Check your rooms": read-only list; submit creates them."""
        if user_input is not None:
            return await self._create_bulk_rooms(
                getattr(self, "_bulk_plan", None) or []
            )
        self._bulk_plan = self._plan_bulk_rooms(
            getattr(self, "_bulk_area_ids", None) or []
        )
        return self.async_show_form(
            step_id="rooms_review",
            data_schema=vol.Schema({}),
            description_placeholders={
                "name": self._bulk_review_text(self._bulk_plan)
            },
        )

    async def _create_bulk_rooms(self, plan: list[dict]):
        """Create every planned room, one at a time.

        The skip-existing guard runs right before each create, so a re-run
        after a partial failure only creates what is still missing.
        """
        await self._mint_house_now()
        if self._integration_entry_id is None:
            house = self._find_integration_entry()
            if house is not None:
                self._integration_entry_id = house.entry_id
        created: list[str] = []
        skipped: list[str] = []
        failed: list[str] = []
        t0 = time.monotonic()
        for row in plan:
            if row["status"] != "create":
                skipped.append(row["name"])
                continue
            if _room_name_collides(self._get_all_room_entries(), row["name"]):
                skipped.append(row["name"])
                continue
            room_data = self._finalize_room_data(dict(row["data"]))
            try:
                result = await self.hass.config_entries.flow.async_init(
                    DOMAIN,
                    context={"source": "room_bulk_create"},
                    data=room_data,
                )
            except Exception:  # noqa: BLE001 — keep going; listed as failed
                _LOGGER.exception("Bulk room create failed for %r", row["name"])
                failed.append(row["name"])
                continue
            if isinstance(result, dict) and result.get("type") == "create_entry":
                created.append(row["name"])
            else:
                failed.append(row["name"])
        _LOGGER.info(
            "Bulk room create: %d created, %d skipped, %d failed in %.2fs",
            len(created), len(skipped), len(failed), time.monotonic() - t0,
        )
        self._bulk_result = {
            "created": created, "skipped": skipped, "failed": failed,
        }
        return self.async_abort(
            reason="rooms_created",
            description_placeholders={
                "created": str(len(created)),
                "skipped": str(len(skipped)),
                "failed": ", ".join(failed) if failed else "none",
            },
        )

    async def async_step_room_bulk_create(self, user_input=None):
        """Internal: create one room entry for the bulk path (mirrors
        ``async_step_integration_create``)."""
        if (
            user_input is not None
            and user_input.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ROOM
        ):
            if _room_name_collides(
                self._get_all_room_entries(), user_input.get(CONF_ROOM_NAME) or ""
            ):
                return self.async_abort(reason="room_name_exists")
            return self.async_create_entry(
                title=user_input[CONF_ROOM_NAME],
                data=user_input,
            )
        return self.async_abort(reason="not_supported")

    async def async_step_zone_setup(self, user_input=None):
        """Handle zone setup."""
        errors = {}
        
        if user_input is not None:
            zone_name = user_input.get(CONF_ZONE_NAME, "").strip()

            # Validate zone name
            if not zone_name:
                errors["base"] = "zone_name_exists"
            elif _ZONE_NAME_PLUS_SEPARATOR_RE.search(zone_name):
                # v4.7.5 post-review (A-H3, Bug Class #47 sub-class): reject
                # ' + ' in zone names so the canonical merge label produced by
                # iter_canonical_hvac_zones (hvac_zones.py:788) — and the
                # `" + "` split fallback in energy.py — stay unambiguous.
                errors["base"] = "zone_name_contains_plus"
            else:
                # Check for duplicate zone names
                existing_zones = self._get_existing_zones()
                if zone_name.lower() in [z.lower() for z in existing_zones]:
                    errors["base"] = "zone_name_exists"
            
            if not errors:
                # Get selected room entries and update their zone
                selected_rooms = user_input.get(CONF_ZONE_ROOMS, [])

                # Update each room's zone assignment
                for room_entry_id in selected_rooms:
                    room_entry = self.hass.config_entries.async_get_entry(room_entry_id)
                    if room_entry:
                        new_options = dict(room_entry.options)
                        new_options[CONF_ZONE] = zone_name
                        self.hass.config_entries.async_update_entry(
                            room_entry,
                            options=new_options
                        )

                # v3.6.0: Add zone to Zone Manager entry instead of creating new entry
                zone_manager_entry = self._find_zone_manager_entry()
                if zone_manager_entry:
                    merged = {**zone_manager_entry.data, **zone_manager_entry.options}
                    zones = {
                        k: dict(v) for k, v in merged.get("zones", {}).items()
                    }
                    zones[zone_name] = {
                        CONF_ZONE_DESCRIPTION: user_input.get(CONF_ZONE_DESCRIPTION, ""),
                        CONF_ZONE_ROOMS: selected_rooms,
                        # v5.7.0 WS-A4: per-zone outdoor flag — excluded from
                        # the indoor-occupancy aggregation gating AWAY path β.
                        CONF_ZONE_IS_OUTDOOR: user_input.get(
                            CONF_ZONE_IS_OUTDOOR, DEFAULT_ZONE_IS_OUTDOOR
                        ),
                    }
                    self.hass.config_entries.async_update_entry(
                        zone_manager_entry,
                        options={**zone_manager_entry.options, "zones": zones},
                    )
                    # Reload the zone manager entry to pick up the new zone
                    self.hass.async_create_task(
                        self.hass.config_entries.async_reload(zone_manager_entry.entry_id)
                    )
                    return self.async_abort(reason="zone_added")
                else:
                    # Fallback: create legacy zone entry if no Zone Manager exists
                    return self.async_create_entry(
                        title=f"📍 {zone_name}",
                        data={
                            CONF_ENTRY_TYPE: ENTRY_TYPE_ZONE,
                            CONF_ZONE_NAME: zone_name,
                            CONF_ZONE_DESCRIPTION: user_input.get(CONF_ZONE_DESCRIPTION, ""),
                            CONF_ZONE_ROOMS: selected_rooms,
                            # v5.7.0 WS-A4: persist on legacy zone entries too.
                            CONF_ZONE_IS_OUTDOOR: user_input.get(
                                CONF_ZONE_IS_OUTDOOR, DEFAULT_ZONE_IS_OUTDOOR
                            ),
                            CONF_INTEGRATION_ENTRY_ID: self._integration_entry_id or self._find_integration_entry().entry_id,
                        }
                    )
        
        # Get room entries for selection
        room_entries = self._get_all_room_entries()
        room_options = [
            {
                "label": entry.data.get(CONF_ROOM_NAME, entry.title),
                "value": entry.entry_id
            }
            for entry in room_entries
        ]
        
        # Build schema based on whether rooms exist
        schema_fields = {
            vol.Required(CONF_ZONE_NAME): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            ),
            vol.Optional(CONF_ZONE_DESCRIPTION): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            ),
            # v5.7.0 WS-A4: outdoor zone flag. Default False — only flip True
            # for zones whose occupancy should NOT count toward indoor presence
            # accounting (doorbell-camera "Outside", "Front Porch"). Outdoor
            # zones still surface in `any_zone_occupied` for non-presence
            # consumers; they are excluded from the WS-A2 path-β indoor guard
            # and the WS-A4 indoor-zone aggregation.
            vol.Optional(
                CONF_ZONE_IS_OUTDOOR,
                default=DEFAULT_ZONE_IS_OUTDOOR,
            ): selector.BooleanSelector(),
        }
        
        # Only add room selector if rooms exist
        if room_options:
            schema_fields[vol.Optional(CONF_ZONE_ROOMS)] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=room_options,
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN
                )
            )
        
        data_schema = vol.Schema(schema_fields)
        
        return self.async_show_form(
            step_id="zone_setup",
            data_schema=data_schema,
            errors=errors,
        )
    
    async def async_step_room_setup(self, user_input=None):
        """Handle room setup - basic room information."""
        errors = {}

        if user_input is not None:
            # ROOM-NAME-UNIQUE-1 (v-stamp): reject a duplicate room name at
            # CREATE time (mirrors the zone_name_exists guard in
            # async_step_zone_setup). Case-insensitive, whitespace-trimmed —
            # duplicate room names collide downstream (title, zone-rooms
            # write-through, entity slugs) exactly as duplicate zone names do.
            room_name = (user_input.get(CONF_ROOM_NAME) or "").strip()
            # Phase 2 S3: a blank name takes the picked area's name.
            if not room_name and user_input.get(CONF_AREA_ID):
                room_name = (
                    self._area_names().get(user_input[CONF_AREA_ID]) or ""
                ).strip()
            if not room_name:
                errors["base"] = "name_required"
            elif _room_name_collides(self._get_all_room_entries(), room_name):
                errors["base"] = "room_name_exists"

            if not errors:
                # Store the TRIMMED name so " Kitchen " persists as "Kitchen"
                # (title/entity slugs consume this string verbatim).
                self._data.update(user_input)
                self._data[CONF_ROOM_NAME] = room_name
                # ONBOARDING-SIMPLIFY-1 (D3): essentials-only room_setup —
                # occupancy timeout is auto-derived from room TYPE (was a
                # visible schema field pre-cycle; now deferred to Options).
                # Timeout writes ALWAYS occur here (INV-3 parity: consumer
                # fallbacks assume the key is present).
                room_type = self._data.get(CONF_ROOM_TYPE, ROOM_TYPE_GENERIC)
                self._data[CONF_OCCUPANCY_TIMEOUT] = room_type_defaults(
                    room_type
                )[CONF_OCCUPANCY_TIMEOUT]
                return await self.async_step_room_class()

        room_types = [
            {"label": "Bedroom", "value": ROOM_TYPE_BEDROOM},
            {"label": "Closet", "value": ROOM_TYPE_CLOSET},
            {"label": "Bathroom", "value": ROOM_TYPE_BATHROOM},
            {"label": "Media Room / Entertainment", "value": ROOM_TYPE_MEDIA_ROOM},
            {"label": "Garage / Workshop", "value": ROOM_TYPE_GARAGE},
            {"label": "Utility Room", "value": ROOM_TYPE_UTILITY},
            {"label": "Common Area (Living/Dining)", "value": ROOM_TYPE_COMMON_AREA},
            {"label": "Generic Room", "value": ROOM_TYPE_GENERIC},
            {"label": "Infrastructure (Always-On Equipment)", "value": ROOM_TYPE_INFRASTRUCTURE},
            # HVAC-ZONE-CONDITIONING-DEMAND-1 D4: hallway = CIRCULATION exclusion for HVAC-occupancy.
            {"label": "Hallway (Circulation — excluded from HVAC occupancy)", "value": ROOM_TYPE_HALLWAY},
        ]

        # v3.3.5.3: Get existing zones from Zone config entries
        existing_zones = self._get_existing_zones()
        zone_options = [{"label": z, "value": z} for z in sorted(existing_zones)]

        # Build base schema
        # Phase 2 S3: Area first; a blank name takes the area's name.
        schema_fields = {
            vol.Optional(CONF_AREA_ID): selector.AreaSelector(),
            vol.Optional(CONF_ROOM_NAME): selector.TextSelector(),
            vol.Required(CONF_ROOM_TYPE, default=ROOM_TYPE_GENERIC): selector.SelectSelector(
                selector.SelectSelectorConfig(options=room_types, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
        }
        
        # v3.3.5.3: Only add zone selector if zones exist
        # To create a new zone, use "Add new Zone" from integration options menu
        if zone_options:
            schema_fields[vol.Optional(CONF_ZONE)] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=zone_options,
                    custom_value=False,  # Select existing only
                    mode=selector.SelectSelectorMode.DROPDOWN
                )
            )
        
        # ONBOARDING-SIMPLIFY-1 (D3): essentials-only room_setup. Prior
        # cycle exposed CONF_SHARED_SPACE* + CONF_OCCUPANCY_TIMEOUT +
        # CONF_OCCUPANCY_DEBOUNCE here — those moved to Options (D7 parity;
        # OCCUPANCY_TIMEOUT is auto-derived from TYPE at submit above).
        # CONF_ZONE stays on essentials CONDITIONALLY per operator ruling
        # (2026-09-12): removing it would create a zone-less-new-room
        # behavior change we explicitly chose not to ship.

        data_schema = vol.Schema(schema_fields)

        return self.async_show_form(
            step_id="room_setup",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={"name": "Basic room setup"},
        )

    # ============================================================================
    # ONBOARDING-SIMPLIFY-1 (D3) — reshaped essentials chain
    #   room_setup -> room_class -> sensors_confirm -> devices_confirm ->
    #   room_summary -> async_create_entry
    # Old mid-flow menus (automation_behavior, init_automation_chaining,
    # climate, fan_speeds, energy, notifications, night_light_detail,
    # cover_behavior) are UNREACHED from create-path; they remain live
    # methods for the Options flow (D7 parity — every field editable there).
    # ============================================================================

    async def async_step_room_class(self, user_input=None):
        """D3 step 2: class question (wet-room / guest-room). Writes existing
        flags CONF_WET_ROOM + CONF_ROOM_IS_GUEST_ROOM. Utility / Infrastructure
        are room TYPES (already picked in step 1), not class booleans.

        Defaults are SOFT — pre-filled from ROOM_TYPE_FEATURE_DEFAULTS where
        applicable (e.g. bathroom -> wet_room=True), but operator override
        wins (final seed pass at room_summary respects existing keys).
        """
        room_type = self._data.get(CONF_ROOM_TYPE, ROOM_TYPE_GENERIC)
        type_defaults = room_type_defaults(room_type)
        default_wet = type_defaults[CONF_WET_ROOM]
        default_guest = type_defaults[CONF_ROOM_IS_GUEST_ROOM]

        # FORM-CONDITIONAL-FIELDS-1 §13 row 68: the step always shows (it
        # was skipped outside the retired HA Advanced mode).
        if user_input is not None:
            # Persist explicit operator choice into _data so the D9 seed at
            # room_summary sees it (SOFT semantics: explicit-False wins).
            self._data[CONF_WET_ROOM] = bool(user_input.get(CONF_WET_ROOM, default_wet))
            self._data[CONF_ROOM_IS_GUEST_ROOM] = bool(
                user_input.get(CONF_ROOM_IS_GUEST_ROOM, default_guest)
            )
            return await self.async_step_sensors_confirm()

        data_schema = vol.Schema({
            vol.Optional(CONF_WET_ROOM, default=default_wet): selector.BooleanSelector(),
            vol.Optional(CONF_ROOM_IS_GUEST_ROOM, default=default_guest): selector.BooleanSelector(),
        })
        return self.async_show_form(
            step_id="room_class",
            data_schema=data_schema,
            description_placeholders={
                "name": "Room class — humidity handling and guest-room rules.",
            },
        )

    async def async_step_sensors_confirm(self, user_input=None):
        """D3 step 3: pre-filled sensors via _rank_area_candidates.

        Occupancy retains the hard `no_occupancy_sensors` guard (INV-2
        intentional exception). Non-required buckets (temp / humidity / lux
        / door) accept `[]`/empty and persist EMPTY when the operator clears
        the pre-filled selector (INV-2 anchor). D6 empty-area legibility:
        if a bucket has zero candidates in the area, the description
        placeholder tells the operator why + how to fix.
        """
        errors: dict[str, str] = {}
        submitted: dict | None = None
        area_id = self._data.get(CONF_AREA_ID)
        prefill = self._area_prefill(area_id)
        if user_input is not None:
            # FORM-CONDITIONAL-FIELDS-1 rev 4 (H4): every field is on the
            # first screen (no section), so nothing is backfilled.
            motion = user_input.get(CONF_MOTION_SENSORS, []) or []
            mmwave = user_input.get(CONF_MMWAVE_SENSORS, []) or []
            occupancy = user_input.get(CONF_OCCUPANCY_SENSORS, []) or []
            if not motion and not mmwave and not occupancy:
                errors["base"] = "no_occupancy_sensors"
                # FIX-2 (LOW): retain the operator's submitted values so
                # cleared single-entity selectors stay cleared across the
                # error re-render (do not re-suggest the area guess).
                submitted = dict(user_input)
            else:
                # INV-2: persist EXACTLY what the operator submitted for
                # non-required buckets. Do NOT re-apply the pre-filled guess
                # when a selector was cleared. `user_input` from voluptuous
                # already carries `[]` for an emptied multi-selector and
                # omits keys the operator explicitly cleared to empty for
                # single-entity selectors — the update below is a straight
                # merge without back-filling.
                self._data.update(user_input)
                return await self.async_step_devices_confirm()

        # D6 empty-area legibility hints
        empty_buckets = []
        for label in ("temperature", "humidity", "illuminance", "door"):
            if area_id and not prefill.get(label):
                empty_buckets.append(label)
        hint = (
            f"No {', '.join(empty_buckets)} sensor(s) found in this area — "
            f"assign entities to the HA area or leave blank."
            if empty_buckets else "Confirm auto-detected sensors."
        )

        return self.async_show_form(
            step_id="sensors_confirm",
            data_schema=self._sensors_confirm_schema(prefill, submitted),
            errors=errors,
            description_placeholders={"name": hint},
        )

    def _sensors_confirm_schema(self, prefill: dict, submitted: dict | None):
        """Full (unfiltered) sensors_confirm schema.

        Defaults come from ``area_sensor_defaults`` — the same helper the
        bulk path uses (plan-review finding 4). FORM-CONDITIONAL-FIELDS-1
        rev 4 (H4): presence radars, door and water leak stay on the first
        screen (their area guesses travel as ``suggested_value``, which a
        section backfill could not restore).
        """
        defaults = area_sensor_defaults(prefill)

        # P4 (Tier-3 fix-up): single-entity selectors use
        # `description={"suggested_value": guess}`, NOT `default=guess`.
        # With `default=` voluptuous re-fills the field when the operator
        # submits with the field omitted (cleared) — INV-2 violation
        # (v5.37.1 hazard, see quality/tests/test_v5_37_1_clear_sensor_fields.py).
        # `suggested_value` pre-fills the FORM but does NOT re-inject on
        # submit when the operator cleared it. Multi-select buckets keep
        # `default=[]` — an empty multi-selector serializes to `[]`
        # unambiguously so it round-trips.
        def _opt_single(key):
            # FIX-2: if the operator submitted the form (error re-render),
            # prefer their value — including an EXPLICIT clear (empty /
            # missing) — over the area guess.
            if submitted is not None:
                val = submitted.get(key)
            else:
                val = defaults.get(key)
            desc: dict = {}
            if val:
                desc["suggested_value"] = val
            return vol.Optional(key, description=desc or None)

        def _multi(key):
            # FIX-2: an operator who submitted `[]` (cleared) must not see
            # the area guess again.
            if submitted is not None:
                val = submitted.get(key, []) or []
            else:
                val = defaults.get(key) or []
            return vol.Optional(key, default=val)

        return vol.Schema({
            _multi(CONF_MOTION_SENSORS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
            ),
            _multi(CONF_MMWAVE_SENSORS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
            ),
            _multi(CONF_OCCUPANCY_SENSORS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
            ),
            _opt_single(CONF_TEMPERATURE_SENSOR): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
            ),
            _opt_single(CONF_HUMIDITY_SENSOR): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="humidity")
            ),
            _opt_single(CONF_ILLUMINANCE_SENSOR): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="illuminance")
            ),
            _opt_single(CONF_DOOR_SENSORS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", device_class=["door", "opening"])
            ),
            # P7 (Tier-3 fix-up): CONF_WATER_LEAK_SENSOR area pre-fill
            # (safety path).
            _opt_single(CONF_WATER_LEAK_SENSOR): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", device_class=["moisture", "water_leak"])
            ),
        })

    async def async_step_devices_confirm(self, user_input=None):
        """D3 step 4: essentials devices with area pre-fill.

        Night-lights + covers-behavior EXCLUDED from essentials auto-prefill
        per D9-M5 decision — set intentionally via Options, not on create.
        FORM-CONDITIONAL-FIELDS-1 rev 4 (H4): every field is on the first
        screen, so nothing is backfilled.
        """
        prefill = self._area_prefill(self._data.get(CONF_AREA_ID))
        if user_input is not None:
            self._data.update(user_input)
            # P2 (Tier-3 fix-up): light capability is auto-detected from
            # the confirmed lights in the shared `_finalize_room_data`.
            return await self.async_step_room_summary()

        return self.async_show_form(
            step_id="devices_confirm",
            data_schema=self._devices_confirm_schema(prefill),
            description_placeholders={"name": "Confirm auto-detected devices."},
        )

    def _devices_confirm_schema(self, prefill: dict):
        """Full (unfiltered) devices_confirm schema; defaults from the
        shared ``area_device_defaults`` (plan-review finding 4)."""
        defaults = area_device_defaults(prefill)

        def _multi(key):
            val = defaults.get(key) or []
            return vol.Optional(key, default=val)

        return vol.Schema({
            _multi(CONF_LIGHTS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["light", "switch"], multiple=True)
            ),
            # P7: AUTO_SWITCHES with area pre-fill so switch-only rooms are
            # not silently mute at create time.
            _multi(CONF_AUTO_SWITCHES): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="switch", multiple=True)
            ),
            _multi(CONF_FANS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["fan", "switch"], multiple=True)
            ),
            _multi(CONF_HUMIDITY_FANS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["fan", "switch"], multiple=True)
            ),
            _multi(CONF_COVERS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="cover", multiple=True)
            ),
        })

    async def async_step_room_summary(self, user_input=None):
        """D3 step 5 (final): read-only recap. On submit:
        1. Apply D2/D9 SOFT seed from ROOM_TYPE_FEATURE_DEFAULTS (single
           producer; explicit-False wins because keys already present in
           self._data from prior steps are NOT overwritten).
        2. D4 ribbon: spawn House entry via flow.async_init(
           source="integration_create") when `_integration_data` is present
           (same internal-init pattern used at async_step_notifications
           :2432-2447).
        3. `async_create_entry` for the room. This TERMINATES the flow.
        """
        if user_input is not None:
            # P1 (Tier-3): the House is minted eagerly in energy_setup via
            # `_mint_house_now`, so by the time we reach room_summary the
            # integration entry already exists and `_integration_entry_id`
            # is set. The idempotent helper handles any bypass path.
            await self._mint_house_now()

            # ROOM-NAME-UNIQUE-1 fix-up: TOCTOU re-check right before
            # entry creation — another concurrent flow (or an accepted
            # rename in the options flow) may have registered a colliding
            # name after room_setup was submitted. Abort the wizard with
            # the same error key so the operator sees a coherent message.
            _final_name = (self._data.get(CONF_ROOM_NAME) or "").strip()
            if _room_name_collides(self._get_all_room_entries(), _final_name):
                _LOGGER.info(
                    "Room create aborted (race): name=%r collided at "
                    "create time", _final_name,
                )
                return self.async_abort(reason="room_name_exists")

            # Shared with the bulk path: D2/D9 SOFT seed, P2 light
            # capability, entry framing.
            room_data = self._finalize_room_data(self._data)
            return self.async_create_entry(
                title=self._data[CONF_ROOM_NAME],
                data=room_data,
            )

        n_motion = len(self._data.get(CONF_MOTION_SENSORS, []) or [])
        n_occ = len(self._data.get(CONF_OCCUPANCY_SENSORS, []) or [])
        n_lights = len(self._data.get(CONF_LIGHTS, []) or [])
        summary_text = (
            f"Create room '{self._data.get(CONF_ROOM_NAME)}' "
            f"(type={self._data.get(CONF_ROOM_TYPE)}) with "
            f"{n_motion + n_occ} occupancy sensor(s), {n_lights} light(s). "
            f"Submit to finish; tune advanced settings via Options."
        )
        return self.async_show_form(
            step_id="room_summary",
            data_schema=vol.Schema({}),
            description_placeholders={"name": summary_text},
        )

    def _get_existing_zones(self) -> set[str]:
        """Get existing zones from Zone Manager and legacy Zone config entries.

        v3.6.0: Reads zones from the Zone Manager entry first, then falls
        back to legacy individual zone config entries for backward compat.
        """
        zones = set()
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE_MANAGER:
                merged = {**entry.data, **entry.options}
                for zone_name in merged.get("zones", {}):
                    zones.add(zone_name)
            elif entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE:
                zone_name = entry.data.get(CONF_ZONE_NAME)
                if zone_name:
                    zones.add(zone_name)
        return zones

    async def async_step_sensors(self, user_input=None):
        """Handle sensor configuration."""
        errors = {}

        if user_input is not None:
            # Validate at least one occupancy detection method
            motion = user_input.get(CONF_MOTION_SENSORS, [])
            mmwave = user_input.get(CONF_MMWAVE_SENSORS, [])
            occupancy = user_input.get(CONF_OCCUPANCY_SENSORS, [])

            if not motion and not mmwave and not occupancy:
                errors["base"] = "no_occupancy_sensors"
            else:
                if CONF_SCANNER_AREAS in user_input:
                    user_input[CONF_SCANNER_AREAS] = strip_own_area(
                        user_input[CONF_SCANNER_AREAS],
                        self._data.get(CONF_AREA_ID),
                    )
                self._data.update(user_input)
                return await self.async_step_devices()

        door_types = [
            {"label": "Interior Door (room-to-room)", "value": DOOR_TYPE_INTERIOR},
            {"label": "Egress Door (exterior/security)", "value": DOOR_TYPE_EGRESS},
        ]

        # v3.6.24: Area pre-population for initial setup
        area_id = self._data.get(CONF_AREA_ID)
        area_binary = self._get_area_entities(area_id, "binary_sensor") if area_id else []
        area_sensors = self._get_area_entities(area_id, "sensor") if area_id else []

        # Filter binary_sensors by device class for pre-population
        area_motion = self._get_area_entities(area_id, "binary_sensor", "motion") if area_id else []
        area_occupancy = self._get_area_entities(area_id, "binary_sensor", "occupancy") if area_id else []
        area_temp = self._get_area_entities(area_id, "sensor", "temperature") if area_id else []
        area_humidity = self._get_area_entities(area_id, "sensor", "humidity") if area_id else []
        area_illuminance = self._get_area_entities(area_id, "sensor", "illuminance") if area_id else []
        area_door = self._get_area_entities(area_id, "binary_sensor", ["door", "opening"]) if area_id else []
        area_window = self._get_area_entities(area_id, "binary_sensor", ["window", "door", "opening", "garage_door"]) if area_id else []
        area_water = self._get_area_entities(area_id, "binary_sensor", ["moisture", "water_leak"]) if area_id else []

        data_schema = vol.Schema({
            vol.Optional(CONF_MOTION_SENSORS, default=area_motion or []): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
            ),
            vol.Optional(CONF_MMWAVE_SENSORS, default=[]): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
            ),
            vol.Optional(CONF_OCCUPANCY_SENSORS, default=area_occupancy or []): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
            ),
            # v3.2.4: Scanner areas for sparse scanner homes
            # Optional - only needed if BLE scanners are in different HA areas than the room
            vol.Optional(CONF_SCANNER_AREAS, default=[]): selector.AreaSelector(
                selector.AreaSelectorConfig(multiple=True)
            ),
            # v4.7.16 D4: Per-room camera-presence opt-out
            vol.Optional(
                CONF_DISABLE_CAMERA_PRESENCE,
                default=DEFAULT_DISABLE_CAMERA_PRESENCE,
            ): selector.BooleanSelector(),
            # Room-camera fusion (2026-08-01): NEW key CONF_ROOM_CAMERAS.
            # Multi-select of ANY entity of/near a physical camera; the
            # resolver hops to the device and discovers per-integration
            # capabilities. Intentionally NO domain filter — plan D1 requires
            # accepting camera.*, binary_sensor.*, sensor.*, switch.*.
            # Distinct key from CONF_CAMERA_PERSON_ENTITIES so the v3.4.5
            # integration-migration does not eat it.
            vol.Optional(
                CONF_ROOM_CAMERAS,
                default=[],
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(multiple=True)
            ),
            vol.Optional(CONF_TEMPERATURE_SENSOR, default=area_temp[0] if area_temp else vol.UNDEFINED): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
            ),
            vol.Optional(CONF_HUMIDITY_SENSOR, default=area_humidity[0] if area_humidity else vol.UNDEFINED): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="humidity")
            ),
            vol.Optional(CONF_ILLUMINANCE_SENSOR, default=area_illuminance[0] if area_illuminance else vol.UNDEFINED): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="illuminance")
            ),
            vol.Optional(CONF_DOOR_SENSORS, default=area_door[0] if area_door else vol.UNDEFINED): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", device_class=["door", "opening"])
            ),
            vol.Optional(CONF_DOOR_TYPE, default=DOOR_TYPE_INTERIOR): selector.SelectSelector(
                selector.SelectSelectorConfig(options=door_types, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(CONF_WINDOW_SENSORS, default=area_window[0] if area_window else vol.UNDEFINED): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", device_class=["window", "door", "opening", "garage_door"])
            ),
            # v4.7.8 D1: Per-room egress flag. When True (default), this room's
            # window is treated as an egress (kid-can-forget) opening that
            # triggers the HVAC zone egress pause. Master switch on the HVAC
            # Coordinator device gates the whole feature.
            vol.Optional(
                CONF_IS_EGRESS_WINDOW,
                default=DEFAULT_IS_EGRESS_WINDOW,
            ): selector.BooleanSelector(),
            # v3.1.0: Water leak sensor
            vol.Optional(CONF_WATER_LEAK_SENSOR, default=area_water[0] if area_water else vol.UNDEFINED): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", device_class=["moisture", "water_leak"])
            ),
        })

        return self.async_show_form(
            step_id="sensors",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={"name": "Configure sensors - at least one occupancy sensor required"},
        )

    async def async_step_devices(self, user_input=None):
        """Handle device configuration.

        v3.6.24: Night light detail fields moved to conditional sub-step.
        Cover type moved to cover_behavior sub-step. Area pre-population added.
        """
        if user_input is not None:
            self._data.update(user_input)
            # v3.6.24: Conditional routing — night light detail if night lights selected
            if user_input.get(CONF_NIGHT_LIGHTS):
                return await self.async_step_night_light_detail()
            # v3.6.24: Skip to cover_behavior if covers, else automation_behavior
            if user_input.get(CONF_COVERS):
                return await self.async_step_cover_behavior()
            return await self.async_step_automation_behavior()

        # v3.6.24: Area pre-population
        area_id = self._data.get(CONF_AREA_ID)
        area_lights = self._get_area_entities(area_id, "light") if area_id else []
        area_fans = self._get_area_entities(area_id, "fan") if area_id else []
        area_covers = self._get_area_entities(area_id, "cover") if area_id else []
        area_switches = self._get_area_entities(area_id, "switch") if area_id else []

        # v3.6.24: Auto-detect light capabilities from area lights
        detected_cap = self._detect_light_capabilities(area_lights) if area_lights else LIGHT_CAPABILITY_BASIC

        light_capabilities = [
            {"label": "Basic On/Off Only", "value": LIGHT_CAPABILITY_BASIC},
            {"label": "Brightness Control", "value": LIGHT_CAPABILITY_BRIGHTNESS},
            {"label": "Brightness + Color", "value": LIGHT_CAPABILITY_FULL},
        ]

        data_schema = vol.Schema({
            vol.Optional(CONF_LIGHTS, default=area_lights or []): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["light", "switch"], multiple=True)
            ),
            vol.Optional(CONF_LIGHT_CAPABILITIES, default=detected_cap): selector.SelectSelector(
                selector.SelectSelectorConfig(options=light_capabilities, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            # v3.2.2.5: Night lights (subset of CONF_LIGHTS) — detail fields in sub-step
            vol.Optional(CONF_NIGHT_LIGHTS, default=[]): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["light", "switch"], multiple=True)
            ),
            vol.Optional(CONF_FANS, default=area_fans or []): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["fan", "switch"], multiple=True)
            ),
            vol.Optional(CONF_HUMIDITY_FANS, default=[]): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["fan", "switch"], multiple=True)
            ),
            # Fan-noise mitigation D1: per-room adjacency for the
            # Layer-1 BLE corroboration ladder. Rooms whose BLE
            # presence should be treated as "probably the same person
            # drifting" for fan-interference purposes (example:
            # bathroom <-> adjacent bedroom). Empty list is safe: L2
            # of the ladder simply does not fire and L1 + L3 still
            # work. Stored as a list of OTHER room config entry_ids.
            vol.Optional(CONF_ADJACENT_ROOMS, default=[]): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {
                            "label": e.data.get(CONF_ROOM_NAME, e.title),
                            "value": e.entry_id,
                        }
                        for e in self._get_all_room_entries()
                    ],
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            # Fan-noise Mode-2 per-room flags. The master kill switch
            # (CONF_FAN_RECHECK_ENABLED, default OFF) lives on the Presence
            # Coordinator; this trio is per-room. Mode-2 (room-tier fan-
            # pause + clean recheck) only fires when BOTH master AND
            # CONF_ROOM_FAN_RECHECK_ENABLED are True. Per-room defaults
            # are ON (DEFAULT_ROOM_FAN_RECHECK_ENABLED, DEFAULT_FAN_RECHECK_L2_ALLOWED,
            # DEFAULT_FAN_RECHECK_TRUST_SENSORS_OK all True) — opt-in still
            # gated by the master kill switch staying OFF until validated.
            vol.Optional(
                CONF_ROOM_FAN_RECHECK_ENABLED,
                default=DEFAULT_ROOM_FAN_RECHECK_ENABLED,
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_FAN_RECHECK_L2_ALLOWED,
                default=DEFAULT_FAN_RECHECK_L2_ALLOWED,
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_FAN_RECHECK_TRUST_SENSORS_OK,
                default=DEFAULT_FAN_RECHECK_TRUST_SENSORS_OK,
            ): selector.BooleanSelector(),
            vol.Optional(CONF_COVERS, default=area_covers or []): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="cover", multiple=True)
            ),
            vol.Optional(CONF_AUTO_SWITCHES, default=area_switches or []): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="switch", multiple=True)
            ),
            vol.Optional(CONF_MANUAL_SWITCHES, default=[]): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain=["switch", "light", "fan"],
                    multiple=True,
                )
            ),
        })

        return self.async_show_form(
            step_id="devices",
            data_schema=data_schema,
            description_placeholders={"name": "Select devices to control"},
        )

    async def async_step_night_light_detail(self, user_input=None):
        """Handle night light detail configuration.

        v3.6.24: Conditional sub-step — only shown when night lights are selected.
        """
        if user_input is not None:
            self._data.update(user_input)
            # Route to cover_behavior if covers selected, else automation_behavior
            if self._data.get(CONF_COVERS):
                return await self.async_step_cover_behavior()
            return await self.async_step_automation_behavior()

        data_schema = vol.Schema({
            vol.Optional(CONF_NIGHT_LIGHT_SLEEP_BRIGHTNESS, default=DEFAULT_NIGHT_LIGHT_SLEEP_BRIGHTNESS): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=100, mode=selector.NumberSelectorMode.SLIDER, unit_of_measurement="%")
            ),
            vol.Optional(CONF_NIGHT_LIGHT_SLEEP_COLOR, default=DEFAULT_NIGHT_LIGHT_SLEEP_COLOR): selector.ColorTempSelector(
                selector.ColorTempSelectorConfig(unit=selector.ColorTempSelectorUnit.KELVIN, min=2000, max=6500)
            ),
            vol.Optional(CONF_NIGHT_LIGHT_DAY_BRIGHTNESS, default=DEFAULT_NIGHT_LIGHT_DAY_BRIGHTNESS): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=100, mode=selector.NumberSelectorMode.SLIDER, unit_of_measurement="%")
            ),
            vol.Optional(CONF_NIGHT_LIGHT_DAY_COLOR, default=DEFAULT_NIGHT_LIGHT_DAY_COLOR): selector.ColorTempSelector(
                selector.ColorTempSelectorConfig(unit=selector.ColorTempSelectorUnit.KELVIN, min=2000, max=6500)
            ),
        })

        return self.async_show_form(
            step_id="night_light_detail",
            data_schema=data_schema,
            description_placeholders={"name": "Configure night light brightness and color"},
        )

    async def async_step_cover_behavior(self, user_input=None):
        """Handle cover automation behavior configuration.

        v3.6.24: Conditional sub-step — only shown when covers are selected.
        Cover fields extracted from automation_behavior for streamlined flow.
        """
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_automation_behavior()

        cover_types = [
            {"label": "Shades/Roller Blinds (Open/Close)", "value": COVER_TYPE_SHADE},
            {"label": "Venetian Blinds (Tilt)", "value": COVER_TYPE_TILT},
        ]

        # v3.6.39: New 5-mode cover open system
        cover_open_modes = [
            {"label": "None (Manual Only)", "value": COVER_OPEN_NONE},
            {"label": "On Entry (Any Time)", "value": COVER_OPEN_ON_ENTRY},
            {"label": "At Time (Scheduled)", "value": COVER_OPEN_AT_TIME},
            {"label": "On Entry After Time", "value": COVER_OPEN_ON_ENTRY_AFTER_TIME},
            {"label": "At Time or On Entry", "value": COVER_OPEN_AT_TIME_OR_ON_ENTRY},
        ]

        open_time_sources = [
            {"label": "Sunrise", "value": TIME_SOURCE_SUNRISE},
            {"label": "Specific Hour", "value": TIME_SOURCE_SPECIFIC_HOUR},
        ]

        cover_exit_actions = [
            {"label": "None (Leave As-Is)", "value": COVER_ACTION_NONE},
            {"label": "Always", "value": COVER_ACTION_ALWAYS},
            {"label": "After Sunset Only", "value": COVER_ACTION_AFTER_SUNSET},
        ]

        close_time_sources = [
            {"label": "Sunset", "value": TIME_SOURCE_SUNSET},
            {"label": "Specific Hour", "value": TIME_SOURCE_SPECIFIC_HOUR},
        ]

        data_schema = vol.Schema({
            vol.Optional(CONF_COVER_TYPE, default=COVER_TYPE_SHADE): selector.SelectSelector(
                selector.SelectSelectorConfig(options=cover_types, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            # --- Open ---
            vol.Optional(CONF_COVER_OPEN_MODE, default=COVER_OPEN_NONE): selector.SelectSelector(
                selector.SelectSelectorConfig(options=cover_open_modes, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(CONF_COVER_OPEN_TIME_SOURCE, default=TIME_SOURCE_SUNRISE): selector.SelectSelector(
                selector.SelectSelectorConfig(options=open_time_sources, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(CONF_COVER_OPEN_HOUR, default=DEFAULT_COVER_OPEN_HOUR): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=23, mode=selector.NumberSelectorMode.SLIDER)
            ),
            vol.Optional(CONF_SUNRISE_OFFSET, default=DEFAULT_SUNRISE_OFFSET): selector.NumberSelector(
                selector.NumberSelectorConfig(min=-60, max=120, step=15, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX)
            ),
            # --- Close ---
            vol.Optional(CONF_EXIT_COVER_ACTION, default=COVER_ACTION_NONE): selector.SelectSelector(
                selector.SelectSelectorConfig(options=cover_exit_actions, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(CONF_TIMED_CLOSE_ENABLED, default=False): selector.BooleanSelector(),
            vol.Optional(CONF_COVER_CLOSE_TIME_SOURCE, default=TIME_SOURCE_SUNSET): selector.SelectSelector(
                selector.SelectSelectorConfig(options=close_time_sources, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(CONF_COVER_CLOSE_HOUR, default=DEFAULT_COVER_CLOSE_HOUR): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=23, mode=selector.NumberSelectorMode.SLIDER)
            ),
            vol.Optional(CONF_SUNSET_OFFSET, default=DEFAULT_SUNSET_OFFSET): selector.NumberSelector(
                selector.NumberSelectorConfig(min=-60, max=120, step=15, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX)
            ),
            # v4.5.9: HVAC solar-gain cover management opt-out (default ON)
            vol.Optional(CONF_COVER_HVAC_MANAGED, default=True): selector.BooleanSelector(),
        })

        return self.async_show_form(
            step_id="cover_behavior",
            data_schema=data_schema,
            description_placeholders={"name": "Configure cover automation behavior"},
        )

    async def async_step_automation_behavior(self, user_input=None):
        """Handle automation behavior configuration.

        v3.6.24: Cover fields moved to cover_behavior sub-step.
        This step now only contains lighting automation fields.
        AI-ROOM-RULES-TRUST-REPAIR-1 D8: routes straight to climate (rules
        are added from the room's options, not during creation).
        """
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_climate()

        light_entry_actions = [
            {"label": "Never (I switch them)", "value": LIGHT_ACTION_NONE},
            {"label": "Always", "value": LIGHT_ACTION_TURN_ON},
            {"label": "Only when dark", "value": LIGHT_ACTION_TURN_ON_IF_DARK},
        ]

        light_exit_actions = [
            {"label": "Turn Off", "value": LIGHT_ACTION_TURN_OFF},
            {"label": "Leave On", "value": LIGHT_ACTION_LEAVE_ON},
        ]

        data_schema = vol.Schema({
            vol.Optional(CONF_ENTRY_LIGHT_ACTION, default=LIGHT_ACTION_NONE): selector.SelectSelector(
                selector.SelectSelectorConfig(options=light_entry_actions, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(CONF_EXIT_LIGHT_ACTION, default=LIGHT_ACTION_TURN_OFF): selector.SelectSelector(
                selector.SelectSelectorConfig(options=light_exit_actions, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(CONF_ILLUMINANCE_THRESHOLD, default=DEFAULT_DARK_THRESHOLD): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=100, unit_of_measurement="lx", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(CONF_LIGHT_BRIGHTNESS_PCT, default=DEFAULT_LIGHT_BRIGHTNESS): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=100, unit_of_measurement="%", mode=selector.NumberSelectorMode.SLIDER)
            ),
            vol.Optional(CONF_LIGHT_TRANSITION_ON, default=DEFAULT_LIGHT_TRANSITION_ON): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=10, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(CONF_LIGHT_TRANSITION_OFF, default=DEFAULT_LIGHT_TRANSITION_OFF): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=10, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
        })

        return self.async_show_form(
            step_id="automation_behavior",
            data_schema=data_schema,
            description_placeholders={"name": "Configure lighting automation behavior"},
        )

    # AI-ROOM-RULES-TRUST-REPAIR-1 D8: rule authoring left the room-creation
    # flow (it wrote rules into entry.data). Rules are added from the room's
    # options ("Room rules").

    async def async_step_climate(self, user_input=None):
        """Handle "Climate & Fans" configuration (D7 rename).

        Fans-first information hierarchy (D5/D7/D8):
          1. Toggle #1 (HVAC-managed) / #2 (comfort) / #3 (humidity) + wet_room
          2. Humidity-fan controls (threshold, timeout, max-runtime)
          3. Presence-runtime triplet
          4. Collapsed advanced spike-baseline section
          5. Comfort-range pair + climate-entity fallback (DEMOTED to bottom)
        """
        section = _ha_section
        errors: dict[str, str] = {}
        if user_input is not None:
            # Flatten the collapsed advanced section back into top-level keys
            # so consumers read the same shape they always did.
            advanced = user_input.pop("humidity_fan_advanced", None)
            if isinstance(advanced, dict):
                user_input.update(advanced)
            climate_group = user_input.pop("climate_backstop", None)
            if isinstance(climate_group, dict):
                user_input.update(climate_group)
            # D5/D8 cross-field validation
            err = _validate_climate_fans_form(user_input)
            if err:
                errors["base"] = err
            else:
                # ONBOARDING-SIMPLIFY-1 (D2): the prior bathroom -> wet_room
                # cascade that lived here has been DELETED and subsumed into
                # const.ROOM_TYPE_FEATURE_DEFAULTS (single producer for
                # CONF_WET_ROOM). Seeding now happens at room-create time in
                # async_step_notifications so it also covers create paths that
                # skip this step. See PLANNING_onboarding_simplify.md §D2/§D9.
                self._data.update(user_input)
                # HVAC Batch D: the speed thresholds are used only by the
                # room tier ("Room temperature" Fan Mode).
                if user_input.get(CONF_ROOM_FAN_MODE) == FAN_MODE_ROOM_TEMPERATURE:
                    return await self.async_step_fan_speeds()
                return await self.async_step_sleep_protection()

        area_id = self._data.get(CONF_AREA_ID)
        area_climate = self._get_area_entities(area_id, "climate") if area_id else []
        room_type = self._data.get(CONF_ROOM_TYPE)
        wet_default = (room_type == ROOM_TYPE_BATHROOM)
        # ble-bleed-extend-corroboration: room-type-aware schema default
        # so existing rooms activate immediately (bathroom / closet
        # cap-ON, bedrooms cap-OFF) with no migration. Do NOT add an
        # `if CONF_BLE_HOLD_CAP_ENABLED not in user_input` block —
        # voluptuous fills the Optional default first.
        ble_cap_default = ROOM_TYPE_BLE_HOLD_CAP_DEFAULT.get(room_type, False)

        # HVAC Batch D: "Follow thermostat" only when the chosen zone has one.
        _in_zone = _zone_name_has_thermostat(self.hass, self._data.get(CONF_ZONE))
        data_schema = vol.Schema({
            # --- Fans first ---
            # HVAC Batch D (v5.103.24): ONE "Fan mode" choice replaces
            # "Enable HVAC-Managed Fans" + "Enable Comfort Fan Control".
            vol.Optional(
                CONF_ROOM_FAN_MODE, default=FAN_MODE_OFF,
            ): _fan_mode_selector(_in_zone),
            # Comfort-fan house-AWAY veto (mmwave-corroboration Tier-3 D3).
            # Default ON — suppresses comfort-fan turn_on when house is
            # AWAY/VACATION and the room lacks trusted presence
            # (mmwave excluded). See const.py CONF_COMFORT_FAN_AWAY_VETO_ENABLED.
            vol.Optional(
                CONF_COMFORT_FAN_AWAY_VETO_ENABLED,
                default=DEFAULT_COMFORT_FAN_AWAY_VETO_ENABLED,
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_HUMIDITY_FAN_CONTROL_ENABLED,
                default=DEFAULT_HUMIDITY_FAN_CONTROL_ENABLED,
            ): selector.BooleanSelector(),
            vol.Optional(CONF_WET_ROOM, default=wet_default): selector.BooleanSelector(),
            vol.Optional(
                CONF_BLE_HOLD_CAP_ENABLED, default=ble_cap_default,
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_HUMIDITY_FAN_SPIKE_ENABLED, default=wet_default,
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_ENABLED, default=wet_default,
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_ENABLED, default=wet_default,
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_S,
                default=DEFAULT_HUMIDITY_FAN_OCCUPANCY_DWELL_S,
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=20, max=300, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
                default=DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=600, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S,
                default=DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S,
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=300, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S,
                default=DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S,
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=60, max=3600, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(CONF_FAN_TEMP_THRESHOLD, default=DEFAULT_FAN_TEMP_THRESHOLD): selector.NumberSelector(
                selector.NumberSelectorConfig(min=60, max=100, unit_of_measurement="°F", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(CONF_HUMIDITY_FAN_THRESHOLD, default=DEFAULT_HUMIDITY_THRESHOLD): selector.NumberSelector(
                selector.NumberSelectorConfig(min=30, max=80, unit_of_measurement="%", mode=selector.NumberSelectorMode.SLIDER)
            ),
            vol.Optional(CONF_HUMIDITY_FAN_TIMEOUT, default=DEFAULT_HUMIDITY_FAN_TIMEOUT): selector.NumberSelector(
                selector.NumberSelectorConfig(min=60, max=3600, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(CONF_HUMIDITY_FAN_MAX_RUNTIME, default=DEFAULT_HUMIDITY_FAN_MAX_RUNTIME): selector.NumberSelector(
                selector.NumberSelectorConfig(min=600, max=14400, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional("humidity_fan_advanced"): section(
                vol.Schema({
                    vol.Optional(
                        CONF_HUMIDITY_FAN_SPIKE_DELTA_PCT,
                        default=DEFAULT_HUMIDITY_FAN_SPIKE_DELTA_PCT,
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(min=3, max=30, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX)
                    ),
                    vol.Optional(
                        CONF_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S,
                        default=DEFAULT_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S,
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(min=300, max=14400, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
                    ),
                    vol.Optional(
                        CONF_HUMIDITY_FAN_SPIKE_BASELINE_MODE,
                        default=DEFAULT_HUMIDITY_FAN_SPIKE_BASELINE_MODE,
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {"label": "EMA (adaptive average)", "value": HUMIDITY_FAN_SPIKE_MODE_EMA},
                                {"label": "Window minimum", "value": HUMIDITY_FAN_SPIKE_MODE_WINDOW_MIN},
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }),
                {"collapsed": True},
            ),
            # --- Climate backstop LAST (D8 demote) ---
            vol.Optional("climate_backstop"): section(
                vol.Schema({
                    vol.Optional(CONF_TARGET_TEMP_HEAT, default=DEFAULT_TARGET_TEMP_HEAT): selector.NumberSelector(
                        selector.NumberSelectorConfig(min=60, max=90, unit_of_measurement="°F", mode=selector.NumberSelectorMode.BOX)
                    ),
                    vol.Optional(CONF_TARGET_TEMP_COOL, default=DEFAULT_TARGET_TEMP_COOL): selector.NumberSelector(
                        selector.NumberSelectorConfig(min=60, max=90, unit_of_measurement="°F", mode=selector.NumberSelectorMode.BOX)
                    ),
                    vol.Optional(
                        CONF_CLIMATE_ENTITY,
                        default=area_climate[0] if area_climate else vol.UNDEFINED,
                    ): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="climate")
                    ),
                }),
                {"collapsed": False},
            ),
        })

        return self.async_show_form(
            step_id="climate",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={"name": "Configure fans, then climate backstop"},
        )

    async def async_step_fan_speeds(self, user_input=None):
        """Handle fan speed threshold configuration.

        v3.6.24: Conditional sub-step — only shown when fan control is enabled.
        """
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_sleep_protection()

        data_schema = vol.Schema({
            vol.Optional(CONF_FAN_SPEED_LOW_TEMP, default=DEFAULT_FAN_SPEED_LOW): selector.NumberSelector(
                selector.NumberSelectorConfig(min=60, max=100, unit_of_measurement="°F", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(CONF_FAN_SPEED_MED_TEMP, default=DEFAULT_FAN_SPEED_MED): selector.NumberSelector(
                selector.NumberSelectorConfig(min=60, max=100, unit_of_measurement="°F", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(CONF_FAN_SPEED_HIGH_TEMP, default=DEFAULT_FAN_SPEED_HIGH): selector.NumberSelector(
                selector.NumberSelectorConfig(min=60, max=100, unit_of_measurement="°F", mode=selector.NumberSelectorMode.BOX)
            ),
        })

        return self.async_show_form(
            step_id="fan_speeds",
            data_schema=data_schema,
            description_placeholders={"name": "Configure fan speed temperature thresholds"},
        )

    async def async_step_sleep_protection(self, user_input=None):
        """Handle sleep protection configuration."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_energy()

        data_schema = vol.Schema({
            vol.Optional(CONF_SLEEP_PROTECTION_ENABLED, default=False): selector.BooleanSelector(),
            vol.Optional(CONF_SLEEP_START_HOUR, default=DEFAULT_SLEEP_START): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=23, mode=selector.NumberSelectorMode.SLIDER)
            ),
            vol.Optional(CONF_SLEEP_END_HOUR, default=DEFAULT_SLEEP_END): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=23, mode=selector.NumberSelectorMode.SLIDER)
            ),
            vol.Optional(CONF_SLEEP_BYPASS_MOTION, default=DEFAULT_SLEEP_BYPASS_COUNT): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=10, mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(CONF_SLEEP_BLOCK_COVERS, default=True): selector.BooleanSelector(),
            vol.Optional(
                CONF_FAN_SLEEP_POLICY,
                default=DEFAULT_FAN_SLEEP_POLICY
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"label": "Turn off fans during sleep", "value": "off"},
                        {"label": "Reduce fan speed (low only)", "value": "reduce"},
                        {"label": "Normal fan operation", "value": "normal"},
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
        })

        return self.async_show_form(
            step_id="sleep_protection",
            data_schema=data_schema,
            description_placeholders={"name": "Configure sleep protection. Submit unchanged to use defaults."},
        )

    async def async_step_energy(self, user_input=None):
        """Handle energy monitoring configuration."""
        errors = {}
        
        if user_input is not None:
            try:
                _LOGGER.debug("Energy config input: %s", user_input)
                
                # Handle power sensors list - ensure it's actually a list
                if CONF_POWER_SENSORS in user_input:
                    power_sensors = user_input[CONF_POWER_SENSORS]
                    if power_sensors and not isinstance(power_sensors, list):
                        power_sensors = [power_sensors]
                    user_input[CONF_POWER_SENSORS] = power_sensors if power_sensors else []
                
                # Clean up None/empty values
                cleaned_input = {}
                for key, value in user_input.items():
                    if value is not None and value != "":
                        cleaned_input[key] = value
                
                _LOGGER.debug("Cleaned energy input: %s", cleaned_input)
                
                self._data.update(cleaned_input)
                return await self.async_step_notifications()
                
            except Exception as err:
                _LOGGER.error("Error in energy config: %s", err, exc_info=True)
                errors["base"] = "unknown"

        # v3.6.24: Area pre-population for power/energy sensors
        area_id = self._data.get(CONF_AREA_ID)
        area_power = self._get_area_entities(area_id, "sensor", "power") if area_id else []
        area_energy = self._get_area_entities(area_id, "sensor", "energy") if area_id else []

        data_schema = vol.Schema({
            vol.Optional(CONF_POWER_SENSORS, default=area_power or vol.UNDEFINED): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power", multiple=True)
            ),
            vol.Optional(CONF_ENERGY_SENSORS, default=area_energy or vol.UNDEFINED): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="energy", multiple=True)
            ),
            # ROOM-TYPE-TRIMMED-MENU-1 D2: no per-room electricity rate.
            vol.Optional(CONF_NOTIFY_DAILY_ENERGY, default=False): selector.BooleanSelector(),
        })

        return self.async_show_form(
            step_id="energy",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={"name": "Configure energy monitoring (optional). Submit unchanged to skip."},
        )

    async def async_step_notifications(self, user_input=None):
        """Handle notification configuration and create entries."""
        if user_input is not None:
            self._data.update(user_input)
            
            # If creating first room (integration_data exists), create integration entry first
            if self._integration_data is not None:
                # Create integration entry
                integration_result = await self.hass.config_entries.flow.async_init(
                    DOMAIN,
                    context={"source": "integration_create"},
                    data={
                        CONF_ENTRY_TYPE: ENTRY_TYPE_INTEGRATION,
                        **self._integration_data
                    }
                )
                # The integration entry gets created; we need to find its ID
                for entry in self.hass.config_entries.async_entries(DOMAIN):
                    if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_INTEGRATION:
                        self._integration_entry_id = entry.entry_id
                        break
            
            # T6 (Tier-3 fix-up): single-producer discipline — the
            # ROOM_TYPE_FEATURE_DEFAULTS seed lives in
            # `async_step_room_summary` (the reachable create-path finale).
            # This step is UNREACHED from the essentials chain (D3 collapse)
            # but its old integration-mint + seed loop were duplicated
            # here. Keeping ONE producer avoids drift.

            # ROOM-NAME-UNIQUE-1 fix-up: TOCTOU re-check (mirrors
            # async_step_room_summary at :1763). This step is marked
            # unreached from the essentials chain (see T6 comment above),
            # but guarding the create keeps the invariant local.
            _final_name = (self._data.get(CONF_ROOM_NAME) or "").strip()
            if _room_name_collides(self._get_all_room_entries(), _final_name):
                _LOGGER.info(
                    "Room create aborted (race): name=%r collided at "
                    "create time (notifications step)", _final_name,
                )
                return self.async_abort(reason="room_name_exists")

            # Create room entry linked to integration
            room_data = {
                CONF_ENTRY_TYPE: ENTRY_TYPE_ROOM,
                CONF_INTEGRATION_ENTRY_ID: self._integration_entry_id,
                **self._data
            }

            return self.async_create_entry(
                title=self._data[CONF_ROOM_NAME],
                data=room_data,
            )

        # Get available notify services
        notify_services = []
        if "notify" in self.hass.services.async_services():
            for service_name in self.hass.services.async_services()["notify"].keys():
                notify_services.append({
                    "label": f"notify.{service_name}",
                    "value": f"notify.{service_name}"
                })
        
        # If no services found, add helpful message
        if not notify_services:
            notify_services.append({
                "label": "No notify services configured",
                "value": ""
            })

        # Get mobile_app device targets from notify services
        notify_targets = [{"label": "None", "value": ""}]
        for service in notify_services:
            service_name = service["value"].replace("notify.", "")
            if service_name.startswith("mobile_app_"):
                device_name = service_name.replace("mobile_app_", "").replace("_", " ").title()
                notify_targets.append({
                    "label": device_name,
                    "value": service_name
                })
        # If no mobile_app services, at least show the service names
        if len(notify_targets) == 1:
            for service in notify_services:
                if service["value"]:
                    notify_targets.append({
                        "label": service["label"],
                        "value": service["value"].replace("notify.", "")
                    })

        notify_levels = [
            {"label": "Off", "value": NOTIFY_LEVEL_OFF},
            {"label": "Errors Only", "value": NOTIFY_LEVEL_ERRORS},
            {"label": "Important Events", "value": NOTIFY_LEVEL_IMPORTANT},
            {"label": "All Events", "value": NOTIFY_LEVEL_ALL},
        ]
        
        # v3.1.0: Alert light color presets
        alert_colors = [
            {"label": "Amber (Warning)", "value": ALERT_COLOR_AMBER},
            {"label": "Red (Critical)", "value": ALERT_COLOR_RED},
            {"label": "Blue (Info)", "value": ALERT_COLOR_BLUE},
            {"label": "Green (OK)", "value": ALERT_COLOR_GREEN},
            {"label": "White (Neutral)", "value": ALERT_COLOR_WHITE},
        ]

        data_schema = vol.Schema({
            vol.Optional(CONF_OVERRIDE_NOTIFICATIONS, default=False): selector.BooleanSelector(),
            vol.Optional(CONF_NOTIFY_SERVICE): selector.SelectSelector(
                selector.SelectSelectorConfig(options=notify_services, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(CONF_NOTIFY_TARGET): selector.SelectSelector(
                selector.SelectSelectorConfig(options=notify_targets, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(CONF_NOTIFY_LEVEL, default=NOTIFY_LEVEL_ERRORS): selector.SelectSelector(
                selector.SelectSelectorConfig(options=notify_levels, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            # v3.1.0: Alert lights
            vol.Optional(CONF_ALERT_LIGHTS, default=[]): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="light", multiple=True)
            ),
            vol.Optional(CONF_ALERT_LIGHT_COLOR, default=ALERT_COLOR_AMBER): selector.SelectSelector(
                selector.SelectSelectorConfig(options=alert_colors, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
        })

        return self.async_show_form(
            step_id="notifications",
            data_schema=data_schema,
            description_placeholders={
                "name": "Configure notifications. Submit unchanged to use integration defaults."
            },
        )

    async def async_step_integration_create(self, user_input=None):
        """Handle internal integration entry creation.

        P8 (Tier-3 fix-up): title restored to the pre-cycle "🏠 Home" label
        that the first-run user actually sees in Settings > Integrations.
        """
        if user_input is not None:
            return self.async_create_entry(
                title="🏠 Home",
                data=user_input,
            )
        return self.async_abort(reason="not_supported")

    async def async_step_migration(self, user_input=None):
        """Handle migration-triggered integration entry creation."""
        if user_input is not None:
            return self.async_create_entry(
                title="Universal Room Automation",
                data=user_input,
            )
        return self.async_abort(reason="migration_failed")

    async def async_step_zone_migration(self, user_input=None):
        """Handle zone migration - auto-create zone entries from zone names (v3.3.5.3)."""
        if user_input is not None:
            zone_name = user_input.get(CONF_ZONE_NAME, "Unknown Zone")
            return self.async_create_entry(
                title=f"📍 {zone_name}",
                data=user_input,
            )
        return self.async_abort(reason="migration_failed")

    async def async_step_zone_manager_migration(self, user_input=None):
        """Handle Zone Manager entry creation during migration (v3.6.0)."""
        if user_input is not None:
            return self.async_create_entry(
                title="URA: Zone Manager",
                data=user_input,
            )
        return self.async_abort(reason="migration_failed")

    async def async_step_coordinator_manager_migration(self, user_input=None):
        """Handle Coordinator Manager entry creation during migration (v3.6.0)."""
        if user_input is not None:
            # CM-COORDINATORS-ADD-ONE-BY-ONE-1 D2: a new CM entry starts with
            # only Presence added; the rest are added from the CM menu.
            from .coordinator_gate import new_install_cm_options
            return self.async_create_entry(
                title="URA: Coordinator Manager",
                data=user_input,
                options=new_install_cm_options(),
            )
        return self.async_abort(reason="migration_failed")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        return UniversalRoomAutomationOptionsFlow(config_entry)


# ---------------------------------------------------------------------------
# ROOM-TYPE-TRIMMED-MENU-1 D3: step ownership rules for the "in use" check.
# ---------------------------------------------------------------------------
# Keys rendered by more than one step (or by none) get an explicit owner.
# None = owned by no step (Fan Mode is written by migration/Select, so a
# stored Fan Mode alone must not reveal Climate — operator ruling).
_KEY_OWNER_OVERRIDES: dict = {
    CONF_ROOM_FAN_MODE: None,
    CONF_ROOM_TYPE: "basic_setup",
    CONF_ZONE: "basic_setup",
    CONF_COVERS: "devices",
    CONF_COVER_TYPE: "options_covers",
    CONF_WET_ROOM: "climate",
}
# Owned keys that are not rendered as top-level fields: menu-only steps
# (no form) and the legacy singular energy key folded into energy_sensors.
_STEP_EXTRA_OWNED_KEYS: dict = {
    # AI-ROOM-RULES-TRUST-REPAIR-1: one "Room rules" menu step owns both
    # stores (rules + legacy chains).
    "room_rules": (CONF_AI_RULES, CONF_AUTOMATION_CHAINS),
    "energy": (CONF_ENERGY_SENSOR,),
    # SENSOR-FORM-PLAIN-TEXT-1 (2026-10-11): the raw-JSON escape hatch
    # ``sensor_capabilities_json`` is a form-only field (saved as
    # ``sensor_capabilities``) in the sensors step's collapsed ``advanced``
    # section — list it here so the global reach-back check doesn't flag
    # it as missing.
    "sensors": ("sensor_capabilities_json",),
}
_MENU_ONLY_ROOM_STEPS: frozenset = frozenset({"room_rules"})


class _FactoryDefaultsEntry:
    """Stub config entry for the factory-default render (plan R1).

    Carries only entry type + room type, so every ``_get_current`` in a
    step handler returns its FALLBACK. Read-only by construction.
    """

    def __init__(self, entry_id, data):
        self.entry_id = entry_id
        self.data = dict(data)
        self.options: dict = {}
        self.title = ""


# Steps whose factory render failure was already logged at WARNING.
_RENDER_FAIL_WARNED: set = set()


def _collect_schema_defaults(schema) -> dict:
    """Walk a schema (descending into ``section()`` sub-schemas) and return
    ``{key: default}``; a key with no default maps to ``vol.UNDEFINED``."""
    out: dict = {}
    items = getattr(schema, "schema", schema)
    if not isinstance(items, dict):
        return out
    for marker, val in items.items():
        inner = getattr(val, "schema", None)
        # vol.All / vol.Any keep a back-reference to the PARENT schema in
        # ``.schema``; that is a leaf validator, not a section.
        if inner is not None and getattr(inner, "schema", None) is items:
            inner = None
        if isinstance(inner, vol.Schema) or isinstance(val, vol.Schema):
            out.update(_collect_schema_defaults(inner if inner is not None else val))
            continue
        key = getattr(marker, "schema", marker)
        if not isinstance(key, str):
            continue
        default = getattr(marker, "default", vol.UNDEFINED)
        if default is not vol.UNDEFINED and callable(default):
            try:
                default = default()
            except Exception:  # noqa: BLE001
                default = vol.UNDEFINED
        out[key] = default
    return out


@instrument_flow
class UniversalRoomAutomationOptionsFlow(config_entries.OptionsFlow):
    """Handle options flow for Universal Room Automation v3.3.3."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        """Initialize options flow."""
        self._config_entry = config_entry

    def __getattr__(self, name: str):
        """Dynamic dispatch for the one-tap zone-picker menu (MENU-ZONE-PICKER-1).

        HA routes a config-flow menu selection to ``async_step_<next_step_id>``.
        The zone list is DYNAMIC, so each zone's menu key carries
        ``_ZONE_PICK_PREFIX`` and is resolved here to the shared
        ``async_step_zone_config_menu`` target. Strict prefix match only —
        every other missing attribute raises AttributeError so normal
        attribute lookup / getattr-with-default / hasattr behavior (e.g.
        the lazily-set ``_selected_zone_name``) is preserved. __getattr__ is
        only invoked when normal lookup fails, so it never shadows real
        methods or attributes.
        """
        if name.startswith("async_step_" + _ZONE_PICK_PREFIX):
            key = name[len("async_step_"):]

            async def _zone_pick_handler(user_input=None, _key=key):
                zone_name = getattr(self, "_zone_menu_map", {}).get(_key)
                if not zone_name:
                    # Stale/unknown key (e.g. zones changed mid-flow) -> re-render.
                    return await self.async_step_manage_zones()
                self._selected_zone_name = zone_name
                return await self.async_step_zone_config_menu()

            return _zone_pick_handler
        # APPLIANCE-MGMT-REFINE-1 v1b — appliance-record picker menu dispatch.
        # Each menu key ``apick_<i>`` selects existing record index <i>; the
        # sentinel ``apick_new`` selects the "add a new record" branch. Both
        # route to the shared ``async_step_appliance_form``.
        if name.startswith("async_step_" + _APPLIANCE_PICK_PREFIX):
            key = name[len("async_step_"):]

            async def _appliance_pick_handler(user_input=None, _key=key):
                if _key == _APPLIANCE_ADD_KEY:
                    self._appliance_edit_id = None
                else:
                    # Fix-up (Tier-2 A-HIGH-1/2 + B-LOW-1/2): the picker
                    # menu is keyed by stable record `id`, not list index,
                    # via ``_appliance_menu_map``. A stale menu (record
                    # removed / reordered by another tab) resolves to
                    # None -> re-render, never wrong-record edit.
                    rec_id = getattr(self, "_appliance_menu_map", {}).get(_key)
                    if not rec_id:
                        return await self.async_step_coordinator_appliance()
                    self._appliance_edit_id = rec_id
                return await self.async_step_appliance_form()

            return _appliance_pick_handler
        # CM-COORDINATORS-ADD-ONE-BY-ONE-1 — add / remove coordinator pickers.
        if name.startswith("async_step_" + _COORD_ADD_PREFIX):
            cid = name[len("async_step_" + _COORD_ADD_PREFIX):]

            async def _coord_add_handler(user_input=None, _cid=cid):
                return await self._async_start_add_coordinator(_cid)

            return _coord_add_handler
        if name.startswith("async_step_" + _COORD_REMOVE_PREFIX):
            cid = name[len("async_step_" + _COORD_REMOVE_PREFIX):]

            async def _coord_remove_handler(user_input=None, _cid=cid):
                self._pending_remove_coordinator = _cid
                return await self.async_step_remove_coordinator_confirm()

            return _coord_remove_handler
        raise AttributeError(name)
        self._selected_zone_entry_id = None  # v3.3.3: Track zone selected from integration menu
        self._pending_delete_rule_id = None  # v3.12.0 M3: AI rule deletion tracking

    def _energy_export_advanced_fields(self) -> dict:
        """EC build 2 REV 4 B: the two R3b peak-export options."""
        from .domain_coordinators.energy_const import (
            CONF_ENERGY_EXPORT_NEED_MARGIN, CONF_ENERGY_PEAK_EXPORT_FLOOR,
            MAX_ENERGY_EXPORT_NEED_MARGIN, MAX_ENERGY_PEAK_EXPORT_FLOOR,
            MIN_ENERGY_EXPORT_NEED_MARGIN, MIN_ENERGY_PEAK_EXPORT_FLOOR,
            PEAK_EXPORT_FLOOR_PCT, PEAK_EXPORT_NEED_MARGIN,
        )
        return {
            vol.Optional(
                CONF_ENERGY_PEAK_EXPORT_FLOOR,
                default=self._get_current(
                    CONF_ENERGY_PEAK_EXPORT_FLOOR, PEAK_EXPORT_FLOOR_PCT),
            ): selector.NumberSelector(selector.NumberSelectorConfig(
                min=MIN_ENERGY_PEAK_EXPORT_FLOOR, max=MAX_ENERGY_PEAK_EXPORT_FLOOR,
                step=5, unit_of_measurement="%",
                mode=selector.NumberSelectorMode.SLIDER,
            )),
            vol.Optional(
                CONF_ENERGY_EXPORT_NEED_MARGIN,
                default=self._get_current(
                    CONF_ENERGY_EXPORT_NEED_MARGIN, PEAK_EXPORT_NEED_MARGIN),
            ): selector.NumberSelector(selector.NumberSelectorConfig(
                min=MIN_ENERGY_EXPORT_NEED_MARGIN, max=MAX_ENERGY_EXPORT_NEED_MARGIN,
                step=0.05, mode=selector.NumberSelectorMode.BOX,
            )),
        }

    def _dtg_entity_schema_fields(self) -> dict:
        """EC build 2 (R3b): optional entity pickers for the Enphase cloud
        Discharge-To-Grid schedule (switch, limit, schedule type, save and
        the seven weekday switches)."""
        from .domain_coordinators.energy_const import (
            CONF_ENERGY_DTG_DAY_SWITCH_ENTITIES,
            CONF_ENERGY_DTG_LIMIT_ENTITY,
            CONF_ENERGY_DTG_SAVE_ENTITY,
            CONF_ENERGY_DTG_SCHEDULE_TYPE_ENTITY,
            CONF_ENERGY_DTG_SWITCH_ENTITY,
        )
        domains = [
            (CONF_ENERGY_DTG_SWITCH_ENTITY, "switch"),
            (CONF_ENERGY_DTG_LIMIT_ENTITY, "number"),
            (CONF_ENERGY_DTG_SCHEDULE_TYPE_ENTITY, "select"),
            (CONF_ENERGY_DTG_SAVE_ENTITY, "button"),
        ] + [(k, "switch") for k in CONF_ENERGY_DTG_DAY_SWITCH_ENTITIES]
        out = {}
        for key, dom in domains:
            out[vol.Optional(
                key,
                description={"suggested_value": self._get_current(key, None)},
            )] = selector.EntitySelector(selector.EntitySelectorConfig(domain=dom))
        return out

    async def _async_rate_plan_form_default(self) -> str:
        """WIGTON-EVSE-EVIQO-1 D2 — the Energy form default for the
        rate-plan source: the value the runtime resolves for this config
        (one shared rule, `energy_const.rate_plan_source_for_absent_key`)."""
        from .domain_coordinators.energy_const import rate_plan_form_default
        return rate_plan_form_default(
            {**self._config_entry.data, **self._config_entry.options},
        )

    def _get_current(self, key, default=None):
        """Get current value from options with data fallback."""
        return self._config_entry.options.get(
            key, self._config_entry.data.get(key, default)
        )

    def _get_energy_sensors_default(self):
        """Get energy sensors default, migrating from singular to plural.

        v4.1.0: CONF_ENERGY_SENSORS (plural) replaces CONF_ENERGY_SENSOR.
        If only the old singular key exists, wrap its value in a list.
        """
        return self._get_multi_sensor_default(CONF_ENERGY_SENSORS, CONF_ENERGY_SENSOR)

    def _get_multi_sensor_default(self, plural_key, singular_key):
        """Get sensor list default, migrating singular → plural if needed.

        v4.1.0: Generic helper for upgrading single-sensor config keys
        to multi-sensor. Used for energy sensors and whole-house sensors.
        """
        # Try new plural key first
        plural = self._get_current(plural_key)
        if plural is not None:
            return plural if plural else vol.UNDEFINED

        # Fall back to old singular key and wrap in list
        singular = self._get_current(singular_key)
        if singular:
            return [singular]

        return vol.UNDEFINED
    
    def _get_zone_entry(self):
        """Get the zone entry being configured (v3.3.3).

        Returns the selected zone entry if called from integration menu,
        or the current config entry if it's a zone entry itself.
        """
        if self._selected_zone_entry_id:
            return self.hass.config_entries.async_get_entry(self._selected_zone_entry_id)
        if self._config_entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE:
            return self._config_entry
        return None

    def _find_zone_manager_entry(self):
        """Find the Zone Manager entry if one exists.

        v3.18.2: Added to OptionsFlow (was only on ConfigFlow).
        Needed by async_step_climate for zone thermostat auto-populate.
        """
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE_MANAGER:
                return entry
        return None

    # =====================================================================
    # v4.7.5 — Option C auto-mirror helpers (see PLANNING_v4.7.5 §D4)
    # =====================================================================

    def _get_shared_thermostat_siblings(
        self,
        zm_entry,
        zone_name: str,
    ) -> list[str]:
        """Return list of OTHER house-zone names that share zone_name's thermostat.

        v4.7.5 D4: Empty list when zone_name has no thermostat OR no siblings
        share it. Used by every zone editor to drive Option C auto-mirror, and
        by `async_step_zone_config_menu` to render the shared-thermostat banner.

        Reads RAW zones from `entry.options["zones"]` — never calls
        `iter_canonical_hvac_zones`. Per Lazy Canonical Resolution (Bug Class
        #46 mirror): UI surfaces compute sibling sets locally; the HVAC
        coordinator's thermostat-keyed merge stays runtime-only.
        """
        try:
            merged = {**zm_entry.data, **zm_entry.options}
            zones = merged.get("zones", {}) or {}
            target_thermostat = zones.get(zone_name, {}).get(
                CONF_ZONE_THERMOSTAT
            )
            if not target_thermostat:
                return []
            return [
                name
                for name, cfg in zones.items()
                if name != zone_name
                and cfg.get(CONF_ZONE_THERMOSTAT) == target_thermostat
            ]
        except Exception:  # noqa: BLE001 — siblings discovery is best-effort
            _LOGGER.debug(
                "v4.7.5 sibling lookup failed for zone=%s",
                zone_name, exc_info=True,
            )
            return []

    def _auto_mirror_to_siblings(
        self,
        zm_entry,
        saved_zone_name: str,
        saved_zone_data: dict,
        mirror_keys,
        *,
        old_thermostat: str | None = None,
        rename_from: str | None = None,
        clear_keys: frozenset = frozenset(),
    ) -> list[str]:
        """v4.7.5 D4 Option C: mirror mirror_keys into shared-thermostat siblings.

        ``clear_keys`` (DPM-PER-ZONE-HEAT-1 §3.4): keys DELETED from the
        saved zone and from every new-thermostat sibling in the same
        ``async_update_entry`` (a cleared per-zone comfort field). Only keys
        in ``mirror_keys`` are cleared on siblings.

        v4.7.5 post-review note (sync vs async): This helper is synchronous
        (`def`, not `async def`) because `async_update_entry` is itself sync
        despite the `async_` prefix. Callers MUST NOT prefix the invocation
        with `await` — doing so raises TypeError on a bool. See Reviewer B M1.

        Caller has constructed `saved_zone_data` for `saved_zone_name` and the
        helper folds the save + the sibling mirrors into a SINGLE
        `async_update_entry` call so the update_listener fires exactly once
        per user save. **The helper itself calls `async_update_entry`** — the
        caller MUST NOT call it separately before invoking the helper.

        Returns the list of sibling zone names that were mirrored to (for
        log + description_placeholder cue on the next render). Returns an empty
        list when mirror_keys is empty (per-house-zone fields like rooms or
        media) OR when zone has no thermostat OR has no siblings.

        `rename_from` (v4.7.5 post-review H1 fix): for `async_step_zone_rooms`
        (which renames the zone key), pass the OLD zone name. The helper pops
        the old key before writing the new one — keeping the rename atomic
        with the save in a single `async_update_entry` call.

        Unlink path (PLANNING_v4.7.5 §D4 "unlink" edge case):
            If `old_thermostat` differs from the new thermostat in
            `saved_zone_data`, the OLD sibling group is also mirrored to once
            (so they get the final pre-unlink state); the NEW sibling group is
            mirrored to going forward. Both groups are written within the SAME
            async_update_entry call (atomic — no double update_listener fire).

            **Reviewer B post-review safety check (M3):** Callers MUST NOT
            `await` any unrelated work between this call and returning a
            menu/form render — the scheduled reload task may begin at the next
            event-loop iteration and the rendered state should reflect the
            user's save.

        Bug Class #46 safety: this helper runs from options-flow handlers,
        AFTER bootstrap-2 has closed. Per QUALITY_CONTEXT.md Bug Class #46
        §"When async_update_entry IS safe" condition 2, options-flow callers
        are explicitly safe.
        """
        # v4.7.5 post-review (Reviewer B H3 sub-issue): if a thermostat
        # reassignment is in flight but the mirror_keys set doesn't carry
        # CONF_ZONE_THERMOSTAT, the unlink mirror won't be persisted to old
        # siblings via the saved_zone_data payload — warn loudly so future
        # contributors notice.
        if (
            old_thermostat
            and mirror_keys
            and CONF_ZONE_THERMOSTAT not in mirror_keys
            and saved_zone_data.get(CONF_ZONE_THERMOSTAT) != old_thermostat
        ):
            _LOGGER.warning(
                "v4.7.5: thermostat reassignment without CONF_ZONE_THERMOSTAT "
                "in mirror_keys — unlink semantics may be incomplete. "
                "saved_zone=%s mirror_keys=%s",
                saved_zone_name, sorted(mirror_keys),
            )

        merged = {**zm_entry.data, **zm_entry.options}
        # Deep copy zone dicts so we never mutate entry.options/data in place
        # (Bug Class #7 stale data source + async_update_entry no-op skip).
        zones = {k: dict(v) for k, v in merged.get("zones", {}).items()}

        # Rename support (H1 fix): pop old key BEFORE writing new key so the
        # saved zone lands at its renamed location.
        if rename_from and rename_from != saved_zone_name and rename_from in zones:
            zones[saved_zone_name] = zones.pop(rename_from)

        # 1. Persist the saved zone's own data (mirrors the per-step pattern
        # the editor steps already use; this helper centralises the write).
        zones.setdefault(saved_zone_name, {})
        zones[saved_zone_name].update(saved_zone_data)

        # 2. Compute new-thermostat sibling set from the saved zone's NEW
        # thermostat value (post-update). Use the freshly-written zones dict.
        new_thermostat = zones[saved_zone_name].get(CONF_ZONE_THERMOSTAT)

        def _siblings_for(t: str | None) -> list[str]:
            if not t:
                return []
            return [
                name
                for name, cfg in zones.items()
                if name != saved_zone_name and cfg.get(CONF_ZONE_THERMOSTAT) == t
            ]

        new_siblings = _siblings_for(new_thermostat) if mirror_keys else []

        # 3. Unlink: if old_thermostat differs, mirror to OLD siblings too
        # (one final write so old siblings reflect any intermediate-edit state
        # before the relationship breaks).
        old_siblings: list[str] = []
        if (
            mirror_keys
            and old_thermostat
            and old_thermostat != new_thermostat
        ):
            old_siblings = _siblings_for(old_thermostat)

        # 4. Build mirror payload: only the keys present in BOTH saved_zone_data
        # AND mirror_keys. Missing keys are tolerated (e.g., user didn't change
        # the bucket cells but did change the master toggle).
        mirror_payload = {
            k: saved_zone_data[k]
            for k in mirror_keys
            if k in saved_zone_data
        }

        # DPM-PER-ZONE-HEAT-1 fix-up A-H1: per-zone comfort values belong to
        # the thermostat — never carried to the OLD thermostat's zones.
        from .domain_coordinators.hvac_const import (  # noqa: PLC0415
            HVAC_ZONE_RANGE_ALL_KEYS as _RANGE_KEYS,
        )
        old_payload = {
            k: v for k, v in mirror_payload.items() if k not in _RANGE_KEYS
        }

        all_mirrored: list[str] = []
        # DPM-PER-ZONE-HEAT-1 §3.4: clearing a mirrored field deletes it on
        # the saved zone AND its new-thermostat siblings (same write).
        _clear = frozenset(clear_keys or ())
        if _clear:
            for k in _clear:
                zones[saved_zone_name].pop(k, None)
            _sib_clear = _clear & frozenset(mirror_keys or ())
            if _sib_clear:
                for sib in new_siblings:
                    for k in _sib_clear:
                        zones.setdefault(sib, {}).pop(k, None)
                    if not mirror_payload and sib not in all_mirrored:
                        all_mirrored.append(sib)
        if mirror_payload:
            for sib in new_siblings:
                zones.setdefault(sib, {}).update(mirror_payload)
                if sib not in all_mirrored:
                    all_mirrored.append(sib)
            for sib in old_siblings:
                # Old siblings that are NOT also in new_siblings (the unlink
                # case proper). If a zone is in both lists — e.g., thermostat
                # didn't actually move — we already wrote it above.
                if sib in new_siblings:
                    continue
                zones.setdefault(sib, {}).update(old_payload)
                all_mirrored.append(sib)

        # 5. ONE atomic async_update_entry: save + mirror in a single write.
        # update_listener fires exactly once (Reviewer B assertion).
        self.hass.config_entries.async_update_entry(
            zm_entry,
            options={**zm_entry.options, "zones": zones},
        )

        if all_mirrored:
            if old_siblings:
                _LOGGER.info(
                    "v4.7.5 unlink: zone=%s old_thermostat=%s new_thermostat=%s "
                    "mirrored_to_old=%s mirrored_to_new=%s mirror_keys=%s",
                    saved_zone_name, old_thermostat, new_thermostat,
                    old_siblings, new_siblings, sorted(mirror_payload.keys()),
                )
            else:
                _LOGGER.info(
                    "v4.7.5 auto-mirror: saved zone=%s thermostat=%s "
                    "mirror_keys=%s siblings=%s",
                    saved_zone_name, new_thermostat,
                    sorted(mirror_payload.keys()), new_siblings,
                )
        return all_mirrored

    def _get_zm_zone_data(self) -> tuple | None:
        """Get zone data from Zone Manager entry by _selected_zone_name.

        v3.6.0-c2.3: Zones migrated from separate entries to ZM entry's zones dict.
        Returns (zm_entry, zone_name, zone_data) or None.

        v4.7.5 D4 note: every editor step that calls this helper and writes
        shared-thermostat-tied fields MUST call _auto_mirror_to_siblings with
        the appropriate MIRROR_KEYS_* set. See PLANNING_v4.7.5 §D4 table.
        Per-house-zone fields (rooms, media, persons, cameras) MUST use the
        empty MIRROR_KEYS_* set so they DON'T mirror.
        """
        zone_name = getattr(self, "_selected_zone_name", None)
        if not zone_name:
            return None

        # Find ZM entry
        zm_entry = None
        if self._config_entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE_MANAGER:
            zm_entry = self._config_entry
        else:
            for ce in self.hass.config_entries.async_entries(DOMAIN):
                if ce.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE_MANAGER:
                    zm_entry = ce
                    break
        if not zm_entry:
            return None

        merged = {**zm_entry.data, **zm_entry.options}
        zones = merged.get("zones", {})
        zone_data = zones.get(zone_name, {})
        return (zm_entry, zone_name, zone_data)

    async def async_step_init(self, user_input=None):
        """Show appropriate menu based on entry type."""
        entry_type = self._config_entry.data.get(CONF_ENTRY_TYPE, ENTRY_TYPE_ROOM)

        if entry_type == ENTRY_TYPE_INTEGRATION:
            # Integration options menu
            return self.async_show_menu(
                step_id="init",
                menu_options=[
                    "global_sensors",
                    "energy_sensors",
                    "person_tracking",  # v3.2.0
                    "default_notifications",
                    "camera_census",  # v3.5.0
                    "perimeter_alerting",  # v3.5.1
                    "perimeter_alert_filters",  # PERIMETER-SWITCH-LABELS-AND-FLOW-PARITY-1
                    # v3.6.0-c2.4: domain_coordinators toggle moved to switch entity
                ],
                description_placeholders={"menu_hint": ""},
            )
        elif entry_type == ENTRY_TYPE_ZONE_MANAGER:
            # v3.6.0: Zone Manager options.
            # UX polish (CM-ZONE-MENU-POLISH-1): the ZM options entry had a
            # one-item init menu ("Manage Zones") that felt non-standard
            # compared to House / CM / Room which show a categorized menu
            # directly. Skip the trivial single-option wrapper and go
            # straight into the zone picker. The two-step select-a-zone →
            # per-zone submenu shape remains because a ZM entry manages N
            # zones — no single flat menu can represent N zones without
            # duplication. Per-zone submenu is `zone_config_menu`.
            return await self.async_step_manage_zones()
        elif entry_type == ENTRY_TYPE_COORDINATOR_MANAGER:
            # v3.6.0-c2.1: Coordinator Manager options menu
            # CM-COORDINATORS-ADD-ONE-BY-ONE-1 D3: dynamic — Add a
            # coordinator, settings for ADDED coordinators only, Remove a
            # coordinator, then shared steps. (BAEC lives inside
            # coordinator_energy since v5.21.0.)
            return self.async_show_menu(
                step_id="init",
                menu_options=self._cm_menu_options(),
                description_placeholders={"menu_hint": ""},
            )
        elif entry_type == ENTRY_TYPE_ZONE:
            # Legacy zone options menu (should be migrated)
            return self.async_show_menu(
                step_id="init",
                menu_options=[
                    "zone_rooms",
                    "zone_media",  # v3.3.1
                ],
                description_placeholders={"menu_hint": ""},
            )
        else:
            # Room options menu. ROOM-TYPE-TRIMMED-MENU-1: ROOM_MENU_STEPS_ALL
            # keeps the historical order (basic_setup, sensors, devices,
            # options_lighting_behaviour, options_covers, automation_chaining,
            # ai_rules, climate, sleep_protection, music_following, energy,
            # notifications). The menu shows the room type's steps, plus any
            # hidden step holding a non-default value (I1), plus "More
            # settings" when trimmed.
            merged = self._merged_entry_config()
            room_type = merged.get(CONF_ROOM_TYPE) or ROOM_TYPE_GENERIC
            visible = set(
                ROOM_MENU_STEPS_BY_TYPE.get(room_type, ROOM_MENU_STEPS_ALL)
            )
            for step in ROOM_MENU_STEPS_ALL:
                if step in visible:
                    continue
                if await self._step_has_non_default_values(step):
                    _LOGGER.debug(
                        "room menu: entry_id=%s step %s revealed (holds a "
                        "non-default value)",
                        self._config_entry.entry_id, step,
                    )
                    visible.add(step)
            menu = [s for s in ROOM_MENU_STEPS_ALL if s in visible]
            trimmed = len(menu) != len(ROOM_MENU_STEPS_ALL)
            if trimmed:
                menu.append("show_all_settings")
            return self.async_show_menu(
                step_id="init",
                menu_options=menu,
                description_placeholders={
                    "menu_hint": room_menu_hint(
                        str(room_type).replace("_", " "), trimmed,
                    ),
                },
            )

    # ------------------------------------------------------------------
    # CM-COORDINATORS-ADD-ONE-BY-ONE-1 D3 — add / remove coordinators
    # ------------------------------------------------------------------

    def _cm_merged(self) -> dict:
        return {**self._config_entry.data, **self._config_entry.options}

    def _cm_added(self) -> list[str]:
        from .const import ADDABLE_COORDINATORS
        from .coordinator_gate import is_coordinator_added
        merged = self._cm_merged()
        return [c for c in ADDABLE_COORDINATORS if is_coordinator_added(merged, c)]

    def _cm_menu_options(self) -> list[str]:
        from .const import ADDABLE_COORDINATORS
        added = self._cm_added()
        menu: list[str] = []
        if len(added) < len(ADDABLE_COORDINATORS):
            menu.append("add_coordinator")
        for cid in added:
            menu.extend(_COORDINATOR_MENU_STEPS[cid])
        if added:
            menu.append("remove_coordinator")
        menu.extend([
            "people", "signal_responses", "coordinator_optimization",
            "room_rules_model",
        ])
        return menu

    async def async_step_add_coordinator(self, user_input=None):
        """Menu of coordinators not yet added."""
        from .const import ADDABLE_COORDINATORS
        added = set(self._cm_added())
        options = {
            f"{_COORD_ADD_PREFIX}{cid}": _COORDINATOR_LABELS[cid]
            for cid in ADDABLE_COORDINATORS if cid not in added
        }
        if not options:
            return self.async_abort(reason="nothing_to_add")
        return self.async_show_menu(step_id="add_coordinator", menu_options=options)

    async def _async_start_add_coordinator(self, cid: str):
        """Entitlement check, then route into the coordinator's settings."""
        from .const import ADDABLE_COORDINATORS
        from . import entitlements
        if cid not in ADDABLE_COORDINATORS or cid in self._cm_added():
            return await self.async_step_add_coordinator()
        allowed, reason = entitlements.can_use_coordinator(cid)
        if not allowed:
            _LOGGER.info("Add %s refused by entitlement: %s", cid, reason)
            return self.async_abort(
                reason="coordinator_not_allowed",
                description_placeholders={"reason": reason or "Not available."},
            )
        # Written only when the settings step is saved (see
        # async_create_entry); closing the dialog writes nothing.
        self._pending_add_coordinator = cid
        step = _COORDINATOR_ADD_STEP[cid]
        if step is None:
            return await self.async_step_add_coordinator_confirm()
        return await getattr(self, f"async_step_{step}")()

    async def async_step_add_coordinator_confirm(self, user_input=None):
        """One-screen confirm for coordinators with no required settings."""
        cid = getattr(self, "_pending_add_coordinator", None)
        if cid is None:
            return await self.async_step_add_coordinator()
        if user_input is not None:
            return self.async_create_entry(
                title="", data=dict(self._config_entry.options),
            )
        return self.async_show_form(
            step_id="add_coordinator_confirm",
            data_schema=vol.Schema({}),
            description_placeholders={"name": _COORDINATOR_LABELS[cid]},
        )

    async def async_step_remove_coordinator(self, user_input=None):
        """Menu of added coordinators."""
        options = {
            f"{_COORD_REMOVE_PREFIX}{cid}": _COORDINATOR_LABELS[cid]
            for cid in self._cm_added()
        }
        if not options:
            return self.async_abort(reason="nothing_to_remove")
        return self.async_show_menu(step_id="remove_coordinator", menu_options=options)

    async def async_step_remove_coordinator_confirm(self, user_input=None):
        """Confirm removal. Settings are kept so re-adding restores them."""
        from .const import CONF_COORDINATORS_ADDED, COORDINATOR_ENABLED_KEYS
        cid = getattr(self, "_pending_remove_coordinator", None)
        if cid is None or cid not in self._cm_added():
            return await self.async_step_remove_coordinator()
        if user_input is not None:
            self._pending_remove_coordinator = None
            new = dict(self._config_entry.options)
            new[CONF_COORDINATORS_ADDED] = [c for c in self._cm_added() if c != cid]
            new[COORDINATOR_ENABLED_KEYS[cid]] = False
            _LOGGER.info("Coordinator Manager: removing %s (settings kept)", cid)
            return self._cm_save_and_reload(new, turn_master_on=False)
        return self.async_show_form(
            step_id="remove_coordinator_confirm",
            data_schema=vol.Schema({}),
            description_placeholders={"name": _COORDINATOR_LABELS[cid]},
        )

    def async_create_entry(self, *, title=None, data, **kwargs):
        """Mark a pending coordinator as added when its settings are saved.

        Every settings step ends here, so this is the one place an add
        completes (CM-COORDINATORS-ADD-ONE-BY-ONE-1 D3).
        """
        cid = getattr(self, "_pending_add_coordinator", None)
        if cid is not None and (
            self._config_entry.data.get(CONF_ENTRY_TYPE)
            == ENTRY_TYPE_COORDINATOR_MANAGER
        ):
            from .const import CONF_COORDINATORS_ADDED, COORDINATOR_ENABLED_KEYS
            self._pending_add_coordinator = None
            new = dict(data)
            current = self._cm_added()
            to_add = [cid]
            if cid in _COORDINATOR_NEEDS_PRESENCE and "presence" not in current:
                to_add.append("presence")
            for c in to_add:
                if c not in current:
                    current.append(c)
                new[COORDINATOR_ENABLED_KEYS[c]] = True
            new[CONF_COORDINATORS_ADDED] = current
            _LOGGER.info("Coordinator Manager: added %s", to_add)
            return self._cm_save_and_reload(new, turn_master_on=True, title=title)
        return super().async_create_entry(title=title, data=data, **kwargs)

    def _cm_save_and_reload(self, new_options: dict, *, turn_master_on: bool, title=None):
        """Write the CM options, then reload the parent entry ONCE.

        Run keys are read at parent (integration) setup, so a change needs a
        parent reload, exactly like the Enabled switch. If the master switch
        is off and this is an add, turning it on is the reload (its own
        update listener reloads the parent); otherwise one reload is
        scheduled here (none when the master is off and this is a remove).
        The options are written before the reload so the reload reads them;
        the flow result carries the same options, which HA then treats as a
        no-op write.
        """
        hass = self.hass
        hass.config_entries.async_update_entry(self._config_entry, options=new_options)
        parent = None
        for ce in hass.config_entries.async_entries(DOMAIN):
            if ce.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_INTEGRATION:
                parent = ce
                break
        if parent is not None:
            master_on = bool(
                {**parent.data, **parent.options}.get(
                    CONF_DOMAIN_COORDINATORS_ENABLED, False
                )
            )
            if not master_on and turn_master_on:
                _LOGGER.info(
                    "Coordinator Manager: first coordinator added, "
                    "turning on domain coordinators"
                )
                hass.config_entries.async_update_entry(
                    parent,
                    options={**parent.options, CONF_DOMAIN_COORDINATORS_ENABLED: True},
                )
            elif master_on:
                hass.async_create_task(  # noqa: untracked-ok — parent reload must outlive this flow; same as the Enabled switch
                    hass.config_entries.async_reload(parent.entry_id),
                )
        return super().async_create_entry(
            title="" if title is None else title, data=new_options,
        )

    async def async_step_show_all_settings(self, user_input=None):
        """"More settings" — one-visit full room menu (ROOM-TYPE-TRIMMED-MENU-1).

        Reveals hidden STEPS only.
        """
        return self.async_show_menu(
            step_id="init",
            menu_options=list(ROOM_MENU_STEPS_ALL),
            description_placeholders={"menu_hint": ""},
        )

    # ---- ROOM-TYPE-TRIMMED-MENU-1 D3: hidden-step "in use" detection ----

    def _merged_entry_config(self) -> dict:
        """Merged room config: options win over data (legacy data-only keys)."""
        return {**self._config_entry.data, **self._config_entry.options}

    async def _render_step_schema(self, step: str) -> dict | None:
        """Render ``step`` with FACTORY defaults; return {key: default}.

        Plan R1: the live schema's ``default`` is the stored value (every
        handler uses ``self._get_current(KEY, FALLBACK)``), so it cannot be
        the comparison baseline. Render on a SEPARATE shim flow whose stub
        entry carries only the entry type + room type, so every
        ``_get_current`` returns its FALLBACK. Section fields are included
        (``_collect_schema_defaults`` descends into sections). The live
        flow's context is never touched.
        Returns None when the step is not a form or the render fails.
        """
        merged = self._merged_entry_config()
        stub = _FactoryDefaultsEntry(
            entry_id=self._config_entry.entry_id,
            data={
                CONF_ENTRY_TYPE: ENTRY_TYPE_ROOM,
                CONF_ROOM_TYPE: merged.get(CONF_ROOM_TYPE) or ROOM_TYPE_GENERIC,
            },
        )
        shim = type(self)(stub)
        shim.hass = self.hass
        shim.flow_id = self.flow_id
        shim.handler = self.handler
        # Internal render: suppress CFLOW-TIMING ENTER/EXIT noise.
        shim._cflow_timing_silent = True
        try:
            result = await getattr(shim, f"async_step_{step}")(None)
        except Exception:  # noqa: BLE001 — never break the menu
            if step not in _RENDER_FAIL_WARNED:
                _RENDER_FAIL_WARNED.add(step)
                _LOGGER.warning(
                    "room menu: factory render of %s failed; showing the "
                    "step (fail-open)", step, exc_info=True,
                )
            else:
                _LOGGER.debug(
                    "room menu: factory render of %s failed", step,
                    exc_info=True,
                )
            return None
        schema = result.get("data_schema") if isinstance(result, dict) else None
        if schema is None:
            return None
        return _collect_schema_defaults(schema)

    def _step_owned_keys(self, step: str, rendered: dict) -> set:
        """Keys owned by ``step``: rendered keys minus cross-step owners,
        plus menu-step / legacy keys (``_STEP_EXTRA_OWNED_KEYS``)."""
        owned = {
            k for k in rendered
            if _KEY_OWNER_OVERRIDES.get(k, step) == step
        }
        owned.update(_STEP_EXTRA_OWNED_KEYS.get(step, ()))
        return owned

    async def _step_has_non_default_values(self, step: str) -> bool:
        """True when any key owned by ``step`` differs from its factory default.

        Fails OPEN (returns True) when the factory render fails, so a value
        can never be hidden by a render error (invariant I1).
        """
        merged = self._merged_entry_config()
        if step in _MENU_ONLY_ROOM_STEPS:
            defaults: dict = {}
        else:
            defaults = await self._render_step_schema(step)
            if defaults is None:
                return True
        for key in self._step_owned_keys(step, defaults):
            if key in merged and _value_is_non_default(
                merged.get(key), defaults.get(key, vol.UNDEFINED),
            ):
                return True
        return False

    # =========================================================================
    # INTEGRATION OPTIONS (for integration entry)
    # =========================================================================

    async def async_step_global_sensors(self, user_input=None):
        """Reconfigure global sensors (integration level)."""
        if user_input is not None:
            flat, _present = _flatten_sections(user_input, (ADVANCED_SECTION,))
            # FIX v3.2.3.1: Pass merged options directly to async_create_entry
            return self.async_create_entry(
                title="",
                data={**self._config_entry.options, **flat}
            )

        # HOUSE-DIALOGS-CLEANUP-1 D4: tuning numbers sit in the collapsed
        # ``advanced`` section (FORM-CONDITIONAL-FIELDS-1).
        data_schema = vol.Schema({
            vol.Optional(
                CONF_OUTSIDE_TEMP_SENSOR,
                default=self._get_current(CONF_OUTSIDE_TEMP_SENSOR) or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
            ),
            vol.Optional(
                CONF_OUTSIDE_HUMIDITY_SENSOR,
                default=self._get_current(CONF_OUTSIDE_HUMIDITY_SENSOR) or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="humidity")
            ),
            vol.Optional(
                CONF_WEATHER_ENTITY,
                default=self._get_current(CONF_WEATHER_ENTITY) or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="weather")
            ),
            # Slice B' REV 2.4 — outdoor light sensor (visible, changeable,
            # clearable). Pre-fill with an enabled `illuminance`-platform
            # entity as a SUGGESTED value when unset. Runtime darkness code
            # reads ONLY this configured field — no silent auto-discovery.
            vol.Optional(
                CONF_OUTDOOR_LIGHT_SENSOR,
                description={
                    "suggested_value": (
                        self._get_current(CONF_OUTDOOR_LIGHT_SENSOR)
                        or _outdoor_light_suggestion(self.hass)
                        or vol.UNDEFINED
                    )
                },
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor", device_class="illuminance",
                )
            ),
            vol.Optional(
                CONF_SOLAR_PRODUCTION_SENSOR,
                default=self._get_current(CONF_SOLAR_PRODUCTION_SENSOR) or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power")
            ),
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                vol.Optional(
                    CONF_OUTDOOR_DARK_LUX,
                    default=self._get_current(
                        CONF_OUTDOOR_DARK_LUX, DEFAULT_OUTDOOR_DARK_LUX,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=2000, step=10, unit_of_measurement="lx",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_ELECTRICITY_RATE,
                    default=self._get_current(CONF_ELECTRICITY_RATE, DEFAULT_ELECTRICITY_RATE),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.01, max=1.00, step=0.01,
                        unit_of_measurement="USD/kWh",
                        mode=selector.NumberSelectorMode.BOX
                    )
                ),
            }),
        })

        return self.async_show_form(
            step_id="global_sensors",
            data_schema=data_schema,
        )

    async def async_step_energy_sensors(self, user_input=None):
        """Reconfigure energy sensors for predictions and tracking (integration level).

        v4.2.0: Removed 6 dead fields (grid_import, solar_export, battery_level,
        delivery_rate, export_reimbursement_rate). These were configured but never
        read — superseded by Envoy auto-derivation on CM or TOU rate files.
        """
        if user_input is not None:
            try:
                flat, _present = _flatten_sections(user_input, (ADVANCED_SECTION,))
                merged = {**self._config_entry.options, **flat}
                _LOGGER.debug("energy_sensors save: entry_id=%s, merged_keys=%d",
                              self._config_entry.entry_id, len(merged))
                return self.async_create_entry(title="", data=merged)
            except Exception:
                _LOGGER.exception("energy_sensors save FAILED")
                raise

        # HOUSE-DIALOGS-CLEANUP-1 D4 (O1): device power sensors have no
        # runtime reader; they sit in the collapsed ``advanced`` section.
        data_schema = vol.Schema({
            vol.Optional(
                CONF_WHOLE_HOUSE_POWER_SENSORS,
                default=self._get_multi_sensor_default(
                    CONF_WHOLE_HOUSE_POWER_SENSORS, CONF_WHOLE_HOUSE_POWER_SENSOR)
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power", multiple=True)
            ),
            vol.Optional(
                CONF_WHOLE_HOUSE_ENERGY_SENSORS,
                default=self._get_multi_sensor_default(
                    CONF_WHOLE_HOUSE_ENERGY_SENSORS, CONF_WHOLE_HOUSE_ENERGY_SENSOR)
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="energy", multiple=True)
            ),
            vol.Optional(
                CONF_HOUSE_DEVICE_ENERGY_SENSORS,
                default=self._get_current(CONF_HOUSE_DEVICE_ENERGY_SENSORS, []) or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="energy", multiple=True)
            ),
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                vol.Optional(
                    CONF_HOUSE_DEVICE_POWER_SENSORS,
                    default=self._get_current(CONF_HOUSE_DEVICE_POWER_SENSORS, []) or vol.UNDEFINED,
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor", device_class="power", multiple=True)
                ),
            }),
        })

        return self.async_show_form(
            step_id="energy_sensors",
            data_schema=data_schema,
        )
    
    def _get_mobile_app_targets(self) -> list[dict]:
        """Get mobile_app notification targets as dropdown options."""
        targets = [{"label": "None", "value": ""}]
        
        if "notify" in self.hass.services.async_services():
            for service_name in self.hass.services.async_services()["notify"].keys():
                if service_name.startswith("mobile_app_"):
                    device_name = service_name.replace("mobile_app_", "").replace("_", " ").title()
                    targets.append({
                        "label": device_name,
                        "value": f"notify.{service_name}"
                    })
        
        if len(targets) == 1:
            targets.append({"label": "No mobile apps found", "value": ""})
        
        return targets
    
    def _get_all_room_entries(self) -> list:
        """Get all room config entries."""
        return [
            entry for entry in self.hass.config_entries.async_entries(DOMAIN)
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ROOM
        ]
    
    def _get_existing_zones(self) -> set[str]:
        """Get existing zones from Zone config entries (v3.3.5.3).
        
        Changed from reading zone names from room entries to reading
        from actual Zone config entries.
        """
        zones = set()
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE:
                zone_name = entry.data.get(CONF_ZONE_NAME)
                if zone_name:
                    zones.add(zone_name)
        return zones

    async def async_step_person_tracking(self, user_input=None):
        """Configure person tracking (integration level) - v3.2.0."""
        if user_input is not None:
            # FIX v3.2.3.1: Pass merged options directly to async_create_entry
            # Previously used async_update_entry + async_create_entry(data={}) which CLEARED options!
            flat, _present = _flatten_sections(user_input, (ADVANCED_SECTION,))
            return self.async_create_entry(
                title="",
                data={**self._config_entry.options, **flat}
            )

        # HOUSE-DIALOGS-CLEANUP-1 D4 (O1): retention + transition window
        # have no runtime reader; they sit in the collapsed section.
        data_schema = vol.Schema({
            vol.Optional(
                CONF_TRACKED_PERSONS,
                default=self._get_current(CONF_TRACKED_PERSONS, [])
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="person",
                    multiple=True
                )
            ),
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                vol.Optional(
                    CONF_PERSON_DATA_RETENTION,
                    default=self._get_current(CONF_PERSON_DATA_RETENTION, DEFAULT_PERSON_DATA_RETENTION),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        max=365,
                        step=1,
                        unit_of_measurement="days",
                        mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_TRANSITION_DETECTION_WINDOW,
                    default=self._get_current(CONF_TRANSITION_DETECTION_WINDOW, DEFAULT_TRANSITION_WINDOW),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=30,
                        max=300,
                        step=10,
                        unit_of_measurement="seconds",
                        mode=selector.NumberSelectorMode.SLIDER
                    )
                ),
            }),
        })

        return self.async_show_form(
            step_id="person_tracking",
            data_schema=data_schema,
        )

    @staticmethod
    def _validate_door_interior_neighbours(
        raw: object, interior_entities: set[str] | None = None,
    ) -> tuple[dict[str, list[str]], str | None]:
        """Review MED: validate CONF_DOOR_INTERIOR_NEIGHBOURS shape.

        Returns ``(cleaned, error_message_or_None)``. Expected shape:
        ``{group_name: [entity_id, ...]}``. Each entity_id, if a
        ``camera.*`` id, is accepted; if an interior-entities whitelist
        is passed, non-camera ids must be present in it.
        """
        if raw in (None, {}, ""):
            return {}, None
        if not isinstance(raw, dict):
            return {}, (
                "Door neighbours must be a mapping of group name to a list "
                "of camera entity ids."
            )
        cleaned: dict[str, list[str]] = {}
        for group, cams in raw.items():
            if not isinstance(group, str) or not group:
                return {}, "Each neighbour group must have a non-empty name."
            if not isinstance(cams, (list, tuple)):
                return {}, (
                    f"Neighbours for '{group}' must be a list of entity ids."
                )
            ents: list[str] = []
            for c in cams:
                if not isinstance(c, str) or "." not in c:
                    return {}, (
                        f"Entity '{c!r}' under '{group}' is not a valid entity id."
                    )
                if interior_entities is not None and not c.startswith("camera."):
                    if c not in interior_entities:
                        return {}, (
                            f"Entity '{c}' under '{group}' is not a known "
                            f"interior detection sensor."
                        )
                ents.append(c)
            cleaned[group] = ents
        return cleaned, None

    async def async_step_camera_census(self, user_input=None):
        """Configure camera census (integration level) - v3.5.0.

        Allows selection of indoor, egress, and perimeter camera entities for
        the person census engine.

        Indoor cameras are mapped to rooms automatically using the camera
        entity's area assignment in the HA entity registry. Egress cameras
        cover exterior doors; perimeter cameras cover the yard/property.

        Migration: when loading defaults, any CONF_CAMERA_PERSON_ENTITIES
        previously stored on room config entries (v3.4.0–3.4.4) are merged
        into the integration-level default so existing configs are preserved.
        """
        if user_input is not None:
            # Review B1: drop empty values for the D1 new keys so they do
            # NOT appear in `entry.options` when the operator hasn't
            # engaged with them. Prevents `None != {}` false-positives
            # in the integration-options reload diff.
            flat, _present = _flatten_sections(user_input, (ADVANCED_SECTION,))
            cleaned = dict(flat)
            for _k in (CONF_DOOR_GROUPS, CONF_DOOR_INTERIOR_NEIGHBOURS):
                if cleaned.get(_k) in ({}, None):
                    cleaned.pop(_k, None)
            if cleaned.get(CONF_MAIN_ENTRY_DOOR) in ("", None):
                cleaned.pop(CONF_MAIN_ENTRY_DOOR, None)
            # PERIMETER-FP D1: an untouched empty zone list must not add a
            # new key (it would turn a suppressed save into a reload). An
            # EXISTING list cleared to [] is kept so it can be removed.
            if (
                cleaned.get(CONF_PERIMETER_ZONE_SENSORS) in ([], None)
                and CONF_PERIMETER_ZONE_SENSORS not in self._config_entry.options
            ):
                cleaned.pop(CONF_PERIMETER_ZONE_SENSORS, None)
            # VISION-INTERIOR-SIGHTINGS-1: an untouched default is not
            # written (a save writes only what the user changed).
            if (
                cleaned.get(CONF_INTERIOR_VISION_ENABLED) == DEFAULT_INTERIOR_VISION_ENABLED
                and CONF_INTERIOR_VISION_ENABLED not in self._config_entry.options
            ):
                cleaned.pop(CONF_INTERIOR_VISION_ENABLED, None)
            # FACE-SOURCE-REGISTRY-DISCOVERY-1 D5: same rule for an untouched
            # empty alias list.
            if (
                cleaned.get(CONF_FACE_NAME_ALIASES) in ([], None)
                and CONF_FACE_NAME_ALIASES not in self._config_entry.options
            ):
                cleaned.pop(CONF_FACE_NAME_ALIASES, None)
            # Review MED: validate neighbours shape before persisting.
            if CONF_DOOR_INTERIOR_NEIGHBOURS in cleaned:
                validated, err = self._validate_door_interior_neighbours(
                    cleaned[CONF_DOOR_INTERIOR_NEIGHBOURS],
                )
                if err is not None:
                    _LOGGER.warning(
                        "Camera Census save: %s (dropping key)", err,
                    )
                    cleaned.pop(CONF_DOOR_INTERIOR_NEIGHBOURS, None)
                elif validated:
                    cleaned[CONF_DOOR_INTERIOR_NEIGHBOURS] = validated
                else:
                    cleaned.pop(CONF_DOOR_INTERIOR_NEIGHBOURS, None)
            return self.async_create_entry(
                title="",
                data={**self._config_entry.options, **cleaned}
            )

        # Build default for indoor cameras: start from integration-level value,
        # then merge in any cameras still stored on room entries (migration path).
        interior_default = list(self._get_current(CONF_CAMERA_PERSON_ENTITIES, []))
        existing_ids = set(interior_default)
        for config_entry in self.hass.config_entries.async_entries(DOMAIN):
            if config_entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ROOM:
                merged = {**config_entry.data, **config_entry.options}
                room_cameras = merged.get(CONF_CAMERA_PERSON_ENTITIES, [])
                for cam in room_cameras:
                    if cam not in existing_ids:
                        interior_default.append(cam)
                        existing_ids.add(cam)

        # HOUSE-DIALOGS-CLEANUP-1 D4: order = camera pickers, face/identity
        # switches, guest list + SSID, then the collapsed ``advanced``
        # section (FORM-CONDITIONAL-FIELDS-1). Keys are unchanged; a save
        # with the section not expanded keeps stored values (merge).
        data_schema = vol.Schema({
            # Indoor cameras: inside the house (mapped to rooms via area_id)
            vol.Optional(
                CONF_CAMERA_PERSON_ENTITIES,
                default=interior_default
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="camera",
                    multiple=True,
                )
            ),
            # Egress cameras: doors to outside (front door, back door, garage)
            vol.Optional(
                CONF_EGRESS_CAMERAS,
                default=self._get_current(CONF_EGRESS_CAMERAS, [])
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="camera",
                    multiple=True,
                )
            ),
            # Perimeter cameras: yard, driveway, fence line
            vol.Optional(
                CONF_PERIMETER_CAMERAS,
                default=self._get_current(CONF_PERIMETER_CAMERAS, [])
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="camera",
                    multiple=True,
                )
            ),
            # v3.5.2: Face recognition toggle
            vol.Optional(
                CONF_FACE_RECOGNITION_ENABLED,
                default=self._get_current(CONF_FACE_RECOGNITION_ENABLED, DEFAULT_FACE_RECOGNITION_ENABLED),
            ): selector.BooleanSelector(),
            # CENSUS-TOGGLES-TO-DEVICE-SWITCHES-1 (2026-08-18): kill switch
            # for the egress-face identity fuse. Default ON — the feature
            # is live at first boot and the operator's device switch
            # `switch.ura_name_people_at_doors` is the runtime kill-switch
            # (options-flow write here goes through the reload-suppress
            # branch in `__init__._async_update_listener`, so a toggle
            # from either surface avoids the parent-entry reload).
            # When False: `person_id` on `ura_person_egress_event` stays
            # None, the census `_egress_face_ids` set stays empty, and
            # both fuse sites are byte-identical to pre-cycle behaviour.
            vol.Optional(
                CONF_EGRESS_IDENTITY_ENABLED,
                default=self._get_current(
                    CONF_EGRESS_IDENTITY_ENABLED,
                    DEFAULT_EGRESS_IDENTITY_ENABLED,
                ),
            ): selector.BooleanSelector(),
            # Review OF-1 (2026-09-04): D3 known-face guest list. Empty
            # by default; add face-library names (e.g. "Ojini") so
            # face-recognized visitors are attributed to the
            # `guest:<first_token>` namespace instead of dropping to
            # pass-through. Multi-select text list.
            vol.Optional(
                CONF_KNOWN_FACE_GUESTS,
                default=self._get_current(
                    CONF_KNOWN_FACE_GUESTS,
                    DEFAULT_KNOWN_FACE_GUESTS,
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[],
                    multiple=True,
                    custom_value=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            vol.Optional(
                CONF_GUEST_VLAN_SSID,
                default=self._get_current(CONF_GUEST_VLAN_SSID, DEFAULT_GUEST_VLAN_SSID),
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            ),
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                # --- Advanced-only tuning (D4) ---
                # VISION-INTERIOR-SIGHTINGS-1: default of switch.ura_interior_vision
                # (a stored switch state wins). Interior vision model calls only;
                # never bedrooms or bathrooms.
                vol.Optional(
                    CONF_INTERIOR_VISION_ENABLED,
                    default=self._get_current(
                        CONF_INTERIOR_VISION_ENABLED,
                        DEFAULT_INTERIOR_VISION_ENABLED,
                    ),
                ): selector.BooleanSelector(),
                # Cross-validation toggle
                vol.Optional(
                    CONF_CENSUS_CROSS_VALIDATION,
                    default=self._get_current(CONF_CENSUS_CROSS_VALIDATION, True),
                ): selector.BooleanSelector(),
                # 2026-08-01 census fusion policy: divergence-aware downgrade.
                # Default True (min-wins on uncorroborated divergence → DISAGREE).
                # False = fire-axe restore to pre-cycle max-wins CLOSE behavior.
                vol.Optional(
                    CONF_CENSUS_DIVERGENCE_DOWNGRADE,
                    default=self._get_current(
                        CONF_CENSUS_DIVERGENCE_DOWNGRADE,
                        DEFAULT_CENSUS_DIVERGENCE_DOWNGRADE,
                    ),
                ): selector.BooleanSelector(),
                # v3.10.1: Enhanced census v2
                vol.Optional(
                    CONF_ENHANCED_CENSUS,
                    default=self._get_current(CONF_ENHANCED_CENSUS, True),
                ): selector.BooleanSelector(),
                # Review OF-1 (2026-09-04): D4 fail-safe STRICT kill-switch.
                # Default True — every face-emission site is gated by
                # `_is_face_producer_live()`. Operators who want to disable
                # the fail-safe machinery (e.g. debugging under a Frigate
                # outage) turn this OFF. Distinct from the on-demand
                # `switch.egress_identity_face_failsafe_drill`.
                vol.Optional(
                    CONF_EGRESS_IDENTITY_FAILSAFE_STRICT,
                    default=self._get_current(
                        CONF_EGRESS_IDENTITY_FAILSAFE_STRICT,
                        DEFAULT_EGRESS_IDENTITY_FAILSAFE_STRICT,
                    ),
                ): selector.BooleanSelector(),
                # H3 (2026-07-13): BLE-cancel kill switch. Default True
                # preserves current behavior; when False the per-area BLE
                # subtraction (Step 3 in _get_unrecognized_camera_count) is
                # skipped byte-identically to the pre-BLE-cancel behavior.
                vol.Optional(
                    CONF_CENSUS_BLE_CANCEL_ENABLED,
                    default=self._get_current(
                        CONF_CENSUS_BLE_CANCEL_ENABLED,
                        DEFAULT_CENSUS_BLE_CANCEL_ENABLED,
                    ),
                ): selector.BooleanSelector(),
                # A-M6/E-LOW-1: expose D4 auto-enable knob for the person-detect
                # switch scan. Face switches NEVER auto-enable (invariant).
                vol.Optional(
                    CONF_AUTO_ENABLE_PERSON_DETECTION,
                    default=self._get_current(
                        CONF_AUTO_ENABLE_PERSON_DETECTION,
                        DEFAULT_AUTO_ENABLE_PERSON_DETECTION,
                    ),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_CENSUS_HOLD_INTERIOR,
                    default=self._get_current(
                        CONF_CENSUS_HOLD_INTERIOR, DEFAULT_CENSUS_HOLD_INTERIOR_MINUTES
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=60, step=1, unit_of_measurement="min",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_CENSUS_HOLD_EXTERIOR,
                    default=self._get_current(
                        CONF_CENSUS_HOLD_EXTERIOR, DEFAULT_CENSUS_HOLD_EXTERIOR_MINUTES
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=30, step=1, unit_of_measurement="min",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                # PLANNING_census_inputs_first D1 (R3.8 / R4.6 / R4.8) —
                # Advanced-only, APPENDED after the existing order so the
                # Simple view keeps exactly its 7 fields and the hidden-value
                # I3 guard (save handler merge into stored options) preserves
                # these on a Simple save. Factory defaults = empty → `_adv`
                # keeps them Advanced-marked until the operator sets them.
                # Shape: {camera_stem: group_name}.
                vol.Optional(
                    CONF_DOOR_GROUPS,
                    default=self._get_current(CONF_DOOR_GROUPS, {}),
                ): selector.ObjectSelector(),
                # Shape: {group_name: [interior_cam, ...]}. UNSET or group
                # not in map → full interior list fallback (R3.1 CRITICAL-1).
                vol.Optional(
                    CONF_DOOR_INTERIOR_NEIGHBOURS,
                    default=self._get_current(
                        CONF_DOOR_INTERIOR_NEIGHBOURS, {},
                    ),
                ): selector.ObjectSelector(),
                # Main entry door (door-group name). Deferred consumer per
                # R3.7 — set here now so the estimator cycle can read it.
                vol.Optional(
                    CONF_MAIN_ENTRY_DOOR,
                    default=self._get_current(CONF_MAIN_ENTRY_DOOR, ""),
                ): selector.TextSelector(),
                # PERIMETER-FP D1 (v5.107.0): Frigate zone person sensors that
                # replace a camera's whole-frame Frigate leg (Advanced; shown in
                # Simple mode once set). Structural: saving it reloads, like the
                # camera lists.
                vol.Optional(
                    CONF_PERIMETER_ZONE_SENSORS,
                    default=self._get_current(CONF_PERIMETER_ZONE_SENSORS, []),
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain="binary_sensor",
                        multiple=True,
                    )
                ),
                # FACE-SOURCE-REGISTRY-DISCOVERY-1 D5 (Advanced; shown in Simple
                # mode once set): optional face-name aliases, "FaceName=target"
                # (target = tracked person slug, with or without "person.", or a
                # known guest name). Fresh-read, so saving it does not reload.
                vol.Optional(
                    CONF_FACE_NAME_ALIASES,
                    default=self._get_current(
                        CONF_FACE_NAME_ALIASES,
                        DEFAULT_FACE_NAME_ALIASES,
                    ),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[],
                        multiple=True,
                        custom_value=True,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                ),
            }),
        })

        return self.async_show_form(
            step_id="camera_census",
            data_schema=data_schema,
        )

    async def async_step_perimeter_alert_filters(self, user_input=None):
        """Perimeter alert filters (PERIMETER-SWITCH-LABELS-AND-FLOW-PARITY-1).

        Flow parity for the PERIMETER-FP device switches + the AI person
        check select. Saves with the merge pattern so values written by the
        device switches survive. Every key is in
        INTEGRATION_OPTIONS_RELOAD_SUPPRESS_KEYS (fresh-read per alert), so a
        save does not reload the parent entry. The single-sourced field is
        shown only when a camera has both a Frigate and a Protect leg.
        """
        from .const import (  # noqa: PLC0415
            CONF_PERIMETER_EGRESS_KNOWN_XCORR_GATE,
            CONF_PERIMETER_IDENTITY_FOLLOWUP,
            CONF_PERIMETER_SINGLE_SOURCE_DEMOTE,
            CONF_PERIMETER_VLM_GATE,
            CONF_PERIMETER_ZONE_AGREEMENT_DEMOTE,
            DEFAULT_PERIMETER_EGRESS_KNOWN_XCORR_GATE,
            DEFAULT_PERIMETER_IDENTITY_FOLLOWUP,
            DEFAULT_PERIMETER_SINGLE_SOURCE_DEMOTE,
            DEFAULT_PERIMETER_VLM_GATE,
            DEFAULT_PERIMETER_ZONE_AGREEMENT_DEMOTE,
            PERIMETER_VLM_GATE_OPTIONS,
        )
        from .perimeter_fp_gates import dual_nvr_present  # noqa: PLC0415

        dual_nvr = dual_nvr_present(self.hass)
        if user_input is not None:
            cleaned = dict(user_input)
            if not dual_nvr:
                cleaned.pop(CONF_PERIMETER_SINGLE_SOURCE_DEMOTE, None)
            return self.async_create_entry(
                title="",
                data={**self._config_entry.options, **cleaned},
            )

        fields: dict = {
            vol.Optional(
                CONF_PERIMETER_ZONE_AGREEMENT_DEMOTE,
                default=bool(self._get_current(
                    CONF_PERIMETER_ZONE_AGREEMENT_DEMOTE,
                    DEFAULT_PERIMETER_ZONE_AGREEMENT_DEMOTE,
                )),
            ): selector.BooleanSelector(),
        }
        if dual_nvr:
            fields[vol.Optional(
                CONF_PERIMETER_SINGLE_SOURCE_DEMOTE,
                default=bool(self._get_current(
                    CONF_PERIMETER_SINGLE_SOURCE_DEMOTE,
                    DEFAULT_PERIMETER_SINGLE_SOURCE_DEMOTE,
                )),
            )] = selector.BooleanSelector()
        fields[vol.Optional(
            CONF_PERIMETER_EGRESS_KNOWN_XCORR_GATE,
            default=bool(self._get_current(
                CONF_PERIMETER_EGRESS_KNOWN_XCORR_GATE,
                DEFAULT_PERIMETER_EGRESS_KNOWN_XCORR_GATE,
            )),
        )] = selector.BooleanSelector()
        fields[vol.Optional(
            CONF_PERIMETER_IDENTITY_FOLLOWUP,
            default=bool(self._get_current(
                CONF_PERIMETER_IDENTITY_FOLLOWUP,
                DEFAULT_PERIMETER_IDENTITY_FOLLOWUP,
            )),
        )] = selector.BooleanSelector()
        _vlm = self._get_current(CONF_PERIMETER_VLM_GATE, DEFAULT_PERIMETER_VLM_GATE)
        if _vlm not in PERIMETER_VLM_GATE_OPTIONS:
            _vlm = DEFAULT_PERIMETER_VLM_GATE
        fields[vol.Optional(CONF_PERIMETER_VLM_GATE, default=_vlm)] = (
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(PERIMETER_VLM_GATE_OPTIONS),
                    translation_key="perimeter_vlm_gate",
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
        )
        return self.async_show_form(
            step_id="perimeter_alert_filters",
            data_schema=vol.Schema(fields),
        )

    async def async_step_perimeter_alerting(self, user_input=None):
        """Configure Perimeter Alerting (integration level) — Option C.

        Post CONSOL-1 §D4/§D6:
          - VEHICLE hours (renamed from perimeter_alert_hours_*, values
            migrated at setup_entry) — vehicle-only, policy not protocol.
          - llmvision enrichment fields (default OFF at ship; §M4 promote
            gate flips defaults after 14 days of ledger data).
          - Legacy notify_service / notify_target keys STRIPPED (§D1).
          - Snapshot offset unchanged.
        """
        if user_input is not None:
            flat, _present = _flatten_sections(user_input, (ADVANCED_SECTION,))
            # STRIP retired notify keys from persisted options on save.
            new_options = {**self._config_entry.options, **flat}
            for _k in (
                CONF_PERIMETER_ALERT_NOTIFY_SERVICE,
                CONF_PERIMETER_ALERT_NOTIFY_TARGET,
                CONF_PERIMETER_ALERT_HOURS_START,
                CONF_PERIMETER_ALERT_HOURS_END,
            ):
                new_options.pop(_k, None)
            return self.async_create_entry(title="", data=new_options)

        # HOUSE-DIALOGS-CLEANUP-1 D4: AI-description tuning and the snapshot
        # delay sit in the collapsed ``advanced`` section.
        data_schema = vol.Schema({
            # VEHICLE alert start hour (0–23) — renamed from alert_hours.
            vol.Optional(
                CONF_PERIMETER_VEHICLE_HOURS_START,
                default=self._get_current(
                    CONF_PERIMETER_VEHICLE_HOURS_START,
                    self._get_current(
                        CONF_PERIMETER_ALERT_HOURS_START,
                        DEFAULT_PERIMETER_VEHICLE_HOURS_START,
                    ),
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=23,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # VEHICLE alert end hour (0–23).
            vol.Optional(
                CONF_PERIMETER_VEHICLE_HOURS_END,
                default=self._get_current(
                    CONF_PERIMETER_VEHICLE_HOURS_END,
                    self._get_current(
                        CONF_PERIMETER_ALERT_HOURS_END,
                        DEFAULT_PERIMETER_VEHICLE_HOURS_END,
                    ),
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=23,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # --- CONSOL-1 §D3/§D4: llmvision enrichment fields (default OFF).
            vol.Optional(
                CONF_PERIMETER_ENRICHMENT_ENABLED,
                default=self._get_current(
                    CONF_PERIMETER_ENRICHMENT_ENABLED,
                    DEFAULT_PERIMETER_ENRICHMENT_ENABLED,
                ),
            ): selector.BooleanSelector(),
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                vol.Optional(
                    CONF_PERIMETER_ENRICHMENT_PROVIDER,
                    default=self._get_current(
                        CONF_PERIMETER_ENRICHMENT_PROVIDER,
                        DEFAULT_PERIMETER_ENRICHMENT_PROVIDER,
                    ),
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                ),
                vol.Optional(
                    CONF_PERIMETER_ENRICHMENT_PERSON_SENSORS,
                    default=self._get_current(
                        CONF_PERIMETER_ENRICHMENT_PERSON_SENSORS,
                        DEFAULT_PERIMETER_ENRICHMENT_PERSON_SENSORS,
                    ),
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain="binary_sensor", multiple=True,
                    )
                ),
                vol.Optional(
                    CONF_PERIMETER_ENRICHMENT_MODEL,
                    default=self._get_current(
                        CONF_PERIMETER_ENRICHMENT_MODEL,
                        DEFAULT_PERIMETER_ENRICHMENT_MODEL,
                    ),
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                ),
                vol.Optional(
                    CONF_PERIMETER_ENRICHMENT_MAX_TOKENS,
                    default=self._get_current(
                        CONF_PERIMETER_ENRICHMENT_MAX_TOKENS,
                        DEFAULT_PERIMETER_ENRICHMENT_MAX_TOKENS,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=50, max=4000, step=50,
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_PERIMETER_ENRICHMENT_PROVIDER_ID,
                    default=self._get_current(
                        CONF_PERIMETER_ENRICHMENT_PROVIDER_ID, "",
                    ),
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                ),
                # Crossing vision P2-D1 (rung 2): the llmvision entry the
                # door-crossing count uses; empty = the provider above.
                vol.Optional(
                    CONF_CROSSING_VISION_PROVIDER_ID,
                    default=self._get_current(
                        CONF_CROSSING_VISION_PROVIDER_ID, "",
                    ),
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                ),
                # Exterior-person snapshot delay (D4). Delays the notification
                # dispatch on the LIVE fallback path so entity_picture is closer
                # to the detection moment. Ignored when a Frigate event_id
                # snapshot is available. 0 = no delay.
                vol.Optional(
                    CONF_EXTERIOR_SNAPSHOT_OFFSET_S,
                    default=self._get_current(
                        CONF_EXTERIOR_SNAPSHOT_OFFSET_S,
                        DEFAULT_EXTERIOR_SNAPSHOT_OFFSET_S,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_EXTERIOR_SNAPSHOT_OFFSET_S,
                        max=MAX_EXTERIOR_SNAPSHOT_OFFSET_S,
                        step=1,
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
            }),
        })

        return self.async_show_form(
            step_id="perimeter_alerting",
            data_schema=data_schema,
        )

    async def async_step_domain_coordinators(self, user_input=None):
        """Configure domain coordinators toggle (integration level) — v3.6.0.

        Enables/disables the domain coordinator system. When enabled, the
        Coordinator Manager starts on next reload and a coordinator selector
        menu becomes available in future cycles.
        """
        from .const import CONF_DOMAIN_COORDINATORS_ENABLED

        if user_input is not None:
            # v3.6.0-c2.1: Pass merged options through async_create_entry data.
            # Previously called async_update_entry then async_create_entry(data={})
            # which wiped options to {} — domain_coordinators_enabled was never persisted.
            return self.async_create_entry(
                title="",
                data={**self._config_entry.options, **user_input},
            )

        data_schema = vol.Schema({
            vol.Optional(
                CONF_DOMAIN_COORDINATORS_ENABLED,
                default=self._get_current(CONF_DOMAIN_COORDINATORS_ENABLED, False),
            ): selector.BooleanSelector(),
        })

        return self.async_show_form(
            step_id="domain_coordinators",
            data_schema=data_schema,
        )

    # =========================================================================
    # COORDINATOR MANAGER OPTIONS (for coordinator manager entry)
    # =========================================================================

    async def async_step_coordinator_presence(self, user_input=None):
        """Configure Presence Coordinator settings.

        v3.6.0-c2.1: Sleep hours. (The geofence tracker picker was removed by
        PRESENCE-GEOFENCE-FIELD-DEAD-1: it had no reader; arrivals come
        from every ``person.*`` entity. A stored value is ignored.)
        v4.6.2.2: Guest mode false-positive hardening knobs.
        Fan-noise Mode-2: master kill switch + 7 timing knobs for the
        room-tier fan-pause + clean recheck mechanism. Default OFF.
        Settings stored in CM entry options, read by __init__.py during
        coordinator setup.
        """
        from .const import (
            CONF_SLEEP_START_HOUR,
            CONF_SLEEP_END_HOUR,
            DEFAULT_SLEEP_START_HOUR,
            DEFAULT_SLEEP_END_HOUR,
            CONF_GUEST_MODE_PERSISTENCE_SECONDS,
            CONF_GUEST_MODE_REQUIRE_CONFIDENCE,
            DEFAULT_GUEST_PERSISTENCE_SECONDS,
            DEFAULT_GUEST_REQUIRE_CONFIDENCE,
            # v5.7.0 WS-A3: LOST-admitted AWAY-veto grace + sleep exemption.
            CONF_LOST_AWAY_GRACE_MIN,
            DEFAULT_LOST_AWAY_GRACE_MIN,
            CONF_LOST_AWAY_SLEEP_EXEMPT,
            DEFAULT_LOST_AWAY_SLEEP_EXEMPT,
            CONF_FAN_RECHECK_ENABLED,
            DEFAULT_FAN_RECHECK_ENABLED,
            CONF_FAN_RECHECK_ARM_DELAY_S,
            DEFAULT_FAN_RECHECK_ARM_DELAY_S,
            CONF_FAN_RECHECK_SPINDOWN_S,
            DEFAULT_FAN_RECHECK_SPINDOWN_S,
            CONF_FAN_RECHECK_WINDOW_S,
            DEFAULT_FAN_RECHECK_WINDOW_S,
            CONF_FAN_RECHECK_COOLDOWN_S,
            DEFAULT_FAN_RECHECK_COOLDOWN_S,
            CONF_FAN_RECHECK_MAX_PER_HOUR,
            DEFAULT_FAN_RECHECK_MAX_PER_HOUR,
            CONF_FAN_RECHECK_HVAC_SUPPRESS_S,
            DEFAULT_FAN_RECHECK_HVAC_SUPPRESS_S,
            CONF_FAN_RECHECK_MMWAVE_HISTORY_TICKS,
            DEFAULT_FAN_RECHECK_MMWAVE_HISTORY_TICKS,
            CONF_FAN_RECHECK_FAMILY_SCALING_ENABLED,
            DEFAULT_FAN_RECHECK_FAMILY_SCALING_ENABLED,
            CONF_EGRESS_CONFUSABLE_PAIRS,
            DEFAULT_EGRESS_CONFUSABLE_PAIRS,
            DOMAIN,
        )

        # 7 fan-recheck timing knobs are wrapped in a collapsed "Advanced"
        # section below — hidden by default. HA's `section()` helper nests
        # the contained keys under a section key in `user_input`. Flatten
        # them back to top-level so the persisted entry.options keeps the
        # SAME shape as before (FanRecheckManager._timing_config reads
        # top-level CONF_FAN_RECHECK_*_S keys from CM entry.options).
        from homeassistant.data_entry_flow import section

        if user_input is not None:
            # Mirror the master flag into hass.data so FanRecheckManager
            # picks it up immediately without waiting for a reload.
            try:
                if CONF_FAN_RECHECK_ENABLED in user_input:
                    self.hass.data.setdefault(DOMAIN, {})[
                        "fan_recheck_master_enabled"
                    ] = bool(user_input[CONF_FAN_RECHECK_ENABLED])
            except Exception:  # noqa: BLE001 — best-effort mirror
                pass
            # Flatten the collapsed-section nest. The section key matches
            # the vol.Optional key used to wrap the 7 timing fields below
            # ("fan_recheck_advanced"). If the section is missing (operator
            # never expanded it on submit), the existing CM options values
            # are preserved as-is by the {…, **user_input} merge.
            advanced = user_input.pop("fan_recheck_advanced", None)
            if isinstance(advanced, dict):
                user_input = {**user_input, **advanced}
            return self.async_create_entry(
                title="",
                data={**self._config_entry.options, **user_input},
            )

        data_schema = vol.Schema({
            vol.Optional(
                CONF_SLEEP_START_HOUR,
                default=self._get_current(
                    CONF_SLEEP_START_HOUR, DEFAULT_SLEEP_START_HOUR
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=23, step=1, mode="slider"
                )
            ),
            vol.Optional(
                CONF_SLEEP_END_HOUR,
                default=self._get_current(
                    CONF_SLEEP_END_HOUR, DEFAULT_SLEEP_END_HOUR
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=23, step=1, mode="slider"
                )
            ),
            # v4.6.2.2: Guest mode hardening knobs
            vol.Optional(
                CONF_GUEST_MODE_PERSISTENCE_SECONDS,
                default=self._get_current(
                    CONF_GUEST_MODE_PERSISTENCE_SECONDS,
                    DEFAULT_GUEST_PERSISTENCE_SECONDS,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=1800, step=30, unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_GUEST_MODE_REQUIRE_CONFIDENCE,
                default=self._get_current(
                    CONF_GUEST_MODE_REQUIRE_CONFIDENCE,
                    DEFAULT_GUEST_REQUIRE_CONFIDENCE,
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=["low", "medium", "high"],
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            # v5.7.0 WS-A3: LOST-admitted AWAY-veto grace window (minutes).
            # 0 = no grace (fires as soon as path-β denominator clears). The
            # 60-min default protects against transient BLE flap while the
            # phone is intermittently dropping off the scanner.
            vol.Optional(
                CONF_LOST_AWAY_GRACE_MIN,
                default=self._get_current(
                    CONF_LOST_AWAY_GRACE_MIN,
                    DEFAULT_LOST_AWAY_GRACE_MIN,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=240, step=5,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # v5.7.0 WS-A3: sleep-exemption switch. When True (default),
            # path β is suppressed during SLEEP/HOME_NIGHT/WAKING regardless
            # of grace — protects a sleeping resident whose phone may die
            # overnight from being marked AWAY in the middle of the night.
            vol.Optional(
                CONF_LOST_AWAY_SLEEP_EXEMPT,
                default=self._get_current(
                    CONF_LOST_AWAY_SLEEP_EXEMPT,
                    DEFAULT_LOST_AWAY_SLEEP_EXEMPT,
                ),
            ): selector.BooleanSelector(),
            # Step 7 S1 (EGRESS-DIRECTION-AWARE-IDENTITY-1): residents whose
            # faces are often confused, "a|b, c|d". Read fresh per door
            # crossing by the egress tracker. Empty = guard inert.
            vol.Optional(
                CONF_EGRESS_CONFUSABLE_PAIRS,
                default=self._get_current(
                    CONF_EGRESS_CONFUSABLE_PAIRS,
                    DEFAULT_EGRESS_CONFUSABLE_PAIRS,
                ),
            ): selector.TextSelector(),
            # v4.6.3 D10: Anomaly sensitivity
            vol.Optional(
                CONF_PRESENCE_ANOMALY_SENSITIVITY,
                default=self._get_current(
                    CONF_PRESENCE_ANOMALY_SENSITIVITY, DEFAULT_ANOMALY_SENSITIVITY
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "very_quiet", "label": "Very Quiet — only the loudest anomalies get flagged"},
                        {"value": "quiet", "label": "Quiet — fewer notifications, accepts more variability as normal"},
                        {"value": "normal", "label": "Normal — standard sensitivity, recommended for most homes"},
                        {"value": "sensitive", "label": "Sensitive — catches subtler anomalies, more notifications"},
                        {"value": "very_sensitive", "label": "Very Sensitive — flags small deviations; expect frequent advisories"},
                    ],
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            # Fan-noise Mode-2 (room-tier fan-pause + clean recheck).
            # Master kill switch — default OFF; operator flips ON after
            # live validation. The 7 timing fields are nested inside a
            # COLLAPSED "Advanced (rarely change)" section below to keep
            # the coordinator step parsimonious — operator must expand
            # the section to see / edit them. On submit, the section
            # contents are flattened back to top-level entry.options
            # so FanRecheckManager._timing_config reads the SAME keys
            # it would have read pre-collapse.
            vol.Optional(
                CONF_FAN_RECHECK_ENABLED,
                default=self._get_current(
                    CONF_FAN_RECHECK_ENABLED, DEFAULT_FAN_RECHECK_ENABLED,
                ),
            ): selector.BooleanSelector(),
            vol.Optional("fan_recheck_advanced"): section(
                vol.Schema({
                    vol.Optional(
                        CONF_FAN_RECHECK_ARM_DELAY_S,
                        default=self._get_current(
                            CONF_FAN_RECHECK_ARM_DELAY_S,
                            DEFAULT_FAN_RECHECK_ARM_DELAY_S,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=30, max=300, step=15,
                            unit_of_measurement="s",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_FAN_RECHECK_SPINDOWN_S,
                        default=self._get_current(
                            CONF_FAN_RECHECK_SPINDOWN_S,
                            DEFAULT_FAN_RECHECK_SPINDOWN_S,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=15, max=90, step=5,
                            unit_of_measurement="s",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_FAN_RECHECK_WINDOW_S,
                        default=self._get_current(
                            CONF_FAN_RECHECK_WINDOW_S,
                            DEFAULT_FAN_RECHECK_WINDOW_S,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=30, max=180, step=15,
                            unit_of_measurement="s",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_FAN_RECHECK_COOLDOWN_S,
                        default=self._get_current(
                            CONF_FAN_RECHECK_COOLDOWN_S,
                            DEFAULT_FAN_RECHECK_COOLDOWN_S,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=600, max=7200, step=60,
                            unit_of_measurement="s",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_FAN_RECHECK_MAX_PER_HOUR,
                        default=self._get_current(
                            CONF_FAN_RECHECK_MAX_PER_HOUR,
                            DEFAULT_FAN_RECHECK_MAX_PER_HOUR,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0, max=4, step=1,
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_FAN_RECHECK_HVAC_SUPPRESS_S,
                        default=self._get_current(
                            CONF_FAN_RECHECK_HVAC_SUPPRESS_S,
                            DEFAULT_FAN_RECHECK_HVAC_SUPPRESS_S,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=120, max=1800, step=30,
                            unit_of_measurement="s",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_FAN_RECHECK_MMWAVE_HISTORY_TICKS,
                        default=self._get_current(
                            CONF_FAN_RECHECK_MMWAVE_HISTORY_TICKS,
                            DEFAULT_FAN_RECHECK_MMWAVE_HISTORY_TICKS,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=1, max=10, step=1,
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_FAN_RECHECK_FAMILY_SCALING_ENABLED,
                        default=self._get_current(
                            CONF_FAN_RECHECK_FAMILY_SCALING_ENABLED,
                            DEFAULT_FAN_RECHECK_FAMILY_SCALING_ENABLED,
                        ),
                    ): selector.BooleanSelector(),
                }),
                {"collapsed": True},
            ),
        })

        return self.async_show_form(
            step_id="coordinator_presence",
            data_schema=data_schema,
        )

    async def async_step_coordinator_safety(self, user_input=None):
        """Configure Safety Coordinator settings.

        v3.6.0-c2.1: Water shutoff valve and emergency light entities.
        v3.6.0.3: Global safety device selectors for scoped discovery.
        """
        from .const import (
            CONF_WATER_SHUTOFF_VALVE,
            CONF_EMERGENCY_LIGHT_ENTITIES,
            CONF_GLOBAL_SMOKE_SENSORS,
            CONF_GLOBAL_LEAK_SENSORS,
            CONF_GLOBAL_AQ_SENSORS,
            CONF_GLOBAL_TEMP_SENSORS,
            CONF_GLOBAL_HUMIDITY_SENSORS,
        )

        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={**self._config_entry.options, **user_input},
            )

        data_schema = vol.Schema({
            vol.Optional(
                CONF_WATER_SHUTOFF_VALVE,
                description={"suggested_value": self._get_current(
                    CONF_WATER_SHUTOFF_VALVE
                )},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="valve")
            ),
            vol.Optional(
                CONF_EMERGENCY_LIGHT_ENTITIES,
                default=self._get_current(CONF_EMERGENCY_LIGHT_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="light", multiple=True
                )
            ),
            # v3.6.0.3: Global safety device selectors
            vol.Optional(
                CONF_GLOBAL_SMOKE_SENSORS,
                default=self._get_current(CONF_GLOBAL_SMOKE_SENSORS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="binary_sensor",
                    device_class=["smoke", "gas"],
                    multiple=True,
                )
            ),
            vol.Optional(
                CONF_GLOBAL_LEAK_SENSORS,
                default=self._get_current(CONF_GLOBAL_LEAK_SENSORS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="binary_sensor",
                    device_class=["moisture"],
                    multiple=True,
                )
            ),
            vol.Optional(
                CONF_GLOBAL_AQ_SENSORS,
                default=self._get_current(CONF_GLOBAL_AQ_SENSORS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor",
                    device_class=["carbon_monoxide", "carbon_dioxide", "volatile_organic_compounds"],
                    multiple=True,
                )
            ),
            vol.Optional(
                CONF_GLOBAL_TEMP_SENSORS,
                default=self._get_current(CONF_GLOBAL_TEMP_SENSORS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor",
                    device_class=["temperature"],
                    multiple=True,
                )
            ),
            vol.Optional(
                CONF_GLOBAL_HUMIDITY_SENSORS,
                default=self._get_current(CONF_GLOBAL_HUMIDITY_SENSORS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor",
                    device_class=["humidity"],
                    multiple=True,
                )
            ),
            # v4.6.3 D10: Anomaly sensitivity
            vol.Optional(
                CONF_SAFETY_ANOMALY_SENSITIVITY,
                default=self._get_current(
                    CONF_SAFETY_ANOMALY_SENSITIVITY, DEFAULT_ANOMALY_SENSITIVITY
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "very_quiet", "label": "Very Quiet — only the loudest anomalies get flagged"},
                        {"value": "quiet", "label": "Quiet — fewer notifications, accepts more variability as normal"},
                        {"value": "normal", "label": "Normal — standard sensitivity, recommended for most homes"},
                        {"value": "sensitive", "label": "Sensitive — catches subtler anomalies, more notifications"},
                        {"value": "very_sensitive", "label": "Very Sensitive — flags small deviations; expect frequent advisories"},
                    ],
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
        })

        return self.async_show_form(
            step_id="coordinator_safety",
            data_schema=data_schema,
        )

    async def async_step_coordinator_energy(self, user_input=None):
        """Configure Energy Coordinator settings.

        v3.7.0: Reserve SOC, bill cycle day, decision interval.
        v3.7.10: Entity selectors, solar classification mode.
        v4.2.29: Validate envoy entity (V0-V4) on submit; reject save if
            user supplied an envoy entity that is missing/malformed/has
            missing critical derived entities.
        """
        from .domain_coordinators.energy_const import (
            CONF_ENERGY_ENVOY_ENTITY,
            CONF_ENERGY_SOLAR_ENTITY,
            CONF_ENERGY_RESERVE_SOC,
            CONF_ENERGY_BILL_CYCLE_DAY,
            CONF_ENERGY_DECISION_INTERVAL,
            CONF_ENERGY_EVSE_A_ENTITY,
            CONF_ENERGY_EVSE_B_ENTITY,
            CONF_ENERGY_EVSE_A_SPAN_BREAKER,
            CONF_ENERGY_EVSE_B_SPAN_BREAKER,
            # EC-HOUSE-ENTITY-DEFAULTS-1 fix-up: role-keyed entity fields.
            CONF_ENERGY_EVSE_A_SWITCH_ENTITY,
            CONF_ENERGY_EVSE_B_SWITCH_ENTITY,
            CONF_ENERGY_EVSE_A_ENERGY_TODAY_ENTITY,
            CONF_ENERGY_EVSE_B_ENERGY_TODAY_ENTITY,
            CONF_ENERGY_EVSE_A_ENERGY_MONTH_ENTITY,
            CONF_ENERGY_EVSE_B_ENERGY_MONTH_ENTITY,
            CONF_ENERGY_EVSE_A_CURRENT_LIMIT_ENTITY,
            CONF_ENERGY_EVSE_B_CURRENT_LIMIT_ENTITY,
            CONF_ENERGY_POOL_SPEED_ENTITY,
            CONF_ENERGY_POOL_POWER_ENTITY,
            CONF_ENERGY_DP_SPAN_R1_ENTITY,
            CONF_ENERGY_DP_SPAN_R2_ENTITY,
            CONF_ENERGY_CLOUD_LAST_SUCCESS_ENTITY,
            CONF_ENERGY_STORAGE_MODE_ENTITY,
            CONF_ENERGY_RESERVE_SOC_ENTITY,
            CONF_ENERGY_GRID_ENABLED_ENTITY,
            CONF_ENERGY_CHARGE_FROM_GRID_ENTITY,
            CONF_ENERGY_L1_CHARGER_ENTITIES,
            CONF_ENERGY_L1_CIRCUIT_POWER_ENTITY,
            CONF_ENERGY_L1_DRAW_THRESHOLD_W,
            CONF_ENERGY_L1_CIRCUIT_BASE_W,
            DEFAULT_L1_DRAW_THRESHOLD_W,
            DEFAULT_L1_CIRCUIT_BASE_W,
            CONF_ENERGY_TOU_RATE_FILE,
            DEFAULT_TOU_RATE_FILE,
            CONF_ENERGY_WEATHER_ENTITY,
            CONF_ENERGY_SOLAR_CLASSIFICATION_MODE,
            CONF_ENERGY_SOLAR_THRESHOLD_EXCELLENT,
            CONF_ENERGY_SOLAR_THRESHOLD_GOOD,
            CONF_ENERGY_SOLAR_THRESHOLD_MODERATE,
            CONF_ENERGY_SOLAR_THRESHOLD_POOR,
            DEFAULT_RESERVE_SOC,
            DEFAULT_BILL_CYCLE_START_DAY,
            DEFAULT_DECISION_INTERVAL_MINUTES,
            SOLAR_CLASS_MODE_AUTOMATIC,
            SOLAR_CLASS_MODE_CUSTOM,
            CONF_ENERGY_LOAD_SHEDDING_ENABLED,
            CONF_ENERGY_LOAD_SHEDDING_THRESHOLD,
            # TOU-FILE-TOGGLE-AND-LOUD-FAILURE-1: explicit kill switch for
            # /config/universal_room_automation/tou_rates.json ingestion.
            CONF_ENERGY_TOU_RATE_FILE_ENABLED,
            DEFAULT_ENERGY_TOU_RATE_FILE_ENABLED,
            CONF_ENERGY_RATE_PLAN_SOURCE,
            RATE_PLAN_SOURCES,
            CONF_ENERGY_LOAD_SHEDDING_SUSTAINED_MINUTES,
            CONF_ENERGY_LOAD_SHEDDING_MODE,
            CONF_ENERGY_CONSTRAINT_COAST_OFFSET,
            # CONF_ENERGY_CONSTRAINT_PRECOOL_OFFSET retired (v5.103.11) —
            # constant lives in const.py for stored-entry forward-compat;
            # no options-flow field, no live consumer.
            CONF_ENERGY_CONSTRAINT_PREHEAT_OFFSET,
            CONF_ENERGY_CONSTRAINT_SHED_OFFSET,
            CONF_ENERGY_PREHEAT_TEMP_THRESHOLD,
            DEFAULT_LOAD_SHEDDING_THRESHOLD_KW,
            DEFAULT_LOAD_SHEDDING_SUSTAINED_MINUTES,
            LOAD_SHEDDING_MODE_FIXED,
            LOAD_SHEDDING_MODE_AUTO,
            DEFAULT_CONSTRAINT_COAST_OFFSET,
            DEFAULT_CONSTRAINT_PREHEAT_OFFSET,
            DEFAULT_CONSTRAINT_SHED_OFFSET,
            DEFAULT_PREHEAT_TEMP_THRESHOLD,
            # v3.11.0: Solar forecast entity selectors
            CONF_ENERGY_SOLCAST_TODAY_ENTITY,
            CONF_ENERGY_SOLCAST_REMAINING_ENTITY,
            CONF_ENERGY_SOLCAST_TOMORROW_ENTITY,
            # v3.11.0: Off-peak drain, arbitrage, EVSE management
            CONF_ENERGY_OFFPEAK_DRAIN_EXCELLENT,
            CONF_ENERGY_OFFPEAK_DRAIN_GOOD,
            CONF_ENERGY_OFFPEAK_DRAIN_MODERATE,
            CONF_ENERGY_OFFPEAK_DRAIN_POOR,
            DEFAULT_OFFPEAK_DRAIN_EXCELLENT,
            DEFAULT_OFFPEAK_DRAIN_GOOD,
            DEFAULT_OFFPEAK_DRAIN_MODERATE,
            DEFAULT_OFFPEAK_DRAIN_POOR,
            CONF_ENERGY_ARBITRAGE_ENABLED,
            CONF_ENERGY_ARBITRAGE_SOC_TARGET,
            DEFAULT_ARBITRAGE_SOC_TARGET,
            # v4.5.0 D2 / D7: peak buffer target (renamed) + multi-day horizon
            CONF_ENERGY_PEAK_BUFFER_TARGET,
            CONF_ENERGY_SOLCAST_DAY_3_ENTITY,
            CONF_ENERGY_MULTI_DAY_HORIZON_ENABLED,
            DEFAULT_PEAK_BUFFER_TARGET,
            CONF_ENERGY_EXCESS_SOLAR_ENABLED,
            CONF_ENERGY_EXCESS_SOLAR_SOC,
            CONF_ENERGY_EXCESS_SOLAR_KWH,
            DEFAULT_EXCESS_SOLAR_SOC_THRESHOLD,
            DEFAULT_EXCESS_SOLAR_KWH_THRESHOLD,
            # v4.7.6 D3.2: fill-priority SOC threshold
            CONF_ENERGY_FILL_PRIORITY_SOC,
            DEFAULT_FILL_PRIORITY_SOC,
            CONF_ENERGY_GRID_IMPORT_CAP_ENABLED,
            CONF_ENERGY_GRID_IMPORT_CAP_KW,
            DEFAULT_GRID_IMPORT_CAP_KW,
            # v5.5.x cycle: arbitrage grid-import guard (enabled + kW).
            # NO DEFAULT_* imported here — design (c): kW has no default,
            # the form field renders blank, and cross-field validation
            # rejects enabled=True with a missing/blank kW.
            CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_ENABLED,
            CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_KW,
            CONF_ENERGY_EV_BATTERY_DRAIN_SOC,
            DEFAULT_EV_BATTERY_DRAIN_SOC_THRESHOLD,
            # evse-charge-onset — dual-surface knob (config-flow default +
            # live `time.` entity). See D1 in
            # docs/planning/PLANNING_evse_charge_onset_time.md
            CONF_ENERGY_EVSE_CHARGE_ONSET_TIME,
            DEFAULT_ENERGY_EVSE_CHARGE_ONSET_TIME,
            # Rev 6 D-A — the dedicated enable toggle (replaces the
            # broken "blank onset = off" kill; HA TimeSelector rejects
            # blank input, so the Rev-5 mechanism was unreachable).
            CONF_ENERGY_EVSE_CHARGE_ONSET_ENABLED,
            DEFAULT_ENERGY_EVSE_CHARGE_ONSET_ENABLED,
            # LKG wave 1 D2 — solar production upper-envelope nameplate.
            CONF_ENERGY_SOLAR_NAMEPLATE_W,
            DEFAULT_ENERGY_SOLAR_NAMEPLATE_W,
            # v4.7.x Cycle A: WeatherProviderManager ranked-list providers
            CONF_ENERGY_WEATHER_FALLBACK_1,
            CONF_ENERGY_WEATHER_FALLBACK_2,
            CONF_WEATHER_STALENESS_MAX_HOURS,
            CONF_WEATHER_DIVERGENCE_THRESHOLD_F,
            DEFAULT_WEATHER_STALENESS_MAX_HOURS,
            DEFAULT_WEATHER_DIVERGENCE_THRESHOLD_F,
            # Inclement-weather reserve cycle: 4 Primary + 3 Advanced knobs
            CONF_INCLEMENT_NWS_ALERTS_ENTITY,
            CONF_INCLEMENT_GRID_PRECHARGE_ON_HOLD,
            CONF_INCLEMENT_PARTIAL_HOLD_RESERVE_FLOOR,
            CONF_INCLEMENT_RECOVERABLE_SURPLUS_MARGIN_PCT,
            CONF_INCLEMENT_CONDITION_CORROBORATION_MODE,
            # EC storm Stage E E1: operator alert selection (two form-only
            # multi-selects -> four stored override lists).
            CONF_INCLEMENT_HOLD_PRODUCTS,
            CONF_INCLEMENT_BUY_PRODUCTS,
            NWS_WEATHER_EVENT_NAMES,
            DEFAULT_INCLEMENT_GRID_PRECHARGE_ON_HOLD,
            DEFAULT_INCLEMENT_PARTIAL_HOLD_RESERVE_FLOOR,
            DEFAULT_INCLEMENT_RECOVERABLE_SURPLUS_MARGIN_PCT,
            DEFAULT_INCLEMENT_CONDITION_CORROBORATION_MODE,
            INCLEMENT_ADVANCED_SECTION,
            # v5.15.x — Envoy write-verification cloud oracles
            CONF_ENERGY_CLOUD_RESERVE_ORACLE_ENTITY,
            CONF_ENERGY_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY,
            CONF_ENERGY_CLOUD_STORAGE_MODE_ORACLE_ENTITY,
            CONF_ENERGY_CLOUD_BATTERY_SOC_FALLBACK_ENTITY,
            # EC-DEGRADED-DATA-POLICY-1 D1 — optional stream tier wiring.
            CONF_ENERGY_STREAM_BATTERY_SOC_ENTITY,
            CONF_ENERGY_STREAM_COWITNESS_ENTITY,
            # EC-SOURCE-FAILOVER D1.2 — per-house stream max age (s).
            CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S,
            SOC_STREAM_MAX_AGE_MIN_S,
            # Fix-up D-MED-1: stream != native; > primary max age needs a
            # heartbeat (REUSED DEFAULT_BATTERY_SOC_PRIMARY_MAX_AGE_S).
            CONF_ENERGY_BATTERY_SOC_ENTITY,
            DEFAULT_BATTERY_SOC_PRIMARY_MAX_AGE_S,
            DEFAULT_CLOUD_RESERVE_ORACLE_ENTITY,
            DEFAULT_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY,
            DEFAULT_CLOUD_STORAGE_MODE_ORACLE_ENTITY,
            DEFAULT_CLOUD_BATTERY_SOC_FALLBACK_ENTITY,
            # v5.21.0 fix-up (SECOND OPERATOR ADDITION 2026-07-17) — D2
            # detection knobs promoted to rung-2 (operator-settable in the
            # cloud_verification section).
            CONF_ENERGY_SOC_DIVERGENCE_THRESHOLD_PP,
            CONF_ENERGY_SOC_DIVERGENCE_DWELL_MIN,
            CONF_ENERGY_CLOUD_LAG_ALERT_S,
            CONF_SOC_DIVERGENCE_THRESHOLD_PP as _D2_TH_DEFAULT,
            CONF_SOC_DIVERGENCE_DWELL_MIN as _D2_DWELL_DEFAULT,
            CONF_CLOUD_LAG_ALERT_S as _D2_LAG_DEFAULT,
        )
        from .const import CONF_OCCUPANCY_WEIGHTED_ENERGY
        from .domain_coordinators.energy_const import (
            CONF_ENERGY_CIRCUIT_EXTRA_ENTITIES,
            CONF_ENERGY_CIRCUIT_EXCLUDE_ENTITIES,
            CONF_ENERGY_CIRCUIT_AUTODISCOVER_SPAN,
            CONF_ENERGY_GENERATOR_ENTITY,
            CONF_ENERGY_GRID_IMPORT_ENTITY,
            CONF_ENERGY_GRID_EXPORT_ENTITY,
            CONF_ENERGY_BILLING_SOURCE,
            DEFAULT_ENERGY_BILLING_SOURCE,
            BILLING_SOURCE_AUTO,
            BILLING_SOURCE_METER,
            BILLING_SOURCE_POWER,
            CONF_ENERGY_UTILITY_METER_ENTITY,
            CONF_ENERGY_UTILITY_IMPORT_STATISTIC_ID,
            CONF_ENERGY_UTILITY_EXPORT_STATISTIC_ID,
            CONF_ENERGY_SOLAR_FOLLOW_GRID_ENTITY,
            CONF_ENERGY_SOLAR_FOLLOW_GRID_FALLBACK_ENTITY,
            # v5.21.0 fix-up (operator scope change 2026-07-17) — BAEC folded
            # into this step as `baec` + `baec_advanced` sections.
            CONF_ENERGY_DP_ENABLE,
            CONF_ENERGY_DP_EVAL_DELAY_MIN,
            CONF_ENERGY_DP_MARGIN_MIN,
            CONF_ENERGY_DP_MUST_START_BY_MIN,
            CONF_ENERGY_DP_NEEDED_KWH_GARAGE_A,
            CONF_ENERGY_DP_NEEDED_KWH_GARAGE_B,
            CONF_ENERGY_DP_HOUSE_LOAD_SOURCE,
            CONF_DP_ENABLE as _BAEC_EN_DEFAULT,
            CONF_DP_EVAL_DELAY_MIN as _BAEC_EVAL_DEFAULT,
            CONF_DP_MARGIN_MIN as _BAEC_MARGIN_DEFAULT,
            CONF_DP_MUST_START_BY_MIN_PAST_MIDNIGHT as _BAEC_MUST_DEFAULT,
            CONF_DP_NEEDED_KWH_GARAGE_A as _BAEC_KWH_A_DEFAULT,
            CONF_DP_NEEDED_KWH_GARAGE_B_FALLBACK as _BAEC_KWH_B_DEFAULT,
            CONF_DP_HOUSE_LOAD_SOURCE as _BAEC_HLS_DEFAULT,
            DP_HOUSE_LOAD_SOURCES as _BAEC_HLS_SOURCES,
        )

        # v4.2.29: Validate envoy entity on submit (B3). Skipped when user
        # leaves the field empty — empty is allowed for installs not (yet)
        # using EC. When set, must pass V0–V2 + V4 (V3 logs warning only).
        from homeassistant.data_entry_flow import section  # noqa: F401 (used in schema)

        errors: dict[str, str] = {}
        # Stage E fix-up (Review A A-LOW-2): on a selection validation error
        # the form re-shows the operator's SUBMITTED lists, not the stored.
        _sel_resubmit: tuple[list, list] | None = None
        if user_input is not None:
            from .domain_coordinators.energy_const import (
                validate_envoy_config,
                ENVOY_REQUIRED_DERIVED_KEYS,
                ENVOY_ERR_BASE_DERIVED_MISSING,
            )

            # Flatten the collapsed inclement "Advanced" section back to
            # top-level keys (mirrors the fan_recheck_advanced pattern). When
            # the operator never expanded it, the existing options are
            # preserved by the {**options, **user_input} merge below.
            _adv = user_input.pop(INCLEMENT_ADVANCED_SECTION, None)
            if isinstance(_adv, dict):
                user_input = {**user_input, **_adv}
            # EC build 2 REV 4 B: the step's collapsed "Advanced (rarely
            # change)" section (export floor, export safety margin).
            _eadv = user_input.pop(ADVANCED_SECTION, None)
            if isinstance(_eadv, dict):
                user_input = {**user_input, **_eadv}
            # v5.15.x fix-up C-CRIT-1 — flatten the collapsed
            # cloud_verification section back to top-level (mirrors the
            # inclement_advanced pattern). Without this, operator overrides
            # persist nested under options["cloud_verification"] which
            # neither _build_entity_map nor WriteVerifier._oracle_entity_for
            # read — runtime only sees flat energy_* keys.
            # Unset-vs-empty semantics:
            #   - key ABSENT from submission → falls to hard-coded default
            #     via the suggested_value re-populated on re-open
            #   - key present with value "" (operator explicitly cleared) →
            #     WriteVerifier treats "" as no oracle configured and
            #     DISABLES that surface (INFO log once).
            from .domain_coordinators.energy_const import (
                CONF_ENERGY_DTG_ALL_ENTITY_KEYS as _DTG_ENTITY_KEYS,
            )
            _cv = user_input.pop("cloud_verification", None)
            if isinstance(_cv, dict):
                for _k in (
                    CONF_ENERGY_CLOUD_RESERVE_ORACLE_ENTITY,
                    CONF_ENERGY_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY,
                    CONF_ENERGY_CLOUD_STORAGE_MODE_ORACLE_ENTITY,
                    CONF_ENERGY_CLOUD_BATTERY_SOC_FALLBACK_ENTITY,
                    CONF_ENERGY_CLOUD_LAST_SUCCESS_ENTITY,
                    # EC strategy revision build 2 (R3b) DTG entities.
                    *_DTG_ENTITY_KEYS,
                    # EC-DEGRADED-DATA-POLICY-1 D1 stream tier fields.
                    CONF_ENERGY_STREAM_BATTERY_SOC_ENTITY,
                    CONF_ENERGY_STREAM_COWITNESS_ENTITY,
                    CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S,
                    # v5.21.0 fix-up (SECOND OPERATOR ADDITION 2026-07-17) —
                    # D2 detection knobs live in the same section.
                    CONF_ENERGY_SOC_DIVERGENCE_THRESHOLD_PP,
                    CONF_ENERGY_SOC_DIVERGENCE_DWELL_MIN,
                    CONF_ENERGY_CLOUD_LAG_ALERT_S,
                ):
                    if _k in _cv:
                        user_input[_k] = _cv[_k]
            # v5.21.0 fix-up (operator scope change 2026-07-17): flatten
            # the BAEC visible + collapsed advanced sections back to
            # top-level `energy_dp_*` keys. Mirrors the inclement /
            # cloud_verification precedent immediately above so the CM
            # options-listener + `_EC_SETTER_DISPATCH` see the same flat
            # keys the retired standalone step used to write.
            _baec = user_input.pop("baec", None)
            if isinstance(_baec, dict):
                user_input = {**user_input, **_baec}
            _baec_adv = user_input.pop("baec_advanced", None)
            if isinstance(_baec_adv, dict):
                user_input = {**user_input, **_baec_adv}
            # EC storm Stage E E1.6: the two alert-selection multi-selects
            # are FORM-ONLY. Store the four override deltas (vs the table
            # defaults over the selection domain), then POP the form keys so
            # `.storage` never holds a snapshot (and the reload decision sees
            # only suppressed keys). Absent keys leave the stored overrides
            # untouched.
            if (
                CONF_INCLEMENT_HOLD_PRODUCTS in user_input
                or CONF_INCLEMENT_BUY_PRODUCTS in user_input
            ):
                from .domain_coordinators.inclement import (
                    selection_form_defaults,
                    selection_form_deltas,
                )
                _cur_hold, _cur_buy = selection_form_defaults(
                    {**self._config_entry.data, **self._config_entry.options},
                )
                _deltas, _sel_err = selection_form_deltas(
                    user_input.get(CONF_INCLEMENT_HOLD_PRODUCTS, _cur_hold),
                    user_input.get(CONF_INCLEMENT_BUY_PRODUCTS, _cur_buy),
                )
                if _sel_err is not None:
                    errors[CONF_INCLEMENT_BUY_PRODUCTS] = _sel_err
                    _sel_resubmit = (
                        [n for n in NWS_WEATHER_EVENT_NAMES if n in (
                            user_input.get(CONF_INCLEMENT_HOLD_PRODUCTS, _cur_hold) or [])],
                        [n for n in NWS_WEATHER_EVENT_NAMES if n in (
                            user_input.get(CONF_INCLEMENT_BUY_PRODUCTS, _cur_buy) or [])],
                    )
                else:
                    user_input.update(_deltas)
            user_input.pop(CONF_INCLEMENT_HOLD_PRODUCTS, None)
            user_input.pop(CONF_INCLEMENT_BUY_PRODUCTS, None)

            # v5.5.x cycle (c): cross-field validation — when the arbitrage
            # grid-import guard toggle is ON, the kW value is REQUIRED. No
            # silent finite default. Field-scoped error on the kw key
            # matches this step's existing error convention (per-field code
            # + `base` summary; see envoy validation below at :3368-3374).
            _guard_enabled = user_input.get(
                CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_ENABLED
            )
            _guard_kw = user_input.get(CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_KW)
            if _guard_enabled and _guard_kw is None:
                errors[CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_KW] = (
                    "guard_kw_required_when_enabled"
                )
                errors.setdefault("base", "guard_kw_required_when_enabled")

            # EC-SOURCE-FAILOVER D1.2 — stream max age: 0 / blank = off
            # (mode "b"); a non-zero value below SOC_STREAM_MAX_AGE_MIN_S
            # would make every read stale (trust never earns) → reject.
            _sm_raw = user_input.get(CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S)
            if _sm_raw not in (None, ""):
                try:
                    _sm_val = float(_sm_raw)
                except (TypeError, ValueError):
                    _sm_val = None
                if _sm_val is None or (
                    _sm_val != 0 and _sm_val < SOC_STREAM_MAX_AGE_MIN_S
                ):
                    errors[CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S] = (
                        "stream_max_age_too_small"
                    )
                    errors.setdefault("base", "stream_max_age_too_small")

            # Fix-up D-MED-1 — effective (merged) stream wiring checks.
            # (1) the stream must not be the native SOC entity itself: it
            #     would earn trust instantly and serve a frozen native value
            #     past the primary staleness gate.
            # (2) a max age above the native SOC max age needs a heartbeat
            #     (co-witness), the frozen-source detector.
            _sf = {
                **self._config_entry.data, **self._config_entry.options,
                **user_input,
            }
            if isinstance(_cv, dict) and user_input.get(
                CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S,
            ) in (None, ""):
                _sf.pop(CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S, None)
            _sf_stream = _sf.get(CONF_ENERGY_STREAM_BATTERY_SOC_ENTITY)
            _sf_native = _sf.get(CONF_ENERGY_BATTERY_SOC_ENTITY)
            if not _sf_native:
                # Fix-up D2-MED-1: the native SOC entity is normally derived
                # from the Envoy serial at setup (same derivation as
                # __init__.py `derive_envoy_config`), never stored.
                from .domain_coordinators.energy_const import (
                    CONF_ENERGY_ENVOY_ENTITY as _ENVOY_KEY,
                    derive_envoy_config as _derive,
                    extract_envoy_serial as _serial_of,
                )
                _sf_serial = _serial_of(str(_sf.get(_ENVOY_KEY) or ""))
                if _sf_serial:
                    _sf_native = _derive(_sf_serial).get(
                        CONF_ENERGY_BATTERY_SOC_ENTITY,
                    )
            if _sf_stream and _sf_native and _sf_stream == _sf_native:
                errors[CONF_ENERGY_STREAM_BATTERY_SOC_ENTITY] = (
                    "stream_entity_is_native"
                )
                errors.setdefault("base", "stream_entity_is_native")
            try:
                _sf_age = float(
                    _sf.get(CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S) or 0
                )
            except (TypeError, ValueError):
                _sf_age = 0.0
            if (
                _sf_stream
                and _sf_age > DEFAULT_BATTERY_SOC_PRIMARY_MAX_AGE_S
                and not _sf.get(CONF_ENERGY_STREAM_COWITNESS_ENTITY)
            ):
                errors[CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S] = (
                    "stream_max_age_needs_heartbeat"
                )
                errors.setdefault("base", "stream_max_age_needs_heartbeat")

            # EC-SOC-LADDER-XVALIDATE-1 — cross-field SOC ladder check at
            # save time. Reject an inverted ladder at the SOURCE with a
            # field-scoped error naming the specific inversion. The set of
            # thresholds the operator sets here (reserve, drain-*, fill-
            # priority, excess-solar, EV-drain, inclement partial-hold)
            # have independent sliders — inversions oscillate EV pause /
            # resume and silently flip band polarity if not caught.
            try:
                from .domain_coordinators.energy_const import (
                    validate_threshold_ladder,
                    CONF_ENERGY_OFFPEAK_DRAIN_EXCELLENT,
                    CONF_ENERGY_OFFPEAK_DRAIN_GOOD,
                    CONF_ENERGY_OFFPEAK_DRAIN_MODERATE,
                    CONF_ENERGY_OFFPEAK_DRAIN_POOR,
                    CONF_ENERGY_PEAK_BUFFER_TARGET,
                    DEFAULT_OFFPEAK_DRAIN_EXCELLENT,
                    DEFAULT_OFFPEAK_DRAIN_GOOD,
                    DEFAULT_OFFPEAK_DRAIN_MODERATE,
                    DEFAULT_OFFPEAK_DRAIN_POOR,
                    DEFAULT_PEAK_BUFFER_TARGET,
                    DEFAULT_RESERVE_SOC as _DEF_RESERVE,
                    DEFAULT_EXCESS_SOLAR_SOC_THRESHOLD as _DEF_EXCESS,
                    DEFAULT_FILL_PRIORITY_SOC as _DEF_FILL,
                    DEFAULT_EV_BATTERY_DRAIN_SOC_THRESHOLD as _DEF_EV,
                    DEFAULT_INCLEMENT_PARTIAL_HOLD_RESERVE_FLOOR as _DEF_INC,
                )
                _merged = {**self._config_entry.options, **user_input}

                def _mint(key, default):
                    v = _merged.get(key, default)
                    try:
                        return int(v) if v is not None else int(default)
                    except (TypeError, ValueError):
                        return int(default)

                _drain = {
                    "excellent": _mint(
                        CONF_ENERGY_OFFPEAK_DRAIN_EXCELLENT,
                        DEFAULT_OFFPEAK_DRAIN_EXCELLENT,
                    ),
                    "good": _mint(
                        CONF_ENERGY_OFFPEAK_DRAIN_GOOD,
                        DEFAULT_OFFPEAK_DRAIN_GOOD,
                    ),
                    "moderate": _mint(
                        CONF_ENERGY_OFFPEAK_DRAIN_MODERATE,
                        DEFAULT_OFFPEAK_DRAIN_MODERATE,
                    ),
                    "poor": _mint(
                        CONF_ENERGY_OFFPEAK_DRAIN_POOR,
                        DEFAULT_OFFPEAK_DRAIN_POOR,
                    ),
                    # A-HIGH-1 fix-up: 5th quality bucket must participate
                    # in save-time validation. Slider is a live Number
                    # entity (set_offpeak_drain), but the config-flow field
                    # exists too and can invert the ladder at save time.
                    # REV 4 B: very_poor uses the Poor value.
                    "very_poor": _mint(
                        CONF_ENERGY_OFFPEAK_DRAIN_POOR,
                        DEFAULT_OFFPEAK_DRAIN_POOR,
                    ),
                }
                _ladder_result = validate_threshold_ladder(
                    _mint(CONF_ENERGY_RESERVE_SOC, _DEF_RESERVE),
                    _drain,
                    arbitrage_trigger=None,
                    peak_buffer_target=_mint(
                        CONF_ENERGY_PEAK_BUFFER_TARGET,
                        DEFAULT_PEAK_BUFFER_TARGET,
                    ),
                    fill_priority_soc=_mint(
                        CONF_ENERGY_FILL_PRIORITY_SOC, _DEF_FILL,
                    ),
                    excess_solar_soc=_mint(
                        CONF_ENERGY_EXCESS_SOLAR_SOC, _DEF_EXCESS,
                    ),
                    ev_battery_drain_soc=_mint(
                        CONF_ENERGY_EV_BATTERY_DRAIN_SOC, _DEF_EV,
                    ),
                    inclement_partial_hold_reserve_floor=_mint(
                        CONF_INCLEMENT_PARTIAL_HOLD_RESERVE_FLOOR, _DEF_INC,
                    ),
                )
                if _ladder_result is not None:
                    _code, _msg = _ladder_result
                    # Map error to the most specific offending field so
                    # HA renders the inline validation error on the right
                    # slider. Fallback to `base` for a summary line.
                    _field_map = {
                        "drain_excellent_below_reserve":
                            CONF_ENERGY_OFFPEAK_DRAIN_EXCELLENT,
                        # REV 4 B: very_poor mirrors Poor (field retired).
                        "drain_very_poor_below_reserve":
                            CONF_ENERGY_OFFPEAK_DRAIN_POOR,
                        "drain_ladder_not_monotonic":
                            CONF_ENERGY_OFFPEAK_DRAIN_POOR,
                        "peak_buffer_target_at_or_below_drain_poor":
                            CONF_ENERGY_PEAK_BUFFER_TARGET,
                        "fill_priority_above_excess_solar":
                            CONF_ENERGY_FILL_PRIORITY_SOC,
                        "ev_drain_below_reserve":
                            CONF_ENERGY_EV_BATTERY_DRAIN_SOC,
                        # B2 fix-up: inclement floor lives INSIDE the
                        # collapsed INCLEMENT_ADVANCED_SECTION; HA does not
                        # render an inline error on a nested field-key. Route
                        # to `base` with the slider name in the message body
                        # so the error is visible on the form.
                    }
                    _field = _field_map.get(_code)
                    if _field:
                        errors[_field] = _code
                    errors.setdefault("base", _code)
                    _LOGGER.warning(
                        "EC ladder save rejected: %s (%s)", _code, _msg,
                    )
            except Exception:  # noqa: BLE001
                # A-MED-2 fix-up: elevated from debug→WARNING. The gate is
                # save-BLOCKING; a silent swallow would make the whole
                # protection inert on any unexpected raise with no visible
                # signal. Preserve save-proceeds semantics (do not raise) but
                # make the raise loud.
                _LOGGER.warning(
                    "EC ladder validation raised — save proceeds without "
                    "cross-field check (investigate)",
                    exc_info=True,
                )

            # EC-SOLAR-ENTITY-OVERRIDE-1: the solar override is clearable.
            # A cleared selector is omitted (or ""), and the
            # {**options, **user_input} merge would resurrect the stored
            # value. Drop the key so blank = derived Envoy solar entity.
            # Never persist "": runtime setdefault would keep it and solar
            # would silently resolve to nothing.
            # Operator 2026-10-09: explicit "clear" path for grid import/
            # export entity slots. The EntitySelector doesn't accept the
            # empty string and null round-trips are swallowed by the
            # {**options, **user_input} merge below, so there was no way
            # to UN-configure a kWh counter once set. Mirrors the rooms
            # `clear_sensor_fields` pattern (:12391).
            _clear_grid = user_input.pop("clear_grid_fields", []) or []
            saved_options = {**self._config_entry.options, **user_input}
            if not user_input.get(CONF_ENERGY_SOLAR_ENTITY):
                saved_options.pop(CONF_ENERGY_SOLAR_ENTITY, None)
            # Fix-up A/B-LOW (blank max age): same drop-key-on-blank pattern
            # as the solar override above. A blank (omitted / "") or 0
            # stream max age removes the key, so blank == 0 == unset (mode
            # "b") and a 0-vs-unset save is not an option change (no parent
            # reload). Only when the cloud_verification section was
            # submitted (absent section = untouched).
            if isinstance(_cv, dict):
                _sm_v = user_input.get(CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S)
                try:
                    _sm_off = _sm_v in (None, "") or float(_sm_v) == 0
                except (TypeError, ValueError):
                    _sm_off = True
                if _sm_off:
                    saved_options.pop(
                        CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S, None,
                    )
            # EC-BILL-UTILITY-DIVERGENCE-FROM-STATS-1 D4: the two statistic
            # ids are clearable like the solar override above: omitted or
            # blank = key removed (feature off), never persisted as "".
            # A non-blank value must be an external-statistic id
            # ("source:object_id"), else a field error (no silent store).
            for _sk in (
                CONF_ENERGY_UTILITY_IMPORT_STATISTIC_ID,
                CONF_ENERGY_UTILITY_EXPORT_STATISTIC_ID,
            ):
                _sv = str(user_input.get(_sk) or "").strip()
                if not _sv:
                    saved_options.pop(_sk, None)
                    continue
                if ":" not in _sv:
                    errors[_sk] = "utility_statistic_id_invalid"
                    errors.setdefault("base", "utility_statistic_id_invalid")
                    continue
                saved_options[_sk] = _sv
            # EC-OPTIONS-CLEAR-FIELD-NOOP-1 fix-up: use the module-level
            # map so every EC_ROLE_KEY_SET key the hourly scanner raises
            # a Repairs issue for has a UI-reachable fix path. See
            # ``_EC_OPTIONS_CLEAR_FIELD_ENTRIES`` above.
            _clear_map = _EC_OPTIONS_CLEAR_FIELD_MAP
            # EC-OPTIONS-CLEAR-FIELD-NOOP-1 review A fix-up (2026-10-14):
            # every field renders with ``description={"suggested_value":
            # <stored>}``, so the REAL frontend form submits the stored
            # value back on save, not an omitted key. Clear therefore
            # applies when the submitted value is empty (missing, None,
            # "", []) OR when it equals the currently stored value
            # (self._config_entry.options.get(_ck) — the value BEFORE
            # this save, not after the merge). A genuinely DIFFERENT
            # entity picked in the same submit still wins (preserves the
            # 10-09 A-LOW intent for that case only). The multi-entity
            # list key ``energy_l1_charger_entities`` compares as a set
            # since order is not meaningful.
            _sentinel = object()
            for _choice in _clear_grid:
                _ck = _clear_map.get(_choice)
                if not _ck:
                    continue
                _submitted = user_input.get(_ck, _sentinel)
                _stored = self._config_entry.options.get(_ck)
                if _submitted is _sentinel or _submitted in (None, "", []):
                    saved_options.pop(_ck, None)
                    continue
                # List-valued key: order-insensitive equality.
                if isinstance(_submitted, (list, tuple)) and isinstance(
                    _stored, (list, tuple)
                ):
                    if set(_submitted) == set(_stored):
                        saved_options.pop(_ck, None)
                    continue
                if _submitted == _stored:
                    saved_options.pop(_ck, None)

            # WIGTON-EVSE-EVIQO-1 fix-up (Review B #1): `none` is not valid
            # with a home battery (the battery strategy would keep running on
            # the built-in plan). Checked on the merged config AFTER the
            # clears above, so a battery removed in this same save counts as
            # removed.
            from .domain_coordinators.energy_const import (
                RATE_PLAN_SOURCE_NONE as _RP_NONE,
                battery_configured_from as _battery_cfg_from,
            )
            if user_input.get(CONF_ENERGY_RATE_PLAN_SOURCE) == _RP_NONE and (
                _battery_cfg_from({**self._config_entry.data, **saved_options})
            ):
                errors[CONF_ENERGY_RATE_PLAN_SOURCE] = "rate_plan_none_with_battery"

            submitted_envoy = user_input.get(CONF_ENERGY_ENVOY_ENTITY) or ""
            if submitted_envoy:
                # Build the same energy_entity_config the runtime sees:
                # current options + this submission, narrowed to energy_* keys.
                merged = saved_options
                energy_entity_config = {
                    k: v for k, v in merged.items() if k.startswith("energy_")
                }
                result = validate_envoy_config(self.hass, energy_entity_config)

                if not result["ok"]:
                    # Map every failed field's error_code into the form errors
                    # dict. HA renders one error per field; we also attach a
                    # 'base' summary so the user sees the bigger picture.
                    for field, code in result["errors"].items():
                        errors[field] = code
                    if any(
                        k in result["errors"]
                        for k in ENVOY_REQUIRED_DERIVED_KEYS
                    ):
                        errors.setdefault("base", ENVOY_ERR_BASE_DERIVED_MISSING)
                elif result["warnings"]:
                    # V3: non-blocking — log only. The user's save proceeds.
                    for w in result["warnings"]:
                        _LOGGER.warning("Envoy config warning: %s", w)

            if not errors:
                # WIGTON-EVSE-EVIQO-1 D2 + fix-ups: with no value stored
                # before, the submitted rate-plan source is not written when
                # it equals what the absent key would resolve to on the
                # config AS SAVED (`rate_plan_source_for_absent_key` of the
                # merged post-save options, so a rate-file toggle or battery
                # key changed in this same save counts). Not writing it then
                # changes nothing at runtime; anything else is written, so
                # the stored source always runs what was submitted.
                from .domain_coordinators.energy_const import (
                    rate_plan_source_for_absent_key,
                )
                if (
                    CONF_ENERGY_RATE_PLAN_SOURCE not in self._config_entry.options
                    and CONF_ENERGY_RATE_PLAN_SOURCE not in self._config_entry.data
                    and CONF_ENERGY_RATE_PLAN_SOURCE in saved_options
                    and saved_options.get(CONF_ENERGY_RATE_PLAN_SOURCE)
                    == rate_plan_source_for_absent_key(
                        {**self._config_entry.data, **saved_options},
                    )
                ):
                    saved_options.pop(CONF_ENERGY_RATE_PLAN_SOURCE, None)
                # EV-L1-CHARGING-STATUS-1: the form always submits these two
                # numbers. Never stored + still the default = no change, so
                # do not write them (they would reload the integration).
                for _l1_key, _l1_default in (
                    (CONF_ENERGY_L1_DRAW_THRESHOLD_W, DEFAULT_L1_DRAW_THRESHOLD_W),
                    (CONF_ENERGY_L1_CIRCUIT_BASE_W, DEFAULT_L1_CIRCUIT_BASE_W),
                ):
                    if (
                        _l1_key not in self._config_entry.options
                        and _l1_key not in self._config_entry.data
                        and saved_options.get(_l1_key) == _l1_default
                    ):
                        saved_options.pop(_l1_key, None)
                return self.async_create_entry(
                    title="",
                    data=saved_options,
                )

        # WIGTON-EVSE-EVIQO-1 D2: rate-plan source default = what the runtime
        # resolves (stored value, else `rate_plan_source_for_absent_key`).
        _rate_plan_default = await self._async_rate_plan_form_default()

        # Weather entity default: inherit from house/integration entry if set
        weather_default = self._get_current(CONF_ENERGY_WEATHER_ENTITY)
        if not weather_default:
            integration = self.hass.data.get(DOMAIN, {}).get("integration")
            if integration:
                weather_default = (
                    integration.options.get(CONF_WEATHER_ENTITY)
                    or integration.data.get(CONF_WEATHER_ENTITY)
                )

        solar_mode = self._get_current(
            CONF_ENERGY_SOLAR_CLASSIFICATION_MODE, SOLAR_CLASS_MODE_AUTOMATIC
        )

        # C-1 fix: inclement select dropdowns must render plain-English labels,
        # not raw internal keys. Same {label, value} SelectOptionDict pattern as
        # the DPM relax-ceiling dropdown (config_flow.py:4675) — values stay the
        # existing enum keys so what's stored is unchanged (enum consistency).
        from .domain_coordinators.inclement import selection_form_defaults
        _inclement_hold_default, _inclement_buy_default = (
            _sel_resubmit or selection_form_defaults(
                {**self._config_entry.data, **self._config_entry.options},
            )
        )
        _inclement_corroboration_options = [
            {"label": "Any provider stormy", "value": "any"},
            {
                "label": "Majority of healthy providers (recommended)",
                "value": "majority",
            },
            {"label": "All providers stormy", "value": "unanimous"},
        ]

        # v4.7.6 fix-up C-H2: build the schema dict first (so we can append
        # per-plug self_modulates fields), then wrap in vol.Schema.
        _schema_dict = {
            # v4.0.12: Single Envoy entity picker — auto-derives all Envoy entities
            vol.Optional(
                CONF_ENERGY_ENVOY_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_ENVOY_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            # EC-SOLAR-ENTITY-OVERRIDE-1: optional solar power sensor. Blank =
            # derived Envoy solar entity (explicit key wins via setdefault at
            # setup). suggested_value so the field is clearable.
            vol.Optional(
                CONF_ENERGY_SOLAR_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_SOLAR_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_ENERGY_RESERVE_SOC,
                default=self._get_current(CONF_ENERGY_RESERVE_SOC, DEFAULT_RESERVE_SOC),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=5, max=100, step=5,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_ENERGY_BILL_CYCLE_DAY,
                default=self._get_current(CONF_ENERGY_BILL_CYCLE_DAY, DEFAULT_BILL_CYCLE_START_DAY),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=28, step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_ENERGY_DECISION_INTERVAL,
                default=self._get_current(CONF_ENERGY_DECISION_INTERVAL, DEFAULT_DECISION_INTERVAL_MINUTES),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=30, step=1,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # WIGTON-EVSE-EVIQO-1 D2: which rate plan drives rate-based
            # actuation (EVSE / plug / pool / HVAC energy constraint).
            # `none` is the kill switch for all of it.
            vol.Optional(
                CONF_ENERGY_RATE_PLAN_SOURCE,
                default=_rate_plan_default,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(RATE_PLAN_SOURCES),
                    translation_key="energy_rate_plan_source",
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            # --- TOU rate file (2 settings, keep together) ---
            # TOU-FILE-TOGGLE-AND-LOUD-FAILURE-1: explicit kill switch for
            # /config/universal_room_automation/tou_rates.json ingestion.
            # Default TRUE — behaviour byte-identical to pre-toggle
            # (file present + valid => file wins). Set FALSE to skip
            # filesystem access entirely and use built-in PEC rates.
            vol.Optional(
                CONF_ENERGY_TOU_RATE_FILE_ENABLED,
                default=self._get_current(
                    CONF_ENERGY_TOU_RATE_FILE_ENABLED,
                    DEFAULT_ENERGY_TOU_RATE_FILE_ENABLED,
                ),
            ): selector.BooleanSelector(),
            # TOU-RATE-FILE-KEY-UNWIRED-1: operator override for the TOU
            # rate file (relative to HA config dir). Empty → default
            # (universal_room_automation/tou_rates.json). Absolute paths
            # and `..` traversal are rejected at load time.
            vol.Optional(
                CONF_ENERGY_TOU_RATE_FILE,
                default=self._get_current(
                    CONF_ENERGY_TOU_RATE_FILE, DEFAULT_TOU_RATE_FILE
                ),
            ): selector.TextSelector(
                selector.TextSelectorConfig(
                    type=selector.TextSelectorType.TEXT,
                )
            ),
            vol.Optional(
                CONF_ENERGY_WEATHER_ENTITY,
                description={"suggested_value": weather_default},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="weather")
            ),
            # v4.7.x Cycle A: WeatherProviderManager — Secondary provider
            vol.Optional(
                CONF_ENERGY_WEATHER_FALLBACK_1,
                description={
                    "suggested_value": self._get_current(CONF_ENERGY_WEATHER_FALLBACK_1),
                },
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="weather")
            ),
            # v4.7.x Cycle A: WeatherProviderManager — Tertiary provider
            vol.Optional(
                CONF_ENERGY_WEATHER_FALLBACK_2,
                description={
                    "suggested_value": self._get_current(CONF_ENERGY_WEATHER_FALLBACK_2),
                },
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="weather")
            ),
            # v4.7.x Cycle A: Staleness limit (hours)
            vol.Optional(
                CONF_WEATHER_STALENESS_MAX_HOURS,
                default=self._get_current(
                    CONF_WEATHER_STALENESS_MAX_HOURS, DEFAULT_WEATHER_STALENESS_MAX_HOURS
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=24, step=1,
                    unit_of_measurement="h",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v4.7.x Cycle A: Divergence threshold (°F)
            vol.Optional(
                CONF_WEATHER_DIVERGENCE_THRESHOLD_F,
                default=self._get_current(
                    CONF_WEATHER_DIVERGENCE_THRESHOLD_F, DEFAULT_WEATHER_DIVERGENCE_THRESHOLD_F
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=20, step=0.5,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # ── Inclement-weather reserve — Primary surface (4 knobs) ──────
            vol.Optional(
                CONF_INCLEMENT_NWS_ALERTS_ENTITY,
                description={
                    "suggested_value": self._get_current(CONF_INCLEMENT_NWS_ALERTS_ENTITY),
                },
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            # EC storm Stage B D-B5: the legacy power-threat list and the
            # warn-min-severity select are RETIRED (the exact product table
            # replaces them). Constants kept (KEEP+DOCUMENT); a customized
            # stored list raises one repair issue at setup; no options write.
            vol.Optional(
                CONF_INCLEMENT_GRID_PRECHARGE_ON_HOLD,
                default=self._get_current(
                    CONF_INCLEMENT_GRID_PRECHARGE_ON_HOLD,
                    DEFAULT_INCLEMENT_GRID_PRECHARGE_ON_HOLD,
                ),
            ): selector.BooleanSelector(),
            # EC storm Stage E E1.1: operator alert selection (two lists).
            # Defaults are the EFFECTIVE lists (table defaults + stored
            # overrides), filtered to the NWS vocabulary.
            vol.Optional(
                CONF_INCLEMENT_HOLD_PRODUCTS,
                default=_inclement_hold_default,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(NWS_WEATHER_EVENT_NAMES),
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_INCLEMENT_BUY_PRODUCTS,
                default=_inclement_buy_default,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(NWS_WEATHER_EVENT_NAMES),
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            # ── Inclement-weather reserve — Advanced subsection (3 knobs) ──
            # Grouped under a collapsed "Advanced" section (FIN-1). Flattened
            # back to top-level entry.options on submit (mirrors the
            # fan_recheck_advanced pattern) so the coordinator reads the same
            # top-level CONF_INCLEMENT_* keys.
            # EC build 2 REV 4 B: export floor + export safety margin.
            vol.Optional(ADVANCED_SECTION): _advanced_section(
                self._energy_export_advanced_fields(),
            ),
            vol.Optional(INCLEMENT_ADVANCED_SECTION): section(
                vol.Schema({
                    vol.Optional(
                        CONF_INCLEMENT_PARTIAL_HOLD_RESERVE_FLOOR,
                        default=self._get_current(
                            CONF_INCLEMENT_PARTIAL_HOLD_RESERVE_FLOOR,
                            DEFAULT_INCLEMENT_PARTIAL_HOLD_RESERVE_FLOOR,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0, max=100, step=5,
                            unit_of_measurement="%",
                            mode=selector.NumberSelectorMode.SLIDER,
                        )
                    ),
                    vol.Optional(
                        CONF_INCLEMENT_RECOVERABLE_SURPLUS_MARGIN_PCT,
                        default=self._get_current(
                            CONF_INCLEMENT_RECOVERABLE_SURPLUS_MARGIN_PCT,
                            DEFAULT_INCLEMENT_RECOVERABLE_SURPLUS_MARGIN_PCT,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0, max=30, step=1,
                            unit_of_measurement="%",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_INCLEMENT_CONDITION_CORROBORATION_MODE,
                        default=self._get_current(
                            CONF_INCLEMENT_CONDITION_CORROBORATION_MODE,
                            DEFAULT_INCLEMENT_CONDITION_CORROBORATION_MODE,
                        ),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=_inclement_corroboration_options,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }),
                {"collapsed": True},
            ),
            # v3.11.0: Solar forecast entity selectors
            vol.Optional(
                CONF_ENERGY_SOLCAST_TODAY_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_SOLCAST_TODAY_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_ENERGY_SOLCAST_TOMORROW_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_SOLCAST_TOMORROW_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_ENERGY_SOLCAST_REMAINING_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_SOLCAST_REMAINING_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_ENERGY_EVSE_A_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_EVSE_A_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power")
            ),
            vol.Optional(
                CONF_ENERGY_EVSE_B_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_EVSE_B_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power")
            ),
            # v5.12.0: SPAN breaker overrides for EVSE pause/resume — recover
            # from a SPAN-app breaker rename without a code deploy.
            vol.Optional(
                CONF_ENERGY_EVSE_A_SPAN_BREAKER,
                description={"suggested_value": self._get_current(CONF_ENERGY_EVSE_A_SPAN_BREAKER)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="switch")
            ),
            vol.Optional(
                CONF_ENERGY_EVSE_B_SPAN_BREAKER,
                description={"suggested_value": self._get_current(CONF_ENERGY_EVSE_B_SPAN_BREAKER)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="switch")
            ),
            vol.Optional(
                CONF_ENERGY_L1_CHARGER_ENTITIES,
                default=self._get_current(CONF_ENERGY_L1_CHARGER_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="switch", multiple=True)
            ),
            # EV-L1-CHARGING-STATUS-1 D2: optional L1 circuit power sensor.
            vol.Optional(
                CONF_ENERGY_L1_CIRCUIT_POWER_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_L1_CIRCUIT_POWER_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power")
            ),
            vol.Optional(
                CONF_ENERGY_L1_DRAW_THRESHOLD_W,
                default=self._get_current(CONF_ENERGY_L1_DRAW_THRESHOLD_W, DEFAULT_L1_DRAW_THRESHOLD_W),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=100, max=5000, step=10, unit_of_measurement="W", mode="box")
            ),
            vol.Optional(
                CONF_ENERGY_L1_CIRCUIT_BASE_W,
                default=self._get_current(CONF_ENERGY_L1_CIRCUIT_BASE_W, DEFAULT_L1_CIRCUIT_BASE_W),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=3000, step=10, unit_of_measurement="W", mode="box")
            ),
            # EC-HOUSE-ENTITY-DEFAULTS-1 fix-up: role-keyed entity fields
            # (formerly code defaults; pinned on the original install).
            vol.Optional(
                CONF_ENERGY_EVSE_A_SWITCH_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_EVSE_A_SWITCH_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="switch")
            ),
            vol.Optional(
                CONF_ENERGY_EVSE_A_ENERGY_TODAY_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_EVSE_A_ENERGY_TODAY_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_ENERGY_EVSE_A_ENERGY_MONTH_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_EVSE_A_ENERGY_MONTH_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_ENERGY_EVSE_A_CURRENT_LIMIT_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_EVSE_A_CURRENT_LIMIT_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="number")
            ),
            vol.Optional(
                CONF_ENERGY_EVSE_B_SWITCH_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_EVSE_B_SWITCH_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="switch")
            ),
            vol.Optional(
                CONF_ENERGY_EVSE_B_ENERGY_TODAY_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_EVSE_B_ENERGY_TODAY_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_ENERGY_EVSE_B_ENERGY_MONTH_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_EVSE_B_ENERGY_MONTH_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_ENERGY_EVSE_B_CURRENT_LIMIT_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_EVSE_B_CURRENT_LIMIT_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="number")
            ),
            vol.Optional(
                CONF_ENERGY_STORAGE_MODE_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_STORAGE_MODE_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="select")
            ),
            vol.Optional(
                CONF_ENERGY_RESERVE_SOC_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_RESERVE_SOC_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="number")
            ),
            vol.Optional(
                CONF_ENERGY_GRID_ENABLED_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_GRID_ENABLED_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="switch")
            ),
            vol.Optional(
                CONF_ENERGY_CHARGE_FROM_GRID_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_CHARGE_FROM_GRID_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="switch")
            ),
            vol.Optional(
                CONF_ENERGY_DP_SPAN_R1_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_DP_SPAN_R1_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_ENERGY_DP_SPAN_R2_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_DP_SPAN_R2_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_ENERGY_POOL_SPEED_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_POOL_SPEED_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="number")
            ),
            vol.Optional(
                CONF_ENERGY_POOL_POWER_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_POOL_POWER_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_ENERGY_SOLAR_CLASSIFICATION_MODE,
                default=solar_mode,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[SOLAR_CLASS_MODE_AUTOMATIC, SOLAR_CLASS_MODE_CUSTOM],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_ENERGY_SOLAR_THRESHOLD_EXCELLENT,
                default=self._get_current(CONF_ENERGY_SOLAR_THRESHOLD_EXCELLENT, 100.0),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=300, step=1,
                    unit_of_measurement="kWh",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_ENERGY_SOLAR_THRESHOLD_GOOD,
                default=self._get_current(CONF_ENERGY_SOLAR_THRESHOLD_GOOD, 80.0),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=300, step=1,
                    unit_of_measurement="kWh",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_ENERGY_SOLAR_THRESHOLD_MODERATE,
                default=self._get_current(CONF_ENERGY_SOLAR_THRESHOLD_MODERATE, 50.0),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=300, step=1,
                    unit_of_measurement="kWh",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_ENERGY_SOLAR_THRESHOLD_POOR,
                default=self._get_current(CONF_ENERGY_SOLAR_THRESHOLD_POOR, 30.0),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=300, step=1,
                    unit_of_measurement="kWh",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # v3.9.0: Load shedding config
            vol.Optional(
                CONF_ENERGY_LOAD_SHEDDING_ENABLED,
                default=self._get_current(CONF_ENERGY_LOAD_SHEDDING_ENABLED, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENERGY_LOAD_SHEDDING_MODE,
                default=self._get_current(CONF_ENERGY_LOAD_SHEDDING_MODE, LOAD_SHEDDING_MODE_FIXED),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[LOAD_SHEDDING_MODE_FIXED, LOAD_SHEDDING_MODE_AUTO],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_ENERGY_LOAD_SHEDDING_THRESHOLD,
                default=self._get_current(CONF_ENERGY_LOAD_SHEDDING_THRESHOLD, DEFAULT_LOAD_SHEDDING_THRESHOLD_KW),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=20, step=0.5,
                    unit_of_measurement="kW",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_ENERGY_LOAD_SHEDDING_SUSTAINED_MINUTES,
                default=self._get_current(CONF_ENERGY_LOAD_SHEDDING_SUSTAINED_MINUTES, DEFAULT_LOAD_SHEDDING_SUSTAINED_MINUTES),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=5, max=60, step=5,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # v3.9.0: Constraint offset config
            vol.Optional(
                CONF_ENERGY_CONSTRAINT_COAST_OFFSET,
                default=self._get_current(CONF_ENERGY_CONSTRAINT_COAST_OFFSET, DEFAULT_CONSTRAINT_COAST_OFFSET),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=10, step=0.5,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # EC pre_cool retired (v5.103.11): the operator-facing HVAC
            # Pre-Cool Offset field is REMOVED from the options flow.
            # The CONF/DEFAULT constants live on for stored-entry
            # forward-compat (see energy.py tombstoned read). The
            # grid-anticipatory pre-cool design axis is parked on card
            # EC-GRID-ANTICIPATORY-PRECOOL-GAP-1.
            vol.Optional(
                CONF_ENERGY_CONSTRAINT_PREHEAT_OFFSET,
                default=self._get_current(CONF_ENERGY_CONSTRAINT_PREHEAT_OFFSET, DEFAULT_CONSTRAINT_PREHEAT_OFFSET),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=5, step=0.5,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_ENERGY_CONSTRAINT_SHED_OFFSET,
                default=self._get_current(CONF_ENERGY_CONSTRAINT_SHED_OFFSET, DEFAULT_CONSTRAINT_SHED_OFFSET),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=10, step=0.5,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_ENERGY_PREHEAT_TEMP_THRESHOLD,
                default=self._get_current(CONF_ENERGY_PREHEAT_TEMP_THRESHOLD, DEFAULT_PREHEAT_TEMP_THRESHOLD),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=20, max=60, step=1,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v3.11.0: Off-peak drain targets
            vol.Optional(
                CONF_ENERGY_OFFPEAK_DRAIN_EXCELLENT,
                default=self._get_current(CONF_ENERGY_OFFPEAK_DRAIN_EXCELLENT, DEFAULT_OFFPEAK_DRAIN_EXCELLENT),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=5, max=50, step=5,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_ENERGY_OFFPEAK_DRAIN_GOOD,
                default=self._get_current(CONF_ENERGY_OFFPEAK_DRAIN_GOOD, DEFAULT_OFFPEAK_DRAIN_GOOD),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=5, max=50, step=5,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_ENERGY_OFFPEAK_DRAIN_MODERATE,
                default=self._get_current(CONF_ENERGY_OFFPEAK_DRAIN_MODERATE, DEFAULT_OFFPEAK_DRAIN_MODERATE),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=10, max=60, step=5,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_ENERGY_OFFPEAK_DRAIN_POOR,
                default=self._get_current(CONF_ENERGY_OFFPEAK_DRAIN_POOR, DEFAULT_OFFPEAK_DRAIN_POOR),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=15, max=80, step=5,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # REV 4 B (operator 2026-12-02): the separate "very poor" drain
            # field is retired; very_poor days use the Poor value.
            # v4.5.0 D7: arbitrage gate is forecast-class only (no SOC
            # trigger). The lead-time live-tunable lives on the EC device
            # card (NumberMode.BOX) per the URA mirror pattern — NOT in
            # this form (memory: feedback_ura_mirror_pattern.md).
            vol.Optional(
                CONF_ENERGY_ARBITRAGE_ENABLED,
                default=self._get_current(CONF_ENERGY_ARBITRAGE_ENABLED, False),
            ): selector.BooleanSelector(),
            # v4.5.0 D2: renamed from CONF_ENERGY_ARBITRAGE_SOC_TARGET. The
            # migration helper in __init__.py copies legacy values forward
            # before this form is rendered, so existing users see their
            # saved value.
            vol.Optional(
                CONF_ENERGY_PEAK_BUFFER_TARGET,
                default=self._get_current(
                    CONF_ENERGY_PEAK_BUFFER_TARGET,
                    self._get_current(
                        CONF_ENERGY_ARBITRAGE_SOC_TARGET,
                        DEFAULT_PEAK_BUFFER_TARGET,
                    ),
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=50, max=100, step=5,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v4.5.0 D3: multi-day Solcast lookback (D+2 awareness).
            # Default OFF during calibration cycle per Open Question #3.
            vol.Optional(
                CONF_ENERGY_MULTI_DAY_HORIZON_ENABLED,
                default=self._get_current(CONF_ENERGY_MULTI_DAY_HORIZON_ENABLED, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENERGY_SOLCAST_DAY_3_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_SOLCAST_DAY_3_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            # v3.11.0: Advanced EVSE management
            vol.Optional(
                CONF_ENERGY_EXCESS_SOLAR_ENABLED,
                default=self._get_current(CONF_ENERGY_EXCESS_SOLAR_ENABLED, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENERGY_EXCESS_SOLAR_SOC,
                default=self._get_current(CONF_ENERGY_EXCESS_SOLAR_SOC, DEFAULT_EXCESS_SOLAR_SOC_THRESHOLD),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=80, max=100, step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_ENERGY_EXCESS_SOLAR_KWH,
                default=self._get_current(CONF_ENERGY_EXCESS_SOLAR_KWH, DEFAULT_EXCESS_SOLAR_KWH_THRESHOLD),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=15, step=0.5,
                    unit_of_measurement="kWh",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v4.7.6 D3.2: Fill-priority pause SOC threshold (turn-OFF side
            # of the EVSE solar-aware gate, companion to excess_solar_soc).
            vol.Optional(
                CONF_ENERGY_FILL_PRIORITY_SOC,
                default=self._get_current(CONF_ENERGY_FILL_PRIORITY_SOC, DEFAULT_FILL_PRIORITY_SOC),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=50, max=95, step=5,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v4.7.6 D3.4: Per-EVSE self_modulates checkboxes are injected
            # dynamically below (one BooleanSelector per configured EVSE).
            # See the loop after `_schema_dict` is built. EVSEs whose key
            # is absent from `cm_config` will retain `source: "default"`
            # in EVPool.get_status() (mirrors C-M2 fix for L1 plugs).
            # v4.7.6 D6.4 / fix-up C-H2: Per-L1-plug self_modulates fields
            # are injected dynamically below (one BooleanSelector per
            # configured plug, suffixed `<plug_entity_id>_self_modulates`).
            # Plugs whose key is absent from `cm_config` will retain
            # `source: "default"` in SmartPlugController.get_status().
            # v4.0.18: Grid import cap
            vol.Optional(
                CONF_ENERGY_GRID_IMPORT_CAP_ENABLED,
                default=self._get_current(CONF_ENERGY_GRID_IMPORT_CAP_ENABLED, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENERGY_GRID_IMPORT_CAP_KW,
                default=self._get_current(CONF_ENERGY_GRID_IMPORT_CAP_KW, DEFAULT_GRID_IMPORT_CAP_KW),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=3, max=20, step=0.5,
                    unit_of_measurement="kW",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v5.5.x cycle: Arbitrage Grid-Charge Import Guard (default OFF,
            # NO kW default — design (c)). Mirrors the EV Grid Import Cap
            # pattern for the toggle; intentionally diverges on the kW: when
            # the operator turns the toggle ON, they MUST type a kW (their
            # DER breaker's continuous rating). No silent finite default
            # (the old hidden 12 kW guard was harming summer pre-charge —
            # we will not let a fresh enable silently re-impose any guess).
            #
            # Idiomatic blank render: `default=<stored> or vol.UNDEFINED`
            # (used elsewhere in this file, e.g. CONF_OUTSIDE_TEMP_SENSOR
            # at :2439). When no value is stored, the field renders blank.
            # Cross-field validation in async_step_coordinator_energy
            # rejects enabled=True with a missing/blank kW.
            vol.Optional(
                CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_ENABLED,
                default=self._get_current(
                    CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_ENABLED, False
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_KW,
                default=self._get_current(
                    CONF_ENERGY_ARBITRAGE_GRID_IMPORT_GUARD_KW
                ) or vol.UNDEFINED,
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=6, max=20, step=0.5,
                    unit_of_measurement="kW",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # v4.2.17: EV battery drain SOC threshold
            vol.Optional(
                CONF_ENERGY_EV_BATTERY_DRAIN_SOC,
                default=self._get_current(CONF_ENERGY_EV_BATTERY_DRAIN_SOC, DEFAULT_EV_BATTERY_DRAIN_SOC_THRESHOLD),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=10, max=90, step=5,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # evse-charge-onset — dual-surface HH:MM knob. Field is the
            # PERSISTENT default (entry.options is the sole source of
            # truth per plan D1b — no RestoreEntity). The live `time.`
            # entity (see time.py) writes back through the coord setter
            # `set_ev_charge_onset_time` and both stay in sync via
            # `_EC_SETTER_DISPATCH`. Blank ("") disables the overnight
            # release gate; default "01:00" holds until 01:00 local.
            # Mirrors the NM digest TimeSelector pattern at
            # config_flow.py:6520 (selector kind + string HH:MM default).
            vol.Optional(
                CONF_ENERGY_EVSE_CHARGE_ONSET_TIME,
                default=self._get_current(
                    CONF_ENERGY_EVSE_CHARGE_ONSET_TIME,
                    DEFAULT_ENERGY_EVSE_CHARGE_ONSET_TIME,
                ),
            ): selector.TimeSelector(),
            # v3 enable toggle (BooleanSelector). Ships DORMANT
            # (default False); operator enables via this field or via
            # `switch.ura_ev_charge_onset_enabled` (they stay in sync
            # via `_EC_SETTER_DISPATCH` + `OPTIONS_RELOAD_SUPPRESS_KEYS`).
            vol.Optional(
                CONF_ENERGY_EVSE_CHARGE_ONSET_ENABLED,
                default=self._get_current(
                    CONF_ENERGY_EVSE_CHARGE_ONSET_ENABLED,
                    DEFAULT_ENERGY_EVSE_CHARGE_ONSET_ENABLED,
                ),
            ): selector.BooleanSelector(),
            # LKG wave 1 D2 — solar array nameplate for the production
            # upper-envelope. Rung-2 (config-flow) per operator ruling
            # 2026-07-23: per-install physical structure, set once at
            # commissioning. Default 19400 W = 19.4 kW = operator's
            # installed Enphase fleet theoretical maximum (NOT the
            # ~15 kW observed peak; the envelope must bound what the
            # array CAN do). Range: 1000-50000 W spans small residential
            # to large commercial. Live-tunable via options-flow (see
            # OPTIONS_RELOAD_SUPPRESS_KEYS in __init__.py — read fresh
            # every excess-solar tick).
            vol.Optional(
                CONF_ENERGY_SOLAR_NAMEPLATE_W,
                default=self._get_current(
                    CONF_ENERGY_SOLAR_NAMEPLATE_W,
                    DEFAULT_ENERGY_SOLAR_NAMEPLATE_W,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1000, max=50000, step=100,
                    unit_of_measurement="W",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # v4.1.1 B4 L2: Occupancy-weighted prediction toggle
            vol.Optional(
                CONF_OCCUPANCY_WEIGHTED_ENERGY,
                default=self._get_current(CONF_OCCUPANCY_WEIGHTED_ENERGY, False),
            ): selector.BooleanSelector(),
            # v4.2.0: Circuit monitoring
            vol.Optional(
                CONF_ENERGY_CIRCUIT_EXTRA_ENTITIES,
                default=self._get_current(CONF_ENERGY_CIRCUIT_EXTRA_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power", multiple=True)
            ),
            vol.Optional(
                CONF_ENERGY_CIRCUIT_EXCLUDE_ENTITIES,
                default=self._get_current(CONF_ENERGY_CIRCUIT_EXCLUDE_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power", multiple=True)
            ),
            vol.Optional(
                CONF_ENERGY_CIRCUIT_AUTODISCOVER_SPAN,
                default=self._get_current(CONF_ENERGY_CIRCUIT_AUTODISCOVER_SPAN, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENERGY_GENERATOR_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_GENERATOR_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            # v4.2.0 + PLANNING_ec_billing_emporia_counters (REV 4):
            # Direct grid import/export. Accepts either a POWER sensor
            # (W / kW) or an ENERGY daily counter (kWh / Wh). Auto detects
            # by unit_of_measurement; the counter path pro-rates deltas
            # across TOU boundaries via the shared TOURateEngine (by
            # reference — no rate caching across ticks).
            vol.Optional(
                CONF_ENERGY_GRID_IMPORT_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_GRID_IMPORT_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_ENERGY_GRID_EXPORT_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_GRID_EXPORT_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            # Operator 2026-10-09: clear-path for the two grid slots.
            # EntitySelector rejects "" and null is swallowed by the merge,
            # so without this a kWh counter cannot be un-configured once
            # set. Choices clear the matching stored key on save.
            vol.Optional(
                "clear_grid_fields", default=[],
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": _c, "label": _lbl}
                        for _c, _conf, _lbl in _EC_OPTIONS_CLEAR_FIELD_ENTRIES
                    ],
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            # "Bill from" named-bucket select. Auto preserves today's
            # behaviour until counter sensors are detected on the two
            # GRID slots above.
            vol.Optional(
                CONF_ENERGY_BILLING_SOURCE,
                default=self._get_current(
                    CONF_ENERGY_BILLING_SOURCE, DEFAULT_ENERGY_BILLING_SOURCE
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": BILLING_SOURCE_AUTO, "label": "Auto"},
                        {"value": BILLING_SOURCE_METER, "label": "Meter totals"},
                        {"value": BILLING_SOURCE_POWER, "label": "Power readings"},
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            # v4.2.17: Utility company net energy meter
            vol.Optional(
                CONF_ENERGY_UTILITY_METER_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_UTILITY_METER_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="energy")
            ),
            # EC-BILL-UTILITY-DIVERGENCE-FROM-STATS-1 D4: utility hourly
            # long-term statistic ids (external statistics have no entity,
            # so an EntitySelector cannot hold them). Blank = bill check off.
            vol.Optional(
                CONF_ENERGY_UTILITY_IMPORT_STATISTIC_ID,
                description={"suggested_value": self._get_current(CONF_ENERGY_UTILITY_IMPORT_STATISTIC_ID)},
            ): selector.TextSelector(),
            vol.Optional(
                CONF_ENERGY_UTILITY_EXPORT_STATISTIC_ID,
                description={"suggested_value": self._get_current(CONF_ENERGY_UTILITY_EXPORT_STATISTIC_ID)},
            ): selector.TextSelector(),
            # SolarFollowController D1 §5.3 — grid signal for EVSE amp modulation.
            # PRIMARY = Emporia mains (W, negative=export); FALLBACK = Envoy net
            # (kW, negative=export). Unit + freshness (`last_reported`) guarded
            # inside the controller — see energy_pool.SolarFollowController.
            vol.Optional(
                CONF_ENERGY_SOLAR_FOLLOW_GRID_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_SOLAR_FOLLOW_GRID_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power")
            ),
            vol.Optional(
                CONF_ENERGY_SOLAR_FOLLOW_GRID_FALLBACK_ENTITY,
                description={"suggested_value": self._get_current(CONF_ENERGY_SOLAR_FOLLOW_GRID_FALLBACK_ENTITY)},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power")
            ),
            # Note: energy anomaly sensitivity dropdown removed (v4.6.3 C7 fix).
            # The energy coordinator uses cross-check anomaly detection (a distinct
            # path), not the z-score AnomalyDetector that the sensitivity multiplier
            # feeds into.  Exposing a setting that has no runtime effect is
            # misleading.  Re-introduce if an AnomalyDetector is added to energy.
        }
        # v4.7.6 fix-up C-M2: inject per-EVSE self_modulates checkbox
        # ONLY for EVSEs that have a configured power entity. Previously
        # `garage_a_self_modulates` AND `garage_b_self_modulates` were both
        # statically present even on single-EVSE installs, exposing a
        # meaningless toggle and stamping the absent EVSE as
        # `source: "explicit"` in evse_config sensor attr.
        # Field key shape: `<evse_logical_id>_self_modulates`. Absent keys
        # remain `source: "default"` in EVPool.get_status().
        _evse_logical_id_for_conf = {
            CONF_ENERGY_EVSE_A_ENTITY: "garage_a",
            CONF_ENERGY_EVSE_B_ENTITY: "garage_b",
        }
        for _conf_key, _evse_logical_id in _evse_logical_id_for_conf.items():
            if self._get_current(_conf_key):
                _field_key = f"{_evse_logical_id}_self_modulates"
                _schema_dict[
                    vol.Optional(
                        _field_key,
                        default=self._get_current(_field_key, False),
                    )
                ] = selector.BooleanSelector()
        # v4.7.6 fix-up C-H2: inject per-L1-plug self_modulates checkbox
        # for every plug already configured in CONF_ENERGY_L1_CHARGER_ENTITIES.
        # Field key shape: `<plug_entity_id>_self_modulates`. Absent keys
        # remain `source: "default"` in SmartPlugController.get_status().
        _configured_plugs = self._get_current(
            CONF_ENERGY_L1_CHARGER_ENTITIES, []
        ) or []
        for _plug_entity_id in _configured_plugs:
            _field_key = f"{_plug_entity_id}_self_modulates"
            _schema_dict[
                vol.Optional(
                    _field_key,
                    default=self._get_current(_field_key, False),
                )
            ] = selector.BooleanSelector()
        # v5.15.x — Envoy write-verification cloud oracle overrides.
        # Optional fields; empty/unset cleanly DISABLES that surface's
        # verification (logged once at INFO). Grouped as a collapsed
        # subsection mirroring the inclement_advanced section pattern.
        _schema_dict[
            vol.Optional("cloud_verification")
        ] = section(
            vol.Schema({
                vol.Optional(
                    CONF_ENERGY_CLOUD_RESERVE_ORACLE_ENTITY,
                    description={
                        "suggested_value": self._get_current(
                            CONF_ENERGY_CLOUD_RESERVE_ORACLE_ENTITY,
                            DEFAULT_CLOUD_RESERVE_ORACLE_ENTITY,
                        ),
                    },
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="number")
                ),
                vol.Optional(
                    CONF_ENERGY_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY,
                    description={
                        "suggested_value": self._get_current(
                            CONF_ENERGY_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY,
                            DEFAULT_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY,
                        ),
                    },
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="switch")
                ),
                vol.Optional(
                    CONF_ENERGY_CLOUD_STORAGE_MODE_ORACLE_ENTITY,
                    description={
                        "suggested_value": self._get_current(
                            CONF_ENERGY_CLOUD_STORAGE_MODE_ORACLE_ENTITY,
                            DEFAULT_CLOUD_STORAGE_MODE_ORACLE_ENTITY,
                        ),
                    },
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="select")
                ),
                vol.Optional(
                    CONF_ENERGY_CLOUD_BATTERY_SOC_FALLBACK_ENTITY,
                    description={
                        "suggested_value": self._get_current(
                            CONF_ENERGY_CLOUD_BATTERY_SOC_FALLBACK_ENTITY,
                            DEFAULT_CLOUD_BATTERY_SOC_FALLBACK_ENTITY,
                        ),
                    },
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                # EC-HOUSE-ENTITY-DEFAULTS-1 fix-up: cloud last-update stamp.
                vol.Optional(
                    CONF_ENERGY_CLOUD_LAST_SUCCESS_ENTITY,
                    description={
                        "suggested_value": self._get_current(
                            CONF_ENERGY_CLOUD_LAST_SUCCESS_ENTITY, None,
                        ),
                    },
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                # EC strategy revision build 2 (R3b): Enphase cloud
                # Discharge-To-Grid schedule entities (no defaults: unset =
                # summer peak export inert).
                **self._dtg_entity_schema_fields(),
                # EC-DEGRADED-DATA-POLICY-1 D1 — optional, NO default (a
                # second install without a stream degrades to today's
                # resolver). Tier is also gated by SOC_STREAM_TIER_ENABLED.
                vol.Optional(
                    CONF_ENERGY_STREAM_BATTERY_SOC_ENTITY,
                    description={
                        "suggested_value": self._get_current(
                            CONF_ENERGY_STREAM_BATTERY_SOC_ENTITY, None,
                        ),
                    },
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Optional(
                    CONF_ENERGY_STREAM_COWITNESS_ENTITY,
                    description={
                        "suggested_value": self._get_current(
                            CONF_ENERGY_STREAM_COWITNESS_ENTITY, None,
                        ),
                    },
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                # EC-SOURCE-FAILOVER D1.2 — optional, NO default: unset/0 =
                # freshness mode "b" (identical to today); > 0 = mode "a".
                # Non-zero < SOC_STREAM_MAX_AGE_MIN_S rejected on submit.
                vol.Optional(
                    CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S,
                    description={
                        "suggested_value": self._get_current(
                            CONF_ENERGY_STREAM_BATTERY_SOC_MAX_AGE_S, None,
                        ),
                    },
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=3600, step=10,
                        unit_of_measurement="s",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                # v5.21.0 fix-up (SECOND OPERATOR ADDITION 2026-07-17) —
                # D2 detection knobs (rung-2). Bounds sanity-checked
                # against the read sites in energy_battery.py:
                #  - threshold_pp: signed diff of two SOC %s → [0, 50]
                #    (a 50 pp gap is already so large that any wider
                #    range would be operator error; 0 disables detection
                #    per the kill-switch documented on the constant).
                #  - dwell_min: continuous-disagreement anti-flap window
                #    (0-60 min: matches operator experience with the
                #    inclement-hold dwell knobs).
                #  - lag_s: 30 min planner default already; expose 0-3600 s
                #    step 30 (10 minutes lower, 1 hour upper — matches
                #    Enphase cloud tick cadences; 0 disables the alert
                #    while leaving the age attribute visible).
                vol.Optional(
                    CONF_ENERGY_SOC_DIVERGENCE_THRESHOLD_PP,
                    default=self._get_current(
                        CONF_ENERGY_SOC_DIVERGENCE_THRESHOLD_PP,
                        _D2_TH_DEFAULT,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=50, step=1,
                        unit_of_measurement="pp",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_ENERGY_SOC_DIVERGENCE_DWELL_MIN,
                    default=self._get_current(
                        CONF_ENERGY_SOC_DIVERGENCE_DWELL_MIN,
                        _D2_DWELL_DEFAULT,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=60, step=1,
                        unit_of_measurement="min",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_ENERGY_CLOUD_LAG_ALERT_S,
                    default=self._get_current(
                        CONF_ENERGY_CLOUD_LAG_ALERT_S,
                        _D2_LAG_DEFAULT,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=3600, step=30,
                        unit_of_measurement="s",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
            }),
            options={"collapsed": True},
        )

        # v5.21.0 fix-up (operator scope change 2026-07-17) — Battery-Aware
        # EV Charging (BAEC / drain-precedence) folded into this step as a
        # sibling of INCLEMENT_ADVANCED_SECTION / cloud_verification. Visible
        # `baec` section holds the enable toggle + latest charge start;
        # collapsed `baec_advanced` holds the 4 tuning knobs + house-load
        # source dropdown. Flatten-on-save above pops both back to top-level
        # CONF_ENERGY_DP_* keys, so the CM listener + `_EC_SETTER_DISPATCH`
        # see the same shape they always have.
        _baec_house_load_labels = {
            "max_span_r1": "Safe blend (recommended)",
            "live_span": "Live meter only",
            "r1_base": "Modelled baseline only",
        }
        _baec_house_load_options = [
            {"value": v, "label": _baec_house_load_labels.get(v, v)}
            for v in _BAEC_HLS_SOURCES
        ]
        _schema_dict[vol.Optional("baec")] = section(
            vol.Schema({
                vol.Optional(
                    CONF_ENERGY_DP_ENABLE,
                    default=self._get_current(
                        CONF_ENERGY_DP_ENABLE, _BAEC_EN_DEFAULT,
                    ),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_ENERGY_DP_MUST_START_BY_MIN,
                    default=self._get_current(
                        CONF_ENERGY_DP_MUST_START_BY_MIN, _BAEC_MUST_DEFAULT,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=24 * 60 - 1, step=15,
                        unit_of_measurement="min",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
            }),
            options={"collapsed": False},
        )
        _schema_dict[vol.Optional("baec_advanced")] = section(
            vol.Schema({
                vol.Optional(
                    CONF_ENERGY_DP_EVAL_DELAY_MIN,
                    default=self._get_current(
                        CONF_ENERGY_DP_EVAL_DELAY_MIN, _BAEC_EVAL_DEFAULT,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=60, step=1,
                        unit_of_measurement="min",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_ENERGY_DP_MARGIN_MIN,
                    default=self._get_current(
                        CONF_ENERGY_DP_MARGIN_MIN, _BAEC_MARGIN_DEFAULT,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=240, step=5,
                        unit_of_measurement="min",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_ENERGY_DP_NEEDED_KWH_GARAGE_A,
                    default=self._get_current(
                        CONF_ENERGY_DP_NEEDED_KWH_GARAGE_A, _BAEC_KWH_A_DEFAULT,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=120, step=0.5,
                        unit_of_measurement="kWh",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_ENERGY_DP_NEEDED_KWH_GARAGE_B,
                    default=self._get_current(
                        CONF_ENERGY_DP_NEEDED_KWH_GARAGE_B, _BAEC_KWH_B_DEFAULT,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=150, step=0.5,
                        unit_of_measurement="kWh",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_ENERGY_DP_HOUSE_LOAD_SOURCE,
                    default=self._get_current(
                        CONF_ENERGY_DP_HOUSE_LOAD_SOURCE, _BAEC_HLS_DEFAULT,
                    ),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_baec_house_load_options,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
            }),
            options={"collapsed": True},
        )
        data_schema = vol.Schema(_schema_dict)

        # v4.2.29: surface envoy validation errors per-field.
        return self.async_show_form(
            step_id="coordinator_energy",
            data_schema=data_schema,
            errors=errors,
        )

    async def async_step_coordinator_hvac(self, user_input=None):
        """HVAC Coordinator submenu.

        v4.7.2 D1: Converted from form to menu to expose Dynamic Preset step.
        v4.7.3 D1: Added hvac_baseline_presets as a third menu option.
        Routes to: coordinator_hvac_settings (existing tuning form),
        hvac_dynamic_preset (Surface 1, v4.7.2 D1), or
        hvac_baseline_presets (new seasonal baseline editor, v4.7.3 D1).
        """
        return self.async_show_menu(
            step_id="coordinator_hvac",
            menu_options=[
                "coordinator_hvac_settings",
                "hvac_dynamic_preset",
                "hvac_baseline_presets",
            ],
        )

    async def async_step_coordinator_hvac_settings(self, user_input=None):
        """Configure HVAC Coordinator settings.

        v3.8.6: Sleep offset, override compromise, fan tuning, cover entities.
        v3.18.5: Person-to-zone mapping moved to per-zone zone_persons step.
        v4.7.2: Moved from async_step_coordinator_hvac (now a menu).
        """
        from .domain_coordinators.hvac_const import (
            CONF_HVAC_MAX_SLEEP_OFFSET,
            CONF_HVAC_COMPROMISE_MINUTES,
            CONF_HVAC_AC_RESET_TIMEOUT,
            CONF_HVAC_FAN_ACTIVATION_DELTA,
            CONF_HVAC_FAN_HYSTERESIS,
            CONF_HVAC_FAN_MIN_RUNTIME,
            CONF_HVAC_COVER_ENTITIES,
            DEFAULT_MAX_SLEEP_OFFSET,
            DEFAULT_COMPROMISE_MINUTES,
            clamp_hvac_compromise_minutes,
            DEFAULT_AC_RESET_TIMEOUT,
            DEFAULT_FAN_ACTIVATION_DELTA,
            DEFAULT_FAN_HYSTERESIS,
            DEFAULT_FAN_MIN_RUNTIME,
            CONF_HVAC_ARRESTER_ENABLED,
            CONF_HVAC_ARRESTER_IMMUNE_PERSONS,
            DEFAULT_ARRESTER_ENABLED,
            CONF_HVAC_AC_RESET_ENABLED,
            DEFAULT_AC_RESET_ENABLED,
            CONF_HVAC_FAN_CONTROL_ENABLED,
            DEFAULT_FAN_CONTROL_ENABLED,
            CONF_ZONE_VACANCY_SWEEP_ENABLED,
            CONF_PRE_ARRIVAL_SOURCES,
            DEFAULT_PRE_ARRIVAL_SOURCES,
            # HVAC W1/W2 finish D5: knob 35 "Pre-arrival window (minutes)"
            CONF_HVAC_PRE_ARRIVAL_WINDOW_MINUTES,
            DEFAULT_HVAC_PRE_ARRIVAL_WINDOW_MINUTES,
            HVAC_PRE_ARRIVAL_WINDOW_MINUTES_MAX,
            HVAC_PRE_ARRIVAL_WINDOW_MINUTES_MIN,
            HVAC_PRE_ARRIVAL_WINDOW_MINUTES_STEP,
            CONF_HVAC_ZONE_ENTRY_DWELL,
            DEFAULT_ZONE_ENTRY_DWELL_MINUTES,
            # v5.103.20 fix-up 2: knob 52 "Return window (minutes)"
            CONF_HVAC_RETURN_WINDOW_MINUTES,
            DEFAULT_HVAC_RETURN_WINDOW_MINUTES,
            HVAC_RETURN_WINDOW_MINUTES_MAX,
            # Presence-timer cluster — collapsed "presence_timing" section
            CONF_HVAC_VACANCY_GRACE_MINUTES,
            DEFAULT_VACANCY_GRACE_MINUTES,
            CONF_HVAC_VACANCY_GRACE_CONSTRAINED,
            DEFAULT_VACANCY_GRACE_CONSTRAINED,
            CONF_HVAC_MAX_OCCUPANCY_HOURS,
            DEFAULT_MAX_OCCUPANCY_HOURS,
            # v4.5.9.2: occupancy-aware cover-close threshold
            CONF_HVAC_OCCUPIED_COVER_CLOSE_DELTA,
            DEFAULT_HVAC_OCCUPIED_COVER_CLOSE_DELTA,
            # v4.5.10: HVAC tunables (master + 9 thresholds)
            CONF_HVAC_SOLAR_GAIN_COVER_ENABLED,
            DEFAULT_HVAC_SOLAR_GAIN_COVER_ENABLED,
            CONF_HVAC_COVER_CLOSE_TEMP,
            DEFAULT_HVAC_COVER_CLOSE_TEMP,
            CONF_HVAC_COVER_OPEN_TEMP,
            DEFAULT_HVAC_COVER_OPEN_TEMP,
            CONF_HVAC_COVER_OVERRIDE_HOURS,
            DEFAULT_HVAC_COVER_OVERRIDE_HOURS,
            CONF_HVAC_SOLAR_BANK_FLOOR,
            DEFAULT_HVAC_SOLAR_BANK_FLOOR,
            CONF_HVAC_COVER_SOLAR_START_HOUR,
            DEFAULT_HVAC_COVER_SOLAR_START_HOUR,
            CONF_HVAC_COVER_SOLAR_END_HOUR,
            DEFAULT_HVAC_COVER_SOLAR_END_HOUR,
            CONF_HVAC_SOLAR_BANK_SOC_MIN,
            DEFAULT_HVAC_SOLAR_BANK_SOC_MIN,
            # v5.7.1: CONF_HVAC_SOLAR_BANK_ENABLED retired; replaced by
            # CONF_ENERGY_PRECOOL_ENABLED (operator master gate on the EC
            # device). The legacy options value migrates via
            # async_migrate_entry. See PLANNING_v5.7.x_energy_pre_cool_unification.md.
            CONF_ENERGY_PRECOOL_ENABLED,
            DEFAULT_ENERGY_PRECOOL_ENABLED,
            CONF_HVAC_PRE_CONDITIONING_ENABLED,
            DEFAULT_HVAC_PRE_CONDITIONING_ENABLED,
            CONF_HVAC_PRECOOL_FORECAST_HIGH,
            DEFAULT_HVAC_PRECOOL_FORECAST_HIGH,
            CONF_HVAC_PREHEAT_FORECAST_LOW,
            DEFAULT_HVAC_PREHEAT_FORECAST_LOW,
            COVER_HYSTERESIS_MIN_GAP,
            # F17.b fix-up (2026-08-22): AC-RAMP night-window HH:MM
            # pair. Rung 2 (per-deployment structure, changed rarely,
            # reshapes which budget every overnight reset charges).
            # NOTE: as of 2026-08-22 this is the FIRST AC-RAMP tunable
            # exposed on this form — the 14+ AC-RAMP Number-entity
            # knobs deliberately live on the URA: HVAC Coordinator
            # device (rung 3). These two knobs are on the form because
            # HH:MM is not a Number shape AND night-hours are per-
            # deployment structure the operator sets once.
            CONF_HVAC_AC_NIGHT_START_HHMM,
            DEFAULT_HVAC_AC_NIGHT_START_HHMM,
            CONF_HVAC_AC_NIGHT_END_HHMM,
            DEFAULT_HVAC_AC_NIGHT_END_HHMM,
            # CARRIER-STALE-POLL-REFRESH-1 (2026-09-09): options-flow
            # boolean for blind-corroboration. Rung-2 (per-deployment
            # policy toggle). Module-const knobs (max-age, cooldown,
            # max/day, grace-ticks, kill-switch-via-cooldown=0) live in
            # hvac_const.py and require a code change to tune.
            CONF_HVAC_CARRIER_STALE_REQUIRE_BLIND_CORROBORATION,
            DEFAULT_HVAC_CARRIER_STALE_REQUIRE_BLIND_CORROBORATION,
        )
        from .const import (  # noqa: PLC0415
            CONF_SLEEP_FAN_ON_TEMP_F,
            DEFAULT_SLEEP_FAN_ON_TEMP_F,
        )

        # Import HA section helper for the collapsed "presence_timing" block.
        from homeassistant.data_entry_flow import section

        # v4.5.10: validation — Cover Open Temp must be at least
        # COVER_HYSTERESIS_MIN_GAP (3°F) below Cover Close Temp to
        # prevent solar-gain flapping. Reject the form save with an
        # error rather than silently accepting bad config.
        errors: dict[str, str] = {}
        # D5 (A-MED-1 fix): accumulate cross-field violations so both
        # surface in a single submit. Single-violation paths reuse the
        # existing per-violation key (byte-identical to pre-D5 behavior);
        # two-violation path uses the combined key.
        error_keys: list[str] = []
        if user_input is not None:
            # Flatten the collapsed "presence_timing" section BEFORE any
            # validation reads from user_input. Mirrors the fan_recheck
            # flatten pattern at config_flow.py:2893-2898.
            advanced = user_input.pop("presence_timing", None)
            if isinstance(advanced, dict):
                user_input = {**user_input, **advanced}

            close_temp = float(user_input.get(
                CONF_HVAC_COVER_CLOSE_TEMP, DEFAULT_HVAC_COVER_CLOSE_TEMP,
            ))
            open_temp = float(user_input.get(
                CONF_HVAC_COVER_OPEN_TEMP, DEFAULT_HVAC_COVER_OPEN_TEMP,
            ))
            if close_temp - open_temp < COVER_HYSTERESIS_MIN_GAP:
                error_keys.append("cover_temp_hysteresis_too_small")

            # Cross-field validation: energy-saving vacancy delay must not
            # exceed the normal vacancy delay (operator-coined constraint).
            # D5: no longer gated behind `if not errors:` — both checks
            # always run so a submit with BOTH violations surfaces both.
            grace = int(user_input.get(
                CONF_HVAC_VACANCY_GRACE_MINUTES,
                DEFAULT_VACANCY_GRACE_MINUTES,
            ))
            grace_constrained = int(user_input.get(
                CONF_HVAC_VACANCY_GRACE_CONSTRAINED,
                DEFAULT_VACANCY_GRACE_CONSTRAINED,
            ))
            if grace_constrained > grace:
                error_keys.append("vacancy_grace_constrained_exceeds_normal")

            # F17.b fix-up: HH:MM form-boundary validation for the
            # AC-RAMP night-window pair. Reject malformed input HERE
            # rather than relying on the runtime `_is_night_now`
            # fail-closed path as the only guard (which silently
            # collapses the night window to always-day). Equal
            # start/end is valid per the runtime contract and means
            # "no night window (always day)" — see the field
            # description in strings.json.
            import re as _re_hhmm  # noqa: PLC0415
            _hhmm_re = _re_hhmm.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
            for _fld in (CONF_HVAC_AC_NIGHT_START_HHMM,
                         CONF_HVAC_AC_NIGHT_END_HHMM):
                _val = str(user_input.get(_fld, "") or "").strip()
                if _val and not _hhmm_re.match(_val):
                    errors[_fld] = "invalid_hhmm"

            if error_keys:
                # A-MED-2 (Review A): the combined message names BOTH the
                # cover-hysteresis and vacancy-grace violations, so it MUST
                # only fire when BOTH specific keys are present. The prior
                # `len(error_keys) >= 2` gate would mis-fire if a future
                # third unrelated key was appended (combined message
                # would be shown even though one of its two named
                # violations wasn't actually triggered).
                have_cover = "cover_temp_hysteresis_too_small" in error_keys
                have_vacancy = "vacancy_grace_constrained_exceeds_normal" in error_keys
                if have_cover and have_vacancy:
                    # Two-violation case: dedicated combined message names
                    # BOTH violations clearly.
                    errors["base"] = "cover_and_vacancy_combined"
                else:
                    # Single-violation case (or future-third-key case):
                    # reuse the per-violation key so its translation is
                    # reused (byte-identical to pre-D5 single-violation
                    # behavior).
                    errors["base"] = error_keys[0]
            else:
                return self.async_create_entry(
                    title="",
                    data={**self._config_entry.options, **user_input},
                )

        # Build HVAC tuning schema
        schema_dict = {
            vol.Optional(
                CONF_HVAC_MAX_SLEEP_OFFSET,
                default=self._get_current(CONF_HVAC_MAX_SLEEP_OFFSET, DEFAULT_MAX_SLEEP_OFFSET),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=5, step=0.5,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_HVAC_COMPROMISE_MINUTES,
                # A-L4: a stored value outside the slider's [5, 15] would
                # render as an invalid form default — clamp it on read.
                default=clamp_hvac_compromise_minutes(
                    self._get_current(CONF_HVAC_COMPROMISE_MINUTES, DEFAULT_COMPROMISE_MINUTES)
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    # HVAC W1-B D4a (ruling 14): max 120 -> 15
                    # (HVAC_COMPROMISE_MINUTES_MAX). A stored value above
                    # the ceiling is clamped on read at the decision
                    # consumer (`_read_hvac_compromise_minutes`).
                    min=5, max=15, step=5,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_HVAC_AC_RESET_TIMEOUT,
                default=self._get_current(CONF_HVAC_AC_RESET_TIMEOUT, DEFAULT_AC_RESET_TIMEOUT),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=5, max=30, step=1,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_HVAC_FAN_ACTIVATION_DELTA,
                default=self._get_current(CONF_HVAC_FAN_ACTIVATION_DELTA, DEFAULT_FAN_ACTIVATION_DELTA),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.5, max=5, step=0.5,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_HVAC_FAN_HYSTERESIS,
                default=self._get_current(CONF_HVAC_FAN_HYSTERESIS, DEFAULT_FAN_HYSTERESIS),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.5, max=5, step=0.5,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_HVAC_FAN_MIN_RUNTIME,
                default=self._get_current(CONF_HVAC_FAN_MIN_RUNTIME, DEFAULT_FAN_MIN_RUNTIME),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=30, step=1,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # feature/sleep-fans-and-flash: sleep-onset bedroom fan on-temp.
            # 0 disables the feature entirely (master kill switch). Per-room
            # opt-out remains CONF_FAN_SLEEP_POLICY=off.
            vol.Optional(
                CONF_SLEEP_FAN_ON_TEMP_F,
                default=self._get_current(
                    CONF_SLEEP_FAN_ON_TEMP_F, DEFAULT_SLEEP_FAN_ON_TEMP_F,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=90, step=0.5,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # v4.5.9.2: Per-house occupancy-aware solar-gain cover close
            # threshold. When a room is occupied, HVAC only closes its
            # covers if room temp is at least this many °F above the
            # zone's cooling setpoint. Prevents closing covers in an
            # occupied room that's still comfortable.
            vol.Optional(
                CONF_HVAC_OCCUPIED_COVER_CLOSE_DELTA,
                default=self._get_current(
                    CONF_HVAC_OCCUPIED_COVER_CLOSE_DELTA,
                    DEFAULT_HVAC_OCCUPIED_COVER_CLOSE_DELTA,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.5, max=5, step=0.5,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v4.5.10: Solar Cover Management master toggle. When OFF,
            # the entire CoverController feature is disabled — no closes,
            # no opens, regardless of per-room cover_hvac_managed settings.
            vol.Optional(
                CONF_HVAC_SOLAR_GAIN_COVER_ENABLED,
                default=self._get_current(
                    CONF_HVAC_SOLAR_GAIN_COVER_ENABLED,
                    DEFAULT_HVAC_SOLAR_GAIN_COVER_ENABLED,
                ),
            ): selector.BooleanSelector(),
            # v4.5.10: Solar-gain temperature thresholds (close/open).
            # Hysteresis: open must be at least COVER_HYSTERESIS_MIN_GAP
            # below close — enforced at form save time.
            vol.Optional(
                CONF_HVAC_COVER_CLOSE_TEMP,
                default=self._get_current(
                    CONF_HVAC_COVER_CLOSE_TEMP, DEFAULT_HVAC_COVER_CLOSE_TEMP,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=75, max=95, step=1,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_HVAC_COVER_OPEN_TEMP,
                default=self._get_current(
                    CONF_HVAC_COVER_OPEN_TEMP, DEFAULT_HVAC_COVER_OPEN_TEMP,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=70, max=90, step=1,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v4.5.10: Manual override duration after a user touches a managed cover.
            vol.Optional(
                CONF_HVAC_COVER_OVERRIDE_HOURS,
                default=self._get_current(
                    CONF_HVAC_COVER_OVERRIDE_HOURS, DEFAULT_HVAC_COVER_OVERRIDE_HOURS,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.5, max=24, step=0.5,
                    unit_of_measurement="hr",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # v4.5.10: Solar banking floor (coolest setpoint banking will drive zones to).
            vol.Optional(
                CONF_HVAC_SOLAR_BANK_FLOOR,
                default=self._get_current(
                    CONF_HVAC_SOLAR_BANK_FLOOR, DEFAULT_HVAC_SOLAR_BANK_FLOOR,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=65, max=80, step=1,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v4.5.10: Solar window hours (when HVAC watches for solar conditions).
            vol.Optional(
                CONF_HVAC_COVER_SOLAR_START_HOUR,
                default=self._get_current(
                    CONF_HVAC_COVER_SOLAR_START_HOUR, DEFAULT_HVAC_COVER_SOLAR_START_HOUR,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=6, max=14, step=1,
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_HVAC_COVER_SOLAR_END_HOUR,
                default=self._get_current(
                    CONF_HVAC_COVER_SOLAR_END_HOUR, DEFAULT_HVAC_COVER_SOLAR_END_HOUR,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=14, max=20, step=1,
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v4.5.10: Solar banking battery threshold.
            vol.Optional(
                CONF_HVAC_SOLAR_BANK_SOC_MIN,
                default=self._get_current(
                    CONF_HVAC_SOLAR_BANK_SOC_MIN, DEFAULT_HVAC_SOLAR_BANK_SOC_MIN,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=80, max=100, step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v5.7.1 — Energy Saver Pre-Cool master enable (also exposed as
            # EC sub-switch "Energy Saver Pre-Cool"). Default ON. Runtime
            # toggle is the ECEnergyPreCoolSwitch on the EC device card; this
            # field only seeds the initial state at install. Operator-tunable
            # offset + scope live as separate EC entities (Number + Select);
            # the install schema only carries the enable flag.
            vol.Optional(
                CONF_ENERGY_PRECOOL_ENABLED,
                default=self._get_current(
                    CONF_ENERGY_PRECOOL_ENABLED, DEFAULT_ENERGY_PRECOOL_ENABLED,
                ),
            ): selector.BooleanSelector(),
            # HC Pre-Conditioning master enable (D1, parent gate for all
            # pre-conditioning branches). Default ON. Runtime toggle is
            # the HVACPreConditioningSwitch on the HC device card; this
            # field only seeds the initial state at install.
            vol.Optional(
                CONF_HVAC_PRE_CONDITIONING_ENABLED,
                default=self._get_current(
                    CONF_HVAC_PRE_CONDITIONING_ENABLED,
                    DEFAULT_HVAC_PRE_CONDITIONING_ENABLED,
                ),
            ): selector.BooleanSelector(),
            # v4.5.10: Pre-cool / pre-heat forecast triggers.
            vol.Optional(
                CONF_HVAC_PRECOOL_FORECAST_HIGH,
                default=self._get_current(
                    CONF_HVAC_PRECOOL_FORECAST_HIGH, DEFAULT_HVAC_PRECOOL_FORECAST_HIGH,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=80, max=100, step=1,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_HVAC_PREHEAT_FORECAST_LOW,
                default=self._get_current(
                    CONF_HVAC_PREHEAT_FORECAST_LOW, DEFAULT_HVAC_PREHEAT_FORECAST_LOW,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=20, max=50, step=1,
                    unit_of_measurement="°F",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v4.0.15: Fan control toggle
            vol.Optional(
                CONF_HVAC_FAN_CONTROL_ENABLED,
                default=self._get_current(CONF_HVAC_FAN_CONTROL_ENABLED, DEFAULT_FAN_CONTROL_ENABLED),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_HVAC_COVER_ENTITIES,
                default=self._get_current(CONF_HVAC_COVER_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="cover", multiple=True)
            ),
            # v3.9.0: Override arrester config
            vol.Optional(
                CONF_HVAC_ARRESTER_ENABLED,
                default=self._get_current(CONF_HVAC_ARRESTER_ENABLED, DEFAULT_ARRESTER_ENABLED),
            ): selector.BooleanSelector(),
            # CARRIER-STALE-POLL-REFRESH-1 (2026-09-09) options-flow toggle.
            # True (default) = age-stale + SPAN blind-corroboration required
            # to trigger a bounded ha_carrier reload (avoids reloading a
            # legitimately quiet-idle zone). False = age alone qualifies.
            # Kill-switch for the whole feature lives on the cooldown module
            # constant (CONF_HVAC_CARRIER_RELOAD_COOLDOWN_S == 0 disables).
            vol.Optional(
                CONF_HVAC_CARRIER_STALE_REQUIRE_BLIND_CORROBORATION,
                default=self._get_current(
                    CONF_HVAC_CARRIER_STALE_REQUIRE_BLIND_CORROBORATION,
                    DEFAULT_HVAC_CARRIER_STALE_REQUIRE_BLIND_CORROBORATION,
                ),
            ): selector.BooleanSelector(),
            # Arrester Operator-Immunity (2026-08-06). Persons whose
            # manual thermostat holds are IMMUNE to arrester compromise/
            # revert/AC-ramp shaving. Empty = fallback to the first
            # tracked person (typically the operator). Mirror of
            # CONF_NM_SECURITY_ACK_PERSONS pattern (persons selector,
            # multiple=True). Guests / kids / physical dial holds
            # continue to be governed normally.
            vol.Optional(
                CONF_HVAC_ARRESTER_IMMUNE_PERSONS,
                default=self._get_current(
                    CONF_HVAC_ARRESTER_IMMUNE_PERSONS, [],
                ),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="person", multiple=True,
                )
            ),
            # v3.17.9: AC Reset toggle
            vol.Optional(
                CONF_HVAC_AC_RESET_ENABLED,
                default=self._get_current(CONF_HVAC_AC_RESET_ENABLED, DEFAULT_AC_RESET_ENABLED),
            ): selector.BooleanSelector(),
            # F17.b fix-up (2026-08-22): AC-RAMP night window HH:MM
            # pair. Rung 2 — per-deployment structure. Wraps at
            # midnight (start > end means the window crosses over).
            # Equal start/end = "no night window" (always day). Text
            # box rather than a time selector: the runtime helper
            # `_is_night_now` parses HH:MM strings; a time-picker
            # would add a round-trip conversion for no functional
            # gain. Validated at the form boundary above
            # (`_hhmm_re.match`); the setter (`set_night_start_hhmm`)
            # is also called on the CM options-apply path via
            # `_HVAC_TUNABLE_SETTER_METHOD` per F16.
            vol.Optional(
                CONF_HVAC_AC_NIGHT_START_HHMM,
                default=self._get_current(
                    CONF_HVAC_AC_NIGHT_START_HHMM,
                    DEFAULT_HVAC_AC_NIGHT_START_HHMM,
                ),
            ): selector.TextSelector(
                selector.TextSelectorConfig(
                    type=selector.TextSelectorType.TEXT,
                )
            ),
            vol.Optional(
                CONF_HVAC_AC_NIGHT_END_HHMM,
                default=self._get_current(
                    CONF_HVAC_AC_NIGHT_END_HHMM,
                    DEFAULT_HVAC_AC_NIGHT_END_HHMM,
                ),
            ): selector.TextSelector(
                selector.TextSelectorConfig(
                    type=selector.TextSelectorType.TEXT,
                )
            ),
            # HVAC-GOVERNED-EXCURSION-1 fix-up r5 (2026-08-21): Governed
            # v3.18.2: Zone sweep toggle
            vol.Optional(
                CONF_ZONE_VACANCY_SWEEP_ENABLED,
                default=self._get_current(CONF_ZONE_VACANCY_SWEEP_ENABLED, True),
            ): selector.BooleanSelector(),
            # v3.18.6: Pre-arrival trigger sources
            vol.Optional(
                CONF_PRE_ARRIVAL_SOURCES,
                default=self._get_current(CONF_PRE_ARRIVAL_SOURCES, DEFAULT_PRE_ARRIVAL_SOURCES),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"label": "Geofence (Phone GPS)", "value": "geofence"},
                        {"label": "BLE (Bluetooth Proximity)", "value": "ble"},
                        {"label": "Camera Face Recognition", "value": "camera_face"},
                    ],
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            # HVAC W1/W2 finish D5 (M6, knob-52 precedent): the pre-arrival
            # window is on the form next to its trigger sources; the Number
            # entity `35 · Pre-Arrival Window (min)` stays as well.
            vol.Optional(
                CONF_HVAC_PRE_ARRIVAL_WINDOW_MINUTES,
                default=self._get_current(
                    CONF_HVAC_PRE_ARRIVAL_WINDOW_MINUTES,
                    DEFAULT_HVAC_PRE_ARRIVAL_WINDOW_MINUTES,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=HVAC_PRE_ARRIVAL_WINDOW_MINUTES_MIN,
                    max=HVAC_PRE_ARRIVAL_WINDOW_MINUTES_MAX,
                    step=HVAC_PRE_ARRIVAL_WINDOW_MINUTES_STEP,
                    unit_of_measurement="min",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # Presence-timer cluster — collapsed "Advanced — presence
            # timing (rarely change)" section. Holds the 4 presence-timer
            # knobs (vacancy delay, energy-saving vacancy delay, zone entry
            # dwell, max occupied time). Section contents are flattened
            # back to top-level entry.options on save (see flatten block
            # at the top of this step). Cross-field validation enforces
            # energy-saving vacancy delay <= normal vacancy delay.
            vol.Optional("presence_timing"): section(
                vol.Schema({
                    vol.Optional(
                        CONF_HVAC_VACANCY_GRACE_MINUTES,
                        default=self._get_current(
                            CONF_HVAC_VACANCY_GRACE_MINUTES,
                            DEFAULT_VACANCY_GRACE_MINUTES,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0, max=60, step=1,
                            unit_of_measurement="min",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_HVAC_VACANCY_GRACE_CONSTRAINED,
                        default=self._get_current(
                            CONF_HVAC_VACANCY_GRACE_CONSTRAINED,
                            DEFAULT_VACANCY_GRACE_CONSTRAINED,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0, max=60, step=1,
                            unit_of_measurement="min",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_HVAC_ZONE_ENTRY_DWELL,
                        default=self._get_current(
                            CONF_HVAC_ZONE_ENTRY_DWELL,
                            DEFAULT_ZONE_ENTRY_DWELL_MINUTES,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0, max=15, step=1,
                            unit_of_measurement="min",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    # v5.103.20 fix-up 2 (re-review A/B/C M2): knob 52 is
                    # visible on the form next to 47/48/49; the Number
                    # entity `52 · Return Window (min)` stays as well.
                    vol.Optional(
                        CONF_HVAC_RETURN_WINDOW_MINUTES,
                        default=self._get_current(
                            CONF_HVAC_RETURN_WINDOW_MINUTES,
                            DEFAULT_HVAC_RETURN_WINDOW_MINUTES,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0, max=HVAC_RETURN_WINDOW_MINUTES_MAX, step=1,
                            unit_of_measurement="min",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_HVAC_MAX_OCCUPANCY_HOURS,
                        default=self._get_current(
                            CONF_HVAC_MAX_OCCUPANCY_HOURS,
                            DEFAULT_MAX_OCCUPANCY_HOURS,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=1, max=24, step=1,
                            unit_of_measurement="h",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                }),
                {"collapsed": True},
            ),
            # v4.6.3 D10: Anomaly sensitivity
            vol.Optional(
                CONF_HVAC_ANOMALY_SENSITIVITY,
                default=self._get_current(
                    CONF_HVAC_ANOMALY_SENSITIVITY, DEFAULT_ANOMALY_SENSITIVITY
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "very_quiet", "label": "Very Quiet — only the loudest anomalies get flagged"},
                        {"value": "quiet", "label": "Quiet — fewer notifications, accepts more variability as normal"},
                        {"value": "normal", "label": "Normal — standard sensitivity, recommended for most homes"},
                        {"value": "sensitive", "label": "Sensitive — catches subtler anomalies, more notifications"},
                        {"value": "very_sensitive", "label": "Very Sensitive — flags small deviations; expect frequent advisories"},
                    ],
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
        }

        data_schema = vol.Schema(schema_dict)

        return self.async_show_form(
            step_id="coordinator_hvac_settings",
            data_schema=data_schema,
            errors=errors,
        )

    # =========================================================================
    # v4.7.4 D1/D2: HVAC Coordinator → Dynamic Preset (Surface 1)
    # Per-zone editing STRIPPED — all per-zone config now lives on Surface 2
    # (Zone Manager → zone → Dynamic Preset). Surface 1 shows house-wide only.
    # D2: 5 tunables wrapped in collapsed "Advanced (rarely change)" section.
    # =========================================================================

    async def async_step_hvac_dynamic_preset(self, user_input=None):
        """HVAC Coordinator → Configure → Dynamic Preset (Surface 1, v4.7.4 D1).

        Reachable via: CM entry → Configure → HVAC → Dynamic Preset.

        v4.7.4 D1: Per-zone fields REMOVED from this surface.
        Surface 1 now shows house-wide settings only:
          - CONF_DYNAMIC_PRESET_ENABLED (master enable toggle, visible by default)
          - "Advanced (rarely change)" section (collapsed by default):
              CONF_DYNAMIC_PRESET_DELTA_COOL_MAX, _MILD_MAX, _HOT_MAX,
              CONF_DYNAMIC_PRESET_DWELL_MINUTES, CONF_DYNAMIC_PRESET_HYSTERESIS_F

        Per-zone settings live under Zone Manager → [zone] → Dynamic Preset.

        v4.7.2 sync invariant (per-zone validation + prefixed keys) is DROPPED —
        no longer applicable since Surface 1 has no per-zone fields. The
        test_v472_dpm_storage_roundtrip_both_surfaces test and related sync tests
        are removed accordingly (documented in v4.7.4 plan §4 D1).
        """
        import voluptuous as vol
        from .domain_coordinators.energy_const import (
            CONF_DYNAMIC_PRESET_ENABLED,
            CONF_DYNAMIC_PRESET_DWELL_MINUTES,
            CONF_DYNAMIC_PRESET_HYSTERESIS_F,
            # v4.7.17.2: new operator-facing knobs
            CONF_DPM_COOL_DAY_RELAX_F,
            CONF_DPM_HOT_DAY_TIGHTEN_F,
            DEFAULT_DPM_COOL_DAY_RELAX_F,
            DEFAULT_DPM_HOT_DAY_TIGHTEN_F,
            # v4.7.18 D4: heat-wave relax-ceiling mode dropdown
            CONF_DPM_RELAX_CEILING_MODE,
            DEFAULT_DPM_RELAX_CEILING_MODE,
            DPM_RELAX_CEILING_MODES,
        )

        if user_input is not None:
            # v4.7.17.2: bucket-boundary CONFs removed from form; validation
            # block dropped (no cross-field check needed when there are no
            # boundary fields). New knobs are independent.
            _adv = user_input.get("advanced", user_input)

            # v4.7.18 D4: validate dropdown value server-side (HA SelectSelector
            # validates only on the FE — guard against direct API edits).
            _raw_mode = user_input.get(
                CONF_DPM_RELAX_CEILING_MODE, DEFAULT_DPM_RELAX_CEILING_MODE,
            )
            ceiling_mode = (
                _raw_mode if _raw_mode in DPM_RELAX_CEILING_MODES
                else DEFAULT_DPM_RELAX_CEILING_MODE
            )

            # Store house-wide CONFs in CM entry options.
            cm_update = {
                CONF_DYNAMIC_PRESET_ENABLED: bool(
                    user_input.get(CONF_DYNAMIC_PRESET_ENABLED, False)
                ),
                # v4.7.17.2: new operator knobs (visible-by-default).
                CONF_DPM_COOL_DAY_RELAX_F: float(
                    user_input.get(
                        CONF_DPM_COOL_DAY_RELAX_F,
                        DEFAULT_DPM_COOL_DAY_RELAX_F,
                    )
                ),
                CONF_DPM_HOT_DAY_TIGHTEN_F: float(
                    user_input.get(
                        CONF_DPM_HOT_DAY_TIGHTEN_F,
                        DEFAULT_DPM_HOT_DAY_TIGHTEN_F,
                    )
                ),
                # v4.7.18 D4: relax-ceiling mode (Skip relax on hot days).
                CONF_DPM_RELAX_CEILING_MODE: ceiling_mode,
                CONF_DYNAMIC_PRESET_DWELL_MINUTES: int(
                    _adv.get(CONF_DYNAMIC_PRESET_DWELL_MINUTES,
                             user_input.get(CONF_DYNAMIC_PRESET_DWELL_MINUTES, 60))
                ),
                CONF_DYNAMIC_PRESET_HYSTERESIS_F: float(
                    _adv.get(CONF_DYNAMIC_PRESET_HYSTERESIS_F,
                             user_input.get(CONF_DYNAMIC_PRESET_HYSTERESIS_F, 2.0))
                ),
            }
            _LOGGER.info(
                "DPM Surface 1 saved house-wide settings (enabled=%s, "
                "relax_f=%.1f, tighten_f=%.1f, relax_ceiling_mode=%s)",
                cm_update[CONF_DYNAMIC_PRESET_ENABLED],
                cm_update[CONF_DPM_COOL_DAY_RELAX_F],
                cm_update[CONF_DPM_HOT_DAY_TIGHTEN_F],
                cm_update[CONF_DPM_RELAX_CEILING_MODE],
            )
            self.hass.config_entries.async_update_entry(
                self._config_entry,
                options={**self._config_entry.options, **cm_update},
            )
            return self.async_create_entry(title="", data=self._config_entry.options)

        # Initial render.
        return self.async_show_form(
            step_id="hvac_dynamic_preset",
            data_schema=self._build_hvac_dynamic_preset_schema(None),
        )

    def _build_hvac_dynamic_preset_schema(self, current_data) -> "vol.Schema":
        """Build voluptuous schema for hvac_dynamic_preset (Surface 1, v4.7.4 D1/D2).

        v4.7.4 D1: House-wide only — NO per-zone fields.
        v4.7.4 D2: 5 tunables wrapped in collapsed "Advanced (rarely change)" section.
        v4.7.18 D4: New `relax_ceiling_mode` dropdown ("Skip relax on hot days") —
            5 options: auto / conservative_85 / moderate_90 / aggressive_95 / off.
        """
        import voluptuous as vol
        from homeassistant.data_entry_flow import section
        from .domain_coordinators.energy_const import (
            CONF_DYNAMIC_PRESET_ENABLED,
            CONF_DYNAMIC_PRESET_DWELL_MINUTES,
            CONF_DYNAMIC_PRESET_HYSTERESIS_F,
            # v4.7.17.2: new operator-facing knobs
            CONF_DPM_COOL_DAY_RELAX_F,
            CONF_DPM_HOT_DAY_TIGHTEN_F,
            DEFAULT_DPM_COOL_DAY_RELAX_F,
            DEFAULT_DPM_HOT_DAY_TIGHTEN_F,
            # v4.7.18 D4: heat-wave relax-ceiling mode dropdown
            CONF_DPM_RELAX_CEILING_MODE,
            DEFAULT_DPM_RELAX_CEILING_MODE,
            DPM_RELAX_CEILING_MODE_AUTO,
            DPM_RELAX_CEILING_MODE_CONSERVATIVE_85,
            DPM_RELAX_CEILING_MODE_MODERATE_90,
            DPM_RELAX_CEILING_MODE_AGGRESSIVE_95,
            DPM_RELAX_CEILING_MODE_OFF,
            DPM_RELAX_CEILING_MODES,
        )

        def _f_cm(key, default):
            if current_data and key in current_data:
                v = current_data[key]
            else:
                v = self._config_entry.options.get(key)
            return float(v) if v is not None else default

        def _b_cm(key, default):
            if current_data and key in current_data:
                v = current_data[key]
            else:
                v = self._config_entry.options.get(key)
            return bool(v) if v is not None else default

        def _s_cm(key, default):
            """v4.7.18 D4: string-typed fetch for the relax_ceiling_mode dropdown."""
            if current_data and key in current_data:
                v = current_data[key]
            else:
                v = self._config_entry.options.get(key)
            return str(v) if v is not None else default

        # v4.7.18 D4 + fix-up C-M2: relax-ceiling mode dropdown. Labels +
        # per-option descriptions both come verbatim from planning §3
        # ("Operator-approved labels + helper text — DO NOT paraphrase").
        # HA's SelectOptionDict only carries {label, value}; per-option
        # descriptions are concatenated into the label with an em-dash
        # separator (the URA-precedent path — no `translation_key` plumbing
        # exists elsewhere in this file). DPM_RELAX_CEILING_MODES tuple in
        # energy_const.py mirrors the 5 option values. Default `auto`.
        _ceiling_mode_options = [
            {
                "label": (
                    "Auto (recommended) — Self-tuning based on your local "
                    "climate history. Adjusts seasonally."
                ),
                "value": DPM_RELAX_CEILING_MODE_AUTO,
            },
            {
                "label": (
                    "Conservative — skip above 85°F — Tighter comfort margin."
                ),
                "value": DPM_RELAX_CEILING_MODE_CONSERVATIVE_85,
            },
            {
                "label": (
                    "Moderate — skip above 90°F — Sane fallback for most "
                    "climates."
                ),
                "value": DPM_RELAX_CEILING_MODE_MODERATE_90,
            },
            {
                "label": (
                    "Aggressive — skip above 95°F — More relaxation; accepts "
                    "heat-wave drift."
                ),
                "value": DPM_RELAX_CEILING_MODE_AGGRESSIVE_95,
            },
            {
                "label": (
                    "Off — no ceiling — Pure rolling-median behavior "
                    "(v4.7.17.2 default)."
                ),
                "value": DPM_RELAX_CEILING_MODE_OFF,
            },
        ]
        # Defensive: if entry.options holds a non-matching string (manual
        # edit / future migration drift), surface the default instead of
        # letting the dropdown's FE validator reject the render.
        _current_mode = _s_cm(
            CONF_DPM_RELAX_CEILING_MODE, DEFAULT_DPM_RELAX_CEILING_MODE,
        )
        if _current_mode not in DPM_RELAX_CEILING_MODES:
            _current_mode = DEFAULT_DPM_RELAX_CEILING_MODE

        # v4.7.17.2: Surface 1 now shows 3 visible fields by default
        # (master toggle + relax + tighten); Advanced collapsed section
        # holds {dwell, hysteresis} only. Bucket-boundary CONFs removed
        # from form per operator framing ("internal mechanics MUST NOT
        # be exposed as control knobs"); they remain in const for the
        # diagnostic classify_bucket() bucket-label sensor.
        # v4.7.18 D4 adds the `relax_ceiling_mode` dropdown adjacent to
        # the existing relax/tighten knobs (visible-by-default).
        return vol.Schema({
            vol.Optional(
                CONF_DYNAMIC_PRESET_ENABLED,
                default=_b_cm(CONF_DYNAMIC_PRESET_ENABLED, False),
            ): bool,
            vol.Optional(
                CONF_DPM_COOL_DAY_RELAX_F,
                default=_f_cm(CONF_DPM_COOL_DAY_RELAX_F, DEFAULT_DPM_COOL_DAY_RELAX_F),
            ): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=3.0)),
            vol.Optional(
                CONF_DPM_HOT_DAY_TIGHTEN_F,
                default=_f_cm(CONF_DPM_HOT_DAY_TIGHTEN_F, DEFAULT_DPM_HOT_DAY_TIGHTEN_F),
            ): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=3.0)),
            # v4.7.18 D4: "Skip relax on hot days" — named-bucket dropdown.
            vol.Optional(
                CONF_DPM_RELAX_CEILING_MODE,
                default=_current_mode,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_ceiling_mode_options,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            # v4.7.4 D2: "Advanced (rarely change)" section — collapsed by default.
            # v4.7.17.2: only dwell + hysteresis remain here.
            vol.Optional("advanced"): section(
                vol.Schema({
                    vol.Optional(
                        CONF_DYNAMIC_PRESET_DWELL_MINUTES,
                        default=int(_f_cm(CONF_DYNAMIC_PRESET_DWELL_MINUTES, 60)),
                    ): vol.All(vol.Coerce(int), vol.Range(min=15, max=240)),
                    vol.Optional(
                        CONF_DYNAMIC_PRESET_HYSTERESIS_F,
                        default=_f_cm(CONF_DYNAMIC_PRESET_HYSTERESIS_F, 2.0),
                    ): vol.All(vol.Coerce(float), vol.Range(min=0.5, max=5.0)),
                }),
                {"collapsed": True},
            ),
        })

    # v4.7.18 D2: `_validate_dynamic_preset_input` deleted.
    #
    # The shared helper validated per-zone bucket-cell ranges (cool/mild/hot/
    # extreme home_low/home_high pairs + sleep-below-floor checks). D1 of
    # this cycle stripped Surface 2's bucket cells (the runtime no longer
    # reads them — the median-driven mechanic supersedes operator-tuned
    # ranges). With no caller remaining in production code, the helper is
    # dead. Obsolete v4.7.2 / v4.7.4 AST tests that asserted its existence
    # or its call from Surface 2 have been removed alongside it. The
    # `customize_buckets` toggle and the inline `_buckets_raw`/`_sleep_raw`
    # extraction blocks were removed in D1.

    async def async_step_hvac_baseline_presets(self, user_input=None):
        """HVAC Coordinator → Configure → Baseline Presets (Seasonal).

        v4.7.3 D1: 24 numeric inputs (3 seasons × 4 presets × 2 dims).
        v4.7.4 D4: Restructured into 3 section blocks by season (Summer/Shoulder/Winter).
        Added "Reset all to defaults" option via _reset_all boolean field that routes
        to the hvac_baseline_presets_reset_confirm confirmation step.

        Sections:
          - Summer (Jun–Sep): home/sleep/away/vacation × cool_high + heat_low
          - Shoulder (Mar–May, Oct–Nov): same structure
          - Winter (Dec–Feb): same structure

        Reset: if user checks "_reset_all" and submits, navigate to reset_confirm step.
        """
        import voluptuous as vol
        from homeassistant.data_entry_flow import section
        from .domain_coordinators.hvac_const import (
            BASELINE_MIN_DEADBAND,
            CONF_HVAC_S10_ROLLOUT_ZONE_IDS,
            DEFAULT_HVAC_S10_ROLLOUT_ZONE_IDS,
            CONF_HVAC_BASELINE_SUMMER_HOME_COOL,
            CONF_HVAC_BASELINE_SUMMER_HOME_HEAT,
            CONF_HVAC_BASELINE_SUMMER_SLEEP_COOL,
            CONF_HVAC_BASELINE_SUMMER_SLEEP_HEAT,
            CONF_HVAC_BASELINE_SUMMER_AWAY_COOL,
            CONF_HVAC_BASELINE_SUMMER_AWAY_HEAT,
            CONF_HVAC_BASELINE_SUMMER_VACATION_COOL,
            CONF_HVAC_BASELINE_SUMMER_VACATION_HEAT,
            CONF_HVAC_BASELINE_SHOULDER_HOME_COOL,
            CONF_HVAC_BASELINE_SHOULDER_HOME_HEAT,
            CONF_HVAC_BASELINE_SHOULDER_SLEEP_COOL,
            CONF_HVAC_BASELINE_SHOULDER_SLEEP_HEAT,
            CONF_HVAC_BASELINE_SHOULDER_AWAY_COOL,
            CONF_HVAC_BASELINE_SHOULDER_AWAY_HEAT,
            CONF_HVAC_BASELINE_SHOULDER_VACATION_COOL,
            CONF_HVAC_BASELINE_SHOULDER_VACATION_HEAT,
            CONF_HVAC_BASELINE_WINTER_HOME_COOL,
            CONF_HVAC_BASELINE_WINTER_HOME_HEAT,
            CONF_HVAC_BASELINE_WINTER_SLEEP_COOL,
            CONF_HVAC_BASELINE_WINTER_SLEEP_HEAT,
            CONF_HVAC_BASELINE_WINTER_AWAY_COOL,
            CONF_HVAC_BASELINE_WINTER_AWAY_HEAT,
            CONF_HVAC_BASELINE_WINTER_VACATION_COOL,
            CONF_HVAC_BASELINE_WINTER_VACATION_HEAT,
            DEFAULT_HVAC_BASELINE_SUMMER_HOME_COOL,
            DEFAULT_HVAC_BASELINE_SUMMER_HOME_HEAT,
            DEFAULT_HVAC_BASELINE_SUMMER_SLEEP_COOL,
            DEFAULT_HVAC_BASELINE_SUMMER_SLEEP_HEAT,
            DEFAULT_HVAC_BASELINE_SUMMER_AWAY_COOL,
            DEFAULT_HVAC_BASELINE_SUMMER_AWAY_HEAT,
            DEFAULT_HVAC_BASELINE_SUMMER_VACATION_COOL,
            DEFAULT_HVAC_BASELINE_SUMMER_VACATION_HEAT,
            DEFAULT_HVAC_BASELINE_SHOULDER_HOME_COOL,
            DEFAULT_HVAC_BASELINE_SHOULDER_HOME_HEAT,
            DEFAULT_HVAC_BASELINE_SHOULDER_SLEEP_COOL,
            DEFAULT_HVAC_BASELINE_SHOULDER_SLEEP_HEAT,
            DEFAULT_HVAC_BASELINE_SHOULDER_AWAY_COOL,
            DEFAULT_HVAC_BASELINE_SHOULDER_AWAY_HEAT,
            DEFAULT_HVAC_BASELINE_SHOULDER_VACATION_COOL,
            DEFAULT_HVAC_BASELINE_SHOULDER_VACATION_HEAT,
            DEFAULT_HVAC_BASELINE_WINTER_HOME_COOL,
            DEFAULT_HVAC_BASELINE_WINTER_HOME_HEAT,
            DEFAULT_HVAC_BASELINE_WINTER_SLEEP_COOL,
            DEFAULT_HVAC_BASELINE_WINTER_SLEEP_HEAT,
            DEFAULT_HVAC_BASELINE_WINTER_AWAY_COOL,
            DEFAULT_HVAC_BASELINE_WINTER_AWAY_HEAT,
            DEFAULT_HVAC_BASELINE_WINTER_VACATION_COOL,
            DEFAULT_HVAC_BASELINE_WINTER_VACATION_HEAT,
        )

        # All 24 CONF keys grouped by season for validation + schema building
        _SUMMER_ROWS = [
            (CONF_HVAC_BASELINE_SUMMER_HOME_COOL, CONF_HVAC_BASELINE_SUMMER_HOME_HEAT,
             DEFAULT_HVAC_BASELINE_SUMMER_HOME_COOL, DEFAULT_HVAC_BASELINE_SUMMER_HOME_HEAT),
            (CONF_HVAC_BASELINE_SUMMER_SLEEP_COOL, CONF_HVAC_BASELINE_SUMMER_SLEEP_HEAT,
             DEFAULT_HVAC_BASELINE_SUMMER_SLEEP_COOL, DEFAULT_HVAC_BASELINE_SUMMER_SLEEP_HEAT),
            (CONF_HVAC_BASELINE_SUMMER_AWAY_COOL, CONF_HVAC_BASELINE_SUMMER_AWAY_HEAT,
             DEFAULT_HVAC_BASELINE_SUMMER_AWAY_COOL, DEFAULT_HVAC_BASELINE_SUMMER_AWAY_HEAT),
            (CONF_HVAC_BASELINE_SUMMER_VACATION_COOL, CONF_HVAC_BASELINE_SUMMER_VACATION_HEAT,
             DEFAULT_HVAC_BASELINE_SUMMER_VACATION_COOL, DEFAULT_HVAC_BASELINE_SUMMER_VACATION_HEAT),
        ]
        _SHOULDER_ROWS = [
            (CONF_HVAC_BASELINE_SHOULDER_HOME_COOL, CONF_HVAC_BASELINE_SHOULDER_HOME_HEAT,
             DEFAULT_HVAC_BASELINE_SHOULDER_HOME_COOL, DEFAULT_HVAC_BASELINE_SHOULDER_HOME_HEAT),
            (CONF_HVAC_BASELINE_SHOULDER_SLEEP_COOL, CONF_HVAC_BASELINE_SHOULDER_SLEEP_HEAT,
             DEFAULT_HVAC_BASELINE_SHOULDER_SLEEP_COOL, DEFAULT_HVAC_BASELINE_SHOULDER_SLEEP_HEAT),
            (CONF_HVAC_BASELINE_SHOULDER_AWAY_COOL, CONF_HVAC_BASELINE_SHOULDER_AWAY_HEAT,
             DEFAULT_HVAC_BASELINE_SHOULDER_AWAY_COOL, DEFAULT_HVAC_BASELINE_SHOULDER_AWAY_HEAT),
            (CONF_HVAC_BASELINE_SHOULDER_VACATION_COOL, CONF_HVAC_BASELINE_SHOULDER_VACATION_HEAT,
             DEFAULT_HVAC_BASELINE_SHOULDER_VACATION_COOL, DEFAULT_HVAC_BASELINE_SHOULDER_VACATION_HEAT),
        ]
        _WINTER_ROWS = [
            (CONF_HVAC_BASELINE_WINTER_HOME_COOL, CONF_HVAC_BASELINE_WINTER_HOME_HEAT,
             DEFAULT_HVAC_BASELINE_WINTER_HOME_COOL, DEFAULT_HVAC_BASELINE_WINTER_HOME_HEAT),
            (CONF_HVAC_BASELINE_WINTER_SLEEP_COOL, CONF_HVAC_BASELINE_WINTER_SLEEP_HEAT,
             DEFAULT_HVAC_BASELINE_WINTER_SLEEP_COOL, DEFAULT_HVAC_BASELINE_WINTER_SLEEP_HEAT),
            (CONF_HVAC_BASELINE_WINTER_AWAY_COOL, CONF_HVAC_BASELINE_WINTER_AWAY_HEAT,
             DEFAULT_HVAC_BASELINE_WINTER_AWAY_COOL, DEFAULT_HVAC_BASELINE_WINTER_AWAY_HEAT),
            (CONF_HVAC_BASELINE_WINTER_VACATION_COOL, CONF_HVAC_BASELINE_WINTER_VACATION_HEAT,
             DEFAULT_HVAC_BASELINE_WINTER_VACATION_COOL, DEFAULT_HVAC_BASELINE_WINTER_VACATION_HEAT),
        ]
        _ALL_ROWS = _SUMMER_ROWS + _SHOULDER_ROWS + _WINTER_ROWS

        errors: dict[str, str] = {}

        if user_input is not None:
            # D4: "Reset all to defaults" checkbox triggers confirmation step.
            if user_input.get("_reset_all", False):
                return await self.async_step_hvac_baseline_presets_reset_confirm()

            # Extract section contents (HA may nest or flatten them)
            _summer_vals = user_input.get("summer_section", user_input)
            _shoulder_vals = user_input.get("shoulder_section", user_input)
            _winter_vals = user_input.get("winter_section", user_input)

            # Build a flat lookup for validation (merge sections + top-level)
            _flat = {**user_input}
            for _src in (_summer_vals, _shoulder_vals, _winter_vals):
                if isinstance(_src, dict):
                    _flat.update(_src)

            # Validate deadband: each cool_high must exceed heat_low + BASELINE_MIN_DEADBAND
            for cool_key, heat_key, _cd, _hd in _ALL_ROWS:
                cool_val = float(_flat.get(cool_key, 77))
                heat_val = float(_flat.get(heat_key, 70))
                if cool_val - heat_val < BASELINE_MIN_DEADBAND:
                    errors["base"] = "baseline_preset_invalid_deadband"
                    break

            if not errors:
                # Save: merge flat values (section-extracted) into entry.options
                save_vals = {k: v for k, v in _flat.items()
                             if not k.startswith("_") and k not in ("summer_section", "shoulder_section", "winter_section")}
                # HVAC Batch C REV 5 F6: Custom Preset Ranges zones — a
                # sorted list of zone ids (empty = none; no "all" value).
                if CONF_HVAC_S10_ROLLOUT_ZONE_IDS in save_vals:
                    _raw_z = save_vals[CONF_HVAC_S10_ROLLOUT_ZONE_IDS] or []
                    if isinstance(_raw_z, str):
                        _raw_z = [_raw_z]
                    save_vals[CONF_HVAC_S10_ROLLOUT_ZONE_IDS] = sorted(
                        {str(z).strip() for z in _raw_z if str(z).strip()}
                    )
                _LOGGER.info(
                    "HVAC baseline presets saved (section layout) to CM entry.options",
                )
                return self.async_create_entry(
                    title="",
                    data={**self._config_entry.options, **save_vals},
                )

        # Build schema — 24 NumberSelector fields grouped into 3 season sections.
        _COOL_MIN = 65
        _COOL_MAX = 95
        _HEAT_MIN = 55
        _HEAT_MAX = 80

        def _row_schema(rows: list) -> vol.Schema:
            row_dict = {}
            for cool_key, heat_key, cool_default, heat_default in rows:
                row_dict[vol.Optional(
                    cool_key,
                    default=self._get_current(cool_key, cool_default),
                )] = selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=_COOL_MIN, max=_COOL_MAX, step=1,
                        unit_of_measurement="°F",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                )
                row_dict[vol.Optional(
                    heat_key,
                    default=self._get_current(heat_key, heat_default),
                )] = selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=_HEAT_MIN, max=_HEAT_MAX, step=1,
                        unit_of_measurement="°F",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                )
            return vol.Schema(row_dict)

        # HVAC Batch C REV 5 F6 (rung 2): zones Custom Preset Ranges may
        # edit. Options = the HVAC coordinator's discovered zones (plus any
        # stored id not currently discovered, so a save never drops it);
        # free text allowed so an id can be entered before discovery.
        _rollout_current = self._config_entry.options.get(
            CONF_HVAC_S10_ROLLOUT_ZONE_IDS, list(DEFAULT_HVAC_S10_ROLLOUT_ZONE_IDS),
        ) or []
        if isinstance(_rollout_current, str):
            _rollout_current = [_rollout_current]
        _zone_opts: dict[str, str] = {}
        try:
            _mgr = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            _hvac = _mgr.coordinators.get("hvac") if _mgr is not None else None
            _zones = getattr(getattr(_hvac, "zone_manager", None), "zones", {}) or {}
            for _zid, _z in _zones.items():
                _zone_opts[str(_zid)] = f"{getattr(_z, 'zone_name', _zid)} ({_zid})"
        except Exception:  # noqa: BLE001
            _zone_opts = {}
        for _zid in _rollout_current:
            _zone_opts.setdefault(str(_zid), str(_zid))

        data_schema = vol.Schema({
            vol.Optional(
                CONF_HVAC_S10_ROLLOUT_ZONE_IDS,
                default=list(_rollout_current),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": k, "label": v} for k, v in sorted(_zone_opts.items())
                    ],
                    multiple=True,
                    custom_value=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            # v4.7.4 D4: 3 season sections (collapsed: False — open by default so user sees all)
            vol.Optional("summer_section"): section(
                _row_schema(_SUMMER_ROWS), {"collapsed": False}
            ),
            vol.Optional("shoulder_section"): section(
                _row_schema(_SHOULDER_ROWS), {"collapsed": False}
            ),
            vol.Optional("winter_section"): section(
                _row_schema(_WINTER_ROWS), {"collapsed": False}
            ),
            # D4: "Reset all to defaults" trigger (unchecked by default)
            vol.Optional("_reset_all", default=False): bool,
        })

        return self.async_show_form(
            step_id="hvac_baseline_presets",
            data_schema=data_schema,
            errors=errors,
        )

    async def async_step_hvac_baseline_presets_reset_confirm(self, user_input=None):
        """Confirmation gate before resetting all 24 baseline CONFs to defaults.

        v4.7.4 D4: One-click destructive action is confirmation-gated.
        If user_input is None (initial render), show the confirmation form.
        If user confirms (submit with any input), clear all 24 CONFs and close.
        """
        if user_input is not None:
            # User confirmed — clear all 24 baseline CONFs from CM entry.options
            from .domain_coordinators.hvac_const import (
                CONF_HVAC_BASELINE_SUMMER_HOME_COOL,
                CONF_HVAC_BASELINE_SUMMER_HOME_HEAT,
                CONF_HVAC_BASELINE_SUMMER_SLEEP_COOL,
                CONF_HVAC_BASELINE_SUMMER_SLEEP_HEAT,
                CONF_HVAC_BASELINE_SUMMER_AWAY_COOL,
                CONF_HVAC_BASELINE_SUMMER_AWAY_HEAT,
                CONF_HVAC_BASELINE_SUMMER_VACATION_COOL,
                CONF_HVAC_BASELINE_SUMMER_VACATION_HEAT,
                CONF_HVAC_BASELINE_SHOULDER_HOME_COOL,
                CONF_HVAC_BASELINE_SHOULDER_HOME_HEAT,
                CONF_HVAC_BASELINE_SHOULDER_SLEEP_COOL,
                CONF_HVAC_BASELINE_SHOULDER_SLEEP_HEAT,
                CONF_HVAC_BASELINE_SHOULDER_AWAY_COOL,
                CONF_HVAC_BASELINE_SHOULDER_AWAY_HEAT,
                CONF_HVAC_BASELINE_SHOULDER_VACATION_COOL,
                CONF_HVAC_BASELINE_SHOULDER_VACATION_HEAT,
                CONF_HVAC_BASELINE_WINTER_HOME_COOL,
                CONF_HVAC_BASELINE_WINTER_HOME_HEAT,
                CONF_HVAC_BASELINE_WINTER_SLEEP_COOL,
                CONF_HVAC_BASELINE_WINTER_SLEEP_HEAT,
                CONF_HVAC_BASELINE_WINTER_AWAY_COOL,
                CONF_HVAC_BASELINE_WINTER_AWAY_HEAT,
                CONF_HVAC_BASELINE_WINTER_VACATION_COOL,
                CONF_HVAC_BASELINE_WINTER_VACATION_HEAT,
            )
            _BASELINE_CONFS = [
                CONF_HVAC_BASELINE_SUMMER_HOME_COOL, CONF_HVAC_BASELINE_SUMMER_HOME_HEAT,
                CONF_HVAC_BASELINE_SUMMER_SLEEP_COOL, CONF_HVAC_BASELINE_SUMMER_SLEEP_HEAT,
                CONF_HVAC_BASELINE_SUMMER_AWAY_COOL, CONF_HVAC_BASELINE_SUMMER_AWAY_HEAT,
                CONF_HVAC_BASELINE_SUMMER_VACATION_COOL, CONF_HVAC_BASELINE_SUMMER_VACATION_HEAT,
                CONF_HVAC_BASELINE_SHOULDER_HOME_COOL, CONF_HVAC_BASELINE_SHOULDER_HOME_HEAT,
                CONF_HVAC_BASELINE_SHOULDER_SLEEP_COOL, CONF_HVAC_BASELINE_SHOULDER_SLEEP_HEAT,
                CONF_HVAC_BASELINE_SHOULDER_AWAY_COOL, CONF_HVAC_BASELINE_SHOULDER_AWAY_HEAT,
                CONF_HVAC_BASELINE_SHOULDER_VACATION_COOL, CONF_HVAC_BASELINE_SHOULDER_VACATION_HEAT,
                CONF_HVAC_BASELINE_WINTER_HOME_COOL, CONF_HVAC_BASELINE_WINTER_HOME_HEAT,
                CONF_HVAC_BASELINE_WINTER_SLEEP_COOL, CONF_HVAC_BASELINE_WINTER_SLEEP_HEAT,
                CONF_HVAC_BASELINE_WINTER_AWAY_COOL, CONF_HVAC_BASELINE_WINTER_AWAY_HEAT,
                CONF_HVAC_BASELINE_WINTER_VACATION_COOL, CONF_HVAC_BASELINE_WINTER_VACATION_HEAT,
            ]
            new_opts = {k: v for k, v in self._config_entry.options.items()
                        if k not in _BASELINE_CONFS}
            _LOGGER.info(
                "HVAC baseline presets RESET to defaults — cleared %d CONFs",
                len(_BASELINE_CONFS),
            )
            self.hass.config_entries.async_update_entry(
                self._config_entry,
                options=new_opts,
            )
            return self.async_create_entry(title="", data=new_opts)

        # Initial render: show confirmation form (no fields — user just submits to confirm)
        import voluptuous as vol
        return self.async_show_form(
            step_id="hvac_baseline_presets_reset_confirm",
            data_schema=vol.Schema({}),
        )

    async def async_step_coordinator_security(self, user_input=None):
        """Configure Security Coordinator settings.

        v3.6.0-c3: Lock entities, garage doors, entry sensors, lights, cameras,
        alarm panel, auto-follow, lock check interval.
        """
        from .const import (
            CONF_SECURITY_LOCK_ENTITIES,
            CONF_SECURITY_GARAGE_ENTITIES,
            CONF_SECURITY_ENTRY_SENSORS,
            CONF_SECURITY_LIGHT_ENTITIES,
            CONF_SECURITY_CAMERA_ENTITIES,
            CONF_SECURITY_CAMERA_RECORDING,
            CONF_SECURITY_CAMERA_RECORD_DURATION,
            CONF_SECURITY_ALARM_PANEL,
            CONF_SECURITY_AUTO_FOLLOW,
            CONF_SECURITY_LOCK_CHECK_INTERVAL,
            CONF_SECURITY_LOCKOUT_ENTITIES,
            CONF_SECURITY_LOCKOUT_EXCLUDED_PERSONS,
            CONF_SECURITY_LOCKOUT_DISTANCE_SENSORS,
            CONF_SECURITY_LOCKOUT_APPROACH_ZONE,
            CONF_SECURITY_LOCK_SWEEP_EXCLUDE,
            CONF_SECURITY_AWAY_LOCK_ENTITIES,
            CONF_SECURITY_AWAY_LOCK_PERSONS,
            CONF_SECURITY_AUTO_OPEN_PERSONS,
            CONF_PERSON_IN_CAR_ENTITIES,
            CONF_GARAGE_CONFIRM_ENTITIES,
            CONF_GARAGE_OPEN_REQUIRED_SIGNALS,
            CONF_GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH,
            CONF_GARAGE_AUTO_OPEN_ACCEPTED_AT,
            CONF_GARAGE_SHUT_BY_TIME,
            DEFAULT_GARAGE_SHUT_BY_TIME,
            FORM_GARAGE_AUTO_OPEN_TURN_ON,
            FORM_GARAGE_SHUT_BY_CLEAR,
            GARAGE_HAND_SET_REQUIRED_SIGNALS,
            GARAGE_LEGACY_REQUIRED_SIGNALS,
            GARAGE_OPEN_DEFAULT_THRESHOLD,
            GARAGE_OPEN_REQUIRED_SIGNALS,
            GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH,
        )
        from .domain_coordinators.security_lock_regime import (
            lock_exclude_not_subset,
            lockout_overlap,
        )

        errors: dict[str, str] = {}
        garage_ctx = await _garage_one_step_context(self)
        picked_profiles = None
        if user_input is not None:
            # GARAGE-ONE-STEP-TURN-ON-1 D2.1: the collapsed "Garage: advanced"
            # section flattens back to the same top-level options.
            user_input, _present = _flatten_sections(user_input, [GARAGE_ADVANCED_SECTION])
            user_input = dict(user_input)
            # D2.2: an "<name>'s iPhone" pick writes that person's profile
            # `phone_trackers` through merge_profile_save + the People
            # step's validation; no pick writes nothing.
            picks = {lbl: user_input.pop(lbl, None) for lbl in garage_ctx["picks"]}
            # B-L2: a label rendered earlier but gone from the context now
            # (the person gained a phone meanwhile) never reaches the options.
            for lbl in set(getattr(self, "_garage_pick_labels", None) or ()) - set(picks):
                user_input.pop(lbl, None)
            picks = {lbl: v for lbl, v in picks.items()
                     if isinstance(v, str) and v and v != GARAGE_PHONE_PICK_NONE
                     and v in {o["value"] for o in garage_ctx["picks"][lbl]["options"]}}
            if picks:
                from .const import CONF_PERSON_PROFILES, PROFILE_PHONE_TRACKERS
                from .person_profiles import (
                    merge_profile_save, profiles_from_options, validate_profile,
                )
                profiles = profiles_from_options(self._config_entry.options)
                covers = user_input.get(
                    CONF_SECURITY_GARAGE_ENTITIES,
                    self._get_current(CONF_SECURITY_GARAGE_ENTITIES, []),
                ) or []
                for lbl, tracker in picks.items():
                    person = garage_ctx["picks"][lbl]["person"]
                    flat = self._people_validate_trackers({PROFILE_PHONE_TRACKERS: [tracker]})
                    merged = merge_profile_save(profiles.get(person) or {}, flat)
                    err = validate_profile(merged, garage_covers=covers)
                    if err:
                        errors["base"] = err
                        continue
                    profiles[person] = merged
                picked_profiles = {CONF_PERSON_PROFILES: profiles}
            # Garage completion B3: the TimeSelector cannot submit blank, so
            # an absent time keeps the stored one and the clear toggle
            # blanks it (no schedule).
            if user_input.pop(FORM_GARAGE_SHUT_BY_CLEAR, False):
                user_input[CONF_GARAGE_SHUT_BY_TIME] = DEFAULT_GARAGE_SHUT_BY_TIME
            # B1e: a stored legacy requirement (`camera_vehicle`) is dropped
            # on save; the form no longer offers it. Review D-L4: the form
            # no longer offers `exterior_vehicle` either (plan §9: camera
            # evidence in the minimum-signal rule is per house, on request,
            # set by hand); a hand-set value is KEPT across a form save.
            if CONF_GARAGE_OPEN_REQUIRED_SIGNALS in user_input:
                kept = [
                    s for s in (user_input.get(CONF_GARAGE_OPEN_REQUIRED_SIGNALS) or [])
                    if s not in GARAGE_LEGACY_REQUIRED_SIGNALS
                ]
                stored_req = self._get_current(CONF_GARAGE_OPEN_REQUIRED_SIGNALS, []) or []
                for s in stored_req:
                    if s in GARAGE_HAND_SET_REQUIRED_SIGNALS and s not in kept:
                        kept.append(s)
                user_input[CONF_GARAGE_OPEN_REQUIRED_SIGNALS] = kept
            # B2h / I0 (T12): the operator's turn-on action. Applied to the
            # calibrator HERE only (never from boot), and only AFTER the
            # form validates (reviews B-M3 / D-M1: no side effect before the
            # lock checks; the accepted instant is persisted in the same
            # save). A6: no calibrator = a form error, not a silent drop.
            turn_on = bool(user_input.pop(FORM_GARAGE_AUTO_OPEN_TURN_ON, False))
            # Training plan §5.6 / D4 (operator pick 6): allowlisting is the
            # opt-in. The save that adds the FIRST allowlisted person turns
            # auto-open on at the default; no second tap. The checkbox stays
            # for turning it back on after "Turn off".
            stored_ao = self._get_current(CONF_SECURITY_AUTO_OPEN_PERSONS, []) or []
            new_ao = (user_input.get(CONF_SECURITY_AUTO_OPEN_PERSONS) or []
                      if CONF_SECURITY_AUTO_OPEN_PERSONS in user_input else stored_ao)
            # Fix-up A-M2 / B-B1 / D-L5: the implicit opt-in NEVER blocks the
            # save. If it cannot apply now (decision not registered because
            # the doors arrive in this same submit, no calibrator, target 0)
            # the intent is recorded and register_decision retries it.
            implicit = bool(not stored_ao and new_ao and not turn_on)
            # Fix-up D-M2: the checkbox needs someone to open for; otherwise
            # the 7-day setup clock would run with nobody to measure.
            if turn_on and not new_ao:
                errors[FORM_GARAGE_AUTO_OPEN_TURN_ON] = "garage_turn_on_needs_person"
            turn_on_cal = None
            if turn_on:
                turn_on_cal = (getattr(getattr(self, "hass", None), "data", None) or {}).get(
                    DOMAIN, {}
                ).get("decision_calibrator")
                if turn_on_cal is None:
                    errors[FORM_GARAGE_AUTO_OPEN_TURN_ON] = "garage_turn_on_failed"
            # SC-LOCK-SWEEP-EXCLUDE-1 (review L3): run every check, report
            # every error together, save only when there are none.
            locks = user_input.get(CONF_SECURITY_LOCK_ENTITIES, [])
            exclude = user_input.get(CONF_SECURITY_LOCK_SWEEP_EXCLUDE, [])
            # GARAGE-REMOTE-LOCKOUT-SCHEDULE-1 §3.3: a lockout must never be
            # a sweep / lockdown lock.
            if lockout_overlap(
                locks, user_input.get(CONF_SECURITY_LOCKOUT_ENTITIES, []),
            ):
                errors[CONF_SECURITY_LOCKOUT_ENTITIES] = "lockout_overlaps_locks"
            # The exclude list is a subset of the lock list.
            if lock_exclude_not_subset(locks, exclude):
                errors[CONF_SECURITY_LOCK_SWEEP_EXCLUDE] = "exclude_not_in_locks"
            # An away-lock lock must be excluded, or the sweep would lock it
            # all the time.
            if lock_exclude_not_subset(
                exclude, user_input.get(CONF_SECURITY_AWAY_LOCK_ENTITIES, []),
            ):
                errors[CONF_SECURITY_AWAY_LOCK_ENTITIES] = "away_lock_not_excluded"
            if not errors and turn_on and turn_on_cal is not None:
                from homeassistant.util import dt as _dt_util
                now = _dt_util.utcnow()
                try:
                    ok = bool(turn_on_cal.accept_default(
                        "garage_open", GARAGE_OPEN_DEFAULT_THRESHOLD, now
                    ))
                except Exception:  # noqa: BLE001
                    ok = False
                if ok:
                    user_input[CONF_GARAGE_AUTO_OPEN_ACCEPTED_AT] = now.isoformat()
                else:
                    errors[FORM_GARAGE_AUTO_OPEN_TURN_ON] = "garage_turn_on_failed"
            if not errors and implicit:
                from homeassistant.util import dt as _dt_util
                now = _dt_util.utcnow()
                cal = (getattr(getattr(self, "hass", None), "data", None) or {}).get(
                    DOMAIN, {}
                ).get("decision_calibrator")
                ok = False
                if cal is not None:
                    try:
                        ok = bool(cal.accept_default(
                            "garage_open", GARAGE_OPEN_DEFAULT_THRESHOLD, now
                        ))
                    except Exception:  # noqa: BLE001
                        ok = False
                if not ok:
                    _LOGGER.info(
                        "Garage auto-open: first allowlisted person saved; the opt-in "
                        "will apply when garage_open registers"
                    )
                # The operator's intent is on record either way.
                user_input[CONF_GARAGE_AUTO_OPEN_ACCEPTED_AT] = now.isoformat()
            if not errors:
                return self.async_create_entry(
                    title="",
                    data={**self._config_entry.options, **user_input,
                          **(picked_profiles or {})},
                )

        garage_advanced = {
            vol.Optional(
                CONF_PERSON_IN_CAR_ENTITIES,
                default=self._get_current(CONF_PERSON_IN_CAR_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain=["binary_sensor", "sensor"], multiple=True
                )
            ),
            vol.Optional(
                CONF_GARAGE_CONFIRM_ENTITIES,
                default=self._get_current(CONF_GARAGE_CONFIRM_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
            ),
            vol.Optional(
                CONF_GARAGE_OPEN_REQUIRED_SIGNALS,
                # B1e: a stored legacy name is not a valid option; the
                # rendered default drops it so Submit is not blocked. D-L4:
                # same for a hand-set `exterior_vehicle` (kept on save).
                default=[
                    s for s in self._get_current(
                        CONF_GARAGE_OPEN_REQUIRED_SIGNALS, list(GARAGE_OPEN_REQUIRED_SIGNALS)
                    ) if s not in GARAGE_LEGACY_REQUIRED_SIGNALS
                    and s not in GARAGE_HAND_SET_REQUIRED_SIGNALS
                ],
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=["in_car", "house_ble", "phone_gps"],
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
        }
        # B2h / I0 (T12), one-step plan §5 item 1: the turn-on tick renders
        # only when garage_open is "off" (the first allowlist save is the
        # opt-in otherwise). Unticked; the stored instant records the opt-in.
        if _garage_open_is_off(self):
            garage_advanced[vol.Optional(FORM_GARAGE_AUTO_OPEN_TURN_ON, default=False)] = (
                selector.BooleanSelector()
            )
        # Field order = render order: the lock fields sit together (operator
        # 2026-11-07), then the garage lockout fields.
        data_schema = vol.Schema({
            vol.Optional(
                CONF_SECURITY_LOCK_ENTITIES,
                default=self._get_current(CONF_SECURITY_LOCK_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="lock", multiple=True
                )
            ),
            vol.Optional(
                CONF_SECURITY_LOCK_SWEEP_EXCLUDE,
                default=self._get_current(CONF_SECURITY_LOCK_SWEEP_EXCLUDE, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="lock", multiple=True)
            ),
            vol.Optional(
                CONF_SECURITY_AWAY_LOCK_ENTITIES,
                default=self._get_current(CONF_SECURITY_AWAY_LOCK_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="lock", multiple=True)
            ),
            vol.Optional(
                CONF_SECURITY_AWAY_LOCK_PERSONS,
                default=self._get_current(CONF_SECURITY_AWAY_LOCK_PERSONS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="person", multiple=True)
            ),
            # GARAGE-REMOTE-LOCKOUT-SCHEDULE-1 (rung 2): garage lock regime.
            vol.Optional(
                CONF_SECURITY_LOCKOUT_ENTITIES,
                default=self._get_current(CONF_SECURITY_LOCKOUT_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="lock", multiple=True)
            ),
            vol.Optional(
                CONF_SECURITY_LOCKOUT_EXCLUDED_PERSONS,
                default=self._get_current(CONF_SECURITY_LOCKOUT_EXCLUDED_PERSONS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="person", multiple=True)
            ),
            vol.Optional(
                CONF_SECURITY_LOCKOUT_DISTANCE_SENSORS,
                default=self._get_current(CONF_SECURITY_LOCKOUT_DISTANCE_SENSORS, []),
            ): selector.EntitySelector(
                # Only HA proximity distance sensors (operator 2026-11-07).
                # `filter` is the current shape (HA helpers/selector.py
                # ENTITY_FILTER_SELECTOR_CONFIG_SCHEMA; the top-level
                # integration/device_class keys are the frozen legacy form).
                # A plain dict == selector.EntityFilterSelectorConfig (a
                # TypedDict) at runtime. The selector validates format and
                # top-level domain only, so a stored value outside the
                # filter stays valid.
                selector.EntitySelectorConfig(
                    multiple=True,
                    filter={
                        "integration": "proximity",
                        "domain": "sensor",
                        "device_class": "distance",
                    },
                )
            ),
            vol.Optional(
                CONF_SECURITY_LOCKOUT_APPROACH_ZONE,
                description={"suggested_value": self._get_current(
                    CONF_SECURITY_LOCKOUT_APPROACH_ZONE
                )},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="zone")
            ),
            vol.Optional(
                CONF_SECURITY_GARAGE_ENTITIES,
                default=self._get_current(CONF_SECURITY_GARAGE_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="cover",
                    device_class=["garage"],
                    multiple=True,
                )
            ),
            # GARAGE-ARRIVE-DEPART-AUTO-1 D4 (rung 2).
            vol.Optional(
                CONF_SECURITY_AUTO_OPEN_PERSONS,
                default=self._get_current(CONF_SECURITY_AUTO_OPEN_PERSONS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="person", multiple=True)
            ),
            # GARAGE-ONE-STEP-TURN-ON-1 D2.1: the hand-set garage inputs sit
            # in a collapsed section (URA derives them; these override).
            vol.Optional(GARAGE_ADVANCED_SECTION): _ha_section(
                vol.Schema(garage_advanced), {"collapsed": True}),
            # B3 (rung 3 knob, also on time.ura_garage_shut_by_time):
            # suggested_value only, so an untouched field keeps the stored
            # time and the clear toggle blanks it.
            vol.Optional(
                CONF_GARAGE_SHUT_BY_TIME,
                description=(
                    {"suggested_value": self._get_current(CONF_GARAGE_SHUT_BY_TIME)}
                    if self._get_current(CONF_GARAGE_SHUT_BY_TIME) else None
                ),
            ): selector.TimeSelector(),
            vol.Optional(FORM_GARAGE_SHUT_BY_CLEAR, default=False):
                selector.BooleanSelector(),
            vol.Optional(
                CONF_GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH,
                default=self._get_current(
                    CONF_GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH,
                    GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=30, step=0.5, mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_SECURITY_ENTRY_SENSORS,
                default=self._get_current(CONF_SECURITY_ENTRY_SENSORS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="binary_sensor",
                    device_class=["door", "window", "opening"],
                    multiple=True,
                )
            ),
            vol.Optional(
                CONF_SECURITY_LIGHT_ENTITIES,
                default=self._get_current(CONF_SECURITY_LIGHT_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="light", multiple=True
                )
            ),
            vol.Optional(
                CONF_SECURITY_CAMERA_ENTITIES,
                default=self._get_current(CONF_SECURITY_CAMERA_ENTITIES, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="camera", multiple=True
                )
            ),
            vol.Optional(
                CONF_SECURITY_CAMERA_RECORDING,
                default=self._get_current(CONF_SECURITY_CAMERA_RECORDING, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_SECURITY_CAMERA_RECORD_DURATION,
                default=self._get_current(CONF_SECURITY_CAMERA_RECORD_DURATION, 30),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=10, max=300, step=10, unit_of_measurement="seconds",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_SECURITY_ALARM_PANEL,
                description={"suggested_value": self._get_current(
                    CONF_SECURITY_ALARM_PANEL
                )},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="alarm_control_panel"
                )
            ),
            vol.Optional(
                CONF_SECURITY_AUTO_FOLLOW,
                default=self._get_current(CONF_SECURITY_AUTO_FOLLOW, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_SECURITY_LOCK_CHECK_INTERVAL,
                default=self._get_current(CONF_SECURITY_LOCK_CHECK_INTERVAL, 30),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=5, max=120, step=5, unit_of_measurement="minutes",
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            # v4.6.3 D10: Anomaly sensitivity
            vol.Optional(
                CONF_SECURITY_ANOMALY_SENSITIVITY,
                default=self._get_current(
                    CONF_SECURITY_ANOMALY_SENSITIVITY, DEFAULT_ANOMALY_SENSITIVITY
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "very_quiet", "label": "Very Quiet — only the loudest anomalies get flagged"},
                        {"value": "quiet", "label": "Quiet — fewer notifications, accepts more variability as normal"},
                        {"value": "normal", "label": "Normal — standard sensitivity, recommended for most homes"},
                        {"value": "sensitive", "label": "Sensitive — catches subtler anomalies, more notifications"},
                        {"value": "very_sensitive", "label": "Very Sensitive — flags small deviations; expect frequent advisories"},
                    ],
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
        })

        # D2.1: the "<name>'s iPhone" picks render ABOVE the allowlist (one
        # save ticks a person and picks their phone). No default and no
        # suggested value: an untouched pick binds nothing.
        try:
            self._garage_pick_labels = set(garage_ctx["picks"])  # B-L2
        except Exception:  # noqa: BLE001
            pass
        if garage_ctx["picks"]:
            items = list(data_schema.schema.items())
            pick_items = [
                (vol.Optional(lbl), selector.SelectSelector(selector.SelectSelectorConfig(
                    options=info["options"], mode=selector.SelectSelectorMode.DROPDOWN)))
                for lbl, info in garage_ctx["picks"].items()
            ]
            at = next((i for i, (k, _v) in enumerate(items)
                       if str(getattr(k, "schema", k)) == CONF_SECURITY_AUTO_OPEN_PERSONS),
                      len(items))
            data_schema = vol.Schema(dict(items[:at] + pick_items + items[at:]))
        return self.async_show_form(
            step_id="coordinator_security",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={
                "garage_people_summary": (
                    "\n".join(garage_ctx["lines"]) if garage_ctx["lines"]
                    else "No resident with a phone found yet."
                ),
            },
        )

    async def async_step_coordinator_security_garage(self, user_input=None):
        """Garage completion B1b (rung 2): approach cameras per garage door.

        One camera multi-select per configured garage door, keyed by the
        door's own name (HA cannot translate a dynamic key; the
        people_rooms_music precedent). Saved as
        ``CONF_GARAGE_APPROACH_CAMERAS = {door_entity_id: [camera.*]}``.
        Any designated camera counts at runtime except a room camera (INV-C1,
        relaxed 2026-12-21): a room's camera or its sibling is dropped with a
        warning by the GarageAutoController, never here.
        """
        from .const import (
            CONF_GARAGE_APPROACH_CAMERAS,
            CONF_GARAGE_CAR_CAMERAS,
            CONF_SECURITY_GARAGE_ENTITIES,
        )

        doors = list(self._get_current(CONF_SECURITY_GARAGE_ENTITIES, []) or [])
        by_label: dict[str, str] = {}
        for door in doors:
            st = self.hass.states.get(door) if getattr(self, "hass", None) else None
            name = str(((getattr(st, "attributes", None) or {}).get("friendly_name")) or door)
            label, n = name, 2
            while label in by_label:
                label, n = f"{name} ({n})", n + 1
            by_label[label] = door
        if user_input is not None:
            picks = {}
            for label, door in by_label.items():
                cams = user_input.get(label) or []
                if isinstance(cams, str):
                    cams = [cams]
                cams = [c for c in cams if isinstance(c, str) and c]
                if cams:
                    picks[door] = cams
            # Car-count failsafe (operator 2026-12-21, "Add as failsafe"):
            # the per-door inside-garage car cameras override. Empty = URA
            # derives them (garage_car_cameras.derive_car_cameras); a filled
            # field wins verbatim. No door filled = no key written at all.
            car_picks = {}
            for label, door in by_label.items():
                cams = user_input.get(_garage_car_label(label)) or []
                if isinstance(cams, str):
                    cams = [cams]
                cams = [c for c in cams if isinstance(c, str) and c]
                if cams:
                    car_picks[door] = cams
            data = {**self._config_entry.options, CONF_GARAGE_APPROACH_CAMERAS: picks}
            data.pop(CONF_GARAGE_CAR_CAMERAS, None)
            if car_picks:
                data[CONF_GARAGE_CAR_CAMERAS] = car_picks
            return self.async_create_entry(title="", data=data)
        cur = self._get_current(CONF_GARAGE_APPROACH_CAMERAS, {}) or {}
        if not isinstance(cur, dict):
            cur = {}
        cur_car = self._get_current(CONF_GARAGE_CAR_CAMERAS, {}) or {}
        if not isinstance(cur_car, dict):
            cur_car = {}
        fields = {}
        for label, door in by_label.items():
            fields[vol.Optional(label, default=list(cur.get(door) or []))] = (
                selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="camera", multiple=True)
                )
            )
            fields[vol.Optional(
                _garage_car_label(label), default=list(cur_car.get(door) or []),
            )] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain="camera", multiple=True)
            )
        return self.async_show_form(
            step_id="coordinator_security_garage",
            data_schema=vol.Schema(fields),
            description_placeholders={
                "no_doors": "" if doors else "No garage doors are configured yet (Security).",
                "car_derived": _garage_car_derived_line(self, by_label),
            },
        )

    async def async_step_coordinator_music_following(self, user_input=None):
        """Music Following settings (MUSIC-FOLLOWING-TRANSFER-REPAIR-1 §8).

        Two everyday choices on top; the numbers sit in the collapsed
        ``advanced`` section ("Fine tuning"). Every key applies in place
        (``_MF_LIVE_KEYS`` in __init__.py), so a save never reloads the CM.
        ``mf_min_confidence`` is retired (it gated on dwell arithmetic).
        """
        from .const import (
            CONF_MF_BONUS_JOINS,
            CONF_MF_COOLDOWN_SECONDS,
            CONF_MF_FOLLOW_MODE,
            CONF_MF_MIN_BLE_CONFIDENCE,
            CONF_MF_NIGHT_SUPPRESS_MODE,
            CONF_MF_PING_PONG_WINDOW,
            CONF_MF_POSITION_OFFSET,
            CONF_MF_RELEASE_DELAY,
            CONF_MF_SLEEP_SUPPRESS,
            CONF_MF_SOURCE_LOOKBACK_SECONDS,
            CONF_MF_STALE_TRANSITION_SECONDS,
            CONF_MF_VERIFY_DELAY,
            DEFAULT_MF_BONUS_JOINS,
            DEFAULT_MF_COOLDOWN_SECONDS,
            DEFAULT_MF_FOLLOW_MODE,
            DEFAULT_MF_MIN_BLE_CONFIDENCE,
            MF_BLE_CERTAINTIES,
            DEFAULT_MF_NIGHT_SUPPRESS_MODE,
            DEFAULT_MF_PING_PONG_WINDOW,
            DEFAULT_MF_POSITION_OFFSET,
            DEFAULT_MF_SLEEP_SUPPRESS,
            DEFAULT_MF_SOURCE_LOOKBACK_SECONDS,
            DEFAULT_MF_STALE_TRANSITION_SECONDS,
            DEFAULT_MF_UNJOIN_DELAY,
            DEFAULT_MF_VERIFY_DELAY,
        )

        if user_input is not None:
            flat, _present = _flatten_sections(user_input, (ADVANCED_SECTION,))
            return self.async_create_entry(
                title="",
                data={**self._config_entry.options, **flat},
            )

        def _num(key, default, lo, hi, step, unit):
            return {
                vol.Optional(key, default=self._get_current(key, default)):
                selector.NumberSelector(selector.NumberSelectorConfig(
                    min=lo, max=hi, step=step, unit_of_measurement=unit,
                    mode=selector.NumberSelectorMode.BOX,
                ))
            }

        fine: dict = {}
        fine.update(_num(CONF_MF_RELEASE_DELAY, DEFAULT_MF_UNJOIN_DELAY, 0, 30, 1, "s"))
        fine.update(_num(CONF_MF_COOLDOWN_SECONDS, DEFAULT_MF_COOLDOWN_SECONDS, 0, 60, 1, "s"))
        fine.update(_num(CONF_MF_PING_PONG_WINDOW, DEFAULT_MF_PING_PONG_WINDOW, 0, 300, 5, "s"))
        fine.update(_num(CONF_MF_VERIFY_DELAY, DEFAULT_MF_VERIFY_DELAY, 0, 30, 1, "s"))
        fine.update(_num(CONF_MF_SOURCE_LOOKBACK_SECONDS, DEFAULT_MF_SOURCE_LOOKBACK_SECONDS, 0, 600, 5, "s"))
        fine.update(_num(CONF_MF_STALE_TRANSITION_SECONDS, DEFAULT_MF_STALE_TRANSITION_SECONDS, 5, 120, 1, "s"))
        # The distance gate ("strict" + mf_high_confidence_distance) was
        # dropped by the operator 2026-11-14. A saved "strict" shows as Normal.
        _cert = self._get_current(CONF_MF_MIN_BLE_CONFIDENCE, DEFAULT_MF_MIN_BLE_CONFIDENCE)
        if _cert not in MF_BLE_CERTAINTIES:
            _cert = DEFAULT_MF_MIN_BLE_CONFIDENCE
        fine[vol.Optional(CONF_MF_MIN_BLE_CONFIDENCE, default=_cert)] = selector.SelectSelector(selector.SelectSelectorConfig(
            options=[
                {"value": "any", "label": "Any"},
                {"value": "normal", "label": "Normal (recommended)"},
            ],
            mode=selector.SelectSelectorMode.DROPDOWN,
        ))
        fine.update(_num(CONF_MF_POSITION_OFFSET, DEFAULT_MF_POSITION_OFFSET, 0, 10, 1, "s"))
        fine[vol.Optional(
            CONF_MF_BONUS_JOINS,
            default=self._get_current(CONF_MF_BONUS_JOINS, DEFAULT_MF_BONUS_JOINS),
        )] = selector.BooleanSelector()

        data_schema = vol.Schema({
            vol.Optional(
                CONF_MF_FOLLOW_MODE,
                default=self._get_current(CONF_MF_FOLLOW_MODE, DEFAULT_MF_FOLLOW_MODE),
            ): selector.SelectSelector(selector.SelectSelectorConfig(
                options=[
                    {"value": "move", "label": "Move music (recommended)"},
                    {"value": "extend", "label": "Play in both rooms"},
                ],
                mode=selector.SelectSelectorMode.LIST,
            )),
            vol.Optional(
                CONF_MF_SLEEP_SUPPRESS,
                default=self._get_current(CONF_MF_SLEEP_SUPPRESS, DEFAULT_MF_SLEEP_SUPPRESS),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_MF_NIGHT_SUPPRESS_MODE,
                default=self._get_current(
                    CONF_MF_NIGHT_SUPPRESS_MODE, DEFAULT_MF_NIGHT_SUPPRESS_MODE,
                ),
            ): selector.SelectSelector(selector.SelectSelectorConfig(
                options=[
                    {"value": "off", "label": "Follow as normal"},
                    {"value": "dwell_only", "label": "Only to your bedroom"},
                    {"value": "block_all", "label": "Do not follow"},
                ],
                mode=selector.SelectSelectorMode.LIST,
            )),
            vol.Optional(
                CONF_MUSIC_ANOMALY_SENSITIVITY,
                default=self._get_current(
                    CONF_MUSIC_ANOMALY_SENSITIVITY, DEFAULT_ANOMALY_SENSITIVITY
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "very_quiet", "label": "Very Quiet — only the loudest anomalies get flagged"},
                        {"value": "quiet", "label": "Quiet — fewer notifications, accepts more variability as normal"},
                        {"value": "normal", "label": "Normal — standard sensitivity, recommended for most homes"},
                        {"value": "sensitive", "label": "Sensitive — catches subtler anomalies, more notifications"},
                        {"value": "very_sensitive", "label": "Very Sensitive — flags small deviations; expect frequent advisories"},
                    ],
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            vol.Optional(ADVANCED_SECTION): _advanced_section(fine),
        })

        return self.async_show_form(
            step_id="coordinator_music_following",
            data_schema=data_schema,
        )

    # =========================================================================
    # v3.6.29: Notification Manager Config Flow Steps
    # =========================================================================

    async def async_step_coordinator_notifications(self, user_input=None):
        """Configure Notification Manager channels.

        v3.6.29: Enable/disable channels, set severity thresholds, configure
        channel-specific settings (service names, speaker lists, lights).
        """
        from .const import (
            CONF_NM_PUSHOVER_ENABLED, CONF_NM_PUSHOVER_SEVERITY, CONF_NM_PUSHOVER_SERVICE,
            CONF_NM_COMPANION_ENABLED, CONF_NM_COMPANION_SEVERITY,
            CONF_NM_WHATSAPP_ENABLED, CONF_NM_WHATSAPP_SEVERITY,
            CONF_NM_WHATSAPP_SENDER_ENTRY, NM_WHATSAPP_SENDER_DEFAULT,
            CONF_NM_IMESSAGE_ENABLED, CONF_NM_IMESSAGE_SEVERITY,
            CONF_NM_TTS_ENABLED, CONF_NM_TTS_SEVERITY, CONF_NM_TTS_SPEAKERS,
            CONF_NM_LIGHTS_ENABLED, CONF_NM_LIGHTS_SEVERITY, CONF_NM_ALERT_LIGHTS,
            DEFAULT_NM_PUSHOVER_SEVERITY, DEFAULT_NM_COMPANION_SEVERITY,
            DEFAULT_NM_WHATSAPP_SEVERITY, DEFAULT_NM_IMESSAGE_SEVERITY,
            DEFAULT_NM_TTS_SEVERITY, DEFAULT_NM_LIGHTS_SEVERITY,
        )

        if user_input is not None:
            # Store channel config and advance to persons step
            self._nm_pending = {**self._config_entry.options, **user_input}
            return await self.async_step_coordinator_notifications_persons()

        severity_options = [
            {"value": "LOW", "label": "Low"},
            {"value": "MEDIUM", "label": "Medium"},
            {"value": "HIGH", "label": "High"},
            {"value": "CRITICAL", "label": "Critical"},
        ]

        # NM alerts cycle 1 D6.5: an ABSENT enable key defaults to the NM's
        # derived value (companion True when a derived recipient has a phone
        # app), so a click-through save stores what the house already does.
        # A stored key is shown verbatim (INV-EXPLICIT).
        _nm = (self.hass.data.get(DOMAIN, {}) or {}).get("notification_manager")

        def _enabled_default(key: str, channel: str) -> bool:
            derived = False
            if _nm is not None and hasattr(_nm, "_channel_enabled"):
                try:
                    derived = bool(_nm._channel_enabled(channel))  # noqa: SLF001
                except Exception:  # noqa: BLE001
                    derived = False
            return self._get_current(key, derived)

        _fields: dict = {
            vol.Optional(
                CONF_NM_PUSHOVER_ENABLED,
                default=_enabled_default(CONF_NM_PUSHOVER_ENABLED, "pushover"),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NM_PUSHOVER_SEVERITY,
                default=self._get_current(CONF_NM_PUSHOVER_SEVERITY, DEFAULT_NM_PUSHOVER_SEVERITY),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=severity_options, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_NM_PUSHOVER_SERVICE,
                default=self._get_current(CONF_NM_PUSHOVER_SERVICE, "notify.pushover"),
            ): selector.TextSelector(),
            vol.Optional(
                CONF_NM_COMPANION_ENABLED,
                default=_enabled_default(CONF_NM_COMPANION_ENABLED, "companion"),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NM_COMPANION_SEVERITY,
                default=self._get_current(CONF_NM_COMPANION_SEVERITY, DEFAULT_NM_COMPANION_SEVERITY),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=severity_options, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_NM_WHATSAPP_ENABLED,
                default=_enabled_default(CONF_NM_WHATSAPP_ENABLED, "whatsapp"),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NM_WHATSAPP_SEVERITY,
                default=self._get_current(CONF_NM_WHATSAPP_SEVERITY, DEFAULT_NM_WHATSAPP_SEVERITY),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=severity_options, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
        }
        # NM-WHATSAPP-SECOND-LINE-SENDER-1 D1: the sending line, chosen by
        # wa_bridge config entry id from the registry (never by title).
        # Omitted when the install has no wa_bridge entries.
        _wa_entries = list(self.hass.config_entries.async_entries("wa_bridge"))
        if _wa_entries:
            _sender_options = [
                {"value": NM_WHATSAPP_SENDER_DEFAULT, "label": "Default (first bridge)"},
            ] + [
                {"value": e.entry_id, "label": e.title or e.entry_id}
                for e in _wa_entries
            ]
            _known = {o["value"] for o in _sender_options}
            _cur = self._get_current(
                CONF_NM_WHATSAPP_SENDER_ENTRY, NM_WHATSAPP_SENDER_DEFAULT,
            ) or NM_WHATSAPP_SENDER_DEFAULT
            if _cur not in _known:
                _cur = NM_WHATSAPP_SENDER_DEFAULT  # stored id no longer exists
            _fields[vol.Optional(
                CONF_NM_WHATSAPP_SENDER_ENTRY, default=_cur,
            )] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_sender_options,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
        _fields.update({
            vol.Optional(
                CONF_NM_IMESSAGE_ENABLED,
                default=_enabled_default(CONF_NM_IMESSAGE_ENABLED, "imessage"),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NM_IMESSAGE_SEVERITY,
                default=self._get_current(CONF_NM_IMESSAGE_SEVERITY, DEFAULT_NM_IMESSAGE_SEVERITY),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=severity_options, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_NM_TTS_ENABLED,
                default=_enabled_default(CONF_NM_TTS_ENABLED, "tts"),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NM_TTS_SEVERITY,
                default=self._get_current(CONF_NM_TTS_SEVERITY, DEFAULT_NM_TTS_SEVERITY),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=severity_options, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_NM_TTS_SPEAKERS,
                default=self._get_current(CONF_NM_TTS_SPEAKERS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="media_player", multiple=True)
            ),
            vol.Optional(
                CONF_NM_LIGHTS_ENABLED,
                default=_enabled_default(CONF_NM_LIGHTS_ENABLED, "lights"),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NM_LIGHTS_SEVERITY,
                default=self._get_current(CONF_NM_LIGHTS_SEVERITY, DEFAULT_NM_LIGHTS_SEVERITY),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=severity_options, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_NM_ALERT_LIGHTS,
                default=self._get_current(CONF_NM_ALERT_LIGHTS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="light", multiple=True)
            ),
        })
        data_schema = vol.Schema(_fields)

        return self.async_show_form(
            step_id="coordinator_notifications",
            data_schema=data_schema,
        )

    async def async_step_coordinator_notifications_persons(self, user_input=None):
        """Configure per-person notification settings.

        v3.6.29: Person entity, channel credentials, delivery preference, digest times.
        """
        from .const import (
            CONF_NM_PERSONS,
            CONF_NM_PERSON_ENTITY, CONF_NM_PERSON_PUSHOVER_KEY,
            CONF_NM_PERSON_PUSHOVER_DEVICE,
            CONF_NM_PERSON_COMPANION_SERVICE, CONF_NM_PERSON_WHATSAPP_PHONE,
            CONF_NM_PERSON_IMESSAGE_HANDLE,
            CONF_NM_PERSON_DELIVERY_PREF, CONF_NM_PERSON_DIGEST_MORNING,
            CONF_NM_PERSON_DIGEST_EVENING_ENABLED, CONF_NM_PERSON_DIGEST_EVENING,
            CONF_NM_PERSON_DIGEST_CHANNELS, NM_DIGEST_CHANNELS,
            NM_DELIVERY_IMMEDIATE, NM_DELIVERY_DIGEST, NM_DELIVERY_OFF,
            CONF_NM_PERSON_SAFE_WORD,
        )

        if user_input is not None:
            # Store as a single-person entry in the persons list
            pending = getattr(self, "_nm_pending", {**self._config_entry.options})
            persons = list(pending.get(CONF_NM_PERSONS, []))
            person_entry = {
                CONF_NM_PERSON_ENTITY: user_input.get(CONF_NM_PERSON_ENTITY, ""),
                CONF_NM_PERSON_PUSHOVER_KEY: user_input.get(CONF_NM_PERSON_PUSHOVER_KEY, ""),
                CONF_NM_PERSON_PUSHOVER_DEVICE: user_input.get(CONF_NM_PERSON_PUSHOVER_DEVICE, ""),
                CONF_NM_PERSON_COMPANION_SERVICE: user_input.get(CONF_NM_PERSON_COMPANION_SERVICE, ""),
                CONF_NM_PERSON_WHATSAPP_PHONE: user_input.get(CONF_NM_PERSON_WHATSAPP_PHONE, ""),
                CONF_NM_PERSON_IMESSAGE_HANDLE: user_input.get(CONF_NM_PERSON_IMESSAGE_HANDLE, ""),
                CONF_NM_PERSON_DELIVERY_PREF: user_input.get(CONF_NM_PERSON_DELIVERY_PREF, NM_DELIVERY_IMMEDIATE),
                CONF_NM_PERSON_DIGEST_MORNING: user_input.get(CONF_NM_PERSON_DIGEST_MORNING, "08:00"),
                CONF_NM_PERSON_DIGEST_EVENING_ENABLED: user_input.get(CONF_NM_PERSON_DIGEST_EVENING_ENABLED, False),
                CONF_NM_PERSON_DIGEST_EVENING: user_input.get(CONF_NM_PERSON_DIGEST_EVENING, "18:00"),
                CONF_NM_PERSON_DIGEST_CHANNELS: user_input.get(CONF_NM_PERSON_DIGEST_CHANNELS, []),
                # Notification Hygiene FIX 5(a): per-person safe word.
                # Empty → global CONF_NM_SAFE_WORD is used for this person.
                CONF_NM_PERSON_SAFE_WORD: user_input.get(CONF_NM_PERSON_SAFE_WORD, ""),
            }
            # Replace existing entry for same person or add new
            entity_id = person_entry[CONF_NM_PERSON_ENTITY]
            persons = [p for p in persons if p.get(CONF_NM_PERSON_ENTITY) != entity_id]
            persons.append(person_entry)
            self._nm_pending = {**pending, CONF_NM_PERSONS: persons}
            # Advance to quiet hours
            return await self.async_step_coordinator_notifications_quiet()

        delivery_options = [
            {"value": NM_DELIVERY_IMMEDIATE, "label": "Immediate"},
            {"value": NM_DELIVERY_DIGEST, "label": "Daily Digest"},
            {"value": NM_DELIVERY_OFF, "label": "Off"},
        ]

        # NM alerts cycle 1 D6.5: no saved recipients yet -> pre-fill the
        # registry-derived owner and the owner's phone notify service.
        _owner_entity = ""
        _owner_service = ""
        _stored = {**self._config_entry.data, **self._config_entry.options}
        if CONF_NM_PERSONS not in _stored:
            _nm = (self.hass.data.get(DOMAIN, {}) or {}).get("notification_manager")
            try:
                _derived = _nm.persons() if _nm is not None else []
            except Exception:  # noqa: BLE001
                _derived = []
            for _p in _derived:
                if _p.get("_life_safety_only"):
                    continue
                _owner_entity = _p.get(CONF_NM_PERSON_ENTITY, "") or ""
                _owner_service = _p.get(CONF_NM_PERSON_COMPANION_SERVICE, "") or ""
                break

        data_schema = vol.Schema({
            vol.Required(
                CONF_NM_PERSON_ENTITY,
                **({"default": _owner_entity} if _owner_entity else {}),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="person")
            ),
            vol.Optional(
                CONF_NM_PERSON_PUSHOVER_KEY,
                default="",
            ): selector.TextSelector(),
            vol.Optional(
                CONF_NM_PERSON_PUSHOVER_DEVICE,
                default="",
            ): selector.TextSelector(),
            vol.Optional(
                CONF_NM_PERSON_COMPANION_SERVICE,
                default=_owner_service,
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            ),
            vol.Optional(
                CONF_NM_PERSON_WHATSAPP_PHONE,
                default="",
            ): selector.TextSelector(),
            vol.Optional(
                CONF_NM_PERSON_IMESSAGE_HANDLE,
                default="",
            ): selector.TextSelector(),
            vol.Optional(
                CONF_NM_PERSON_DELIVERY_PREF,
                default=NM_DELIVERY_IMMEDIATE,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=delivery_options, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_NM_PERSON_DIGEST_MORNING,
                default="08:00",
            ): selector.TimeSelector(),
            vol.Optional(
                CONF_NM_PERSON_DIGEST_EVENING_ENABLED,
                default=False,
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NM_PERSON_DIGEST_EVENING,
                default="18:00",
            ): selector.TimeSelector(),
            vol.Optional(
                CONF_NM_PERSON_DIGEST_CHANNELS,
                default=[],
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(NM_DIGEST_CHANNELS),
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            # Notification Hygiene FIX 5(a): optional per-person safe word.
            # Password selector — value is not shown in UI on re-entry.
            # Empty falls back to CONF_NM_SAFE_WORD (global).
            vol.Optional(
                CONF_NM_PERSON_SAFE_WORD,
                default="",
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
        })

        return self.async_show_form(
            step_id="coordinator_notifications_persons",
            data_schema=data_schema,
        )

    async def async_step_coordinator_notifications_quiet(self, user_input=None):
        """Configure quiet hours settings.

        v3.6.29: House state toggle or manual time window.
        """
        from .const import (
            CONF_NM_QUIET_USE_HOUSE_STATE,
            CONF_NM_QUIET_MANUAL_START,
            CONF_NM_QUIET_MANUAL_END,
            CONF_NM_SAFE_WORD,
            CONF_NM_SILENCE_DURATION,
            DEFAULT_NM_SILENCE_DURATION,
            CONF_NM_SECURITY_ACK_PERSONS,
        )

        if user_input is not None:
            pending = getattr(self, "_nm_pending", {**self._config_entry.options})
            self._nm_pending = {**pending, **user_input}
            # Advance to cooldowns
            return await self.async_step_coordinator_notifications_cooldowns()

        data_schema = vol.Schema({
            vol.Optional(
                CONF_NM_QUIET_USE_HOUSE_STATE,
                default=self._get_current(CONF_NM_QUIET_USE_HOUSE_STATE, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NM_QUIET_MANUAL_START,
                default=self._get_current(CONF_NM_QUIET_MANUAL_START, "22:00"),
            ): selector.TimeSelector(),
            vol.Optional(
                CONF_NM_QUIET_MANUAL_END,
                default=self._get_current(CONF_NM_QUIET_MANUAL_END, "07:00"),
            ): selector.TimeSelector(),
            # NM-REPEAT-SCHEDULE-GENTLE-1 D6: the life-safety repeat
            # schedule select is retired (fixed gentle schedule). A stored
            # value rides through the save untouched: `pending` above starts
            # from the entry's options and this step merges into it.
            vol.Optional(
                CONF_NM_SAFE_WORD,
                default=self._get_current(CONF_NM_SAFE_WORD, ""),
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
            vol.Optional(
                CONF_NM_SILENCE_DURATION,
                default=self._get_current(CONF_NM_SILENCE_DURATION, DEFAULT_NM_SILENCE_DURATION),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=5, max=120, step=5, unit_of_measurement="min")
            ),
            # Notification Hygiene FIX 5(b): persons authorized to ack
            # security-family CRITICALs (intruder, exterior_person,
            # security_state_change, envoy_write_verification). Empty →
            # defaults to first tracked person (the operator).
            vol.Optional(
                CONF_NM_SECURITY_ACK_PERSONS,
                default=self._get_current(CONF_NM_SECURITY_ACK_PERSONS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="person", multiple=True)
            ),
        })

        return self.async_show_form(
            step_id="coordinator_notifications_quiet",
            data_schema=data_schema,
        )

    async def async_step_coordinator_notifications_cooldowns(self, user_input=None):
        """Configure per-hazard-type cooldown durations.

        v3.6.29: Minutes before re-evaluating after ack.
        """
        from .const import (
            CONF_NM_COOLDOWN_SMOKE, CONF_NM_COOLDOWN_CO,
            CONF_NM_COOLDOWN_FLOODING, CONF_NM_COOLDOWN_WATER_LEAK,
            CONF_NM_COOLDOWN_FREEZE, CONF_NM_COOLDOWN_INTRUSION,
            CONF_NM_COOLDOWN_DEFAULT,
            DEFAULT_NM_COOLDOWN_SMOKE, DEFAULT_NM_COOLDOWN_CO,
            DEFAULT_NM_COOLDOWN_FLOODING, DEFAULT_NM_COOLDOWN_WATER_LEAK,
            DEFAULT_NM_COOLDOWN_FREEZE, DEFAULT_NM_COOLDOWN_INTRUSION,
            DEFAULT_NM_COOLDOWN_DEFAULT,
        )

        if user_input is not None:
            # Final step — merge all accumulated NM config and save
            pending = getattr(self, "_nm_pending", {**self._config_entry.options})
            final_data = {**pending, **user_input}
            return self.async_create_entry(
                title="",
                data=final_data,
            )

        cooldown_schema = {}
        for key, default in [
            (CONF_NM_COOLDOWN_SMOKE, DEFAULT_NM_COOLDOWN_SMOKE),
            (CONF_NM_COOLDOWN_CO, DEFAULT_NM_COOLDOWN_CO),
            (CONF_NM_COOLDOWN_FLOODING, DEFAULT_NM_COOLDOWN_FLOODING),
            (CONF_NM_COOLDOWN_WATER_LEAK, DEFAULT_NM_COOLDOWN_WATER_LEAK),
            (CONF_NM_COOLDOWN_FREEZE, DEFAULT_NM_COOLDOWN_FREEZE),
            (CONF_NM_COOLDOWN_INTRUSION, DEFAULT_NM_COOLDOWN_INTRUSION),
            (CONF_NM_COOLDOWN_DEFAULT, DEFAULT_NM_COOLDOWN_DEFAULT),
        ]:
            cooldown_schema[vol.Optional(
                key,
                default=self._get_current(key, default),
            )] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=60, step=1, unit_of_measurement="minutes",
                    mode=selector.NumberSelectorMode.BOX,
                )
            )

        return self.async_show_form(
            step_id="coordinator_notifications_cooldowns",
            data_schema=vol.Schema(cooldown_schema),
        )

    async def async_step_coordinator_notifications_volume(self, user_input=None):
        """NM Cycle A-2 — rung-2 knobs for Cycle-A noise reduction.

        Groups: A1 tripped-breaker window+route, A3 lock dedup, A4 humidity
        ladder + swing, A5 CO2/TVOC + discovery blocklist, A2 optimizer
        HIGH allowlist. Defaults sourced from `const.py` `DEFAULT_*`; behavior
        with no options set is byte-identical to v5.24.0.

        All keys are in `OPTIONS_RELOAD_SUPPRESS_KEYS` and `_NO_LIVE_ATTR_KEYS`;
        saving here does NOT trigger a CM reload. Consumers read via
        `nm_cycle_a_knob(...)`, cached process-wide; the update-listener
        flushes the cache before the next tick.
        """
        from .const import (
            CONF_TRIPPED_BREAKER_ZERO_WINDOW_S,
            DEFAULT_TRIPPED_BREAKER_ZERO_WINDOW_S,
            CONF_TRIPPED_BREAKER_ROUTE_NM,
            DEFAULT_TRIPPED_BREAKER_ROUTE_NM,
            CONF_LOCK_UNAVAILABLE_DEDUP_S,
            DEFAULT_LOCK_UNAVAILABLE_DEDUP_S,
            CONF_HUMIDITY_NORMAL_LOG_ONLY_PCT,
            DEFAULT_HUMIDITY_NORMAL_LOG_ONLY_PCT,
            CONF_HUMIDITY_NORMAL_MEDIUM_PCT,
            DEFAULT_HUMIDITY_NORMAL_MEDIUM_PCT,
            CONF_HUMIDITY_NORMAL_HIGH_PCT,
            DEFAULT_HUMIDITY_NORMAL_HIGH_PCT,
            CONF_HUMIDITY_SWING_DELTA_PCT,
            DEFAULT_HUMIDITY_SWING_DELTA_PCT,
            CONF_HUMIDITY_SWING_MIN_ABS_PCT,
            DEFAULT_HUMIDITY_SWING_MIN_ABS_PCT,
            CONF_CO2_LOG_ONLY_CEILING_PPM,
            DEFAULT_CO2_LOG_ONLY_CEILING_PPM,
            CONF_TVOC_ABSOLUTE_HIGH_PPB,
            DEFAULT_TVOC_ABSOLUTE_HIGH_PPB,
            CONF_TVOC_SUSTAINED_S,
            DEFAULT_TVOC_SUSTAINED_S,
            CONF_SAFETY_DISCOVERY_BLOCKLIST,
            DEFAULT_SAFETY_DISCOVERY_BLOCKLIST,
            CONF_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS,
            DEFAULT_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS,
            OPTIMIZER_DIMENSIONS_ALL,
            CONF_STUCK_SIGNAL_NM_ENABLED,
            DEFAULT_STUCK_SIGNAL_NM_ENABLED,
            CONF_STUCK_SENSOR_EXCLUSION_ENABLED,
            DEFAULT_STUCK_SENSOR_EXCLUSION_ENABLED,
            # D7 (2026-08-19): CONF_CHATTER_* fields REMOVED from this
            # notifications-volume step. Ship-first controls are surfaced
            # as device entities (Select on ENTRY_TYPE_INTEGRATION,
            # Numbers on ENTRY_TYPE_COORDINATOR_MANAGER). See
            # select.py::ChatterModeSelect + number.py::ChatterBurstKNumber
            # / ChatterTFloorNumber. The CONF keys remain in _NM_A2_KEYS
            # so a form-path edit would still land, but no form field
            # ships here — the device entities are the canonical surface.
        )

        # NM Cycle A-2 fix-up (A2, 2026-07-20): the humidity ladder must
        # remain monotonic (log_only <= medium <= high). A miskey (e.g.
        # medium=90, high=80) silently inverts the escalation logic in
        # safety.py. Enforce on save with a form re-render + errors dict.
        # NM Cycle A-2 fix-up (C-MED-1, 2026-07-20): drop any submitted
        # key whose value equals its DEFAULT_* (numeric-compared for
        # NumberSelector floats). This keeps unchanged fields OUT of the
        # persisted options so future const retunes reach deployments
        # (the "open form + save" gesture no longer freezes defaults).
        # Fields previously persisted then reset-to-default are REMOVED.
        _DEFAULTS = {
            CONF_TRIPPED_BREAKER_ZERO_WINDOW_S: DEFAULT_TRIPPED_BREAKER_ZERO_WINDOW_S,
            CONF_TRIPPED_BREAKER_ROUTE_NM: DEFAULT_TRIPPED_BREAKER_ROUTE_NM,
            CONF_LOCK_UNAVAILABLE_DEDUP_S: DEFAULT_LOCK_UNAVAILABLE_DEDUP_S,
            CONF_HUMIDITY_NORMAL_LOG_ONLY_PCT: DEFAULT_HUMIDITY_NORMAL_LOG_ONLY_PCT,
            CONF_HUMIDITY_NORMAL_MEDIUM_PCT: DEFAULT_HUMIDITY_NORMAL_MEDIUM_PCT,
            CONF_HUMIDITY_NORMAL_HIGH_PCT: DEFAULT_HUMIDITY_NORMAL_HIGH_PCT,
            CONF_HUMIDITY_SWING_DELTA_PCT: DEFAULT_HUMIDITY_SWING_DELTA_PCT,
            CONF_HUMIDITY_SWING_MIN_ABS_PCT: DEFAULT_HUMIDITY_SWING_MIN_ABS_PCT,
            CONF_CO2_LOG_ONLY_CEILING_PPM: DEFAULT_CO2_LOG_ONLY_CEILING_PPM,
            CONF_TVOC_ABSOLUTE_HIGH_PPB: DEFAULT_TVOC_ABSOLUTE_HIGH_PPB,
            CONF_TVOC_SUSTAINED_S: DEFAULT_TVOC_SUSTAINED_S,
            CONF_SAFETY_DISCOVERY_BLOCKLIST: list(DEFAULT_SAFETY_DISCOVERY_BLOCKLIST),
            CONF_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS:
                list(DEFAULT_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS),
            # Stuck-Signal Watchdog kill switch (v5.35.0).
            CONF_STUCK_SIGNAL_NM_ENABLED: DEFAULT_STUCK_SIGNAL_NM_ENABLED,
            # STUCK-SENSOR-1 D1 kill switch — dutycycle sensor exclusion.
            CONF_STUCK_SENSOR_EXCLUSION_ENABLED:
                DEFAULT_STUCK_SENSOR_EXCLUSION_ENABLED,
            # D7 (2026-08-19): CONF_CHATTER_* defaults REMOVED from
            # the drop-defaults map — no form fields ship in this
            # step. Device entities own the surface. Migration for
            # existing installs is implicit (Number/Select entities
            # read the merged options at startup).
        }

        def _equals_default(key, submitted):
            expected = _DEFAULTS[key]
            # Numeric compare handles NumberSelector's float(85.0) == int(85).
            if isinstance(expected, (int, float)) and not isinstance(expected, bool):
                try:
                    return float(submitted) == float(expected)
                except (TypeError, ValueError):
                    return False
            if isinstance(expected, (list, tuple)):
                # Order-independent compare for both allowlist + blocklist.
                try:
                    return sorted(submitted) == sorted(expected)
                except TypeError:
                    return list(submitted) == list(expected)
            return submitted == expected

        errors: dict[str, str] = {}
        if user_input is not None:
            # (a) Coerce allowlist to lowercased list[str] BEFORE the equality
            # check so persisted lowercase never re-persists after a reopen.
            raw_allow = user_input.get(CONF_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS)
            if isinstance(raw_allow, (list, tuple, set, frozenset)):
                user_input[CONF_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS] = [
                    str(x).lower() for x in raw_allow
                ]
            if user_input.get(CONF_SAFETY_DISCOVERY_BLOCKLIST) is None:
                user_input[CONF_SAFETY_DISCOVERY_BLOCKLIST] = []

            # (b) Humidity ladder monotonicity (A2 fix-up).
            def _hget(k):
                if k in user_input:
                    try:
                        return float(user_input[k])
                    except (TypeError, ValueError):
                        return None
                return float(_DEFAULTS[k])
            low = _hget(CONF_HUMIDITY_NORMAL_LOG_ONLY_PCT)
            med = _hget(CONF_HUMIDITY_NORMAL_MEDIUM_PCT)
            high = _hget(CONF_HUMIDITY_NORMAL_HIGH_PCT)
            if (low is not None and med is not None and high is not None
                    and not (low <= med <= high)):
                errors["base"] = "nm_a4_humidity_ladder_not_monotonic"

            if errors:
                # Re-render below with the submitted values re-defaulted.
                pass
            else:
                # (c) Drop keys whose value equals DEFAULT_*. This runs against
                # the (potentially normalized) `user_input`, so a re-opened form
                # saved untouched leaves the persisted-options gain at zero.
                new_opts = dict(self._config_entry.options)
                for key in _DEFAULTS:
                    if key in user_input and _equals_default(key, user_input[key]):
                        # Remove previously-persisted value that has been
                        # reset to default; do NOT re-persist.
                        new_opts.pop(key, None)
                    elif key in user_input:
                        new_opts[key] = user_input[key]
                return self.async_create_entry(title="", data=new_opts)

        allowlist_options = [
            {"value": v, "label": v} for v in OPTIMIZER_DIMENSIONS_ALL
        ]

        data_schema = vol.Schema({
            # --- A1: tripped-breaker ---
            vol.Optional(
                CONF_TRIPPED_BREAKER_ZERO_WINDOW_S,
                default=self._get_current(
                    CONF_TRIPPED_BREAKER_ZERO_WINDOW_S,
                    DEFAULT_TRIPPED_BREAKER_ZERO_WINDOW_S,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=7200, step=60,
                    unit_of_measurement="seconds",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_TRIPPED_BREAKER_ROUTE_NM,
                default=self._get_current(
                    CONF_TRIPPED_BREAKER_ROUTE_NM,
                    DEFAULT_TRIPPED_BREAKER_ROUTE_NM,
                ),
            ): selector.BooleanSelector(),
            # --- A3: lock dedup ---
            vol.Optional(
                CONF_LOCK_UNAVAILABLE_DEDUP_S,
                default=self._get_current(
                    CONF_LOCK_UNAVAILABLE_DEDUP_S,
                    DEFAULT_LOCK_UNAVAILABLE_DEDUP_S,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=604800, step=60,
                    unit_of_measurement="seconds",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # --- A4: humidity ladder + swing ---
            vol.Optional(
                CONF_HUMIDITY_NORMAL_LOG_ONLY_PCT,
                default=self._get_current(
                    CONF_HUMIDITY_NORMAL_LOG_ONLY_PCT,
                    DEFAULT_HUMIDITY_NORMAL_LOG_ONLY_PCT,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=200, step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_HUMIDITY_NORMAL_MEDIUM_PCT,
                default=self._get_current(
                    CONF_HUMIDITY_NORMAL_MEDIUM_PCT,
                    DEFAULT_HUMIDITY_NORMAL_MEDIUM_PCT,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=200, step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_HUMIDITY_NORMAL_HIGH_PCT,
                default=self._get_current(
                    CONF_HUMIDITY_NORMAL_HIGH_PCT,
                    DEFAULT_HUMIDITY_NORMAL_HIGH_PCT,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=200, step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_HUMIDITY_SWING_DELTA_PCT,
                default=self._get_current(
                    CONF_HUMIDITY_SWING_DELTA_PCT,
                    DEFAULT_HUMIDITY_SWING_DELTA_PCT,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=100, step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_HUMIDITY_SWING_MIN_ABS_PCT,
                default=self._get_current(
                    CONF_HUMIDITY_SWING_MIN_ABS_PCT,
                    DEFAULT_HUMIDITY_SWING_MIN_ABS_PCT,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=200, step=1,
                    unit_of_measurement="%",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            # --- A5: CO2 / TVOC / discovery blocklist ---
            vol.Optional(
                CONF_CO2_LOG_ONLY_CEILING_PPM,
                default=self._get_current(
                    CONF_CO2_LOG_ONLY_CEILING_PPM,
                    DEFAULT_CO2_LOG_ONLY_CEILING_PPM,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=10000, step=50,
                    unit_of_measurement="ppm",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_TVOC_ABSOLUTE_HIGH_PPB,
                default=self._get_current(
                    CONF_TVOC_ABSOLUTE_HIGH_PPB,
                    DEFAULT_TVOC_ABSOLUTE_HIGH_PPB,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=100000, step=50,
                    unit_of_measurement="ppb",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_TVOC_SUSTAINED_S,
                default=self._get_current(
                    CONF_TVOC_SUSTAINED_S,
                    DEFAULT_TVOC_SUSTAINED_S,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=86400, step=60,
                    unit_of_measurement="seconds",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_SAFETY_DISCOVERY_BLOCKLIST,
                default=list(self._get_current(
                    CONF_SAFETY_DISCOVERY_BLOCKLIST,
                    list(DEFAULT_SAFETY_DISCOVERY_BLOCKLIST),
                ) or []),
            ): selector.EntitySelector(
                # A3 fix-up (2026-07-20): safety discovery is not sensor-only
                # (breaker `binary_sensor`s, leak binaries, etc.) — accept both.
                selector.EntitySelectorConfig(
                    domain=["sensor", "binary_sensor"], multiple=True,
                )
            ),
            # --- A2: optimizer HIGH allowlist (empty by design) ---
            vol.Optional(
                CONF_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS,
                default=list(self._get_current(
                    CONF_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS,
                    list(DEFAULT_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS),
                ) or []),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=allowlist_options,
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            # --- Stuck-Signal Watchdog kill switch (v5.35.0) ---
            # Rung-2 knob per PLANNING_stuck_signal_watchdog.md: an
            # operator may want to silence stuck_signal NM emits during
            # a known-bad Frigate outage without a code push. Detection +
            # discount logic keeps running with this off; only NM is
            # suppressed.
            vol.Optional(
                CONF_STUCK_SIGNAL_NM_ENABLED,
                default=self._get_current(
                    CONF_STUCK_SIGNAL_NM_ENABLED,
                    DEFAULT_STUCK_SIGNAL_NM_ENABLED,
                ),
            ): selector.BooleanSelector(),
            # STUCK-SENSOR-1 D1 kill switch — dutycycle sensor exclusion.
            # Both stuck-signal knobs registered in _NM_A2_KEYS
            # (__init__.py) → no CM reload, no live-attr push;
            # cache-invalidate + nm_cycle_a_knob re-read (B-MED-2 fix-up).
            vol.Optional(
                CONF_STUCK_SENSOR_EXCLUSION_ENABLED,
                default=self._get_current(
                    CONF_STUCK_SENSOR_EXCLUSION_ENABLED,
                    DEFAULT_STUCK_SENSOR_EXCLUSION_ENABLED,
                ),
            ): selector.BooleanSelector(),
            # STEP D2 chatter client kill switch (rung 2 mirror).
            # AND-composed with rung-1 CHATTER_QUARANTINE_ENABLED via
            # RoomCoordinator._chatter_quarantine_enabled().
            # D7 (2026-08-19): CONF_CHATTER_* form fields MIGRATED OUT
            # of the notifications-volume step. Chatter controls live on
            # device entities now:
            #   * select.ura_chatter_mode       (integration device)
            #     — the single kill-switch UI (off/shadow/act). D7 fix-up
            #     B-MED-1/2 retired CONF_CHATTER_QUARANTINE_ENABLED — the
            #     Select's "off" option IS the kill switch now.
            #   * number.ura_chatter_burst_k    (CM device)
            #   * number.ura_chatter_t_floor    (CM device)
            # Values persist through the same CONF_ options keys — the
            # entities are the surfaced knobs, not a parallel source.
        })

        return self.async_show_form(
            step_id="coordinator_notifications_volume",
            data_schema=data_schema,
            errors=errors or None,
        )

    async def async_step_coordinator_notifications_routing(self, user_input=None):
        """NM Cycle C-2 (2026-07-22) — D1 routing UI + D2 life-safety extras.

        Authors the four Cycle-C CONF keys (routing matrix, hazard overrides,
        DND-bypass, mute-default duration) plus the D2 additive-only
        ``CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS`` knob. Mirrors the A-2 step's
        save-side contract (default-drop, options-clobber-safe merged
        writes, lowercase coercion, form re-render on validation error).

        All 5 keys are in ``_NO_LIVE_ATTR_KEYS`` + ``OPTIONS_RELOAD_SUPPRESS_KEYS``
        (via ``_NM_C_KEYS`` in ``__init__.py``); saving here does NOT
        trigger a CM reload. NM re-reads via ``_refresh_config`` +
        ``is_life_safety_hazard(...)`` reads via cached
        ``nm_cycle_a_knob`` (flushed by the CM update listener).

        The routing matrix / hazard-overrides / DND-bypass keys are
        persisted as dict/list shapes matching what the NM router already
        consumes (``notification_manager.py`` ``_route_for_recipient`` +
        ``_recipient_bypasses_dnd``). The per-person nested grid UX is
        deferred to a future cycle; this step's ObjectSelector surface
        lets the operator author the exact persisted shape (matches the
        service-YAML pattern for other object-shape options).
        """
        from .const import (
            CONF_NM_PERSON_ROUTING_MATRIX,
            CONF_NM_PERSON_HAZARD_OVERRIDES,
            CONF_NM_PERSON_DND_BYPASS_SEVERITIES,
            CONF_NM_MUTE_DEFAULT_DURATION_MINUTES,
            DEFAULT_NM_MUTE_DEFAULT_DURATION_MINUTES,
            CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS,
            DEFAULT_NM_EXTRA_LIFE_SAFETY_HAZARDS,
            NM_LIFE_SAFETY_HAZARDS,
            NM_CHANNELS_KNOWN,
        )
        from .domain_coordinators.safety import HazardType

        # D2 selector options: HazardType members NOT already in the base
        # rung-1 frozenset. Kill-switch: empty list = base only.
        extras_candidates = [
            {"value": t.value, "label": t.value}
            for t in HazardType
            if t.value not in NM_LIFE_SAFETY_HAZARDS
        ]

        # Cycle C valid severity vocabulary (mirrors the notifications step).
        _VALID_SEVERITIES = frozenset({"LOW", "MEDIUM", "HIGH", "CRITICAL"})
        _VALID_CHANNELS = frozenset(NM_CHANNELS_KNOWN)

        _DEFAULTS = {
            CONF_NM_PERSON_ROUTING_MATRIX: {},
            CONF_NM_PERSON_HAZARD_OVERRIDES: {},
            CONF_NM_PERSON_DND_BYPASS_SEVERITIES: {},
            CONF_NM_MUTE_DEFAULT_DURATION_MINUTES:
                DEFAULT_NM_MUTE_DEFAULT_DURATION_MINUTES,
            CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS:
                list(DEFAULT_NM_EXTRA_LIFE_SAFETY_HAZARDS),
        }

        def _canonical(value):
            """Order-independent canonical form for dict/list compare."""
            if isinstance(value, dict):
                return tuple(sorted(
                    (str(k), _canonical(v)) for k, v in value.items()
                ))
            if isinstance(value, (list, tuple, set, frozenset)):
                try:
                    return tuple(sorted(_canonical(v) for v in value))
                except TypeError:
                    return tuple(_canonical(v) for v in value)
            return value

        def _equals_default(key, submitted):
            expected = _DEFAULTS[key]
            if isinstance(expected, (int, float)) and not isinstance(expected, bool):
                try:
                    return float(submitted) == float(expected)
                except (TypeError, ValueError):
                    return False
            return _canonical(submitted) == _canonical(expected)

        def _coerce_matrix(m):
            """Lowercase channel + hazard tokens; uppercase severities (Bug Class #22).

            Persisted shape:
                {person_id: {SEVERITY: {channel: bool}}}
            Router reads SEVERITY as ``severity.name.upper()`` and channel
            names against ``NM_CHANNELS_KNOWN`` (lowercase).
            """
            if not isinstance(m, dict):
                return {}
            out: dict = {}
            for person, sev_map in m.items():
                if not isinstance(sev_map, dict):
                    continue
                out[str(person)] = {}
                for sev, ch_map in sev_map.items():
                    sev_key = str(sev).upper()
                    if not isinstance(ch_map, dict):
                        continue
                    out[str(person)][sev_key] = {
                        str(ch).lower(): bool(v) for ch, v in ch_map.items()
                    }
            return out

        def _coerce_overrides(o):
            """Shape: {person_id: {hazard_type: {SEVERITY: {channel: bool}}}}."""
            if not isinstance(o, dict):
                return {}
            out: dict = {}
            for person, hz_map in o.items():
                if not isinstance(hz_map, dict):
                    continue
                out[str(person)] = {}
                for hz, sev_map in hz_map.items():
                    hz_key = str(hz).lower()
                    if not isinstance(sev_map, dict):
                        continue
                    out[str(person)][hz_key] = {}
                    for sev, ch_map in sev_map.items():
                        sev_key = str(sev).upper()
                        if not isinstance(ch_map, dict):
                            continue
                        out[str(person)][hz_key][sev_key] = {
                            str(ch).lower(): bool(v) for ch, v in ch_map.items()
                        }
            return out

        def _coerce_dnd(d):
            """Shape: {person_id: [SEVERITY, ...]}."""
            if not isinstance(d, dict):
                return {}
            out: dict = {}
            for person, sev_list in d.items():
                if not isinstance(sev_list, (list, tuple, set, frozenset)):
                    continue
                out[str(person)] = sorted({
                    str(s).upper() for s in sev_list
                })
            return out

        errors: dict[str, str] = {}
        if user_input is not None:
            # Coerce all matrix keys BEFORE default-drop so a re-opened
            # form saved untouched leaves persisted-options gain at zero.
            raw_matrix = user_input.get(CONF_NM_PERSON_ROUTING_MATRIX) or {}
            raw_overrides = user_input.get(CONF_NM_PERSON_HAZARD_OVERRIDES) or {}
            raw_dnd = user_input.get(CONF_NM_PERSON_DND_BYPASS_SEVERITIES) or {}
            matrix = _coerce_matrix(raw_matrix)
            overrides = _coerce_overrides(raw_overrides)
            dnd = _coerce_dnd(raw_dnd)
            # C-2 fix-up A5: silent coercion-drops are hostile. If a
            # top-level per-person value was non-dict (matrix/overrides)
            # or non-list (dnd), the coerce funcs quietly drop the row.
            # Surface it as a validation error so the operator sees the
            # broken submission instead of a phantom-successful save.
            def _dropped_top_level(raw_dict: object, expect_dict_values: bool) -> bool:
                if not isinstance(raw_dict, dict):
                    return False
                for _v in raw_dict.values():
                    ok = isinstance(_v, dict) if expect_dict_values else isinstance(
                        _v, (list, tuple, set, frozenset)
                    )
                    if not ok:
                        return True
                return False
            if (
                _dropped_top_level(raw_matrix, expect_dict_values=True)
                or _dropped_top_level(raw_overrides, expect_dict_values=True)
                or _dropped_top_level(raw_dnd, expect_dict_values=False)
            ):
                errors["base"] = "nm_c2_coercion_dropped_row"

            # D2 extras: lowercase, dedup, allowlist coercion.
            raw_extras = user_input.get(CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS)
            if isinstance(raw_extras, (list, tuple, set, frozenset)):
                extras_lower = [str(x).lower() for x in raw_extras]
                # Vocabulary-authority guard (Cycle-B A-CRIT-1 sibling):
                # extras must be canonical HazardType tokens AND must NOT
                # be in the base rung-1 frozenset (additive-only).
                valid_extras_tokens = {
                    t.value for t in HazardType
                    if t.value not in NM_LIFE_SAFETY_HAZARDS
                }
                bad = [x for x in extras_lower if x not in valid_extras_tokens]
                if bad:
                    errors["base"] = "nm_c2_extras_unknown_hazard"
                extras_coerced = sorted(set(extras_lower))
            else:
                extras_coerced = list(DEFAULT_NM_EXTRA_LIFE_SAFETY_HAZARDS)

            # Matrix-row completeness: every configured (person, severity)
            # row must reference a known channel (mixed unknown keys
            # re-render). All-false rows are the legal "silent" case.
            for person, sev_map in matrix.items():
                for sev, ch_map in sev_map.items():
                    if sev not in _VALID_SEVERITIES:
                        errors["base"] = "nm_c2_matrix_unknown_severity"
                    for ch in ch_map:
                        if ch not in _VALID_CHANNELS:
                            # C-2 fix-up A7: rename from
                            # ``nm_c2_matrix_row_incomplete`` — the true
                            # cause is an unknown channel token, mirror
                            # the overrides error-key vocabulary.
                            errors["base"] = "nm_c2_matrix_unknown_channel"

            # Overrides: same channel-vocabulary guard.
            for person, hz_map in overrides.items():
                for hz, sev_map in hz_map.items():
                    for sev, ch_map in sev_map.items():
                        if sev not in _VALID_SEVERITIES:
                            errors["base"] = "nm_c2_overrides_unknown_severity"
                        for ch in ch_map:
                            if ch not in _VALID_CHANNELS:
                                errors["base"] = "nm_c2_overrides_unknown_channel"

            # DND-bypass: severities must be canonical.
            for person, sev_list in dnd.items():
                for sev in sev_list:
                    if sev not in _VALID_SEVERITIES:
                        errors["base"] = "nm_c2_dnd_unknown_severity"

            # Mute duration bounds guard.
            try:
                mute_val = int(
                    user_input.get(
                        CONF_NM_MUTE_DEFAULT_DURATION_MINUTES,
                        DEFAULT_NM_MUTE_DEFAULT_DURATION_MINUTES,
                    )
                )
                if mute_val < 0 or mute_val > 1440:
                    errors["base"] = "nm_c2_mute_duration_out_of_range"
            except (TypeError, ValueError):
                errors["base"] = "nm_c2_mute_duration_invalid"
                mute_val = int(DEFAULT_NM_MUTE_DEFAULT_DURATION_MINUTES)

            if not errors:
                # Options-clobber-safe merged write (v3.2.3.1 trap):
                # start from full options dict, mutate ONLY our keys.
                # Number-persistence no-clobber: the mute-duration
                # Number entity (NMMuteDefaultDurationNumber) writes the
                # same CONF key on its setter; we route through the same
                # merged-dict pattern so neither surface loses writes.
                new_opts = dict(self._config_entry.options)
                coerced = {
                    CONF_NM_PERSON_ROUTING_MATRIX: matrix,
                    CONF_NM_PERSON_HAZARD_OVERRIDES: overrides,
                    CONF_NM_PERSON_DND_BYPASS_SEVERITIES: dnd,
                    CONF_NM_MUTE_DEFAULT_DURATION_MINUTES: mute_val,
                    CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS: extras_coerced,
                }
                for key, val in coerced.items():
                    if _equals_default(key, val):
                        new_opts.pop(key, None)
                    else:
                        new_opts[key] = val
                return self.async_create_entry(title="", data=new_opts)

        # Form render — object-shape defaults from persisted options.
        cur_matrix = self._get_current(CONF_NM_PERSON_ROUTING_MATRIX, {}) or {}
        cur_overrides = self._get_current(CONF_NM_PERSON_HAZARD_OVERRIDES, {}) or {}
        cur_dnd = self._get_current(CONF_NM_PERSON_DND_BYPASS_SEVERITIES, {}) or {}
        cur_mute = int(self._get_current(
            CONF_NM_MUTE_DEFAULT_DURATION_MINUTES,
            DEFAULT_NM_MUTE_DEFAULT_DURATION_MINUTES,
        ))
        cur_extras = list(self._get_current(
            CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS,
            list(DEFAULT_NM_EXTRA_LIFE_SAFETY_HAZARDS),
        ) or [])

        data_schema = vol.Schema({
            vol.Optional(
                CONF_NM_PERSON_ROUTING_MATRIX,
                default=cur_matrix,
            ): selector.ObjectSelector(),
            vol.Optional(
                CONF_NM_PERSON_HAZARD_OVERRIDES,
                default=cur_overrides,
            ): selector.ObjectSelector(),
            vol.Optional(
                CONF_NM_PERSON_DND_BYPASS_SEVERITIES,
                default=cur_dnd,
            ): selector.ObjectSelector(),
            vol.Optional(
                CONF_NM_MUTE_DEFAULT_DURATION_MINUTES,
                default=cur_mute,
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=1440, step=1,
                    unit_of_measurement="minutes",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS,
                default=cur_extras,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=extras_candidates,
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
        })

        return self.async_show_form(
            step_id="coordinator_notifications_routing",
            data_schema=data_schema,
            errors=errors or None,
        )

    # =========================================================================
    # v3.22.0: SIGNAL RESPONSE CONFIGURATION
    # =========================================================================

    async def async_step_signal_responses(self, user_input=None):
        """Configure cross-coordinator signal response toggles.

        v3.22.0: All toggles default OFF. Each controls whether a coordinator
        reacts to a specific cross-system signal (e.g., HVAC stopping fans
        on hazard, security unlocking doors on fire).
        """
        from .const import (
            CONF_HVAC_ON_HAZARD_STOP_FANS,
            CONF_SECURITY_ON_HAZARD_UNLOCK_EGRESS,
            CONF_SECURITY_ON_ARRIVAL_ADD_EXPECTED,
            CONF_ENERGY_ON_HAZARD_SHED_LOADS,
            CONF_MUSIC_ON_HAZARD_STOP,
            CONF_MUSIC_ON_ARRIVAL_START,
            CONF_MUSIC_ON_SECURITY_STOP,
            DEFAULT_MUSIC_ON_ARRIVAL_START,
        )

        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={**self._config_entry.options, **user_input},
            )

        data_schema = vol.Schema({
            vol.Optional(
                CONF_HVAC_ON_HAZARD_STOP_FANS,
                default=self._get_current(CONF_HVAC_ON_HAZARD_STOP_FANS, False),
            ): selector.BooleanSelector(),
            # feature/freeze-floor: the "Emergency heat on freeze hazard" toggle
            # was removed here — the freeze response is now an unconditional,
            # HC-owned heat_cool LOW floor (FREEZE_FLOOR via the setpoint
            # chokepoint), not a single-mode-heat switch and not config-gated.
            # CONF_HVAC_ON_HAZARD_EMERGENCY_HEAT remains in const.py (harmless;
            # avoids an options migration) but is no longer surfaced.
            vol.Optional(
                CONF_SECURITY_ON_HAZARD_UNLOCK_EGRESS,
                default=self._get_current(CONF_SECURITY_ON_HAZARD_UNLOCK_EGRESS, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_SECURITY_ON_ARRIVAL_ADD_EXPECTED,
                default=self._get_current(CONF_SECURITY_ON_ARRIVAL_ADD_EXPECTED, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENERGY_ON_HAZARD_SHED_LOADS,
                default=self._get_current(CONF_ENERGY_ON_HAZARD_SHED_LOADS, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_MUSIC_ON_HAZARD_STOP,
                default=self._get_current(CONF_MUSIC_ON_HAZARD_STOP, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_MUSIC_ON_ARRIVAL_START,
                default=self._get_current(
                    CONF_MUSIC_ON_ARRIVAL_START, DEFAULT_MUSIC_ON_ARRIVAL_START,
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_MUSIC_ON_SECURITY_STOP,
                default=self._get_current(CONF_MUSIC_ON_SECURITY_STOP, False),
            ): selector.BooleanSelector(),
        })

        return self.async_show_form(
            step_id="signal_responses",
            data_schema=data_schema,
        )

    # =========================================================================
    # Arc step 8 D1: People step (PLANNING_identity_actions_v6.md §5.1-§5.2)
    # =========================================================================

    _PEOPLE_ROOMS_SECTION = "my_rooms"
    _PEOPLE_AUTOMATE_SECTION = "automate"
    # Garage completion B2a/B2b/B2c: the person's garage doors, in-car
    # entities, car Bluetooth names and extra phone trackers.
    _PEOPLE_GARAGE_SECTION = "my_garage"

    def _people_garage_covers(self) -> list[dict]:
        """Configured garage doors (CM option) as select options."""
        from .const import CONF_SECURITY_GARAGE_ENTITIES
        out = []
        for door in self._get_current(CONF_SECURITY_GARAGE_ENTITIES, []) or []:
            st = self.hass.states.get(door) if getattr(self, "hass", None) else None
            name = ((getattr(st, "attributes", None) or {}).get("friendly_name")) or door
            out.append({"value": door, "label": str(name)})
        return out

    def _people_tracked(self) -> list[tuple[str, str]]:
        """[(person.* id, display label)] for every tracked person."""
        from .person_ids import display_of, tracked_person_entity_id
        pc = (self.hass.data.get(DOMAIN) or {}).get("person_coordinator")
        names = list(getattr(pc, "tracked_persons", None) or [])
        if not names:
            for ce in self.hass.config_entries.async_entries(DOMAIN):
                if ce.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_INTEGRATION:
                    names = list(ce.data.get(CONF_TRACKED_PERSONS) or [])
                    break
        # Label from the one id rule (display_of), never the raw person.*
        # state: a friendly_name read is a raw person-entity read (layer
        # guard R3). Dedup through a dict, keyed by the id rule.
        labels: dict[str, str] = {}
        for name in names:
            eid = tracked_person_entity_id(name)
            labels.setdefault(eid, display_of(eid))
        return list(labels.items())

    def _people_rooms(self) -> list[dict]:
        """URA room entries: entry_id, name, type, has a primary player."""
        from .const import CONF_ROOM_MEDIA_PLAYER
        rooms = []
        for ce in self.hass.config_entries.async_entries(DOMAIN):
            if ce.data.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_ROOM:
                continue
            merged = {**ce.data, **ce.options}
            rooms.append({
                "entry_id": ce.entry_id,
                "name": str(merged.get(CONF_ROOM_NAME) or ce.title),
                "type": merged.get(CONF_ROOM_TYPE),
                "player": merged.get(CONF_ROOM_MEDIA_PLAYER),
            })
        return sorted(rooms, key=lambda r: r["name"].lower())

    def _people_stored(self) -> dict:
        from .person_profiles import get_person_profile
        return dict(get_person_profile(self._config_entry.options,
                                       getattr(self, "_people_person", None)) or {})

    def _people_save(self, profile: dict):
        from .const import CONF_PERSON_PROFILES
        from .person_profiles import profiles_from_options
        profiles = profiles_from_options(self._config_entry.options)
        profiles[self._people_person] = profile
        return self.async_create_entry(
            title="",
            data={**self._config_entry.options, CONF_PERSON_PROFILES: profiles},
        )

    async def _people_suggestions(self) -> str:
        """Display-only room suggestions from person_visits (never stored)."""
        from datetime import datetime as _dt
        from .const import (
            PEOPLE_SUGGEST_LOOKBACK_DAYS, PEOPLE_SUGGEST_MAX_VISITS,
            PEOPLE_SUGGEST_TOP_N,
        )
        from .person_profiles import suggest_rooms, suggestion_window
        db = (self.hass.data.get(DOMAIN) or {}).get("database")
        if db is None or not hasattr(db, "get_closed_person_visits"):
            return ""
        since, until = suggestion_window(_dt.now(), PEOPLE_SUGGEST_LOOKBACK_DAYS)
        try:
            rows = await db.get_closed_person_visits(since, until, PEOPLE_SUGGEST_MAX_VISITS)
        except Exception:  # noqa: BLE001 — display only
            return ""
        ranked = suggest_rooms(rows, self._people_person, PEOPLE_SUGGEST_TOP_N)
        if not ranked:
            return ""
        return "Suggested rooms from the last {} days: {}.".format(
            PEOPLE_SUGGEST_LOOKBACK_DAYS,
            ", ".join(f"{name} ({pct}%)" for name, pct in ranked),
        )

    async def async_step_people(self, user_input=None):
        """Pick a tracked person to edit."""
        persons = self._people_tracked()
        if not persons:
            return self.async_abort(reason="people_no_persons")
        if user_input is not None:
            self._people_person = str(user_input.get("person"))
            return await self.async_step_people_profile()
        return self.async_show_form(
            step_id="people",
            data_schema=vol.Schema({
                vol.Required("person", default=persons[0][0]): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[{"value": v, "label": lbl} for v, lbl in persons],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
            }),
        )

    def _people_profile_schema(self, stored: dict) -> vol.Schema:
        from .const import (
            PEOPLE_MUSIC_URI_FALLBACK_ENABLED, PROFILE_AUTO_MUSIC, PROFILE_AUTO_SCENE,
            PROFILE_MUSIC_DAY, PROFILE_MUSIC_DEFAULT, PROFILE_MUSIC_EVENING,
            PROFILE_MUSIC_VARY_ROOM, PROFILE_MUSIC_VARY_TIME, PROFILE_MUSIC_VOLUME,
            PROFILE_MUSIC_VOLUME_MAX, PROFILE_MUSIC_VOLUME_MIN, PROFILE_ROOMS_BATHROOM,
            PROFILE_ROOMS_BEDROOM, PROFILE_WELCOME_SCENE,
            PROFILE_CAR_BLUETOOTH, PROFILE_GARAGE_DOORS, PROFILE_IN_CAR_ENTITIES,
            PROFILE_PHONE_TRACKERS,
        )
        from .person_profiles import music_volume
        rooms = self._people_rooms()
        all_rooms = [{"value": r["entry_id"], "label": r["name"]} for r in rooms]
        baths = [{"value": r["entry_id"], "label": r["name"]}
                 for r in rooms if r["type"] == ROOM_TYPE_BATHROOM]
        music_on = {"field": PROFILE_AUTO_MUSIC, "value": True}
        time_on = [music_on, {"field": PROFILE_MUSIC_VARY_TIME, "value": True}]
        scene_on = {"field": PROFILE_AUTO_SCENE, "value": True}

        def _media(key, cond):
            cur = stored.get(key)
            # Review A5: a pasted-URI pick has no browse player, and the
            # MediaSelector (no ``accept``) rejects a value without
            # ``entity_id``. Redisplay it in the URI field, never here.
            uri_pick = isinstance(cur, dict) and "entity_id" not in cur
            fields = {
                _cond(key, cond, description=(
                    {"suggested_value": cur} if cur and not uri_pick else None
                )): selector.MediaSelector(selector.MediaSelectorConfig()),
            }
            if PEOPLE_MUSIC_URI_FALLBACK_ENABLED:
                fields[_cond(f"{key}_uri", cond, description=(
                    {"suggested_value": cur.get("media_content_id")} if uri_pick else None
                ))] = selector.TextSelector()
            return fields

        def _multi(options):
            return selector.SelectSelector(selector.SelectSelectorConfig(
                options=options, multiple=True,
                mode=selector.SelectSelectorMode.DROPDOWN,
            ))

        # Review B1: a stored id that is no longer an option (room deleted,
        # bathroom retyped) must not sit in the default and block Submit.
        def _current(key, options):
            ids = {o["value"] for o in options}
            return [r for r in (stored.get(key) or []) if r in ids]

        rooms_fields = {
            vol.Optional(PROFILE_ROOMS_BEDROOM,
                         default=_current(PROFILE_ROOMS_BEDROOM, all_rooms)): _multi(all_rooms),
            vol.Optional(PROFILE_ROOMS_BATHROOM,
                         default=_current(PROFILE_ROOMS_BATHROOM, baths)): _multi(baths),
        }
        auto = {
            vol.Optional(PROFILE_AUTO_MUSIC,
                         default=bool(stored.get(PROFILE_AUTO_MUSIC))): selector.BooleanSelector(),
            **_media(PROFILE_MUSIC_DEFAULT, music_on),
            _cond(PROFILE_MUSIC_VOLUME, music_on, default=music_volume(stored)):
                selector.NumberSelector(selector.NumberSelectorConfig(
                    min=PROFILE_MUSIC_VOLUME_MIN, max=PROFILE_MUSIC_VOLUME_MAX, step=0.05,
                    mode=selector.NumberSelectorMode.SLIDER,
                )),
            _cond(PROFILE_MUSIC_VARY_TIME, music_on,
                  default=bool(stored.get(PROFILE_MUSIC_VARY_TIME))): selector.BooleanSelector(),
            **_media(PROFILE_MUSIC_DAY, time_on),
            **_media(PROFILE_MUSIC_EVENING, time_on),
            _cond(PROFILE_MUSIC_VARY_ROOM, music_on,
                  default=bool(stored.get(PROFILE_MUSIC_VARY_ROOM))): selector.BooleanSelector(),
            vol.Optional(PROFILE_AUTO_SCENE,
                         default=bool(stored.get(PROFILE_AUTO_SCENE))): selector.BooleanSelector(),
            _cond(PROFILE_WELCOME_SCENE, scene_on, description=(
                {"suggested_value": stored[PROFILE_WELCOME_SCENE]}
                if stored.get(PROFILE_WELCOME_SCENE) else None
            )): selector.EntitySelector(selector.EntitySelectorConfig(domain="scene")),
        }
        covers = self._people_garage_covers()
        garage = {
            vol.Optional(PROFILE_GARAGE_DOORS,
                         default=_current(PROFILE_GARAGE_DOORS, covers)): _multi(covers),
            vol.Optional(PROFILE_IN_CAR_ENTITIES,
                         default=list(stored.get(PROFILE_IN_CAR_ENTITIES) or [])):
                selector.EntitySelector(selector.EntitySelectorConfig(
                    domain=["binary_sensor", "sensor", "input_boolean"], multiple=True,
                )),
            vol.Optional(PROFILE_CAR_BLUETOOTH,
                         default=list(stored.get(PROFILE_CAR_BLUETOOTH) or [])):
                selector.TextSelector(selector.TextSelectorConfig(multiple=True)),
            vol.Optional(PROFILE_PHONE_TRACKERS,
                         default=list(stored.get(PROFILE_PHONE_TRACKERS) or [])):
                selector.EntitySelector(selector.EntitySelectorConfig(
                    domain="device_tracker", multiple=True,
                )),
        }
        cands = self._people_car_bt_candidates(stored)
        if cands:
            garage[vol.Optional(PEOPLE_CAR_BT_PICK)] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[*({"value": c, "label": c} for c in cands),
                             {"value": GARAGE_PHONE_PICK_NONE, "label": "none"}],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                ))
        return vol.Schema({
            vol.Optional(self._PEOPLE_ROOMS_SECTION): _ha_section(
                vol.Schema(rooms_fields), {"collapsed": False}),
            vol.Optional(self._PEOPLE_AUTOMATE_SECTION): _ha_section(
                vol.Schema(auto), {"collapsed": False}),
            vol.Optional(self._PEOPLE_GARAGE_SECTION): _ha_section(
                vol.Schema(garage), {"collapsed": True}),
        })

    def _people_garage_derived(self, stored: dict) -> Any:
        """The ONE derivation (``garage_derive``) for the person on screen:
        the producer's cached value, else a fresh derive. None on failure."""
        try:
            from homeassistant.helpers import entity_registry as er
            from homeassistant.util import dt as _dt_util

            from .garage_derive import derive_person_inputs
            hass = self.hass
            prod = ((getattr(hass, "data", None) or {}).get(DOMAIN) or {}).get(
                "arrival_approach")
            person = self._people_person
            d = prod.derived(person) if prod is not None else None
            if d is None:
                d = derive_person_inputs(
                    hass, person, stored, dict(self._config_entry.options or {}), {},
                    reg=er.async_get(hass), now=_dt_util.utcnow(),
                )
            return d
        except Exception:  # noqa: BLE001
            _LOGGER.debug("People garage: derivation unavailable", exc_info=True)
            return None

    def _people_car_bt_candidates(self, stored: dict) -> list[str]:
        d = self._people_garage_derived(stored)
        return [str(c) for c in (getattr(d, "car_bt_candidates", None) or [])]

    def _people_garage_line(self, stored: dict) -> str:
        """The derived values + sources shown on the garage overrides."""
        d = self._people_garage_derived(stored)
        if d is None:
            return ""
        try:
            from .garage_derive import setup_status, summary_line
            status, reason = setup_status(d, required=())
            return summary_line(self.hass, d, status, reason)
        except Exception:  # noqa: BLE001
            return ""

    def _people_validate_trackers(self, flat: dict) -> dict:
        """B2a: keep only ``phone_trackers`` whose registry platform is in
        GARAGE_PROFILE_TRACKER_PLATFORMS (icloud3 / mobile_app). Never a
        name test; a tracker the registry does not know is dropped."""
        from .const import GARAGE_PROFILE_TRACKER_PLATFORMS, PROFILE_PHONE_TRACKERS
        out = dict(flat)
        if PROFILE_PHONE_TRACKERS not in out:
            return out
        raw = out.get(PROFILE_PHONE_TRACKERS) or []
        if isinstance(raw, str):
            raw = [raw]
        try:
            from homeassistant.helpers import entity_registry as er
            reg = er.async_get(self.hass)
        except Exception:  # noqa: BLE001
            reg = None
        kept = []
        for tid in raw:
            ent = reg.async_get(tid) if reg is not None and isinstance(tid, str) else None
            if getattr(ent, "platform", None) in GARAGE_PROFILE_TRACKER_PLATFORMS:
                kept.append(tid)
            elif tid:
                _LOGGER.warning(
                    "People: phone tracker %s dropped (registry platform %r is not "
                    "icloud3 / mobile_app)", tid, getattr(ent, "platform", None),
                )
        out[PROFILE_PHONE_TRACKERS] = kept
        return out

    def _people_apply_uri_fallback(self, flat: dict) -> dict:
        from .const import PEOPLE_MUSIC_URI_CONTENT_TYPE, PEOPLE_MUSIC_URI_FALLBACK_ENABLED
        from .person_profiles import MEDIA_PICK_KEYS
        out = dict(flat)
        for key in MEDIA_PICK_KEYS:
            uri = out.pop(f"{key}_uri", None)
            if PEOPLE_MUSIC_URI_FALLBACK_ENABLED and isinstance(uri, str) and uri.strip():
                out[key] = {"media_content_id": uri.strip(),
                            "media_content_type": PEOPLE_MUSIC_URI_CONTENT_TYPE}
        return out

    async def async_step_people_profile(self, user_input=None):
        """One person's rooms and entry actions (sections, conditional fields)."""
        from .const import PROFILE_AUTO_MUSIC, PROFILE_GARAGE_DOORS, PROFILE_MUSIC_VARY_ROOM
        from .const import PEOPLE_MUSIC_URI_FALLBACK_ENABLED
        from .person_profiles import (
            MEDIA_PICK_KEYS, automated_action_count, cleared_pick_keys,
            drop_unknown_rooms, garage_doors, merge_profile_save, own_rooms,
            validate_profile,
        )
        stored = self._people_stored()
        errors: dict = {}
        stale_doors: list[str] = []
        if user_input is not None:
            flat, _present = _flatten_sections(
                user_input, (self._PEOPLE_ROOMS_SECTION, self._PEOPLE_AUTOMATE_SECTION,
                             self._PEOPLE_GARAGE_SECTION),
            )
            # B2a: a profile phone tracker must be a registry icloud3 /
            # mobile_app tracker (registry, not names); others are dropped.
            flat = self._people_validate_trackers(flat)
            # One-step §5 item 3: a car-BT pick from the learned candidates
            # joins car_bluetooth, saved through merge_profile_save below.
            bt_pick = flat.pop(PEOPLE_CAR_BT_PICK, None)
            # "none" is never a candidate, so the membership test covers it.
            if bt_pick and bt_pick in self._people_car_bt_candidates(stored):
                from .const import PROFILE_CAR_BLUETOOTH as _PCB
                base = flat.get(_PCB, stored.get(_PCB)) or []
                flat[_PCB] = [*base, bt_pick] if bt_pick not in base else list(base)
            submitted = self._people_apply_uri_fallback(flat)
            # Review A3: an on-screen pick that comes back absent was cleared.
            # A pasted-URI pick is not on screen while the URI field is off.
            not_shown = () if PEOPLE_MUSIC_URI_FALLBACK_ENABLED else tuple(
                k for k in MEDIA_PICK_KEYS
                if isinstance(stored.get(k), dict) and "entity_id" not in stored[k]
            )
            cleared = cleared_pick_keys(
                stored, submitted,
                section_present=self._PEOPLE_AUTOMATE_SECTION in _present,
                not_shown=not_shown,
            )
            rooms_now = self._people_rooms()
            merged = drop_unknown_rooms(
                merge_profile_save(stored, submitted, cleared),
                [r["entry_id"] for r in rooms_now],
                [r["entry_id"] for r in rooms_now if r["type"] == ROOM_TYPE_BATHROOM],
            )
            covers_now = [c["value"] for c in self._people_garage_covers()]
            # Review A7 (access widening, #63 unset vs empty): the form's
            # default drops a stale bound door, so an untouched re-save
            # would store "unset" = EVERY door. When every stored binding
            # is stale and nothing replaces it, refuse the save and name
            # the stale doors; the stale (fail-closed) binding is kept.
            stale_doors = [
                d for d in garage_doors(stored) if d not in covers_now
            ] if covers_now else []
            if (
                stale_doors and len(stale_doors) == len(garage_doors(stored))
                and not garage_doors(merged)
            ):
                errors["base"] = "people_garage_doors_stale"
                merged = dict(merged)
                merged[PROFILE_GARAGE_DOORS] = list(garage_doors(stored))
            err = errors.get("base") or validate_profile(merged, garage_covers=covers_now)
            if err:
                errors["base"] = err
                stored = merged
            else:
                rooms_with_player = [
                    r for r in self._people_rooms()
                    if r["entry_id"] in own_rooms(merged) and r["player"]
                ]
                if (merged.get(PROFILE_AUTO_MUSIC) and merged.get(PROFILE_MUSIC_VARY_ROOM)
                        and rooms_with_player):
                    self._people_pending = merged
                    return await self.async_step_people_rooms_music()
                return self._people_save(merged)
        rooms_note = ""
        if automated_action_count(stored) and not own_rooms(stored):
            rooms_note = "Pick at least one room: entry actions run only in your rooms."
        label = dict(self._people_tracked()).get(self._people_person, self._people_person)
        return self.async_show_form(
            step_id="people_profile",
            data_schema=self._people_profile_schema(stored),
            errors=errors or None,
            description_placeholders={
                "person": label,
                "suggestions": await self._people_suggestions(),
                "rooms_note": rooms_note,
                "stale_doors": ", ".join(stale_doors),
                "garage_derived": self._people_garage_line(stored),
            },
        )

    async def async_step_people_rooms_music(self, user_input=None):
        """One optional music pick per own room that has a speaker."""
        from .const import PROFILE_MUSIC_BY_ROOM
        from .person_profiles import merge_profile_save, own_rooms
        pending = dict(getattr(self, "_people_pending", None) or {})
        mine = [r for r in self._people_rooms() if r["entry_id"] in own_rooms(pending)]
        with_player = [r for r in mine if r["player"]]
        # Review A1: HA cannot translate a dynamic key and shows the raw key
        # as the label, so each field is keyed by the room's own name (URA's
        # own config); a repeated name gets " (2)", " (3)". Mapped back to
        # the entry_id on save.
        by_label: dict[str, str] = {}
        for r in with_player:
            label, n = r["name"], 2
            while label in by_label:
                label, n = f"{r['name']} ({n})", n + 1
            by_label[label] = r["entry_id"]
        if user_input is not None:
            picks = {rid: user_input.get(label) for label, rid in by_label.items()}
            return self._people_save(
                merge_profile_save(pending, {PROFILE_MUSIC_BY_ROOM: picks}),
            )
        cur = pending.get(PROFILE_MUSIC_BY_ROOM) or {}
        fields = {}
        for label, rid in by_label.items():
            val = cur.get(rid)
            fields[vol.Optional(label, description=(
                {"suggested_value": val} if val else None
            ))] = selector.MediaSelector(selector.MediaSelectorConfig())
        no_speaker = [r["name"] for r in mine if not r["player"]]
        return self.async_show_form(
            step_id="people_rooms_music",
            data_schema=vol.Schema(fields),
            description_placeholders={
                "no_speaker": (", ".join(no_speaker) + " has no speaker.") if no_speaker else "",
            },
        )

    # =========================================================================
    # v4.7.34 Phase 1 D7: Optimization Coordinator options section
    # =========================================================================

    async def async_step_coordinator_optimization(self, user_input=None):
        """Configure the URA Optimization Coordinator (autonomy matrix + caps).

        Pillar B (Phase 5) reshape: the 11-field flat form is grouped into
        three regions — Autonomy (top-level), `optimizer_guards`
        (collapsed safety guards), `optimizer_llm` (collapsed LLM tier).
        Both collapsed sections flatten back to top-level options on save
        so the chokepoint / LLM tier (which read `entry.options` fresh
        on every cycle) see the same flat key surface they do today.
        The Room Rules model picker (``CONF_ROOM_RULES_AI_TASK_ENTITY``) has
        its own step (``room_rules_model``); the Pillar B confirm-guard key
        is operated via entity buttons (not the form).
        """
        from homeassistant.data_entry_flow import section
        from .const import (
            CONF_OPTIMIZER_AUTONOMY_LEVEL,
            CONF_OPTIMIZER_KILL_SWITCH,
            CONF_OPTIMIZER_CONFIDENCE_GATE,
            CONF_OPTIMIZER_RATE_CAP_PER_HOUR,
            CONF_OPTIMIZER_QUIET_HOURS_SOURCE,
            CONF_OPTIMIZER_PENDING_AUTONOMY_LEVEL,
            # v4.7.35 Phase 2 — LLM Tier-2 CM-options keys.
            CONF_OPTIMIZER_LLM_TASK_ENTITY,
            CONF_OPTIMIZER_LLM_TRIAGE_ENTITY,
            CONF_OPTIMIZER_LLM_SYSTEM_PROMPT,
            CONF_OPTIMIZER_LLM_MAX_INVOCATIONS_PER_24H,
            CONF_OPTIMIZER_SAFETY_DENY_ENTITIES,
            DEFAULT_OPTIMIZER_AUTONOMY_LEVEL,
            DEFAULT_OPTIMIZER_KILL_SWITCH,
            DEFAULT_OPTIMIZER_CONFIDENCE_GATE,
            DEFAULT_OPTIMIZER_RATE_CAP_PER_HOUR,
            DEFAULT_OPTIMIZER_QUIET_HOURS_SOURCE,
            DEFAULT_OPTIMIZER_LLM_TASK_ENTITY,
            DEFAULT_OPTIMIZER_LLM_TRIAGE_ENTITY,
            DEFAULT_OPTIMIZER_LLM_MAX_INVOCATIONS_PER_24H,
            DEFAULT_OPTIMIZER_SAFETY_DENY_ENTITIES,
            OPTIMIZER_AUTONOMY_LEVELS,
            OPTIMIZER_QUIET_HOURS_SOURCES,
        )

        if user_input is not None:
            # Pillar B: flatten the two collapsed sections BEFORE persist
            # so the chokepoint / LLM tier readers see the same flat keys.
            flat = dict(user_input)
            guards = flat.pop("optimizer_guards", None)
            if isinstance(guards, dict):
                flat = {**flat, **guards}
            llm = flat.pop("optimizer_llm", None)
            if isinstance(llm, dict):
                flat = {**flat, **llm}
            # Pillar B (Phase 5) fix-up A-H1 / B-M2: the form is an
            # unguarded entry point that can directly set the autonomy
            # rung. A stale `CONF_OPTIMIZER_PENDING_AUTONOMY_LEVEL` from
            # an in-flight confirm-guard escalation MUST NOT survive a
            # direct form save — otherwise the operator would commit a
            # new level here while a stale pending value keeps the select
            # entity stuck in "pending_<other>" state. Strip it on save.
            merged_options = {**self._config_entry.options, **flat}
            merged_options.pop(CONF_OPTIMIZER_PENDING_AUTONOMY_LEVEL, None)
            # Push the select entity to refresh from the post-save
            # options so the UI leaves any `pending_*` state immediately
            # rather than waiting for the CM reload. Mirrors the slot used
            # by the Confirm / Cancel buttons.
            try:
                sel = (
                    self.hass.data.get(DOMAIN, {}).get(
                        "optimizer_autonomy_select",
                    )
                )
                if sel is not None and hasattr(sel, "_refresh_from_options"):
                    sel._refresh_from_options()
            except Exception:  # noqa: BLE001
                pass
            return self.async_create_entry(
                title="",
                data=merged_options,
            )

        # Autonomy rung labels (Pillar B D2): plain-English options carried
        # via the SelectSelector label/value pattern. Values are unchanged
        # so the existing CONF migration is a no-op.
        autonomy_options = [
            {"value": "advisory", "label": "Observe only — no actions"},
            {"value": "shadow",
             "label": "Shadow mode — predicted actions, no actuation (default)"},
            {"value": "reversible_device",
             "label": "Reversible devices only — lights, fans, HVAC setpoints"},
            {"value": "propose_config",
             "label": "Propose config changes — 30s veto window"},
            {"value": "immediate_config",
             "label": "Apply config changes immediately — ±20% clamp"},
            {"value": "unbounded",
             "label": "Unbounded — no allowlist, no clamp (NOT RECOMMENDED)"},
        ]
        quiet_options = [
            {"value": "reuse_nm",
             "label": "Use Notification Manager quiet hours"},
            {"value": "none", "label": "None — ignore quiet hours"},
        ]

        guards_schema = vol.Schema({
            vol.Optional(
                CONF_OPTIMIZER_CONFIDENCE_GATE,
                default=self._get_current(
                    CONF_OPTIMIZER_CONFIDENCE_GATE,
                    DEFAULT_OPTIMIZER_CONFIDENCE_GATE,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.0, max=1.0, step=0.05,
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
            vol.Optional(
                CONF_OPTIMIZER_RATE_CAP_PER_HOUR,
                default=self._get_current(
                    CONF_OPTIMIZER_RATE_CAP_PER_HOUR,
                    DEFAULT_OPTIMIZER_RATE_CAP_PER_HOUR,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=200, step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_OPTIMIZER_QUIET_HOURS_SOURCE,
                default=self._get_current(
                    CONF_OPTIMIZER_QUIET_HOURS_SOURCE,
                    DEFAULT_OPTIMIZER_QUIET_HOURS_SOURCE,
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=quiet_options,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            # B-B2 fix-up: safety / security deny-list.
            vol.Optional(
                CONF_OPTIMIZER_SAFETY_DENY_ENTITIES,
                default=self._get_current(
                    CONF_OPTIMIZER_SAFETY_DENY_ENTITIES,
                    list(DEFAULT_OPTIMIZER_SAFETY_DENY_ENTITIES),
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[],
                    multiple=True,
                    custom_value=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
        })

        llm_schema = vol.Schema({
            vol.Optional(
                CONF_OPTIMIZER_LLM_TASK_ENTITY,
                default=self._get_current(
                    CONF_OPTIMIZER_LLM_TASK_ENTITY,
                    DEFAULT_OPTIMIZER_LLM_TASK_ENTITY,
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=self._discover_ai_task_entities(),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    custom_value=True,
                )
            ),
            vol.Optional(
                CONF_OPTIMIZER_LLM_TRIAGE_ENTITY,
                default=self._get_current(
                    CONF_OPTIMIZER_LLM_TRIAGE_ENTITY,
                    DEFAULT_OPTIMIZER_LLM_TRIAGE_ENTITY,
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    # A-HIGH-1 fix-up: empty string explicitly available
                    # so the operator can disable triage routing.
                    options=[""] + self._discover_ai_task_entities(),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    custom_value=True,
                )
            ),
            vol.Optional(
                CONF_OPTIMIZER_LLM_SYSTEM_PROMPT,
                default=self._get_current(
                    CONF_OPTIMIZER_LLM_SYSTEM_PROMPT, "",
                ),
            ): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
            vol.Optional(
                CONF_OPTIMIZER_LLM_MAX_INVOCATIONS_PER_24H,
                default=self._get_current(
                    CONF_OPTIMIZER_LLM_MAX_INVOCATIONS_PER_24H,
                    DEFAULT_OPTIMIZER_LLM_MAX_INVOCATIONS_PER_24H,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=500, step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        })

        data_schema = vol.Schema({
            vol.Optional(
                CONF_OPTIMIZER_AUTONOMY_LEVEL,
                default=self._get_current(
                    CONF_OPTIMIZER_AUTONOMY_LEVEL,
                    DEFAULT_OPTIMIZER_AUTONOMY_LEVEL,
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=autonomy_options,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_OPTIMIZER_KILL_SWITCH,
                default=self._get_current(
                    CONF_OPTIMIZER_KILL_SWITCH,
                    DEFAULT_OPTIMIZER_KILL_SWITCH,
                ),
            ): selector.BooleanSelector(),
            vol.Optional("optimizer_guards"): section(
                guards_schema, {"collapsed": True},
            ),
            vol.Optional("optimizer_llm"): section(
                llm_schema, {"collapsed": True},
            ),
        })

        return self.async_show_form(
            step_id="coordinator_optimization",
            data_schema=data_schema,
        )

    async def async_step_room_rules_model(self, user_input=None):
        """Coordinator Manager: "Rule writing model" on its own step
        (AI-ROOM-RULES-TRUST-REPAIR-1 screen pick 2, option B).

        Same stored key as before (``CONF_ROOM_RULES_AI_TASK_ENTITY``, rung
        2); it moved out of the Optimizer form, no migration. Empty = HA's
        default AI Task entity. Saved rules never call it."""
        from .const import (  # noqa: PLC0415
            CONF_ROOM_RULES_AI_TASK_ENTITY,
            DEFAULT_ROOM_RULES_AI_TASK_ENTITY,
        )
        if user_input is not None:
            value = str(user_input.get(CONF_ROOM_RULES_AI_TASK_ENTITY, "") or "").strip()
            return self.async_create_entry(
                title="",
                data={
                    **self._config_entry.options,
                    CONF_ROOM_RULES_AI_TASK_ENTITY: value,
                },
            )
        schema = vol.Schema({
            vol.Optional(
                CONF_ROOM_RULES_AI_TASK_ENTITY,
                default=self._get_current(
                    CONF_ROOM_RULES_AI_TASK_ENTITY,
                    DEFAULT_ROOM_RULES_AI_TASK_ENTITY,
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[""] + self._discover_ai_task_entities(),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    custom_value=True,
                )
            ),
        })
        return self.async_show_form(step_id="room_rules_model", data_schema=schema)

    # =========================================================================
    # v5.21.0 fix-up (operator scope change 2026-07-17): the standalone
    # `async_step_coordinator_baec` was folded INTO
    # `async_step_coordinator_energy` as sibling `baec` + `baec_advanced`
    # sections, mirroring the INCLEMENT_ADVANCED_SECTION / cloud_verification
    # precedent. Flatten-on-save at :3634-3644 restores flat CONF_ENERGY_DP_*
    # keys, so the CM options-listener + `_EC_SETTER_DISPATCH` see the same
    # shape they always have. The retired step body is deleted below.
    # =========================================================================

    def _discover_ai_task_entities(self) -> list[str]:
        """Return the list of `ai_task.*` entity_ids currently registered.

        Falls back to the default Claude entity when no AI Task
        integrations are installed, so the dropdown always has at least
        one option for the operator to select / override.
        """
        from .const import DEFAULT_OPTIMIZER_LLM_TASK_ENTITY
        entities: list[str] = []
        try:
            for state in self.hass.states.async_all():
                if state.entity_id.startswith("ai_task."):
                    entities.append(state.entity_id)
        except Exception:  # noqa: BLE001
            pass
        if DEFAULT_OPTIMIZER_LLM_TASK_ENTITY not in entities:
            entities.append(DEFAULT_OPTIMIZER_LLM_TASK_ENTITY)
        return sorted(set(entities))

    # =========================================================================
    # INTEGRATION OPTIONS (continued)
    # =========================================================================

    async def async_step_default_notifications(self, user_input=None):
        """Reconfigure default notifications (integration level)."""
        if user_input is not None:
            # FIX v3.2.3.1: Pass merged options directly to async_create_entry
            return self.async_create_entry(
                title="",
                data={**self._config_entry.options, **user_input}
            )

        # Get available notify services
        notify_services = []
        if "notify" in self.hass.services.async_services():
            for service_name in self.hass.services.async_services()["notify"].keys():
                notify_services.append({
                    "label": f"notify.{service_name}",
                    "value": f"notify.{service_name}"
                })
        
        if not notify_services:
            notify_services.append({
                "label": "No notify services configured",
                "value": ""
            })

        notify_levels = [
            {"label": "Off", "value": NOTIFY_LEVEL_OFF},
            {"label": "Errors Only", "value": NOTIFY_LEVEL_ERRORS},
            {"label": "Important Events", "value": NOTIFY_LEVEL_IMPORTANT},
            {"label": "All Events", "value": NOTIFY_LEVEL_ALL},
        ]

        data_schema = vol.Schema({
            vol.Optional(
                CONF_NOTIFY_SERVICE,
                default=self._get_current(CONF_NOTIFY_SERVICE) or vol.UNDEFINED
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=notify_services, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_NOTIFY_TARGET,
                default=self._get_current(CONF_NOTIFY_TARGET) or vol.UNDEFINED
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=self._get_mobile_app_targets(), mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_NOTIFY_LEVEL,
                default=self._get_current(CONF_NOTIFY_LEVEL, NOTIFY_LEVEL_ERRORS)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=notify_levels, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
        })

        return self.async_show_form(
            step_id="default_notifications",
            data_schema=data_schema,
        )

    async def async_step_manage_zones(self, user_input=None):
        """Select a zone to configure (v3.6.0 — reads from Zone Manager entry).

        Accessible from Zone Manager options menu.

        v5.100.4 (MENU-ZONE-PICKER-1): renders a TRUE one-tap menu via
        `async_show_menu` (dynamic per-zone options dispatched through
        `__getattr__`), replacing the SelectSelectorMode.LIST form + Submit.
        Still reads RAW house zones from `entry.options["zones"]`. The canonical thermostat-
        keyed merge in `iter_canonical_hvac_zones` is a runtime-only concern for
        the HVAC coordinator — the picker MUST NEVER display the merged
        "Entertainment + Master Suite" label. See PLANNING_v4.7.5 §D2/D3 and
        QUALITY_CONTEXT.md "Lazy Canonical Resolution".

        When 2+ house zones share a thermostat, each gets a "(shared thermostat)"
        suffix as a quick-glance cue; the full sibling list + thermostat entity
        renders on `zone_config_menu` (D4 banner).
        """
        # v4.7.5 D2 lock-in: read RAW house zones. Do NOT import or call
        # iter_canonical_hvac_zones from this method. See AST regression
        # test test_v475_d2_picker_does_not_call_iter_canonical.
        zones_data: dict = {}
        entry = self._config_entry
        if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE_MANAGER:
            merged = {**entry.data, **entry.options}
            zones_data = merged.get("zones", {})
        else:
            # Fallback: find Zone Manager entry
            for ce in self.hass.config_entries.async_entries(DOMAIN):
                if ce.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE_MANAGER:
                    merged = {**ce.data, **ce.options}
                    zones_data = merged.get("zones", {})
                    break

        # v4.7.5 D2: shared-thermostat suffix. Count thermostat occurrences
        # across the SAME zones dict — purely local computation, no merge call.
        thermostat_to_count: dict[str, int] = {}
        for _zname, _zcfg in zones_data.items():
            _t = _zcfg.get(CONF_ZONE_THERMOSTAT)
            if _t:
                thermostat_to_count[_t] = thermostat_to_count.get(_t, 0) + 1

        # MENU-ZONE-PICKER-1 (v5.100.4): render a TRUE one-tap menu
        # (async_show_menu) instead of a SelectSelector LIST form + Submit.
        # HA routes a menu selection to async_step_<key>; the zone list is
        # dynamic, so each zone gets a stable prefixed key dispatched via
        # OptionsFlow.__getattr__. dict menu_options => {key: inline label}
        # (shared-thermostat suffix preserved). Empty -> abort as before.
        menu_options: dict[str, str] = {}
        self._zone_menu_map: dict[str, str] = {}
        for _i, (zone_name, zone_cfg) in enumerate(zones_data.items()):
            label = zone_name.title()
            _t = zone_cfg.get(CONF_ZONE_THERMOSTAT)
            if _t and thermostat_to_count.get(_t, 0) >= 2:
                label = f"{label} (shared thermostat)"
            key = f"{_ZONE_PICK_PREFIX}{_i}"
            menu_options[key] = label
            self._zone_menu_map[key] = zone_name

        if not menu_options:
            return self.async_abort(reason="no_zones_configured")

        return self.async_show_menu(
            step_id="manage_zones",
            menu_options=menu_options,
        )

    def _render_shared_thermostat_banner(self, zone_name: str | None) -> str:
        """v4.7.5 D4 (post-review A-M2): render the shared-thermostat banner
        text for `zone_config_menu`.

        READ-ONLY HELPER. This method MUST stay side-effect-free: it only
        reads `entry.data` / `entry.options` and returns a formatted string.
        Do NOT extend with mutation (no `async_update_entry`, no dispatcher
        sends, no `hass.async_create_task`). The banner is rendered inside a
        try/except that swallows to `_LOGGER.debug` — any mutation in here
        would be silently lost on error. Bug Class #7 (Stale Data Source)
        guard: even though we only read, the safety contract is explicit so
        future maintainers do not accidentally introduce a derived-value
        write-back path.

        Args:
            zone_name: The selected zone name on the ZM flow, or None on the
                legacy zone-entry path (where the banner is intentionally
                empty — legacy entries have no sibling concept).

        Returns:
            A non-empty banner string (prefixed with two newlines so it
            renders below the static description) when the zone has at least
            one shared-thermostat sibling; empty string otherwise (including
            on any error — the menu render must never fail).
        """
        if zone_name is None:
            return ""
        try:
            zm_entry = self._find_zone_manager_entry()
            if zm_entry is None:
                return ""
            siblings = self._get_shared_thermostat_siblings(
                zm_entry, zone_name,
            )
            if not siblings:
                return ""
            merged = {**zm_entry.data, **zm_entry.options}
            zones = merged.get("zones", {})
            thermostat = zones.get(zone_name, {}).get(
                CONF_ZONE_THERMOSTAT, ""
            )
            sibling_text = ", ".join(siblings)
            return (
                f"\n\n**Shared thermostat:** This zone shares "
                f"thermostat `{thermostat}` with {sibling_text}. "
                "HVAC, energy, and Dynamic Preset settings saved "
                "here also apply to those zones automatically."
            )
        except Exception:  # noqa: BLE001 — never fail menu render
            _LOGGER.debug(
                "v4.7.5 banner derivation failed for zone=%s",
                zone_name, exc_info=True,
            )
            return ""

    async def async_step_zone_config_menu(self, user_input=None):
        """Show zone configuration submenu after selecting a zone (v3.3.3).

        v3.6.0-c2.3: Support zones stored in Zone Manager entry (not legacy
        zone entries). Uses _selected_zone_name when available.

        v4.7.5 D4: When the selected zone shares its thermostat with sibling
        house zones, render an Option C banner via description_placeholders
        explaining that HVAC/energy/DPM saves auto-mirror to those siblings.
        """
        # v3.6.0-c2.3: Allow routing via _selected_zone_name (ZM flow)
        # v4.7.5 post-review (Reviewer B H1 fix): make the legacy zone-entry
        # path control flow explicit. `zone_name` is only set on the ZM-flow
        # path; on the legacy `_get_zone_entry()` path it remains None and the
        # banner is intentionally skipped (legacy zone entries have no
        # shared-thermostat-sibling concept). The abort guard catches
        # zone_not_found on the legacy path.
        zone_name = getattr(self, "_selected_zone_name", None)
        zone_entry = None
        if not zone_name:
            zone_entry = self._get_zone_entry()
            if not zone_entry:
                return self.async_abort(reason="zone_not_found")

        # v4.7.5 D4 banner: detect shared-thermostat siblings, build placeholders.
        # v4.7.5 post-review (A-M2): banner rendering extracted into a dedicated
        # read-only helper. Keeping the derivation as a side-effect-free method
        # matches the surrounding `_build_*` / `_get_*` convention used in this
        # file and makes the read-only contract explicit at the call site (the
        # method takes no writable state and returns only a string).
        banner = self._render_shared_thermostat_banner(zone_name)

        return self.async_show_menu(
            step_id="zone_config_menu",
            menu_options=[
                "zone_rooms",
                "zone_media",
                "zone_hvac",
                "zone_energy",  # v4.1.0: Zone power/energy sensors
                "zone_persons",  # v3.18.5
                "zone_cameras",  # v3.19.0
                "zone_dynamic_preset",  # v4.7.1 Cycle B: Dynamic Preset per-zone config
                # Zone Delete Flow D1: last option, visually separated in strings.json.
                "zone_delete_confirm",
            ],
            description_placeholders={"banner": banner},
        )

    # =========================================================================
    # ZONE OPTIONS (for zone entries)
    # =========================================================================

    async def async_step_zone_rooms(self, user_input=None):
        """Reconfigure zone - update name and rooms.

        v3.6.0-c2.3: Supports both legacy zone entries and ZM-stored zones.
        """
        # v3.6.0-c2.3: Try ZM flow first (zones stored in Zone Manager entry)
        zm_result = self._get_zm_zone_data()
        zone_entry = None if zm_result else self._get_zone_entry()
        if not zm_result and not zone_entry:
            return self.async_abort(reason="zone_not_found")

        if zm_result:
            zm_entry, orig_zone_name, zone_data = zm_result
            current_zone_name = orig_zone_name
            current_zone_desc = zone_data.get(CONF_ZONE_DESCRIPTION, "")
            current_zone_rooms = zone_data.get(CONF_ZONE_ROOMS, [])
            # v5.7.0 WS-A4: per-zone outdoor flag.
            current_zone_is_outdoor = bool(zone_data.get(
                CONF_ZONE_IS_OUTDOOR, DEFAULT_ZONE_IS_OUTDOOR
            ))
        else:
            orig_zone_name = (
                zone_entry.data.get(CONF_ZONE_NAME)
                or zone_entry.options.get(CONF_ZONE_NAME, "")
            ).strip()
            current_zone_name = zone_entry.options.get(
                CONF_ZONE_NAME, zone_entry.data.get(CONF_ZONE_NAME, "")
            )
            current_zone_desc = zone_entry.options.get(
                CONF_ZONE_DESCRIPTION, zone_entry.data.get(CONF_ZONE_DESCRIPTION, "")
            )
            current_zone_rooms = zone_entry.options.get(
                CONF_ZONE_ROOMS, zone_entry.data.get(CONF_ZONE_ROOMS, [])
            )
            # v5.7.0 WS-A4: per-zone outdoor flag.
            current_zone_is_outdoor = bool(
                zone_entry.options.get(
                    CONF_ZONE_IS_OUTDOOR,
                    zone_entry.data.get(
                        CONF_ZONE_IS_OUTDOOR, DEFAULT_ZONE_IS_OUTDOOR
                    ),
                )
            )

        if user_input is not None:
            # FORM-CONDITIONAL-FIELDS-1 §3 shape 4: flatten first; nothing
            # below reads the raw ``user_input``.
            user_input, _present = _flatten_sections(
                user_input, (ADVANCED_SECTION,)
            )
            zone_name = user_input.get(CONF_ZONE_NAME, "").strip()
            selected_rooms = user_input.get(CONF_ZONE_ROOMS, [])
            old_zone_name = orig_zone_name if zm_result else current_zone_name

            # v4.7.5 post-review (A-H3): reject ' + ' in zone names so the
            # canonical merge separator stays unambiguous.
            if zone_name and _ZONE_NAME_PLUS_SEPARATOR_RE.search(zone_name):
                return self.async_show_form(
                    step_id="zone_rooms",
                    data_schema=vol.Schema({
                        vol.Required(CONF_ZONE_NAME, default=zone_name): str,
                        vol.Optional(CONF_ZONE_ROOMS, default=selected_rooms): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=[],
                                multiple=True,
                                mode=selector.SelectSelectorMode.LIST,
                            )
                        ),
                        vol.Optional(ADVANCED_SECTION): _advanced_section({
                            vol.Optional(
                                CONF_ZONE_DESCRIPTION,
                                default=user_input.get(
                                    CONF_ZONE_DESCRIPTION, current_zone_desc
                                ),
                            ): str,
                        }),
                    }),
                    errors={"base": "zone_name_contains_plus"},
                )

            # Update each selected room's zone assignment.
            # ROOM-NAME-DESYNC-1 B-HIGH-1 (fix-up): write CONF_ZONE through
            # to BOTH data AND options in a single async_update_entry call
            # so the data-first reader at aggregation.py:502 stops returning
            # a stale value forever. Prior-art shape: zone-delete flow at
            # :9003-9026 (fix-up R3 / A-HIGH-1 / Bug Class #14).
            for room_entry_id in selected_rooms:
                room_entry = self.hass.config_entries.async_get_entry(room_entry_id)
                if room_entry and room_entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ROOM:
                    new_data = dict(room_entry.data)
                    new_options = dict(room_entry.options)
                    new_data[CONF_ZONE] = zone_name
                    new_options[CONF_ZONE] = zone_name
                    self.hass.config_entries.async_update_entry(
                        room_entry,
                        data=new_data,
                        options=new_options,
                    )

            # Clear zone from rooms that were removed.
            # ROOM-NAME-DESYNC-1 B-HIGH-1 (fix-up): same twin-write recipe
            # on removal — otherwise data.CONF_ZONE keeps the old zone
            # forever while options.CONF_ZONE is cleared, and the data-
            # first reader still sees the old assignment.
            removed_rooms = set(current_zone_rooms) - set(selected_rooms)
            for room_entry_id in removed_rooms:
                room_entry = self.hass.config_entries.async_get_entry(room_entry_id)
                if room_entry and room_entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ROOM:
                    room_zone = room_entry.options.get(CONF_ZONE) or room_entry.data.get(CONF_ZONE)
                    if room_zone == old_zone_name:
                        new_data = dict(room_entry.data)
                        new_options = dict(room_entry.options)
                        new_data[CONF_ZONE] = ""
                        new_options[CONF_ZONE] = ""
                        self.hass.config_entries.async_update_entry(
                            room_entry,
                            data=new_data,
                            options=new_options,
                        )

            # Remove old zone device on rename
            if old_zone_name and old_zone_name != zone_name:
                from homeassistant.helpers import device_registry as dr
                dev_reg = dr.async_get(self.hass)
                old_device = dev_reg.async_get_device(
                    identifiers={(DOMAIN, f"zone_{old_zone_name}")}
                )
                if old_device:
                    dev_reg.async_remove_device(old_device.id)

            if zm_result:
                # v3.6.0-c2.3: Update zone in ZM entry's zones dict.
                # v4.7.5 D4 (post-review H1 fix): route rooms through
                # _auto_mirror_to_siblings so the helper handles save + rename
                # atomically in ONE async_update_entry call. MIRROR_KEYS_ZONE_ROOMS
                # is empty by design (Entertainment has different rooms than
                # Master Suite) — helper is a no-op for the mirror itself, but
                # the centralized save path keeps the "one save = one
                # update_entry" invariant intact.
                rooms_payload = {
                    # ZONE-DIALOGS-CLEANUP-1 D2 (I3): the description is in
                    # the collapsed section; when the section is not sent,
                    # fall back to the stored value instead of clearing it.
                    CONF_ZONE_DESCRIPTION: user_input.get(
                        CONF_ZONE_DESCRIPTION, current_zone_desc
                    ),
                    CONF_ZONE_ROOMS: selected_rooms,
                    # v5.7.0 WS-A4: persist outdoor flag in ZM zones dict.
                    CONF_ZONE_IS_OUTDOOR: bool(user_input.get(
                        CONF_ZONE_IS_OUTDOOR, current_zone_is_outdoor
                    )),
                }
                self._auto_mirror_to_siblings(
                    zm_entry,
                    zone_name,
                    rooms_payload,
                    MIRROR_KEYS_ZONE_ROOMS,
                    rename_from=(
                        old_zone_name if old_zone_name != zone_name else None
                    ),
                )
                self._selected_zone_name = zone_name
                return await self.async_step_zone_config_menu()
            elif self._selected_zone_entry_id:
                # ROOM-NAME-DESYNC-1 D1 site 2: legacy zone rename must
                # write CONF_ZONE_NAME through to entry.data + title so
                # zone-name readers converge. See planning §D1 site 2.
                new_zone_options = {
                    **zone_entry.options,
                    CONF_ZONE_NAME: zone_name,
                    CONF_ZONE_DESCRIPTION: user_input.get(
                        CONF_ZONE_DESCRIPTION, current_zone_desc
                    ),
                    CONF_ZONE_ROOMS: selected_rooms,
                    # v5.7.0 WS-A4: persist outdoor flag on legacy zone entries.
                    CONF_ZONE_IS_OUTDOOR: bool(user_input.get(
                        CONF_ZONE_IS_OUTDOOR, current_zone_is_outdoor
                    )),
                }
                new_zone_data = {
                    **zone_entry.data,
                    CONF_ZONE_NAME: zone_name,
                }
                self.hass.config_entries.async_update_entry(
                    zone_entry,
                    data=new_zone_data,
                    options=new_zone_options,
                    title=zone_name,
                )
                _LOGGER.info(
                    "Zone options saved (rename write-through): "
                    "entry_id=%s title=%s",
                    zone_entry.entry_id, zone_name,
                )
                return await self.async_step_zone_config_menu()
            else:
                # ROOM-NAME-DESYNC-1 D1 site 3 (plan rev-2 C3): the
                # zone-flow else-branch. Reachable when zm_result AND
                # `_selected_zone_entry_id` are both falsy. Rather than
                # prove unreachable, apply the standard combined write-
                # through recipe against `zone_entry` (the ONLY entry we
                # have in hand here — `_get_zone_entry()` returned it at
                # the top of the step) and abort. Fixes the same drift
                # class site 2 fixes; three lines beats a proof.
                #
                # B-MED-1 (fix-up): `zone_entry = None if zm_result else
                # self._get_zone_entry()` at :7803 CAN return None here
                # (zm_result falsy + _selected_zone_entry_id falsy +
                # _get_zone_entry() returns None — the initial-create path
                # before any zone entry exists). Guard rather than NPE.
                if zone_entry is None:
                    _LOGGER.warning(
                        "Zone save (create-branch): no zone_entry in hand "
                        "(zone_name=%r); aborting without write-through.",
                        zone_name,
                    )
                    return self.async_abort(reason="no_zone_entry")
                new_zone_options = {
                    **zone_entry.options,
                    CONF_ZONE_NAME: zone_name,
                    CONF_ZONE_DESCRIPTION: user_input.get(
                        CONF_ZONE_DESCRIPTION, current_zone_desc
                    ),
                    CONF_ZONE_ROOMS: selected_rooms,
                    CONF_ZONE_IS_OUTDOOR: bool(user_input.get(
                        CONF_ZONE_IS_OUTDOOR, current_zone_is_outdoor
                    )),
                }
                new_zone_data = {
                    **zone_entry.data,
                    CONF_ZONE_NAME: zone_name,
                }
                self.hass.config_entries.async_update_entry(
                    zone_entry,
                    data=new_zone_data,
                    options=new_zone_options,
                    title=zone_name,
                )
                _LOGGER.info(
                    "Zone options saved (rename write-through, "
                    "create-branch): entry_id=%s title=%s",
                    zone_entry.entry_id, zone_name,
                )
                return self.async_abort(reason="reconfigure_successful")

        # Get room entries for selection
        room_entries = self._get_all_room_entries()
        room_options = [
            {
                "label": entry.data.get(CONF_ROOM_NAME, entry.title),
                "value": entry.entry_id
            }
            for entry in room_entries
        ]
        
        # Build schema
        # ZONE-DIALOGS-CLEANUP-1 D2 (O1): the description has no runtime
        # reader; it sits in the collapsed ``advanced`` section (added last).
        schema_fields = {
            vol.Required(
                CONF_ZONE_NAME,
                default=current_zone_name
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            ),
            # v5.7.0 WS-A4: outdoor zone toggle on zone edit form.
            vol.Optional(
                CONF_ZONE_IS_OUTDOOR,
                default=current_zone_is_outdoor,
            ): selector.BooleanSelector(),
        }
        
        if room_options:
            schema_fields[vol.Optional(
                CONF_ZONE_ROOMS,
                default=current_zone_rooms
            )] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=room_options,
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN
                )
            )
        schema_fields[vol.Optional(ADVANCED_SECTION)] = _advanced_section({
            vol.Optional(
                CONF_ZONE_DESCRIPTION,
                default=current_zone_desc,
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
            ),
        })

        data_schema = vol.Schema(schema_fields)

        return self.async_show_form(
            step_id="zone_rooms",
            data_schema=data_schema,
        )

    async def async_step_zone_media(self, user_input=None):
        """Configure zone media player settings (v3.3.1, updated v3.3.3).

        v3.6.0-c2.3: Supports ZM-stored zones.
        """
        zm_result = self._get_zm_zone_data()
        zone_entry = None if zm_result else self._get_zone_entry()
        if not zm_result and not zone_entry:
            return self.async_abort(reason="zone_not_found")

        if zm_result:
            zm_entry, zone_name, zone_data = zm_result
            current_player = zone_data.get(CONF_ZONE_PLAYER_ENTITY)
            current_mode = zone_data.get(
                CONF_ZONE_PLAYER_MODE, ZONE_PLAYER_MODE_FALLBACK
            )
        else:
            current_player = zone_entry.options.get(
                CONF_ZONE_PLAYER_ENTITY,
                zone_entry.data.get(CONF_ZONE_PLAYER_ENTITY),
            )
            current_mode = zone_entry.options.get(
                CONF_ZONE_PLAYER_MODE,
                zone_entry.data.get(CONF_ZONE_PLAYER_MODE, ZONE_PLAYER_MODE_FALLBACK),
            )

        if user_input is not None:
            user_input, _present = _flatten_sections(
                user_input, (ADVANCED_SECTION,)
            )
            if zm_result:
                # v4.7.5 D4: media is per-house-zone (MIRROR_KEYS_ZONE_MEDIA
                # is empty). Use the helper for save-path symmetry; mirror is
                # a no-op for media.
                self._auto_mirror_to_siblings(
                    zm_entry, zone_name, dict(user_input), MIRROR_KEYS_ZONE_MEDIA,
                )
                return await self.async_step_zone_config_menu()
            elif self._selected_zone_entry_id:
                new_zone_options = {**zone_entry.options, **user_input}
                self.hass.config_entries.async_update_entry(
                    zone_entry, options=new_zone_options
                )
                return await self.async_step_zone_config_menu()
            else:
                return self.async_create_entry(
                    title="",
                    data={**zone_entry.options, **user_input},
                )

        # Define zone player mode options
        zone_player_modes = [
            {"label": "Fallback (Zone player first, then rooms)", "value": ZONE_PLAYER_MODE_FALLBACK},
            {"label": "Independent (Zone player only)", "value": ZONE_PLAYER_MODE_INDEPENDENT},
            {"label": "Aggregate (All room players)", "value": ZONE_PLAYER_MODE_AGGREGATE},
        ]

        # ZONE-DIALOGS-CLEANUP-1 D2: the fallback mode sits in the collapsed
        # ``advanced`` section (FORM-CONDITIONAL-FIELDS-1).
        data_schema = vol.Schema({
            vol.Optional(
                CONF_ZONE_PLAYER_ENTITY,
                default=current_player or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="media_player")
            ),
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                vol.Optional(
                    CONF_ZONE_PLAYER_MODE,
                    default=current_mode,
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=zone_player_modes,
                        mode=selector.SelectSelectorMode.DROPDOWN
                    )
                ),
            }),
        })

        return self.async_show_form(
            step_id="zone_media",
            data_schema=data_schema,
        )

    async def async_step_zone_hvac(self, user_input=None):
        """Configure zone thermostat (v3.6.23).

        Sets the climate entity that controls this zone's HVAC.
        Falls back to room traversal if not set.
        """
        zm_result = self._get_zm_zone_data()
        zone_entry = None if zm_result else self._get_zone_entry()
        if not zm_result and not zone_entry:
            return self.async_abort(reason="zone_not_found")

        # v4.5.11: AC ramp-down per-zone fields (ac_load_sensor for Span/
        # Emporia/etc. kW sensor; ac_ramp_zone_enabled for per-zone opt-out).
        from .domain_coordinators.hvac_const import (
            CONF_HVAC_AC_LOAD_SENSOR,
            CONF_HVAC_AC_RAMP_ZONE_ENABLED,
            CONF_HVAC_THERMOSTAT_HOLD_STYLE,
            CONF_HVAC_THERMOSTAT_MIN_DELTA_F,
            DEFAULT_HVAC_AC_RAMP_ZONE_ENABLED,
            DEFAULT_HVAC_THERMOSTAT_HOLD_STYLE,
            DEFAULT_HVAC_THERMOSTAT_MIN_DELTA_F,
            HVAC_THERMOSTAT_HOLD_STYLES,
            HVAC_THERMOSTAT_MIN_DELTA_MAX_F,
            HVAC_THERMOSTAT_MIN_DELTA_MIN_F,
            HVAC_ZONE_RANGE_ALL_KEYS,
            HVAC_ZONE_RANGE_COOL_MAX_F,
            HVAC_ZONE_RANGE_COOL_MIN_F,
            HVAC_ZONE_RANGE_HEAT_MAX_F,
            HVAC_ZONE_RANGE_HEAT_MIN_F,
            HVAC_ZONE_RANGE_KEYS,
            HVAC_ZONE_RANGE_PRESETS,
            ZONE_COMFORT_RANGES_SECTION,
        )
        from .domain_coordinators.hvac_zones import (
            _min_delta_from,
            zone_range_pair_error,
        )

        errors: dict[str, str] = {}
        _range_suggest: dict | None = None
        _err_preset: str | None = None

        if zm_result:
            zm_entry, zone_name, zone_data = zm_result
            current_thermostat = zone_data.get(CONF_ZONE_THERMOSTAT)
            current_ac_load_sensor = zone_data.get(CONF_HVAC_AC_LOAD_SENSOR, "")
            current_ac_ramp_enabled = zone_data.get(
                CONF_HVAC_AC_RAMP_ZONE_ENABLED,
                DEFAULT_HVAC_AC_RAMP_ZONE_ENABLED,
            )
        else:
            current_thermostat = zone_entry.options.get(
                CONF_ZONE_THERMOSTAT,
                zone_entry.data.get(CONF_ZONE_THERMOSTAT),
            )
            current_ac_load_sensor = zone_entry.options.get(
                CONF_HVAC_AC_LOAD_SENSOR,
                zone_entry.data.get(CONF_HVAC_AC_LOAD_SENSOR, ""),
            )
            current_ac_ramp_enabled = zone_entry.options.get(
                CONF_HVAC_AC_RAMP_ZONE_ENABLED,
                zone_entry.data.get(
                    CONF_HVAC_AC_RAMP_ZONE_ENABLED,
                    DEFAULT_HVAC_AC_RAMP_ZONE_ENABLED,
                ),
            )

        _stored_zone = (
            zone_data if zm_result
            else {**zone_entry.data, **zone_entry.options}
        )

        if user_input is not None:
            user_input, _present = _flatten_sections(
                user_input, (ADVANCED_SECTION, ZONE_COMFORT_RANGES_SECTION)
            )
            # DPM-PER-ZONE-HEAT-1 §3.4 (+ fix-up A-M1/A-M2/C-G1/C-G2): the
            # per-zone comfort values belong to the THERMOSTAT.
            #  - Same thermostat: the section (when sent) is the truth;
            #    a blank pair clears, a half pair or a bad pair is an error.
            #  - Thermostat changed: values follow the NEW thermostat — a
            #    new-thermostat sibling's pairs are copied (presets it lacks
            #    are cleared), else all are cleared. A pair the user TYPED in
            #    this submit (differs from this zone's stored pair) wins and
            #    is validated like any other.
            _clear: set[str] = set()
            _new_th = user_input.get(CONF_ZONE_THERMOSTAT, current_thermostat)
            _th_changed = bool(zm_result) and _new_th != current_thermostat
            _gap = _min_delta_from({**_stored_zone, **user_input})
            _sent = ZONE_COMFORT_RANGES_SECTION in _present

            def _blank(v):
                return v is None or (isinstance(v, str) and not v.strip())

            _link_from: dict = {}
            if _th_changed and _new_th:
                _zm_zones = {**zm_entry.data, **zm_entry.options}.get("zones", {}) or {}
                for _sib_name, _sib_cfg in _zm_zones.items():
                    if _sib_name == zone_name or not isinstance(_sib_cfg, dict):
                        continue
                    if _sib_cfg.get(CONF_ZONE_THERMOSTAT) != _new_th:
                        continue
                    if any(k in _sib_cfg for k in HVAC_ZONE_RANGE_ALL_KEYS):
                        _link_from = _sib_cfg
                        break
            for _preset in HVAC_ZONE_RANGE_PRESETS:
                _hk, _ck = HVAC_ZONE_RANGE_KEYS[_preset]
                _h = user_input.pop(_hk, None) if _sent else None
                _c = user_input.pop(_ck, None) if _sent else None
                _hb, _cb = _blank(_h), _blank(_c)
                if _th_changed:
                    _typed = _sent and not (_hb and _cb) and not (
                        _h == _stored_zone.get(_hk) and _c == _stored_zone.get(_ck)
                    )
                    if not _typed:
                        if _hk in _link_from and _ck in _link_from:
                            user_input[_hk] = _link_from[_hk]
                            user_input[_ck] = _link_from[_ck]
                        else:
                            _clear.update((_hk, _ck))
                        continue
                elif not _sent:
                    continue
                if _hb and _cb:
                    _clear.update((_hk, _ck))
                    continue
                _err = (
                    "zone_range_pair_incomplete" if (_hb or _cb)
                    else zone_range_pair_error(_h, _c, _gap)
                )
                if _err is not None:
                    if not errors:
                        errors["base"] = _err
                        _err_preset = _preset
                    user_input[_hk], user_input[_ck] = _h, _c
                    continue
                user_input[_hk], user_input[_ck] = _h, _c
            if errors:
                # A-L2: re-render with EVERYTHING the user submitted.
                _range_suggest = dict(user_input)
                current_thermostat = user_input.get(CONF_ZONE_THERMOSTAT, current_thermostat)
                current_ac_load_sensor = user_input.get(
                    CONF_HVAC_AC_LOAD_SENSOR, current_ac_load_sensor)
                current_ac_ramp_enabled = user_input.get(
                    CONF_HVAC_AC_RAMP_ZONE_ENABLED, current_ac_ramp_enabled)
            elif zm_result:
                # v4.7.5 D4: HVAC fields tie to the shared thermostat. Auto-mirror
                # to sibling house zones (Option C). Capture the OLD thermostat
                # BEFORE the save so the unlink path (reassignment) can mirror
                # to the old sibling group one final time.
                old_thermostat = current_thermostat
                self._auto_mirror_to_siblings(
                    zm_entry, zone_name, dict(user_input),
                    MIRROR_KEYS_ZONE_HVAC,
                    old_thermostat=old_thermostat,
                    clear_keys=frozenset(_clear),
                )
                return await self.async_step_zone_config_menu()
            elif self._selected_zone_entry_id:
                new_zone_options = {
                    k: v for k, v in {**zone_entry.options, **user_input}.items()
                    if k not in _clear
                }
                self.hass.config_entries.async_update_entry(
                    zone_entry, options=new_zone_options
                )
                return await self.async_step_zone_config_menu()
            else:
                return self.async_create_entry(
                    title="",
                    data={
                        k: v for k, v in {**zone_entry.options, **user_input}.items()
                        if k not in _clear
                    },
                )

        # Schema build: keep existing thermostat field; add v4.5.11 fields.
        # ac_load_sensor accepts kW OR kWh sensors (we filter by device_class
        # at runtime — power preferred, but energy works if user only has
        # kWh totalizers).
        # ZONE-DIALOGS-CLEANUP-1 D2: the AC overrun fields sit in the
        # collapsed ``advanced`` section. A save with the section not sent
        # omits them, and the mirror payload only carries submitted keys,
        # so stored values on this zone and its siblings are kept (I3).
        _zmerged = (
            zone_data if zm_result
            else {**zone_entry.data, **zone_entry.options}
        )
        if _range_suggest is not None:
            _zmerged = {**_zmerged, **_range_suggest}
        schema_fields: dict = {
            vol.Optional(
                CONF_ZONE_THERMOSTAT,
                default=current_thermostat or vol.UNDEFINED,
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="climate")
            ),
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                vol.Optional(
                    CONF_HVAC_AC_LOAD_SENSOR,
                    default=current_ac_load_sensor or vol.UNDEFINED,
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain="sensor",
                        device_class=["power", "energy"],
                    )
                ),
                vol.Optional(
                    CONF_HVAC_AC_RAMP_ZONE_ENABLED,
                    default=bool(current_ac_ramp_enabled),
                ): selector.BooleanSelector(),
                # HVAC W1-C P2 (operator on-site check 2026-10-05): the
                # thermostat's own "Heat/Cool Min Delta" installer setting. A
                # range URA would send narrower than this is widened first
                # (heat kept, cool raised). Advanced; default 5 °F; range
                # HVAC_THERMOSTAT_MIN_DELTA_MIN_F..MAX_F = 3–10
                # (WIGTON-NARROW-RANGES-1; was 5–10). Below the device's own
                # gap the unit would rewrite URA's range and every hold would
                # read `manual` (fix D MED-2), so the helper text tells the
                # operator to lower the unit's setting first.
                vol.Optional(
                    CONF_HVAC_THERMOSTAT_MIN_DELTA_F,
                    default=float(_zmerged.get(
                        CONF_HVAC_THERMOSTAT_MIN_DELTA_F,
                        DEFAULT_HVAC_THERMOSTAT_MIN_DELTA_F,
                    )),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=HVAC_THERMOSTAT_MIN_DELTA_MIN_F,
                        max=HVAC_THERMOSTAT_MIN_DELTA_MAX_F, step=1,
                        unit_of_measurement="°F",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                # DPM-PER-ZONE-HEAT-1 Build 1 (operator ruling O1): how URA
                # holds a preset on a range-holding thermostat (ecobee).
                # `range` (default) = URA's numbers; `select` = the
                # thermostat's own comfort settings (option C). Mirrored.
                vol.Optional(
                    CONF_HVAC_THERMOSTAT_HOLD_STYLE,
                    default=(
                        _zmerged.get(CONF_HVAC_THERMOSTAT_HOLD_STYLE)
                        if _zmerged.get(CONF_HVAC_THERMOSTAT_HOLD_STYLE)
                        in HVAC_THERMOSTAT_HOLD_STYLES
                        else DEFAULT_HVAC_THERMOSTAT_HOLD_STYLE
                    ),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=list(HVAC_THERMOSTAT_HOLD_STYLES),
                        translation_key="hvac_thermostat_hold_style",
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
            }),
        }
        # DPM-PER-ZONE-HEAT-1 Build 2 (§3.4): "Zone comfort ranges (every
        # season)" — 8 whole-degree fields, collapsed, mirrored. A blank
        # preset inherits the house Seasonal Baseline. `suggested_value`
        # (never `default`) so an emptied field submits empty and clears.
        _rs = _range_suggest if _range_suggest is not None else _zmerged
        _range_fields: dict = {}
        for _preset in HVAC_ZONE_RANGE_PRESETS:
            for _k, _lo, _hi in (
                (HVAC_ZONE_RANGE_KEYS[_preset][0], HVAC_ZONE_RANGE_HEAT_MIN_F, HVAC_ZONE_RANGE_HEAT_MAX_F),
                (HVAC_ZONE_RANGE_KEYS[_preset][1], HVAC_ZONE_RANGE_COOL_MIN_F, HVAC_ZONE_RANGE_COOL_MAX_F),
            ):
                _v = _rs.get(_k)
                _desc = (
                    {"suggested_value": _v}
                    if _v is not None and not (isinstance(_v, str) and not _v.strip())
                    else None
                )
                _marker = (
                    vol.Optional(_k, description=_desc) if _desc else vol.Optional(_k)
                )
                _range_fields[_marker] = selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=_lo, max=_hi, step=1,
                        unit_of_measurement="°F",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                )
        schema_fields[vol.Optional(ZONE_COMFORT_RANGES_SECTION)] = _ha_section(
            vol.Schema(_range_fields), {"collapsed": True},
        )

        data_schema = vol.Schema(schema_fields)
        return self.async_show_form(
            step_id="zone_hvac",
            data_schema=data_schema,
            errors=errors,
            description_placeholders=self._zone_range_placeholders(_err_preset),
        )

    def _zone_range_placeholders(self, err_preset: str | None) -> dict[str, str]:
        """DPM-PER-ZONE-HEAT-1 fix-up G: the house value each blank comfort
        box falls back to ("72 heat / 77 cool"), read from the running HVAC
        coordinator's PresetManager (this season), and the preset a range
        error is about. Never raises; "not available" when HVAC is not up."""
        from .domain_coordinators.hvac_const import HVAC_ZONE_RANGE_PRESETS
        out: dict[str, str] = {
            "preset": (err_preset or "").capitalize(),
        }
        pm = None
        try:
            mgr = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            hvac = mgr.coordinators.get("hvac") if mgr is not None else None
            pm = getattr(hvac, "preset_manager", None) or getattr(hvac, "_preset_manager", None)
        except Exception:  # noqa: BLE001
            pm = None
        for p in HVAC_ZONE_RANGE_PRESETS:
            txt = "not available"
            try:
                if pm is not None:
                    cool, heat = pm.get_seasonal_setpoints(p)
                    txt = f"{float(heat):g} heat / {float(cool):g} cool"
            except Exception:  # noqa: BLE001
                txt = "not available"
            out[f"house_{p}"] = txt
        return out

    async def async_step_zone_energy(self, user_input=None):
        """Configure zone power/energy sensors (v4.1.0).

        Sets power and energy sensors for zone-level loads (HVAC circuits,
        subpanel meters) that aren't attributable to individual rooms.
        """
        zm_result = self._get_zm_zone_data()
        zone_entry = None if zm_result else self._get_zone_entry()
        if not zm_result and not zone_entry:
            return self.async_abort(reason="zone_not_found")

        if zm_result:
            zm_entry, zone_name, zone_data = zm_result
            current_power = zone_data.get(CONF_ZONE_POWER_SENSORS, [])
            current_energy = zone_data.get(CONF_ZONE_ENERGY_SENSORS, [])
            # v4.7.5 post-review (Reviewer B H3): capture old thermostat so the
            # unlink path can mirror to the previous sibling group one final
            # time if a thermostat reassignment is in flight in this session.
            current_thermostat = zone_data.get(CONF_ZONE_THERMOSTAT)
        else:
            current_power = zone_entry.options.get(
                CONF_ZONE_POWER_SENSORS,
                zone_entry.data.get(CONF_ZONE_POWER_SENSORS, []),
            )
            current_energy = zone_entry.options.get(
                CONF_ZONE_ENERGY_SENSORS,
                zone_entry.data.get(CONF_ZONE_ENERGY_SENSORS, []),
            )
            # Legacy entries don't carry shared-thermostat semantics.
            current_thermostat = None

        if user_input is not None:
            user_input, _present = _flatten_sections(
                user_input, (ADVANCED_SECTION,)
            )
            if zm_result:
                # v4.7.5 D4: zone power/energy sensors track the shared AC
                # sub-circuit; auto-mirror to sibling house zones.
                # v4.7.5 post-review (Reviewer B H3): pass old_thermostat so
                # the helper's unlink path mirrors energy data to the previous
                # sibling group when a thermostat reassignment happens during
                # this options-flow session.
                self._auto_mirror_to_siblings(
                    zm_entry, zone_name, dict(user_input),
                    MIRROR_KEYS_ZONE_ENERGY,
                    old_thermostat=current_thermostat,
                )
                return await self.async_step_zone_config_menu()
            elif self._selected_zone_entry_id:
                new_zone_options = {**zone_entry.options, **user_input}
                self.hass.config_entries.async_update_entry(
                    zone_entry, options=new_zone_options
                )
                return await self.async_step_zone_config_menu()
            else:
                return self.async_create_entry(
                    title="",
                    data={**zone_entry.options, **user_input},
                )

        # ZONE-DIALOGS-CLEANUP-1 D2 (O1): zone power sensors sit in the
        # collapsed ``advanced`` section. (ZONE-LIVE-POWER-ROLLUP-1: they
        # feed the zone Total Power sensor.)
        data_schema = vol.Schema({
            vol.Optional(
                CONF_ZONE_ENERGY_SENSORS,
                default=current_energy or vol.UNDEFINED,
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="energy", multiple=True)
            ),
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                vol.Optional(
                    CONF_ZONE_POWER_SENSORS,
                    default=current_power or vol.UNDEFINED,
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor", device_class="power", multiple=True)
                ),
            }),
        })

        return self.async_show_form(
            step_id="zone_energy",
            data_schema=data_schema,
        )

    async def async_step_zone_persons(self, user_input=None):
        """Configure primary persons for a zone.

        v3.18.5: Select person entities who primarily live in this zone.
        Used for pre-arrival HVAC pre-conditioning on geofence arrival.
        """
        from .domain_coordinators.hvac_const import CONF_ZONE_PERSONS

        # v3.6.0-c2.3: Try ZM flow first
        zm_result = self._get_zm_zone_data()
        zone_entry = None if zm_result else self._get_zone_entry()
        if not zm_result and not zone_entry:
            return self.async_abort(reason="zone_not_found")

        if zm_result:
            zm_entry, zone_name, zone_data = zm_result
            current_persons = zone_data.get(CONF_ZONE_PERSONS, [])

            if user_input is not None:
                # v4.7.5 D4: zone persons are per-house-zone (different
                # bedrooms have different sleepers). MIRROR_KEYS_ZONE_PERSONS
                # is empty so the helper is a no-op mirror; we use it for
                # save-path symmetry.
                _persons_payload = {
                    CONF_ZONE_PERSONS: user_input.get(CONF_ZONE_PERSONS, []),
                }
                self._auto_mirror_to_siblings(
                    zm_entry, zone_name, _persons_payload,
                    MIRROR_KEYS_ZONE_PERSONS,
                )
                return await self.async_step_zone_config_menu()

            data_schema = vol.Schema({
                vol.Optional(
                    CONF_ZONE_PERSONS,
                    default=current_persons,
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain="person",
                        multiple=True,
                    )
                ),
            })

            return self.async_show_form(
                step_id="zone_persons",
                data_schema=data_schema,
                description_placeholders={"zone_name": zone_name},
            )

        # Legacy zone entry fallback (shouldn't normally reach here)
        return self.async_abort(reason="zone_not_found")

    async def async_step_zone_cameras(self, user_input=None):
        """Configure zone cameras for face-confirmed arrivals.

        v3.19.0: Select person detection cameras in this zone's shared spaces.
        Face recognition from these cameras enables instant pre-arrival.
        """
        from .domain_coordinators.hvac_const import CONF_ZONE_CAMERAS

        zm_result = self._get_zm_zone_data()
        zone_entry = None if zm_result else self._get_zone_entry()
        if not zm_result and not zone_entry:
            return self.async_abort(reason="zone_not_found")

        if zm_result:
            zm_entry, zone_name, zone_data = zm_result
            current_cameras = zone_data.get(CONF_ZONE_CAMERAS, [])

            if user_input is not None:
                # v4.7.5 D4: zone cameras are per-house-zone (different
                # camera coverage per physical room). MIRROR_KEYS_ZONE_CAMERAS
                # is empty so the helper is a no-op mirror.
                _cameras_payload = {
                    CONF_ZONE_CAMERAS: user_input.get(CONF_ZONE_CAMERAS, []),
                }
                self._auto_mirror_to_siblings(
                    zm_entry, zone_name, _cameras_payload,
                    MIRROR_KEYS_ZONE_CAMERAS,
                )
                return await self.async_step_zone_config_menu()

            data_schema = vol.Schema({
                vol.Optional(
                    CONF_ZONE_CAMERAS,
                    default=current_cameras,
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain="binary_sensor",
                        device_class=["occupancy", "motion"],
                        multiple=True,
                    )
                ),
            })

            return self.async_show_form(
                step_id="zone_cameras",
                data_schema=data_schema,
                description_placeholders={"zone_name": zone_name},
            )

        return self.async_abort(reason="zone_not_found")

    async def async_step_zone_dynamic_preset(self, user_input=None):
        """Configure Dynamic Preset per-zone options (v4.7.1 Cycle B / v4.7.4 D3).

        v4.7.4 D3: Simplified Surface 2 default view. Bucket cells now live in
        collapsed sections (section-collapse pattern) to reduce visible knob count.

        Default-visible fields (3 settings + 2 section expanders):
        - zone_dynamic_preset_enabled (master toggle for this zone)
        - zone_dynamic_preset_offset (offset °F)
        - zone_dynamic_preset_reset_offset_guest (reset offset under guest mode)
        - zone_dynamic_preset_customize_buckets section (collapsed by default)
        - zone_dynamic_preset_sleep_enabled + sleep cells section (collapsed)

        When "Customize Bucket Ranges" section is expanded: 8 home-preset cells.
        When "Sleep Preset Ranges" section is expanded: sleep_enabled toggle + 8 cells.
        Bucket cells omitted from form when customize_buckets=False (derived at runtime).

        v4.7.5 D3 — REPLACES the v4.7.x C/H2 canonical-remap.
            The earlier hack called `iter_canonical_hvac_zones` to remap
            `_selected_zone_name` from a raw house zone ("Master Suite") to
            the canonical merged label ("Entertainment + Master Suite"), so
            DPM data was persisted under the canonical key the EC evaluation
            loop reads. v4.7.5 replaces this with:
              1. Save DPM data under the RAW house zone (whatever the picker
                 selected); mirror to sibling house zones via D4 auto-mirror.
              2. Read-side: the EC evaluation loop in energy.py resolves a
                 canonical merged name back to its constituent raw house
                 zones (see Lazy Canonical Resolution in QUALITY_CONTEXT.md).
            Per D3, this method MUST NOT import or call
            `iter_canonical_hvac_zones`. Locked by AST regression
            test_v475_d3_no_canonical_in_config_flow.
        """
        # v4.7.4.2 + v4.7.4.3: The dead selector import block was removed.
        # HA 2026.5.4+ moved selectors to homeassistant.helpers.selector;
        # the old homeassistant.components.selector path raises ModuleNotFoundError.
        # All selector imports in this file use homeassistant.helpers.selector.
        # Tombstone: do NOT reintroduce the old import path.
        # Regression guard: quality/tests/test_v4742_dead_import_removed.py
        import voluptuous as vol
        # v5.11.x cleanup: only the 4 active DPM CONF keys are imported.
        # The 17 vestigial bucket-cell + customize_buckets constants were
        # UI-stripped in v4.7.18 D1 and are no longer read at this call
        # site. Constants remain defined in energy_const.py so existing
        # entry.options rows carrying those keys survive a restart
        # (data-safe strip).
        from .domain_coordinators.energy_const import (
            CONF_ZONE_DYNAMIC_PRESET_ENABLED,
            CONF_ZONE_DYNAMIC_PRESET_OFFSET,
            CONF_ZONE_DYNAMIC_PRESET_RESET_OFFSET_GUEST,
            CONF_ZONE_DYNAMIC_PRESET_SLEEP_ENABLED,
            MIN_DEADBAND,
        )

        MIN_TEMP = 60.0
        MAX_TEMP = 90.0
        SLEEP_FLOOR = 74.0

        # v4.7.5 D3: NO canonical remap here. _selected_zone_name is the raw
        # house zone the user picked in async_step_manage_zones (e.g.,
        # "Master Suite"). DPM saves persist under that raw key; siblings
        # receive identical data via D4 auto-mirror; the EC evaluation loop
        # resolves canonical→constituent at read time (Lazy Canonical
        # Resolution — see QUALITY_CONTEXT.md). This method must not import
        # `iter_canonical_hvac_zones` — enforced by test_v475_d3.
        zm_result = self._get_zm_zone_data()
        if not zm_result:
            return self.async_abort(reason="zone_not_found")

        zm_entry, zone_name, zone_data = zm_result
        # v4.7.5 post-review (B-H3): unlink-path old_thermostat for DPM.
        current_thermostat = zone_data.get(CONF_ZONE_THERMOSTAT)

        if user_input is not None:
            # v4.7.18 D1: Surface 2 schema collapsed to 4 top-level fields
            # (enabled, offset, reset_guest, sleep_enabled). The bucket-cell
            # sections and `customize_buckets` toggle are stripped — bucket
            # cells in entry.options are preserved (data-safe) but no longer
            # editable on this surface. Validation reduces to the validator
            # function's enabled-only stub (D2). Cross-field bucket validation
            # is no longer reachable because there are no bucket fields.
            # v4.7.18 fix-up B-L1: dead `errors`/`async_show_form` branch
            # removed — no codepath populates `errors` under the 4-field
            # shape, so the error-render branch was unreachable. Voluptuous
            # coercion failures still surface via HA's data-entry-flow
            # plumbing.
            # FORM-CONDITIONAL-FIELDS-1: flatten the ``advanced`` section
            # first (reset-for-guest + sleep live there); any other nested
            # dict is still dropped.
            flat, _present = _flatten_sections(user_input, (ADVANCED_SECTION,))
            zone_update = {k: v for k, v in flat.items()
                           if not isinstance(v, dict)}
            _LOGGER.info(
                "DPM Surface 2 saved zone=%s (v4.7.18 D1: 4-field surface)",
                zone_name,
            )
            self._auto_mirror_to_siblings(
                zm_entry, zone_name, zone_update, MIRROR_KEYS_ZONE_DPM,
                old_thermostat=current_thermostat,
            )
            return await self.async_step_zone_config_menu()

        # Initial render: use zone_data as defaults
        # v5.11.x cleanup: render call reduced to the 4 active conf_keys.
        data_schema = self._build_dynamic_preset_schema(
            zone_data, zone_data,
            MIN_TEMP, MAX_TEMP,
            conf_enabled=CONF_ZONE_DYNAMIC_PRESET_ENABLED,
            conf_offset=CONF_ZONE_DYNAMIC_PRESET_OFFSET,
            conf_reset_guest=CONF_ZONE_DYNAMIC_PRESET_RESET_OFFSET_GUEST,
            conf_sleep_enabled=CONF_ZONE_DYNAMIC_PRESET_SLEEP_ENABLED,
        )
        return self.async_show_form(
            step_id="zone_dynamic_preset",
            data_schema=data_schema,
            description_placeholders={"zone_name": zone_name},
        )

    # =========================================================================
    # Zone Delete Flow (D1/D2) — remove a zone from the ZM zones dict, sweep
    # entity/device registry, purge zone-keyed DB rows, unassign rooms.
    # =========================================================================

    def _get_zone_entity_unique_id_prefixes(
        self, zone_name: str, zone_id: str | None,
    ) -> tuple[list[str], list[str]]:
        """Return (name-keyed, id-keyed) unique_id prefixes for a zone.

        Zone Delete Flow D2: single source of truth for the entity registry
        sweep. Enumerated from grep of the live source per the plan's
        institutional-context §2. Any new zone unique_id must extend one of
        these lists — the D3 post-sweep tripwire logs a WARNING if any
        registry entity survives, catching missed patterns.
        """
        from homeassistant.util import slugify
        zslug = slugify(zone_name)
        # Name-keyed prefixes:
        #   - {DOMAIN}_zone_{zone_name}_  → aggregation.py 3539..5587
        #     (13 unique_ids: _occupied, _anyone, _safety_alert, _avg_temp,
        #     _avg_humidity, _temp_delta, _humidity_delta, _total_power,
        #     _energy_today, _energy_cost_today, _cost_per_hour, _active_rooms,
        #     _identified_people, _last_identified_person, _last_identified_time)
        #   - {DOMAIN}_zone_{zslug}_       → aggregation.py:5619
        #     `_zone_{zone_slug}_presence_status` (the single slug-keyed
        #     entity — verified by grep of `zone_{zone_slug}` and
        #     `_zone_{zslug}_` in the source). Fix-up R11: prefix is NOT
        #     dead, exactly one entity family matches — keep AND document.
        #   - {DOMAIN}_{zslug}_presence_mode → select.py:297
        name_prefixes = [
            f"{DOMAIN}_zone_{zone_name}_",
            f"{DOMAIN}_zone_{zslug}_",
            f"{DOMAIN}_{zslug}_presence_mode",
        ]
        id_prefixes: list[str] = []
        if zone_id:
            # Id-keyed HVAC family (button/number/binary_sensor/sensor).
            id_prefixes = [
                f"{DOMAIN}_hvac_ac_ramp_start_{zone_id}",
                f"{DOMAIN}_hvac_ac_ramp_stop_{zone_id}",
                f"{DOMAIN}_hvac_ac_ramp_reset_{zone_id}",
                f"{DOMAIN}_hvac_ac_kwh_threshold_{zone_id}",
                f"{DOMAIN}_hvac_zone_{zone_id}_",
                f"{DOMAIN}_hvac_coordinator_{zone_id}_status",
                f"{DOMAIN}_hvac_zone_preset_{zone_id}",
                f"{DOMAIN}_hvac_ac_ramp_state_{zone_id}",
                f"{DOMAIN}_hvac_ac_ramp_last_action_{zone_id}",
                f"{DOMAIN}_hvac_ac_ramp_kwh_rate_{zone_id}",
                f"{DOMAIN}_dynamic_preset_active_bucket_{zone_id}",
                f"{DOMAIN}_dynamic_preset_range_{zone_id}",
                # ZONE-DELETE-ORPHAN-HVAC-SENSORS-1: sensor.py AC-reset /
                # durability families (added after the delete flow shipped).
                f"{DOMAIN}_hvac_ac_reset_day_count_{zone_id}",
                f"{DOMAIN}_hvac_ac_reset_night_count_{zone_id}",
                f"{DOMAIN}_hvac_ac_reset_last_outcome_{zone_id}",
                f"{DOMAIN}_hvac_ac_ramp_durability_rate_{zone_id}",
            ]
        return name_prefixes, id_prefixes

    @staticmethod
    def _zone_uid_matches(
        uid: str, name_prefixes: list[str], id_prefixes: list[str],
    ) -> bool:
        """Delimited prefix match for the zone-delete sweep/preview/tripwire.

        ZONE-DELETE-ORPHAN-HVAC-SENSORS-1: a bare ``startswith`` let the
        ``zone_1`` prefixes match ``zone_10``'s entities. A prefix that
        already ends in ``_`` is its own delimiter; any other prefix must
        match the whole unique_id or be followed by ``_``.
        """
        for p in (*name_prefixes, *(id_prefixes or ())):
            if p.endswith("_"):
                if uid.startswith(p):
                    return True
            elif uid == p or uid.startswith(p + "_"):
                return True
        return False

    def _resolve_zone_id_for_delete(
        self, zone_name: str, has_thermostat: bool = False,
    ) -> tuple[str | None, str]:
        """Reverse-map zone_name → zone_id via live HVAC ZoneManager.

        Returns ``(zone_id, status)`` where status is one of:
          - ``"resolved"``    — found; zone_id is a real ``zone_N``.
          - ``"husk"``        — no thermostat configured; None is
                                the correct answer.
          - ``"coord_down"``  — thermostat IS configured but HVAC
                                coordinator/ZM unavailable; caller
                                MUST treat this as an ERROR and abort
                                (fix-up R7 / A-MED-2 — silently
                                degrading a thermostat-carrying zone to
                                the husk path would skip id-keyed table
                                purge and leak rows).
          - ``"unknown"``     — thermostat configured but no matching
                                zone_id in ZoneManager (e.g. zone
                                thermostat not yet discovered). Same
                                caller contract as ``coord_down``.
        """
        # Fix-up B-HIGH-2 (activate deliberately): the legacy
        # ``hass.data[DOMAIN]["hvac_coordinator"]`` slot is NOT populated
        # in prod — canonical lookup is via
        # ``CoordinatorManager.coordinators["hvac"]`` (see
        # ``domain_coordinators/optimization.py:346-360``, "CM is
        # authoritative"; ``switch.py:510`` for the pattern). Before this
        # fix, every delete resolved (None, "husk") → D3 snapshot was a
        # live no-op, and a thermostat-carrying delete would abort at R7
        # (``coord_down``) — which is why the collision never surfaced
        # via this path in prior deploys. Fixing the lookup ACTIVATES
        # real zone_id resolution for future deletes (id-keyed purge will
        # actually run). This is safe now because the D1 guard (post
        # fix-up Fix 1) protects shared-thermostat zones from mis-prune;
        # this is the plan's intended end-state.
        try:
            domain_data = self.hass.data.get(DOMAIN, {}) or {}
            hvac = None
            cm = domain_data.get("coordinator_manager")
            if cm is not None:
                coords = getattr(cm, "coordinators", None) or {}
                hvac = coords.get("hvac")
            if hvac is None:
                # Legacy slot fallback (empty in prod; kept for tests).
                hvac = domain_data.get("hvac_coordinator")
            if hvac is None:
                return (None, "coord_down" if has_thermostat else "husk")
            zm = getattr(hvac, "zone_manager", None) or getattr(hvac, "_zone_manager", None)
            if zm is None:
                return (None, "coord_down" if has_thermostat else "husk")
            for zid, zs in zm.zones.items():
                zname = getattr(zs, "zone_name", "") or ""
                if zname == zone_name:
                    return (zid, "resolved")
                if " + " in zname and zone_name in [p.strip() for p in zname.split(" + ")]:
                    return (zid, "resolved")
            return (None, "unknown" if has_thermostat else "husk")
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "zone_id resolve failed for zone=%s", zone_name, exc_info=True,
            )
            return (None, "coord_down" if has_thermostat else "husk")

    async def _summarize_zone_deletion(
        self, zone_name: str,
    ) -> dict[str, Any]:
        """Read-only pre-delete summary for the confirm screen.

        Returns keys: n_entities, n_rooms, n_db_rows, n_tables,
        room_entry_ids, thermostat_entity, zone_id, resolve_status,
        is_legacy, is_shared_thermostat.

        Fix-up R6 / A-HIGH-2: ``n_db_rows`` is now the REAL sum of
        rows across the six zone-keyed tables via the new
        ``async_count_zone_rows`` DAO — not a table-count. This lets
        the confirm screen tell the operator the truth.
        """
        from homeassistant.helpers import entity_registry as er
        er_reg = er.async_get(self.hass)

        # Find zone config.
        zone_cfg: dict[str, Any] = {}
        is_legacy = False
        zm_entry = self._find_zone_manager_entry()
        if zm_entry is not None:
            merged = {**zm_entry.data, **zm_entry.options}
            zone_cfg = (merged.get("zones", {}) or {}).get(zone_name, {}) or {}
        else:
            is_legacy = True
        thermostat = zone_cfg.get(CONF_ZONE_THERMOSTAT)
        has_therm = bool(thermostat)
        zone_id, resolve_status = self._resolve_zone_id_for_delete(
            zone_name, has_thermostat=has_therm,
        )

        # Shared-thermostat detection (fix-up A-MED-4): another zone in
        # the ZM dict has the SAME thermostat entity ⇒ deleting this
        # zone shrinks the canonical "A + B" pair to a single zone.
        is_shared_thermostat = False
        if has_therm and zm_entry is not None:
            merged = {**zm_entry.data, **zm_entry.options}
            for other_name, other_cfg in (merged.get("zones", {}) or {}).items():
                if other_name == zone_name:
                    continue
                if (other_cfg or {}).get(CONF_ZONE_THERMOSTAT) == thermostat:
                    is_shared_thermostat = True
                    break

        name_prefixes, id_prefixes = self._get_zone_entity_unique_id_prefixes(
            zone_name, zone_id,
        )
        n_entities = 0
        try:
            for ent in er_reg.entities.values():
                if ent.platform != DOMAIN:
                    continue
                uid = ent.unique_id or ""
                if self._zone_uid_matches(uid, name_prefixes, id_prefixes):
                    n_entities += 1
        except Exception:  # noqa: BLE001
            _LOGGER.debug("entity count failed", exc_info=True)

        # Room reassignment count
        room_entry_ids: list[str] = []
        try:
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                if entry.data.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_ROOM:
                    continue
                rz = entry.options.get(CONF_ZONE) or entry.data.get(CONF_ZONE)
                if rz == zone_name:
                    room_entry_ids.append(entry.entry_id)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("room count failed", exc_info=True)

        # Real DB row counts (fix-up R6 / A-HIGH-2 / C-LOW-2).
        n_db_rows = 0
        # 3 name-keyed + 6 id-keyed (ac_reset_state, egress_state, ac_ramp_events,
        # hvac_excursion_state, hvac_excursion_events, hvac_evidence_shadow) —
        # mirrors database.async_delete_zone_data (was a stale '3').
        n_tables = 3 + (6 if zone_id else 0)
        try:
            db = self.hass.data.get(DOMAIN, {}).get("database")
            if db is not None:
                counts = await db.async_count_zone_rows(zone_name, zone_id)
                n_db_rows = sum(counts.values())
        except Exception:  # noqa: BLE001
            _LOGGER.debug("db count failed", exc_info=True)

        return {
            "n_entities": n_entities,
            "n_rooms": len(room_entry_ids),
            "n_db_rows": n_db_rows,
            "n_tables": n_tables,
            "room_entry_ids": room_entry_ids,
            "thermostat_entity": thermostat,
            "zone_id": zone_id,
            "resolve_status": resolve_status,
            "is_legacy": is_legacy,
            "is_shared_thermostat": is_shared_thermostat,
        }

    async def async_step_zone_delete_confirm(self, user_input=None):
        """Zone Delete Flow D1: confirm screen with real counts + typed name.

        Plain-language wording, no config-key jargon. Menu wording rule:
        "Remove this zone?" title, plain English body, "cannot be undone"
        stated once. Requires typing the zone name to prevent fat-fingering.
        """
        zone_name = getattr(self, "_selected_zone_name", None)
        if not zone_name:
            return self.async_abort(reason="zone_not_found")

        # Legacy ENTRY_TYPE_ZONE entry: refuse and point to HA native delete
        # (D2 assertion: never reload the parent entry).
        zm_entry = self._find_zone_manager_entry()
        if zm_entry is None:
            return self.async_abort(reason="zone_delete_legacy_use_native")

        # Fix-up A-MED-4: if a legacy ENTRY_TYPE_ZONE entry with the SAME
        # name coexists with the ZM entry, warn — the ZM options mutation
        # will not clean it up, and after the ZM zone is gone the legacy
        # entry may confuse discovery. Non-fatal; delete proceeds.
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE:
                if entry.data.get(CONF_ZONE_NAME, "") == zone_name:
                    _LOGGER.warning(
                        "Zone delete: legacy ENTRY_TYPE_ZONE entry with same "
                        "name '%s' coexists (entry_id=%s). ZM delete will not "
                        "touch it; delete it manually if unused.",
                        zone_name, entry.entry_id,
                    )

        summary = await self._summarize_zone_deletion(zone_name)

        # Fix-up R7 / A-MED-2: thermostat present but zone_id unresolvable
        # is an ERROR, not a husk fall-through. Silently degrading to husk
        # here would skip id-keyed table purge for a real thermostat zone.
        if summary["resolve_status"] in ("coord_down", "unknown") and (
            summary.get("thermostat_entity")
        ):
            _LOGGER.warning(
                "Zone delete refused: thermostat=%r configured but zone_id "
                "unresolvable (status=%s). HVAC coordinator may be down or "
                "the thermostat entity was not discovered. Try again after "
                "HA/URA stabilizes.",
                summary.get("thermostat_entity"), summary["resolve_status"],
            )
            return self.async_abort(reason="zone_delete_hvac_not_ready")

        errors: dict[str, str] = {}

        if user_input is not None:
            typed = user_input.get("confirm_zone_name")
            if not _check_zone_confirm_name(typed, zone_name):
                errors["base"] = "confirm_name_mismatch"
            else:
                await self._delete_zone(zm_entry, zone_name, precomputed=summary)
                return self.async_abort(reason="zone_removed")

        placeholders = {
            "zone_name": zone_name,
            "n_entities": str(summary["n_entities"]),
            "n_rooms": str(summary["n_rooms"]),
            "n_db_rows": str(summary["n_db_rows"]),
            "n_tables": str(summary["n_tables"]),
        }
        return self.async_show_form(
            step_id="zone_delete_confirm",
            data_schema=vol.Schema({
                vol.Required("confirm_zone_name"): str,
            }),
            description_placeholders=placeholders,
            errors=errors,
        )

    async def _delete_zone(
        self, zm_entry, zone_name: str,
        precomputed: dict[str, Any] | None = None,
    ) -> None:
        """Zone Delete Flow D2: atomic zone removal helper.

        Ordering (per plan §D2 + review fix-ups):
          0. Safety assertion — never reload parent entry.
          1. Acquire per-hass ``zm_options_lock`` (R10 / B-MED-2) — an
             options RMW must not race a concurrent delete or add.
          2. Snapshot (zone_cfg, thermostat, zone_id, room list). Reuses
             ``precomputed`` when the caller already ran ``_summarize``
             (fix-up A-LOW-1 — avoids double scan).
          3. Entity registry sweep (name-keyed + id-keyed patterns).
          4. Device registry removal (identifier zone_{zone_name}) —
             guarded by "no foreign entities remain" check
             (fix-up A-MED-5).
          5. Room reassignment: single ``async_update_entry`` call
             mutating BOTH ``data`` AND ``options`` (fix-up R3 /
             A-HIGH-1 / Bug Class #14). CONF_ZONE writes are covered
             by the ROOM suppress-allowlist (fix-up R2) so this does
             NOT storm per-room reloads.
          6. DB purge via ``async_delete_zone_data`` DAO (BEFORE the
             tripwire so BEFORE the reload-triggering options mutation
             — fix-up A-LOW-3 places the tripwire before the mutation).
          7. Post-sweep tripwire WARNING for any surviving matches
             (BEFORE options mutation so the tripwire sees pre-reload
             state, not a reload-window transient).
          8. Options mutation LAST (single ``async_update_entry``): the
             ZM entry's update-listener (``_async_update_listener``,
             __init__.py:4694) schedules the reload — DO NOT re-add an
             explicit ``async_create_task(async_reload(...))`` here
             (fix-up R1 / B-CRIT-1).
          9. Dispatch ``SIGNAL_ZM_ZONES_UPDATED`` so HVAC + presence
             prune their in-memory zone state AND rewrite the HVAC
             zone-state store (else next boot RESURRECTS the zone via
             hvac.py:503 ``restore_state_snapshot`` — fix-up R4 /
             B-HIGH-1 + B-HIGH-2).
        """
        from homeassistant.helpers import (
            device_registry as dr,
            entity_registry as er,
            dispatcher,
        )
        from .domain_coordinators.signals import SIGNAL_ZM_ZONES_UPDATED

        # Step 0: SAFETY — never operate on non-ZM entry.
        assert zm_entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ZONE_MANAGER, (
            "Zone Delete Flow: refusing to operate on non-ZM entry — "
            "legacy ENTRY_TYPE_ZONE must use HA native delete"
        )

        # Step 1: reentrancy lock (fix-up R10 / B-MED-2).
        lock_bag = self.hass.data.setdefault(DOMAIN, {})
        lock = lock_bag.get("zm_options_lock")
        if lock is None:
            import asyncio as _asyncio
            lock = _asyncio.Lock()
            lock_bag["zm_options_lock"] = lock
        if lock.locked():
            _LOGGER.warning(
                "Zone delete for %r contending with another ZM options RMW "
                "— serializing", zone_name,
            )
        async with lock:
            # D3: capture confirm-time zone_id snapshot from the locked
            # body so the dispatch payload uses the SAME value the
            # summary logged, not a post-mutation re-resolve.
            confirm_time_zone_id = await self._delete_zone_locked(
                zm_entry, zone_name, precomputed,
            )
            # Post-hoc row count sanity (fix-up A-MED-1). Any survivor
            # row for the deleted zone is a WARNING — the DAO reported
            # 0 by construction, so a non-zero here is either a race,
            # a schema drift, or a missed column.
            try:
                db = self.hass.data.get(DOMAIN, {}).get("database")
                if db is not None:
                    # Fix-up A-MED-2 / B-MED-1: reuse confirm-time snapshot
                    # rather than re-resolving post-mutation (the ZM entry
                    # has already been rewritten + reloaded; a second
                    # resolve is prone to drift and cost a lookup).
                    post = await db.async_count_zone_rows(
                        zone_name, confirm_time_zone_id,
                    )
                    lingering = sum(post.values())
                    if lingering:
                        _LOGGER.warning(
                            "Zone delete post-purge sanity: %d rows still "
                            "reference zone=%r (per-table=%s)",
                            lingering, zone_name, post,
                        )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("post-purge sanity failed", exc_info=True)

        # Step 9: dispatch AFTER the lock is released so subscribers can
        # take their own hass.data locks without deadlocking on ours.
        # D3: use confirm-time snapshot rather than re-resolving.
        try:
            dispatcher.async_dispatcher_send(
                self.hass, SIGNAL_ZM_ZONES_UPDATED,
                {"deleted_zone_name": zone_name, "deleted_zone_id": confirm_time_zone_id},
            )
            _LOGGER.info(
                "Zone delete signal dispatched: zone=%r zone_id=%r",
                zone_name, confirm_time_zone_id,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "SIGNAL_ZM_ZONES_UPDATED dispatch failed for zone=%r",
                zone_name, exc_info=True,
            )

    async def _delete_zone_locked(
        self, zm_entry, zone_name: str,
        precomputed: dict[str, Any] | None,
    ) -> str | None:
        """Body of ``_delete_zone`` executed under ``zm_options_lock``.

        Split so the lock scope is obvious and so the tripwire /
        post-hoc counts run inside the lock but the dispatcher fire
        happens outside (see caller).
        """
        from homeassistant.helpers import (
            device_registry as dr,
            entity_registry as er,
        )

        # Step 2: snapshot (reuse precomputed if the caller ran summary).
        summary = precomputed or await self._summarize_zone_deletion(zone_name)
        zone_id = summary["zone_id"]
        room_entry_ids: list[str] = summary["room_entry_ids"]
        _LOGGER.info(
            "Zone delete starting: zone=%r zone_id=%r resolve=%s "
            "entities=%d rooms=%d db_rows=%d shared_thermostat=%s",
            zone_name, zone_id, summary.get("resolve_status"),
            summary["n_entities"], summary["n_rooms"], summary["n_db_rows"],
            summary.get("is_shared_thermostat"),
        )

        # Step 3: entity registry sweep.
        er_reg = er.async_get(self.hass)
        name_prefixes, id_prefixes = self._get_zone_entity_unique_id_prefixes(
            zone_name, zone_id,
        )
        removed = 0
        try:
            for ent in list(er_reg.entities.values()):
                if ent.platform != DOMAIN:
                    continue
                uid = ent.unique_id or ""
                if self._zone_uid_matches(uid, name_prefixes, id_prefixes):
                    try:
                        er_reg.async_remove(ent.entity_id)
                        removed += 1
                    except Exception:  # noqa: BLE001
                        _LOGGER.debug(
                            "entity_registry remove failed for %s",
                            ent.entity_id, exc_info=True,
                        )
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "Entity registry sweep raised for zone=%r", zone_name,
                exc_info=True,
            )
        _LOGGER.info("Zone delete: removed %d entity registry entries", removed)

        # Step 4: device registry — guarded (fix-up A-MED-5).
        try:
            dev_reg = dr.async_get(self.hass)
            dev = dev_reg.async_get_device(
                identifiers={(DOMAIN, f"zone_{zone_name}")}
            )
            if dev is not None:
                # Refuse removal if any foreign-platform entity is still
                # bound to this device (e.g. an operator's HA scene/
                # automation attached an entity to this zone device).
                # Skipping is safer than nuking third-party wiring.
                foreign = [
                    e.entity_id for e in er_reg.entities.values()
                    if getattr(e, "device_id", None) == dev.id
                    and e.platform != DOMAIN
                ]
                if foreign:
                    _LOGGER.warning(
                        "Zone delete: device %s has %d foreign-platform "
                        "entity(ies) still bound (%s) — skipping device "
                        "removal to avoid orphaning third-party entities.",
                        dev.id, len(foreign), foreign[:5],
                    )
                else:
                    dev_reg.async_remove_device(dev.id)
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "Device registry remove failed for zone=%r", zone_name,
                exc_info=True,
            )

        # Step 5: reassign rooms (fix-up R3 / A-HIGH-1 / Bug Class #14).
        # Clear CONF_ZONE from BOTH ``data`` AND ``options`` in a SINGLE
        # ``async_update_entry`` call so the production read predicate
        # ``.options.get(CONF_ZONE) or .data.get(CONF_ZONE)`` returns
        # falsy. Clearing only ``options`` leaves a stale zone name in
        # ``data`` and the read expression still returns it.
        for room_entry_id in room_entry_ids:
            try:
                room_entry = self.hass.config_entries.async_get_entry(
                    room_entry_id
                )
                if room_entry is None:
                    continue
                if room_entry.data.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_ROOM:
                    continue
                new_data = dict(room_entry.data)
                new_options = dict(room_entry.options)
                new_data[CONF_ZONE] = ""
                new_options[CONF_ZONE] = ""
                self.hass.config_entries.async_update_entry(
                    room_entry,
                    data=new_data,
                    options=new_options,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.warning(
                    "Room reassignment failed for %s", room_entry_id,
                    exc_info=True,
                )

        # Step 6: DB purge via new DAO.
        try:
            db = self.hass.data.get(DOMAIN, {}).get("database")
            if db is not None:
                await db.async_delete_zone_data(zone_name, zone_id)
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "DB purge failed for zone=%r zone_id=%r", zone_name, zone_id,
                exc_info=True,
            )

        # Step 7: post-sweep tripwire BEFORE the reload-triggering options
        # mutation (fix-up A-LOW-3). Any survivor here indicates a missed
        # unique_id pattern; the reload-window would otherwise re-populate
        # transient state and mask the tripwire.
        try:
            survivors: list[str] = []
            for ent in er_reg.entities.values():
                if ent.platform != DOMAIN:
                    continue
                uid = ent.unique_id or ""
                if self._zone_uid_matches(uid, name_prefixes, id_prefixes):
                    survivors.append(ent.entity_id)
            if survivors:
                _LOGGER.warning(
                    "Zone delete tripwire: %d registry entities survived "
                    "sweep for zone=%r — missed unique_id pattern? %s",
                    len(survivors), zone_name, survivors[:10],
                )
        except Exception:  # noqa: BLE001
            pass

        # Step 8: options mutation LAST (single call). The ZM entry's
        # update-listener (__init__.py:4694) sees a non-suppressed change
        # and schedules an untracked ``async_reload`` (line 4814).
        # DO NOT re-add an explicit ``async_create_task(async_reload(...))``
        # here — reload is triggered by _async_update_listener via
        # ``async_update_entry`` (fix-up R1 / B-CRIT-1: the pre-review
        # build fired it twice → concurrent reload race).
        merged = {**zm_entry.data, **zm_entry.options}
        current_zones = merged.get("zones", {}) or {}
        new_zones = {k: v for k, v in current_zones.items() if k != zone_name}
        self.hass.config_entries.async_update_entry(
            zm_entry,
            options={**zm_entry.options, "zones": new_zones},
        )

        # D3: return confirm-time zone_id snapshot for dispatch.
        return zone_id

    def _build_dynamic_preset_schema(
        self, source_data: dict, current_data: dict,
        min_temp: float, max_temp: float,
        *,
        conf_enabled: str,
        conf_offset: str,
        conf_reset_guest: str,
        conf_sleep_enabled: str,
    ) -> "vol.Schema":
        """Build the voluptuous schema for zone_dynamic_preset step (Surface 2).

        v4.7.18 D1 stripped the 16 per-bucket cells (8 home + 8 sleep) AND
        the customize_buckets toggle from the rendered form. v5.11.x
        cleanup removes them from the signature too — the schema now
        collapses to the 4 fields that drive runtime behavior:
          - conf_enabled        (zone enable)
          - conf_offset         (per-zone offset °F)
          - conf_reset_guest    (reset offset when guest mode active)
          - conf_sleep_enabled  (apply sleep-window pinning)

        Bucket cells remain in entry.options (data preserved — strip is
        UI-only). The CONF constants remain defined in energy_const.py
        for options-dict restore compatibility.

        source_data: zone_data from ZM entry (persisted values)
        current_data: user_input on re-render (or source_data on first load)
        """
        import voluptuous as vol
        CONF_ENABLED = conf_enabled
        CONF_OFFSET = conf_offset
        CONF_RESET_GUEST = conf_reset_guest
        CONF_SLEEP_ENABLED = conf_sleep_enabled

        def _f(key, default):
            v = current_data.get(key, source_data.get(key))
            return float(v) if v is not None else default

        def _b(key, default):
            v = current_data.get(key, source_data.get(key))
            return bool(v) if v is not None else default

        # v4.7.18 D1: schema collapses to 4 top-level fields. The
        # customize_buckets_section + sleep_section blocks are removed
        # along with the 16 cells they wrapped. _customize_buckets_value
        # (v4.7.4.3 lazy derivation) deleted with them — dead code under
        # the new shape.
        return vol.Schema({
            vol.Optional(CONF_ENABLED, default=_b(CONF_ENABLED, False)): bool,
            vol.Optional(CONF_OFFSET, default=_f(CONF_OFFSET, 0.0)): vol.All(
                vol.Coerce(float), vol.Range(min=0.0, max=3.0)
            ),
            # ZONE-DIALOGS-CLEANUP-1 D2: guest reset + sleep ranges sit in
            # the collapsed ``advanced`` section (FORM-CONDITIONAL-FIELDS-1).
            # Factory defaults mirror dynamic_preset.py (reset True, sleep
            # False).
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                vol.Optional(
                    CONF_RESET_GUEST,
                    default=_b(CONF_RESET_GUEST, True),
                ): bool,
                vol.Optional(
                    CONF_SLEEP_ENABLED,
                    default=_b(CONF_SLEEP_ENABLED, False),
                ): bool,
            }),
        })

    # =========================================================================
    # ROOM OPTIONS (for room entries)
    # =========================================================================

    async def async_step_basic_setup(self, user_input=None):
        """Reconfigure basic setup."""
        errors: dict[str, str] = {}
        if user_input is not None:
            # ROOM-NAME-UNIQUE-1: reject a rename whose CONF_ROOM_NAME
            # (trimmed, case-insensitive) matches ANOTHER room entry.
            # Renaming to your own name / case-only variant is allowed
            # (exclude_entry_id skips self). Blank name mirrors the
            # create-path behaviour (same error key).
            if CONF_ROOM_NAME in user_input:
                proposed = (user_input.get(CONF_ROOM_NAME) or "").strip()
                if not proposed:
                    errors["base"] = "name_required"
                elif _room_name_collides(
                    self._get_all_room_entries(), proposed,
                    exclude_entry_id=self._config_entry.entry_id,
                ):
                    errors["base"] = "room_name_exists"
                else:
                    # Persist the TRIMMED name (title + downstream slugs
                    # consume this verbatim; keep create + rename paths
                    # consistent).
                    user_input[CONF_ROOM_NAME] = proposed
        if user_input is not None and not errors:
            # ROOM-NAME-DESYNC-1 D1 site 1: rename must write through to
            # entry.data (not just entry.options) so every downstream
            # reader — presence tracker (presence.py:2864-2876,
            # data-only), aggregation zone lookup (aggregation.py:502,
            # data-first + options-fallback), substrate buckets,
            # `_ROOM_SUPPRESS_KEYS` CONF_ZONE suppression branch — converges
            # on ONE string in ONE reload cycle. See
            # docs/planning/PLANNING_room_rename_writethrough.md §D1.
            #
            # Recipe (plan rev-2 C1+M1): SINGLE combined
            # `async_update_entry(data=, options=, title=)` call, then
            # `async_abort` — never `async_create_entry` (that would
            # issue a second entry write via HA's OptionsFlow contract
            # and fire the update-listener twice).
            try:
                merged_options = {**self._config_entry.options, **user_input}
                merged_data = dict(self._config_entry.data)
                # ROOM-ZONE-FIELD-NO-SYNC-1: snapshot the pre-write zone
                # BEFORE the update so _sync_room_zone_to_zm can remove the
                # room from its PRIOR zone\'s CONF_ZONE_ROOMS list on a
                # zone change. Reads the same options-first-then-data
                # predicate used by every downstream consumer.
                _pre_zone = (
                    self._config_entry.options.get(CONF_ZONE)
                    or self._config_entry.data.get(CONF_ZONE)
                    or ""
                )
                # Write through the join-key fields §4.3 confirms have
                # live cross-coordinator readers.
                if CONF_ROOM_NAME in user_input:
                    merged_data[CONF_ROOM_NAME] = user_input[CONF_ROOM_NAME]
                if CONF_ZONE in user_input:
                    merged_data[CONF_ZONE] = user_input[CONF_ZONE]
                new_title = user_input.get(
                    CONF_ROOM_NAME,
                    self._config_entry.data.get(
                        CONF_ROOM_NAME, self._config_entry.title
                    ),
                )
                _LOGGER.debug(
                    "basic_setup save: entry_id=%s, options_keys=%d, "
                    "input_keys=%d, merged_options=%d, writethrough=%s",
                    self._config_entry.entry_id,
                    len(self._config_entry.options),
                    len(user_input),
                    len(merged_options),
                    sorted(
                        k for k in (CONF_ROOM_NAME, CONF_ZONE)
                        if k in user_input
                    ),
                )
                self.hass.config_entries.async_update_entry(
                    self._config_entry,
                    data=merged_data,
                    options=merged_options,
                    title=new_title,
                )
                _LOGGER.info(
                    "Room options saved (rename write-through): "
                    "entry_id=%s title=%s",
                    self._config_entry.entry_id, new_title,
                )
                # ROOM-ZONE-FIELD-NO-SYNC-1: propagate the room\'s CONF_ZONE
                # into the ZM entry\'s CONF_ZONE_ROOMS index so zone-side
                # consumers (presence.py:3044, hvac_zones.py:270) see the
                # room\'s current membership. Idempotent no-op when the ZM
                # already agrees. Also removes the room from its PRIOR
                # zone\'s list on a zone change (using _pre_zone snapshot).
                _sync_room_zone_to_zm(
                    self.hass, self._config_entry, old_zone=_pre_zone,
                )
                return self.async_abort(reason="reconfigure_successful")
            except Exception:
                _LOGGER.exception("basic_setup save FAILED")
                raise

        room_types = [
            {"label": "Bedroom", "value": ROOM_TYPE_BEDROOM},
            {"label": "Closet", "value": ROOM_TYPE_CLOSET},
            {"label": "Bathroom", "value": ROOM_TYPE_BATHROOM},
            {"label": "Media Room / Entertainment", "value": ROOM_TYPE_MEDIA_ROOM},
            {"label": "Garage / Workshop", "value": ROOM_TYPE_GARAGE},
            {"label": "Utility Room", "value": ROOM_TYPE_UTILITY},
            {"label": "Common Area (Living/Dining)", "value": ROOM_TYPE_COMMON_AREA},
            {"label": "Generic Room", "value": ROOM_TYPE_GENERIC},
            {"label": "Infrastructure (Always-On Equipment)", "value": ROOM_TYPE_INFRASTRUCTURE},
            # HVAC-ZONE-CONDITIONING-DEMAND-1 D4: hallway = CIRCULATION exclusion for HVAC-occupancy.
            {"label": "Hallway (Circulation — excluded from HVAC occupancy)", "value": ROOM_TYPE_HALLWAY},
        ]

        # Get existing zones for combo selector
        existing_zones = self._get_existing_zones()
        zone_options = [{"label": z, "value": z} for z in sorted(existing_zones)]

        # Build schema - zone field as combo selector if zones exist
        schema_fields = {
            vol.Required(
                CONF_ROOM_NAME,
                default=self._get_current(CONF_ROOM_NAME)
            ): selector.TextSelector(),
            vol.Required(
                CONF_ROOM_TYPE,
                default=self._get_current(CONF_ROOM_TYPE, ROOM_TYPE_GENERIC)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=room_types, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_AREA_ID,
                default=self._get_current(CONF_AREA_ID)
            ): selector.AreaSelector(),
        }
        
        # Zone field - combo selector if zones exist, text selector otherwise
        current_zone = self._get_current(CONF_ZONE) or ""
        if zone_options:
            schema_fields[vol.Optional(
                CONF_ZONE,
                default=current_zone if current_zone else vol.UNDEFINED
            )] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=zone_options,
                    custom_value=False,
                    mode=selector.SelectSelectorMode.DROPDOWN
                )
            )
        else:
            schema_fields[vol.Optional(
                CONF_ZONE,
                default=current_zone if current_zone else vol.UNDEFINED
            )] = selector.TextSelector()
        
        # Shared space settings
        # v3.20.1 D4: Conditional fields — detail fields only shown when toggle is on
        schema_fields[vol.Optional(
            CONF_SHARED_SPACE,
            default=self._get_current(CONF_SHARED_SPACE, False)
        )] = selector.BooleanSelector()

        if self._get_current(CONF_SHARED_SPACE, False):
            schema_fields[vol.Optional(
                CONF_SHARED_SPACE_AUTO_OFF_HOUR,
                default=self._get_current(CONF_SHARED_SPACE_AUTO_OFF_HOUR, DEFAULT_SHARED_SPACE_AUTO_OFF_HOUR)
            )] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=23, step=1,
                    unit_of_measurement="hour (0-23)",
                    mode=selector.NumberSelectorMode.BOX,
                )
            )
            # SHARED-SPACE-AUTO-OFF-FAILSAFE-1: end of the vacancy-gated
            # night window (exclusive). Equal to the auto-off hour = the
            # one-hour window (old behaviour).
            schema_fields[vol.Optional(
                CONF_SHARED_SPACE_AUTO_OFF_CUTOFF_HOUR,
                default=self._get_current(
                    CONF_SHARED_SPACE_AUTO_OFF_CUTOFF_HOUR,
                    DEFAULT_SHARED_SPACE_AUTO_OFF_CUTOFF_HOUR,
                )
            )] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=23, step=1,
                    unit_of_measurement="hour (0-23)",
                    mode=selector.NumberSelectorMode.BOX,
                )
            )
            # Retired — no effect (SHARED-SPACE-AUTO-OFF-FAILSAFE-1 D4).
            schema_fields[vol.Optional(
                CONF_SHARED_SPACE_WARNING,
                default=self._get_current(CONF_SHARED_SPACE_WARNING, True)
            )] = selector.BooleanSelector()

        schema_fields[vol.Required(
            CONF_OCCUPANCY_TIMEOUT,
            default=self._get_current(CONF_OCCUPANCY_TIMEOUT, DEFAULT_OCCUPANCY_TIMEOUT)
        )] = selector.NumberSelector(
            selector.NumberSelectorConfig(min=60, max=3600, unit_of_measurement="seconds", mode=selector.NumberSelectorMode.BOX)
        )

        schema_fields[vol.Optional(
            CONF_OCCUPANCY_DEBOUNCE,
            default=self._get_current(CONF_OCCUPANCY_DEBOUNCE, DEFAULT_OCCUPANCY_DEBOUNCE)
        )] = selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0, max=2000, step=50,
                unit_of_measurement="ms",
                mode=selector.NumberSelectorMode.BOX,
            )
        )

        # v4.7.2 D4: Per-room guest designation fields
        schema_fields[vol.Optional(
            CONF_ROOM_IS_GUEST_ROOM,
            default=self._get_current(CONF_ROOM_IS_GUEST_ROOM, False),
        )] = selector.BooleanSelector()

        schema_fields[vol.Optional(
            CONF_ROOM_GUEST_OCCUPANCY_THRESHOLD_MIN,
            default=self._get_current(CONF_ROOM_GUEST_OCCUPANCY_THRESHOLD_MIN, 30),
        )] = selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=5, max=240, step=5,
                unit_of_measurement="min",
                mode=selector.NumberSelectorMode.BOX,
            )
        )

        data_schema = vol.Schema(schema_fields)

        return self.async_show_form(
            step_id="basic_setup",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={"name": "Reconfigure basic setup"},
        )

    async def async_step_sensors(self, user_input=None):
        """Reconfigure sensors."""
        errors = {}
        
        if user_input is not None:
            # FORM-CONDITIONAL-FIELDS-1 §3 (rev 4, H2): flatten first. The
            # JSON field sits in the collapsed ``advanced`` section; when
            # that section was not sent, treat it as the stored JSON
            # submitted unchanged (same text the form pre-fills), so the
            # JSON-only trust_class / failure_mode survive and dropdown
            # edits still apply on top. A section that WAS sent with the
            # field cleared still clears it.
            user_input, _present = _flatten_sections(
                user_input, (ADVANCED_SECTION,)
            )
            if (
                ADVANCED_SECTION not in _present
                and "sensor_capabilities_json" not in user_input
            ):
                _stored_caps = (
                    self._get_current(CONF_SENSOR_CAPABILITIES, {}) or {}
                )
                user_input["sensor_capabilities_json"] = (
                    json.dumps(_stored_caps, indent=2, sort_keys=True)
                    if _stored_caps
                    else ""
                )
            # Own area in scanner_areas is meaningless and demotes the room
            # off direct BLE (person_coordinator._direct_ble_rooms): strip it.
            if CONF_SCANNER_AREAS in user_input:
                user_input[CONF_SCANNER_AREAS] = strip_own_area(
                    user_input[CONF_SCANNER_AREAS],
                    self._get_current(CONF_AREA_ID),
                )
            # Validate at least one occupancy detection method
            motion = user_input.get(CONF_MOTION_SENSORS, [])
            mmwave = user_input.get(CONF_MMWAVE_SENSORS, [])
            occupancy = user_input.get(CONF_OCCUPANCY_SENSORS, [])

            if not motion and not mmwave and not occupancy:
                errors["base"] = "no_occupancy_sensors"
            else:
                # SENSOR-CAPABILITY-1 D4: parse+validate the JSON blob
                # BEFORE the general save; a bad payload rejects the
                # step without touching persisted options.
                #
                # senscap UX v2 (2026-08-10 operator Q2): also fold
                # per-entity dropdown selections (keys `caps_kind__<entity>`)
                # into the JSON payload. Rules:
                #   * a selection equal to the entity's CONF-derived
                #     default writes NOTHING for that entity (byte-
                #     identity: no-op selections must not persist);
                #   * a non-default selection produces / updates the
                #     entity's `{"kind": ...}` entry, preserving any
                #     existing `trust_class` / `failure_mode` from the
                #     JSON payload (dropdown wins on `kind` conflict).
                raw_caps = user_input.pop(
                    "sensor_capabilities_json", "",
                ) or ""
                raw_caps = raw_caps.strip()
                # Collect dropdown selections (pop so they aren't
                # stored raw in options).
                #
                # SENSOR-FORM-PLAIN-TEXT-1: the "Not sure (safe default)"
                # option carries the sentinel value ``__default__`` — it
                # means "no override; use the role/model default". We
                # substitute it with the entity's derived default kind so
                # the existing "selection equals default" no-op path runs
                # unchanged (preserves co-stored trust_class, drops a
                # kind-only override).
                _dropdown_selections: dict[str, str] = {}
                _CAPS_KIND_DEFAULT = "__default__"
                for _uk in list(user_input.keys()):
                    if isinstance(_uk, str) and _uk.startswith("caps_kind__"):
                        _entity = _uk[len("caps_kind__"):]
                        _val = user_input.pop(_uk)
                        if _val == _CAPS_KIND_DEFAULT:
                            # Resolve to the CONF-list-derived default so
                            # the dropdown-merge loop below hits the
                            # existing no-op branch.
                            try:
                                from .domain_coordinators.sensor_capability \
                                    import (  # noqa: PLC0415
                                        derive_capability as _dc_resolve,
                                    )
                                _resolved = _dc_resolve(
                                    {
                                        CONF_MOTION_SENSORS: motion,
                                        CONF_MMWAVE_SENSORS: mmwave,
                                        CONF_OCCUPANCY_SENSORS: occupancy,
                                    },
                                    _entity,
                                )
                                _val = _resolved.kind if _resolved else None
                            except Exception:  # noqa: BLE001
                                _val = None
                        if _val:  # ignore empty/None
                            _dropdown_selections[_entity] = _val
                # SENSCAP-ORPHAN-1 (2026-08-20): the entity set as of THIS
                # submission. A capability declaration — whether authored in
                # the JSON blob or produced by a per-entity dropdown — is
                # meaningless once its entity has been removed from all three
                # CONF lists, and `validate_capabilities_payload` rejects it
                # ("entity is not in this room's motion / mmwave / occupancy
                # CONF lists"). Because the dropdowns are rendered from the
                # PRE-EDIT lists, removing any sensor re-submits a
                # `caps_kind__<removed entity>` selection, which the fold loop
                # below turned into an orphan declaration — so the save was
                # rejected, the form re-rendered with the same stale dropdown,
                # and the removal could never be completed. Operator report
                # 2026-08-20: "I cannot clear the camera person sensor. This
                # error shows no matter what I do."
                #
                # Dropping the declaration is the correct semantics, not a
                # workaround: the operator has just said this entity is no
                # longer wired into the room, and the validator's own error
                # text tells them to fix it by editing the CONF lists — which
                # is exactly what they did.
                _entities_now: set = (
                    set(motion or []) | set(mmwave or []) | set(occupancy or [])
                )
                caps_payload: dict = {}
                if raw_caps:
                    try:
                        import json as _json  # noqa: PLC0415
                        parsed = _json.loads(raw_caps)
                    except Exception:  # noqa: BLE001
                        errors["base"] = "sensor_capabilities_invalid_json"
                        parsed = None
                    if parsed is not None:
                        if not isinstance(parsed, dict):
                            errors["base"] = (
                                "sensor_capabilities_invalid_json"
                            )
                        else:
                            # SENSCAP-ORPHAN-1: prune declarations whose
                            # entity is no longer wired in THIS submission,
                            # before validating. Only de-wired entities are
                            # dropped — every other key, and every co-stored
                            # `trust_class` / `failure_mode`, is untouched, so
                            # a submission that removes nothing is
                            # byte-identical to the pre-fix behaviour.
                            _pruned = [
                                _e for _e in parsed
                                if _e not in _entities_now
                            ]
                            if _pruned:
                                parsed = {
                                    _k: _v for _k, _v in parsed.items()
                                    if _k in _entities_now
                                }
                                _LOGGER.info(
                                    "sensor_capabilities: dropped %d "
                                    "declaration(s) for entities removed "
                                    "from this room's CONF lists: %s",
                                    len(_pruned), sorted(_pruned),
                                )
                            # Validate against THIS submission's sensor
                            # lists (not the persisted ones) so a
                            # simultaneous CONF-list edit is honoured.
                            from .domain_coordinators.sensor_capability \
                                import (  # noqa: PLC0415
                                    validate_capabilities_payload,
                                )
                            v_errors = validate_capabilities_payload(
                                {
                                    CONF_MOTION_SENSORS: motion,
                                    CONF_MMWAVE_SENSORS: mmwave,
                                    CONF_OCCUPANCY_SENSORS: occupancy,
                                },
                                parsed,
                            )
                            if v_errors:
                                errors["base"] = (
                                    "sensor_capabilities_invalid"
                                )
                                _LOGGER.warning(
                                    "sensor_capabilities validation "
                                    "rejected: %s", v_errors,
                                )
                            else:
                                caps_payload = parsed
                # senscap UX v2: fold dropdowns AFTER JSON parse but
                # BEFORE the final validate. Dropdown wins on `kind`.
                if not errors and _dropdown_selections:
                    # SENSCAP-ORPHAN-1: recomputed here rather than reused
                    # from the enclosing scope on purpose. This region is
                    # extracted VERBATIM and exec'd standalone by
                    # test_v4516_failsafe_freshness._extract_merge_block
                    # (production source is that test's oracle), so it must
                    # not reference names bound outside the block — the same
                    # constraint that makes it elide its own relative import
                    # there. motion / mmwave / occupancy ARE seeded into that
                    # namespace, so deriving from them keeps the block
                    # self-contained and the value identical.
                    _entities_now = (
                        set(motion or [])
                        | set(mmwave or [])
                        | set(occupancy or [])
                    )
                    from .domain_coordinators.sensor_capability import (  # noqa: PLC0415
                        derive_capability,
                        validate_capabilities_payload as _vcp,
                    )
                    room_cfg_view = {
                        CONF_MOTION_SENSORS: motion,
                        CONF_MMWAVE_SENSORS: mmwave,
                        CONF_OCCUPANCY_SENSORS: occupancy,
                        # derive_capability reads overrides from this key;
                        # pass an empty view so its "default" is the raw
                        # CONF-list-derived kind (not the current override).
                    }
                    for _entity, _kind in _dropdown_selections.items():
                        # SENSCAP-ORPHAN-1: the dropdowns were rendered from
                        # the PRE-EDIT lists, so a sensor the operator just
                        # removed still submits a selection here. Without this
                        # guard `derive_capability` returns None for it (rule 3
                        # — not part of the room's Tier-1 wiring), the
                        # `_kind == _default_kind` no-op branch is missed, and
                        # the else-branch below writes an orphan declaration
                        # that the re-validate then rejects — wedging the form
                        # so the removal can never be saved. Skip de-wired
                        # entities and drop any declaration they still carry.
                        if _entity not in _entities_now:
                            caps_payload.pop(_entity, None)
                            continue
                        # Compute the CONF-derived default for this entity.
                        _default_cap = derive_capability(
                            room_cfg_view, _entity,
                        )
                        _default_kind = (
                            _default_cap.kind if _default_cap else None
                        )
                        if _kind == _default_kind:
                            # No-op selection: preserve any co-stored
                            # metadata (`trust_class` / `failure_mode`
                            # etc.) from the JSON payload. If the
                            # existing entry contains ONLY `kind`
                            # (nothing else the operator authored via
                            # JSON), drop it entirely — the dropdown
                            # already matches the CONF-derived default,
                            # so a kind-only override is redundant.
                            # Otherwise leave the entry intact: the
                            # kind that was authored is by construction
                            # the default, and the co-stored keys are
                            # meaningful to preserve. MED-B2 fix
                            # (2026-08-10): the prior
                            # `caps_payload.pop(_entity, None)` deleted
                            # a JSON-authored `trust_class` on any
                            # unchanged-dropdown save.
                            _existing = caps_payload.get(_entity) or {}
                            if isinstance(_existing, dict):
                                _residual = {
                                    k: v for k, v in _existing.items()
                                    if k != "kind"
                                }
                                if not _residual:
                                    caps_payload.pop(_entity, None)
                                # else: leave existing entry intact so
                                # co-stored metadata survives (the
                                # validator requires `kind` to be
                                # present when the entry is present).
                            else:
                                caps_payload.pop(_entity, None)
                            continue
                        existing = caps_payload.get(_entity) or {}
                        if not isinstance(existing, dict):
                            existing = {}
                        existing = dict(existing)
                        existing["kind"] = _kind
                        caps_payload[_entity] = existing
                    # Re-validate the merged payload (through the SAME
                    # validator, not a fork) — dropdown could introduce
                    # a motion→mmwave/occupancy remap that must reject.
                    v_errors2 = _vcp(
                        {
                            CONF_MOTION_SENSORS: motion,
                            CONF_MMWAVE_SENSORS: mmwave,
                            CONF_OCCUPANCY_SENSORS: occupancy,
                        },
                        caps_payload,
                    )
                    if v_errors2:
                        errors["base"] = "sensor_capabilities_invalid"
                        _LOGGER.warning(
                            "sensor_capabilities (post-dropdown-merge) "
                            "validation rejected: %s", v_errors2,
                        )
            # URA-SENSOR-TUNING-1 Phase A (Rev 2): fold per-field radar
            # dropdown selections (keys `radar_<field>__<entity_id>`) into
            # a per-entity dict. A field whose value is the LEAVE_AS_IS
            # sentinel is OMITTED entirely — absent key = URA never writes.
            # Non-ZK/ZX binary_sensors never render these fields, but the
            # family guard in `async_send_radar_settings` is the backstop.
            _radar_new: dict[str, dict] = {}
            try:
                from .domain_coordinators.radar_tuning import (  # noqa: PLC0415
                    LEAVE_AS_IS_SENTINEL as _RT_LEAVE,
                    MANAGED_FIELDS as _RT_FIELDS,
                )
            except Exception:  # noqa: BLE001
                _RT_LEAVE = "__leave_as_is__"
                _RT_FIELDS = (
                    "motion_sensitivity", "static_sensitivity",
                    "detection_distance", "fading_time",
                )
            for _uk in list(user_input.keys()):
                if not isinstance(_uk, str) or not _uk.startswith("radar_"):
                    continue
                # Shape: radar_<field>__<entity_id>
                _rest = _uk[len("radar_"):]
                if "__" not in _rest:
                    continue
                _field, _eid = _rest.split("__", 1)
                _val = user_input.pop(_uk)
                if _field not in _RT_FIELDS:
                    continue
                if _val is None or _val == _RT_LEAVE or _val == "":
                    continue
                # Dropdown values are stored as strings by SelectSelector.
                # Coerce to int (sensitivity, fading seconds) or float
                # (distance metres); keep raw on parse failure.
                _coerced: Any = _val
                if isinstance(_val, str):
                    try:
                        if _field == "detection_distance":
                            _coerced = float(_val)
                        else:
                            _coerced = int(_val)
                    except ValueError:
                        _coerced = _val
                _radar_new.setdefault(_eid, {})[_field] = _coerced

            # Review fix (4): carry forward saved radar settings for
            # entities still in CONF_MMWAVE_SENSORS whose fields didn't
            # render this time (resolution transiently failed — e.g. the
            # entity registry lookup returned None, or the number.*
            # sibling wasn't found). Without this, a save would silently
            # DROP the operator's prior picks for an unaffected radar.
            try:
                from .domain_coordinators.radar_tuning import (  # noqa: PLC0415
                    resolve_zk_zx_tuning_entities as _rt_resolve_cf,
                )
                _radar_saved_cf = (
                    self._config_entry.options.get(CONF_RADAR_SETTINGS)
                    or self._config_entry.data.get(CONF_RADAR_SETTINGS)
                    or {}
                )
                _mmwave_submitted = set(mmwave or [])
                for _s_eid, _s_fields in (_radar_saved_cf or {}).items():
                    if (
                        not isinstance(_s_eid, str)
                        or not isinstance(_s_fields, dict)
                    ):
                        continue
                    if _s_eid not in _mmwave_submitted:
                        continue  # entity removed — intentionally drop
                    try:
                        _resolved_cf = _rt_resolve_cf(self.hass, _s_eid) or {}
                    except Exception:  # noqa: BLE001
                        _resolved_cf = {}
                    for _f, _v in _s_fields.items():
                        if _f not in _RT_FIELDS:
                            continue
                        if _f in _radar_new.get(_s_eid, {}):
                            continue  # operator just set it — new wins
                        if _f in _resolved_cf:
                            continue  # field rendered → user_input is truth
                        _radar_new.setdefault(_s_eid, {})[_f] = _v
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "radar_settings: carry-forward skipped (non-fatal)",
                    exc_info=True,
                )

            if not errors:
                try:
                    merged = {**self._config_entry.options, **user_input}
                    # Empty string → absent (byte-identical fallback).
                    if caps_payload:
                        merged[CONF_SENSOR_CAPABILITIES] = caps_payload
                    else:
                        merged.pop(CONF_SENSOR_CAPABILITIES, None)
                    # Radar settings: previous dict for diff is the prior
                    # saved value; new dict is the folded form above.
                    _radar_prev = (
                        self._config_entry.options.get(CONF_RADAR_SETTINGS)
                        or self._config_entry.data.get(CONF_RADAR_SETTINGS)
                        or {}
                    )
                    if _radar_new:
                        merged[CONF_RADAR_SETTINGS] = _radar_new
                    else:
                        merged.pop(CONF_RADAR_SETTINGS, None)
                    # Send one number.set_value per CHANGED managed field.
                    # Scheduled as a background task so the options-flow
                    # save returns promptly; the send path is fire-and-
                    # forget (blocking=False in the service call).
                    # Only schedule when the saved radar dict actually
                    # changed. Review fix (3): all-sentinel on a fresh
                    # install (prev=={} AND new=={}) must not fire the
                    # send path; the diff helper short-circuits anyway,
                    # but gating here keeps the "sends nothing" invariant
                    # observable at the schedule site.
                    if _radar_new != _radar_prev:
                        try:
                            from .domain_coordinators.radar_tuning import (  # noqa: PLC0415
                                async_send_radar_settings as _rt_send,
                            )
                            self.hass.async_create_task(
                                _rt_send(
                                    self.hass,
                                    previous_settings=_radar_prev,
                                    new_settings=_radar_new,
                                ),
                            )
                        except Exception:  # noqa: BLE001 — never break save on send
                            _LOGGER.warning(
                                "radar_settings: failed to schedule send",
                                exc_info=True,
                            )
                    # v5.37.0/v5.37.1: explicit-clear control for the otherwise
                    # unclearable optional single-entity selectors (temperature,
                    # humidity, illuminance, water_leak). An optional
                    # EntitySelector with a current-value default is
                    # UNCLEARABLE (empty submissions rejected; omitting the key
                    # refills the default — true in the HA UI too). We write an
                    # explicit EMPTY options override (not a pop): consumers
                    # merge {**data, **options}, values may also live in
                    # entry.data, and an empty options value wins the merge and
                    # is falsy at every `if <sensor>:` guard.
                    clear_map = {
                        "temperature": CONF_TEMPERATURE_SENSOR,
                        "humidity": CONF_HUMIDITY_SENSOR,
                        "illuminance": CONF_ILLUMINANCE_SENSOR,
                        "water_leak": CONF_WATER_LEAK_SENSOR,
                    }
                                  # Precedence: a field selected for CLEAR wins over a new pick
                                  # made in the SAME submit (explicit clear beats accidental leftover).
                    for choice in merged.pop("clear_sensor_fields", []) or []:
                        conf_key = clear_map.get(choice)
                        if conf_key:
                            merged[conf_key] = ""
                    _LOGGER.debug("sensors save: entry_id=%s, merged_keys=%d",
                                  self._config_entry.entry_id, len(merged))
                    return self.async_create_entry(title="", data=merged)
                except Exception:
                    _LOGGER.exception("sensors save FAILED")
                    raise

        door_types = [
            {"label": "Interior Door (room-to-room)", "value": DOOR_TYPE_INTERIOR},
            {"label": "Egress Door (exterior/security)", "value": DOOR_TYPE_EGRESS},
        ]

        # A-NIT-5 (2026-08-10): compute the sensor-capabilities default
        # once (was called twice inline in the schema).
        _caps_default = self._get_current(CONF_SENSOR_CAPABILITIES, {}) or {}

        # senscap UX v2 (2026-08-10 operator Q2): one SelectSelector per
        # currently-configured sensor entity, options = plain-language primary kinds + any kind already in use by an override
        # with friendly labels, default = the entity's current effective
        # kind (via `derive_capability`). Selections write into
        # CONF_SENSOR_CAPABILITIES; the JSON textarea remains the escape
        # hatch for trust_class / failure_mode. Dropdown wins on `kind`
        # conflict (documented in the field description below).
        _motion_now = list(self._get_current(CONF_MOTION_SENSORS, []) or [])
        _mmwave_now = list(self._get_current(CONF_MMWAVE_SENSORS, []) or [])
        _occ_now = list(self._get_current(CONF_OCCUPANCY_SENSORS, []) or [])
        _entities_for_dropdowns: list[str] = []
        _seen: set[str] = set()
        for _lst in (_motion_now, _mmwave_now, _occ_now):
            for _eid in _lst:
                if _eid and _eid not in _seen:
                    _seen.add(_eid)
                    _entities_for_dropdowns.append(_eid)

        from .domain_coordinators.sensor_capability import (  # noqa: PLC0415
            derive_capability as _derive_cap_ui,
        )
        _room_cfg_view_ui = {
            CONF_MOTION_SENSORS: _motion_now,
            CONF_MMWAVE_SENSORS: _mmwave_now,
            CONF_OCCUPANCY_SENSORS: _occ_now,
            CONF_SENSOR_CAPABILITIES: _caps_default,
        }
        # SENSOR-FORM-PLAIN-TEXT-1 (2026-10-11): plain-English option
        # labels for the "What can it see?" per-entity dropdown. The
        # sentinel ``CAPS_KIND_DEFAULT`` means "Not sure (safe default)" —
        # writes no override; the submit handler treats it as a no-op (same
        # path as "selection equals derived default"). Kinds beyond the
        # four primary options stay reachable ONLY if an existing override
        # is still using them (so we don't silently drop an operator's
        # stored value) — enumerated from ``_caps_default`` live.
        CAPS_KIND_DEFAULT = "__default__"
        _primary_kind_options = [
            {"value": CAPS_KIND_DEFAULT, "label": "Not sure (safe default)"},
            {"value": "motion", "label": "Movement only"},
            {"value": "mmwave", "label": "People sitting still"},
            {"value": "bed", "label": "Bed or seat"},
        ]
        _extra_kind_labels = {
            "pir": "Movement only (PIR)",
            "pir_split": "Movement only (split PIR)",
            "occupancy": "Combined sensor",
            "camera_presence": "Camera person detection",
            "ble_presence": "Phone presence (BLE)",
        }

        schema_dict: dict = {}
        schema_dict[vol.Optional(
            CONF_MOTION_SENSORS,
            default=self._get_current(CONF_MOTION_SENSORS, []),
        )] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
        )
        schema_dict[vol.Optional(
            CONF_MMWAVE_SENSORS,
            default=self._get_current(CONF_MMWAVE_SENSORS, []),
        )] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
        )
        schema_dict[vol.Optional(
            CONF_OCCUPANCY_SENSORS,
            default=self._get_current(CONF_OCCUPANCY_SENSORS, []),
        )] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
        )

        # Per-entity capability dropdowns (senscap UX v2). Field key is
        # `caps_kind__<entity_id>`; parsed by the submit handler above.
        # Default = the entity's current effective kind (override-honouring
        # via `derive_capability`); selecting the same value writes NOTHING.
        # Enumerate "extra" kinds reachable because an existing override
        # already uses them (preserve on save; see rule above).
        _override_kinds_in_use: set[str] = set()
        for _entry in (_caps_default or {}).values():
            if isinstance(_entry, dict):
                _k = _entry.get("kind")
                if isinstance(_k, str):
                    _override_kinds_in_use.add(_k)
        _primary_values = {_o["value"] for _o in _primary_kind_options}
        _extra_options = [
            {"value": _k, "label": _extra_kind_labels.get(_k, _k)}
            for _k in sorted(_override_kinds_in_use)
            if _k not in _primary_values
        ]

        for _eid in _entities_for_dropdowns:
            # Default to the sentinel (Not sure) when the operator has
            # authored NO override for this entity; show the stored kind
            # otherwise so an existing override round-trips visibly.
            _stored = (_caps_default or {}).get(_eid)
            _stored_kind = (
                _stored.get("kind") if isinstance(_stored, dict) else None
            )
            if _stored_kind:
                _default_sel = _stored_kind
            else:
                _default_sel = CAPS_KIND_DEFAULT
            # Dropdown options = primary + any extras this entity needs
            # (so the stored kind is always selectable).
            _opts = list(_primary_kind_options)
            if (
                _stored_kind
                and _stored_kind not in _primary_values
                and _stored_kind not in {_o["value"] for _o in _extra_options}
            ):
                _opts.append({
                    "value": _stored_kind,
                    "label": _extra_kind_labels.get(_stored_kind, _stored_kind),
                })
            _opts.extend(_extra_options)
            schema_dict[vol.Optional(
                f"caps_kind__{_eid}", default=_default_sel,
            )] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_opts,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    custom_value=False,
                ),
            )

        # URA-SENSOR-TUNING-1 Phase A (Rev 2): per-ZK/ZX "Radar settings"
        # block. For every entity in CONF_MMWAVE_SENSORS whose device
        # family resolves to zigbee_zk_zx, render four named-bucket
        # dropdowns (plain labels per feedback_label_style_guide;
        # feedback_configurability_clarity named buckets). Each field
        # defaults "Leave as is" — absent from the saved dict means URA
        # never writes it. Range buckets clip to the live number.*
        # entity's `max` so Long reflects the firmware's real limit.
        try:
            from .domain_coordinators.radar_tuning import (  # noqa: PLC0415
                FIELD_MOTION_SENSITIVITY as _RT_F_MOTION,
                FIELD_STATIC_SENSITIVITY as _RT_F_STATIC,
                FIELD_DETECTION_DISTANCE as _RT_F_DIST,
                FIELD_FADING_TIME as _RT_F_FADE,
                LEAVE_AS_IS_SENTINEL as _RT_LEAVE,
                MOTION_SENSITIVITY_BUCKETS as _RT_B_MOTION,
                STATIC_SENSITIVITY_BUCKETS as _RT_B_STATIC,
                FADING_TIME_BUCKETS as _RT_B_FADE,
                clipped_distance_buckets as _rt_distance_buckets,
                resolve_zk_zx_tuning_entities as _rt_resolve,
            )
            _radar_saved: dict = self._get_current(CONF_RADAR_SETTINGS, {}) or {}

            # Plain-English field labels (feedback_label_style_guide:
            # no nerd words, short). Each option label carries its
            # field so the four dropdowns on a single radar are
            # distinguishable at a glance ("Moving people: High" etc).
            # Dynamic field keys like `radar_motion_sensitivity__<eid>`
            # have no translation entry; without this prefix every
            # dropdown would just show "High / Medium / Low" with no
            # indication of which setting it controls.
            _FIELD_LABEL = {
                _RT_F_MOTION: "Moving people",
                _RT_F_STATIC: "Still people",
                _RT_F_DIST: "Watch distance",
                _RT_F_FADE: "Hold time",
            }

            def _mk_option(field_label, bucket_map, unit=""):
                opts = [{
                    "value": _RT_LEAVE,
                    "label": f"{field_label}: Leave as is",
                }]
                for label, value in bucket_map.items():
                    _b = label.replace("_", " ").title()
                    opts.append({
                        "value": str(value),
                        "label": f"{field_label}: {_b} ({value}{unit})",
                    })
                return opts

            # Review fix (5): if the step is being re-rendered after an
            # error, the operator's un-saved radar picks come back on
            # ``user_input``. Prefer those over the saved dict so the
            # dropdowns don't silently revert to "Leave as is".
            _ui = user_input if isinstance(user_input, dict) else {}

            for _zk_eid in _mmwave_now or []:
                _resolved = _rt_resolve(self.hass, _zk_eid)
                if not _resolved:
                    continue
                _entity_saved = _radar_saved.get(_zk_eid) or {}
                if not isinstance(_entity_saved, dict):
                    _entity_saved = {}

                def _default_for(field, _eid=_zk_eid, _saved=_entity_saved):
                    _k = f"radar_{field}__{_eid}"
                    if _k in _ui:
                        _uv = _ui.get(_k)
                        if _uv is not None:
                            return str(_uv)
                    v = _saved.get(field)
                    if v is None:
                        return _RT_LEAVE
                    return str(v)

                def _opts_with_saved(bucket_map, field, unit="",
                                     _eid=_zk_eid, _saved=_entity_saved):
                    """Build options, adding the saved value as an
                    extra option if it's not already in bucket_map
                    (review fix 6: don't let an out-of-bucket saved
                    distance get rejected by the SelectSelector)."""
                    opts = _mk_option(_FIELD_LABEL[field], bucket_map, unit=unit)
                    v = _saved.get(field)
                    if v is None:
                        return opts
                    _vs = str(v)
                    if any(o["value"] == _vs for o in opts):
                        return opts
                    opts.append({
                        "value": _vs,
                        "label": f"{_FIELD_LABEL[field]}: Saved ({v}{unit})",
                    })
                    return opts

                # Motion sensitivity
                if _RT_F_MOTION in _resolved:
                    schema_dict[vol.Optional(
                        f"radar_{_RT_F_MOTION}__{_zk_eid}",
                        default=_default_for(_RT_F_MOTION),
                    )] = selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=_opts_with_saved(
                                _RT_B_MOTION, _RT_F_MOTION,
                            ),
                            mode=selector.SelectSelectorMode.DROPDOWN,
                            custom_value=False,
                        ),
                    )
                # Still-person sensitivity
                if _RT_F_STATIC in _resolved:
                    schema_dict[vol.Optional(
                        f"radar_{_RT_F_STATIC}__{_zk_eid}",
                        default=_default_for(_RT_F_STATIC),
                    )] = selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=_opts_with_saved(
                                _RT_B_STATIC, _RT_F_STATIC,
                            ),
                            mode=selector.SelectSelectorMode.DROPDOWN,
                            custom_value=False,
                        ),
                    )
                # How far it watches — buckets clipped to live max.
                if _RT_F_DIST in _resolved:
                    _dist_bk = _rt_distance_buckets(
                        self.hass, _resolved.get(_RT_F_DIST),
                    )
                    schema_dict[vol.Optional(
                        f"radar_{_RT_F_DIST}__{_zk_eid}",
                        default=_default_for(_RT_F_DIST),
                    )] = selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=_opts_with_saved(
                                _dist_bk, _RT_F_DIST, unit=" m",
                            ),
                            mode=selector.SelectSelectorMode.DROPDOWN,
                            custom_value=False,
                        ),
                    )
                # Hold time after last movement
                if _RT_F_FADE in _resolved:
                    schema_dict[vol.Optional(
                        f"radar_{_RT_F_FADE}__{_zk_eid}",
                        default=_default_for(_RT_F_FADE),
                    )] = selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=_opts_with_saved(
                                _RT_B_FADE, _RT_F_FADE, unit=" s",
                            ),
                            mode=selector.SelectSelectorMode.DROPDOWN,
                            custom_value=False,
                        ),
                    )
        except Exception:  # noqa: BLE001 — never break the sensors step on radar UI
            _LOGGER.debug(
                "radar_settings: schema build skipped (non-fatal)",
                exc_info=True,
            )

        data_schema = vol.Schema({**schema_dict,
            # v3.2.4: Scanner areas for sparse scanner homes
            vol.Optional(
                CONF_SCANNER_AREAS,
                default=strip_own_area(
                    self._get_current(CONF_SCANNER_AREAS, []),
                    self._get_current(CONF_AREA_ID),
                )
            ): selector.AreaSelector(
                selector.AreaSelectorConfig(multiple=True)
            ),
            # v4.7.16 D4: Per-room camera-presence opt-out
            vol.Optional(
                CONF_DISABLE_CAMERA_PRESENCE,
                default=self._get_current(
                    CONF_DISABLE_CAMERA_PRESENCE, DEFAULT_DISABLE_CAMERA_PRESENCE
                ),
            ): selector.BooleanSelector(),
            # Room-camera fusion (2026-08-01): NEW key CONF_ROOM_CAMERAS
            # (mirrors initial-setup step).
            vol.Optional(
                CONF_ROOM_CAMERAS,
                default=self._get_current(CONF_ROOM_CAMERAS, []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(multiple=True)
            ),
            vol.Optional(
                CONF_TEMPERATURE_SENSOR, 
                default=self._get_current(CONF_TEMPERATURE_SENSOR) or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
            ),
            vol.Optional(
                CONF_HUMIDITY_SENSOR, 
                default=self._get_current(CONF_HUMIDITY_SENSOR) or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="humidity")
            ),
            vol.Optional(
                CONF_ILLUMINANCE_SENSOR, 
                default=self._get_current(CONF_ILLUMINANCE_SENSOR) or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="illuminance")
            ),
            vol.Optional(
                CONF_DOOR_SENSORS, 
                default=self._get_current(CONF_DOOR_SENSORS) or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", device_class=["door", "opening"])
            ),
            vol.Optional(
                CONF_DOOR_TYPE, 
                default=self._get_current(CONF_DOOR_TYPE, DOOR_TYPE_INTERIOR)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=door_types, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_WINDOW_SENSORS,
                default=self._get_current(CONF_WINDOW_SENSORS) or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", device_class=["window", "door", "opening", "garage_door"])
            ),
            # v4.7.8 D1: Per-room egress flag (see initial install for rationale).
            vol.Optional(
                CONF_IS_EGRESS_WINDOW,
                default=self._get_current(CONF_IS_EGRESS_WINDOW, DEFAULT_IS_EGRESS_WINDOW),
            ): selector.BooleanSelector(),
            # v3.1.0: Water leak sensor
            vol.Optional(
                CONF_WATER_LEAK_SENSOR,
                default=self._get_current(CONF_WATER_LEAK_SENSOR) or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", device_class=["moisture", "water_leak"])
            ),
            # v5.37.0/v5.37.1: single multi-select to clear otherwise
            # UNCLEARABLE optional single-entity selectors on this step. An
            # optional EntitySelector with a current-value default rejects
            # empty submissions AND refills on key omission (true in the HA
            # UI too); checking a value here writes an explicit EMPTY
            # options override (see save handler above). List fields (motion,
            # mmwave, occupancy, scanner areas, door, window) are clearable
            # natively and are NOT included here.
            vol.Optional(
                "clear_sensor_fields", default=[],
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"label": "Clear Temperature Sensor", "value": "temperature"},
                        {"label": "Clear Humidity Sensor", "value": "humidity"},
                        {"label": "Clear Illuminance Sensor", "value": "illuminance"},
                        {"label": "Clear Water-Leak Sensor", "value": "water_leak"},
                    ],
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
            # SENSOR-CAPABILITY-1 D4: per-entity capability overrides
            # as a JSON textarea (escape hatch for trust_class /
            # failure_mode — the per-entity dropdowns above only set
            # `kind`). Blank = no overrides = byte-identical fallback
            # (I1). Rung 2 (options flow) — infrequent, per-deployment.
            # Precedence: if a per-entity dropdown selection disagrees
            # with the `kind` in this JSON, THE DROPDOWN WINS on save.
            # Shape example:
            #   {"binary_sensor.bed": {"kind": "bed",
            #                          "trust_class": "strong_evidence"}}
            # FORM-CONDITIONAL-FIELDS-1: in the collapsed ``advanced``
            # section (was hidden outside HA Advanced mode).
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                vol.Optional(
                    "sensor_capabilities_json",
                    # A-NIT-5 (2026-08-10): compute once, use the
                    # module-level `json` import.
                    default=(
                        json.dumps(_caps_default, indent=2, sort_keys=True)
                        if _caps_default
                        else ""
                    ),
                ): selector.TextSelector(
                    selector.TextSelectorConfig(multiline=True),
                ),
            }),
        })

        return self.async_show_form(
            step_id="sensors",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={
                "name": "Reconfigure sensors - at least one occupancy sensor required",
            },
        )

    async def async_step_devices(self, user_input=None):
        """Reconfigure devices."""
        if user_input is not None:
            try:
                flat, _present = _flatten_sections(
                    user_input, (ADVANCED_SECTION,)
                )
                merged = {**self._config_entry.options, **flat}
                _LOGGER.debug("devices save: entry_id=%s, merged_keys=%d",
                              self._config_entry.entry_id, len(merged))
                return self.async_create_entry(title="", data=merged)
            except Exception:
                _LOGGER.exception("devices save FAILED")
                raise

        light_capabilities = [
            {"label": "Basic On/Off Only", "value": LIGHT_CAPABILITY_BASIC},
            {"label": "Brightness Control", "value": LIGHT_CAPABILITY_BRIGHTNESS},
            {"label": "Brightness + Color", "value": LIGHT_CAPABILITY_FULL},
        ]

        cover_types = [
            {"label": "Shades/Roller Blinds (Open/Close)", "value": COVER_TYPE_SHADE},
            {"label": "Venetian Blinds (Tilt)", "value": COVER_TYPE_TILT},
        ]

        data_schema = vol.Schema({
            vol.Optional(
                CONF_LIGHTS,
                default=self._get_current(CONF_LIGHTS, [])
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["light", "switch"], multiple=True)
            ),
            vol.Optional(
                CONF_LIGHT_CAPABILITIES,
                default=self._get_current(CONF_LIGHT_CAPABILITIES, LIGHT_CAPABILITY_BASIC)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=light_capabilities, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_FANS,
                default=self._get_current(CONF_FANS, [])
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["fan", "switch"], multiple=True)
            ),
            vol.Optional(
                CONF_HUMIDITY_FANS,
                default=self._get_current(CONF_HUMIDITY_FANS, [])
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["fan", "switch"], multiple=True)
            ),
            # Fan-noise mitigation D1: per-room adjacency (Layer-2 of
            # the BLE corroboration ladder). Round-trips through
            # reconfigure so operators can populate it incrementally
            # after install. Empty list is safe.
            vol.Optional(
                CONF_ADJACENT_ROOMS,
                default=self._get_current(CONF_ADJACENT_ROOMS, [])
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {
                            "label": e.data.get(CONF_ROOM_NAME, e.title),
                            "value": e.entry_id,
                        }
                        for e in self._get_all_room_entries()
                        if e.entry_id != self._config_entry.entry_id
                    ],
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            # Fan-noise Mode-2 per-room flags. Round-trip through
            # reconfigure so operators can flip per-room after install.
            # Per-room defaults are ON for all three (room-fan-recheck,
            # L2-allowed, trust-sensors-ok); the master kill switch
            # (default OFF) lives on the Presence Coordinator options step.
            vol.Optional(
                CONF_ROOM_FAN_RECHECK_ENABLED,
                default=self._get_current(
                    CONF_ROOM_FAN_RECHECK_ENABLED,
                    DEFAULT_ROOM_FAN_RECHECK_ENABLED,
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_FAN_RECHECK_L2_ALLOWED,
                default=self._get_current(
                    CONF_FAN_RECHECK_L2_ALLOWED,
                    DEFAULT_FAN_RECHECK_L2_ALLOWED,
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_FAN_RECHECK_TRUST_SENSORS_OK,
                default=self._get_current(
                    CONF_FAN_RECHECK_TRUST_SENSORS_OK,
                    DEFAULT_FAN_RECHECK_TRUST_SENSORS_OK,
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_COVERS,
                default=self._get_current(CONF_COVERS, [])
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="cover", multiple=True)
            ),
            vol.Optional(
                CONF_COVER_TYPE,
                default=self._get_current(CONF_COVER_TYPE, COVER_TYPE_SHADE)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=cover_types, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                # === v3.2.2.5: Night lights (subset of CONF_LIGHTS) ===
                # Slice B' (v5.103.28): picker MOVED to options_lighting_behaviour
                # per D8. Brightness/color fields stay here (they're
                # value-tunables, not role pickers). CONF_NIGHT_LIGHTS key is
                # unchanged; no stored-data migration.
                # NIGHT-LIGHT-ACTION-SELECTOR-1 (REV 3, D4): the five night-
                # light colour/brightness fields are rarely tuned once set
                # (defaults are red / 4000K per v5.103.31). They sit in the
                # collapsed ``advanced`` section (FORM-CONDITIONAL-FIELDS-1;
                # release 2 moves them up behind ``visible=`` on night lights).
                vol.Optional(
                    CONF_NIGHT_LIGHT_SLEEP_BRIGHTNESS,
                    default=self._get_current(CONF_NIGHT_LIGHT_SLEEP_BRIGHTNESS, DEFAULT_NIGHT_LIGHT_SLEEP_BRIGHTNESS),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=1, max=100, mode=selector.NumberSelectorMode.SLIDER, unit_of_measurement="%")
                ),
                vol.Optional(
                    CONF_NIGHT_LIGHT_SLEEP_HUE,
                    default=self._get_current(CONF_NIGHT_LIGHT_SLEEP_HUE, DEFAULT_NIGHT_LIGHT_SLEEP_HUE),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[NIGHT_LIGHT_SLEEP_HUE_RED, NIGHT_LIGHT_SLEEP_HUE_WARM_WHITE],
                        translation_key="night_light_sleep_hue",
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_NIGHT_LIGHT_SLEEP_COLOR,
                    default=self._get_current(CONF_NIGHT_LIGHT_SLEEP_COLOR, DEFAULT_NIGHT_LIGHT_SLEEP_COLOR),
                ): selector.ColorTempSelector(
                    selector.ColorTempSelectorConfig(unit=selector.ColorTempSelectorUnit.KELVIN, min=2000, max=6500)
                ),
                vol.Optional(
                    CONF_NIGHT_LIGHT_DAY_BRIGHTNESS,
                    default=self._get_current(CONF_NIGHT_LIGHT_DAY_BRIGHTNESS, DEFAULT_NIGHT_LIGHT_DAY_BRIGHTNESS),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=1, max=100, mode=selector.NumberSelectorMode.SLIDER, unit_of_measurement="%")
                ),
                vol.Optional(
                    CONF_NIGHT_LIGHT_DAY_COLOR,
                    default=self._get_current(CONF_NIGHT_LIGHT_DAY_COLOR, DEFAULT_NIGHT_LIGHT_DAY_COLOR),
                ): selector.ColorTempSelector(
                    selector.ColorTempSelectorConfig(unit=selector.ColorTempSelectorUnit.KELVIN, min=2000, max=6500)
                ),
            }),
            # Slice B' (v5.103.28): CONF_AUTO_SWITCHES / CONF_MANUAL_SWITCHES
            # role pickers MOVED to options_lighting_behaviour per D8. Keys
            # unchanged; no stored-data migration.
        })

        return self.async_show_form(
            step_id="devices",
            data_schema=data_schema,
            description_placeholders={"name": "Reconfigure devices"},
        )

    # =========================================================================
    # v3.20.1 D3: SPLIT OPTIONS — options_lighting + options_covers
    # =========================================================================

    def _lighting_basics_fields(self) -> dict:
        """When/how lighting fields (entry/exit action, dark threshold,
        brightness, fades, collapsed reconcile section). Shared by the
        merged Lighting step (2026-10-02: one lighting menu, not two).
        """
        light_entry_actions = [
            {"label": "Never (I switch them)", "value": LIGHT_ACTION_NONE},
            {"label": "Always", "value": LIGHT_ACTION_TURN_ON},
            {"label": "Only when dark", "value": LIGHT_ACTION_TURN_ON_IF_DARK},
        ]

        flap_sensitivity_options = [
            {"label": "Relaxed (fewer false quarantines)", "value": "relaxed"},
            {"label": "Normal (default)", "value": "normal"},
            {"label": "Aggressive (quarantine flaky devices sooner)", "value": "aggressive"},
        ]

        light_exit_actions = [
            {"label": "Turn Off", "value": LIGHT_ACTION_TURN_OFF},
            {"label": "Leave On", "value": LIGHT_ACTION_LEAVE_ON},
        ]

        return {
            vol.Optional(
                CONF_ENTRY_LIGHT_ACTION,
                default=self._get_current(CONF_ENTRY_LIGHT_ACTION, LIGHT_ACTION_NONE)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=light_entry_actions, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_EXIT_LIGHT_ACTION,
                default=self._get_current(CONF_EXIT_LIGHT_ACTION, LIGHT_ACTION_TURN_OFF)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=light_exit_actions, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_ILLUMINANCE_THRESHOLD,
                default=self._get_current(CONF_ILLUMINANCE_THRESHOLD, DEFAULT_DARK_THRESHOLD)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=100, unit_of_measurement="lx", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                CONF_LIGHT_BRIGHTNESS_PCT,
                default=self._get_current(CONF_LIGHT_BRIGHTNESS_PCT, DEFAULT_LIGHT_BRIGHTNESS)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=100, unit_of_measurement="%", mode=selector.NumberSelectorMode.SLIDER)
            ),
            vol.Optional(
                CONF_LIGHT_TRANSITION_ON,
                default=self._get_current(CONF_LIGHT_TRANSITION_ON, DEFAULT_LIGHT_TRANSITION_ON)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=10, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                CONF_LIGHT_TRANSITION_OFF,
                default=self._get_current(CONF_LIGHT_TRANSITION_OFF, DEFAULT_LIGHT_TRANSITION_OFF)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=10, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            # v5.8.0 D2.12: reconcile-on-return flap-sensitivity as a named-bucket
            # dropdown in a collapsed section. NO per-knob Number entities
            # ("Configurability Clarity" + "Number Fields = Form Fields" rules).
            vol.Optional("reconcile_advanced"): _ha_section(
                vol.Schema({
                    vol.Optional(
                        CONF_FLAP_SENSITIVITY,
                        default=self._get_current(CONF_FLAP_SENSITIVITY, "normal"),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=flap_sensitivity_options,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }),
                {"collapsed": True},
            ),
        }

    async def async_step_options_lighting(self, user_input=None):
        """Reconfigure lighting automation behavior (v3.20.1 D3: split from automation_behavior).

        6 fields -- lighting only.
        """
        if user_input is not None:
            try:
                # v5.8.0 D2.12: flatten the collapsed reconcile_advanced section
                # back to a top-level CONF_FLAP_SENSITIVITY key (mirrors the
                # fan_recheck_advanced flatten pattern) so the reconciler reads
                # the same key it would read pre-collapse.
                advanced = user_input.pop("reconcile_advanced", None)
                if isinstance(advanced, dict):
                    user_input = {**user_input, **advanced}
                merged = {**self._config_entry.options, **user_input}
                _LOGGER.debug(
                    "options_lighting save: entry_id=%s, options_keys=%d, input_keys=%d, merged_keys=%d",
                    self._config_entry.entry_id,
                    len(self._config_entry.options),
                    len(user_input),
                    len(merged),
                )
                return self.async_create_entry(
                    title="",
                    data=merged,
                )
            except Exception:
                _LOGGER.exception("options_lighting save FAILED")
                raise

        data_schema = vol.Schema(self._lighting_basics_fields())

        return self.async_show_form(
            step_id="options_lighting",
            data_schema=data_schema,
            description_placeholders={"name": "Reconfigure lighting automation"},
        )

    async def async_step_options_lighting_behaviour(self, user_input=None):
        """Lighting behaviour step (v5.103.28 Slice B').

        Role pickers moved out of Devices/Notifications per the D8
        inventory. Same keys, no stored-data migration — absent new keys
        preserve today's resolver output. Picker include_entities is
        built from the IN-FLIGHT flow state (lights ∪ night ∪ alert ∪
        currently-stored value) so a saved entity outside CONF_LIGHTS is
        NEVER dropped on save (F5 guard).
        """
        # FORM-CONDITIONAL-FIELDS-1 §3: flatten the ``advanced`` section
        # first; ``_present`` drives the clear-on-absent rule below.
        _present: frozenset = frozenset()
        if user_input is not None:
            user_input, _present = _flatten_sections(
                user_input, (ADVANCED_SECTION,)
            )

        # In-flight state: prefer newly-typed values from user_input over
        # stored options so operator edits within this turn are honoured.
        def _cur(key, default=None):
            if user_input is not None and key in user_input:
                return user_input.get(key, default)
            return self._get_current(key, default)

        stored_lights = list(_cur(CONF_LIGHTS, []) or [])
        stored_night = list(_cur(CONF_NIGHT_LIGHTS, []) or [])
        stored_alert = list(_cur(CONF_ALERT_LIGHTS, []) or [])
        stored_on_entry = list(_cur(CONF_LIGHTS_ON_ENTRY, []) or [])
        stored_dark_only = list(_cur(CONF_LIGHTS_ON_ENTRY_DARK_ONLY, []) or [])
        stored_leave_on = list(_cur(CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY, []) or [])
        stored_auto = list(_cur(CONF_AUTO_SWITCHES, []) or [])
        stored_manual = list(_cur(CONF_MANUAL_SWITCHES, []) or [])

        def _include_for(picker_key, stored_for_picker):
            # Round-trip guarantee: NEVER drop a saved entity on save —
            # include the picker's stored value even if outside LIGHTS.
            seen: set[str] = set()
            out: list[str] = []
            for e in (
                stored_lights
                + stored_night
                + stored_alert
                + list(stored_for_picker or [])
            ):
                if e and e not in seen:
                    seen.add(e)
                    out.append(e)
            return out

        if user_input is not None:
            try:
                # Review A HIGH: flatten the collapsed auto/manual section so
                # CONF_AUTO_SWITCHES / CONF_MANUAL_SWITCHES are actually saved
                # (mirrors the reconcile_advanced flatten pattern).
                adv = user_input.pop("reconcile_advanced", None)
                if isinstance(adv, dict):
                    user_input = {**user_input, **adv}
                section_vals = user_input.pop("auto_manual_devices", None)
                if isinstance(section_vals, dict):
                    user_input = {**user_input, **section_vals}
                merged = {**self._config_entry.options, **user_input}
                # Review A MEDIUM: a cleared single-value field is omitted from
                # the submission; drop it instead of resurrecting the stored
                # value.
                clearable = [CONF_LIGHT_DARK_LUX_SOURCE]
                # FORM-CONDITIONAL-FIELDS-1 §3 (rev 4, H2): the 7 evening /
                # scene keys live in the collapsed section. A missing key
                # means "cleared" only when that section's dict was sent;
                # an un-sent section keeps every stored value.
                if ADVANCED_SECTION in _present:
                    clearable.extend((
                        CONF_LIGHT_EVENING_BRIGHTNESS_PCT,
                        CONF_LIGHT_EVENING_COLOR_KELVIN,
                        CONF_NIGHT_LIGHT_EVENING_BRIGHTNESS,
                        CONF_NIGHT_LIGHT_EVENING_COLOR,
                        CONF_LIGHT_SCENE_DAY,
                        CONF_LIGHT_SCENE_EVENING,
                        CONF_LIGHT_SCENE_SLEEP,
                    ))
                for key in clearable:
                    if key not in user_input:
                        merged.pop(key, None)
                _LOGGER.info(
                    "options_lighting_behaviour save: entry_id=%s, input_keys=%d, merged_keys=%d",
                    self._config_entry.entry_id,
                    len(user_input),
                    len(merged),
                )
                return self.async_create_entry(title="", data=merged)
            except Exception:
                _LOGGER.exception("options_lighting_behaviour save FAILED")
                raise

        # Read-only per-light feature summary from live state.attributes.
        # Best-effort: any state read is guarded. supported_color_modes is
        # the canonical HA light-capability attribute (developers.home-assistant.io).
        summary_lines: list[str] = []
        for eid in stored_lights[:12]:  # cap the summary
            try:
                st = self.hass.states.get(eid)
                if st is None:
                    summary_lines.append(f"- {eid}: (no state)")
                    continue
                modes = st.attributes.get("supported_color_modes")
                summary_lines.append(f"- {eid}: {modes if modes else 'basic on/off'}")
            except Exception:
                summary_lines.append(f"- {eid}: (unreadable)")
        room_cap = _cur(CONF_LIGHT_CAPABILITIES, LIGHT_CAPABILITY_BASIC)
        summary = "Room capability: " + str(room_cap) + "\n" + "\n".join(summary_lines)

        leave_on_non_empty = bool(stored_leave_on)

        schema_dict: dict = {
            vol.Optional(
                CONF_LIGHTS_ON_ENTRY, default=stored_on_entry,
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    include_entities=_include_for(CONF_LIGHTS_ON_ENTRY, stored_on_entry),
                    multiple=True,
                )
            ),
            vol.Optional(
                CONF_NIGHT_LIGHTS, default=stored_night,
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    include_entities=_include_for(CONF_NIGHT_LIGHTS, stored_night),
                    multiple=True,
                )
            ),
            # NIGHT-LIGHT-ACTION-SELECTOR-1 (REV 3, D1 / D4):
            # one boolean knob — when True, night lights also come on at
            # entry during the day. Default False preserves today's
            # dusk/sleep-only behaviour.
            vol.Optional(
                CONF_NIGHT_LIGHTS_BY_DAY,
                default=self._get_current(
                    CONF_NIGHT_LIGHTS_BY_DAY, DEFAULT_NIGHT_LIGHTS_BY_DAY,
                ),
            ): selector.BooleanSelector(),
            # NIGHT-LIGHT-QUIET-HOURS-1 D2: toggle (kill switch) + start
            # time, shown only when the room has night lights. Neither field
            # is ever blank (EVSE onset precedent: TimeSelector rejects
            # blank), so no clearable entry; toggle off is the clear. A
            # hidden field keeps its stored value (merged over options).
            **({
                vol.Optional(
                    CONF_NIGHT_LIGHT_QUIET_ENABLED,
                    default=bool(self._get_current(
                        CONF_NIGHT_LIGHT_QUIET_ENABLED,
                        DEFAULT_NIGHT_LIGHT_QUIET_ENABLED,
                    )),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_NIGHT_LIGHT_QUIET_START,
                    default=self._get_current(
                        CONF_NIGHT_LIGHT_QUIET_START,
                        DEFAULT_NIGHT_LIGHT_QUIET_START,
                    ) or DEFAULT_NIGHT_LIGHT_QUIET_START,
                ): selector.TimeSelector(),
            } if stored_night else {}),
            vol.Optional(
                CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY, default=stored_leave_on,
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    include_entities=_include_for(
                        CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY, stored_leave_on,
                    ),
                    multiple=True,
                )
            ),
            vol.Optional(
                CONF_AWAY_TURN_OFF_LEAVE_ON,
                default=self._get_current(CONF_AWAY_TURN_OFF_LEAVE_ON, True),
                description={"suggested_value": leave_on_non_empty and self._get_current(
                    CONF_AWAY_TURN_OFF_LEAVE_ON, True,
                )},
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ALERT_LIGHTS, default=stored_alert,
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    include_entities=_include_for(CONF_ALERT_LIGHTS, stored_alert),
                    multiple=True,
                )
            ),
            vol.Optional(
                CONF_LIGHT_DARK_USE_SUN_FALLBACK,
                default=self._get_current(CONF_LIGHT_DARK_USE_SUN_FALLBACK, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_LIGHT_DARK_LUX_SOURCE,
                default=self._get_current(CONF_LIGHT_DARK_LUX_SOURCE) or vol.UNDEFINED,
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            # FORM-CONDITIONAL-FIELDS-1: the rarely-tuned fields sit in
            # the collapsed ``advanced`` section.
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                vol.Optional(
                    CONF_LIGHTS_ON_ENTRY_DARK_ONLY, default=stored_dark_only,
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        include_entities=_include_for(
                            CONF_LIGHTS_ON_ENTRY_DARK_ONLY, stored_dark_only,
                        ),
                        multiple=True,
                    )
                ),
                # Slice D (v5.103.29): manual hold windows. Defaults are the
                # rung-1 module constants. 0 = that kind off.
                vol.Optional(
                    CONF_LIGHT_MANUAL_ON_HOLD_S,
                    default=self._get_current(
                        CONF_LIGHT_MANUAL_ON_HOLD_S, DEFAULT_LIGHT_MANUAL_ON_HOLD_S,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=14400, step=60, unit_of_measurement="s",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_LIGHT_MANUAL_OFF_COOLDOWN_S,
                    default=self._get_current(
                        CONF_LIGHT_MANUAL_OFF_COOLDOWN_S,
                        DEFAULT_LIGHT_MANUAL_OFF_COOLDOWN_S,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=14400, step=60, unit_of_measurement="s",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                # Slice E D5 (v5.103.29): evening slot brightness/colour for
                # regular AND night lights. Absent ⇒ Day / Sleep defaults are
                # used (byte-identical to pre-Slice-E behaviour). Rarely
                # tuned; day/sleep already have their own knobs elsewhere.
                vol.Optional(
                    CONF_LIGHT_EVENING_BRIGHTNESS_PCT,
                    default=self._get_current(CONF_LIGHT_EVENING_BRIGHTNESS_PCT)
                    or vol.UNDEFINED,
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=100, step=1, unit_of_measurement="%",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_LIGHT_EVENING_COLOR_KELVIN,
                    default=self._get_current(CONF_LIGHT_EVENING_COLOR_KELVIN)
                    or vol.UNDEFINED,
                ): selector.ColorTempSelector(
                    selector.ColorTempSelectorConfig(unit=selector.ColorTempSelectorUnit.KELVIN, min=2000, max=6500)
                ),
                vol.Optional(
                    CONF_NIGHT_LIGHT_EVENING_BRIGHTNESS,
                    default=self._get_current(CONF_NIGHT_LIGHT_EVENING_BRIGHTNESS)
                    or vol.UNDEFINED,
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=100, step=1, unit_of_measurement="%",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_NIGHT_LIGHT_EVENING_COLOR,
                    default=self._get_current(CONF_NIGHT_LIGHT_EVENING_COLOR)
                    or vol.UNDEFINED,
                ): selector.ColorTempSelector(
                    selector.ColorTempSelectorConfig(unit=selector.ColorTempSelectorUnit.KELVIN, min=2000, max=6500)
                ),
                # Slice E D6: optional per-slot scenes. When set, entry calls
                # scene.turn_on instead of computing per-light brightness/colour;
                # URA write mark propagates from scene → constituent lights
                # (see ura_context.URA_LIGHT_WRITE_DOMAINS).
                vol.Optional(
                    CONF_LIGHT_SCENE_DAY,
                    default=self._get_current(CONF_LIGHT_SCENE_DAY) or vol.UNDEFINED,
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="scene")
                ),
                vol.Optional(
                    CONF_LIGHT_SCENE_EVENING,
                    default=self._get_current(CONF_LIGHT_SCENE_EVENING) or vol.UNDEFINED,
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="scene")
                ),
                vol.Optional(
                    CONF_LIGHT_SCENE_SLEEP,
                    default=self._get_current(CONF_LIGHT_SCENE_SLEEP) or vol.UNDEFINED,
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="scene")
                ),
            }),
            # Auto/Manual sub-block (moved from Devices per D8).
            vol.Optional("auto_manual_devices"): _ha_section(
                vol.Schema({
                    vol.Optional(
                        CONF_AUTO_SWITCHES, default=stored_auto,
                    ): selector.EntitySelector(
                        selector.EntitySelectorConfig(
                            domain="switch", multiple=True,
                        )
                    ),
                    vol.Optional(
                        CONF_MANUAL_SWITCHES, default=stored_manual,
                    ): selector.EntitySelector(
                        selector.EntitySelectorConfig(
                            domain=["switch", "light", "fan"], multiple=True,
                        )
                    ),
                }),
                {"collapsed": True},
            ),
        }

        full_schema = vol.Schema(
            {**self._lighting_basics_fields(), **schema_dict}
        )
        return self.async_show_form(
            step_id="options_lighting_behaviour",
            data_schema=full_schema,
            description_placeholders={"summary": summary},
        )

    async def async_step_options_covers(self, user_input=None):
        """Reconfigure cover automation behavior (v3.20.1 D3: split from automation_behavior).

        10 fields -- covers only.
        """
        if user_input is not None:
            try:
                user_input, _present = _flatten_sections(
                    user_input, (ADVANCED_SECTION,)
                )
                merged = {**self._config_entry.options, **user_input}
                _LOGGER.debug(
                    "options_covers save: entry_id=%s, options_keys=%d, input_keys=%d, merged_keys=%d",
                    self._config_entry.entry_id,
                    len(self._config_entry.options),
                    len(user_input),
                    len(merged),
                )
                return self.async_create_entry(
                    title="",
                    data=merged,
                )
            except Exception:
                _LOGGER.exception("options_covers save FAILED")
                raise

        cover_types = [
            {"label": "Shades/Roller Blinds (Open/Close)", "value": COVER_TYPE_SHADE},
            {"label": "Venetian Blinds (Tilt)", "value": COVER_TYPE_TILT},
        ]

        # v3.6.39: New 5-mode cover open system
        cover_open_modes = [
            {"label": "None (Manual Only)", "value": COVER_OPEN_NONE},
            {"label": "On Entry (Any Time)", "value": COVER_OPEN_ON_ENTRY},
            {"label": "At Time (Scheduled)", "value": COVER_OPEN_AT_TIME},
            {"label": "On Entry After Time", "value": COVER_OPEN_ON_ENTRY_AFTER_TIME},
            {"label": "At Time or On Entry", "value": COVER_OPEN_AT_TIME_OR_ON_ENTRY},
        ]

        open_time_sources = [
            {"label": "Sunrise", "value": TIME_SOURCE_SUNRISE},
            {"label": "Specific Hour", "value": TIME_SOURCE_SPECIFIC_HOUR},
        ]

        cover_exit_actions = [
            {"label": "None (Leave As-Is)", "value": COVER_ACTION_NONE},
            {"label": "Always", "value": COVER_ACTION_ALWAYS},
            {"label": "After Sunset Only", "value": COVER_ACTION_AFTER_SUNSET},
        ]

        close_time_sources = [
            {"label": "Sunset", "value": TIME_SOURCE_SUNSET},
            {"label": "Specific Hour", "value": TIME_SOURCE_SPECIFIC_HOUR},
        ]

        # ROOM-TYPE-TRIMMED-MENU-1 D7/D8: sunrise/sunset offsets sit in the
        # collapsed ``advanced`` section (FORM-CONDITIONAL-FIELDS-1).
        data_schema = vol.Schema({
            vol.Optional(
                CONF_COVER_TYPE,
                default=self._get_current(CONF_COVER_TYPE, COVER_TYPE_SHADE)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=cover_types, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            # --- Open ---
            vol.Optional(
                CONF_COVER_OPEN_MODE,
                default=self._get_current(CONF_COVER_OPEN_MODE, COVER_OPEN_NONE)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=cover_open_modes, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_COVER_OPEN_TIME_SOURCE,
                default=self._get_current(CONF_COVER_OPEN_TIME_SOURCE, TIME_SOURCE_SUNRISE)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=open_time_sources, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_COVER_OPEN_HOUR,
                default=self._get_current(CONF_COVER_OPEN_HOUR, DEFAULT_COVER_OPEN_HOUR)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=23, mode=selector.NumberSelectorMode.SLIDER)
            ),
            # --- Close ---
            vol.Optional(
                CONF_EXIT_COVER_ACTION,
                default=self._get_current(CONF_EXIT_COVER_ACTION, COVER_ACTION_NONE)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=cover_exit_actions, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_TIMED_CLOSE_ENABLED,
                default=self._get_current(CONF_TIMED_CLOSE_ENABLED, False)
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_COVER_CLOSE_TIME_SOURCE,
                default=self._get_current(CONF_COVER_CLOSE_TIME_SOURCE, TIME_SOURCE_SUNSET)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=close_time_sources, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Optional(
                CONF_COVER_CLOSE_HOUR,
                default=self._get_current(CONF_COVER_CLOSE_HOUR, DEFAULT_COVER_CLOSE_HOUR)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=23, mode=selector.NumberSelectorMode.SLIDER)
            ),
            # v4.5.9: HVAC solar-gain cover management opt-out (default ON)
            vol.Optional(
                CONF_COVER_HVAC_MANAGED,
                default=self._get_current(CONF_COVER_HVAC_MANAGED, True)
            ): selector.BooleanSelector(),
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                vol.Optional(
                    CONF_SUNRISE_OFFSET,
                    default=self._get_current(CONF_SUNRISE_OFFSET, DEFAULT_SUNRISE_OFFSET),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=-60, max=120, step=15, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Optional(
                    CONF_SUNSET_OFFSET,
                    default=self._get_current(CONF_SUNSET_OFFSET, DEFAULT_SUNSET_OFFSET),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=-60, max=120, step=15, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX)
                ),
            }),
        })

        return self.async_show_form(
            step_id="options_covers",
            data_schema=data_schema,
            description_placeholders={
                "name": "Reconfigure cover automation",
            },
        )

    async def async_step_climate(self, user_input=None):
        """Reconfigure "Climate & Fans" (D7 rename + D5/D8 demote)."""
        section = _ha_section
        errors: dict[str, str] = {}
        if user_input is not None:
            # FORM-CONDITIONAL-FIELDS-1 §3: flatten the new ``advanced``
            # section first (before validation reads the fan temperatures).
            user_input, _present = _flatten_sections(
                user_input, (ADVANCED_SECTION,)
            )
            advanced = user_input.pop("humidity_fan_advanced", None)
            if isinstance(advanced, dict):
                user_input.update(advanced)
            climate_group = user_input.pop("climate_backstop", None)
            # CLIMATE-BACKSTOP-SECTION-CLEAR-ON-ABSENT-1: the HVAC hold
            # clearables live in this section, so they are cleared only
            # when the section dict was in the raw submit (same rule as
            # the ``advanced`` sections, FORM-CONDITIONAL-FIELDS-1 H2).
            _backstop_present = isinstance(climate_group, dict)
            if _backstop_present:
                user_input.update(climate_group)
            # Batch D fix-up 1 (A5): a stored "Follow thermostat" on a room no
            # longer in an HVAC zone is SHOWN as "Room temperature" (not an
            # offered option). Saving that unchanged display must keep the
            # stored value — the same rule as the Fan Mode select — so
            # re-adding the room to a zone restores it.
            _stored_fan_mode = room_fan_mode({
                **self._config_entry.data, **self._config_entry.options,
            })
            if (
                user_input.get(CONF_ROOM_FAN_MODE) == FAN_MODE_ROOM_TEMPERATURE
                and _stored_fan_mode == FAN_MODE_FOLLOW_THERMOSTAT
                and not room_in_hvac_zone(self.hass, self._config_entry.entry_id)
            ):
                user_input[CONF_ROOM_FAN_MODE] = FAN_MODE_FOLLOW_THERMOSTAT
            # HVAC-DEMAND-KNOBS-AND-OBS-GAPS-1 A-MED-2 (v5.103.8): the
            # per-room HVAC hold overrides are CLEARABLE — an unset field
            # arrives as an absent key, so pop it from the merge. Only when
            # the section was sent (an unsent section keeps stored values).
            _cleared = (
                [
                    k for k in (
                        CONF_HVAC_VACANCY_HOLD,
                        CONF_HVAC_VACANCY_HOLD_NIGHT,
                    )
                    if k not in user_input
                ]
                if _backstop_present else []
            )
            # FORMS-RELEASE-1 A-L1: cross-field validation reads the values
            # that will be STORED (stored entry merged with the submit, minus
            # cleared keys), so a pair split across a sent and an unsent
            # section (presence-runtime cap vs humidity-fan max runtime) is
            # still checked.
            _effective = {
                **self._config_entry.data,
                **self._config_entry.options,
                **user_input,
            }
            # The day/night hold pair keeps its documented same-submit rule
            # (a one-sided edit is legal; the runtime clamp is the backstop),
            # so those two keys are read from the submit only.
            for _k in (CONF_HVAC_VACANCY_HOLD, CONF_HVAC_VACANCY_HOLD_NIGHT):
                _effective.pop(_k, None)
                if _k in user_input:
                    _effective[_k] = user_input[_k]
            err = _validate_climate_fans_form(_effective)
            if err:
                errors["base"] = err
                # fall through to redisplay form
            # v3.6.23: Auto-populate zone thermostat if room is in a zone
            # v3.18.0: Deferred ZM update to avoid reload race condition
            pending_zm_update = None
            climate_entity = user_input.get(CONF_CLIMATE_ENTITY)
            if not errors and climate_entity:
                room_zone = self._get_current(CONF_ZONE) or ""
                if room_zone:
                    zm_entry = self._find_zone_manager_entry()
                    if zm_entry:
                        merged = {**zm_entry.data, **zm_entry.options}
                        zones = {
                            k: dict(v)
                            for k, v in merged.get("zones", {}).items()
                        }
                        zone_cfg = zones.get(room_zone, {})
                        if not zone_cfg.get(CONF_ZONE_THERMOSTAT):
                            zone_cfg[CONF_ZONE_THERMOSTAT] = climate_entity
                            zones[room_zone] = zone_cfg
                            pending_zm_update = (
                                zm_entry,
                                {**zm_entry.options, "zones": zones},
                            )

            if not errors:
                try:
                    merged = {**self._config_entry.options, **user_input}
                    # Pop the cleared HVAC hold overrides (computed above,
                    # empty when the climate_backstop section was not sent)
                    # so the resolver falls back to the room-type table.
                    for _clearable in _cleared:
                        merged.pop(_clearable, None)
                    _LOGGER.debug("climate save: entry_id=%s, merged_keys=%d",
                                  self._config_entry.entry_id, len(merged))
                    result = self.async_create_entry(title="", data=merged)
                except Exception:
                    _LOGGER.exception("climate save FAILED")
                    raise

                # v3.18.0: Fire ZM update after room entry is saved
                if pending_zm_update:
                    zm_entry_ref, zm_options = pending_zm_update

                    async def _deferred_zm_update():
                        await asyncio.sleep(2)
                        self.hass.config_entries.async_update_entry(
                            zm_entry_ref,
                            options=zm_options,
                        )

                    self.hass.async_create_task(_deferred_zm_update())

                return result

        room_type = self._get_current(CONF_ROOM_TYPE)
        wet_default = bool(
            self._get_current(
                CONF_WET_ROOM,
                room_type == ROOM_TYPE_BATHROOM,
            )
        )

        # HVAC Batch D (v5.103.24): ONE "Fan mode" choice at the top replaces
        # "Enable HVAC-Managed Fans" + "Enable Comfort Fan Control". Only the
        # modes possible for this room are offered; the default is the mode
        # the fan writers run (a stored "Follow thermostat" on a room no
        # longer in an HVAC zone shows as "Room temperature").
        _in_zone = room_in_hvac_zone(self.hass, self._config_entry.entry_id)
        _mode_now = room_fan_mode({
            **self._config_entry.data, **self._config_entry.options,
        })
        if _mode_now == FAN_MODE_FOLLOW_THERMOSTAT and not _in_zone:
            _mode_now = FAN_MODE_ROOM_TEMPERATURE
        data_schema = vol.Schema({
            # --- Fans first ---
            vol.Optional(
                CONF_ROOM_FAN_MODE, default=_mode_now,
            ): _fan_mode_selector(_in_zone),
            # Comfort-fan house-AWAY veto (mmwave-corroboration Tier-3 D3).
            vol.Optional(
                CONF_COMFORT_FAN_AWAY_VETO_ENABLED,
                default=self._get_current(
                    CONF_COMFORT_FAN_AWAY_VETO_ENABLED,
                    DEFAULT_COMFORT_FAN_AWAY_VETO_ENABLED,
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_HUMIDITY_FAN_CONTROL_ENABLED,
                default=self._get_current(
                    CONF_HUMIDITY_FAN_CONTROL_ENABLED,
                    DEFAULT_HUMIDITY_FAN_CONTROL_ENABLED,
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_WET_ROOM, default=wet_default,
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_BLE_HOLD_CAP_ENABLED,
                default=self._get_current(
                    CONF_BLE_HOLD_CAP_ENABLED,
                    ROOM_TYPE_BLE_HOLD_CAP_DEFAULT.get(room_type, False),
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_HUMIDITY_FAN_SPIKE_ENABLED,
                default=self._get_current(CONF_HUMIDITY_FAN_SPIKE_ENABLED, wet_default),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_ENABLED,
                default=self._get_current(
                    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_ENABLED, wet_default,
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_ENABLED,
                default=self._get_current(
                    CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_ENABLED, wet_default,
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_S,
                default=self._get_current(
                    CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_S,
                    DEFAULT_HUMIDITY_FAN_OCCUPANCY_DWELL_S,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=20, max=300, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
                default=self._get_current(
                    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
                    DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=600, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S,
                default=self._get_current(
                    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S,
                    DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=300, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S,
                default=self._get_current(
                    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S,
                    DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=60, max=3600, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                CONF_FAN_TEMP_THRESHOLD,
                default=self._get_current(CONF_FAN_TEMP_THRESHOLD, DEFAULT_FAN_TEMP_THRESHOLD),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=60, max=100, unit_of_measurement="°F", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                CONF_HUMIDITY_FAN_THRESHOLD,
                default=self._get_current(CONF_HUMIDITY_FAN_THRESHOLD, DEFAULT_HUMIDITY_THRESHOLD),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=30, max=80, unit_of_measurement="%", mode=selector.NumberSelectorMode.SLIDER)
            ),
            vol.Optional(
                CONF_HUMIDITY_FAN_TIMEOUT,
                default=self._get_current(CONF_HUMIDITY_FAN_TIMEOUT, DEFAULT_HUMIDITY_FAN_TIMEOUT),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=60, max=3600, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional("humidity_fan_advanced"): section(
                vol.Schema({
                    vol.Optional(
                        CONF_HUMIDITY_FAN_SPIKE_DELTA_PCT,
                        default=self._get_current(
                            CONF_HUMIDITY_FAN_SPIKE_DELTA_PCT,
                            DEFAULT_HUMIDITY_FAN_SPIKE_DELTA_PCT,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(min=3, max=30, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX)
                    ),
                    vol.Optional(
                        CONF_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S,
                        default=self._get_current(
                            CONF_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S,
                            DEFAULT_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(min=300, max=14400, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
                    ),
                    vol.Optional(
                        CONF_HUMIDITY_FAN_SPIKE_BASELINE_MODE,
                        default=self._get_current(
                            CONF_HUMIDITY_FAN_SPIKE_BASELINE_MODE,
                            DEFAULT_HUMIDITY_FAN_SPIKE_BASELINE_MODE,
                        ),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {"label": "EMA (adaptive average)", "value": HUMIDITY_FAN_SPIKE_MODE_EMA},
                                {"label": "Window minimum", "value": HUMIDITY_FAN_SPIKE_MODE_WINDOW_MIN},
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }),
                {"collapsed": True},
            ),
            # FORM-CONDITIONAL-FIELDS-1: rarely-tuned fan temperatures and
            # the humidity-fan max runtime sit in a collapsed section.
            vol.Optional(ADVANCED_SECTION): _advanced_section({
                vol.Optional(
                    CONF_FAN_SPEED_LOW_TEMP,
                    default=self._get_current(CONF_FAN_SPEED_LOW_TEMP, DEFAULT_FAN_SPEED_LOW),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=60, max=100, unit_of_measurement="°F", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Optional(
                    CONF_FAN_SPEED_MED_TEMP,
                    default=self._get_current(CONF_FAN_SPEED_MED_TEMP, DEFAULT_FAN_SPEED_MED),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=60, max=100, unit_of_measurement="°F", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Optional(
                    CONF_FAN_SPEED_HIGH_TEMP,
                    default=self._get_current(CONF_FAN_SPEED_HIGH_TEMP, DEFAULT_FAN_SPEED_HIGH),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=60, max=100, unit_of_measurement="°F", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Optional(
                    CONF_HUMIDITY_FAN_MAX_RUNTIME,
                    default=self._get_current(CONF_HUMIDITY_FAN_MAX_RUNTIME, DEFAULT_HUMIDITY_FAN_MAX_RUNTIME),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=600, max=14400, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
                ),
            }),
            # --- Climate backstop LAST (D8 demote) ---
            vol.Optional("climate_backstop"): section(
                vol.Schema({
                    vol.Optional(
                        CONF_TARGET_TEMP_HEAT,
                        default=self._get_current(CONF_TARGET_TEMP_HEAT, DEFAULT_TARGET_TEMP_HEAT),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(min=60, max=90, unit_of_measurement="°F", mode=selector.NumberSelectorMode.BOX)
                    ),
                    vol.Optional(
                        CONF_TARGET_TEMP_COOL,
                        default=self._get_current(CONF_TARGET_TEMP_COOL, DEFAULT_TARGET_TEMP_COOL),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(min=60, max=90, unit_of_measurement="°F", mode=selector.NumberSelectorMode.BOX)
                    ),
                    vol.Optional(
                        CONF_CLIMATE_ENTITY,
                        default=self._get_current(CONF_CLIMATE_ENTITY) or vol.UNDEFINED,
                    ): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="climate")
                    ),
                    # HVAC-DEMAND-KNOBS-AND-OBS-GAPS-1 D1/D2 (v5.103.8):
                    # per-room HVAC vacancy tail-hold (day/night).
                    # Blank/unset = fall through to the room-type
                    # default (never coerced to 0). Cross-field
                    # monotonicity validation in
                    # `_validate_climate_fans_form` ONLY fires when
                    # BOTH day AND night are populated in the SAME
                    # submit (a one-sided edit is legal and can only
                    # be caught by the effective pair). The runtime
                    # clamp in `hvac_zones.py:_effective_hvac_hold_
                    # seconds` is the real backstop — it clamps
                    # `night >= day` against the resolved effective
                    # values and logs once per (room, kind).
                    # Explicit `0` is preserved (displayed as 0 via
                    # `description.suggested_value`); when the operator
                    # has NOT set an explicit value the field is BLANK
                    # (suggested_value=None) so the runtime falls through
                    # to the room-TYPE default table. NO type-default
                    # fallthrough is placed in `suggested_value` here:
                    # a prefilled `suggested_value` is RETURNED in
                    # `user_input` on submit in HA option flows, which
                    # would silently convert "unset -> follows table"
                    # into a pinned explicit override on any submit of
                    # the climate step (breaks the no-overwrite
                    # invariant). Per-type guidance lives entirely in
                    # the `data_description` help text.
                    vol.Optional(
                        CONF_HVAC_VACANCY_HOLD,
                        description={"suggested_value": self._get_current(
                            CONF_HVAC_VACANCY_HOLD,
                        )},
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0, max=7200, step=30,
                            unit_of_measurement="s",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(
                        CONF_HVAC_VACANCY_HOLD_NIGHT,
                        description={"suggested_value": self._get_current(
                            CONF_HVAC_VACANCY_HOLD_NIGHT,
                        )},
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0, max=7200, step=30,
                            unit_of_measurement="s",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    # v5.103.20 fix-up 1 (ruling 3): "Skip entry wait".
                    vol.Optional(
                        CONF_HVAC_SKIP_ENTRY_WAIT,
                        default=bool(self._get_current(
                            CONF_HVAC_SKIP_ENTRY_WAIT, DEFAULT_HVAC_SKIP_ENTRY_WAIT,
                        )),
                    ): selector.BooleanSelector(),
                }),
                {"collapsed": False},
            ),
        })

        return self.async_show_form(
            step_id="climate",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={"name": "Reconfigure climate & fans"},
        )

    async def async_step_sleep_protection(self, user_input=None):
        """Reconfigure sleep protection."""
        if user_input is not None:
            try:
                merged = {**self._config_entry.options, **user_input}
                _LOGGER.debug("sleep_protection save: entry_id=%s, merged_keys=%d",
                              self._config_entry.entry_id, len(merged))
                return self.async_create_entry(title="", data=merged)
            except Exception:
                _LOGGER.exception("sleep_protection save FAILED")
                raise

        data_schema = vol.Schema({
            vol.Optional(
                CONF_SLEEP_PROTECTION_ENABLED,
                default=self._get_current(CONF_SLEEP_PROTECTION_ENABLED, False)
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_SLEEP_START_HOUR,
                default=self._get_current(CONF_SLEEP_START_HOUR, DEFAULT_SLEEP_START)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=23, mode=selector.NumberSelectorMode.SLIDER)
            ),
            vol.Optional(
                CONF_SLEEP_END_HOUR,
                default=self._get_current(CONF_SLEEP_END_HOUR, DEFAULT_SLEEP_END)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=23, mode=selector.NumberSelectorMode.SLIDER)
            ),
            vol.Optional(
                CONF_SLEEP_BYPASS_MOTION,
                default=self._get_current(CONF_SLEEP_BYPASS_MOTION, DEFAULT_SLEEP_BYPASS_COUNT)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=10, mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(
                CONF_SLEEP_BLOCK_COVERS,
                default=self._get_current(CONF_SLEEP_BLOCK_COVERS, True)
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_FAN_SLEEP_POLICY,
                default=self._get_current(CONF_FAN_SLEEP_POLICY, DEFAULT_FAN_SLEEP_POLICY)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"label": "Turn off fans during sleep", "value": "off"},
                        {"label": "Reduce fan speed (low only)", "value": "reduce"},
                        {"label": "Normal fan operation", "value": "normal"},
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
        })

        return self.async_show_form(
            step_id="sleep_protection",
            data_schema=data_schema,
            description_placeholders={"name": "Reconfigure sleep protection"},
        )

    async def async_step_music_following(self, user_input=None):
        """Configure room media player for music following (v3.3.1)."""
        if user_input is not None:
            try:
                merged = {**self._config_entry.options, **user_input}
                _LOGGER.debug("music_following save: entry_id=%s, merged_keys=%d",
                              self._config_entry.entry_id, len(merged))
                return self.async_create_entry(title="", data=merged)
            except Exception:
                _LOGGER.exception("music_following save FAILED")
                raise

        data_schema = vol.Schema({
            vol.Optional(
                CONF_MUSIC_FOLLOWING_ENABLED,
                default=self._get_current(CONF_MUSIC_FOLLOWING_ENABLED, True)
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ROOM_MEDIA_PLAYER,
                default=self._get_current(CONF_ROOM_MEDIA_PLAYER) or vol.UNDEFINED
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="media_player")
            ),
            # v5.10.0 D11: per-room speaker loudness calibration. Applied
            # only on cross-platform generic transfers (Sonos ↔ WiiM etc.
            # where absolute volume levels aren't directly comparable).
            vol.Optional(
                CONF_ROOM_MEDIA_VOLUME_SCALE,
                default=self._get_current(
                    CONF_ROOM_MEDIA_VOLUME_SCALE,
                    DEFAULT_ROOM_MEDIA_VOLUME_SCALE,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_ROOM_MEDIA_VOLUME_SCALE,
                    max=MAX_ROOM_MEDIA_VOLUME_SCALE,
                    step=0.05,
                    mode=selector.NumberSelectorMode.SLIDER,
                )
            ),
        })

        return self.async_show_form(
            step_id="music_following",
            data_schema=data_schema,
        )

    async def async_step_energy(self, user_input=None):
        """Reconfigure energy monitoring."""
        if user_input is not None:
            try:
                merged = {**self._config_entry.options, **user_input}
                _LOGGER.debug("energy save: entry_id=%s, merged_keys=%d",
                              self._config_entry.entry_id, len(merged))
                return self.async_create_entry(title="", data=merged)
            except Exception:
                _LOGGER.exception("energy save FAILED")
                raise

        data_schema = vol.Schema({
            vol.Optional(
                CONF_POWER_SENSORS, 
                default=self._get_current(CONF_POWER_SENSORS, [])
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power", multiple=True)
            ),
            vol.Optional(
                CONF_ENERGY_SENSORS,
                default=self._get_energy_sensors_default()
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="energy", multiple=True)
            ),
            # ROOM-TYPE-TRIMMED-MENU-1 D2 (2026-11-05): no per-room
            # electricity rate. Room cost uses the Energy Coordinator's TOU
            # rate, else the house-wide rate (energy_billing). A stored room
            # value is left in place but no longer read or shown.
            vol.Optional(
                CONF_NOTIFY_DAILY_ENERGY, 
                default=self._get_current(CONF_NOTIFY_DAILY_ENERGY, False)
            ): selector.BooleanSelector(),
        })

        return self.async_show_form(
            step_id="energy",
            data_schema=data_schema,
            description_placeholders={"name": "Reconfigure energy monitoring"},
        )

    async def async_step_notifications(self, user_input=None):
        """Reconfigure notifications with override option."""
        if user_input is not None:
            try:
                merged = {**self._config_entry.options, **user_input}
                _LOGGER.debug("notifications save: entry_id=%s, merged_keys=%d",
                              self._config_entry.entry_id, len(merged))
                return self.async_create_entry(title="", data=merged)
            except Exception:
                _LOGGER.exception("notifications save FAILED")
                raise

        # Get available notify services
        notify_services = []
        if "notify" in self.hass.services.async_services():
            for service_name in self.hass.services.async_services()["notify"].keys():
                notify_services.append({
                    "label": f"notify.{service_name}",
                    "value": f"notify.{service_name}"
                })
        
        if not notify_services:
            notify_services.append({
                "label": "No notify services configured",
                "value": ""
            })

        # Get mobile_app device targets from notify services
        notify_targets = [{"label": "None", "value": ""}]
        for service in notify_services:
            service_name = service["value"].replace("notify.", "")
            if service_name.startswith("mobile_app_"):
                device_name = service_name.replace("mobile_app_", "").replace("_", " ").title()
                notify_targets.append({
                    "label": device_name,
                    "value": service_name
                })
        # If no mobile_app services, at least show the service names
        if len(notify_targets) == 1:
            for service in notify_services:
                if service["value"]:
                    notify_targets.append({
                        "label": service["label"],
                        "value": service["value"].replace("notify.", "")
                    })

        notify_levels = [
            {"label": "Off", "value": NOTIFY_LEVEL_OFF},
            {"label": "Errors Only", "value": NOTIFY_LEVEL_ERRORS},
            {"label": "Important Events", "value": NOTIFY_LEVEL_IMPORTANT},
            {"label": "All Events", "value": NOTIFY_LEVEL_ALL},
        ]

        # v3.1.0: Alert light colors
        alert_colors = [
            {"label": "Amber (Warning)", "value": ALERT_COLOR_AMBER},
            {"label": "Red (Critical)", "value": ALERT_COLOR_RED},
            {"label": "Blue (Info)", "value": ALERT_COLOR_BLUE},
            {"label": "Green (OK)", "value": ALERT_COLOR_GREEN},
            {"label": "White (Neutral)", "value": ALERT_COLOR_WHITE},
        ]

        # v3.20.1 D4: Conditional fields — override detail fields only when toggle is on
        schema_fields = {
            vol.Optional(
                CONF_OVERRIDE_NOTIFICATIONS,
                default=self._get_current(CONF_OVERRIDE_NOTIFICATIONS, False)
            ): selector.BooleanSelector(),
        }

        if self._get_current(CONF_OVERRIDE_NOTIFICATIONS, False):
            schema_fields[vol.Optional(CONF_NOTIFY_SERVICE)] = selector.SelectSelector(
                selector.SelectSelectorConfig(options=notify_services, mode=selector.SelectSelectorMode.DROPDOWN)
            )
            schema_fields[vol.Optional(CONF_NOTIFY_TARGET)] = selector.SelectSelector(
                selector.SelectSelectorConfig(options=notify_targets, mode=selector.SelectSelectorMode.DROPDOWN)
            )
            schema_fields[vol.Optional(
                CONF_NOTIFY_LEVEL,
                default=self._get_current(CONF_NOTIFY_LEVEL, NOTIFY_LEVEL_ERRORS)
            )] = selector.SelectSelector(
                selector.SelectSelectorConfig(options=notify_levels, mode=selector.SelectSelectorMode.DROPDOWN)
            )

        # v3.1.0: Alert lights color (picker MOVED to
        # options_lighting_behaviour per D8; color STAYS here per plan
        # REV 2.3.1 — it belongs with notification chrome, not the
        # lighting role sheet).
        schema_fields[vol.Optional(
            CONF_ALERT_LIGHT_COLOR,
            default=self._get_current(CONF_ALERT_LIGHT_COLOR, ALERT_COLOR_AMBER)
        )] = selector.SelectSelector(
            selector.SelectSelectorConfig(options=alert_colors, mode=selector.SelectSelectorMode.DROPDOWN)
        )

        data_schema = vol.Schema(schema_fields)

        return self.async_show_form(
            step_id="notifications",
            data_schema=data_schema,
            description_placeholders={
                "name": "Reconfigure notifications. Enable override to use room-specific settings instead of integration defaults."
            },
        )

    # =========================================================================
    # AI-ROOM-RULES-TRUST-REPAIR-1 §7: ROOM RULES (one entry, three actions)
    # =========================================================================
    # "Describe a rule" and "Run an automation" both produce ONE rule record
    # (rule_compiler); "Your rules" lists, turns off/on, re-checks, rewords
    # and deletes. Every write goes to entry.options with the full list
    # (D8); legacy CONF_AUTOMATION_CHAINS bindings are folded into the list
    # on the first write. The preview is written by code from the actions
    # that will run (INV-R4).

    _RULE_TRIGGER_LABELS: dict = {
        "enter": "Someone enters the room",
        "exit": "Someone leaves the room",
        "lux_dark": "The room gets dark",
        "lux_bright": "The room gets bright",
        "house_state_away": "House: Away",
        "house_state_arriving": "House: Arriving",
        "house_state_home_day": "House: Home Day",
        "house_state_home_evening": "House: Home Evening",
        "house_state_home_night": "House: Home Night",
        "house_state_sleep": "House: Sleep",
        "house_state_waking": "House: Waking",
        "house_state_guest": "House: Guest",
        "house_state_vacation": "House: Vacation",
        "energy_constraint": "Energy mode changes",
        "safety_hazard": "Smoke, CO or a leak",
        "security_event": "A security event",
    }

    def _rule_trigger_options(self) -> list[dict]:
        return [
            {"value": t, "label": self._RULE_TRIGGER_LABELS.get(t, t)}
            for t in AI_RULE_TRIGGER_OPTIONS
        ]

    def _room_rule_records(self) -> list[dict]:
        from .rule_compiler import rules_for_entry  # noqa: PLC0415
        return rules_for_entry(self._config_entry)

    def _room_rules_model_entity(self) -> str:
        """``CONF_ROOM_RULES_AI_TASK_ENTITY`` from the Coordinator Manager
        entry (rung 2); empty = HA's default AI Task entity."""
        from .const import (  # noqa: PLC0415
            CONF_ROOM_RULES_AI_TASK_ENTITY,
            DEFAULT_ROOM_RULES_AI_TASK_ENTITY,
            ENTRY_TYPE_COORDINATOR_MANAGER,
        )
        try:
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_COORDINATOR_MANAGER:
                    merged = {**entry.data, **entry.options}
                    return str(merged.get(
                        CONF_ROOM_RULES_AI_TASK_ENTITY, DEFAULT_ROOM_RULES_AI_TASK_ENTITY,
                    ) or "")
        except Exception:  # noqa: BLE001
            pass
        return DEFAULT_ROOM_RULES_AI_TASK_ENTITY

    def _room_rules_switch_entity(self) -> str | None:
        """The room's Room Rules switch, resolved by registry unique id
        ``{entry_id}_ai_automation`` (never a built name)."""
        try:
            reg = er.async_get(self.hass)
            return reg.async_get_entity_id(
                "switch", DOMAIN, f"{self._config_entry.entry_id}_ai_automation",
            )
        except Exception:  # noqa: BLE001
            return None

    def _room_rules_switch_off(self) -> bool:
        eid = self._room_rules_switch_entity()
        if not eid:
            return False
        st = self.hass.states.get(eid)
        return st is not None and st.state == "off"

    @staticmethod
    def _stored_rule(rec: dict) -> dict:
        """Record -> stored dict (CONF_AI_RULES item)."""
        keep = (
            "rule_id", "source", "trigger_type", "person", "conditions",
            "actions", "enabled", "description", "summary", "created_at",
            "automation_entity", "skip_condition",
        )
        out = {k: rec.get(k) for k in keep if rec.get(k) is not None}
        out["enabled"] = bool(rec.get("enabled", True))
        if rec.get("needs_parse"):
            out["needs_parsing"] = True
        return out

    async def _save_room_rules(self, records: list[dict], *, turn_on_switch: bool = False):
        """Write the FULL list to options (D8); fold legacy chains in."""
        stored = [self._stored_rule(r) for r in records]
        if turn_on_switch:
            eid = self._room_rules_switch_entity()
            if eid:
                try:
                    await self.hass.services.async_call(
                        "switch", "turn_on", {"entity_id": eid}, blocking=True,
                    )
                except Exception:  # noqa: BLE001
                    _LOGGER.warning("Room rules: could not turn on %s", eid, exc_info=True)
        return self.async_create_entry(
            title="",
            data={
                **self._config_entry.options,
                CONF_AI_RULES: stored,
                CONF_AUTOMATION_CHAINS: {},
            },
        )

    def _room_rule_preview(self, rec: dict) -> str:
        from .rule_compiler import render_rule_preview  # noqa: PLC0415
        return render_rule_preview(rec, self.hass, self._get_current(CONF_ROOM_NAME, "this room"))

    async def async_step_room_rules(self, user_input=None):
        """Room rules: Describe a rule / Run an automation / Your rules."""
        self._rule_draft = None
        self._rule_pending = None
        return self.async_show_menu(
            step_id="room_rules",
            menu_options=["room_rule_describe", "room_rule_automation", "room_rule_list"],
        )

    def _describe_schema(self, draft: dict):
        return vol.Schema({
            vol.Required(
                CONF_AI_RULE_DESCRIPTION, default=draft.get("text", ""),
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT, multiline=True)
            ),
            vol.Required(
                CONF_AI_RULE_TRIGGER, default=draft.get("trigger", "enter"),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=self._rule_trigger_options(),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_AI_RULE_PERSON,
                **({"default": draft["person"]} if draft.get("person") else {}),
            ): selector.EntitySelector(selector.EntitySelectorConfig(domain="person")),
        })

    async def async_step_room_rule_describe(self, user_input=None):
        """Describe a rule in words -> compile -> check your rule.

        Failure kinds stay apart (D3): ``model_unavailable`` names the model
        and keeps the wording; ``parse_failed`` means "could not understand";
        ``unsupported`` names what the rule cannot do. Nothing is saved."""
        from .rule_compiler import (  # noqa: PLC0415
            KIND_MODEL_UNAVAILABLE,
            KIND_UNSUPPORTED,
            SOURCE_DESCRIBED,
            compile_rule,
            room_entity_set,
        )
        draft = dict(getattr(self, "_rule_draft", None) or {})
        errors: dict = {}
        problem = ""
        placeholders = {"model": self._room_rules_model_entity() or "HA default", "problem": ""}
        if user_input is not None:
            text = str(user_input.get(CONF_AI_RULE_DESCRIPTION, "") or "").strip()
            trigger = user_input.get(CONF_AI_RULE_TRIGGER, "enter")
            person = str(user_input.get(CONF_AI_RULE_PERSON, "") or "").strip()
            draft.update({"text": text, "trigger": trigger, "person": person})
            self._rule_draft = draft
            if not text:
                errors["base"] = "rule_empty"
            else:
                cfg = {**self._config_entry.data, **self._config_entry.options}
                result = await compile_rule(
                    self.hass,
                    description=text,
                    trigger_type=trigger,
                    person=person,
                    room_name=self._get_current(CONF_ROOM_NAME, "this room"),
                    entities=room_entity_set(self.hass, cfg),
                    ai_task_entity=self._room_rules_model_entity(),
                )
                placeholders["model"] = result.model_entity or placeholders["model"]
                if result.kind == KIND_MODEL_UNAVAILABLE:
                    errors["base"] = "rule_model_unavailable"
                    problem = (
                        f"The rule writing model ({placeholders['model']}) is not "
                        "answering right now. Your wording is kept; try again later "
                        "or pick another model in Coordinator settings."
                    )
                elif result.kind == KIND_UNSUPPORTED:
                    errors["base"] = "rule_unsupported"
                    problem = f"This rule asks for something rules cannot do: {result.unsupported}"
                elif not result.ok:
                    errors["base"] = "rule_not_understood"
                    problem = "Could not understand this rule: " + "; ".join(result.errors[:3])
                else:
                    from homeassistant.util import dt as dt_util  # noqa: PLC0415
                    base = draft.get("rule") or {}
                    self._rule_pending = {
                        "rule_id": base.get("rule_id") or uuid.uuid4().hex[:8],
                        "source": SOURCE_DESCRIBED,
                        "trigger_type": trigger,
                        "person": person,
                        "conditions": result.conditions,
                        "actions": result.actions,
                        "enabled": base.get("enabled", True),
                        "description": text,
                        "summary": result.summary,
                        "created_at": base.get("created_at") or dt_util.utcnow().isoformat(),
                        "needs_parse": False,
                    }
                    return await self.async_step_room_rule_confirm()
        placeholders["problem"] = problem
        return self.async_show_form(
            step_id="room_rule_describe",
            data_schema=self._describe_schema(draft),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_room_rule_automation(self, user_input=None):
        """Run an automation when X (no model call)."""
        from .rule_compiler import (  # noqa: PLC0415
            SOURCE_AUTOMATION,
            automation_action,
            validate_actions,
        )
        errors: dict = {}
        if user_input is not None:
            auto = str(user_input.get("rule_automation", "") or "").strip()
            trigger = user_input.get(CONF_AI_RULE_TRIGGER, "enter")
            person = str(user_input.get(CONF_AI_RULE_PERSON, "") or "").strip()
            use_conditions = bool(user_input.get("rule_use_conditions", True))
            action = automation_action(auto, skip_condition=not use_conditions)
            if not auto or validate_actions(self.hass, [action], []):
                errors["base"] = "rule_automation_missing"
            else:
                from homeassistant.util import dt as dt_util  # noqa: PLC0415
                self._rule_pending = {
                    "rule_id": uuid.uuid4().hex[:8],
                    "source": SOURCE_AUTOMATION,
                    "trigger_type": trigger,
                    "person": person,
                    "conditions": [],
                    "actions": [action],
                    "automation_entity": auto,
                    "skip_condition": not use_conditions,
                    "enabled": True,
                    "description": "",
                    "summary": "",
                    "created_at": dt_util.utcnow().isoformat(),
                    "needs_parse": False,
                }
                return await self.async_step_room_rule_confirm()
        schema = vol.Schema({
            vol.Required(CONF_AI_RULE_TRIGGER, default="enter"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=self._rule_trigger_options(),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(CONF_AI_RULE_PERSON): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="person")
            ),
            vol.Required("rule_automation"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="automation")
            ),
            vol.Optional("rule_use_conditions", default=True): selector.BooleanSelector(),
        })
        return self.async_show_form(
            step_id="room_rule_automation", data_schema=schema, errors=errors,
        )

    async def async_step_room_rule_confirm(self, user_input=None):
        """Check your rule: the code-written preview, then a plain menu.

        Menu choices (screen pick 3, option B): "Save" and "Change the
        wording" are separate menu entries, never one combined form. When
        the room's Room Rules switch is off, "Save and turn on room rules"
        is offered first (the old default-on box, D3 / MEDIUM-5); plain
        "Save" then keeps the switch off."""
        pending = getattr(self, "_rule_pending", None)
        if not pending:
            return await self.async_step_room_rules()
        switch_off = self._room_rules_switch_off()
        options = ["room_rule_save", "room_rule_change_wording"]
        if switch_off:
            options = ["room_rule_save_turn_on", *options]
        return self.async_show_menu(
            step_id="room_rule_confirm",
            menu_options=options,
            description_placeholders={
                "preview": self._room_rule_preview(pending),
                "switch_note": (
                    "Room rules are off in this room." if switch_off else ""
                ),
            },
        )

    async def _commit_pending_rule(self, *, turn_on_switch: bool):
        pending = getattr(self, "_rule_pending", None)
        if not pending:
            return await self.async_step_room_rules()
        records = [r for r in self._room_rule_records() if r.get("rule_id") != pending["rule_id"]]
        # Keep the list order: replace in place when editing.
        existing_ids = [r.get("rule_id") for r in self._room_rule_records()]
        if pending["rule_id"] in existing_ids:
            idx = existing_ids.index(pending["rule_id"])
            records.insert(min(idx, len(records)), pending)
        else:
            records.append(pending)
        self._rule_pending = None
        self._rule_draft = None
        return await self._save_room_rules(records, turn_on_switch=turn_on_switch)

    async def async_step_room_rule_save(self, user_input=None):
        """Save: write the rule; the Room Rules switch is left as it is."""
        return await self._commit_pending_rule(turn_on_switch=False)

    async def async_step_room_rule_save_turn_on(self, user_input=None):
        """Save and turn on room rules in this room (offered only when off)."""
        return await self._commit_pending_rule(
            turn_on_switch=self._room_rules_switch_off(),
        )

    async def async_step_room_rule_change_wording(self, user_input=None):
        """Back to the step the rule came from, without saving."""
        pending = getattr(self, "_rule_pending", None)
        self._rule_pending = None
        if pending is None or pending.get("source") == "described":
            return await self.async_step_room_rule_describe()
        return await self.async_step_room_rule_automation()

    def _rule_status_words(self, rec: dict) -> str:
        from .rule_compiler import rule_status  # noqa: PLC0415
        status = rule_status(rec)
        if status == "needs_parse":
            return "Needs re-check"
        if status == "disabled":
            return "Off"
        coord = (self.hass.data.get(DOMAIN, {}) or {}).get(self._config_entry.entry_id)
        st = (getattr(coord, "_rule_stats", None) or {}).get(rec.get("rule_id"), {}) if coord else {}
        if st.get("last_fire"):
            from homeassistant.util import dt as dt_util  # noqa: PLC0415
            ts = dt_util.parse_datetime(str(st["last_fire"]))
            if ts is not None:
                mins = max(0, int((dt_util.utcnow() - ts).total_seconds() // 60))
                ago = f"{mins} min ago" if mins < 120 else f"{mins // 60} h ago"
                return f"Active, ran {ago}"
            return "Active"
        skips = st.get("skips_by_reason") or {}
        if skips:
            top = max(skips.items(), key=lambda kv: kv[1])[0]
            return f"Never ran: {top}"
        return "Active"

    async def async_step_room_rule_list(self, user_input=None):
        """Your rules: one line each; pick one to manage it."""
        records = self._room_rule_records()
        if user_input is not None:
            selected = user_input.get("selected_rule")
            if selected:
                self._rule_selected = selected
                return await self.async_step_room_rule_manage()
            return await self.async_step_room_rules()
        if not records:
            return self.async_show_form(
                step_id="room_rule_list",
                data_schema=vol.Schema({}),
                description_placeholders={"rules_summary": "No rules in this room yet."},
            )
        options = []
        lines = []
        for rec in records:
            label = f"{self._room_rule_preview(rec)} - {self._rule_status_words(rec)}"
            options.append({"value": rec.get("rule_id", ""), "label": label})
            lines.append(f"- {label}")
        return self.async_show_form(
            step_id="room_rule_list",
            data_schema=vol.Schema({
                vol.Optional("selected_rule"): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=options, mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
            }),
            description_placeholders={"rules_summary": "\n".join(lines)},
        )

    def _selected_record(self) -> dict | None:
        rid = getattr(self, "_rule_selected", None)
        for rec in self._room_rule_records():
            if rec.get("rule_id") == rid:
                return rec
        return None

    async def async_step_room_rule_manage(self, user_input=None):
        rec = self._selected_record()
        if rec is None:
            return await self.async_step_room_rules()
        options = ["room_rule_toggle", "room_rule_delete"]
        if rec.get("source") == "described":
            options = ["room_rule_toggle", "room_rule_recheck", "room_rule_reword", "room_rule_delete"]
        return self.async_show_menu(
            step_id="room_rule_manage",
            menu_options=options,
            description_placeholders={"preview": self._room_rule_preview(rec)},
        )

    async def async_step_room_rule_toggle(self, user_input=None):
        rec = self._selected_record()
        if rec is None:
            return await self.async_step_room_rules()
        records = []
        for r in self._room_rule_records():
            if r.get("rule_id") == rec.get("rule_id"):
                r = {**r, "enabled": not r.get("enabled", True)}
            records.append(r)
        return await self._save_room_rules(records)

    async def async_step_room_rule_recheck(self, user_input=None):
        """Re-check from its wording (the D8 re-parse): compiles the stored
        description again; on success the rule is replaced in options."""
        rec = self._selected_record()
        if rec is None:
            return await self.async_step_room_rules()
        self._rule_draft = {
            "text": rec.get("description", ""), "trigger": rec.get("trigger_type", "enter"),
            "person": rec.get("person", ""), "rule": rec,
        }
        return await self.async_step_room_rule_describe(user_input={
            CONF_AI_RULE_DESCRIPTION: rec.get("description", ""),
            CONF_AI_RULE_TRIGGER: rec.get("trigger_type", "enter"),
            CONF_AI_RULE_PERSON: rec.get("person", ""),
        })

    async def async_step_room_rule_reword(self, user_input=None):
        rec = self._selected_record()
        if rec is None:
            return await self.async_step_room_rules()
        self._rule_draft = {
            "text": rec.get("description", ""), "trigger": rec.get("trigger_type", "enter"),
            "person": rec.get("person", ""), "rule": rec,
        }
        return await self.async_step_room_rule_describe()

    async def async_step_room_rule_delete(self, user_input=None):
        rec = self._selected_record()
        if rec is None:
            return await self.async_step_room_rules()
        if user_input is not None:
            if user_input.get("confirm_delete"):
                records = [r for r in self._room_rule_records() if r.get("rule_id") != rec.get("rule_id")]
                self._rule_selected = None
                return await self._save_room_rules(records)
            return await self.async_step_room_rules()
        return self.async_show_form(
            step_id="room_rule_delete",
            data_schema=vol.Schema({
                vol.Required("confirm_delete", default=False): selector.BooleanSelector(),
            }),
            description_placeholders={"preview": self._room_rule_preview(rec)},
        )

    # =========================================================================
    # APPLIANCE-MGMT-REFINE-1 v1b: Appliance record onboarding flow
    # =========================================================================
    # First-class operator surface for CONF_APPLIANCE_RECORDS — add/edit/remove
    # per-appliance records with a functional_domain + optional room + per-role
    # entity references (power/energy/control/state). REUSE map (per plan):
    #  - Menu pattern      : zone-picker __getattr__ + dict async_show_menu
    #                        (above; _ZONE_PICK_PREFIX exemplar).
    #  - EntitySelector    : per-role EntitySelector w/ multiple=True modeled on
    #                        CONF_ENERGY_CIRCUIT_EXTRA_ENTITIES at :5457.
    #  - No-reload path    : CONF_APPLIANCE_RECORDS is in
    #                        OPTIONS_RELOAD_SUPPRESS_KEYS + _NO_LIVE_ATTR_KEYS
    #                        (__init__.py); the coordinator re-reads from
    #                        entry.options fresh on every resolve_census tick.
    #
    # Fragile patterns explicitly AVOIDED (per plan §"Fragile patterns"):
    #  - No device_id / MAC / model auto-merge across integrations. Grouping is
    #    entirely operator-declared.
    #  - No media_player platform allow/deny literals.
    #  - No name-string model parsing.
    #  - No RestoreEntity for state (records live in CM entry options).
    async def async_step_coordinator_appliance(self, user_input=None):
        """Show the appliance record picker menu (add / pick-to-edit)."""
        import uuid as _uuid
        from .const import CONF_APPLIANCE_RECORDS

        # Per value entry/exit rule: reset any prior edit selection at the
        # picker boundary so a stale edit target from a previous flow leg
        # cannot leak into the add branch (A-LOW-2).
        self._appliance_edit_id = None

        records = list(self._get_current(CONF_APPLIANCE_RECORDS, []) or [])

        menu_options: dict[str, str] = {
            _APPLIANCE_ADD_KEY: "➕ Add new appliance",
        }
        # Menu is keyed by STABLE record id (uuid string), never by list
        # index. Records missing an `id` (legacy — none in prod) get one
        # minted here so the picker still routes deterministically for
        # this render. A subsequent save persists the id on the record.
        # `_appliance_menu_map`: menu-key -> record `id`.
        self._appliance_menu_map: dict[str, str] = {}
        for i, rec in enumerate(records):
            if not isinstance(rec, dict):
                continue
            rec_id = rec.get("id")
            if not isinstance(rec_id, str) or not rec_id:
                rec_id = _uuid.uuid4().hex
                # Best-effort: stamp the in-memory record so subsequent
                # renders within this flow instance stay stable. The
                # canonical persist happens on next save.
                rec["id"] = rec_id
            name = str(rec.get("name") or f"Appliance {i + 1}")
            domain = str(rec.get("functional_domain") or "other")
            key = f"{_APPLIANCE_PICK_PREFIX}{rec_id}"
            menu_options[key] = f"✏️ {name} [{domain}]"
            self._appliance_menu_map[key] = rec_id

        return self.async_show_menu(
            step_id="coordinator_appliance",
            menu_options=menu_options,
        )

    async def async_step_appliance_form(self, user_input=None):
        """Add or edit a single appliance record.

        Editing when ``self._appliance_edit_id`` is a stable record `id`
        string; adding when it is None. A ``remove`` boolean on the
        submitted form deletes the record instead of updating it.

        Records are keyed by a stable ``id`` (uuid) minted at create.
        The picker menu maps its menu-keys to record ids
        (``_appliance_menu_map``), so a stale menu (record removed or
        reordered by another concurrent options-flow tab) cannot cause
        the wrong record to be edited or deleted — the by-id lookup
        misses and we re-render the picker.

        Reject-at-validation (plan §"reject-at-validation for entity
        exclusivity"): a record whose entity_id list overlaps any OTHER
        record is refused with a per-form error — the flow re-renders with
        the offending fields highlighted rather than saving and letting the
        v1a reader take last-wins-with-removal.
        """
        import uuid as _uuid
        from .const import CONF_APPLIANCE_RECORDS
        from .domain_coordinators.appliance_const import (
            FUNCTIONAL_DOMAINS,
            DOMAIN_OTHER,
            ROLE_POWER, ROLE_ENERGY, ROLE_CONTROL, ROLE_STATE,
        )

        edit_id = getattr(self, "_appliance_edit_id", None)
        records: list[dict] = list(
            self._get_current(CONF_APPLIANCE_RECORDS, []) or []
        )

        # Resolve the edit target by stable id, not by index. If an
        # edit_id was set but no record with that id is present in the
        # current list, the menu is stale — re-render the picker rather
        # than silently falling through to the add form (would double-add)
        # or letting the remove branch delete the wrong record.
        edit_index: int | None = None
        if isinstance(edit_id, str) and edit_id:
            for j, r in enumerate(records):
                if isinstance(r, dict) and r.get("id") == edit_id:
                    edit_index = j
                    break
            if edit_index is None:
                return await self.async_step_coordinator_appliance()

        if edit_index is not None:
            current = records[edit_index] or {}
        else:
            current = {}
        cur_refs = current.get("entity_refs") or {}

        errors: dict[str, str] = {}

        if user_input is not None:
            # Remove path — delete the record and return to the picker.
            # Existence-guarded via `edit_index is not None` (the by-id
            # lookup above already ruled out the stale-menu case).
            if user_input.get("remove") and edit_index is not None:
                new_records = [
                    r for j, r in enumerate(records) if j != edit_index
                ]
                merged = {
                    **self._config_entry.options,
                    CONF_APPLIANCE_RECORDS: new_records,
                }
                return self.async_create_entry(title="", data=merged)

            name = (user_input.get("name") or "").strip()
            functional_domain = (
                user_input.get("functional_domain") or DOMAIN_OTHER
            )
            room = user_input.get("room") or None
            new_refs = {
                ROLE_POWER: list(user_input.get(ROLE_POWER) or []),
                ROLE_ENERGY: list(user_input.get(ROLE_ENERGY) or []),
                ROLE_CONTROL: list(user_input.get(ROLE_CONTROL) or []),
                ROLE_STATE: list(user_input.get(ROLE_STATE) or []),
            }

            if not name:
                errors["name"] = "name_required"

            # A-LOW-1: a record with a name but ZERO entities across all
            # four roles is useless — the census reader would surface a
            # ghost. Reject at validation.
            if name and not any(new_refs[r] for r in (
                ROLE_POWER, ROLE_ENERGY, ROLE_CONTROL, ROLE_STATE,
            )):
                errors["base"] = "no_entities"

            # Reject-at-validation: entity-exclusivity across OTHER records.
            claimed_by_others: set[str] = set()
            for j, other in enumerate(records):
                if not isinstance(other, dict):
                    continue
                if edit_index is not None and j == edit_index:
                    continue
                oref = other.get("entity_refs") or {}
                for role in (
                    ROLE_POWER, ROLE_ENERGY, ROLE_CONTROL, ROLE_STATE,
                ):
                    for eid in oref.get(role) or []:
                        if isinstance(eid, str) and eid:
                            claimed_by_others.add(eid)

            for role, eids in new_refs.items():
                for eid in eids:
                    if eid in claimed_by_others:
                        errors[role] = "entity_already_claimed"
                        break

            if not errors:
                # Preserve the existing record's stable id on edit; mint
                # a fresh uuid on create so the picker/menu can key by it
                # deterministically across renders and concurrent flows.
                rec_id = current.get("id") if edit_index is not None else None
                if not isinstance(rec_id, str) or not rec_id:
                    rec_id = _uuid.uuid4().hex
                new_rec = {
                    "id": rec_id,
                    "name": name,
                    "functional_domain": functional_domain,
                    "room": room,
                    "entity_refs": new_refs,
                    # Operator-declared record — tag it as such. The v1a
                    # reader passes source_tags through verbatim.
                    "source_tags": list(
                        current.get("source_tags") or ["ura_config"]
                    ),
                }
                if edit_index is not None:
                    new_records = list(records)
                    new_records[edit_index] = new_rec
                else:
                    new_records = list(records) + [new_rec]

                merged = {
                    **self._config_entry.options,
                    CONF_APPLIANCE_RECORDS: new_records,
                }
                return self.async_create_entry(title="", data=merged)

        domain_options = [
            {"value": d, "label": d.replace("_", " ").title()}
            for d in FUNCTIONAL_DOMAINS
        ]

        schema_dict: dict = {
            vol.Required(
                "name",
                default=current.get("name", vol.UNDEFINED),
            ): str,
            vol.Required(
                "functional_domain",
                default=current.get("functional_domain", DOMAIN_OTHER),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=domain_options,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                "room",
                description={"suggested_value": current.get("room")},
            ): str,
            vol.Optional(
                ROLE_POWER,
                default=list(cur_refs.get(ROLE_POWER) or []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor", device_class="power", multiple=True,
                )
            ),
            vol.Optional(
                ROLE_ENERGY,
                default=list(cur_refs.get(ROLE_ENERGY) or []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor", device_class="energy", multiple=True,
                )
            ),
            vol.Optional(
                ROLE_CONTROL,
                default=list(cur_refs.get(ROLE_CONTROL) or []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(multiple=True)
            ),
            vol.Optional(
                ROLE_STATE,
                default=list(cur_refs.get(ROLE_STATE) or []),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(multiple=True)
            ),
        }
        # Editing an existing record exposes the delete checkbox.
        if edit_index is not None:
            schema_dict[vol.Optional("remove", default=False)] = (
                selector.BooleanSelector()
            )

        return self.async_show_form(
            step_id="appliance_form",
            data_schema=vol.Schema(schema_dict),
            errors=errors,
        )
