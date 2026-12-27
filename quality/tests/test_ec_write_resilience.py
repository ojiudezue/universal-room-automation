"""EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 (v5.109.18) — Enphase write resilience.

Plan: docs/planning/PLANNING_ec_enphase_write_resilience.md (D1, D2, D3, D5).
Acceptance fixture: docs/planning/AUDIT_cfg_outcome_fixture.md (D0).

Drives the REAL `BatteryStrategy._result` CFG emission, the REAL
`EnergyCoordinator._execute_service_action` pre-call gate + `_tap_write_verifier`
(through `_execute_breaker_safe_dispatch`), and the REAL `WriteVerifier`
(reversion sweep, classifier, episodes, paging) via the shared governor
harness. Only the HA service bus, the entity registry, NM's sink and the DB
are faked. Every test injects time through the frozen `clock`. Oracles are
plan/D0 facts (kW figures, offsets, page matrix), hardcoded literals, never
re-derived from the code under test.

Falsifiable invariants and their tests:
  INV-W1 no lost first write ........ test_backoff_first_write_immediate,
                                      test_backoff_intent_change_immediate,
                                      test_cloud_hold_never_blocks_intent_change
  INV-W2 bounded same-value sends ... test_backoff_offsets_schedule,
                                      test_backoff_offsets_12_23_replay
  INV-W3 bounded pages / episode .... test_episode_12_22_replay_one_high_one_close,
                                      test_episode_12_23_replay_pages,
                                      test_episode_s2_to_s1_escalates_once
  INV-W4 gate only suppresses ....... test_backoff_suppressed_stamps_ledger_skips_schedule
  INV-W5 no never without evidence .. test_cfg_outcome_none_sample_blocks_never
  INV-W6 byte-identical when off .... test_backoff_kill_byte_identical,
                                      test_episode_paging_kill_byte_identical
                                      (+ the legacy files pinned to the kill
                                      knobs, _ec_write_episode_legacy.py)
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from _reserve_governor_harness import (  # noqa: F401 — `clock` is a fixture
    _CDT,
    _SOC,
    _settle,
    _st,
    clock,
    make_shell,
)
from ec_phalanx_entities import PHALANX_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY

from custom_components.universal_room_automation.domain_coordinators import (
    energy_const as ec,
    energy_write_verify as ewv,
)

CFG = "charge_from_grid"
RES = "reserve_soc"
SERIAL = "482543015950"
LOCAL_EID = "sensor.envoy_482543015950_reserve_battery_level"
B_EID = "sensor.wr_battery_discharge"   # raw kW, + = discharging
N_EID = "sensor.wr_net_power"           # kW, + = importing
S_EID = "sensor.wr_solar"               # kW
CLOUD_CFG = PHALANX_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY
REACH_EID = "binary_sensor.wr_cloud_reachable"
BACKOFF_EID = "sensor.wr_cloud_backoff_ends"
STATUS_EID = "sensor.wr_service_status"
_EC_KEY = "custom_components.universal_room_automation.domain_coordinators.energy_const"


def _pin_module_clocks(monkeypatch, clock, objs):
    """Pin utcnow/now on the exact dt_util each production module holds
    (same as test_ec_reserve_oracle_phase2; restored by monkeypatch)."""
    seen = set()
    for obj in objs:
        mod = sys.modules.get(type(obj).__module__)
        dtm = getattr(mod, "dt_util", None) if mod is not None else None
        if dtm is None or id(dtm) in seen:
            continue
        seen.add(id(dtm))
        monkeypatch.setattr(dtm, "utcnow", lambda: clock.t, raising=False)
        monkeypatch.setattr(dtm, "now", lambda *a: clock.t.astimezone(_CDT),
                            raising=False)


def setk(monkeypatch, name, value):
    mods = {id(ec): ec}
    m = sys.modules.get(_EC_KEY)
    if m is not None:
        mods[id(m)] = m
    pkg = sys.modules.get(_EC_KEY.rsplit(".", 1)[0])
    pm = getattr(pkg, "energy_const", None) if pkg is not None else None
    if pm is not None:
        mods[id(pm)] = pm
    for mod in mods.values():
        monkeypatch.setattr(mod, name, value)


# ---------------------------------------------------------------------------
# Registry fake: the Envoy reserve witness + the enphase_ev cloud-state trio.
# ---------------------------------------------------------------------------
class _Entry:
    def __init__(self, entity_id, platform, unique_id, *, translation_key=None,
                 config_entry_id=None, disabled_by=None):
        self.entity_id = entity_id
        self.domain = entity_id.split(".", 1)[0]
        self.platform = platform
        self.unique_id = unique_id
        self.translation_key = translation_key
        self.config_entry_id = config_entry_id
        self.disabled_by = disabled_by


class _Registry:
    def __init__(self):
        self.entities: dict = {}
        self._by_key: dict = {}

    def add(self, entity_id, platform, unique_id, **kw):
        e = _Entry(entity_id, platform, unique_id, **kw)
        self.entities[entity_id] = e
        self._by_key[(e.domain, platform, unique_id)] = entity_id

    def async_get(self, entity_id):
        return self.entities.get(entity_id)

    def async_get_entity_id(self, domain, platform, unique_id):
        return self._by_key.get((domain, platform, unique_id))


def _registry(*, cloud_entities=True, reach=REACH_EID, backoff=BACKOFF_EID):
    r = _Registry()
    r.add(_SOC, "enphase_envoy", f"{SERIAL}_battery_level")
    r.add(LOCAL_EID, "enphase_envoy", f"{SERIAL}_reserve_soc")
    r.add(CLOUD_CFG, "enphase_ev", "site_cfg", config_entry_id="ce1")
    if cloud_entities:
        r.add(reach, "enphase_ev", "u1", translation_key="cloud_reachable",
              config_entry_id="ce1")
        r.add(backoff, "enphase_ev", "u2", translation_key="cloud_backoff_ends",
              config_entry_id="ce1")
        r.add(STATUS_EID, "enphase_ev", "u3", translation_key="site_service_status",
              config_entry_id="ce1")
    return r


@pytest.fixture
def reg(monkeypatch):
    from homeassistant.helpers import entity_registry as er

    holder = {"r": _registry()}
    monkeypatch.setattr(er, "async_get", lambda hass: holder["r"], raising=False)
    return holder


class _Tou:
    """TOU stand-in: the period is an input to stakes, not under test."""

    def __init__(self, period="off_peak"):
        self.period = period

    def get_current_period(self, now=None):
        return self.period


# ---------------------------------------------------------------------------
# Shell
# ---------------------------------------------------------------------------
def make(clock, monkeypatch, *, soc=30, cmd=48, local=48, cloud_cfg="off",
         period="off_peak"):
    c, s = make_shell(clock, soc=str(soc), cfg_state=cloud_cfg)
    s._entities.update({
        "battery_power": B_EID, "net_power": N_EID, "solar_production": S_EID,
    })
    s._tou = _Tou(period)
    s._last_reserve_level = cmd
    c.t0 = clock.t
    c.soc, c.local = soc, local
    c.power = (0.06, 2.4, 0.0)
    c.anomalies = []

    async def _save(ev):
        c.anomalies.append((ev.type, ev.payload))
    c.db.save_anomaly_event = _save
    _pin_module_clocks(monkeypatch, clock, (c._write_verifier, s, c))
    refresh(c, clock)
    return c, s


def refresh(c, clock, *, age=20):
    """Keep SOC, local reserve and the Envoy bundle fresh (bundle `age` s)."""
    t = clock.t
    _st(c.hass, _SOC, str(c.soc), unit="%", lu=t)
    _st(c.hass, LOCAL_EID, "unavailable" if c.local is None else str(c.local),
        unit="%", lu=t)
    b, n, s = c.power
    lu = t - timedelta(seconds=age)
    for eid, v in ((B_EID, None if b is None else -b), (N_EID, n), (S_EID, s)):
        _st(c.hass, eid, "unavailable" if v is None else str(v), unit="kW", lu=lu)


def set_cloud_cfg(c, clock, state, *, at=None):
    _st(c.hass, CLOUD_CFG, state, lu=at or clock.t)


def at(c, clock, secs):
    clock.t = c.t0 + timedelta(seconds=secs)


def cfg_calls(c):
    return [x[1] for x in c.calls if x[0] == "switch" and x[2].get("entity_id") == CLOUD_CFG]


def pages(c, hazard="envoy_write_episode"):
    return [p for p in c.nm if p.get("hazard_type") == hazard]


def anomalies(c, typ):
    """The `extra` dict of each anomaly row of type `typ`."""
    out = []
    for t, p in c.anomalies:
        if t == typ:
            out.append(p.get("extra", p) if isinstance(p, dict) else p)
    return out


async def strategy_tick(c, s, clock, cfg_on, *, period=None, sweep=True):
    """One REAL strategy CFG decision (`_result`) through the REAL dispatch
    chokepoint + tap, then the REAL verify sweep."""
    refresh(c, clock)
    if period is not None:
        s._tou.period = period
    r = s._result("self_consumption", "t", "self_consumption",
                  charge_from_grid=bool(cfg_on))
    acts = [a for a in r.get("actions", []) if str(a.get("service", "")).startswith("switch.")]
    d = {"actions": acts, "reason": "t", "charge_from_grid": bool(cfg_on)}
    await c._execute_breaker_safe_dispatch(d, s._tou.period)
    if sweep:
        await c._write_verifier.reversion_sweep()
    await _settle()
    return acts


async def send(c, clock, value: bool):
    """One recorded URA CFG call (D0 `call_service` ledger) through the REAL
    chokepoint + tap."""
    refresh(c, clock)
    act = {"service": "switch.turn_on" if value else "switch.turn_off",
           "target": CLOUD_CFG, "data": {}}
    await c._execute_breaker_safe_dispatch(
        {"actions": [act], "reason": "t", "charge_from_grid": value}, "off_peak",
    )
    await _settle()
    return act


async def sweep(c, clock):
    refresh(c, clock)
    await c._write_verifier.reversion_sweep()
    await _settle()


@pytest.fixture
def sh(clock, reg, monkeypatch):
    def _make(**kw):
        return make(clock, monkeypatch, **kw)
    return _make


def ep(c, surface=CFG):
    return c._write_verifier._write_episodes.get(surface)


# Literal windows (never the imported constants, so a constant mutation
# cannot move the oracle with it).
W = dict(charge_w=3000, off_w=1000, on_window_s=480, off_window_s=240,
         late_s=1800, confirm_s=600)
T = datetime(2026, 12, 22, 8, 31, 49, tzinfo=timezone.utc)


def smp(sec, b, n, s):
    return ewv.CfgSample(T + timedelta(seconds=sec),
                         None if b is None else b * 1000,
                         None if n is None else n * 1000,
                         None if s is None else s * 1000)


def outcome(value, samples, now_s, **kw):
    args = dict(cloud_on=None, cloud_changed_at=None, headroom=None, **W)
    args.update(kw)
    return ewv.classify_cfg_outcome(value, T, samples, T + timedelta(seconds=now_s), **args)


# ===========================================================================
# D1 — classifier (pure) — plan §D1 test list
# ===========================================================================
def test_cfg_sample_bounds_literals():
    v = ewv.classify_cfg_sample
    assert v(16100, 18500, 0, 3000, 1000) == "grid"          # night landed
    assert v(8000, 3000, 6000, 3000, 1000) == "undecided"     # G_lo=2 kW
    assert v(12000, 9000, 4000, 3000, 1000) == "grid"         # G_lo=8 kW
    assert v(5000, -2000, 7000, 3000, 1000) == "not_grid"     # G_hi=0
    assert v(16000, 14000, 3000, 3000, 1000) == "grid"        # G_lo=13 kW
    assert v(None, 1, 1, 3000, 1000) == "missing"
    # boundaries: G_lo == 3000 is grid; G_hi == 1000 is NOT not_grid
    assert v(3000, 5000, 0, 3000, 1000) == "grid"
    assert v(2999, 5000, 0, 3000, 1000) == "undecided"
    assert v(1000, 1000, 0, 3000, 1000) == "undecided"
    assert v(999, 1000, 0, 3000, 1000) == "not_grid"


def test_cfg_outcome_landed_night():
    assert outcome(True, [smp(60, 16.1, 18.5, 0)], 300) == "landed"


def test_cfg_outcome_landed_day_solar():
    assert outcome(True, [smp(60, 8, 3, 6)], 300) == "pending"
    assert outcome(True, [smp(60, 8, 3, 6), smp(120, 12, 9, 4)], 300) == "landed"


def test_cfg_outcome_off_landed_peak_solar():
    assert outcome(False, [smp(60, 5, -2, 7)], 120) == "landed"


def test_cfg_outcome_off_stuck_peak():
    ss = [smp(t, 16, 14, 3) for t in range(60, 1800, 300)]
    assert outcome(False, ss, 1799) == "pending"
    assert outcome(False, ss, 1800) == "never_landed"


def test_cfg_outcome_late():
    # opposite verdict observed AFTER the 480 s window, then a pass → late
    assert outcome(True, [smp(600, 0.1, 2.4, 0), smp(900, 16.1, 18.5, 0)], 900) == "landed_late"
    # only an in-window opposite sample → absence proves nothing → landed
    assert outcome(True, [smp(300, 0.1, 2.4, 0), smp(900, 16.1, 18.5, 0)], 900) == "landed"
    # samples at/before the send never count
    assert outcome(True, [smp(0, 0.1, 2.4, 0), smp(-30, 0.1, 2.4, 0)], 300) == "pending"


def test_cfg_outcome_never():
    ss = [smp(t, 0.1, 2.4, 0) for t in range(60, 1801, 300)]
    assert outcome(True, ss, 479) == "pending"
    assert outcome(True, ss, 1799) == "pending"
    assert outcome(True, ss, 1800) == "never_landed"


def test_cfg_outcome_none_sample_blocks_never():
    """INV-W5: one missing (None/stale) or undecided sample forbids never."""
    ss = [smp(t, 0.1, 2.4, 0) for t in range(60, 1801, 300)]
    miss = ss[:2] + [smp(700, None, None, None)] + ss[2:]
    band = ss[:2] + [smp(700, 8, 3, 6)] + ss[2:]
    assert outcome(True, miss, 1800) == "undecided_no_power"
    assert outcome(True, band, 1800) == "undecided_band"
    assert outcome(True, [], 1800) == "undecided_no_power"


def test_cfg_outcome_envoy_nightly_drop_missing():
    ss = [smp(t, None, None, None) for t in range(60, 1801, 300)]
    assert outcome(True, ss, 1800) == "undecided_no_power"


def test_cfg_outcome_abstain_headroom_and_pending_only_without_pass():
    ss = [smp(t, 0.1, 2.4, 0) for t in range(60, 1801, 300)]
    assert outcome(True, ss, 480, headroom="abstain_headroom") == "abstain_headroom"
    assert outcome(True, ss, 479, headroom="abstain_headroom") == "pending"
    assert outcome(True, ss, 480, headroom="abstain_reserve_pending") == "abstain_reserve_pending"
    # a landed sample wins whatever the reserve state (verdict time, D0)
    assert outcome(True, [smp(375, 12.7, 14, 5.8)], 480,
                   headroom="abstain_reserve_pending") == "landed"
    # OFF leg never consults headroom
    assert outcome(False, [smp(t, 16, 18, 0) for t in range(60, 1801, 300)], 1800,
                   headroom="abstain_headroom") == "never_landed"


def test_cfg_outcome_rollback_pure():
    flip = T + timedelta(seconds=600)
    land = [smp(60, 16.1, 18.5, 0)]
    # rows 10/19: battery keeps charging ~375 s after the cloud flip, then stops
    after = [smp(900, 16.1, 18.5, 0), smp(1000, 0.1, 2.4, 0), smp(1067, 0.1, 2.4, 0)]
    assert outcome(True, land + after, 1067, cloud_on=False,
                   cloud_changed_at=flip) == "rolled_back"
    # one opposite sample is not enough
    assert outcome(True, land + after[:2], 1000, cloud_on=False,
                   cloud_changed_at=flip) == "landed"
    # still charging later than 600 s after the flip → cloud disagrees
    still = [smp(900, 16.1, 18.5, 0), smp(1201, 16.1, 18.5, 0)]
    assert outcome(True, land + still, 1201, cloud_on=False,
                   cloud_changed_at=flip) == "cloud_disagrees"
    assert outcome(True, land + still[:1] + [smp(1200, 16.1, 18.5, 0)], 1200,
                   cloud_on=False, cloud_changed_at=flip) == "landed"


def test_resend_slot_offsets_literals():
    off = [ewv.resend_slot_offset_s(k, 300, 2, 3600) for k in range(1, 8)]
    assert off == [300, 900, 2100, 4500, 8100, 11700, 15300]
    # config extremes: factor 1 = fixed spacing; cap below base = cap spacing
    assert [ewv.resend_slot_offset_s(k, 300, 1, 3600) for k in (1, 2, 3)] == [300, 600, 900]
    assert [ewv.resend_slot_offset_s(k, 300, 2, 100) for k in (1, 2, 3)] == [100, 200, 300]


def test_episode_stakes_table():
    st = ewv.episode_stakes
    assert st(CFG, False, {"period": "peak"}) == "S1"
    assert st(CFG, False, {"period": "mid_peak"}) == "S1"
    assert st(CFG, False, {"period": "off_peak"}) == "S3"
    assert st(CFG, True, {"inclement_floor_active": True}) == "S1"
    assert st(CFG, True, {"commanded_reserve": 48, "soc": 30}) == "S2"   # 18 > 10
    assert st(CFG, True, {"commanded_reserve": 40, "soc": 30}) == "S3"   # 10 not > 10
    assert st(CFG, True, {"commanded_reserve": 41, "soc": 30}) == "S2"
    assert st(RES, 60, {"protected_floors": (60.0,), "local_reserve": 40}) == "S1"
    assert st(RES, 60, {"protected_floors": (60.0,), "local_reserve": 60,
                        "observed_reserve": 60}) == "S3"
    assert st(RES, 60, {"observed_reserve": 30}) == "S2"
    assert st(RES, 20, {"observed_reserve": 30}) == "S3"


def test_translation_key_page_text():
    t = ewv.cfg_error_text
    assert t("battery_settings_update_debounced", None) == (
        "Enphase asked URA to wait before changing battery settings again")
    assert t("charge_from_grid_toggle_not_applied", None) == (
        "Enphase did not apply the charge-from-grid change")
    assert t("charge_from_grid_unavailable", None) == (
        "Enphase reports charge-from-grid is unavailable on this system right now")
    assert t(None, "ClientResponseError") == (
        "Enphase cloud rejected the write (ClientResponseError)")


# ===========================================================================
# D1 — wired (the real sweep feeds the classifier)
# ===========================================================================
@pytest.mark.asyncio
async def test_cfg_outcome_stale_net_power(sh, clock):
    """Net power older than 180 s (literal) is missing; 179 s is fresh."""
    c, s = sh()
    wv = c._write_verifier
    refresh(c, clock, age=181)
    assert wv._read_cfg_sample(s, clock.t).n is None
    refresh(c, clock, age=179)
    smp_ = wv._read_cfg_sample(s, clock.t)
    assert smp_.n == 2400.0
    assert smp_.t == clock.t - timedelta(seconds=179)


@pytest.mark.asyncio
async def test_cfg_outcome_landed_night_wired(sh, clock):
    """Next CFG charge: cfg_outcome = landed within 8 min of the ON send."""
    c, s = sh(soc=30, cmd=48, local=48)
    await strategy_tick(c, s, clock, True)
    assert cfg_calls(c) == ["turn_on"]
    set_cloud_cfg(c, clock, "on")
    at(c, clock, 300)
    c.power = (16.1, 18.5, 0.0)
    await sweep(c, clock)
    attrs = c._write_verifier.get_status_attrs()
    assert attrs["cfg_outcome"] == "landed"
    assert attrs["write_episode"]["outcome"] == "landed"
    assert pages(c) == []


@pytest.mark.asyncio
async def test_cfg_outcome_reserve_pending_verdict_time(sh, clock):
    """Rows 7/11/14/16/20/22: local reserve != commanded at the send; the
    pass at +375 s still lands (headroom only at verdict time)."""
    c, s = sh(soc=28, cmd=62, local=26)
    await send(c, clock, True)
    for t in (60, 120, 180, 240, 300):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "pending"
    at(c, clock, 375 + 20)       # bundle age 20 → data time 375
    c.power = (12.7, 14.6, 5.8)
    await sweep(c, clock)
    assert ep(c).outcome == "landed"


@pytest.mark.asyncio
async def test_cfg_outcome_abstain_reserve_pending(sh, clock):
    c, s = sh(soc=28, cmd=62, local=26)
    await send(c, clock, True)
    for t in range(60, 541, 60):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "abstain_reserve_pending"
    assert pages(c) == []


@pytest.mark.asyncio
async def test_cfg_outcome_reserve_caught_up_never(sh, clock):
    """Verdict-time rule: the local reserve differed from the commanded one
    at the SEND but caught up 55 s later; with no pass by 1800 s the outcome
    is never_landed (a send-time rule would wrongly abstain)."""
    c, s = sh(soc=30, cmd=48, local=26)
    await send(c, clock, True)
    c.power = (0.1, 2.4, 0.0)
    at(c, clock, 55)
    c.local = 48
    for t in range(300, 1801, 300):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "never_landed"


@pytest.mark.asyncio
async def test_cfg_rollback_ignores_pre_landing_cloud_state(sh, clock):
    """Attribution: a cloud switch that last changed BEFORE the landing (a
    stale oracle that never caught up) is not a rollback or a disagreement;
    only a flip after the landing counts."""
    c, s = sh(soc=30, cmd=48, local=48)
    await send(c, clock, True)
    set_cloud_cfg(c, clock, "off", at=c.t0 - timedelta(seconds=60))
    c.power = (16.1, 18.5, 0.0)
    for t in (300, 900, 1500):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "landed"
    assert anomalies(c, "cfg_cloud_disagrees") == []


@pytest.mark.asyncio
async def test_cfg_outcome_abstain_headroom(sh, clock):
    """Rows 1/24: SOC within 1 pt of reserve → abstain, no page."""
    c, s = sh(soc=48, cmd=49, local=49)
    await send(c, clock, True)
    for t in range(60, 1861, 300):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "abstain_headroom"
    assert pages(c) == []


@pytest.mark.asyncio
async def test_cfg_outcome_rollback_vs_own_off(sh, clock):
    """D0 rows 3→4, 5→6, 7→8: a URA `turn_off` 10 min after a landed ON
    supersedes the ON episode — never `rolled_back`, no page."""
    c, s = sh(soc=27, cmd=63, local=63)
    for i in range(3):
        base = i * 1200
        at(c, clock, base)
        c.power = (2.09, 1.54, 3.94)
        await strategy_tick(c, s, clock, True)
        set_cloud_cfg(c, clock, "on")
        at(c, clock, base + 300)
        c.power = (16.1, 14.0, 3.94)
        await sweep(c, clock)
        assert ep(c).outcome == "landed"
        ep_id = ep(c).episode_id
        at(c, clock, base + 600)
        await strategy_tick(c, s, clock, False)
        set_cloud_cfg(c, clock, "off")
        closes = anomalies(c, "write_episode_close")
        assert closes[-1]["episode_id"] == ep_id
        assert closes[-1]["reason"] == "superseded"
        assert closes[-1]["outcome"] == "landed"
        c.power = (0.5, 0.0, 3.94)
        at(c, clock, base + 900)
        await sweep(c, clock)
    assert cfg_calls(c) == ["turn_on", "turn_off"] * 3
    assert all(a["outcome"] != "rolled_back" for a in anomalies(c, "write_episode_close"))
    assert pages(c) == []


async def _landed_then_cloud_flip(c, s, clock, *, stop_after=375):
    """12-22 shape: ON landed, then the cloud switch flips off at +600 with
    no URA send; the battery keeps charging `stop_after` s, then stops."""
    await send(c, clock, True)
    set_cloud_cfg(c, clock, "on")
    at(c, clock, 300)
    c.power = (16.1, 18.5, 0.0)
    await sweep(c, clock)
    assert ep(c).outcome == "landed"
    flip = c.t0 + timedelta(seconds=600)
    set_cloud_cfg(c, clock, "off", at=flip)
    return flip


@pytest.mark.asyncio
async def test_cfg_outcome_rollback_confirm_after_cloud_lag(sh, clock):
    """Rows 10/19: rolled_back only after two consecutive opposite samples
    once the battery stops (300-375 s after the cloud flip); the rollback
    flag is set once."""
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_then_cloud_flip(c, s, clock)
    for t in (900, 960):       # still charging after the flip
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "landed"
    c.power = (0.1, 2.4, 0.0)
    at(c, clock, 1020)
    await sweep(c, clock)
    assert ep(c).outcome == "landed"          # one opposite sample only
    at(c, clock, 1080)
    await sweep(c, clock)
    assert ep(c).outcome == "rolled_back"
    assert ep(c).rollback_resend_due is True
    assert ep(c).rollback_seen is True


@pytest.mark.asyncio
async def test_cfg_outcome_cloud_disagrees_no_page(sh, clock):
    """11-24 shape: the cloud reads off but the battery keeps charging past
    600 s after the flip → cloud_disagrees, anomaly row only, no page."""
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_then_cloud_flip(c, s, clock)
    for t in (900, 1100, 1300):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "cloud_disagrees"
    assert len(anomalies(c, "cfg_cloud_disagrees")) == 1
    assert pages(c) == []
    assert ep(c).rollback_resend_due is False


# ===========================================================================
# D1 — every D0 fixture-A edge (parametrized over AUDIT_cfg_outcome_fixture.md)
# ===========================================================================
# (row, value, soc, cmd, local, B, N, S before (kW), landing delay s | None)
D0_ROWS = [
    (1, True, 48, 49, 49, 0.06, 2.57, 0.0, None, "abstain_headroom"),
    (2, False, 49, 49, 49, 0.08, 2.43, 0.0, 0, "landed"),
    (3, True, 27, 63, 63, 2.09, 1.54, 3.94, 60, "landed"),
    (4, False, 32, 30, 63, 16.1, 10.1, 9.7, 30, "landed"),
    (5, True, 39, 63, 63, 0.52, -3.48, 9.49, 60, "landed"),
    (6, False, 43, 30, 63, 16.1, 14.9, 4.6, 30, "landed"),
    (7, True, 44, 63, 30, -0.77, 0.06, 2.99, 45, "landed"),
    (8, False, 47, 30, 63, 16.1, 15.3, 3.9, 30, "landed"),
    (9, True, 47, 63, 63, 4.12, 3.78, 3.75, 75, "landed"),
    (11, True, 26, 49, 26, 0.06, 2.50, 0.0, 60, "landed"),
    (12, False, 49, 49, 49, 0.18, 2.31, 0.0, 0, "landed"),
    (13, True, 27, 26, 26, 0.59, -0.02, 4.36, None, "abstain_headroom"),
    (14, True, 28, 62, 26, 5.95, 3.61, 5.83, 375, "landed"),
    (15, False, 33, 30, 63, 16.0, 15.5, 3.5, 75, "landed"),
    (16, True, 34, 62, 30, -1.98, 0.03, 1.56, 60, "landed"),
    (17, False, 62, 62, 62, 3.11, -0.16, 2.05, 0, "landed"),
    (18, True, 30, 48, 48, 0.06, 2.45, 0.0, 60, "landed"),
    (20, True, 15, 62, 14, 5.91, -1.91, 12.08, 75, "landed"),
    (21, False, 62, 62, 62, 0.23, 2.56, 1.24, 0, "landed"),
    (22, True, 31, 48, 35, 0.06, 2.41, 0.0, 45, "landed"),
    (23, False, 48, 48, 48, 0.07, 2.41, 0.0, 0, "landed"),
    (24, True, 46, 47, 47, 0.07, 3.61, 0.0, None, "abstain_headroom"),
    (25, False, 47, 47, 47, 0.07, 3.61, 0.0, 0, "landed"),
]


def _physics_after(value, b, n, s, landed):
    """House load from the before-edge balance (L = N - B + S); after a
    landed ON the battery takes 16.1 kW from the grid, after a landed OFF it
    absorbs only surplus solar (self-consumption)."""
    load = max(0.2, n - b + s)
    if not landed:
        return (b, n, s)
    if value:
        return (16.1, load + 16.1 - s, s)
    bb = max(0.0, s - load)
    return (bb, load + bb - s, s)


@pytest.mark.asyncio
@pytest.mark.parametrize("row", D0_ROWS, ids=[f"row{r[0]}" for r in D0_ROWS])
async def test_d0_fixture_row_outcome(sh, clock, row):
    rid, value, soc, cmd, local, b, n, s_kw, delay, expected = row
    c, s = sh(soc=soc, cmd=cmd, local=local)
    c.power = (b, n, s_kw)
    await send(c, clock, value)
    # 67 s Envoy cadence (D0 median) for 30 min; the local reserve catches up
    # 55 s after the send (D0: 1-55 s), except row 14 (churned 6 min).
    catch_up = 375 if rid == 14 else 55
    for t in range(67, 1900, 67):
        at(c, clock, t)
        if t >= catch_up:
            c.local = cmd
        landed = delay is not None and t >= delay
        c.power = _physics_after(value, b, n, s_kw, landed)
        refresh(c, clock, age=0)
        await c._write_verifier.reversion_sweep()
    assert ep(c).outcome == expected, rid
    assert pages(c) == []


# ===========================================================================
# D3 — CFG re-send backoff (the gate inside _execute_service_action)
# ===========================================================================
@pytest.mark.asyncio
async def test_backoff_first_write_immediate(sh, clock):
    c, s = sh()
    acts = await strategy_tick(c, s, clock, False, sweep=False)
    assert acts == []                          # cloud already off: no action
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    assert cfg_calls(c) == ["turn_off"]
    assert [x["kind"] for x in ep(c).sends] == ["open"]


@pytest.mark.asyncio
async def test_backoff_intent_change_immediate(sh, clock):
    """INV-W1: ON→OFF→ON on consecutive ticks all send, each supersedes."""
    c, s = sh()
    await strategy_tick(c, s, clock, True)
    set_cloud_cfg(c, clock, "on")
    at(c, clock, 60)
    await strategy_tick(c, s, clock, False)
    set_cloud_cfg(c, clock, "off")
    at(c, clock, 120)
    await strategy_tick(c, s, clock, True)
    assert cfg_calls(c) == ["turn_on", "turn_off", "turn_on"]
    assert [a["reason"] for a in anomalies(c, "write_episode_close")] == [
        "superseded", "superseded"]


async def _stuck_off_world(c, s, clock):
    """12-23 shape: intent OFF, the cloud switch snaps back on 2 s after
    every call, SOC = reserve so the battery is idle (physics: not
    grid-charging)."""
    c.power = (0.1, 2.4, 0.0)
    set_cloud_cfg(c, clock, "on")


async def _run_ticks(c, s, clock, value, until_s, *, snap_back=None, start=0):
    for t in range(start, until_s + 1, 300):
        at(c, clock, t)
        n0 = len(cfg_calls(c))
        await strategy_tick(c, s, clock, value)
        if snap_back and len(cfg_calls(c)) > n0:
            set_cloud_cfg(c, clock, snap_back,
                          at=clock.t + timedelta(seconds=2))


@pytest.mark.asyncio
async def test_backoff_offsets_schedule(sh, clock):
    """No landed verdict (physics unavailable): sends at +0/+5/+15/+35/+75
    min, i.e. INV-W2: 1 + 3 sends in the first 3600 s."""
    c, s = sh()
    setk_holder = []  # noqa: F841
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await _run_ticks(c, s, clock, False, 6060, snap_back="on")
    at_min = [round((datetime.fromisoformat(x["at"]) - c.t0).total_seconds() / 60)
              for x in ep(c).sends]
    assert at_min == [0, 5, 15, 35, 75]
    assert len(cfg_calls(c)) == 5
    assert ep(c).suppressed == 21 - 5


@pytest.mark.asyncio
async def test_backoff_offsets_12_23_replay(sh, clock):
    """12-23 (21 failed `turn_off` in 101 min under the every-tick loop):
    with the backoff ≤ 6 sends in 101 min and the churn trip-wire silent.
    Physics says the OFF landed (idle battery) at the first post-send sample,
    which resets the schedule (plan D3) → sends at 0, 5, 15, 25, 45, 85 min."""
    c, s = sh(soc=48, cmd=48, local=48)
    await _stuck_off_world(c, s, clock)
    await _run_ticks(c, s, clock, False, 6060, snap_back="on")
    n = len(cfg_calls(c))
    assert n <= 6
    at_min = [round((datetime.fromisoformat(x["at"]) - c.t0).total_seconds() / 60)
              for x in ep(c).sends]
    assert at_min == [0, 5, 15, 25, 45, 85]
    assert anomalies(c, "battery_write_churn") == []
    assert ep(c).outcome == "cloud_disagrees"
    assert pages(c) == []


@pytest.mark.asyncio
async def test_backoff_slot_boundary_literals(sh, clock):
    """Fix-up A-MED-2: slot 1 (+300 s) opens 30 s early (tick tolerance,
    literal): +269 s is suppressed, +270 s sends; a tick that runs 3 s early
    (+297 s, D0 rows 13->14) no longer slips a whole tick."""
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    at(c, clock, 269)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 1
    at(c, clock, 270)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 2
    # next_resend_at shows the tolerant slot 2 time (+900 - 30 = +870 s)
    we = c._write_verifier.get_status_attrs()["write_episode"]
    assert we["next_resend_at"] == (c.t0 + timedelta(seconds=870)).isoformat()


@pytest.mark.asyncio
async def test_backoff_reset_on_landed(sh, clock):
    """A landed verdict restarts the schedule at the landed time (k = 1)."""
    c, s = sh(soc=48, cmd=48, local=48)
    await _stuck_off_world(c, s, clock)
    await strategy_tick(c, s, clock, False)     # open, t=0
    set_cloud_cfg(c, clock, "on", at=clock.t + timedelta(seconds=2))
    at(c, clock, 300)
    await strategy_tick(c, s, clock, False)     # slot 1 (gate before sweep)
    at(c, clock, 600)
    await strategy_tick(c, s, clock, False)     # suppressed; sweep → landed
    assert ep(c).outcome == "landed"
    assert ep(c).slot_k == 1
    assert ep(c).slot_anchor == c.t0 + timedelta(seconds=600)


@pytest.mark.asyncio
async def test_backoff_suppressed_stamps_ledger_skips_schedule(sh, clock):
    """INV-W4: a suppressed re-send dispatches nothing, stamps the CFG
    intent ledger (same value), records no dispatch outcome / churn and does
    not touch the verify schedule."""
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    n_sched = len(c.schedules)
    churn = list(c._write_verifier._dispatch_stamps.get(CFG, []))
    s._last_charge_from_grid_command = None          # detach the stamp
    at(c, clock, 60)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 1                    # suppressed
    assert s._last_charge_from_grid_command is False  # ledger stamped
    assert len(c.schedules) == n_sched               # no new schedule
    assert c._write_verifier._dispatch_stamps.get(CFG, []) == churn
    assert ep(c).suppressed == 1
    assert ep(c).last_suppress_reason == "backoff"


@pytest.mark.asyncio
async def test_backoff_rollback_flag_once(sh, clock):
    """Rollback → the next strategy tick re-sends at once (no slot
    consumed); a second rollback in the same episode does not."""
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_then_cloud_flip(c, s, clock)
    c.power = (0.1, 2.4, 0.0)
    for t in (1020, 1080):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).rollback_resend_due is True
    k_before = ep(c).slot_k
    anchor = ep(c).slot_anchor
    at(c, clock, 1081)
    await strategy_tick(c, s, clock, True, sweep=False)
    assert cfg_calls(c) == ["turn_on", "turn_on"]
    assert ep(c).sends[-1]["kind"] == "rollback"
    assert (ep(c).slot_k, ep(c).slot_anchor) == (k_before, anchor)
    assert ep(c).rollback_resend_due is False
    # The re-send lands, then the cloud rolls it back a SECOND time in the
    # same episode: rolled_back again, but the flag is not re-armed.
    set_cloud_cfg(c, clock, "on")
    c.power = (16.1, 18.5, 0.0)
    at(c, clock, 1200)
    await sweep(c, clock)
    assert ep(c).outcome == "landed"
    set_cloud_cfg(c, clock, "off", at=c.t0 + timedelta(seconds=1300))
    c.power = (0.1, 2.4, 0.0)
    for t in (1400, 1460):
        at(c, clock, t)
        await sweep(c, clock)
    assert ep(c).outcome == "rolled_back"
    assert ep(c).rollback_resend_due is False
    assert [x["kind"] for x in ep(c).sends].count("rollback") == 1


@pytest.mark.asyncio
async def test_backoff_rollback_kill_waits_for_schedule(sh, clock, monkeypatch):
    setk(monkeypatch, "CFG_ROLLBACK_IMMEDIATE_RESEND", False)
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_then_cloud_flip(c, s, clock)
    c.power = (0.1, 2.4, 0.0)
    for t in (1020, 1080):
        at(c, clock, t)
        await sweep(c, clock)
    at(c, clock, 1081)
    await strategy_tick(c, s, clock, True, sweep=False)
    # landed at 300 → anchor 300; slot 1 at 600 is open → a SLOT send
    assert ep(c).sends[-1]["kind"] == "slot"


@pytest.mark.asyncio
async def test_backoff_stakes_bypass_once(sh, clock):
    """OFF stuck from off-peak (S3) into mid-peak (S1): one bypass send at
    the TOU boundary, then the schedule again."""
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False, period="off_peak")
    at(c, clock, 60)
    await strategy_tick(c, s, clock, False, period="mid_peak")
    assert [x["kind"] for x in ep(c).sends] == ["open", "stakes_bypass"]
    at(c, clock, 120)
    await strategy_tick(c, s, clock, False, period="peak")
    assert len(ep(c).sends) == 2


@pytest.mark.asyncio
async def test_backoff_stakes_bypass_kill(sh, clock, monkeypatch):
    setk(monkeypatch, "CFG_STAKES_RISE_BYPASS", False)
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False, period="off_peak")
    at(c, clock, 60)
    await strategy_tick(c, s, clock, False, period="mid_peak")
    assert len(ep(c).sends) == 1


@pytest.mark.asyncio
async def test_backoff_precedence_same_tick(sh, clock):
    """Rollback flag AND slot due on one tick → one send, kind rollback, the
    slot is not consumed."""
    c, s = sh(soc=30, cmd=48, local=48)
    await _landed_then_cloud_flip(c, s, clock)
    c.power = (0.1, 2.4, 0.0)
    for t in (1020, 1080):
        at(c, clock, t)
        await sweep(c, clock)
    k = ep(c).slot_k
    at(c, clock, 2000)                  # slot 1 (anchor 300 + 300) is due
    await strategy_tick(c, s, clock, True, sweep=False)
    assert cfg_calls(c).count("turn_on") == 2
    assert ep(c).sends[-1]["kind"] == "rollback"
    assert ep(c).slot_k == k
    at(c, clock, 2001)
    await strategy_tick(c, s, clock, True, sweep=False)
    assert ep(c).sends[-1]["kind"] == "slot"   # the slot is still there


@pytest.mark.asyncio
async def test_cloud_hold_backoff_ends_future(sh, clock):
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    until = clock.t + timedelta(seconds=1000)
    _st(c.hass, BACKOFF_EID, until.isoformat(), lu=clock.t)
    _st(c.hass, STATUS_EID, "degraded", lu=clock.t)
    at(c, clock, 300)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 1
    assert ep(c).last_suppress_reason == "cloud_backoff"
    assert ep(c).service_status == "degraded"
    attrs = c._write_verifier.get_status_attrs()["write_episode"]
    assert attrs["next_resend_at"] == until.isoformat()
    at(c, clock, 1001)                 # backoff over → slot (overdue) sends
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 2


@pytest.mark.asyncio
async def test_cloud_hold_unreachable(sh, clock):
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    _st(c.hass, REACH_EID, "off", lu=clock.t)
    at(c, clock, 300)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 1
    _st(c.hass, REACH_EID, "on", lu=clock.t)
    at(c, clock, 301)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 2


@pytest.mark.asyncio
async def test_cloud_hold_knob_off_schedule_only(sh, clock, monkeypatch):
    setk(monkeypatch, "CFG_RESEND_RESPECT_CLOUD_BACKOFF", False)
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    _st(c.hass, REACH_EID, "off", lu=clock.t)
    at(c, clock, 300)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["unknown", "unavailable", None])
async def test_cloud_hold_missing_entities_fail_open(sh, clock, reg, state):
    c, s = sh()
    if state is None:
        reg["r"] = _registry(cloud_entities=False)
    else:
        _st(c.hass, REACH_EID, state, lu=clock.t)
        _st(c.hass, BACKOFF_EID, state, lu=clock.t)
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    at(c, clock, 300)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 2


@pytest.mark.asyncio
async def test_cloud_hold_never_blocks_intent_change(sh, clock):
    """INV-W1 under the integration's own backoff: a value change sends."""
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    _st(c.hass, REACH_EID, "off", lu=clock.t)
    _st(c.hass, BACKOFF_EID, (clock.t + timedelta(hours=1)).isoformat(), lu=clock.t)
    set_cloud_cfg(c, clock, "off")
    at(c, clock, 60)
    await strategy_tick(c, s, clock, True)
    assert cfg_calls(c) == ["turn_off", "turn_on"]


