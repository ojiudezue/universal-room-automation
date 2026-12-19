# Review record: BED-SENSOR-P22-STILL-HOLDER-1 (Tier 2-DB)

Plan: `docs/planning/PLANNING_bed_sensor_p22_still_holder.md` (one adversarial plan review, REVISE with HIGH-1 on the cap clock reset -> fixed; record in plan §12).
Operator: "Just the bed sensor. Narrow is good. Make it can't be stuck on forever though"; cap "12 hours"; grace "Yes" to "4 more hours after the house wakes, never more than 12 hours total".
Branch `fix/bed-sensor-p22-still-holder`: build c87e3ad22, fix-up 89b4466e6, base 0e6306db4 (tag `pre-review-bed`). Builder drills: 33 + 17 sites RED.

## Review A (local correctness + goal fidelity): SHIP
| ID | Sev | Finding | Bug class | Fixed |
|---|---|---|---|---|
| A-L1 | LOW | MEDIUM `continuous` page plus HIGH `p22_bed_cap` page for one cap event, daily | Duplicate notification | Yes: capped bed sends only HIGH |
| A-L2 | LOW | `_p22_bed_start` not reset in the except path (log hours only) | Stale per-tick value | Yes |
Invariants INV-BED-SLEEP / INV-BED-CAP / INV-BED-NARROW: PASS. All 6 builder deviations judged acceptable.

## Review B (persistence / restart / cross-consumer + live replay): SHIP
| ID | Sev | Finding | Bug class | Fixed |
|---|---|---|---|---|
| B-M1 | MED | Duty-cycle promotion could vacate a bed room with a motion corroborator during the post-sleep grace (latent: Master Bedroom has no motion sensor) | #53 sibling path; config-dependent proof | Yes: exempt inputs never duty-cycle promoted, with a test and control |
| B-L1 | LOW | Restored cap clock has no staleness bound (errs toward excluding) | Restart staleness | NOT taken: dropping over-age clocks would re-arm 12 h per restart and break INV-BED-CAP; comment added |
| B-L2 | LOW | First boot after deploy starts the cap clock fresh (once) | Upgrade path | Accepted; residual in plan §10 |
| B-L3 | LOW | Merged config rebuilt per input per tick | Per-tick cost | Yes: once per tick |
Live replay (recorder, 8 days, 30 s ticks, Master Bedroom inputs): old rule excluded bed_right_slow 12-16 00:49-02:45, 12-17 01:46-05:50, 12-18 00:32-02:44; new rule: none. Radars (Screek, Inovelli, ZX) identical. 8 unavailable episodes per bed sensor confirm the off-only cap clock is needed.

## Review C (per-site source mutation, 67 drills): SHIP with follow-ups
Everything load-bearing for "never stuck forever" and narrowness RED. GREEN gaps, all closed in 89b4466e6 with drills RED:
M1 persist quantum (write-flood guard) untested; M2 unresolved-class keeps clock + override on an unregistered entity (override bug NOT real, now tested); M3 upgrade path without cap clock; M4 clock prune; M5 coordinator page latch; M6 outer fail-closed; M7 future-dated hold stamp; M8 page hours; M9 kill switch at equality; M10 stale capped re-page.

## Summary
| Severity | Found | Fixed | Accepted / not taken |
|---|---|---|---|
| CRITICAL | 0 | 0 | 0 |
| HIGH | 0 (1 at plan review, fixed in plan) | - | - |
| MEDIUM | 7 (B-M1, C M1-M6) | 7 | 0 |
| LOW | 9 | 6 | 3 (B-L1 deliberately not taken, B-L2 accepted, C equivalence notes) |

Recurring classes: #53 sibling path (B-M1), hollow or missing test anchor (#62; C M1/M5), restart staleness (B-L1).
QUALITY_CONTEXT candidate: "A cap or bound clock must be reset only by the event that ends the condition (a real off), never by unavailable / restart; dropping 'stale' restored bound clocks re-arms the bound."
