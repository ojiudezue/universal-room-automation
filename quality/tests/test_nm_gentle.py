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


def _verified_clear(r, hazard, location):
    """Drive Safety's REAL verified-clear site: the key's hold has elapsed
    with no contributor left, so _try_clear_if_quiet pops it and bumps the
    per-key clear counter."""
    from datetime import datetime, timezone
    s = r.rig.safety
    key = f"{hazard}:{location}"
    s._active_hazards.setdefault(key, object())
    s._hazard_raising_sensors.pop(key, None)
    now = datetime.now(timezone.utc)
    s._hazard_clear_pending[key] = now - timedelta(seconds=10_000)
    assert s._try_clear_if_quiet(key, now) is True


@pytest.fixture
def summary_only_mode(monkeypatch):
    """Tests of the retained summary-only mode (NM_INTRUDER_SUMMARY_ONLY =
    True). Shipped default is False (operator G2: 6 h push continues)."""
    monkeypatch.setattr(nm_mod, "NM_INTRUDER_SUMMARY_ONLY", True)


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

    async def _boom(*_a, **_k):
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
    assert set(r.nm._ls_round_paged_last or {}) == {
        ("safety", "water_leak", "Laundry")}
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
@pytest.mark.usefixtures("summary_only_mode")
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
@pytest.mark.usefixtures("summary_only_mode")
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
@pytest.mark.usefixtures("summary_only_mode")
async def test_nm_gentle_silent_round_no_unrouted_notice(env, clock):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    await r.fire()
    assert "nm.ls_alarm_unrouted" not in r.anoms
    assert not [s for s in r.sends if "reaches nobody" in (s[3] or "")]


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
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
    # D-MED-2: promotion arms a 1 s planning round (rebuilds every open
    # alarm's due time from the DB); it is quiet, then the leak (t0 = 0,
    # idx 0 served) is next due at +15 min = T0+900.
    n = len(r.sends)
    await r.fire()
    assert len(r.sends) == n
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
    # A-LOW-1: the union includes the FIRST alert's channels (pushover).
    assert sorted(s[1] for s in clear) == [
        "companion", "imessage", "pushover", "whatsapp"]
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
@pytest.mark.usefixtures("summary_only_mode")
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
@pytest.mark.usefixtures("summary_only_mode")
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
@pytest.mark.usefixtures("summary_only_mode")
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
        "Alarm status unavailable; check Home Assistant.")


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
@pytest.mark.usefixtures("summary_only_mode")
async def test_nm_gentle_no_summary_timer_falls_back_to_tail(env, clock):
    mk, db = env
    r = mk()
    r.nm._summary_timer_ids = set()  # nobody has a summary timer
    await r.page("intruder", "Front door", coord="security")
    await r.run_until(30000)
    assert r.page_times() == [120, 600, 22200]
    assert r.nm._repeat_phase() == "ls_tail_2"


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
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
@pytest.mark.usefixtures("summary_only_mode")
async def test_nm_gentle_summary_line_tripwire(env, clock):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    for _ in range(6):  # > 25 h of silent rounds, no summary rendered
        await r.fire()
    assert "nm.ls_summary_line_missing" in r.anoms


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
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
    _verified_clear(r, "smoke", "Kitchen")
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
@pytest.mark.usefixtures("summary_only_mode")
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


# ---------------------------------------------------------------------------
# Fix-up (reviews A/B/D/G of v5.109.17)
# ---------------------------------------------------------------------------


def _headline_times(r, hazard, after=1):
    return sorted({s[0] for s in r.sends if s[0] >= after
                   and s[2].startswith(hazard + " ")})


@pytest.mark.asyncio
async def test_fixup_reraise_not_holding_slot_keeps_first_row(env, clock):
    """A-MED-1 / D-MED-1: smoke at 0, leak at 32 min (takes the slot), smoke
    re-raised at 40 min: smoke keeps its DB start (no double escalation)."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(1900)  # +5 / +15 / +30 served (escalation at 1800)
    clock.advance(1920 - r.t())
    await r.page("water_leak", "Laundry")
    assert r.nm._active_alert_data["hazard_type"] == "water_leak"
    await r.run_until(2399)
    clock.advance(2400 - r.t())
    await r.page("smoke", "Kitchen")
    assert r.nm._active_alert_data["created_at"].startswith("2026-06-15T12:00:00")
    await r.run_until(23500)
    # Smoke's only headline after its re-raise first alert is its 6 h tail.
    assert _headline_times(r, "smoke", after=2401) == [23400]
    esc = [s for s in r.sends if s[0] > 2400 and s[1] in ("whatsapp", "imessage")
           and s[2].startswith("smoke ")]
    assert esc == []


@pytest.mark.asyncio
async def test_fixup_restart_rebuilds_other_alarm_due(env, clock):
    """D-MED-2: smoke served +5/+15, leak raised at 27 min (slot), restart at
    28 min: smoke's +30 page is not late."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(1000)
    clock.advance(1620 - r.t())
    await r.page("water_leak", "Laundry")
    for rec in r.timers:
        rec["cancelled"] = True
    clock.advance(1680 - r.t())
    r2 = mk()
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    await r2.run_until(1900)
    assert 1800 in r2.page_times()
    assert "Smoke" in " ".join(s[3] for s in r2.sends if s[0] == 1800) or any(
        s[2].startswith("smoke ") for s in r2.sends if s[0] == 1800)