@pytest.mark.asyncio
async def test_cloud_entities_resolved_by_registry(sh, clock, reg):
    """Renamed entity_ids are still found (platform + translation_key);
    another config entry's entities are ignored."""
    reg["r"] = _registry(reach="binary_sensor.renamed_x", backoff="sensor.renamed_y")
    reg["r"].add("binary_sensor.other_site", "enphase_ev", "o1",
                 translation_key="cloud_reachable", config_entry_id="ce2")
    c, s = sh()
    _st(c.hass, "binary_sensor.other_site", "off", lu=clock.t)
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    at(c, clock, 300)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 2              # other site's "off" ignored
    _st(c.hass, "binary_sensor.renamed_x", "off", lu=clock.t)
    at(c, clock, 1000)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 2              # renamed reachable held it


class _SvcErr(Exception):
    def __init__(self, key):
        super().__init__(key)
        self.translation_key = key


def _raising(c, key):
    async def _svc(domain, svc, data, blocking=False, **kw):
        c.calls.append([domain, svc, dict(data)])
        raise _SvcErr(key)
    c.hass.services = SimpleNamespace(async_call=_svc)


@pytest.mark.asyncio
async def test_debounced_is_deferred_not_failed(sh, clock):
    c, s = sh()
    set_cloud_cfg(c, clock, "on")
    _raising(c, "battery_settings_update_debounced")
    await strategy_tick(c, s, clock, False)
    rec = c._write_verifier._records[CFG]
    assert rec.status == "dispatch_deferred"
    assert anomalies(c, "battery_write_failed") == []
    assert len(anomalies(c, "battery_write_deferred")) == 1
    assert c._write_verifier._deferred_episode_open == set()
    assert ep(c).last_error == (
        "Enphase asked URA to wait before changing battery settings again")
    at(c, clock, 60)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 1              # next send at the next slot


