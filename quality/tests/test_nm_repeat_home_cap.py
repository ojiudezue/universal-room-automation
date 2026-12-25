"""NM-PERIMETER-REPEAT-STORM-1: unacked non-life-safety CRITICAL repeats stop
after the first hour when the house is home; away/vacation keep the ladder;
life-safety untouched; unknown house state keeps paging; knob 0 = legacy.

Drives the real repeat chain (async_notify -> _schedule_repeat ->
_repeat_alert) with a fake clock and a captured async_call_later.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from test_notification_manager import _make_hass, _make_config  # noqa: F401

from custom_components.universal_room_automation.const import (
    CONF_NM_PERSONS,
    CONF_NM_PERSON_DELIVERY_PREF,
    CONF_NM_PERSON_ENTITY,
    CONF_NM_PERSON_PUSHOVER_KEY,
    CONF_NM_PUSHOVER_ENABLED,
    CONF_NM_PUSHOVER_SEVERITY,
    CONF_NM_QUIET_USE_HOUSE_STATE,
    DOMAIN,
    NM_DELIVERY_IMMEDIATE,
)
from custom_components.universal_room_automation.domain_coordinators import (
    notification_manager as nm_mod,
)
from custom_components.universal_room_automation.domain_coordinators.notification_manager import (
    AlertState,
    NotificationManager,
)
from custom_components.universal_room_automation.domain_coordinators.base import Severity



@pytest.fixture(autouse=True)
def _nm_cycle1_repeat_all_criticals(monkeypatch):
    """NM alerts cycle 1 D3: these tests cover the repeat engine for
    non-life-safety CRITICALs, which now runs only under the kill switch
    NM_REPEAT_LIFE_SAFETY_ONLY=False (pre-cycle). Scoped, auto-restored."""
    from custom_components.universal_room_automation.domain_coordinators import (
        notification_manager as _nm_c1,
    )
    monkeypatch.setattr(_nm_c1, "NM_REPEAT_LIFE_SAFETY_ONLY", False)
    # D4 home-awake one-quiet-push off too (its kill switch): these rigs
    # page security hazards in home states to exercise the repeat engine.
    monkeypatch.setattr(_nm_c1, "NM_HOME_AWAKE_STATES", frozenset())
    yield

@pytest.fixture(autouse=True)
def _exterior_no_repeat_off(monkeypatch):
    """PERIMETER-ALERT-STORM-AWAY-1 D3: an exterior_person CRITICAL no longer
    repeats. The home cap / home budget machinery (all non-life-safety hazards) is pinned with D3 at its kill switch
    (PERIMETER_VISIT_GAP_S = 0); D3 itself is pinned in
    test_nm_exterior_person_no_repeat.py."""
    monkeypatch.setitem(
        NotificationManager._exterior_person_no_repeat.__globals__,
        "PERIMETER_VISIT_GAP_S", 0,
    )

T0 = datetime(2026, 11, 16, 0, 0, 18, tzinfo=timezone.utc)


class _FakeDB:
    """Records log_notification kwargs; every other DB call is a no-op."""

    def __init__(self, active_row=None):
        self.rows: list[dict] = []
        self.cooldowns: list[tuple] = []
        self.acked = False
        self._active = active_row

    async def log_notification(self, *args, **kwargs):
        names = ["coordinator_id", "severity", "title", "message",
                 "hazard_type", "location", "person_id", "channel", "delivered"]
        row = dict(zip(names, args))
        row.update(kwargs)
        self.rows.append(row)
        if (row.get("severity") == "CRITICAL" and row.get("message") != "[audit]"
                and not row.get("acknowledged")):
            # an unacked page row, as get_active_critical would return it
            self._active = dict(row, id=len(self.rows),
                                timestamp=nm_mod.dt_util.utcnow().isoformat())
        return len(self.rows)

    async def get_active_critical(self):
        return self._active

    async def acknowledge_notification(self, **_kw):
        # Real DB: acks only the newest slot row; sibling per-channel rows
        # stay unacked until acknowledge_matching_notifications.
        self.acked = True
        return 7

    async def acknowledge_matching_notifications(self, *_a):
        self._active = None

    async def set_cooldown(self, row_id, expires):
        self.cooldowns.append((row_id, expires))

    async def get_active_cooldown(self):
        if not self.cooldowns:
            return None
        return {"id": self.cooldowns[-1][0], "cooldown_expires": self.cooldowns[-1][1],
                "hazard_type": "exterior_person", "location": "front_yard"}

    async def get_notifications_today(self):
        return []

    def __getattr__(self, name):
        return AsyncMock(return_value=None)


def _cfg():
    return _make_config(**{
        CONF_NM_PUSHOVER_ENABLED: True,
        CONF_NM_PUSHOVER_SEVERITY: "LOW",
        CONF_NM_QUIET_USE_HOUSE_STATE: True,
        CONF_NM_PERSONS: [{
            CONF_NM_PERSON_ENTITY: "person.oji",
            CONF_NM_PERSON_PUSHOVER_KEY: "pk_oji",
            CONF_NM_PERSON_DELIVERY_PREF: NM_DELIVERY_IMMEDIATE,
        }],
    })


class _Rig:
    def __init__(self, monkeypatch, house_state, db=None):
        self.now = [T0]
        self.delays: list[float] = []
        monkeypatch.setattr(nm_mod.dt_util, "utcnow", lambda: self.now[0])

        self.handles: list[MagicMock] = []

        def _call_later(_hass, delay, _cb):
            # NM multi-alarm §9: the LS trip-wire check armed on every
            # COOLDOWN/IDLE entry is not a repeat or cooldown timer.
            if getattr(_cb, "__name__", "") == "_check_ls_unrepeated":
                return MagicMock()
            self.delays.append(delay)
            self.handles.append(MagicMock())
            return self.handles[-1]

        monkeypatch.setattr(nm_mod, "async_call_later", _call_later)
        self.hass = _make_hass()
        if house_state is not None:
            cm = MagicMock()
            cm.house_state = house_state
            self.hass.data[DOMAIN]["coordinator_manager"] = cm
        self.db = db if db is not None else _FakeDB()
        self.hass.data[DOMAIN]["database"] = self.db
        nm = NotificationManager(self.hass, _cfg())
        nm._send_pushover = AsyncMock()
        nm._send_companion = AsyncMock()
        nm._send_whatsapp = AsyncMock()
        nm._send_imessage = AsyncMock()
        nm._send_tts = AsyncMock()
        self.nm = nm

    async def arm(self, hazard="exterior_person"):
        await self.nm.async_notify(
            "perimeter_alert", Severity.CRITICAL, "Perimeter Alert",
            "Person on porch", hazard_type=hazard, location="front_yard",
        )
        self.nm._send_pushover.reset_mock()

    async def tick(self):
        """Advance the fake clock by the scheduled delay and fire it."""
        self.now[0] = self.now[0] + timedelta(seconds=self.delays[-1])
        await self.nm._repeat_alert()

    def resends(self):
        return self.nm._send_pushover.await_count

    def rows(self, reason):
        return [r for r in self.db.rows if r.get("route_reason") == reason]


@pytest.mark.asyncio
async def test_home_stops_after_first_hour(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await rig.arm()
    for _ in range(11):  # ticks at 300 .. 3300 s
        await rig.tick()
    assert rig.resends() == 11
    assert rig.nm.alert_state == AlertState.REPEATING
    await rig.tick()  # t = 3600 s -> cap
    assert rig.resends() == 11
    # same end state as an ack: COOLDOWN, exterior_person default 10 min
    assert rig.nm.alert_state == AlertState.COOLDOWN
    assert rig.nm._cooldown_remaining == 600
    assert rig.delays[-1] == 600  # cooldown expiry timer, not a repeat
    assert rig.db.acked is True
    assert rig.db.cooldowns == [(7, (T0 + timedelta(seconds=4200)).isoformat())]
    # the pending repeat handle is cancelled (no timer left armed)
    rig.handles[-2].assert_called_once_with()
    assert rig.nm._repeat_unsub is None
    # a stray repeat tick is a no-op (state is not REPEATING)
    await rig.nm._repeat_alert()
    assert rig.resends() == 11
    capped = rig.rows("repeat_capped_home")
    assert len(capped) == 1
    assert capped[0]["bucket_outcome"] == "repeat_capped_home"
    assert capped[0]["acknowledged"] == 1
    digest = [r for r in rig.db.rows if r.get("channel") == "digest"]
    assert len(digest) == 1
    assert digest[0]["person_id"] == "person.oji"
    assert digest[0]["severity"] == "MEDIUM"
    assert digest[0]["delivered"] == 0
    assert "home_day" in digest[0]["message"]


@pytest.mark.asyncio
async def test_home_boundary_3599_sends_3600_caps(monkeypatch):
    rig = _Rig(monkeypatch, "home_evening")
    await rig.arm()
    rig.now[0] = T0 + timedelta(seconds=3599)
    await rig.nm._repeat_alert()
    assert rig.resends() == 1
    assert rig.nm.alert_state == AlertState.REPEATING
    rig.now[0] = T0 + timedelta(seconds=3600)
    await rig.nm._repeat_alert()
    assert rig.resends() == 1
    assert rig.nm.alert_state == AlertState.COOLDOWN


@pytest.mark.parametrize("state", ["away", "vacation"])
@pytest.mark.asyncio
async def test_away_continues_at_1800(monkeypatch, state):
    rig = _Rig(monkeypatch, state)
    await rig.arm()
    for _ in range(12):
        await rig.tick()
    assert rig.resends() == 12
    assert rig.delays[-1] == 1800
    for _ in range(3):
        await rig.tick()
    assert rig.resends() == 15
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.rows("repeat_capped_home") == []


@pytest.mark.parametrize("state", [None, "", "unknown"])
@pytest.mark.asyncio
async def test_unknown_house_state_keeps_paging(monkeypatch, state):
    rig = _Rig(monkeypatch, state)
    await rig.arm()
    for _ in range(14):
        await rig.tick()
    assert rig.resends() == 14
    assert rig.delays[-1] == 1800
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.rows("repeat_capped_home") == []


@pytest.mark.parametrize("hazard,interval", [("intruder", 30), ("smoke", 1800)])
@pytest.mark.asyncio
async def test_life_safety_never_capped_at_home(monkeypatch, hazard, interval):
    rig = _Rig(monkeypatch, "home_day")
    await rig.arm(hazard)
    # jump the page to 2 h old, home: life-safety still pages
    rig.now[0] = T0 + timedelta(seconds=7200)
    await rig.nm._repeat_alert()
    await rig.nm._repeat_alert()
    assert rig.resends() == 2
    assert rig.delays[-1] == interval
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.rows("repeat_capped_home") == []


@pytest.mark.asyncio
async def test_knob_zero_is_legacy(monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_REPEAT_HOME_CAP_S", 0)
    rig = _Rig(monkeypatch, "home_day")
    await rig.arm()
    for _ in range(14):
        await rig.tick()
    assert rig.resends() == 14
    assert rig.delays[-1] == 1800
    assert rig.nm.alert_state == AlertState.REPEATING


@pytest.mark.asyncio
async def test_each_resend_logs_one_numbered_row(monkeypatch):
    rig = _Rig(monkeypatch, "away")
    await rig.arm()
    for _ in range(3):
        await rig.tick()
    rows = rig.rows("repeat")
    assert [r["matrix_branch"] for r in rows] == ["repeat_1", "repeat_2", "repeat_3"]
    assert all(r["acknowledged"] == 1 for r in rows)
    assert all(r["channel"] == "pushover" for r in rows)
    assert all(r["delivered"] == 1 for r in rows)
    assert all(r["message"] == "[audit]" for r in rows)


@pytest.mark.asyncio
async def test_ack_still_ends_repeat(monkeypatch):
    rig = _Rig(monkeypatch, "away")
    await rig.arm()
    await rig.tick()
    await rig.nm.async_acknowledge(safe_word_verified=True)
    assert rig.nm.alert_state != AlertState.REPEATING
    before = rig.resends()
    await rig.nm._repeat_alert()
    assert rig.resends() == before


@pytest.mark.parametrize("state,capped", [("home_day", True), ("away", False)])
@pytest.mark.asyncio
async def test_restored_page_follows_same_rule(monkeypatch, state, capped):
    row = {
        "id": 7,
        "coordinator_id": "perimeter_alert", "title": "Perimeter Alert",
        "message": "Person on porch", "hazard_type": "exterior_person",
        "location": "front_yard", "timestamp": T0.isoformat(),
    }
    rig = _Rig(monkeypatch, state, db=_FakeDB(active_row=row))
    rig.now[0] = T0 + timedelta(seconds=7200)
    await rig.nm._recover_state_from_db()
    assert rig.nm.alert_state == AlertState.REPEATING
    await rig.tick()
    if capped:
        assert rig.resends() == 0
        assert rig.nm.alert_state == AlertState.COOLDOWN
        assert len(rig.rows("repeat_capped_home")) == 1
    else:
        assert rig.resends() == 1
        assert rig.nm.alert_state == AlertState.REPEATING


@pytest.mark.asyncio
async def test_restart_after_cap_does_not_recap_or_resend(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await rig.arm()
    rig.now[0] = T0 + timedelta(seconds=3600)
    await rig.nm._repeat_alert()
    assert rig.nm.alert_state == AlertState.COOLDOWN
    # restart: fresh NM on the same DB, 5 min into the cooldown
    rig.now[0] = T0 + timedelta(seconds=3900)
    nm2 = NotificationManager(rig.hass, _cfg())
    nm2._send_pushover = AsyncMock()
    await nm2._recover_state_from_db()
    assert nm2.alert_state == AlertState.COOLDOWN
    await nm2._repeat_alert()
    assert nm2._send_pushover.await_count == 0
    assert len(rig.rows("repeat_capped_home")) == 1


@pytest.mark.asyncio
async def test_new_critical_in_cooldown_follows_existing_rule(monkeypatch):
    """Existing rule (notification_manager.py _enter_alerting, "Cancel any
    existing cooldown/countdown from a previous alert"): COOLDOWN does not
    block a new CRITICAL; it cancels the cooldown and starts a new chain.
    The cap inherits exactly what an ack does today. (A same-hazard page is
    covered by the option-A home budget tests below; a different hazard
    still follows this rule.)"""
    rig = _Rig(monkeypatch, "home_day")
    await rig.arm()
    rig.now[0] = T0 + timedelta(seconds=3600)
    await rig.nm._repeat_alert()
    assert rig.nm.alert_state == AlertState.COOLDOWN
    rig.now[0] = T0 + timedelta(seconds=3700)  # past the 60 s CRITICAL dedup
    await rig.arm("exterior_vehicle")
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.nm._cooldown_remaining == 0
    assert rig.delays[-1] == 300


# ---------------------------------------------------------------------------
# Option A (operator 2026-11-16): the hour of repeats is a per-hazard budget
# per home session, not per page.
# ---------------------------------------------------------------------------


async def _page(rig, hazard="exterior_person", location="front_yard"):
    """A NEW page; returns how many first-notification sends it made."""
    before = rig.nm._send_pushover.await_count
    await rig.nm.async_notify(
        "perimeter_alert", Severity.CRITICAL, "Perimeter Alert",
        "Person on porch", hazard_type=hazard, location=location,
    )
    return rig.nm._send_pushover.await_count - before


async def _use_budget(rig):
    """First page at T0, capped at T0+3600 at home."""
    await rig.arm()
    for _ in range(12):
        await rig.tick()
    assert rig.nm.alert_state == AlertState.COOLDOWN
    assert rig.resends() == 11


@pytest.mark.asyncio
async def test_budget_second_page_sends_once_no_repeats(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    rig.now[0] = T0 + timedelta(seconds=3600 + 1200)  # 20 min later
    n_delays = len(rig.delays)
    assert await _page(rig, location="side_yard") == 1
    assert rig.nm.alert_state == AlertState.COOLDOWN
    assert rig.delays[n_delays:] == [600]  # cooldown expiry only, no 300 s repeat
    skipped = rig.rows("repeat_skipped_home_budget")
    assert len(skipped) == 1
    assert skipped[0]["bucket_outcome"] == "repeat_skipped_home_budget"
    # no extra digest line for a skip (the page itself was delivered)
    assert len([r for r in rig.db.rows if r.get("channel") == "digest"]) == 1
    # a stray repeat tick sends nothing
    await rig.nm._repeat_alert()
    assert rig.nm._send_pushover.await_count == 11 + 1


@pytest.mark.asyncio
async def test_budget_reset_by_away_signal(monkeypatch):
    from custom_components.universal_room_automation.domain_coordinators.signals import (
        HouseStateChange,
    )
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    # the real presence payload (presence.py:9916-9925) is a dict
    rig.nm._on_house_state_for_repeat_budget(
        {"old_state": "home_day", "new_state": "away",
         "trigger": "test", "confidence": 1.0},
    )
    rig.now[0] = T0 + timedelta(seconds=4800)
    await _page(rig, location="side_yard")  # back home (cm still home_day)
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.delays[-1] == 300


@pytest.mark.asyncio
async def test_page_while_away_gets_full_ladder_budget_kept(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    cm = rig.hass.data[DOMAIN]["coordinator_manager"]
    cm.house_state = "away"
    rig.now[0] = T0 + timedelta(seconds=4800)
    await _page(rig, location="side_yard")
    assert rig.nm.alert_state == AlertState.REPEATING  # full ladder while away
    assert rig.delays[-1] == 300
    # decision-time away does NOT clear (boot-default AWAY would wipe it)
    assert "exterior_person" in rig.nm._repeat_home_budget


@pytest.mark.asyncio
async def test_budget_reset_after_6h_quiet_boundary(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)  # last page of the hazard at T0
    rig.now[0] = T0 + timedelta(seconds=21599)
    await _page(rig, location="side_yard")
    assert rig.nm.alert_state == AlertState.COOLDOWN  # still in budget
    # that page refreshed last_page_at to T0+21599, so 21599 s later the
    # budget still holds (it would have expired if measured from T0)
    rig.now[0] = T0 + timedelta(seconds=21599 + 21599)
    await _page(rig, location="back_yard")
    assert rig.nm.alert_state == AlertState.COOLDOWN
    rig.now[0] = T0 + timedelta(seconds=21599 + 21599 + 21600)
    await _page(rig, location="garage")
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.delays[-1] == 300


@pytest.mark.asyncio
async def test_budget_knob_zero_disables(monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_REPEAT_HOME_BUDGET_RESET_S", 0)
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    rig.now[0] = T0 + timedelta(seconds=4800)
    # even with a skewed (future) last_page_at, knob 0 means no budget
    rig.nm._repeat_home_budget["exterior_person"] = {
        "used_at": T0.isoformat(),
        "last_page_at": (T0 + timedelta(seconds=9000)).isoformat(),
    }
    await _page(rig, location="side_yard")
    assert rig.nm.alert_state == AlertState.REPEATING


@pytest.mark.asyncio
async def test_budget_survives_restart(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    persisted = rig.nm.get_persistence_state()
    nm2 = NotificationManager(rig.hass, _cfg())
    for ch in ("pushover", "companion", "whatsapp", "imessage", "tts"):
        setattr(nm2, f"_send_{ch}", AsyncMock())
    nm2.restore_persistence_state(persisted)
    rig.nm = nm2
    rig.now[0] = T0 + timedelta(seconds=4800)
    assert await _page(rig, location="side_yard") == 1
    assert nm2.alert_state == AlertState.COOLDOWN
    assert len(rig.rows("repeat_skipped_home_budget")) == 1


@pytest.mark.parametrize("hazard,interval", [("intruder", 30), ("smoke", 300)])
@pytest.mark.asyncio
async def test_budget_never_applies_to_life_safety(monkeypatch, hazard, interval):
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    # even a (seeded) used budget for the life-safety hazard is ignored
    rig.nm._repeat_home_budget[hazard] = {
        "used_at": T0.isoformat(), "last_page_at": T0.isoformat(),
    }
    rig.now[0] = T0 + timedelta(seconds=4800)
    await _page(rig, hazard=hazard, location="kitchen")
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.delays[-1] == interval


@pytest.mark.asyncio
async def test_budget_is_per_hazard(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    rig.now[0] = T0 + timedelta(seconds=4800)
    await _page(rig, hazard="exterior_vehicle", location="driveway")
    assert rig.nm.alert_state == AlertState.REPEATING


@pytest.mark.asyncio
async def test_budget_unknown_house_state_keeps_paging(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    rig.hass.data[DOMAIN]["coordinator_manager"].house_state = "unknown"
    rig.now[0] = T0 + timedelta(seconds=4800)
    await _page(rig, location="side_yard")
    assert rig.nm.alert_state == AlertState.REPEATING


@pytest.mark.asyncio
async def test_setup_subscribes_house_state_and_teardown_unsubs(monkeypatch):
    """Wire-in anchor: async_setup connects SIGNAL_HOUSE_STATE_CHANGED to the
    budget-reset handler; async_teardown cancels it."""
    import homeassistant.helpers.dispatcher as disp
    from custom_components.universal_room_automation.domain_coordinators.signals import (
        SIGNAL_HOUSE_STATE_CHANGED, HouseStateChange,
    )
    connected: dict = {}
    unsubs: dict = {}

    def _connect(_hass, signal, target):
        connected[signal] = target
        unsubs[signal] = MagicMock()
        return unsubs[signal]

    monkeypatch.setattr(disp, "async_dispatcher_connect", _connect)
    rig = _Rig(monkeypatch, "home_day")
    await rig.nm.async_setup()
    await _use_budget(rig)
    assert rig.nm._repeat_home_budget
    connected[SIGNAL_HOUSE_STATE_CHANGED](
        {"old_state": "home_day", "new_state": "vacation",
         "trigger": "test", "confidence": 1.0},
    )
    assert rig.nm._repeat_home_budget == {}
    await rig.nm.async_teardown()
    unsubs[SIGNAL_HOUSE_STATE_CHANGED].assert_called_once_with()


@pytest.mark.asyncio
async def test_dataclass_payload_also_clears(monkeypatch):
    from custom_components.universal_room_automation.domain_coordinators.signals import (
        HouseStateChange,
    )
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    rig.nm._on_house_state_for_repeat_budget(
        HouseStateChange("home_day", "away", 1.0, "test"),
    )
    assert rig.nm._repeat_home_budget == {}


@pytest.mark.parametrize("payload", [
    {"old_state": None, "new_state": "away"},
    {"old_state": "away", "new_state": "away"},
    {"old_state": "away", "new_state": "home_day"},
])
@pytest.mark.asyncio
async def test_non_transition_into_away_does_not_clear(monkeypatch, payload):
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    rig.nm._on_house_state_for_repeat_budget(payload)
    assert "exterior_person" in rig.nm._repeat_home_budget
    assert rig.nm._repeat_home_budget_cleared_at is None


@pytest.mark.asyncio
async def test_slot_taken_by_smoke_during_cap_is_left_alone(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await rig.arm()
    real_ack = rig.db.acknowledge_notification
    fired = []

    async def _ack_with_newcomer(**kw):
        if not fired:
            fired.append(1)
            await rig.nm.async_notify(
                "safety", Severity.CRITICAL, "Smoke", "Smoke in kitchen",
                hazard_type="smoke", location="kitchen",
            )
        return await real_ack(**kw)

    rig.db.acknowledge_notification = _ack_with_newcomer
    rig.now[0] = T0 + timedelta(seconds=3600)
    await rig.nm._repeat_alert()  # perimeter cap; smoke arrives mid-cap
    assert fired
    assert rig.nm.alert_state == AlertState.REPEATING
    assert rig.nm._active_alert_data["hazard_type"] == "smoke"
    before = rig.nm._send_pushover.await_count
    rig.now[0] = rig.now[0] + timedelta(seconds=rig.delays[-1])
    await rig.nm._repeat_alert()
    assert rig.nm._send_pushover.await_count == before + 1
    assert rig.nm.alert_state == AlertState.REPEATING


@pytest.mark.asyncio
async def test_concurrent_ack_during_cap_single_cooldown(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await rig.arm()
    real_ack = rig.db.acknowledge_notification
    fired = []

    async def _ack_then_human_ack(**kw):
        if not fired:
            fired.append(1)
            await rig.nm.async_acknowledge(safe_word_verified=True)
        return await real_ack(**kw)

    rig.db.acknowledge_notification = _ack_then_human_ack
    rig.now[0] = T0 + timedelta(seconds=3600)
    n = len(rig.delays)
    await rig.nm._repeat_alert()
    assert rig.nm.alert_state == AlertState.COOLDOWN
    assert rig.delays[n:].count(600) == 1  # one cooldown timer, not two


@pytest.mark.asyncio
async def test_start_cooldown_cancels_prior_timer(monkeypatch):
    rig = _Rig(monkeypatch, "away")
    await rig.arm()
    await rig.nm._start_cooldown()
    first = rig.handles[-1]
    rig.nm._alert_state = AlertState.REPEATING
    await rig.nm._start_cooldown()
    first.assert_called_once_with()


@pytest.mark.asyncio
async def test_sensor_restores_budget_while_nm_in_cooldown(monkeypatch):
    """B-MED-1: restart inside the cap's cooldown keeps the budget. Drives
    NMDiagnosticsSensor.async_added_to_hass (the real restore site)."""
    import custom_components.universal_room_automation.sensor as sensor_mod
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    persisted = rig.nm.get_persistence_state()
    nm2 = NotificationManager(rig.hass, _cfg())
    nm2._alert_state = AlertState.COOLDOWN  # DB recovery resumed the cooldown
    rig.hass.data[DOMAIN]["notification_manager"] = nm2
    ent = object.__new__(sensor_mod.NMDiagnosticsSensor)
    ent.hass = rig.hass
    ent.async_on_remove = MagicMock()
    last = MagicMock()
    last.attributes = {"nm_persistence_state": persisted}
    ent.async_get_last_state = AsyncMock(return_value=last)

    async def _noop(self):
        return None

    for klass in sensor_mod.NMDiagnosticsSensor.__mro__[1:]:
        if "async_added_to_hass" in vars(klass):
            monkeypatch.setattr(klass, "async_added_to_hass", _noop)
    import homeassistant.helpers.dispatcher as disp
    monkeypatch.setattr(disp, "async_dispatcher_connect", lambda *a: MagicMock())
    await ent.async_added_to_hass()
    assert "exterior_person" in nm2._repeat_home_budget
    assert nm2.alert_state == AlertState.COOLDOWN  # IDLE gate still honoured


@pytest.mark.asyncio
async def test_restart_with_boot_default_away_keeps_budget(monkeypatch):
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    persisted = rig.nm.get_persistence_state()
    cm = rig.hass.data[DOMAIN]["coordinator_manager"]
    cm.house_state = "away"  # boot default before the state machine restores
    nm2 = NotificationManager(rig.hass, _cfg())
    for ch in ("pushover", "companion", "whatsapp", "imessage", "tts"):
        setattr(nm2, f"_send_{ch}", AsyncMock())
    nm2.restore_repeat_home_budget(persisted)
    rig.nm = nm2
    rig.now[0] = T0 + timedelta(seconds=4000)
    await _page(rig, location="side_yard")  # page during boot-away
    assert nm2.alert_state == AlertState.REPEATING
    cm.house_state = "home_day"
    rig.now[0] = T0 + timedelta(seconds=4800)
    await _page(rig, location="back_yard")
    assert nm2.alert_state == AlertState.COOLDOWN
    assert len(rig.rows("repeat_skipped_home_budget")) == 1


@pytest.mark.asyncio
async def test_restore_after_real_away_cannot_resurrect(monkeypatch):
    """Ordering: listener can fire before the RestoreEntity push. A real
    away transition seen this boot drops older restored entries."""
    rig = _Rig(monkeypatch, "home_day")
    await _use_budget(rig)
    persisted = rig.nm.get_persistence_state()
    nm2 = NotificationManager(rig.hass, _cfg())
    rig.now[0] = T0 + timedelta(seconds=4000)
    nm2._on_house_state_for_repeat_budget(
        {"old_state": "home_day", "new_state": "away"},
    )
    nm2.restore_repeat_home_budget(persisted)
    assert nm2._repeat_home_budget == {}


def test_restore_keeps_entries_set_this_boot():
    hass = _make_hass()
    nm = NotificationManager(hass, _cfg())
    live = {"used_at": "2026-11-16T05:00:00+00:00",
            "last_page_at": "2026-11-16T04:00:00+00:00"}
    nm._repeat_home_budget["exterior_person"] = dict(live)
    nm.restore_repeat_home_budget({"repeat_home_budget": {
        "exterior_person": {"used_at": "2026-11-15T20:00:00+00:00",
                            "last_page_at": "2026-11-15T19:00:00+00:00"},
        "other": {"used_at": "2026-11-15T20:00:00+00:00",
                  "last_page_at": "2026-11-15T19:00:00+00:00"},
    }})
    assert nm._repeat_home_budget["exterior_person"] == live
    assert "other" in nm._repeat_home_budget


@pytest.fixture(autouse=True)
def _nm_gentle_pinned_off(monkeypatch):
    """NM-REPEAT-SCHEDULE-GENTLE-1: these tests pin the pre-cycle repeat
    cadence (one paging round on every channel per _repeat_alert call); they
    run under the kill switch. Gentle schedule: test_nm_gentle_*."""
    from _nm_gentle_pin import pin_gentle_off
    pin_gentle_off(monkeypatch, globals().get("nm_mod"), globals().get("_nm_mod"))
