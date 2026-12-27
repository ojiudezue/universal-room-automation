# URA v5.109.19: Enphase write resilience (battery witness, one page per episode, CFG backoff)

Card: EC-ENPHASE-CONNECTIVITY-RESILIENCE-1

Plan (contract): `docs/planning/PLANNING_ec_enphase_write_resilience.md` (D0 results amended). Acceptance fixture:
`docs/planning/AUDIT_cfg_outcome_fixture.md`. Tier 3. Scope D1, D2, D3, D5; D4 parked as EC-BREAKER-PHYSICS-HOLD-1;
DTG and `force_redispatch` out of scope; strategy flap is a non-goal (carded separately).

Operator direction (2026-12-25): "make sure #4 is right, #2 needs a backoff for sure and the paging needs to be curbed
depending on the severity and whether the solution materializes eventually"; "Page once. Page when resolved";
"Choose a reliable and appropriate backoff algorithm".

## Invariants
- **INV-W1:** a change of commanded CFG value is always sent on the tick it is decided (no backoff, no cloud hold).
- **INV-W2:** same-value CFG re-sends per episode follow +5/+15/+35/+75 min then hourly; at most 4 in the first hour.
- **INV-W3:** per write episode at most one first page, one S2-to-S1 escalation, one close notice, one summary line.
- **INV-W4:** the gate only suppresses; a suppressed re-send stamps the CFG intent ledger and records no dispatch
  outcome, churn count or verify schedule.
- **INV-W5:** no `never_landed` while any sample in the window is missing or undecided.
- **INV-W6:** all kill knobs at kill = pre-cycle behaviour (legacy test files run pinned to the kill knobs).

## What changes
- **D1 battery witness for charge-from-grid.** `cfg_outcome` from Envoy B/N/S each verify sweep (grid-charging at
  max(0, B-S) >= 3 kW; not grid-charging at max(0, min(B, N)) < 1 kW). Rollback = cloud switch flips after the
  landing with no URA send, plus two battery samples; URA's own `off` supersedes the episode and can never read as a
  rollback. Reserve headroom is judged at verdict time.
- **D2 episodes and bounded paging.** Hazard `envoy_write_episode`. Stakes S1 (peak/mid-peak OFF stuck, storm
  pre-charge ON, protected reserve floor) page CRITICAL; S2 (top-up > 10 pts short, reserve raise) page HIGH; S3
  silent. Close notice is quiet. Landed-late is a summary-only line (new `summary_only` argument on NM
  `async_notify`). Episode CRITICALs do not run the repeat engine. Cloud-verifier signals on CFG/reserve feed the
  episode; `write_churn`, `ev_toggle_tripwire`, `hardware_noncompliance` and `storage_mode` page as before.
- **D3 CFG re-send backoff.** Gate in `_execute_service_action` (covers every caller). Capped exponential
  (BASE 300 s, FACTOR 2, CAP 3600 s), no jitter, reset on landed. Held while `enphase_ev` reports cloud unreachable
  or a future `cloud_backoff_ends` (entities resolved by registry platform + translation_key). Precedence: value change
  > cloud hold > rollback re-send > stakes-rise bypass > slot > suppress. `battery_settings_update_debounced` is a wait.
- **D5 display.** Strategy attributes `cfg_outcome`, `cfg_outcome_at`, `write_episode`; anomaly rows
  `write_episode_open` / `write_episode_close`; trip-wire `cfg_outcome_witness_silent` (ON on 3 nights in 7 with no
  decisive outcome).

## Knobs (rung 1, `energy_const.py`)
See plan §6. Kill values: `DEFAULT_CFG_RESEND_BASE_S <= 0`, `WRITE_EPISODE_PAGING_ENABLED = False`,
`DEFAULT_CFG_OUTCOME_CHARGE_W <= 0`, `CFG_RESEND_RESPECT_CLOUD_BACKOFF = False`, `CFG_ROLLBACK_IMMEDIATE_RESEND =
False`, `CFG_STAKES_RISE_BYPASS = False`, `WRITE_EPISODE_S1_REPEAT_UNTIL_ACK = True`,
`DEFAULT_CFG_WITNESS_SILENT_NIGHTS <= 0`.

## Build notes (interpretations reviewers should check)
- Samples come from the 5-min verify sweep, so the 240 s OFF window is shorter than the cadence: `landed_late` needs
  positive evidence (an opposite sample after the window); otherwise the first pass is `landed`.
- ~~The verdict window starts at the episode's latest send~~ (superseded by fix-up A-MED-1 below).
- ~~Slots have no tick-jitter tolerance~~ (superseded by fix-up A-MED-2 below).
- A landed verdict resets the schedule, so a self-heal re-send after a rollback may land without paging.
- The close notice is the paged severity with `quiet=True` (NM has no INFO severity on this path).