@pytest.mark.asyncio
async def test_debounced_kill_is_failed(sh, clock, monkeypatch):
    setk(monkeypatch, "DEFAULT_CFG_RESEND_BASE_S", 0)
    c, s = sh()
    set_cloud_cfg(c, clock, "on")
    _raising(c, "battery_settings_update_debounced")
    await strategy_tick(c, s, clock, False)
    assert c._write_verifier._records[CFG].status == "dispatch_failed"


@pytest.mark.asyncio
async def test_backoff_reserve_untouched(sh, clock):
    """D3 is CFG only: a same-value reserve write is never gated."""
    c, s = sh()
    act = {"service": "number.set_value",
           "target": s._get_entity("reserve_soc_number", None, role="write"),
           "data": {"value": 48}}
    for t in (0, 10, 20):
        at(c, clock, t)
        r = await c._execute_service_action(dict(act))
        assert r is not None and r.ok
    assert [x[1] for x in c.calls].count("set_value") == 3
    assert ep(c, RES) is None


@pytest.mark.asyncio
async def test_backoff_covers_all_callers(sh, clock):
    """A CFG action reaching `_execute_service_action` from ANY caller (here
    called directly, as the manager evaluate path does) is gated."""
    c, s = sh()
    set_cloud_cfg(c, clock, "on")
    act = {"service": "switch.turn_off", "target": CLOUD_CFG, "data": {}}
    first = await c._execute_service_action(dict(act))
    at(c, clock, 60)
    spec = dict(act)
    second = await c._execute_service_action(spec)
    assert first is not None and first.ok
    assert second is None
    assert spec["_resend_suppressed"] is True
    assert cfg_calls(c) == ["turn_off"]


