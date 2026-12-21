"""GARAGE-ONE-STEP-TURN-ON-1 D1: one derivation resolver for garage auto-open.

Plan: ``docs/planning/PLANNING_garage_one_step_turn_on.md`` §7 D1 (reviewed,
``docs/reviews/code-review/PLAN_garage_one_step_turn_on_review.md``).

Per person, the inputs the garage auto-open needs (phones, in-car entities,
car Bluetooth names, door) come from ONE function, used by the arrival
producer (``arrival_approach.ArrivalApproachProducer.resolve``), the consumer
(``AutoOpenController.effective_doors`` / setup status) and the Security form.

Identity model: produces inputs to F5 (P is arriving) and reads F1
(``person.*``). Consumer class: access (manual §5.5(a)). No camera or face
identity is read.

Invariants (plan §2):
* INV-O1 explicit wins: a non-empty stored value is used verbatim, no
  derivation runs for that field.
* INV-O2 registry-bound: a derived acting input comes only from the person's
  ``person.*`` trackers, an app sensor on such a phone's config entry (by app
  key = HA's unique_id suffix rule), resident-only paired arrivals, or an
  explicit pick. Never from an entity-id or name string. A phone that is only
  logged in as the person's HA user is NOT theirs (a login is not ownership,
  review D-HIGH-1): it is offered as a pick (``login_candidates``) and counts,
  with its in-car sensors, only once picked.
* INV-O3 never widens: a derived door is one configured door; nothing adds a
  person to the allowlist.
* INV-O5 phones only, freshest wins: only phone-OS mobile_app trackers are
  derived; ``phone_gps`` is the freshest real reading among them.

Pure apart from reading ``hass.states`` / ``hass.config_entries`` / the
registries handed in. The iCloud3 index reads a file and runs only in the
executor (:func:`async_icloud3_index`).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from .const import (
    CONF_PERSON_IN_CAR_ENTITIES,
    CONF_SECURITY_GARAGE_ENTITIES,
    DOMAIN,
    GARAGE_BLE_TRACKER_PLATFORMS,
    GARAGE_CAR_BT_CANDIDATE_DECAY_D,
    GARAGE_CAR_BT_LEARN_MIN,
    GARAGE_DOOR_LEARN_KEEP,
    GARAGE_DOOR_LEARN_MIN,
    GARAGE_DOOR_LEARN_SHARE,
    GARAGE_GPS_SKIPPED_PLATFORMS,
    GARAGE_ICLOUD3_MIRROR_ATTR,
    GARAGE_ICLOUD3_PHONE_TYPES,
    GARAGE_IN_CAR_APP_SENSOR_KEYS,
    GARAGE_INPUT_RESOLVE_TTL_S,
    GARAGE_LOCATION_PERMISSION_KEY,
    GARAGE_LOCATION_PERMISSION_OK,
    GARAGE_PHONE_FIX_BOOT_GRACE_S,
    GARAGE_PHONE_OS_NAMES,
    GARAGE_PHONE_STALE_D,
    GARAGE_PROFILE_TRACKER_PLATFORMS,
)

_LOGGER = logging.getLogger(__name__)

MOBILE_APP = "mobile_app"
ICLOUD3 = "icloud3"
BT_KEY = "bluetooth_connection"
# Sources of a derived value (display + tests).
SRC_EXPLICIT = "explicit"
SRC_PERSON_TRACKER = "person_tracker"
SRC_USER_LINK = "user_link"
SRC_APP_SENSOR = "app_sensor"
SRC_LEARNED = "learned"
SRC_ALL = "every_door"
SRC_NONE = "none"
# Health reasons (status + setup page keys).
H_NO_PHONE = "no_phone"
H_NO_FIX = "no_fix"
H_LOCATION_PERMISSION = "location_permission"
H_IN_CAR_DISABLED = "in_car_disabled"
H_NO_IN_CAR = "no_in_car"
H_CAR_BT_NOT_SET = "car_bt_not_set"
H_SEVERAL_DOORS = "several_doors"
H_NOT_A_PHONE = "not_a_phone"
H_PICK_PHONE = "pick_phone"
H_PERMISSION_UNKNOWN = "location_permission_unknown"
H_DOOR_NOT_CONFIGURED = "door_not_configured"
# URA's start (module import at integration setup): a tracker stamp inside
# GARAGE_PHONE_FIX_BOOT_GRACE_S of it is a restored state of unknown age.
_BOOT_AT = datetime.now(UTC)
_IC3_CACHE_KEY = "garage_icloud3_index"
_ic3_missing_logged = False


@dataclass
class DerivedInputs:
    """One person's garage inputs, each with its source."""

    person: str
    phones: list[str] = field(default_factory=list)
    phones_source: str = SRC_NONE
    phone_via: dict[str, str] = field(default_factory=dict)
    login_person: dict[str, str] = field(default_factory=dict)
    fixed_now: dict[str, str] = field(default_factory=dict)
    phone_entries: list[str] = field(default_factory=list)
    phone_devices: list[str] = field(default_factory=list)
    unfixed_phones: list[str] = field(default_factory=list)
    login_candidates: list[str] = field(default_factory=list)
    ble: list[str] = field(default_factory=list)
    in_car: list[str] = field(default_factory=list)
    in_car_source: str = SRC_NONE
    bt_sensors: list[str] = field(default_factory=list)
    car_bt: list[str] = field(default_factory=list)
    car_bt_source: str = SRC_NONE
    car_bt_candidates: list[str] = field(default_factory=list)
    doors: list[str] = field(default_factory=list)
    doors_source: str = SRC_NONE
    door_votes: tuple[int, int] = (0, 0)
    health: list[str] = field(default_factory=list)


