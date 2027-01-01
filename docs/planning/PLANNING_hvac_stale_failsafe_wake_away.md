# PLANNING — HVAC stale-occupancy failsafe sends slept-in zones to Away at wake-up

Card: HVAC-STALE-FAILSAFE-WAKE-AWAY-1. Tier 2-DB (three framing-disjoint reviews). No version in this name.

Status: Rev 2, 2026-12-29. One adversarial plan review done (verdict FIX-PLAN-FIRST; design confirmed); H1, M1-M5 and L1-L3 are folded in below. Ready to build in an attended session.

`docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` was read in full before this plan was written (806 lines). No §10 claim is re-asserted. Paths below are `custom_components/universal_room_automation/domain_coordinators/` unless stated. Line numbers are on the worktree `suite-order-1229` (develop, 2026-12-29).

## 0. Problem and the design chosen

D6, the zone stale-occupancy failsafe (`hvac.py` 3225-3326), forces a zone to Away when the zone has read HVAC-occupied for longer than knob `max_occupancy_hours` (`self._max_occupancy_hours`, `hvac.py:862`; 4 h at both houses, default 8, `hvac_const.py:428`) and fewer than `min(2, possible)` presence sources confirm it (`presence.check_zone_occupancy_confidence`). The check is skipped while `self._house_state == "sleep"` (`hvac.py:3239`). The clock it reads, `zone.continuous_occupied_since`, is written by the producer in `hvac_zones.py:1412-1430` with no house-state condition, so it keeps running all night. On the first tick after Sleep ends (house `waking`, about 06:00) a zone people slept in is already 8+ h old and, with weak corroboration (still sleepers give the presence sources little to see), goes to Away.

**Chosen design: pin the clock while the house is in Sleep.** In the producer, on every pass where the zone is HVAC-occupied and `house_state == "sleep"`, set `continuous_occupied_since = now`. When Sleep ends, the clock is at most one pass old, so D6 measures only occupancy since wake-up. Everything else (reset on empty, transient guard, restore, D6 logic, sleep skip) is unchanged.

### Why this and not "restart the clock when Sleep ends" (the card's smallest version)

Both give the same answer in the normal case. They differ on the edges:

| Case | Reset at sleep exit (in `_handle_house_state_changed`) | Pin during sleep (producer) |
|---|---|---|
| Normal 06:00 sleep -> waking | Works if the reset runs before the cycle the handler schedules (it does: handler is sync, cycle is a task created after) | Works; last sleep pass set the clock <= 5 min ago |
| Restart during the night, boot after 06:00 in `waking` | FAILS: boot seeds `_house_state` straight from the manager (`hvac.py:1678`), the handler never sees the sleep exit, the restored clock is 8+ h old -> Away on the first tick | Works: the persisted clock is the last sleep pass (snapshot every 5 cycles ~25 min, `hvac.py:2646-2650`, plus shutdown save) + downtime |
| Restart during Sleep | Works | Works (boot pass sees `sleep`, pins) |
| sleep -> home_day with no waking | Works (any exit from sleep) | Works (any non-sleep state stops pinning) |
| Second writer of the clock | A new write site in hvac.py, away from the producer | Stays in the one producer block that already owns the clock |

The handler-reset version also needs its own "was it sleep" bookkeeping that boot skips. Pinning needs none. Same benefit, fewer paths, so pinning wins on the margin.

**Rejected: "do not accumulate during sleep" as a pause (subtract the sleep span, keep the evening part).** It needs a second persisted field (accumulated seconds) and keeps the pre-sleep evening hours, which would fire D6 sooner after wake-up for a zone that was occupied from 20:00. The failsafe exists to catch a sensor stuck for hours with no real person; a pause buys nothing a pin does not, at the cost of new persisted state. Parked; revival trigger: a measured stuck sensor that started in the evening and was missed for more than the limit after wake-up.

## 1. Institutional context verified

Greps run (worktree, 2026-12-29):

