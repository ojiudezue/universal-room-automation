# Review record: NIGHT-LIGHT-QUIET-HOURS-1 (Tier 2)

Plan: `docs/planning/PLANNING_night_light_quiet_hours.md` (one adversarial plan review, REVISE -> fixed; record in plan §10).
Branch `feat/night-light-quiet-hours`: build 81f9c698e, LOW fix-up 27bc94cfa, base 9c89f72b8 (tag `pre-review-nlq`).
Builder drills: 16 sites RED on the build, 5 more on the fix-up (all restored, clean status).

## Code review A (correctness + edge cases): SHIP

| ID | Sev | Finding | Bug class | Fixed |
|---|---|---|---|---|
| A-L1 | LOW | Decision log said "Turned on N night light(s)" when quiet suppressed them | Display text that lies | Yes (27bc94cfa): reports dispatched count + "held off by night-light quiet" |
| A-L2 | LOW | Counter inflated by reconciler calls | Number reads like events but counts calls | Yes: canonical events only, once per event |
| A-L3 | LOW | Scene content containing the night light still lights it | #53 accepted residual | Accepted (plan §10 row 10); Kitchen Hallway Garage has no scenes (live config read 12-19) |
| A-L4 | LOW | away/arriving after wake re-armed quiet until the 10 h cap | Stateless gate re-arms after the ending event | Yes: away/arriving added to wake states |

## Code review B (async / lifecycle / races / cross-path): SHIP

| ID | Sev | Finding | Bug class | Fixed |
|---|---|---|---|---|
| B-M1 | MED | Same as A-L3 (scene content) | #53 accepted residual | Accepted; live check done (no scenes in that room) |
| B-L1 | LOW | Same as A-L2 (counter) | #63 near-miss | Yes |
| B-L2 | LOW | Re-sleep inside the window re-enters quiet | Not a bug | Documented in a code comment |

Cleared by B: canonical path and reconciler use one stateless predicate (no flapping); OFF never filtered (v5.108.60 exit verify / trip-wire unaffected); no blocking I/O; live options changes take effect; rooms without the setting pay ~nothing.

## Summary

| Severity | Found | Fixed | Accepted |
|---|---|---|---|
| CRITICAL | 0 | 0 | 0 |
| HIGH | 0 | 0 | 0 |
| MEDIUM | 1 (dup of a LOW) | 0 | 1 |
| LOW | 6 (3 unique fixes) | 3 | 1 |

Live note for the operator: Kitchen Hallway Garage's only light is configured as BOTH its main light and its night light, so during quiet (01:00 to wake) URA turns nothing on there; a manual switch-on still works.
QUALITY_CONTEXT candidate: none new; A-L4 is an instance of "a stateless gate must name every state that ends it".