# ------------------------------------------------------------------- pure


def str_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, (list, tuple, set, frozenset)):
        return [str(v) for v in value if isinstance(v, str) and v]
    return []


def app_key(webhook_id: Any, unique_id: Any) -> str | None:
    """The companion-app sensor key: HA ``mobile_app/webhook.py``
    ``_extract_sensor_unique_id`` (``unique_id[len(webhook_id) + 1:]``),
    applied only when the unique_id really carries the webhook prefix."""
    if not isinstance(webhook_id, str) or not webhook_id or not isinstance(unique_id, str):
        return None
    prefix = f"{webhook_id}_"
    if not unique_id.startswith(prefix):
        return None
    return unique_id[len(prefix):]


def freshest_gps_state(readings: list[tuple[str, datetime | None]]) -> str:
    """INV-O5: the phone_gps value is the freshest REAL reading.

    ``readings`` = [(per-tracker state, last_updated)] in list order. A real
    reading is any state but ``unknown``; unknown never beats a real one.
    Ranking is the person_coordinator rule ``_gps_newer_or_equal`` (newest
    stamp; no stamp ranks oldest; a tie goes to the later tracker)."""
    from .person_coordinator import _gps_newer_or_equal  # noqa: PLC0415

    best: str | None = None
    best_at: datetime | None = None
    for state, at in readings:
        if state in (None, "unknown"):
            continue
        if best is None or _gps_newer_or_equal(at, best_at):
            best, best_at = state, at
    return best or "unknown"


def derive_doors(explicit: list[str], configured: list[str],
                 votes: list[Any]) -> tuple[list[str], str, tuple[int, int]]:
    """INV-O1 / INV-O3: the person's doors, source and (n, m) vote count.

    explicit (profile) -> the configured ones among them; else a learned
    door (>= GARAGE_DOOR_LEARN_MIN votes and >= GARAGE_DOOR_LEARN_SHARE of
    the last GARAGE_DOOR_LEARN_KEEP votes, still configured); else every
    configured door."""
    if explicit:
        return [d for d in configured if d in explicit], SRC_EXPLICIT, (0, 0)
    recent = [v[0] for v in (votes or []) if isinstance(v, (list, tuple)) and v
              and isinstance(v[0], str)][-GARAGE_DOOR_LEARN_KEEP:]
    if GARAGE_DOOR_LEARN_MIN > 0 and len(configured) > 1 and recent:
        counts: dict[str, int] = {}
        for d in recent:
            counts[d] = counts.get(d, 0) + 1
        door, n = max(counts.items(), key=lambda kv: kv[1])
        if (door in configured and n >= GARAGE_DOOR_LEARN_MIN
                and n >= GARAGE_DOOR_LEARN_SHARE * len(recent)):
            return [door], SRC_LEARNED, (n, len(recent))
    return list(configured), SRC_ALL, (0, len(recent))


