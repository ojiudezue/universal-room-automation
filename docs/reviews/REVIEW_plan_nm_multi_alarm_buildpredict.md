# Plan review: PLANNING_nm_multi_alarm_repeat.md, framing 2 (adversarial build prediction)

Reviewer: ura-planner, read-only, 2026-12-23. Code base: develop at 53c8419e0 (v5.109.14 merged).
Question asked: what will a builder get wrong reading this plan?

HVAC/presence state-of-play docs were not read. This plan touches only NotificationManager alert state, so neither doc applies.

**Verdict: concerns, fix before build.** The design direction is sound, but the plan leaves the ack ordering under-specified and has one real race. The invariant can be falsified by the plan's own MAX-drop rule. The trip-wire cannot see the worst failure. One step simpler, a DB-derived backlog, removes most of the sync surface (F1). Scope: FOCUSED.

## Findings, ranked

### HIGH-1. Ack reconcile can overwrite a newcomer that arrived during the ack's awaits
`async_acknowledge` (NM:4637) snapshots the slot and cancels the repeat. It then awaits `_restore_alert_lights`, two DB acks and the bulk sweep, and only then reaches `_start_cooldown`. `_alert_state` stays REPEATING through all of that. An LS newcomer whose `_enter_alerting` runs inside that window does three things under the plan: it backlogs the slot that is being acked, takes the slot, and arms a timer. The ack then resumes. D3 drops the old slot from the backlog because its rows are now acked, then "promote[s] the newest into the slot". That either overwrites the newcomer, or it cools the newcomer down (today's `_start_cooldown` has the same latent flaw). The newcomer's rows are after `ack_cutoff`, so they stay unacked. INV-LS-MULTI is broken until a restart.
**Fix (plan text, section 5 "Ack" and D3):** "After the DB ack, re-check that the slot still holds `_snap['episode_id']` and the state is ALERTING/REPEATING. That is the guard `_cap_repeat_home` already uses (NM ~4238: `episode != ... return`). If the slot changed, do not promote and do not cool down. Only reconcile the backlog against the DB, then return." Add test `test_ls_newcomer_during_ack_await_keeps_slot_and_repeats`. Drive it with an await hook inside `acknowledge_matching_notifications`.

### HIGH-2. MAX-drop falsifies INV-LS-MULTI by construction
Section 2 says E leaves the repeat set "only" on a covering ack or kill. Section 5 drops the oldest entry when the backlog is full, and the config-extreme test `NM_LS_BACKLOG_MAX=1 with 3 alarms` exercises exactly that. Reviewer D will falsify the invariant on day one, and the builder will not know which side wins.
**Fix:** pick one rule. (a) Amend the invariant to "... or the backlog bound evicted it (WARNING + trip-wire fires)". Or (b), recommended: never drop. A dropped entry stays a one-line string in the round, so drop only the *detail* (`Also unacked: 9 more`) and keep every key in the cadence and ack set. The bound then limits message length, not membership.

### HIGH-3. The trip-wire runs "on each round", so it is blind when no rounds run
The worst failure is the slot going IDLE or COOLDOWN while LS rows stay unacked, for example a wrong promote, a wrong cooldown, or a registry cancel that empties the slot. Nothing is scheduled then, so the per-round check never executes. It also false-fires in three cases: (a) a MAX eviction, which is designed behaviour; (b) `NM_LS_BACKLOG_ENABLED=False`, where every displaced LS alarm is an "orphan"; (c) the gap between `async_notify` logging rows and calling `_enter_alerting`, where a repeat can fire during the send awaits.
**Fix:** run the check from a state transition hook, not only the repeat path. At minimum check on entry to COOLDOWN, on entry to IDLE and after recovery, plus the round. Gate it on `NM_LS_BACKLOG_ENABLED`. Require a row age above a named grace (`NM_LS_ORPHAN_GRACE_S`, module const, default 120 s, 0 = trip-wire off). Exclude keys evicted by the bound if HIGH-2(a) is chosen. Say how the anomaly is routed. The orphan anomaly is about NM failing, so it must not depend on the LS repeat path it is reporting on. Name the anomaly severity and dedup key.

### HIGH-4. The plan never orders recovery against `restore_persistence_state`
Recovery (`_recover_state_from_db`, NM:8013) runs from the DB at boot, and the persisted dict restore (NM:1405-1560) also runs. The code comment at ~1534 says recovery runs BEFORE the sensor restores attributes. Under the plan, recovery builds slot = newest key and backlog = the rest. Restore then may overwrite `_alert_state`, and the registry cancel may run against `_active_episode_id`. Recovery mints a new episode for the slot. Which id does the registry check see? If the persisted id survives, the registry cancel acts on a stale id. If the persisted slot data is restored over recovery's slot, the same key can end up in both slot and backlog (paged twice), or recovery's slot is lost (orphan).
**Fix:** state the order and the rule: "Recovery is authoritative for slot+backlog membership. `restore_persistence_state` must not write `_active_alert_data`/backlog. The registry cancel checks every recovered episode, slot and backlog, and promotes or drops per entry. A key can never be in both slot and backlog (assert in a helper, `_ls_membership_consistent()`, used by tests)." Add `test_restore_after_recovery_no_duplicate_key` and `test_registry_cancel_with_acked_backlog_entry`.

### HIGH-5. The panel lease of a backlogged episode is kept but never renewed
D1 forbids releasing the lease. The only renewal site for an unacked episode is `_repeat_alert`'s `_schedule_panel_delivery` (NM ~4378), and that renews the slot only. A backlogged lease will expire by TTL. "Keeps panel lease" is therefore true at t=0 and false a TTL later. `test_backlogged_episode_keeps_panel_lease` will pass and prove nothing.
**Fix:** decide it. Either renew every backlog lease each round (one `_schedule_panel_delivery(log_row=False)` per entry, which changes panel behaviour, so name it), or explicitly release on backlog and re-acquire on promote. The test must advance time past the lease TTL.

### MED-1. The cadence refactor misses the second slot read
`_repeat_interval_for_active_alert` reads the slot twice: the hazard via `_active_alert_data`, and the age via `_unacked_critical_age_s()` (NM:4246), which also reads the slot. Lifting only `data` gives a backlog entry the slot's age. On fast_start and the standard ladder, that is the wrong interval for every backlogged smoke/CO/flood alarm.
**Fix:** "`_repeat_interval_for(data, age_s)`. Age comes from `data['created_at']` through a pure helper. `_unacked_critical_age_s` becomes a wrapper over it for the slot." Add `test_backlogged_fast_start_uses_its_own_age`.

### MED-2. Same-key "replace in place" is ambiguous on `created_at`, `episode_id` and `repeat_count`
Today a same-key refire mints a fresh `episode_id` (timestamp) and resets `created_at`, which restarts the ladder at the fast phase. "Replaces in place: one alarm, refreshed" can be read either way. The same applies when N's key is already in the backlog: N "supersedes" the entry, but the entry's older `created_at` matters for the ladder.
**Fix:** state it. Same key, in the slot or the backlog: keep the oldest `created_at` and `repeat_count`, take N's title/message/snapshot, and mint a new `episode_id`. The latter is required: the old id may already be in `_ack_registry`. Or state that it resets as today, and say why.

### MED-3. "Promote the newest" is unspecified
Is "newest" by `created_at` or by backlog insertion order? What happens to `repeat_count`, the owner membership, the snapshot, the light pattern (the ack already restored the lights, so does the promoted alarm get the pattern back?), and the `SIGNAL_NM_ALERT_STATE_CHANGED` dispatch? The state should go to REPEATING directly and not ALERTING. Should the round fire now, or at the promoted entry's interval?
**Fix:** a promote helper with a written checklist: pop by max `created_at`, set slot, `_active_episode_id = entry['episode_id']`, `_restore_ls_owner_membership`, no light pattern (the lights are a per-notify effect, which is a non-goal), dispatch the state-changed signal, `_schedule_repeat()` with `min` cadence measured from now. Test it per field.

### MED-4. Key normalisation between memory and DB rows
The backlog key is `(coordinator_id, hazard_type, location)`. Episode ids use `location or ''`. DB rows may carry `None`. `acknowledge_notification(coordinator_id, hazard_type)` (NM ~4724) ignores location entirely, so it can ack a different-location sibling of the same hazard (smoke:Hallway while acking smoke:Kitchen). The DB-based reconcile will then *correctly* drop Hallway from the backlog, but with no re-page. That is a pre-existing narrowing that the plan makes reachable as a second-alarm loss under a slot-only ack.
**Fix:** one key function `_ls_key(coord, hazard, location)` with `str(x or '')` normalisation, used by the backlog, recovery grouping, reconcile and the trip-wire. Either scope the slot ack to location (`acknowledge_notification` gains location) or list this as a known exit in the invariant. Add test `test_slot_ack_does_not_ack_same_hazard_other_location_backlog`.

### MED-5. Asymmetric authority depends on arrival order
The safe-word deny gate (NM ~5500) checks the slot's hazard only, and the slot ack path acks the slot regardless of `NM_SECURITY_ACK_HAZARDS`. With smoke in the slot and intruder backlogged, a non-security safe word acks smoke and intruder survives, which is what the plan wants. With intruder in the slot and smoke backlogged, the same person is denied, and smoke keeps repeating although they were allowed to ack it. So "one ack clears every alarm you are allowed to clear" does not hold. Which alarm is in the slot is an accident of arrival order.
**Fix:** either state the arrival-order dependence as accepted, or specify: when the slot is security-class and the acker is non-security, ack the non-security backlog only and reply "still repeating: intruder". Test both orders.

### MED-6. D2 audit-row count is contradictory
"one send per channel" and "audit row count is 1 per round, not 2" conflict if audit rows are per channel, which is how `_emit_audit_row` is used elsewhere. The live step says "two dry_run=1 repeat audit rows, one per round". A builder will write a test against whichever reading they guess.
**Fix:** "per round, per channel: exactly one row (same as today); the backlog adds zero rows". Assert `rows_after_round == rows_before_round + n_channels`, and the same count with the backlog empty. That discriminates against a per-episode loop, which gives `2 x n_channels`.

### MED-7. Kill switch: the resume and ordering semantics are unstated
The plan clears the backlog on kill. What happens on `async_resume_messaging`? Today the slot is also lost until restart, and the plan inherits that. The invariant says "messaging is not killed", so after resume, unacked LS rows exist and nothing pages. Reviewer D will flag it.
**Fix:** state it explicitly as pre-existing and kept, plus a non-goal. Or, cheaply, call the recovery loader on resume. Also specify that a kill landing mid-`_repeat_alert` (between sends) must not leave the backlog line half-built. The existing early return is at the top only.

### LOW-1. Same-key detection uses the lease id, but promote/cooldown use the episode id
Say once which identity is used where. Lease id = key, episode id = key + timestamp.

### LOW-2. The live step depends on a path that may not exist
The builder must confirm *before build* that dry run reaches `_enter_alerting` and `_repeat_alert`. The SQL `severity='CRITICAL' AND acknowledged=0` also counts non-LS and unrelated rows. Scope it to the two test hazards and the dry-run window.

### LOW-3. "Byte-identical" has no oracle
For `NM_LS_BACKLOG_ENABLED=False`, name the oracle: the same sends (args), the same audit rows, the same state sequence as `pre-review` for a fixed scripted scenario. Use a recorded-call diff, not a grep.

## Missing config-extreme and ordering tests
- `NM_LS_BACKLOG_MAX` reached plus a same-key refire of the evicted key.
- The kill switch toggled with the backlog non-empty, then resume (MED-7).
- Dry run with the backlog: no DB ack writes from the reconcile path in dry run, if dry run suppresses acks today. The builder verifies.
- Restart with N=3 unacked LS rows of mixed age: one stale (>24 h), two fresh, one of them a same-key multi-channel sibling set. Assert slot+backlog = 2 keys with no duplicates. Also `NM_RECOVERY_MAX_AGE_H=0`.
- An ack with `bulk_authority=None`, the conservative path. Only the slot is acked, and the backlog keeps repeating.
- `CONF_NM_LIFE_SAFETY_REPEAT_SCHEDULE` = urgent with intruder: min = 30 s for both. Standard with two smokes of different ages: min uses the younger one's ladder.
- The HIGH-1 race and the HIGH-4 restore-order tests above.

## Knobs
`NM_LS_BACKLOG_ENABLED` and `NM_LS_BACKLOG_MAX` sit on the module-constant rung, which is appropriate. Add `NM_LS_ORPHAN_GRACE_S` (HIGH-3). The plan says the combined-line format needs no knob. That holds, but the age display unit and the cap on listed entries are numbers too. Fold them into the MAX/detail rule from HIGH-2(b).

## Is the invariant falsifiable?
Yes, in form: it names the observation (a round without E while E is unacked) and the exits. It is currently false under the plan's own rules (HIGH-2) and in two reachable paths (HIGH-1, HIGH-4). After the fixes, add "NM `enabled` False" and "dry run" to the stated exits or scope, or D will use them.

## Marginal benefit versus the simplest alternative (F1, the main recommendation)
The plan keeps an in-memory `_ls_backlog` that must stay in sync with DB truth at five points: preempt, ack, recovery, registry cancel and kill. Most HIGH findings above are sync bugs at those points. There is a simpler third option that the plan does not consider:

**DB-derived backlog.** Keep the single slot exactly as today. In `_repeat_alert` and in the cadence function, read `get_active_criticals()`, which already runs on these paths (`_slot_row_id`, `_newest_unacked_life_safety_row`). Filter to fresh LS rows, group by `_ls_key`, and exclude the slot key. The result is the "Also unacked" line and the `min()` cadence input. At ack, instead of reconcile-and-promote, call one helper: "if a fresh unacked LS row remains, load it as the slot (the recovery code path) and stay REPEATING, else cooldown". At preempt, do nothing new. The old slot's rows are still unacked, so it shows up in the next round automatically.

What it removes: the backlog dict, eviction (HIGH-2 is moot: nothing to evict), restore-order duplication (HIGH-4 mostly moot), recovery grouping as a separate feature (it reuses one loader), the reconcile step, and most of the trip-wire. The DB is the membership, so an "orphan" cannot exist unless rows are wrongly acked, which is the one thing left to guard.

What it costs: one indexed read of unacked CRITICAL rows per round (at most every 30 s, and only while alerting), and cadence ages taken from row timestamps rather than `created_at`. Per-entry `repeat_count` and snapshot are lost for non-slot alarms, which the combined one-line format does not use anyway. HIGH-1 (the newcomer-during-ack guard) and HIGH-5 (the lease decision) still apply.

Recommendation: rewrite section 5 around the DB-derived set, and park the in-memory backlog with the revival trigger "a measured need for per-episode in-memory fields (snapshot or repeat_count) on non-slot alarms, or the DB read showing up in loop latency". This should cut the size estimate and the number of Tier-3 mutation sites, from four to roughly two: the derived-set builder and the ack-promote. Tier 3 still stands, because it is life-safety and state-machine.
