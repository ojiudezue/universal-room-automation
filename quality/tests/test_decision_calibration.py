"""DECISION-TRAINING-MODE-1 T1 + T2 + T3 (PLANNING_decision_training_mode.md
rev 2 + amendment; seam-v2 C0-C10).

Drives the REAL DecisionCalibrator with the REAL garage_open score/gate
functions (arrival_approach.score / gate) on an injected store, clock and
state-tracker. Labels come from the door state stream exactly as in
production (``note_state_change`` via the tracked callback) plus the URA
command ledger. Oracles are hand-derived (gamma CDF values are the plan's
worked table; counts are counted by hand) and boundaries are literals.

Invariants under test: INV-T1 no unearned threshold, INV-T2 labels are human,
INV-T3 training ends and restarts never reset it, INV-T4 the calibrator never
calls a service.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from _lockout_harness import TZ, FakeEvent, FakeState, load

const = load("const")
DC = load("domain_coordinators.decision_calibration")
AA = load("arrival_approach")

DOOR = "cover.garage_b"
DOOR2 = "cover.garage_a"
P = "person.oji"
Q = "person.ada"
T0 = datetime(2026, 12, 20, 8, 0, 0, tzinfo=TZ)
IN = {"phone_gps": "near", "in_car": "on", "house_ble": "home", "camera_vehicle": "off"}
OUT = {"phone_gps": "near", "in_car": "off", "house_ble": "home", "camera_vehicle": "off"}


class _Store:
    def __init__(self, data=None, fail=False):
        self.data = data
        self.fail = fail
        self.saves = 0

    async def async_load(self):
        if self.fail:
            raise OSError("boom")
        return self.data

    def async_delay_save(self, fn, delay):
        self.saves += 1
        self.data = fn()


class _Services:
    def __init__(self):
        self.calls = []

    async def async_call(self, *a, **k):  # INV-T4 spy
        self.calls.append(a)


class Rig:
    def __init__(self, store=None, required=("in_car",), target=1.0, doors=(DOOR,)):
        self.now = T0
        self.states = {d: FakeState(d, "closed") for d in doors}
        self.pages = []
        self.listeners = []
        self.services = _Services()
        hass = SimpleNamespace(services=self.services, data={},
                               async_create_task=lambda c: c.close())
        self.cal = DC.DecisionCalibrator(
            hass, store=store or _Store(), notify=self._notify,
            track_state=self._track, states_get=self.states.get,
        )
        self.required = required
        self.target = target
        self.doors = doors

    def _notify(self, **kw):
        self.pages.append(kw)

    def _track(self, hass, ents, cb):
        rec = {"ents": set(ents), "cb": cb}
        self.listeners.append(rec)
        return lambda: self.listeners.remove(rec)

    def spec(self, **over):
        req = tuple(self.required)
        kw = dict(
            decision_id="garage_open", safety_class="access",
            signals=AA.SIGNAL_SCHEMA, score_fn=AA.score,
            score_fn_version=AA.SCORE_FN_VERSION,
            gate_fn=lambda s: AA.gate(s, req), gate_fn_version=AA.gate_version(req),
            targets=tuple(DC.DecisionTarget(label_entity=d) for d in self.doors),
            episode_gap_s=180, label_window_s=600, reversal_window_s=300,
            confirm_window_s=300, co_subject_s=120, ura_attribution_s=30,
            record_floor=0.0, target_false_per_month=self.target,
            seed_prior="DECISION_PRIOR_GARAGE_OPEN_V1",
        )
        kw.update(over)
        return DC.DecisionSpec(**kw)

    async def start(self, **over):
        await self.cal.async_load()
        self.cal.register(self.spec(**over), self.now)

    def at(self, s):
        self.now = T0 + timedelta(seconds=s)
        return self.now

    def door(self, new, door=DOOR):
        old = self.states.get(door)
        st = FakeState(door, new, last_changed=self.now)
        self.states[door] = st
        ev = FakeEvent({"entity_id": door, "old_state": old, "new_state": st})
        for rec in list(self.listeners):
            if door in rec["ents"]:
                rec["cb"](ev)

    def ev(self, subj=P, sig=IN, door=DOOR, **kw):
        res = self.cal.result("garage_open")
        return self.cal.evaluate("garage_open", subj, door, self.now, sig,
                                 table_version=res.table_version, **kw)

    def manual_open(self, door=DOOR):
        self.door("opening", door)
        self.door("open", door)

    def manual_close(self, door=DOOR):
        self.door("closing", door)
        self.door("closed", door)

    async def ticks(self, hours):
        for _ in range(int(hours)):
            self.now += timedelta(hours=1)
            await self.cal.async_tick(self.now)

    async def until(self, seconds_from_t0):
        """Hourly ticks up to exactly T0 + seconds (from the current clock)."""
        end = T0 + timedelta(seconds=seconds_from_t0)
        while self.now + timedelta(hours=1) <= end:
            self.now += timedelta(hours=1)
            await self.cal.async_tick(self.now)
        if self.now < end:
            self.now = end
            await self.cal.async_tick(self.now)

    def r(self):
        return self.cal.result("garage_open")


def _hits(rig, n, start_s=0, spacing_s=3600):
    for i in range(n):
        rig.at(start_s + i * spacing_s)
        rig.ev()
        rig.at(start_s + i * spacing_s + 20)
        rig.manual_open()
        rig.at(start_s + i * spacing_s + 400)
        rig.manual_close()


# --------------------------------------------------------------- T3 math


def test_gamma_cdf_matches_plan_worked_table():
    # Plan §T3 worked table (hand-derived oracle values).
    assert DC.gamma_cdf(0.5, 1.69, 1.0) == pytest.approx(0.934, abs=0.002)
    assert DC.gamma_cdf(0.5, 0.69, 1.0) == pytest.approx(0.760, abs=0.002)
    assert DC.gamma_cdf(1.5, 1.69, 1.0) == pytest.approx(0.663, abs=0.002)
    assert DC.gamma_cdf(1.5, 0.69, 1.0) == pytest.approx(0.290, abs=0.002)


def test_prior_derivation_reproduces_the_committed_constant():
    derived = DC.derive_garage_open_prior(const.DECISION_PRIOR_GARAGE_OPEN_V1_INPUTS)
    assert derived == const.DECISION_PRIOR_GARAGE_OPEN_V1
    # D0 audit numbers, by hand: 7.35 d / 30.44 = 0.2415 months.
    assert const.DECISION_PRIOR_GARAGE_OPEN_V1["exposure_months"] == pytest.approx(0.2415, abs=1e-4)


def test_score_counts_each_group_once():
    table = {"base_odds": 1.0, "signals": {"in_car": {"on": 4.0, "off": 0.5},
                                           "house_ble": {"home": 2.0}}}
    s = AA.score({"in_car": "on", "house_ble": "home"}, table)
    assert s == pytest.approx(8.0 / 9.0)  # odds 1*4*2 = 8
    # Unknown signal / state = LR 1.
    assert AA.score({"in_car": "weird"}, table) == pytest.approx(0.5)


# ------------------------------------------------------------- T1 labels


@pytest.mark.asyncio
async def test_manual_open_after_evaluation_is_a_hit():
    rig = Rig()
    await rig.start()
    rig.ev()
    rig.at(30)
    rig.manual_open()
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] == "hit"


@pytest.mark.asyncio
async def test_open_after_label_window_is_not_a_hit():
    rig = Rig()
    await rig.start()
    rig.ev()
    rig.at(601)
    rig.manual_open()
    ep = rig.cal.latest_episode("garage_open", P, DOOR)
    assert ep["label"] is None
    assert rig.r().misses == 1


@pytest.mark.asyncio
async def test_ura_open_in_ledger_is_not_a_human_label():
    """INV-T2: a URA command within 30 s attributes the change to URA."""
    rig = Rig()
    await rig.start()
    rig.ev()
    rig.at(10)
    rig.cal.note_ura_command(DOOR, "open_cover", rig.now, "auto_open_auto")
    rig.at(40)  # 30 s after the note: still URA
    rig.manual_open()
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] is None


@pytest.mark.asyncio
async def test_ura_note_older_than_30s_is_manual():
    rig = Rig()
    await rig.start()
    rig.ev()
    rig.cal.note_ura_command(DOOR, "open_cover", rig.now, "x")
    rig.at(31)
    rig.manual_open()
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] == "hit"


@pytest.mark.asyncio
async def test_ura_context_is_not_a_human_label():
    ctx = load("ura_context")
    rig = Rig()
    await rig.start()
    rig.ev()
    rig.at(30)
    rig.cal.note_state_change(DOOR, "closed", "opening", rig.now, ctx.ura_write_context())
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] is None


@pytest.mark.asyncio
async def test_transitional_and_unknown_states_are_never_actions():
    rig = Rig()
    await rig.start()
    rig.ev()
    rig.at(30)
    rig.door("unavailable")
    rig.door("open")  # unavailable -> open: not out of settled closed
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] is None


@pytest.mark.asyncio
async def test_passive_false_after_window_and_out_of_scope():
    rig = Rig()
    await rig.start()
    rig.ev(sig=IN)
    rig.ev(subj=Q, sig=OUT)
    await rig.ticks(1)  # 3600 s > gap 180 + window 600
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] == "false"
    assert rig.cal.latest_episode("garage_open", Q, DOOR)["label"] == "out_of_scope"


@pytest.mark.asyncio
async def test_episode_with_door_open_at_peak_is_unlabelable():
    rig = Rig()
    rig.states[DOOR] = FakeState(DOOR, "open")
    await rig.start()
    rig.ev()
    await rig.ticks(1)
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] == "unlabelable"


@pytest.mark.asyncio
async def test_co_arrival_is_one_hit_group():
    rig = Rig()
    await rig.start()
    rig.ev(subj=P)
    rig.at(60)
    rig.ev(subj=Q)
    rig.at(90)
    rig.manual_open()
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] == "hit"
    assert rig.cal.latest_episode("garage_open", Q, DOOR)["label"] == "hit"
    assert rig.r().hits == 1


@pytest.mark.asyncio
async def test_passive_false_co_arrivals_are_one_group():
    rig = Rig()
    await rig.start()
    rig.ev(subj=P)
    rig.at(100)
    rig.ev(subj=Q)
    await rig.ticks(1)
    assert rig.r().falses == 1


@pytest.mark.asyncio
async def test_sibling_target_episode_becomes_unlabelable():
    rig = Rig(doors=(DOOR, DOOR2))
    await rig.start()
    rig.ev(door=DOOR)
    rig.ev(door=DOOR2)
    rig.at(30)
    rig.manual_open(DOOR)
    assert rig.cal.latest_episode("garage_open", P, DOOR2)["label"] == "unlabelable"


@pytest.mark.asyncio
async def test_manual_close_after_ura_open_is_a_false_reversal():
    rig = Rig()
    await rig.start()
    rig.ev(acted=True)
    rig.cal.note_ura_command(DOOR, "open_cover", rig.now, "auto_open_auto")
    rig.door("opening")
    rig.door("open")
    rig.at(299)
    rig.manual_close()
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] == "false"


@pytest.mark.asyncio
async def test_manual_close_after_reversal_window_is_not_a_label():
    rig = Rig()
    await rig.start()
    rig.ev(acted=True)
    rig.cal.note_ura_command(DOOR, "open_cover", rig.now, "auto_open_auto")
    rig.door("opening")
    rig.door("open")
    rig.at(301)
    rig.manual_close()
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] is None


@pytest.mark.asyncio
async def test_acted_without_outcome_is_unconfirmed_not_counted():
    rig = Rig()
    await rig.start()
    rig.ev(acted=True)
    await rig.ticks(1)
    r = rig.r()
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] == "unconfirmed"
    assert (r.hits, r.falses, r.unconfirmed) == (0, 0, 1)


@pytest.mark.asyncio
async def test_prompt_and_fail_safe_outcomes():
    rig = Rig()
    await rig.start()
    rig.ev(subj=P)
    rig.ev(subj=Q)
    assert rig.cal.note_outcome("garage_open", P, DOOR, "prompt_yes", rig.now)
    assert rig.cal.note_outcome("garage_open", Q, DOOR, "prompt_no", rig.now)
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] == "hit"
    assert rig.cal.latest_episode("garage_open", Q, DOOR)["label"] == "false"
    # Fail-safe with no episode = a MISS.
    rig.cal.note_outcome("garage_open", "person.nobody", DOOR, "fail_safe_open", rig.now)
    assert rig.r().misses == 1


# ---------------------------------------------------------- T2 graduation


@pytest.mark.asyncio
async def test_graduates_at_30_hits_and_7_days_with_undo_page():
    rig = Rig()
    await rig.start()
    _hits(rig, 30)  # 30 h of arrivals
    await rig.ticks(7 * 24)
    r = rig.r()
    assert r.state == "graduated"
    assert r.threshold == pytest.approx(0.50)
    grad = [p for p in rig.pages if p["key"] == "graduated:garage_open"]
    assert len(grad) == 1
    assert grad[0]["actions"] == [{"action": "URA_TRAINING|garage_open|off", "title": "Undo"}]
    # Undo
    assert rig.cal.handle_action("URA_TRAINING|garage_open|off", rig.now)
    assert rig.r().state == "off" and rig.r().threshold is None


@pytest.mark.asyncio
async def test_29_hits_does_not_graduate():
    rig = Rig()
    await rig.start()
    _hits(rig, 29)
    await rig.ticks(8 * 24)
    r = rig.r()
    assert r.state == "training" and r.threshold is None
    assert "positives_below_min" in r.blocked_by


@pytest.mark.asyncio
async def test_under_7_days_does_not_graduate(monkeypatch):
    # Isolate the days rule: at 7 d of exposure p_local is ~0.497 (< 0.5).
    monkeypatch.setattr(DC, "TRAINING_LOCAL_MIN_P", 0.0)
    rig = Rig()
    await rig.start()
    _hits(rig, 30, spacing_s=600)
    await rig.until(7 * 86400 - 1)  # registered at T0: 6 d 23:59:59
    assert rig.r().state == "training"
    assert "days_below_min" in rig.r().blocked_by
    await rig.until(7 * 86400)
    assert rig.r().state == "graduated"


@pytest.mark.asyncio
async def test_bar_099_blocks_graduation(monkeypatch):
    monkeypatch.setattr(DC, "GRAD_CONFIDENCE_ACCESS", 0.99)
    rig = Rig()
    await rig.start()
    _hits(rig, 30)
    await rig.ticks(8 * 24)
    assert rig.r().state == "training"
    assert "rate_above_target" in rig.r().blocked_by


@pytest.mark.asyncio
async def test_target_zero_never_hands_out_a_threshold():
    rig = Rig(target=0.0)
    await rig.start()
    _hits(rig, 30)
    await rig.ticks(8 * 24)
    assert rig.r().threshold is None
    assert rig.r().state == "training"


@pytest.mark.asyncio
async def test_huge_target_still_needs_positives_and_days():
    rig = Rig(target=1000.0)
    await rig.start()
    rig.ev()
    await rig.ticks(24)
    assert rig.r().threshold is None


@pytest.mark.asyncio
async def test_unreachable_min_positives_declines_at_21_days_then_accept(monkeypatch):
    monkeypatch.setattr(DC, "TRAINING_MIN_POSITIVES", 10_000)
    rig = Rig()
    await rig.start()
    _hits(rig, 5)
    await rig.until(21 * 86400 - 1)
    assert rig.r().state == "training"
    await rig.until(21 * 86400)
    r = rig.r()
    assert r.state == "declined" and r.threshold is None
    assert r.declined_offer is not None and r.declined_offer["t"] == pytest.approx(0.50)
    assert any(p["key"].startswith("declined:garage_open") for p in rig.pages)
    assert rig.cal.handle_action("URA_TRAINING|garage_open|accept", rig.now)
    assert rig.r().state == "operator_accepted"
    assert rig.r().threshold == pytest.approx(0.50)


@pytest.mark.asyncio
async def test_keep_training_extends_the_window(monkeypatch):
    monkeypatch.setattr(DC, "TRAINING_MIN_POSITIVES", 10_000)
    rig = Rig()
    await rig.start()
    await rig.until(21 * 86400)
    assert rig.r().state == "declined"
    assert rig.cal.keep_training("garage_open", rig.now)
    await rig.until(42 * 86400 - 1)
    assert rig.r().state == "training"
    await rig.until(42 * 86400)
    assert rig.r().state == "declined"


# -------------------------------------------------------- T2 lifecycle


@pytest.mark.asyncio
async def test_restart_with_same_hash_keeps_clock_and_ledger():
    store = _Store()
    rig = Rig(store=store)
    await rig.start()
    _hits(rig, 3)
    await rig.ticks(24)
    reg_at = rig.cal._decisions["garage_open"].registered_at
    rig2 = Rig(store=_Store(store.data))
    rig2.now = rig.now
    await rig2.start()
    d2 = rig2.cal._decisions["garage_open"]
    assert d2.registered_at == reg_at
    assert rig2.r().hits == 3
    assert not any(p["key"].startswith("hash_reset") for p in rig2.pages)


@pytest.mark.asyncio
async def test_changed_hash_resets_and_pages():
    store = _Store()
    rig = Rig(store=store)
    await rig.start()
    _hits(rig, 3)
    await rig.ticks(1)
    rig2 = Rig(store=_Store(store.data))
    rig2.now = rig.now
    await rig2.start(label_window_s=900)
    assert rig2.r().hits == 0
    assert any(p["key"] == "hash_reset:garage_open" for p in rig2.pages)


@pytest.mark.asyncio
async def test_gate_or_target_change_does_not_reset():
    store = _Store()
    rig = Rig(store=store)
    await rig.start()
    _hits(rig, 3)
    rig2 = Rig(store=_Store(store.data), required=(), target=2.0)
    rig2.now = rig.now
    await rig2.start()
    assert rig2.r().hits == 3


@pytest.mark.asyncio
async def test_store_load_failure_is_unavailable_and_never_saves():
    store = _Store(fail=True)
    rig = Rig(store=store)
    await rig.start()
    assert rig.r().state == "unavailable"
    assert rig.ev() is None
    await rig.ticks(2)
    assert store.saves == 0


@pytest.mark.asyncio
async def test_table_version_moves_only_on_tick():
    rig = Rig()
    await rig.start()
    v0 = rig.r().table_version
    assert v0 == 1
    _hits(rig, 2)
    assert rig.r().table_version == v0
    await rig.ticks(1)
    assert rig.r().table_version == v0 + 1


@pytest.mark.asyncio
async def test_exposure_accrual_caps_a_long_gap():
    rig = Rig()
    await rig.start()
    rig.now += timedelta(hours=10)
    await rig.cal.async_tick(rig.now)
    # Capped at 2 x 60 min = 2 h: 2 / 24 / 30.44 months.
    assert rig.cal._decisions["garage_open"].exposure_months == pytest.approx(
        2 / 24 / 30.44, rel=1e-6)


@pytest.mark.asyncio
async def test_zero_evaluation_tripwire_pages_after_72h():
    rig = Rig()
    await rig.start()
    await rig.ticks(72)
    assert not any(p["key"] == "zero_eval:garage_open" for p in rig.pages)
    await rig.ticks(1)
    assert any(p["key"] == "zero_eval:garage_open" for p in rig.pages)


@pytest.mark.asyncio
async def test_label_listener_is_a_loop_callback():
    from _lockout_harness import assert_loop_callback
    rig = Rig()
    await rig.start()
    assert_loop_callback(rig.listeners[0]["cb"])


@pytest.mark.asyncio
async def test_calibrator_never_calls_a_service():
    """INV-T4."""
    rig = Rig()
    await rig.start()
    _hits(rig, 30)
    rig.ev(acted=True)
    rig.cal.note_outcome("garage_open", P, DOOR, "reversal", rig.now)
    await rig.ticks(8 * 24)
    rig.cal.handle_action("URA_TRAINING|garage_open|off", rig.now)
    assert rig.services.calls == []


@pytest.mark.asyncio
async def test_local_evidence_rule_blocks_at_exactly_7_days():
    """p_local = P(Gamma(0.5, E) <= 1) with E = 7 / 30.44 = 0.230 months:
    erf(sqrt(0.230)) = 0.497 < 0.5, so the prior alone cannot graduate it."""
    rig = Rig()
    await rig.start()
    _hits(rig, 30, spacing_s=600)
    await rig.until(7 * 86400)
    assert rig.r().state == "training"
    assert rig.r().blocked_by == ["local_below_min"]


@pytest.mark.asyncio
async def test_coordinator_manager_hosts_loads_and_ticks_the_calibrator(monkeypatch):
    """Seam C0 wire-in: the CM constructs + publishes the calibrator, loads
    its Store on start and registers the hourly clock that drives ticks."""
    from custom_components.universal_room_automation.domain_coordinators import (
        manager as M,
    )
    from custom_components.universal_room_automation.const import DOMAIN

    hass = SimpleNamespace(data={}, async_create_task=lambda c: tasks.append(c))
    tasks = []
    clocks = []
    monkeypatch.setattr(M, "async_track_time_interval",
                        lambda h, cb, d: (clocks.append((cb, d)), lambda: None)[1])
    cm = M.CoordinatorManager(hass=hass)
    cal = cm.decision_calibrator
    assert hass.data[DOMAIN]["decision_calibrator"] is cal
    loaded = []

    async def _load():
        loaded.append(True)

    ticked = []

    async def _tick(now):
        ticked.append(now)

    monkeypatch.setattr(cal, "async_load", _load)
    monkeypatch.setattr(cal, "async_tick", _tick)
    await cm._async_start_decision_calibrator()
    assert loaded == [True]
    assert clocks[0][1] == timedelta(minutes=60)
    clocks[0][0](None)
    await tasks[0]
    assert len(ticked) == 1


@pytest.mark.asyncio
async def test_cm_async_start_and_stop_drive_the_calibrator(monkeypatch):
    """Wire-in anchors for the two CM call sites (start + stop)."""
    from unittest.mock import MagicMock
    from custom_components.universal_room_automation.domain_coordinators import (
        manager as M,
    )

    hass = MagicMock()
    hass.data = {}
    hass.bus.async_listen_once = MagicMock(return_value=MagicMock())
    hass.async_add_shutdown_job = MagicMock(return_value=MagicMock())
    monkeypatch.setitem(M.CoordinatorManager.async_start.__globals__,
                        "async_track_time_interval", MagicMock(return_value=MagicMock()))

    async def _noop_restore(self):
        self._house_state_restored = False

    monkeypatch.setattr(M.CoordinatorManager, "_async_restore_house_state", _noop_restore)
    monkeypatch.setattr(M.CoordinatorManager, "_wire_house_state_persistence",
                        lambda self: None)
    cm = M.CoordinatorManager(hass)
    calls = []

    async def _load():
        calls.append("load")

    async def _stop():
        calls.append("stop")

    monkeypatch.setattr(cm.decision_calibrator, "async_load", _load)
    monkeypatch.setattr(cm.decision_calibrator, "async_stop", _stop)
    await cm.async_start()
    assert calls == ["load"]
    await cm.async_stop()
    assert calls == ["load", "stop"]


def test_naive_bayes_one_contribution_per_shared_group():
    """INV-G5 in the shared arithmetic: two signals in ONE group contribute
    only the strongest LR (4), never the product (4 x 2 = 8)."""
    table = {"base_odds": 1.0, "signals": {"a": {"on": 4.0}, "b": {"on": 2.0}}}
    s = DC.naive_bayes_score({"a": "on", "b": "on"}, table, {"a": "g", "b": "g"})
    assert s == pytest.approx(4.0 / 5.0)
    s2 = DC.naive_bayes_score({"a": "on", "b": "on"}, table, {"a": "g1", "b": "g2"})
    assert s2 == pytest.approx(8.0 / 9.0)


@pytest.mark.asyncio
async def test_manual_open_after_out_of_scope_episode_is_a_miss_not_a_hit():
    rig = Rig()
    await rig.start()
    rig.ev(sig=OUT)  # gate (in_car) fails
    rig.at(30)
    rig.manual_open()
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] is None
    assert rig.r().misses == 1


@pytest.mark.asyncio
async def test_manual_open_after_episode_with_door_open_at_peak_is_not_a_hit():
    rig = Rig()
    rig.states[DOOR] = FakeState(DOOR, "open")
    await rig.start()
    rig.ev()
    rig.at(10)
    rig.manual_close()
    rig.at(30)
    rig.manual_open()
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] is None


@pytest.mark.asyncio
async def test_recall_rule_blocks_on_its_own(monkeypatch):
    monkeypatch.setattr(DC, "TRAINING_MIN_RECALL", 1.01)
    rig = Rig()
    await rig.start()
    _hits(rig, 30)
    await rig.ticks(8 * 24)
    assert rig.r().state == "training"
    assert "recall_below_min" in rig.r().blocked_by


@pytest.mark.asyncio
async def test_target_zero_is_its_own_blocker(monkeypatch):
    """Isolate the target rule: rate + local bars disabled."""
    monkeypatch.setattr(DC, "GRAD_CONFIDENCE_ACCESS", 0.0)
    monkeypatch.setattr(DC, "TRAINING_LOCAL_MIN_P", 0.0)
    rig = Rig(target=0.0)
    await rig.start()
    _hits(rig, 30)
    await rig.ticks(8 * 24)
    assert rig.cal._decisions["garage_open"].state == "training"
    assert "target_nonpositive" in rig.r().blocked_by


@pytest.mark.asyncio
async def test_result_never_hands_a_threshold_when_target_is_zero():
    rig = Rig(target=0.0)
    await rig.start()
    d = rig.cal._decisions["garage_open"]
    d.state, d.threshold = "operator_accepted", 0.6
    assert rig.r().threshold is None


# ------------------------------------------------- Tier-3 review fix-up


@pytest.mark.asyncio
async def test_manual_close_after_entry_evidence_is_not_a_reversal():
    """A-H2 (calibrator): entry evidence since the URA open makes a manual
    close the driver closing behind them; a later confirm counts."""
    rig = Rig()
    await rig.start()
    rig.ev(acted=True)
    rig.cal.note_ura_command(DOOR, "open_cover", rig.now, "auto_open_auto")
    rig.door("opening")
    rig.door("open")
    rig.at(20)
    assert rig.cal.note_outcome("garage_open", P, DOOR, "entry", rig.now) is True
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] is None
    rig.at(60)
    rig.manual_close()
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] is None
    rig.at(90)
    rig.cal.note_outcome("garage_open", P, DOOR, "confirm", rig.now)
    assert rig.cal.latest_episode("garage_open", P, DOOR)["label"] == "hit"


class _FlushStore(_Store):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.flushed = []

    async def async_save(self, data):
        self.flushed.append(data)


@pytest.mark.asyncio
async def test_async_stop_flushes_the_store_now():
    """B-M1: a reload inside the 5 s delay_save window loses nothing."""
    st = _FlushStore()
    rig = Rig(store=st)
    await rig.start()
    rig.ev()
    await rig.cal.async_stop()
    assert len(st.flushed) == 1
    assert st.flushed[0]["decisions"]["garage_open"]["episodes"]


@pytest.mark.asyncio
async def test_async_stop_does_not_flush_after_a_failed_load():
    st = _FlushStore(fail=True)
    rig = Rig(store=st)
    await rig.cal.async_load()
    await rig.cal.async_stop()
    assert st.flushed == []


@pytest.mark.asyncio
async def test_after_stop_no_save_no_resubscribe_and_hass_slot_dropped():
    st = _FlushStore()
    rig = Rig(store=st)
    rig.cal._hass.data[const.DOMAIN] = {"decision_calibrator": rig.cal}
    await rig.start()
    await rig.cal.async_stop()
    assert rig.listeners == []
    assert "decision_calibrator" not in rig.cal._hass.data[const.DOMAIN]
    saves = st.saves
    rig.ev()
    assert st.saves == saves
    rig.cal.register(rig.spec(), rig.now)
    assert rig.listeners == []
    assert st.saves == saves


@pytest.mark.asyncio
async def test_stop_keeps_a_newer_calibrator_in_hass_data():
    rig = Rig()
    other = object()
    rig.cal._hass.data[const.DOMAIN] = {"decision_calibrator": other}
    await rig.start()
    await rig.cal.async_stop()
    assert rig.cal._hass.data[const.DOMAIN]["decision_calibrator"] is other


@pytest.mark.asyncio
async def test_per_subject_recall_rule_blocks_on_its_own():
    """C-5: every other bar passes; one subject's recall 0.49 (< 0.5) blocks."""
    rig = Rig()
    await rig.start()
    d = rig.cal._decisions["garage_open"]
    m = {"p_meets": 1.0, "p_local": 1.0, "recall": 1.0,
         "recall_by_subject": {P: 1.0, Q: 0.49}}
    assert rig.cal._pass_reasons(d, m, 1000, 1000.0) == ["subject_recall_below_min"]
    m["recall_by_subject"] = {P: 1.0, Q: 1.0}
    assert rig.cal._pass_reasons(d, m, 1000, 1000.0) == []


@pytest.mark.asyncio
async def test_dropped_ura_command_is_not_attributed():
    """D-L1 (calibrator): a dropped ledger note no longer makes a change URA's."""
    rig = Rig()
    await rig.start()
    rig.cal.note_ura_command(DOOR, "open_cover", rig.now, "auto_open_auto")
    assert rig.cal.attribute("garage_open", DOOR, "closed", "opening", rig.now) == "ura"
    rig.cal.drop_ura_command(DOOR, "open_cover", rig.now)
    assert rig.cal.attribute("garage_open", DOOR, "closed", "opening", rig.now) == "manual"
