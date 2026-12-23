# PLANNING: NM multi-alarm repeat (no life-safety alarm loses its repeat to another)

Card: none yet (residual of D-LOW-3, v5.109.14 review D). Operator 2026-12-23: "Option 1 but follow up right after
this with this fix before it gets lost." Tier 3 (section 12). This is the one build spec. The first draft (in-memory
backlog) is history only: `docs/planning/archive/HISTORY_nm_multi_alarm_repeat_backlog_draft.md`. Its two plan reviews
are `docs/reviews/REVIEW_plan_nm_multi_alarm_buildpredict.md` (BP) and `..._completeness.md` (C); the stop-on-clear
amendment's review is `docs/reviews/REVIEW_plan_nm_multi_alarm_stop_on_clear.md` (SoC). Section 13 maps every
finding to its resolution.

All `NM:` lines are `custom_components/universal_room_automation/domain_coordinators/notification_manager.py`;
`db:` is `database.py`; `S:` is `domain_coordinators/safety.py`. Line numbers verified at develop `dcc26f498`. The
builder re-greps; the lists are hypotheses.

**Operator decisions 2026-12-23 (build approved):** Q1 = **stop when it clears** (overrides the latch-until-ack
recommendation): an LS alarm stops repeating when its hazard is *verifiably* cleared (§7A). Q2 = one ack clears every
alarm the acker may clear. Q3 = one combined message per round. Stop-on-clear was withdrawn once
(`PLANNING_safety_nm_refire.md` §0, D5); §1A lists every HIGH from that attempt as a constraint this design meets.

## 0. Problem

NotificationManager (NM) has one alert slot: `_alert_state`, `_active_alert_data`, `_active_episode_id`, one
`_repeat_unsub` timer. A life-safety (LS) newcomer always takes the slot in `_enter_alerting` (NM:3843); the slot holds
only against non-LS (`_life_safety_slot_holds_against`, NM:3981). Repro: smoke in the kitchen at t=0 starts REPEATING; a
laundry leak at t=40 takes the slot; the smoke alarm stops repeating while unacked. Its rows stay `acknowledged=0`, so
it returns only after a restart, and a trusted ack of the leak sweeps the smoke rows (`_ack_all_criticals_and_release`,
NM:4796) without anyone having been re-paged about the smoke. This is the N2 single-slot gap
(`PLANNING_safety_nm_refire.md:22`), pre-dating cycle 1.

## 1. Institutional context verified

