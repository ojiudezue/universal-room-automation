"""Shared "independent ARRIVAL edge" helpers (LOCK-REGIME-FACE-ARRIVAL-CORROBORATION-1).

Extracted from the v5.107.0 PERIMETER-FP D10.5 face+non-face rule
(``perimeter_alert._nonface_agrees`` / ``_on_person_arrival_event`` /
``_area_of_entity``) so the SC lock regime applies the SAME arrival-edge rule
to ``camera_face`` arrivals instead of a second hand-rolled copy.

An arrival edge for a person is either:
  * person tracker: a LIVE ``not_home -> home`` edge of ``person.<slug>``
    (``old_state`` None = HA restore, never an arrival; ``unavailable`` /
    ``unknown`` / named zone -> home never count); or
  * Bermuda: PersonCoordinator moved the person (``previous_location !=
    location``) INTO one of a caller-supplied set of areas.
Both ignore transitions before ``boot_end`` (HA restore stamps
``last_changed`` at boot) and count only within ``window_s`` of ``at_ts``.

Pure except ``area_slug_of_entity`` (lazy HA registry imports). The window
and boot-exclusion VALUES stay with each caller (they read their own rung-1
constants), so a caller's knob is never moved by another caller.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Mapping

from .const import CAMERA_DERIVED_ARRIVAL_SOURCES, NON_CAMERA_ARRIVAL_SOURCES
from .perimeter_fp_gates import zone_slug
from .person_ids import entity_key_slug, slug_of

SOURCE_PERSON_TRACKER = "person_tracker"
SOURCE_BLE = "ble"


def arrival_source_needs_corroboration(source: Any) -> bool:
    """FACE-ARRIVAL-REBUILD-1 D3 (plan rev 11 §2 INV-ACCESS): the ONE source
    classifier both access gates use (SC lock regime release/unlock, security
    expected-arrival). True = this `SIGNAL_PERSON_ARRIVING` is camera-derived
    (or unknown) and may act only with an independent non-face arrival edge.

      * ``None`` (key missing) -> False: develop behaviour, not camera-derived
        (production always sets a source; ~20 tests dispatch without one);
      * in ``NON_CAMERA_ARRIVAL_SOURCES`` (geofence, ble) -> False;
      * in ``CAMERA_DERIVED_ARRIVAL_SOURCES`` -> True;
      * any other value (``"camera_vision"``, ``""``) -> True (fail closed).
    """
    if source is None:
        return False
    if not isinstance(source, str):
        return True  # review A6: unhashable / non-string -> fail closed
    if source in NON_CAMERA_ARRIVAL_SOURCES:
        return False
    if source in CAMERA_DERIVED_ARRIVAL_SOURCES:
        return True
    return True


def live_arrival_slug(event_data: Mapping[str, Any]) -> str | None:
    """Slug of a LIVE ``not_home -> home`` person edge, else None."""
    new = event_data.get("new_state")
    old = event_data.get("old_state")
    if new is None or old is None:
        return None
    if getattr(new, "state", None) != "home" or getattr(old, "state", None) != "not_home":
        return None
    slug = slug_of(event_data.get("entity_id", ""))  # RA9
    return slug or None


_NOT_ARRIVED = frozenset({"not_home", "unknown", "unavailable"})


def stale_source_arrival(
    states_get: Callable[[str], Any],
    person_id: str,
    stale_s: float,
    *,
    person_state: Any = None,
) -> bool:
    """GARAGE-REMOTE-LOCKOUT-SCHEDULE-1 (suspicious-arrival hold, plan D1).

    True iff the person reads ``home`` or a named zone AND its ``source``
    tracker did not itself change at the person's edge: the ``source``
    attribute is missing, the source has no state, either ``last_changed``
    is missing, or ``person.last_changed - source.last_changed > stale_s``.
    ``last_changed`` (never ``last_updated``): an attribute-only refresh of a
    stale tracker moves only ``last_updated``. ``person_state`` (optional)
    is used instead of reading the person (the event's ``new_state``, F2).
    Pure and synchronous; reads states only.
    """
    st = person_state if person_state is not None else states_get(person_id)
    if st is None:
        return False
    val = getattr(st, "state", None)
    if val is None or val in _NOT_ARRIVED:
        return False
    src = (getattr(st, "attributes", None) or {}).get("source")
    if not src:
        return True
    src_st = states_get(str(src))
    if src_st is None:
        return True
    p_lc = getattr(st, "last_changed", None)
    s_lc = getattr(src_st, "last_changed", None)
    if not isinstance(p_lc, datetime) or not isinstance(s_lc, datetime):
        return True
    return (p_lc - s_lc).total_seconds() > stale_s


def stale_source_departure(
    states_get: Callable[[str], Any],
    person_id: str,
    stale_s: float,
    *,
    person_state: Any = None,
) -> bool:
    """GARAGE-ARRIVE-DEPART-AUTO-1 D2: mirror of :func:`stale_source_arrival`
    for the departure side.

    True iff the person reads away (``not_home`` or a named zone,
    :func:`is_away_reading`, ICLOUD3-STATZONE-PRESENCE-AUDIT-1 D4) AND its
    ``source`` tracker did not
    itself change at the person's edge (``source`` missing, source has no
    state, a ``last_changed`` missing, or ``person.last_changed -
    source.last_changed > stale_s``). A person that does not read
    ``not_home`` returns False (nothing to judge). Pure and synchronous.
    """
    st = person_state if person_state is not None else states_get(person_id)
    if st is None:
        return False
    if not is_away_reading(getattr(st, "state", None)):
        return False
    src = (getattr(st, "attributes", None) or {}).get("source")
    if not src:
        return True
    src_st = states_get(str(src))
    if src_st is None:
        return True
    p_lc = getattr(st, "last_changed", None)
    s_lc = getattr(src_st, "last_changed", None)
    if not isinstance(p_lc, datetime) or not isinstance(s_lc, datetime):
        return True
    return (p_lc - s_lc).total_seconds() > stale_s


# ---------------------------------------------------------------------------
# HOUSE-STATE-FIRST-PRINCIPLES-1 step 1a D1 (PLANNING_house_state_axes_step1.md
# rev 3): the ONE counted-return rule and the ONE ``_last_real`` ledger rule.
# Extracted verbatim from the SC lock regime (``_arrival_counts`` /
# ``_really_away`` / S5 / the restore stamp) so the lock and the residency
# producer can never drift. A ledger entry is ``(state, since_ts, restored)``.
# Pure: no HA import, no clock read (callers pass ``now_ts`` / ``ts``), and the
# window / minimum VALUES stay with each caller (each reads its own constant).
# ---------------------------------------------------------------------------

_UNREAL = frozenset({"unknown", "unavailable"})


# ---------------------------------------------------------------------------
# ICLOUD3-STATZONE-PRESENCE-AUDIT-1 D4 (PLANNING_face_trust_home_rule_and_
# zone_edges.md §3.4): the ONE person.* leave / arrive edge rule. A named
# zone (iCloud3 stationary zones, "Work", ...) is AWAY, like not_home: a
# home -> zone move is a departure and zone -> home an arrival.
# unknown / unavailable / None / "" are never a real reading. Pure.
# ---------------------------------------------------------------------------


def is_away_reading(value: Any) -> bool:
    """A real reading that is not ``home``: ``not_home`` or any zone name."""
    return (
        isinstance(value, str) and value != "" and value != "home"
        and value not in _UNREAL
    )


def is_departure_edge(old: Any, new: Any) -> bool:
    """``home -> not_home`` or ``home -> <named zone>``."""
    return old == "home" and is_away_reading(new)


def is_arrival_edge(old: Any, new: Any) -> bool:
    """``not_home -> home`` or ``<named zone> -> home``."""
    return new == "home" and is_away_reading(old)


def really_away(
    prev_real: tuple[str, float, bool] | None,
    now_ts: float,
    *,
    in_boot_window: bool,
    min_away_s: float,
) -> bool:
    """Was the person genuinely away (H3a), with the M-2 boot exceptions."""
    if in_boot_window:
        return True  # M-2 (i)
    if prev_real is None or prev_real[2]:
        return True  # M-2 (ii): no real transition seen since setup
    state, since, _restored = prev_real
    if state == "home":
        return False  # H3a: blip while home
    return (now_ts - since) >= min_away_s


def counted_return(
    old_val: str | None,
    prev_real: tuple[str, float, bool] | None,
    now_ts: float,
    *,
    in_boot_window: bool,
    min_away_s: float,
) -> bool:
    """A ``-> home`` edge counts as a real return: a real (not_home / zone)
    old state always counts; an unknown / unavailable one only when the
    person was really away (``really_away``)."""
    if old_val not in _UNREAL:
        return True  # not_home / named zone -> home
    return really_away(
        prev_real, now_ts, in_boot_window=in_boot_window, min_away_s=min_away_s
    )


def update_last_real(
    ledger: dict[str, tuple[str, float, bool]],
    pid: str,
    new_val: str | None,
    ts: float,
) -> None:
    """Live edge: stamp ``(new_val, ts, False)`` when ``new_val`` is real and
    the entry is missing, differs, or was restored. A same-state event
    (attribute refresh) never re-stamps ``since``."""
    if new_val in _UNREAL:
        return
    prev = ledger.get(pid)
    if prev is None or prev[0] != new_val or prev[2]:
        ledger[pid] = (new_val, ts, False)


def stamp_restored(
    ledger: dict[str, tuple[str, float, bool]],
    pid: str,
    new_val: str | None,
    ts: float,
) -> None:
    """Restore / add event (``old_state`` None): stamp the entry restored."""
    if new_val in _UNREAL:
        return
    ledger[pid] = (new_val, ts, True)


def edge_in_window(ts: float | None, at_ts: float, window_s: float, boot_end: float) -> bool:
    """An edge at ``ts`` counts: after the boot exclusion, within the window."""
    return ts is not None and ts >= boot_end and abs(at_ts - ts) <= window_s


def bermuda_arrival_into(
    pc_data: Mapping[str, Any],
    slug: str,
    areas: set[str],
    at_ts: float,
    window_s: float,
    boot_end: float,
) -> bool:
    """PersonCoordinator moved ``slug`` INTO one of ``areas`` in the window."""
    for name, rec in pc_data.items():
        if entity_key_slug(str(name)) != slug or not isinstance(rec, dict):
            continue
        if rec.get("method") != "bermuda" or not areas:
            continue
        here = {zone_slug(rec.get("location")), zone_slug(rec.get("bermuda_area"))}
        moved = zone_slug(rec.get("previous_location")) != zone_slug(rec.get("location"))
        lc = rec.get("last_changed")
        lc_ts = lc.timestamp() if isinstance(lc, datetime) else None
        if moved and (here & areas) and edge_in_window(lc_ts, at_ts, window_s, boot_end):
            return True
    return False


# Review A MED-1 (v5.107.4): PersonCoordinator overwrites previous_location on
# every tick, so a Bermuda move is visible in its data for ONE update (~30 s).
# A stamp ring, fed from a PersonCoordinator listener, keeps each move for the
# whole window on either side of a face. Bounded per person (rung 1).
BERMUDA_MOVE_STAMPS_PER_PERSON = 8


def record_bermuda_moves(
    pc_data: Mapping[str, Any],
    stamps: dict[str, list[tuple[frozenset[str], float]]],
) -> set[str]:
    """Stamp every Bermuda room MOVE visible in ``pc_data`` as
    (areas it moved into, last_changed ts). Same move test as
    ``bermuda_arrival_into``. A move already stamped (same ts) is not
    re-added. Returns the slugs that got a NEW stamp."""
    fresh: set[str] = set()
    for name, rec in pc_data.items():
        if not isinstance(rec, dict) or rec.get("method") != "bermuda":
            continue
        if zone_slug(rec.get("previous_location")) == zone_slug(rec.get("location")):
            continue
        lc = rec.get("last_changed")
        if not isinstance(lc, datetime):
            continue
        ts = lc.timestamp()
        slug = entity_key_slug(str(name))
        ring = stamps.setdefault(slug, [])
        if any(t == ts for _a, t in ring):
            continue
        here = frozenset(
            {zone_slug(rec.get("location")), zone_slug(rec.get("bermuda_area"))} - {""})
        ring.append((here, ts))
        del ring[:-BERMUDA_MOVE_STAMPS_PER_PERSON]
        fresh.add(slug)
    return fresh


def stamped_bermuda_arrival(
    stamps: Mapping[str, list[tuple[frozenset[str], float]]],
    slug: str,
    areas: set[str],
    at_ts: float,
    window_s: float,
    boot_end: float,
) -> bool:
    """A stamped move of ``slug`` INTO ``areas`` within the window (either
    side of ``at_ts``) and after the boot exclusion."""
    if not areas:
        return False
    return any(
        (here & areas) and edge_in_window(ts, at_ts, window_s, boot_end)
        for here, ts in stamps.get(slug, ())
    )


def nonface_arrival_source(
    *,
    slug: str,
    at_ts: float,
    window_s: float,
    boot_end: float,
    tracker_arrivals: Mapping[str, float],
    pc_data_fn: Callable[[], Mapping[str, Any] | None],
    areas_fn: Callable[[], set[str]],
    bermuda_moves: Mapping[str, list[tuple[frozenset[str], float]]] | None = None,
) -> str | None:
    """Source name of an independent arrival edge for ``slug``, or None.

    ``window_s <= 0`` disables (None). The tracker leg is checked first;
    the Bermuda leg's inputs are resolved lazily and any error there means
    "no Bermuda arrival" (fail-closed: no corroboration). ``bermuda_moves``
    (stamp ring, optional): also accept a stamped move; None = the live
    PersonCoordinator data only (perimeter D10.5, unchanged).
    """
    if window_s <= 0:
        return None
    if edge_in_window(tracker_arrivals.get(slug), at_ts, window_s, boot_end):
        return SOURCE_PERSON_TRACKER
    try:
        areas = areas_fn()
        if bermuda_moves is not None and stamped_bermuda_arrival(
                bermuda_moves, slug, areas, at_ts, window_s, boot_end):
            return SOURCE_BLE
        data = pc_data_fn() or {}
        if bermuda_arrival_into(data, slug, areas, at_ts, window_s, boot_end):
            return SOURCE_BLE
    except Exception:  # noqa: BLE001
        pass
    return None


def area_slug_of_entity(hass: Any, entity_id: str) -> str:
    """HA area name (slugged) of an entity via entity/device registry."""
    try:
        from homeassistant.helpers import (  # noqa: PLC0415
            area_registry as ar, device_registry as dr, entity_registry as er,
        )
        ent = er.async_get(hass).async_get(entity_id)
        area_id = getattr(ent, "area_id", None)
        if not area_id and getattr(ent, "device_id", None):
            dev = dr.async_get(hass).async_get(ent.device_id)
            area_id = getattr(dev, "area_id", None)
        if not area_id:
            return ""
        area = ar.async_get(hass).async_get_area(area_id)
        return zone_slug(getattr(area, "name", None) or area_id)
    except Exception:  # noqa: BLE001
        return ""


def door_entry_areas(egress_tracker: Any, area_of: Callable[[str], str]) -> set[str]:
    """Areas where a person ARRIVES at the house: every egress camera's own
    area plus the areas of the explicitly configured door-interior
    neighbours (CONF_DOOR_INTERIOR_NEIGHBOURS). ``egress_tracker`` is the
    EgressDirectionTracker (hass.data[DOMAIN]["egress_tracker"]), NOT the
    TransitValidator (LOCK-ENTRY-AREAS-WRONG-OBJECT-1). No tracker or no
    egress config -> empty set (the Bermuda leg then never corroborates).
    Ship 3a D3 (G5): reads the tracker's public ``door_entry_entities()``
    (egress entities, then every configured neighbour, same order as the
    private reads it replaces); a tracker without it -> empty set."""
    out: set[str] = set()
    if egress_tracker is None:
        return out
    reader = getattr(egress_tracker, "door_entry_entities", None)
    ents = list(reader() or ()) if callable(reader) else []
    for e in ents:
        a = area_of(str(e))
        if a:
            out.add(a)
    out.discard("")
    return out
