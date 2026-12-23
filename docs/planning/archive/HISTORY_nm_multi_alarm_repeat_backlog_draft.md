# NOT A BUILD SPEC. History only.

Superseded 2026-12-23 by `docs/planning/PLANNING_nm_multi_alarm_repeat.md` (DB-derived design). This is the first draft, with an in-memory `_ls_backlog`, kept for the record. Its findings are in `docs/reviews/REVIEW_plan_nm_multi_alarm_buildpredict.md` and `docs/reviews/REVIEW_plan_nm_multi_alarm_completeness.md`. Do not build from it.

---

# PLANNING: NM multi-alarm repeat (no life-safety alarm loses its repeat to another)

Card: none yet (residual of review finding D-LOW-3, v5.109.14 review D). Operator 2026-12-23: "Option 1 but follow up
right after this with this fix before it gets lost." Tier 3 (section 9).

## 0. Problem

NotificationManager (NM) has one alert slot: `_alert_state`, `_active_alert_data`, `_active_episode_id`, one
`_repeat_unsub` timer. In `_enter_alerting` (`domain_coordinators/notification_manager.py:3843-3970`) a life-safety
(LS) newcomer always replaces the slot. The slot only holds against a non-LS newcomer
(`_life_safety_slot_holds_against`, `:3981-3993`). Repro, legal config: smoke in the kitchen at t=0 starts REPEATING.
A water leak in the laundry fires at t=40 and takes the slot. The kitchen smoke alarm stops repeating while it is still
unacked. Its DB rows stay `acknowledged=0`, so it comes back only after a restart. Once the leak is acked, a trusted ack
sweeps the smoke rows too (`_ack_all_criticals_and_release`, `:4796`), and the smoke alarm is acked without anyone
having been re-paged about it. This predates cycle 1; it is the N2 single-slot gap from `PLANNING_safety_nm_refire.md:22`.

## 1. Institutional context verified

Read in full or in the relevant part:
- `PLANNING_nm_alerts_cycle1_noise_and_no_void.md`: INV-LS `:141`, INV-LS-OWNER `:158`, INV-REPEAT-LS-ONLY `:202`.
- `AUDIT_nm_alerts_simplicity.md`: principle A, "life safety is always loud, everywhere, and repeats until someone
  acks" (`:318`). Repeat rounds are 65% of pushes (`:424`), so message volume matters.
- `PLANNING_safety_nm_refire.md` §0: **D5 was withdrawn.** The ruling is latch-until-ack, and stop-on-clear inside the
  unacked repeat loop is rejected (three HIGH rounds). This plan does not reopen it (section 2).
- Review D of v5.109.14 (`review_D_v5.109.14.md:39-41`), D-LOW-3.
- KANBAN `NM-MULTI-ALERT-TRACKING-1` (done 2026-10-25). It shipped the SIMPLIFY version: LS holds against non-LS, and
  ack targets the slot. Full multi-alert tracking was parked there. This plan is the LS-vs-LS remainder.
- `docs/QUALITY_CONTEXT.md` bug classes: #53 one missed site; restore/zombie state; untracked timers.

Greps run (results summarized):

| Pattern | Surfaces | Result |
|---|---|---|
| `displaced\|_ls_episodes\|NM_MULTI\|multi_alarm` | const.py, notification_manager.py | none. The new structure is NEW |
| `_active_alert_data\|_active_episode_id\|alert_state\|is_alerting` | all `*.py` | readers listed in section 4 |
| `async_acknowledge(` | repo | button.py:602 (trusted), `__init__.py:6791` service (trusted), NM:4994 companion (trusted), NM:5517/5531 safe word (`_safe_word_bulk_authority`), NM:5610 plain `ack` (non-critical only, bulk None) |
| `get_active_critical(s)` | database.py:5220/5239, NM | recovery `:8037`, `_newest_unacked_life_safety_row :7956`, `_slot_row_id :7994`, `_start_cooldown :4856` |
| `NM_SECURITY_ACK_HAZARDS` | const.py:5407 | contains `intruder`, which is also LS (const.py:5254). This matters for ack (section 6) |

REUSE verdicts:
- Episode identity: REUSED `episode_id` and the `(coordinator_id, hazard_type, location)` key
  (`_panel_lease_id`, NM:3905).
- Restart persistence: REUSED, from the DB. Displaced LS alerts keep unacked rows, which `get_active_criticals`
  (database.py:5220) already returns, freshness-bounded by `_recovery_row_is_stale` (`:7974`). No new persisted field.