def car_bt_candidates_of(stats: dict[str, Any] | None, now: datetime) -> list[str]:
    """§4.2 (review fix-up: pick only): names connected at >=
    GARAGE_CAR_BT_LEARN_MIN voted arrivals, last seen at one within
    GARAGE_CAR_BT_CANDIDATE_DECAY_D. Offered on People; never bound here."""
    out: list[str] = []
    if GARAGE_CAR_BT_LEARN_MIN <= 0:
        return out
    cut = now - timedelta(days=GARAGE_CAR_BT_CANDIDATE_DECAY_D)
    for name, c in sorted((stats or {}).items()):
        if not isinstance(c, dict) or int(c.get("arr", 0) or 0) < GARAGE_CAR_BT_LEARN_MIN:
            continue
        at = _parse(c.get("at"))
        if at is None or at < cut:
            continue
        out.append(name)
    return out


def _has_fix(st: Any) -> bool:
    attrs = getattr(st, "attributes", None) or {}
    lat, lon = attrs.get("latitude"), attrs.get("longitude")
    return isinstance(lat, (int, float)) and isinstance(lon, (int, float))


def fix_at(st: Any, boot_at: datetime | None = None) -> datetime | None:
    """When the tracker last reported a location (review A-1 / B-M3): the
    state's ``last_reported`` (HA core ``State``: bumped on every report,
    even an unchanged one), else ``last_updated``. HA's mobile_app tracker
    restores its last lat/lon at boot, so a stamp within
    GARAGE_PHONE_FIX_BOOT_GRACE_S of URA's start is unknown age = None."""
    if not _has_fix(st):
        return None
    at = getattr(st, "last_reported", None) or getattr(st, "last_updated", None)
    if not isinstance(at, datetime):
        return None
    start = boot_at or _BOOT_AT
    if at <= start + timedelta(seconds=GARAGE_PHONE_FIX_BOOT_GRACE_S):
        return None
    return at


def _entries_for(reg: Any, entry_id: str, cache: dict[str, list[Any]]) -> list[Any]:
    """Registry entities of one config entry: HA's index
    (``get_entries_for_config_entry_id``, review B-L4), else one walk; cached
    for this derivation."""
    if entry_id in cache:
        return cache[entry_id]
    try:
        out = list(reg.entities.get_entries_for_config_entry_id(entry_id))
    except Exception:  # noqa: BLE001
        out = [e for e in _reg_entities(reg) if getattr(e, "config_entry_id", None) == entry_id]
    cache[entry_id] = out
    return out


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


# ------------------------------------------------------------ registries


def _reg_entities(reg: Any) -> list[Any]:
    try:
        return list(reg.entities.values())
    except Exception:  # noqa: BLE001
        return []


def mobile_app_entries(hass: Any) -> dict[str, Any]:
    """entry_id -> mobile_app config entry (registry objects, never names)."""
    out: dict[str, Any] = {}
    try:
        entries = hass.config_entries.async_entries(MOBILE_APP)
    except Exception:  # noqa: BLE001
        return out
    for e in entries or []:
        if getattr(e, "domain", None) == MOBILE_APP and getattr(e, "entry_id", None):
            out[e.entry_id] = e
    return out


def _entry_data(entry: Any) -> dict[str, Any]:
    return dict(getattr(entry, "data", None) or {})


def person_user_id(hass: Any, person: str) -> str | None:
    st = hass.states.get(person)
    uid = (getattr(st, "attributes", None) or {}).get("user_id")
    return uid if isinstance(uid, str) and uid else None


def _login_person(hass: Any, user_id: Any) -> str | None:
    from .person_ids import person_state_for_user_id  # noqa: PLC0415

    try:
        st = person_state_for_user_id(hass, user_id)
    except Exception:  # noqa: BLE001
        return None
    return getattr(st, "entity_id", None)


# ------------------------------------------------------------- derivation


