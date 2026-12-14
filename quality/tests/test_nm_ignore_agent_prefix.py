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


# --- HomeLab agent prefix + long/multi-line unknown suppression (12-02) ------

FRIENDLY = ("Sorry, I didn't understand that. Reply 1=Ack, 2=Status, 3=Silence, "
            "or 'help' for more.")
LONG_LINE = "x" * 81  # one over the 80-char cap (literal, not the constant)


@pytest.mark.parametrize("channel", ["imessage", "whatsapp"])
@pytest.mark.parametrize("text", [
    "\U0001F3E0 HomeLab: disk 91% on unraid",
    "\U0001F3E0 HomeLab ALERT: silence",
    "\U0001F3E0️ HomeLab resolved: ack",
])
def test_homelab_prefixed_inbound_is_inert(channel, text):
    clock = Clock()
    with fixed_clock(clock):
        nm = make_nm()
        nm._notifications_today_count = 1  # context: would otherwise reply
        before = nm._silence_until
        ret = run(nm._process_inbound_reply(PERSON, channel, text))
    assert ret == ""
    assert nm._silence_until == before
    nm.hass.services.async_call.assert_not_called()
    nm.async_acknowledge.assert_not_called()
    nm._test_db.log_inbound.assert_not_called()
    assert nm._inbound_by_command.get("agent_prefix") == 1


def _unknown(text, ctx=True):
    clock = Clock()
    with fixed_clock(clock):
        nm = make_nm()
        if ctx:
            nm._notifications_today_count = 1
        ret = run(nm._process_inbound_reply(PERSON, "imessage", text))
    return nm, ret


def test_long_single_line_unknown_no_reply_but_logged():
    nm, ret = _unknown(LONG_LINE)
    assert ret == ""
    nm.hass.services.async_call.assert_not_called()
    logs = nm._test_db.log_inbound.call_args_list
    assert len(logs) == 1 and logs[0].args[3] == "unknown_suppressed"
    assert nm._inbound_by_command.get("unknown_suppressed") == 1
    assert nm._inbound_by_command["unknown"] == 0


def test_80_char_unknown_still_replied():
    nm, ret = _unknown("y" * 80)
    assert ret == FRIENDLY
    assert nm.hass.services.async_call.call_count == 1


def test_multiline_unknown_no_reply():
    nm, ret = _unknown("disk warning\nunraid 91%")
    assert ret == ""
    nm.hass.services.async_call.assert_not_called()
    assert nm._inbound_by_command.get("unknown_suppressed") == 1


def test_short_unknown_with_context_gets_friendly_reply():
    nm, ret = _unknown("hello there")
    assert ret == FRIENDLY
    (call,) = nm.hass.services.async_call.call_args_list
    assert FRIENDLY in call.args[2]["message"]
    assert nm._inbound_by_command["unknown"] == 1


def test_short_unknown_without_context_stays_silent():
    nm, ret = _unknown("hello there", ctx=False)
    assert ret == ""
    nm.hass.services.async_call.assert_not_called()


def test_kill_switch_zero_replies_to_long_text(monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_UNKNOWN_REPLY_MAX_LEN", 0)
    nm, ret = _unknown(LONG_LINE + "\nmore")
    assert ret == FRIENDLY
    assert nm.hass.services.async_call.call_count == 1


def test_long_describe_command_unaffected():
    """A >80-char text that IS a command (describe) is routed to its handler,
    never to the unknown-suppression branch (cap lives only in the final
    unknown branch)."""
    text = "describe " + "the upstairs guest bedroom by the long hallway " * 2
    assert len(text) > 80
    from unittest.mock import AsyncMock
    clock = Clock()
    with fixed_clock(clock):
        nm = make_nm()
        nm._notifications_today_count = 1
        nm._handle_describe_command = AsyncMock()
        run(nm._process_inbound_reply(PERSON, "imessage", text))
    nm._handle_describe_command.assert_awaited_once()
    assert nm._inbound_by_command.get("unknown_suppressed") is None
    nm._test_db.log_inbound.assert_not_called()


def test_friendly_reply_echo_is_dropped():
    clock = Clock()
    with fixed_clock(clock):
        nm = make_nm()
        nm._notifications_today_count = 1
        run(nm._process_inbound_reply(PERSON, "imessage", "hello there"))
        sent = nm.hass.services.async_call.call_args_list[0].args[2]["message"]
        nm.hass.services.async_call.reset_mock()
        ret = run(nm._process_inbound_reply(PERSON, "imessage", sent))
    assert ret == ""
    nm.hass.services.async_call.assert_not_called()


@pytest.mark.parametrize("state", [AlertState.ALERTING, AlertState.REPEATING])
def test_multiline_unknown_during_live_alert_still_gets_reply(state):
    """Review A A1: a garbled multi-line ack during a live alert is not
    silently dropped; the sender gets the help reply so they can retry."""
    clock = Clock()
    with fixed_clock(clock):
        nm = make_nm()
        nm._alert_state = state
        nm._active_alert_data = {"severity": "CRITICAL", "hazard_type": "smoke",
                                 "location": "kitchen", "coordinator_id": "safety"}
        ret = run(nm._process_inbound_reply(PERSON, "imessage", "ack ok\nthanks"))
    assert ret != ""
    assert nm.hass.services.async_call.call_count >= 1
    assert nm._inbound_by_command.get("unknown_suppressed") is None
    nm.async_acknowledge.assert_not_called()