## Review fix-ups (reviews A-D, `docs/reviews/code-review/v5.109.18_ec_write_resilience_{A,B,C,D}.md`)
Orchestrator decisions applied as given:
1. **CFG changes made outside the gate (B1 = D-HIGH-1, D-MED-1).** The CoordinatorManager path (`evaluate()` on a TOU
   transition → `_evaluate_battery`) executes its CFG switch in the manager, never through `_execute_service_action`.
   The open CFG episode is now superseded whenever `_last_charge_from_grid_command` or the fresh
   `_last_charge_from_grid_desired` differs from its value, checked in `_episodes_step` (before the physics step),
   `_episode_note_evidence` and at the top of `cfg_resend_gate`. A superseded episode is never classed rolled back
   and sends no rollback page; a later tick-path send of the old value opens a new episode and goes out at once. The
   false comment in `_execute_service_action` ("no CFG write bypasses it") is corrected. A routed signal never opens
   a CFG episode for a value URA no longer wants.
2. **Reserve nudge (A-HIGH-1).** `_same_reserve_desire` (reuses `_matches_desire` in both directions) at the four
   sites: supersede in `_episodes_step` and `_episode_note_evidence`, the S1 floor match in `episode_stakes` (S1 =
   witness below the floor itself), local-vs-commanded in `_cfg_headroom_state`.
3. **Page after write (B2, D-LOW-1).** Close notices raised in the gate are queued and sent by
   `WriteVerifier.flush_episode_pages`, called in a `finally` after the service call, each as a background task kept
   in `_episode_page_tasks` and cancelled by `cancel_all`.
4. **First send after a gap (B3).** An episode with no send yet treats its first real send as an open (sent, slot
   schedule and never-landed anchor restart).
5. **Restart (B4).** Each surface's paged state (open paged episode, else the page memory) rides the existing
   `wv_verified_records` KV blob under `_episode_pages` (absent when nothing was paged). Restored as page memory with
   reason `restart`; the next episode for the same value inherits it, so a CRITICAL sent before a restart still gets
   its "resolved" notice.
6. **Expiry (B5).** The 6 h close reads "still not applied after 6 hours; URA keeps trying hourly" (title "... still
   not applied"); a CFG episode reopened for the same value within 24 h (`DEFAULT_WRITE_EPISODE_PAGE_MEMORY_S`,
   rung 1) inherits the page state (no new first page, still a resolved notice).
7. **B6.** Episode attributes appear on the status sensor only while episodes are enabled.
8. **never_landed timing (A-MED-1).** Judged from `unlanded_since` (episode open, first real send, or rollback
   instant) over every sample since then; the latest send still anchors landed vs landed_late and the leg window.
9. **Slot jitter (A-MED-2).** `DEFAULT_CFG_RESEND_SLOT_TOLERANCE_S = 30` (rung 1; 0 = exact) in the slot check, the
   collapse loop and `next_resend_at`.
10. **Cloud-only evidence (D-MED-2).** With the witness on and no verdict (`physics_outcome is None`) the outcome is
    pending (fixes the zero-sample first-sweep page). After the window with no verdict the cloud decides, capped at
    HIGH.
11. **Reserve page cap (D-MED-3).** A reserve episode for the same desire within 24 h inherits the earlier page
    (silent if it had been resolved).
12. **Second rollback (D-MED-4).** After a resolved close, a new failure in the same CFG episode re-arms the page
    latches once per episode, so it pages and the 6 h expiry close is sent. Interpretation: "bounded by the 24 h rule"
    = the cross-episode memory in 6/11; within one episode the bound is one re-arm.
13. **LOWs.** `resend_slot_offset_s` clamps factor >= 1 and cap > 0 (else base); the collapse loop is bounded by
    `CFG_RESEND_SLOT_LOOP_MAX = 1000` (rung 1); rollback needs both opposite samples within 600 s of the flip; the
    cloud-hold lookup fails open unless the CFG write entity is itself an `enphase_ev` entity with a config entry, and
    drops a translation key that is ambiguous inside that entry (registry only).
14. **Review C sites.** New tests in `quality/tests/test_ec_write_resilience_fixup.py` (and one in
    `test_ec_write_resilience_nm.py`) anchor every GREEN site in review C's list, plus the config extremes.

Found during the fix-up: the rollback attribution anchor (`landed_epoch`) was the latest send time, so a cloud switch
that snapped back after a send but before the battery was seen in the commanded state could be read as a post-landing
flip. Harmless before (the latch swallowed it); with decision 12's re-arm it would have paged. It is now the data time
of the first passing sample.

## Review fix-ups round 2 (re-reviews B / D, `docs/reviews/code-review/v5.109.18_ec_write_resilience_fixup_{B,D}.md`)
Orchestrator decisions ("Page once. Page when resolved."; a new failure after a resolved one is a new episode):
1. **D2-HIGH-1.** Page memory is inherited only if the remembered episode closed UNRESOLVED (expiry, restart,
   supersede without landing) AND the new same-value episode opens within `DEFAULT_WRITE_EPISODE_INHERIT_GAP_S = 1800`
   (rung 1) of that close. A resolved close (reason `landed`, or outcome landed / landed_late / cloud_disagrees)
   clears the memory; a resolved open episode is not persisted at a restart. An inheriting episode always owes its
   close notice. Supersedes decisions 6 and 11 of round 1 (24 h memory, "silent if resolved").
