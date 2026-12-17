"""NIGHT-LIGHT-ACTION-SELECTOR-1 (REV 3) — canonical + reconciler parity.

Drives the REAL ``RoomAutomation._control_lights_entry`` AND the REAL
``ActuatorReconciler._resolve_light`` through the parity truth-table rows
from the plan's invariant.

Harness REUSED from ``test_lighting_slice_c_manual_hold.make_room``
(see ``test_lighting_untested_sites.py`` for the same reuse pattern).

Independently authored oracle: an explicit expected outcome per row,
not re-derived from the module under test.
"""
from __future__ import annotations

import pytest

from test_lighting_slice_c_manual_hold import (  # noqa: F401
    M,
    _light_calls,
    _real_modules,
    _run,
    make_room,
)


@pytest.fixture(scope="module", autouse=True)
def _bootstrap_modules(_real_modules):  # noqa: F811 — chain the sibling autouse
    """Chain the sibling test module's real-module importer so ``M`` is
    populated for every test here (its autouse scope cleans ``M`` on
    module exit, so this file needs its own invocation)."""
    yield


def _c():
    return M["const"]


def _mk(**cfg_extra):
    """Build a room with night lights configured, non-sleep by default."""
    const = _c()
    base = {
        const.CONF_LIGHTS: ["light.main"],
        const.CONF_NIGHT_LIGHTS: ["light.night"],
        const.CONF_LIGHT_CAPABILITIES: const.LIGHT_CAPABILITY_FULL,
        const.CONF_ENTRY_LIGHT_ACTION: const.LIGHT_ACTION_NONE,
    }
    base.update(cfg_extra)
    room = make_room(config=base, occupied=True, sleep=False)
    return room


def _turn_on_entity_ids(room, service="turn_on"):
    out: list[str] = []
    for c in _light_calls(room.hass, service):
        e = c.data.get("entity_id")
        if isinstance(e, str):
            out.append(e)
        else:
            out.extend(e or [])
    return out


def _set_dark(room, is_dark):
    room.auto.is_dark = lambda _lux=None: bool(is_dark)


def _set_sleep(room, sleep):
    room.auto.is_sleep_mode_active = lambda: bool(sleep)


# ---------------------------------------------------------------------------
# Canonical rows (R3 invariant discriminators)
# ---------------------------------------------------------------------------


def test_sleep_main_none_night_light_only_room():
    """sleep=T, main=NONE, night_lights=[L], lights=[] → night light ON.

    Master Bedroom today (R3 H1/H3). Canonical must NOT short-circuit on
    the empty CONF_LIGHTS list; it must reach the sleep night-light
    branch.
    """
    const = _c()
    room = _mk(**{const.CONF_LIGHTS: []})
    _set_sleep(room, True)
    _run(room.auto._control_lights_entry({}))
    assert "light.night" in _turn_on_entity_ids(room)


def test_sleep_main_turn_on_night_wins_sole_authority():
    """sleep=T, main=TURN_ON, night_lights=[L] → sleep is SOLE authority.
    Night light ON; main light NOT turned on by this function."""
    const = _c()
    room = _mk(**{const.CONF_ENTRY_LIGHT_ACTION: const.LIGHT_ACTION_TURN_ON})
    _set_sleep(room, True)
    _run(room.auto._control_lights_entry({}))
    ids = _turn_on_entity_ids(room)
    assert "light.night" in ids
    assert "light.main" not in ids, "sleep branch must not fire main lights"


def test_nonsleep_dark_main_none_night_light_on():
    """sleep=F, is_dark=T, main=NONE → night light ON (new sub-branch)."""
    room = _mk()
    _set_dark(room, True)
    _run(room.auto._control_lights_entry({}))
    assert "light.night" in _turn_on_entity_ids(room)