def derive_person_inputs(
    hass: Any,
    person: str,
    profile: dict[str, Any] | None,
    cfg: dict[str, Any] | None,
    learned: dict[str, Any] | None,
    ic3_index: Any = None,  # noqa: ARG001 - iCloud3 joins only via an explicit pick
    *,
    reg: Any,
    now: datetime,
    boot_at: datetime | None = None,
) -> DerivedInputs:
    """One person's derived garage inputs (plan §7 D1)."""
    from .person_profiles import (  # noqa: PLC0415
        car_bluetooth, garage_doors, in_car_entities, phone_trackers,
    )

    profile = profile or {}
    cfg = cfg or {}
    learned = learned or {}
    d = DerivedInputs(person=person)
    entries = mobile_app_entries(hass)
    pst = hass.states.get(person)
    person_trackers = str_list((getattr(pst, "attributes", None) or {}).get("device_trackers"))
    uid = person_user_id(hass, person)
    seen = dict(learned.get("phones_seen") or {})
    by_entry: dict[str, list[Any]] = {}
    stale_cut = now - timedelta(days=GARAGE_PHONE_STALE_D)

    def _ent(eid: str) -> Any:
        try:
            return reg.async_get(eid)
        except Exception:  # noqa: BLE001
            return None

    # ---- phones (derived set; the explicit pick replaces it below) ----
    derived: list[str] = []
    other_gps: list[str] = []
    phone_entry_ids: list[str] = []

    def _consider_mobile(tid: str, ent: Any, via: str) -> None:
        entry = entries.get(getattr(ent, "config_entry_id", None))
        data = _entry_data(entry)
        if data.get("os_name") not in GARAGE_PHONE_OS_NAMES:
            d.health.append(f"{H_NOT_A_PHONE}:{tid}")
            return
        eid_entry = entry.entry_id
        if eid_entry not in phone_entry_ids:
            phone_entry_ids.append(eid_entry)
        dev = getattr(ent, "device_id", None)
        if dev and dev not in d.phone_devices:
            d.phone_devices.append(dev)
        login = _login_person(hass, data.get("user_id"))
        if login:
            d.login_person[tid] = login
        at = fix_at(hass.states.get(tid), boot_at)
        if at is not None:
            d.fixed_now[tid] = at.isoformat()
        stored = _parse(seen.get(tid))
        last = max((x for x in (at, stored) if x is not None), default=None)
        if last is None or last < stale_cut:
            if tid not in d.unfixed_phones:
                d.unfixed_phones.append(tid)
            return
        if tid not in derived:
            derived.append(tid)
            d.phone_via[tid] = via

    for tid in person_trackers:
        ent = _ent(tid)
        platform = getattr(ent, "platform", None)
        if platform in GARAGE_BLE_TRACKER_PLATFORMS:
            d.ble.append(tid)
            continue
        if platform is None or platform in GARAGE_GPS_SKIPPED_PLATFORMS:
            continue
        if platform == MOBILE_APP:
            _consider_mobile(tid, ent, SRC_PERSON_TRACKER)
            continue
        # Another GPS platform the operator put on the HA person (kept as
        # before; not a derivation).
        if (getattr(hass.states.get(tid), "attributes", None) or {}).get("source_type") == "gps":
            other_gps.append(tid)
            d.phone_via[tid] = SRC_PERSON_TRACKER
    if uid:
        # D-HIGH-1: a login is not ownership. Phone-OS trackers on the
        # person's HA login and on nobody's person.* are only offered.
        owned = trackers_on_any_person(hass)
        for entry_id, entry in entries.items():
            data = _entry_data(entry)
            if data.get("user_id") != uid or data.get("os_name") not in GARAGE_PHONE_OS_NAMES:
                continue
            for ent in _entries_for(reg, entry_id, by_entry):
                eid = str(getattr(ent, "entity_id", ""))
                if (eid.startswith("device_tracker.") and eid not in owned
                        and eid not in d.login_candidates):
                    d.login_candidates.append(eid)

    explicit = []
    for tid in phone_trackers(profile):
        ent = _ent(tid)
        if getattr(ent, "platform", None) in GARAGE_PROFILE_TRACKER_PLATFORMS:
            explicit.append(tid)
            # A picked app phone is the person's: its sensors count.
            entry_id = getattr(ent, "config_entry_id", None)
            if getattr(ent, "platform", None) == MOBILE_APP and entry_id in entries:
                if entry_id not in phone_entry_ids:
                    phone_entry_ids.append(entry_id)
                dev = getattr(ent, "device_id", None)
                if dev and dev not in d.phone_devices:
                    d.phone_devices.append(dev)
    d.phone_entries = phone_entry_ids
    d.login_candidates = [t for t in d.login_candidates if t not in explicit]
    if explicit:
        gps = explicit
        d.phones_source = SRC_EXPLICIT
        d.phone_via = {t: SRC_EXPLICIT for t in explicit}
    else:
        gps = [*derived, *other_gps]
        d.phones_source = SRC_PERSON_TRACKER if gps else SRC_NONE
    # An iCloud3 tracker mirroring an app tracker in the set is one source.
    mirrored = []
    for tid in gps:
        mirror = (getattr(hass.states.get(tid), "attributes", None) or {}).get(
            GARAGE_ICLOUD3_MIRROR_ATTR)
        if isinstance(mirror, str) and mirror in gps and mirror != tid:
            mirrored.append(tid)
    d.phones = [t for t in gps if t not in mirrored]
    if not d.phones:
        d.health.append(H_NO_FIX if d.unfixed_phones
                        else H_PICK_PHONE if d.login_candidates else H_NO_PHONE)

    # ---- app sensors on every phone-OS entry (fix or not, re-review R1) ----
    app_in_car: list[str] = []
    for ent in [e for x in phone_entry_ids for e in _entries_for(reg, x, by_entry)]:
        entry_id = getattr(ent, "config_entry_id", None)
        eid = str(getattr(ent, "entity_id", ""))
        if not eid.startswith(("sensor.", "binary_sensor.")):
            continue
        key = app_key(_entry_data(entries.get(entry_id)).get("webhook_id"),
                      getattr(ent, "unique_id", None))
        if key == GARAGE_LOCATION_PERMISSION_KEY:
            st = hass.states.get(eid)
            val = str(getattr(st, "state", "") or "").strip().lower()
            if getattr(ent, "disabled_by", None) is not None:
                # A-6: a disabled sensor tells nothing about the permission.
                d.health.append(H_PERMISSION_UNKNOWN)
            elif (st is not None and val not in ("unknown", "unavailable", "")
                    and val not in GARAGE_LOCATION_PERMISSION_OK):
                d.health.append(H_LOCATION_PERMISSION)
            continue
        if key not in GARAGE_IN_CAR_APP_SENSOR_KEYS:
            continue
        if getattr(ent, "disabled_by", None) is not None:
            d.health.append(f"{H_IN_CAR_DISABLED}:{eid}")
            continue
        if key == BT_KEY:
            d.bt_sensors.append(eid)
            continue
        app_in_car.append(eid)

    # ---- car Bluetooth ----
    # Pick only (review A-3 / A-4 / D-MED-2): learned names never bind.
    if car_bluetooth(profile):
        d.car_bt, d.car_bt_source = list(car_bluetooth(profile)), SRC_EXPLICIT
    d.car_bt_candidates = [c for c in car_bt_candidates_of(learned.get("car_bt"), now)
                           if c not in d.car_bt]

    # ---- in-car ----
    prof_in_car = in_car_entities(profile)
    conf_in_car: list[str] = []
    raw = cfg.get(CONF_PERSON_IN_CAR_ENTITIES) or []
    if isinstance(raw, dict):
        conf_in_car = str_list(raw.get(person))
    else:
        devs = set(d.phone_devices)
        for tid in d.phones:
            dev = getattr(_ent(tid), "device_id", None)
            if dev:
                devs.add(dev)
        for eid in str_list(raw):
            if getattr(_ent(eid), "device_id", None) in devs:
                conf_in_car.append(eid)
    if prof_in_car:
        d.in_car, d.in_car_source = list(prof_in_car), SRC_EXPLICIT
    elif conf_in_car:
        d.in_car, d.in_car_source = conf_in_car, SRC_EXPLICIT
    else:
        d.in_car = app_in_car + (d.bt_sensors if d.car_bt else [])
        d.in_car_source = SRC_APP_SENSOR if d.in_car else SRC_NONE
        if d.bt_sensors and not d.car_bt:
            d.health.append(H_CAR_BT_NOT_SET)
    if not d.in_car and not any(h.startswith(H_IN_CAR_DISABLED) for h in d.health) \
            and H_CAR_BT_NOT_SET not in d.health:
        d.health.append(H_NO_IN_CAR)

    # ---- doors ----
    configured = str_list(cfg.get(CONF_SECURITY_GARAGE_ENTITIES))
    d.doors, d.doors_source, d.door_votes = derive_doors(
        garage_doors(profile), configured, learned.get("door_votes") or [])
    if d.doors_source == SRC_ALL and len(configured) > 1:
        d.health.append(H_SEVERAL_DOORS)
    if d.doors_source == SRC_EXPLICIT and not d.doors:
        d.health.append(H_DOOR_NOT_CONFIGURED)  # A-5
    return d


