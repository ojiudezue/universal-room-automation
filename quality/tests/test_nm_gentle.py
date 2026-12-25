"""NM-REPEAT-SCHEDULE-GENTLE-1: the gentle life-safety repeat schedule.

Plan: docs/planning/PLANNING_nm_repeat_schedule_gentle.md (rev 2) + the
operator answers of 2026-12-25 (section 11). Oracles are literals derived
from the plan text (offsets 300 / 900 / 1800 s, tail 21600 s; intruder 120 /
600 s; slack 5 s), never from the constants under test.

Rig: a real NotificationManager over a real sqlite DB (the golden-trace rig),
every send site spied with its target, a controllable clock, and a manual
timer queue (``run_for`` fires the live repeat timer in time order).
"""
from __future__ import annotations

import sqlite3
from datetime import timedelta

import pytest
import pytest_asyncio

from test_safety_nm_refire import (  # noqa: F401  (clock is a fixture)
    T0,
    clock,
    nm_mod,
)
import test_nm_gentle_kill_switch_golden as gk

AlertState = nm_mod.AlertState
CH4 = ("pushover", "companion", "whatsapp", "imessage")


def _p(pid, **over):
    base = {
        nm_mod.CONF_NM_PERSON_ENTITY: pid,
        nm_mod.CONF_NM_PERSON_PUSHOVER_KEY: f"pk-{pid}",
        nm_mod.CONF_NM_PERSON_COMPANION_SERVICE: f"notify.mobile_app_{pid}",
        nm_mod.CONF_NM_PERSON_WHATSAPP_PHONE: f"+1555{pid}",
        nm_mod.CONF_NM_PERSON_IMESSAGE_HANDLE: f"{pid}@example.com",
    }
    base.update(over)
    return base


class R(gk.G):
    """The golden rig plus: timestamped sends with targets, per-person
    routing, anomaly spy."""

    def __init__(self, monkeypatch, clock, db, persons=None, route=None):
        self.sends: list[tuple] = []
        self.tts: list[tuple] = []
        self.anoms: list[str] = []
        super().__init__(monkeypatch, clock, db, [])
        persons = persons or [_p("p")]
        monkeypatch.setattr(self.nm, "persons", lambda *a, **k: persons)
        if route is not None:
            monkeypatch.setattr(self.nm, "_route_for_recipient", route)
        self._t0 = T0

        def _spy(ch):
            async def _s(title, message, *a, **k):
                if ch in ("pushover", "companion"):
                    target = a[1] if len(a) > 1 else k.get("service_name") or k.get("user_key")
                else:
                    target = a[0] if a else None
                self.sends.append((self.t(), ch, title, message, target))
                return True
            return _s

        for name, ch in (
            ("_send_pushover", "pushover"), ("_send_companion", "companion"),
            ("_send_whatsapp", "whatsapp"), ("_send_imessage", "imessage"),
        ):
            monkeypatch.setattr(self.nm, name, _spy(ch))

        async def _tts(title, message):
            self.tts.append((self.t(), title))

        monkeypatch.setattr(self.nm, "_send_tts", _tts)
        real_anom = self.nm._ls_fire_anomaly

        async def _anom(kind, *a, **k):
            self.anoms.append(kind)
            return await real_anom(kind, *a, **k)

        monkeypatch.setattr(self.nm, "_ls_fire_anomaly", _anom)

    def t(self):
        return int(round((self.clock.now - self._t0).total_seconds()))

    def page_times(self, after=1):
        return sorted({s[0] for s in self.sends if s[0] >= after})

    def chans_at(self, t, target=None):
        return sorted({
            s[1] for s in self.sends
            if s[0] == t and (target is None or s[4] == target)
        })

    def live_delay(self):
        rec = self.live_repeat()
        return None if rec is None else float(rec["delay"])

    async def fire(self):
        """Fire the live repeat timer now (clock advanced to its due)."""
        rec = self.live_repeat()
        rec["cancelled"] = True
        self.clock.advance(float(rec["delay"]))
        await self.nm._repeat_alert()
        await self.db._write_queue.join()

    async def run_until(self, t_abs):
        """Fire every repeat timer due at or before T0 + t_abs."""
        while True:
            rec = self.live_repeat()
            if rec is None:
                return
            if self.t() + float(rec["delay"]) > t_abs:
                return
            await self.fire()


def _rows(db, where="1=1"):
    conn = sqlite3.connect(db.db_file)
    conn.row_factory = sqlite3.Row
    out = [dict(r) for r in conn.execute(
        f"SELECT * FROM notification_log WHERE {where} ORDER BY id"
    )]
    conn.close()
    return out


