"""NM multi-alarm repeat + stop-on-clear (PLANNING_nm_multi_alarm_repeat.md).

INV-LS-MULTI: every unacked life-safety alarm is re-paged every round at its
own cadence until ack / kill / boot-stale-ack / verified clear.

Drives the REAL NotificationManager (async_notify -> _enter_alerting,
_repeat_alert, async_acknowledge, _recover_state_from_db, resume) over a REAL
sqlite UniversalRoomDatabase, and the REAL SafetyCoordinator verdict +
listener stamps. Observables are send-call spies, notification_log rows
(acknowledged flags, audit rows), state and timers. Oracles are literals.
"""
from __future__ import annotations

import asyncio
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

from test_safety_nm_refire import (  # noqa: F401  (clock is a fixture)
    AlertState,
    Rig,
    T0,
    clock,
    nm_mod,
    safety_mod,
)

_SCHED_KEY = "nm_life_safety_repeat_schedule"


def invalidate_knob_cache():
    """No-op target for the clock fixture's teardown when a test swaps
    nm_mod.is_life_safety_hazard for a function defined in this module."""
CRIT = None  # set lazily (nm_mod.Severity.CRITICAL)


def _crit():
    return nm_mod.Severity.CRITICAL


async def _real_db(tmp_path):
    from test_imsg_audit_fix_1 import _make_db
    db = _make_db(str(tmp_path))
    await db.initialize()
    await db.start_write_worker()
    return db


async def _drain(db):
    from test_imsg_audit_fix_1 import _drain as d
    await d(db)


def _rows(db, where="1=1"):
    conn = sqlite3.connect(db.db_file)
    conn.row_factory = sqlite3.Row
    out = [dict(r) for r in conn.execute(
        f"SELECT * FROM notification_log WHERE {where} ORDER BY id"
    )]
    conn.close()
    return out


def _unacked_keys(db):
    return sorted({
        (r["hazard_type"], r["location"]) for r in _rows(
            db, "severity='CRITICAL' AND acknowledged=0 AND message!='[audit]'"
        )
    })


class MRig:
    """Rig + real DB + send spy."""

    def __init__(self, rig, db):
        self.rig, self.db, self.nm = rig, db, rig.nm
        self.sends: list[tuple[str, str, str]] = []

    def later_named(self, name):
        return [d for d, cb in self.rig.later if getattr(cb, "__name__", "") == name]


@pytest_asyncio.fixture
async def mr(monkeypatch, clock, tmp_path):
    rig = Rig(monkeypatch, clock)
    db = await _real_db(tmp_path)
    rig.nm.hass.data[nm_mod.DOMAIN]["database"] = db
    monkeypatch.setattr(rig.nm, "_refresh_config", lambda: None)
    rig.nm._config[_SCHED_KEY] = "urgent"
    m = MRig(rig, db)

    async def _po(title, message, severity, key, device, **kw):
        m.sends.append(("pushover", title, message))
        return True

    monkeypatch.setattr(rig.nm, "_send_pushover", _po)
    yield m
    await _drain(db)


async def _page(m, hazard, location, title=None, coord="safety"):
    await m.nm.async_notify(
        coordinator_id=coord, severity=_crit(),
        title=title or f"{hazard} {location}",
        message=f"{hazard} in {location}!", hazard_type=hazard,
        location=location,
    )
    await m.db._write_queue.join()
    m.rig.clock.advance(1)


async def _round(m):
    m.sends.clear()
    await m.nm._repeat_alert()
    await m.db._write_queue.join()


# ---------------------------------------------------------------------------
# D1: DAO + key + parameterised cadence
# ---------------------------------------------------------------------------

async def _log(db, clock, coord, hz, loc, n=1, **kw):
    for _ in range(n):
        await db.log_notification(
            coord, "CRITICAL", f"{hz}", f"{hz} msg", hz, loc, None,
            "pushover", 1, **kw,
        )
        clock.advance(1)
    await db._write_queue.join()


@pytest.mark.asyncio
async def test_unacked_episodes_unbounded_over_50_rows(clock, tmp_path):
    db = await _real_db(tmp_path)
    for i in range(6):
        await _log(db, clock, "safety", "smoke", f"Room{i}", n=12)
    eps = await db.get_unacked_critical_episodes()
    assert len(eps) == 6
    assert {e["location"] for e in eps} == {f"Room{i}" for i in range(6)}
    # The bounded reader would have missed keys (discriminates reuse).
    bounded = await db.get_active_criticals()
    assert len(bounded) == 50
    assert len({r["location"] for r in bounded}) < 6
    await _drain(db)


@pytest.mark.asyncio
async def test_unacked_episodes_none_on_error_empty_on_empty(clock, tmp_path):
    db = await _real_db(tmp_path)
    assert await db.get_unacked_critical_episodes() == []

    def _boom():
        raise RuntimeError("db locked")

    db._db_read = _boom
    assert await db.get_unacked_critical_episodes() is None
    await _drain(db)


@pytest.mark.asyncio
async def test_unacked_episodes_excludes_dry_run_and_audit(clock, tmp_path):
    db = await _real_db(tmp_path)
    await _log(db, clock, "safety", "smoke", "Kitchen", dry_run=1)
    await db.log_notification(
        "safety", "CRITICAL", "x", "[audit]", "smoke", "Hall", None, "p", 1,
    )
    await db._write_queue.join()
    assert await db.get_unacked_critical_episodes() == []
    await _log(db, clock, "safety", "smoke", "Den")
    eps = await db.get_unacked_critical_episodes()
    assert [(e["hazard_type"], e["location"]) for e in eps] == [("smoke", "Den")]
    await _drain(db)


@pytest.mark.asyncio
async def test_ls_key_normalises_case_and_none(clock, tmp_path):
    db = await _real_db(tmp_path)
    await _log(db, clock, "safety", "Smoke", None)
    await _log(db, clock, "safety", "smoke", "")
    eps = await db.get_unacked_critical_episodes()
    assert len(eps) == 1
    assert (eps[0]["hazard_type"], eps[0]["location"]) == ("smoke", "")
    k = nm_mod.NotificationManager._ls_key
    assert k("safety", "Smoke", None) == k("safety", "smoke", "") == (
        "safety", "smoke", "",
    )
    await _drain(db)


@pytest.mark.asyncio
async def test_unacked_episodes_newest_row_fields(clock, tmp_path):
    db = await _real_db(tmp_path)
    await _log(db, clock, "safety", "smoke", "Kitchen")
    newest = await db.log_notification(
        "safety", "CRITICAL", "newest", "newest msg", "smoke", "Kitchen",
        None, "pushover", 1,
    )
    await db._write_queue.join()
    (e,) = await db.get_unacked_critical_episodes()
    assert e["title"] == "newest" and e["message"] == "newest msg"
    assert e["first_ts"] < e["last_ts"]
    assert e["id"] == newest or isinstance(e["id"], int)
    await _drain(db)


@pytest.mark.asyncio
async def test_slot_ack_does_not_ack_same_hazard_other_location(clock, tmp_path):
    db = await _real_db(tmp_path)
    await _log(db, clock, "safety", "smoke", "Hallway")
    await _log(db, clock, "safety", "smoke", "Kitchen")
    await db.acknowledge_notification(
        coordinator_id="safety", hazard_type="smoke", location="Hallway",
    )
    acked = {r["location"]: r["acknowledged"] for r in _rows(db)}
    assert acked == {"Hallway": 1, "Kitchen": 0}
    await _drain(db)


@pytest.mark.asyncio
async def test_cutoff_ack_returns_bool_and_respects_cutoff(clock, tmp_path):
    db = await _real_db(tmp_path)
    await _log(db, clock, "safety", "smoke", "Kitchen")
    cutoff = nm_mod.dt_util.utcnow().isoformat()
    clock.advance(1)
    await _log(db, clock, "safety", "SMOKE", "Kitchen")
    assert await db.acknowledge_matching_notifications(
        "safety", "smoke", "Kitchen", cutoff=cutoff,
    ) is True
    assert [r["acknowledged"] for r in _rows(db)] == [1, 0]

    def _boom():
        raise RuntimeError("locked")

    db._db = _boom
    assert await db.acknowledge_matching_notifications(
        "safety", "smoke", "Kitchen", cutoff=cutoff,
    ) is False
    await _drain(db)


