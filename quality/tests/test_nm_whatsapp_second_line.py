"""NM-WHATSAPP-SECOND-LINE-SENDER-1 (docs/planning/PLANNING_nm_whatsapp_second_line_sender.md).

Send side (D2): NM WhatsApp sends carry the chosen wa_bridge entry id at the
top level of the ``send_message`` payload, with an exactly-once fallback to
the default line. Inbound (D3): on the configured sender line URA acts on the
safe word only and never replies to anything else (operator 2026-12-27:
"Alerts only and safe word only"). Options flow (D1) and diagnostics (D4).

Drives the REAL ``_send_whatsapp``, ``_handle_whatsapp_reply`` (+ the
scheduled ``_process_inbound_reply``), the real options-flow step and the
real CM update listener. Expected values are literals, not imported consts.
"""
from __future__ import annotations

import asyncio
import importlib
import logging
import sys
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ServiceValidationError

import nm_diag_harness as h
from nm_diag_harness import Clock, PERSON, SAFE_WORD, fixed_clock, run
from nm_diag_harness import make_nm as _make_nm
from test_notification_manager import _make_hass
from test_nm_image_delivery import _cfg_all_channels

from custom_components.universal_room_automation import const as c
from custom_components.universal_room_automation.domain_coordinators import (
    notification_manager as nm_mod,
)
from custom_components.universal_room_automation.domain_coordinators.notification_manager import (
    NotificationManager,
)

KEY = "nm_whatsapp_sender_entry"          # literal, not the const
MAIN = "01M6XT2S7DA4BWQ2GVF7SFVQA5"
E = "01M8Q2H4JP1MY1M7TS3CCD771M"
OP = "14258299520"                         # operator's main number
OP_CFG = "+14258299520"
LINE2 = "2348035437544"                    # the second (sender) line
STRANGER = "15550007544"


# ---------------------------------------------------------------------------
# Send side helpers
# ---------------------------------------------------------------------------

def _entry(entry_id, state=ConfigEntryState.LOADED, domain="wa_bridge", title=None):
    return SimpleNamespace(entry_id=entry_id, domain=domain, state=state,
                           title=title or entry_id)


def _send_nm(option=None, e_state=ConfigEntryState.LOADED, e_present=True,
             bridges=None, registered=("wa_bridge",)):
    hass = _make_hass()
    hass.is_running = True
    hass.services.has_service = lambda d, s: d in registered
    main = _entry(MAIN, title="WhatsApp")
    sec = _entry(E, state=e_state, title="WhatsApp 2")
    entries = [main] + ([sec] if e_present else [])
    hass.config_entries.async_entries = MagicMock(
        side_effect=lambda d=None: [x for x in entries if d in (None, x.domain)])
    hass.config_entries.async_get_entry = MagicMock(
        side_effect=lambda eid: next((x for x in entries if x.entry_id == eid), None))
    hass.data["wa_bridge"] = bridges if bridges is not None else {
        MAIN: SimpleNamespace(connection_status="connected"),
        E: SimpleNamespace(connection_status="connected"),
    }
    cfg = _cfg_all_channels()
    if option is not None:
        cfg[KEY] = option
    nm = NotificationManager(hass, cfg)
    nm._dry_run_active = False
    nm._channel_health.setdefault("whatsapp", {"status": "ok", "failures": 0})
    # Past the B2 boot grace (literal 1 h, not the const).
    nm._wa_sender_grace_anchor = nm_mod.dt_util.utcnow() - timedelta(hours=1)
    return nm, hass


def _wa_payloads(hass):
    return [c_.args[2] for c_ in hass.services.async_call.await_args_list
            if c_.args[1] == "send_message"]


@pytest.fixture
def stuck(monkeypatch):
    """Record fire_stuck_signal calls (the fallback trip-wire)."""
    from custom_components.universal_room_automation.domain_coordinators import (
        _stuck_signal_nm,
    )
    rec = AsyncMock(return_value=True)
    monkeypatch.setattr(_stuck_signal_nm, "fire_stuck_signal", rec)
    return rec


# ---------------------------------------------------------------------------
# D2 — send via the chosen entry, with fallback
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("option", [None, "default", ""])
def test_wa_send_default_payload_unchanged(option):
    """INV-SEND: unset / sentinel / empty -> exactly the pre-cycle payload."""
    nm, hass = _send_nm(option=option)
    assert run(nm._send_whatsapp("T", "body", "+15550001")) is True
    assert _wa_payloads(hass) == [{"number": "+15550001", "message": "*T*\nbody"}]
    assert nm._wa_sender_fallbacks == 0


def test_wa_send_sets_config_entry_id():
    nm, hass = _send_nm(option=E)
    assert run(nm._send_whatsapp("T", "body", "+15550001")) is True
    assert _wa_payloads(hass) == [
        {"number": "+15550001", "message": "*T*\nbody", "config_entry_id": E}]
    assert nm._wa_sender_fallbacks == 0


