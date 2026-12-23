"""NM alerts cycle 1 D5: summary grouped by hazard and place."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from conftest_db import real_schema_db  # noqa: F401
from test_nm_no_channel_fired import _naive_nm_clock  # noqa: F401
from nm_cycle1_harness import OJI, build, live_cfg, nm_mod, person, rows

T = datetime(2026, 12, 23, 7, 0)


def _r(i, coord, hz, loc, title, sev="MEDIUM"):
    return {"id": i, "coordinator_id": coord, "hazard_type": hz,
            "location": loc, "title": title, "severity": sev,
            "message": "m", "timestamp": (T + timedelta(minutes=i)).isoformat()}


FIXTURE = [
    _r(1, "stuck_signal", "stuck_signal", "chatter", "Chattering sensor: Garage A door"),
    _r(2, "stuck_signal", "stuck_signal", "chatter", "Chattering sensor: Garage A door"),
    _r(3, "stuck_signal", "stuck_signal", "chatter", "Stuck signal recovered: chatter"),
    _r(4, "climate", "low_humidity", "Office", "Low humidity"),
    _r(5, "climate", "low_humidity", "Office", "Low humidity"),
    _r(6, "energy", "circuit_anomaly", "Fridge", "Circuit anomaly"),
]


def _lines(text):
    return [l for l in text.split("\n") if l.startswith("  ")]


def _nm():
    nm, _db, _s = build(None, live_cfg([person()]))
    return nm


def test_exact_fixture_three_lines():
    out = _nm()._format_digest(FIXTURE)
    assert _lines(out) == [
        "  ! Low humidity — Office ×2 (07:04–07:05)",
        "  ! Circuit anomaly — Fridge",
        "  ! Stuck signal recovered: chatter — chatter ×3 (07:01–07:03)",
    ]


def test_key_is_hazard_not_title():
    out = _nm()._format_digest(FIXTURE[:3])
    assert len(_lines(out)) == 1


def test_single_row_unchanged(monkeypatch):
    row = [_r(6, "energy", "circuit_anomaly", "Fridge", "Circuit anomaly")]
    new = _lines(_nm()._format_digest(row))
    monkeypatch.setattr(nm_mod, "NM_DIGEST_GROUPING_ENABLED", False)
    old = _lines(_nm()._format_digest(row))
    assert new == old == ["  ! Circuit anomaly — Fridge"]


def test_house_health_last_and_urgent_first():
    rows_ = FIXTURE + [_r(7, "security", "exterior_person", "Porch", "Person", "HIGH")]
    out = _nm()._format_digest(rows_)
    body = out.split("\n")
    assert _lines(out)[0] == "  !! Person — Porch"
    assert body.index("House health:") > body.index("  ! Circuit anomaly — Fridge")


@pytest.mark.asyncio
async def test_mark_covers_all_grouped_ids(real_schema_db):
    from nm_cycle1_harness import NM_DELIVERY_DIGEST
    nm, db, sends = build(real_schema_db, live_cfg([person(pref=NM_DELIVERY_DIGEST)]))
    nm._build_optimizer_digest_section = lambda: ""
    for r in FIXTURE:
        await db.log_notification(r["coordinator_id"], "MEDIUM", r["title"], "m",
                                  r["hazard_type"], r["location"], OJI,
                                  "digest", 0)
    await nm._fire_digest(OJI, person(pref=NM_DELIVERY_DIGEST))
    assert len(_lines(sends.calls[0][1][1])) == 3
    assert sum(1 for r in rows(real_schema_db) if r["delivered"] == 2) == 6


def test_ls_group_is_urgent():
    rows_ = [_r(1, "energy", "circuit_anomaly", "Fridge", "Circuit anomaly"),
             _r(2, "safety", "water_leak", "Laundry", "Water leak")]
    assert _lines(_nm()._format_digest(rows_))[0].startswith("  ! Water leak")
