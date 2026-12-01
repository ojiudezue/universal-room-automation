# Plan review R2: adversarial build-prediction + invariant falsification

Plan: `docs/planning/PLANNING_ec_energy_strategy_revision.md` (Tier 3). Reviewer framing 2 of 2 (plus G).
Date 2026-12-01. Read-only. HVAC/presence docs not read (energy-only; no HVAC/presence surface touched).

**Verdict: FIX-REQUIRED** (4 HIGH, 7 MEDIUM, 4 LOW). The replay's economics largely hold up (re-run below).
The weak points are the D3 actuator contract, the R2 producer, and the precedence spec.

## Sim re-check (ec/replay.py, rules.py, final.py, rev.py)

Re-run at eta 0.81, final set including fill-every-summer-day (`fill_all_summer=True`), savings vs current, $/season:

| load x / solar x | summer | shoulder | winter |
|---|---|---|---|
| 1 / 1 | 114.3 | 11.2 | 51.6 |
| 1.3 / 1 | 127.7 | 6.5 | 29.3 |
| 0.7 / 1 | 150.2 | 12.3 | 69.5 |
| 1 / 1.3 | 125.5 | 7.4 | 60.4 |
| 1 / 0.7 | 114.9 | 11.8 | 28.0 |

None of the checks below reverses a rule's sign:
- Export is credited at the energy rate only, and delivery is charged on import only (`replay.py:11`, `cost=imp*(rate+DEL)-exp*rate`). This is consistent with `PEC_TOU_RATES` import == export (`energy_const.py:15-65`).
- Battery stat 5661 is signed (2,708 of 4,935 hours are negative), so true load = net + solar + battery is a valid balance.

Errors and optimism in the sim:
- **S1 (MEDIUM): R2 and R3b were modelled with perfect foresight.** R2's window need (`replay.py:74`) and R3b's `rem` (`:95`) both read ACTUAL future load and solar. Production will use a forecast. No forecast-error run exists for the final rule set; `mpc.py` covered only the DP. The shoulder margin ($6.5-12 on ~$649, ≈1-2%) is smaller than the replay's own validation error (+13% cost, 11 pp SOC MAE). At eta 0.90 the REV set saves only $5.2 in shoulder. So "shoulder revised ≤ current" (I-5) is **not established**; it sits inside model noise. Winter and summer clear by a wide margin.
- **S2 (MEDIUM): the need formula in the sim and the plan differ.** The sim uses `RES + wn*1.2/ce/CAP*100`, which divides by the discharge efficiency. The plan text (§6 R2, §9 I-1, D1) says `reserve + margin × forecast window net load`, with no η. A builder following the plan under-fills by about 10% versus what was costed.
- **S3 (LOW): export is capped at 30.72 kWh/h** (`replay.py:96`). The 60 A DER breaker is about 11.5 kW (`energy_const.py:1513-1516`), and the sim exports almost everything in the first peak hour. The 16-20 price is flat and 36 kWh is less than 4 h × 11.5 kW, so dollars are unaffected. B0 must still read the real export cap.
- **S4 (LOW): headline numbers disagree.** §4 and §6 say $177/yr and 70% of the gap closed; §14 says $158/yr and 63%. §6 "R3a-fill as part of R3b" corresponds to `fill_all_summer=True`, but `rules.py`'s `full` omits it (summer 94.8, not 114). The README will inherit whichever number the builder copies. Pick one.

## Build-prediction findings (what the builder will get wrong)

**H1 (HIGH): D3 has no actuator contract for the DTG stop level.** I-3 says export never takes the battery below max(reserve, inclement floor, remaining 16-20 need). The DTG mechanism is a vendor schedule with its own limit (`number.iq_battery_hacs_battery_schedule_limit`, 5-100) that runs on Enphase's clock. The plan never says:
- whether URA writes that limit;
- whether the limit or `reserve_soc` governs the stop;
- how a dynamic "remaining need" floor is enforced, given the schedule cannot follow it tick by tick.

A builder will most likely toggle the switch and trust `reserve_soc`. Whether DTG honours `reserve_soc` is unknown.

Repro: export floor knob 30, schedule limit left at a stale 5 → the battery exports to 5%. That is below reserve 10 and breaks I-3.

