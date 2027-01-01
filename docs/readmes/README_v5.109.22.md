# URA v5.109.22: no Away at wake-up in slept-in zones + no false battery-export alert

DRAFT written 2026-12-31, updated 2027-01-01, not deployed. Shipping waits for the operator's OK on HVAC-STALE-FAILSAFE-WAKE-AWAY-1.

Card: HVAC-STALE-FAILSAFE-WAKE-AWAY-1
Card: DTG-UNREACHABLE-FALSE-PAGE-1

## Bedrooms no longer switch to Away at wake-up (HVAC-STALE-FAILSAFE-WAKE-AWAY-1)

A zone that has read occupied for more than "Max Zone Occupied Time" (4 hours at both houses) with only one kind of
sensor agreeing is treated as a stuck sensor and set to Away. The check is skipped while the house is in Sleep, but its
clock kept running, so a zone people had slept in was already over the limit when the house woke.

Measured at Wigton (URA activity log, reason `stale_occupancy`, times CST):

- 12-29 06:00: Master Suite went from Sleep to Away and stayed there until 07:45. Back hallway + Entertainment went to
  Away for 10 minutes.
- 12-30 06:00: Back hallway + Entertainment went to Away for 20 minutes.
- Earlier cases: 12-23, 12-24 and 12-28.

Fix (`hvac_zones.py`): while the house is in Sleep, an occupied zone's clock is kept at the current time, so only hours
since wake-up count.

Trade-off: a sensor truly stuck overnight is released about 4 hours after wake-up instead of at about 06:00.

## No false "Battery export schedule not responding" alert (DTG-UNREACHABLE-FALSE-PAGE-1)

When the Enphase cloud drops for about 10 minutes the export switch cannot be read. URA counted that as "not off" and
sent a HIGH alert. All three alerts between 12-26 and 12-29 were false.

Fix (`energy_dtg.py`): the alert is held while the switch cannot be read, its last real reading was off, and URA has not
tried to turn it on since. It still goes out the same day if the switch comes back on and will not turn off. Switch
writes, retries and the "unhealthy today" flag do not change.

Known and not changed: a short morning cloud drop still cancels that afternoon's summer export (EC-DTG-WRITE-EPISODE-1).

## Tests and review

Full suite on the candidate branch with v5.109.21 merged in: 26,958 passed, 0 failed (2027-01-01). Two test files that
depended on run order were fixed first (test-only, reviewed). Review records: `docs/reviews/code-review/hvac_stale_failsafe_wake_away.md`
and `docs/reviews/code-review/dtg_unreachable_false_page.md`.

## Live acceptance (prospective)

1. Both houses run v5.109.22 with no URA ERROR or Traceback after the restart.
2. Wigton, the next three mornings: no `preset_change` row with reason `stale_occupancy` at the Sleep to Waking change.
   A zone may still go to Away for `vacant_past_grace`; that is a different, normal rule.
3. A zone that stays occupied past the limit after wake-up is still released (`stale_occupancy` more than 4 hours after
   Sleep ends). In-suite proof if none occurs.
4. The first cloud drop of 15 minutes or more sends no "Battery export schedule not responding" alert while the export
   switch reads off before and after.