@pytest.mark.asyncio
async def test_fixup_load_slot_forces_planning_round(env, clock, monkeypatch):
    """D-MED-2 at the loader: the first timer after a load is the 1 s
    planning round (quiet when nothing is due)."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    for rec in r.timers:
        rec["cancelled"] = True
    clock.advance(60)
    r2 = mk()
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    assert r2.live_delay() == 1.0
    n = len(r2.sends)
    await r2.fire()
    assert len(r2.sends) == n
    assert r2.t() + r2.live_delay() == 300


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
async def test_fixup_undeliverable_summary_keeps_tail_push(env, clock):
    """D-MED-3: a summary timer whose channel cannot deliver (digest channel
    pushover, no key) is not a summary: the intruder keeps its 6 h push."""
    mk, db = env
    r = mk(persons=[_p("p", **{
        nm_mod.CONF_NM_PERSON_PUSHOVER_KEY: "",
        nm_mod.CONF_NM_PERSON_DIGEST_CHANNELS: ["pushover"],
    })])
    r.nm._summary_timer_ids = {"p"}
    await r.page("intruder", "Front door", coord="security")
    await r.run_until(30000)
    assert r.page_times() == [120, 600, 22200]


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
async def test_fixup_disabled_summary_channel_keeps_tail_push(env, clock, monkeypatch):
    """D-MED-3: the selected summary channel is globally disabled."""
    mk, db = env
    r = mk(persons=[_p("p", **{nm_mod.CONF_NM_PERSON_DIGEST_CHANNELS: ["pushover"]})])
    real = r.nm._channel_enabled
    monkeypatch.setattr(r.nm, "_channel_enabled",
                        lambda ch: False if ch == "pushover" else real(ch))
    r.nm._summary_timer_ids = {"p"}
    await r.page("intruder", "Front door", coord="security")
    await r.run_until(30000)
    assert r.page_times() == [120, 600, 22200]


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
async def test_fixup_deliverable_summary_is_summary_only(env, clock):
    """Control: the same person with a deliverable channel is summary-only."""
    mk, db = env
    r = mk(persons=[_p("p", **{nm_mod.CONF_NM_PERSON_DIGEST_CHANNELS: ["pushover"]})])
    r.nm._summary_timer_ids = {"p"}
    await r.page("intruder", "Front door", coord="security")
    await r.run_until(30000)
    assert r.page_times() == [120, 600]


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
async def test_fixup_summary_only_is_per_person(env, clock):
    """D-LOW-3: p1 has a summary, p2 does not; both routed. p2 gets the 6 h
    push, p1 does not."""
    mk, db = env
    r = mk(persons=[_p("p1"), _p("p2")])
    r.nm._summary_timer_ids = {"p1"}
    await r.page("intruder", "Front door", coord="security")
    await r.run_until(30000)
    assert 22200 in r.page_times()
    targets = {s[4] for s in r.sends if s[0] == 22200}
    assert targets == {"notify.mobile_app_p2"}


@pytest.mark.asyncio
@pytest.mark.parametrize("multi", [True, False])
@pytest.mark.usefixtures("summary_only_mode")
async def test_fixup_summary_only_per_person_both_paths(env, clock, monkeypatch, multi):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", multi)
    r = mk(persons=[_p("p1"), _p("p2")])
    r.nm._summary_timer_ids = {"p1"}
    await r.page("intruder", "Front door", coord="security")
    await r.run_until(30000)
    assert {s[4] for s in r.sends if s[0] == 22200} == {"notify.mobile_app_p2"}


def _renew_live(r):
    return [x for x in r.timers if getattr(x["cb"], "__name__", "")
            == "_ls_panel_renew_fire" and not x["cancelled"]]


@pytest.mark.asyncio
async def test_fixup_renew_ack_during_derive_no_panel(env, clock, monkeypatch):
    """B-MED-1: an ack during the renew's derive read does not re-assert
    the panel lease."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    real = r.nm._derive_ls_alarms
    state = {"n": 0}

    async def _derive(*a, **k):
        state["n"] += 1
        out = await real(*a, **k)
        if state["n"] == 1:
            r.nm._active_episode_id = "acked-meanwhile"
        return out

    monkeypatch.setattr(r.nm, "_derive_ls_alarms", _derive)
    for x in _renew_live(r):
        x["cancelled"] = True  # the timer that fired
    before = len(r.trace)
    await r.nm._ls_panel_renew_fire()
    assert [t for t in r.trace[before:] if t[0] == "panel"] == []
    assert _renew_live(r) == []  # not re-armed


@pytest.mark.asyncio
async def test_fixup_renew_teardown_during_derive_no_panel(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    real = r.nm._derive_ls_alarms

    async def _derive(*a, **k):
        out = await real(*a, **k)
        r.nm._ls_torn_down = True
        return out

    monkeypatch.setattr(r.nm, "_derive_ls_alarms", _derive)
    before = len(r.trace)
    n_timers = len(r.timers)
    await r.nm._ls_panel_renew_fire()
    assert [t for t in r.trace[before:] if t[0] == "panel"] == []
    assert len(r.timers) == n_timers  # nothing re-armed


@pytest.mark.asyncio
async def test_fixup_renew_cancelled_on_ack(env, clock):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    assert _renew_live(r)
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    assert _renew_live(r) == []


@pytest.mark.asyncio
async def test_fixup_renew_cancelled_on_stay_quiet_idle(env, clock, monkeypatch):
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", False)
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    r.nm._ls_arm_panel_renew()  # a renew re-armed meanwhile
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: True)
    clock.advance(3600)
    await r.nm._re_evaluate_hazard()
    assert r.nm.alert_state == AlertState.IDLE
    assert _renew_live(r) == []


@pytest.mark.asyncio
async def test_fixup_renew_cancelled_on_teardown(env, clock):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    assert _renew_live(r)
    await r.nm.async_teardown()
    assert _renew_live(r) == []


