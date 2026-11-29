"""CENSUS-AWARENESS-SERIES-1 (D1 of
docs/planning/PLANNING_census_vision_comparison_and_ledger_availability.md).

REAL HA core, REAL PersonCensus (the census replay harness), driven through
``_compute_awareness`` (the method that CONTAINS the series call) and through
``_async_update_census_locked``. The DB is a recorder fake for the writer
tests and the REAL UniversalRoomDatabase (production DDL) for retention.
Oracles are literals: boundaries are written as 59 / 60 / 3599 / 3600 s,
never the imported constants.
"""
from __future__ import annotations

import asyncio
import importlib
from datetime import datetime, timedelta, timezone

import pytest

import _census_vision_harness as H
from test_census_trust_golden import DiagVision, RecordingDB
from test_person_sighting import hass, mods  # noqa: F401 — fixture reuse

SERIES = "census_awareness_series"


class _Clock:
    def __init__(self, t=1_000_000.0):
        self.t = float(t)

    def __call__(self):
        return self.t


async def _world(mods, hass, monkeypatch, freezer, *, vision=None, db=None):  # noqa: F811
    freezer.move_to(H.START)
    w = await H.build(mods, hass, monkeypatch)
    w.vision = vision if vision is not None else DiagVision(3)
    hass.data[H.DOMAIN][mods.const.CROSSING_VISION_HASS_KEY] = w.vision
    w.db = db if db is not None else RecordingDB()
    hass.data[H.DOMAIN]["database"] = w.db
    w.clock = _Clock()
    w.census._series_now_fn = w.clock
    return w


async def _aw(w, guest_cam=1, *, identified=1, total=2):
    """One awareness evaluation through the enclosing method, then let the
    spawned write run."""
    out = w.census._compute_awareness(identified, ["oji"], guest_cam, total)
    await w.hass.async_block_till_done()
    return out


def _rows(w):
    return [c[2] for c in w.db.series_rows()]