Docs read: `PLANNING_nm_alerts_cycle1_noise_and_no_void.md` (INV-LS `:141`, INV-LS-OWNER `:158`, INV-REPEAT-LS-ONLY
`:202`); `AUDIT_nm_alerts_simplicity.md` (principle A `:318`, "life safety ... repeats until someone acks"; repeat
rounds are 65% of pushes `:424`); `PLANNING_safety_nm_refire.md` §0 (D5 withdrawn: latch-until-ack, stop-on-clear
rejected after three HIGH rounds); review D v5.109.14 (`review_D_v5.109.14.md:39-41`); KANBAN `NM-MULTI-ALERT-TRACKING-1`
(done 2026-10-25, SIMPLIFY version shipped, full multi-alert tracking parked); both plan reviews in full;
`docs/QUALITY_CONTEXT.md` (#53 one missed site, restore/zombie state, untracked timers, hollow anchors #62).
HVAC and presence state-of-play docs: not applicable (NM alert state only).

Greps re-run 2026-12-23:

| Grep | Result |
|---|---|
| `_active_alert_data =\|_alert_state =\|_active_episode_id =\|_repeat_unsub =` in NM | 653, 1125, 1148-1149, 1421, 1427, 1445, 1493, 1552, 1560-1561, 2061, 3922, 3926-3927, 3969, 4006, 4176, 4695, 4829, 4840, 4895, 4904-4905, 4943-4944, 8115-8116, 8151-8153 (section 4) |
| `get_active_critical(s)` | db:5220 `get_active_criticals(limit=50)` newest-first **bounded**; db:5239 `get_active_critical`. Neither filters `dry_run` |
| `SELECT DISTINCT` in db | db:5196 inside `acknowledge_all_criticals` (pattern to mirror); no unbounded distinct-unacked-key read exists |
| `ls_unacked\|unacked_ls\|distinct_unacked\|NM_LS_MULTI\|multi_alarm` in `*.py` | none |
| `acknowledge_notification` | db:5080, location-blind (`ORDER BY timestamp DESC LIMIT 1`); `acknowledge_matching_notifications` db:5134 is location-aware (`COALESCE(location,'') = ?`) |
| `_is_authorized_to_ack` | NM:4599: denies only hazards in `NM_SECURITY_ACK_HAZARDS` for persons not on `CONF_NM_SECURITY_ACK_PERSONS` |
| `restore_persistence_state` callers | `sensor.py:9930`, only when `nm._alert_state.value == "idle"` |
| recovery call | NM:1875 `_recover_state_from_db()` at setup |
| trip-wire precedent | NM:3134 `_maybe_fire_no_route_tripwire`: WARNING `AnomalyEvent` + one HIGH notify, cooldown window |
| index on `notification_log.acknowledged` | none (db:1504-1507 index `timestamp` and `(person_id, delivered, severity)`) |

REUSE-or-BUILD:

| Piece | Verdict |
|---|---|
| Alarm membership ("which LS alarms are unacked") | REUSED: the DB `acknowledged` column, already the restart authority. No in-memory backlog |
| Distinct-unacked-keys read | NEW DAO `get_unacked_critical_episodes()` in db, no LIMIT. Mirrors db:5196. Nothing equivalent unbounded exists |
| Key | REUSED `(coordinator_id, hazard_type, location)` from `_panel_lease_id` (NM:8324) and episode id (NM:3926); NEW one normaliser `_ls_key()` |
| Slot loading at boot and on promote | REUSED: recovery's slot-build block (NM:8114-8135) refactored into one helper `_load_ls_slot(entry)` |
| Cadence | REUSED `_repeat_interval_for_active_alert` (NM:4010) and `_unacked_critical_age_s` (NM:4247), lifted to take `(hazard, created_at)`; slot wrappers kept |
| Ack sweep | REUSED `_ack_all_criticals_and_release` (NM:4796) and `BULK_ACK_NON_SECURITY` |
| Ack race guard | REUSED pattern from `_cap_repeat_home` (NM:4235-4241) |
| Owner fallback | REUSED `_restore_ls_owner_membership` (NM:7278), idempotent set add |
| Panel lease renewal | REUSED `_schedule_panel_delivery(log_row=False)` (NM:4378, NM:8464) |
| Trip-wire | REUSED shape of NM:3134 (WARNING anomaly + one HIGH notify + cooldown) |
| Location-aware slot ack | REUSED db `acknowledge_notification` with a NEW optional `location` arg |

Stop-on-clear additions (2026-12-23). Read in full: `PLANNING_safety_nm_refire.md` (Rev 4, D5 withdrawn, §0 table),
`docs/reviews/code-review/plan_safety_nm_refire_review.md` (F1-F7, R1-R7, N1-N7, S2),
`v5.103.65_safety_nm_refire.md`, `v_safety_nm_refire_build_notes.md`, `plan_safety_hazard_clear_rev3_review.md`,
`v_safety_clear_review_{A,B,C}.md`, `PLANNING_safety_hazard_clear_on_recovery.md` (shipped v5.103.61),
`PLANNING_safety_initial_sensor_pass.md` (card `SAFETY-NO-INITIAL-SENSOR-PASS-1`, **parked**, not built).

| Grep / read | Result |
|---|---|
| Safety clear signal | **None exists.** A clear is a silent pop: `_try_clear_if_quiet` (S:2904) → `_pop_hazard_key` (S:2896), plus flooding pops (S:1859) and `clear_hazard`/`clear_all_hazards` (S:3078, 3093). Only `SIGNAL_SAFETY_HAZARD` (raise) is dispatched |
| Clear-side bookkeeping | `_record_sensor_recovery` (S:2875) arms `_hazard_clear_pending[key]`; `_record_sensor_relapse` (S:2888) cancels; hold `HAZARD_MIN_HOLD_S=300` (S:270); periodic `_sweep_hazard_clears` (S:2936) |
| Dead-sensor rule in Safety | `_UNAVAILABLE_DROP_TYPES` (S:285) excludes smoke/CO/leak/flooding/fire: an unavailable LS contributor is never dropped (fail-safe keep) |
| `is_hazard_active` | S:3447: hold-aware, reads `_active_hazards` only (event-populated). Base default `False` (base.py:237); Security returns `_active_alert` (security.py:1102). **A missing coordinator also yields False** (NM:4917-4921). It cannot tell "cleared" from "never known" |
| Initial sensor pass | Absent: `_active_hazards` fills only from state-change events (`_subscribe_to_sensors`, S:1566; `async_setup` S:1217) |
| Contributor maps | `_binary_sensors` eid→hazard type (S:1052), `_numeric_sensors` eid→sensor type (S:1053), `_sensor_locations` eid→location (S:1054) |
| Safety CRITICAL dedup | `SUPPRESSION_WINDOWS[CRITICAL] = 1 min` (S:935) |
| ROC provenance in `notification_log` | **None** (db:1488-1503). Moot: binary `water_leak` is raised at HIGH (S:1870-1873), so every CRITICAL `water_leak` row is ROC (S:766, raised in the evaluate path S:1789-1824). `water_leak` is latch-only (§7A rule 3) |
| `acknowledge_matching_notifications` cutoff | No cutoff arg (db:5134); `acknowledge_all_criticals` has one (db:5167-5179) |
| `NM_LS_STOP_ON_CLEAR\|ls_clear\|clear_verdict` in `*.py` | none |

REUSE-or-BUILD (stop-on-clear):

| Piece | Verdict |
|---|---|
| Clear predicate | NEW `Safety.ls_clear_verdict(hazard_type, location) -> "active"\|"cleared"\|"unknown"`. `is_hazard_active` is NOT reused: its False conflates cleared, unknown and missing-coordinator (the R2/N1 failure) and it is the post-ACK gate, which stays unchanged |
| Contributor set | REUSED `_binary_sensors`, `_numeric_sensors`, `_sensor_locations` (S:1052-1054) |
| Per-contributor clear stamp | NEW `Safety._ls_clear_since: dict[eid, datetime]`, written in the existing state listener (S:1584) on every transition into the clear side, deleted on every move off it (before the early return at S:1592-1600), seeded at setup. `_hazard_clear_pending` is not reused: it exists only for keys in `_active_hazards`, which is empty after a restart (N1) |
| Numeric CO clear line | REUSED Safety's existing CO clear line (`CO_CLEAR_OFFSET_PPM`, S:264, applied by the numeric recovery path); the builder cites the helper |
| Hold | REUSED `HAZARD_MIN_HOLD_S` (S:270) as the floor; NEW NM-side `NM_LS_CLEAR_HOLD_S` (§10) |
| Row ack on clear | REUSED `acknowledge_matching_notifications` with a NEW optional `cutoff` arg (same semantics as db:5179) |
| Clear audit row | REUSED pre-acked `[audit]` row shape from the boot stale sweep (§8), `route_reason="ls_cleared"` |
| Promote/cooldown after a slot clear | REUSED §7 step 5 branch (`_load_ls_slot` / `_start_cooldown`) |

Config-first: no knob, option or operator action makes a second alarm repeat. The single slot is structural. No knob
stops an unacked LS alarm on clear today (D5 was never built).

## 1A. Constraints from the withdrawn stop-on-clear attempt

Every HIGH found against `PLANNING_safety_nm_refire.md` D5 and its neighbours, and how this design satisfies it.

| ID (source) | HIGH found | Constraint on this design | Met by |
|---|---|---|---|
| F2 (plan review) | The unacked loop never checks recovery, so the invariant's clear clause was false | The clear exit must be evaluated inside the repeat round, on every LS alarm, not only the post-ACK path | §7A: verdict per round for slot and every derived key |
| R1 (plan review) | Hold-aware predicate + 60 s dedup: ON, OFF, NM goes IDLE, ON again inside the dedup window, no re-page | A stop must happen only after a clear long enough that any relapse is outside every dedup window; a relapse after a stop must page as new | `NM_LS_CLEAR_HOLD_S` ≥ `HAZARD_MIN_HOLD_S` (300) > CRITICAL dedup (60 s, S:935); asserted by test. Rows acked with a cutoff so a relapse row stays live |
| R2 (plan review) | Fail-closed on empty key / boot race silenced a live pre-deploy alert | Empty or NULL hazard/location, Safety not ready, Safety missing or disabled: verdict `unknown`, never clear | §7A verdict rules 1-3 |
| N1 (plan review) | `_initial_evaluation_complete` did not mean sensors were read; after restart `_active_hazards={}` read as clear | The verdict must not read `_active_hazards` absence as clear; it reads live contributor states; readiness means "contributors enumerated and seeded from live state" | §7A: verdict from `hass.states` of enumerated contributors; `_ls_clear_ready` set only when room mapping, discovery, subscription and seeding all completed without exception (M2); a clear contributor with no stamp is `unknown`, never `active` (H2) |
| N1c (MED, carried) | Teardown window: flag True while dicts cleared | Readiness cleared first thing in teardown; disabled coordinator = `unknown` | §7A rule 2 |
| N2 (plan review) | Single slot: clear of the latest key silenced an earlier still-active alarm | Clear is per key; it may only remove the key whose own contributors cleared | §7A: per-key verdict; INV exit 4 is per K; this plan's DB-derived set |
| N3 / S2 (plan review) | Tests asserted log rows repeats never write | Observables must be real: send-call spies, the one round audit row (D2), the `ls_cleared` audit row, `acknowledged` flags | D7 tests |
| B-HIGH-1 (code review) | ROC humidity `water_leak` can be CRITICAL | A ROC leak must not be "cleared" by a dry binary leak sensor in the same room | §7A rule 3: `water_leak` never clears (every CRITICAL one is ROC); only smoke, CO and flooding clear |
| HIGH-1 (hazard-clear rev3 review) | Hold suppressed re-raise response for LS types | New code must not change Safety's raise/`is_new`/re-arm path (S:2478-2496) | §7A: Safety changes are read-side plus a listener stamp; non-goal |
| F1 (plan review) | Blast radius of policy flips understated | `is_hazard_active` semantics and the post-ACK path stay byte-identical | §7A: new predicate; §4 rows |
| Dead-sensor rule (operator) | | Unavailable/unknown is faulty equipment, never a clear | §7A rule 4 |

## 2. Falsifiable invariant

Definitions. An **LS alarm** is a key K = `_ls_key(coordinator_id, hazard_type, location)` with
`is_life_safety_hazard(hass, hazard)` and at least one `notification_log` row with `severity='CRITICAL'`,
`acknowledged=0`, `message != '[audit]'`, `COALESCE(dry_run,0)=0`.

**INV-LS-MULTI.** While NM is enabled and messaging is not suppressed, and the feature is on: if any LS alarm exists
whose newest row is older than `NM_LS_ORPHAN_GRACE_S`, then NM is ALERTING or REPEATING, and every repeat round
re-pages every LS alarm K to every recipient routed for K's hazard, and the next round is no later than K's own cadence
(computed at K's own age).

K leaves the repeat set **only** when one of these holds, and in no other reachable path:
1. **Ack.** An ack write sets `acknowledged=1` on all of K's non-dry-run rows. That happens only through an ack path
   whose authority covers K (section 7).
2. **Kill.** Messaging suppressed (kill switch) or NM `enabled` False. On resume, K re-enters (D4).
3. **Boot staleness ack (verified clear only; amended 2026-12-23, review D-M1, orchestrator decision).** At boot, K's
   newest row is older than `NM_RECOVERY_MAX_AGE_H` (0 = no bound) **and Safety's clear verdict for K is "cleared"**:
   recovery acks K's rows once and writes one pre-acked audit row (`route_reason="stale_on_boot"`). An old K whose
   verdict is "active" or "unknown" (including Safety not ready yet at boot, and every latch-only class: water leak,
   intruder, fire, freeze, extras) is NOT acked: it stays unacked and loads / repeats like any other alarm (fail-safe). This is an ack write, so DB truth
   equals alarm truth afterwards. There is one freshness rule: it applies at boot only, and every run-time derive
   (round, ack promote, trip-wire) uses the DB as-is.

4. **Verified clear** (Q1, `NM_LS_STOP_ON_CLEAR` True and `NM_LS_MULTI_ENABLED` True). In a repeat round,
   `Safety.ls_clear_verdict(K.hazard, K.location)` returns `"cleared"` (§7A: Safety ready and enabled, K's class is
   clearable, at least one contributor, every contributor in a definite clear state continuously for at least
   `NM_LS_CLEAR_HOLD_S`). NM then acks K's rows with timestamp ≤ the cutoff captured with the verdict, writes one
   pre-acked `ls_cleared` audit row, and drops K. Rows of K logged after the cutoff are not acked and keep K alive.

**Only `"cleared"` is an exit.** `"active"`, `"unknown"`, a raise, a missing or disabled Safety coordinator, an
unavailable/unknown sensor (faulty equipment), an empty key, and an intruder or other non-clearable class are never
exits. **Dry-run rows are not alarms.** **A DB read error is not an exit**: it never reads as "no other alarms" (§3,
§7, §9).

Clear corollary **INV-CLEAR-RELAPSE**: if K is dropped by exit 4 and any contributor returns to the hazard side at any
later time, a new page goes out (no dedup window can swallow it, because the clear lasted ≥ `NM_LS_CLEAR_HOLD_S` >
every CRITICAL dedup window).

D's break list: an LS newcomer of the same or a different key; a newcomer landing inside every await of
`async_acknowledge` and of the round; a safe word by a non-security person in both arrival orders (smoke-then-intruder,
intruder-then-smoke); a per-person hazard override routing one hazard only; restart with several keys and more than 50
unacked rows; the sensor restore after recovery; kill mid-round and kill-then-resume; `bulk_authority=None`; the cap
paths; `NM_REPEAT_LIFE_SAFETY_ONLY=False`; an extra LS hazard removed from config while unacked. Stop-on-clear
additions: a smoke detector flapping ON/OFF every 5-200 s; a contributor going unavailable while the others read clear;
restart with the detector still ON and with it OFF; a URA reload mid-round; Safety teardown during a round; two smokes
at two locations where only one clears; a ROC `water_leak` in a room that also has a dry binary leak sensor; a sensor unavailable at boot that then reads off; a clear that blips unavailable; a failed clear ack; a partial discovery; one dead leak sensor elsewhere under a single-room flooding alarm; a relapse
row landing inside the clear's ack await; an ack and a clear in the same round; a NULL-location row; intruder under a
smoke slot when the smoke clears.

INV-REPEAT-LS-ONLY unchanged: only LS keys are derived, listed or promoted.

## 3. Design

**The slot stays as today. Each repeat round derives the other unacked LS alarms from the DB.**

- **Derive.** `_derive_other_ls_alarms(database)`: call `get_unacked_critical_episodes()` (no LIMIT, dry-run excluded,
  grouped by normalised key; returns per key: `coordinator_id`, `hazard_type`, `location`, `first_ts`, `last_ts`, and
  the newest row's `id`, `title`, `message`). The DAO returns `None` on any error and `[]` only for a real empty result
  (unlike the swallow-to-`[]` idiom at db:5233-5235). The derive passes `None` through. Filter `is_life_safety_hazard`.
  Check slot liveness (below), then drop the slot's key from the "others" list. No run-time freshness filter (stale rows were acked at boot, §8). Sort newest `last_ts` first,
  tie on larger `id`.
- **Round** (`_repeat_alert`, NM:4347). After the existing top gates, capture `ep0 = _active_episode_id`, then derive.
  After the await, re-check `enabled`, `_messaging_suppressed`, state REPEATING and `_active_episode_id == ep0`; if any
  fails, return without sending (the new owner of the slot has its own timer). All line-building is in locals, so a
  kill between sends never leaves shared state half-built. Send one combined message per recipient per channel (Q3),
  routed per section 5. Renew each other alarm's panel lease, then the slot's (section 6). Recompute owner membership
  for each derived hazard. Set the cadence hint and reschedule.
  **Failure containment:** derive, compose, routing union, lease renewal and owner recompute sit in one
  `try/except Exception`. On `None` or an exception: log WARNING, send the slot exactly as today, keep the previous
  `_ls_others_min_interval_s`. `_schedule_repeat()` is reached on every path that passed the post-await guard (a
  `finally` around the new code). New code can never stop the slot's own repeats. The one exception is a verified
  clear of the slot's own key (§7A), which is an invariant exit, not a failure path.
  **Slot liveness:** the derive returns all LS keys including the slot's (the slot is excluded from the "others" list
  afterwards). If a successful derive does not contain the slot's key, the slot's rows were acked elsewhere (an ack or
  a clear that raced this slot): run the §7 step 5 branch (promote or cool down) instead of sending. A `None` derive
  skips this check and sends as today.
- **Cadence.** `_repeat_interval_for(hazard, created_at)` and `_age_s(created_at)` are the existing functions with the
  slot reads lifted to parameters; `_repeat_interval_for_active_alert()` and `_unacked_critical_age_s()` become slot
  wrappers. Each derived alarm's `created_at` is its `last_ts` (same rule recovery uses today, NM:8125; it errs young,
  which means faster). Next delay = min(slot interval, `_ls_others_min_interval_s`). `_ls_others_min_interval_s`
  (int | None) is a hint: set every round from the derived set; at an LS-over-LS preempt in `_enter_alerting` it is
  lowered to include the old slot's interval (sync, no await); cleared on COOLDOWN, IDLE, kill and teardown. Its only
  wrong direction is one round too fast.
- **Preempt.** `_enter_alerting` keeps today's slot replacement. When an LS newcomer replaces an LS slot of a different
  key, do **not** release the old lease (NM:3900-3912): its rows are still unacked and the next round renews it. A
  non-LS slot under `NM_REPEAT_LIFE_SAFETY_ONLY=False` keeps today's release.
- **Ack** (section 7): guard, then promote the newest remaining LS alarm via `_load_ls_slot`, else cool down.
- **Boot** (section 8): recovery uses the same derive and `_load_ls_slot`. One authority.
- **Resume:** `async_resume_messaging` (NM:1153) runs the loader when the state is IDLE. Turning NM `enabled` back on:
  the builder confirms whether that reloads the entry (recovery runs); if not, the same loader is called there (N10).
- **Retry:** `_ls_reload_unsub` is one tracked `async_call_later(NM_LS_RELOAD_RETRY_S)` that runs the loader when the
  state is not ALERTING/REPEATING. Armed when an ack-promote derive returns `None` (§7). Cancelled on `_enter_alerting`,
  kill, teardown and re-arm. If the loader's derive returns `None` again, it re-arms.

`_load_ls_slot(entry, *, reason)` checklist (tested per field). Order matters (N6). (1) `await
_restore_ls_owner_membership(hazard)` first, since it is the only await. (2) Re-check the caller's guard (episode id and
state unchanged since the caller captured them); if it fails, return without writing. (3) Synchronously:
`_alert_state = REPEATING`; build `_active_alert_data` exactly like NM:8116-8129 from the entry (title/message/hazard/
location of the newest row, `created_at = last_ts`, `repeat_count = 0`, no snapshot); mint `episode_id` in the NM:3926
format and set `_active_episode_id`; no light pattern; dispatch `SIGNAL_NM_ALERT_STATE_CHANGED`; `_schedule_repeat()`
measured from now; log INFO with `reason` (`boot`/`ack_promote`/`resume`/`retry`).