@pytest.mark.asyncio
async def test_fixup_acked_present_same_severity_stays_quiet(env, clock, monkeypatch):
    """D-MED-4: acknowledged + still present + re-raised at the same
    severity = no page (operator Q3)."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: True)
    clock.advance(120)
    n = len(r.sends)
    await r.page("smoke", "Kitchen")
    assert len(r.sends) == n
    assert r.trace.count(["panel", "safety", "smoke", "Kitchen"]) == 1
    rows = _rows(db, "route_reason='ls_acked_still_present'")
    assert len(rows) == 1 and rows[0]["acknowledged"] == 1


@pytest.mark.asyncio
async def test_fixup_acked_present_lower_severity_stays_quiet(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: True)
    n = len(r.sends)
    await r.nm.async_notify(
        coordinator_id="safety", severity=nm_mod.Severity.HIGH,
        title="smoke Kitchen", message="smoke in Kitchen!",
        hazard_type="smoke", location="Kitchen",
    )
    assert len(r.sends) == n


@pytest.mark.asyncio
async def test_fixup_acked_present_increase_over_seeded_high_record_pages(
    env, clock, monkeypatch,
):
    """Helper branch only (review D2-LOW-1): a raise above a SEEDED HIGH
    record pages. Not reachable via a slot ack today (the slot is always
    CRITICAL, the top level); no test claims the slot path covers it."""
    mk, db = env
    r = mk()
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: True)
    r.nm._ls_note_acked_present({
        "coordinator_id": "safety", "hazard_type": "smoke",
        "location": "Kitchen", "severity": "HIGH",
    })
    n = len(r.sends)
    await r.page("smoke", "Kitchen")
    assert len(r.sends) > n
    assert r.nm.alert_state == AlertState.REPEATING
    assert ("safety", "smoke", "Kitchen") not in r.nm._ls_acked_present


@pytest.mark.asyncio
async def test_fixup_acked_present_cleared_pages_again(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    state = {"on": True}
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: state["on"])
    state["on"] = False
    _verified_clear(r, "smoke", "Kitchen")  # Safety verified the clear
    await r.nm._ls_acked_poll_fire()        # prune
    assert r.nm._ls_acked_present == {}
    state["on"] = True  # and came back
    clock.advance(600)
    n = len(r.sends)
    await r.page("smoke", "Kitchen")
    assert len(r.sends) > n


@pytest.mark.asyncio
async def test_fixup_acked_present_poll_keeps_while_present(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: True)
    polls = [x for x in r.timers if getattr(x["cb"], "__name__", "")
             == "_ls_acked_poll_fire" and not x["cancelled"]]
    assert polls and float(polls[-1]["delay"]) == 60
    await r.nm._ls_acked_poll_fire()
    assert ("safety", "smoke", "Kitchen") in r.nm._ls_acked_present
    polls = [x for x in r.timers if getattr(x["cb"], "__name__", "")
             == "_ls_acked_poll_fire" and not x["cancelled"]]
    assert len(polls) == 2  # re-armed


@pytest.mark.asyncio
async def test_fixup_acked_present_post_ack_repage_knob_off(env, clock, monkeypatch):
    """NM_LS_POST_ACK_REPAGE=True restores pre-cycle paging of re-raises."""
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_LS_POST_ACK_REPAGE", True)
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: True)
    n = len(r.sends)
    clock.advance(120)
    await r.page("smoke", "Kitchen")
    assert len(r.sends) > n


@pytest.mark.asyncio
async def test_fixup_acked_present_cleared_at_teardown(env, clock):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    assert r.nm._ls_acked_present
    r.nm._summary_timer_ids = {"p"}
    await r.nm.async_teardown()
    assert r.nm._ls_acked_present == {}
    assert r.nm._summary_timer_ids == set()
    assert not [x for x in r.timers if getattr(x["cb"], "__name__", "")
                == "_ls_acked_poll_fire" and not x["cancelled"]]


@pytest.mark.asyncio
async def test_fixup_all_clear_before_first_repeat(env, clock, monkeypatch):
    """A-LOW-1: an intruder that clears before its first repeat still gets
    an all-clear, on the first alert's channels."""
    mk, db = env
    r = mk()
    await r.page("intruder", "Front door", coord="security")
    clock.advance(60)
    await r.page("smoke", "Kitchen")
    monkeypatch.setattr(
        r.nm, "_ls_verdict",
        lambda s, e: ("cleared", "t") if e.get("hazard_type") == "intruder"
        else ("unknown", "t"),
    )
    n = len(r.sends)
    await r.run_until(119)
    await r.fire()
    clear = [s for s in r.sends[n:] if "lear" in s[2] or "lear" in s[3]]
    assert clear
    assert {s[1] for s in clear} >= {"pushover"}


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
async def test_fixup_unavailable_line_not_marked_rendered(env, clock, monkeypatch):
    """A-LOW-2: the 'status unavailable' line never marks the alarm shown."""
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)

    async def _boom(*a, **k):
        raise sqlite3.OperationalError("locked")

    monkeypatch.setattr(db, "get_unacked_critical_episodes", _boom)
    _digest_spy(r, monkeypatch)
    cfg = gk._person() | {nm_mod.CONF_NM_PERSON_ENTITY: "p",
                          nm_mod.CONF_NM_PERSON_DELIVERY_PREF: "digest"}
    await r.nm._fire_digest("p", cfg)
    await r.nm._fire_held_summary("p", cfg, db,
                                  ls_line="Alarm status unavailable; check Home Assistant.")
    assert not any(k[1] == "intruder" for k in r.nm._ls_summary_rendered_at)


@pytest.mark.asyncio
async def test_fixup_record_served_coordinator_key_matches(env, clock):
    """A-LOW-4: an alarm with no coordinator id records its progress under
    the same key _ls_key builds ('' not 'unknown')."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen", coord="")
    await r.run_until(400)
    assert any(k[0] == "" for k in r.nm._ls_progress)
    assert not any(k[0] == "unknown" for k in r.nm._ls_progress)


@pytest.mark.asyncio
async def test_fixup_owner_fallback_only_when_covered_alarm_due(real_schema_db, monkeypatch):
    """D-LOW-1: the owner (covering an alarm nobody is routed for) is not
    paged in a round where only a covered-by-a-person alarm is due."""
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
    # A plan where nothing the owner covers is due: no owner send.
    monkeypatch.setattr(nm, "_ls_owner_covers", lambda hz, cfgs: False)
    sends.calls.clear()
    cur[0] = cur[0] + timedelta(seconds=300)
    await nm._repeat_alert()
    assert sends.for_channel("companion") == []


# ---------------------------------------------------------------------------
# Fix-up: Review C GREEN rows (each anchored to one site)
# ---------------------------------------------------------------------------

_SMOKE = ("safety", "smoke", "Kitchen")


async def _new_episode_after_ack(r, clock, db, monkeypatch):
    """Smoke episode 1 served to idx 2, acked, cleared; episode 2 at +3 h."""
    await r.page("smoke", "Kitchen")
    await r.run_until(1900)
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: False)
    _verified_clear(r, "smoke", "Kitchen")
    for rec in r.timers:
        rec["cancelled"] = True
    clock.advance(10800 - r.t())
    r.nm._alert_state = AlertState.IDLE
    r.nm._active_alert_data = None
    await r.page("smoke", "Kitchen")


@pytest.mark.asyncio
async def test_c_r01_restart_rejects_prior_episode_row(env, clock, monkeypatch):
    """r01: a repeat row of an earlier episode of the same key is not this
    episode's progress. An older open alarm (the leak) puts the read bound
    before that row, so only the per-key start check rejects it."""
    mk, db = env
    r = mk()
    await r.page("water_leak", "Laundry")
    clock.advance(10)
    await r.page("smoke", "Kitchen")
    await r.run_until(1900)
    assert r.nm._active_alert_data["hazard_type"] == "smoke"
    await r.nm.async_acknowledge()  # smoke acked; the leak is promoted
    await db._write_queue.join()
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: False)
    _verified_clear(r, "smoke", "Kitchen")
    clock.advance(10800 - r.t())
    await r.page("smoke", "Kitchen")  # episode 2
    for rec in r.timers:
        rec["cancelled"] = True
    clock.advance(60)
    r2 = mk()
    monkeypatch.setattr(r2.rig.safety, "is_hazard_active", lambda *a: False)
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    await r2.run_until(10800 + 400)
    assert 10800 + 300 in _headline_times(r2, "smoke", after=10801) or any(
        "smoke" in s[3].lower() for s in r2.sends if s[0] == 10800 + 300)


@pytest.mark.asyncio
async def test_c_r05_cache_rejects_prior_episode_entry(env, clock, monkeypatch):
    """r05: the in-memory progress of an earlier episode is not reused."""
    mk, db = env
    r = mk()
    await _new_episode_after_ack(r, clock, db, monkeypatch)
    await r.run_until(10800 + 400)
    assert 10800 + 300 in r.page_times(after=10801)


@pytest.mark.asyncio
async def test_c_r02_unparseable_start_keeps_db_row(env, clock):
    """r02: an alarm whose start cannot be parsed keeps the DB row's index
    (never re-serves what the DB says was sent)."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(1000)
    r.nm._ls_progress.clear()
    await r.nm._ls_rebuild_progress([(_SMOKE, "not-a-time")])
    assert r.nm._ls_progress[_SMOKE]["idx"] == 1


