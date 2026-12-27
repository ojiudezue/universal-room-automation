"""NM echo-loop guard (2026-08-05 BlueBubbles echo incident).

URA's outbound iMessages synced back through the BB new-message webhook
with the isFromMe guard defeated, and each auto-reply re-triggered
itself (12 replies in 7 s; one echo matched the silence path and
silenced alerts without operator intent). Two rails shipped:

  Rail 1 — outbound ring buffer + exact-match echo drop at
           _process_inbound_reply entry (imessage/whatsapp only).
  Rail 2 — NM_REPLY_MIN_INTERVAL_S floor between auto-reply SENDS per
           (person, channel) in _log_and_reply; command processing is
           never gated.

Behavioral tests exec the extracted methods (same technique as
test_notification_hygiene.py); source anchors pin the hook sites.
"""
from __future__ import annotations

import ast
import os
import textwrap
from collections import deque
from datetime import datetime, timedelta, timezone

import pytest


HERE = os.path.dirname(__file__)
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))


def _read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


NM_SRC = _read(
    "custom_components/universal_room_automation/domain_coordinators/"
    "notification_manager.py"
)
SENSOR_SRC = _read("custom_components/universal_room_automation/sensor.py")


def _load_fn(src: str, name: str, *, is_async: bool = False):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if (
            (is_async and isinstance(node, ast.AsyncFunctionDef))
            or (not is_async and isinstance(node, ast.FunctionDef))
        ) and node.name == name:
            return ast.get_source_segment(src, node)
    return None


class _FakeDtUtil:
    """dt_util stub with a controllable clock."""

    def __init__(self, now: datetime):
        self._now = now

    def utcnow(self) -> datetime:
        return self._now


def _build_echo_fns(ttl: int = 600):
    """Exec _record_outbound_text + _is_self_echo with a stub namespace."""
    ns: dict = {
        "NM_ECHO_GUARD_TTL_S": ttl,
        "timedelta": timedelta,
    }
    for name in ("_record_outbound_text", "_is_self_echo"):
        src = _load_fn(NM_SRC, name)
        assert src is not None, f"{name} missing from notification_manager"
        exec(textwrap.dedent(src), ns)
    return ns


class _Fake:
    def __init__(self):
        self._recent_outbound_texts: deque = deque(maxlen=20)
        self._echo_suppressed_count = 0


NOW = datetime(2026, 8, 5, 12, 0, 0, tzinfo=timezone.utc)


def test_echo_exact_match_dropped():
    ns = _build_echo_fns()
    ns["dt_util"] = _FakeDtUtil(NOW)
    f = _Fake()
    ns["_record_outbound_text"](f, "URA\nAlerts silenced. Will resume at 08:34.")
    assert ns["_is_self_echo"](f, "URA\nAlerts silenced. Will resume at 08:34.")
    # Leading/trailing whitespace on the reflected copy still matches.
    assert ns["_is_self_echo"](f, "  URA\nAlerts silenced. Will resume at 08:34.\n")


def test_non_echo_and_empty_pass_through():
    ns = _build_echo_fns()
    ns["dt_util"] = _FakeDtUtil(NOW)
    f = _Fake()
    ns["_record_outbound_text"](f, "URA\nUnknown command. Reply: 1=Ack")
    assert not ns["_is_self_echo"](f, "duke")
    assert not ns["_is_self_echo"](f, "3")
    assert not ns["_is_self_echo"](f, "")
    # Substring of an outbound is NOT an echo (exact match only).
    assert not ns["_is_self_echo"](f, "Unknown command.")


def test_echo_ttl_expiry():
    ns = _build_echo_fns(ttl=600)
    clock = _FakeDtUtil(NOW)
    ns["dt_util"] = clock
    f = _Fake()
    ns["_record_outbound_text"](f, "URA\nold message")
    clock._now = NOW + timedelta(seconds=601)
    assert not ns["_is_self_echo"](f, "URA\nold message")
    clock._now = NOW + timedelta(seconds=599)
    assert ns["_is_self_echo"](f, "URA\nold message")


