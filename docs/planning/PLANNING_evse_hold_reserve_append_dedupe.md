# PLANNING: EVSE-hold reserve re-send dedupe (EC-EVSE-HOLD-RESERVE-RESEND-1)

Status: plan, not built. Tier 3 (energy reserve emission inside the one reserve-composition overlay). Operator approved the fix 2026-12-18 ("Yes fix this but first find out why it works this way"); the "why" is `docs/planning/AUDIT_evse_hold_reserve_resend_prior_art.md`. Revised after two plan reviews (completeness+goal, build-prediction). Operator checkpoint required before deploy.

## 0. Institutional context verified

Read in full: `AUDIT_evse_hold_reserve_resend_prior_art.md`; card `kanban.data.yaml:37508`; `PLANNING_ec_reserve_oracle_phase2.md` :275 (overlay append "not routed", Reviewer D told to break it), :659-661 (integration drops same-value writes, hence the nudge), :805 ("appends unconditionally each tick ... Rule G never sees overlay writes"). Energy invariants campaign and strategy reference skills (Bug Class #53; `_reserve_action` as the one decision-side writer; INV-R1/R3, INV-D2-LEDGER, INV-DP3/DP5). HVAC and presence docs not applicable.

Code re-read (all `custom_components/universal_room_automation/domain_coordinators/`):

| Piece | Verdict | Where |
|---|---|---|
| Send/skip decision (rules C/T/L/G) | REUSE `BatteryStrategy._reserve_reference_decision(target, cloud, wv)` | `energy_battery.py:8483-8577` |
| Deadband | REUSE `RESERVE_DISPATCH_DEADBAND_PCT = 2` | `energy_const.py:740` |
| Trusted local witness + low-SOC guard | REUSE `WriteVerifier.trusted_local_reserve` (inside the decision) | `energy_write_verify.py:543-593` |
| Same-desire spacing | REUSE rule G, `RESERVE_RESEND_MIN_GAP_S = 900` (inside the decision) | `energy_const.py:777`, `energy_battery.py:8545-8558` |
| Last-dispatch stamps | REUSE `_reserve_last_attempt_value/_at` (stamped in the dispatch tap) | `energy.py:11047-11049` |
| Cloud reference read | REUSE `self._battery._get_state_float(reserve_entity)` (same read as `_reserve_action`) | `energy_battery.py:8421-8425` |
| Verifier handle | REUSE `getattr(self, "_write_verifier", None)`, already bound as `_wv_overlay` | `energy.py:6175` |
| Stand-down gate | REUSE `_standdown_pinned_on`, unchanged, stays first | `energy.py:6177-6192`, `:6338-6344` |
| Ledger stamp + anchor rule | REUSE the existing stamp blocks (in-place and append) incl. `_ledger_anchor_moves` | `energy.py:6351-6372`; anchor rule `energy_battery.py:368+` |
| Writer allowlist / chokepoint lint | REUSE `RESERVE_SET_VALUE_WRITERS`; count for `_apply_evse_battery_hold` stays 1 | `energy_const.py:3104-3121`, `quality/tests/test_reserve_write_chokepoint_lint.py` |
| Churn alarm | UNCHANGED, `DEFAULT_BATTERY_WRITE_CHURN_MAX_PER_H = 12`, `note_dispatch` | `energy_const.py:728`, `energy_write_verify.py:1690` |
| Effective-desire trip-wire | REUSE, composes the EVSE hold | `energy_write_verify.py:2235-2253`; `RESERVE_ENFORCED_DIVERGENCE_TRIPWIRE_S = 2700` |
| Overlay heartbeat interval | NEW `EVSE_HOLD_RESERVE_REFRESH_S` (rung 1), §6. Grep of `energy_const.py`, `const.py`, `config_flow.py`, `options_flow.py`, `number.py`, `domain_coordinators/*` for REFRESH/HEARTBEAT/RESEND found only `RESERVE_RESEND_MIN_GAP_S` (minimum spacing, opposite semantics). |
| Post-boot one-shot flag | NEW instance attribute `_evse_overlay_booted_send_done` (bool, RAM only, default False). No equivalent: the strategy path has no post-boot forced send. |

Config-first: no knob fixes it (card gate 1b, re-confirmed). Raising the churn limit hides it; the EVSE-hold switch drops the protection.

Memory note: `project_battery_soc_envoy_not_span.md` calls the local reserve sensor untrusted; code since 06f243d44 trusts it with a low-SOC guard. Code wins.

## 1. Measurement: which overlay leg produced the writes

Window 2026-12-11 → 12-18 (recorder retention), 166 reserve writes, 113 same-value repeats (audit §4).

- **Append leg (E4):** hold value equals the strategy desire (activity rows `value == desire`, owner `evse_battery_hold`: 12-11, 12-13 ×2, 12-14, 12-15 06:06Z, 12-16, 12-18). These are the midnight and 12-13 afternoon runs: ~110 of the 113 repeats.
- **In-place leg (E3):** hold above the strategy desire (activity rows 12-15 19:46Z value 96 desire 10; 12-17 19:12Z 85/15; 19:39Z 89/15). Recorder writes in those windows: 9 total (12-15 13:46/13:51 96, 13:56 10; 12-17 13:01/13:16 85, 13:21 15, 13:29/13:44 89, 13:49 15 local), of which 3 are same-value repeats. These sessions were short DP-transition holds, so E3 churn is reachable (see repro in §3) but measured small (~3 repeats in 8 days).
- Leg attribution is by row shape (`value` vs `desire`), not a logged leg field; recorder call events carry no origin. Good enough for go/no-go; the fix covers both legs.

## 2. Falsifiable invariants

Notation: `H = int(hold_reserve)` after composition, computed once and used everywhere (E4: max of `_evse_hold_soc`, `_last_reserve_level_desired` or ledger, `_dp_decision_soc`; E3: `effective = max(existing, hold, dp)`). "Readable reference" = the trusted local reading if trusted, else the cloud number.

- **INV-H1 (no undercut, exact).** While an EVSE hold is active, every reserve action the overlay leaves in `decision["actions"]` carries a value `>= H`: exactly `H` when the overlay raised or appended (the overlay never emits the nudge), or the strategy's own untouched action when the in-place leg did not raise it (review fix-up: E3 passes the strategy's action through, which is already `>= H`). After any overlay tick that did not stand down and in which the overlay raised or appended, `_last_reserve_level == H`; on an E3 pass-through the ledger is the strategy's own stamp (`>= H`), as before this cycle.
- **INV-H2 (correction never suppressed).** The overlay sends `H` on a tick (stand-down excepted) whenever: the trusted local reading is `>= deadband` away from `H`; or no trusted local and the cloud is None or `>= deadband` away from `H`; or rule L fires; or it is the first overlay tick after boot (§4 step 4). It MAY skip when no trusted local, the verifier is None, and the cloud reads within deadband of `H` (rule C skip) — stated, accepted, same as the strategy path.
- **INV-H3 (no idle churn, scoped).** With `H` unchanged and the readable reference within deadband of `H` (trusted local, or cloud when local is untrusted), the overlay dispatches nothing after the first post-boot send, plus at most one per `EVSE_HOLD_RESERVE_REFRESH_S` when that is > 0. Out of scope and accepted: untrusted/absent local + cloud stale and `>= deadband` from `H` (the 12-16 shape: cloud 10, hold 48). Rule C is never gap-gated, so the overlay keeps sending every tick there, exactly as today; tracked on the stale-cloud class, not fixed here.
- **INV-H4 (parity).** Byte-identical: `_reserve_action` and all its callers, `_reserve_reference_decision`, `force_redispatch`, the blind path, the stand-down gate and its early return, the churn alarm, `_record_reserve_dispatch`. Changed: E3 and E4 only.