- Cadence: REUSED `_repeat_interval_for_active_alert` (`:4010`), refactored to take the episode data as a parameter.
- Owner fallback: REUSED `_restore_ls_owner_membership` (`:7278`) and `_clear_ls_owner_episode` (`:7296`).
- Ack sweep: REUSED `_ack_all_criticals_and_release` (`:4796`). It already decides which rows an authority covers.
- NEW: `self._ls_backlog: dict[str, dict]`, an ordered map from episode key to the alert-data dict of displaced LS
  alerts. Nothing equivalent exists.
- NEW: two module constants (section 8).

Config-first: no knob, option or operator action makes a second alert repeat. The single slot is structural.

## 2. Falsifiable invariant

**INV-LS-MULTI.** For every LS CRITICAL episode E that entered `_enter_alerting`, while E is unacked (its rows have
`acknowledged=0`) and messaging is not killed, every repeat round re-pages E, on the shortest cadence any live LS
episode asks for. This holds regardless of how many other LS episodes arrived before or after E, which one an ack
targeted, and whether HA restarted. E leaves the repeat set **only** when an ack whose authority covers E's rows lands,
or the messaging kill switch fires.

Break it by finding a reachable path where E is unacked and a round does not mention it. Candidates D must try:
- an LS newcomer, with the same key or a different one;
- a safe-word ack by a non-security person while an `intruder` episode is backlogged;
- a restart with two or more fresh unacked LS rows;
- an ack registry cancel on restore;
- a cap path firing on the slot;
- the kill switch toggled mid-round.

**Hazard clear is not an exit.** The brief says "or its hazard clears". That conflicts with the settled latch-until-ack
doctrine (`PLANNING_safety_nm_refire.md` §0, D5 withdrawn). Today the slot never ends on clear either. This plan keeps
ack-only. It is operator decision Q1 (section 10).

INV-REPEAT-LS-ONLY is unchanged: only LS episodes go in the backlog.

## 3. Producer and consumer checks

**Producer.** The repeat set is the slot plus `_ls_backlog`. It is fed only by `_enter_alerting`, from `async_notify`
(`:3126`), and by recovery (`:8037`). Its health depends on two things.
- **DB rows.** Recovery reads them, so an LS row acked by mistake drops the alarm at restart. Writers of
  `acknowledged=1` on LS rows: ack paths, `_cap_repeat_home` (never reached for LS, `:4066`), and the
  delivered-only branch (non-LS only).
- **The interval function**, which today reads only the slot.

Fire check: per the 10-16 overlap probe on the card, two concurrent LS CRITICALs are rare. Of 817 CRITICAL alerts,
most were perimeter. This is a rare-fire path, so tests carry the proof, and D4 adds a code trip-wire (anomaly to NM)
for it.

**Consumers of slot state.** Each reads one of three things.

| Consumer | file:line | Reads | Kind | Change |
|---|---|---|---|---|
| `_repeat_alert` | NM:4347 | slot data | action | sends slot + backlog in one message (D2) |
| `_schedule_repeat` / interval | NM:3995/4010 | slot hazard + age | action | min over the slot and backlog (D2) |
| `_repeat_phase`, `_unacked_critical_age_s` | NM:4310/4246 | slot | display (diagnostics) | slot-only, unchanged; add `ls_backlog` attr (D5) |
| `_repeat_home_cap_reached`, `_cap_repeat_home`, `_exterior_person_no_repeat` | NM:4052/4146/3973 | slot | action | unchanged. They never act on LS, so the backlog is untouched; a cap must not clear the backlog |
| `async_acknowledge` | NM:4637 | slot snapshot | action | backlog reconcile after the sweep (D3) |
| `_start_cooldown` / `_re_evaluate_hazard` | NM:4826/4901 | slot | action | unchanged for the acked slot; promote instead of cooldown when the backlog is non-empty (D3) |
| `_life_safety_slot_holds_against` | NM:3981 | slot | action | unchanged |
| Halo panel lease release on preempt | NM:3900-3912 | old slot | action | **must not release** when the old slot moves to the backlog (D1) |
| Kill switch teardown | NM:1123-1151; teardown 2052-2066 | slot | action | also clears the backlog (D1) |
| `restore_persistence_state` registry cancel | NM:1536-1560 | slot episode | action | if the slot episode is acked, promote from the backlog rather than going IDLE (D4) |
| Recovery | NM:8013-8136 | newest LS row | action | load every fresh unacked LS row (D4) |
| Inbound `has_active_alert` | NM:5459 | `_alert_state` | gate | unchanged (REPEATING while the backlog is non-empty) |
| `sensor.ura_nm_alert_state` | sensor.py:15741 | `_alert_state` | display | unchanged |
| NM cooldown sensor attrs | sensor.py:9655 | cooldown fields | display | unchanged |
| binary_sensor alert | binary_sensor.py:2917-2959 | `alert_state` | display | unchanged |
| house_status | house_status.py:345 | `alert_state.value` | display | unchanged |
| Diagnostics / persistence dict | NM:1236-1254, 1328-1380 | slot | display/persist | add `ls_backlog_count`, `ls_backlog` (keys + titles); persistence unchanged (DB is the source) |
| Owner fallback `_ls_owner_fallback_ids` | NM:678, 4496, 7274-7298 | set | action | union across episodes; cleared only when the slot and backlog are both empty (D3) |
| Lights pattern | NM:3676/3705, 4701 | task | action | unchanged (re-triggered per notify; ack restores) |
| Dry run | `_send_*` short-circuits | n/a | n/a | no change; the combined repeat goes through the same `_send_*` |