def test_nonsleep_bright_byday_false_no_turn_on():
    """sleep=F, is_dark=F, nl_by_day=F → NO night-light turn-on."""
    room = _mk()
    _set_dark(room, False)
    _run(room.auto._control_lights_entry({}))
    assert "light.night" not in _turn_on_entity_ids(room)


def test_nonsleep_bright_byday_true_turns_on():
    """sleep=F, is_dark=F, nl_by_day=T → night light ON."""
    const = _c()
    room = _mk(**{const.CONF_NIGHT_LIGHTS_BY_DAY: True})
    _set_dark(room, False)
    _run(room.auto._control_lights_entry({}))
    assert "light.night" in _turn_on_entity_ids(room)


def test_r3_h1_main_turn_on_bright_byday_false_no_night_light():
    """The R3-H1 fold:
    sleep=F, is_dark=F, main=TURN_ON, nl_by_day=F
    → canonical turns on main lights but MUST NOT fire the night light.
    """
    const = _c()
    room = _mk(**{const.CONF_ENTRY_LIGHT_ACTION: const.LIGHT_ACTION_TURN_ON})
    _set_dark(room, False)
    _run(room.auto._control_lights_entry({}))
    ids = _turn_on_entity_ids(room)
    assert "light.main" in ids
    assert "light.night" not in ids, "R3-H1: no night-light leak by day"


def test_mixed_room_dark_main_and_night_both_on():
    """sleep=F, is_dark=T, main=TURN_ON → BOTH main and night fire."""
    const = _c()
    room = _mk(**{const.CONF_ENTRY_LIGHT_ACTION: const.LIGHT_ACTION_TURN_ON})
    _set_dark(room, True)
    _run(room.auto._control_lights_entry({}))
    ids = _turn_on_entity_ids(room)
    assert "light.main" in ids
    assert "light.night" in ids


# ---------------------------------------------------------------------------
# Reconciler rows — must AGREE with canonical on each cell.
# ---------------------------------------------------------------------------


def _resolve(room, entity_id, occupied=True):
    const = _c()
    data = {const.STATE_OCCUPIED: occupied}
    return room.rec._resolve_light(entity_id, data)


def test_reconciler_sleep_night_light_on():
    room = _mk()
    _set_sleep(room, True)
    out = _resolve(room, "light.night")
    assert out is not None and out.state == "on"


def test_reconciler_nonsleep_dark_night_light_on():
    room = _mk()
    _set_dark(room, True)
    out = _resolve(room, "light.night")
    assert out is not None and out.state == "on"


def test_reconciler_nonsleep_bright_byday_false_no_opinion():
    """R3-H1 PARITY: canonical no-turn-on ⇔ reconciler NO-OPINION."""
    room = _mk()
    _set_dark(room, False)
    out = _resolve(room, "light.night")
    assert out is None, "night light no-opinion by day when nl_by_day=False"


def test_reconciler_nonsleep_bright_byday_true_on():
    const = _c()
    room = _mk(**{const.CONF_NIGHT_LIGHTS_BY_DAY: True})
    _set_dark(room, False)
    out = _resolve(room, "light.night")
    assert out is not None and out.state == "on"


def test_reconciler_r3_m1_main_turn_on_bright_night_no_opinion():
    """R3-H1/M1 parity: with main=TURN_ON + is_dark=F + nl_by_day=F, the
    reconciler must return NO-OPINION for the night light (canonical
    does not fire it either)."""
    const = _c()
    room = _mk(**{const.CONF_ENTRY_LIGHT_ACTION: const.LIGHT_ACTION_TURN_ON})
    _set_dark(room, False)
    out = _resolve(room, "light.night")
    assert out is None


def test_reconciler_vacant_night_light_off_unchanged():
    """Vacancy branch unchanged — night light off when vacant."""
    room = _mk()
    _set_sleep(room, False)
    _set_dark(room, False)
    out = _resolve(room, "light.night", occupied=False)
    assert out is not None and out.state == "off"