Break-it targets for Reviewer D: H1 and H2 at config extremes (§5), and the H3 scope edge.

## 3. Producer and consumer checks

- Producer: `H` composition, E4 `energy.py:6290-6335`, E3 `energy.py:~6224-6252`. Dependencies: `_evse_hold_soc` captured at entry (`energy.py:7380-7383`); `_last_reserve_level_desired` stamped by `_reserve_action` each tick; ledger restored at boot (`energy.py:1381`); DP soc. Healthy per audit.
- Reference: local Envoy reserve sensor (equal to the sent value on 103/113 repeats), cloud number (112/113). Fire check: overlay re-sends fired ~12/h every night EVSE session; corrective fires 0 of 113.
- E3 repro (build-prediction HIGH-2): desire 20, hold 45, local 45. Strategy rule T sees local 45 vs target 20 → candidate; rule G compares against last attempt 45 ≠ 20 → strategy emits 20 every tick; overlay rewrites to 45 → 45 dispatched every tick. Fixed by D1 on E3.
- Consumers of a dispatched overlay action: `_execute_breaker_safe_dispatch` (`energy.py:8346-8370`) → `_tap_write_verifier` (`energy.py:11180`): ledger stamp, `_record_reserve_dispatch` (activity row; reads `_reserve_reference_source` at `energy.py:11140`), `note_dispatch` (churn), `verifier.schedule`. Trust consumers: write-verify, reversion sweep (ledger). Display: activity log, battery strategy sensor.
- Forward trace of a skip: no dispatch, no churn count, no verify schedule, no activity row. Ledger still stamped to `H`, so the reversion sweep compares hardware to `H`; the effective-desire trip-wire catches a silent revert after 2700 s; rule T catches it the next tick when local is trusted (local drops `>= 2` → send).
- `_reserve_reference_source`: the overlay call is the last writer on the tick; the activity row (`energy.py:11140`) reads it. Intended: on an overlay send it names the reference that justified the overlay's action. On a skip no row is written.