@pytest.mark.asyncio
async def test_backoff_non_cfg_switch_untouched(sh, clock):
    c, s = sh()
    act = {"service": "switch.turn_off", "target": "switch.ab_garage_a", "data": {}}
    for t in (0, 10):
        at(c, clock, t)
        assert (await c._execute_service_action(dict(act))) is not None
    assert c._write_verifier._write_episodes == {}


@pytest.mark.asyncio
async def test_backoff_kill_byte_identical(sh, clock, monkeypatch):
    """INV-W6 (D3 leg): BASE <= 0 → every tick re-sends (today)."""
    setk(monkeypatch, "DEFAULT_CFG_RESEND_BASE_S", 0)
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    for t in range(0, 1501, 300):
        at(c, clock, t)
        await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 6


@pytest.mark.asyncio
async def test_all_kill_knobs_no_episode_state(sh, clock, monkeypatch):
    """INV-W6: every kill knob at kill → no episode, no episode rows, every
    tick re-sends."""
    from _ec_write_episode_legacy import pin_legacy_write_paging
    pin_legacy_write_paging(monkeypatch)
    c, s = sh()
    c.power = (16.1, 18.5, 0.0)
    set_cloud_cfg(c, clock, "on")
    for t in range(0, 601, 300):
        at(c, clock, t)
        await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 3
    assert c._write_verifier._write_episodes == {}
    assert [t for t, _ in c.anomalies if t.startswith("write_episode")] == []


