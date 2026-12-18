# PLANNING: EVSE-hold reserve append dedupe (EC-EVSE-HOLD-RESERVE-RESEND-1)

Status: plan, not built. Tier 3 (energy reserve emission, the one reserve-composition overlay). Operator approved the fix 2026-12-18 ("Yes fix this but first find out why it works this way"); the "why" is `docs/planning/AUDIT_evse_hold_reserve_resend_prior_art.md`. Operator checkpoint required before deploy (Tier 3).

## 0. Institutional context verified

Read in full: `AUDIT_evse_hold_reserve_resend_prior_art.md`; card `kanban.data.yaml:37508`; `PLANNING_ec_reserve_oracle_phase2.md` at :275 (overlay append "not routed", Reviewer D told to break it), :659-661 (integration drops same-value writes, hence the nudge), :805 ("appends unconditionally each tick ... Rule G never sees overlay writes"). Skills loaded by context: energy invariants campaign / strategy reference (Bug Class #53, `_reserve_action` as the one decision-side writer, INV-R1/R3, INV-D2-LEDGER, INV-DP3/DP5). HVAC and presence docs not applicable (no HVAC/presence surface).

Code re-read this session (all `custom_components/universal_room_automation/domain_coordinators/`):

| Piece | Verdict | Where |
|---|---|---|
| Send/skip decision (rules C/T/L/G, nudge) | REUSE `BatteryStrategy._reserve_reference_decision(target, cloud, wv)` | `energy_battery.py:8483-8577` |
| Deadband | REUSE `RESERVE_DISPATCH_DEADBAND_PCT = 2` | `energy_const.py:740` |
| Trusted local witness + low-SOC guard | REUSE `WriteVerifier.trusted_local_reserve` (called inside the decision) | `energy_write_verify.py:543-593` |
| Re-send gap for same desire | REUSE rule G `RESERVE_RESEND_MIN_GAP_S = 900` (inside the decision) | `energy_const.py:777`, `energy_battery.py:8545-8558` |
| Last-dispatch stamps | REUSE `_reserve_last_attempt_value/_at` (stamped in dispatch tap) | `energy.py:11047-11049` |
| Cloud reference read | REUSE `self._battery._get_state_float(reserve_entity)` (same read `_reserve_action` uses) | `energy_battery.py:8421-8425` |
| Stand-down gate | REUSE `_standdown_pinned_on` (unchanged, stays first) | `energy.py:6177-6192`, `:6338-6344` |
| Ledger stamp + anchor rule | REUSE the existing append-leg stamp block | `energy.py:6351-6372` |
| Writer allowlist / chokepoint lint | REUSE `RESERVE_SET_VALUE_WRITERS` (count for `_apply_evse_battery_hold` stays 1) | `energy_const.py:3104-3121`, `quality/tests/test_reserve_write_chokepoint_lint.py` |
| Churn alarm | UNCHANGED `DEFAULT_BATTERY_WRITE_CHURN_MAX_PER_H = 12`, `note_dispatch` | `energy_const.py:728`, `energy_write_verify.py:1690` |
| Effective-desire trip-wire (silent revert detection) | REUSE, already composes the EVSE hold | `energy_write_verify.py:2235-2253`, `RESERVE_ENFORCED_DIVERGENCE_TRIPWIRE_S = 2700` `energy_const.py:~786` |
| Overlay heartbeat interval | NEW constant `EVSE_HOLD_RESERVE_REFRESH_S` (rung 1), see §6. Grep of `energy_const.py`, `const.py`, `config_flow.py`, `options_flow.py`, `number.py`, `domain_coordinators/*` for `REFRESH`/`HEARTBEAT`/`RESEND` found only `RESERVE_RESEND_MIN_GAP_S` (a minimum spacing, the opposite semantics). |

Config-first: no knob fixes it (card gate 1b, re-confirmed). Raising the churn limit hides it; the EVSE-hold switch drops the protection.

Memory note: `project_battery_soc_envoy_not_span.md` calls the local reserve sensor untrusted; code since 06f243d44 trusts it with a low-SOC guard. Code wins; the plan relies on the code.

## 1. Falsifiable invariants

- **INV-H1 (no undercut).** While an EVSE hold is active, no reserve value below `hold_reserve` (= max of `_evse_hold_soc`, `_last_reserve_level_desired` or ledger, `_dp_decision_soc`) is emitted by the overlay on any reachable path, and the commanded ledger `_last_reserve_level` is never left below `hold_reserve` after an overlay tick that did not stand down.
- **INV-H2 (raise never suppressed).** If the best available reading (trusted local, else cloud) is ≥ deadband below `hold_reserve`, or nothing is readable, or the verifier is None, the overlay appends a send on that tick (stand-down excepted, as today).
- **INV-H3 (no idle churn).** While the hold value is unchanged and the reading is within deadband of it, the overlay dispatches no more than once per `EVSE_HOLD_RESERVE_REFRESH_S` (0 = never), so steady-state overlay writes ≤ 1/h and the churn alarm cannot be tripped by the overlay alone.
- **INV-H4 (no-op parity elsewhere).** The update-in-place leg, the strategy path (`_reserve_action` and all its callers), `force_redispatch`, the blind path and the churn alarm are byte-identical.

Break-it targets for Reviewer D: H1 and H2 at config extremes (§5).

## 2. Producer and consumer checks

Value: the overlay reserve send.
- Producer: `hold_reserve` composition `energy.py:6290-6335` (max of hold SOC, desired-or-ledger, DP). Dependencies: `_evse_hold_soc` captured at entry (`energy.py:7380-7383`); `_last_reserve_level_desired` stamped by `_reserve_action` every tick; DP soc. Healthy per audit (12-18 composed 48 = desire 48).
- Reference reading: local Envoy reserve sensor (trusted 103/113 repeats equal), cloud number (112/113 equal). Both healthy enough that 113/113 repeats were no-ops.
- Fire check: overlay append fired ~12/h on every night EVSE session in 8 days (113 repeats / 166 writes). Corrective fires: zero.
- Consumers of the dispatched action: `_execute_breaker_safe_dispatch` (`energy.py:8346-8370`) → `_tap_write_verifier` (`energy.py:11180`): ledger stamp, `_record_reserve_dispatch` (activity row, change-gated), `note_dispatch` (churn), `verifier.schedule` (post-write verify). Trust decisions: write-verify and reversion sweep (read the ledger). Display: activity log, battery strategy sensor.
- Forward trace of a skip: no dispatch → no churn count, no verify schedule, no activity row. Ledger still stamped (D2 below), so the reversion sweep compares hardware to `hold_reserve` and the effective-desire trip-wire (composes the hold) still catches a silent revert after 2700 s. Rule T catches a revert on the next tick when the local witness is trusted (local drops ≥ 2 below → raise → send).

## 3. Reserve emission-site enumeration (Bug Class #53)

Independent of the audit: `grep -n "number.set_value"` over `energy.py`, `energy_battery.py`, plus `RESERVE_SET_VALUE_WRITERS` and the `_reserve_action(` callers.

| # | Site | Kind | Touched? |
|---|---|---|---|
| E1 | `energy_battery.py:8379 _reserve_action` (the one decision-side writer) | reserve | No |
| E1a | caller `_result` `energy_battery.py:8682` | reserve via E1 | No |
| E1b | caller attain/bypass `energy_battery.py:6571` | reserve via E1 | No |
| E1c | caller blind de-escalation `energy_battery.py:7487` (`witness_reference=False`) | reserve via E1 | No |
| E2 | `energy_battery.py:9023 force_redispatch` (watchdog retry; 2 counted literals) | reserve | No |
| E3 | `energy.py:6062 _apply_evse_battery_hold` update-in-place leg (~6226-6288): rewrites the strategy's own action, no new send | reserve (rides E1) | No |
| E4 | `energy.py:6346-6350` overlay append leg | reserve | **Yes, the only change** |
| R1 | `energy.py:11236 _tap_write_verifier` | reader | No |
| R2 | `energy.py:8148 _evaluate_battery` | reader | No |
| — | `energy.py:10242/10266` pool speed, `energy_pool.py`, `radar_tuning.py`, `energy_dtg.py` | non-reserve | No |

Overlay call sites (both reach E4, both fixed by the one in-method change): `energy.py:7385` (timer) and `energy.py:8103` (`_evaluate_battery` TOU path). The chokepoint lint pins the counts; the build must keep it green without editing the table (count stays 1).

## 4. Fix shape (D1)

In the append leg only, after the DP fold and after the stand-down check (which stays first and keeps its early `return decision`):

1. `cloud = self._battery._get_state_float(reserve_entity)` (None-safe; wrap in try → None).
2. `send, emit = self._battery._reserve_reference_decision(int(hold_reserve), cloud, _wv_overlay)`, reached through `getattr(self._battery, "_reserve_reference_decision", None)`. If the attribute is missing or raises: `send, emit = True, hold_reserve` (fail open = today's behavior). This gives, without new logic:
   - verifier None or local untrusted/unreadable → rule C: send unless cloud is readable and within deadband (and rule L agrees);
   - trusted local within deadband → skip; ≥ deadband below → raise → send (never gap-gated);
   - rule G suppresses a non-raise repeat within 900 s;
   - same-value nudge where the decision picks it.
3. Heartbeat (only if `EVSE_HOLD_RESERVE_REFRESH_S > 0`): if `not send` and (`_reserve_last_attempt_at` is None or older than the interval, or `_reserve_last_attempt_value` ∉ {hold_reserve, nudge(hold_reserve)}) → `send, emit = True, hold_reserve`. Read stamps via `getattr(..., None)`.
4. If `send`: append `{"service": "number.set_value", "target": reserve_entity, "data": {"value": emit}}` (same literal, one occurrence).
5. In both cases run the existing ledger-stamp block with `_new = hold_reserve` (intent, unchanged from today). The skip does NOT return before the stamp. Builder must check what `_tap_write_verifier` stamps when `emit` is the nudge and confirm the strategy path behaves identically; mirror it, don't invent.
6. Debug log on skip naming the decision's `_reserve_reference_source`.

Known side effect, accepted: the call overwrites `_reserve_reference_source` (and may set `_reserve_last_nudge_at`) after the strategy's call in the same tick. On a send this is correct (the overlay's action is the one dispatched and logged). On a skip the strategy also emitted nothing, so no row reads it. Reviewer B checks this.

Exec-extraction: tests exec-extract `_apply_evse_battery_hold` with fake `self`. Every new read (`_reserve_reference_decision`, `_get_state_float`, `_reserve_last_attempt_*`) goes through `getattr` with a safe default that yields today's send. Existing fakes must stay green with no edits except where they assert a dispatch that is now correctly skipped (list them in the build report with why).

### Acceptance criteria
- **Verify:** trusted local = hold, cloud = hold, last attempt = hold 5 min ago → no reserve action; ledger `_last_reserve_level == hold_reserve`.
- **Verify (discriminating):** trusted local = hold − 2 → action appended (raise). Under a broken "compare RAM stamps only" implementation this case would skip; under the fix it sends.
- **Verify:** verifier None → action appended with `hold_reserve`.
- **Verify:** local untrusted (low-SOC guard), cloud None → send; cloud = hold → skip.
- **Verify:** stand-down pinned on hold → no action and no ledger stamp (unchanged).
- **Verify:** heartbeat: interval 3600, last attempt 3601 s ago at hold → send; 3599 s → skip; interval 0 → skip regardless.
- **Verify:** `_reserve_reference_decision` absent on fake battery → send (fail-open).
- **Test:** `quality/tests/test_evse_hold_reserve_append_dedupe.py`: `test_skip_when_local_holds_value`, `test_raise_never_suppressed_local_below`, `test_send_when_verifier_none`, `test_untrusted_local_cloud_fallback`, `test_stale_cloud_untrusted_local_sends`, `test_standdown_still_first`, `test_skip_still_stamps_ledger`, `test_heartbeat_interval_boundaries`, `test_fail_open_without_reference_decision`, `test_reversion_sweep_no_false_revert_after_skip`, `test_hour_of_ticks_at_most_one_dispatch` (12 simulated ticks through the real dispatch tap, `note_dispatch` count ≤ 1 + 1 raise).
- **Test:** existing `test_reserve_write_chokepoint_lint.py`, `test_ec_reserve_oracle_phase2.py`, `test_evse_drain_precedence_session_b2b_*`, `test_ec_stage_a_floor_and_blind.py`, `test_reserve_write_rows.py`, `test_energy_pause_release_hygiene.py` green.
- **Live:** next overnight EVSE session: recorder `call_service number.set_value` on `number.iq_battery_hacs_battery_reserve` ≤ 2 per charging hour (first write + at most one heartbeat or genuine raise); no `battery_write_churn` reserve_soc row in `anomaly_log` that night; local sensor `sensor.envoy_482543015950_reserve_battery_level` reads the hold value throughout the session; no `write_reverted` / `reserve_enforced_divergence` reserve rows. Discriminator: under the old code the same night shows ~12 calls/h and a churn row at 13.

## 5. Config-extreme and combinatorial tests (D2)

Parametrized in the same file, asserting INV-H1/H2 per case:
- hold SOC 5 / 50 / 100 × desired-or-ledger None / below / above hold × DP None / above both.
- `_tick_reserve_floor` (inclement/attain) above hold: desired already carries it; append emits ≥ it.
- floor > target inversion (strategy target 30, floor 60, hold 45 → composed 60; local 58 → skip; local 57 → send 60).
- local trusted vs low-SOC-guard vs unavailable × cloud None / equal / stale (reads hold while local reads hold − 5).
- Boot: verifier None, `_last_reserve_level_desired` None, ledger restored → send composed value.
- Rule G edge: last attempt = nudge(hold) 899 s / 901 s ago.
- Kill switches: `RESERVE_LOCAL_WITNESS_ENABLED=False` (falls to rule C), `RESERVE_LEDGER_SEND_ENABLED=False`, `RESERVE_SAME_VALUE_NUDGE_ENABLED=False`, `RESERVE_RESEND_MIN_GAP_S=0`.

## 6. Numbers and knobs

| Number | Rung | Why |
|---|---|---|
| `RESERVE_DISPATCH_DEADBAND_PCT = 2` (reused) | 1 | Operator "keep ±2" ruling; shared by strategy path |
| `RESERVE_RESEND_MIN_GAP_S = 900` (reused) | 1 | Pinned to pending-attempt age by test |
| **NEW `EVSE_HOLD_RESERVE_REFRESH_S`** in `energy_const.py` | 1 | Revert-guard heartbeat for an unchanged hold. A review-gated trust change on a reserve path, not an observation knob. `<= 0` = no heartbeat (overlay behaves exactly like the strategy path). |

Marginal-benefit pushback on the heartbeat (recommend default 0, operator decides): with a trusted local witness a silent revert is caught by rule T on the next tick, with no heartbeat. Without a trusted witness, the cloud reads the held value, and a plain same-value heartbeat is dropped by the integration (plan phase 2 :659-661), so it heals nothing; making it heal would need a nudge, which moves the held reserve. The strategy path has had no heartbeat since Phase 2 and the 8-day data shows zero corrective re-sends. The heartbeat adds a rare-fire path for no measured benefit. **Operator Q1: default 0 (recommended) or 3600.** Either value meets the Live criterion. Revival trigger for a non-zero default: a `reserve_enforced_divergence` or `write_reverted` reserve row during an EVSE hold where the overlay had skipped.

## 7. Non-goals

- No change to `_reserve_action`, `_reserve_reference_decision`, `_result`, `force_redispatch`, the blind path, or the update-in-place leg.
- No change to the churn alarm (threshold, counting, window). Card option B is not taken.
- No change to the stand-down gate or its early return.
- No change to `_record_reserve_dispatch` logging gate, or `CONF_RESERVE_VERIFIABLE_MAX_AGE_S`.
- No fix for the stale-cloud CRITICAL of 12-16 (strategy path, separate class).
- No new entity, config field or DB schema.

## 8. Tier

Tier 3. Trigger: a send/skip gate on a reserve emission site inside the documented single composition overlay, consumed by write-verify, ledger, reversion sweep and churn surfaces; cost-and-safety (EV drain of the home battery). Plan reviews: two (completeness re-enumeration; adversarial build-prediction) plus framing G (goal: stop idle re-sends, keep the hold). Build: `ura-super-builder`. Code reviews A/B/C(mutation)/D + orchestrator re-grep and mutation of E4 (bypass the skip → `test_hour_of_ticks_at_most_one_dispatch` red; force skip → `test_raise_never_suppressed_local_below` red; drop the stamp on skip → `test_skip_still_stamps_ledger` red). Operator checkpoint before deploy. PATCH bump. Update `PLANNING_ec_reserve_oracle_phase2.md:275/805` notes in the ship commit (overlay append now routed).