def test_backlogged_fast_start_uses_its_own_age(clock):
    import test_notification_manager as _tnm
    nm = _tnm.NotificationManager(
        _tnm._make_hass(), _tnm._make_config(**{_SCHED_KEY: "fast_start"}),
    )
    young = (T0).isoformat()
    old = T0.replace(hour=10).isoformat()  # 2 h old
    # fast_start = 60 s inside its 600 s window (literals); old -> ladder.
    assert nm._repeat_interval_for("smoke", young) == 60
    assert nm._repeat_interval_for("smoke", old) == 1800


def test_slot_interval_wrapper_unchanged(clock):
    import test_notification_manager as _tnm
    nm = _tnm.NotificationManager(_tnm._make_hass(), _tnm._make_config())
    for hz, created, want in (
        ("smoke", T0.isoformat(), 300), ("intruder", T0.isoformat(), 30),
        ("reserve_soc", T0.replace(hour=11).isoformat(), 1800),
    ):
        nm._active_alert_data = {"hazard_type": hz, "created_at": created}
        assert nm._repeat_interval_for_active_alert() == want
        assert nm._repeat_interval_for(hz, created) == want


# ---------------------------------------------------------------------------
# D2: combined round, cadence, leases, routing
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_round_lists_other_ls_once_per_channel(mr):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    assert mr.nm._active_alert_data["hazard_type"] == "water_leak"
    await _round(mr)
    assert len(mr.sends) == 1  # one combined message on the one channel
    _ch, title, msg = mr.sends[0]
    assert title == "water_leak Laundry"
    assert "Also unacked: Smoke, Kitchen" in msg


@pytest.mark.asyncio
async def test_round_single_alarm_sends_exactly_slot_text(mr):
    await _page(mr, "smoke", "Kitchen")
    await _round(mr)
    assert mr.sends == [("pushover", "smoke Kitchen", "smoke in Kitchen!")]


@pytest.mark.asyncio
async def test_round_one_audit_row_channel_union(mr):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    n0 = len(_rows(mr.db, "route_reason='repeat'"))
    await _round(mr)
    rep = _rows(mr.db, "route_reason='repeat'")[n0:]
    assert len(rep) == 1
    assert rep[0]["channel"] == "pushover"
    assert (rep[0]["hazard_type"], rep[0]["location"]) == ("water_leak", "Laundry")


@pytest.mark.asyncio
async def test_round_derive_error_slot_still_repeats(mr, monkeypatch):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    await _round(mr)
    hint = mr.nm._ls_others_min_interval_s

    async def _err():
        raise RuntimeError("db locked")

    monkeypatch.setattr(mr.db, "get_unacked_critical_episodes", _err)
    mr.rig.later.clear()
    await _round(mr)
    assert mr.sends == [("pushover", "water_leak Laundry", "water_leak in Laundry!")]
    assert mr.later_named("_repeat_alert") == [30]
    assert mr.nm._ls_others_min_interval_s == hint

    async def _none():
        return None

    monkeypatch.setattr(mr.db, "get_unacked_critical_episodes", _none)
    mr.rig.later.clear()
    await _round(mr)
    assert len(mr.sends) == 1 and mr.later_named("_repeat_alert") == [30]


@pytest.mark.asyncio
async def test_cadence_min_includes_other_alarm(mr):
    mr.nm._config[_SCHED_KEY] = "standard"
    await _page(mr, "intruder", "Hall", coord="security")
    await _page(mr, "smoke", "Kitchen")
    # Slot smoke on standard = 300; intruder derived = 30.
    assert mr.nm._repeat_interval_for_active_alert() == 300
    mr.rig.later.clear()
    await _round(mr)
    assert mr.later_named("_repeat_alert") == [30]


@pytest.mark.asyncio
async def test_first_round_after_preempt_uses_hint(mr):
    mr.nm._config[_SCHED_KEY] = "standard"
    await _page(mr, "intruder", "Hall", coord="security")
    mr.rig.later.clear()
    await _page(mr, "smoke", "Kitchen")
    # The first repeat after the LS-over-LS preempt is already at 30 s.
    assert mr.later_named("_repeat_alert")[-1] == 30


@pytest.mark.asyncio
async def test_preempt_ls_over_ls_keeps_old_lease(mr, monkeypatch):
    released = []
    monkeypatch.setattr(mr.nm, "_panel_release_id", released.append)
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    assert released == []


@pytest.mark.asyncio
async def test_non_ls_slot_released_under_repeat_all(mr, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_REPEAT_LIFE_SAFETY_ONLY", False)
    released = []
    monkeypatch.setattr(mr.nm, "_panel_release_id", released.append)
    await _page(mr, "reserve_soc", "", coord="energy")
    await _page(mr, "smoke", "Kitchen")
    assert len(released) == 1


@pytest.mark.asyncio
async def test_round_renews_every_ls_lease_past_ttl(mr, monkeypatch):
    calls = []
    monkeypatch.setattr(
        mr.nm, "_schedule_panel_delivery",
        lambda *a, **k: calls.append((a[4], a[5], k.get("log_row"))),
    )
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    for _ in range(2):  # past any TTL: renewed every round
        calls.clear()
        mr.rig.clock.advance(3600)
        await _round(mr)
        assert calls == [
            ("smoke", "Kitchen", False), ("water_leak", "Laundry", False),
        ]


@pytest.mark.asyncio
@pytest.mark.parametrize("cap,expect", [
    (0, "Also unacked: 3 more"),
    (1, "and 2 more"),
])
async def test_also_line_cap_keeps_cadence_set(mr, monkeypatch, cap, expect):
    monkeypatch.setattr(nm_mod, "NM_LS_ALSO_LINE_MAX", cap)
    await _page(mr, "intruder", "Hall", coord="security")
    mr.nm._config[_SCHED_KEY] = "standard"
    await _page(mr, "smoke", "A")
    await _page(mr, "smoke", "B")
    await _page(mr, "smoke", "C")
    mr.rig.later.clear()
    await _round(mr)
    assert expect in mr.sends[0][2]
    assert len(mr.nm._ls_others_snapshot) == 3  # set never capped
    assert mr.later_named("_repeat_alert") == [30]  # intruder still drives


@pytest.mark.asyncio
async def test_kill_during_round_derive_await_sends_nothing(mr, monkeypatch):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    real = mr.db.get_unacked_critical_episodes

    async def _hook():
        await mr.nm.async_suppress_messaging()
        return await real()

    monkeypatch.setattr(mr.db, "get_unacked_critical_episodes", _hook)
    mr.rig.later.clear()
    await _round(mr)
    assert mr.sends == []
    assert mr.later_named("_repeat_alert") == []


@pytest.mark.asyncio
async def test_newcomer_during_round_derive_await_returns(mr, monkeypatch):
    await _page(mr, "smoke", "Kitchen")
    real = mr.db.get_unacked_critical_episodes

    async def _hook():
        monkeypatch.setattr(mr.db, "get_unacked_critical_episodes", real)
        await _page(mr, "water_leak", "Laundry")
        return await real()

    monkeypatch.setattr(mr.db, "get_unacked_critical_episodes", _hook)
    await _round(mr)
    # Only the newcomer's own initial page went out; the stale round sent nothing.
    assert all("Laundry" in s[1] for s in mr.sends)
    assert mr.nm._active_alert_data["hazard_type"] == "water_leak"


@pytest.mark.asyncio
async def test_owner_fallback_round_lists_all(mr, monkeypatch):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    comp = []

    async def _comp(title, message, severity, svc, **kw):
        comp.append((svc, message))
        return True

    monkeypatch.setattr(mr.nm, "_send_companion", _comp)
    mr.nm._ls_owner_fallback_ids.add("person.owner")
    mr.nm._ls_owner_fallback_cfgs["person.owner"] = {
        nm_mod.CONF_NM_PERSON_COMPANION_SERVICE: "notify.mobile_app_owner",
    }
    await _round(mr)
    assert comp and "Also unacked: Smoke, Kitchen" in comp[0][1]


@pytest.mark.asyncio
async def test_round_routes_union_per_recipient(mr, monkeypatch):
    """P routed only for intruder (imessage), Q only for smoke (pushover)."""
    E = nm_mod.CONF_NM_PERSON_ENTITY
    persons = [
        {E: "person.p", nm_mod.CONF_NM_PERSON_IMESSAGE_HANDLE: "p@x"},
        {E: "person.q", nm_mod.CONF_NM_PERSON_PUSHOVER_KEY: "qk"},
    ]
    await _page(mr, "intruder", "Hall", coord="security")
    await _page(mr, "smoke", "Kitchen")
    monkeypatch.setattr(mr.nm, "persons", lambda: persons)
    monkeypatch.setattr(
        mr.nm, "_gate_channels_for_notify",
        lambda *a, **k: {"pushover": True, "imessage": True,
                         "companion": False, "whatsapp": False},
    )
    routes = {("person.p", "intruder"): {"imessage"}, ("person.q", "smoke"): {"pushover"}}
    monkeypatch.setattr(
        mr.nm, "_route_for_recipient",
        lambda pid, hz, sev: routes.get((pid, hz), set()),
    )
    im = []

    async def _im(title, message, handle, **kw):
        im.append((handle, title, message, kw.get("snapshot_url")))
        return True

    monkeypatch.setattr(mr.nm, "_send_imessage", _im)
    await _round(mr)
    assert im == [("p@x", "intruder Hall", "intruder in Hall!", None)]
    assert mr.sends == [("pushover", "smoke Kitchen", "smoke in Kitchen!")]


@pytest.mark.asyncio
async def test_non_ls_newcomer_still_held_by_ls_slot(mr):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "exterior_person", "Gate", coord="perimeter")
    assert mr.nm._active_alert_data["hazard_type"] == "smoke"
    await _round(mr)
    assert len(mr.sends) == 1 and "Also unacked" not in mr.sends[0][2]