def test_echo_kill_switch_zero_disables():
    ns = _build_echo_fns(ttl=0)
    ns["dt_util"] = _FakeDtUtil(NOW)
    f = _Fake()
    ns["_record_outbound_text"](f, "URA\nmsg")
    assert not ns["_is_self_echo"](f, "URA\nmsg")


def test_ring_buffer_bounded():
    ns = _build_echo_fns()
    ns["dt_util"] = _FakeDtUtil(NOW)
    f = _Fake()
    for i in range(50):
        ns["_record_outbound_text"](f, f"URA\nmsg {i}")
    assert len(f._recent_outbound_texts) == 20
    assert not ns["_is_self_echo"](f, "URA\nmsg 0")  # evicted
    assert ns["_is_self_echo"](f, "URA\nmsg 49")


# ---------------------------------------------------------------------------
# Source anchors — hook sites must stay wired
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("channel", ["whatsapp", "imessage"])
@pytest.mark.parametrize("text", ["3", "stop", "status"])
def test_process_inbound_checks_echo_before_command_parse(channel, text):
    """Behavioural (v5.109.20 fix-up; replaces a source-order grep): an
    inbound equal to a just-sent body is dropped as an echo before command
    parsing — the silence command does not silence, status does not reply."""
    import nm_diag_harness as _h

    nm = _h.make_nm()
    nm._record_outbound_text(text)
    out = _h.run(nm._process_inbound_reply(_h.PERSON, channel, text))
    assert out == ""
    assert nm._inbound_by_command.get("echo") == 1
    assert nm._silence_until is None
    assert nm.hass.services.async_call.call_count == 0
    assert nm._test_db.log_inbound.call_count == 0


# --------------------------------------------------------------------------
# NM-ECHO-GUARD-SEND-RACE-1 (2026-12-18): the echo is seeded BEFORE the
# blocking send (BlueBubbles reflects the outbound during the ~3 s await),
# and a failed send undoes only its own seed (Review B B2 proof-of-send).
# Behavioural: drives the real NotificationManager senders. Replaces the
# former source-order grep test.
# --------------------------------------------------------------------------

import asyncio as _asyncio
from datetime import datetime as _dt_cls
from unittest.mock import AsyncMock as _AsyncMock

import pytest as _pytest


@_pytest.fixture
def _real_nm(monkeypatch):
    """Real NotificationManager on the shared NM harness, with a real
    (naive) clock pinned per test and restored afterwards."""
    import sys as _sys
    import test_notification_manager as _tnm

    targets = []
    for _m in (_sys.modules.get("homeassistant.util.dt"),
               _tnm.NotificationManager.__init__.__globals__.get("dt_util")):
        if _m is not None and all(_m is not _t for _t in targets):
            targets.append(_m)
    for _m in targets:
        monkeypatch.setattr(_m, "utcnow", _dt_cls.utcnow, raising=False)
    hass = _tnm._make_hass()
    nm = _tnm.NotificationManager(hass, _tnm._make_config())
    nm._dry_run_active = False
    nm._wa_bridge_ready = lambda entry_id=None: (True, "connected")
    nm._update_channel_health = lambda *a, **k: None
    return nm


def _send(nm, channel: str, title: str, message: str):
    if channel == "imessage":
        return nm._send_imessage(title, message, "+15550001111")
    return nm._send_whatsapp(title, message, "+15550001111")


def _body(channel: str, title: str, message: str) -> str:
    # Independent oracle: the wire body each sender puts in "message".
    return f"*{title}*\n{message}" if channel == "whatsapp" else f"{title}\n{message}"


@_pytest.mark.parametrize("channel", ["imessage", "whatsapp"])
def test_echo_arriving_during_blocking_send_is_self_echo(_real_nm, channel):
    """The reflected echo lands WHILE the service call is awaiting (the
    live 12-18 shape: echo rows 25-110 ms before the delivery row). It
    must already be recognised as our own send."""
    nm = _real_nm
    seen: list[bool] = []

    async def _call(domain, service, payload, blocking=False):
        # Echo comes back mid-await with the exact wire body.
        seen.append(nm._is_self_echo(payload["message"]))

    nm.hass.services.async_call = _AsyncMock(side_effect=_call)
    _asyncio.run(_send(nm, channel, "Perimeter Alert", "Person at front door"))
    assert seen == [True], f"{channel}: in-flight echo not recognised"
    # And still recognised after a successful send.
    assert nm._is_self_echo(_body(channel, "Perimeter Alert", "Person at front door"))


