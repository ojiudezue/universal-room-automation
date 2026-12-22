# URA v5.109.8: settings saves no longer reset switches to their defaults

Card EC-SWITCH-RESTORE-ON-RELOAD-1. Plan: `docs/planning/PLANNING_cm_entity_restore_on_parent_reload.md`.

## Why
Saving certain Coordinator Manager settings (any energy key that rebuilds the coordinators) reloads the whole
integration entry. The coordinators are rebuilt with their constructor defaults while the CM switches and numbers
survive, so a switch shows the operator's value while its coordinator runs the default. When the CM entry next
reloads, HA saves whatever state was last written, which is often the default.

Live instance: at Wigton on 2026-12-21, the HVAC settings save at 19:01:35 flipped "EVSE TOU Management" from off to
ON and "Pre-cool before peak" from on to OFF. Under Wigton's flat rate, charge-by-rate ON would restart the charger
every time it was stopped. The switches were restored by hand.

## What
- After every parent setup that followed a parent unload, the CM entry is reloaded once (`cm_rebind.py`), so its
  entities rebind to the new coordinators and restore through their own paths. The reload is gated on the coordinators
  having started, the CM entry being loaded, and HA not stopping. Kill switch: `CM_REBIND_ON_PARENT_RELOAD_ENABLED`.
- At parent unload, URA snapshots the state of every CM switch / number / select / time that restores (sensors and
  binary sensors are excluded). At the start of the CM unload it writes the snapshot back, so the value HA saves is the
  one from before the reload, whatever a 30 s poll or a signal wrote in between.
- An operator change in the window (by entity, device, area, label or `all`) drops that entity from the snapshot.
- The snapshot is dropped when parent setup fails, and never used once older than `CM_REBIND_SNAPSHOT_MAX_AGE_S`
  (600 s). A stop inside the window re-asserts it before the restore-state dump. Entities still restoring at snapshot
  time fall back to the restore cache.
- Trip-wire: a rebind that does not complete by its deadline (keyed per schedule) counts a miss on the setup-duration
  sensor and pages NM once. Counters on the setup-duration sensor: parent setups after unload, rebinds scheduled /
  completed / skipped (by reason), misses.

Accepted residual: a coordinator signal that writes state during the CM unload's own platform yields can still land
after the re-assert (not measured; see plan).

## Review
Tier 2-DB: A (correctness), B (lifecycle/races), C (mutation, 34 sites), then fix-up 1 (snapshot-and-reassert replaced
the per-switch write hold after A and B both found the 30 s poll bypassed it), a framing-D re-review (HIGH: the
snapshot covered sensors; fixed in fix-up 2), and fix-up 2. Review record:
`docs/reviews/code-review/v5.109.8_cm_rebind_on_parent_reload.md`.

## Tests
`quality/tests/test_cm_rebind_on_parent_reload.py` (40): D0 exposure matrix over all 159 CM entities with a poll
injected in the window (0 mismatches; 39 lose their value with the kill switch off), the Wigton charge-by-rate case,
each gate and discharge, operator touch by entity and device, setup failure, staleness, stop in the window, back-to-back
parent reloads, sensors not re-asserted. 16 mutation drills by the builder plus an orchestrator drill on the scope filter,
each red on a named test.

## Live
- Madrone (house awake, stall monitor on): change and revert one energy construction key in CM options (or press the
  integration Reload) with a non-default EC switch set. After the reload the switch still shows the operator value, and
  the setup-duration sensor shows `rebinds_completed` +1 and `rebind_misses` 0.
- Wigton: `switch.ura_energy_coordinator_evse_tou_management` stays off and `energy_saver_pre_cool` stays on across a
  CM options save.
- No CM sensor shows a state change at the re-assert moment (recorder).

## Validated 2026-12-21 (restart 21:35 CST, both houses)

| Criterion | Result | Evidence |
|---|---|---|
| Installed and running | PASS | `update.universal_room_automation_update` install `v5.109.8` at both; manifest `v5.109.8`; core `RUNNING` after restart |
| Wigton energy switches survive restart | PASS | `switch.ura_energy_coordinator_evse_tou_management` off, `energy_saver_pre_cool` on, `smart_battery_fill` on (the values restored by hand after the 19:01 flip) |
| Rebind on a real parent reload | PASS (user-visible) | 2026-12-22 07:08 Wigton HVAC settings save (the exact 12-21 trigger) then the HVAC enable switch, then a restart: `evse_tou_management` stayed off, `energy_saver_pre_cool` and `smart_battery_fill` stayed on after each. The `cm_rebind` attribute on `sensor.ura_coordinator_manager_ura_setup_duration` is still empty, so these saves did not run the rebind path; the switches held anyway. The rebind path itself is still unexercised organically. |
| Full suite | as-expected | Name-diff vs develop 1a87a5bb4: 47 NEW / 32 GONE, all 47 pass in isolation and the 8 files pass together (244); the two rebind tests passed in a re-run (40/40). `test_crossing_vision_shadow.py` errored after timeouts only in a slow re-run (not in baseline or first branch run): carded as a test-hang item. |