def test_wa_send_reply_outside_inbound_stays_on_main_line():
    """Fix-up B1: a reply is not an alert. _send_reply with no inbound line
    goes out on the main line (no config_entry_id) with the option set."""
    nm, hass = _send_nm(option=E)
    nm._config[c.CONF_NM_PERSONS] = [{
        c.CONF_NM_PERSON_ENTITY: PERSON, c.CONF_NM_PERSON_WHATSAPP_PHONE: OP_CFG,
    }]
    run(nm._send_reply(PERSON, "whatsapp", "hello"))
    assert _wa_payloads(hass) == [{"number": OP_CFG, "message": "*URA*\nhello"}]


def test_wa_send_falls_back_when_entry_not_loaded(stuck, caplog):
    nm, hass = _send_nm(option=E, e_state=ConfigEntryState.NOT_LOADED)
    with caplog.at_level(logging.WARNING):
        assert run(nm._send_whatsapp("T", "body", "+1")) is True
    pays = _wa_payloads(hass)
    assert len(pays) == 1 and "config_entry_id" not in pays[0]
    assert nm._wa_sender_fallbacks == 1
    assert "sender_not_loaded" in caplog.text
    assert nm._channel_health["whatsapp"]["sender_fallback"] == "sender_not_loaded"
    assert stuck.await_count + stuck.call_count >= 1


def test_wa_send_falls_back_when_entry_deleted(stuck):
    nm, hass = _send_nm(option=E, e_present=False)
    assert run(nm._send_whatsapp("T", "body", "+1")) is True
    pays = _wa_payloads(hass)
    assert len(pays) == 1 and "config_entry_id" not in pays[0]
    assert nm._wa_sender_fallbacks == 1


def test_wa_send_falls_back_when_id_is_not_wa_bridge(stuck):
    """Registry check on domain: an id of some other integration is unusable."""
    nm, hass = _send_nm(option=E)
    hass.config_entries.async_get_entry = MagicMock(
        return_value=_entry(E, domain="mqtt"))
    run(nm._send_whatsapp("T", "body", "+1"))
    assert "config_entry_id" not in _wa_payloads(hass)[0]
    assert nm._wa_sender_fallbacks == 1


def test_wa_send_falls_back_when_sender_bridge_down(stuck):
    nm, hass = _send_nm(option=E, bridges={
        MAIN: SimpleNamespace(connection_status="connected"),
        E: SimpleNamespace(connection_status="auth_failed"),
    })
    assert run(nm._send_whatsapp("T", "body", "+1")) is True
    assert "config_entry_id" not in _wa_payloads(hass)[0]
    assert nm._wa_sender_state == "sender_down"


def test_wa_send_fallback_warns_once_per_state(stuck, caplog):
    nm, hass = _send_nm(option=E, e_state=ConfigEntryState.NOT_LOADED)
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            run(nm._send_whatsapp("T", "body", "+1"))
    assert nm._wa_sender_fallbacks == 3
    assert caplog.text.count("unusable") == 1
    assert stuck.call_count == 1


def test_wa_send_recovers_after_fallback(stuck):
    nm, hass = _send_nm(option=E, e_state=ConfigEntryState.NOT_LOADED)
    run(nm._send_whatsapp("T", "a", "+1"))
    hass.config_entries.async_get_entry = MagicMock(return_value=_entry(E))
    run(nm._send_whatsapp("T", "b", "+1"))
    assert _wa_payloads(hass)[1].get("config_entry_id") == E
    assert nm._wa_sender_state == ""
    assert "sender_fallback" not in nm._channel_health["whatsapp"]


def test_wa_send_retries_once_on_service_validation_error(stuck):
    nm, hass = _send_nm(option=E)

    async def _call(domain, service, payload, blocking=False):
        if "config_entry_id" in payload:
            raise ServiceValidationError("not loaded")
    hass.services.async_call = AsyncMock(side_effect=_call)
    assert run(nm._send_whatsapp("T", "body", "+1")) is True
    pays = _wa_payloads(hass)
    assert len(pays) == 2
    assert "config_entry_id" not in pays[1]
    assert nm._wa_sender_fallbacks == 1
    assert nm._wa_sender_state == "sender_rejected"


