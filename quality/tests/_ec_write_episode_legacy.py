"""EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 (v5.109.18): pin the pre-cycle
battery-write paging / re-send behaviour for test files that assert it.

Sets every kill knob of the cycle to its kill value (plan §6 / INV-W6):
  DEFAULT_CFG_RESEND_BASE_S = 0      (D3 off: every-tick re-send)
  WRITE_EPISODE_PAGING_ENABLED = False (D2 off: per-signal daily-latch paging)
  DEFAULT_CFG_OUTCOME_CHARGE_W = 0   (D1 off: no physics witness)
With all three at kill, the cycle is byte-identical to develop (INV-W6), so
those files keep proving the legacy semantics, and their passing IS the
INV-W6 evidence. The new behaviour is covered in
`test_ec_write_resilience.py`. Underscore-prefixed: never collected.
"""
from __future__ import annotations

import sys

_EC_KEY = (
    "custom_components.universal_room_automation.domain_coordinators.energy_const"
)
LEGACY_KNOBS = {
    "DEFAULT_CFG_RESEND_BASE_S": 0,
    "WRITE_EPISODE_PAGING_ENABLED": False,
    "DEFAULT_CFG_OUTCOME_CHARGE_W": 0,
}


def _ec_modules():
    from custom_components.universal_room_automation.domain_coordinators import (
        energy_const as ec,
    )
    mods = {id(ec): ec}
    m = sys.modules.get(_EC_KEY)
    if m is not None:
        mods[id(m)] = m
    pkg = sys.modules.get(_EC_KEY.rsplit(".", 1)[0])
    pm = getattr(pkg, "energy_const", None) if pkg is not None else None
    if pm is not None:
        mods[id(pm)] = pm
    return list(mods.values())


def pin_legacy_write_paging(monkeypatch) -> None:
    """Monkeypatch (restored at teardown) the cycle's kill knobs on every
    live copy of energy_const (production reads them at call time)."""
    for mod in _ec_modules():
        for name, value in LEGACY_KNOBS.items():
            monkeypatch.setattr(mod, name, value, raising=False)
