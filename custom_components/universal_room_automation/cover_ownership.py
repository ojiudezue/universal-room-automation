"""Shared cover-ownership check.

Covers whose ``device_class`` is ``garage`` or ``gate`` are owned by the
Security coordinator (see ``domain_coordinators/security.py`` for the
sole legitimate ``cover.close_cover`` writers). Neither the room-tier
cover automation (``automation.py``) nor the HVAC solar-gain cover
manager (``domain_coordinators/hvac_covers.py``) may open/close them.

This module is the single source of truth for that check so:
  * ``automation._get_available_covers`` filters them out at the room
    tier (entry, exit, timed-open, timed-close, sleep-block paths),
  * ``automation._send_covers_with_verify`` filters again at the choke
    point (defence in depth against any future direct-write caller),
  * ``hvac_covers._is_garage_cover`` delegates here (previously
    garage-only; now also excludes ``gate``).

Rung: module constant (safety rule, no operator knob per
ROOM-COVERS-NO-GARAGE-DOOR-GUARD-1: "no config knob (safety rule, rung 1)").
"""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

_LOGGER = logging.getLogger(__name__)

# ``device_class`` values that mean "Security owns this cover".
SECURITY_OWNED_COVER_DEVICE_CLASSES: frozenset[str] = frozenset({"garage", "gate"})


def _registry_device_class(hass: HomeAssistant, entity_id: str) -> str | None:
    """Return the entity registry's device_class for ``entity_id`` (or None).

    Reads ``device_class`` first, then falls back to ``original_device_class``
    (the integration-declared value that survives when the user hasn't set an
    override). All lookups are guarded.
    """
    try:
        registry = er.async_get(hass)
    except Exception:  # pragma: no cover - defensive
        _LOGGER.debug(
            "_registry_device_class: entity_registry.async_get failed",
            exc_info=True,
        )
        return None
    if registry is None:
        return None
    try:
        entry = registry.async_get(entity_id)
    except Exception:  # pragma: no cover - defensive
        _LOGGER.debug(
            "_registry_device_class: registry.async_get failed for %s",
            entity_id, exc_info=True,
        )
        return None
    if entry is None:
        return None
    return getattr(entry, "device_class", None) or getattr(
        entry, "original_device_class", None
    )


def is_security_owned_cover_by_registry(hass: HomeAssistant, entity_id: str) -> bool:
    """Registry-only variant of ``is_security_owned_cover``.

    Used at the room-tier ``_send_covers_with_verify`` choke point so the
    guard does NOT perform a ``hass.states.get`` (which would be a
    redundant read against a stale in-flight state and, in the
    scripted-state test shim, would perturb the verify-loop's state
    sequence). ``device_class`` is a static, integration-declared
    attribute — registry is the correct source at the defence-in-depth
    site. Live callers first pass through
    :func:`is_security_owned_cover` in ``_get_available_covers`` which
    also consults state attributes.
    """
    return _registry_device_class(hass, entity_id) in SECURITY_OWNED_COVER_DEVICE_CLASSES


def is_security_owned_cover(hass: HomeAssistant, entity_id: str) -> bool:
    """Return True if ``entity_id`` is a garage/gate cover.

    Reads ``device_class`` from the live state's attributes first, then
    falls back to the entity registry (``device_class`` /
    ``original_device_class``) when the state is missing or the
    attribute isn't set — an entity that is currently ``unavailable``
    still needs to be guarded, because URA schedules the write and the
    entity may come back before dispatch.

    Both reads are guarded — a broken state/registry MUST NOT crash the
    caller's write path. On any failure we return False (fail open on
    the check → the caller's other guards, including the state-availability
    filter, still apply). Live callers (``_get_available_covers``) log
    once per (room, cover) when a skip fires; that log is the ledger.
    """
    try:
        state = hass.states.get(entity_id)
    except Exception:  # pragma: no cover - defensive
        _LOGGER.debug(
            "is_security_owned_cover: hass.states.get failed for %s",
            entity_id, exc_info=True,
        )
        state = None

    if state is not None:
        try:
            attrs = state.attributes or {}
            dc = attrs.get("device_class")
            if dc in SECURITY_OWNED_COVER_DEVICE_CLASSES:
                return True
            if dc is not None:
                # A non-garage/gate device_class is authoritative — no
                # need to consult the registry.
                return False
        except Exception:  # pragma: no cover - defensive
            _LOGGER.debug(
                "is_security_owned_cover: state.attributes read failed for %s",
                entity_id, exc_info=True,
            )

    # Fallback: entity registry.
    return _registry_device_class(hass, entity_id) in SECURITY_OWNED_COVER_DEVICE_CLASSES


