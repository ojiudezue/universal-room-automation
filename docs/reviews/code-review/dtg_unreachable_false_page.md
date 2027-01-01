# Review: DTG-UNREACHABLE-FALSE-PAGE-1 (2026-12-30, not deployed)

Branch `fix/dtg-unreachable-false-page` (804f2b478, 66c4b9594). Tier 1, reviewed with two passes plus a check of the fix-up.

**Change.** The HIGH page "Battery export schedule not responding" is held while the switch cannot be read, its last
real reading was off, and URA did not arm it today. Switch writes, the retry count, the unhealthy-today latch and
`healthy()` do not change. If the switch comes back on and OFF does not land, the page goes out the same day.

| # | Severity | Finding | Bug class | Status |
|---|---|---|---|---|
| A1 | MEDIUM | An ON write that raised but landed leaves the old OFF reading, so a drop right after it held a real page | #7 stale data source | Fixed: an ON attempt clears the remembered reading (test covers same day and past midnight) |
| A2 | LOW | The timeout path pages without the hold | n/a | Left as before the change; never seen live |
| B1 | LOW | A switch armed outside URA during an outage is announced only once it can be read again | n/a | Accepted: nothing can be read or written until then |
| B2 | LOW | Reviewer: a switch deleted from the registry is held forever | n/a | Not a defect: `_eid` returns None, so the reconciler reports `unconfigured`, before and after |
| B3 | LOW | `observed is None` can never change the result | n/a | Kept as a written guard |

Found 5: fixed 1, accepted or unchanged 4. Fix-up review: SHIP.

**Mutation drills (all red when removed):** `not want_on`, `_last_read is False`, `armed_day != today`, the alert-day
reset, the ON-attempt clear.

**Suite.** Candidate = develop + this branch + `feat/hvac-stale-failsafe-wake` + the test-order fixes: 26,888 passed,
0 failed. Two earlier runs of the candidate had order-dependent failures (11, then 1) that also reproduce without
this change; fixed separately on `fix/overnight-1230-order-victims`.

**Not covered.** After three unreadable ticks the leg is still marked unhealthy for the rest of the day. In summer a
short morning cloud drop would therefore cancel that afternoon's export. Recorded on EC-DTG-WRITE-EPISODE-1.