## 4. Emission and decision-site enumeration (builder re-greps; this list is a hypothesis)

Writers of `_active_alert_data` or `_alert_state`: `_enter_alerting` 3922-3969; kill switch 1146-1151;
`restore_persistence_state` 1418-1445 and 1536-1560; `_start_cooldown` 4829/4840; `_cooldown_expired` 4895;
`_re_evaluate_hazard` 4904-4944; recovery 8115-8162; teardown ~2052. Each must be classified as touching the backlog or
not. The builder pastes `grep -n "_active_alert_data =\|_alert_state =" notification_manager.py` with a verdict per
line.

## 5. Design

**Chosen: one slot plus an ordered LS backlog, one shared timer, one combined message per round.**

- `_enter_alerting`, LS newcomer N, slot holds LS episode S (ALERTING or REPEATING) with a different key: move S into
  `_ls_backlog[key(S)]`, keeping `created_at`, `repeat_count`, snapshot and lease. Then N takes the slot as today.
  With the **same key**, N replaces S in place: one alarm, refreshed. If N's key is already in the backlog, remove the
  backlog entry (N supersedes it). Bound the backlog at `NM_LS_BACKLOG_MAX`; when full, drop the oldest **and log a
  WARNING**. Its rows stay unacked, so a restart still recovers it.
- `_repeat_alert`: send the slot message as today. If the backlog is non-empty, append one line to the body:
  `Also unacked: Smoke, Kitchen (12 min); Leak, Laundry (3 min)`. The title stays the slot's title. Same recipients,
  same gates, one send per channel. Owner-fallback loop unchanged.
- Cadence: `_repeat_interval_for(data)` is the existing function with the slot read lifted to a parameter. The next
  delay is `min()` over the slot and the backlog, so an intruder at 30 s is never slowed by a newer smoke alarm on the
  ladder.
- Ack (section 6): after the DB ack and sweep, drop every backlog entry whose rows are now acked. Check with one
  `get_active_criticals()` read and a key match. Do not guess from authority rules. If entries remain, promote the
  newest into the slot, stay REPEATING, re-derive owner membership, and reschedule. Skip `_start_cooldown` for the acked
  slot. Otherwise cool down as today.
- Kill switch and teardown: clear the backlog together with the slot.

**Rejected alternatives (marginal-benefit pushback):**
1. *Independent per-episode timers and messages.* This doubles phone volume with two alarms, and repeat rounds are
   already 65% of pushes. It also adds N timers to cancel at ack, kill and teardown (untracked-timer class). It buys
   nothing over one combined message, because the recipient learns the same facts. **Rejected.**
2. *Keep the first LS alarm in the slot; the newcomer pages once.* This is about 5 lines, but it fails INV-LS-MULTI
   for the newcomer: the leak would never repeat. **Rejected.**
3. *Generic multi-alert tracking for all CRITICALs.* INV-REPEAT-LS-ONLY means only LS repeats, so non-LS entries add
   scope for no benefit. **Rejected.** It stays parked under NM-MULTI-ALERT-TRACKING-1.
4. *Per-episode cooldown and re-evaluate for a promoted-past alert.* The only case is an ack that leaves remainders,
   which only a non-security safe word with an intruder backlogged can produce (section 6). The marginal benefit is
   tiny, and it adds a cooldown map, so it is **parked**. Revival trigger: a measured case where an acked LS hazard
   persisted past cooldown while another LS alarm was repeating, and was never re-paged.

