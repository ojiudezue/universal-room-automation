"""DECISION-TRAINING-MODE-1 rev 4: setup calibration
(docs/planning/PLANNING_decision_training_mode.md §4-§8).

Drives the REAL DecisionCalibrator (same rig as test_decision_calibration)
on an injected store, clock, state tracker and notify spy. Boundaries and
expected thresholds are literals derived by hand in each docstring.

Invariants: INV-S1 no barrier (an operating point keeps acting), INV-S3
bounded moves, INV-S4 never actuates, INV-S5 no deploy-day noise, INV-S6
the v1 Store loads without a migrate.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest

from test_decision_calibration import (  # noqa: F401 (rig reuse)
    AA, DC, DOOR, IN, P, Q, T0, Rig, _Store, _hits, const,
)

DID = "garage_open"


def _step():
    return (DC.SetupStep("drive_in", "Drive in once with your phone"),)


def _peak_score(sig, _table):
    return float(sig.get("p", 0.0))


class _SaveSpy(_Store):
    """A store whose async_save is recorded at CALL time (the rig's hass
    closes the coroutine instead of running it)."""

    def __init__(self, data=None):
        super().__init__(data)
        self.now_saves = 0

    def async_save(self, payload):
        self.now_saves += 1
        self.data = payload

        async def _noop():
            return None

        return _noop()


async def opted(rig=None, t=0.80, **over):
    rig = rig or Rig()
    await rig.start(**over)
    assert rig.cal.accept_default(DID, t, rig.now) is True
    return rig


def d_of(rig):
    return rig.cal._decisions[DID]


def keys(rig, prefix):
    return [p["key"] for p in rig.pages if p["key"].startswith(prefix)]


def false_group(rig, at_s, sig=IN, subj=P):
    """An in-scope evaluation with no manual open: a passive FALSE once the
    600 s label window passes (labelled at the next tick)."""
    rig.at(at_s)
    rig.ev(subj=subj, sig=sig)


async def tick_to(rig, seconds):
    await rig.until(seconds)


def guided_rig(subjects, **kw):
    rig = Rig(**kw)
    rig.subjects = list(subjects)
    return rig


async def guided_start(rig, t=0.80, **over):
    over.setdefault("setup_steps", _step())
    over.setdefault("subjects_fn", lambda: list(rig.subjects))
    over.setdefault("score_fn", _peak_score)
    over.setdefault("gate_fn", lambda s: True)
    return await opted(rig, t=t, **over)


def drive_in(rig, at_s, peak, subj=P, door=DOOR):
    """One arrival: evaluated with score ``peak`` then a manual open (a HIT
    whose primary subject is ``subj``)."""
    rig.at(at_s)
    rig.ev(subj=subj, sig={"p": str(peak)}, door=door)
    rig.at(at_s + 20)
    rig.manual_open(door)
    rig.at(at_s + 400)
    rig.manual_close(door)


# ===================================================================== D1


@pytest.mark.asyncio
async def test_real_store_loads_v1_file_no_migrate(tmp_path):
    """INV-S6: the live v1 / minor 1 file (written to disk) loads through
    HA's REAL Store, built by the calibrator from STORE_VERSION /
    STORE_KEY; a major-version mismatch would call the base migrate and
    raise NotImplementedError -> _load_failed."""
    import json

    from homeassistant.core import CoreState

    key = f"{const.DOMAIN}.decision_calibration"
    (tmp_path / ".storage").mkdir()
    (tmp_path / ".storage" / key).write_text(json.dumps({
        "version": 1, "minor_version": 1, "key": key,
        "data": {"decisions": {DID: {
            "ledger_hash": "abc", "registered_at": "2026-12-20T08:00:00-06:00",
            "exposure_months": 0.01, "state": "training", "threshold": None,
            "accepted_t": None, "extensions": 0, "table_version": 1, "lr_table": {},
            "episodes": [], "misses": [], "ledger": [], "offer": None,
            "last_eval_at": None, "last_label_at": None, "decline_paged": False,
            "declined_at": None, "reminder_sent": False,
        }}},
    }))

    async def _executor(fn, *args):
        return fn(*args)

    hass = SimpleNamespace(
        loop=asyncio.get_running_loop(), data={}, state=CoreState.running,
        config=SimpleNamespace(config_dir=str(tmp_path), components=set(),
                               path=lambda *a: str(tmp_path.joinpath(*a))),
        async_add_executor_job=_executor,
    )
    cal = DC.DecisionCalibrator(hass)
    await cal.async_load()
    assert cal._load_failed is False
    assert cal._raw_loaded[DID]["state"] == "training"


def test_new_fields_default_on_v1_record():
    d = DC._Decision(DID)
    d.load({"ledger_hash": "h", "state": "training", "threshold": None})
    assert d.point_t is None and d.basis is None and d.refit_moves == []
    assert d.undo_hold is False and d.setup_steps == {} and d.guided_applied is False
    assert d.day0_attempted_hash is None and d.opted_in_at is None


@pytest.mark.asyncio
async def test_point_acts_day0_no_labels():
    rig = await opted()
    r = rig.r()
    assert (r.state, r.threshold, r.basis) == ("operator_accepted", 0.80, "default")
    for day in (7, 21, 60):
        await rig.until(day * 86400)
        r = rig.r()
        assert (r.state, r.threshold) == ("operator_accepted", 0.80), day


@pytest.mark.asyncio
async def test_point_survives_day21_restart():
    store = _Store()
    rig = await opted(Rig(store=store))
    await rig.until(21 * 86400)
    rig2 = Rig(store=_Store(store.data))
    rig2.now = rig.now
    await rig2.start()
    assert (rig2.r().state, rig2.r().threshold) == ("operator_accepted", 0.80)


@pytest.mark.asyncio
async def test_point_survives_ledger_hash_reset_and_page_says_still_opens():
    store = _Store()
    rig = await opted(Rig(store=store))
    _hits(rig, 2)
    await rig.ticks(1)
    rig2 = Rig(store=_Store(store.data))
    rig2.now = rig.now
    await rig2.start(score_fn_version="arrival_nb_v99")
    r = rig2.r()
    assert r.hits == 0  # evidence restarted
    assert (r.state, r.threshold, r.basis) == ("operator_accepted", 0.80, "default")
    page = [p for p in rig2.pages if p["key"] == f"hash_reset:{DID}"]
    assert len(page) == 1 and "still acts at t=0.80" in page[0]["message"]


@pytest.mark.asyncio
async def test_hash_reset_carries_off_and_says_stays_off():
    store = _Store()
    rig = await opted(Rig(store=store))
    rig.cal.turn_off(DID, rig.now)
    rig2 = Rig(store=_Store(store.data))
    rig2.now = rig.now
    await rig2.start(score_fn_version="arrival_nb_v99")
    assert rig2.r().state == "off" and d_of(rig2).point_t == 0.80
    assert "stays off" in [p for p in rig2.pages if p["key"] == f"hash_reset:{DID}"][0]["message"]


@pytest.mark.asyncio
async def test_default_noop_when_point_set():
    rig = await opted()
    assert rig.cal.set_operating_point(DID, 0.75, "operator", rig.now, explicit=True)
    assert rig.cal.accept_default(DID, 0.80, rig.now) is True
    assert (rig.r().threshold, rig.r().basis) == (0.75, "operator")


@pytest.mark.asyncio
async def test_set_point_refusals_unregistered_target0_loadfail_above_cap_below_floor():
    rig = Rig()
    await rig.start()
    assert rig.cal.set_operating_point("nope", 0.8, "default", rig.now, explicit=True) is False
    assert rig.cal.set_operating_point(DID, 0.991, "operator", rig.now, explicit=True) is False
    assert rig.cal.set_operating_point(DID, 0.69, "default", rig.now, explicit=True) is False
    assert rig.cal.set_operating_point(DID, 0.69, "guided", rig.now, explicit=True) is False
    assert rig.cal.set_operating_point(DID, "x", "operator", rig.now, explicit=True) is False
    assert rig.r().threshold is None and d_of(rig).point_t is None
    # Boundary literals: 0.70 (floor) and 0.99 (cap) are accepted.
    assert rig.cal.set_operating_point(DID, 0.70, "default", rig.now, explicit=True)
    assert rig.cal.set_operating_point(DID, 0.99, "operator", rig.now, explicit=True)
    rig0 = Rig(target=0.0)
    await rig0.start()
    assert rig0.cal.set_operating_point(DID, 0.8, "operator", rig0.now, explicit=True) is False
    rigf = Rig(store=_Store(fail=True))
    await rigf.start()
    assert rigf.cal.set_operating_point(DID, 0.8, "operator", rigf.now, explicit=True) is False
    assert rigf.r().state == "unavailable"


@pytest.mark.asyncio
async def test_operator_below_floor_allowed():
    rig = Rig()
    await rig.start()
    assert rig.cal.set_operating_point(DID, 0.60, "operator", rig.now, explicit=True)
    assert rig.r().threshold == 0.60


@pytest.mark.asyncio
async def test_snap_up_to_grid():
    rig = Rig()
    await rig.start()
    assert rig.cal.set_operating_point(DID, 0.753, "operator", rig.now, explicit=True)
    assert rig.r().threshold == 0.76
    assert rig.cal.set_operating_point(DID, 0.42, "operator", rig.now, explicit=True)
    assert rig.r().threshold == 0.50  # bottom of the grid


@pytest.mark.asyncio
async def test_explicit_set_clears_off():
    rig = await opted()
    rig.cal.turn_off(DID, rig.now)
    assert rig.r().threshold is None
    assert rig.cal.set_operating_point(DID, 0.85, "operator", rig.now, explicit=True)
    assert (rig.r().state, rig.r().threshold) == ("operator_accepted", 0.85)


@pytest.mark.asyncio
async def test_automatic_set_refused_while_off():
    rig = await opted()
    rig.cal.turn_off(DID, rig.now)
    for basis in ("guided", "refit", "history_fit", "graduated"):
        assert rig.cal.set_operating_point(DID, 0.75, basis, rig.now, explicit=False) is False
    assert rig.r().state == "off" and d_of(rig).point_t == 0.80


@pytest.mark.asyncio
async def test_automatic_set_never_opts_in():
    rig = Rig()
    await rig.start()
    assert rig.cal.set_operating_point(DID, 0.80, "history_fit", rig.now, explicit=False) is False
    assert rig.r().state == "training"


@pytest.mark.asyncio
async def test_set_clears_stale_offer():
    rig = Rig()
    await rig.start()
    d = d_of(rig)
    d.offer = {"t": 0.77}
    d.state = "declined"
    d.decline_paged = True
    assert rig.cal.accept_default(DID, 0.80, rig.now)
    assert d.offer is None and d.decline_paged is False and rig.r().state == "operator_accepted"


@pytest.mark.asyncio
async def test_operator_set_uses_async_save():
    store = _SaveSpy()
    rig = Rig(store=store)
    await rig.start()
    assert store.now_saves == 0
    rig.cal.accept_default(DID, 0.80, rig.now)
    assert store.now_saves == 1
    assert store.data["decisions"][DID]["point_t"] == 0.80
    rig.cal.turn_off(DID, rig.now)
    assert store.now_saves == 2
    assert store.data["decisions"][DID]["state"] == "off"


@pytest.mark.asyncio
async def test_never_set_on_register_or_boot():
    store = _Store()
    rig = Rig(store=store)
    await rig.start()
    await rig.until(30 * 86400)
    rig2 = Rig(store=_Store(store.data))
    rig2.now = rig.now
    await rig2.start()
    assert d_of(rig2).point_t is None and rig2.r().state == "training"


@pytest.mark.asyncio
async def test_register_without_default_or_day0_raises():
    rig = Rig()
    await rig.cal.async_load()
    with pytest.raises(ValueError):
        rig.cal.register(rig.spec(default_t=None), rig.now)


@pytest.mark.asyncio
async def test_garage_open_deploy_day_no_page_no_state_change():
    """INV-S5: the live store (training, no point, the v5.109.2 hash) meets
    this cycle's hash bump: evidence restarts silently, no page for 30 d."""
    live = {"decisions": {DID: {
        "ledger_hash": "v5109_2_hash", "registered_at": T0.isoformat(),
        "exposure_months": 0.03, "state": "training", "threshold": None,
        "table_version": 1, "lr_table": {"base_odds": 1.0, "signals": {}},
        "episodes": [], "misses": [], "ledger": [],
    }}}
    rig = Rig(store=_Store(live))
    await rig.start()
    await rig.until(30 * 86400)
    assert rig.pages == []
    r = rig.r()
    assert (r.state, r.threshold, r.basis) == ("training", None, None)


