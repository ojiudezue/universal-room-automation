"""NM-DIGEST-TIME-HHMMSS-1: digest times stored as "HH:MM:SS" by HA's
TimeSelector must schedule. Drives the real ``_setup_digest_timers``;
only ``async_track_time_change`` (module namespace) is patched."""
from __future__ import annotations

import logging
from unittest.mock import MagicMock

from test_notification_manager import _make_hass, _make_config  # noqa: F401

from custom_components.universal_room_automation.const import (
    CONF_NM_PERSON_DELIVERY_PREF,
    CONF_NM_PERSON_DIGEST_EVENING,
    CONF_NM_PERSON_DIGEST_EVENING_ENABLED,
    CONF_NM_PERSON_DIGEST_MORNING,
    CONF_NM_PERSON_ENTITY,
    CONF_NM_PERSONS,
    NM_DELIVERY_DIGEST,
)
import custom_components.universal_room_automation.domain_coordinators.notification_manager as nm_mod


def _run(monkeypatch, morning, evening=None):
    person = {
        CONF_NM_PERSON_ENTITY: "person.test",
        CONF_NM_PERSON_DELIVERY_PREF: NM_DELIVERY_DIGEST,
        CONF_NM_PERSON_DIGEST_MORNING: morning,
    }
    if evening is not None:
        person[CONF_NM_PERSON_DIGEST_EVENING_ENABLED] = True
        person[CONF_NM_PERSON_DIGEST_EVENING] = evening
    cfg = _make_config()
    cfg[CONF_NM_PERSONS] = [person]
    nm = nm_mod.NotificationManager(_make_hass(), cfg)
    tracker = MagicMock(return_value=MagicMock())
    monkeypatch.setattr(nm_mod, "async_track_time_change", tracker)
    nm._digest_unsubs = []
    nm._setup_digest_timers()
    slots = [(c.kwargs["hour"], c.kwargs["minute"], c.kwargs["second"])
             for c in tracker.call_args_list]
    return nm, slots


def test_morning_hhmmss_schedules(monkeypatch):
    nm, slots = _run(monkeypatch, "08:00:00")
    assert slots == [(8, 0, 0)]
    assert len(nm._digest_unsubs) == 1


def test_morning_hhmm_still_schedules(monkeypatch):
    _, slots = _run(monkeypatch, "08:00")
    assert slots == [(8, 0, 0)]


def test_evening_hhmmss_schedules(monkeypatch):
    _, slots = _run(monkeypatch, "07:15", evening="18:30:00")
    assert slots == [(7, 15, 0), (18, 30, 0)]


def test_garbage_morning_skips_and_warns(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        nm, slots = _run(monkeypatch, "abc")
    assert slots == []
    assert nm._digest_unsubs == []
    assert "Invalid morning digest time: abc" in caplog.text