@pytest.mark.asyncio
async def test_backoff_config_extremes(sh, clock, monkeypatch):
    """Single offset (factor 1, cap = base): a fixed 5-min spacing. Offsets
    beyond the episode cap: the 6 h close re-opens the episode (one send)."""
    setk(monkeypatch, "DEFAULT_CFG_RESEND_FACTOR", 1)
    setk(monkeypatch, "DEFAULT_CFG_RESEND_CAP_S", 300)
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    for t in range(0, 1201, 300):
        at(c, clock, t)
        await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 5
    setk(monkeypatch, "DEFAULT_CFG_RESEND_BASE_S", 100000)
    setk(monkeypatch, "DEFAULT_CFG_RESEND_CAP_S", 100000)
    at(c, clock, 1500)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 5
    at(c, clock, 21600)
    await strategy_tick(c, s, clock, False)
    assert len(cfg_calls(c)) == 6
    assert anomalies(c, "write_episode_close")[-1]["reason"] == "expired"


# ===========================================================================
# D2 — episodes and bounded paging
# ===========================================================================
@pytest.mark.asyncio
async def test_episode_12_22_replay_one_high_one_close(sh, clock):
    """D0 rows 18/19 (12-22): ON landed 02:32:49, cloud flipped off at
    02:41:49 with no URA call, battery charged ~375 s more then stopped. URA's
    recorded calls are replayed through the chokepoint; after the rollback
    the next REAL strategy tick re-sends (rollback flag) and it lands.
    Exactly 1 HIGH (S2: 48 - 30 > 10) + 1 close notice; the ROUTED cloud
    signals (mismatch / reverted / persistent_mismatch) page 0 times."""
    c, s = sh(soc=30, cmd=48, local=48)
    flip = await _landed_then_cloud_flip(c, s, clock)
    # cloud-side signals fire during the episode (evidence only)
    await c._write_verifier._maybe_fire_nm(CFG, "t", "m", alert_type="mismatch",
                                           severity="high")
    await c._write_verifier._maybe_fire_nm(CFG, "t", "m", alert_type="reverted",
                                           severity="high")
    for t in (900, 960):
        at(c, clock, t)
        await sweep(c, clock)
    c.power = (0.1, 2.4, 0.0)
    for t in (1020, 1080):
        at(c, clock, t)
        await sweep(c, clock)
    assert [(p["severity"], p["title"]) for p in pages(c)] == [
        ("high", "Charge from grid rolled back")]
    assert "URA re-sent it." in pages(c)[0]["message"]
    assert ep(c).episode_id in pages(c)[0]["message"]
    del flip
    at(c, clock, 1200)
    await strategy_tick(c, s, clock, True)        # cloud reads off → turn_on
    assert ep(c).sends[-1]["kind"] == "rollback"
    set_cloud_cfg(c, clock, "on")
    c.power = (16.1, 18.5, 0.0)
    at(c, clock, 1500)
    await sweep(c, clock)
    await c._write_verifier._maybe_fire_nm(CFG, "t", "m",
                                           alert_type="persistent_mismatch")
    ps = pages(c)
    assert [(p["severity"], p.get("quiet", False)) for p in ps] == [
        ("high", False), ("high", True)]
    assert ps[1]["title"] == "Charge from grid write resolved"
    assert "landed at" in ps[1]["message"] and "battery charging 16.1 kW" in ps[1]["message"]
    assert [p for p in c.nm if p.get("hazard_type") == "envoy_write_verification"] == []