def test_wa_send_retry_zero_disables_retry(stuck, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_WHATSAPP_SENDER_RETRY", 0)
    nm, hass = _send_nm(option=E)
    hass.services.async_call = AsyncMock(side_effect=ServiceValidationError("x"))
    assert run(nm._send_whatsapp("T", "body", "+1")) is False
    assert len(_wa_payloads(hass)) == 1


def test_wa_send_non_validation_error_not_retried(stuck):
    """Only the pre-send SVE is retried; any other error may have sent."""
    nm, hass = _send_nm(option=E)
    hass.services.async_call = AsyncMock(side_effect=RuntimeError("boom"))
    assert run(nm._send_whatsapp("T", "body", "+1")) is False
    assert len(_wa_payloads(hass)) == 1
    assert nm._wa_sender_fallbacks == 0


def test_wa_send_retry_failure_forgets_echo_seed(stuck):
    nm, hass = _send_nm(option=E)
    hass.services.async_call = AsyncMock(side_effect=ServiceValidationError("x"))
    assert run(nm._send_whatsapp("T", "body", "+1")) is False
    assert len(_wa_payloads(hass)) == 2
    assert not nm._is_self_echo("*T*\nbody")


def test_wa_send_2x_domain_ignores_sender(caplog):
    nm, hass = _send_nm(option=E, registered=("whatsapp",))
    with caplog.at_level(logging.INFO):
        run(nm._send_whatsapp("T", "body", "+1"))
        run(nm._send_whatsapp("T", "body2", "+1"))
    calls = hass.services.async_call.await_args_list
    assert [c_.args[0] for c_ in calls] == ["whatsapp", "whatsapp"]
    assert all("config_entry_id" not in c_.args[2] for c_ in calls)
    assert caplog.text.count("option ignored") == 1
    assert nm._wa_sender_fallbacks == 0


def test_wa_ready_uses_sender_bridge_status():
    """Sender usable while the main bridge reports down and the sender's
    bridge object is not populated yet: the any-bridge check alone would
    block (all known-bad); the per-entry check sends via E."""
    nm, hass = _send_nm(option=E, bridges={
        MAIN: SimpleNamespace(connection_status="auth_failed"),
    })
    assert run(nm._send_whatsapp("T", "body", "+1")) is True
    assert _wa_payloads(hass)[0].get("config_entry_id") == E


def test_wa_ready_main_up_sender_down_still_sends(stuck):
    nm, hass = _send_nm(option=E, bridges={
        MAIN: SimpleNamespace(connection_status="connected"),
        E: SimpleNamespace(connection_status="disconnected"),
    })
    assert run(nm._send_whatsapp("T", "body", "+1")) is True
    pays = _wa_payloads(hass)
    assert len(pays) == 1 and "config_entry_id" not in pays[0]


# ---------------------------------------------------------------------------
# D4 — counters / attributes
# ---------------------------------------------------------------------------

def test_wa_sender_fallback_counter_and_attribute(stuck):
    nm, hass = _send_nm(option=E, e_state=ConfigEntryState.NOT_LOADED)
    spawned = []

    def _bg(coro, name):
        spawned.append((name, coro))
        return None
    hass.async_create_background_task = _bg
    d0 = nm.diagnostics_summary
    assert d0["whatsapp_sender_entry"] == {"id": E, "title": "WhatsApp 2"}
    assert d0["whatsapp_sender_fallbacks"] == 0
    assert run(nm._send_whatsapp("T", "body", "+1")) is True
    assert nm.diagnostics_summary["whatsapp_sender_fallbacks"] == 1
    assert [n for n, _ in spawned] == ["ura_nm_wa_sender_fallback"]
    # the spawned coroutine IS the fire_stuck_signal call (tracked task)
    assert spawned[0][1] is stuck.return_value or stuck.call_count == 1
    args = stuck.call_args
    assert args.args[1] == "nm_whatsapp_sender_fallback"
    assert args.kwargs["severity"] == "HIGH"
    assert stuck.call_count == 1


def test_wa_sender_attribute_none_when_unset():
    nm, _ = _send_nm(option="default")
    assert nm.diagnostics_summary["whatsapp_sender_entry"] is None


# ---------------------------------------------------------------------------
# D3 — inbound on the second line, safe word only
# ---------------------------------------------------------------------------

@pytest.fixture
def clock():
    cl = Clock()
    with fixed_clock(cl):
        yield cl


def _in_nm(option=E, extra_persons=(), safe_word=None):
    nm = _make_nm()
    nm._config[h.CONF_NM_PERSONS][0][h.CONF_NM_PERSON_WHATSAPP_PHONE] = OP_CFG
    for pid, phone in extra_persons:
        nm._config[h.CONF_NM_PERSONS].append({
            h.CONF_NM_PERSON_ENTITY: pid, h.CONF_NM_PERSON_WHATSAPP_PHONE: phone,
            h.CONF_NM_PERSON_DELIVERY_PREF: h.NM_DELIVERY_IMMEDIATE,
        })
    if option is not None:
        nm._config[KEY] = option
    if safe_word is not None:
        nm._config[h.CONF_NM_SAFE_WORD] = safe_word
    return nm


def _evt(body, frm=OP, to=LINE2, entry=E, from_me=False, ts=1793959620):
    return SimpleNamespace(data={
        "from": f"{frm}@c.us", "to": f"{to}@c.us", "body": body,
        "timestamp": ts, "fromMe": from_me, "isGroup": False,
        "config_entry_id": entry, "instance": "x",
    })


class _Spy:
    """Wraps the REAL _process_inbound_reply, recording each call."""

    def __init__(self, nm):
        self.calls = []
        real = nm._process_inbound_reply

        async def _wrapped(person_id, channel, text, **kw):
            self.calls.append((person_id, channel, text))
            return await real(person_id, channel, text, **kw)
        nm._process_inbound_reply = _wrapped


def _drive(nm, event):
    coros = []
    nm.hass.async_create_task = lambda coro, *a, **k: coros.append(coro)
    nm._handle_whatsapp_reply(event)
    return [run(x) for x in coros]


@pytest.mark.parametrize("body", [SAFE_WORD, "DukeWord", f"  {SAFE_WORD}  "])
def test_wa_inbound_sender_line_safe_word_acks(clock, body):
    nm = _in_nm()
    spy = _Spy(nm)
    out = _drive(nm, _evt(body))
    assert spy.calls == [(PERSON, "whatsapp", body)]
    assert len(out) == 1
    assert nm._inbound_by_command["safe_word"] == 1
    assert nm._inbound_by_command.get("second_line_ignored", 0) == 0


def test_wa_inbound_sender_line_personal_safe_word_acks(clock):
    nm = _in_nm(safe_word="")
    nm._config[h.CONF_NM_PERSONS][0][c.CONF_NM_PERSON_SAFE_WORD] = "zebra77"
    spy = _Spy(nm)
    _drive(nm, _evt("Zebra77"))
    assert spy.calls == [(PERSON, "whatsapp", "Zebra77")]
    assert nm._inbound_by_command["safe_word"] == 1


def test_wa_inbound_sender_line_safe_word_window_form_acks(clock):
    nm = _in_nm()
    spy = _Spy(nm)
    _drive(nm, _evt(f"{SAFE_WORD} 2h"))
    assert spy.calls == [(PERSON, "whatsapp", f"{SAFE_WORD} 2h")]
    assert nm._inbound_by_command["safe_word"] == 1


@pytest.mark.parametrize("body", [f"{SAFE_WORD} 0m", "hello 2h"])
def test_wa_inbound_sender_line_bad_window_shape_silent(clock, body):
    """A window-shaped body that _process_inbound_reply would answer with
    the unknown reply never reaches it on the second line."""
    nm = _in_nm()
    spy = _Spy(nm)
    assert _drive(nm, _evt(body)) == []
    assert spy.calls == []
    assert nm.hass.services.async_call.call_count == 0
    assert nm._inbound_by_command["second_line_ignored"] == 1


def test_wa_inbound_sender_line_window_disabled_is_silent(clock, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_SAFEWORD_WINDOW_ENABLED", False)
    nm = _in_nm()
    spy = _Spy(nm)
    _drive(nm, _evt(f"{SAFE_WORD} 2h"))
    assert spy.calls == []
    assert nm.hass.services.async_call.call_count == 0


def test_wa_inbound_sender_line_over_cap_unauthorised_silent(clock):
    """Unauthorised over-cap falls through to the unknown reply in
    _process_inbound_reply; on the second line it must be ignored."""
    nm = _in_nm(extra_persons=[("person.fam", "+15125557777")])
    nm._operator_person_entities = lambda: [PERSON]
    spy = _Spy(nm)
    _drive(nm, _evt(f"{SAFE_WORD} 9h", frm="15125557777"))
    assert spy.calls == []
    assert nm.hass.services.async_call.call_count == 0


def test_wa_inbound_sender_line_over_cap_authorised_gets_cap_hint(clock):
    nm = _in_nm()
    nm._operator_person_entities = lambda: [PERSON]
    spy = _Spy(nm)
    out = _drive(nm, _evt(f"{SAFE_WORD} 9h"))
    assert spy.calls == [(PERSON, "whatsapp", f"{SAFE_WORD} 9h")]
    assert out and out[0].startswith("Window capped at 3h")


_SILENT_BODIES = ["1", "2", "3", "help", "status", "diag", "thanks",
                  "describe kitchen", "hello there", "ok"]


@pytest.mark.parametrize("body", _SILENT_BODIES)
def test_wa_inbound_sender_line_non_safe_word_silent(clock, body):
    """INV-SILENT. 'hello there' is a short single-line unknown body: on the
    self-chat it is answered with the unknown reply today."""
    nm = _in_nm()
    nm._notifications_today_count = 3
    spy = _Spy(nm)
    assert _drive(nm, _evt(body)) == []
    assert spy.calls == []
    assert nm.hass.services.async_call.call_count == 0
    assert nm._test_db.log_inbound.call_count == 0
    assert nm._silence_until is None
    assert nm._inbound_by_command["second_line_ignored"] == 1


def test_wa_inbound_second_line_ignored_counts_each_message(clock):
    nm = _in_nm()
    for i, body in enumerate(["status", "help", "thanks"]):
        _drive(nm, _evt(body, ts=1793959620 + i))
    assert nm._inbound_by_command["second_line_ignored"] == 3


def test_wa_second_line_ignored_counter_exported(clock):
    nm = _in_nm()
    _drive(nm, _evt("status"))
    assert nm.inbound_by_command["second_line_ignored"] == 1


def test_wa_inbound_sender_line_from_me_rejected(clock):
    nm = _in_nm()
    spy = _Spy(nm)
    assert _drive(nm, _evt(SAFE_WORD, from_me=True)) == []
    assert spy.calls == []
    assert nm.hass.services.async_call.call_count == 0


def test_wa_inbound_sender_line_from_stranger_dropped(clock):
    nm = _in_nm()
    spy = _Spy(nm)
    assert _drive(nm, _evt(SAFE_WORD, frm="447700900123")) == []
    assert spy.calls == []
    assert nm.hass.services.async_call.call_count == 0


def test_wa_inbound_sender_line_short_configured_phone_no_suffix_match(clock):
    nm = _in_nm(extra_persons=[("person.short", "7544")])
    spy = _Spy(nm)
    assert _drive(nm, _evt(SAFE_WORD, frm=STRANGER)) == []
    assert spy.calls == []


def test_wa_inbound_sender_line_formatted_configured_phone_matches(clock):
    nm = _in_nm()
    nm._config[h.CONF_NM_PERSONS][0][h.CONF_NM_PERSON_WHATSAPP_PHONE] = "+1 (425) 829-9520"
    spy = _Spy(nm)
    _drive(nm, _evt(SAFE_WORD))
    assert spy.calls == [(PERSON, "whatsapp", SAFE_WORD)]


def test_wa_inbound_main_line_non_self_still_dropped(clock):
    """Option set; a non-self message delivered to the MAIN entry stays
    personal conversation (dropped), safe word included."""
    nm = _in_nm()
    spy = _Spy(nm)
    assert _drive(nm, _evt(SAFE_WORD, frm=OP, to="15125550002", entry=MAIN)) == []
    assert spy.calls == []


def test_wa_inbound_wrong_entry_id_dropped(clock):
    nm = _in_nm()
    spy = _Spy(nm)
    assert _drive(nm, _evt(SAFE_WORD, entry="01OTHERENTRY0000000000000")) == []
    assert _drive(nm, _evt(SAFE_WORD, entry=None, ts=1)) == []
    assert spy.calls == []


@pytest.mark.parametrize("option", [None, "default", ""])
def test_wa_inbound_sender_unset_branch_unreachable(clock, option):
    nm = _in_nm(option=option)
    spy = _Spy(nm)
    assert _drive(nm, _evt(SAFE_WORD)) == []
    assert _drive(nm, _evt("status", ts=2)) == []
    assert spy.calls == []
    assert nm._inbound_by_command.get("second_line_ignored", 0) == 0


def test_wa_inbound_kill_switch_drops_sender_line(clock, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_WHATSAPP_INBOUND_ENABLED", False)
    nm = _in_nm()
    spy = _Spy(nm)
    assert _drive(nm, _evt(SAFE_WORD)) == []
    assert spy.calls == []


def test_wa_inbound_operator_reply_processed_once_across_both_entries(clock):
    """INV-ONCE: the reply on E is processed; the main account's copy of
    the same outgoing message (fromMe, from=main, to=..7544, entry=MAIN) and
    a bridge replay of the E event are not."""
    nm = _in_nm()
    spy = _Spy(nm)
    _drive(nm, _evt(SAFE_WORD))
    _drive(nm, _evt(SAFE_WORD, entry=MAIN, from_me=True))
    _drive(nm, _evt(SAFE_WORD))   # replay, same timestamp
    assert spy.calls == [(PERSON, "whatsapp", SAFE_WORD)]
    assert nm._inbound_by_command["safe_word"] == 1


def test_wa_inbound_our_alert_seen_by_main_entry_dropped(clock):
    """URA's own alert from ..7544 arriving at the main entry: from != to,
    wrong entry -> dropped before any reply path."""
    nm = _in_nm()
    spy = _Spy(nm)
    assert _drive(nm, _evt("*URA*\nDoor open", frm=LINE2, to=OP, entry=MAIN)) == []
    assert spy.calls == []


@pytest.mark.parametrize("body", ["diag", "status", "hello there"])
def test_wa_inbound_self_chat_command_set_unchanged(clock, body):
    """The self-chat keeps its full command set with the option set: same
    outputs, service calls and inbound log as with the option unset."""
    def _observe(option):
        nm = _in_nm(option=option)
        nm._notifications_today_count = 3
        out = _drive(nm, _evt(body, frm=OP, to=OP, entry=MAIN, from_me=True))
        calls = [(x.args[0], x.args[1], dict(x.args[2]))
                 for x in nm.hass.services.async_call.call_args_list]
        logs = [x.args[:4] for x in nm._test_db.log_inbound.call_args_list]
        return out, calls, logs
    with_opt = _observe(E)
    assert with_opt == _observe(None)
    out, calls, _ = with_opt
    assert len(out) == 1 and len(calls) == 1
    if body == "diag":
        assert out == [h.nm_mod.DIAG_MENU_TEXT]
    if body == "hello there":
        assert out == [nm_mod.NM_UNKNOWN_REPLY_TEXT]


# ---------------------------------------------------------------------------
# D1 — options flow + reload behaviour
# ---------------------------------------------------------------------------

def _flow(options=None, entries=None):
    from test_cycle_b_config_flow import _make_options_flow
    flow = _make_options_flow(
        data={c.CONF_ENTRY_TYPE: c.ENTRY_TYPE_COORDINATOR_MANAGER},
        options=options or {},
    )
    ents = entries if entries is not None else [
        _entry(MAIN, title="WhatsApp"), _entry(E, title="WhatsApp 2")]
    flow.hass.config_entries.async_entries = MagicMock(
        side_effect=lambda d=None: [x for x in ents if d in (None, x.domain)])
    flow.hass.data = {}
    flow.async_step_coordinator_notifications_persons = AsyncMock(
        return_value={"type": "form", "step_id": "coordinator_notifications_persons"})
    return flow


def _field(result, name):
    for k, v in result["data_schema"].schema.items():
        if str(k) == name:
            return k, v
    return None, None


@pytest.mark.asyncio
async def test_nm_whatsapp_sender_option_lists_wa_bridge_entries():
    res = await _flow().async_step_coordinator_notifications(None)
    k, sel = _field(res, KEY)
    assert k is not None
    cfg = sel.config
    opts = cfg["options"] if isinstance(cfg, dict) else (
        getattr(cfg, "options", None) or cfg.kwargs["options"])
    assert opts == [
        {"value": "default", "label": "Default (first bridge)"},
        {"value": MAIN, "label": "WhatsApp"},
        {"value": E, "label": "WhatsApp 2"},
    ]
    assert k.default() == "default"
    # placed right after the WhatsApp severity field
    names = [str(x) for x in res["data_schema"].schema]
    assert names.index(KEY) == names.index("nm_whatsapp_severity") + 1


@pytest.mark.asyncio
async def test_nm_whatsapp_sender_option_absent_without_entries():
    res = await _flow(entries=[]).async_step_coordinator_notifications(None)
    assert _field(res, KEY) == (None, None)


@pytest.mark.asyncio
async def test_nm_whatsapp_sender_option_stale_id_shows_default():
    res = await _flow(options={KEY: "01DELETED"}).async_step_coordinator_notifications(None)
    k, _ = _field(res, KEY)
    assert k.default() == "default"


@pytest.mark.asyncio
async def test_nm_whatsapp_sender_option_save_roundtrip():
    flow = _flow()
    await flow.async_step_coordinator_notifications({KEY: E})
    assert flow._nm_pending[KEY] == E
    res = await _flow(options={KEY: E}).async_step_coordinator_notifications(None)
    k, _ = _field(res, KEY)
    assert k.default() == E


@pytest.mark.asyncio
async def test_nm_whatsapp_sender_option_clear_returns_to_default():
    flow = _flow(options={KEY: E})
    await flow.async_step_coordinator_notifications({KEY: "default"})
    saved = flow._nm_pending
    assert saved[KEY] == "default"
    nm, hass = _send_nm(option=saved[KEY])
    await nm._send_whatsapp("T", "body", "+1")
    assert _wa_payloads(hass) == [{"number": "+1", "message": "*T*\nbody"}]


_PKG = "custom_components.universal_room_automation"


@pytest.fixture
def pkg(monkeypatch):
    mod = sys.modules.get(_PKG)
    if mod is None or not hasattr(mod, "_async_update_listener"):
        monkeypatch.delitem(sys.modules, _PKG, raising=False)
        mod = importlib.import_module(_PKG)
    return mod


def test_nm_whatsapp_sender_key_not_reload_suppressed(pkg):
    assert KEY not in pkg.OPTIONS_RELOAD_SUPPRESS_KEYS

    class _CM:
        entry_id = "cm1"
        title = "CM"
        data = {c.CONF_ENTRY_TYPE: c.ENTRY_TYPE_COORDINATOR_MANAGER}
        options = {"nm_whatsapp_severity": "HIGH"}

    cm = _CM()
    hass = MagicMock()
    hass.data = {c.DOMAIN: {"cm_last_applied_options": {"cm1": dict(cm.options)}}}
    hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
    hass.config_entries.async_entries = MagicMock(return_value=[cm])
    cm.options = {**cm.options, KEY: E}
    asyncio.new_event_loop().run_until_complete(pkg._async_update_listener(hass, cm))
    assert hass.async_create_task.call_count == 1   # full CM reload scheduled


# ---------------------------------------------------------------------------
# Fix-up round 1 (reviews A/B/C, v5.109.20)
# ---------------------------------------------------------------------------

def _wire_wa_bridge(nm, running=True, past_grace=True):
    """Give an inbound-harness NM a wa_bridge 3.x install with MAIN + E
    loaded (the harness default is a 2.x install, which never carries a
    config_entry_id and so hid Review B B1)."""
    hass = nm.hass
    hass.is_running = running
    hass.services.has_service = lambda d, s: d == "wa_bridge"
    entries = [_entry(MAIN, title="WhatsApp"), _entry(E, title="WhatsApp 2")]
    hass.config_entries.async_get_entry = MagicMock(
        side_effect=lambda eid: next((x for x in entries if x.entry_id == eid), None))
    hass.data["wa_bridge"] = {
        MAIN: SimpleNamespace(connection_status="connected"),
        E: SimpleNamespace(connection_status="connected"),
    }
    if past_grace:
        nm._wa_sender_grace_anchor = nm_mod.dt_util.utcnow() - timedelta(hours=1)
    nm._channel_health.setdefault("whatsapp", {"status": "ok", "failures": 0})
    return nm


def _send_payloads(nm):
    return [x.args[2] for x in nm.hass.services.async_call.call_args_list
            if x.args[:2] == ("wa_bridge", "send_message")]


@pytest.mark.parametrize("body", ["diag", "status", "hello there"])
def test_wa_reply_self_chat_command_stays_on_main_line(clock, body):
    """B1: a self-chat command's reply (menu, status, unknown reply) goes
    out on the MAIN line with no config_entry_id, option set to E."""
    nm = _wire_wa_bridge(_in_nm(option=E))
    nm._notifications_today_count = 3
    out = _drive(nm, _evt(body, frm=OP, to=OP, entry=MAIN, from_me=True))
    assert len(out) == 1 and out[0]
    pays = _send_payloads(nm)
    assert len(pays) == 1
    assert pays[0] == {"number": OP_CFG, "message": f"*URA*\n{out[0]}"}


def test_wa_reply_second_line_safe_word_ack_on_second_line(clock):
    """B1: the second-line safe-word ack confirmation goes back on E."""
    nm = _wire_wa_bridge(_in_nm(option=E))
    out = _drive(nm, _evt(SAFE_WORD))
    assert len(out) == 1 and out[0]
    pays = _send_payloads(nm)
    assert len(pays) == 1
    assert pays[0].get("config_entry_id") == E
    assert pays[0]["message"] == f"*URA*\n{out[0]}"


def test_wa_alert_send_on_channel_carries_entry_id(clock):
    """B1: an alert (the dispatch path _send_on_channel) uses the option."""
    nm = _wire_wa_bridge(_in_nm(option=E))
    person_cfg = nm._config[h.CONF_NM_PERSONS][0]
    assert run(nm._send_on_channel(
        "whatsapp", person_cfg, "Door", "open", "open", nm_mod.Severity.HIGH,
        snapshot_url=None, snapshot_path=None, companion_actions=None,
    )) is True
    assert [p.get("config_entry_id") for p in _send_payloads(nm)] == [E]


@pytest.mark.parametrize("sender_entry,expected", [(None, E), ("", None), (MAIN, MAIN)])
def test_wa_send_sender_entry_override(sender_entry, expected):
    """None = alert rule (option), "" = force the default line, id = that line."""
    nm, hass = _send_nm(option=E)
    run(nm._send_whatsapp("T", "b", "+1", sender_entry=sender_entry))
    assert _wa_payloads(hass)[0].get("config_entry_id") == expected


def test_wa_sender_fallback_before_running_does_not_page_or_latch(stuck, caplog):
    """B2: a boot-ordering fallback before HA runs logs, sends via default,
    does not page, and leaves both latches free for a real fallback."""
    nm, hass = _send_nm(option=E, e_state=ConfigEntryState.NOT_LOADED)
    hass.is_running = False
    with caplog.at_level(logging.INFO):
        assert run(nm._send_whatsapp("T", "a", "+1")) is True
    assert "config_entry_id" not in _wa_payloads(hass)[0]
    assert stuck.call_count == 0
    assert nm._wa_sender_state == ""
    assert "during startup" in caplog.text
    assert nm._channel_health["whatsapp"]["sender_fallback"] == "sender_not_loaded"
    hass.is_running = True
    run(nm._send_whatsapp("T", "b", "+1"))
    assert stuck.call_count == 1
    assert nm._wa_sender_state == "sender_not_loaded"


@pytest.mark.parametrize("age_s,pages", [(119, False), (121, True)])
def test_wa_sender_fallback_grace_after_setup(stuck, age_s, pages):
    """B2: inside 120 s of NM setup (literal) no page; just past it, a page."""
    nm, hass = _send_nm(option=E, e_state=ConfigEntryState.NOT_LOADED)
    nm._wa_sender_grace_anchor = nm_mod.dt_util.utcnow() - timedelta(seconds=age_s)
    run(nm._send_whatsapp("T", "a", "+1"))
    assert (stuck.call_count == 1) is pages
    assert (nm._wa_sender_state == "sender_not_loaded") is pages


def test_wa_sender_recovery_logs_stamps_and_pairs(stuck, monkeypatch, caplog):
    """B2: after a paged fallback, the line coming back logs, stamps
    sender_recovered_at and fires the paired stuck-signal recovery."""
    from custom_components.universal_room_automation.domain_coordinators import (
        _stuck_signal_nm,
    )
    rec = AsyncMock(return_value=True)
    monkeypatch.setattr(_stuck_signal_nm, "fire_stuck_signal_recovered", rec)
    nm, hass = _send_nm(option=E, e_state=ConfigEntryState.NOT_LOADED)
    spawned = []
    hass.async_create_background_task = lambda coro, name: spawned.append(name) or coro.close()
    run(nm._send_whatsapp("T", "a", "+1"))
    hass.config_entries.async_get_entry = MagicMock(return_value=_entry(E))
    with caplog.at_level(logging.INFO):
        run(nm._send_whatsapp("T", "b", "+1"))
    assert spawned == ["ura_nm_wa_sender_fallback", "ura_nm_wa_sender_recovered"]
    assert rec.call_args.args[1] == "nm_whatsapp_sender_fallback"
    assert rec.call_args.args[2] == (E, "sender_not_loaded")
    assert "usable again" in caplog.text
    assert nm._channel_health["whatsapp"].get("sender_recovered_at")
    # No recovery pair when nothing was paged.
    run(nm._send_whatsapp("T", "c", "+1"))
    assert spawned.count("ura_nm_wa_sender_recovered") == 1


def test_dead_spawn_after_teardown_does_not_spawn():
    """B3: nothing is spawned on a torn-down NM; the coroutine is closed."""
    nm, hass = _send_nm(option=E)
    hass.async_create_background_task = MagicMock()

    async def _c():
        return None
    coro = _c()
    nm._ls_torn_down = True
    assert nm._dead_spawn(coro, "x") is False
    assert hass.async_create_background_task.call_count == 0
    assert coro.cr_frame is None  # closed, never awaited


@pytest.mark.parametrize("from_me", ["true", 1, "1", "yes"])
def test_wa_inbound_sender_line_truthy_from_me_rejected(clock, from_me):
    """C LOW-1: any truthy fromMe is our own / the other agent's send."""
    nm = _in_nm()
    spy = _Spy(nm)
    assert _drive(nm, _evt(SAFE_WORD, from_me=from_me)) == []
    assert spy.calls == []
    assert nm.hass.services.async_call.call_count == 0


def test_wa_inbound_legacy_keys_on_bridge_event_go_through_gates(clock):
    """C LOW-3 / B5: a bridge event (config_entry_id set) carrying legacy
    message/phone keys is parsed as a bridge event, so the second-line gate
    applies: 'status' is ignored, not answered."""
    nm = _in_nm()
    spy = _Spy(nm)
    ev = _evt("status")
    ev.data["message"] = "status"
    ev.data["phone"] = OP
    assert _drive(nm, ev) == []
    assert spy.calls == []
    assert nm._inbound_by_command["second_line_ignored"] == 1


def test_wa_inbound_legacy_keys_without_entry_still_accepted(clock):
    """The legacy shape (no config_entry_id) is unchanged."""
    nm = _in_nm()
    spy = _Spy(nm)
    _drive(nm, SimpleNamespace(data={"message": "status", "phone": OP_CFG}))
    assert spy.calls == [(PERSON, "whatsapp", "status")]


def test_wa_sender_fallback_counter_counts_sends_not_decisions(stuck):
    """A1: a fallback whose default send is skipped (bridge not ready) or
    whose retry also fails is not counted; a delivered one is."""
    nm, hass = _send_nm(option=E, e_state=ConfigEntryState.NOT_LOADED, bridges={
        MAIN: SimpleNamespace(connection_status="auth_failed"),
    })
    assert run(nm._send_whatsapp("T", "a", "+1")) is False
    assert nm._wa_sender_fallbacks == 0
    nm2, hass2 = _send_nm(option=E)
    hass2.services.async_call = AsyncMock(side_effect=ServiceValidationError("x"))
    assert run(nm2._send_whatsapp("T", "a", "+1")) is False
    assert nm2._wa_sender_fallbacks == 0