@pytest_asyncio.fixture
async def env(monkeypatch, clock, tmp_path):
    db = await gk._real_db(tmp_path)
    made = []

    def mk(**kw):
        r = R(monkeypatch, clock, db, **kw)
        made.append(r)
        return r

    yield mk, db
    from test_imsg_audit_fix_1 import _drain
    await _drain(db)


def _route_map(table):
    """route(pid, hazard, sev) -> channels from {(pid, hazard): set}."""
    def _r(pid, hz, *_a, **_k):
        return set(table.get((pid, str(hz or "").lower()), set()))
    return _r


# ---------------------------------------------------------------------------
# D1: schedule, due times, progress
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_nm_gentle_smoke_offsets_then_tail(env, clock):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    assert r.chans_at(0) == sorted(CH4)  # first alert: every routed channel
    await r.run_until(50000)
    assert r.page_times() == [300, 900, 1800, 23400, 45000]
    assert r.chans_at(300) == ["companion"]
    assert r.chans_at(900) == ["companion"]
    assert r.chans_at(1800) == ["companion", "imessage", "whatsapp"]
    assert r.chans_at(23400) == ["companion"]
    assert r.chans_at(45000) == ["companion"]
    rows = _rows(db, "route_reason='repeat'")
    assert [x["matrix_branch"] for x in rows] == [
        "ls_idx_0", "ls_idx_1", "ls_idx_2", "ls_idx_3", "ls_idx_4"]
    assert all(x["acknowledged"] == 1 and x["message"] == "[audit]" for x in rows)
    assert rows[2]["channel"] == "companion,imessage,whatsapp"
    assert r.nm._repeat_phase() == "ls_tail_3"


@pytest.mark.asyncio
@pytest.mark.parametrize("multi", [True, False])
async def test_nm_gentle_early_fire_no_double(env, clock, monkeypatch, multi):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", multi)
    r = mk()
    await r.page("smoke", "Kitchen")
    rec = r.live_repeat()
    assert float(rec["delay"]) == 300
    rec["cancelled"] = True
    clock.advance(296)  # timer 4 s early
    await r.nm._repeat_alert()
    await db._write_queue.join()
    assert r.page_times() == [296]
    assert r.live_delay() == 604  # T0+900, not T0+296+300
    # A stray fire at the original due time pages nothing more.
    r.live_repeat()["cancelled"] = True
    clock.advance(4)
    await r.nm._repeat_alert()
    await db._write_queue.join()
    assert r.page_times() == [296]
    assert r.live_delay() == 600


@pytest.mark.asyncio
@pytest.mark.parametrize("multi", [True, False])
async def test_nm_gentle_restart_served_offset_not_repeated(env, clock, monkeypatch, multi):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", multi)
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(420)
    assert r.page_times() == [300]
    clock.advance(120)  # restart at +7 min
    r2 = mk()
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    await r2.run_until(1000)
    assert r2.page_times() == [900]
    assert r2.chans_at(900) == ["companion"]


@pytest.mark.asyncio
async def test_nm_gentle_restart_missed_offsets_collapse(env, clock):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    for rec in r.timers:
        rec["cancelled"] = True  # HA down from +0 s
    clock.advance(49 * 60)
    r2 = mk()
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    await r2.run_until(30000)
    # One page at boot with escalation, next at t0 + 1800 + 21600.
    assert r2.page_times() == [2941, 23400]
    assert r2.chans_at(2941) == ["companion", "imessage", "whatsapp"]
    assert [x["matrix_branch"] for x in _rows(db, "route_reason='repeat'")] == [
        "ls_idx_2", "ls_idx_3"]


@pytest.mark.asyncio
async def test_nm_gentle_reraise_keeps_first_ts(env, clock):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(1000)  # +5 and +15 served
    for rec in r.timers:
        rec["cancelled"] = True
    clock.advance(1200 - r.t())  # same key re-raised at +20 min
    await r.page("smoke", "Kitchen")
    assert r.nm._active_alert_data["created_at"] == T0.isoformat()
    # Next page at +30 min (fix), not +25 (re-anchored).
    assert r.live_delay() == 600
    assert r.nm._repeat_phase() == "ls_offset_2"