@_pytest.mark.parametrize("channel", ["imessage", "whatsapp"])
def test_failed_send_leaves_no_seeded_entry(_real_nm, channel):
    nm = _real_nm
    nm.hass.services.async_call = _AsyncMock(side_effect=RuntimeError("down"))
    _asyncio.run(_send(nm, channel, "URA", "status ok"))
    assert not nm._is_self_echo(_body(channel, "URA", "status ok"))
    assert len(nm._recent_outbound_texts) == 0


@_pytest.mark.parametrize("channel", ["imessage", "whatsapp"])
def test_failed_send_keeps_earlier_successful_seed(_real_nm, channel):
    nm = _real_nm
    nm.hass.services.async_call = _AsyncMock(return_value=None)
    _asyncio.run(_send(nm, channel, "URA", "status ok"))
    body = _body(channel, "URA", "status ok")
    assert nm._is_self_echo(body)
    first_stamp = nm._recent_outbound_texts[0][1]

    nm.hass.services.async_call = _AsyncMock(side_effect=RuntimeError("down"))
    _asyncio.run(_send(nm, channel, "URA", "status ok"))
    assert nm._is_self_echo(body), "failed resend wiped the earlier send's cover"
    assert list(nm._recent_outbound_texts) == [(body, first_stamp)]


def test_failed_send_does_not_remove_slot_restamped_by_later_send(_real_nm):
    """Overlapping sends of one body: A seeds, B refreshes and succeeds,
    then A fails — B's stamp must survive."""
    nm = _real_nm
    seed_a = nm._record_outbound_text("hello")
    seed_b = nm._record_outbound_text("hello")
    assert seed_b[1] == seed_a[0]
    nm._forget_outbound_text("hello", seed_a)
    assert list(nm._recent_outbound_texts) == [("hello", seed_b[0])]


@pytest.mark.parametrize("channel", ["whatsapp", "imessage"])
def test_send_reply_routes_through_recording_senders(channel):
    """Review A M-5 (behavioural since v5.109.20): every URA reply goes
    out via a recording sender, so its echo is recognised."""
    import nm_diag_harness as _h

    nm = _h.make_nm()
    _h.run(nm._send_reply(_h.PERSON, channel, "hello there"))
    assert nm.hass.services.async_call.call_count == 1
    assert nm._is_self_echo(_body(channel, "URA", "hello there"))


def test_log_and_reply_rate_limit_gates_send_not_processing():
    src = _load_fn(NM_SRC, "_log_and_reply", is_async=True)
    assert src is not None
    assert "NM_REPLY_MIN_INTERVAL_S" in src
    assert "_last_reply_at" in src
    # log_inbound (processing/audit) must NOT be inside the rate-limit gate:
    # DB log occurs before the min-interval check.
    assert src.index("log_inbound") < src.index("NM_REPLY_MIN_INTERVAL_S")


def test_ring_buffer_dedup_on_append():
    """Review A H-1: identical per-recipient bodies refresh one slot."""
    ns = _build_echo_fns()
    clock = _FakeDtUtil(NOW)
    ns["dt_util"] = clock
    f = _Fake()
    for _ in range(5):  # same alert fanned to 5 recipients
        ns["_record_outbound_text"](f, "URA\nCRITICAL: smoke")
    assert len(f._recent_outbound_texts) == 1
    # Refresh semantics: TTL measured from the LAST send of that body.
    clock._now = NOW + timedelta(seconds=300)
    ns["_record_outbound_text"](f, "URA\nCRITICAL: smoke")
    clock._now = NOW + timedelta(seconds=880)  # 580s after refresh
    assert ns["_is_self_echo"](f, "URA\nCRITICAL: smoke")