## 4. Reserve emission-site enumeration (Bug Class #53)

Independent grep of `number.set_value` over `energy.py`, `energy_battery.py`, plus `RESERVE_SET_VALUE_WRITERS` and the `_reserve_action(` callers.

| # | Site | Kind | Touched? |
|---|---|---|---|
| E1 | `energy_battery.py:8379 _reserve_action` | reserve (one decision-side writer) | No |
| E1a | `_result` `energy_battery.py:8682` | via E1 | No |
| E1b | attain/bypass `energy_battery.py:6571` | via E1 | No |
| E1c | blind de-escalation `energy_battery.py:7487` (`witness_reference=False`) | via E1 | No |
| E2 | `energy_battery.py:9023 force_redispatch` (2 counted literals) | reserve | No |
| E3 | `energy.py:~6224-6288` overlay update-in-place: rewrites the strategy's action to `effective` | reserve (rides E1's action) | **Yes** |
| E4 | `energy.py:6346-6350` overlay append | reserve | **Yes** |
| R1 | `energy.py:11236 _tap_write_verifier` | reader | No |
| R2 | `energy.py:8148 _evaluate_battery` | reader | No |
| — | `energy.py:10242/10266` pool speed, `energy_pool.py`, `radar_tuning.py`, `energy_dtg.py` | non-reserve | No |

Overlay call sites, both fixed by the in-method change: `energy.py:7385` (timer) and `energy.py:8103` (`_evaluate_battery` TOU path). The chokepoint lint table is not edited (E4 keeps its one literal; E3 mutates an existing dict, or removes it, adding no literal).

## 5. D1: the gate (one helper inside `_apply_evse_battery_hold`, used by E3 and E4)

Shape, in order:

1. Compose `H = int(...)` once per leg (L3). Stand-down check on `H` stays first, with its existing early `return decision` before any new call (L5).
2. Local closure `_overlay_should_send(H) -> bool`:
   - `cloud`: `self._battery._get_state_float(reserve_entity)` in try → None.
   - `fn = getattr(self._battery, "_reserve_reference_decision", None)`; if None → return True (fail open).
   - Call `fn(H, cloud, _wv_overlay)` fresh each tick; never reuse the strategy's cached outcome (L1).
   - Guard the result: `isinstance(res, tuple) and len(res) == 2`, else True (L4). Exceptions → True.
   - `send = bool(res[0])`. The returned emit value is **ignored**: the overlay always emits `H`.
   - Nudge isolation (review 2 MEDIUM-2, review 1 MEDIUM-1): save `_reserve_last_nudge_at` before the call and restore it after, so an overlay call never moves the strategy's nudge clock. Nudging stays strategy-only. This also removes the target=100 → nudge 99 undercut (`_nudge_value`, `energy_battery.py:357-365`).
   - Post-boot one-shot: if `not getattr(self, "_evse_overlay_booted_send_done", False)` → set it True and return True. Rationale: with heartbeat 0, nothing else heals a mismatch between the restored ledger and hardware when the cloud also reads `H` (rule C skip). One send per HA start, at the first overlay tick.
   - Heartbeat, only if `EVSE_HOLD_RESERVE_REFRESH_S > 0`: if `not send` and (`_reserve_last_attempt_at` is None, or older than the interval, or `_reserve_last_attempt_value != H`) → True. Stamps read via `getattr(..., None)`.
3. **E4 (append):** if send → append `{"service": "number.set_value", "target": reserve_entity, "data": {"value": H}}`. Then, send or skip, run the existing ledger stamp with `_new = H`.
4. **E3 (in-place):** after computing `effective` and its stand-down check, the gate runs ONLY when the overlay raised the value (`int(effective) != int(existing_val)`). Not raised → the strategy's own action (blind release, strategy nudge, e.g. desire 100 → 99) passes through byte-identical, with no overlay ledger stamp (pre-cycle behaviour). Raised: if `not _overlay_should_send(effective)` → remove that action; else set its value to `effective`; in both cases stamp the ledger to `effective` with the append leg's anchor rule. Fix-up after code review (A-M1, B-M1, D-LOW-3).
5. Debug log on skip naming leg and `_reserve_reference_source`.
6. **Below-H inside the deadband (fix-up, D-LOW-1):** after a skip decision, if the reference reading (trusted local if trusted, else the cloud) is not None and strictly < H, send anyway, spaced by rule G's same-value gap (`RESERVE_RESEND_MIN_GAP_S`, `_reserve_last_attempt_value/_at`): send when the last attempt is not H or is ≥ 900 s old. This stops hardware sitting at H−1 forever (old code re-sent every tick) while staying ≤ ~4 sends/h, under the 12/h churn alarm. It only adds sends; no raise is suppressed.
7. **Observation mode (fix-up, B-LOW-1):** the post-boot one-shot is not consumed while `_observation_mode` is on (dispatch is skipped there).

Ledger semantics (L2, review 1 MEDIUM-2): action value = `H`; ledger `_last_reserve_level = H`; `_last_reserve_level_at` advances only when `_ledger_anchor_moves(old, H)` is true (existing anchor rule, `energy_battery.py:368+`), identical on send and skip. No nudge send exists on the overlay, so there is no nudge ledger case. The dispatch tap stamps the same `H` on a send.

Low-SOC guard during holds (review 1 LOW-2): when SOC sits near the hold, the guard can mark local untrusted → rule C on the cloud. With a stale cloud that reads `H`, the overlay skips; this is the same exposure the strategy path has today, bounded by the trip-wire. Known, not worsened.

Trip-wire at boot (review 1 LOW-3): before `_evse_hold_soc` is restored the effective-desire composition can omit the hold. Pre-existing, not fixed here; the post-boot one-shot send limits the impact.

Exec-extraction: tests exec-extract `_apply_evse_battery_hold` with fake `self`. Every new read uses `getattr` with a default that yields today's send. Existing fakes stay green except tests asserting a dispatch that is now correctly skipped; the build report lists each with the reason.