# --------------------------------------------------------------- write rule
@pytest.mark.asyncio
async def test_series_writes_on_change_only(mods, hass, monkeypatch, freezer):  # noqa: F811
    w = await _world(mods, hass, monkeypatch, freezer)
    try:
        await _aw(w, 1)
        assert len(_rows(w)) == 1  # first evaluation always writes
        w.clock.t += 120
        await _aw(w, 1)  # same tuple inside the heartbeat: no row
        assert len(_rows(w)) == 1
        await _aw(w, 2)  # tuple change, interval passed: a row
        rows = _rows(w)
        assert len(rows) == 2
        r = rows[1]
        assert r["episode_type"] == SERIES and r["node_id"] == "census:house"
        assert r["window_dedup"] is False
        a = r["attrs"]
        assert (a["guest_cam"], a["guest_vis_raw"], a["healthy"], a["ledger_state"],
                a["identified_count"], a["total"], a["L"], a["R"],
                a["write_reason"]) == (2, 3, True, "known", 1, 2, 5, 2, "change")
        assert a["aware_agreement"] == "close" and a["count_provenance"] == "camera"
        assert a["anchor_kind"] == "empty" and a["known_kind"] == "empty"
        assert "holders" not in a  # holders ride first / transition rows only
        assert rows[0]["attrs"]["holders"] == ["binary_sensor.a", "binary_sensor.b"]
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_throttle_discharges_latest_tuple(mods, hass, monkeypatch, freezer):  # noqa: F811
    """A burst of 10 changes inside 60 s writes 1 row now and, at the first
    evaluation after the interval, 1 row holding the LAST tuple."""
    w = await _world(mods, hass, monkeypatch, freezer)
    try:
        await _aw(w, 0)
        assert len(_rows(w)) == 1
        for k in range(1, 11):
            w.clock.t += 5.0  # 5..50 s after the first row
            await _aw(w, k)
        assert len(_rows(w)) == 1  # all throttled
        w.clock.t = 1_000_000.0 + 59
        await _aw(w, 10)
        assert len(_rows(w)) == 1  # 59 s: still inside the interval
        w.clock.t = 1_000_000.0 + 60
        await _aw(w, 10)  # the discharge: latest tuple
        rows = _rows(w)
        assert len(rows) == 2 and rows[1]["attrs"]["guest_cam"] == 10
        assert rows[1]["attrs"]["write_reason"] == "change"
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_state_transition_bypasses_throttle(mods, hass, monkeypatch, freezer):  # noqa: F811
    w = await _world(mods, hass, monkeypatch, freezer)
    try:
        await _aw(w, 1)
        w.clock.t += 1  # inside the 60 s throttle
        w.vision.ledger_state = "unknown"
        await _aw(w, 1)
        rows = _rows(w)
        assert len(rows) == 2
        a = rows[1]["attrs"]
        assert a["ledger_state"] == "unknown" and a["write_reason"] == "state_transition"
        assert a["holders"] == ["binary_sensor.a", "binary_sensor.b"]
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_heartbeat_boundary(mods, hass, monkeypatch, freezer):  # noqa: F811
    w = await _world(mods, hass, monkeypatch, freezer)
    try:
        await _aw(w, 1)
        w.clock.t = 1_000_000.0 + 3599
        await _aw(w, 1)
        assert len(_rows(w)) == 1
        w.clock.t = 1_000_000.0 + 3600
        await _aw(w, 1)
        rows = _rows(w)
        assert len(rows) == 2 and rows[1]["attrs"]["write_reason"] == "heartbeat"
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_heartbeat_zero_is_off(mods, hass, monkeypatch, freezer):  # noqa: F811
    w = await _world(mods, hass, monkeypatch, freezer)
    monkeypatch.setattr(mods.const, "CENSUS_AWARENESS_SERIES_HEARTBEAT_S", 0)
    try:
        await _aw(w, 1)
        w.clock.t += 10 ** 6
        await _aw(w, 1)
        assert len(_rows(w)) == 1
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_kill_switch_writes_nothing(mods, hass, monkeypatch, freezer):  # noqa: F811
    w = await _world(mods, hass, monkeypatch, freezer)
    monkeypatch.setattr(mods.const, "CENSUS_AWARENESS_SERIES_ENABLED", False)
    try:
        await _aw(w, 1)
        assert _rows(w) == []
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_unknown_ledger_row_carries_reason(mods, hass, monkeypatch, freezer):  # noqa: F811
    """Discriminating: unknown ledger -> ledger_state unknown, guest_vis_raw
    null, the reason on the row."""
    vision = H.FakeVision(None, healthy=True, state="unknown")
    vision.ledger_diagnostics = lambda: {
        "state": "unknown", "L": None, "R": None, "unknown_reason": "boot",
        "last_anchor": None, "last_anchor_kind": None, "known_kind": None,
        "holders": []}
    w = await _world(mods, hass, monkeypatch, freezer, vision=vision)
    try:
        await _aw(w, 1)
        (row,) = _rows(w)
        a = row["attrs"]
        assert (a["ledger_state"], a["guest_vis_raw"], a["unknown_reason"],
                a["vision_status"], a["L"]) == ("unknown", None, "boot",
                                                "unknown_ledger", None)
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_guest_vis_raw_is_pre_healthy_gate(mods, hass, monkeypatch, freezer):  # noqa: F811
    """guest_vis_raw is the ledger value BEFORE the healthy gate; the
    awareness value itself still treats the unhealthy source as missing."""
    w = await _world(mods, hass, monkeypatch, freezer,
                     vision=DiagVision(4, healthy=False))
    try:
        out = await _aw(w, 1)
        (row,) = _rows(w)
        assert row["attrs"]["guest_vis_raw"] == 4 and row["attrs"]["healthy"] is False
        assert out["aware_vision_status"] == "dark"
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_in_boot_window_tag(mods, hass, monkeypatch, freezer):  # noqa: F811
    w = await _world(mods, hass, monkeypatch, freezer)
    try:
        presence = w.presence
        monkeypatch.setattr(presence, "_boot_settle_done", False, raising=False)
        from types import SimpleNamespace

        hass.data[H.DOMAIN]["coordinator_manager"] = SimpleNamespace(
            coordinators={"presence": presence}, house_state="home_day")
        await _aw(w, 1)
        monkeypatch.setattr(presence, "_boot_settle_done", True, raising=False)
        w.clock.t += 120
        await _aw(w, 2)
        rows = _rows(w)
        assert [r["attrs"]["in_boot_window"] for r in rows] == [True, False]
    finally:
        await H.R.teardown(w.rig)