# ---------------------------------------------------------------------------
# R3-M2 param-parity — identical brightness/color_temp from the shared helper.
# ---------------------------------------------------------------------------


def test_r3_m2_reconciler_params_match_canonical_helper_day():
    """Reconciler night-light params in day slot = output of the shared
    helper the canonical path also feeds its service calls from."""
    const = _c()
    room = _mk(**{const.CONF_NIGHT_LIGHTS_BY_DAY: True})
    _set_dark(room, False)
    out = _resolve(room, "light.night")
    assert out is not None and out.state == "on"
    from custom_components.universal_room_automation.lighting.resolver import (
        night_light_turn_on_params,
    )
    expected = night_light_turn_on_params(room.auto.config, "day")
    # The reconciler builds params through the SAME helper.
    assert out.params == expected


# ---------------------------------------------------------------------------
# v5.103.42 post-deploy — exit_action dimension + sleep mode selection.
# Living Room (02:37/02:50 CDT 2026-10-09) regression: night light turned
# on by the rule stayed on after vacancy because exit_light_action=leave_on
# gated the OFF path.
# ---------------------------------------------------------------------------


def _turn_off_entity_ids(room):
    return _turn_on_entity_ids(room, service="turn_off")


def test_canonical_exit_leave_on_still_turns_off_night_light():
    """main exit=leave_on + vacancy ⇒ night light STILL turned off."""
    const = _c()
    room = _mk(**{
        const.CONF_EXIT_LIGHT_ACTION: const.LIGHT_ACTION_LEAVE_ON,
    })
    _run(room.auto._control_lights_exit({}))
    assert "light.night" in _turn_off_entity_ids(room)
    # Main light is NOT turned off under leave_on.
    assert "light.main" not in _turn_off_entity_ids(room)


def test_canonical_exit_leave_on_respects_leave_on_list():
    """leave_on list carries night light ⇒ do NOT turn off."""
    const = _c()
    room = _mk(**{
        const.CONF_EXIT_LIGHT_ACTION: const.LIGHT_ACTION_LEAVE_ON,
        const.CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY: ["light.night"],
    })
    _run(room.auto._control_lights_exit({}))
    assert "light.night" not in _turn_off_entity_ids(room)


def test_canonical_exit_turn_off_unchanged():
    """exit=turn_off path byte-identical: full union OFF (except leave_on)."""
    const = _c()
    room = _mk(**{
        const.CONF_EXIT_LIGHT_ACTION: const.LIGHT_ACTION_TURN_OFF,
    })
    _run(room.auto._control_lights_exit({}))
    ids = _turn_off_entity_ids(room)
    assert "light.night" in ids
    assert "light.main" in ids


def test_reconciler_vacant_leave_on_night_light_off():
    """Reconciler agrees with canonical: night light OFF on vacancy under
    exit=leave_on."""
    const = _c()
    room = _mk(**{
        const.CONF_EXIT_LIGHT_ACTION: const.LIGHT_ACTION_LEAVE_ON,
    })
    out = _resolve(room, "light.night", occupied=False)
    assert out is not None and out.state == "off"


def test_reconciler_vacant_leave_on_main_light_no_opinion():
    """Non-night-light member under exit=leave_on stays untouched."""
    const = _c()
    room = _mk(**{
        const.CONF_EXIT_LIGHT_ACTION: const.LIGHT_ACTION_LEAVE_ON,
    })
    out = _resolve(room, "light.main", occupied=False)
    assert out is None


def test_reconciler_vacant_leave_on_night_in_leave_on_list_no_opinion():
    const = _c()
    room = _mk(**{
        const.CONF_EXIT_LIGHT_ACTION: const.LIGHT_ACTION_LEAVE_ON,
        const.CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY: ["light.night"],
    })
    out = _resolve(room, "light.night", occupied=False)
    assert out is None


