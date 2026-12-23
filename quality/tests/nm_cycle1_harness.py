"""Shared rig for the NM alerts cycle 1 tests (not a test module).

PLANNING_nm_alerts_cycle1_noise_and_no_void.md. Production NM code paths
run end to end; only the four transport helpers are replaced by recorders
(they would call HA services). The DB is the production DAO over the real
schema (conftest_db.real_schema_db + test_nm_no_channel_fired._real_db).
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

from test_notification_manager import _make_hass, _make_config  # noqa: F401
from test_nm_no_channel_fired import _real_db  # noqa: F401

from custom_components.universal_room_automation.const import (
    CONF_NM_COMPANION_ENABLED,
    CONF_NM_COMPANION_SEVERITY,
    CONF_NM_IMESSAGE_ENABLED,
    CONF_NM_IMESSAGE_SEVERITY,
    CONF_NM_LIGHTS_ENABLED,
    CONF_NM_PERSONS,
    CONF_NM_PERSON_COMPANION_SERVICE,
    CONF_NM_PERSON_DELIVERY_PREF,
    CONF_NM_PERSON_DIGEST_CHANNELS,
    CONF_NM_PERSON_ENTITY,
    CONF_NM_PERSON_HAZARD_OVERRIDES,
    CONF_NM_PERSON_IMESSAGE_HANDLE,
    CONF_NM_PERSON_PUSHOVER_KEY,
    CONF_NM_PERSON_WHATSAPP_PHONE,
    CONF_NM_PUSHOVER_ENABLED,
    CONF_NM_PUSHOVER_SEVERITY,
    CONF_NM_QUIET_USE_HOUSE_STATE,
    CONF_NM_TTS_ENABLED,
    CONF_NM_WHATSAPP_ENABLED,
    CONF_NM_WHATSAPP_SEVERITY,
    DOMAIN,
    NM_DELIVERY_DIGEST,
    NM_DELIVERY_IMMEDIATE,
)
from custom_components.universal_room_automation.domain_coordinators import (
    notification_manager as nm_mod,
)
from custom_components.universal_room_automation.domain_coordinators.base import (
    Severity,
)
from custom_components.universal_room_automation.domain_coordinators.notification_manager import (  # noqa: E501
    NotificationManager,
)

OJI = "person.oji"
SHIRLEY = "person.shirley"
OWNER_UID = "uid-owner"


def person(pid=OJI, pref=NM_DELIVERY_IMMEDIATE, *, companion=True,
           whatsapp=True, pushover=False, imessage=False, overrides=None):
    p = {
        CONF_NM_PERSON_ENTITY: pid,
        CONF_NM_PERSON_COMPANION_SERVICE: (
            f"notify.mobile_app_{pid.split('.')[-1]}" if companion else ""
        ),
        CONF_NM_PERSON_WHATSAPP_PHONE: "+15551230000" if whatsapp else "",
        CONF_NM_PERSON_PUSHOVER_KEY: "pk" if pushover else "",
        CONF_NM_PERSON_IMESSAGE_HANDLE: "a@b.c" if imessage else "",
        CONF_NM_PERSON_DELIVERY_PREF: pref,
        CONF_NM_PERSON_DIGEST_CHANNELS: ["whatsapp"],
    }
    if overrides is not None:
        p[CONF_NM_PERSON_HAZARD_OVERRIDES] = overrides
    return p


# Madrone 12-22 stored override for exterior_person (companion + WhatsApp).
MADRONE_EXTERIOR_OVERRIDE = {
    "exterior_person": {
        sev: {"companion": True, "whatsapp": True, "pushover": False,
              "imessage": False}
        for sev in ("LOW", "MEDIUM", "HIGH", "CRITICAL")
    },
}


def live_cfg(persons, *, companion_sev="HIGH", whatsapp_sev="CRITICAL",
             tts=False, **extra):
    """Both houses' shape: companion at HIGH, WhatsApp at CRITICAL."""
    cfg = _make_config(**{
        CONF_NM_PUSHOVER_ENABLED: False,
        CONF_NM_PUSHOVER_SEVERITY: "CRITICAL",
        CONF_NM_COMPANION_ENABLED: True,
        CONF_NM_COMPANION_SEVERITY: companion_sev,
        CONF_NM_WHATSAPP_ENABLED: True,
        CONF_NM_WHATSAPP_SEVERITY: whatsapp_sev,
        CONF_NM_IMESSAGE_ENABLED: False,
        CONF_NM_IMESSAGE_SEVERITY: "CRITICAL",
        CONF_NM_TTS_ENABLED: tts,
        CONF_NM_LIGHTS_ENABLED: False,
        CONF_NM_QUIET_USE_HOUSE_STATE: True,
        CONF_NM_PERSONS: persons,
    })
    cfg.update(extra)
    return cfg