@pytest.mark.asyncio
async def test_accept_default_wrapper_behaviour():
    from homeassistant.util import dt as dt_util

    rig = Rig()
    await rig.start()
    import unittest.mock as um
    with um.patch.object(dt_util, "utcnow", lambda: rig.now):
        assert rig.cal.accept_default(DID, 0.80) is True  # now omitted
    d = d_of(rig)
    assert (d.state, d.point_t, d.basis) == ("operator_accepted", 0.80, "default")
    assert d.opted_in_at is not None
    # Re-fit works on a default point: two false groups -> one raise.
    false_group(rig, 600)
    false_group(rig, 1800)
    await rig.until(4 * 3600)
    assert rig.r().threshold == 0.81 and rig.r().basis == "refit"


@pytest.mark.asyncio
async def test_record_parse_failure_resets_and_pages():
    bad = {"decisions": {DID: {"ledger_hash": "h", "state": "operator_accepted",
                               "point_t": "not-a-number"}}}
    rig = Rig(store=_Store(bad))
    await rig.start()
    assert rig.r().state == "training" and rig.r().threshold is None
    assert keys(rig, "record_reset:") == [f"record_reset:{DID}"]


@pytest.mark.asyncio
async def test_record_point_out_of_range_resets():
    bad = {"decisions": {DID: {"ledger_hash": "h", "state": "operator_accepted",
                               "point_t": 7.0}}}
    rig = Rig(store=_Store(bad))
    await rig.start()
    assert rig.r().threshold is None and keys(rig, "record_reset:")


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["graduated", "operator_accepted"])
async def test_store_v1_record_migrates_keeps_threshold(state):
    """Plan §5.1 legacy rule: a v5.109.0 acting record (no point_t field)
    keeps its threshold as the point, basis legacy, still acting."""
    rig0 = Rig()
    await rig0.start()
    h = rig0.spec().ledger_hash()
    stored = {"decisions": {DID: {
        "ledger_hash": h, "registered_at": T0.isoformat(), "state": state,
        "threshold": 0.66, "accepted_t": 0.66 if state == "operator_accepted" else None,
        "table_version": 1, "lr_table": {"base_odds": 1.0, "signals": {}},
    }}}
    rig = Rig(store=_Store(stored))
    await rig.start()
    r = rig.r()
    assert (r.state, r.threshold, r.basis) == (state, 0.66, "legacy")
    await rig.until(30 * 86400)
    assert rig.r().threshold == 0.66