def test_canonical_house_sleep_without_sleep_protection_uses_sleep_mode():
    """v5.103.42 fix (narrow helper): house_state=sleep ⇒ night light fires
    with SLEEP brightness/colour, not evening, even when
    CONF_SLEEP_PROTECTION_ENABLED=False — AND main lights are NOT turned off
    (is_sleep_lighting_active NOT widened; main-light sleep authority intact).
    """
    const = _c()
    room = _mk(**{
        const.CONF_SLEEP_PROTECTION_ENABLED: False,
        const.CONF_ENTRY_LIGHT_ACTION: const.LIGHT_ACTION_NONE,
    })
    room.auto.is_sleep_mode_active = lambda: False
    room.auto._read_current_house_state = lambda: "sleep"
    _set_dark(room, True)
    # Sleep-slot colour marker to discriminate from evening/day.
    room.auto.config[const.CONF_NIGHT_LIGHT_SLEEP_BRIGHTNESS] = 7
    _run(room.auto._control_lights_entry({}))
    assert "light.night" in _turn_on_entity_ids(room)
    # No main-light OFF emitted by this function.
    off_calls = [c for c in _light_calls(room.hass, "turn_off")]
    assert off_calls == [], f"main-light OFF leaked: {off_calls}"
    # Night light dispatched with sleep brightness (7), not day/evening default.
    on_calls = [c for c in _light_calls(room.hass, "turn_on")
                if "light.night" in (c.data.get("entity_id") or [])]
    assert any(c.data.get("brightness_pct") == 7 for c in on_calls), \
        f"night light must use sleep brightness: {on_calls}"


def test_reconciler_house_sleep_without_sleep_protection_sleep_params():
    """Reconciler mirror: house_state=sleep + sleep protection off ⇒ night
    light params match the SAME helper the sleep slot feeds."""
    const = _c()
    room = _mk(**{const.CONF_SLEEP_PROTECTION_ENABLED: False})
    room.auto.is_sleep_mode_active = lambda: False
    room.auto._read_current_house_state = lambda: "sleep"
    _set_dark(room, True)
    out = _resolve(room, "light.night")
    assert out is not None and out.state == "on"
    from custom_components.universal_room_automation.lighting.resolver import (
        night_light_turn_on_params,
    )
    assert out.params == night_light_turn_on_params(room.auto.config, "sleep")


def test_reconciler_house_sleep_without_sleep_protection_main_light_untouched():
    """Main (non-night) light under house Sleep + sleep protection off:
    the reconciler must NOT force it OFF (is_sleep_lighting_active is NOT
    widened — sleep_non_night_off path stays gated by the per-room clock)."""
    const = _c()
    room = _mk(**{
        const.CONF_SLEEP_PROTECTION_ENABLED: False,
        const.CONF_ENTRY_LIGHT_ACTION: const.LIGHT_ACTION_TURN_ON,
    })
    room.auto.is_sleep_mode_active = lambda: False
    room.auto._read_current_house_state = lambda: "sleep"
    _set_dark(room, True)
    out = _resolve(room, "light.main")
    # Non-sleep entry branch: main=TURN_ON + is_dark=T ⇒ ON (not OFF).
    assert out is not None and out.state == "on"


def test_is_sleep_lighting_active_gate_preserved():
    """Regression guard: house_state=sleep with CONF_SLEEP_PROTECTION_ENABLED
    False does NOT flip is_sleep_lighting_active True (change (3) reverted)."""
    const = _c()
    room = _mk(**{const.CONF_SLEEP_PROTECTION_ENABLED: False})
    room.auto.is_sleep_mode_active = lambda: False
    room.auto._read_current_house_state = lambda: "sleep"
    assert room.auto.is_sleep_lighting_active() is False