class Sends:
    """Records every transport call; returns ``ok`` (or per-channel)."""

    def __init__(self, ok=True):
        self.calls: list[tuple[str, tuple, dict]] = []
        self.ok = ok if isinstance(ok, dict) else {
            ch: ok for ch in ("pushover", "companion", "whatsapp", "imessage")
        }

    def install(self, nm):
        for ch in ("pushover", "companion", "whatsapp", "imessage"):
            setattr(nm, f"_send_{ch}", self._rec(ch))
        nm._send_tts = self._rec("tts")

    def _rec(self, ch):
        async def _f(*args, **kwargs):
            self.calls.append((ch, args, kwargs))
            return self.ok.get(ch, True)
        return _f

    def channels(self):
        return [c[0] for c in self.calls]

    def for_channel(self, ch):
        return [c for c in self.calls if c[0] == ch]


def build(conn, cfg, *, house_state="away", quiet=False, ok=True,
          owner=None):
    """NM over the real DB. ``owner`` = (user_id, person, phone_service) for
    the registry owner resolution (hass.auth + person state + mobile_app)."""
    hass = _make_hass()
    cm = MagicMock()
    cm.house_state = house_state
    hass.data[DOMAIN]["coordinator_manager"] = cm
    db = _real_db(conn) if conn is not None else None
    if db is not None:
        hass.data[DOMAIN]["database"] = db
    hass.async_create_task = MagicMock(side_effect=lambda c, *a, **k: c.close())
    install_registry(hass, owner)
    nm = NotificationManager(hass, cfg)
    sends = Sends(ok)
    sends.install(nm)
    nm._is_quiet_hours = lambda: quiet
    return nm, db, sends


def install_registry(hass, owner, residents=(), entries=None, services=None):
    """Registry surfaces nm_derive reads: hass.auth.async_get_owner, person
    states with user_id, mobile_app config entries, notify services."""
    owner_uid, owner_person, owner_svc = owner or (None, None, None)

    async def _get_owner():
        return SimpleNamespace(id=owner_uid) if owner_uid else None

    hass.auth = SimpleNamespace(async_get_owner=_get_owner)
    states = []
    if owner_person:
        states.append(SimpleNamespace(
            entity_id=owner_person, attributes={"user_id": owner_uid},
            state="home",
        ))
    for pid, uid in residents:
        states.append(SimpleNamespace(
            entity_id=pid, attributes={"user_id": uid}, state="home",
        ))
    hass.states.async_all = MagicMock(
        side_effect=lambda domain=None: [
            s for s in states if domain in (None, "person")
        ],
    )

    def _get(eid):
        for s in states:
            if s.entity_id == eid:
                return s
        return None

    hass.states.get = MagicMock(side_effect=_get)
    ents = list(entries or [])
    svcs = set(services or ())
    if owner_svc:
        name = owner_svc.split(".", 1)[1]
        ents.append(mobile_entry(owner_uid, name.replace("mobile_app_", ""),
                                 "iOS"))
        svcs.add(name)
    hass.config_entries.async_entries = MagicMock(
        side_effect=lambda domain=None: (
            [e for e in ents] if domain == "mobile_app" else []
        ),
    )
    hass.services.has_service = MagicMock(
        side_effect=lambda dom, name: dom == "notify" and name in svcs,
    )
    hass._nm_c1_states = states
    return hass


def mobile_entry(user_id, device_name, os_name, created=None):
    return SimpleNamespace(
        domain="mobile_app", entry_id=f"e-{device_name}",
        data={"user_id": user_id, "device_name": device_name,
              "os_name": os_name},
        created_at=created,
    )


async def notify(nm, hazard, severity, title="t", location="Kitchen",
                 coordinator="test", **kw):
    return await nm.async_notify(
        coordinator, severity, title, f"m-{title}", hazard_type=hazard,
        location=location, **kw,
    )


def rows(conn, where="1=1", params=()):
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM notification_log WHERE {where} ORDER BY id", params,
    ).fetchall()]


def audit(conn):
    return rows(conn, "message='[audit]'")


def held(conn, pid=None):
    if pid is None:
        return rows(conn, "channel='digest' AND message!='[audit]'")
    return rows(conn, "channel='digest' AND message!='[audit]' AND person_id=?",
                (pid,))


__all__ = [
    "MADRONE_EXTERIOR_OVERRIDE", "NotificationManager", "OJI", "OWNER_UID",
    "SHIRLEY", "Sends", "Severity", "audit", "build", "held",
    "install_registry", "live_cfg", "mobile_entry", "nm_mod", "notify",
    "person", "rows", "NM_DELIVERY_DIGEST", "NM_DELIVERY_IMMEDIATE",
]
