"""v5.109.20 WhatsApp line rate cap: life-safety repeat rounds use the life-safety limits.

Drives the REAL async_notify -> _repeat_alert over the multi-alarm rig (real
sqlite DB); spies _send_whatsapp kwargs. Covers both the combined LS composer
(_ls_round_send_combined) and the slot-only repeat loop.
"""
from __future__ import annotations

import pytest

from test_safety_nm_refire import nm_mod
from test_nm_multi_alarm import _page, _round, mr  # noqa: F401
from test_safety_nm_refire import clock  # noqa: F401


def _wa_spy(m, monkeypatch):
    calls: list[dict] = []

    async def _wa(title, message, phone, **kw):
        calls.append(kw)
        return True

    monkeypatch.setattr(m.nm, "_send_whatsapp", _wa)
    cfg = m.nm._config
    cfg["nm_whatsapp_enabled"] = True
    cfg["nm_whatsapp_severity"] = "LOW"
    # WhatsApp the only routed channel, so every repeat round uses it
    # (_repeat_channels: no push / fallback channel routed -> all routed).
    cfg["nm_pushover_enabled"] = False
    for p in cfg["nm_persons"]:
        p["nm_person_whatsapp_phone"] = "+15550001"
    m.nm._migrate_legacy_severity_to_matrix()
    return calls


@pytest.mark.asyncio
@pytest.mark.parametrize("ls_multi", [True, False])
async def test_life_safety_repeat_round_flags_life_safety(mr, monkeypatch, ls_multi):
    monkeypatch.setattr(nm_mod, "NM_LS_MULTI_ENABLED", ls_multi)
    calls = _wa_spy(mr, monkeypatch)
    await _page(mr, "smoke", "kitchen")
    calls.clear()
    mr.rig.clock.advance(600)
    await _round(mr)
    assert calls, "repeat round sent no WhatsApp"
    assert all(c.get("life_safety") is True for c in calls)