`_ls_key(coord, hazard, location) = (str(coord or ''), str(hazard or '').lower(), str(location or ''))`. Used by the
DAO grouping (SQL `coordinator_id, LOWER(COALESCE(hazard_type,'')), COALESCE(location,'')`), slot exclusion, promote,
recovery and the trip-wire. No raw tuple compares anywhere.

**Rejected or parked (marginal-benefit pushback):**
1. *In-memory LS backlog* (first draft). Five sync points with DB truth (preempt, ack, recovery, registry cancel, kill)
   produced most review HIGHs. **Parked.** Revival trigger: a measured need for per-alarm in-memory fields on non-slot
   alarms (snapshot, repeat_count), or the D0/D5 read showing in loop latency (>50 ms p95 per round).
2. *Per-alarm timers and messages.* Doubles phone volume; repeats are already 65% of pushes. Rejected.
3. *First alarm keeps the slot, newcomer pages once.* The newcomer never repeats. Rejected.
4. *Generic multi-alert for all CRITICALs.* Violates INV-REPEAT-LS-ONLY. Stays parked under NM-MULTI-ALERT-TRACKING-1.
5. *Per-episode cooldown/re-evaluate after a partial ack.* Parked. Revival: an acked LS hazard measured persisting past
   cooldown while another LS alarm repeated.
6. *Self-healing trip-wire* (load the slot when it fires). Parked: detection first. Revival: one real trip-wire fire.

Size: about 120-170 production lines (one DAO, one optional DAO arg, three helpers, edits in round/ack/recovery/resume/
preempt/safe-word) plus about 90-130 for stop-on-clear (Safety verdict + stamps, round partition, all-clear, cutoff arg,
trip-wire) plus tests.

## 4. Emission and decision sites

| Site | Line | Verdict |
|---|---|---|
| init | NM:653 | add `_ls_others_min_interval_s = None`, trip-wire timer/stamps |
| kill switch | NM:1125, 1148-1149 | clear hint, cancel trip-wire timer; invariant exit 2 |
| `restore_persistence_state` | NM:1421-1445, 1493, 1536-1561 | **unchanged**. Only runs when NM is IDLE (`sensor.py:9930`), i.e. recovery found no LS alarm. No membership state to restore |
| teardown | NM:2056-2066 | clear hint, cancel trip-wire timer |
| `_enter_alerting` | NM:3900-3912, 3922-3969 | preempt lease rule + hint lowering (section 3) |
| `_schedule_repeat` | NM:4006 | min with hint |
| `_cap_repeat_home` | NM:4146-4241 | unchanged; never LS |
| options re-arm | NM:4287 | unchanged; uses hint via `_schedule_repeat` |
| `_repeat_alert` | NM:4347-4600 | derive, guard, combined send, leases, owner, hint |
| `async_acknowledge` | NM:4637-4795 | guard + promote (section 7) |
| `_start_cooldown` | NM:4826-4840 | clear hint; arm trip-wire check |
| `_cooldown_expired` / `_re_evaluate_hazard` | NM:4895, 4904, 4943 | unchanged; IDLE writes arm trip-wire check |
| safe word deny gate | NM:~5484-5500 | per-alarm authority (section 7) |
| recovery | NM:8013-8162 | derive + `_load_ls_slot`; arm trip-wire check |
| resume | NM:1153 | loader when IDLE |
| round clear partition | `_repeat_alert` (NM:4347-4600) | verdict per key, cutoff, ack + `ls_cleared` audit, slot-clear branch, all-clear text (§7A) |
| `acknowledge_matching_notifications` | db:5134 | NEW optional `cutoff`; when `cutoff` is given it returns `True` on success, `False` on error (today it swallows and returns `None`, db:5134-5163); no-cutoff callers unchanged |
| Safety `async_setup` | S:1217-1290 | seed `_ls_clear_since`; set `_ls_clear_ready` only if `_build_room_mappings`, `_discover_sensors`, `_subscribe_to_sensors` and the seed all ran without exception (inside the non-fatal `try/except`, S:1270-1290); else log the reason |
| Safety state listener | S:1584 | stamp `_ls_clear_since` on any transition into clear from non-clear/missing/unstamped; delete on any move off clear; the delete sits **before** the unavailable early return (S:1592-1600) |
| Safety `async_teardown` | S:3481 | `_ls_clear_ready = False` first statement |
| Safety `is_hazard_active` | S:3447 | **unchanged** (post-ACK gate) |
| Safety raise path | S:2478-2500 | **unchanged** (HIGH-1 constraint) |
| NM post-ACK `_re_evaluate_hazard` | NM:4913-4921 | **unchanged** |

The builder pastes `grep -n "_active_alert_data =\|_alert_state =\|_active_episode_id =\|_repeat_unsub ="` with a
verdict per line in the PR.

## 5. Routing (BP n/a, C-M1)

Per recipient P in the round: for each alarm A (slot first, then derived), `chan(P, A) = gate(A) ∩ route(P, A)`, where
`gate(A) = _gate_channels_for_notify(persons, CRITICAL, A.hazard, A.coord)` (NM:6338) and
`route(P, A) = _route_for_recipient(P, A.hazard, CRITICAL)` (NM:6618), DND via `_recipient_bypasses_dnd(P, A.hazard,
CRITICAL)` (LS always bypasses). P's channels = union of `chan(P, A)`. P's message: headline = the slot if routed to P,
else P's newest routed alarm; body = headline text plus `Also unacked: <Hazard>, <Location> (<age>)` for P's other
routed alarms, newest first, at most `NM_LS_ALSO_LINE_MAX` entries, then `and N more`. Alarms not routed to P are not
shown to P. P can gain a channel only because of a derived alarm. The slot's snapshot attaches only when the slot is P's
headline. The DND check is moot for LS alarms, which always bypass it; it is kept only for code symmetry. TTS and other
house-level channels follow the slot as today (unchanged), with the count appended. The
owner-fallback loop (NM:4493) sends to owner members with every alarm listed. Exterior/cap guards act on the slot only
and never on LS.

## 6. Panel leases (BP HIGH-5, C-L1)

Every round renews the lease of every LS alarm: each derived alarm via `_schedule_panel_delivery(..., log_row=False)`,
then the slot last so the slot stays the most recent retarget. The builder confirms in `_schedule_panel_delivery`
(NM:8464) that leases are per id and coexist, and states the observed panel behaviour in the PR; if retarget shows only
the last call, that is the slot (intended). Acked alarms are released by `_ack_all_criticals_and_release` (returns the
distinct episodes) and by the slot release at NM:4708. Test advances the clock past the lease TTL.