Size estimate: about 90-130 lines of production code plus tests. It is small, but it threads a value through a state
machine with eight writer sites, so it stays Tier 3.

## 6. Ack semantics

Today, every critical-capable ack path sweeps the backlog of rows:
- button, service and companion use `BULK_ACK_TRUSTED`;
- a safe word from an authorized security person also uses `BULK_ACK_TRUSTED`;
- any other safe word uses `BULK_ACK_NON_SECURITY`, which sweeps everything except NM_SECURITY_ACK_HAZARDS.

Plain `ack` (NM:5610) cannot ack a CRITICAL. So the de facto rule is "ack all that your authority covers". The plan
keeps it: **one ack clears every LS alarm the acker is allowed to clear.** The one remainder case is an `intruder`
episode (LS and security-ack) surviving a non-security safe word. It keeps repeating and is promoted. That is correct,
because the acker had no authority over it.

An "ack one at a time" mode would need per-alert ack actions in companion and Pushover, which is new UI. It is a
non-goal, and operator decision Q2.

The ack reply and announcement name the acked slot only. If the backlog held any, D3 appends "and N other alarms".

## 7. Restart persistence

No new persisted state. Recovery (`:8037`) loads every fresh unacked LS row from `get_active_criticals()`, grouped by
key. It collapses multi-channel siblings by key and keeps the newest row per key. The newest key becomes the slot and
the rest become the backlog. `created_at` comes from each row's timestamp, so cadence age continues.

The registry cancel in `restore_persistence_state` (`:1536`) runs when the slot episode is in `_ack_registry`. It then
promotes from the backlog, or goes IDLE when the backlog is empty. Owner membership is recomputed for each restored LS
hazard.

## 8. Knobs

| Name | Rung | Default | Why / kill semantics |
|---|---|---|---|
| `NM_LS_BACKLOG_ENABLED` | module const (notification_manager.py near `NM_REPEAT_LIFE_SAFETY_ONLY :505`) | `True` | Safety behaviour should change only by reviewed code. `False` = today's single slot, byte-identical (newcomer replaces; no backlog writes, no appended line, recovery picks one row) |
| `NM_LS_BACKLOG_MAX` | module const | `8` | Bound on memory and message length. The rows of a dropped entry stay unacked, so it recovers on restart. `0` = same as disabled |

The combined-line format has no knob, because it is display text.

## 9. Deliverables

### D1: Backlog on preemption + teardown
`_enter_alerting` moves a different-key LS slot into `_ls_backlog` instead of discarding it. The panel lease is not
released for a backlogged episode. The kill switch and teardown clear the backlog.

#### Acceptance Criteria
- **Verify:** smoke:Kitchen then leak:Laundry leaves the slot = leak and the backlog = {smoke}, with the smoke rows
  still unacked. Under the old code the backlog does not exist and smoke is gone; under a "first holds" bug the slot =
  smoke and the leak is missing. All three are distinguishable.
- **Verify:** a same-key refire replaces in place and the backlog stays empty.
- **Test:** `test_ls_newcomer_backlogs_prior_ls_slot`, `test_same_key_ls_refire_replaces_not_backlogs`,
  `test_non_ls_newcomer_still_held_by_ls_slot` (regression), `test_kill_switch_clears_ls_backlog`,
  `test_backlog_bound_drops_oldest_rows_stay_unacked`, `test_backlogged_episode_keeps_panel_lease`.

### D2: Combined repeat round + min cadence
#### Acceptance Criteria
- **Verify:** with smoke backlogged and leak in the slot, a round sends one message per channel. The body contains the
  leak text plus `Also unacked: Smoke, Kitchen`. The audit row count is 1 per round, not 2.
- **Verify:** an intruder (30 s) backlogged under a smoke slot on the "standard" ladder repeats at 30 s.
- **Test:** `test_repeat_round_lists_backlog_once_per_channel`, `test_repeat_cadence_is_min_over_backlog`,
  `test_owner_fallback_repeats_with_backlog_line`, `test_backlog_disabled_byte_identical_round` (kill switch).

### D3: Ack reconciles the backlog
#### Acceptance Criteria
- **Verify:** a button ack with smoke backlogged acks the rows of both, clears the backlog, and starts cooldown.
- **Verify:** a non-security safe word with intruder backlogged under a smoke slot acks smoke, promotes intruder to the
  slot, and stays REPEATING without cooldown. The next round pages the intruder.
