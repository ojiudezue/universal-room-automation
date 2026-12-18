# v5.108.60 — Rooms that empty during sleep hours turn their main lights off; quick-return restore; exit check sees the room's lights

**Card:** SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1 (Tier 2). Plan: `docs/planning/PLANNING_sleep_gate_vacancy_main_lights.md`
(one adversarial plan review, REVISE -> fixed). Code reviews: A correctness SHIP, B lifecycle/races SHIP; fix-up
applied for A-M1, B-M1, M2 and LOWs. Review record: `docs/reviews/code-review/v5.108.60_sleep_gate_vacancy_main_lights.md`.

## Why

12-16/17: the Master Bathroom main lights stayed on 20:41 -> 05:51/07:00 while the operator slept in Master Bedroom.
URA marked the room vacant at 22:21, inside its 22:00-07:00 sleep window. The sleep gate in
`handle_occupancy_change` turned off only the night light and skipped the main lights. Nothing else caught it:
the reconciler acts only when a light comes back from unavailable, and the 3 s exit verify counted lights by
`entity.area_id` only, which 87 of 89 configured room main lights do not carry (their area comes from the device),
so it always reported "confirmed". 10-day sweep: 6 such leaks (Master Bathroom x2, Butler Pantry x2, Master Bath
Toilet, Study A). Bermuda was checked and is not the cause (the room was vacant the whole night).

## What

- **D1 — sleep-gated vacancy turns main lights off.** A sleep-protected room that empties inside its sleep window now
  runs the normal light exit (`_control_lights_exit`: honours `exit_light_action` and lights-leave-on-when-empty;
  non-`turn_off` rooms still only turn off night lights). Covers, fans and auto/manual switches stay suppressed.
  Entry at night is unchanged (night lights only until the bypass motion count). Kill switch:
  `SLEEP_GATE_MAIN_LIGHTS_OFF_ENABLED` (const.py).
- **D2 — quick-return restore** (operator: "What if someone is there?"). If the room re-occupies on a real
  vacant->occupied edge within `SLEEP_GATE_QUICK_RETURN_WINDOW_S` (600 s; 0 disables), URA turns back on exactly the
  main lights it turned off at that vacancy, provided each still reads off and its `last_changed` is within the
  vacancy time + off transition + `SLEEP_GATE_RESTORE_SLACK_S` (30 s). A person who changed the light (wall switch,
  app or URA's Room lights switch) moves `last_changed` and is not overridden; light holds are respected. One use
  per vacancy; RAM only (a restart in the window means no restore, fail safe). The BLE source re-trigger never
  restores. D0 measurement (30 days, 176 sleep-window re-entries): 14% within 5 min, 22% within 10, 34% within 20,
  no cluster past 10 min.
- **D3 — exit verify checks what the room controls.** The verify now waits 3 s + the room's off transition, counts
  the room's exit set (not the HA area), retries lights only once (no cover/switch re-emits), and a newer vacancy
  supersedes an older verify. `_get_entities_in_area` now falls back to the device's area (indexed registry
  helpers) and skips URA's own entities.
- **D4 — trip-wire.** If the exit set is still on after the retry on 2+ vacancies in one local day in the same room
  (`EXIT_STILL_ON_PAGE_MIN_PER_DAY`), a HIGH stuck-signal `exit_lights_still_on` fires (keyed by entry_id, latched
  daily). Lights a person turned on after the vacancy don't count. Automation Health gains
  `sleep_gate_main_off_today`, `sleep_gate_restores_today`, `exit_still_on_after_retry_today`.
