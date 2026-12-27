"""v5.109.20: NM-OPTIONS-STALE-UNTIL-RESTART-1 + WhatsApp second-line rate cap.

Card A: ``_wa_sender_option`` reads the LIVE Coordinator Manager entry options
(via ``nm_cycle_a_knob``; the CM update listener flushes its cache), so a save
of ``nm_whatsapp_sender_entry`` reaches the next send without an NM rebuild.

Card B: alerts leaving on a non-default sender line are capped at one per 30 s
and 20 per sliding hour; life-safety and replies are exempt; the main line is
never capped. Over cap = no WhatsApp send, ``_send_whatsapp`` returns False.

Drives the REAL ``_send_whatsapp`` / ``async_notify``. Boundaries are literals.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from nm_diag_harness import Clock, fixed_clock, run
from test_nm_whatsapp_second_line import E, KEY, _send_nm, _wa_payloads
from test_nm_image_delivery import (
    _cfg_all_channels, _immediate_person, _install_db, _install_nm,
    _put_house_awake,
)
from test_notification_manager import _make_hass

from custom_components.universal_room_automation.domain_coordinators import (
    _nm_cycle_a,
    notification_manager as nm_mod,
)
from custom_components.universal_room_automation.domain_coordinators.base import (
    Severity,
)

DOMAIN = "universal_room_automation"


@pytest.fixture(autouse=True)
def _flush_knobs():
    _nm_cycle_a.invalidate_knob_cache()
    yield
    _nm_cycle_a.invalidate_knob_cache()


@pytest.fixture
def clock():
    cl = Clock()
    with fixed_clock(cl):
        yield cl


def _with_cm_entry(hass, options):
    """Add a URA Coordinator Manager entry to the fake registry."""
    cm = SimpleNamespace(
        entry_id="cm", domain=DOMAIN,
        data={"entry_type": "coordinator_manager"}, options=options,
    )
    prev = hass.config_entries.async_entries.side_effect

    def _entries(d=None):
        base = prev(d)
        return base + ([cm] if d in (None, DOMAIN) else [])

    hass.config_entries.async_entries = MagicMock(side_effect=_entries)
    return cm


def _send(nm):
    return run(nm._send_whatsapp("T", "body", "+15550001"))


# ---------------------------------------------------------------------------
# Card A — live read of the sender option
# ---------------------------------------------------------------------------

def test_sender_option_follows_cm_options_without_rebuild():
    nm, hass = _send_nm(option=None)          # startup copy: unset
    cm = _with_cm_entry(hass, {})
    assert _send(nm) is True
    assert "config_entry_id" not in _wa_payloads(hass)[-1]
    # Operator saves the option; the CM update listener flushes the cache.
    cm.options = {KEY: E}
    _nm_cycle_a.invalidate_knob_cache()
    nm._wa_line_sends.clear()
    assert _send(nm) is True
    assert _wa_payloads(hass)[-1]["config_entry_id"] == E
    # Back to "default" -> no key.
    cm.options = {KEY: "default"}
    _nm_cycle_a.invalidate_knob_cache()
    assert _send(nm) is True
    assert "config_entry_id" not in _wa_payloads(hass)[-1]


def test_sender_option_live_value_beats_startup_copy():
    nm, hass = _send_nm(option=E)             # startup copy: second line
    _with_cm_entry(hass, {KEY: "default"})
    assert _send(nm) is True
    assert "config_entry_id" not in _wa_payloads(hass)[-1]


def test_sender_option_falls_back_to_startup_copy_without_cm_key():
    nm, hass = _send_nm(option=E)
    _with_cm_entry(hass, {})                  # CM entry present, key absent
    assert _send(nm) is True
    assert _wa_payloads(hass)[-1]["config_entry_id"] == E


# ---------------------------------------------------------------------------
# Card B — second-line rate cap
# ---------------------------------------------------------------------------

def _advance(clock, s):
    clock.now = clock.now + timedelta(seconds=s)


def test_21st_alert_within_an_hour_is_skipped(clock):
    nm, hass = _send_nm(option=E)
    for _ in range(20):
        assert _send(nm) is True
        _advance(clock, 31)
    assert _send(nm) is False
    assert len(_wa_payloads(hass)) == 20
    assert nm._wa_line_rate_limited == 1


def test_hour_window_slides(clock):
    nm, hass = _send_nm(option=E)
    for _ in range(20):
        assert _send(nm) is True
        _advance(clock, 31)
    # First send was 20*31 = 620 s ago; it leaves the window at 3600 s.
    _advance(clock, 3600 - 620 - 1)
    assert _send(nm) is False
    _advance(clock, 1)
    assert _send(nm) is True


def test_send_within_30s_is_skipped(clock):
    nm, hass = _send_nm(option=E)
    assert _send(nm) is True
    _advance(clock, 29)
    assert _send(nm) is False
    _advance(clock, 1)                         # exactly 30 s after
    assert _send(nm) is True
    assert len(_wa_payloads(hass)) == 2


def _ls(nm):
    return run(nm._send_whatsapp("F", "fire", "+1", life_safety=True))


def test_life_safety_passes_while_ordinary_cap_hit(clock):
    nm, hass = _send_nm(option=E)
    assert _send(nm) is True
    _advance(clock, 10)
    assert _send(nm) is False                  # ordinary cap (30 s gap) hit
    assert _ls(nm) is True                     # LS gap 10 s satisfied
    assert _wa_payloads(hass)[-1]["config_entry_id"] == E


def test_life_safety_min_gap_10s(clock):
    nm, hass = _send_nm(option=E)
    assert _ls(nm) is True
    _advance(clock, 9)
    assert _ls(nm) is False
    _advance(clock, 1)
    assert _ls(nm) is True
    assert nm._wa_line_rate_limited_ls == 1
    assert nm._wa_line_rate_limited == 0


def test_life_safety_61st_in_hour_skipped(clock):
    nm, hass = _send_nm(option=E)
    for _ in range(60):
        assert _ls(nm) is True
        _advance(clock, 10)
    assert _ls(nm) is False
    assert len(_wa_payloads(hass)) == 60
    assert nm.diagnostics_summary[
        "whatsapp_line_rate_limited_life_safety"] == 1


def test_shared_window_ls_sends_count_toward_ordinary_cap(clock):
    """Choice: ONE per-line window of real sends for both classes."""
    nm, hass = _send_nm(option=E)
    for _ in range(20):
        assert _ls(nm) is True
        _advance(clock, 31)
    assert _send(nm) is False                  # 20 LS sends fill the ordinary cap
    assert nm._wa_line_rate_limited == 1
    assert _ls(nm) is True                     # LS still under 60/h


def test_ls_limits_zero_disable(clock, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_WHATSAPP_LINE_LS_MIN_GAP_S", 0)
    monkeypatch.setattr(nm_mod, "NM_WHATSAPP_LINE_LS_MAX_PER_HOUR", 0)
    nm, hass = _send_nm(option=E)
    for _ in range(70):
        assert _ls(nm) is True


def test_reply_on_second_line_exempt(clock):
    nm, hass = _send_nm(option=E)
    assert _send(nm) is True
    assert run(nm._send_whatsapp(
        "URA", "ack", "+1", menu_safe=True, sender_entry=E)) is True
    assert _wa_payloads(hass)[-1]["config_entry_id"] == E


@pytest.mark.parametrize("option", [None, "default"])
def test_default_line_uncapped(clock, option):
    nm, hass = _send_nm(option=option)
    for _ in range(25):
        assert _send(nm) is True
    assert nm._wa_line_rate_limited == 0


def test_fallback_to_main_line_uncapped(clock, stuck):
    from homeassistant.config_entries import ConfigEntryState
    nm, hass = _send_nm(option=E, e_state=ConfigEntryState.NOT_LOADED)
    for _ in range(3):
        assert _send(nm) is True
    assert nm._wa_line_rate_limited == 0


@pytest.fixture
def stuck(monkeypatch):
    from custom_components.universal_room_automation.domain_coordinators import (
        _stuck_signal_nm,
    )
    monkeypatch.setattr(_stuck_signal_nm, "fire_stuck_signal",
                        AsyncMock(return_value=True))


def test_min_gap_zero_disables_gap(clock, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_WHATSAPP_LINE_MIN_GAP_S", 0)
    nm, hass = _send_nm(option=E)
    for _ in range(20):
        assert _send(nm) is True
    assert _send(nm) is False                  # hourly cap still applies


def test_both_zero_disable_cap(clock, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_WHATSAPP_LINE_MIN_GAP_S", 0)
    monkeypatch.setattr(nm_mod, "NM_WHATSAPP_LINE_MAX_PER_HOUR", 0)
    nm, hass = _send_nm(option=E)
    for _ in range(30):
        assert _send(nm) is True


def test_failed_send_not_counted_toward_window(clock):
    nm, hass = _send_nm(option=E)
    hass.services.async_call = AsyncMock(side_effect=RuntimeError("boom"))
    assert _send(nm) is False
    hass.services.async_call = AsyncMock()
    assert _send(nm) is True                   # no gap from the failed one


def test_counter_and_warning_once_per_hour(clock, caplog):
    nm, hass = _send_nm(option=E)
    assert _send(nm) is True
    with caplog.at_level(logging.DEBUG, logger=nm_mod.__name__):
        assert _send(nm) is False
        assert _send(nm) is False
    warns = [r for r in caplog.records
             if r.levelno == logging.WARNING and "rate-capped" in r.message]
    debugs = [r for r in caplog.records
              if r.levelno == logging.DEBUG and "rate cap" in r.message]
    assert len(warns) == 1 and len(debugs) == 2
    assert nm._wa_line_rate_limited == 2
    assert nm.diagnostics_summary["whatsapp_line_rate_limited"] == 2
    caplog.clear()
    _advance(clock, 3600)
    assert _send(nm) is True
    assert _send(nm) is False
    assert len([r for r in caplog.records
                if r.levelno == logging.WARNING
                and "rate-capped" in r.message]) == 1


# ---------------------------------------------------------------------------
# Caller wire-in: async_notify threads life_safety
# ---------------------------------------------------------------------------

async def _notify(severity, hazard):
    hass = _make_hass()
    _put_house_awake(hass)
    nm = _install_nm(hass, _cfg_all_channels(persons=[_immediate_person()]))
    _install_db(hass)
    nm._send_whatsapp = AsyncMock(return_value=True)
    await nm.async_notify("safety", severity, "Alert", "msg",
                          hazard_type=hazard, location="kitchen")
    nm._send_whatsapp.assert_awaited()
    return nm._send_whatsapp.await_args.kwargs.get("life_safety")


@pytest.mark.asyncio
async def test_async_notify_high_life_safety_is_exempt():
    assert await _notify(Severity.HIGH, "smoke") is True


@pytest.mark.asyncio
async def test_async_notify_non_life_safety_is_capped():
    assert await _notify(Severity.HIGH, "indoor_humidity") is False


@pytest.mark.asyncio
async def test_async_notify_low_severity_life_safety_hazard_is_capped():
    assert await _notify(Severity.MEDIUM, "water_leak") is False


# ---------------------------------------------------------------------------
# Caller wire-in: life-safety repeat paths and the LS floor / all-clear
# ---------------------------------------------------------------------------

def test_ls_floor_send_on_channel_uses_ls_limits(clock):
    nm, hass = _send_nm(option=E)
    assert _send(nm) is True
    _advance(clock, 10)                        # ordinary gap hit, LS gap met
    cfg = {"nm_person_whatsapp_phone": "+15550001"}
    assert run(nm._send_on_channel(
        "whatsapp", cfg, "Smoke", "m", "m", Severity.CRITICAL,
        snapshot_url=None, snapshot_path=None, companion_actions=None,
    )) is True
    assert _wa_payloads(hass)[-1]["config_entry_id"] == E


def test_ls_all_clear_text_uses_ls_limits(clock):
    nm, hass = _send_nm(option=E)
    assert _send(nm) is True
    _advance(clock, 10)                        # ordinary gap hit, LS gap met
    cfg = {"nm_person_whatsapp_phone": "+15550001"}
    assert run(nm._ls_send_text(cfg, {"whatsapp"}, "All clear", "x")) == [
        "whatsapp"]
    assert len(_wa_payloads(hass)) == 2


# ---------------------------------------------------------------------------
# Review B fixes: per-recipient gap (B-1), reserve-before-await (B-2)
# ---------------------------------------------------------------------------

PA, PB = "+15550101", "+15550202"


def _two_person_nm():
    from test_nm_image_delivery import _immediate_person
    nm, hass = _send_nm(option=E)
    a = _immediate_person("person.a")
    a["nm_person_whatsapp_phone"] = PA
    b = _immediate_person("person.b")
    b["nm_person_whatsapp_phone"] = PB
    nm._config["nm_persons"] = [a, b]
    hass.data[DOMAIN]["coordinator_manager"] = SimpleNamespace(
        house_state="home_day")
    _install_db(hass)
    nm._migrate_legacy_severity_to_matrix()
    return nm, hass


def _wa_numbers(hass):
    return [c_.args[2]["number"]
            for c_ in hass.services.async_call.await_args_list
            if c_.args[0] == "wa_bridge" and c_.args[1] == "send_message"]


@pytest.mark.parametrize("sev,hazard", [
    (Severity.HIGH, "indoor_humidity"), (Severity.CRITICAL, "smoke")])
def test_one_alert_reaches_every_whatsapp_person(clock, sev, hazard):
    nm, hass = _two_person_nm()
    run(nm.async_notify("safety", sev, "Alert", "msg",
                        hazard_type=hazard, location="kitchen"))
    assert sorted(_wa_numbers(hass)) == [PA, PB]


def test_gap_is_per_recipient_ordinary(clock):
    nm, hass = _send_nm(option=E)
    assert run(nm._send_whatsapp("T", "b", PA)) is True
    assert run(nm._send_whatsapp("T", "b", PB)) is True
    _advance(clock, 5)
    assert run(nm._send_whatsapp("T", "b", PA)) is False
    assert _wa_numbers(hass) == [PA, PB]


def test_gap_is_per_recipient_life_safety(clock):
    nm, hass = _send_nm(option=E)
    ls = lambda ph: run(nm._send_whatsapp("F", "f", ph, life_safety=True))  # noqa: E731
    assert ls(PA) is True and ls(PB) is True
    _advance(clock, 5)
    assert ls(PA) is False
    _advance(clock, 5)
    assert ls(PA) is True


def test_hourly_cap_counts_all_recipients(clock):
    nm, hass = _send_nm(option=E)
    for i in range(20):
        assert run(nm._send_whatsapp("T", "b", f"+1555{i:04d}")) is True
    assert run(nm._send_whatsapp("T", "b", "+15559999")) is False


def test_concurrent_sends_reserve_before_await(clock):
    import asyncio
    nm, hass = _send_nm(option=E)

    async def _slow(*a, **k):
        await asyncio.sleep(0.01)

    hass.services.async_call = AsyncMock(side_effect=_slow)

    async def _both():
        return await asyncio.gather(
            nm._send_whatsapp("T", "b", PA), nm._send_whatsapp("T", "b", PA))

    assert sorted(run(_both())) == [False, True]
    assert hass.services.async_call.await_count == 1


def test_failed_send_releases_slot(clock):
    nm, hass = _send_nm(option=E)
    hass.services.async_call = AsyncMock(side_effect=RuntimeError("boom"))
    assert _send(nm) is False
    assert len(nm._wa_line_sends[E]) == 0
    hass.services.async_call = AsyncMock()
    assert _send(nm) is True                   # gap not held by the failure


def test_sender_rejected_fallback_releases_slot(clock, stuck):
    from homeassistant.exceptions import ServiceValidationError
    nm, hass = _send_nm(option=E)
    hass.services.async_call = AsyncMock(
        side_effect=[ServiceValidationError("gone"), None])
    assert _send(nm) is True                   # went out on the main line
    assert "config_entry_id" not in _wa_payloads(hass)[-1]
    assert len(nm._wa_line_sends[E]) == 0
    hass.services.async_call = AsyncMock()
    assert _send(nm) is True
    assert _wa_payloads(hass)[-1]["config_entry_id"] == E


def test_reply_counts_toward_hourly_window(clock):
    nm, hass = _send_nm(option=E)
    for i in range(20):
        assert run(nm._send_whatsapp(
            "URA", "ack", f"+1555{i:04d}", menu_safe=True, sender_entry=E))
    assert run(nm._send_whatsapp("T", "b", "+15559999")) is False


def test_warning_prints_only_active_limits(clock, caplog, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_WHATSAPP_LINE_MIN_GAP_S", 0)
    monkeypatch.setattr(nm_mod, "NM_WHATSAPP_LINE_MAX_PER_HOUR", 1)
    nm, hass = _send_nm(option=E)
    assert _send(nm) is True
    with caplog.at_level(logging.WARNING, logger=nm_mod.__name__):
        assert _send(nm) is False
    msg = [r.getMessage() for r in caplog.records if "rate-capped" in r.message][0]
    assert "<=1 per hour" in msg and "per 0s" not in msg


def test_concurrent_sends_reserve_hourly_slot(clock, monkeypatch):
    import asyncio
    monkeypatch.setattr(nm_mod, "NM_WHATSAPP_LINE_MAX_PER_HOUR", 1)
    nm, hass = _send_nm(option=E)

    async def _slow(*a, **k):
        await asyncio.sleep(0.01)

    hass.services.async_call = AsyncMock(side_effect=_slow)

    async def _both():
        return await asyncio.gather(
            nm._send_whatsapp("T", "b", PA), nm._send_whatsapp("T", "b", PB))

    assert sorted(run(_both())) == [False, True]
    assert hass.services.async_call.await_count == 1