def test_canonical_sleep_bypass_not_reached_fires_night_lights():
    """Operator ruling 2026-10-09 (NIGHT-LIGHT-ACTION-SELECTOR-1):
    sleep_protection ON + per-room sleep clock active + bypass count NOT
    reached ⇒ ``handle_occupancy_change`` returns early for main lights
    BUT still fires the night light at sleep brightness/colour. Failure
    mode fixed: Master Bath Toilet entered 04:49 CDT with no URA action.
    """
    const = _c()
    room = _mk(**{
        const.CONF_SLEEP_PROTECTION_ENABLED: True,
        const.CONF_ENTRY_LIGHT_ACTION: const.LIGHT_ACTION_TURN_ON,
        const.CONF_SLEEP_BYPASS_MOTION: 3,
    })
    # Force sleep-mode-active True and keep bypass count at 0 so the gate
    # blocks. ``STATE_MOTION_DETECTED`` False keeps the counter at 0.
    room.auto.is_sleep_mode_active = lambda: True
    room.auto._sleep_motion_count = 0
    _run(room.auto.handle_occupancy_change(True, {const.STATE_MOTION_DETECTED: False}))
    ids = _turn_on_entity_ids(room)
    assert "light.night" in ids, "sleep-gate must still fire night light"
    assert "light.main" not in ids, "sleep-gate must NOT fire main light"
    on_calls = [c for c in _light_calls(room.hass, "turn_on")
                if "light.night" in (c.data.get("entity_id") or [])]
    from custom_components.universal_room_automation.lighting.resolver import (
        night_light_turn_on_params,
    )
    expected = night_light_turn_on_params(room.auto.config, "sleep")
    assert any(c.data.get("brightness_pct") == expected.get("brightness_pct")
               for c in on_calls), f"must use SLEEP params: {on_calls}"


def test_canonical_sleep_bypass_not_reached_vacancy_turns_off_night():
    """Review A MEDIUM 2026-10-09: under the sleep gate, a vacancy
    (occupied=False) must still turn OFF night lights (v5.103.43 rule),
    while leaving main lights untouched. ``CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY``
    is honoured. The gate must NOT fire a night-light turn-ON on vacancy."""
    const = _c()
    room = _mk(**{
        const.CONF_SLEEP_PROTECTION_ENABLED: True,
        const.CONF_SLEEP_BYPASS_MOTION: 3,
    })
    room.auto.is_sleep_mode_active = lambda: True
    room.auto._sleep_motion_count = 0
    _run(room.auto.handle_occupancy_change(False, {const.STATE_MOTION_DETECTED: False}))
    assert "light.night" not in _turn_on_entity_ids(room), \
        "vacancy must not fire ON"
    off_ids: list[str] = []
    for c in _light_calls(room.hass, "turn_off"):
        e = c.data.get("entity_id")
        off_ids.extend([e] if isinstance(e, str) else (e or []))
    assert "light.night" in off_ids, f"night light must turn OFF: {off_ids}"
    # SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1 (operator option A, 2026-12-17):
    # the gated vacancy now turns main lights OFF too. The old night-only
    # behaviour (kill switch off) is pinned in
    # test_sleep_gate_vacancy_main_lights::..._kill_switch_byte_identical.
    assert "light.main" in off_ids, f"main must turn OFF on vacancy: {off_ids}"


def test_canonical_sleep_bypass_vacancy_leave_on_night_light_carved_out():
    """LEAVE_ON_WHEN_EMPTY carve-out honoured on the gated vacancy path."""
    const = _c()
    room = _mk(**{
        const.CONF_SLEEP_PROTECTION_ENABLED: True,
        const.CONF_SLEEP_BYPASS_MOTION: 3,
        const.CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY: ["light.night"],
    })
    room.auto.is_sleep_mode_active = lambda: True
    room.auto._sleep_motion_count = 0
    _run(room.auto.handle_occupancy_change(False, {const.STATE_MOTION_DETECTED: False}))
    off_ids: list[str] = []
    for c in _light_calls(room.hass, "turn_off"):
        e = c.data.get("entity_id")
        off_ids.extend([e] if isinstance(e, str) else (e or []))
    assert "light.night" not in off_ids, \
        f"leave-on-when-empty night light must NOT be turned OFF: {off_ids}"