def trackers_on_any_person(hass: Any) -> set[str]:
    """Every tracker on some HA ``person.*`` (ownership the operator set)."""
    out: set[str] = set()
    try:
        persons = hass.states.async_all("person")
    except Exception:  # noqa: BLE001
        return out
    for st in persons or []:
        out.update(str_list((getattr(st, "attributes", None) or {}).get("device_trackers")))
    return out


# --------------------------------------------------------------- summary

# Reasons that page (a phone-side fix exists); the others resolve by
# learning or by the advanced settings.
PAGED_REASONS = frozenset({
    H_NO_PHONE, H_NO_FIX, H_LOCATION_PERMISSION, H_IN_CAR_DISABLED, H_NO_IN_CAR,
    H_PICK_PHONE, H_DOOR_NOT_CONFIGURED,
})
_REASON_TEXT = {
    H_NO_PHONE: "no phone (install the HA app and log in as them)",
    H_NO_FIX: "phone location off",
    H_LOCATION_PERMISSION: "phone location permission is not Always",
    H_IN_CAR_DISABLED: "Audio Output off on the phone",
    H_NO_IN_CAR: "no in-car (install the HA app)",
    H_CAR_BT_NOT_SET: "car BT not set",
    H_SEVERAL_DOORS: "several doors",
    H_PICK_PHONE: "pick their phone on the Security screen",
    H_PERMISSION_UNKNOWN: "location permission unknown (sensor disabled)",
    H_DOOR_NOT_CONFIGURED: "the set door is no longer configured",
}


