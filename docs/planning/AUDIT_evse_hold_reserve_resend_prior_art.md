# AUDIT: EVSE-hold reserve re-send, prior art (EC-EVSE-HOLD-RESERVE-RESEND-1)

Read-only probe, 2026-12-18 08:50 CDT (host clock CST/CDT label; `date` at start: Fri Dec 18 08:47 CST 2026). No code, config or HA state changed. This is the only file written.
Card read first: `docs/planning/kanban.data.yaml:37506` (EC-EVSE-HOLD-RESERVE-RESEND-1, Tier 3, waiting_operator).

## Answer in one paragraph

The re-send is not a deliberate re-assertion. It is a gap between two reserve writers. The strategy writer (`BatteryStrategy._reserve_action`) has a deadband plus the Phase-2 trusted-local-witness rules C/T/L/G, so it emits nothing when the battery already holds the target. The EVSE-hold overlay (`_apply_evse_battery_hold`, `energy.py:6062`) was added 6 days after the strategy deadband existed (v3.11.0, 2026-03-12) and was never routed through it. When the strategy emits no reserve action (desire == hardware, which is exactly the "pre-peak preserve 48" case) the overlay's append leg adds `number.set_value(hold_reserve)` unconditionally on every 5-minute tick. The only skip there is the write-verify stand-down. Dispatch is then counted by the churn alarm. No document I found says periodic re-assertion is wanted; the Phase-2 plan states the overlay "appends unconditionally each tick" as a known fact and lists it as not routed, with the risk explicitly handed to a later reviewer.

The "CRITICAL Envoy write not applied: reserve_soc" is a separate event (12-16 23:32 CST, strategy path, stale cloud read). It is not on the 12-18 night and not an EVSE-hold write.

## 1. Mechanism (file:line, all in `custom_components/universal_room_automation/domain_coordinators/`)

Tick path: `energy.py:7375-7392` (timer) and `energy.py:8088-8105` (`_evaluate_battery`, TOU transitions) call `_apply_evse_battery_hold` whenever `_is_any_evse_charging()`. `_evse_hold_soc` is captured once at hold entry (`energy.py:7380-7383`).

`_apply_evse_battery_hold` (`energy.py:6062`):
- Update-in-place leg (`energy.py:6226-6288`): only when the strategy already put a reserve action in `decision["actions"]`. Raises it to `max(existing, hold, dp)`. No new send is created.
- Append leg (`energy.py:6290-6352`): when there is NO strategy reserve action. Clamps `hold_reserve = max(hold, _last_reserve_level_desired or ledger, _dp_decision_soc)` then, unless `_standdown_pinned_on(hold_reserve)` (`energy.py:6341`), appends `{"service": "number.set_value", "data": {"value": hold_reserve}}` (`energy.py:6346-6350`). It also stamps the commanded ledger (`_last_reserve_level`, `_at` via `_ledger_anchor_moves`). There is no comparison against what the hardware holds.

Why the strategy action is absent: `_reserve_action` (`energy_battery.py:8380-8470`) stamps `_last_reserve_level_desired` then applies stand-down skip and the deadband `RESERVE_DISPATCH_DEADBAND_PCT = 2` (`energy_const.py:740`), via `_reserve_reference_decision` (`energy_battery.py:8470-8560`, rules C/T/L/G; rule G gap `RESERVE_RESEND_MIN_GAP_S = 900`, `energy_const.py:777`). On the 12-18 night desire was 48 and hardware 48, so the strategy emitted nothing and the overlay's append leg fired every tick. Evidence is the one logged row: `ura_activity_log` reserve_write 12-18 (details_json) `value 48, desire 48, evse_hold_soc 48, hold_owner evse_battery_hold, pre_state 48.0, reserve_reference_source local`, reason "Off-peak hold - SOC 48.0% <= pre-peak preserve 48% ... + EVSE hold".

Dispatch and counting: `_execute_breaker_safe_dispatch` loops `decision["actions"]` (`energy.py:8346-8370`): `_execute_service_action`, then `_tap_write_verifier` (`energy.py:11180`). The tap stamps the ledger, calls `_record_reserve_dispatch`, then `_note_battery_dispatch_outcome` and `verifier.schedule`. `energy.py:11362` calls `WriteVerifier.note_dispatch(surface)` (`energy_write_verify.py:1690`), which is the churn counter. So every re-send counts, whether or not the integration forwards it.

Is there a dedupe? Yes, two, neither on this leg:
1. Strategy-side deadband / rules C/T/L/G (above). Never consulted by the overlay append leg.
2. Activity-log change gate in `_record_reserve_dispatch` (`energy.py:11095-11108`, plan `PLANNING_reserve_write_governor.md:37,203`). It suppresses only the logging ROW for a steady overlay re-send ("the first row is written, the rest are gated"). It does not suppress the dispatch. That is why `ura_activity_log` shows one row but the recorder shows 27 service calls.