Fix:
- B0 must test the limit and `reserve_soc` independently: limit > reserve, then reserve > limit. Record which one stops the export.
- D3 must name the stop-level write (limit = max(reserve, export floor, inclement floor)) and re-write it, or turn DTG off, when the computed floor rises mid-window.

**H2 (HIGH): "armed" and "exporting" are conflated, and the edge semantics are undefined.**
- I-3 and §8 say "ON at summer-peak entry … never armed across a non-peak hour". Nobody has measured whether an Enphase schedule enabled at 16:00:xx starts a window already in progress, or with what cloud latency.
  - If it does not start, URA must arm before 16:00. That is literally a breach of I-3, and the builder must choose.
  - If it does start, an edge-triggered "ON at entry" is lost after a restart in 16-20: the plan's "fail-safe OFF on restart" kills export for the rest of the day.
- Fix:
  - Add "enable after start time" and the observed latency to B0.
  - Specify a level-triggered desired-state reconciler: desired = ON iff summer peak AND export enabled AND no hold AND wear gate AND trusted SOC. Write only when the observed state ≠ desired (read-then-write).
  - Restate I-3 as "never EXPORTING outside a summer peak hour" plus a bounded arm-ahead.

**H3 (HIGH): HA down or a failed OFF write leaves the vendor schedule firing unattended.** The plan's defences (per-tick OFF, an alert, OFF on restart) all need HA running. If HA is down, or the cloud OFF write fails, across Sep 30 → Oct 1, Enphase fires at 16:00 on Oct 1 (shoulder off-peak, 4.35¢). More importantly, it fires during an inclement pre-onset day, emptying the battery before a forecast outage. That is a safety regression, not just dollars. The plan has no mitigation that works without HA.

Fix (choose in plan):
- (a) Arm with a single weekday enabled (today only, using the `battery_schedule_{day}` switches), so an unattended schedule fires at most once a week, not daily. Combine with a stop limit ≥ the inclement-safe floor when an inclement watch is open.
- (b) Require B0 to show that `reserve_soc` bounds DTG. Then raising `reserve_soc` is a second, independent stop.

The OFF write also needs the write-verification retry ladder plus the boot-time retry-until-landed. Cloud entities may be unavailable at setup; see the 2026-06-12 Envoy boot incident.

**H4 (HIGH): the R2 producer is unresolved.** §10 says "builder verifies it yields per-window kWh; if not, a NEW helper … re-priced in plan review". A Tier 3 build cannot start with its central producer undecided. The plan also has no fallback for a forecast that is unavailable, stale or at boot.

Repro: at boot, before forecast warm-up, the need is None or 0 → target = reserve (10) → no winter pre-dawn fill → 05-09 imported at mid-peak. That breaks I-5 for the night and goes undetected.

Fix:
- Name the producer now.
- Fail closed: target = cap when the forecast is missing or untrusted.
- Add a test `test_buffer_need_forecast_missing_uses_cap`.

**M1 (MEDIUM): the effective target can fall below the drain-ladder floor, and the precedence is unspecified.** With a low need, the target can drop under the class floor.

Repro: Dec, target day very_poor (drain floor 30), forecast 05-09 net 2 kWh → need ≈ 10 + 1.2·2/0.9/40·100 ≈ 17. SOC 40 at 21:00 → `_get_arbitrage_phase` (`energy_battery.py:4613`, `soc >= target` → HOLD) locks reserve at 17. But WAIT and the drain fallback say park at 30.

Which wins: max(need, drain floor) or need? The plan never says. The detect-only ladder invariant #2 (`energy.py:12280`) reads the raw cap, so it will not catch the inversion. Decide it and test it at the extreme.

