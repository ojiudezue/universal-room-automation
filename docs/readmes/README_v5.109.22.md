# URA v5.109.22: faces count family only while their phone says home; no Away at wake-up in slept-in zones; no false battery-export alert

Operator OK 2027-01-01 for all three: face-trust deploy with 2 km; wake-up fix ships to Madrone now and to Wigton after it wakes (an exception to the Wigton freeze for this fix).

Card: HVAC-STALE-FAILSAFE-WAKE-AWAY-1
Card: DTG-UNREACHABLE-FALSE-PAGE-1
Card: FRIGATE-FACE-MISLABEL-OJI-1

## A face counts as family only while that person's phone says home (FRIGATE-FACE-MISLABEL-OJI-1)

Frigate named strangers as family at 86-100% confidence (12-22 to 12-27). URA's only guard dropped a face when the
person's status was exactly `not_home`. iCloud3 parks a phone that sits still in a "stationary zone" (Oji read
`StatZon1/2/3` for 157 of 184 hours away), so a false "Oji" face still counted him inside. On 12-23 a pool-service
visit switched Madrone from Away to Home for 30 minutes (audit `docs/planning/AUDIT_face_label_trust_consumers_2026_12_31.md`,
`docs/planning/AUDIT_icloud3_stationary_zone_presence_2027_01_01.md`).

Fix (plan `docs/planning/PLANNING_face_trust_home_rule_and_zone_edges.md`): one rule on the existing trust reader
(`person_state_for_trust`, GPS + own-BLE overrule): a face counts only while that reading is exactly `home`. Missing,
unknown, unavailable, `not_home`, any named zone, or a BLE-overruled home all refuse the face. Applied at:
- census face latch and the person-sighting hint (`camera_census.py`);
- interior body cancel, which also no longer double-subtracts a resident BLE already removed from that area;
- egress identity at door crossings (`transit_validator.py`), which the perimeter egress mute inherits;
- perimeter known-person de-escalation (three branches) and the "Identified: X" name (`perimeter_alert.py`).
Known face guests without a `person.*` keep today's behaviour. A read error refuses the face for a resident.
`is_face_leg_person_vetoed` (no production caller) deleted.

Presence edges: a named zone now counts as away at the garage departure hold, the garage home edge, the security
expected-arrival edge, the geofence leave and residency (`arrival_edges.py` helpers). `unknown`/`unavailable` never
make an edge.

Security: entering any zone used to create a 30-minute expected arrival, and any expected arrival sanctions every door
entry (`security.py` `check_entry`). A phone sitting still abroad therefore opened a 30-minute blind spot whenever the
house was armed. Now only a phone fix within `SECURITY_APPROACH_ZONE_MAX_KM` (2 km, rung 1, 0 = off) of home creates it.

Knobs (rung 1): `FACE_TRUST_REQUIRES_HOME = True` (False = previous behaviour at the face sites),
`SECURITY_APPROACH_ZONE_MAX_KM = 2.0`.

Costs, accepted: a resident physically home whose phone reads unknown/zone/missing no longer cancels their own interior
body, so `unidentified_count` can read 1 high until the phone reads home (blocks AWAY, delays leaving GUEST; no HVAC or
security reader). Departure identity is checked when the crossing resolves, so a BLE-leads flip to away inside that
window drops the name.

Reviews: plan review FIX-THE-PLAN (3H/7M/3L, all folded); build reviews A SHIP (1 MEDIUM, 3 LOW), B SHIP (4 LOW),
C FIX-REQUIRED (2 untested safety paths, 2 LOW); all fixed in `380cd11ff` with RED drills. Orchestrator mutation of
the home predicate back to the old test: 9 failed. Record: `docs/reviews/code-review/v5.109.22_face_trust_home_rule.md`.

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

Face trust: (5) sensor `face_dropped_by_reason` / `body_cancel_refused_by_reason` attributes present on the persons-in-house sensor; (6) no house-state flip from a face while everyone reads away/zone; (7) `security.py` logs no "Geofence proximity" expected arrival for a zone more than 2 km away.


1. Both houses run v5.109.22 with no URA ERROR or Traceback after the restart.
2. Wigton, the next three mornings: no `preset_change` row with reason `stale_occupancy` at the Sleep to Waking change.
   A zone may still go to Away for `vacant_past_grace`; that is a different, normal rule.
3. A zone that stays occupied past the limit after wake-up is still released (`stale_occupancy` more than 4 hours after
   Sleep ends). In-suite proof if none occurs.
4. The first cloud drop of 15 minutes or more sends no "Battery export schedule not responding" alert while the export
   switch reads off before and after.

## Validated 2027-01-01 (Madrone, restart 04:54 CST, house away)

| Criterion | Result | Evidence |
|---|---|---|
| Installed + config valid | PASS | manifest v5.109.22; const.py has SECURITY_APPROACH_ZONE_MAX_KM; check_config valid |
| No URA ERROR/Traceback after restart | PASS | supervisor core log scan 04:57: no universal_room_automation error or traceback |
| (5) face-trust counters published | PASS | sensor.universal_room_automation_persons_in_house = 0, face_dropped_by_reason {}, body_cancel_refused_by_reason {} |
| House state unchanged by restart | PASS | sensor.ura_coordinator_manager_house_state = away before and after |
| (6) no face-driven flip while all away/zone | PENDING | needs a false family face while away; in-suite: test_census_face_zone_dropped, test_d105_*_requires_home |
| (7) no expected arrival from a zone > 2 km | PENDING | next StatZon entry; in-suite: test_statzone_abroad_no_expected_arrival, test_armed_away_entry_alerts_after_statzone_entry |
| 1-4 Wigton wake-up / DTG | PENDING | Wigton install after the house wakes (operator OK 01-01); first 3 mornings read activity log for stale_occupancy at Sleep->Waking |
| Wigton install | PASS | 2027-01-02 08:27 CST, house awake (home_day since 06:06). Marketplace install v5.109.22 (manifest reads v5.109.22), check_config valid, restart. After restart: 3,978 states, house_state home_day, all 3 ecobees heat_cool at their bands (72/77, 71/76, 68/78), no URA errors in the core log. Wake-up criterion still reads on the mornings of 01-03..01-05. |