def reason_text(reason: str) -> str:
    return _REASON_TEXT.get(reason.split(":", 1)[0], reason)


def setup_status(d: DerivedInputs, *, required: tuple[str, ...] | list[str]) -> tuple[str, str | None]:
    """INV-O4: ``("ready", None)``, ``("asks first", reason)`` or
    ``("cannot", reason)``."""
    heads = [h.split(":", 1)[0] for h in d.health]
    if H_DOOR_NOT_CONFIGURED in heads:
        return "cannot", H_DOOR_NOT_CONFIGURED
    if not d.phones:
        for r in (H_NO_FIX, H_PICK_PHONE):
            if r in heads:
                return "cannot", r
        return "cannot", H_NO_PHONE
    if "in_car" in tuple(required or ()) and not d.in_car:
        for r in (H_IN_CAR_DISABLED, H_CAR_BT_NOT_SET, H_NO_IN_CAR):
            if r in heads:
                return "asks first", r
        return "asks first", H_NO_IN_CAR
    if H_SEVERAL_DOORS in heads:
        return "asks first", H_SEVERAL_DOORS
    return "ready", None


def page_reasons(d: DerivedInputs, status: str, reason: str | None) -> list[str]:
    """The reasons that page for one person (each at most once per
    GARAGE_SETUP_PAGE_D, persisted by the consumer)."""
    out = []
    if reason in PAGED_REASONS:
        out.append(reason)
    heads = {h.split(":", 1)[0] for h in d.health}
    if H_LOCATION_PERMISSION in heads and d.phones and H_LOCATION_PERMISSION not in out:
        out.append(H_LOCATION_PERMISSION)
    return out


def summary_line(hass: Any, d: DerivedInputs, status: str, reason: str | None,
                 friendly: Any = None) -> str:
    """One display line, e.g. ``Ezinne: door konnected (learned 10/10) ·
    phone Zinny's iPhone 15 (via Ezinne's HA login) · in-car: Audio Output
    off on the phone · asks first``."""
    from .person_ids import display_of  # noqa: PLC0415

    def name(eid: str) -> str:
        if friendly is not None:
            try:
                return str(friendly(eid))
            except Exception:  # noqa: BLE001
                pass
        st = hass.states.get(eid)
        return str((getattr(st, "attributes", None) or {}).get("friendly_name") or eid)

    parts = []
    if d.doors_source == SRC_EXPLICIT:
        parts.append("door " + ", ".join(name(x) for x in d.doors) + " (set)")
    elif d.doors_source == SRC_LEARNED:
        n, m = d.door_votes
        parts.append(f"door {name(d.doors[0])} (learned {n}/{m})")
    elif len(d.doors) > 1:
        parts.append("door not learned yet")
    elif d.doors:
        parts.append(f"door {name(d.doors[0])}")
    if d.phones:
        ph = []
        for t in d.phones:
            label = name(t)
            login = d.login_person.get(t)
            if login and login != d.person:
                label += f" (via {display_of(login)}'s HA login)"
            if d.phone_via.get(t) == SRC_EXPLICIT:
                label += " (set)"  # A-7
            ph.append(label)
        parts.append("phone " + ", ".join(ph))
    if d.in_car:
        tag = " (set)" if d.in_car_source == SRC_EXPLICIT else ""
        parts.append("in-car " + ", ".join(name(x) for x in d.in_car) + tag)
    elif d.phones:
        heads = [h.split(":", 1)[0] for h in d.health]
        for r in (H_IN_CAR_DISABLED, H_CAR_BT_NOT_SET, H_NO_IN_CAR):
            if r in heads:
                parts.append("in-car: " + reason_text(r))
                break
    parts.append(status + (f": {reason_text(reason)}" if reason else ""))
    return f"{display_of(d.person)}: " + " · ".join(parts)