def test_rate_limit_behavior():
    """Second reply within the floor is swallowed; after the floor it sends."""
    ns: dict = {
        "NM_REPLY_MIN_INTERVAL_S": 30.0,
        "NM_REPLY_RATE_LIMITED_CHANNELS": ("imessage", "whatsapp"),
        "NM_REPLY_RATE_LIMIT_EXEMPT_COMMANDS": ("safe_word_unauthorized",),
    }
    src = _load_fn(NM_SRC, "_log_and_reply", is_async=True)
    assert src is not None
    exec(textwrap.dedent(src), ns)
    fn = ns["_log_and_reply"]

    import asyncio

    class _FakeNM:
        def __init__(self, now):
            self._active_alert_data = None
            self._last_reply_at = {}
            self.sent = []
            self.hass = None
            self._now = now

        async def _send_reply(self, person_id, channel, message):
            self.sent.append(message)

    clock = _FakeDtUtil(NOW)
    ns["dt_util"] = clock
    # async_dispatcher_send is imported at module scope in the real file;
    # stub it in the exec namespace.
    ns["async_dispatcher_send"] = lambda *a, **k: None
    ns["SIGNAL_NM_ENTITIES_UPDATE"] = "sig"
    import logging
    ns["_LOGGER"] = logging.getLogger("test")

    f = _FakeNM(NOW)

    async def run():
        await fn(f, None, "person.oji", "imessage", "echo1", "unknown", "r1", False)
        await fn(f, None, "person.oji", "imessage", "echo2", "unknown", "r2", False)
        # Review A H-2: security deny is NEVER swallowed, even in-floor.
        await fn(
            f, None, "person.oji", "imessage", "duke",
            "safe_word_unauthorized", "deny", False,
        )
        # Review B B1: companion is not an echo-capable channel — never
        # gated regardless of cadence.
        await fn(f, None, "person.oji", "companion", "1", "ack", "c1", True)
        await fn(f, None, "person.oji", "companion", "1", "ack", "c2", True)
        clock._now = NOW + timedelta(seconds=31)
        await fn(f, None, "person.oji", "imessage", "echo3", "unknown", "r3", False)
        # Different channel has its own floor.
        await fn(f, None, "person.oji", "whatsapp", "x", "unknown", "r4", False)

    asyncio.run(run())
    assert f.sent == ["r1", "deny", "c1", "c2", "r3", "r4"]


def test_knob_defaults_present():
    assert "NM_ECHO_GUARD_TTL_S = 600" in NM_SRC
    assert "NM_ECHO_GUARD_BUFFER_LEN = 100" in NM_SRC
    assert "NM_REPLY_MIN_INTERVAL_S = 30.0" in NM_SRC
    assert 'NM_REPLY_RATE_LIMITED_CHANNELS = ("imessage", "whatsapp")' in NM_SRC
    # SAFEWORD-WINDOW-1 fix-up C-LOW-3 (2026-08-14): the exempt tuple
    # grew to include "safe_word_window_rejected" so the "duke > 3h"
    # cap-reject reply cannot be rate-dropped on a fast retry. Assert
    # both members are present (order-independent) rather than pinning
    # the literal tuple string.
    assert "NM_REPLY_RATE_LIMIT_EXEMPT_COMMANDS = (" in NM_SRC
    assert '"safe_word_unauthorized"' in NM_SRC
    assert '"safe_word_window_rejected"' in NM_SRC


@pytest.mark.parametrize("channel", ["whatsapp", "imessage"])
def test_echo_drop_counts_in_inbound_telemetry(channel):
    """Review A M-1 (behavioural since v5.109.20): dropped echoes stay
    visible in inbound totals."""
    import nm_diag_harness as _h

    nm = _h.make_nm()
    nm._record_outbound_text("thanks")
    today0 = nm._inbound_today_count
    ch0 = nm._inbound_by_channel.get(channel, 0)
    _h.run(nm._process_inbound_reply(_h.PERSON, channel, "thanks"))
    assert nm._inbound_today_count == today0 + 1
    assert nm._inbound_by_channel.get(channel) == ch0 + 1
    assert nm._inbound_by_command.get("echo") == 1


def test_counter_surfaced_on_sensor():
    assert "echo_suppressed_count" in NM_SRC
    assert '"echo_suppressed": nm.echo_suppressed_count' in SENSOR_SRC