@pytest.mark.asyncio
async def test_unregistered_decision_absent_from_snapshot():
    store = _Store()
    rig = Rig(store=store)
    await rig.start()
    assert set(rig.cal.snapshot()) == {DID}
    assert set(store.data["decisions"]) == {DID}
    assert rig.cal.result("perimeter_alert").state == "unavailable"


@pytest.mark.asyncio
async def test_no_service_calls_full_run():
    """INV-S4: register -> opt-in -> guided fit -> raise -> undo -> lower ->
    off -> re-opt-in, with a real notify spy: zero service calls."""
    rig = guided_rig([P])
    await guided_start(rig)
    drive_in(rig, 60, 0.78)  # guided -> 0.76
    assert rig.r().basis == "guided"
    for i in range(2):
        rig.at(3600 + i * 900)
        rig.ev(sig={"p": "0.9"})
    await rig.until(3 * 3600)
    mv = d_of(rig).refit_moves[-1]
    assert mv["dir"] == "up"
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|undo|{mv['id']}", rig.now)
    rig.cal.turn_off(DID, rig.now)
    rig.cal.accept_default(DID, 0.80, rig.now)
    assert rig.r().state == "operator_accepted"
    assert rig.pages and rig.services.calls == []


# ===================================================================== D2


async def _burst(rig, offsets):
    for s in offsets:
        false_group(rig, s)


@pytest.mark.asyncio
async def test_three_false_groups_two_raises():
    """Target 1/month: expected = 1 x 14 / 30.44 = 0.46; drift needs
    > 3 x 0.46 = 1.38 groups, so group 1 alone raises nothing, groups 2
    and 3 each raise once: 0.80 -> 0.81 -> 0.82."""
    rig = await opted()
    false_group(rig, 3600)
    await rig.until(3 * 3600)
    assert rig.r().threshold == 0.80
    false_group(rig, 25 * 3600)
    await rig.until(27 * 3600)
    assert rig.r().threshold == 0.81
    false_group(rig, 49 * 3600)
    await rig.until(72 * 3600)
    assert rig.r().threshold == 0.82
    assert len(keys(rig, "raise:")) == 2


@pytest.mark.asyncio
async def test_raise_once_per_new_false_group():
    rig = await opted()
    await _burst(rig, [600, 1800, 2400])  # three groups, one tick
    await rig.until(2 * 3600)
    assert rig.r().threshold == 0.81  # one move per tick, groups spent


@pytest.mark.asyncio
async def test_no_raise_while_window_stale():
    rig = await opted()
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    assert rig.r().threshold == 0.81
    await rig.ticks(24)
    assert rig.r().threshold == 0.81
    assert len([m for m in d_of(rig).refit_moves if m["dir"] == "up"]) == 1


@pytest.mark.asyncio
async def test_burst_across_midnight_one_raise():
    """T0 08:00. Group A at 23:10 (labelled at the 00:00 tick, alone: no
    drift), group B at 23:55 (labelled 01:00: 2 groups -> one raise). The
    date change never re-pages."""
    rig = await opted()
    false_group(rig, 15 * 3600 + 600)   # 23:10
    false_group(rig, 15 * 3600 + 3300)  # 23:55
    await rig.until(16 * 3600)
    assert rig.r().threshold == 0.80
    await rig.until(18 * 3600)
    assert rig.r().threshold == 0.81
    assert len(keys(rig, "raise:")) == 1


@pytest.mark.asyncio
async def test_raise_at_cap_pages_at_max_no_move():
    rig = Rig()
    await rig.start()
    rig.cal.set_operating_point(DID, 0.99, "operator", rig.now, explicit=True)
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    assert rig.r().threshold == 0.99
    assert len(keys(rig, "at_max:")) == 1
    false_group(rig, 3 * 3600)
    await rig.until(5 * 3600)
    assert len(keys(rig, "at_max:")) == 1  # once per move id
    assert rig.r().state == "operator_accepted"


@pytest.mark.asyncio
async def test_page_keyed_on_move_id():
    rig = await opted()
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    mv = d_of(rig).refit_moves[-1]
    page = [p for p in rig.pages if p["key"] == f"raise:{mv['id']}"]
    assert len(page) == 1
    assert [a["action"] for a in page[0]["actions"]] == [
        f"URA_TRAINING|{DID}|undo|{mv['id']}", f"URA_TRAINING|{DID}|off"]