- `grep -rn -e continuous_occupied_since -e stale_occupancy -e max_occupied -e MAX_ZONE_OCCUPIED -e runtime_exceeded custom_components/universal_room_automation` — results summarised in §3.
- `grep -n "self._house_state = \|_max_occupancy_hours" hvac.py` -> writers `:1678` (boot seed), `:5448` (handler); knob reads `:862`, `:3242`, `:3267`, `:3292`, `:3307`.
- `grep -n "update_room_conditions(" domain_coordinators/*.py` -> callers `hvac.py:1685` (boot), `:2462` (tick), `:6334` (fast run); all pass `house_state=self._house_state`.
- `grep -n "CONF_HVAC_MAX_OCCUPANCY_HOURS\|DEFAULT_MAX_OCCUPANCY_HOURS"` -> `hvac_const.py:344`, `:428`; Number entity `number.py:900-960` (`number.ura_hvac_coordinator_max_occupancy_hours`).
- `grep -rn zone_stale_occupancy` -> only `hvac.py:3303` emits it (const/excursion hits are comments).
- Test files: `quality/tests/test_d6_confidence_check.py` (existing D6 coverage).

Per piece:

| Piece | Verdict |
|---|---|
| Clock `ZoneState.continuous_occupied_since` | REUSED `hvac_zones.py:310` |
| Pin write | NEW one `if` inside the existing producer block `hvac_zones.py:1412-1416`; no new field |
| House state input | REUSED `update_room_conditions(house_state=...)` `hvac_zones.py:1066` (already threaded by all three callers) |
| Knob | REUSED `max_occupancy_hours`; no new knob |
| Sleep skip in D6 | REUSED `hvac.py:3239`, kept as defence in depth |
| Trip-wire | REUSED `fire_stuck_signal(kind="zone_stale_occupancy")` `hvac.py:3301`; no new producer |

Docs read: HVAC STATE OF PLAY (full; §3.2 D6 bypass row, §9.4, §9c note "whether D6 then forces away against Override Occupied is UNVERIFIED" — untouched here). Card text in `docs/planning/kanban.data.yaml` (finding 2026-12-28). Code read: `hvac.py` 3040-3060, 3200-3330, 5432-5480, 1665-1690, 2440-2470, 2640-2710, 6330-6340; `hvac_zones.py` 1395-1435, 1595-1625, 1655-1675; `optimization.py` 3740-3790.

Not read (time): `presence.check_zone_occupancy_confidence` internals (unchanged by this plan). Sleep hysteresis was checked in the plan review (see §4, Sleep flap).

## 2. Falsifiable invariant

**INV-WAKE:** For any zone and any reachable sequence (including restart at any moment), D6 can force Away on a tick T with house state != `sleep` only if the zone has been HVAC-occupied continuously for more than `max_occupancy_hours` measured from the later of (a) the start of that occupancy and (b) the last producer pass in house state `sleep` on which the zone was HVAC-occupied (after a restart, the last persisted such pass plus downtime). A zone that is empty but transient-blocked keeps the clock of its last occupied Sleep pass; D6 also needs the zone to read occupied, so nothing fires.

Break it by: any path where the clock is older than the last sleep pass at a non-sleep D6 tick. Repro to try: restart with a pre-pin persisted snapshot; a producer pass that skips the zone (`zone_ids` filter on fast runs); a pass where the zone is unoccupied but transient-blocked during sleep.

Companion **INV-STUCK:** outside Sleep, a sensor stuck `on` with no corroboration still forces Away within `max_occupancy_hours` + one tick of the last sleep pass (the failsafe is delayed, never disabled, except by Sleep itself).

## 3. Producer and consumer table

Producer: `hvac_zones.py:1412-1430`, inside `update_room_conditions`, per zone pass. Set to `now` when HVAC-occupied and None; reset to None when HVAC-empty unless transient-blocked (C3). Health: depends on `any_room_hvac_occupied`, which rides room `occupied` with the P22 stuck rule (STATE OF PLAY 2026-11-15 entry). After this plan: also set to `now` when HVAC-occupied and `house_state == "sleep"`.

