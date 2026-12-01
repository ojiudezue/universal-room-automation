# Plan review R1: completeness + goal fidelity (framing G)

Plan: `docs/planning/PLANNING_ec_energy_strategy_revision.md` (Tier 3, D1 R2 / D2 R1 / D3 R3b).
Reviewer framing: completeness (independent re-enumeration of every surface) + G (goal fidelity).
Base: `develop` @ 5bec346cf, 2026-12-01. Read-only. HA MCP was down; no live reads, code-only.

**Verdict: FIX-REQUIRED.** 2 CRITICAL, 6 HIGH, 6 MEDIUM, 2 LOW.

---

## CRITICAL

**C1. Prior-art miss: R2 was already planned, measured and rejected (NO-GO); the plan neither cites nor reconciles it.**
`docs/planning/PLANNING_ec_window_sized_attain_target.md` (2026-10-03, Tier 3) is R2: "`peak_buffer_target` becomes a
cap", target ≈ window use + end floor − solar. Its D0 measurement gate came back **NO-GO** (`:615-640`): window-forecast
P90 error > 4 kWh in 4 of 5 windows (winter 05-09 P90 5.0 kWh, "marginal NO-GO"), value "$4-9/yr ≪ $40/yr". The new plan
puts R2 at $56/yr alone, LOO $43, and its forecast runs are "load known" (§3). With load known, a need-sized target has no
forecast miss to absorb, which is the error the October plan measured. §0 lists only `PLANNING_arbitrage_*.md` "by
filename". Why it matters: R2 is the largest non-export deliverable, and the earlier measurement falsifies its dollar
value. That is also the "false anchor" the operator asked to avoid: a perfect-load replay setting the target.
**Fix:** cite the October plan. Re-run the R2 replay with the real window net-load forecast (§10's producer, not actual
load). Report the forecast-miss cost: grid import at the high rate when the fill falls short, and a load-shed or HVAC
trip (see H3). Re-gate D1 on that number. Also reuse its D0.4 EV-contention and L2 turn-taking findings.

**C2. The `_peak_buffer_target` consumer enumeration is about 4 of 53, and the gate/predicate sites are missing.**
The plan's §10 names four consumers: attain, mid-peak continuation, arbitrage CHARGE/HOLD, display. Re-grep:
`energy_battery.py` has 44 reads and `energy.py` has 9. Decision sites the plan does not name:
| Site | Function | Why it must use the accessor |
|---|---|---|
| `energy_battery.py:4191,4202,4252` | `_classify_attain_rung` | rung_0/rung_1 solar-attain projection vs target. If it stays raw, the gate thinks 90 is unattainable while the need of 37 is already met |
| `:4613` | `_get_arbitrage_phase` | `soc >= target → HOLD`, which drives phase selection |
| `:5443,5445,5505` | `_should_attain_peak_buffer` | attain entry predicate |
| `:5574-5652` | `_get_attainability_decision` | the attain CHARGE reserve pin `_floor_reserve(target)` |
| `:5904-5915` | `_adopt_attain_state_from_hardware` | **restart adoption**: `soc < raw 90` → "charging" re-arms a grid charge after reboot in winter |
| `:6114-6120, 6408` | `_run_attain_branch` | latch exit / log |
| `:7170, 7194, 7218` | `determine_mode` completed-chunk HOLD owners | reserve pinned at `_floor_reserve(target)` |
| `:7297` | rung display suffix | display |
| `:7998-8036` | `_threshold_position` / `_next_action_estimate` | display |
| `:8314, 8435-8436` | `get_status` | display; also needs a raw/effective pair |
| `energy.py:4273` | `_account_arbitrage_cycle` | log |
| `energy.py:12198, 12243` | `_check_threshold_ladder` | ladder validator (see H5) |
The parked `PLANNING_ec_soc_ladder_full_wiring.md` §D2 (`:18`, `:113`, `:187-237`) already designed this as a single
`effective_peak_buffer_target` property plus a raw `peak_buffer_target_operator` attribute, with a P1-P21 site table and
mutation classes. The plan should **REUSE** that seam: one property on `BatteryStrategy`, and every `self._peak_buffer_target`
read except the setter goes through it. Plan review should demand a site × test table, not "plan reviewers re-run the
enumeration".

## HIGH

**H1. Fill-to-100 leaks into the summer mid-peak continuation and buys at a loss.** `energy_battery.py:7026-7046` allows
grid charging in summer mid_peak 14-16 while `soc < target`. With a target of 100, it grid-charges at 9.32 + 4.25 = 13.57¢.
Divided by η 0.81 that is 16.75¢ per kWh exported, against 16.18¢ export. Per kWh, that is a loss. The plan lists
mid-peak continuation as an accessor consumer but never says what it should read. **Fix:** cap the continuation at the
non-export target (or require 16.18 > (midrate + delivery)/η + wear). Add a test where the 14:30 fixture with SOC 92 does
not charge from grid.