@pytest.mark.asyncio
async def test_episode_12_23_replay_pages(sh, clock):
    """12-23 OFF: (a) landed by physics before mid-peak → 0 pages;
    (b) the same OFF still grid-charging into mid-peak → never_landed at
    S3 (no page) then S1 at the TOU boundary → exactly 1 CRITICAL."""
    c, s = sh(soc=48, cmd=48, local=48)
    await _stuck_off_world(c, s, clock)
    await _run_ticks(c, s, clock, False, 6000, snap_back="on")
    assert pages(c) == []

    c2, s2 = sh(soc=30, cmd=48, local=48)
    c2.power = (16.0, 18.4, 0.0)
    set_cloud_cfg(c2, clock, "on")
    at(c2, clock, 0)
    await _run_ticks(c2, s2, clock, False, 1500, snap_back="on")
    assert ep(c2).outcome == "pending"
    # Fix-up A-MED-1: never_landed is judged 1800 s after the episode OPEN
    # (literal), not 1800 s after the latest backoff re-send (+35 min).
    await _run_ticks(c2, s2, clock, False, 1800, snap_back="on", start=1800)
    assert ep(c2).outcome == "never_landed"
    await _run_ticks(c2, s2, clock, False, 3900, snap_back="on", start=2100)
    assert ep(c2).outcome == "never_landed"
    assert ep(c2).stakes == "S3"
    assert pages(c2) == []
    await _run_ticks(c2, s2, clock, False, 6000, snap_back="on", start=4200)
    s2._tou.period = "mid_peak"
    at(c2, clock, 6300)
    await strategy_tick(c2, s2, clock, False)
    at(c2, clock, 6600)
    await strategy_tick(c2, s2, clock, False)
    crit = [p for p in pages(c2) if p["severity"] == "critical"]
    assert len(pages(c2)) == 1 and len(crit) == 1
    assert crit[0]["title"] == "Charge from grid not applied"


