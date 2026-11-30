"""NM-INBOUND-IGNORE-AGENT-PREFIX-1: a Factotum message reflected back as
inbound must never be parsed as a command (real NotificationManager)."""
from __future__ import annotations

import pytest

import nm_diag_harness as h
from nm_diag_harness import AlertState, Clock, fixed_clock, make_nm, run, PERSON
from custom_components.universal_room_automation.domain_coordinators import (
    notification_manager as nm_mod,
)

PREFIX = "\U0001F9ED Factotum:"


@pytest.mark.parametrize("channel", ["imessage", "whatsapp"])
@pytest.mark.parametrize("body", ["silence", "ack", h.SAFE_WORD, "status", "daily brief link"])
def test_factotum_prefixed_inbound_is_inert(channel, body):
    clock = Clock()
    with fixed_clock(clock):
        nm = make_nm()
        before = nm._silence_until
        ret = run(nm._process_inbound_reply(PERSON, channel, f"{PREFIX} {body}"))
    assert ret == ""
    assert nm._silence_until == before
    nm.hass.services.async_call.assert_not_called()
    nm.async_acknowledge.assert_not_called()
    nm._test_db.log_inbound.assert_not_called()
    assert nm._inbound_by_command.get("agent_prefix") == 1


def test_factotum_prefix_does_not_ack_critical():
    clock = Clock()
    with fixed_clock(clock):
        nm = make_nm()
        nm._alert_state = AlertState.ALERTING
        nm._active_alert_data = {"severity": "CRITICAL", "hazard_type": "smoke",
                                 "location": "kitchen", "coordinator_id": "safety"}
        run(nm._process_inbound_reply(PERSON, "imessage", f"  {PREFIX}\nack"))
    nm.async_acknowledge.assert_not_called()
    assert nm._alert_state == AlertState.ALERTING


def test_unprefixed_silence_still_works():
    clock = Clock()
    with fixed_clock(clock):
        nm = make_nm()
        before = nm._silence_until
        run(nm._process_inbound_reply(PERSON, "imessage", "silence"))
    assert nm._silence_until != before


def test_kill_switch_empty_tuple(monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_INBOUND_IGNORE_PREFIXES", ())
    clock = Clock()
    with fixed_clock(clock):
        nm = make_nm()
        before = nm._silence_until
        run(nm._process_inbound_reply(PERSON, "imessage", f"{PREFIX} silence"))
    assert nm._inbound_by_command.get("agent_prefix") is None
    assert nm._silence_until == before  # "🧭 factotum: silence" is not a silence command


@pytest.mark.parametrize("variant", [
    "\U0001F9ED\ufe0f Factotum: silence",
    "\ufeff\U0001F9ED Factotum: silence",
    "\u200b\U0001F9ED factotum: silence",
])
def test_prefix_variants_still_dropped(variant):
    clock = Clock()
    with fixed_clock(clock):
        nm = make_nm()
        before = nm._silence_until
        run(nm._process_inbound_reply(PERSON, "imessage", variant))
    assert nm._silence_until == before
    assert nm._inbound_by_command.get("agent_prefix") == 1


def test_kuma_prefix_dropped_without_reply():
    clock = Clock()
    with fixed_clock(clock):
        nm = make_nm()
        ret = run(nm._process_inbound_reply(
            PERSON, "imessage",
            "\U0001F3E0 Kuma: [Frigate2 embeddings memory] [\U0001F534 Down] No heartbeat"))
    assert ret == ""
    assert nm._inbound_by_command.get("agent_prefix") == 1
    nm.hass.services.async_call.assert_not_called()
    nm._test_db.log_inbound.assert_not_called()
