"""DECISION-TRAINING-MODE-1 v5.109.3 Review C fix-up: anchors for the sites
whose per-site source mutation left the suite green
(docs/reviews/code-review/v5.109.3_review_C.md).

Same real-calibrator rig as test_setup_calibration. Every expected value is
a literal set by hand in the test (never read back from the code under
test). Each test names the site it anchors.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock
from types import SimpleNamespace

import pytest

from test_decision_calibration import DC, P, Q, T0, Rig, _Store, _hits, const
from test_setup_calibration import (
    DID, _SaveSpy, _burst, d_of, drive_in, false_group, guided_rig, guided_start,
    keys, opted,
)

_MOVE = {"id": "m0000000001", "from": 0.80, "to": 0.81, "dir": "up",
         "reason": "false_burst", "at": "2026-12-20T09:00:00+00:00",
         "group": "g1", "from_basis": "default"}
_STEPS = {"drive_in": {P: {"done": True, "episode": "e1", "top_score": 0.79,
                           "at": "2026-12-20T09:00:00+00:00"}}}


def _populate(d):
    """Every carried / persisted field set to a non-default literal."""
    d.point_set_at = T0 + timedelta(hours=3)
    d.opted_in_at = T0 + timedelta(hours=1)
    d.refit_moves = [dict(_MOVE)]
    d.refit_marker = T0 + timedelta(hours=2)
    d.undo_hold = True
    d.at_max_paged = "m0000000001"
    d.accepted_t = 0.77
    d.guided_applied = True
    d.guided_subjects = [P]
    d.deadline_paged = True
    d.setup_steps = {k: {s: dict(v) for s, v in r.items()} for k, r in _STEPS.items()}
    d.day0_attempted_hash = "h-day0"


# ------------------------------------------------ hash-reset carry (:704-717)


@pytest.mark.asyncio
async def test_hash_reset_carries_every_field():
    """Plan §5.2: a changed ledger hash resets evidence only; every field of
    the operating point and its history carries (one assert per carry line)."""
    rig = await opted()
    _populate(d_of(rig))
    rig.cal.register(rig.spec(score_fn_version="arrival_nb_v99"), rig.now)
    d = d_of(rig)
    assert d.ledger_hash == rig.spec(score_fn_version="arrival_nb_v99").ledger_hash()
    assert (d.state, d.point_t, d.basis) == ("operator_accepted", 0.80, "default")
    assert d.point_set_at == T0 + timedelta(hours=3)
    assert d.opted_in_at == T0 + timedelta(hours=1)
    assert d.refit_moves == [_MOVE]
    assert d.undo_hold is True
    assert d.at_max_paged == "m0000000001"
    assert d.accepted_t == 0.77
    assert d.guided_applied is True
    assert d.guided_subjects == [P]
    assert d.deadline_paged is True
    assert d.setup_steps == _STEPS
    assert d.refit_marker is None  # the new ledger starts now


# ------------------------------------------- restart round trip (to_dict/load)


@pytest.mark.asyncio
async def test_restart_round_trips_every_new_field():
    """INV-S6: each additive field survives to_dict -> Store -> load."""
    rig = await opted()
    _populate(d_of(rig))
    payload = rig.cal._payload()
    rig2 = Rig(store=_Store(payload))
    rig2.now = rig.now
    await rig2.start()
    d = d_of(rig2)
    assert d.undo_hold is True
    assert d.setup_steps == _STEPS
    assert d.refit_marker == T0 + timedelta(hours=2)
    assert d.guided_applied is True
    assert d.at_max_paged == "m0000000001"
    assert d.refit_moves == [_MOVE]
    assert d.guided_subjects == [P]
    assert d.deadline_paged is True
    assert d.opted_in_at == T0 + timedelta(hours=1)
    assert d.day0_attempted_hash == "h-day0"
    # v5.109.0 readers: the acting point under its old name.
    assert payload["decisions"][DID]["threshold"] == 0.80
    rig2.cal.turn_off(DID, rig2.now)
    assert rig2.cal._payload()["decisions"][DID]["threshold"] is None


@pytest.mark.asyncio
async def test_undo_hold_survives_restart_no_lower():
    """INV-S3 across a restart: raise 0.80 -> 0.81, Undo -> 0.80 (hold), restart,
    then 12 hits over day 8: the hold still blocks the lower (0.79 without it)."""
    store = _Store()
    rig = await opted(Rig(store=store))
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    mv = d_of(rig).refit_moves[-1]
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|undo|{mv['id']}", rig.now)
    rig2 = Rig(store=_Store(rig.cal._payload()))
    rig2.now = rig.now
    await rig2.start()
    await rig2.until(8 * 86400)
    _hits(rig2, 12, start_s=8 * 86400 + 60)
    await rig2.until(9 * 86400)
    assert rig2.r().threshold == 0.80
    assert keys(rig2, "raise:") == []
    assert d_of(rig2).undo_hold is True


# ------------------------------------------------ guided one-shot (:1550,:1609)


@pytest.mark.asyncio
async def test_guided_fit_is_one_shot_no_hourly_repage():
    """Weak evidence (0.71 - 0.02 < floor 0.70): one guided_weak page, then
    48 hourly ticks with the same subjects page nothing more."""
    rig = guided_rig([Q])
    await guided_start(rig)
    drive_in(rig, 60, 0.71, subj=Q)
    await rig.ticks(48)
    assert len(keys(rig, "guided_weak:")) == 1
    d = d_of(rig)
    assert d.guided_applied is True and d.guided_subjects == [Q]


# ------------------------------------------------------- Undo guards (:1863+)


@pytest.mark.asyncio
async def test_undo_refused_after_store_load_failure():
    rig = await opted()
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    mv = d_of(rig).refit_moves[-1]
    rig.cal._load_failed = True
    assert rig.cal.undo(DID, mv["id"], rig.now) is False
    assert d_of(rig).point_t == 0.81


@pytest.mark.asyncio
async def test_undo_of_an_undo_is_a_noop():
    rig = await opted()
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    mv = d_of(rig).refit_moves[-1]
    assert rig.cal.undo(DID, mv["id"], rig.now) is True
    undo_entry = d_of(rig).refit_moves[-1]
    assert undo_entry["dir"] == "undo"
    assert rig.cal.undo(DID, undo_entry["id"], rig.now) is False
    assert d_of(rig).point_t == 0.80


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [1.5, 0.0, -0.2])
async def test_undo_refuses_out_of_range_from(bad):
    rig = await opted()
    rig.cal.set_operating_point(DID, 0.85, "operator", rig.now, explicit=True)
    mv = d_of(rig).refit_moves[-1]
    mv["from"] = bad
    assert rig.cal.undo(DID, mv["id"], rig.now) is False
    assert d_of(rig).point_t == 0.85


@pytest.mark.asyncio
async def test_undo_saves_now_and_restarts_the_marker():
    rig = Rig(store=_SaveSpy())
    await opted(rig)
    rig.cal.set_operating_point(DID, 0.85, "operator", rig.now, explicit=True)
    mv = d_of(rig).refit_moves[-1]
    before = rig.cal._store.now_saves
    rig.at(3600)
    assert rig.cal.undo(DID, mv["id"], rig.now)
    assert rig.cal._store.now_saves == before + 1
    assert d_of(rig).refit_marker == T0 + timedelta(seconds=3600)


@pytest.mark.asyncio
async def test_undo_of_a_raise_restores_operator_basis():
    """The raise move records from_basis; Undo of it restores `operator`."""
    rig = Rig()
    await rig.start()
    rig.cal.set_operating_point(DID, 0.85, "operator", rig.now, explicit=True)
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    assert (rig.r().threshold, rig.r().basis) == (0.86, "refit")
    mv = d_of(rig).refit_moves[-1]
    assert rig.cal.undo(DID, mv["id"], rig.now)
    assert (rig.r().threshold, rig.r().basis) == (0.85, "operator")


# ------------------------------------------- set_from_steps gates (:1895-1896)


@pytest.mark.asyncio
async def test_set_from_steps_refused_while_off():
    """INV-S3: nothing writes the point while off, the tap included. P is
    measured (0.78 -> fit would be 0.76); Q is owed."""
    rig = guided_rig([P, Q])
    await guided_start(rig)
    drive_in(rig, 60, 0.78)
    rig.cal.turn_off(DID, rig.now)
    assert rig.cal.handle_action(f"URA_TRAINING|{DID}|set_from_steps", rig.now) is False
    assert d_of(rig).point_t == 0.80


@pytest.mark.asyncio
async def test_set_from_steps_refused_after_load_failure():
    rig = guided_rig([P, Q])
    await guided_start(rig)
    drive_in(rig, 60, 0.78)
    rig.cal._load_failed = True
    assert rig.cal.set_from_steps(DID, rig.now) is False
    assert d_of(rig).point_t == 0.80


# ------------------------------------------------------ step credit (:1510)


@pytest.mark.asyncio
async def test_unlisted_person_gets_no_step_credit():
    rig = guided_rig([P])
    await guided_start(rig)
    drive_in(rig, 60, 0.85, subj=Q)
    assert Q not in rig.r().setup_steps["drive_in"]
    assert Q not in d_of(rig).setup_steps["drive_in"]


@pytest.mark.asyncio
async def test_second_drive_in_never_overwrites_a_done_peak():
    rig = guided_rig([P, Q])
    await guided_start(rig)
    drive_in(rig, 60, 0.85)
    drive_in(rig, 2 * 3600, 0.78)
    assert d_of(rig).setup_steps["drive_in"][P]["top_score"] == 0.85


# --------------------------------------------------- marker fallback (:1401)


@pytest.mark.asyncio
async def test_unmarked_record_counts_only_groups_after_the_point_was_set():
    """refit_marker None (a hash reset clears it): the marker falls back to
    point_set_at, so false groups from before the opt-in never raise."""
    rig = Rig()
    await rig.start()
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    assert rig.r().falses == 2
    rig.cal.accept_default(DID, 0.80, rig.now)
    d_of(rig).refit_marker = None
    await rig.ticks(1)
    assert rig.r().threshold == 0.80 and keys(rig, "raise:") == []


# ------------------------------------------------------------------- LOWs


@pytest.mark.asyncio
async def test_default_on_existing_point_records_the_opt_in():
    """:1778 a legacy point with no opt-in instant gets one at accept."""
    rig = await opted()
    d_of(rig).opted_in_at = None
    rig.at(3600)
    assert rig.cal.accept_default(DID, 0.80, rig.now)
    assert d_of(rig).opted_in_at == T0 + timedelta(seconds=3600)


@pytest.mark.asyncio
async def test_refit_moves_trimmed_on_set_and_on_move(monkeypatch):
    monkeypatch.setattr(DC, "REFIT_MOVES_KEPT", 1)
    rig = Rig()
    await rig.start()
    for t in (0.85, 0.86, 0.87):
        rig.cal.set_operating_point(DID, t, "operator", rig.now, explicit=True)
    assert len(d_of(rig).refit_moves) == 1
    d_of(rig).refit_moves = [dict(_MOVE), dict(_MOVE)]
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    assert [m["dir"] for m in d_of(rig).refit_moves] == ["up"]


@pytest.mark.asyncio
async def test_keep_never_touches_a_training_record_with_a_point():
    rig = await opted()
    d_of(rig).state = "training"  # a stored record that never converted
    assert rig.cal.keep_training(DID, rig.now) is False
    assert d_of(rig).extensions == 0


@pytest.mark.asyncio
async def test_health_drifting_at_cap_without_drift():
    rig = Rig()
    await rig.start()
    rig.cal.set_operating_point(DID, 0.99, "operator", rig.now, explicit=True)
    await rig.ticks(1)
    assert d_of(rig).drift is False
    assert rig.r().health == "drifting"


@pytest.mark.asyncio
async def test_setup_view_deadline_and_complete_after_partial_fit():
    """Deadline = opt-in + 7 d; complete once the deadline fit ran on P even
    with Q never measured."""
    rig = guided_rig([P, Q])
    await guided_start(rig)
    assert rig.r().setup_deadline == (T0 + timedelta(days=7)).isoformat()
    drive_in(rig, 60, 0.78)
    assert rig.r().setup_complete is False
    await rig.until(7 * 86400)
    assert rig.r().setup_complete is True


# ------------------------------------------------- Undo button (button.py:93)


@pytest.mark.asyncio
async def test_undo_button_is_created_and_undoes_the_newest_move():
    BTN = pytest.importorskip("custom_components.universal_room_automation.button")
    rig = await opted()
    await _burst(rig, [600, 1800])
    await rig.until(2 * 3600)
    await _burst(rig, [3 * 3600])
    await rig.until(5 * 3600)
    assert rig.r().threshold == 0.82
    hass = MagicMock()
    hass.data = {const.DOMAIN: {"decision_calibrator": rig.cal}}
    hass.config_entries.async_entries.return_value = []
    entry = SimpleNamespace(
        data={const.CONF_ENTRY_TYPE: const.ENTRY_TYPE_COORDINATOR_MANAGER},
        options={}, entry_id="cm", title="CM")
    made = []
    await BTN.async_setup_entry(hass, entry, lambda ents, *a, **k: made.extend(ents))
    btn = {e.entity_id: e for e in made}["button.ura_training_garage_open_undo"]
    await btn.async_press()
    assert rig.r().threshold == 0.81


@pytest.mark.asyncio
async def test_hash_reset_converts_a_pointed_training_record_and_drops_a_stale_offer():
    """Carry LOWs: a stored training record with a point acts after the
    reset; an offer beside a point is not carried (the drain is point-less)."""
    rig = await opted()
    d = d_of(rig)
    d.state, d.offer = "training", {"t": 0.72}
    rig.cal.register(rig.spec(score_fn_version="arrival_nb_v99"), rig.now)
    assert d_of(rig).state == "operator_accepted"
    assert d_of(rig).offer is None