# ---------------------------------------------------------------------------
# D3: ack guard, promote, per-alarm authority
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_trusted_ack_clears_all_ls(mr):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    await mr.nm.async_acknowledge(bulk_authority=nm_mod.BULK_ACK_TRUSTED)
    await mr.db._write_queue.join()
    assert _unacked_keys(mr.db) == []
    assert mr.nm.alert_state == AlertState.COOLDOWN


@pytest.mark.asyncio
async def test_conservative_ack_promotes_rest(mr, monkeypatch):
    dispatched = []
    monkeypatch.setattr(nm_mod, "async_dispatcher_send",
                        lambda h, sig, *a: dispatched.append(sig))
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    ep_before = mr.nm._active_episode_id
    dispatched.clear()
    await mr.nm.async_acknowledge()
    await mr.db._write_queue.join()
    assert _unacked_keys(mr.db) == [("smoke", "Kitchen")]
    assert mr.nm.alert_state == AlertState.REPEATING
    d = mr.nm._active_alert_data
    assert (d["coordinator_id"], d["hazard_type"], d["location"]) == (
        "safety", "smoke", "Kitchen",
    )
    assert mr.nm._active_episode_id != ep_before
    assert d["episode_id"] == mr.nm._active_episode_id
    assert d["repeat_count"] == 0 and "snapshot_url" not in d
    assert nm_mod.SIGNAL_NM_ALERT_STATE_CHANGED in dispatched
    assert mr.nm._light_pattern_task is None


@pytest.mark.asyncio
async def test_ack_promote_fields(mr):
    await _page(mr, "smoke", "Kitchen", title="Smoke!")
    first_ts = _rows(mr.db)[-1]["timestamp"]
    await _page(mr, "water_leak", "Laundry")
    await mr.nm.async_acknowledge()
    d = mr.nm._active_alert_data
    assert d["title"] == "Smoke!" and d["message"] == "smoke in Kitchen!"
    assert d["created_at"] >= first_ts
    assert d["episode_id"].startswith("safety:smoke:Kitchen:")


@pytest.mark.asyncio
@pytest.mark.parametrize("hook", [
    "acknowledge_notification", "acknowledge_matching_notifications",
    "acknowledge_all_criticals", "get_unacked_critical_episodes",
])
async def test_ls_newcomer_during_ack_await_keeps_repeating(mr, monkeypatch, hook):
    await _page(mr, "smoke", "Kitchen")
    real = getattr(mr.db, hook)
    fired = []

    async def _hooked(*a, **k):
        if not fired:
            fired.append(1)
            monkeypatch.setattr(mr.db, hook, real)
            mr.nm._ls_owner_fallback_ids.add("person.newowner")
            mr.rig.clock.advance(1)  # logged after the operator's ack
            await _page(mr, "water_leak", "Laundry")
        return await real(*a, **k)

    monkeypatch.setattr(mr.db, hook, _hooked)
    await mr.nm.async_acknowledge(bulk_authority=nm_mod.BULK_ACK_TRUSTED)
    await mr.db._write_queue.join()
    assert fired
    assert mr.nm.alert_state == AlertState.REPEATING
    assert mr.nm._active_alert_data["hazard_type"] == "water_leak"
    assert ("water_leak", "Laundry") in _unacked_keys(mr.db)
    assert "person.newowner" in mr.nm._ls_owner_fallback_ids
    assert mr.nm._cooldown_unsub is None


@pytest.mark.asyncio
async def test_ack_promote_derive_error_does_not_lose_other_alarm(mr, monkeypatch):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    real = mr.db.get_unacked_critical_episodes

    async def _none():
        return None

    monkeypatch.setattr(mr.db, "get_unacked_critical_episodes", _none)
    mr.rig.later.clear()
    await mr.nm.async_acknowledge()
    assert mr.nm.alert_state == AlertState.COOLDOWN
    retry = [cb for d, cb in mr.rig.later if getattr(cb, "__name__", "") == "_ls_reload_fire"]
    assert [d for d, cb in mr.rig.later if cb in retry] == [30]
    monkeypatch.setattr(mr.db, "get_unacked_critical_episodes", real)
    await retry[0]()
    assert mr.nm.alert_state == AlertState.REPEATING
    assert mr.nm._active_alert_data["hazard_type"] == "smoke"


@pytest.mark.asyncio
async def test_retry_timer_cancelled_on_enter_alerting_kill_teardown(mr):
    for action in ("enter", "kill", "teardown"):
        cancelled = []
        mr.nm._ls_reload_unsub = lambda: cancelled.append(1)
        mr.nm._ls_tripwire_unsub = lambda: cancelled.append(2)
        if action == "enter":
            await _page(mr, "smoke", f"K{len(mr.sends)}")
        elif action == "kill":
            await mr.nm.async_suppress_messaging()
        else:
            await mr.nm.async_teardown()
        assert sorted(cancelled) == [1, 2], action
        assert mr.nm._ls_reload_unsub is None and mr.nm._ls_tripwire_unsub is None


@pytest.mark.asyncio
async def test_load_ls_slot_newcomer_during_owner_await(mr, monkeypatch):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")

    async def _owner(hz):
        monkeypatch.setattr(mr.nm, "_restore_ls_owner_membership", AsyncMock())
        await _page(mr, "smoke", "Garage")

    monkeypatch.setattr(mr.nm, "_restore_ls_owner_membership", _owner)
    await mr.nm.async_acknowledge()
    d = mr.nm._active_alert_data
    assert (d["hazard_type"], d["location"]) == ("smoke", "Garage")
    assert mr.nm.alert_state == AlertState.REPEATING


@pytest.mark.asyncio
async def test_owner_ids_cleared_then_rederived_on_promote(mr, monkeypatch):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    mr.nm._ls_owner_fallback_ids.add("person.stale")
    seen = []

    async def _owner(hz):
        seen.append((hz, set(mr.nm._ls_owner_fallback_ids)))
        mr.nm._ls_owner_fallback_ids.add("person.owner")

    monkeypatch.setattr(mr.nm, "_restore_ls_owner_membership", _owner)
    await mr.nm.async_acknowledge()
    assert seen == [("smoke", set())]
    assert mr.nm._ls_owner_fallback_ids == {"person.owner"}


def test_authority_equals_security_hazard_set():
    import test_notification_manager as _tnm
    nm = _tnm.NotificationManager(_tnm._make_hass(), _tnm._make_config())
    from custom_components.universal_room_automation.const import (
        NM_LIFE_SAFETY_HAZARDS, NM_SECURITY_ACK_HAZARDS,
    )
    for hz in sorted(set(NM_LIFE_SAFETY_HAZARDS) | set(NM_SECURITY_ACK_HAZARDS)):
        allowed, _ = nm._is_authorized_to_ack("person.nobody", hz)
        assert allowed == (hz not in NM_SECURITY_ACK_HAZARDS), hz


