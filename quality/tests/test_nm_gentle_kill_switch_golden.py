"""NM-REPEAT-SCHEDULE-GENTLE-1 D7: kill-switch golden.

The golden trace (``fixtures/nm_repeat_golden_pre_gentle.json``) was RECORDED
on the pre-cycle code (tag ``pre-review-v5.109.17``, before any production
change) by running this file with ``NM_GOLDEN_RECORD=1``. The replay runs the
same scenarios on the current code with ``NM_REPEAT_GENTLE_ENABLED = False``
and diffs per site:

- S1 / S3: every send call (channel, title, message) in order;
- T1 / T4: every repeat-timer delay in order;
- S5: every TTS call;
- S6: every panel-lease renewal (coordinator, hazard, location);
- S8: every audit row (route_reason, matrix_branch, channel, hazard, location).

Allowed differences with the switch off (plan D7), and only these: the 2.12
recovery bound and the ``_ls_paged_this_boot`` union. No scenario here
reaches either (no all-clear, no recovery older than 24 h). One text fix of
plan D6 is unconditional: the first-alert footer "3=Silence repeats (30 min)"
now reads "3=Silence non-critical alerts (30 min)" (silence never gated a
CRITICAL); the replay maps it back before the diff, nothing else.
"""
from __future__ import annotations

import json
import os
import pathlib

import pytest
import pytest_asyncio

from test_safety_nm_refire import (  # noqa: F401  (clock is a fixture)
    Rig,
    clock,
    nm_mod,
)

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "nm_repeat_golden_pre_gentle.json"
E = None


def _person():
    return {
        nm_mod.CONF_NM_PERSON_ENTITY: "person.p",
        nm_mod.CONF_NM_PERSON_PUSHOVER_KEY: "pk",
        nm_mod.CONF_NM_PERSON_COMPANION_SERVICE: "notify.mobile_app_p",
        nm_mod.CONF_NM_PERSON_WHATSAPP_PHONE: "+15550001",
        nm_mod.CONF_NM_PERSON_IMESSAGE_HANDLE: "p@example.com",
    }


async def _real_db(tmp_path):
    from test_imsg_audit_fix_1 import _make_db
    db = _make_db(str(tmp_path))
    await db.initialize()
    await db.start_write_worker()
    return db


class G:
    """One NM over a real DB with every send site spied."""

    def __init__(self, monkeypatch, clock, db, trace):
        self.rig = Rig(monkeypatch, clock)
        self.nm = self.rig.nm
        self.db = db
        self.clock = clock
        self.trace = trace
        self.timers: list[dict] = []
        self.nm.hass.data[nm_mod.DOMAIN]["database"] = db
        monkeypatch.setattr(self.nm, "_refresh_config", lambda: None)
        persons = [_person()]
        monkeypatch.setattr(self.nm, "persons", lambda: persons)
        chans = ("pushover", "companion", "whatsapp", "imessage")
        monkeypatch.setattr(
            self.nm, "_gate_channels_for_notify",
            lambda *a, **k: {c: True for c in chans},
        )
        monkeypatch.setattr(
            self.nm, "_route_for_recipient", lambda *a, **k: set(chans),
        )
        monkeypatch.setattr(self.nm, "_channel_ready", lambda *a, **k: False)

        def _cl(_h, delay, cb):
            rec = {"delay": delay, "cb": cb, "cancelled": False}
            self.timers.append(rec)
            if getattr(cb, "__name__", "") == "_repeat_alert":
                self.trace.append(["timer", int(round(float(delay)))])

            def _unsub():
                rec["cancelled"] = True
            return _unsub

        monkeypatch.setattr(nm_mod, "async_call_later", _cl)

        def _spy(ch):
            async def _s(title, message, *a, **k):
                self.trace.append(["send", ch, title, message])
                return True
            return _s

        for name, ch in (
            ("_send_pushover", "pushover"), ("_send_companion", "companion"),
            ("_send_whatsapp", "whatsapp"), ("_send_imessage", "imessage"),
        ):
            monkeypatch.setattr(self.nm, name, _spy(ch))

        async def _tts(title, message):
            self.trace.append(["tts", title, message])

        monkeypatch.setattr(self.nm, "_send_tts", _tts)

        def _panel(coord, sev, title, message, hz, loc, log_row=True):
            self.trace.append(["panel", coord, hz, loc])
            return False

        monkeypatch.setattr(self.nm, "_schedule_panel_delivery", _panel)

    def live_repeat(self):
        live = [
            r for r in self.timers
            if not r["cancelled"]
            and getattr(r["cb"], "__name__", "") == "_repeat_alert"
        ]
        return live[-1] if live else None

    async def page(self, hazard, location, coord="safety"):
        await self.nm.async_notify(
            coordinator_id=coord, severity=nm_mod.Severity.CRITICAL,
            title=f"{hazard} {location}", message=f"{hazard} in {location}!",
            hazard_type=hazard, location=location,
        )
        await self.db._write_queue.join()

    async def run_for(self, seconds):
        end = self.clock.now.timestamp() + seconds
        while True:
            rec = self.live_repeat()
            if rec is None:
                return
            if self.clock.now.timestamp() + float(rec["delay"]) > end:
                return
            rec["cancelled"] = True
            self.clock.advance(float(rec["delay"]))
            await self.nm._repeat_alert()
            await self.db._write_queue.join()