## 7. Ack (Q2: one ack clears every alarm you may clear)

`async_acknowledge` changes:
1. Before the first await, next to `ack_cutoff`: capture `ep0 = _active_episode_id`.
2. Slot DB ack is location-aware: `acknowledge_notification(coord, hazard, location=...)` (new optional arg, same
   `COALESCE(location,'') = ?` as db:5157); `acknowledge_matching_notifications` unchanged. A slot ack can no longer ack
   smoke:Hallway when acking smoke:Kitchen (BP MED-4, C-L5).
3. Remove `_clear_ls_owner_episode()` from its place at NM:4693. It runs only inside the cooldown and promote branches of
   step 5, after the guard and after the derive re-check. A newcomer that took the slot during the awaits keeps the owner
   membership its `_enter_alerting` added (INV-LS-OWNER).
4. After the sweep and audit row (rows unchanged), **guard**: if `_active_episode_id != ep0` or state not in
   (ALERTING, REPEATING), the slot moved during the awaits (newcomer or concurrent ack): no cooldown, no promote,
   no owner clear, return. The newcomer's own timer runs. Same rule as NM:4235-4241.
5. Derive the remaining LS alarms (no slot exclusion needed; the slot rows are acked). Re-check the guard after that
   await. Then exactly one of:
   - **Non-empty:** clear owner membership, then `_load_ls_slot(newest, reason="ack_promote")`. Stay REPEATING, no
     cooldown.
   - **Empty (`[]`):** clear owner membership, then `_start_cooldown()` as today.
   - **Unknown (`None`):** retry the derive once inline (with the guard re-checked). If still `None`, clear owner
     membership, `_start_cooldown()`, and arm `_ls_reload_unsub`. The retry promotes any surviving alarm as soon as the
     DB answers. Never treat `None` as empty.
6. Ack reply/announcement names the acked alarm(s) and, if any remain, `still repeating: <hazard, location>`.

Authority, evaluated per alarm (BP MED-5, C-M2). Today: button, service, companion and authorized safe word are
`BULK_ACK_TRUSTED`; other safe words are `BULK_ACK_NON_SECURITY`; plain `ack` (NM:5610) cannot ack CRITICAL; the safe
word deny gate checks the slot hazard only. New rule at the deny gate: if the person is denied for the slot hazard but
`_is_authorized_to_ack(person, A.hazard)` holds for at least one derived alarm, run
`_ack_all_criticals_and_release(BULK_ACK_NON_SECURITY, cutoff)` without touching the slot (the slot's rows are
security-class, so excluded), reply `Acknowledged: <those>. Still repeating: <slot> (needs security authority)`, and
keep repeating. This equals per-alarm authority because `_is_authorized_to_ack` denies exactly `NM_SECURITY_ACK_HAZARDS`
(NM:4599); the builder asserts that equivalence in a test so a future change to either breaks loudly. Plain
`bulk_authority=None` acks the slot only; the rest keep repeating and one is promoted.

## 7A. Stop on clear (Q1, operator 2026-12-23)

**Producer: `Safety.ls_clear_verdict(hazard_type, location)`** (new, sync, no await, no DB). Rules in order; the first
that matches decides:
1. Empty/NULL `hazard_type` or `location`, or Safety absent from `coordinator_manager.coordinators`, or Safety not
   `enabled`: `"unknown"` (R2, N1c).
2. `_ls_clear_ready` is False: `"unknown"`. It is set True only when setup completed cleanly (below), and set False as the **first** statement of `async_teardown` (N1,
   N1c).
3. Class not clearable: `"unknown"`. **Clearable classes:** `smoke`, `carbon_monoxide`, `flooding` only. **Never
   clearable (latch until ack):** `water_leak` (binary leak is raised at HIGH, S:1870-1873, so every CRITICAL
   `water_leak` is a ROC humidity rise, S:766, and a dry leak sensor proves nothing about it), `intruder` (Security; an intruder who
   leaves view is not a verified safe house), `fire` (never emitted by Safety, `PLANNING_safety_nm_refire.md:103`), `freeze_risk` (numeric with
   hysteresis owned by Safety; out of scope), every operator extras token (`CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS`), and any
   coordinator other than Safety.
4. Contributors C = Safety-discovered sensors whose type matches the hazard and whose `_sensor_locations` equals
   `location`. `flooding`: binary leak sensors. If `location` contains `", "` it is the multi-room joined form (sorted
   join, S:1923) and C = every binary leak sensor in the house; otherwise it is the sustained single-room key
   (S:1939-1953) and C = that room's leak sensors only, so a dead sensor elsewhere does not latch it.
   `C` empty: `"unknown"` (a renamed room or a row whose location no sensor maps to latches).
5. For each c in C: `hass.states.get(c)` is None or in `_UNAVAILABLE_STATES` (S:71): `"unknown"` (dead sensor is
   faulty equipment, never a clear). On the hazard side: `"active"`. Binary: `on`. Numeric CO: hazard side means
   value > (the lowest band at which Safety raises CO, from `NUMERIC_THRESHOLDS`) − `CO_CLEAR_OFFSET_PPM`, both read
   from the existing constants (no copy).
   Also `"active"` if `_active_hazards` holds the key (or its `:roc` twin) with non-empty `_hazard_raising_sensors`.
6. Any c reads clear but has no `_ls_clear_since` stamp: `"unknown"` with reason `unstamped` (a defect: the
   stamping missed a transition). Counted by the trip-wire, never `"active"` (that would be a silent latch).
7. Every c reads clear and `now - _ls_clear_since[c] >= NM_LS_CLEAR_HOLD_S` for all c: `"cleared"`. Otherwise
   `"active"` (clear but not yet held).

`_ls_clear_since[c]` is written in `_async_sensor_state_changed` (S:1584): any transition **into** the clear side
from a non-clear prior (hazard, unavailable/unknown, `old_state is None`, or no existing stamp) stamps `now`; any move
**off** the clear side (hazard or unavailable/unknown) deletes the stamp. The delete sits **before** the listener's
unavailable early return (S:1592-1600). A numeric value change that stays on the clear side does not restamp. This
covers a sensor unavailable at boot that later reads off, and a clear that blips unavailable and returns. Seeding at setup: every contributor reading clear gets `now` (boot time), so a hazard that cleared while HA
was down clears `NM_LS_CLEAR_HOLD_S` after Safety setup, not at once; until then it re-pages. A contributor that reads
hazard or unavailable at setup gets no stamp (it is stamped when it later reads clear).

`_ls_clear_ready` is set only when `_build_room_mappings`, `_discover_sensors`, `_subscribe_to_sensors` and the seed
loop all completed without an exception (discovery sits in a non-fatal `try/except`, S:1270-1290); otherwise it stays
False and a WARNING names the step. A partial discovery can then never let a subset of contributors stand in for all. No call into Safety's raise path, `is_new`, `_hazard_clear_pending` or
`is_hazard_active` changes.

**Flap (debounce).** A detector chattering ON/OFF never holds clear for `NM_LS_CLEAR_HOLD_S` (each ON deletes the
stamp), so the alarm keeps repeating and is never stopped and restarted. A detector that stays OFF ≥ the hold and then
relapses pages as a new alarm: the relapse is ≥ 300 s after the last ON, outside Safety's 60 s CRITICAL dedup (S:935),
and `_respond_to_hazard` sees `is_new` (the key popped, or `had_pending_clear` re-arm, S:2495). Accepted cost: one new
page per relapse with a ≥ 5 min gap; each is a real episode.

**Consumer: the repeat round** (`_repeat_alert`, after the derive and the post-await guard, before compose). In one
synchronous block: capture `clear_cutoff = utcnow()`, then evaluate the verdict for the slot key and every derived key.
Partition into `cleared` and `live`. No await between verdict and cutoff. Then:
1. For each cleared key: `ok = await acknowledge_matching_notifications(coord, hazard, location,
   cutoff=clear_cutoff)` (new optional arg). If `ok` is not `True`: WARNING, the key moves back to `live` for this
   round (no audit row, no all-clear, no drop), so a failing DB cannot loop all-clear messages. If `True`: write one
   pre-acked `[audit]` row (`route_reason="ls_cleared"`, `acknowledged=1`, slot
   location). After every await, re-check the round guard (`enabled`, `_messaging_suppressed`, state, `ep0`); on
   failure return (the new owner has its timer). Release each cleared key's panel lease.
2. If the slot key cleared: no slot send; run the §7 step 5 branch (re-derive, then promote newest live, cool down on
   `[]`, retry on `None`). Light pattern and TTS stop exactly as on ack (the same release call).
