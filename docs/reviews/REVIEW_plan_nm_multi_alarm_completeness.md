# Plan review: NM multi-alarm repeat, framing 1 (completeness)

Plan: `docs/planning/PLANNING_nm_multi_alarm_repeat.md`. Code: develop @ 53c8419e0 (includes v5.109.14).
Read-only. All line numbers are `custom_components/universal_room_automation/...`; NM = `domain_coordinators/notification_manager.py`.

Verdict: **REVISE PLAN before build.** 3 HIGH, 6 MEDIUM, 5 LOW. The design (one slot + LS backlog, combined round)
is sound. The gaps are in routing, ack reconcile authority, the ack/newcomer race, and a dead restore path.

## Independent re-enumeration of slot state

Writers (`grep -n "_active_alert_data =\|_alert_state =\|_active_episode_id =\|_repeat_unsub ="`):

| Site | Plan covers? | Backlogged alarm there |
|---|---|---|
| NM:653-655, 849 init | n/a | backlog must be initialised here too |
| NM:1146-1151 kill switch | yes (D1) | cleared; INV exit. Rows stay unacked; nothing re-arms on resume (pre-existing) |
| NM:1421/1427/1445 restore alert_state + zombie reset | partly | see H3 (sensor gate) |
| NM:1493 restore `_active_episode_id` | **no** | not listed; see M3 |
| NM:1536-1561 registry cancel | yes (D4) | **dead path, H3** |
| NM:2061 teardown | yes | only unsubs; teardown never writes `_alert_state`, so "clear backlog" is memory hygiene only |
| NM:3922-3969 `_enter_alerting` (+3926 episode id) | yes (D1) | design point; see H2 race |
| NM:4006 `_schedule_repeat` | yes (D2) | min cadence |
| NM:4176 `_cap_repeat_home` | yes | never LS (`_repeat_home_cap_reached`, `_repeat_home_budget_blocks` NM:4115 exempt LS). Holds |
| NM:4372 `data["repeat_count"]` mutation in `_repeat_alert` | no | backlog entries' repeat_count never advances; harmless, but plan says it is "kept" |
| NM:4695 ack unsub, 4693 owner clear | yes (D3) | owner clear must move after reconcile |
| NM:4829/4840 `_start_cooldown` | yes | see H2 |
| NM:4895 `_cooldown_expired`, 4904/4943 `_re_evaluate_hazard` | yes | unchanged; only reached after full ack |
| NM:8115 recovery REPEATING, 8151 recovery COOLDOWN | yes (D4) | see H1 (limit) |