@pytest.mark.asyncio
async def test_episode_landed_late_summary_only(sh, clock):
    """S2 ON landed late → one summary_only line, no push."""
    c, s = sh(soc=30, cmd=48, local=48)
    await send(c, clock, True)
    c.power = (0.1, 2.4, 0.0)
    for t in (300, 600):
        at(c, clock, t)
        await sweep(c, clock)
    c.power = (16.1, 18.5, 0.0)
    at(c, clock, 900)
    await sweep(c, clock)
    assert ep(c).outcome == "landed_late"
    ps = pages(c)
    assert len(ps) == 1 and ps[0]["summary_only"] is True
    assert ps[0]["title"] == "Charge from grid applied late"
    at(c, clock, 1200)
    await sweep(c, clock)
    assert len(pages(c)) == 1


@pytest.mark.asyncio
async def test_episode_s3_landed_late_silent(sh, clock):
    c, s = sh(soc=40, cmd=45, local=45)     # 5 < 10 → S3
    await send(c, clock, True)
    c.power = (0.1, 2.4, 0.0)
    for t in (300, 600):
        at(c, clock, t)
        await sweep(c, clock)
    c.power = (16.1, 18.5, 0.0)
    at(c, clock, 900)
    await sweep(c, clock)
    assert ep(c).outcome == "landed_late"
    assert pages(c) == []


@pytest.mark.asyncio
async def test_episode_s2_to_s1_escalates_once(sh, clock):
    """S2 never_landed pages HIGH; an inclement pre-onset floor (S1) adds
    exactly one CRITICAL escalation; nothing more."""
    c, s = sh(soc=30, cmd=48, local=48)
    await send(c, clock, True)
    c.power = (0.1, 2.4, 0.0)
    for t in range(300, 1801, 300):
        at(c, clock, t)
        await sweep(c, clock)
    assert [p["severity"] for p in pages(c)] == ["high"]
    s._last_inclement_decision = SimpleNamespace(
        preonset_floor=60, hold_depth="allow_discharge", reserve_floor=10)
    s._tou.period = "mid_peak"              # TOU boundary → stakes re-eval
    for t in (2100, 2400, 2700):
        at(c, clock, t)
        await sweep(c, clock)
    assert [p["severity"] for p in pages(c)] == ["high", "critical"]
    assert pages(c)[1]["title"].endswith("(now costly)")


@pytest.mark.asyncio
async def test_episode_close_text_by_reason(sh, clock):
    c, s = sh(soc=30, cmd=48, local=48)
    await send(c, clock, True)
    c.power = (0.1, 2.4, 0.0)
    for t in range(300, 1801, 300):
        at(c, clock, t)
        await sweep(c, clock)
    at(c, clock, 1900)
    await send(c, clock, False)                       # superseded
    msg = pages(c)[-1]["message"]
    assert "the earlier write is no longer needed" in msg
    assert pages(c)[-1]["quiet"] is True
    # expired
    c.power = (16.0, 18.4, 0.0)
    s._tou.period = "peak"
    set_cloud_cfg(c, clock, "on")
    for t in range(2200, 2200 + 21600 + 1, 300):
        at(c, clock, t)
        await sweep(c, clock)
    exp = [p for p in pages(c)
           if ("still not applied after 6 hours; URA keeps re-sending it on a backoff "
                   "(next in about 5 min, then up to hourly)") in p["message"]]
    assert len(exp) == 1
    assert exp[0]["title"] == "Charge from grid still not applied"


@pytest.mark.asyncio
async def test_episode_fallback_routes_once(sh, clock, monkeypatch):
    """D1 off (CHARGE_W = 0): the cloud verifier's persistent_mismatch
    becomes the episode's never_landed → one page, labeled 'not confirmed
    at the battery'; repeats of the signal add nothing."""
    setk(monkeypatch, "DEFAULT_CFG_OUTCOME_CHARGE_W", 0)
    c, s = sh(soc=30, cmd=48, local=48)
    await send(c, clock, True)
    wv = c._write_verifier
    for _ in range(3):
        await wv._maybe_fire_nm(CFG, "t", "m", alert_type="persistent_mismatch",
                                severity="critical")
    ps = pages(c)
    assert len(ps) == 1 and ps[0]["severity"] == "high"
    assert "(not confirmed at the battery)" in ps[0]["message"]
    assert [p for p in c.nm if p.get("hazard_type") != "envoy_write_episode"] == []


@pytest.mark.asyncio
async def test_episode_reserve_standdown_single_page(sh, clock):
    """Reserve episode: pending ladder + standdown = one page (S2 raise)."""
    c, s = sh(soc=30, cmd=48, local=30)
    _st(c.hass, s._get_entity("reserve_soc_number", None, role="write"), "30",
        unit="%", lu=clock.t)
    wv = c._write_verifier
    for at_ in ("pending_write_stuck", "pending_write_stuck",
                "pending_write_stuck_final", "pending_write_standdown",
                "persistent_mismatch"):
        await wv._maybe_fire_nm(RES, "t", "m", alert_type=at_)
    ps = pages(c)
    assert [(p["severity"], p["title"]) for p in ps] == [
        ("high", "Battery reserve not applied")]
    assert anomalies(c, "write_episode_open")[0]["episode_id"].startswith("reserve_soc:48:")
    c.local = 48
    refresh(c, clock)
    await wv._episode_cloud_confirms(RES)
    assert pages(c)[-1]["title"] == "Battery reserve write resolved"
    assert "reserve reads 48%" in pages(c)[-1]["message"]
    assert ep(c, RES) is None
    assert anomalies(c, "write_episode_close")[-1]["reason"] == "landed"


