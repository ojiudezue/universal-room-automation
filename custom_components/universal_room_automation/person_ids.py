"""One person-id rule (PERSON-AWARENESS-READ-API-1 RA4, INV-ID-ONE-RULE).

Every ``tracked_persons`` entry -> ``person.*`` entity id / URA slug /
display-name conversion goes through this module. ``tracked_persons`` can
hold display names (``'Oji Udezue'``, the config-flow ``entry.data`` form)
or entity ids (``'person.oji_udezue'``, the options-flow form); both must
give the same slug (``'oji_udezue'``).

Pure module: no Home Assistant imports, so the census, the sighting
producer, the egress tracker and the perimeter can import it without the
person coordinator's HA dependency chain.

The face first-name mapper is a different concept and stays in
``camera_census.PersonCensus.canonical_person_slug`` (it maps a Frigate
face-library first name onto a tracked slug).
"""

from __future__ import annotations

import logging
from typing import Any

PERSON_ENTITY_PREFIX = "person."


def tracked_person_entity_id(name: Any) -> str:
    """``person.*`` entity id for one ``tracked_persons`` entry.

    Same rule as ``PersonTrackingCoordinator._async_update_data``
    (``person.`` + name lowercased with spaces as ``_``): ``tracked_persons``
    holds display names on the live install (``'Oji Udezue'`` ->
    ``person.oji_udezue``). An entry that is already a ``person.*`` id is
    kept as is.
    """
    s = str(name)
    if s.startswith(PERSON_ENTITY_PREFIX):
        return s
    return f"{PERSON_ENTITY_PREFIX}{s.lower().replace(' ', '_')}"


def slug_of(entity_or_name: Any) -> str:
    """URA person slug (``'oji_udezue'``) for a display name or entity id.

    ``None`` / blank -> ``""``. Surrounding whitespace is ignored. The
    result is lowercase: for an entity-id entry it equals the historical
    ``str(p).replace('person.', '').strip().lower()``; for a display-name
    entry it equals the slug of ``tracked_person_entity_id``.
    """
    if entity_or_name is None:
        return ""
    s = str(entity_or_name).strip()
    if not s:
        return ""
    return tracked_person_entity_id(s)[len(PERSON_ENTITY_PREFIX):].strip().lower()


def display_of(slug: Any) -> str:
    """Display name for a slug (``'oji_udezue'`` -> ``'Oji Udezue'``).

    Same transform as the existing ``.replace('_', ' ').title()`` inverses
    (e.g. the arrival/departure notification name). Accepts an entity id.
    """
    s = slug_of(slug)
    return s.replace("_", " ").title()


def person_entity_for_slug(hass: Any, slug: Any) -> str:
    """``person.*`` entity id for an identity-veto lookup (LAYER-LEAK-CLEANUP-1 L4).

    Hit path (unchanged): ``person.<slug>`` with ``slug`` used exactly as the
    caller passes it, returned when HA has that state. Miss path only: the ONE
    HA ``person`` state whose own entity id, or whose ``friendly_name`` (HA's
    configured person name), has ``slug_of(...) == slug_of(slug)``. Zero or two
    or more matches -> the exact id again (the caller then reads None, today's
    fail-open answer). Hits and misses are counted in the layer counters.
    Never raises.
    """
    exact = f"{PERSON_ENTITY_PREFIX}{slug}"
    try:
        if hass.states.get(exact) is not None:
            return exact
    except Exception:  # noqa: BLE001
        return exact
    target = slug_of(slug)
    if not target or target.startswith("guest:"):
        return exact  # nothing to resolve: no lookup, no miss counted
    matches: set[str] = set()
    try:
        states = list(hass.states.async_all("person") or [])
    except Exception:  # noqa: BLE001
        states = []
    for st in states:
        try:
            eid = str(getattr(st, "entity_id", "") or "")
            if not eid.startswith(PERSON_ENTITY_PREFIX):
                continue
            attrs = getattr(st, "attributes", None) or {}
            if target in (slug_of(eid), slug_of(attrs.get("friendly_name"))):
                matches.add(eid)
        except Exception:  # noqa: BLE001
            continue
    found = next(iter(matches)) if len(matches) == 1 else None
    if found:
        logging.getLogger(__name__).debug(
            "person id fallback: slug %s -> %s (exact %s missing)", slug, found, exact)
    try:
        from .domain_coordinators.signals import count_layer_event
        count_layer_event(
            hass,
            "person_entity_fallback_hits" if found else "person_entity_fallback_misses",
        )
    except Exception:  # noqa: BLE001
        pass
    return found or exact


def person_state_for_user_id(hass: Any, user_id: Any, *, allowed: Any = None) -> Any:
    """The ``person.*`` state whose ``user_id`` attribute is ``user_id``.

    Extracted (GARAGE-ONE-STEP-TURN-ON-1 D1.1) from the arrester's
    ``_resolve_context_user_to_person`` and NM's companion-event lookup: walk
    the HA ``person`` states and match the ``user_id`` attribute HA's person
    integration publishes (a registry link, never a name). ``allowed``
    (optional) restricts the match to those entity ids. None when unset or
    unresolved. Raises only what ``hass.states.async_all`` raises.
    """
    if not user_id:
        return None
    for st in hass.states.async_all("person"):
        try:
            attrs = st.attributes or {}
            if attrs.get("user_id") == user_id and (
                allowed is None or st.entity_id in allowed
            ):
                return st
        except Exception:  # noqa: BLE001
            continue
    return None


def entity_key_slug(name: str) -> str:
    """Frozen key rule for URA-OWNED unique ids and storage keys
    (PERSON-AWARENESS-READ-API-1 RA9).

    ``name.lower().replace(' ', '_')`` exactly: no strip, no ``person.``
    handling, raises on ``None`` like the inline copies it replaces. This is
    a different concept from ``slug_of`` (identity matching): changing it
    would change existing unique ids (``{DOMAIN}_person_<key>_...``) and
    orphan registry entries, so it must never be "improved". Callers keep
    their own ``None`` / ``str()`` guards.
    """
    return name.lower().replace(" ", "_")