3. Otherwise compose the round from `live` only (§5).
4. **All-clear message:** one per recipient per round, listing every key cleared this round, sent only to recipients
   who were paged for that key **in its current episode** (`_ls_paged_this_boot[key]`, in-memory, filled by each
   round's sends; the key is popped on every exit: ack, clear, boot stale sweep; whole dict cleared on teardown). Text: `All clear: Smoke, Kitchen (cleared 14:32, no ack needed)`, plus `Still repeating: ...`
   when live alarms remain (then it rides in the round's combined message instead of a separate send). Channels: the
   channels that recipient received for that key in its last round, no TTS, no lights, bypassing DND (they were
   already woken). Sent through the per-channel senders, not `async_notify` CRITICAL, so it can never enter
   `_enter_alerting`. Keys cleared at boot before any round paged them produce the audit row only (silent). Knob
   `NM_LS_ALL_CLEAR_NOTIFY`.

**Races.**
- *Clear vs ack:* both write `acknowledged=1`; writes are idempotent. If an ack lands during the clear's ack await,
  the round's post-await `ep0` re-check fails and the round returns; the ack path's own guard and step 5 decide. If
  the clear promotes first, the ack path sees `ep0` moved and returns; if that ack's sweep also acked the promoted
  alarm, the next round's slot-liveness check (§3) promotes again or cools down. No zombie slot.
- *Clear vs same-key relapse:* the relapse row is newer than `clear_cutoff` and stays unacked; its `_enter_alerting`
  takes the slot (`ep0` moves). If the relapse arrives after the round, the next derive lists it and the verdict reads
  `"active"`.
- *Clear vs different-key newcomer:* newcomer takes the slot during an await; guard returns; the newcomer's round
  re-evaluates the cleared key (already acked, absent).
- *Clear vs kill:* guard returns; nothing half-sent (locals only).
- *Clock step:* `timestamp <= cutoff` compares µs `utcnow()` strings; a same-second relapse is fine. An NTP step
  backwards between the cutoff and a relapse insert could ack the relapse. Accepted (L3); the relapse's own
  `_enter_alerting` still pages once and its next row is live.

**Restart.** Recovery (§8) loads the slot as before; no verdict at boot. Clears happen in rounds only, and need
`_ls_clear_ready` plus the hold measured from Safety setup. A detector still ON at boot reads `"active"` from live
state even though `_active_hazards` is empty (the parked `SAFETY-NO-INITIAL-SENSOR-PASS-1` gap does not reach this
path). A hazard that cleared while HA was down: re-pages for about `NM_LS_CLEAR_HOLD_S`, then clears silently (no one
was paged this boot) with an audit row. The boot stale sweep (§8) is unchanged.

**Fire check (producer).** There is no clear signal to count. Measured history of the inputs is item D0b (§11); not
measured in this amendment (HA MCP unavailable this session). Both houses run URA (the earlier "URA disabled at
Wigton" line was wrong: Wigton has live rows through 2026-12-23 and 22 config entries, but no smoke or leak sensors
configured, so every clearable key there resolves to C empty). Live Madrone retention has no CRITICAL smoke, CO or
flooding rows, so the clear path has never had an input in the window; D0b measures both houses.
**Zero-fire trip-wire:** a WARNING anomaly `nm.ls_clear_unknown_persistent` when a key of a **clearable** class
(rule 3) has been `"unknown"` for reason 4, 5 or 6 (no contributors, a dead contributor, or `unstamped`) for
`NM_LS_CLEAR_UNKNOWN_WARN_S` while unacked. Latch-only classes (water_leak, intruder, fire, freeze_risk, extras)
never count, so intended latches cause no noise;
one HIGH notify per key set per `NM_LS_ORPHAN_RENOTIFY_S`. Diagnostics count verdicts by result (D6).

**Forward trace.** Verdict → round partition → row ack + audit row → slot promote/cooldown → lease release, light/TTS
stop → all-clear message. Post-ACK `_re_evaluate_hazard` (NM:4913-4921) still reads `is_hazard_active` (unchanged).

**Consumer table.** The only consumer of `ls_clear_verdict` is the repeat round (trust decision). D6 diagnostics read
the verdict counters (display). No other caller; the builder pastes `grep -n ls_clear_verdict`.

## 8. Boot, restore and resume (BP HIGH-4, C-H3, C-M3, C-M6)

One authority: **recovery** (NM:1875, at setup, before the sensor restore). First, the **stale sweep**: for every LS key
whose `last_ts` is older than `NM_RECOVERY_MAX_AGE_H` (0 = off; an unparseable timestamp counts as fresh, as at
NM:8096-8100) **and whose Safety clear verdict is "cleared"** (amended for review D-M1; otherwise the key is kept and
treated as fresh), ack its rows via `acknowledge_matching_notifications` and write one pre-acked `[audit]` row
(`route_reason="stale_on_boot"`, `acknowledged=1`) per key. This replaces today's skip-only behaviour (NM:8086-8095),
which left stale rows unacked (the NM:8066-8069 comment records 326 of them). After that sweep, every remaining unacked
LS row is an alarm, so the round, ack promote, trip-wire and live counts share one rule. If the stale-sweep derive
returns `None`, nothing is acked and the loader is retried via `_ls_reload_unsub`. Then recovery derives the
remaining LS alarms and loads the newest via `_load_ls_slot(reason="boot")`, which
mints `episode_id` (fixes the missing id at NM:8116). The others are listed by the first round. If no fresh LS alarm
exists, today's non-LS branch (NM:8040-8060 drop+ack, 8151 cooldown) runs unchanged. The sensor restore
(`sensor.py:9930`) is skipped whenever recovery loaded a slot, so it never writes slot state over it; nothing in the
plan writes slot data from the persisted dict. The registry-cancel block (NM:1536-1561) is not extended (dead for
recovered slots; the DB `acknowledged=0` filter is the primary guard, as the NM:8104 comment says). No test may reach it
by a direct call as proof of boot behaviour. Run-time derives (round, ack, trip-wire) apply no freshness bound, which is
consistent because the boot sweep already acked stale rows.

Resume: if IDLE after `async_resume_messaging`, run the loader (no stale sweep: the rows were live when killed).

## 9. Trip-wire (BP HIGH-3, C-M5)

`_check_ls_unrepeated()`: armed as a one-shot `async_call_later(NM_LS_ORPHAN_GRACE_S)` (tracked unsub, cancelled on
`_enter_alerting`, kill, teardown, re-arm) on every entry to COOLDOWN or IDLE (NM:4829, 4840, 4904, 4943) and after
recovery and resume. When it runs: if the feature is off, NM disabled or messaging suppressed, return. If state is
ALERTING, REPEATING or RE_EVALUATE (which awaits `async_notify`, NM:4898-4950), re-arm and return. Derive LS alarms
whose newest row is older than the grace. If the derive returns `None`, re-arm and return; it never concludes "no
orphans" from an error. If any alarms are found:
write a WARNING `AnomalyEvent` (`coordinator="notification"`, `type="nm.ls_alarm_unrepeated"`, payload = keys and
ages) and send **one HIGH** notify through `async_notify` (never CRITICAL, so it cannot enter `_enter_alerting` and does
not depend on the repeat path). Dedup: the frozenset of keys; same set not re-raised within
`NM_LS_ORPHAN_RENOTIFY_S`. No overflow exists to exempt (the set is never capped; only the text is). Also checked at the
end of each round: a derived key that the round could not route to anyone counts in the anomaly payload as
`unrouted` (the owner fallback should prevent it).

## 10. Knobs

| Name | Rung | Default | Why / kill |
|---|---|---|---|
| `NM_LS_MULTI_ENABLED` | module const near `NM_REPEAT_LIFE_SAFETY_ONLY` (NM:505) | `True` | Life-safety behaviour changes only by reviewed code. `False` disables: the derive, the "Also unacked" line, union routing, other-lease renewal, the LS-over-LS lease keep, the cadence hint, ack promote and its retry, the per-alarm safe-word branch, the boot stale sweep and multi-key recovery (recovery takes today's path), the resume load, the trip-wire, and stop-on-clear (§7A). **Always-on fixes, NOT gated (deliberately changed even when False):** the `ep0` ack race guard (outcome REPEATING instead of COOLDOWN), the owner-clear move into the post-guard branches, the location-aware slot ack, the episode id minted at recovery, the cadence functions lifted to parameters (same values for the slot), and the D6 diagnostics/sensor attributes. So `False` is byte-identical to today **except** in those six places |
| `NM_LS_RELOAD_RETRY_S` | module const | `30` | Retry after an ack-promote or boot derive returns `None`. Matches the fastest LS cadence. `0` = no retry (the trip-wire still re-arms) |
| `NM_LS_ALSO_LINE_MAX` | module const | `5` | Caps message length only; cadence and ack set are never capped. `0` = only `and N more` |
| `NM_LS_ORPHAN_GRACE_S` | module const | `120` | Gap between row logging and `_enter_alerting` across send awaits. `0` = trip-wire off |
| `NM_LS_ORPHAN_RENOTIFY_S` | module const | `3600` | One HIGH per stuck key set per hour; bounded noise |
| `NM_RECOVERY_MAX_AGE_H` | REUSED (NM:430) | `24.0` | Boot-only bound; unchanged |
| `NM_LS_STOP_ON_CLEAR` | module const next to `NM_LS_MULTI_ENABLED` | `True` (operator Q1) | Stop on verified clear. `False` = latch until ack: no verdict calls, no clear partition, no all-clear, no `ls_cleared` rows; behaviour equals this plan without §7A. Effective only when `NM_LS_MULTI_ENABLED` is True (a slot-only clear is the N2 failure). Safety-side stamping runs regardless (read-only bookkeeping) |
| `NM_LS_CLEAR_HOLD_S` | module const | `300` | Continuous clear time per contributor before a stop. Floor: must be ≥ `HAZARD_MIN_HOLD_S` and > the CRITICAL dedup window (60 s); a test asserts both, so a later edit that breaks INV-CLEAR-RELAPSE fails loudly. Rung 1: life-safety semantics change only by review |
| `NM_LS_ALL_CLEAR_NOTIFY` | module const | `True` | `False` = clear stops repeats with the audit row only, no message |
| `NM_LS_CLEAR_UNKNOWN_WARN_S` | module const | `1800` | How long a key may sit `unknown` (dead or unmapped contributor) before the faulty-equipment anomaly. `0` = off |

## 11. Deliverables

### D0: Probe (go/no-go)
Read-only `ssh ha "python3 -"` script on the live DB: `notification_log` row count; count of CRITICAL `acknowledged=0`
rows and of those with `dry_run=1`; distinct unacked keys; unacked **LS** keys by age band of `last_ts` (<1 h, 1-24 h,
>24 h; the >24 h band is what the first boot stale sweep will ack, and the README states the number); timing of the exact
grouped D1 query, a full scan because `acknowledged` has no index (db:1504-1507), at the live row count (10 runs). Gate:
p95 < 50 ms, else
the builder caches the derived set per round and the plan is amended before build.
- **Verify:** numbers pasted in this doc's appendix before build.

### D0b: Clear-input probe (stop-on-clear go/no-go)
Read-only recorder + URA DB script at **both houses** (Madrone and Wigton; Wigton's expected inventory is zero smoke
and leak sensors, which the probe confirms, along with the fact that the trip-wire will not page Wigton for a
latch-only class). Over the recorder window: for every Safety-discovered smoke, CO and binary leak sensor (entity list from the live Safety diagnostics, not
from names): count hazard→clear transitions; histogram of clear durations before the next hazard (<60 s, 60-300 s,
>300 s); count and duration of unavailable/unknown spells. From `notification_log`: LS CRITICAL episodes per hazard,
time from first row to ack, and how many currently unacked LS keys have all contributors reading clear now (these will
auto-clear about `NM_LS_CLEAR_HOLD_S` after the deploy restart; the README states the number). Gate: if any sensor shows >300 s clear gaps followed by relapse more
than 3 times a day, raise `NM_LS_CLEAR_HOLD_S` before build (amend §10).
- **Verify:** numbers pasted in the appendix before build.

### D1: DAO + key + parameterised cadence
`get_unacked_critical_episodes()` (no LIMIT, dry-run excluded, grouped by normalised key, newest row fields);
`acknowledge_notification(..., location=None)`; `_ls_key`; `_repeat_interval_for(hazard, created_at)`, `_age_s`.
- **Verify:** with 60 unacked rows across 6 keys (12 rows each), all 6 keys return; `get_active_criticals()` would
  return 50 rows and miss keys (discriminates against reuse of the bounded read).
- **Verify:** `None` location and `''` location, `Smoke` and `smoke`, collapse to one key.
- **Verify:** the DAO returns `None` when the DB raises and `[]` on an empty table (two distinguishable values).
- **Test:** `test_unacked_episodes_none_on_error_empty_on_empty`, `test_unacked_episodes_unbounded_over_50_rows`, `test_unacked_episodes_excludes_dry_run_and_audit`,
  `test_ls_key_normalises_case_and_none`, `test_slot_ack_does_not_ack_same_hazard_other_location`,
  `test_backlogged_fast_start_uses_its_own_age`, `test_slot_interval_wrapper_unchanged`.

### D2: Combined round + cadence + leases + routing
- **Verify:** smoke:Kitchen then leak:Laundry: slot = leak; the round body has the leak text plus
  `Also unacked: Smoke, Kitchen`. Old code: no smoke line. A per-alarm-loop bug: two sends per channel.
- **Verify:** exactly **one** audit row per round, as today (NM:4532-4550: one row per resend, channels comma-joined).
  Its `channel` field is the sorted union of channels fired across all recipients, including channels gained only
  through a derived alarm. Its `hazard_type`/`location` are the slot's. A per-alarm loop gives N rows. `_repeat_home`
  budgeting is unchanged (never applies to LS).
- **Verify:** DAO raises, then returns `None`: the slot is still sent and the next repeat is scheduled. Under an
  unwrapped build, no further repeats.
- **Verify:** intruder (30 s) as the other alarm under a smoke slot on "standard" repeats at 30 s, including the first
  round after preempt (hint).
- **Verify:** P with override `intruder/CRITICAL -> {imessage}` and nothing for smoke, slot smoke, other intruder: P gets
  an iMessage whose headline is the intruder; Q routed only for smoke does not see the intruder line.
- **Verify:** after lease TTL elapses, both leases are live.
- **Test:** `test_round_derive_error_slot_still_repeats` (mutation target: the fallback),
  `test_round_lists_other_ls_once_per_channel`, `test_round_one_audit_row_channel_union`,
  `test_cadence_min_includes_other_alarm`, `test_first_round_after_preempt_uses_hint`,
  `test_round_routes_union_per_recipient`, `test_round_renews_every_ls_lease_past_ttl`,
  `test_preempt_ls_over_ls_keeps_old_lease`, `test_also_line_cap_keeps_cadence_set`,
  `test_kill_during_round_derive_await_sends_nothing`, `test_newcomer_during_round_derive_await_returns`,
  `test_owner_fallback_round_lists_all`, `test_non_ls_newcomer_still_held_by_ls_slot`.

### D3: Ack guard, promote, per-alarm authority
- **Verify:** button ack with smoke and leak unacked: all rows acked, cooldown. Under the bug: one survives.
- **Verify:** LS newcomer whose `_enter_alerting` runs inside each ack await (hook in `acknowledge_notification`,
  `acknowledge_matching_notifications`, the bulk sweep, the derive): newcomer stays REPEATING with its timer; no
  cooldown; its rows unacked; owner membership that the newcomer's `_enter_alerting` added survives. Today: COOLDOWN.
- **Verify:** conservative ack with another alarm unacked, promote derive returns `None` twice: cooldown, retry armed;
  when the DB answers, the other alarm is promoted and REPEATING. Under a None-as-empty bug, it stays silent.
- **Verify:** `bulk_authority=None` with two alarms: slot acked, the other promoted, state REPEATING, new
  `_active_episode_id`, owner membership recomputed, no light pattern, signal dispatched.
- **Verify:** non-security safe word, smoke slot + intruder other: smoke acked, intruder promoted. Intruder slot + smoke
  other: smoke acked, intruder still slot and repeating, reply names it.
- **Test:** `test_trusted_ack_clears_all_ls`, `test_ls_newcomer_during_ack_await_keeps_repeating` (parametrised over
  the four awaits, asserting owner membership), `test_ack_promote_derive_error_does_not_lose_other_alarm`,
  `test_retry_timer_cancelled_on_enter_alerting_kill_teardown`, `test_load_ls_slot_newcomer_during_owner_await`,
  `test_ack_promote_fields`, `test_conservative_ack_promotes_rest`,
  `test_nonsecurity_safe_word_smoke_then_intruder`, `test_nonsecurity_safe_word_intruder_then_smoke`,
  `test_authority_equals_security_hazard_set`, `test_owner_ids_cleared_then_rederived_on_promote`,
  `test_ack_reply_names_still_repeating`.

### D4: Boot recovery and resume
- **Verify:** restart with 3 keys (one stale > 24 h, two fresh, one fresh with 4 same-key sibling rows) and >50 total
  rows: the stale key's rows are acked, with exactly one `stale_on_boot` audit row; slot = newest fresh key with a minted
  episode id; the first round lists the other fresh key once; the stale key is never listed or promoted, even after the
  slot is acked. With `NM_RECOVERY_MAX_AGE_H=0`, nothing is swept and the old key is listed.
- **Verify:** sensor restore after recovery is skipped (NM not IDLE); no key in slot and line twice.
- **Verify:** kill with two alarms, resume: REPEATING with both.
- **Test:** `test_stale_ls_never_promoted_or_listed`, `test_boot_stale_sweep_audit_row`,
  `test_boot_derive_error_acks_nothing_and_retries`, `test_recovery_loads_newest_fresh_ls_and_lists_rest`, `test_recovery_over_50_rows`,
  `test_recovery_mints_episode_id`, `test_restore_after_recovery_no_duplicate_key` (drives setup order, not a direct
  call), `test_resume_reloads_unacked_ls`, `test_recovery_non_ls_branch_unchanged`.

### D5: Trip-wire
- **Verify:** force COOLDOWN with an unacked LS row older than grace (inject a wrong cooldown): one WARNING anomaly
  `nm.ls_alarm_unrepeated` and one HIGH notify, not repeated within `NM_LS_ORPHAN_RENOTIFY_S`. With the row younger
  than grace: nothing. Feature off, or grace 0: nothing.
- **Verify:** derive returns `None`: no anomaly, timer re-armed. State RE_EVALUATE: no anomaly, re-armed.
- **Test:** `test_tripwire_rearms_on_derive_none`, `test_tripwire_rearms_in_re_evaluate`,
  `test_tripwire_fires_on_cooldown_with_unacked_ls`, `test_tripwire_respects_grace`,
  `test_tripwire_not_critical_no_reentry`, `test_tripwire_timer_cancelled_on_enter_alerting_and_teardown`,
  `test_tripwire_ignores_dry_run_rows`.

### D7: Stop on clear (§7A)
- **Verify:** smoke:Kitchen REPEATING; detector OFF and held 300 s: next round acks Kitchen rows ≤ cutoff, writes one
  `ls_cleared` audit row, sends one all-clear to the recipients paged this boot, state COOLDOWN then IDLE. Under
  latch (`NM_LS_STOP_ON_CLEAR=False`): keeps repeating. Under a hold bug (stop on first OFF): stops at the first round
  after OFF; the test asserts no stop at 299 s.
- **Verify (flap):** OFF/ON every 20 s for 30 min: zero stops, zero all-clear messages, repeats continue at cadence.
  OFF 310 s then ON: one stop, then a new page within one Safety event (not swallowed by dedup).
- **Verify (dead):** detector goes `unavailable` while the alarm is unacked: verdict `unknown`, repeats continue;
  after `NM_LS_CLEAR_UNKNOWN_WARN_S`, one `nm.ls_clear_unknown_persistent` anomaly. Returns `off`: hold counts from
  the return.
- **Verify (N2):** smoke:Kitchen and smoke:Garage unacked; Garage clears: Garage acked, Kitchen still repeating (slot
  or derived). Under a slot-only clear: Kitchen stops.
- **Verify (N1):** restart with Kitchen detector still `on` and `_active_hazards` empty: verdict `active`, repeats.
  Restart with it `off`: repeats until setup + 300 s, then clears silently (no all-clear; audit row present).
- **Verify (water_leak):** ROC CRITICAL `water_leak` in a room with a dry binary leak sensor, hold elapsed: verdict
  `unknown`, repeats continue.
- **Verify (H2):** sensor `unavailable` at boot, then `off`: stamped at the `off`, clears after the hold. Clear sensor
  blips `unavailable` then `off`: hold restarts at the `off`. A clear contributor with no stamp: `unknown`/`unstamped`,
  counted by the trip-wire.
- **Verify (M1):** cutoff ack DAO raises: no audit row, no all-clear, key stays in the repeat set, next round retries.
- **Verify (M2):** discovery raises partway: `_ls_clear_ready` False, verdict `unknown`.
- **Verify (M4):** single-room flooding with a dead leak sensor in another room: clears on its own room. Joined
  `"A, B"` flooding with a dead sensor anywhere: `unknown`.
- **Verify (CO line):** CO at clear line −1 and +1 ppm (line = lowest raise band − `CO_CLEAR_OFFSET_PPM`).
- **Verify (races):** relapse row injected inside the clear's ack await: relapse row stays unacked, newcomer slot
  REPEATING. Ack injected inside the clear's ack await: no double promote; next round's slot-liveness check settles.
- **Verify (classes):** intruder under a smoke slot, smoke clears: intruder promoted and repeating; intruder never
  cleared by any verdict. Extras token: never cleared. NULL location row: `unknown`.
- **Test:** `test_clear_after_hold_acks_and_audits`, `test_clear_not_before_hold`, `test_flap_never_stops`,
  `test_relapse_after_clear_pages_new`, `test_clear_hold_exceeds_dedup_windows` (constant assertion),
  `test_unavailable_contributor_is_unknown`, `test_unknown_persistent_anomaly`, `test_clear_one_location_keeps_other`,
  `test_restart_detector_on_reads_active`, `test_restart_detector_off_clears_after_hold_silently`,
  `test_water_leak_critical_never_clears`, `test_unavailable_then_off_stamps`,
  `test_boot_unavailable_then_off_clears_after_hold`, `test_unstamped_clear_is_unknown_and_counted`,
  `test_clear_ack_failure_keeps_alarm_no_all_clear`, `test_partial_discovery_not_ready`,
  `test_flooding_single_room_uses_room_sensors`, `test_flooding_joined_uses_house_sensors`,
  `test_co_clear_line_boundary`, `test_paged_set_popped_on_every_exit`,
  `test_stop_on_clear_true_multi_false_no_verdict_calls`, `test_tripwire_skips_latch_only_classes`,
  `test_relapse_inside_clear_ack_await_survives_cutoff`, `test_ack_and_clear_same_round_no_zombie_slot`,
  `test_intruder_and_extras_never_clear`, `test_empty_key_unknown`, `test_safety_teardown_sets_not_ready_first`,
  `test_safety_missing_or_disabled_unknown`, `test_all_clear_only_to_paged_recipients`,
  `test_all_clear_never_enters_alerting`, `test_stop_on_clear_false_is_latch`, `test_is_hazard_active_unchanged`.
- **Mutation targets (review C):** the hold comparison, the unavailable→unknown rule, the per-key (not slot-only)
  partition, the cutoff arg, the ack-failure keep-live branch, the unstamped→unknown rule, the stamp delete before
  the early return, the clean-discovery readiness gate, `_ls_clear_ready` first-in-teardown, `water_leak` in the
  latch list, the single-room flooding scoping.

### D6: Diagnostics
NM diagnostics attrs: `ls_other_alarms` (keys, ages), `ls_other_count`, `effective_repeat_interval_s` (C-L4),
`ls_clear_verdicts` (count by `active`/`cleared`/`unknown` since boot), `ls_cleared_total`. The
alert-state sensor (`sensor.py:15762-15779`) gains `ls_other_count`.
- **Test:** `test_diagnostics_exposes_other_ls_and_effective_interval`.
- **Live:** after restart, the NM diagnostics sensor (entity id confirmed via registry) shows `ls_other_count: 0`,
  `effective_repeat_interval_s` absent or null at idle; zero `nm.ls_alarm_unrepeated` rows in `anomaly_log` since
  restart.

**Live (cycle).** Firing real LS alarms on the house is not acceptable, and dry-run rows are excluded from the derived
set by design, so the multi-alarm path is proven in-suite (stated in the README). Live checks:
1. D0 query timing re-run post-deploy, under the gate.
2. The `stale_on_boot` audit rows written at the first restart match D0's >24 h LS band. After the restart, the
   distinct unacked non-dry-run LS key count equals `ls_other_count` + (1 if the slot is occupied); at idle both are 0.
3. No ERROR/WARNING from the new helpers in the log since restart.
4. Stop-on-clear: `ls_cleared` audit rows written after the deploy restart match D0b's "unacked with all contributors
   clear" count (±0), each at least `NM_LS_CLEAR_HOLD_S` after Safety setup, with no all-clear message sent for them
   (nobody was paged this boot). Zero `nm.ls_clear_unknown_persistent` rows unless D0b found a dead LS sensor, in which
   case exactly that sensor's keys. A live smoke test is not fired (as above); the clear path is proven in-suite.

**Config-extreme and ordering tests** (beyond those above): `NM_LS_MULTI_ENABLED=False` against a recorded-call oracle
(send args, audit rows, state sequence, recorded entity attributes, compared with the pre-review tag) over three
scripted scenarios: (a) smoke-then-leak-then-ack: identical; (b) a newcomer inside the ack awaits: deliberately changed,
expected REPEATING with owner membership kept (today COOLDOWN); (c) smoke:Kitchen and smoke:Hallway, then a slot ack:
deliberately changed, the cooldown stamp lands on the slot location's row (today possibly the other location's row).
Recorded diffs outside the six always-on fixes in §10 fail the test; `NM_LS_ALSO_LINE_MAX=0` and `=1` with 3 alarms; `NM_LS_ORPHAN_GRACE_S=0`;
`NM_REPEAT_LIFE_SAFETY_ONLY=False` with a non-LS slot under an LS newcomer (released as today, not listed); extra LS
hazards via `CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS`, and one removed while unacked (it drops from the set: not LS any more);
`CONF_NM_LIFE_SAFETY_REPEAT_SCHEDULE` urgent, fast_start and standard with two smokes of different ages (min uses the
younger); empty `CONF_NM_SECURITY_ACK_PERSONS`; dry run active with two LS notifies (no derived alarms, slot as today).

## 12. Non-goals and tier

Non-goals: any change to Safety's raise path, `is_hazard_active`, the post-ACK re-fire gate or `_hazard_clear_pending`; building `SAFETY-NO-INITIAL-SENSOR-PASS-1` (the verdict reads live state, so it is not needed); clearing intruder, freeze_risk, fire or extras tokens; a `from_roc` column; per-alarm ack UI; repeats for non-LS CRITICALs; per-episode cooldown;
light pattern on promote; snapshot on non-slot alarms (lost on promote and restart, as today for restart); changes to
cadence values, the LS set, DND or owner derivation; any schema change or index (the D0 gate decides if one is needed,
as a separate card); the registry-cancel path; TTS per alarm.

**Tier 3.** Life-safety state machine, about twenty writer/decision sites (stop-on-clear adds Safety read-side state and a new NM exit; framing D's break list includes §2's clear additions), one missed site silently ends an alarm.
Plus a new read-only DAO and an optional arg on an ack DAO. Needs: these two plan reviews closed (section 13), a build
by `ura-super-builder`, reviews A, B, C (per-site mutation: the derive's no-LIMIT read, slot exclusion by `_ls_key`, the
ack guard, the promote, the cadence min, the per-alarm authority branch, the recovery loader, the trip-wire arm) and D
(falsify INV-LS-MULTI using section 2's break list), plus G; orchestrator re-grep and mutation; operator checkpoint
before deploy. Version: PATCH.

Operator decisions (2026-12-23): build approved. **Q1 stop when it clears** (§7A; overrides the latch
recommendation). **Q2** one ack clears every alarm the acker may clear. **Q3** one combined message per round.

Open decisions (build proceeds on the stated default unless overruled):
- **Q4 intruder never clears.** Default: an intruder alarm latches until ack; an intruder leaving view is not a
  verified safe house. (Should disarming the security system count as an ack? Not in this cycle; default no.)
- **Q5 (moot).** `water_leak` always latches until ack (every CRITICAL one is a ROC humidity rise); no `from_roc`
  column is needed. Leak sensors still stop-on-clear through `flooding`.
- **Q6 all-clear bypasses quiet hours** for people the alarm already woke. Default yes.
- **Q7 hold of 5 minutes** (`NM_LS_CLEAR_HOLD_S=300`). Longer means fewer stop/relapse pairs, longer nagging after a
  real clear. Default 300, revisited by D0b.

## 13. Review finding resolution

| Finding | Resolution |
|---|---|
| BP HIGH-1 / C-H2 ack vs newcomer race | §7 steps 1, 4, 5: `ep0` before first await, re-checked after sweep and after derive; D3 race test over four awaits |
| BP HIGH-2 / C-M5 MAX-drop falsifies invariant | Moot: no backlog, nothing evicted. `NM_LS_ALSO_LINE_MAX` caps text only (§5, §10) |
| BP HIGH-3 trip-wire blind outside rounds | §9: armed on COOLDOWN/IDLE entry, after recovery and resume; WARNING anomaly + HIGH, grace knob, dedup, gated on feature/kill |
| BP HIGH-4 boot ordering | §8: recovery sole authority; sensor restore runs only when IDLE (`sensor.py:9930`); no persisted membership |
| BP HIGH-5 / C-L1 lease renewal | §6: every LS alarm's lease renewed per round; preempt no longer releases LS; TTL test |
| C-H1 50-row window | §1/D1: new unbounded distinct DAO; >50-row tests in D1 and D4 |
| C-H3 registry cancel dead path | §8: not extended, no direct-call proof |
| BP MED-1 age second slot read | §3: `_repeat_interval_for(hazard, created_at)` + `_age_s`; D1 fast_start test |
| BP MED-2 same-key replace ambiguity | Moot: same-key newcomer replaces the slot exactly as today (new episode id, new `created_at`); derived rows of that key are excluded by `_ls_key` |
| BP MED-3 promote unspecified | §3 `_load_ls_slot` checklist; newest by `last_ts`, tie `id`; D3 field test |
| BP MED-4 / C-M4 key normalisation, location-blind ack | §3 `_ls_key`; §7 step 2 location-aware ack |
| BP MED-5 / C-M2 safe-word authority per alarm | §7 per-alarm branch; both arrival orders tested |
| BP MED-6 audit-row count | D2: one row per round (NM:4532-4550), channel field = union; see N3 |
| BP MED-7 kill resume, mid-round kill | §8 resume loader; §3 post-await re-check, locals only; D2/D4 tests |
| C-M1 routing by slot hazard | §5 union per recipient |
| C-M3 episode id on promote/recovery | §3 `_load_ls_slot` mints and sets `_active_episode_id` |
| C-M6 freshness in reconcile | §8: no run-time freshness; stale rows acked once at boot (N2) |
| BP LOW-1 lease id vs episode id | §3: key (= lease id) for identity of an alarm, episode id for the slot instance and race guard |
| BP LOW-2 / C-L3 live step / dry run | Dry-run rows excluded from derive; live proof is query timing + idle invariants; multi-alarm proof in-suite |
| BP LOW-3 byte-identical oracle | §11 recorded-call oracle |
| C-L2 consumer table misses | §4 lists `sensor.py:9930`; D6 adds `ls_other_count` to `sensor.py:15762-15779` |
| C-L4 diag cadence mismatch | D6 `effective_repeat_interval_s` |
| C-L5 snapshot not persisted | Non-goal, stated |
| C row "repeat_count never advances" | Moot: no backlog entries |
| C row "init" | §4 init row |
| Re-review N1 DB error reads as empty | DAO `None` vs `[]` (D1); round wrapped, slot always sent and rescheduled (§3, D2); ack retries, then cools and arms `_ls_reload_unsub` (§7, D3); trip-wire re-arms (§9) |
| Re-review N2 stale rows resurrected | One rule: boot stale sweep acks stale LS rows with a `stale_on_boot` audit row (§2 exit 3, §8); no run-time bound; D0 age bands; D4 tests |
| Re-review N3 audit-row count (BP MED-6) | D2: exactly one row per round, channel = union, slot's hazard/location |
| Re-review N4 byte-identical claim | §10 lists what `False` disables and the six always-on fixes; oracle adds race and two-location scenarios with expected changed outputs |
| Re-review N5 owner clear before guard | §7 step 3: clear only inside the cooldown/promote/unknown branches after the guard and re-check; race test asserts membership |
| Re-review N6 loader awaits mid-write | §3 checklist: await first, re-check guard, then synchronous writes; D3 test |
| Re-review N7 routing details | §5: channel gain via derived alarm, snapshot only on slot headline, DND moot for LS; D2 audit wording |
| Re-review N8 trip-wire in RE_EVALUATE | §9 early return and re-arm include RE_EVALUATE; D5 test |
| Re-review N9 per-round cost | D0 times the exact grouped full-scan query at live row count; gate kept |
| Re-review N10 re-enable after `enabled` False | §3: builder confirms re-enable reloads the entry, else calls the loader there |
| Refire F2 unacked loop never checks recovery | §7A verdict per round, every key; D7 |
| Refire R1 hold + dedup silences relapse | `NM_LS_CLEAR_HOLD_S` ≥ 300 > 60 s dedup, constant test; cutoff ack; INV-CLEAR-RELAPSE; D7 flap/relapse tests |
| Refire R2 empty key / boot race | §7A rules 1-2: `unknown`; D7 empty-key and restart tests |
| Refire N1 no initial sensor pass | §7A: verdict from live contributor states, readiness = seeded; D7 restart-ON test |
| Refire N1c teardown window | `_ls_clear_ready=False` first in teardown; D7 test |
| Refire N2 single slot | Per-key verdict over the DB-derived set; D7 two-location test |
| Refire N3/S2 hollow observables | D7 asserts send spies, audit rows and `acknowledged` flags only |
| Refire B-HIGH-1 ROC water_leak CRITICAL | §7A rule 3: `water_leak` latch-only; `test_water_leak_critical_never_clears` |
| SoC review H1 rule-6 unreachable / ROC stamp misplaced | Rule 6 deleted; `water_leak` latch-only; only smoke, CO, flooding clear; Q5 moot |
| SoC review H2 unstamped clear repeats forever | Stamp on any transition into clear; delete before the early return; unstamped clear = `unknown`/`unstamped`, trip-wire counted; D7 tests |
| SoC review M1 failed clear ack loops all-clear | Cutoff DAO returns bool; failure keeps the key live that round, no audit/all-clear; D7 test |
| SoC review M2 partial discovery sets ready | Ready only when mapping, discovery, subscribe and seed complete cleanly; D7 test |
| SoC review M3 "Wigton disabled" wrong | Corrected in §7A; D0b covers both houses; trip-wire skips latch-only classes |
| SoC review M4 one dead leak sensor latches all flooding | Single-room flooding uses that room's sensors; joined `", "` form uses house-wide; D7 tests |
| SoC review L1 paged set never pruned | Key popped on every exit; D7 test |
| SoC review L2 CO clear line | Pinned to lowest CO raise band − `CO_CLEAR_OFFSET_PPM`, read from constants; boundary test |
| SoC review L3 clock step | Accepted, noted in §7A races |
| SoC review: STOP_ON_CLEAR True + MULTI False | `test_stop_on_clear_true_multi_false_no_verdict_calls` (zero verdict calls) |
| Hazard-clear rev3 HIGH-1 re-raise response | Safety raise path untouched (§4); non-goal |
| Refire F1 blast radius | `is_hazard_active` and post-ACK path unchanged; `test_is_hazard_active_unchanged` |
| Operator dead-sensor rule | §7A rule 5; D7 dead test; `nm.ls_clear_unknown_persistent` |

## Appendix: D0 / D0b probe results (builder, 2026-12-23, read-only)

Method: `ssh ha|wigton "sudo python3 -"` with `mode=ro` URIs on the URA DB and the recorder. HA MCP and the
supervisor token were unavailable, so the Safety contributor list was rebuilt from `core.config_entries`
(room `water_leak_sensor`, CM `global_smoke_sensors` / `global_leak_sensors` / `global_aq_sensors` with
device_class `carbon_monoxide`), mirroring `_discover_sensors` (S:1388-1470).

**D0 (gate PASS).**

| | Madrone | Wigton |
|---|---|---|
| `notification_log` rows | 8897 | 666 |
| CRITICAL `acknowledged=0` (of which `dry_run=1`) | 296 (0) | 7 (0) |
| ... of which `message='[audit]'` | 296 (all) | all |
| distinct unacked non-audit non-dry-run keys (any hazard) | 0 | 0 |
| unacked **LS** keys by age band <1 h / 1-24 h / >24 h | 0 / 0 / 0 | 0 / 0 / 0 |
| exact grouped D1 query, 10 runs, max (≥ p95) | 1.79 ms | 0.05 ms |

Gate p95 < 50 ms: PASS, no per-round cache. The first boot stale sweep will ack **0** keys (README states it).
Observation: every unacked CRITICAL row live is a per-round `[audit]` row (written `acknowledged=0`), so the
`message != '[audit]'` filter is load-bearing in the DAO, not cosmetic.

**D0b (gate: not triggered; `NM_LS_CLEAR_HOLD_S` stays 300).** Recorder window ≈ 7.9 days (Madrone).

| Contributor (class, location) | hazard→clear | relapse gaps <60 / 60-300 / >300 s | unavailable spells (max s) | now |
|---|---|---|---|---|
| `binary_sensor.gas_zigbee_kitchen_gas` (smoke, global) | 0 | - | 16 (286) | off |
| `binary_sensor.kitchen_smoke_heiman_matter_kitchen_smoke` (smoke, global) | 0 | - | 1 (1) | **unavailable** |
| `binary_sensor.master_bathroom_waterleak_shellyfloodg4_...` (leak, Master Bath Toilet) | 2 | 1 / 0 / 0 | 0 | off |
| `binary_sensor.waterleak_hob_zigbee_kitchen_water_leak` (leak, Kitchen) | 0 | - | 16 (286) | off |
| `binary_sensor.waterleak_hob_zigbee_laundry_water_leak` (leak, Laundry) | 0 | - | 0 | **unavailable** |
| `binary_sensor.waterleak_hob_zigbee_powder_water_leak` (leak, Powder) | 0 | - | 17 (68012) | off |
| `binary_sensor.waterleak_sonoff_zigbee_dnguestbathroom_water_leak` | 0 | - | 17 (39162) | off |
| `binary_sensor.waterleak_sonoff_zigbee_jayabathroom_water_leak` (Jaya Bedroom) | 0 | - | 0 | **unavailable** |
| `binary_sensor.waterleak_sonoff_zigbee_jayabathroom_water_leak_2` (Jaya Bathroom) | 0 | - | 17 (39463) | off |
| `binary_sensor.waterleak_sonoff_zigbee_upguestbathroom_water_leak` | 0 | - | 17 (5009) | off |
| `binary_sensor.waterleak_sonoff_zigbee_ziribathroom_water_leak` (Ziri Bedroom) | 0 | - | 0 | **unknown** |
| `binary_sensor.waterleak_sonoff_zigbee_ziribathroom_water_leak_2` (global leak) | no recorder states (entity absent) | | | none |
| `sensor.apollo_air_1_a87420_carbon_monoxide` (co) | 0 | - | 5 (53) | ~4 ppm |

Wigton: 0 smoke / leak / CO contributors (confirmed), so every clearable key there is C empty → `unknown`; the
trip-wire skips latch-only classes and Wigton has no clearable-class rows. LS CRITICAL rows in retention: 0 at both
houses (time-to-ack not measurable). Unacked LS keys with all contributors clear now: **0** (README states it).

Max relapse after a >300 s clear: 0/day (gate >3/day not met). Q7 hold 300 s unchanged.

Findings for the operator (no plan change made): (1) 4 of 12 binary contributors and the kitchen smoke detector read
`unavailable`/`unknown` right now, so a `smoke:Kitchen` alarm, a Laundry/Jaya Bedroom/Ziri single-room flooding
alarm, and every joined-form (house-wide) flooding alarm would verdict `unknown` and latch until ack, with the
`nm.ls_clear_unknown_persistent` trip-wire firing after 1800 s. This is the dead-sensor doctrine working as designed.
(2) A CM global leak entity with no recorder history is configured (`..._ziribathroom_water_leak_2`): `hass.states`
returns None → `unknown` for any key it contributes to.


## Accepted limit (orchestrator, 2026-12-23, review D2 L2)
Safety's record of which sensors raised a clearable alarm is kept in memory only. After a restart or a Safety reload it is
empty, so the clear verdict for an alarm that survived the restart is decided by the CURRENT sensor-to-room mapping (as before
this cycle). The moved/removed-detector check (`raiser_moved`) therefore only protects alarms raised since the last setup. The
residual repro needs an operator config change in the middle of a live alarm (remove a smoke sensor in options while it is
alarming). Alternative (latch every alarm that survives a restart until ack) was rejected: it would turn every normal
restart-then-clear into an ack-only alarm. Revisit if alarms ever survive restarts routinely: seed raisers from the persisted
row `sensor_id`.