async def _lower_rig(n_hits, **rig_kw):
    """8 days of exposure first (p_local = erf(sqrt(E)) >= 0.5 needs
    E >= 0.2275 months = 6.93 days), then ``n_hits`` hit groups."""
    rig = await opted(Rig(**rig_kw))
    await rig.until(8 * 86400)
    _hits(rig, n_hits, start_s=8 * 86400 + 60)
    return rig


@pytest.mark.asyncio
async def test_lower_needs_min_labels_not_30_positives():
    rig = await _lower_rig(9)
    await rig.until(9 * 86400)
    assert rig.r().threshold == 0.80  # 9 < 10
    _hits(rig, 1, start_s=9 * 86400 + 60)
    await rig.until(9 * 86400 + 3600)
    assert rig.r().threshold == 0.79 and rig.r().basis == "refit"
    assert keys(rig, "raise:") == []  # lowering never pages


@pytest.mark.asyncio
@pytest.mark.parametrize("bar", ["GRAD_CONFIDENCE_ACCESS", "TRAINING_LOCAL_MIN_P",
                                 "TRAINING_MIN_RECALL"])
async def test_lower_test_each_bar_blocks_on_its_own(monkeypatch, bar):
    """The lower test is three conjuncts; each, made unreachable (1.01) with
    the other two at their defaults, blocks the lower on its own."""
    monkeypatch.setattr(DC, bar, 1.01)
    rig = await _lower_rig(10)
    await rig.until(9 * 86400)
    assert rig.r().threshold == 0.80


@pytest.mark.asyncio
async def test_keep_training_never_touches_an_operating_point():
    rig = await opted()
    assert rig.cal.keep_training(DID, rig.now) is False
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|keep", rig.now) is False
    assert (rig.r().state, rig.r().threshold) == ("operator_accepted", 0.80)


@pytest.mark.asyncio
async def test_legacy_declined_record_drains_by_accept():
    """v5.109.0 drain: a stored `declined` record with an offer is accepted
    from the page (basis operator); no new declines are ever made."""
    rig0 = Rig()
    await rig0.start()
    stored = {"decisions": {DID: {
        "ledger_hash": rig0.spec().ledger_hash(), "registered_at": T0.isoformat(),
        "state": "declined", "threshold": None, "offer": {"t": 0.72},
        "declined_at": T0.isoformat(), "decline_paged": True,
        "table_version": 1, "lr_table": {"base_odds": 1.0, "signals": {}},
    }}}
    rig = Rig(store=_Store(stored))
    await rig.start()
    assert rig.r().state == "declined"
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|accept", rig.now)
    r = rig.r()
    assert (r.state, r.threshold, r.basis, r.declined_offer) == (
        "operator_accepted", 0.72, "operator", None)


@pytest.mark.asyncio
async def test_no_decline_at_21_days_without_optin():
    rig = Rig()
    await rig.start()
    _hits(rig, 3)
    await rig.until(43 * 86400)
    assert rig.r().state == "training" and rig.pages == []


@pytest.mark.asyncio
async def test_lower_one_step_per_tick():
    rig = await _lower_rig(25)
    await rig.until(10 * 86400)
    assert rig.r().threshold == 0.79  # the 25 labels pre-date the move


@pytest.mark.asyncio
async def test_lower_never_below_floor():
    rig = Rig()
    await rig.start()
    rig.cal.set_operating_point(DID, 0.70, "default", rig.now, explicit=True)
    await rig.until(8 * 86400)
    _hits(rig, 12, start_s=8 * 86400 + 60)
    await rig.until(10 * 86400)
    assert rig.r().threshold == 0.70


@pytest.mark.asyncio
async def test_undo_restores_and_holds_until_new_false():
    rig = await opted()
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    mv = d_of(rig).refit_moves[-1]
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|undo|{mv['id']}", rig.now)
    assert (rig.r().threshold, rig.r().basis) == (0.80, "default")
    assert d_of(rig).undo_hold is True
    # 12 hits over 8 days: the hold blocks the lower.
    await rig.until(8 * 86400)
    _hits(rig, 12, start_s=8 * 86400 + 60)
    await rig.until(9 * 86400)
    assert rig.r().threshold == 0.80 and d_of(rig).undo_hold is True
    false_group(rig, 9 * 86400 + 60)
    await rig.until(9 * 86400 + 3 * 3600)
    assert d_of(rig).undo_hold is False


@pytest.mark.asyncio
async def test_undo_stale_move_id_noop():
    rig = await opted()
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    first = d_of(rig).refit_moves[-1]["id"]
    await _burst(rig, [3 * 3600])
    await rig.until(5 * 3600)
    assert rig.r().threshold == 0.82
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|undo|{first}", rig.now) is False
    assert rig.r().threshold == 0.82
    last = d_of(rig).refit_moves[-1]["id"]
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|undo|{last}", rig.now) is True
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|undo|{last}", rig.now) is False


@pytest.mark.asyncio
async def test_undo_routed_nm_and_button():
    BTN = pytest.importorskip("custom_components.universal_room_automation.button")
    from test_garage_auto_open_d4 import NM_MOD

    for route in ("nm", "button"):
        rig = await opted()
        await _burst(rig, [600, 1800])
        await rig.until(2 * 3600)
        mv = d_of(rig).refit_moves[-1]
        hass = SimpleNamespace(data={const.DOMAIN: {"decision_calibrator": rig.cal}},
                               async_create_task=lambda c: c.close())
        if route == "nm":
            NM_MOD.NotificationManager._handle_companion_action(
                SimpleNamespace(hass=hass),
                SimpleNamespace(data={"action": f"URA_TRAINING|{DID}|undo|{mv['id']}"}))
        else:
            btn = BTN.DecisionTrainingButton.__new__(BTN.DecisionTrainingButton)
            btn.hass = SimpleNamespace(data={BTN.DOMAIN: {"decision_calibrator": rig.cal}})
            btn._decision_id = DID
            btn._verb = "undo"
            await btn.async_press()
        assert rig.r().threshold == 0.80, route
        assert d_of(rig).refit_moves[-1]["dir"] == "undo", route


@pytest.mark.asyncio
async def test_undo_parser_three_parts():
    rig = await opted()
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    mid = d_of(rig).refit_moves[-1]["id"]
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|undo", rig.now) is False
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|off|{mid}", rig.now) is False
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|undo|{mid}|x", rig.now) is False
    assert rig.r().threshold == 0.81
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|undo|{mid}", rig.now) is True
    assert rig.r().threshold == 0.80