# ---------------------------------------------------- isolation (INV-TRUST)
@pytest.mark.asyncio
async def test_series_write_failure_does_not_touch_census(mods, hass, monkeypatch, freezer):  # noqa: F811
    w = await _world(mods, hass, monkeypatch, freezer,
                     db=RecordingDB(raise_series=True))
    try:
        got = await _aw(w, 1)
        monkeypatch.setattr(mods.const, "CENSUS_AWARENESS_SERIES_ENABLED", False)
        ref = await _aw(w, 1)
        assert got == ref
        assert w.census._series_write_failures == 1
        assert w.census._series_tasks == set()
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_accessor_exception_does_not_touch_census(mods, hass, monkeypatch, freezer):  # noqa: F811
    w = await _world(mods, hass, monkeypatch, freezer,
                     vision=DiagVision(3, diag_raises=True))
    try:
        got = await _aw(w, 1)
        assert _rows(w) == []
        assert got["aware_vision_status"] == "ok"
        assert got["aware_agreement"] == "disagree"
        assert got["aware_guests"] == 1  # F-LEAD off: the camera value
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_trust_identical_differential(mods, hass, monkeypatch, freezer):  # noqa: F811
    """INV-TRUST-IDENTICAL over the whole replay: with the series on (rows
    really written) every per-tick record AND every other DB call (the
    census_snapshots writes included) equal the run with the series off."""
    runs = []
    for enabled in (True, False):
        monkeypatch.setattr(mods.const, "CENSUS_AWARENESS_SERIES_ENABLED", enabled)
        freezer.move_to(H.START)
        w = await H.build(mods, hass, monkeypatch)
        try:
            hass.data[H.DOMAIN][mods.const.CROSSING_VISION_HASS_KEY] = DiagVision(3)
            db = RecordingDB()
            hass.data[H.DOMAIN]["database"] = db
            # Past the census 300 s startup grace so census_snapshots writes
            # (log_census) happen inside the replay and are compared.
            w.census._created_at -= timedelta(hours=1)
            records = await H.replay(w, freezer.tick)
            for r in records:
                r.pop("aware", None)
            runs.append((records, db.other_calls(), len(db.series_rows())))
        finally:
            await H.R.teardown(w.rig)
    (on_recs, on_calls, on_n), (off_recs, off_calls, off_n) = runs
    assert on_n >= 1 and off_n == 0  # non-hollow: the series did write
    assert on_recs == off_recs
    assert on_calls == off_calls
    assert sum(1 for c in on_calls if c[0] == "log_census") >= 2  # non-hollow