| Writer / reader | Site | Kind | Effect of the change |
|---|---|---|---|
| W1 producer set/reset | `hvac_zones.py:1415-1416`, `:1429-1430` | writer | gains the sleep pin |
| W2 D6 confirm reset | `hvac.py:3263` (`= now` when corroborated) | writer | unchanged; never reached in sleep |
| W3 restore | `hvac_zones.py:1666-1670` | writer | unchanged |
| R1 D6 check | `hvac.py:3238-3242` | trust decision | the fix target; sleep skip kept |
| R2 zone status attr `continuous_occupied_hours` + `continuous_occupied_since` | `hvac_zones.py:1600-1608`, `:1622` | display | reads ~0 h all night instead of the overnight span. Meaning changes: "occupied since the later of entry or last Sleep pass". Document in the attr comment |
| R3 snapshot persist | `hvac_zones.py:1622` (`get_state_snapshot`), saved `hvac.py:2650` / shutdown | persistence | carries the pinned value |
| R4 optimizer vacancy advisory (>12 h, sweep not done) | `optimization.py:3743-3790` | advisory finding (low) | can no longer count overnight hours; a sensor stuck since evening reaches 12 h about 12 h after wake-up instead of mid-morning. Accepted: D6 already forces Away at 4 h after wake |
| R5 frontend | `dashboard-v3/src/components/tabs/HVAC.tsx:110`, `Zones.tsx:58` (and the archived `ZoneCard.tsx`) read `continuous_occupied_hours` | display | same as R2 |
| R6 golden replay | `quality/tests/_hvac_ev_shadow_replay.py:139` saves the clock per zone per pass into `quality/tests/golden/hvac_evidence_shadow_inv.json`; the replay has 16 `sleep` passes | test oracle | WILL go red. See D1b: do not re-capture it wholesale |
| R7 offline tools and fixtures | `quality/tools/ledger_golden_replay.py:618` with `quality/fixtures/ledger_golden/P18.json`; `scripts/ura_v9/tests/fixtures/madrone_inputs.json`; `test_hvac_fast_occupancy_response.py:578-584` | offline | meaning changes as R2; the builder checks each still passes |
| Emitter `stale_occupancy` reason + `zone_stale_occupancy` stuck NM | `hvac.py:3277`, `:3301`, reason ladder `:3906-3907` | action + alert | only reachable through R1; no other site sets `stale_occupancy` |