# --------------------------------------------------------------- iCloud3


def read_icloud3_config(path: str) -> list[dict[str, Any]]:
    """Blocking: iCloud3's own ``.storage/icloud3/configuration`` devices.
    Missing / unparseable = [] (logged once). Executor only."""
    global _ic3_missing_logged  # noqa: PLW0603
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        devices = ((raw.get("data") or raw).get("tracking") or {}).get("devices") or []
        return [x for x in devices if isinstance(x, dict)]
    except Exception:  # noqa: BLE001
        if not _ic3_missing_logged:
            _ic3_missing_logged = True
            _LOGGER.info("Garage: no readable iCloud3 configuration at %s", path)
        return []


async def async_icloud3_index(hass: Any, now: datetime) -> list[dict[str, Any]]:
    """The iCloud3 device list, read in the executor, cached for
    GARAGE_INPUT_RESOLVE_TTL_S."""
    store = hass.data.setdefault(DOMAIN, {})
    cached = store.get(_IC3_CACHE_KEY)
    if cached and (now - cached[0]).total_seconds() < GARAGE_INPUT_RESOLVE_TTL_S:
        return cached[1]
    path = hass.config.path(".storage", "icloud3", "configuration")
    idx = await hass.async_add_executor_job(read_icloud3_config, path)
    store[_IC3_CACHE_KEY] = (now, idx)
    return idx


def icloud3_pick_options(reg: Any, dev_reg: Any, index: list[dict[str, Any]],
                         taken: set[str]) -> list[dict[str, str]]:
    """Offerable "<name>'s iPhone" picks: iCloud3 devices of a phone type,
    tracked, with no mobile_app twin, joined to their tracker ENTITY through
    the device identifier ``("icloud3", ic3_devicename)`` (never the entity
    id, never ``fname``). ``taken`` = trackers already in some profile."""
    wanted = {}
    for dev in index or []:
        name = dev.get("ic3_devicename")
        if (isinstance(name, str) and name
                and str(dev.get("device_type", "")).lower() in GARAGE_ICLOUD3_PHONE_TYPES
                and dev.get("tracking_mode") == "track"
                and not dev.get("mobile_app_device")):
            wanted[name] = dev
    out = []
    for ent in _reg_entities(reg):
        if getattr(ent, "platform", None) != ICLOUD3:
            continue
        eid = str(getattr(ent, "entity_id", ""))
        if not eid.startswith("device_tracker.") or eid in taken:
            continue
        try:
            device = dev_reg.async_get(getattr(ent, "device_id", None))
        except Exception:  # noqa: BLE001
            device = None
        for ident in getattr(device, "identifiers", None) or ():
            if (isinstance(ident, tuple) and len(ident) == 2 and ident[0] == ICLOUD3
                    and ident[1] in wanted):
                cfg = wanted[ident[1]]
                model = getattr(device, "model", None) or cfg.get("device_type")
                out.append({"value": eid,
                            "label": f"{cfg.get('fname') or ident[1]} ({model})"})
                break
    return sorted(out, key=lambda o: o["label"])


def icloud3_used_phone_trackers(profiles: dict[str, Any]) -> set[str]:
    from .person_profiles import phone_trackers  # noqa: PLC0415

    out: set[str] = set()
    for prof in (profiles or {}).values():
        out.update(phone_trackers(prof))
    return out