# ---------------------------------------------------------------- lifecycle
@pytest.mark.asyncio
async def test_series_one_in_flight_pending_replaced(mods, hass, monkeypatch, freezer):  # noqa: F811
    w = await _world(mods, hass, monkeypatch, freezer)
    gate = asyncio.Event()
    written = []

    async def _slow(**k):
        written.append(k["attrs"]["guest_cam"])
        await gate.wait()
        return 1

    w.db.log_memory_episode = _slow
    try:
        w.census._compute_awareness(1, ["oji"], 1, 2)
        await asyncio.sleep(0)
        for gc in (2, 3):
            w.clock.t += 120
            w.census._compute_awareness(1, ["oji"], gc, 2)
        assert len(w.census._series_tasks) == 1  # one write in flight
        gate.set()
        await hass.async_block_till_done()
        assert written == [1, 3]  # the pending row was replaced by the latest
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_task_cancelled_on_teardown(mods, hass, monkeypatch, freezer):  # noqa: F811
    w = await _world(mods, hass, monkeypatch, freezer)
    gate = asyncio.Event()

    async def _block(**k):
        await gate.wait()
        return 1

    w.db.log_memory_episode = _block
    try:
        w.census._compute_awareness(1, ["oji"], 1, 2)
        await asyncio.sleep(0)
        (task,) = tuple(w.census._series_tasks)
        # The entry-unload hook (called from __init__ async_unload_entry).
        w.census.async_cancel_pending_backfill_tasks()
        await asyncio.sleep(0)
        assert task.cancelled() and w.census._series_tasks == set()
        w.clock.t += 7200
        w.census._compute_awareness(1, ["oji"], 5, 2)
        assert w.census._series_tasks == set()  # no spawn after teardown
    finally:
        gate.set()
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_written_through_census_update(mods, hass, monkeypatch, freezer):  # noqa: F811
    """Wire-in through the real census update (``_async_update_census_locked``
    -> ``_apply_enhanced_house_census`` -> ``_compute_awareness``)."""
    w = await _world(mods, hass, monkeypatch, freezer)
    try:
        hass.states.async_set(H.FAM_COUNT, "2")
        hass.states.async_set(H.R.FAMILY, "on")
        await hass.async_block_till_done()
        await w.census._async_update_census_locked()
        await hass.async_block_till_done()
        rows = _rows(w)
        assert len(rows) == 1
        house = w.census.last_result.house
        assert rows[0]["attrs"]["guest_cam"] == house.unidentified_count
        assert rows[0]["attrs"]["total"] == house.total_persons
    finally:
        await H.R.teardown(w.rig)


# ------------------------------------------------------- registry + retention
def test_series_type_registered_writer_backed(mods):  # noqa: F811
    c = mods.const
    assert c.CENSUS_AWARENESS_SERIES_EPISODE_TYPE == "census_awareness_series"
    assert "census_awareness_series" in c.MEMORY_EPISODE_TYPES
    assert "census_awareness_series" in c.MEMORY_WRITER_BACKED_EPISODE_TYPES
    assert "census_awareness_series" not in c.MEMORY_WRITER_HEALTH_ABSENCE_EXEMPT_TYPES
    assert (c.CENSUS_AWARENESS_SERIES_MIN_INTERVAL_S, c.CENSUS_AWARENESS_SERIES_HEARTBEAT_S,
            c.CENSUS_AWARENESS_SERIES_RETENTION_DAYS, c.CROSSING_VISION_LEDGER_HOLDERS_SHOWN,
            c.CENSUS_AWARENESS_SERIES_ENABLED) == (60, 3600, 400, 5, True)


@pytest.mark.asyncio
async def test_series_nightly_op_prunes_with_retention():
    """The shared nightly runner calls the series prune with 400 days."""
    from occ_dwell_helpers import real_package

    with real_package():
        nm = importlib.import_module(
            "custom_components.universal_room_automation.nightly_maintenance")
        calls = []

        class _Spy:
            def __getattr__(self, name):
                async def _m(**kw):
                    calls.append((name, kw))
                return _m

        async def _nosleep(_s):
            return None

        await nm.run_nightly_cleanup({}, _Spy(), sleep=_nosleep)
    assert ("prune_census_awareness_series", {"retention_days": 400}) in calls


_INSERT = ("INSERT INTO memory_episodes (node_id, episode_type, started_at, "
           "adjudication, attrs_json) VALUES (?, ?, ?, 'unadjudicated', '{}')")


def _iso(days_ago):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


