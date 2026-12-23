"""NM alerts cycle 1 D6: out-of-box recipients derived from the registries.

PLANNING_nm_alerts_cycle1_noise_and_no_void.md D6.1. Registry only, never
entity-id or name guessing:

* owner: ``hass.auth.async_get_owner()`` -> the ``person.*`` whose
  ``user_id`` attribute is the owner's user id (``person_state_for_user_id``).
  No person for the owner = "unresolved"; no other user is promoted.
* residents: ``person.*`` states with a ``user_id`` that pass ``is_resident``.
* phone: mobile_app config entries whose ``data.user_id`` is the person's user
  and whose ``data.os_name`` is a phone OS (``GARAGE_PHONE_OS_NAMES``). The
  most recently registered entry wins. The notify service name follows HA's
  legacy notify rule ``slugify(f"{prefix}_{name}")`` with prefix
  ``mobile_app`` and name ``entry.data["device_name"]``
  (homeassistant/components/notify/legacy.py, mobile_app/notify.py), and is
  accepted only if ``hass.services.has_service("notify", name)``.

The derived per-person dict uses the stored-shape keys so every existing NM
reader works unchanged. Nothing here writes config. Never raises.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

_LOGGER = logging.getLogger(__name__)

# Keys on a derived person dict that a stored person never carries.
DERIVED_FLAG = "_derived"
LS_ONLY_FLAG = "_life_safety_only"

STATUS_OK = "ok"
STATUS_NO_PHONE = "no phone app"
STATUS_NO_SERVICE = "notify service missing"


@dataclass
class DeriveResult:
    """One derivation run."""

    persons: list[dict[str, Any]] = field(default_factory=list)
    owner_person: str | None = None
    owner_user_id: str | None = None
    owner_unresolved: bool = True
    # One entry per resident seen (recipient or not), owner first.
    status: list[dict[str, Any]] = field(default_factory=list)
    misses: int = 0


def _slugify(text: str) -> str:
    try:
        from homeassistant.util import slugify  # noqa: PLC0415

        return slugify(text)
    except Exception:  # noqa: BLE001
        return "".join(c if c.isalnum() else "_" for c in text.lower()).strip("_")


def _phone_entries_for_user(hass: Any, user_id: str) -> list[Any]:
    """Phone-OS mobile_app entries of ``user_id``, oldest registration first."""
    from ..const import GARAGE_PHONE_OS_NAMES  # noqa: PLC0415
    from ..garage_derive import mobile_app_entries  # noqa: PLC0415

    out: list[tuple[int, Any]] = []
    for idx, entry in enumerate(mobile_app_entries(hass).values()):
        data = dict(getattr(entry, "data", None) or {})
        if data.get("user_id") != user_id:
            continue
        if data.get("os_name") not in GARAGE_PHONE_OS_NAMES:
            continue
        out.append((idx, entry))

    def _key(item: tuple[int, Any]) -> tuple[Any, int]:
        created = getattr(item[1], "created_at", None)
        try:
            ts = created.timestamp() if created is not None else float("-inf")
        except Exception:  # noqa: BLE001
            ts = float("-inf")
        return (ts, item[0])

    return [e for _, e in sorted(out, key=_key)]


def phone_service_for_user(hass: Any, user_id: str) -> tuple[str | None, str]:
    """(``notify.<name>`` or None, status) for the user's newest phone."""
    entries = _phone_entries_for_user(hass, user_id)
    if not entries:
        return None, STATUS_NO_PHONE
    entry = entries[-1]
    device_name = (getattr(entry, "data", None) or {}).get("device_name")
    if not device_name:
        return None, STATUS_NO_SERVICE
    name = _slugify(f"mobile_app_{device_name}")
    try:
        exists = bool(hass.services.has_service("notify", name))
    except Exception:  # noqa: BLE001
        exists = False
    if not exists:
        return None, STATUS_NO_SERVICE
    return f"notify.{name}", STATUS_OK


def derived_person_dict(person: str, service: str, *, ls_only: bool) -> dict[str, Any]:
    """The exact derived dict of plan D6.1."""
    from ..const import (  # noqa: PLC0415
        CONF_NM_PERSON_COMPANION_SERVICE,
        CONF_NM_PERSON_DELIVERY_PREF,
        CONF_NM_PERSON_DIGEST_EVENING_ENABLED,
        CONF_NM_PERSON_DIGEST_MORNING,
        CONF_NM_PERSON_ENTITY,
        NM_DELIVERY_IMMEDIATE,
    )
    from .notification_manager import NM_HELD_SUMMARY_DEFAULT_TIME  # noqa: PLC0415

    return {
        CONF_NM_PERSON_ENTITY: person,
        CONF_NM_PERSON_COMPANION_SERVICE: service,
        CONF_NM_PERSON_DELIVERY_PREF: NM_DELIVERY_IMMEDIATE,
        CONF_NM_PERSON_DIGEST_MORNING: NM_HELD_SUMMARY_DEFAULT_TIME,
        CONF_NM_PERSON_DIGEST_EVENING_ENABLED: False,
        DERIVED_FLAG: True,
        LS_ONLY_FLAG: ls_only,
    }


async def resolve_owner(hass: Any) -> tuple[str | None, str | None]:
    """(owner user id, owner ``person.*`` or None). Never raises."""
    try:
        owner = await hass.auth.async_get_owner()
    except Exception:  # noqa: BLE001
        _LOGGER.debug("NM derive: owner lookup failed", exc_info=True)
        return None, None
    uid = getattr(owner, "id", None) if owner is not None else None
    if not uid:
        return None, None
    try:
        from ..person_ids import person_state_for_user_id  # noqa: PLC0415

        st = person_state_for_user_id(hass, uid)
    except Exception:  # noqa: BLE001
        st = None
    return uid, getattr(st, "entity_id", None)


async def derive_recipients(hass: Any, cfg: dict[str, Any] | None) -> DeriveResult:
    """Run one derivation. Owner first; residents after, life-safety only."""
    from .security_lock_regime import is_resident  # noqa: PLC0415

    res = DeriveResult()
    owner_uid, owner_person = await resolve_owner(hass)
    res.owner_user_id = owner_uid
    res.owner_person = owner_person
    res.owner_unresolved = owner_person is None
    if owner_uid and owner_person is None:
        _LOGGER.warning(
            "NM derive: the HA owner user has no person entry; no other user "
            "is promoted to owner (life-safety owner fallback has no phone)"
        )
    try:
        person_states = list(hass.states.async_all("person"))
    except Exception:  # noqa: BLE001
        person_states = []
    residents: list[tuple[str, str]] = []
    for st in person_states:
        eid = getattr(st, "entity_id", None)
        uid = (getattr(st, "attributes", None) or {}).get("user_id")
        if not isinstance(eid, str) or not uid:
            continue
        if eid == owner_person:
            continue
        if not is_resident(eid, cfg):
            continue
        residents.append((eid, uid))
    ordered: list[tuple[str, str, bool]] = []
    if owner_person is not None and owner_uid:
        ordered.append((owner_person, owner_uid, False))
    ordered.extend((eid, uid, True) for eid, uid in sorted(residents))
    for eid, uid, ls_only in ordered:
        service, status = phone_service_for_user(hass, uid)
        res.status.append({
            "person": eid,
            "status": status,
            "life_safety_only": ls_only,
            "service": service,
        })
        if service is None:
            res.misses += 1
            _LOGGER.info("NM derive: %s has %s", eid, status)
            continue
        res.persons.append(derived_person_dict(eid, service, ls_only=ls_only))
    return res
