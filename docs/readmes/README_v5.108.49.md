# v5.108.49: energy-strategy arc close (export-schedule safety + cleanup)

Cards: EC-SUMMER-PEAK-EXPORT-ARBITRAGE-1

These close the gaps found by the post-ship audit (`docs/planning/AUDIT_ec_energy_strategy_supersession_and_consumers.md`)
and the B0 export test.

## What changed

- **Stray export schedule notice (G2).** When the Enphase Discharge-To-Grid switch reads ON while Summer Peak Export is
  OFF and URA did not arm it today, URA still never touches it. It now sends one medium notice per day, "Battery
  export schedule armed outside URA". On 12-04 a test schedule sat armed for 8 hours and nothing said so.
- **A write that errors but lands is not a failure (G3).** B0 showed the vendor integration answers HTTP 400 on writes
  that still take effect. After a raised write, URA re-reads the entity (switch exact, select exact, number within
  0.5, `DTG_LANDED_NUMBER_TOLERANCE`). If it already reads the requested value, the write counts as done. When HA's
  state lags (~3.5 min) and the ON is only confirmed on the next tick, URA now records that it armed the schedule
  today, so the stop and peak-end OFF still run (review B M1).
- **Shortfall notice** now names the right control: "raise Fill Safety Margin".
- **Removed dead code**: the `EnergyCoordinator.arbitrage_target` alias, `set_arbitrage_target`, and unused very-poor
  drain imports. Zero readers repo-wide. The strategy sensor's `arbitrage_target` attribute is untouched.

## Reviews (Tier 2)

A and B both returned SHIP. B's MEDIUM was fixed in-cycle. Record: `docs/reviews/code-review/v5.108.49_ec_arc_close.md`.
Targeted tests: 580 passed.

## Validated 2026-12-05 (restart 06:04 CST with v5.108.50, house state home_day)

| Check | Result | Evidence |
|---|---|---|
| Boot | PASS | Container log since 12:04:50Z: no URA ERROR or Traceback, no `DTG write ... failed` |
| DTG configured, feature off | PASS | The 11 `energy_dtg_*` entities were mapped live 12-05 01:53 (CM options save, measured 1-2 s reload, no stall). Strategy attrs `peak_export_reason=disabled`, `dtg_reason=not_planned`; DTG switch `off`; Summer Peak Export `off` |
| Shortfall label | PASS (in source) | Fires only on a real shortfall; string reads "Fill Safety Margin" |

Proven in-suite only: the G2 stray-armed notice (the switch was off at boot), the G3 raised-but-landed path, and the
lagged-confirmation `armed_day` adoption. The 12-05 17:03 B0 v3 run arms the DTG switch with the feature off, which
should produce one G2 notice live.

## B0 v3 and turn-on (2026-12-05 17:03–17:30)

**Result: PASS.**
- Export started within 100 s of arming.
- The limit stopped it.
- A mid-window OFF returned the battery to self-consumption within 56 s.
- The cloud schedule was verified disabled afterwards.

The DTG window was then set to 16:00–20:00 and Summer Peak Export switched ON. The live strategy shows `peak_export_reason=no_summer_peak_today`, the DTG switch is off, and it stays inert until summer.

See `PLANNING_ec_energy_strategy_revision.md` "B0 v3 results".
