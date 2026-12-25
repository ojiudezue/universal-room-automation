"""NM-REPEAT-SCHEDULE-GENTLE-1: pin the pre-cycle repeat cadence for tests.

Tests written before the gentle schedule drive ``_repeat_alert`` as "one
paging round on every routed channel per call". They keep testing that
machinery under the kill switch ``NM_REPEAT_GENTLE_ENABLED = False`` (a
supported production configuration, proven equal to the pre-cycle code by
``test_nm_gentle_kill_switch_golden``). The gentle schedule itself is
covered by ``test_nm_gentle_*``.

Scoped by ``monkeypatch`` (restored after each test); patches every loaded
notification_manager module object (stub universes may re-exec it).
"""
from __future__ import annotations

import os
import sys


def pin_gentle_off(monkeypatch, *extra_modules) -> None:
    # Audit hook: NM_GENTLE_PIN_AUDIT=1 runs the pinned files gentle-ON to
    # list which tests depend on the pre-cycle cadence.
    if os.environ.get("NM_GENTLE_PIN_AUDIT") == "1":
        return
    seen = set()
    mods = [
        m for name, m in list(sys.modules.items())
        if name.endswith("notification_manager") and m is not None
    ] + [m for m in extra_modules if m is not None]
    for m in mods:
        if id(m) in seen or not hasattr(m, "NM_REPEAT_GENTLE_ENABLED"):
            continue
        seen.add(id(m))
        monkeypatch.setattr(m, "NM_REPEAT_GENTLE_ENABLED", False)