- **Verify:** the owner fallback set survives a partial ack and clears on the full ack.
- **Test:** `test_trusted_ack_clears_all_ls`, `test_nonsecurity_safe_word_promotes_backlogged_intruder`,
  `test_owner_fallback_ids_cleared_only_when_backlog_empty`, `test_ack_reply_counts_other_alarms`.

### D4: Restart recovery of all unacked LS + trip-wire
Recovery loads every fresh unacked LS key. The registry cancel promotes. Trip-wire: on each round, if any fresh unacked
LS row's key is in neither the slot nor the backlog, raise an anomaly to NM (`nm_ls_alarm_orphaned`). This is the code
guard for INV-LS-MULTI.

#### Acceptance Criteria
- **Verify:** two fresh unacked LS rows at boot give slot = newest and backlog = other, and both are paged on the first
  round. A stale row (>`NM_RECOVERY_MAX_AGE_H`) is not loaded.
- **Verify:** acked registry slot + backlog non-empty after restore gives the promoted alert REPEATING, not IDLE.
- **Test:** `test_recovery_loads_all_fresh_unacked_ls`, `test_recovery_skips_stale_backlog_row`,
  `test_registry_cancel_promotes_backlog`, `test_orphan_tripwire_fires_on_unbacklogged_unacked_ls`.

### D5: Diagnostics
Add `ls_backlog_count` and `ls_backlog` (key, title, age) to the NM diagnostics attributes.

#### Acceptance Criteria
- **Test:** `test_diagnostics_exposes_ls_backlog`.
- **Live:** `sensor.ura_nm_diagnostics` (builder confirms the entity id via registry) shows `ls_backlog_count: 0` at
  idle after the restart.

**Live (cycle).** Live-firing two LS alarms is not acceptable on the running house, so prove it as follows.
1. In dry run (`set_dry_run_active(True)`), call `universal_room_automation` test-notify or the service path for two
   distinct LS hazards.
2. Confirm `ls_backlog_count: 1` and two `dry_run=1` repeat audit rows, one per round, whose title is the slot's.
3. Confirm that `acknowledge_notification` (service) gives `ls_backlog_count: 0`, no unacked CRITICAL rows
   (`SELECT count(*) FROM notification_log WHERE severity='CRITICAL' AND acknowledged=0`), and cooldown.

If a dry-run path cannot reach `_enter_alerting`, the builder states so, and the proof is in-suite only, with the
reason recorded in the README.

**Config-extreme tests.** `NM_LS_BACKLOG_ENABLED=False` (byte-identical); `NM_LS_BACKLOG_MAX=1` with 3 alarms;
`NM_REPEAT_LIFE_SAFETY_ONLY=False` with a non-LS slot under an LS newcomer, where the non-LS slot is discarded as today
and not backlogged; extra LS hazards via `CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS`; life-safety schedule urgent, fast_start
and standard.

## 10. Operator decisions

- **Q1 (hazard clear).** Is clearing still not an exit (latch-until-ack, D5 doctrine)? Recommended: yes, keep. Your
  phrasing "or its hazard clears" would reopen D5, which failed three review rounds.
- **Q2 (ack scope).** Keep "one ack clears every alarm you are allowed to clear" (today's behaviour)? Recommended: yes.
  Per-alarm ack needs new action buttons and is a non-goal.
- **Q3 (volume).** One combined message per round rather than one per alarm? Recommended: combined.

## 11. Non-goals

- No stop-on-clear and no D5 revival.
- No per-alarm ack UI.
- No backlog for non-LS CRITICALs.
- No per-episode cooldown (parked, section 5 #4).
- No change to the cadence values, the LS set, routing, DND or owner derivation.
- No new persisted field and no DB schema change.

## 12. Tier

**Tier 3.** The change threads alarm identity through the NM state machine, with eight writer sites and ack, recovery,
registry-cancel and kill paths. The failure mode is one missed site (#53) silently ending a life-safety alarm. It needs:
- two framing-disjoint plan reviews (completeness, and build-prediction);
- a build by `ura-super-builder`;
- reviews A, B, C (per-site mutation on `_enter_alerting` backlog insert, the ack reconcile, the recovery loader and the
  min-cadence) and D (falsify INV-LS-MULTI), plus G;
- orchestrator re-grep and mutation;
- an operator checkpoint before deploy.

Version: PATCH.