**H2. "Fill to 100 every summer day" is a gate change, not a target change.** Today grid fill happens only when the gate
opens (`_gate_is_open`; poor/very_poor target day) and the rung ladder does not close it. On good days, rung_0 closes the
gate because solar is projected to attain (`:4191-4252`, `:7285-7310`). R3b(+fill) needs the gate open on every summer
day while export is on. That touches `_gate_is_open`, `_classify_attain_rung`, `_should_attain_peak_buffer` and the
lead-time window. None of these are in D3. **Fix:** enumerate the gate predicate sites and give each a test. Show in the
replay whether fill means grid fill or simply "do not export morning solar".

**H3. HVAC was cleared wrongly: the HVAC constraint reads battery SOC.** §11b says "battery revision changes no TOU
signal; grep confirms no read". False. `energy.py:9549` `_update_hvac_constraint` reads `soc` (`:9555`):
- `peak and soc < 20 and load_shedding_active` → HVAC **shed** (`:9586-9593`). R3b exports to 10-20% inside 16-20, so
  this arm becomes reachable every summer peak.
- `off_peak and forecast_low < threshold and soc > 50` → **pre_heat** (`:9605-9613`). R2 fills winter nights to about
  37-47% instead of 90, so winter pre-heat goes dormant.

Both are comfort regressions published on `SIGNAL_ENERGY_CONSTRAINT` to HVAC, which breaks the operator's "other parts do
not get worse". **Fix:** list both in §11b, decide the behaviour (for example, an export-aware shed predicate and a
pre-heat SOC gate keyed to the effective target), add tests, and read the HVAC state-of-play doc as the plan itself flags.

**H4. Load-shed triggers on grid import at summer 20-21 and on winter under-fills.** `_update_load_shedding`
(`energy.py:9725`) sheds on sustained import during peak/mid_peak. R3b deliberately lets "grid cover 20-21" (mid_peak),
and R2 under-forecasts leave 17-21 or 05-09 on grid. Both feed the shed cascade, and through the 90th-percentile learner
they also feed the auto-learned threshold. The plan defers this to the build ("read its trigger in build"). **Fix:**
resolve it in the plan. Either suppress shed for planned post-export import, or accept it and quantify it. Add a test
for a 20:30 summer tick after export.

**H5. The ladder invariant "buffer > max(drain poor, very_poor)" is silently broken.** `energy_const.py:2036-2043,
2090-2104`, `config_flow.py:6043-6072` and `_check_threshold_ladder` (`energy.py:12168`) enforce that the target sits
above the drain floor (live poor/very_poor = 30). R2's `min(cap, need)` can be 25-37, which is at or below 30. Then the
WAIT floor (`_arbitrage_wait_floor`, drain 30) sits above the CHARGE/HOLD target. The plan gives no lower bound and says
nothing about which value the validator checks. **Fix:** state `effective = clamp(need, lower=?, upper=cap)` and say
whether the validator checks the raw cap (recommended) or the effective value. Give the R1/R2 composition when
need < drain floor.

**H6. DTG fail-safe coverage is incomplete for a vendor schedule that runs on Enphase's clock.** The plan requires
"every early return in determine_mode emit DTG OFF" (§10). Gaps:
- `energy_battery.py:6718` (Envoy unavailable) returns a raw dict outside `_result` and "issues no commands". Cloud is
  still reachable, so an armed schedule survives.