- **D5 — sleep bypass counted once per event.** `should_execute_automation` was evaluated twice per call (once inside
  a debug-log argument), so each motion entry counted 2 toward `sleep_bypass_motion_count`; the 3-motion bypass fired
  on the 2nd entry. Now it counts once. Per-room setting unchanged (operator's choice pending; default stays 3).

## Expected changes after deploy (not regressions)

- `sensor.<room>_lights_on` / `_switches_on` / `_fans_on` / `_covers_open` and the `energy_snapshots` count
  columns step up once: they now include entities whose area comes from their device. Display/history only.
- The exit verify can now report `retried` / `still_on_after_retry` where it used to always say `confirmed`.
- R4: a later sleep-bypass entry under house Sleep can turn restored mains off (pre-existing entry sleep branch).
- R5: a gated vacancy can now turn off mains an alert turned on in an empty room (same as the daytime exit).
- Not restored after a restart; no brightness restore; Bermuda master-suite flapping not addressed here.

## Tests

New `quality/tests/test_sleep_gate_vacancy_main_lights.py` (34 tests, driven through `handle_occupancy_change`,
`_dispatch_occupancy_automation` and `_delayed_exit_verify`); 39 per-site mutation drills RED (builder), plus an
orchestrator drill on the gated vacancy off (16 RED). `test_night_light_rule_parity.py` updated for the new
behaviour (old behaviour pinned by the kill-switch test); `test_paused_room_gates.py` stub updated. Full suite
name-diff vs 740390172: 0 regressions (1 new name, `test_chatter_wire_in::test_drill_10_camera_family_guard_wire`,
passes in isolation, file untouched: order-dependent flake).

## Validated 2026-12-17 (restart 13:21:58, up 13:24:21 CST, house home_day)

| Criterion | Result | Evidence |
|---|---|---|
| Release installed | PASS | Marketplace `marketplace/repository/install` v5.108.60 (HA MCP was down; websocket direct); manifest on disk v5.108.60; `update.universal_room_automation_update` installed v5.108.60; config check `valid` |
| Clean boot | PASS | Loki URA ERROR/Traceback since 13:22: 1 line, shutdown-time (`Error logging energy snapshot: DB write failed: shutdown timeout` at 13:22:05); none after start |
| New counters present | PASS | `sensor.master_bathroom_automation_health` attrs `sleep_gate_main_off_today=0`, `sleep_gate_restores_today=0`, `exit_still_on_after_retry_today=0` |
| D3 device-area counts | PASS | 25 room `_lights_on` / `_switches_on` sensors non-zero after restart (e.g. `sensor.study_a_lights_on=7`, `sensor.living_room_lights_on=3`); before the fix they read 0 for device-area lights |
| D3 no spurious retries | PASS | ~10 daytime exits 13:23-13:24 (Living Room, Upstairs Hallway, Ziri Bathroom, Kitchen Pantry, Kitchen...) each logged `light_turn_off`; Loki has 0 `Exit automation may have failed` / `still on after retry` lines |
| D1 sleep-window vacancy turns mains off | PASS (12-18) | Night 12-17 22:00 -> 12-18 07:00 CST, `ura_activity_log`: 70 `occupancy_exit`; all 37 in `turn_off` rooms have a `light_turn_off` in the same second (e.g. Master Bathroom 01:33:16 "0 light(s) and 3 switch(es)", again 04:12, 05:57, 06:38; Master Closet 05:12; Oji Vanity 06:18). The 33 without one are all `exit_light_action: leave_on` rooms (Garage A 18, Ziri Bedroom 7, Master Hallway 4, Jaya Bathroom 3, Foyer 1), unchanged by design. 0 `exit_lights_still_on` signals |
| D2 quick-return restore | Not exercised live (12-18) | No re-entry within 10 min of a gated vacancy with mains on last night (0 restore rows; the 9 `light_turn_on` rows are night lights or normal entries). Proven in-suite (34 tests, drills); `sleep_gate_restores_today` on Automation Health counts it when it happens |

## Live validation (as written pre-deploy)

- **D1:** the next sleep-window vacancy of a `turn_off` room with a main light on logs `light_turn_off` in
  `ura_activity_log` at the `occupancy_exit` timestamp, and the light reads off (recorder).
- **D3:** `sensor.master_bathroom_lights_on` / `_switches_on` read non-zero while its lights are on (they read 0
  before the fix); no `still_on_after_retry` in normal exits.
- **D2:** organic (needs a re-entry within 10 min after a sleep-window vacancy with mains on); proven in-suite.
- **Clean boot:** no URA ERROR/Traceback after restart in Loki.