@pytest.mark.asyncio
async def test_series_retention_prunes_only_its_type(tmp_path):
    from occ_dwell_helpers import fetch, make_real_db, real_package, seed

    with real_package():
        db = make_real_db(tmp_path)
        assert await db.initialize()
        await db.start_write_worker()
        try:
            seed(db, _INSERT, [
                ("census:house", SERIES, _iso(401)),        # pruned
                ("census:house", SERIES, _iso(399)),        # kept (inside 400 d)
                ("x", "crossing_vision_ledger", _iso(900)),  # other type: kept
            ])
            assert await db.prune_census_awareness_series(retention_days=0) == 0
            deleted = await db.prune_census_awareness_series(retention_days=400)
        finally:
            await db.stop_write_worker()
        left = fetch(db, "SELECT node_id, episode_type, started_at FROM memory_episodes "
                         "ORDER BY episode_type")
    assert deleted == 1
    assert [(n, t) for n, t, _ in left] == [
        ("census:house", "census_awareness_series"), ("x", "crossing_vision_ledger")]
    # Review C-M1: WHICH series row survived: the 399-day one (cutoff direction).
    kept_age_days = (datetime.now(timezone.utc)
                     - datetime.fromisoformat(left[0][2])).total_seconds() / 86400
    assert 398.9 < kept_age_days < 399.1


@pytest.mark.asyncio
async def test_series_retention_batches_and_node_scoped(tmp_path):
    """Review C-L / B-L1: more old rows than one batch are all pruned; a
    series-typed row under another node_id is not touched (the predicate is
    scoped to node census:house, the index's leading column)."""
    from occ_dwell_helpers import fetch, make_real_db, real_package, seed

    with real_package():
        db = make_real_db(tmp_path)
        assert await db.initialize()
        await db.start_write_worker()
        try:
            seed(db, _INSERT, [("census:house", SERIES, _iso(500))] * 5
                 + [("other:node", SERIES, _iso(500))])
            deleted = await db.prune_census_awareness_series(
                retention_days=400, batch_size=2)
        finally:
            await db.stop_write_worker()
        left = fetch(db, "SELECT node_id FROM memory_episodes")
    assert deleted == 5
    assert left == [("other:node",)]


# ------------------------------------------------- fix-up (reviews A / B / C)
def _diag_vision(diag):
    v = H.FakeVision(3)
    v.ledger_diagnostics = lambda: dict(diag)
    return v