@pytest.mark.asyncio
@pytest.mark.parametrize("alert_type,kwargs", [
    ("write_churn", {"severity": "high"}),
    ("ev_toggle_tripwire", {"severity": "high", "hazard_type": "ev_toggle_tripwire"}),
    ("hardware_noncompliance", {}),
])
async def test_episode_kept_sites_unchanged(sh, clock, alert_type, kwargs):
    c, s = sh()
    await c._write_verifier._maybe_fire_nm(RES, "t", "m", alert_type=alert_type, **kwargs)
    assert len(c.nm) == 1
    assert c.nm[0]["hazard_type"] == kwargs.get("hazard_type", "envoy_write_verification")
    assert c._write_verifier._write_episodes == {}


@pytest.mark.asyncio
async def test_episode_storage_mode_not_routed(sh, clock):
    c, s = sh()
    await c._write_verifier._maybe_fire_nm("storage_mode", "t", "m", alert_type="mismatch")
    assert len(c.nm) == 1


@pytest.mark.asyncio
async def test_episode_id_on_anomaly_and_nm(sh, clock):
    c, s = sh(soc=30, cmd=48, local=48)
    await send(c, clock, True)
    eid = ep(c).episode_id
    assert eid == f"charge_from_grid:True:{c.t0.isoformat()}"
    await c._write_verifier._emit_anomaly(CFG, "write_verification_failed", {"x": 1})
    rows = anomalies(c, "write_verification_failed")
    assert rows[-1]["episode_id"] == eid


@pytest.mark.asyncio
async def test_episode_paging_kill_byte_identical(sh, clock, monkeypatch):
    """WRITE_EPISODE_PAGING_ENABLED=False: ROUTED alerts go through the daily
    latch exactly as today (one page per alert_type per day, own hazard)."""
    setk(monkeypatch, "WRITE_EPISODE_PAGING_ENABLED", False)
    c, s = sh()
    wv = c._write_verifier
    await wv._maybe_fire_nm(CFG, "t", "m", alert_type="mismatch", severity="high")
    await wv._maybe_fire_nm(CFG, "t", "m", alert_type="mismatch", severity="high")
    await wv._maybe_fire_nm(CFG, "t", "m", alert_type="reverted", severity="high")
    assert [(p["hazard_type"], p["severity"]) for p in c.nm] == [
        ("envoy_write_verification", "high"), ("envoy_write_verification", "high")]


@pytest.mark.asyncio
async def test_episode_page_once_never_landed_s1(sh, clock):
    """S1 OFF stuck in peak: one CRITICAL for the whole episode, close
    notice when it finally lands."""
    c, s = sh(period="peak")
    c.power = (16.0, 18.4, 0.0)
    set_cloud_cfg(c, clock, "on")
    await _run_ticks(c, s, clock, False, 7200, snap_back="on")
    assert [p["severity"] for p in pages(c)] == ["critical"]
    c.power = (0.1, 2.4, 0.0)
    await _run_ticks(c, s, clock, False, 8400, snap_back="on", start=7500)
    ps = pages(c)
    assert [(p["severity"], p.get("quiet", False)) for p in ps] == [
        ("critical", False), ("critical", True)]


# ===========================================================================
# D5 — display + zero-fire trip-wire
# ===========================================================================
@pytest.mark.asyncio
async def test_episode_attributes_shape(sh, clock):
    c, s = sh()
    c.power = (None, None, None)
    set_cloud_cfg(c, clock, "on")
    await strategy_tick(c, s, clock, False)
    at(c, clock, 60)
    await strategy_tick(c, s, clock, False)
    a = c._write_verifier.get_status_attrs()
    we = a["write_episode"]
    assert set(we) == {"episode_id", "surface", "value", "opened_at", "sends",
                       "suppressed", "next_resend_at", "stakes", "outcome", "pages"}
    assert (we["surface"], we["value"], we["sends"], we["suppressed"]) == (
        CFG, False, 1, 1)
    assert we["next_resend_at"] == (c.t0 + timedelta(seconds=270)).isoformat()
    assert "cfg_outcome" in a and "cfg_outcome_at" in a


@pytest.mark.asyncio
async def test_witness_silent_tripwire(sh, clock):
    """ON dispatched on 3 local days within 7 with no decisive outcome →
    one HIGH `cfg_outcome_witness_silent`; 2 days → none."""
    c, s = sh(soc=30, cmd=48, local=48)
    c.power = (None, None, None)
    for day in range(3):
        at(c, clock, day * 86400)
        set_cloud_cfg(c, clock, "off")
        await strategy_tick(c, s, clock, True)
        at(c, clock, day * 86400 + 600)
        set_cloud_cfg(c, clock, "on")
        await strategy_tick(c, s, clock, False)
        if day == 1:
            assert anomalies(c, "cfg_outcome_witness_silent") == []
    rows = anomalies(c, "cfg_outcome_witness_silent")
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_witness_silent_not_when_decisive(sh, clock):
    c, s = sh(soc=30, cmd=48, local=48)
    for day in range(3):
        at(c, clock, day * 86400)
        c.power = (0.1, 2.4, 0.0)
        set_cloud_cfg(c, clock, "off")
        await strategy_tick(c, s, clock, True)
        at(c, clock, day * 86400 + 300)
        c.power = (16.1, 18.5, 0.0)
        await sweep(c, clock)
        at(c, clock, day * 86400 + 600)
        set_cloud_cfg(c, clock, "on")
        await strategy_tick(c, s, clock, False)
    assert anomalies(c, "cfg_outcome_witness_silent") == []


# ===========================================================================
# End-to-end replay over D0 fixture A, 12-20 (rows 3-10)
# ===========================================================================
@pytest.mark.asyncio
async def test_e2e_d0_fixture_replay(sh, clock):
    """12-20 14:34-15:59 replayed through the chokepoint → tap → verifier →
    classifier → NM: every ON landed, every URA OFF supersedes (never a
    rollback), the 15:54:11 Enphase-side flip (row 10) is the ONE
    rolled_back (S2, cmd 63 - SOC 53 = 10 is NOT > 10 → S3: no page).
    Sends = the 8 recorded calls; churn silent; no episode page."""
    c, s = sh(soc=27, cmd=63, local=63)
    rows = [  # (sec from 14:34:10, value, B/N/S before)
        (0, True, (2.09, 1.54, 3.94)), (601, False, (16.1, 10.1, 9.7)),
        (2460, True, (0.52, -3.48, 9.49)), (2983, False, (16.1, 14.9, 4.6)),
        (3600, True, (-0.77, 0.06, 2.99)), (3898, False, (16.1, 15.3, 3.9)),
        (4201, True, (4.12, 3.78, 3.75)),
    ]
    for sec, value, before in rows:
        at(c, clock, sec)
        c.power = before
        await send(c, clock, value)
        set_cloud_cfg(c, clock, "on" if value else "off")
        at(c, clock, sec + 90)
        b, n, sl = before
        c.power = _physics_after(value, b, n, sl, True)
        await sweep(c, clock)
        assert ep(c).outcome == "landed", sec
    # row 10: 15:54:11 cloud off, no URA call; charging 300 s more, then stops
    flip = c.t0 + timedelta(seconds=4801)
    set_cloud_cfg(c, clock, "off", at=flip)
    c.soc = 53
    for sec in (4900, 5050):
        at(c, clock, sec)
        await sweep(c, clock)
    c.power = (0.4, 0.0, 2.9)
    for sec in (5150, 5220):
        at(c, clock, sec)
        await sweep(c, clock)
    assert ep(c).outcome == "rolled_back"
    assert cfg_calls(c) == ["turn_on", "turn_off"] * 3 + ["turn_on"]
    closes = anomalies(c, "write_episode_close")
    assert [x["reason"] for x in closes] == ["superseded"] * 6
    assert all(x["outcome"] == "landed" for x in closes)
    assert anomalies(c, "battery_write_churn") == []
    assert ep(c).stakes == "S3" and pages(c) == []