**M2 (MEDIUM): the consumer list is incomplete (Bug Class #53).** §10 lists 4 readers. The grep finds about 40 reads of `_peak_buffer_target` in `energy_battery.py`, at distinct decision sites:
- the rung machinery `:4191-4252`;
- phase HOLD `:4613`;
- CHARGE/HOLD emits `:4789-4838`;
- the attain entry predicate and emit `:5443-5652`;
- `:5904-5915`, `:6114`, `:6408`;
- mid-peak continuation `:7029`;
- the off-peak gate and catch-up `:7170-7297`;
- next-action and display `:7998-8036`.

There are also readers in `energy.py:4272` and `:12198-12243` (sensor/diag) and the config-flow validator `config_flow.py:6072`.

The plan must carry the full table and say which sites read the cap and which read the effective value. The validators and invariant #2 should keep the cap; that split is Bug Class #63.

**M3 (MEDIUM): the fill-to-100 gate must key on "export will actually happen today", not on the export switch.** If the switch is ON but export is suppressed, the house gets R3a standalone, which costs $5-20 per summer.

Repro: `energy_wear_cost_per_kwh` = 10 → the wear gate disables export → the attain still fills to 100 every summer morning → summer cost worse than current. That breaks I-5.

The same applies to inclement days, an unhealthy DTG write leg, and B0 = no-go. Fix: one predicate, `export_planned_today`, read by both the fill and the DTG reconciler. Add a test `test_no_fill100_when_wear_gate_blocks_export`.

**M4 (MEDIUM): R1 "refill scheduled" flaps.** The predicate reuses the attain projection, but SOC is the input:
- Preserving keeps SOC ≥ target, so no refill is scheduled.
- That opens the drain, SOC falls below target, a refill is scheduled again, and the battery is preserved again.

Each flip is a cloud reserve write; the cloud rate limit is unverified (§11b). Specify a per-night latch (decide at the first off-peak tick after the window closes, re-evaluate only on a target-window change) or a hysteresis band. Add a write-count test.

**M5 (MEDIUM): the per-tick "re-assert OFF" will hammer the cloud** unless it is read-then-write. Make it explicit and fold it into H2's reconciler.

**M6 (MEDIUM): the EV release site is mis-cited.** §11a and §11b point at the `effective_release_floor` attr (`energy_battery.py:8541`), which is display only. The real consumer is `compose_release_floor` (`:414`), which reads `current_park_floor()` → `_last_reserve_level`. An R1 emit of reserve = SOC therefore already flows to EV release. A builder following the plan may add a second release path; that is the hand-rolled-second-path anti-pattern. D2 should require only the anchor test, not new plumbing.

**M7 (MEDIUM): the I-5 readiness clause is vacuous.** "Min SOC < min(today's, reserve)" can never fire, because SOC never goes below reserve. Meanwhile the plan discloses a summer average night minimum falling from 19% to 11%. Restate it as a measurable distribution (for example, nights with min SOC ≤ 15% per season vs current), or drop the clause honestly and keep the disclosure.

**L1 (LOW): the appendix and the knob table disagree.** Appendix Finding 1 says "the plan keeps a season gate knob" for R1. §11a has none. Reconcile.

**L2 (LOW): the summer target knob and the cap can invert.** With `energy_summer_buffer_target` 80 and `peak_buffer_target` 95, the plan does not say whether summer uses the knob or min(cap, knob). State it.

**L3 (LOW): DST days** (Nov 1 and Mar 8, both shoulder) affect only R2's window-hour arithmetic. Production uses `get_next_high_rate_transition`, which is fine. Add one DST fixture to the seam tests.

**L4 (LOW): I-1's exempt list names only pre-onset precharge.** Confirm whether the partial-hold (50) and full-hold (60) floors can drive a grid charge. If either can, list it.

## Invariant falsification checklist

| Invariant | Result |
|---|---|
| I-1 (R2 cap on any path) | LEAK-RISK: M1 (precedence vs drain floor), M2 (site list incomplete), H4 (no-forecast path) |
| I-2 (R1) | HOLDS in spec; flap risk M4 |
| I-3 (R3b) | LEAK: H1 (stop level not owned by URA), H2 (armed vs exporting), H3 (unattended vendor schedule) |
| I-4 (season seam) | PASS in replay (seam nights within ±$0.40); code path `energy_tou.py:728-774` is correct |
| I-5 (non-regression) | Cost: summer and winter PASS under ±30%. Shoulder within model error (S1). Readiness clause vacuous (M7). Breakable via M3 |

Must-fix before build: H1-H4, M1-M4, S1 (a forecast-error replay of the final set, or drop the shoulder I-5 claim), and S2.