@pytest.mark.asyncio
async def test_graduated_refit_not_overwritten_next_tick():
    rig = Rig()
    await rig.start()
    d = d_of(rig)
    d.state, d.point_t, d.basis = "graduated", 0.75, "legacy"
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    assert rig.r().threshold == 0.76
    await rig.ticks(48)
    assert (rig.r().state, rig.r().threshold) == ("graduated", 0.76)


@pytest.mark.asyncio
async def test_point_metrics_present_at_default_point():
    rig = await opted()
    await rig.ticks(1)
    r = rig.r()
    assert r.p_meets_target is not None and r.p_local is not None
    assert r.false_per_month_ucb95 is not None and r.recall_at_threshold == 0.0


@pytest.mark.asyncio
async def test_health_states():
    rig = Rig()
    await rig.start()
    await rig.ticks(1)
    assert rig.r().health == "not_opted_in"
    rig.cal.accept_default(DID, 0.80, rig.now)
    _hits(rig, 1, start_s=2 * 3600)
    await rig.until(3 * 3600)
    assert rig.r().health == "ok"
    rig.cal.note_override(DID, 0.85)
    assert rig.r().health == "overridden" and rig.r().overridden_by_consumer is True
    rig.cal.note_override(DID, None)
    false_group(rig, 3 * 3600 + 60)
    false_group(rig, 3 * 3600 + 1000)
    await rig.until(4 * 3600)
    assert rig.r().health == "drifting"
    rig.cal.turn_off(DID, rig.now)
    assert rig.r().health == "off"
    rig2 = await opted()
    await rig2.ticks(73)
    assert rig2.r().health == "silent"


@pytest.mark.asyncio
async def test_health_watch_when_recall_under_floor():
    """A hit group whose score is under the point: recall 0 < 0.5."""
    rig = await opted(t=0.95)
    rig.ev(sig={"phone_gps": "far", "in_car": "on", "house_ble": "away"})
    rig.at(20)
    rig.manual_open()
    await rig.ticks(1)
    assert rig.r().hits == 1 and rig.r().health == "watch"
    assert rig.r().score == 0.0


@pytest.mark.asyncio
async def test_score_oracle():
    """score = target / max(measured, target) x recall. 1 hit above the
    point, 0 falses: 1 / max(0, 1) x 1.0 = 1.0."""
    rig = await opted(t=0.70)
    _hits(rig, 1)
    await rig.ticks(1)
    assert rig.r().score == 1.0


@pytest.mark.asyncio
async def test_override_reported_and_refit_continues():
    rig = await opted()
    rig.cal.note_override(DID, 0.55)  # override below the floor: display only
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    r = rig.r()
    assert r.overridden_by_consumer is True and r.override_t == 0.55
    assert r.threshold == 0.81  # the house's own number keeps re-fitting


@pytest.mark.asyncio
async def test_refit_never_turns_off():
    """Two false groups every hour for 40 h: one raise per tick up to the
    cap (0.80 + 19 steps = 0.99), then at-max pages; never non-acting."""
    rig = await opted()
    for h in range(40):
        false_group(rig, h * 3600 + 600)
        false_group(rig, h * 3600 + 1800)
        await rig.until((h + 1) * 3600)
    r = rig.r()
    assert r.state == "operator_accepted" and r.threshold == 0.99
    assert len(keys(rig, "raise:")) == 19


@pytest.mark.asyncio
async def test_turn_off_keeps_point_then_accept_default_acts_again():
    rig = await opted()
    rig.cal.set_operating_point(DID, 0.75, "operator", rig.now, explicit=True)
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|off", rig.now)
    assert (rig.r().state, rig.r().threshold) == ("off", None)
    assert d_of(rig).point_t == 0.75
    await _burst(rig, [600, 1800])
    await rig.until(3 * 3600)
    assert d_of(rig).point_t == 0.75  # no automatic move while off
    assert rig.cal.accept_default(DID, 0.80, rig.now)
    assert (rig.r().state, rig.r().threshold) == ("operator_accepted", 0.75)


@pytest.mark.asyncio
async def test_guided_fit_never_overrides_operator_basis():
    rig = guided_rig([P])
    await guided_start(rig)
    rig.cal.set_operating_point(DID, 0.85, "operator", rig.now, explicit=True)
    drive_in(rig, 60, 0.74)
    assert (rig.r().threshold, rig.r().basis) == (0.85, "operator")
    assert d_of(rig).guided_applied is True


@pytest.mark.asyncio
async def test_silence_pages_only_after_optin():
    rig = Rig()
    await rig.start()
    await rig.ticks(200)
    assert keys(rig, "zero_") == []
    rig.cal.accept_default(DID, 0.80, rig.now)
    await rig.ticks(72)
    assert keys(rig, "zero_") == []  # counted from the opt-in
    await rig.ticks(1)
    assert sorted(keys(rig, "zero_")) == [f"zero_eval:{DID}", f"zero_label:{DID}"]


@pytest.mark.asyncio
async def test_no_silence_page_while_off():
    rig = await opted()
    rig.cal.turn_off(DID, rig.now)
    await rig.ticks(100)
    assert keys(rig, "zero_") == []


# ------------------------------------------------------- config extremes


@pytest.mark.asyncio
async def test_extreme_refit_step_zero_disables_moves(monkeypatch):
    monkeypatch.setattr(DC, "REFIT_STEP", 0.0)
    rig = await opted()
    await _burst(rig, [600, 1800, 2400])
    await rig.until(3 * 3600)
    assert rig.r().threshold == 0.80 and d_of(rig).refit_moves == []
    assert keys(rig, "drift:") == [f"drift:{DID}"]  # the plain page instead


@pytest.mark.asyncio
async def test_extreme_min_labels_unreachable(monkeypatch):
    monkeypatch.setattr(DC, "REFIT_MIN_LABELS", 10**6)
    rig = await _lower_rig(15)
    await rig.until(10 * 86400)
    assert rig.r().threshold == 0.80


@pytest.mark.asyncio
async def test_extreme_floor_above_default_refuses_optin(monkeypatch):
    """Inversion floor (0.99) > default point (0.80): the default is below
    the floor, so the opt-in is refused (nothing acts below the floor)."""
    monkeypatch.setattr(DC, "REFIT_FLOOR_ACCESS", 0.99)
    rig = Rig()
    await rig.start()
    assert rig.cal.accept_default(DID, 0.80, rig.now) is False
    assert rig.r().state == "training"
    assert rig.cal.set_operating_point(DID, 0.99, "default", rig.now, explicit=True)
    _hits(rig, 12, start_s=60)
    await rig.until(10 * 86400)
    assert rig.r().threshold == 0.99