Read source for "battery already holds 48":
- Overlay: none. It does not read hardware at all.
- Strategy deadband: trusted LOCAL witness `sensor.envoy_482543015950_reserve_battery_level` via `WriteVerifier.trusted_local_reserve` (`energy_write_verify.py:543-593`; kill switch `RESERVE_LOCAL_WITNESS_ENABLED = True`, `energy_const.py:743`), falling back to the cloud number `number.iq_battery_hacs_battery_reserve` (rule C). Writes go cloud-first (`ENERGY_CLOUD_FIRST_WRITES`, `energy_const.py:~716`).
- Caveat on memory: `project_battery_soc_envoy_not_span.md` (2026-06-16) calls the HACS `sensor.envoy_..._reserve_battery_level` untrusted. Code since the Phase-2 cycle (commit 06f243d44, 2026-10-24) deliberately trusts it as the local witness with a low-SOC guard (`energy_write_verify.py:584-588`), based on `AUDIT_envoy_reserve_oracle_history_2026_10_23.md`. Code wins; the memory line is stale for the reserve witness. SPAN is not involved in any reserve read.
- `reference_ec_reserve_verifiable_backout_knob` (`CONF_RESERVE_VERIFIABLE_MAX_AGE_S`) is the blind-window EVSE guard freshness gate (v5.28.0). It is unrelated to this re-send; do not touch it.

## 2. Why it was built this way

- v3.11.0 (`f66488f37`, 2026-03-12): `_apply_evse_battery_hold` introduced "to prevent ratchet-down effect"; it overwrote/append the reserve each cycle. The strategy deadband (`abs(current_reserve - target_reserve)`) already existed from v3.7.0 (`007d0a2b9`, 2026-03-06). No reasoning about re-assertion appears in the v3.11.0 diff; the append is the simple "ensure the reserve action exists" form.
- `ee749b59a` (2026-06-15): hold changed to max() (raise only). Still no send-skip.
- v5.17.1/v5.17.3 comments at `energy.py:6290-6309` note the strategy's `_result` 2% deadband "suppress[es] the strategy's own reserve action" under a standing hold and the append then emits the hold. This is acknowledged as the cause of oscillation risk, not as a wanted heartbeat.
- `PLANNING_ec_reserve_oracle_phase2.md:275`: "EVSE overlay append not routed ... the overlay's append is the pre-cycle behaviour ... Reviewer D must try to break this." Line 805: "the overlay rewrites in place (5614) or appends unconditionally each tick (5700) ... Rule G never sees overlay writes as gated sends." So Phase 2 left it on purpose to keep INV-R3 byte-identical, not because re-asserting protects anything.
- `PLANNING_reserve_write_governor.md:203`: "Same value re-sent by the overlay every tick while hardware already holds it: the first row is written, the rest are gated." Only the log row was addressed.
- `PLANNING_ec_enphase_resilience_and_p1_adjust.md:132` (A4) added the churn alarm precisely because the plan feared cooldowns from write churn: "If that churn triggers a cooldown, a later safety write can be rejected."
- Is periodic re-assertion deliberate? The deliberate re-assertion mechanisms are separate and unaffected: pending watchdog / `force_redispatch` (`energy_battery.py:9023`, caller `energy_write_verify.py:2870 _pending_fire_retry`), reversion sweep (`energy.py:8056-8062`, read-only), and rule L (landed-request term). The Enphase-side problem the plans describe is the opposite of a silent revert: the HACS integration silently DROPS a same-value write (`number.py:386`, per `PLANNING_ec_reserve_oracle_phase2.md:659-661`, plan text; I did not open the enphase_ev source), which is why a "nudge" (t+1) exists for genuinely needed re-sends. So many of the 24 identical writes probably never reach Enphase cloud; they still count at HA service-call level.
- Memory `project_ev_drain_precedence_cycle.md`: `evse_battery_hold` is demoted to a backstop for non-URA-initiated charging after Path A (drain-precedence). On 12-18 the hold was the owner for ~2 h with a 10.4 kW EVSE (card evidence), i.e. the backstop is firing nightly in practice.

## 3. Write-churn alarm

`DEFAULT_BATTERY_WRITE_CHURN_MAX_PER_H = 12`, window `BATTERY_WRITE_CHURN_WINDOW_S = 3600` (`energy_const.py:728-730`). `WriteVerifier.note_dispatch` (`energy_write_verify.py:1690-1735`) appends a stamp per dispatched write per surface, trims to the window, alarms at the 13th: one anomaly `battery_write_churn` plus one NM (severity high, alert type `write_churn`), latched once per surface per day. Added in commit `7f60f137e` (2026-10-04 01:07 CDT, "EC resilience bundle B1-B5"), threshold from probe P3 (peak reserve 9/h, CFG 5/h; plan `PLANNING_ec_enphase_resilience_and_p1_adjust.md:132,199-210,397`). Alert only; no behavior change. A 5-minute re-send makes exactly 12/h steady state, so any overlap of a second reserve write in that hour trips it (13th).

