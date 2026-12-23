# Plan re-review: NM multi-alarm repeat (DB-derived design)

Plan: `docs/planning/PLANNING_nm_multi_alarm_repeat.md` (rewrite). Code: develop `dcc26f498`. Read-only.
`NM:` = `domain_coordinators/notification_manager.py`, `db:` = `database.py`. HVAC/presence docs not applicable.

**Verdict: FIX (plan edits only, no redesign).** 2 HIGH, 3 MEDIUM, 5 LOW new; one prior MEDIUM not fixed. The
DB-derived redesign does remove the five in-memory sync points that caused most prior HIGHs.

## 1. Prior findings: status

| Finding | Status | Evidence |
|---|---|---|
| BP HIGH-1 / C-H2 ack vs newcomer race | FIXED (see N5 for an ordering gap) | §7 steps 1, 4, 5; pattern exists at NM:4235-4241 |
| BP HIGH-2 / C-M5 MAX-drop | FIXED (moot) | no backlog; `NM_LS_ALSO_LINE_MAX` caps text only |
| BP HIGH-3 trip-wire blind | FIXED (see N2, N8) | §9 armed on COOLDOWN/IDLE entry (NM:4840, 4904, 4943), recovery, resume |
| BP HIGH-4 restore order | FIXED | `sensor.py:9930` calls `restore_persistence_state` only when `_alert_state.value == "idle"`; recovery sets REPEATING first |
| BP HIGH-5 / C-L1 lease renewal | FIXED, conditional on the builder's coexistence check (§6) | renewal site NM:4374-4380 |
| C-H1 50-row window | FIXED | new unbounded DAO; bounded read is db:5220 `LIMIT ?` |
| C-H3 registry-cancel dead path | FIXED | §8 not extended; no direct-call proof |
| BP MED-1 age second read | FIXED | §3 lifts `(hazard, created_at)` |
| BP MED-2 same-key replace | FIXED | same-key mints new id at NM:3926 as today |
| BP MED-3 promote unspecified | FIXED (see N6) | `_load_ls_slot` checklist |
| BP MED-4 / C-M4 key normalisation, location-blind ack | FIXED | `_ls_key`; db:5080-5106 location-blind today, db:5134-5157 location-aware |
| BP MED-5 / C-M2 safe-word authority | FIXED | deny gate NM:~5484-5505; `_is_authorized_to_ack` NM:4599-4616 denies exactly `NM_SECURITY_ACK_HAZARDS` |
| **BP MED-6 audit-row count** | **NOT FIXED** (the resolution is wrong against code; N3) | NM:4532-4550 emits ONE audit row per resend, channels comma-joined |
| BP MED-7 kill/resume | FIXED | resume today does nothing (NM:1153-1158); plan adds loader |
| C-M1 routing | FIXED (see N7) | §5 union |
| C-M3 episode id | FIXED | recovery data at NM:8116-8129 lacks `episode_id` today |
| C-M6 run-time freshness | FIXED as asked, but it opens N2 | |
| LOWs (BP LOW-1..3, C-L2..L5) | FIXED / stated | |

## 2. New findings (ranked)

### N1 HIGH: a DB error reads as "no other alarms"; the ack path then cools down live LS alarms
Every read DAO in db swallows errors and returns an empty value: `get_active_criticals` db:5233-5235 `except ... return []`,
`acknowledge_all_criticals` db:5214-5216. The new `get_unacked_critical_episodes()` "mirrors" this idiom, so a busy or
locked DB, or any exception, returns `[]`. Consequences:
- **Ack path (§7 step 5):** "Empty: `_start_cooldown()`". Repro: smoke:Kitchen REPEATING with leak:Laundry as the slot;
  conservative ack (`bulk_authority=None`) acks the leak; the derive hits a transient error and returns `[]`; NM enters
  COOLDOWN; smoke rows stay `acknowledged=0`; nothing repeats. The trip-wire fires one HIGH after 120 s only if the DB
  is readable by then, and it does not self-heal (§3 rejected item 6). This breaks INV-LS-MULTI on a path the plan
  does not list as an exit.
- **Round path (§3):** the plan does not say what happens if the derive (or the new line-building or routing union)
  raises. `_repeat_alert` has no try/finally; `_schedule_repeat()` is the last line (NM:4555-4558). An exception in new
  code before it stops the slot itself from ever repeating again, which is worse than today.

Plan edits:
1. DAO returns `None` on error, `[]` only for a real empty result. State this in D1 and test it.
2. Round: wrap derive + compose + union in one try/except. On `None` or exception, send the slot exactly as today, keep
   the previous `_ls_others_min_interval_s`, log WARNING, and always reach `_schedule_repeat()`. Test:
   `test_round_derive_error_slot_still_repeats` (DAO raises, then returns None) with mutation on the fallback.
3. Ack: on `None`, do not treat it as empty. Either retry once inline, then if still `None` enter cooldown and arm a
   tracked short retry (`_ls_reload_unsub`, reuse the resume loader, cancelled on `_enter_alerting`/kill/teardown).
   Test: `test_ack_promote_derive_error_does_not_lose_other_alarm`.
4. Trip-wire: on `None`, re-arm itself rather than concluding "no orphans".

### N2 HIGH: stale unacked LS rows get resurrected, listed and PROMOTED at run time
Recovery does not ack stale rows; it only skips them (NM:8086-8095 `active = None`). The code comment at NM:8066-8069
records "326 historical unacked CRITICALs sat in the log". §2 exit 3 and §8 apply no freshness bound at run time, so:
- every round lists every stale LS key ("Also unacked: Intruder, Garage (19 d)");
- §7 step 5 promotes "the newest remaining" with no age bound. Repro: an intruder row from weeks ago left unacked; smoke
  today; non-security safe word or `bulk_authority=None` acks smoke; the stale intruder is loaded into the slot and
  pages every 30 s.