@pytest.mark.asyncio
async def test_extreme_target_1000_never_raises():
    rig = await opted(Rig(target=1000.0))
    await _burst(rig, [600 + 300 * i for i in range(20)])
    await rig.until(3 * 3600)
    assert rig.r().threshold == 0.80


@pytest.mark.asyncio
async def test_empty_ledger_tick_is_quiet():
    rig = await opted()
    await rig.ticks(24)
    assert rig.r().threshold == 0.80 and d_of(rig).refit_moves == []


# ===================================================================== D2b


def test_prior_absent_maps_to_nonpresent():
    """Seed prior house_ble: hits {home 20, _other 1}, falses {home 24,
    _other 25}; exposure 7.35 d -> 0.2415 months; s = 1 / 0.2415. The
    absent bucket is spread over (unknown, away): 0.5 hit / 12.5 false each.
    LR(away) = ((1 + 0.5 s)/(21 s + 3)) / ((1 + 12.5 s)/(49 s + 3))."""
    s = 1.0 / 0.2415
    away = ((1 + 0.5 * s) / (21 * s + 3)) / ((1 + 12.5 * s) / (49 * s + 3))
    home = ((1 + 20 * s) / (21 * s + 3)) / ((1 + 24 * s) / (49 * s + 3))
    d = DC._Decision(DID)
    d.spec = Rig().spec()
    table = DC.DecisionCalibrator(None)._derive_table(d)
    hb = table["signals"]["house_ble"]
    assert hb["away"] == pytest.approx(away, rel=1e-5)
    assert hb["unknown"] == pytest.approx(away, rel=1e-5)
    assert hb["home"] == pytest.approx(home, rel=1e-5)
    assert hb["home"] > 1.0 > hb["away"]  # BLE home now outranks away


@pytest.mark.asyncio
async def test_early_state_earns_weight():
    """One hit episode: phone_gps 'approach' early, 'near' at the peak. The
    approach state gets its hit count (it did not under peak-only)."""
    async def lr_after(states):
        rig = Rig()
        await rig.start()
        for i, st in enumerate(states):
            rig.at(i * 30)
            rig.ev(sig={**IN, "phone_gps": st})
        rig.at(len(states) * 30 + 10)
        rig.manual_open()
        await rig.ticks(1)
        return d_of(rig).lr_table["signals"]["phone_gps"]["approach"]

    assert await lr_after(["approach", "near"]) > await lr_after(["near"])


def test_ledger_hash_carries_lr_input_version(monkeypatch):
    spec = Rig().spec()
    h = spec.ledger_hash()
    monkeypatch.setattr(DC, "LR_INPUT_VERSION", "other")
    assert spec.ledger_hash() != h


# ===================================================================== D3


@pytest.mark.asyncio
async def test_wigton_guided_fit_lowers_to_peak_minus_margin():
    """Peak 0.76, margin 0.02 -> 0.74 inside that drive-in (no tick)."""
    rig = guided_rig([Q])
    await guided_start(rig)
    drive_in(rig, 60, 0.76, subj=Q)
    r = rig.r()
    assert (r.threshold, r.basis) == (0.74, "guided")
    page = [p for p in rig.pages if p["key"].startswith("guided:")]
    assert len(page) == 1 and "scored 0.76" in page[0]["message"]
    mv = d_of(rig).refit_moves[-1]
    assert page[0]["actions"] == [{"action": f"URA_TRAINING|{DID}|undo|{mv['id']}",
                                   "title": "Undo"}]
    assert r.setup_steps["drive_in"][Q] == {"done": True, "top_score": 0.76}
    assert r.setup_complete is True


@pytest.mark.asyncio
async def test_guided_fit_floor_pages_weak_evidence():
    """Wigton's 0.71: 0.71 - 0.02 = 0.69 < floor 0.70 -> the floor + a
    weak-evidence page naming the missing signal."""
    rig = guided_rig([Q])
    await guided_start(rig)
    drive_in(rig, 60, 0.71, subj=Q)
    assert rig.r().threshold == 0.70
    weak = [p for p in rig.pages if p["key"].startswith("guided_weak:")]
    assert len(weak) == 1 and "Strongest missing signal" in weak[0]["message"]


@pytest.mark.asyncio
async def test_guided_margin_zero_extreme(monkeypatch):
    monkeypatch.setattr(DC, "GUIDED_MARGIN", 0.0)
    rig = guided_rig([Q])
    await guided_start(rig)
    drive_in(rig, 60, 0.76, subj=Q)
    assert rig.r().threshold == 0.76


@pytest.mark.asyncio
async def test_guided_no_change_when_default_already_lower():
    rig = guided_rig([P])
    await guided_start(rig)
    drive_in(rig, 60, 0.90)
    assert (rig.r().threshold, rig.r().basis) == (0.80, "default")
    assert d_of(rig).guided_applied is True
    assert keys(rig, "guided:") == []


@pytest.mark.asyncio
async def test_step_done_by_labels_only():
    rig = guided_rig([P])
    await guided_start(rig)
    rig.at(60)
    rig.ev(sig={"p": "0.75"})
    await rig.ticks(1)  # passive FALSE (no manual open)
    assert rig.r().setup_steps["drive_in"][P]["done"] is False
    rig.at(2 * 3600)
    rig.ev(sig={"p": "0.75"}, episode_hint="h1")
    assert rig.cal.note_outcome(DID, P, DOOR, "prompt_yes", rig.now, episode_hint="h1")
    assert rig.r().setup_steps["drive_in"][P]["done"] is True


@pytest.mark.asyncio
async def test_confirm_label_completes_step():
    rig = guided_rig([P])
    await guided_start(rig)
    rig.at(60)
    rig.ev(sig={"p": "0.78"}, acted=True)
    assert rig.cal.note_outcome(DID, P, DOOR, "confirm", rig.now, lead_s=12.0)
    assert rig.r().setup_steps["drive_in"][P]["done"] is True
    assert rig.r().threshold == 0.76
    assert rig.cal.latest_episode(DID, P, DOOR)["lead_s"] == 12.0  # garage I3


@pytest.mark.asyncio
async def test_failsafe_open_does_not_complete_step():
    rig = guided_rig([P])
    await guided_start(rig)
    rig.at(60)
    rig.ev(sig={"p": "0.75"})
    assert rig.cal.note_outcome(DID, P, DOOR, "fail_safe_open", rig.now)
    assert rig.cal.latest_episode(DID, P, DOOR)["label"] == "hit"
    await rig.ticks(1)
    assert rig.r().setup_steps["drive_in"][P]["done"] is False
    assert rig.r().threshold == 0.80