def is_security_owned_or_configured_cover(
    hass: HomeAssistant, entity_id: str, configured_garages: object
) -> bool:
    """True if ``entity_id`` is a configured SC garage OR a garage/gate cover.

    GARAGE-REMOTE-LOCKOUT-SCHEDULE-1 D4b (plan rev 4 H2 / rev 5 M-3). The
    configured-list leg (``security_garage_entities``) is checked FIRST, so a
    device_class change or a state-less, registry-less window cannot reopen
    the hole for a configured garage (``is_security_owned_cover`` fails open).
    """
    if isinstance(configured_garages, str):
        configured = {configured_garages}
    elif isinstance(configured_garages, (list, tuple, set, frozenset)):
        configured = {str(x) for x in configured_garages}
    else:
        configured = set()
    if entity_id in configured:
        return True
    return is_security_owned_cover(hass, entity_id)


def configured_security_garages(hass: HomeAssistant) -> list[str]:
    """``security_garage_entities`` from the live CM entry (data+options).

    GARAGE-ARRIVE-DEPART-AUTO-1 D1: lets room-tier guards use the
    configured-first check without holding a SecurityCoordinator. Any error
    or no CM entry = [] (the device-class leg still applies).
    """
    from .const import (  # noqa: PLC0415
        CONF_ENTRY_TYPE,
        CONF_SECURITY_GARAGE_ENTITIES,
        DOMAIN,
        ENTRY_TYPE_COORDINATOR_MANAGER,
    )

    try:
        for entry in hass.config_entries.async_entries(DOMAIN):
            if (entry.data or {}).get(CONF_ENTRY_TYPE) != ENTRY_TYPE_COORDINATOR_MANAGER:
                continue
            raw = {**(entry.data or {}), **(entry.options or {})}.get(
                CONF_SECURITY_GARAGE_ENTITIES
            )
            if isinstance(raw, str):
                return [raw]
            if isinstance(raw, (list, tuple, set, frozenset)):
                return [str(x) for x in raw]
            return []
    except Exception:  # noqa: BLE001
        _LOGGER.debug("configured_security_garages: read failed", exc_info=True)
    return []


def is_on_security_garage_device(
    hass: HomeAssistant, entity_id: str, configured_garages: object
) -> bool:
    """True if ``entity_id`` is, or shares a registry device with, an
    SC-owned garage cover (GARAGE-ARRIVE-DEPART-AUTO-1 INV-G1).

    A ``button`` / ``switch`` / ``cover`` on the opener's device can raise the
    door as surely as ``cover.open_cover``. Ownership of the sibling is
    decided by the registry ``device_id`` only (never by the entity name).
    Registry failure: False for the device leg (the direct-cover leg still
    applies).
    """
    if is_security_owned_or_configured_cover(hass, entity_id, configured_garages):
        return True
    try:
        registry = er.async_get(hass)
        ent = registry.async_get(entity_id)
        did = getattr(ent, "device_id", None) if ent is not None else None
        if not did:
            return False
        for sib in er.async_entries_for_device(registry, did, include_disabled_entities=True):
            sib_id = getattr(sib, "entity_id", "")
            if sib_id == entity_id or not sib_id.startswith("cover."):
                continue
            if is_security_owned_or_configured_cover(hass, sib_id, configured_garages):
                return True
    except Exception:  # noqa: BLE001
        _LOGGER.debug("is_on_security_garage_device: registry read failed", exc_info=True)
    return False
