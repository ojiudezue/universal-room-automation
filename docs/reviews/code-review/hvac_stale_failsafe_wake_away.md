# HVAC-STALE-FAILSAFE-WAKE-AWAY-1: code review (2026-12-29, unshipped)

Branch `feat/hvac-stale-failsafe-wake`, baseline tag `pre-review-hvac-stale-failsafe-wake`. Three framing-disjoint reviews.

| Review | Verdict | Findings |
|---|---|---|
| A correctness | SHIP | 2 LOW: stale line reference in the state-of-play doc (fixed); frozen fixtures keep the old meaning (noted in plan) |
| B lifecycle, restart | SHIP | 2 LOW: optimizer 12 h advisory now counts from wake-up; hours attribute reads about 0 overnight (both noted in plan) |
| C mutation, 21 drills | SHIP | 1 MEDIUM: golden normaliser accepted any clock value after a sleep pass (fixed). 1 LOW: `continuous_occupied_hours` display value has no assertion (deferred, display only) |

| Severity | Found | Fixed | Noted or deferred |
|---|---|---|---|
| CRITICAL / HIGH | 0 | 0 | 0 |
| MEDIUM | 1 | 1 | 0 |
| LOW | 5 | 1 | 4 |

Bug classes: test authority (1), consumer meaning change #63 (1), doc and display (4). No new class for QUALITY_CONTEXT.md.

## Checks

- Full suite at b460f9b1f: 26,891 passed, 117 skipped, 2 xfailed, 0 failed (246 s). The MEDIUM fix after it changed one
  test file only; that file and the new test file then passed (69).
- After the fix, golden tests alone go RED for: pin also in waking, pin only when the clock is older than 3 h 50, pin removed.

## Not covered

- Reviewers A and B did not read the full HVAC state-of-play doc, so its section 10 corrections ledger was not checked by
  them. Reviewer C reports reading it in full and finding no contradiction with the code.
- No live check: this has not been deployed. README and version still to be written at ship time.