@pytest.mark.asyncio
async def test_primary_subject_only_gets_step_credit():
    rig = guided_rig([P, Q])
    await guided_start(rig)
    rig.at(60)
    rig.ev(subj=P, sig={"p": "0.90"})
    rig.ev(subj=Q, sig={"p": "0.75"})
    rig.at(80)
    rig.manual_open()
    steps = rig.r().setup_steps["drive_in"]
    assert steps[P]["done"] is True and steps[Q]["done"] is False
    assert rig.r().threshold == 0.80  # Q still owed: no fit yet


@pytest.mark.asyncio
async def test_new_subject_reopens_and_refits_once():
    rig = guided_rig([P])
    await guided_start(rig)
    drive_in(rig, 60, 0.79)
    assert rig.r().threshold == 0.77
    rig.subjects = [P, Q]
    await rig.ticks(1)
    assert rig.r().setup_steps["drive_in"][Q]["done"] is False
    assert d_of(rig).guided_applied is False
    drive_in(rig, 2 * 3600, 0.75, subj=Q)
    assert (rig.r().threshold, rig.r().basis) == (0.73, "guided")
    drive_in(rig, 3 * 3600, 0.72, subj=Q)  # already done: no third fit
    await rig.ticks(1)
    assert rig.r().threshold == 0.73
    assert len(keys(rig, "guided:")) == 2


@pytest.mark.asyncio
async def test_setup_deadline_partial_fit_offer():
    """Day 7 from opt-in, Q never drove in: the fit runs on P (0.78 ->
    0.76) and NM lists Q with the "set from what we have" tap, once."""
    rig = guided_rig([P, Q])
    await guided_start(rig)
    drive_in(rig, 60, 0.78)
    assert rig.r().threshold == 0.80
    await rig.until(7 * 86400 - 1)
    assert keys(rig, "setup_deadline:") == []
    await rig.until(7 * 86400)
    assert rig.r().threshold == 0.76
    page = [p for p in rig.pages if p["key"] == f"setup_deadline:{DID}"]
    assert len(page) == 1 and Q in page[0]["message"]
    assert page[0]["actions"][0]["action"] == f"URA_TRAINING|{DID}|set_from_steps"
    await rig.ticks(48)
    assert len(keys(rig, "setup_deadline:")) == 1


@pytest.mark.asyncio
async def test_set_from_steps_tap_runs_the_fit_now():
    rig = guided_rig([P, Q])
    await guided_start(rig)
    drive_in(rig, 60, 0.78)
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|set_from_steps", rig.now)
    assert rig.r().threshold == 0.76


# ------------------------------------------------------------ day-0 hook


def _day0_rig(fit):
    rig = Rig()
    rig.calls = 0

    async def day0(hass):
        rig.calls += 1
        return await fit()

    return rig, day0


async def _settle():
    for _ in range(5):
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_day0_fit_runs_once_per_hash_after_optin():
    async def fit():
        return {"t": 0.75, "evidence": "db"}

    rig, day0 = _day0_rig(fit)
    await rig.start(day0_fit=day0)
    await _settle()
    assert rig.calls == 0  # never on register / boot
    rig.cal.accept_default(DID, 0.80, rig.now)
    await _settle()
    assert rig.calls == 1
    assert (rig.r().threshold, rig.r().basis) == (0.75, "history_fit")
    rig.cal.turn_off(DID, rig.now)
    rig.cal.accept_default(DID, 0.80, rig.now)
    await _settle()
    assert rig.calls == 1


@pytest.mark.asyncio
async def test_day0_fit_cancelled_on_stop():
    gate = asyncio.Event()

    async def fit():
        await gate.wait()
        return {"t": 0.75}

    rig, day0 = _day0_rig(fit)
    await rig.start(day0_fit=day0)
    rig.cal.accept_default(DID, 0.80, rig.now)
    await _settle()
    tasks = list(rig.cal._tasks)
    assert len(tasks) == 1
    await rig.cal.async_stop()
    await _settle()
    assert tasks[0].cancelled()
    assert d_of(rig).point_t == 0.80


@pytest.mark.asyncio
async def test_day0_fit_check_and_set_after_await():
    for interfere in ("off", "hash"):
        gate = asyncio.Event()

        async def fit(gate=gate):
            await gate.wait()
            return {"t": 0.75}

        rig, day0 = _day0_rig(fit)
        await rig.start(day0_fit=day0)
        rig.cal.accept_default(DID, 0.80, rig.now)
        await _settle()
        if interfere == "off":
            rig.cal.turn_off(DID, rig.now)
        else:
            rig.cal.register(rig.spec(day0_fit=day0, score_fn_version="v9"), rig.now)
        gate.set()
        await _settle()
        assert d_of(rig).point_t == 0.80, interfere
        assert d_of(rig).basis == "default", interfere


@pytest.mark.asyncio
async def test_day0_fit_timeout_leaves_state(monkeypatch):
    monkeypatch.setattr(DC, "DAY0_FIT_TIMEOUT_S", 0.01)

    async def fit():
        await asyncio.sleep(0.1)
        return {"t": 0.75}

    rig, day0 = _day0_rig(fit)
    await rig.start(day0_fit=day0)
    rig.cal.accept_default(DID, 0.80, rig.now)
    await asyncio.sleep(0.3)  # the fit would have returned by now
    assert rig.calls == 1
    assert (d_of(rig).point_t, d_of(rig).basis) == (0.80, "default")


@pytest.mark.asyncio
async def test_day0_fit_replaces_default_not_guided():
    gate = asyncio.Event()

    async def fit():
        await gate.wait()
        return {"t": 0.75}

    rig, day0 = _day0_rig(fit)
    await rig.start(day0_fit=day0)
    rig.cal.accept_default(DID, 0.80, rig.now)
    await _settle()
    d = d_of(rig)
    d.point_t, d.basis = 0.78, "guided"
    gate.set()
    await _settle()
    assert (d.point_t, d.basis) == (0.78, "guided")


@pytest.mark.asyncio
async def test_day0_only_spec_registers_and_waits_for_optin():
    async def fit():
        return {"t": 0.82}

    rig, day0 = _day0_rig(fit)
    await rig.start(default_t=None, day0_fit=day0)
    await _settle()
    assert rig.calls == 0 and rig.r().state == "training"



# ================================================================ fix-up