def _seed(db, **over):
    row = {
        "timestamp": "2026-06-15T13:00:00+00:00", "coordinator_id": "safety",
        "severity": "CRITICAL", "title": "x", "message": "[audit]",
        "hazard_type": "smoke", "location": "Kitchen", "person_id": None,
        "channel": "companion", "delivered": 1, "acknowledged": 1,
        "route_reason": "repeat", "matrix_branch": "ls_idx_7", "dry_run": 0,
    }
    row.update(over)
    conn = sqlite3.connect(db.db_file)
    cols = [c[1] for c in conn.execute("PRAGMA table_info(notification_log)")]
    row = {k: v for k, v in row.items() if k in cols}
    conn.execute(
        f"INSERT INTO notification_log ({','.join(row)}) VALUES "
        f"({','.join('?' * len(row))})", tuple(row.values()))
    conn.commit()
    conn.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [
    {"acknowledged": 0},              # d01
    {"message": "smoke in Kitchen!"},  # d02
    {"dry_run": 1},                   # d03
    {"matrix_branch": "ls_other_7"},  # d05
])
async def test_c_d_progress_dao_ignores_non_matching_rows(env, clock, bad):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(1000)
    _seed(db, **bad)  # newer than the real rows, must not count
    prog = await db.get_ls_repeat_progress()
    assert [v["idx"] for v in prog.values()] == [1]


@pytest.mark.asyncio
async def test_c_d_progress_dao_since_bound(env, clock):
    """B-LOW: rows older than ``since`` are not read."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(1000)
    assert await db.get_ls_repeat_progress("2026-06-16T00:00:00") == {}
    assert len(await db.get_ls_repeat_progress("2026-06-15T00:00:00")) == 1


@pytest.mark.asyncio
async def test_c_d08_progress_dao_hazard_case_folded(env, clock):
    """d08: a mixed-case hazard row is found under the lower-cased key."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(1000)
    _seed(db, hazard_type="Smoke", location="Hall", matrix_branch="ls_idx_2")
    prog = await db.get_ls_repeat_progress()
    assert prog[("safety", "smoke", "Hall")]["idx"] == 2


@pytest.mark.asyncio
async def test_c_d07_progress_dao_error_is_none(env, clock, monkeypatch):
    mk, db = env

    def _boom(*a, **k):
        raise sqlite3.OperationalError("locked")

    monkeypatch.setattr(db, "_db_read", _boom)
    assert await db.get_ls_repeat_progress() is None


@pytest.mark.asyncio
async def test_c_p01_kill_cancels_panel_renew(env, clock):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    assert _renew_live(r)
    await r.nm.async_suppress_messaging()
    assert _renew_live(r) == []


@pytest.mark.asyncio
async def test_c_p03_no_renew_armed_after_teardown(env, clock):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.nm.async_teardown()
    r.nm._ls_arm_panel_renew()
    assert _renew_live(r) == []


@pytest.mark.asyncio
async def test_c_p06_renew_idle_slot_self_terminates(env, clock):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    for x in _renew_live(r):
        x["cancelled"] = True
    r.nm._alert_state = AlertState.COOLDOWN
    reads = []
    real = r.nm._derive_ls_alarms

    async def _derive(*a, **k):
        reads.append(1)
        return await real(*a, **k)

    r.nm._derive_ls_alarms = _derive
    before = len(r.trace)
    await r.nm._ls_panel_renew_fire()
    assert reads == []  # idle: no DB read at all
    assert [t for t in r.trace[before:] if t[0] == "panel"] == []
    assert _renew_live(r) == []