2. **D2-MED-1.** The memory is dropped on each sweep when the command or a fresh desire wants the other value
   (reserve: outside the tracked nudge band).
3. **B-HIGH-1.** `_settle_page_memory` (first thing in `_episodes_step`): restored page state with no open episode
   gets "no longer needed" (desire moved), "resolved" (wanted value live: cloud switch for CFG, local witness for
   reserve), or is adopted into an episode.
4. **B-MED-1.** Smaller of the two options: in `_cfg_episode_superseded`, a ledger stamp older than the episode's last
   send is not a supersede (no change to the tap ordering).
5. **D2-LOW-1.** `_reserve_last_nudge_pair` is stamped where the strategy emits the nudge (the EVSE overlay restores
   it, as it does the nudge clock); only that pair counts as one desire.
6. **D2-LOW-2.** Expiry text: "URA keeps re-sending it on a backoff (next in about 5 min, then up to hourly)" at the
   defaults; "keeps trying hourly" only when the first step is already the cap; "every decision cycle" at kill.
7. **D2-LOW-3.** Traced: a cloud-only reserve `reverted` is reachable but cannot page CRITICAL, because the outcome
   change forces a stakes refresh and reserve S1 needs a fresh local reading. No code change; anchored by a test.
8. **B-LOW-1** (each call flushes only the pages its own gate queued), **B-LOW-2** (no page task after
   `cancel_all`; re-allowed on the next live sweep), **B-LOW-4** (desire stamp older than the last send does not
   supersede, same rule as 4) fixed. **B-LOW-3 deferred**: saving the KV blob on first page adds a new write trigger
   to the 15-min persist cadence; the residual is a duplicate first page after an unclean stop within 15 min of a
   page.

Known residual (round 2, fixed in round 3 item 3): `_reserve_last_nudge_pair` was RAM-only.

## Review fix-ups round 3 (framing D re-pass, `docs/reviews/code-review/v5.109.18_ec_write_resilience_round2_D.md`)
Version note: this release moved from v5.109.18 to **v5.109.19** (v5.109.18 shipped separately: push image form,
URL check, memory baseline, AI cap). Review record filenames keep the v5.109.18 prefix.

Design: the restart-memory surface leaked in rounds 1, 2 and 3 because restored pages were settled in the sweep
only, while the gate and evidence paths could open an episode first. Round 3 routes every restored, unclosed page
through ONE function, `_settle_restored_page`, called at the top of `_open_episode` (so every open path passes it)
and by the sweep. Persisted record = {value, severity, escalated, closed, reason, nudge pair}.
1. **D3-HIGH-1.** No restart "resolved" for charge-from-grid on the cloud switch: the CFG page is always adopted
   into an episode and the live battery-power verdict (D1) closes it (landed close) or keeps it open (never landed:
   no second page). The reserve keeps its restart close-out on the local Envoy witness.
2. **D3-MED-1.** Same value opening first (gate tick or evidence) adopts the restored page, regardless of downtime
   (the 30-min inherit gap never applies to a restored page). No second first page.
3. **D3-MED-2.** A different value opening first sends the restored page's "no longer needed" close first (queued
   after the write on the gate path), then opens fresh.
4. **D3-MED-3.** The nudge pair is persisted with the page; when neither the live nor the stored pair is known, a
   value and its nudge neighbour are one desire (pre-round-2 rule, scoped to page-memory comparisons only).
5. **LOW teardown.** `cancel_all` bumps a teardown generation; a sweep re-allows page tasks only if it started
   (captured the generation before its first await) after the latest teardown.
6. **LOW close ownership.** Each gate call queues its closes into its own list and hands them over at return (no
   await between that and the caller's take), so a concurrent call can no longer take them.
Existing test `test_restart_write_landed_during_restart_gets_resolved_close` (round 2) pinned the cloud-only
resolved close (the D3-HIGH-1 defect); it now asserts the close comes from the battery verdict.

## Live Validation (prospective)
- **D1:** next CFG charge: `cfg_outcome` = `landed` within 8 min of the ON dispatch. `undecided_no_power` while all
  three Envoy inputs are fresh means the wiring is broken.
- **D2:** one-shot `notification_log` query at disposition: CRITICAL rows with hazard `envoy_write_verification` or
  `envoy_write_episode` <= count of S1 episodes in the anomaly log; baseline 119 in 30 d.
- **D3:** next failed CFG write: HA log `Energy: executed switch.turn_*` lines at about +0/+5/+15/+35 min (each up to
  30 s early, slot tolerance), DEBUG suppression lines between.
- **Fix-up B1:** on the next TOU transition that turns CFG OFF through the manager path, a `write_episode_close` row
  with reason `superseded` and no "rolled back" page.
- **D5:** attributes `cfg_outcome`, `cfg_outcome_at`, `write_episode` present and non-null after the first CFG
  dispatch post-restart.
