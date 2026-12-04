# v5.108.47: read RestoreEntity stored state on HA 2026.11

Cards: RESTORE-STATE-HA2026-11-COMPAT-1

## What broke

HA 2026.11 removed `RestoreStateData.last_states`. It replaced it with
`last_states_by_entity_id`, `last_states_by_entity_registry_id` and a sync
`async_get_stored_state(entity_id)`. The test venv runs HA 2026.2.3, so the suite stayed green. Three URA sites read
the old attribute:

- **The v5.108.46 R1/R2 switch merge migration** (`switch.py`). It raised AttributeError inside its own try, so the
  retired Keep Charge switch was never removed from the registry. This was the one FAIL row in v5.108.46
  validation.
- **The HVAC per-zone AC kWh seed** (`__init__.py`). It got an empty dict, so every zone fell back to 0.8 kW, which
  the code itself calls the unsafe direction.
- **The v5.7.1 legacy migration** (`__init__.py`).

## What changed

- **NEW `restore_compat.get_stored_state(restore_data, entity_id)`.** It calls `async_get_stored_state` when it
  exists and falls back to `last_states.get` otherwise. All three sites use it.
- **The switch merge no longer rewrites HA's private StoredState.** If R1 was OFF, the migration sets the existing
  `R1R2_MERGE_FORCE_OFF_KEY` flag and then removes the registry entry. The merged switch pops the flag in
  `async_added_to_hass` and applies OFF through the normal restore path. If the EC isn't ready yet, that apply is
  deferred until it is.

## Reviews (Tier 2)

- A and B both returned SHIP. Records: `docs/reviews/code-review/v5.108.47_restore_state_compat_A.md`, `_B.md`.
- B's M1 asked for a test of the deferred force-off. It was added as
  `test_merged_switch_force_off_deferred_until_ec_ready`, and each of its 3 mutation drills went RED.
- The other 10 per-site drills were RED as well.
- Cycle files: 311 passed.

## Validated 2026-12-04 (restart 06:07 CST, HA 2026.11.3)

Restart held until the house left sleep and waking; house state was `guest` at 06:03.

| Check | Result | Evidence |
|---|---|---|
| Retired R1 switch removed | PASS | `core.entity_registry`: no active entry for unique_id `universal_room_automation_energy_prepeak_preserve`; `switch.ura_energy_coordinator_keep_charge_for_planned_refill` is in `deleted_entities` |
| HVAC per-zone seed | PASS | No `Zone-kWh seed UNRESOLVED` WARNING since container start (12:07:37Z). WARNING lines do reach the container log (the PERSON INIT DIAGNOSTIC warning appeared), so a failed seed would show. The old code warned for every zone. Live thresholds: back_hallway_2 0.8, entertainment_master_suite 1.0, upstairs_2 0.8 |
| Merged switch state | PASS (as expected) | Recorder: R1 and the merged switch were both `on` from 12-02 onward. The merged `switch.ura_energy_coordinator_size_overnight_grid_fill` restored `on`, which is correct under the either-off rule |
| No restore errors | PASS | No URA ERROR, Traceback or `merge migration failed` lines since restart |
| Summer Peak Export unchanged | PASS | `switch.ura_energy_coordinator_summer_peak_export` is `off`, as shipped |

Proven in-suite only:
- The forced-OFF path, because R1 was ON live so the path did not run (`test_merged_switch_force_off_deferred_until_ec_ready` plus the b2 merge tests).
- The `HVAC: seeded N` INFO line, because URA INFO is not in the container log at the current log level.