@pytest.mark.asyncio
async def test_c_p07_renew_non_gentle_self_terminates(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    for x in _renew_live(r):
        x["cancelled"] = True
    monkeypatch.setattr(nm_mod, "NM_REPEAT_GENTLE_ENABLED", False)
    before = len(r.trace)
    await r.nm._ls_panel_renew_fire()
    assert [t for t in r.trace[before:] if t[0] == "panel"] == []
    assert _renew_live(r) == []


@pytest.mark.asyncio
async def test_c_e04_recovery_first_ts_is_this_keys(env, clock, monkeypatch):
    """e04: single-slot recovery anchors on the recovered key's own first
    row, not another open alarm's."""
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", False)
    r = mk()
    await r.page("water_leak", "Laundry")
    clock.advance(60)
    await r.page("smoke", "Kitchen")
    assert r.nm._active_alert_data["hazard_type"] == "smoke"
    for rec in r.timers:
        rec["cancelled"] = True
    clock.advance(60)
    r2 = mk()
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    assert r2.nm._active_alert_data["hazard_type"] == "smoke"
    assert r2.nm._active_alert_data["created_at"].startswith("2026-06-15T12:01:00")


@pytest.mark.asyncio
async def test_c_e04_enter_alerting_first_ts_is_this_keys(env, clock):
    """e04 via the A-MED-1 path: a re-raise anchors on its own key."""
    mk, db = env
    r = mk()
    await r.page("water_leak", "Laundry")
    clock.advance(60)
    await r.page("smoke", "Kitchen")
    clock.advance(60)
    await r.page("water_leak", "Laundry")
    assert r.nm._active_alert_data["hazard_type"] == "water_leak"
    assert r.nm._active_alert_data["created_at"].startswith("2026-06-15T12:00:00")
    clock.advance(60)
    await r.page("smoke", "Kitchen")
    assert r.nm._active_alert_data["created_at"].startswith("2026-06-15T12:01:00")


@pytest.mark.asyncio
async def test_c_e09_non_ls_slot_not_gentle(env, clock, monkeypatch):
    """e09: a non-life-safety CRITICAL slot keeps the legacy cadence."""
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_REPEAT_LIFE_SAFETY_ONLY", False)
    r = mk()
    await r.page("reserve_soc", "House")
    assert r.nm._ls_gentle_active() is False
    assert r.nm._ls_next_due_at is None
    assert r.nm._repeat_phase() != "ls_offset_0"


@pytest.mark.asyncio
async def test_c_e10_cooldown_resets_others_due(env, clock):
    mk, db = env
    r = mk()
    await r.page("water_leak", "Laundry")
    clock.advance(60)
    await r.page("smoke", "Kitchen")
    await r.run_until(300)
    assert r.nm._ls_others_next_due_at is not None
    await r.nm.async_acknowledge()  # promotes the leak
    await db._write_queue.join()
    assert r.nm._ls_others_next_due_at is not None
    await r.nm.async_acknowledge()  # nothing left: cooldown
    await db._write_queue.join()
    assert r.nm.alert_state == AlertState.COOLDOWN
    assert r.nm._ls_others_next_due_at is None


@pytest.mark.asyncio
async def test_c_e11_kill_clears_progress(env, clock):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(400)
    assert r.nm._ls_progress
    await r.nm.async_suppress_messaging()
    assert r.nm._ls_progress == {}


@pytest.mark.asyncio
async def test_c_e12_teardown_clears_progress(env, clock):
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    await r.run_until(400)
    assert r.nm._ls_progress
    await r.nm.async_teardown()
    assert r.nm._ls_progress == {}


@pytest.mark.asyncio
async def test_c_n19_smoke_never_summary_only(env, clock):
    """n19: a smoke-class alarm keeps its 6 h tail even when the person has
    a summary."""
    mk, db = env
    r = mk()
    r.nm._summary_timer_ids = {"p"}
    await r.page("smoke", "Kitchen")
    await r.run_until(24000)
    assert r.page_times() == [300, 900, 1800, 23400]


@pytest.mark.asyncio
@pytest.mark.parametrize("early,paged", [(5, True), (6, False)])
async def test_c_c07_c08_slack_boundary(env, clock, early, paged):
    """c07 / c08: a timer 5 s early serves its offset, 6 s early does not."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    rec = r.live_repeat()
    rec["cancelled"] = True
    clock.advance(300 - early)
    await r.nm._repeat_alert()
    await db._write_queue.join()
    assert (r.page_times() == [300 - early]) is paged


@pytest.mark.asyncio
@pytest.mark.parametrize("age,fires", [(89999, False), (90000, True)])
@pytest.mark.usefixtures("summary_only_mode")
async def test_c_c09_s07_tripwire_boundary(env, clock, age, fires):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    key = ("security", "intruder", "Front door")
    r.nm._ls_summary_rendered_at.pop(key, None)
    r.nm._ls_summary_only_since[key] = r.nm._ls_now() - timedelta(seconds=age)
    await r.nm._ls_check_summary_line_tripwire()
    assert ("nm.ls_summary_line_missing" in r.anoms) is fires


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
async def test_c_s08_tripwire_zero_disables(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    monkeypatch.setattr(nm_mod, "NM_SUMMARY_LINE_TRIPWIRE_S", 0)
    await r.nm._ls_check_summary_line_tripwire()
    assert "nm.ls_summary_line_missing" not in r.anoms


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
async def test_c_s03_summary_row_not_progress(env, clock):
    """s03: the silent-round row never reads back as repeat progress, so a
    restart after it does not re-page an intruder offset."""
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    await r.fire()  # silent round, writes the summary-only row
    for rec in r.timers:
        rec["cancelled"] = True
    clock.advance(60)
    r2 = mk()
    r2.nm._summary_timer_ids = {"p"}
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    await r2.run_until(r2.t() + 3600)
    assert r2.sends == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
async def test_c_s10_summary_since_dropped_when_not_summary(env, clock):
    """s10: an alarm that stops being summary-only (its summary went away)
    leaves the summary trip-wire's book."""
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    await r.fire()
    key = ("security", "intruder", "Front door")
    assert key in r.nm._ls_summary_only_since
    r.nm._ls_summary_rendered_at[key] = r.nm._ls_now()
    r.nm._summary_timer_ids = set()
    await r.fire()
    assert key not in r.nm._ls_summary_only_since
    assert key not in r.nm._ls_summary_rendered_at


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
async def test_c_s11_summary_since_pruned_when_alarm_gone(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    key = ("security", "intruder", "Front door")
    clock.advance(700 - r.t())
    await r.page("smoke", "Kitchen")  # smoke takes the slot
    assert key in r.nm._ls_summary_only_since
    monkeypatch.setattr(
        r.nm, "_ls_verdict",
        lambda s, e: ("cleared", "t") if e.get("hazard_type") == "intruder"
        else ("unknown", "t"),
    )
    await r.run_until(1001)
    assert key not in r.nm._ls_summary_only_since


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
async def test_c_s13_summary_line_off_with_switch(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    monkeypatch.setattr(nm_mod, "NM_REPEAT_GENTLE_ENABLED", False)
    assert await r.nm._ls_unacked_summary_lines("p") == ""


@pytest.mark.asyncio
async def test_c_s14_summary_timer_ids_reset_on_setup(env, clock, monkeypatch):
    mk, db = env
    r = mk(persons=[_p("p1", **{nm_mod.CONF_NM_PERSON_DELIVERY_PREF: "digest",
                                nm_mod.CONF_NM_PERSON_DIGEST_MORNING: "08:00"})])
    monkeypatch.setattr(nm_mod, "async_track_time_change",
                        lambda *a, **k: (lambda: None))
    r.nm._summary_timer_ids = {"gone"}
    r.nm._setup_digest_timers()
    assert r.nm._summary_timer_ids == {"p1"}


@pytest.mark.asyncio
async def test_c_q05_q09_others_due_refreshed(env, clock):
    """q05 / q09: after a served round the next timer is the true soonest
    due time (both alarms served at +5 -> next at +15)."""
    mk, db = env
    r = mk()
    await r.page("water_leak", "Laundry")
    await r.page("smoke", "Kitchen")
    await r.run_until(300)
    assert r.page_times() == [300]
    assert r.t() + r.live_delay() == 900


@pytest.mark.asyncio
async def test_c_q05_quiet_round_refreshes_due(env, clock):
    """q05: a quiet round (nothing due) re-arms at the true soonest due."""
    mk, db = env
    r = mk()
    await r.page("water_leak", "Laundry")
    clock.advance(120)
    await r.page("smoke", "Kitchen")
    r.nm._ls_others_next_due_at = r.nm._ls_now()  # forces a planning round
    r.nm.reschedule() if hasattr(r.nm, "reschedule") else r.nm._schedule_repeat()
    n = len(r.sends)
    await r.fire()
    assert len(r.sends) == n
    assert r.t() + r.live_delay() == 300


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
async def test_c_q08_quiet_round_resets_unrouted(env, clock):
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    r.nm._ls_unrouted_keys = {("security", "intruder", "Front door")}
    await r.fire()
    assert r.nm._ls_unrouted_keys == set()


@pytest.mark.asyncio
async def test_fixup_renew_state_change_during_derive_no_panel(env, clock, monkeypatch):
    """B-MED-1 (state leg): the slot went to cooldown during the read."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    real = r.nm._derive_ls_alarms

    async def _derive(*a, **k):
        out = await real(*a, **k)
        r.nm._alert_state = AlertState.COOLDOWN
        return out

    monkeypatch.setattr(r.nm, "_derive_ls_alarms", _derive)
    for x in _renew_live(r):
        x["cancelled"] = True
    before = len(r.trace)
    await r.nm._ls_panel_renew_fire()
    assert [t for t in r.trace[before:] if t[0] == "panel"] == []


@pytest.mark.asyncio
async def test_c_r05_stale_cache_entry_from_other_episode(env, clock):
    """r05: a cache entry left from an earlier episode of the same key (any
    path that missed the prune) is not reused for the new episode."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    r.nm._ls_progress[_SMOKE] = {
        "first_ts": "2026-06-15T09:00:00+00:00", "idx": 2,
        "last_served_at": None,
    }
    await r.run_until(400)
    assert r.page_times() == [300]


@pytest.mark.asyncio
@pytest.mark.usefixtures("summary_only_mode")
async def test_fixup_unavailable_line_with_held_rows_not_marked(env, clock, monkeypatch):
    """A-LOW-2 (held rows present): the unavailable line rides the summary
    but never marks the alarm shown."""
    mk, db = env
    r = mk()
    await _intruder_summary_only(r, clock)
    _digest_spy(r, monkeypatch)
    held = [{"id": 1, "timestamp": r.nm._ls_now().isoformat(),
             "coordinator_id": "presence", "severity": "LOW",
             "title": "Held thing", "message": "m", "hazard_type": None,
             "location": None}]

    async def _pending(*a, **k):
        return held if k.get("since_iso") else []

    monkeypatch.setattr(db, "get_pending_digest", _pending)
    cfg = gk._person() | {nm_mod.CONF_NM_PERSON_ENTITY: "p"}
    await r.nm._fire_held_summary(
        "p", cfg, db, ls_line="Alarm status unavailable; check Home Assistant.")
    assert not any(k[1] == "intruder" for k in r.nm._ls_summary_rendered_at)
    await r.nm._fire_held_summary("p", cfg, db, ls_line="Still unacknowledged: x")
    assert any(k[1] == "intruder" for k in r.nm._ls_summary_rendered_at)


@pytest.mark.asyncio
async def test_fixup_blank_coordinator_progress_survives_restart(env, clock):
    """A-LOW-4: an alarm with no coordinator id keeps its served offsets
    across a restart (rows keyed '' like _ls_key, not 'unknown')."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen", coord="")
    await r.run_until(400)
    assert r.page_times() == [300]
    for rec in r.timers:
        rec["cancelled"] = True
    clock.advance(60)
    r2 = mk()
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    await r2.run_until(1000)
    assert r2.page_times() == [900]


@pytest.mark.asyncio
async def test_fixup_blank_coordinator_other_alarm_progress(env, clock):
    """A-LOW-4 (others leg): a blank-coordinator alarm served as an OTHER
    alarm records under the '' key."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen", coord="")
    clock.advance(10)
    await r.page("water_leak", "Laundry")  # leak takes the slot
    await r.run_until(400)
    prog = await db.get_ls_repeat_progress()
    assert ("", "smoke", "Kitchen") in prog
    assert ("unknown", "smoke", "Kitchen") not in prog


@pytest.mark.asyncio
async def test_c_d08b_progress_dao_mixed_case_one_key(env, clock):
    """d08 (partition leg): 'Smoke' and 'smoke' rows of one place are one
    alarm; the newest row wins."""
    mk, db = env
    r = mk()
    _seed(db, hazard_type="smoke", location="Hall", matrix_branch="ls_idx_3",
          timestamp="2026-06-15T13:00:02+00:00")
    _seed(db, hazard_type="Smoke", location="Hall", matrix_branch="ls_idx_1",
          timestamp="2026-06-15T13:00:01+00:00")
    prog = await db.get_ls_repeat_progress()
    assert prog[("safety", "smoke", "Hall")]["idx"] == 3
    _seed(db, hazard_type="Smoke", location="Hall", matrix_branch="ls_idx_4",
          timestamp="2026-06-15T13:00:03+00:00")
    _seed(db, hazard_type="smoke", location="Hall", matrix_branch="ls_idx_2",
          timestamp="2026-06-15T12:59:00+00:00")
    prog = await db.get_ls_repeat_progress()
    assert prog[("safety", "smoke", "Hall")]["idx"] == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["held", "evening"])