@pytest.mark.parametrize("field,value", [("L", 6), ("R", 3), ("unknown_reason", "x")])
@pytest.mark.asyncio
async def test_series_single_ledger_field_change_writes(  # noqa: F811
        mods, hass, monkeypatch, freezer, field, value):
    """Review C-M2: L alone, R alone, unknown_reason alone each make a row."""
    diag = {"state": "known", "L": 5, "R": 2, "unknown_reason": None,
            "last_anchor": None, "last_anchor_kind": "empty", "known_kind": "empty",
            "holders": []}
    w = await _world(mods, hass, monkeypatch, freezer, vision=_diag_vision(diag))
    try:
        await _aw(w, 1)
        w.clock.t += 120
        await _aw(w, 1)
        assert len(_rows(w)) == 1
        diag[field] = value
        w.vision.ledger_diagnostics = lambda: dict(diag)
        await _aw(w, 1)
        rows = _rows(w)
        assert len(rows) == 2 and rows[1]["attrs"][field] == value
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_row_at_field(mods, hass, monkeypatch, freezer):  # noqa: F811
    w = await _world(mods, hass, monkeypatch, freezer)
    try:
        w.clock.t = 1_764_400_000.0  # 2025-11-29T07:06:40Z
        await _aw(w, 1)
        (row,) = _rows(w)
        assert row["attrs"]["at"] == "2025-11-29T07:06:40+00:00"
        assert row["started_at"] == "2025-11-29T07:06:40+00:00"
        assert row["ended_at"] == "2025-11-29T07:06:40+00:00"
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_ledger_tick_failure_still_writes(mods, hass, monkeypatch, freezer):  # noqa: F811
    """Decided (review C-L): a crossing-ledger census_tick failure is case D
    for awareness, and the series STILL writes a row recording it
    (guest_vis_raw null, healthy False), so the gap explains itself."""
    vision = DiagVision(3)

    def _boom(**_k):
        raise RuntimeError("tick boom")

    vision.census_tick = _boom
    w = await _world(mods, hass, monkeypatch, freezer, vision=vision)
    try:
        out = await _aw(w, 1)
        (row,) = _rows(w)
        assert (row["attrs"]["guest_vis_raw"], row["attrs"]["healthy"]) == (None, False)
        assert out["aware_guests"] == 1
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_pending_transition_row_not_replaced(mods, hass, monkeypatch, freezer):  # noqa: F811
    """Review A-L1 / B-L3: a state_transition row queued behind an in-flight
    write survives a later change row; later change rows coalesce."""
    w = await _world(mods, hass, monkeypatch, freezer)
    gate = asyncio.Event()
    written = []

    async def _slow(**k):
        written.append((k["attrs"]["write_reason"], k["attrs"]["guest_cam"]))
        await gate.wait()
        return 1

    w.db.log_memory_episode = _slow
    try:
        w.census._compute_awareness(1, ["oji"], 1, 2)
        await asyncio.sleep(0)
        w.clock.t += 1
        w.vision.ledger_state = "unknown"
        w.census._compute_awareness(1, ["oji"], 1, 2)  # state_transition, queued
        for gc in (2, 3):
            w.clock.t += 120
            w.census._compute_awareness(1, ["oji"], gc, 2)  # change rows
        gate.set()
        await hass.async_block_till_done()
        assert written == [("first", 1), ("state_transition", 1), ("change", 3)]
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_active_flag_gates_writer_health(mods, hass, monkeypatch, freezer):  # noqa: F811
    """Review B-L2: the census publishes the writer-health gate flag each
    update: True with the enhanced census on, False with it off, False after
    unload; the type is switch-gated on that key."""
    c = mods.const
    assert c.MEMORY_WRITER_HEALTH_SWITCH_GATED_TYPES[SERIES] == \
        "census_awareness_series_active"
    w = await _world(mods, hass, monkeypatch, freezer)
    try:
        key = c.CENSUS_AWARENESS_SERIES_ACTIVE_HASS_KEY
        await w.census._async_update_census_locked()
        assert hass.data[H.DOMAIN][key] is True
        monkeypatch.setattr(w.census, "_is_enhanced_census_enabled", lambda: False)
        await w.census._async_update_census_locked()
        assert hass.data[H.DOMAIN][key] is False
        monkeypatch.setattr(w.census, "_is_enhanced_census_enabled", lambda: True)
        await w.census._async_update_census_locked()
        assert hass.data[H.DOMAIN][key] is True
        w.census.async_cancel_pending_backfill_tasks()
        assert hass.data[H.DOMAIN][key] is False
    finally:
        await H.R.teardown(w.rig)


@pytest.mark.asyncio
async def test_series_written_when_awareness_compute_fails_early(  # noqa: F811
        mods, hass, monkeypatch, freezer):
    """Case D before the ledger hand-off (the resident term raises): the
    series inputs are initialised before the try, so a row is still
    written (guest_vis_raw null, healthy False, ledger state unknown)."""
    w = await _world(mods, hass, monkeypatch, freezer)
    try:
        def _boom(_n):
            raise RuntimeError("R boom")

        monkeypatch.setattr(w.census, "_resident_term", _boom)
        out = await _aw(w, 1)
        (row,) = _rows(w)
        a = row["attrs"]
        assert (a["guest_vis_raw"], a["healthy"], a["ledger_state"], a["L"]) == (
            None, False, "unknown", None)
        assert out["aware_guests"] == 1
    finally:
        await H.R.teardown(w.rig)