### Acceptance criteria
- **Verify:** trusted local = H, cloud = H, after first post-boot send → E4 emits no action; `_last_reserve_level == H`.
- **Verify (discriminating):** trusted local = H − 2 → action with value H. A stamp-equality implementation would skip here; the fix sends.
- **Verify:** verifier None, cloud None → send H. Verifier None, cloud = H, after the post-boot send → skip (rule C).
- **Verify:** first overlay tick after boot with every reference equal to H → send once; second tick → skip.
- **Verify:** untrusted local + stale cloud (cloud 10, H 48) → send on EVERY tick of 12 (today's behaviour, accepted).
- **Verify:** E3 repro (desire 20, hold 45, local 45) → after the first send, no reserve action on later ticks; ledger = 45.
- **Verify:** overlay call leaves `_reserve_last_nudge_at` unchanged; a strategy raise within 900 s still nudges.
- **Verify:** H = 100, cloud 100, local 97 → emitted value 100 (never 99).
- **Verify:** stand-down pinned on H → no action and no ledger stamp (unchanged).
- **Verify:** decision returns a non-tuple / raises / is absent → send.
- **Verify:** heartbeat 3600: last attempt H 3601 s ago → send; 3599 s → skip; heartbeat 0 → skip.
- **Test:** `quality/tests/test_evse_hold_reserve_append_dedupe.py`: `test_skip_when_local_holds_value`, `test_raise_never_suppressed_local_below`, `test_verifier_none_cloud_none_sends`, `test_verifier_none_cloud_equal_skips`, `test_post_boot_one_shot_send`, `test_stale_cloud_untrusted_local_sends_every_tick`, `test_inplace_leg_skip_when_hold_above_desire`, `test_overlay_does_not_move_nudge_clock`, `test_hold_100_never_emits_99`, `test_standdown_still_first`, `test_skip_still_stamps_ledger_both_legs`, `test_fail_open_bad_decision_result`, `test_heartbeat_interval_boundaries`, `test_reversion_sweep_no_false_revert_after_skip`, `test_hour_of_ticks_at_most_one_dispatch` (12 ticks through the real tap; `note_dispatch` count ≤ 1 with trusted local).
- **Test:** existing `test_reserve_write_chokepoint_lint.py`, `test_ec_reserve_oracle_phase2.py`, `test_evse_drain_precedence_session_b2b_*`, `test_evse_drain_precedence_session_b2c1_fixup.py`, `test_ec_stage_a_floor_and_blind.py`, `test_reserve_write_rows.py`, `test_energy_pause_release_hygiene.py`, `test_battery_inclement_precedence.py`, `test_reserve_governor_ab.py` green.
- **Live:** next overnight EVSE session. Precondition: confirm the local witness was trusted that night (reserve_write rows' `reserve_reference_source == local`, or local sensor available with SOC outside the guard band). Then: recorder `call_service number.set_value` on `number.iq_battery_hacs_battery_reserve` ≤ 2 per charging hour; no `battery_write_churn` reserve_soc row in `anomaly_log`; `sensor.envoy_482543015950_reserve_battery_level` at the hold value throughout; no `write_reverted` / `reserve_enforced_divergence` reserve rows. If the precondition fails (stale cloud night), the expected result is today's ~12/h and the criterion is "not evaluated", not "fail". Discriminator: old code on a trusted-local night shows ~12 calls/h and a churn row at 13.

## 6. Config-extreme and combinatorial tests (D2)

Parametrized, asserting INV-H1/H2 per case:
- hold SOC 5 / 50 / 100 × desired-or-ledger None / below / above hold × DP None / above both; both legs.
- `_tick_reserve_floor` above hold: desired carries it; overlay emits ≥ it.
- floor > target inversion: target 30, floor 60, hold 45 → H 60; local 59 → skip (inside deadband, same-value attempt within 900 s); local 58/57 → send (|local − H| ≥ 2 = rule T). Corrected at build: the earlier "58 → skip" contradicted the deadband.
- H 100 × cloud 100 × local 97 → send 100.
- local trusted / low-SOC-guard / unavailable × cloud None / equal / stale (cloud = H while local = H − 5; cloud 10 while H 48).
- Boot: verifier None, `_last_reserve_level_desired` None, ledger restored → one send of H.
- Rule G edge: last attempt H 899 s / 901 s ago.
- Kill switches: `RESERVE_LOCAL_WITNESS_ENABLED=False`, `RESERVE_LEDGER_SEND_ENABLED=False`, `RESERVE_SAME_VALUE_NUDGE_ENABLED=False`, `RESERVE_RESEND_MIN_GAP_S=0`.

## 7. Numbers and knobs

| Number | Rung | Why |
|---|---|---|
| `RESERVE_DISPATCH_DEADBAND_PCT = 2` (reused) | 1 | Operator "keep ±2"; shared with the strategy path |
| `RESERVE_RESEND_MIN_GAP_S = 900` (reused) | 1 | Pinned to the pending-attempt age by test |
| **NEW `EVSE_HOLD_RESERVE_REFRESH_S = 0`** in `energy_const.py` | 1 | Heartbeat for an unchanged hold; a trust change on a reserve path, so review-gated. `<= 0` = no heartbeat. |

Default 0 (both plan reviewers agree; operator to confirm, Q1). With a trusted local reading a silent revert is caught by rule T the next tick. Without one, the cloud reads the held value and a plain same-value heartbeat is dropped by the integration (phase-2 plan :659-661), so it heals nothing; making it heal needs a nudge, which moves the held reserve. The strategy path has no heartbeat and 8 days showed zero corrective re-sends. The post-boot one-shot covers the one case a heartbeat would have helped. Revival trigger: a `reserve_enforced_divergence` or `write_reverted` reserve row during an EVSE hold on a tick where the overlay skipped.

### Follow-up (not this cycle)
- **EC-EVSE-HOLD-OVERLAY-NUDGE-1** (Reviewer D MEDIUM, pre-existing): on a raise while the cloud already reads H, the overlay sends plain H, which the integration drops as a same-value write. Option: the overlay emits `_reserve_emit_value(H)` and owns the nudge clock instead of saving and restoring it. Not done here: it changes the emitted value (INV-H1 says exactly H).

## 8. Non-goals

- No change to `_reserve_action`, `_reserve_reference_decision`, `_result`, `force_redispatch`, or the blind path.
- No change to the churn alarm (card option B not taken), the stand-down gate, `_record_reserve_dispatch`, or `CONF_RESERVE_VERIFIABLE_MAX_AGE_S`.
- No fix for stale-cloud sends (12-16 CRITICAL class); the overlay keeps today's behaviour there.
- No fix for the boot trip-wire composition gap.
- No new entity, config field or DB schema.

## 9. Tier

Tier 3. Trigger: a send/skip gate on two reserve emission legs inside the single composition overlay, consumed by write-verify, ledger, reversion sweep and churn; cost-and-safety (home battery drained into the EV). Plan reviews done (two, plus goal fidelity); this revision addresses them. Build: `ura-super-builder`. Code reviews A/B/C(mutation)/D, then orchestrator re-grep and mutations: bypass the skip on E4 → `test_hour_of_ticks_at_most_one_dispatch` red; bypass on E3 → `test_inplace_leg_skip_when_hold_above_desire` red; force skip → `test_raise_never_suppressed_local_below` red; drop the stamp on skip → `test_skip_still_stamps_ledger_both_legs` red; drop the nudge-clock restore → `test_overlay_does_not_move_nudge_clock` red; drop the boot one-shot → `test_post_boot_one_shot_send` red. Operator checkpoint before deploy. PATCH bump. The ship commit updates `PLANNING_ec_reserve_oracle_phase2.md` :275/:805 (overlay now routed).