async def test_c_s15_summary_timer_ids_other_sites(env, clock, monkeypatch, which):
    """s15: the held-summary timer and an evening-only digest also count."""
    mk, db = env
    if which == "held":
        person = _p("p1", **{nm_mod.CONF_NM_PERSON_DELIVERY_PREF: "immediate"})
    else:
        person = _p("p1", **{
            nm_mod.CONF_NM_PERSON_DELIVERY_PREF: "digest",
            nm_mod.CONF_NM_PERSON_DIGEST_MORNING: "bad",
            nm_mod.CONF_NM_PERSON_DIGEST_EVENING_ENABLED: True,
            nm_mod.CONF_NM_PERSON_DIGEST_EVENING: "18:00",
        })
    r = mk(persons=[person])
    monkeypatch.setattr(nm_mod, "async_track_time_change",
                        lambda *a, **k: (lambda: None))
    r.nm._setup_digest_timers()
    assert r.nm._summary_timer_ids == {"p1"}


# ---------------------------------------------------------------------------
# Fix-up 2 (review D2)
# ---------------------------------------------------------------------------

_CO = ("safety", "carbon_monoxide", "Garage")


@pytest.mark.asyncio
async def test_d2_bulk_ack_records_other_alarms(env, clock, monkeypatch):
    """D2-MED-1: smoke holds the slot, CO is open; one ack covers both; a
    same-severity CO re-raise stays quiet."""
    mk, db = env
    r = mk()
    await r.page("carbon_monoxide", "Garage")
    clock.advance(10)
    await r.page("smoke", "Kitchen")
    assert r.nm._active_alert_data["hazard_type"] == "smoke"
    await r.nm.async_acknowledge(bulk_authority=nm_mod.BULK_ACK_TRUSTED)
    await db._write_queue.join()
    assert _CO in r.nm._ls_acked_present
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: True)
    clock.advance(120)
    n = len(r.sends)
    await r.page("carbon_monoxide", "Garage")
    assert len(r.sends) == n