Fire check (from the card's measured evidence, URA activity log): Madrone 11-27..12-20 18 `stale_occupancy` rows, 9 at exactly 06:00 sleep -> away; Wigton 12-23, 12-24, 12-28 all at 06:00:4x in `waking`. The producer fires; the defect is when. Ground truth for who was in the zone is not recorded and is not claimed.

Forward trace: D6 -> `effective_preset = "away"` -> S1 preset write (`preset_change` reason `stale_occupancy`) + `_maybe_run_vacancy_sweep` + stuck NM. All three are downstream of R1 only.

## 4. Ordering and edge cases (resolved from code)

- **Same-tick ordering.** Every D6 evaluation is preceded in the same cycle by `update_room_conditions` with the same `self._house_state` (`hvac.py:2462` tick, `:6334` fast run). On the sleep -> waking tick the producer no longer pins and the clock is the previous sleep pass (<= 5 min, or <= one fast run). No path evaluates D6 with a clock the producer has not seen this cycle except a fast run whose `zone_ids` excludes the zone, which also excludes it from S1 (`zone_filter`).
- **Handler vs cycle.** `_handle_house_state_changed` (`hvac.py:5432-5480`) sets `_house_state` then creates the cycle task; nothing to order because the pin needs no handler code.
- **Restart during sleep:** boot pass (`hvac.py:1685`) sees `sleep`, pins. If the presence wait times out, `_house_state` is `""` (`hvac.py:763`, `:1663-1667`): that pass does not pin and D6 can run, but the restored clock is only the snapshot lag plus downtime old, so it is safe unless downtime exceeds the limit (pre-existing). **Restart at/after 06:00:** clock is the last persisted sleep pass (<= ~25 min snapshot lag + shutdown save) + downtime. A downtime longer than the limit across the wake-up can still fire D6 on boot; pre-existing class, stated, not fixed.
- **First deploy:** the first boot after install restores an un-pinned snapshot. If HA restarts into `waking` with that snapshot, one more wake-Away is possible. Deploy during the day, not 05:00-07:00.
- **Leaving Sleep without waking:** the state machine allows only sleep -> waking and sleep -> away (`house_state.py:108-111`); sleep -> home_day needs an operator override. The pin stops on any non-sleep state, so all three behave the same.
- **Sleep flap:** checked in the plan review. Inferred Sleep is proposed only in sleep hours (`presence.py:1467`), is entered only from home_night (`house_state.py`, `VALID_TRANSITIONS`), and holds for at least 600 s (`:135`). It cannot occur in the daytime except by operator override, and then the failsafe is off for as long as the override holds. The latest natural Sleep end is sleep_end + 3 h (`presence.py:203-208`), so the latest natural release of a stuck sensor is about 09:00 plus the limit.
- **Daytime nap in Sleep:** clock restarts at the end of the nap; D6 fires at most the limit later. Same cost as the morning.
- **Evening case:** clock started 20:00, Sleep 22:30, the old code fired D6 at 00:00 only if not yet Sleep (skip); now the pin overwrites the evening start at 22:30, and the clock starts again at wake-up. The evening hours before Sleep are dropped.
- **Transient-blocked zone in sleep:** the pin is inside the HVAC-occupied branch only; the transient guard on the reset branch is unchanged.
- **Truly stuck sensor:** release moves from the later of (first non-Sleep tick, start + limit) to wake-up + limit (+ one tick). **Cost: at most `max_occupancy_hours` (4 h live) more conditioning of an empty zone per night the sensor stays stuck.** The room-level P22 rule (an input `on` for 4 h is dropped, state-of-play §9.3) should already exclude some of these before wake-up; how many was not measured. The stuck-signal NM still fires, up to the limit later.

## 5. Deliverables

### D1: Pin the clock during Sleep (producer)
In `hvac_zones.py` row 2c, when `zone.any_room_hvac_occupied` is True and `house_state == "sleep"`, set `zone.continuous_occupied_since = now` (instead of only when None). Use the same `now` the block uses. Compare against the literal `"sleep"` exactly as D6 does (`hvac.py:3239`); do not widen to `waking`. Update the inline comment and the `continuous_occupied_hours` attr comment with the new meaning.

Acceptance:
- **Verify:** a zone HVAC-occupied from 22:00, house `sleep` 22:30-06:00, sensor still `on`, 0 confirming sources: no `stale_occupancy` row at 06:00-06:05; `stale_occupancy` at 10:00 +- one tick (limit 4).
- **Verify (discriminating):** under the old code the same fixture emits Away at the first `waking` tick. Under the "handler reset" alternative the restart variant below still emits Away. Only the pin passes both.
- **Test:** `test_hvac_stale_failsafe_wake.py::test_wake_does_not_force_away_after_sleep`, `::test_stuck_sensor_released_limit_after_wake`, `::test_restart_into_waking_uses_last_sleep_pin` (snapshot saved during sleep, boot seeded `waking`), `::test_sleep_exit_to_away_and_forced_home_day`, `::test_repeated_sleep_then_day_still_fires_after_limit`, `::test_evening_clock_replaced_by_sleep_pin`, `::test_non_sleep_byte_identical` (clock value per pass equal to pre-change for home_day/evening/night/away/guest/waking sequences), `::test_fast_run_in_sleep_pins_only_its_zone`. `::test_unoccupied_sleep_zone_stays_none`, `::test_d6_sleep_skip_kept`. The waking test holds `waking` for at least 3 passes and asserts the clock on each equals the last Sleep pass's `now` exactly (a one-tick window would hide drill 2). Tests drive the real `ZoneManager.update_room_conditions` and the real D6 block in `HVACCoordinator._apply_house_state_presets`, using the harness in `test_paused_room_gates.py` / `test_hvac_zone_sweep_cleanup.py:303`. `test_d6_confidence_check.py` stays green but is NOT coverage: it re-implements the D6 block locally (`:335-349`).
- **Live:** next morning at each house, `ura_activity_log` has no `preset_change` reason `stale_occupancy` between 05:55 and 06:30; `sensor.ura_hvac_coordinator_zone_N_status` attr `continuous_occupied_since` at 05:50 is within 5 min of now for any occupied zone. Discriminator over 7 days: Madrone had 9/18 rows at 06:00; expect 0 at 06:00 and any remaining rows spread through the day.

### D1b: Golden replay delta (R6)
Do not re-capture `hvac_evidence_shadow_inv.json` wholesale; it was captured on pre-build source and that is its authority. Add a reviewed delta check instead.

Acceptance:
- **Test:** every changed field is `continuous_occupied_since`; every other field is byte-identical. A changed pass is either in `sleep`, or follows a `sleep` segment with the zone's clock not yet reset or re-stamped since (the pinned value carries forward while the zone stays occupied, so it is not only the first pass after Sleep).
- **Test:** passes before the first `sleep` segment are identical.

### D2: State-of-play doc update (same commit)
New dated header entry in `HVAC_ARCHITECTURE_STATE_OF_PLAY.md`, and the §3.2 "Readers that BYPASS the gate" row amended: the clock is pinned in `sleep`; display meaning of `continuous_occupied_hours`; the R4 optimizer advisory consequence; stuck-sensor cost.

## 6. Per-site mutation drills (framing C)

1. Delete the new sleep pin -> `test_wake_does_not_force_away_after_sleep` and `test_restart_into_waking_uses_last_sleep_pin` RED.
2. Change the pin condition to `house_state in ("sleep", "waking")` -> the exact-clock waking assertion RED (the release-time test alone may stay green, because waking is usually one pass).
3. Pin regardless of occupancy (move outside the occupied branch) -> `test_unoccupied_sleep_zone_stays_none` RED.
4. Remove the D6 sleep skip `hvac.py:3239` -> no test must go RED for wake-up (pin covers it); a dedicated `test_d6_sleep_skip_kept` pins that the skip remains (defence in depth). Drill confirms which test owns it.
Restore and `git status` clean after each; clear `__pycache__` before each run.

## 7. Knob ladder

No new knob. Existing `max_occupancy_hours` (Number entity, rung 3; 0 is not a kill value today, range per `number.py:900-960`). The pin has no number. Kill switch: none added; revert is a code change (rung-1 behaviour, as D6's sleep skip already is).

## 8. Config-first result

Checked: raising `max_occupancy_hours` (e.g. to 12) would hide the 06:00 case only when the zone was occupied less than 12 h before wake-up, and would also delay the daytime stuck-sensor release by 8 h. Turning the D6 path off has no switch. No room/zone setting moves the clock. Code is needed.

## 9. Non-goals

- No change to `check_zone_occupancy_confidence` or its threshold.
- No change to D6 behaviour outside Sleep, the reason ladder, the stuck NM, or the vacancy sweep.
- No change to Override Occupied interplay (§9c UNVERIFIED stays).
- No fix for long outages spanning wake-up (pre-existing).
- No pause/accumulate model (parked, §0).
- No change to the optimizer 12 h advisory (consequence accepted, R4).

## 10. Tier and review framings

Tier 2-DB (operator standing policy: HVAC decision logic, regression-prone; house-state transition semantics, memory `feedback_tier2db_minimum_arc`). Not Tier 3: one write site, one reader that acts, no shared primitive.
- **A — local correctness + edge cases:** the pin condition, `now` source, TZ of `now` vs D6's `now`, transient guard untouched, evening/nap/no-waking cases.
- **B — lifecycle, restart, ordering:** boot seed vs handler, snapshot save cadence, restart into `waking`, fast-run `zone_ids` filter, same-tick ordering.
- **C — test authority:** per-site mutation drills in §6, tests drive the real `update_room_conditions` and the real D6 block (no hand-set clock past the producer).
Plan review: done 2026-12-29 (completeness, build prediction, goal fidelity). No arc tie.

## 11. Plan-completion list (fill at ship)

| Item | Status | If not done: why / where tracked |
|---|---|---|
| D1 pin | | |
| D1 tests (10 named) | | |
| D1b golden delta check | | |
| D2 state-of-play entry + §3.2 row | | |
| Live check at both houses | | |

## 12. Open operator questions

None required. Default taken: accept up to `max_occupancy_hours` (4 h live) of extra conditioning in an empty zone after wake-up when a sensor is truly stuck overnight. If the operator prefers a faster post-wake release, the follow-up is a separate shorter post-wake limit knob, not built here.

## Build review notes (2026-12-29)

- Second reader whose meaning changes: the optimizer's 12-hour vacancy advisory (`optimization.py` ~3756-3787). A sensor
  stuck from 18:00 used to raise it at about 06:00; it now raises it about 12 h after wake-up. Low severity, advice only.
- `continuous_occupied_hours` in recorder history and frozen fixtures (`P18.json`, `madrone_inputs.json`) counted overnight
  hours before this change and does not after it. Do not compare the two.
- An unclean crash can leave the restored clock up to about 25 min older than the last sleep pass (saves run every 5
  cycles), on top of the downtime.