@pytest.mark.asyncio
async def test_undo_holds_the_guided_fit():
    """D-H1 / A-M1 repro: A drives in (0.76), day-7 fit to 0.74, Undo back
    to 0.80, then B drives in (0.90): the point stays at 0.80."""
    rig = guided_rig([P, Q])
    await guided_start(rig)
    drive_in(rig, 60, 0.76)
    await rig.until(7 * 86400)
    assert rig.r().threshold == 0.74
    mv = d_of(rig).refit_moves[-1]
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|undo|{mv['id']}", rig.now)
    assert rig.r().threshold == 0.80
    drive_in(rig, 9 * 86400, 0.90, subj=Q)
    await rig.ticks(2)
    assert rig.r().threshold == 0.80
    # The operator's own tap still runs the fit.
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|set_from_steps", rig.now)
    assert rig.r().threshold == 0.74


@pytest.mark.asyncio
async def test_late_person_gets_own_week():
    """A-L1: everyone done early; C listed on day 20 is not paged until
    day 27 (their own SETUP_MAX_DAYS)."""
    rig = guided_rig([P])
    await guided_start(rig)
    drive_in(rig, 60, 0.90)
    await rig.until(20 * 86400)
    rig.subjects = [P, Q]
    await rig.until(20 * 86400 + 3600)
    await rig.until(27 * 86400)
    assert keys(rig, "setup_deadline:") == []
    await rig.until(27 * 86400 + 2 * 3600)
    assert keys(rig, "setup_deadline:") == [f"setup_deadline:{DID}"]


@pytest.mark.asyncio
async def test_undo_of_set_restores_previous_basis():
    """A-L3 / D-L2: undoing an operator / history set restores the earlier
    point under its earlier basis (default), never `operator`."""
    rig = guided_rig([P])
    await guided_start(rig)
    drive_in(rig, 60, 0.78)  # guided -> 0.76
    rig.cal.set_operating_point(DID, 0.85, "operator", rig.now, explicit=True)
    mv = d_of(rig).refit_moves[-1]
    assert rig.cal.undo(DID, mv["id"], rig.now)
    assert (rig.r().threshold, rig.r().basis) == (0.76, "guided")
    # A stored legacy move without from_basis falls back to default.
    rig.cal.set_operating_point(DID, 0.88, "operator", rig.now, explicit=True)
    mv = d_of(rig).refit_moves[-1]
    mv["from_basis"] = None
    assert rig.cal.undo(DID, mv["id"], rig.now)
    assert rig.r().basis == "default"


@pytest.mark.asyncio
async def test_undo_noop_while_off_and_on_corrupt_from():
    rig = await opted()
    rig.cal.set_operating_point(DID, 0.85, "operator", rig.now, explicit=True)
    mv = d_of(rig).refit_moves[-1]
    rig.cal.turn_off(DID, rig.now)
    assert rig.cal.undo(DID, mv["id"], rig.now) is False
    assert d_of(rig).point_t == 0.85
    rig.cal.accept_default(DID, 0.80, rig.now)
    mv["from"] = "garbage"
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|undo|{mv['id']}", rig.now) is False
    assert rig.r().threshold == 0.85


@pytest.mark.asyncio
async def test_raise_from_below_floor_lands_on_floor():
    """D-L1: operator point 0.60 (< floor 0.70) + a false burst: the raise
    ends at 0.70, never at 0.61."""
    rig = Rig()
    await rig.start()
    rig.cal.set_operating_point(DID, 0.60, "operator", rig.now, explicit=True)
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    assert rig.r().threshold == 0.70


@pytest.mark.asyncio
async def test_non_dict_record_resets_and_pages():
    rig = Rig(store=_Store({"decisions": {DID: ["not", "a", "dict"]}}))
    await rig.start()
    assert rig.r().state == "training"
    assert keys(rig, "record_reset:") == [f"record_reset:{DID}"]


@pytest.mark.asyncio
async def test_raise_page_names_typed_override():
    """D-L4: with a typed confidence in force the raise page says so."""
    rig = await opted()
    rig.cal.note_override(DID, 0.85)
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    msg = [p for p in rig.pages if p["key"].startswith("raise:")][0]["message"]
    assert "typed confidence 0.85 is in force" in msg


@pytest.mark.asyncio
async def test_day0_cancelled_by_stop_retries_on_register():
    """B2: a fit cancelled by a stop/restart did not mark the hash; the next
    register (after the restart) runs it again."""
    gate = asyncio.Event()
    calls = []

    async def day0(hass):
        calls.append(1)
        if len(calls) == 1:
            await gate.wait()
        return {"t": 0.75}

    store = _Store()
    rig = Rig(store=store)
    await rig.start(day0_fit=day0)
    rig.cal.accept_default(DID, 0.80, rig.now)
    await _settle()
    await rig.cal.async_stop()
    await _settle()
    rig2 = Rig(store=_Store(store.data))
    rig2.now = rig.now
    await rig2.start(day0_fit=day0)
    await _settle()
    assert len(calls) == 2
    assert (d_of(rig2).point_t, d_of(rig2).basis) == (0.75, "history_fit")
    rig3 = Rig(store=_Store(rig2.cal._payload()))
    await rig3.start(day0_fit=day0)
    await _settle()
    assert len(calls) == 2  # completed once for this hash


@pytest.mark.asyncio
async def test_day0_write_stamped_after_await():
    """B3: the point is stamped with the time after the await."""
    import unittest.mock as um

    from homeassistant.util import dt as dt_util

    async def fit():
        return {"t": 0.75}

    rig, day0 = _day0_rig(fit)
    await rig.start(day0_fit=day0)
    later = rig.now + timedelta(seconds=25)
    with um.patch.object(dt_util, "utcnow", lambda: later):
        rig.cal.accept_default(DID, 0.80, rig.now)
        await _settle()
    assert d_of(rig).point_set_at == later


@pytest.mark.asyncio
async def test_offer_survives_evidence_reset():
    """B4: a stored offer on a decision with no point survives a hash
    reset, so its Accept button still works."""
    stored = {"decisions": {DID: {
        "ledger_hash": "old", "registered_at": T0.isoformat(), "state": "offered",
        "threshold": None, "offer": {"t": 0.74}, "table_version": 1,
        "lr_table": {"base_odds": 1.0, "signals": {}},
    }}}
    rig = Rig(store=_Store(stored))
    await rig.start()
    assert rig.r().declined_offer == {"t": 0.74}
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|accept", rig.now)
    assert rig.r().threshold == 0.74