Fires on reserve_soc (anomaly_log, local time): 12-13 01:08, 12-16 01:41, 12-18 01:19, each at a night EVSE hold session.

## 4. Measurements

Sources: recorder `/config/home-assistant_v2.db` over `ssh ha` (mode=ro), `events` `call_service` for `number.set_value` on `number.iq_battery_hacs_battery_reserve`; URA DB `ura_activity_log` and `anomaly_log` (immutable URI). LIMIT: the recorder holds these call events only back to 2026-12-11 05:00 (8 days, not 14). 166 writes in that span.

Runs of identical value with gaps <= 15 min (same-value re-writes), local time:

| Session start | End | Value | Writes | Re-writes |
|---|---|---|---|---|
| 12-13 00:08 | 02:03 | 47 | 24 | 23 |
| 12-13 15:48 | 17:00 | 59 | 16 | 15 |
| 12-14 00:07 | 00:57 | 21 | 11 | 10 |
| 12-15 00:06 | 00:56 | 50 | 11 | 10 |
| 12-16 00:06 | 02:11 | 46 | 26 | 25 |
| 12-18 00:09 | 02:19 | 48 | 27 | 26 |
| 12-17 00:06 | 00:21 | 49 | 2 | 1 |

Total same-value repeats (all runs): 113 of 166 writes (53 runs). The ~one-per-5-min runs match overlay sessions; 12-13 15:48-17:00 at 59 is a daytime hold. The card's "24" matches the 12-18 count at 02:00; the run continued to 02:19 for 27.

Readback at each repeat (state just before the call):
- Cloud number `number.iq_battery_hacs_battery_reserve`: equal to the value on 112 of 113 repeats. One mismatch: 12-17 00:21 value 49 vs state 48.0 (a nudge-style change, not a drop-correction).
- Local witness `sensor.envoy_482543015950_reserve_battery_level`: equal on 103; 10 repeats on 12-15 00:11-00:56 wrote 50 while local read 51 (previous write 12-14 23:06 was the 51 nudge). Ten re-sends did not move local from 51 to 50; the 1-point difference sits inside the 2-point deadband.
So: zero evidence that a re-send corrected anything in 8 days. All 113 re-sends were no-ops from the cloud number's point of view.

Writes that did NOT match readback afterwards (re-assertion-needed signal), `anomaly_log` since 11-20 (local time):
- `write_verification_failed` reserve_soc: ONE, 12-16 23:32 (commanded 48, cloud oracle 10.0). Path strategy (reserve_write rows 12-16 21:10 49? / 21:22 49 / 21:42 48 / 23:17 48 / 23:32 48 / 23:45 48, all `hold_owner strategy`, pre_state 10.0, source cloud/local/cloud_low_soc_guard). The hardware did hold 48-49 (card/overnight note: "reserve held at 48-49%", local read), but the cloud number read 10 for 2.5 h. This is the stale-cloud-readback class (`reserve_cloud_oracle_stale` fires 12 times since 12-03, all strategy-path, e.g. 12-16 21:26 and 21:37, 12-12 21:25). It produced the CRITICAL `Envoy write not applied: reserve_soc` (`ura_activity_log` 2026-12-17T05:32:46Z = 12-16 23:32 CST). It happened before the EVSE session of 12-17 00:06 and was not an EVSE-hold write. Not related to the 12-18 re-send; the only link is the same noisy cloud readback.
- `write_reverted` reserve_soc: one, 11-19 21:33 (activity log; before the window of the above query). All other write_verification_failed / write_reverted in 12-04..12-18 are `charge_from_grid`, not reserve.
- `battery_write_deferred` (`control_change_pending`) reserve_soc: 3 in Nov (11-20, 11-21, 11-23), none since. `battery_write_failed` reserve_soc: 0 in the window.
- `write_local_witness_divergence`: 29 rows since 12-04 (not broken out; local-vs-cloud disagreement, consistent with a noisy cloud read).

No "CRITICAL ... reserve_soc" was logged on the night of 12-17/18 (last such row is 2026-12-17T05:32Z).

## 5. Risks of "skip re-send when the battery already holds the value" and recommended shape