@pytest.mark.asyncio
async def test_d2_single_slot_recovery_reaches_planning_round(env, clock, monkeypatch):
    """Item 5: with multi-alarm on, a boot whose derive is unknown takes the
    single-slot recovery; it still arms the 1 s planning round."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    for rec in r.timers:
        rec["cancelled"] = True
    clock.advance(60)
    r2 = mk()
    calls = {"n": 0}
    real = r2.nm._derive_ls_alarms

    async def _derive(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            return None
        return await real(*a, **k)

    monkeypatch.setattr(r2.nm, "_derive_ls_alarms", _derive)
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    assert r2.nm.alert_state == AlertState.REPEATING
    assert r2.live_delay() == 1.0


async def _acked_with_state(r, db, monkeypatch):
    await r.page("smoke", "Kitchen")
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    state = {"on": True}
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: state["on"])
    return state


@pytest.mark.asyncio
async def test_d2r_reignition_after_verified_clear_pages(env, clock, monkeypatch):
    """D2R-HIGH-1 repro: ack; detector recovers t=100 (hold starts), a poll
    sees inactive at t=159, Safety verifies the clear at t=400, a new fire
    at t=420 pages, whatever the poll phase."""
    mk, db = env
    r = mk()
    state = await _acked_with_state(r, db, monkeypatch)
    clock.advance(100)
    state["on"] = False
    clock.advance(59)
    await r.nm._ls_acked_poll_fire()
    clock.advance(241)
    _verified_clear(r, "smoke", "Kitchen")    # t=400, no poll since
    clock.advance(20)
    state["on"] = True
    n = len(r.sends)
    await r.page("smoke", "Kitchen")          # t=420
    assert len(r.sends) > n


@pytest.mark.asyncio
@pytest.mark.parametrize("poll_at", [10, 59])
async def test_d2r_relapse_inside_hold_stays_quiet(env, clock, monkeypatch, poll_at):
    """Relapse inside Safety's hold (no verified clear, counter unchanged):
    quiet at any poll phase."""
    mk, db = env
    r = mk()
    state = await _acked_with_state(r, db, monkeypatch)
    state["on"] = False
    clock.advance(poll_at)
    await r.nm._ls_acked_poll_fire()
    assert _SMOKE in r.nm._ls_acked_present
    clock.advance(130 - poll_at)
    state["on"] = True
    n = len(r.sends)
    await r.page("smoke", "Kitchen")
    assert len(r.sends) == n


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["missing", "raises"])
async def test_d2r_no_clear_counter_pages(env, clock, monkeypatch, how):
    """No readable clear counter on the source: fail toward paging."""
    mk, db = env
    r = mk()
    await r.page("smoke", "Kitchen")
    if how == "missing":
        monkeypatch.setattr(type(r.rig.safety), "hazard_clear_count", None,
                            raising=False)
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    if how == "raises":
        def _boom(*a):
            raise RuntimeError("x")
        monkeypatch.setattr(r.rig.safety, "hazard_clear_count", _boom)
    monkeypatch.setattr(r.rig.safety, "is_hazard_active", lambda *a: True)
    clock.advance(120)
    n = len(r.sends)
    await r.page("smoke", "Kitchen")
    assert len(r.sends) > n


@pytest.mark.asyncio
async def test_d2r_poll_prunes_after_verified_clear(env, clock, monkeypatch):
    mk, db = env
    r = mk()
    await _acked_with_state(r, db, monkeypatch)
    await r.nm._ls_acked_poll_fire()
    assert _SMOKE in r.nm._ls_acked_present
    _verified_clear(r, "smoke", "Kitchen")
    await r.nm._ls_acked_poll_fire()
    assert _SMOKE not in r.nm._ls_acked_present


@pytest.mark.asyncio
async def test_d2r_restart_pages_acked_still_present_once(env, clock, monkeypatch):
    """D2R-HIGH-2 (deliberate): records are not rebuilt at load; after a
    restart an acknowledged, still-present alarm pages once."""
    mk, db = env
    r = mk()
    await _acked_with_state(r, db, monkeypatch)
    await r.nm.async_teardown()
    clock.advance(120)
    r2 = mk()
    await r2.nm._recover_state_from_db()
    await db._write_queue.join()
    assert r2.nm._ls_acked_present == {}
    await r2.page("smoke", "Kitchen")
    assert r2.sends



def _n(c, hz, loc):
    """The count part of Safety's '<token>:<n>' clear value."""
    return int(c.hazard_clear_count(hz, loc).rsplit(":", 1)[1])


def test_safety_clear_count_counts_verified_clears_only():
    """Safety: the hold path counts only at the verified clear (299 s inside
    the hold: no count; 300 s: +1); ':roc' counts under the base key."""
    from datetime import datetime, timezone
    import test_safety_nm_refire as sr
    c = sr._safety()
    now = datetime.now(timezone.utc)
    assert _n(c, "smoke", "Kitchen") == 0
    c._active_hazards["smoke:Kitchen"] = object()
    c._hazard_clear_pending["smoke:Kitchen"] = now - timedelta(seconds=299)
    assert c._try_clear_if_quiet("smoke:Kitchen", now) is False
    assert _n(c, "smoke", "Kitchen") == 0
    c._hazard_clear_pending["smoke:Kitchen"] = now - timedelta(seconds=300)
    assert c._try_clear_if_quiet("smoke:Kitchen", now) is True
    assert _n(c, "smoke", "Kitchen") == 1
    c._active_hazards["smoke:Kitchen:roc"] = object()
    c._hazard_clear_pending["smoke:Kitchen:roc"] = now - timedelta(seconds=300)
    assert c._try_clear_if_quiet("smoke:Kitchen:roc", now) is True
    assert _n(c, "smoke", "Kitchen") == 2


