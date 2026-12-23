"""NM alerts cycle 1 D4: home and awake security = one quiet push
(INV-HOME-AWAKE-QUIET)."""
from __future__ import annotations

import pytest

from conftest_db import real_schema_db  # noqa: F401
from test_nm_no_channel_fired import _naive_nm_clock  # noqa: F401
from nm_cycle1_harness import (
    MADRONE_EXTERIOR_OVERRIDE, OJI, Severity, audit, build, held, live_cfg,
    nm_mod, notify, person,
)
from custom_components.universal_room_automation.domain_coordinators.notification_manager import (  # noqa: E501
    AlertState,
)


@pytest.fixture(autouse=True)
def _no_timers(monkeypatch):
    monkeypatch.setattr(nm_mod, "async_call_later", lambda *a, **k: (lambda: None))
    monkeypatch.setattr(nm_mod, "async_dispatcher_send", lambda *a, **k: None)


def _madrone(**kw):
    return live_cfg([person(overrides=MADRONE_EXTERIOR_OVERRIDE)], **kw)


@pytest.mark.asyncio
async def test_home_day_security_one_quiet_push(real_schema_db):
    nm, db, sends = build(real_schema_db, live_cfg([person()]), house_state="home_day")
    await notify(nm, "exterior_person", Severity.CRITICAL, "porch")
    assert sends.channels() == ["companion"]
    kw = sends.calls[0][2]
    assert kw["is_critical"] is False and kw["quiet"] is True
    assert nm._alert_state == AlertState.IDLE
    a = audit(real_schema_db)
    assert [x["matrix_branch"] for x in a] == ["home_awake_quiet"]
    assert a[0]["acknowledged"] == 1


@pytest.mark.asyncio
async def test_home_awake_beats_override_madrone_fixture(real_schema_db):
    nm, db, sends = build(real_schema_db, _madrone(), house_state="home_evening")
    await notify(nm, "exterior_person", Severity.CRITICAL, "porch")
    assert sends.channels() == ["companion"]


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["away", "home_night", "sleep"])
async def test_away_override_unchanged(real_schema_db, state):
    nm, db, sends = build(real_schema_db, _madrone(), house_state=state)
    await notify(nm, "exterior_person", Severity.CRITICAL, "porch")
    assert sends.channels() == ["companion", "whatsapp"]
    assert sends.calls[0][2]["is_critical"] is True


@pytest.mark.asyncio
async def test_sleep_unchanged(real_schema_db):
    nm, db, sends = build(real_schema_db, _madrone(), house_state="sleep")
    await notify(nm, "exterior_person", Severity.CRITICAL, "porch")
    assert "home_awake_quiet" not in [x["matrix_branch"] for x in audit(real_schema_db)]


@pytest.mark.asyncio
async def test_no_push_channel_held(real_schema_db):
    p = person(companion=False, overrides=MADRONE_EXTERIOR_OVERRIDE)
    nm, db, sends = build(real_schema_db, live_cfg([p]), house_state="home_day")
    await notify(nm, "exterior_person", Severity.CRITICAL, "porch")
    assert sends.calls == []
    assert len(held(real_schema_db, OJI)) == 1


@pytest.mark.asyncio
async def test_ls_never_quieted(real_schema_db, monkeypatch):
    """An operator-added life-safety hazard that is also a security hazard
    keeps its loud path while home and awake."""
    monkeypatch.setattr(nm_mod, "is_life_safety_hazard",
                        lambda hass, h: h == "exterior_person")
    nm, db, sends = build(real_schema_db, _madrone(), house_state="home_day")
    await notify(nm, "exterior_person", Severity.CRITICAL, "porch")
    assert sends.channels() == ["companion", "whatsapp"]
    assert sends.calls[0][2]["is_critical"] is True


@pytest.mark.asyncio
async def test_caller_route_reason_preserved(real_schema_db):
    nm, db, sends = build(real_schema_db, _madrone(), house_state="home_day")
    await notify(nm, "exterior_person", Severity.CRITICAL, "porch",
                 route_reason="enriched")
    a = audit(real_schema_db)
    assert a[0]["route_reason"] == "enriched"
    assert a[0]["matrix_branch"] == "home_awake_quiet"


@pytest.mark.asyncio
async def test_kill_switch(real_schema_db, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_HOME_AWAKE_STATES", frozenset())
    nm, db, sends = build(real_schema_db, _madrone(), house_state="home_day")
    await notify(nm, "exterior_person", Severity.CRITICAL, "porch")
    assert sends.channels() == ["companion", "whatsapp"]


@pytest.mark.asyncio
async def test_push_order_empty_quiet_without_cap(real_schema_db, monkeypatch):
    monkeypatch.setattr(nm_mod, "NM_HOME_AWAKE_PUSH_ORDER", ())
    nm, db, sends = build(real_schema_db, _madrone(), house_state="home_day")
    await notify(nm, "exterior_person", Severity.CRITICAL, "porch")
    assert sends.channels() == ["companion", "whatsapp"]
    assert all(c[2].get("quiet", True) for c in sends.for_channel("companion"))


@pytest.mark.asyncio
async def test_loop_cap_per_person_when_gate_admits_other_channel(real_schema_db):
    """The gate admits Pushover because a Pushover-only resident's capped set
    is Pushover; the loop cap still holds the owner (override companion +
    Pushover) to one push."""
    from nm_cycle1_harness import SHIRLEY
    both = {"exterior_person": {
        sev: {"companion": True, "pushover": True, "whatsapp": False,
              "imessage": False}
        for sev in ("LOW", "MEDIUM", "HIGH", "CRITICAL")}}
    owner = person(overrides=both, pushover=True, whatsapp=False)
    owner["nm_person_pushover_key"] = "pk-owner"
    res = person(SHIRLEY, companion=False, whatsapp=False, pushover=True,
                 overrides=both)
    res["nm_person_pushover_key"] = "pk-res"
    cfg = live_cfg([owner, res], nm_pushover_enabled=True,
                   nm_pushover_severity="LOW")
    nm, db, sends = build(real_schema_db, cfg, house_state="home_day")
    await notify(nm, "exterior_person", Severity.CRITICAL, "porch")
    assert [c[1][3] for c in sends.for_channel("pushover")] == ["pk-res"]
    assert len(sends.for_channel("companion")) == 1


@pytest.mark.asyncio
async def test_gate_cap_burns_no_token_on_capped_channel(real_schema_db):
    """The gate applies the same cap: the WhatsApp token is not taken for a
    channel the home-awake cap removes."""
    nm, db, sends = build(real_schema_db, _madrone(), house_state="home_day")
    nm._bucket_refill()
    nm._bucket_refill = lambda *a, **k: None
    before = nm._bucket_tokens["whatsapp"]
    await notify(nm, "exterior_person", Severity.CRITICAL, "porch")
    assert sends.channels() == ["companion"]
    assert nm._bucket_tokens["whatsapp"] == before