Surface: the append leg (`energy.py:6346`) and the update-in-place leg (`energy.py:6283`, no new send but the in-place action rides the strategy's own emission, so it is already gated). The only emission site that needs a gate is the append leg. Enumerate for Bug Class #53 (`docs/QUALITY_CONTEXT.md` L2168; `ura-energy-invariants-campaign` skill): reserve emissions are `_reserve_action` (strategy), the overlay in-place + append legs, `force_redispatch`, blind de-escalation, `_evaluate_battery` TOU path (`energy.py:8154`), plus the writer allowlist `RESERVE_SET_VALUE_WRITERS` (INV-G1). A skip at the append leg touches one of them.

Invariants that could break:
1. Ledger sync (INV-D2-LEDGER, INV-DP5 mirror): the append leg stamps `_last_reserve_level` and `_at` (`energy.py:6358+`). A skip must still stamp the ledger, else the write-verify sweep may raise a false `write_reverted` (the exact failure D2 fixed, per comment `energy.py:6347-6357`). Do not `return decision` before the stamp the way the stand-down skip does.
2. Raise must never be suppressed: a hold above hardware by >= deadband, or a DP/inclement/attain raise folded into `hold_reserve`, must still send. Gate on `hold_reserve <= local + deadband`-style test (same as rule T / `is_raise` in `energy_battery.py:8530`), never on equality of RAM stamps alone.
3. Witness trust: reuse `trusted_local_reserve`; if local is untrusted (`low_soc_guard` at SOC ~= target, unavailable, boot) fall back to the cloud number, and if both are unreadable send (rule-C behavior). At boot `_write_verifier` may be None (`energy.py:6177` handles this) - fail open to send.
4. Silent revert guard: today the 5-min re-send heals an app/installer override within 5 min. Skipping removes that for a hold; the reversion sweep and `reserve_enforced_divergence` (`_effective_reserve_desired` composes hold + DP + inclement) detect it but only after their dwell (2700 s trip-wire per phase-2 plan). The recommended periodic backstop below bounds the heal time.
5. Stand-down interplay: the stand-down gate (`energy.py:6341`) must stay first; a skip must not mask a pinned value change.
6. `verifier.schedule` (`energy.py:11309`) is called only for dispatches; skipped ticks no longer schedule verification for the held value. The ledger-based reversion sweep still covers it.
7. Tests anchoring current behavior: `quality/tests/test_evse_drain_precedence_session_b2b_ii.py`, `test_evse_drain_precedence_session_b2c1_fixup.py`, `test_ec_stage_a_floor_and_blind.py`, `test_reserve_write_rows.py`, `test_reserve_write_chokepoint_lint.py` all reference `_apply_evse_battery_hold`; note `_apply_evse_battery_hold` is exec-extracted by tests (comment `energy.py:6264-6266`), so any new helper must be reachable via `getattr(self, ...)` with a safe default, as the existing anchor rule does.

Recommended fix shape (parsimony: REUSE, no new mechanism):
- In the append leg, after the max() composition and the stand-down check, compute `skip = trusted local (or cloud fallback) within RESERVE_DISPATCH_DEADBAND_PCT of hold_reserve AND not a raise AND the same value was dispatched within a refresh interval`. Reuse `trusted_local_reserve`, `_reserve_last_attempt_at/_value` (`energy.py:11095-11130` stamps), and a rung-1 constant for the refresh interval (e.g. a multiple of `RESERVE_RESEND_MIN_GAP_S`, 900 s -> 1800-3600 s) as the revert-guard heartbeat. On skip: omit the action but still run the ledger stamp.
- Alternative simplest A': route the append leg through `_reserve_reference_decision` so rules C/T/L/G decide exactly as for the strategy leg; this is the lowest-novelty option (the plan already says the overlay append "is the pre-cycle behaviour" and defers it).
- Alternative B (card option B): only change what the churn counter counts (`note_dispatch` ignoring same-value-as-ledger re-sends). Cheaper, no battery behavior change, but leaves ~12 pointless HA service calls/h that the integration mostly drops.
- Tier: stays Tier 3 per the card (the single reserve composition site, `energy.py:6069-6135` docstring). Falsifiable invariant for the plan: "under an EVSE hold, no reserve value below the strategy/DP/inclement floor is ever emitted, and a hardware reserve that differs from the effective desire by >= deadband is corrected within one tick" (same as today), plus "an unchanged hold re-sends no more than once per refresh interval".
- Config-first (card step 1b): confirmed no knob. The churn threshold knob would only hide it; the EVSE hold enable switch drops protection.
- Marginal-benefit note: benefit is ~11 fewer HA calls/h during EV charging and removal of a nightly alarm; the 8-day measurement shows no corrective value in the re-sends, so the revert-guard heartbeat can be generous (>= 30 min) without losing a measured benefit.

## Unknown / not verified
- Recorder call events older than 12-11 (retention), so the 14-day window is 8 days.
- Whether the enphase_ev integration actually drops each same-value write (`number.py:386` per plan text, not read here).
- Whether 12-18 writes carried a nudge; all recorded values were 48.