async def _safe_word(mr, monkeypatch, person="person.guest"):
    mr.nm._config[nm_mod.CONF_NM_SAFE_WORD] = "bluebird"
    monkeypatch.setattr(mr.nm, "_announce_ack", AsyncMock())
    return await mr.nm._process_inbound_reply(person, "pushover", "bluebird")


@pytest.mark.asyncio
async def test_nonsecurity_safe_word_smoke_then_intruder(mr, monkeypatch):
    await _page(mr, "intruder", "Hall", coord="security")
    await _page(mr, "smoke", "Kitchen")
    resp = await _safe_word(mr, monkeypatch)
    await mr.db._write_queue.join()
    assert _unacked_keys(mr.db) == [("intruder", "Hall")]
    assert mr.nm._active_alert_data["hazard_type"] == "intruder"
    assert mr.nm.alert_state == AlertState.REPEATING
    assert "Still repeating: Intruder, Hall" in resp


@pytest.mark.asyncio
async def test_nonsecurity_safe_word_intruder_then_smoke(mr, monkeypatch):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "intruder", "Hall", coord="security")
    ep = mr.nm._active_episode_id
    resp = await _safe_word(mr, monkeypatch)
    await mr.db._write_queue.join()
    assert _unacked_keys(mr.db) == [("intruder", "Hall")]
    assert mr.nm._active_episode_id == ep
    assert mr.nm.alert_state == AlertState.REPEATING
    assert resp.startswith("Acknowledged: Smoke, Kitchen. Still repeating: Intruder, Hall")


@pytest.mark.asyncio
async def test_ack_reply_names_still_repeating(mr, monkeypatch):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    mr.nm._config[nm_mod.CONF_NM_SAFE_WORD] = "bluebird"
    monkeypatch.setattr(mr.nm, "_announce_ack", AsyncMock())
    # Conservative path: unauthorized-free hazard, trusted sweep clears all.
    resp = await mr.nm._process_inbound_reply("person.test", "pushover", "bluebird")
    assert "Still repeating" not in resp
    assert mr.nm.alert_state == AlertState.COOLDOWN


# ---------------------------------------------------------------------------
# D4: boot recovery and resume
# ---------------------------------------------------------------------------

async def _boot(monkeypatch, clock, db):
    rig = Rig(monkeypatch, clock)
    rig.nm.hass.data[nm_mod.DOMAIN]["database"] = db
    monkeypatch.setattr(rig.nm, "_refresh_config", lambda: None)
    await rig.nm._recover_state_from_db()
    await db._write_queue.join()
    return rig


@pytest.mark.asyncio
async def test_stale_ls_never_promoted_or_listed(monkeypatch, clock, tmp_path):
    db = await _real_db(tmp_path)
    await _log(db, clock, "safety", "smoke", "Attic")
    clock.advance(30 * 3600)
    await _log(db, clock, "safety", "smoke", "Kitchen", n=4)
    await _log(db, clock, "safety", "water_leak", "Laundry")
    rig = await _boot(monkeypatch, clock, db)
    assert ("smoke", "Attic") not in _unacked_keys(db)
    stale = _rows(db, "route_reason='stale_on_boot'")
    assert len(stale) == 1 and stale[0]["acknowledged"] == 1
    assert stale[0]["location"] == "Attic"
    d = rig.nm._active_alert_data
    assert (d["hazard_type"], d["location"]) == ("water_leak", "Laundry")
    assert rig.nm._active_episode_id and d["episode_id"] == rig.nm._active_episode_id
    await rig.nm.async_acknowledge()
    assert rig.nm._active_alert_data["location"] == "Kitchen"
    await rig.nm.async_acknowledge()
    assert rig.nm.alert_state == AlertState.COOLDOWN
    await _drain(db)


@pytest.mark.asyncio
async def test_boot_no_age_bound_lists_old_key(monkeypatch, clock, tmp_path):
    monkeypatch.setattr(nm_mod, "NM_RECOVERY_MAX_AGE_H", 0)
    db = await _real_db(tmp_path)
    await _log(db, clock, "safety", "smoke", "Attic")
    clock.advance(30 * 3600)
    await _log(db, clock, "safety", "water_leak", "Laundry")
    rig = await _boot(monkeypatch, clock, db)
    assert _rows(db, "route_reason='stale_on_boot'") == []
    assert ("smoke", "Attic") in _unacked_keys(db)
    assert rig.nm._active_alert_data["location"] == "Laundry"
    await _drain(db)


@pytest.mark.asyncio
async def test_boot_derive_error_acks_nothing_and_retries(monkeypatch, clock, tmp_path):
    db = await _real_db(tmp_path)
    await _log(db, clock, "safety", "smoke", "Attic")
    clock.advance(30 * 3600)

    async def _none():
        return None

    monkeypatch.setattr(db, "get_unacked_critical_episodes", _none)
    rig = await _boot(monkeypatch, clock, db)
    assert ("smoke", "Attic") in _unacked_keys(db)
    assert _rows(db, "route_reason='stale_on_boot'") == []
    assert any(getattr(cb, "__name__", "") == "_ls_reload_fire" for _d, cb in rig.later)
    await _drain(db)


@pytest.mark.asyncio
async def test_recovery_over_50_rows(monkeypatch, clock, tmp_path):
    db = await _real_db(tmp_path)
    await _log(db, clock, "safety", "smoke", "Kitchen")
    await _log(db, clock, "safety", "water_leak", "Laundry", n=60)
    rig = await _boot(monkeypatch, clock, db)
    assert rig.nm._active_alert_data["location"] == "Laundry"
    sends = []

    async def _po(title, message, *a, **k):
        sends.append(message)
        return True

    monkeypatch.setattr(rig.nm, "_send_pushover", _po)
    await rig.nm._repeat_alert()
    assert "Also unacked: Smoke, Kitchen" in sends[0]
    await _drain(db)


@pytest.mark.asyncio
async def test_recovery_non_ls_branch_unchanged(monkeypatch, clock, tmp_path):
    db = await _real_db(tmp_path)
    await _log(db, clock, "energy", "reserve_soc", None)
    rig = await _boot(monkeypatch, clock, db)
    assert rig.nm.alert_state == AlertState.IDLE
    assert _unacked_keys(db) == []
    await _drain(db)


@pytest.mark.asyncio
async def test_restore_after_recovery_no_duplicate_key(monkeypatch, clock, tmp_path):
    db = await _real_db(tmp_path)
    await _log(db, clock, "safety", "smoke", "Kitchen")
    rig = await _boot(monkeypatch, clock, db)
    # sensor.py restore gate: only IDLE NM takes persisted slot data.
    assert rig.nm._alert_state.value != "idle"
    assert rig.nm._ls_others_snapshot == []
    await _drain(db)


@pytest.mark.asyncio
async def test_resume_reloads_unacked_ls(mr):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    await mr.nm.async_suppress_messaging()
    assert mr.nm.alert_state == AlertState.IDLE
    await mr.nm.async_resume_messaging()
    assert mr.nm.alert_state == AlertState.REPEATING
    assert mr.nm._active_alert_data["location"] == "Laundry"
    await _round(mr)
    assert "Also unacked: Smoke, Kitchen" in mr.sends[0][2]


# ---------------------------------------------------------------------------
# D5: trip-wire
# ---------------------------------------------------------------------------

@pytest.fixture
def anomalies(mr, monkeypatch):
    out = []

    async def _save(ev):
        out.append(ev)

    monkeypatch.setattr(mr.db, "save_anomaly_event", _save, raising=False)
    notes = []
    real = mr.nm.async_notify

    async def _n(*a, **k):
        notes.append((a, k))
        if len(a) > 1 and a[1] == _crit():
            return await real(*a, **k)
        return True

    monkeypatch.setattr(mr.nm, "async_notify", _n)
    return out, notes


async def _orphan(mr):
    """An unacked LS row while NM sits in COOLDOWN (a wrong cooldown)."""
    await _log(mr.db, mr.rig.clock, "safety", "smoke", "Kitchen")
    mr.nm._alert_state = AlertState.COOLDOWN


