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

## Live validation (prospective)

| Check | Expect |
|---|---|
| Boot | no URA ERROR or Traceback; no DTG warnings |
| Export | `switch.ura_energy_coordinator_summer_peak_export` unchanged; DTG not configured yet, so the reconciler reports `unconfigured` |
| Shortfall label | source string reads "Fill Safety Margin" (fires only on a real shortfall) |
