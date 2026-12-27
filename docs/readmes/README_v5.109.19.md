# URA v5.109.19: Enphase write resilience (battery witness, one page per episode, CFG backoff) + WhatsApp alerts from the second line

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

## Also in this release: WhatsApp alerts from the second line

Card: NM-WHATSAPP-SECOND-LINE-SENDER-1

Card NM-WHATSAPP-SECOND-LINE-SENDER-1. Plan: `docs/planning/PLANNING_nm_whatsapp_second_line_sender.md` (Tier 2,
operator-elevated to three framing-disjoint reviews). Plan review:
`docs/reviews/code-review/PLANREVIEW_nm_whatsapp_second_line_sender.md`.

## Why
URA WhatsApp alerts were sent from the operator's own number into the self-chat, and self messages don't make the
phone notify. Operator 2026-12-27: "I thought we agreed the messages would start coming from the second number to alert
me. Self messages don't page. Should be config." Decisions: "Alerts only and safe word only"; "On at deploy".

## What
- **D1 option.** Notifications step, "WhatsApp sending line" (`nm_whatsapp_sender_entry`, rung 2). The dropdown lists
  "Default (first bridge)" plus each `wa_bridge` config entry by title, and stores the entry id. Hidden when the install
  has no `wa_bridge` entries (Wigton). A stored id that no longer exists shows as Default. The key is not in
  `OPTIONS_RELOAD_SUPPRESS_KEYS`. (Corrected v5.109.20: the CM reload does NOT rebuild NM. NM re-copies the CM options
  only at the top of `async_notify` / `_repeat_alert`, so diagnostics, inbound line matching and other non-alert
  reads kept the old value until the next alert or a restart. Since v5.109.20 `_wa_sender_option` reads the live CM
  entry options, so a save applies on the next send.)
- **D2 send (alerts only).** `_send_whatsapp` is the single WhatsApp send site. Its alert callers (`async_notify`,
  `_send_on_channel`, `_ls_send_text`, `_ls_round_send_combined`, `_repeat_alert`, `_deliver_digest` x2,
  `async_test_notification`) leave `sender_entry=None`, which applies the option: top-level `config_entry_id` when it
  names a LOADED `wa_bridge` entry whose bridge is not known-down. Its one reply caller, `_send_reply`, passes the line
  the inbound arrived on (fix-up B1): a self-chat command's reply (diag menu, status, unknown reply, ack confirmation)
  goes out on the main line with no `config_entry_id`, exactly as before; the second-line safe-word confirmation goes
  out on the second line. Unset or `"default"` leaves every payload byte-identical to before. If the line can't be
  used, the send goes out once via the default line with a WARNING (once per state change), sets
  `channel_health.whatsapp.sender_fallback`, and raises a HIGH `stuck_signal` (`nm_whatsapp_sender_fallback`).
  `whatsapp_sender_fallbacks` counts fallback SENDS that went out (a fallback whose default send was then skipped or
  failed is not counted). Boot ordering (fix-up B2): while HA is not yet running, or within
  `NM_WHATSAPP_SENDER_BOOT_GRACE_S` (rung 1, 120 s) of NM setup, a fallback is logged at INFO and sent via the default
  line but does not page and consumes neither the local state latch nor the per-day stuck-signal latch, so a real
  fallback after the grace still pages. `wa_bridge` was NOT added to `after_dependencies`: the 2026-06-12 Envoy
  incident showed a slow/dead after-dependency strands URA setup. When the line is usable again after a paged
  fallback, NM logs "usable again", stamps `channel_health.whatsapp.sender_recovered_at`, and fires the paired
  `fire_stuck_signal_recovered`. A `ServiceValidationError` from the call is retried `NM_WHATSAPP_SENDER_RETRY` = 1
  time without the key. wa_bridge 3.6.0 raises it only before sending (`/config/custom_components/wa_bridge/__init__.py`:
  `_resolve_bridge` lines 77-106 raises for an unknown or unloaded `config_entry_id`; `handle_send_message` calls it
  first via `bridge_for`, and its only other SVE is the `expiration` check at line 183, also before
  `bridge.send_message`; no other wa_bridge file raises SVE, grep 2026-12-27), so the retry cannot double-send. The
  2.x `whatsapp` domain ignores the option. `_wa_bridge_ready` takes the sender entry, so a down main bridge does not
  block a send on a usable second line.
- **D3 inbound.** On the sending line, a direct message delivered to the configured entry (event
  `config_entry_id` == option, `fromMe` not truthy: any truthy value is rejected, fix-up C LOW-1) is acted on only when the sender is a configured person under a strict
  digits-only matcher (at least 10 digits) and the body is that person's safe word: bare, or the window form in range
  (or over cap for an authorised sender, who gets the cap hint). Anything else increments `second_line_ignored` and
  gets no reply of any kind. The self-chat command set is unchanged. Legacy `message`/`phone` keys are honoured only
  on events without a `config_entry_id` (fix-up C LOW-3 / B5), so a bridge event carrying them goes through the same
  line / fromMe / safe-word gates.
- **D4 display.** NM diagnostics sensor: `whatsapp_sender_entry` (id + title) and `whatsapp_sender_fallbacks`. The
  inbound sensor's `by_command` shows `second_line_ignored`.