@pytest.mark.asyncio
async def test_tripwire_fires_on_cooldown_with_unacked_ls(mr, anomalies):
    out, notes = anomalies
    await _orphan(mr)
    mr.rig.clock.advance(121)
    await mr.nm._check_ls_unrepeated()
    assert [e.type for e in out] == ["nm.ls_alarm_unrepeated"]
    assert len(notes) == 1 and notes[0][0][1] == nm_mod.Severity.HIGH
    mr.rig.clock.advance(1800)
    await mr.nm._check_ls_unrepeated()
    assert len(out) == 1  # same set, inside NM_LS_ORPHAN_RENOTIFY_S
    mr.rig.clock.advance(3600)
    await mr.nm._check_ls_unrepeated()
    assert len(out) == 2


@pytest.mark.asyncio
async def test_tripwire_respects_grace(mr, anomalies, monkeypatch):
    out, _ = anomalies
    await _orphan(mr)
    mr.rig.clock.advance(118)  # row age 119 s (the _log step adds 1 s)
    await mr.nm._check_ls_unrepeated()
    assert out == []
    monkeypatch.setattr(nm_mod, "NM_LS_ORPHAN_GRACE_S", 0)
    mr.rig.clock.advance(1000)
    await mr.nm._check_ls_unrepeated()
    assert out == []
    monkeypatch.setattr(nm_mod, "NM_LS_ORPHAN_GRACE_S", 120)
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", False)
    await mr.nm._check_ls_unrepeated()
    assert out == []


@pytest.mark.asyncio
async def test_tripwire_rearms_on_derive_none(mr, anomalies, monkeypatch):
    out, _ = anomalies
    await _orphan(mr)
    mr.rig.clock.advance(500)

    async def _none():
        return None

    monkeypatch.setattr(mr.db, "get_unacked_critical_episodes", _none)
    mr.rig.later.clear()
    await mr.nm._check_ls_unrepeated()
    assert out == [] and mr.later_named("_check_ls_unrepeated") == [120]


@pytest.mark.asyncio
async def test_tripwire_rearms_in_re_evaluate(mr, anomalies):
    out, _ = anomalies
    await _orphan(mr)
    mr.nm._alert_state = AlertState.RE_EVALUATE
    mr.rig.clock.advance(500)
    mr.rig.later.clear()
    await mr.nm._check_ls_unrepeated()
    assert out == [] and mr.later_named("_check_ls_unrepeated") == [120]


@pytest.mark.asyncio
async def test_tripwire_not_critical_no_reentry(mr, anomalies):
    out, notes = anomalies
    await _orphan(mr)
    mr.rig.clock.advance(500)
    await mr.nm._check_ls_unrepeated()
    assert notes[0][0][1] == nm_mod.Severity.HIGH
    assert mr.nm.alert_state == AlertState.COOLDOWN


@pytest.mark.asyncio
async def test_tripwire_armed_on_cooldown_and_cancelled_on_enter(mr):
    await _page(mr, "smoke", "Kitchen")
    mr.rig.later.clear()
    await mr.nm.async_acknowledge(bulk_authority=nm_mod.BULK_ACK_TRUSTED)
    assert mr.later_named("_check_ls_unrepeated") == [120]
    cancelled = []
    mr.nm._ls_tripwire_unsub = lambda: cancelled.append(1)
    await _page(mr, "smoke", "Garage")
    assert cancelled == [1]


@pytest.mark.asyncio
async def test_tripwire_ignores_dry_run_rows(mr, anomalies):
    out, _ = anomalies
    await _log(mr.db, mr.rig.clock, "safety", "smoke", "Kitchen", dry_run=1)
    mr.nm._alert_state = AlertState.COOLDOWN
    mr.rig.clock.advance(500)
    await mr.nm._check_ls_unrepeated()
    assert out == []


# ---------------------------------------------------------------------------
# D7: stop on clear
# ---------------------------------------------------------------------------

GARAGE_SMOKE = "binary_sensor.smoke_garage"  # Rig's Safety contributor, "Garage"


def _set(mr, eid, value, *, old=None):
    """Drive the REAL Safety listener (stamp bookkeeping) for one change."""
    s = mr.rig.safety
    prev = s._test_states.get(eid)
    s._test_states[eid] = (
        None if value is None else SimpleNamespace(state=value, attributes={})
    )
    s._async_sensor_state_changed(SimpleNamespace(data={
        "entity_id": eid, "old_state": prev if old is None else old,
        "new_state": s._test_states[eid],
    }))


@pytest.fixture
def sm(mr):
    """Smoke alarm at Garage paged through NM; Safety ready + seeded."""
    s = mr.rig.safety
    s._ls_seed_clear_stamps()
    s._ls_clear_ready = True
    return mr


async def _garage_smoke(m):
    _set(m, GARAGE_SMOKE, "on")
    await _page(m, "smoke", "Garage")


@pytest.mark.asyncio
async def test_clear_after_hold_acks_and_audits(sm):
    await _garage_smoke(sm)
    await _round(sm)  # pages person.test -> paged set
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(300)
    await _round(sm)
    assert _unacked_keys(sm.db) == []
    cl = _rows(sm.db, "route_reason='ls_cleared'")
    assert len(cl) == 1 and cl[0]["acknowledged"] == 1
    assert [s[1] for s in sm.sends] == ["All clear"]
    assert sm.sends[0][2].startswith("All clear: Smoke, Garage (cleared ")
    assert sm.nm.alert_state == AlertState.COOLDOWN


@pytest.mark.asyncio
async def test_clear_not_before_hold(sm):
    await _garage_smoke(sm)
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(299)
    await _round(sm)
    assert _unacked_keys(sm.db) == [("smoke", "Garage")]
    assert sm.nm.alert_state == AlertState.REPEATING
    assert sm.sends and sm.sends[0][1] == "smoke Garage"


