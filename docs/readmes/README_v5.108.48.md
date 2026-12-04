# v5.108.48: restore-state hotfix follow-up (review LOWs)

Cards: RESTORE-STATE-HA2026-11-COMPAT-1

These are the three LOW findings from the overnight 12-04 reviews of the v5.108.47 hotfix. Both reviews (A correctness,
B lifecycle) returned SHIP with no CRITICAL, HIGH or MEDIUM findings. The fixes were made on branch
`fix/restore-state-ha2026-11-lows` @2229763f6 and did not make the v5.108.47 cut.

- **CM unload clears `R1R2_MERGE_FORCE_OFF_KEY`.** A flag the merged switch never consumed can no longer force OFF a
  switch the operator later turned ON. New test: `test_r1r2_merge_flag_cm_unload_discharge.py`; it goes RED under
  mutation.
- **INFO log when R1's saved state has expired or was never saved**, so the merge applied no either-off carry.
- **The HA 2026.11 test fake now shares the registry map that `async_remove` mutates.** Moving the read after
  `async_remove` turns 3 tests RED.

Cycle files: 313 passed.

## Validated 2026-12-04 (restart 06:15 CST, house state guest)

| Check | Result | Evidence |
|---|---|---|
| Boot clean | PASS | Container log since 12:15:28Z has no URA ERROR or Traceback, no `Zone-kWh seed UNRESOLVED` and no `merge migration failed` |
| Merged switch | PASS | `switch.ura_energy_coordinator_size_overnight_grid_fill` is `on` |
| Summer Peak Export | PASS | `switch.ura_energy_coordinator_summer_peak_export` is `off` (unchanged) |

Proven in-suite only: the flag discharge and the expired-state log. In this house R1 is already removed, so the
migration returns early and neither path runs.