@pytest.mark.asyncio
async def test_safety_clear_count_flood_dry_out(clock):
    """(a) every leak sensor dry: flooding is removed directly (no hold);
    that removal counts."""
    import test_safety_hazard_clear_on_recovery as hc
    HT = hc.HazardType
    c = hc._coord({}, binary={"binary_sensor.l1": HT.WATER_LEAK.value,
                              "binary_sensor.l2": HT.WATER_LEAK.value})
    await hc._feed(c, "binary_sensor.l1", "on")
    await hc._feed(c, "binary_sensor.l2", "on")
    fkey = next(k for k in c._active_hazards if k.startswith("flooding:"))
    loc = fkey.split(":", 1)[1]
    before = c.hazard_clear_count("flooding", loc)
    await hc._feed(c, "binary_sensor.l1", "off")
    await hc._feed(c, "binary_sensor.l2", "off")
    assert fkey not in c._active_hazards
    assert c.hazard_clear_count("flooding", loc) != before


def test_safety_clear_count_manual_clears():
    """(b) clear_hazard and clear_all_hazards count each removed key, and a
    key that was not active does not count."""
    import test_safety_nm_refire as sr
    c = sr._safety()
    HT = sr.safety_mod.HazardType
    c.clear_hazard(HT.SMOKE, "Kitchen")
    assert _n(c, "smoke", "Kitchen") == 0
    c._active_hazards["smoke:Kitchen"] = object()
    c.clear_hazard(HT.SMOKE, "Kitchen")
    assert _n(c, "smoke", "Kitchen") == 1
    c._active_hazards["smoke:Kitchen"] = object()
    c._active_hazards["fire:Den"] = object()
    c.clear_all_hazards()
    assert _n(c, "smoke", "Kitchen") == 2
    assert _n(c, "fire", "Den") == 1


@pytest.mark.asyncio
async def test_safety_clear_count_teardown_and_rebuild():
    """(c) teardown counts the removed keys, and a rebuilt Safety never
    matches an old value even at count 0."""
    import test_safety_nm_refire as sr
    c = sr._safety()
    v0 = c.hazard_clear_count("smoke", "Kitchen")
    c._active_hazards["smoke:Kitchen"] = object()
    await c.async_teardown()
    assert _n(c, "smoke", "Kitchen") == 1
    c2 = sr._safety()
    assert c2.hazard_clear_count("smoke", "Kitchen") != v0


@pytest.mark.asyncio
async def test_d2r_safety_rebuilt_pages_new_hazard(env, clock, monkeypatch):
    """(c) end to end: ack at count 0, Safety rebuilt (count 0 again), a new
    raise pages."""
    import test_safety_nm_refire as sr
    mk, db = env
    r = mk()
    await _acked_with_state(r, db, monkeypatch)
    new = sr._safety()
    monkeypatch.setattr(new, "is_hazard_active", lambda *a: True)
    r.nm.hass.data[nm_mod.DOMAIN]["coordinator_manager"].coordinators["safety"] = new
    clock.advance(120)
    n = len(r.sends)
    await r.page("smoke", "Kitchen")
    assert len(r.sends) > n


@pytest.mark.asyncio
async def test_d2r_manual_clear_pages_new_hazard(env, clock, monkeypatch):
    """(b) end to end: ack, operator clears the hazard by service, a new
    raise pages."""
    mk, db = env
    r = mk()
    await _acked_with_state(r, db, monkeypatch)
    import test_safety_nm_refire as sr
    r.rig.safety._active_hazards["smoke:Kitchen"] = object()
    r.rig.safety.clear_hazard(sr.safety_mod.HazardType.SMOKE, "Kitchen")
    clock.advance(120)
    n = len(r.sends)
    await r.page("smoke", "Kitchen")
    assert len(r.sends) > n



def test_safety_clear_count_absent_key_not_counted():
    """A removal call for a key that is not active (e.g. a sweep after the
    key already went) does not count."""
    import test_safety_nm_refire as sr
    c = sr._safety()
    c._pop_hazard_key("smoke:Kitchen")
    assert _n(c, "smoke", "Kitchen") == 0



@pytest.mark.asyncio
async def test_g2_intruder_six_hourly_push_with_summary_line(env, clock):
    """Operator G2: with a deliverable summary, the intruder still gets a
    push 6 h after its +10 min repeat, and the summary line still lists it."""
    mk, db = env
    r = mk()
    r.nm._summary_timer_ids = {"p"}
    await r.page("intruder", "Front door", coord="security")
    await r.run_until(600 + 6 * 3600 + 300)
    assert r.page_times() == [120, 600, 600 + 21600]
    assert r.chans_at(600 + 21600) == ["companion"]
    assert r.nm._repeat_phase() != "summary_only"
    line = await r.nm._ls_unacked_summary_lines("p")
    assert line.startswith("Still unacknowledged: ") and "Front door" in line


@pytest.mark.asyncio
async def test_g2_ack_stops_six_hourly_push(env, clock):
    mk, db = env
    r = mk()
    r.nm._summary_timer_ids = {"p"}
    await r.page("intruder", "Front door", coord="security")
    await r.run_until(700)
    await r.nm.async_acknowledge()
    await db._write_queue.join()
    n = len(r.sends)
    await r.run_until(600 + 2 * 21600 + 60)
    assert len(r.sends) == n
    assert r.live_repeat() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("multi", [True, False])
async def test_g2_per_person_push_both_paths(env, clock, monkeypatch, multi):
    """G2 on both send paths: a person WITH a summary still gets the push."""
    mk, db = env
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", multi)
    r = mk(persons=[_p("p1"), _p("p2")])
    r.nm._summary_timer_ids = {"p1"}
    await r.page("intruder", "Front door", coord="security")
    await r.run_until(22300)
    assert {s[4] for s in r.sends if s[0] == 22200} == {
        "notify.mobile_app_p1", "notify.mobile_app_p2"}