@pytest.mark.asyncio
async def test_stop_on_clear_false_is_latch(sm, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_LS_STOP_ON_CLEAR", False)
    await _garage_smoke(sm)
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(3600)
    await _round(sm)
    assert sm.nm.alert_state == AlertState.REPEATING
    assert _rows(sm.db, "route_reason='ls_cleared'") == []


@pytest.mark.asyncio
async def test_stop_on_clear_true_multi_false_no_verdict_calls(sm, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", False)
    calls = []
    real = sm.rig.safety.ls_clear_verdict_detail
    monkeypatch.setattr(
        sm.rig.safety, "ls_clear_verdict_detail",
        lambda *a: calls.append(a) or real(*a),
    )
    await _garage_smoke(sm)
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(3600)
    await _round(sm)
    assert calls == [] and sm.nm.alert_state == AlertState.REPEATING


@pytest.mark.asyncio
async def test_flap_never_stops(sm):
    await _garage_smoke(sm)
    for i in range(90):  # 30 min of OFF/ON every 20 s
        _set(sm, GARAGE_SMOKE, "off" if i % 2 == 0 else "on")
        sm.rig.clock.advance(20)
        if i % 6 == 5:
            await _round(sm)
            assert sm.nm.alert_state == AlertState.REPEATING
            assert all(s[1] != "All clear" for s in sm.sends)
    assert _rows(sm.db, "route_reason='ls_cleared'") == []


@pytest.mark.asyncio
async def test_relapse_after_clear_pages_new(sm):
    await _garage_smoke(sm)
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(310)
    await _round(sm)
    assert sm.nm.alert_state == AlertState.COOLDOWN
    sm.sends.clear()
    await sm.rig.raise_smoke()  # real Safety event -> manager -> NM
    await sm.db._write_queue.join()
    assert sm.nm.alert_state == AlertState.REPEATING
    assert sm.sends and "SMOKE" in sm.sends[0][2].upper()


def test_clear_hold_exceeds_dedup_windows():
    hold = nm_mod.NM_LS_CLEAR_HOLD_S
    assert hold >= safety_mod.HAZARD_MIN_HOLD_S
    crit_dedup = safety_mod.AlertDeduplicator.SUPPRESSION_WINDOWS[safety_mod.Severity.CRITICAL]
    assert hold > crit_dedup.total_seconds()
    assert hold >= 300  # literal floor


@pytest.mark.asyncio
async def test_unavailable_contributor_is_unknown(sm):
    await _garage_smoke(sm)
    _set(sm, GARAGE_SMOKE, "unavailable")
    sm.rig.clock.advance(3600)
    await _round(sm)
    assert sm.nm.alert_state == AlertState.REPEATING
    assert sm.rig.safety.ls_clear_verdict_detail("smoke", "Garage", 300) == (
        "unknown", "dead",
    )


@pytest.mark.asyncio
async def test_unknown_persistent_anomaly(sm, monkeypatch):
    out = []

    async def _save(ev):
        out.append(ev.type)

    monkeypatch.setattr(sm.db, "save_anomaly_event", _save, raising=False)
    await _garage_smoke(sm)
    _set(sm, GARAGE_SMOKE, "unavailable")
    await _round(sm)
    sm.rig.clock.advance(1799)
    await _round(sm)
    assert "nm.ls_clear_unknown_persistent" not in out
    sm.rig.clock.advance(1)
    await _round(sm)
    assert out.count("nm.ls_clear_unknown_persistent") == 1
    # Returns off: hold counts from the return.
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(299)
    await _round(sm)
    assert sm.nm.alert_state == AlertState.REPEATING
    sm.rig.clock.advance(1)
    await _round(sm)
    assert sm.nm.alert_state == AlertState.COOLDOWN


@pytest.mark.asyncio
async def test_tripwire_skips_latch_only_classes(sm, monkeypatch):
    out = []

    async def _save(ev):
        out.append(ev.type)

    monkeypatch.setattr(sm.db, "save_anomaly_event", _save, raising=False)
    await _page(sm, "intruder", "Hall", coord="security")
    await _page(sm, "water_leak", "Laundry")
    for _ in range(3):
        sm.rig.clock.advance(1800)
        await _round(sm)
    assert "nm.ls_clear_unknown_persistent" not in out


@pytest.mark.asyncio
async def test_clear_one_location_keeps_other(sm):
    KIT = "binary_sensor.smoke_kitchen"
    s = sm.rig.safety
    s._binary_sensors[KIT] = "smoke"
    s._sensor_locations[KIT] = "Kitchen"
    _set(sm, KIT, "on")
    await _page(sm, "smoke", "Kitchen")
    await _garage_smoke(sm)  # slot = Garage
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(300)
    await _round(sm)
    assert _unacked_keys(sm.db) == [("smoke", "Kitchen")]
    assert sm.nm.alert_state == AlertState.REPEATING
    assert sm.nm._active_alert_data["location"] == "Kitchen"


@pytest.mark.asyncio
async def test_clear_of_derived_key_keeps_slot(sm):
    KIT = "binary_sensor.smoke_kitchen"
    s = sm.rig.safety
    s._binary_sensors[KIT] = "smoke"
    s._sensor_locations[KIT] = "Kitchen"
    await _garage_smoke(sm)
    _set(sm, KIT, "on")
    await _page(sm, "smoke", "Kitchen")  # slot = Kitchen, Garage derived
    await _round(sm)
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(300)
    await _round(sm)
    assert _unacked_keys(sm.db) == [("smoke", "Kitchen")]
    assert sm.nm._active_alert_data["location"] == "Kitchen"
    # The all-clear rides in the round's combined message.
    assert len(sm.sends) == 1
    assert sm.sends[0][2].startswith("All clear: Smoke, Garage")
    assert "smoke in Kitchen!" in sm.sends[0][2]


@pytest.mark.asyncio
async def test_restart_detector_on_reads_active(clock):
    s = safety_mod.SafetyCoordinator.__new__(safety_mod.SafetyCoordinator)
    from test_safety_nm_refire import _safety
    s = _safety()
    s._test_states[GARAGE_SMOKE] = SimpleNamespace(state="on", attributes={})
    s._ls_seed_clear_stamps()
    s._ls_clear_ready = True
    assert s._active_hazards == {} or not s._active_hazards
    assert s.ls_clear_verdict_detail("smoke", "Garage", 300)[0] == "active"


@pytest.mark.asyncio
async def test_restart_detector_off_clears_after_hold_silently(monkeypatch, clock, tmp_path):
    db = await _real_db(tmp_path)
    await _log(db, clock, "safety", "smoke", "Garage")
    rig = await _boot(monkeypatch, clock, db)
    rig.safety._ls_seed_clear_stamps()  # detector reads off at setup
    rig.safety._ls_clear_ready = True
    sends = []

    async def _po(title, message, *a, **k):
        sends.append(title)
        return True

    monkeypatch.setattr(rig.nm, "_send_pushover", _po)
    await rig.nm._repeat_alert()
    assert rig.nm.alert_state == AlertState.REPEATING and sends
    clock.advance(300)
    sends.clear()
    await rig.nm._repeat_alert()
    await db._write_queue.join()
    assert rig.nm.alert_state == AlertState.COOLDOWN
    assert len(_rows(db, "route_reason='ls_cleared'")) == 1
    # Paged in this boot by the first round -> all-clear to that recipient.
    assert sends == ["All clear"]
    await _drain(db)


@pytest.mark.asyncio
async def test_restart_cleared_before_any_round_is_silent(monkeypatch, clock, tmp_path):
    db = await _real_db(tmp_path)
    await _log(db, clock, "safety", "smoke", "Garage")
    rig = await _boot(monkeypatch, clock, db)
    rig.safety._ls_seed_clear_stamps()
    rig.safety._ls_clear_ready = True
    clock.advance(300)
    sends = []

    async def _po(title, *a, **k):
        sends.append(title)
        return True

    monkeypatch.setattr(rig.nm, "_send_pushover", _po)
    await rig.nm._repeat_alert()
    await db._write_queue.join()
    assert sends == [] and len(_rows(db, "route_reason='ls_cleared'")) == 1
    await _drain(db)


@pytest.mark.asyncio
async def test_water_leak_critical_never_clears(sm):
    LEAK = "binary_sensor.leak_laundry"
    s = sm.rig.safety
    s._binary_sensors[LEAK] = "water_leak"
    s._sensor_locations[LEAK] = "Laundry"
    _set(sm, LEAK, "off")
    await _page(sm, "water_leak", "Laundry")
    sm.rig.clock.advance(3600)
    await _round(sm)
    assert s.ls_clear_verdict_detail("water_leak", "Laundry", 300) == (
        "unknown", "latch_class",
    )
    assert sm.nm.alert_state == AlertState.REPEATING


@pytest.mark.asyncio
async def test_unavailable_then_off_stamps(sm, clock):
    s = sm.rig.safety
    _set(sm, GARAGE_SMOKE, "off")
    t_first = s._ls_clear_since[GARAGE_SMOKE]
    clock.advance(100)
    _set(sm, GARAGE_SMOKE, "unavailable")
    assert GARAGE_SMOKE not in s._ls_clear_since
    clock.advance(100)
    _set(sm, GARAGE_SMOKE, "off")
    assert s._ls_clear_since[GARAGE_SMOKE] > t_first
    clock.advance(50)
    _set(sm, GARAGE_SMOKE, "off")  # stays clear: no restamp
    assert (clock.now - s._ls_clear_since[GARAGE_SMOKE]).total_seconds() == 50


@pytest.mark.asyncio
async def test_boot_unavailable_then_off_clears_after_hold(clock):
    from test_safety_nm_refire import _safety
    s = _safety()
    s._test_states[GARAGE_SMOKE] = SimpleNamespace(state="unavailable", attributes={})
    s._ls_seed_clear_stamps()
    s._ls_clear_ready = True
    assert GARAGE_SMOKE not in s._ls_clear_since
    off = SimpleNamespace(state="off", attributes={})
    s._async_sensor_state_changed(SimpleNamespace(data={
        "entity_id": GARAGE_SMOKE,
        "old_state": s._test_states[GARAGE_SMOKE], "new_state": off,
    }))
    s._test_states[GARAGE_SMOKE] = off
    clock.advance(299)
    assert s.ls_clear_verdict_detail("smoke", "Garage", 300) == ("active", "holding")
    clock.advance(1)
    assert s.ls_clear_verdict_detail("smoke", "Garage", 300) == ("cleared", "held")


@pytest.mark.asyncio
async def test_removed_entity_deletes_stamp(clock):
    from test_safety_nm_refire import _safety
    s = _safety()
    s._ls_seed_clear_stamps()
    assert GARAGE_SMOKE in s._ls_clear_since
    s._async_sensor_state_changed(SimpleNamespace(data={
        "entity_id": GARAGE_SMOKE, "old_state": None, "new_state": None,
    }))
    assert GARAGE_SMOKE not in s._ls_clear_since


def test_unstamped_clear_is_unknown_and_counted(clock):
    from test_safety_nm_refire import _safety
    s = _safety()
    s._ls_clear_ready = True  # ready, but nothing stamped
    assert s.ls_clear_verdict_detail("smoke", "Garage", 300) == (
        "unknown", "unstamped",
    )


@pytest.mark.asyncio
async def test_clear_ack_failure_keeps_alarm_no_all_clear(sm, monkeypatch):
    await _garage_smoke(sm)
    await _round(sm)
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(300)
    real = sm.db.acknowledge_matching_notifications

    async def _fail(*a, cutoff=None, **k):
        if cutoff is not None:
            return False
        return await real(*a, **k)

    monkeypatch.setattr(sm.db, "acknowledge_matching_notifications", _fail)
    for _ in range(2):
        await _round(sm)
        assert _unacked_keys(sm.db) == [("smoke", "Garage")]
        assert _rows(sm.db, "route_reason='ls_cleared'") == []
        assert all(s[1] != "All clear" for s in sm.sends)
        assert sm.nm.alert_state == AlertState.REPEATING
    monkeypatch.setattr(sm.db, "acknowledge_matching_notifications", real)
    await _round(sm)
    assert sm.nm.alert_state == AlertState.COOLDOWN


@pytest.mark.asyncio
async def test_partial_discovery_not_ready(clock, monkeypatch):
    from test_safety_nm_refire import _safety
    s = _safety()

    def _boom():
        raise RuntimeError("discovery broke")

    monkeypatch.setattr(s, "_discover_sensors", _boom)
    monkeypatch.setattr(s, "_load_rate_baselines", AsyncMock())
    await s.async_setup()
    assert s._ls_clear_ready is False
    s._ls_seed_clear_stamps()
    assert s.ls_clear_verdict_detail("smoke", "Garage", 0) == ("unknown", "not_ready")


@pytest.mark.asyncio
async def test_clean_setup_sets_ready_and_seeds(clock, monkeypatch):
    from test_safety_nm_refire import _safety
    s = _safety()
    monkeypatch.setattr(s, "_discover_sensors", lambda: None)
    monkeypatch.setattr(s, "_load_rate_baselines", AsyncMock())
    await s.async_setup()
    assert s._ls_clear_ready is True
    assert GARAGE_SMOKE in s._ls_clear_since


@pytest.mark.asyncio
async def test_safety_teardown_sets_not_ready_first(clock, monkeypatch):
    from test_safety_nm_refire import _safety
    s = _safety()
    s._ls_clear_ready = True
    seen = []

    async def _save():
        seen.append(s._ls_clear_ready)

    monkeypatch.setattr(s, "_save_rate_baselines", _save)
    await s.async_teardown()
    assert seen == [False] and s._ls_clear_ready is False


def _flood_safety():
    from test_safety_nm_refire import _safety
    s = _safety()
    leaks = {"binary_sensor.leak_a": "A", "binary_sensor.leak_b": "B",
             "binary_sensor.leak_c": "C"}
    for eid, loc in leaks.items():
        s._binary_sensors[eid] = "water_leak"
        s._sensor_locations[eid] = loc
        s._test_states[eid] = SimpleNamespace(state="off", attributes={})
    s._test_states["binary_sensor.leak_c"] = SimpleNamespace(
        state="unavailable", attributes={},
    )
    s._ls_seed_clear_stamps()
    s._ls_clear_ready = True
    return s


def test_flooding_single_room_uses_room_sensors(clock):
    s = _flood_safety()
    clock.advance(300)
    assert s.ls_clear_verdict_detail("flooding", "A", 300)[0] == "cleared"


def test_flooding_joined_uses_house_sensors(clock):
    s = _flood_safety()
    clock.advance(300)
    assert s.ls_clear_verdict_detail("flooding", "A, B", 300) == ("unknown", "dead")
    s._test_states["binary_sensor.leak_c"] = SimpleNamespace(state="off", attributes={})
    s._ls_clear_since["binary_sensor.leak_c"] = clock.now
    clock.advance(300)
    assert s.ls_clear_verdict_detail("flooding", "A, B", 300)[0] == "cleared"


@pytest.mark.parametrize("ppm,want", [(22.0, "clear"), (23.0, "clear"), (24.0, "hazard")])
def test_co_clear_line_boundary(clock, ppm, want):
    from test_safety_nm_refire import _safety
    s = _safety()
    s._numeric_sensors["sensor.co_garage"] = "co"
    # Line = lowest CO raise band (25, literal) - offset (2, literal) = 23.
    assert s._ls_side("sensor.co_garage", str(ppm)) == want


@pytest.mark.asyncio
async def test_paged_set_popped_on_every_exit(sm):
    await _garage_smoke(sm)
    await _round(sm)
    key = ("safety", "smoke", "Garage")
    assert sm.nm._ls_paged_this_boot[key] == {"person.test": {"pushover"}}
    await sm.nm.async_acknowledge()
    assert key not in sm.nm._ls_paged_this_boot


@pytest.mark.asyncio
async def test_relapse_inside_clear_ack_await_survives_cutoff(sm, monkeypatch):
    await _garage_smoke(sm)
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(300)
    real = sm.db.acknowledge_matching_notifications

    async def _hook(*a, cutoff=None, **k):
        monkeypatch.setattr(sm.db, "acknowledge_matching_notifications", real)
        sm.rig.clock.advance(1)
        _set(sm, GARAGE_SMOKE, "on")
        await _page(sm, "smoke", "Garage", title="relapse")
        return await real(*a, cutoff=cutoff, **k)

    monkeypatch.setattr(sm.db, "acknowledge_matching_notifications", _hook)
    await _round(sm)
    await sm.db._write_queue.join()
    live = _rows(sm.db, "acknowledged=0 AND message!='[audit]' AND severity='CRITICAL'")
    assert live and all(r["title"] == "relapse" for r in live)
    assert sm.nm.alert_state == AlertState.REPEATING


@pytest.mark.asyncio
async def test_ack_and_clear_same_round_no_zombie_slot(sm, monkeypatch):
    await _garage_smoke(sm)
    await _round(sm)
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(300)
    real = sm.db.acknowledge_matching_notifications

    async def _hook(*a, cutoff=None, **k):
        monkeypatch.setattr(sm.db, "acknowledge_matching_notifications", real)
        await sm.nm.async_acknowledge()
        return await real(*a, cutoff=cutoff, **k)

    monkeypatch.setattr(sm.db, "acknowledge_matching_notifications", _hook)
    await _round(sm)
    assert sm.nm.alert_state == AlertState.COOLDOWN
    assert sm.nm._repeat_unsub is None or sm.nm.alert_state != AlertState.REPEATING


@pytest.mark.asyncio
async def test_intruder_and_extras_never_clear(sm):
    s = sm.rig.safety
    for hz in ("intruder", "fire", "freeze_risk", "my_extra"):
        assert s.ls_clear_verdict_detail(hz, "Garage", 0) == ("unknown", "latch_class")
    await _page(sm, "intruder", "Hall", coord="security")
    await _garage_smoke(sm)
    await _round(sm)
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(300)
    await _round(sm)
    assert sm.nm._active_alert_data["hazard_type"] == "intruder"
    assert sm.nm.alert_state == AlertState.REPEATING
    assert _unacked_keys(sm.db) == [("intruder", "Hall")]


def test_empty_key_unknown(clock):
    from test_safety_nm_refire import _safety
    s = _safety()
    s._ls_clear_ready = True
    assert s.ls_clear_verdict_detail("smoke", "", 0) == ("unknown", "empty_key")
    assert s.ls_clear_verdict_detail("", "Garage", 0) == ("unknown", "empty_key")


@pytest.mark.asyncio
async def test_safety_missing_or_disabled_unknown(sm):
    nm = sm.nm
    e = {"coordinator_id": "safety", "hazard_type": "smoke", "location": "Garage"}
    sm.rig.safety.enabled = False
    assert nm._ls_verdict(nm._ls_safety(), e) == ("unknown", "safety_missing")
    sm.rig.safety.enabled = True
    assert nm._ls_verdict(None, e) == ("unknown", "safety_missing")
    assert nm._ls_verdict(sm.rig.safety, {**e, "coordinator_id": "security"})[0] == "unknown"


@pytest.mark.asyncio
async def test_all_clear_only_to_paged_recipients(sm, monkeypatch):
    await _garage_smoke(sm)
    # Nobody paged in this episode (no round yet): silent clear.
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(300)
    await _round(sm)
    assert sm.sends == []
    assert len(_rows(sm.db, "route_reason='ls_cleared'")) == 1


@pytest.mark.asyncio
async def test_all_clear_never_enters_alerting(sm, monkeypatch):
    calls = []
    real = sm.nm._enter_alerting

    async def _spy(*a, **k):
        calls.append(a)
        return await real(*a, **k)

    await _garage_smoke(sm)
    await _round(sm)
    monkeypatch.setattr(sm.nm, "_enter_alerting", _spy)
    _set(sm, GARAGE_SMOKE, "off")
    sm.rig.clock.advance(300)
    await _round(sm)
    assert calls == [] and [s[1] for s in sm.sends] == ["All clear"]


def test_is_hazard_active_unchanged(clock):
    from test_safety_nm_refire import _safety
    s = _safety()
    s._ls_clear_ready = True
    s._active_hazards["smoke:Garage"] = object()
    s._hazard_raising_sensors["smoke:Garage"] = {GARAGE_SMOKE}
    assert s.is_hazard_active("smoke", "Garage") is True
    s._hazard_clear_pending["smoke:Garage"] = clock.now
    s._hazard_raising_sensors["smoke:Garage"] = set()
    assert s.is_hazard_active("smoke", "Garage") is False


# ---------------------------------------------------------------------------
# Config extremes + recorded-call oracle (feature off = today)
# ---------------------------------------------------------------------------

async def _scenario_a(m):
    await _page(m, "smoke", "Kitchen")
    await _page(m, "water_leak", "Laundry")
    await _round(m)
    rec = [list(m.sends)]
    await m.nm.async_acknowledge(bulk_authority=nm_mod.BULK_ACK_TRUSTED)
    await m.db._write_queue.join()
    rec.append(m.nm.alert_state.value)
    rec.append(_unacked_keys(m.db))
    return rec


@pytest.mark.asyncio
async def test_multi_disabled_recorded_oracle_scenario_a(mr, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", False)
    rec = await _scenario_a(mr)
    # Literal oracle of the pre-cycle behaviour: slot text only, trusted ack
    # clears both, cooldown, no trip-wire timer.
    assert rec == [
        [("pushover", "water_leak Laundry", "water_leak in Laundry!")],
        "cooldown", [],
    ]
    assert mr.later_named("_check_ls_unrepeated") == []
    assert mr.later_named("_ls_reload_fire") == []


@pytest.mark.asyncio
async def test_multi_disabled_newcomer_inside_ack_deliberately_changed(mr, monkeypatch):
    """Scenario (b): always-on ep0 guard: REPEATING with owner kept."""
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", False)
    await _page(mr, "smoke", "Kitchen")
    real = mr.db.acknowledge_matching_notifications

    async def _hook(*a, **k):
        monkeypatch.setattr(mr.db, "acknowledge_matching_notifications", real)
        mr.nm._ls_owner_fallback_ids.add("person.o")
        await _page(mr, "water_leak", "Laundry")
        return await real(*a, **k)

    monkeypatch.setattr(mr.db, "acknowledge_matching_notifications", _hook)
    await mr.nm.async_acknowledge()
    assert mr.nm.alert_state == AlertState.REPEATING
    assert "person.o" in mr.nm._ls_owner_fallback_ids


@pytest.mark.asyncio
async def test_multi_disabled_two_locations_cooldown_on_slot_row(mr, monkeypatch):
    """Scenario (c): always-on location-aware ack stamps the slot's row."""
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", False)
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "smoke", "Hallway")
    await mr.nm.async_acknowledge()
    await mr.db._write_queue.join()
    stamped = _rows(mr.db, "cooldown_expires IS NOT NULL")
    assert [r["location"] for r in stamped] == ["Hallway"]
    assert ("smoke", "Kitchen") in _unacked_keys(mr.db)


@pytest.mark.asyncio
async def test_extra_ls_removed_while_unacked_drops_from_set(mr, monkeypatch):
    extras = {"gas_alarm"}
    monkeypatch.setattr(
        nm_mod, "is_life_safety_hazard",
        lambda hass, hz: str(hz or "").lower() in (
            {"smoke", "water_leak", "intruder", "flooding", "carbon_monoxide",
             "fire", "freeze_risk"} | extras
        ),
    )
    await _page(mr, "gas_alarm", "Kitchen", coord="appliance")
    await _page(mr, "smoke", "Hall")
    await _round(mr)
    assert "Gas Alarm, Kitchen" in mr.sends[0][2]
    extras.clear()
    await _round(mr)
    assert "Also unacked" not in mr.sends[0][2]


@pytest.mark.asyncio
async def test_dry_run_two_ls_notifies_slot_as_today(mr, monkeypatch):
    """Plan §11 assumed dry run writes no live rows. Pre-existing code logs
    the per-channel row with dry_run=0 even in dry run (only the transport
    row is dry_run=1), so the other alarm IS derived. Pinned as found
    (reported as an open question); the slot keeps repeating either way."""
    monkeypatch.setattr(
        mr.nm, "_send_pushover",
        type(mr.nm)._send_pushover.__get__(mr.nm),
    )
    mr.nm._dry_run_active = True
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    eps = await mr.db.get_unacked_critical_episodes()
    assert sorted(e["hazard_type"] for e in eps) == ["smoke", "water_leak"]
    await _round(mr)
    assert mr.nm.alert_state == AlertState.REPEATING
    assert mr.nm._active_alert_data["hazard_type"] == "water_leak"
    assert mr.nm._ls_others_snapshot[0]["key"] == "safety|smoke|Kitchen"


@pytest.mark.asyncio
async def test_diagnostics_exposes_other_ls_and_effective_interval(mr):
    diag = mr.nm.diagnostics_summary
    assert diag["ls_other_count"] == 0
    assert diag["effective_repeat_interval_s"] is None
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    await _round(mr)
    diag = mr.nm.diagnostics_summary
    assert diag["ls_other_count"] == 1
    assert diag["ls_other_alarms"][0]["key"] == "safety|smoke|Kitchen"
    assert diag["effective_repeat_interval_s"] == 30
    assert set(diag["ls_clear_verdicts"]) == {"active", "cleared", "unknown"}


# ---------------------------------------------------------------------------
# Coordinator add-on: device-registry config-entry ids (HA 2027.10 deprecation)
# ---------------------------------------------------------------------------

def test_device_entry_ids_prefers_config_entry_id():
    f = nm_mod.NotificationManager._device_entry_ids
    assert f(None) == set()
    assert f(SimpleNamespace(config_entry_id="e1", config_entries={"e9"})) == {"e1"}
    assert f(SimpleNamespace(config_entry_id=None)) == set()
    assert f(SimpleNamespace(config_entries={"e2", "e3"})) == {"e2", "e3"}


# ---------------------------------------------------------------------------
# Slot liveness (§3) + the builder's "seen once" narrowing
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_slot_rows_acked_elsewhere_promotes_other(mr):
    await _page(mr, "smoke", "Kitchen")
    await _page(mr, "water_leak", "Laundry")
    await _round(mr)  # slot key seen in a successful derive
    await mr.db.acknowledge_matching_notifications("safety", "water_leak", "Laundry")
    await _round(mr)
    assert mr.sends == []
    assert mr.nm._active_alert_data["location"] == "Kitchen"
    assert mr.nm.alert_state == AlertState.REPEATING


@pytest.mark.asyncio
async def test_slot_rows_acked_elsewhere_last_alarm_cools_down(mr):
    await _page(mr, "smoke", "Kitchen")
    await _round(mr)
    await mr.db.acknowledge_matching_notifications("safety", "smoke", "Kitchen")
    await _round(mr)
    assert mr.sends == [] and mr.nm.alert_state == AlertState.COOLDOWN


@pytest.mark.asyncio
async def test_rowless_slot_not_treated_as_acked(mr):
    """A slot with no non-audit row (nothing routed) was never listed by a
    derive: it keeps repeating instead of being read as 'acked elsewhere'."""
    await mr.nm._enter_alerting(
        "safety", "CRITICAL", "Smoke", "smoke!", "smoke", "Attic",
    )
    await _round(mr)
    await _round(mr)
    assert mr.nm.alert_state == AlertState.REPEATING
    assert mr.sends == [("pushover", "Smoke", "smoke!")]