def _audit(db):
    import sqlite3
    conn = sqlite3.connect(db.db_file)
    rows = conn.execute(
        "SELECT route_reason, matrix_branch, channel, hazard_type, location "
        "FROM notification_log WHERE route_reason IS NOT NULL "
        "AND route_reason != '' ORDER BY id"
    ).fetchall()
    conn.close()
    return [list(r) for r in rows]


async def _scenario(name, monkeypatch, clock, tmp_path):
    trace: list = []
    db = await _real_db(tmp_path)
    if name == "multi_off":
        monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", False)
    g = G(monkeypatch, clock, db, trace)
    if name == "smoke_25h":
        await g.page("smoke", "Kitchen")
        await g.run_for(25 * 3600)
    elif name == "intruder_2h":
        await g.page("intruder", "Front door", coord="security")
        await g.run_for(2 * 3600)
    elif name == "leak_plus_smoke":
        await g.page("water_leak", "Laundry")
        clock.advance(180)
        await g.page("smoke", "Kitchen")
        await g.run_for(3 * 3600)
    elif name == "restart_mid_ladder":
        await g.page("smoke", "Kitchen")
        await g.run_for(7 * 60)
        clock.advance(60)
        trace.append(["restart"])
        g2 = G(monkeypatch, clock, db, trace)
        await g2.nm._recover_state_from_db()
        await db._write_queue.join()
        await g2.run_for(2 * 3600)
    elif name == "multi_off":
        await g.page("smoke", "Kitchen")
        await g.run_for(3 * 3600)
    trace.append(["audit", _audit(db)])
    from test_imsg_audit_fix_1 import _drain
    await _drain(db)
    return trace


SCENARIOS = (
    "smoke_25h", "intruder_2h", "leak_plus_smoke", "restart_mid_ladder",
    "multi_off",
)


@pytest_asyncio.fixture
async def gentle_off(monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_REPEAT_GENTLE_ENABLED", False, raising=False)
    yield


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", SCENARIOS)
async def test_nm_gentle_kill_switch_matches_golden(
    scenario, gentle_off, monkeypatch, clock, tmp_path,
):
    trace = await _scenario(scenario, monkeypatch, clock, tmp_path)
    trace = json.loads(json.dumps(trace))
    if os.environ.get("NM_GOLDEN_RECORD") == "1":
        data = json.loads(FIXTURE.read_text()) if FIXTURE.exists() else {}
        data[scenario] = trace
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(FIXTURE.read_text())[scenario]
    trace = json.loads(json.dumps(trace).replace(
        "3=Silence non-critical alerts (30 min)", "3=Silence repeats (30 min)",
    ))
    # The golden must be a real trace, not an empty run (hollow-golden guard).
    assert sum(1 for t in golden if t[0] == "send") >= 8
    assert sum(1 for t in golden if t[0] == "timer") >= 4
    assert trace == golden