- Observation mode (`energy.py:920`, gating at `:7383/7880`) suppresses actuation (Bug #23). An OFF write is a safety
  write and must bypass it.
- The kill switch `energy_peak_export_enabled` flipping OFF in mid-window is not covered.
- Integration unload, EC disable and battery-control disable are not covered.

An armed schedule fires every day at 16:00 on Enphase's side, including Oct 1 shoulder off-peak. **Fix:** put DTG-OFF
reconciliation in a per-tick sweep independent of `determine_mode` and of observation gating, with an unload hook. The
anomaly trip-wire reads the live switch, not the ledger.

## MEDIUM

**M1. EV release fix targets a display attribute.** `energy_battery.py:8541` `effective_release_floor` is in
`get_status`, and its own comment says "attr-surface honesty only" (`:8534`). The live consumer is
`compose_release_floor` (`:414-451`, called at `energy.py:7515`), which reads `current_park_floor()`, the last commanded
reserve. If R1 emits reserve = SOC through `_result`, release already follows. Re-point D2's test
(`test_ev_release_immediate_when_r1_preserving`) at `compose_release_floor` plus
`determine_battery_drain_actions`, not the attribute.

**M2. R1 ratchet and write churn.** The existing WAIT park `max(reserve, int(soc))` applies only at or below the drain
floor (`:4767-4770`). R1 generalises "floor = max(drain floor, SOC)" above it. Morning solar in shoulder lifts SOC, the
reserve ratchets up 1% at a time, and each step is a cloud write plus a verify cycle. The plan's 1.5 → 1.8 writes/day
estimate ignores this. R1↔no-refill flapping is also possible: preserving raises SOC, the projection then says no
refill, R1 turns off, the battery drains, and the refill comes back. **Fix:** specify a deadband/hysteresis (reuse the
`_nudge_value` deadband), state the R1 predicate's source of truth (`_attain_state`/gate, captured once per tick), and
add a flap test.

**M3. DTG writer infrastructure is unscoped.**
- No CONF key exists for the DTG switch (`grep discharge_to_grid` = 0 hits). It needs a config/registry-resolved entity
  per Registry-not-names, not the literal id in §6a.
- `energy_write_verify.py` has three surfaces (reserve, charge_from_grid, storage_mode; `:2942-2943`). DTG needs a
  fourth, or a stated exemption.
- The schedule's `end_time` 19:00 must become 20:00 and `battery_schedule_limit` must equal the export floor, or
  Enphase stops at 19:00 or exports to its own limit. D3 never writes these.
- The plan should state whether the cloud-first redirect map needs the entity.

**M4. Non-goal contradicts D3(b) and the operator's words.** §12 lists "Savings/Full-Backup profile switching by URA" as
a non-goal, but D3 option (b) is exactly URA switching into Savings for 16-20. The operator said "we don't use Enphase
TOU mode ... unless we switch to it when needed", so switching is allowed. Reconcile §12. If (b) stays, specify the
stuck-profile recovery and the Enphase tariff write (`export_rate_*` is 12.97¢ 17-21, not PEC).

**M5. The season-of-target-window rule has no named implementation sites.** `season` is threaded now-based into
`_run_attain_branch` and the mid-peak gate (`season == "summer"`, `:7032`). The accessor needs the target boundary
(`_attain_target_boundary`) and the window identity (winter 05 vs 17). Name the producer and the sites that switch from
the `season` argument.

**M6. Grid-charge path list for I-1 is incomplete.** Grid-charge producers: arbitrage CHARGE `:4841`, attain `:5604`,
inclement grid-buy `:6874/6894`, pre-onset `:6957`, and restart adoption "charging" `:5904-5925`. I-1 names only
pre-onset as exempt. Add the storm full-hold grid buy as an exemption and restart adoption as a covered path.

## LOW

**L1.** §11b cites `coordinator.py:6694-6698` as the HVAC TOU site; it is occupancy pre-cool/pre-heat lead minutes, not
TOU. The real coupling is H3.
**L2.** `solar_replenishing` (`energy.py:7500-7503`) is true whenever `battery_power_w > 100`, including grid charging.
Longer summer fills widen that window for EV drain logic. Note it, and test that the EV path is unchanged.

---

## Consumer list check (§11b)

Present and correct: EV release (wrong site, M1), evse pause, import guard, inclement/storm guard, cost sensors, NM,
write-verify, outage readiness.

Wrong or missing:
- HVAC is cleared wrongly (H3).
- Load shed is deferred (H4).
- Missing entirely: the threshold-ladder validator (H5), restart adoption (C2), and `_account_arbitrage_cycle` savings,
  which covers only CHARGE/ATTAIN SOC rise. Export credit needs a new accounting leg, and the plan names only a test.

## Parked-plan triggers this plan fires

- `PLANNING_ec_window_sized_attain_target.md`: D1-D3 parked, with revival trigger "operator values cycle wear OR window
  estimator P90 ≤ 4 kWh". Neither condition is shown to hold; the operator in fact said wear is not a strong priority.
  This plan revives it without meeting the trigger (C1).
- `PLANNING_ec_soc_ladder_full_wiring.md` §D2: the peak-buffer property seam. Reuse it (C2).
- `PLANNING_ec_storm_stage_e.md:441`: "discharge then rebuy" is not built. It is unaffected, but R1 interacts with the
  storm grid-buy floor. Confirm max() composition.

## Goal fidelity (framing G)

| Operator goal (verbatim) | Delivered? |
|---|---|
| "energy savings first, wear not a strong priority" | Yes: wear knob default 0, R3b kept. But R2's $ rests on a perfect-load replay contradicted by the October measurement (C1) |
| "adjust the energy strategy once even if we need TOU branches" | Yes: one Tier-3 build with season branches |
| "don't want a false anchor or restriction to the core algo" | Partly. Derivation from the optimum is right, but `peak_buffer_target` 90 stays as the R2 cap and the single reserve stays at 10, both inherited anchors; justified only for the reserve. The perfect-load R2 replay is itself an anchor risk |
| "make sure the other parts of energy do not get worse" | **Not met as written:** HVAC shed/pre-heat (H3), load shed (H4), mid-peak loss-buy (H1) |
| "we don't use Enphase TOU mode ... unless we switch to it when needed" | Contradictory: §12 non-goal vs D3(b) (M4) |
| "B export stays summer" | Yes: gate is `period == peak`, which only exists in summer; DTG-OFF on every other tick. Holes in fail-safe coverage (H6) |

## Must-fix before build
C1, C2, H1-H6. MEDIUMs to be fixed in the plan (cheap); LOWs optional.