@pytest.mark.asyncio
async def test_nm_gentle_load_slot_uses_first_ts(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await r.page("water_leak", "Laundry")
    clock.advance(60)
    await r.page("water_leak", "Laundry")  # second unacked row, same key
    clock.advance(120)
    await r.page("smoke", "Kitchen")
    assert r.nm._active_alert_data["hazard_type"] == "smoke"
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    # The leak is promoted to the slot with its FIRST row as start.
    assert r.nm._active_alert_data["hazard_type"] == "water_leak"
    assert r.nm._active_alert_data["created_at"].startswith("2026-06-15T12:00:00")


@pytest.mark.asyncio
async def test_nm_gentle_single_slot_recovery_first_ts(env, clock, monkeypatch):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", False)
    r = mk()
    await r.page("water_leak", "Laundry")
    clock.advance(60)
    await r.page("water_leak", "Laundry")
    for rec in r.timers:
        rec["cancelled"] = True
    clock.advance(60)
    r2 = mk()
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    assert r2.nm._active_alert_data["created_at"].startswith("2026-06-15T12:00:00")
    assert r2.live_delay() == 180  # T0+300, not T0+60+300


@pytest.mark.asyncio
async def test_nm_gentle_absolute_due_no_drift(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    real = r.nm._send_companion

    async def _slow(*a, **k):
        clock.advance(20)  # a send that takes 20 s
        return await real(*a, **k)

    await r.page("smoke", "Kitchen")
    monkeypatch.setattr(r.nm, "_send_companion", _slow)
    await r.fire()
    assert r.t() == 320
    assert r.live_delay() == 580  # due T0+900 absolute


@pytest.mark.asyncio
async def test_nm_gentle_progress_db_error_fails_toward_paging(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(400)
    clock.advance(20)
    r2 = mk()

    async def _boom():
        raise sqlite3.OperationalError("locked")

    monkeypatch.setattr(db, "get_ls_repeat_progress", _boom)
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    await r2.run_until(1000)
    # Unknown progress: the past offset pages once more (collapsed), never
    # "nothing served"; then the schedule continues.
    assert r2.page_times() == [321, 900]
    assert "nm.ls_progress_unreadable" in r2.anoms


@pytest.mark.asyncio
async def test_get_ls_repeat_progress_dao_contract(env, clock):
    """DAO: newest served index per normalised key, only pre-acked repeat
    audit rows (a non-repeat or unacked row never counts)."""
    mk, db = env
    assert await db.get_ls_repeat_progress() == {}
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(1000)
    prog = await db.get_ls_repeat_progress()
    assert list(prog) == [("safety", "smoke", "kitchen")] or list(prog) == [
        ("safety", "smoke", "Kitchen")]
    assert next(iter(prog.values()))["idx"] == 1


# ---------------------------------------------------------------------------
# D2: rounds, per-recipient rules, silent rounds
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_nm_gentle_union_of_due_times(env, clock):
    mk, db = env
    r = mk()
    await r.page("water_leak", "Laundry")
    clock.advance(180)
    await r.page("smoke", "Kitchen")
    await r.run_until(300)
    # Leak due, smoke (the slot) not: the headline is the DUE alarm and the
    # not-due slot is only a line (never recorded as paged: all-clear input).
    assert {s[2] for s in r.sends if s[0] == 300} == {"water_leak Laundry"}
    assert "Smoke" in [s for s in r.sends if s[0] == 300][0][3]
    assert set(r.nm._ls_paged_this_boot) == {("safety", "water_leak", "Laundry")} or (
        r.nm._ls_paged_this_boot.get(("safety", "smoke", "kitchen")) is None
        and r.nm._ls_paged_this_boot.get(("safety", "smoke", "Kitchen")) is None)
    await r.run_until(2100)
    assert r.page_times(after=181) == [300, 480, 900, 1080, 1800, 1980]
    esc = [t for t in r.page_times(after=181) if "whatsapp" in r.chans_at(t)]
    assert esc == [1800, 1980]


@pytest.mark.asyncio
async def test_nm_gentle_per_recipient_due_filter(env, clock):
    mk, db = env
    route = _route_map({
        ("p1", "water_leak"): set(CH4), ("p2", "smoke"): set(CH4),
    })
    r = mk(persons=[_p("p1"), _p("p2")], route=route)
    await r.page("water_leak", "Laundry")
    clock.advance(180)
    await r.page("smoke", "Kitchen")
    await r.run_until(300)
    at = [s for s in r.sends if s[0] == 300]
    assert [(s[1], s[4]) for s in at] == [("companion", "notify.mobile_app_p1")]
    await r.run_until(480)
    at = [s for s in r.sends if s[0] == 480]
    assert [(s[1], s[4]) for s in at] == [("companion", "notify.mobile_app_p2")]
    # The leak (routed to p1 only, not due at 480) is not "unrouted".
    assert "nm.ls_alarm_unrouted" not in r.anoms


async def _intruder_summary_only(r, clock):
    r.nm._summary_timer_ids = {"p"}
    await r.page("intruder", "Front door", coord="security")
    await r.run_until(700)
    assert r.page_times() == [120, 600]
    assert r.nm._repeat_phase() == "summary_only"


@pytest.mark.asyncio
async def test_nm_gentle_summary_only_never_headline(env, clock):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    clock.advance(700 - r.t())
    await r.page("smoke", "Kitchen")
    await r.run_until(1000)
    rnd = [s for s in r.sends if s[0] == 1000]
    assert rnd and all(s[2] == "smoke Kitchen" for s in rnd)
    assert "Intruder" in rnd[0][3] or "intruder" in rnd[0][3]


@pytest.mark.asyncio
async def test_nm_gentle_silent_round_no_send_no_episode(env, clock):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    eps_before = await db.get_unacked_critical_episodes()
    n = len(r.sends)
    assert r.live_delay() == 21600 - (r.t() - 600)
    await r.fire()
    assert len(r.sends) == n and r.tts == []
    silent = _rows(db, "route_reason='repeat_summary_only'")
    assert len(silent) == 1 and silent[0]["acknowledged"] == 1
    assert silent[0]["message"] == "[audit]"
    assert await db.get_unacked_critical_episodes() == eps_before
    assert r.nm.alert_state == AlertState.REPEATING


@pytest.mark.asyncio
async def test_nm_gentle_silent_round_no_unrouted_notice(env, clock):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    await r.fire()
    assert "nm.ls_alarm_unrouted" not in r.anoms
    assert not [s for s in r.sends if "reaches nobody" in (s[3] or "")]


@pytest.mark.asyncio
async def test_nm_gentle_clear_leaves_intruder_silent(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    clock.advance(800 - r.t())
    await r.page("smoke", "Kitchen")
    await r.run_until(1100)
    assert 1100 in r.page_times()
    monkeypatch.setattr(
        r.nm, "_ls_verdict",
        lambda s, e: ("cleared", "t") if e.get("hazard_type") == "smoke"
        else ("unknown", "t"),
    )
    n = len(r.sends)
    await r.fire()
    clear = r.sends[n:]
    assert clear and all(s[2] == "All clear" for s in clear)
    assert r.nm.alert_state == AlertState.REPEATING
    n = len(r.sends)
    await r.fire()  # intruder only: silent
    assert len(r.sends) == n


@pytest.mark.asyncio
async def test_nm_gentle_ack_promotes_soonest_due(env, clock):
    mk, db = env
    r = mk()
    await r.page("water_leak", "Laundry")
    clock.advance(120)
    await r.page("smoke", "Kitchen")  # smoke takes the slot
    assert r.nm._active_alert_data["hazard_type"] == "smoke"
    await r.run_until(600)
    assert r.page_times(after=121) == [300, 420]
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    assert r.nm._active_alert_data["hazard_type"] == "water_leak"
    # Leak (t0 = 0, idx 0 served) next due at +15 min = T0+900.
    assert r.t() + r.live_delay() == 900


# ---------------------------------------------------------------------------
# D3: channels
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("multi", [True, False])
async def test_nm_gentle_repeat_push_only(env, clock, monkeypatch, multi):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", multi)
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(1000)
    assert r.chans_at(300) == ["companion"]
    assert r.chans_at(900) == ["companion"]
    rows = _rows(db, "route_reason='repeat'")
    assert [x["channel"] for x in rows] == ["companion", "companion"]


@pytest.mark.asyncio
async def test_nm_gentle_escalation_once_per_recipient(env, clock):
    mk, db = env
    r = mk()
    await r.page("water_leak", "Laundry")
    clock.advance(2)
    await r.page("smoke", "Kitchen")
    await r.run_until(1900)
    assert r.chans_at(1800) == ["companion", "imessage", "whatsapp"]
    assert len([s for s in r.sends if s[1] == "whatsapp" and s[0] >= 3]) == 1
    assert len([s for s in r.sends if s[1] == "imessage" and s[0] >= 3]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("routed,expected", [
    ({"pushover", "whatsapp", "imessage"}, ["pushover"]),
    ({"whatsapp", "imessage"}, ["imessage", "whatsapp"]),
    ({"companion"}, ["companion"]),
])
async def test_nm_gentle_push_fallback_chain(env, clock, routed, expected):
    mk, db = env
    r = mk(route=lambda *a, **k: set(routed))
    await r.page("smoke", "Kitchen")
    await r.run_until(300)
    assert r.chans_at(300) == expected


@pytest.mark.asyncio
async def test_nm_gentle_all_clear_union_channels(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(23400)
    assert r.chans_at(1800) == ["companion", "imessage", "whatsapp"]
    assert r.chans_at(23400) == ["companion"]  # last round: push only
    monkeypatch.setattr(r.nm, "_ls_verdict", lambda s, e: ("cleared", "t"))
    n = len(r.sends)
    await r.fire()
    clear = r.sends[n:]
    assert sorted(s[1] for s in clear) == ["companion", "imessage", "whatsapp"]
    assert all(s[2] == "All clear" for s in clear)


@pytest.mark.asyncio
async def test_nm_gentle_first_alert_unchanged(env, clock):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    assert sorted(s[1] for s in r.sends) == sorted(CH4)
    assert r.live_delay() == 300


@pytest.mark.asyncio
async def test_nm_gentle_owner_fallback_push_only(real_schema_db, monkeypatch):
    from conftest_db import real_schema_db as _f  # noqa: F401
    from nm_cycle1_harness import OJI, OWNER_UID, Severity, build, live_cfg, notify
    from custom_components.universal_room_automation.const import CONF_NM_PERSONS
    import test_notification_manager as _tnm
    from datetime import datetime
    cur = [datetime(2026, 6, 15, 12, 0, 0)]
    for m in {id(x): x for x in (
        _tnm.NotificationManager.__init__.__globals__.get("dt_util"),
    ) if x is not None}.values():
        monkeypatch.setattr(m, "utcnow", lambda: cur[0], raising=False)
        monkeypatch.setattr(m, "as_local", lambda dt: dt, raising=False)
    cfg = live_cfg([])
    cfg[CONF_NM_PERSONS] = []
    nm, db, sends = build(real_schema_db, cfg,
                          owner=(OWNER_UID, OJI, "notify.mobile_app_oji_phone"))
    monkeypatch.setattr(nm_mod, "async_call_later", lambda *a, **k: (lambda: None))
    monkeypatch.setattr(nm_mod, "async_dispatcher_send", lambda *a, **k: None)
    await notify(nm, "smoke", Severity.CRITICAL, "smoke")
    assert OJI in nm._ls_owner_fallback_ids
    sends.calls.clear()
    await nm._repeat_alert()  # +0 s: nothing due -> no send
    assert sends.calls == []
    cur[0] = cur[0] + timedelta(seconds=300)
    await nm._repeat_alert()
    assert sorted({c[0] for c in sends.calls}) == ["companion"]
    assert [c[1][3] for c in sends.for_channel("companion")] == [
        "notify.mobile_app_oji_phone"]


# ---------------------------------------------------------------------------
# Speech (operator Q1): first alert only, never on repeats
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_nm_gentle_speech_first_alert_only(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    real_gate = r.nm._gate_channels_for_notify
    monkeypatch.setattr(
        r.nm, "_gate_channels_for_notify",
        lambda *a, **k: {**real_gate(*a, **k), "tts": True},
    )
    monkeypatch.setattr(r.nm, "_channel_ready", lambda ch, *a, **k: ch == "tts")
    await r.page("smoke", "Kitchen")
    first = list(r.tts)
    await r.run_until(1900)
    assert [t for t, _ in r.tts if t > 0] == []
    assert first == [(0, "smoke Kitchen")]


@pytest.mark.asyncio
async def test_nm_gentle_speech_knob_escalation_speaks_once(env, clock, monkeypatch):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_REPEAT_SPEECH_ON", "escalation")
    r = mk()
    real_gate = r.nm._gate_channels_for_notify
    monkeypatch.setattr(
        r.nm, "_gate_channels_for_notify",
        lambda *a, **k: {**real_gate(*a, **k), "tts": True},
    )
    monkeypatch.setattr(r.nm, "_channel_ready", lambda ch, *a, **k: ch == "tts")
    await r.page("smoke", "Kitchen")
    await r.run_until(1900)
    assert [t for t, _ in r.tts if t > 0] == [1800]


# ---------------------------------------------------------------------------
# D4: summary line
# ---------------------------------------------------------------------------


def _digest_spy(r, monkeypatch):
    out = []

    async def _deliver(pid, cfg, msg):
        out.append((pid, msg))
        return True

    monkeypatch.setattr(r.nm, "_deliver_digest", _deliver)
    return out


@pytest.mark.asyncio
async def test_nm_gentle_summary_line_digest_and_held(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    line = await r.nm._ls_unacked_summary_lines("p")
    assert line.startswith("Still unacknowledged: ")
    assert "Front door" in line and "safe word" in line
    out = _digest_spy(r, monkeypatch)
    cfg = gk._person() | {nm_mod.CONF_NM_PERSON_ENTITY: "p",
                          nm_mod.CONF_NM_PERSON_DELIVERY_PREF: "digest"}
    key = ("security", "intruder", "Front door")
    assert not any(k[1] == "intruder" for k in r.nm._ls_summary_rendered_at)
    await r.nm._fire_digest("p", cfg)
    assert out and out[-1][1].startswith("Still unacknowledged: ")
    assert "URA Daily Summary" in out[-1][1]  # digest body, line on top
    assert any(k[1] == "intruder" for k in r.nm._ls_summary_rendered_at), key


@pytest.mark.asyncio
async def test_nm_gentle_held_summary_line_before_early_return(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    out = _digest_spy(r, monkeypatch)
    cfg = gk._person() | {nm_mod.CONF_NM_PERSON_ENTITY: "p"}
    # Nothing held for p: the held summary still sends the line alone.
    line = await r.nm._ls_unacked_summary_lines("p")
    await r.nm._fire_held_summary("p", cfg, db, ls_line=line)
    assert [m for _p2, m in out] == [line]
    assert any(k[1] == "intruder" for k in r.nm._ls_summary_rendered_at)


@pytest.mark.asyncio
async def test_nm_gentle_summary_line_cleared_on_ack(env, clock):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    assert await r.nm._ls_unacked_summary_lines("p")
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    assert await r.nm._ls_unacked_summary_lines("p") == ""


@pytest.mark.asyncio
async def test_nm_gentle_summary_line_routed_only(env, clock):
    mk, db = env
    route = _route_map({("p1", "intruder"): set(CH4)})
    r = mk(persons=[_p("p1"), _p("p2")], route=route)
    r.nm._summary_timer_ids = {"p1", "p2"}
    await r.page("intruder", "Front door", coord="security")
    assert (await r.nm._ls_unacked_summary_lines("p1")).startswith(
        "Still unacknowledged: ")
    assert await r.nm._ls_unacked_summary_lines("p2") == ""


@pytest.mark.asyncio
async def test_nm_gentle_summary_line_db_error(env, clock, monkeypatch):
    mk, db = env
    r = mk()

    async def _none():
        return None

    monkeypatch.setattr(db, "get_unacked_critical_episodes", _none)
    assert await r.nm._ls_unacked_summary_lines("p") == (
        "Alarm status unavailable; check the URA app.")


@pytest.mark.asyncio
async def test_nm_gentle_summary_empty_case_unchanged(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    out = _digest_spy(r, monkeypatch)
    cfg = gk._person() | {nm_mod.CONF_NM_PERSON_ENTITY: "p"}
    await r.nm._fire_digest("p", cfg)
    on = list(out)
    out.clear()
    monkeypatch.setattr(nm_mod, "NM_REPEAT_GENTLE_ENABLED", False)
    await r.nm._fire_digest("p", cfg)
    assert on == out


@pytest.mark.asyncio
async def test_nm_gentle_no_summary_timer_falls_back_to_tail(env, clock):
    mk, db = env
    r = mk()
    r.nm._summary_timer_ids = set()  # nobody has a summary timer
    await r.page("intruder", "Front door", coord="security")
    await r.run_until(30000)
    assert r.page_times() == [120, 600, 22200]
    assert r.nm._repeat_phase() == "ls_tail_2"


@pytest.mark.asyncio
async def test_nm_gentle_summary_recipient_not_routed_falls_back_to_tail(env, clock):
    """Second cause: the only person with a summary timer is not routed for
    the intruder alarm (e.g. a life-safety-only recipient set)."""
    mk, db = env
    route = _route_map({("p1", "intruder"): set(CH4)})
    r = mk(persons=[_p("p1"), _p("p2")], route=route)
    r.nm._summary_timer_ids = {"p2"}
    await r.page("intruder", "Front door", coord="security")
    await r.run_until(30000)
    assert r.page_times() == [120, 600, 22200]


@pytest.mark.asyncio
async def test_nm_gentle_summary_timer_ids_follow_setup(env, clock, monkeypatch):
    """_summary_timer_ids holds only persons whose timer was actually armed
    (a bad time string warns and is skipped)."""
    mk, db = env
    r = mk(persons=[
        _p("p1", **{nm_mod.CONF_NM_PERSON_DELIVERY_PREF: "digest",
                    nm_mod.CONF_NM_PERSON_DIGEST_MORNING: "08:00"}),
        _p("p2", **{nm_mod.CONF_NM_PERSON_DELIVERY_PREF: "digest",
                    nm_mod.CONF_NM_PERSON_DIGEST_MORNING: "not-a-time"}),
    ])
    monkeypatch.setattr(nm_mod, "async_track_time_change",
                        lambda *a, **k: (lambda: None))
    r.nm._setup_digest_timers()
    assert "p1" in r.nm._summary_timer_ids
    assert "p2" not in r.nm._summary_timer_ids


@pytest.mark.asyncio
async def test_nm_gentle_summary_line_tripwire(env, clock):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    for _ in range(6):  # > 25 h of silent rounds, no summary rendered
        await r.fire()
    assert "nm.ls_summary_line_missing" in r.anoms


@pytest.mark.asyncio
async def test_nm_gentle_summary_line_tripwire_quiet_when_rendered(env, clock):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    for _ in range(6):
        r.nm._ls_mark_summary_rendered("p")
        await r.fire()
    assert "nm.ls_summary_line_missing" not in r.anoms


# ---------------------------------------------------------------------------
# D5: panel lease, post-ack, recovery bound
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("ttl_min", [1, 240])
async def test_nm_gentle_panel_lease_spans_tail(env, clock, monkeypatch, ttl_min):
    mk, db = env
    r = mk()
    monkeypatch.setattr(r.nm, "_panel_ttl_s", lambda: ttl_min * 60.0)
    await r.page("smoke", "Kitchen")
    await r.run_until(1800)
    renew = [x for x in r.timers if getattr(x["cb"], "__name__", "")
             == "_ls_panel_renew_fire" and not x["cancelled"]]
    assert renew and float(renew[-1]["delay"]) == ttl_min * 30.0
    # Through the 6 h tail: each renew re-arms; the panel holds the lease.
    before = len(r.trace)
    for _ in range(3):
        rec = [x for x in r.timers if getattr(x["cb"], "__name__", "")
               == "_ls_panel_renew_fire" and not x["cancelled"]][-1]
        rec["cancelled"] = True
        clock.advance(float(rec["delay"]))
        await r.nm._ls_panel_renew_fire()
    panels = [t for t in r.trace[before:] if t[0] == "panel"]
    assert panels == [["panel", "safety", "smoke", "Kitchen"]] * 3


@pytest.mark.asyncio
async def test_nm_gentle_post_ack_stays_quiet(env, clock, monkeypatch):
    """Operator Q3: acknowledged + still present = no re-page until it
    clears and comes back (a new episode)."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen", coord="safety")
    await r.nm.async_acknowledge()
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: True)
    clock.advance(3600)  # re-evaluate runs after the cooldown
    n = len(r.sends)
    await r.nm._re_evaluate_hazard()
    assert len(r.sends) == n
    assert r.nm.alert_state == AlertState.IDLE
    # A new raise after it cleared is a new episode: pages again.
    clock.advance(600)
    await r.page("smoke", "Kitchen")
    assert len(r.sends) > n


@pytest.mark.asyncio
async def test_nm_gentle_post_ack_repage_knob_restores_repage(env, clock, monkeypatch):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_LS_POST_ACK_REPAGE", True)
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.nm.async_acknowledge()
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: True)
    clock.advance(3600)  # re-evaluate runs after the cooldown
    n = len(r.sends)
    await r.nm._re_evaluate_hazard()
    assert len(r.sends) > n


@pytest.mark.asyncio
async def test_nm_gentle_post_ack_non_ls_still_repages(env, clock, monkeypatch):
    """Q3 applies to life safety only: a non-life-safety CRITICAL keeps the
    pre-cycle post-ack re-fire."""
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_REPEAT_LIFE_SAFETY_ONLY", False)
    r = mk()
    await r.page("reserve_soc", "House")
    assert r.nm._active_alert_data["hazard_type"] == "reserve_soc"
    await r.nm.async_acknowledge()
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: True)
    clock.advance(3600)
    n = len(r.sends)
    await r.nm._re_evaluate_hazard()
    assert len(r.sends) > n


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", ["unknown", "cleared"])
async def test_nm_gentle_single_slot_recovery_keeps_old_ls(
    env, clock, monkeypatch, verdict,
):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", False)
    r = mk()
    await r.page("smoke", "Kitchen")
    for rec in r.timers:
        rec["cancelled"] = True
    clock.advance(30 * 3600)
    r2 = mk()
    monkeypatch.setattr(r2.nm, "_ls_verdict", lambda s, e: (verdict, "t"))
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    stale = _rows(db, "route_reason='stale_on_boot'")
    if verdict == "unknown":
        assert r2.nm.alert_state == AlertState.REPEATING
        assert stale == []
    else:
        assert r2.nm.alert_state != AlertState.REPEATING
        assert len(stale) == 1


# ---------------------------------------------------------------------------
# D6: retired schedule select
# ---------------------------------------------------------------------------

_SCHED_KEY = "nm_life_safety_repeat_schedule"


def _options_flow(options):
    import test_cycle_b_config_flow as cbcf
    return cbcf._make_options_flow(data={}, options=options)


@pytest.mark.asyncio
async def test_cm_quiet_step_no_schedule_select():
    flow = _options_flow({_SCHED_KEY: "standard"})
    res = await flow.async_step_coordinator_notifications_quiet()
    assert res["type"] == "form"
    assert _SCHED_KEY not in [str(k) for k in res["data_schema"].schema]


@pytest.mark.asyncio
async def test_cm_save_preserves_retired_schedule_key():
    flow = _options_flow({_SCHED_KEY: "standard"})
    res = await flow.async_step_coordinator_notifications_quiet({})
    assert res["type"] == "form"
    res = await flow.async_step_coordinator_notifications_cooldowns({})
    assert res["type"] == "create_entry"
    assert res["data"][_SCHED_KEY] == "standard"


def test_retired_schedule_key_still_reload_suppressed():
    import importlib
    rs = importlib.import_module("test_cm_reload_suppression")
    ns = rs._load_init_listener_helpers()
    assert _SCHED_KEY in ns["OPTIONS_RELOAD_SUPPRESS_KEYS"]


@pytest.mark.asyncio
async def test_nm_ignores_stored_schedule_value(env, clock):
    mk, db = env
    r = mk()
    r.nm._config[_SCHED_KEY] = "urgent"
    await r.page("smoke", "Kitchen")
    assert r.live_delay() == 300
    await r.run_until(1000)
    assert r.page_times() == [300, 900]


# ---------------------------------------------------------------------------
# Config extremes (knob interactions)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gentle_extreme_single_offset_short_tail(env, clock, monkeypatch):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_LS_REPEAT_OFFSETS_S", (60,))
    monkeypatch.setattr(nm_mod, "NM_LS_REPEAT_TAIL_S", 120)
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(400)
    assert r.page_times() == [60, 180, 300]
    # The single offset is also the last: escalation at +60 only.
    assert r.chans_at(60) == ["companion", "imessage", "whatsapp"]
    assert r.chans_at(180) == ["companion"]


@pytest.mark.asyncio
async def test_gentle_extreme_no_escalation_no_push_channels(env, clock, monkeypatch):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_REPEAT_ESCALATION_CHANNELS", ())
    monkeypatch.setattr(nm_mod, "NM_REPEAT_CHANNELS", ())
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(1900)
    for t in (300, 900, 1800):
        assert r.chans_at(t) == ["pushover"]


@pytest.mark.asyncio
async def test_gentle_extreme_zero_slack_exact_due(env, clock, monkeypatch):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_REPEAT_DUE_SLACK_S", 0)
    r = mk()
    await r.page("smoke", "Kitchen")
    r.live_repeat()["cancelled"] = True
    clock.advance(299)
    await r.nm._repeat_alert()  # 1 s early, zero slack: nothing due
    await db._write_queue.join()
    assert r.page_times() == []
    assert r.live_delay() == 1
    await r.fire()
    assert r.page_times() == [300]


@pytest.mark.asyncio
async def test_gentle_due_time_error_still_arms_a_timer(env, clock, monkeypatch):
    """INV-GENTLE-LS (a): a due-time failure never leaves the alarm
    without a timer; the pre-cycle cadence covers that one arm."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")

    def _boom():
        raise ValueError("bad")

    monkeypatch.setattr(r.nm, "_ls_gentle_next_due", _boom)
    r.nm._schedule_repeat()
    assert r.live_delay() == 300  # standard ladder at age 0


@pytest.mark.asyncio
async def test_gentle_naive_clock_does_not_raise(env, clock, monkeypatch):
    """A naive utcnow (stub / legacy clock) must not break the due-time
    arithmetic against aware row timestamps."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    monkeypatch.setattr(nm_mod.dt_util, "utcnow",
                        lambda: (T0 + timedelta(seconds=300)).replace(tzinfo=None))
    r.live_repeat()["cancelled"] = True
    await r.nm._repeat_alert()
    assert r.chans_at(0) and [s for s in r.sends if s[1] == "companion"][-1]
    assert r.live_delay() == 600


@pytest.mark.asyncio
async def test_gentle_digest_heartbeat_off_still_sends_line(env, clock, monkeypatch):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_DIGEST_HEARTBEAT_ENABLED", False)
    r = mk()
    await _intruder_summary_only(r, clock)
    out = _digest_spy(r, monkeypatch)
    cfg = gk._person() | {nm_mod.CONF_NM_PERSON_ENTITY: "p",
                          nm_mod.CONF_NM_PERSON_DELIVERY_PREF: "digest"}
    await r.nm._fire_digest("p", cfg)
    assert out and out[-1][1].startswith("Still unacknowledged: ")
    assert "All quiet" not in out[-1][1]


@pytest.mark.asyncio
async def test_gentle_diagnostics_ls_next_due_at(env, clock):
    mk, db = env
    r = mk()
    assert r.nm.diagnostics_summary["ls_next_due_at"] is None
    await r.page("smoke", "Kitchen")
    assert r.nm.diagnostics_summary["ls_next_due_at"].startswith(
        "2026-06-15T12:05:00")