## Tests
`quality/tests/test_nm_whatsapp_second_line.py` (57 test functions, 83 cases with parametrisation) drives the real
`_send_whatsapp`, `_handle_whatsapp_reply` with the scheduled `_process_inbound_reply`, the real options-flow step and
the real CM update listener. Every plan test name is present. The build's per-site mutation table lives in its build
report and is not committed; review C re-ran three of its sites (S9, S10c, S11) and the fix-up drill table (15 sites,
all RED) is in `docs/reviews/code-review/v5.109.19_nm_whatsapp_second_line_B.md`. `test_nm_echo_guard.py`: the
`_wa_bridge_ready` stub takes the new optional argument, and three source-grep tests
(`test_process_inbound_checks_echo_before_command_parse`, `test_send_reply_routes_through_recording_senders`,
`test_echo_drop_counts_in_inbound_telemetry`) were converted to behavioural tests.

## Deploy step (Madrone)
1. Before setting: record the 7-day NM WhatsApp send count from the NM delivery log (daily count goes here):
   `TBD at deploy`.
2. Set the option to `01M8Q2H4JP1MY1M7TS3CCD771M` ("WhatsApp 2") through the CM options flow REST API (plan §10):
   open the flow, pick `coordinator_notifications`, submit its current values plus the sender entry, and echo each
   following NM step's pre-filled values until `create_entry`.
3. Confirm `core.config_entries` CM options hold the id and the HA log shows one CM reload.

## Live acceptance (prospective; replace with a Validated table after restart)
1. Before the option is set, a test notification arrives as before (self-chat). No sender log lines.
2. After the option is set, a test notification arrives from ..7544 and the phone sounds (operator confirms). No
   fallback warning; `whatsapp_sender_fallbacks` = 0; `whatsapp_sender_entry` shows WhatsApp 2.
3. Fire check: each of the operator's next messages to ..7544 (Hermes traffic) increments `second_line_ignored`. URA
   sends nothing back: no NM delivery-log row and no "Sorry, I didn't understand" in that chat.
4. The safe word typed in the ..7544 chat during a test alert: ack recorded once, and the confirmation arrives in the
   same chat (payload carries `config_entry_id` = WhatsApp 2).
5. Self-chat on the main line: `diag` still returns the menu IN THE SELF-CHAT (not in the ..7544 chat).
7. Restart with the option set: no `nm_whatsapp_sender_fallback` page during boot (at most an INFO "during startup"
   line).
6. Fallback (operator-approved, not during sleep): disable WhatsApp 2 briefly. A test notification still arrives
   (self-chat), a WARNING is logged, `whatsapp_sender_fallbacks` = 1, and the HIGH stuck_signal reaches a non-WhatsApp
   channel. Re-enable it, and the next send comes from ..7544 again.

## Not done
- Nothing from the plan deferred. Fix-up round 1 dispositions are in the three review records.
- Review C LOW-2 (strict matcher compares the last 10 digits only) is deferred: the attacker would still need the safe
  word and a WhatsApp number cannot be spoofed; tracked in review C's disposition table.
- One addition beyond the plan text: the second-line window pre-check also drops a bad window shape (`duke 0m`), a
  window form while `NM_SAFEWORD_WINDOW_ENABLED` is False, and an over-cap request from an unauthorised sender. In each
  of these cases `_process_inbound_reply` would otherwise send its unknown reply, which INV-SILENT forbids.

## Validated 2026-12-27 (post-restart; Madrone restarted 14:57 and 15:12 CST, Wigton 15:05 CST)
| Criterion | Result | Evidence |
|---|---|---|
| Installed at both houses | PASS | marketplace install v5.109.19 at Madrone and Wigton; on-disk manifest `v5.109.19`, `_settle_restored_page` and `_NM_WA_REPLY_LINE` present in the installed files |
| No URA errors after restart | PASS | supervisor core log scan at both houses: no `universal_room_automation` ERROR/Traceback |
| Enphase D5 attributes after first CFG dispatch | PENDING organic | `sensor.ura_energy_coordinator_battery_strategy.write_episode` = null at 15:15 (no episode open; no CFG dispatch since restart). Next overnight charge window decides D1/D3/D5 |
| Enphase D2 page count | PENDING disposition | one-shot `notification_log` query at disposition against the 119-in-30-days baseline |
| WhatsApp option set (live 2) | PASS (config side) | CM options diff vs pre-save snapshot: only `nm_whatsapp_sender_entry` changed (None -> WhatsApp 2 entry id); `sensor.ura_notification_manager_notification_diagnostics.whatsapp_sender_entry` = `{"title": "WhatsApp 2"}`, `whatsapp_sender_fallbacks` = 0 |
| WhatsApp option applies on save | FAIL, carded | the save did NOT reach NM until an HA restart (NM is built in the integration entry's setup; the CM reload does not rebuild it). The claim above that "a save reloads the CM entry and NM rebuilds with it" is WRONG. Card NM-OPTIONS-STALE-UNTIL-RESTART-1 |
| WhatsApp live 7: restart with option set, no boot fallback page | PASS | after the 15:12 restart, fallbacks = 0, no `nm_whatsapp_sender_fallback` log line |
| WhatsApp live 2-5 (phone rings from ..7544; Hermes traffic ignored; safe word acks in that chat; `diag` stays in the self-chat) | PENDING operator / organic | needs the next real alert and an operator text in each chat; no test notification sent on the operator's behalf |
| WhatsApp live 6 (forced fallback) | NOT RUN | needs the operator to disable WhatsApp 2 briefly |

Full suite on the merged release: 26,843 passed / 3 failed. The three failures are the `test_nm_life_safety_slot_precedence.py` DB-ack tests that fail the same way on the pre-merge base (write-queue timing under load), not this release. Energy domain 5,282/5,282 and notification domain 1,300/1,300 green on the branches.