- §9 says the trip-wire skips "boot-stale" keys while §8 says run-time derives have no bound. The builder cannot satisfy
  both; the two readings disagree on whether a stale key is an alarm.
- Live check 2 (count equality) fails whenever stale rows exist.

Plan edits: pick ONE freshness rule for derive everywhere (round, ack promote, trip-wire, recovery). Recommended: at
boot, ack stale LS rows once with a pre-acked audit row (`route_reason="stale_on_boot"`) so DB truth equals alarm truth,
and keep no run-time bound. Alternative: apply `NM_RECOVERY_MAX_AGE_H` to `last_ts` at every derive and amend exit 3 to
"older than the bound". D0 must add: unacked LS keys by age band (<1 h, <24 h, >24 h). Test:
`test_stale_ls_never_promoted_or_listed`.

### N3 MEDIUM: D2 audit-row discriminator contradicts the code (BP MED-6 not fixed)
NM:4532-4550: "one audit row per resend (not per channel)", channel = `",".join(sorted(set(_repeat_fired)))`. The plan's
D2 asserts `after - before == n_channel_sends`; that is false today and a correct build fails it. Edit: "exactly one
audit row per round; its channel field is the union of channels fired; a per-alarm loop gives N rows". Also say whose
`hazard_type`/`location` the row carries (the slot's) and that `_repeat_home` budgeting is unchanged.

### N4 MEDIUM: "`NM_LS_MULTI_ENABLED=False` = today byte-identical" is false as written
Not gated in §7, §8, D6: the location-aware slot ack (§7.2), the `ep0` guard (§7.4, changes today's race outcome from
COOLDOWN to REPEATING), the `_clear_ls_owner_episode` move (§7.3), the per-alarm safe-word branch, the cadence refactor,
`_load_ls_slot` minting an episode id at recovery (today none, NM:8116), and new D6 attributes on the alert-state
sensor (changes recorded state attributes). The oracle scenario (smoke-then-leak-then-ack) exercises none of these, so
it passes while the claim is wrong. Edit: either gate each, or (recommended) narrow the claim: "False disables derive,
listing, promote, LS-over-LS lease keep, resume load and trip-wire; the race guard, location-aware ack, recovery episode
id and diagnostics are always-on fixes". Add the race and same-hazard-two-locations to the oracle scenario under False
and record the expected (deliberately changed) outputs.

### N5 MEDIUM: owner-clear can run before the race guard
§7 step 3 moves `_clear_ls_owner_episode()` (today NM:~4698) "to just before the cooldown/promote decision", and step 4
is the guard. If the builder places it before the guard, a newcomer that took the slot during the awaits loses the owner
membership its `_enter_alerting` added, so the owner gets no repeats for it (INV-LS-OWNER). Edit: "clear only inside the
cooldown and promote branches, after the guard and after the derive re-check". Extend
`test_ls_newcomer_during_ack_await_keeps_repeating` to assert owner membership survives.

### N6 LOW: `_load_ls_slot` awaits mid-write
Checklist writes state/data/episode, then `await _restore_ls_owner_membership`, then dispatch and `_schedule_repeat`.
A newcomer during that await is then re-scheduled by the loader's `_schedule_repeat`. Edit: do the await first, then
re-check the guard, then write all fields synchronously.

### N7 LOW: union routing details
A recipient can gain a channel only because of a derived alarm, so "audit rows ... with or without other alarms" is not
equal (see N3). Snapshot: say the slot's snapshot attaches only when the slot is P's headline. DND per alarm is moot
for LS (always bypasses); say it.

### N8 LOW: trip-wire in RE_EVALUATE
`_re_evaluate_hazard` (NM:4898-4950) awaits `async_notify` in RE_EVALUATE. §9 returns only for ALERTING/REPEATING.
Add RE_EVALUATE to the early return (or re-arm).

### N9 LOW: per-round cost
No index on `acknowledged` (db:1504-1507), so the derive is a full scan with GROUP BY every round (30 s for intruder)
and inside the ack race window. D0 must time the exact grouped query at the live row count; keep the gate.

### N10 LOW: re-enable after `enabled` False
Exit 2 says "on resume, K re-enters", but only `async_resume_messaging` gets the loader. Builder confirms that turning
NM back on reloads the entry (recovery runs); else add the loader there.

## 3. Checks requested

| Check | Result |
|---|---|
| Per-round DB read: cost | D0 gate adequate (N9) |
| Per-round DB read: failure path | LEAK: N1 (ack cools on error; round can stop the slot on exception) |
| Union routing | sound; N3/N7 wording |
| Location-aware ack on single-alarm acks | holds: `acknowledge_matching_notifications` (db:5134) already acks the slot's location; the location-aware `acknowledge_notification` only stops the cooldown stamp from landing on another location's row. No loss for the single-alarm case |
| `_load_ls_slot` vs boot recovery | holds if the boot bound and "unparseable timestamp = fresh" (NM:8096-8100) are kept; N2, N6 |
| Orphan trip-wire false positives | grace covers notify-to-alerting gap; dry-run excluded; false/contradictory on stale keys (N2), RE_EVALUATE (N8), DB error (N1) |
| `NM_LS_MULTI_ENABLED=False` byte-identical | false as written (N4) |

## 4. Must-fix in the plan before build
N1, N2, N3, N4, N5. Fold N6-N10 (one line each).