def test_canonical_sleep_bypass_vacancy_resets_bypass_counter():
    """Mirror the normal exit path: ``reset_sleep_bypass`` fires on the
    gated vacancy so bypass counting restarts clean on next entry."""
    const = _c()
    room = _mk(**{
        const.CONF_SLEEP_PROTECTION_ENABLED: True,
        const.CONF_SLEEP_BYPASS_MOTION: 3,
    })
    room.auto.is_sleep_mode_active = lambda: True
    room.auto._sleep_motion_count = 2
    _run(room.auto.handle_occupancy_change(False, {const.STATE_MOTION_DETECTED: False}))
    assert room.auto._sleep_motion_count == 0


def test_canonical_sleep_bypass_vacancy_does_not_turn_on_night_lights():
    """Review B LOW 2026-10-09 (occupied-guard coverage): a vacant room
    under the gate MUST NOT reach the ``_turn_on_night_lights`` branch.
    Mutating the guard (dropping ``occupied and``) would fire ON on
    vacancy; this test discriminates the correct guard from a bypass."""
    const = _c()
    room = _mk(**{
        const.CONF_SLEEP_PROTECTION_ENABLED: True,
        const.CONF_SLEEP_BYPASS_MOTION: 3,
    })
    room.auto.is_sleep_mode_active = lambda: True
    room.auto._sleep_motion_count = 0
    _run(room.auto.handle_occupancy_change(False, {const.STATE_MOTION_DETECTED: False}))
    on_calls = [c for c in _light_calls(room.hass, "turn_on")
                if "light.night" in (c.data.get("entity_id") or [])]
    assert on_calls == [], f"gated vacancy must not fire ON: {on_calls}"


def test_canonical_sleep_bypass_not_reached_vacancy_untouched():
    """Legacy guard: no night-light turn-ON leak on vacancy. (Kept
    alongside the new OFF-assertion test above.)"""
    const = _c()
    room = _mk(**{
        const.CONF_SLEEP_PROTECTION_ENABLED: True,
        const.CONF_SLEEP_BYPASS_MOTION: 3,
    })
    room.auto.is_sleep_mode_active = lambda: True
    room.auto._sleep_motion_count = 0
    _run(room.auto.handle_occupancy_change(False, {const.STATE_MOTION_DETECTED: False}))
    assert "light.night" not in _turn_on_entity_ids(room)


def test_reconciler_sleep_bypass_not_reached_night_light_on():
    """Parity: reconciler asserts ON for night light under sleep + occupied
    regardless of per-room bypass counter — reconciler reads
    ``is_sleep_lighting_active``, not ``should_execute_automation``."""
    const = _c()
    room = _mk(**{
        const.CONF_SLEEP_PROTECTION_ENABLED: True,
        const.CONF_SLEEP_BYPASS_MOTION: 3,
    })
    _set_sleep(room, True)
    room.auto._sleep_motion_count = 0
    out = _resolve(room, "light.night")
    assert out is not None and out.state == "on"


def test_r3_m2_reconciler_params_match_canonical_helper_evening():
    const = _c()
    room = _mk(**{
        const.CONF_NIGHT_LIGHT_EVENING_BRIGHTNESS: 22,
        const.CONF_NIGHT_LIGHT_EVENING_COLOR: 2600,
    })
    _set_dark(room, True)
    out = _resolve(room, "light.night")
    assert out is not None and out.state == "on"
    from custom_components.universal_room_automation.lighting.resolver import (
        night_light_turn_on_params,
    )
    expected = night_light_turn_on_params(room.auto.config, "evening")
    assert out.params == expected
    assert out.params.get("brightness_pct") == 22
    assert out.params.get("color_temp_kelvin") == 2600