Readers outside NM: `sensor.py:9930` (restore gate on `_alert_state == idle`, **not in the plan**), `sensor.py:15762-15779`
(alert-state sensor attrs read `_active_alert_data` and `_repeat_unsub`; plan's table says `_alert_state` only),
`sensor.py:9655`, `binary_sensor.py:2958`, `house_status.py:345/359` (calls `get_active_criticals(limit=50)`),
`button.py:602`, `__init__.py:6791`. NM readers: 1335-1380 diagnostics/persist, 4287 options re-arm, 5459-5466 inbound,
5484 safe-word authority, 5971 `_slot_row_id` for inbound log, 7994 `_slot_row_id`.

Ack entry points (all verified): button.py:602, `__init__.py:6791` service, NM:4994 companion (TRUSTED),
NM:5517 and 5531 safe word (`_safe_word_bulk_authority`), NM:5610 plain ack (non-CRITICAL only). The plan's list is right.

## Findings

### HIGH

**H1. Ack reconcile and recovery read a 50-row window; absence is read as "acked".** `database.py:5220`
`get_active_criticals(limit=50)` returns newest-first. NM writes one CRITICAL row per person per channel per notify
(NM:2767-2907 pattern), plus owner-fallback rows (NM:7247), and every same-key refire adds more. Legal config: 3 persons
x 4 channels = 12 rows per episode. Five LS episodes, or two episodes with a few refires, exceed 50. Then:
- D3 "drop every backlog entry whose rows are now acked, checked with one `get_active_criticals()` read and a key
  match" drops an older backlogged alarm whose rows are still `acknowledged=0` but fell outside the window. This is a
  direct INV-LS-MULTI break: E is unacked and leaves the repeat set.
- D4 recovery and the D4 trip-wire both miss older keys the same way.
Fix in plan: reconcile and recovery must use a per-key query (`SELECT DISTINCT coordinator_id, hazard_type, location ...
acknowledged=0`), mirroring `acknowledge_all_criticals`' `SELECT DISTINCT` (database.py:5193), or an unbounded
distinct-key read. Never infer "acked" from absence in a bounded list. Add a test with >50 rows.

**H2. Ack vs LS newcomer race cools the newcomer (pre-existing, inside the invariant).** `async_acknowledge` cancels the
timer (NM:4693) and then awaits (lights NM:4705, DB NM:4722-4741, bulk sweep, audit row). An LS newcomer N can run
`_enter_alerting` during those awaits. Under the plan, N moves the acked slot S into the backlog and takes the slot.
When the ack resumes, the reconcile drops S (acked), the backlog is empty, so the plan says "cool down as today", and
`_start_cooldown` (NM:4840) puts N into COOLDOWN. N's repeat timer is armed, but `_repeat_alert` returns on
`state != REPEATING` (NM:4351). If N's rows were logged after `ack_cutoff` (NM:4663), they stay unacked and N goes
silent. Today the same race silences N too (no backlog; `_start_cooldown` cools whatever is in the slot); `_cap_repeat_home`
already guards it (HIGH-2 at NM:4235-4241) but `async_acknowledge` does not. The trip-wire would not catch it because it
runs "on each round", and COOLDOWN has no rounds.
Fix in plan: capture the slot's `episode_id` before the first await, and after the reconcile treat a slot whose
episode differs from the captured one as live (stay REPEATING, reschedule), exactly like the cap guard. Add
`test_ls_newcomer_during_ack_awaits_keeps_repeating`. Add the race to D's break list.

**H3. The D4 "registry cancel promotes" deliverable builds on a dead path.** `sensor.py:9930` calls
`restore_persistence_state` only when NM is IDLE. Recovery (NM:1875, 8115) sets REPEATING before the restore, so the
restore is skipped. If the sensor restored first instead, NM is IDLE, and the REPEATING it restores is reset by the
zombie check (NM:1438-1445) because `_active_alert_data` is still None, and recovery later re-arms without re-running
the registry check. In either order NM:1536-1561 cannot see REPEATING plus a registry hit. So
`test_registry_cancel_promotes_backlog` would only pass by calling `restore_persistence_state` directly, a hollow anchor
(#62). Recovery of every unacked LS key also widens the resurrection surface this guard was meant to cover.
Fix in plan: confirm the boot order with a trace, then either drop D4's registry-cancel piece (rely on the DB
`acknowledged=0` filter, which is the documented primary) or move the registry check into recovery once the registry is
available. Do not test it through a direct call alone.

### MEDIUM

**M1. The combined round routes only by the slot's hazard, so a recipient routed for the backlogged hazard is never
re-paged.** `_repeat_alert` gates on `_gate_channels_for_notify(persons, CRITICAL, _hz, _coord_id)` (NM:4430) and
`_route_for_recipient(person_id, _hz, ...)` (NM:4448), with per-person hazard overrides (layer B, NM:6630) keyed on
`(hazard_type, severity)`. TTS readiness is also per hazard (NM:4525). Legal repro: person P has a hazard override
`intruder/CRITICAL -> {imessage}` and nothing for smoke. Slot = smoke, backlog = intruder. P gets no repeat about the
intruder. The plan's "same recipients, same gates" fails INV-LS-MULTI for P. Fix: send each recipient the round if any
live episode routes to them, with the lines for the episodes routed to them (union of per-episode routes).

**M2. Safe-word authority is decided on the slot hazard only.** NM:5484 checks `_is_authorized_to_ack(person, slot
hazard)` and returns early if denied. Repro: smoke at t=0, intruder at t=40 (now the slot, smoke backlogged). A
non-security resident's safe word is denied outright, so they cannot clear the smoke alarm they are allowed to clear.
Section 6's claim that the only remainder case is "intruder backlogged under smoke" misses this inverse ordering. Fix:
if denied on the slot but the backlog holds non-security episodes, ack with `BULK_ACK_NON_SECURITY` and promote, or
state the inverse case as accepted and test it.

**M3. Episode identity on promotion and after recovery is unspecified.** The ack registry (NM:4679) keys on
`_active_episode_id`. Promotion must set `_active_episode_id` from the promoted entry's `episode_id`, otherwise the next
ack registers the wrong episode. Recovered entries have no `episode_id` (NM:8116-8129 builds data without it) and the
restore that would set `_active_episode_id` is skipped (H3). The plan lists `created_at`, `repeat_count`, snapshot and
lease as kept, but not `episode_id`. Add it, and define None handling.

**M4. Dedup key normalisation.** The slot keeps `location=None`; DB rows match with `COALESCE(location,'')`
(database.py:5157); the cadence path lowercases hazard (NM:4026); the bulk exclude uses `LOWER` (database.py:5186).
If the backlog key is built raw, a recovered row (`''` or a different case) and a live newcomer with the same hazard and
place get two keys: double-listed in the round, and the same-key "replace in place" rule never fires. Specify one
helper: `(coordinator_id, (hazard or '').lower(), location or '')`, used by insert, reconcile, recovery and trip-wire.

**M5. Backlog overflow and the trip-wire contradict each other.** D1 drops the oldest entry at `NM_LS_BACKLOG_MAX` and
keeps its rows unacked. D4 raises `nm_ls_alarm_orphaned` every round for any fresh unacked LS key not in slot or
backlog. So an overflow produces an anomaly every round (30 s for intruder) until ack, and the dropped alarm is still
not re-paged, which breaks INV-LS-MULTI by design. Either make the overflow entry still listed (cap the text, not the
set), or exempt and count it once. State which. Also the anomaly must not be CRITICAL, or it re-enters
`_enter_alerting`.

**M6. Freshness bound in reconcile.** If the D3 reconcile reuses `_recovery_row_is_stale` (NM:7974, 24 h), a
backlogged alarm older than 24 h is dropped live while still unacked. Today the live slot repeats past 24 h. The
reconcile must use unfiltered rows; only boot recovery applies the age bound.

### LOW

- **L1.** Panel leases: repeats are the lease renewal site (NM:4378 comment H1, TTL on the Halo side, NM:720). Not
  releasing a backlogged lease (D1) is not enough; it expires. Renew backlogged leases per round or accept and document.
- **L2.** The consumer table misses `sensor.py:9930` (restore gate) and `sensor.py:15774-15779` (alert-state attrs
  read `_active_alert_data`); add `ls_backlog_count` there or say why not.
- **L3.** `get_active_criticals` does not filter `dry_run`, so the live dry-run proof's rows are real to recovery,
  reconcile and the trip-wire. The live step 3 must ack them (it does via the service); say so explicitly.
- **L4.** `_repeat_phase` (NM:4310) stays slot-only, so diagnostics can show `phase2` while the real cadence is 30 s
  from a backlogged intruder. Expose the effective cadence in D5.
- **L5.** `acknowledge_notification` is location-blind (database.py:5102-5106). With smoke:Bedroom in the slot and
  smoke:Kitchen backlogged, it acks the newest smoke row of either place. Harmless today because the slot is the
  newest and `acknowledge_matching_notifications` follows, but the builder should not rely on it for the backlog.
  Also: backlogged snapshots are not persisted (NM:1368-1380), so a recovered intruder loses its photo.

## Checks requested

| Check | Result |
|---|---|
| Dedup key "same hazard same place" | REUSED key is right; normalisation unspecified (M4) |
| Cadence selection | min over slot + backlog is correct; needs the age function parameterised too (NM:4045 reads slot age); diag mismatch L4 |
| Restart recovery query | bounded window (H1), stale filter fine at boot only (M6), episode_id missing (M3) |
| Trip-wire | runs only on rounds, so blind in COOLDOWN (H2) and contradicted by overflow (M5) |
| Page-once / INV-REPEAT-LS-ONLY | holds: non-LS still acked at NM:3869/3892; slot is always LS when backlog is non-empty. Edge: an operator removing an extra LS hazard while it is backlogged leaves a non-LS entry repeating (note only) |
| INV-LS-OWNER | union via the set is fine; move `_clear_ls_owner_episode` (NM:4693) after reconcile; owner companion loop gated on slot `life_safety_hazard` (NM:4493) is always true here |
| Acked-row authority | DB is the right authority, but must be per-key and unbounded (H1), and identity must be captured pre-await (H2) |
| Kill switch | covered; rows stay unacked, nothing re-arms on resume (pre-existing, allowed by INV) |
| Dry run | no send-path change needed; L3 |

## Must-fix in the plan before build

H1, H2, H3, M1, M2, M3, M4, M5, M6. LOWs are cheap and should be folded in.
