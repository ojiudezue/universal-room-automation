# PLANNING — EC energy strategy revision (one cycle, per-season branches) — REV 3

**STATUS: APPROVED by the operator 2026-12-01, Tier 3.** The approval record and REV 3 changes
are directly below; they supersede REV 2 where they differ.

File renamed 2026-12-01 from `PLANNING_ec_prepeak_preserve_and_peak_export.md`.

Cards: EC-WINTER-PREPEAK-DRAIN-WASTE-1 (A), EC-SUMMER-PEAK-EXPORT-ARBITRAGE-1 (B). Operator 2026-12-01: adjust the strategy ONCE (TOU branches allowed); derive from the optimum, not from the current algorithm.
Status: plan, unreviewed. Objective (operator): dollars first, battery wear second.
No version number on purpose (assigned at deploy).

---

## 0. Institutional context verified

**Read for this plan:** `energy_const.py:15-72` (PEC_TOU_RATES, PEC_FIXED_CHARGES), `:1459-1503`
(drain ladder, peak buffer), `:2525-2535` (battery physics); `energy_battery.py:2715-2800`
(`_effective_drain_targets`, `_drain_target_for`), `:4752-4800` (`_arbitrage_wait_floor`,
`_get_arbitrage_decision`), `:6422-6470` (`determine_mode` header + entry resets), `:6994-7010`
(peak branch), `:7119-7300` (off-peak: gate -> attain -> drain fallback);
`ENERGY_COORDINATOR_MANUAL.md` §2.1-2.3 and §2.6 (cloud-first writes);
`ENERGY_COORDINATOR_DESIGN_v2.3.md:165-180` (original export pseudocode).
`docs/planning/PLANNING_arbitrage_*.md` (4 files) skimmed by filename/header only.
**Not done:** the skills `ura-energy-strategy-reference` / `ura-energy-invariants-campaign` were
not loaded, and the manual/design doc were read in the sections above rather than end to end.
Plan reviewers should treat §0 as incomplete on those two points.

**Contradictions found (code/live wins):**
1. `energy_battery.py:6432-6434` docstring: "Enphase does not support direct battery-to-grid
   export". **Live contradicts it:** the Enphase cloud integration exposes
   `switch.battery_wall_iq_battery_hacs_discharge_to_grid_schedule` (state `off`,
   `schedule_enabled: false`, window 16:00-19:00) and
   `select.iq_battery_hacs_battery_schedule_type` with option `Discharge To Grid Schedule`
   (read 2026-12-01 via supervisor API). Whether this actually exports beyond house load in
   Self-Consumption on this firmware is **unverified** (see B0).
2. The docstring cites `ENPHASE_CONTROL_CODICIL.md`; it is not in the repo (referenced only from
   `docs/transitions/SESSION_TRANSITION_2026-05-06.md:182` as `docs/plans/…`, file absent).
3. Manual §2.1 says peak "export battery credits to the grid" — today's peak branch
   (`energy_battery.py:6994-7010`) only lowers reserve in self_consumption, which covers load
   only. Data agrees: battery-attributable export at summer peak ≤ 86 kWh upper bound over
   110 days (mostly solar). The manual overstates current behavior.

**Proposed additions — REUSE / NEW** (grep of `const.py`, `energy_const.py`, `config_flow.py`,
`number.py`, `switch.py` for `preserve|peak_export|dtg|discharge_to_grid` = no hits):
| Item | Verdict |
|---|---|
| A park-instead-of-drain floor | REUSED pattern `_arbitrage_wait_floor` (`energy_battery.py:4752`) — `max(reserve, int(soc))` park |
| A "will attain fire before next high-rate" predicate | REUSED `_run_attain_branch` projection (`:6008`) + `_tou` next-transition; no new forecaster |
| A kill switch `energy_prepeak_preserve_enabled` | NEW (rung 3 Switch) — no equivalent |
| B DTG writer | NEW write leg to `switch.…discharge_to_grid_schedule`; must route through the cloud-first verified-write path (manual §2.6), not a second hand-rolled writer |
| B export floor `energy_peak_export_floor` | NEW (rung 3 Number) — distinct from `reserve_soc` and inclement floors, composed as max() with them |

## 1. How Enphase and TOU work in this house (ground-truth recap)

- **Hardware:** 8 IQ Battery units (8 `encharge_*` serials), `BATTERY_CAPACITY_KWH = 40.0`,
  `BATTERY_MAX_CHARGE_KW = BATTERY_MAX_DISCHARGE_KW = 30.72` (`energy_const.py:2533-2535`); live
  `sensor.iq_battery_hacs_battery_available_power` = 30.72 kW. Measured round-trip (Envoy lifetime
  discharged/charged, May 1 → Dec 1 2026): 6.49 / 8.04 MWh = **η ≈ 0.81** (includes standby;
  the Envoy counter has a known coverage drift, so 0.81-0.90 is used as the band).
- **Control model:** URA runs Self-Consumption only and steers with **`reserve_soc`** — a
  discharge FLOOR, not a charge ceiling (manual §2.2). Grid charging = cloud
  `switch.iq_battery_hacs_charge_battery_from_grid` ON. **Writes are cloud-first**
  (`enphase_ev`), the local Envoy is a witness (manual §2.6; local writes accepted-then-ignored
  on firmware 8.3.x, with the 2026-10-06 correction that the local CFG switch did take).
  Savings/Full Backup profiles exist but are not used.
- **TOU (PEC, `energy_const.py:15-65`), import = export rate, plus delivery+transmission
  $0.0425/kWh on import (`:68-72`):**

| Season | Months | Off-peak $0.0435 | Mid-peak | Peak |
|---|---|---|---|---|
| Summer | 6-9 | 0-14, 21-24 | 14-16, 20-21 @ $0.0932 | 16-20 @ $0.1618 |
| Shoulder | 3-5, 10-11 | 0-17, 21-24 | 17-21 @ $0.0864 | — |
| Winter | 12-2 | 0-5, 9-17, 21-24 | 5-9, 17-21 @ $0.0864 | — |

- **Strategy:** off-peak drains to a solar-class drain target (`_drain_target_for`, ladder
  10/15/20/30/30/40 `energy_const.py:1459-1466`); arbitrage/attain grid-charges toward
  `peak_buffer_target` (live 90) before the next high-rate window and HOLDs to the boundary;
  high-rate windows lower reserve so the battery covers load; inclement floors compose by max().


## REV 5 — Peak guard fix (diagnosis), 2026-12-02. Supersedes REV 3/REV 4 stop-level form and margin

Scope: why `test_summer_peak_import_within_allowance` fails (21.2 kWh peak import on the committed summer week vs
0 today; allowance 1.18 kWh/week) and the simplest guard that passes. Charter G2 ("export ... when safe ... battery
threshold + exports will still cover peak") and C3 (peak guarding must hold). No production code changed.

**Method.** A throwaway copy of the replay harness (same fixture, REAL `BatteryStrategy` + `TOURateEngine`, 15-min
ticks, `export_stop_level` swapped per variant; probe kept out of the repo) logged every summer `peak` tick and
attributed each imported kWh:
- *stop-tick truncation*: the DTG tick on which SOC reaches the stop. The harness holds the battery at the stop for the
  whole 15 minutes and imports the house load (`out = min(avail, net + export)`).
- *reserve counted as usable*: export ended at a stop that, read as absolute SOC, protected more kWh than the battery
  can deliver above reserve 10.
- *forecast under actual*: protected kWh (forecast × margin, reserve excluded) < actual remaining peak load.
- Not attributable to export: the current arm imports 0 kWh at peak on this week, so nothing is. The harness has no
  battery power cap, so load spikes above max discharge cannot appear (0). Solar drop-off is inside the net-load
  forecast and lands in "forecast under actual"; separating it would need intra-hour data the fixture lacks.

### Causes (as-built: literal max, margin 1.35, per-tick stop, live-load term)

| Cause | kWh / week | Real or artefact |
|---|---|---|
| Reserve counted as usable (`stop = max(reserve, floor, need%)`; need% is from 0 %, but only SOC above reserve 10 serves load, so 4 kWh of the "protected" need is unreachable; floor 20 hides it until need% > 20) | **16.5** | Real design error |
| Forecast under actual (14-day mean × 1.35 < that day's 18-20 load) | 3.5 | Real |
| Stop-tick truncation | 1.2 | Mostly harness granularity; see B0 |
| Load spike above discharge power, solar drop-off (separate), current-arm import | 0 | Not modelled / none |
| **Total** | **21.2** | |

Example (07-22): last export tick 18:00, stop 25 %, forecast 6.8 kWh × 1.35 = 9.2 kWh protected, but 25 % − 10 % =
5.5 kWh usable; actual remaining load 10.8 kWh → 19:15-19:45 imports.

### Why the sum-form margin sweep is non-monotone

Two components move in opposite directions as the margin rises. Probe, sum-form per-tick stop, live term on:

| Margin | Forecast-under kWh | Truncation kWh | Total | Same, battery covers load below the stop |
|---|---|---|---|---|
| 1.2 | 6.1 | 1.9 | 7.9 | 7.2 |
| 1.35 | 5.6 | 1.7 | 7.3 | 5.6 |
| 1.5 | 1.7 | 1.6 | 3.3 | 1.7 |
| 1.6 | 0.7 | 6.9 | 7.6 | 0.7 |
| 1.8 | 0 | 10.0 | 10.0 | 0 |
| 2.0 | 0 | 7.6 | 7.6 | 0 |

The per-tick stop is pro-rated by time left, so it slides down 3-5 %/tick through 18:00-20:00. Each tick SOC is again
above stop + 1, DTG re-arms, the battery drains to the new stop within the tick, and the harness imports the rest of
that tick's 4-9 kW load ("chasing"). A higher margin keeps the stop higher, so the crossing happens later, in the
heaviest-load hours, on more ticks. With the battery allowed to cover load below the stop the column is monotone
(last column). The builder's numbers (12.3 / 2.3 / 6.8) differ from mine because his sum variant differed in detail;
the mechanism is the same. Chasing is real in production too: the DTG switch toggles and the limit is rewritten
(`energy_dtg.py` deadband 2 %) many times per window, and each toggle carries the real stop latency.

### Options (summer replay week; savings vs current strategy; export kWh)

| Guard | Peak import kWh | Savings $/wk | Export kWh | Meets 1.18? |
|---|---|---|---|---|
| As built (max, 1.35, per tick) | 21.2 | 7.69 | 258 | no |
| max, 2.0, per tick | 6.0 (3.4 if battery covers below stop) | 8.21-8.33 | 239 | no |
| sum, 1.5, per tick | 3.3 (1.7) | 8.25 (8.34) | 233 | no |
| sum, 1.6, per tick | 7.6 (**0.7**) | 7.82 (**8.27**) | 229 | only if B0 shows the battery keeps covering load below the limit |
| sum, 1.6, per tick + no re-arm after first stop | 0.7 | 7.32 | 209 | yes, either B0 outcome |
| **sum, 1.6, stop fixed at the first peak tick of the day** | **0.7** | **7.57** | 212 | **yes, either B0 outcome** |
| sum, 1.8, fixed | 0 (0.3 truncation) | 7.01 | 199 | yes |
| sum, 1.5, fixed | 1.6 | 7.76 | 218 | no |

The live-load term changes nothing once the stop is fixed (identical rows with it on or off): at 16:00 the live net is
usually negative (solar).

### Chosen guard (fewest ingredients)

1. **Stop = max(floor, reserve + remaining-need %)**, with remaining-need kWh = forecast × margin converted at
   √RTE × capacity. Inclement tick floor stays inside the max. This fixes the 16.5 kWh design error.
2. **Stop computed once per day**, at the first summer-peak tick where it resolves, and held for the rest of the
   window: one limit write, one ON, one OFF per day; no re-arm after SOC reaches the stop. It removes chasing and the
   limit-rewrite churn, and it makes the result independent of how the battery behaves below the limit (B0).
   Restart mid-window: recompute from the remaining window (pro-rated). That is the correct need at that moment; no
   new persistence.
3. **Margin default 1.6** (`energy_export_need_margin`, Advanced options, range 1.0-2.0 unchanged).  *Superseded as built: 1.8, provisional (see "As built" below).*
4. **Drop the live-load term** (no measured effect with a fixed stop). `test_export_stops_on_live_load_spike` is
   replaced by a fixed-stop test (stop unchanged by a later tick's live load; no re-arm after reaching it).

Result on the replay: **0.69 kWh/week peak import (allowance 1.18), $7.57/week saved (98 % of as-built $7.69,
~$129/summer), 212 kWh exported.** The xfail marker comes off.

Honest limits: margin 1.6 is fitted to one summer week, and 1.5 fails (1.6 kWh). Use the full-summer `ec/guard.py`
replay with the fixed-stop sum form to confirm 1.6 holds ≤ 20 kWh/summer before enabling. If it does not, 1.8 is the
next step (0-0.3 kWh/week, $7.01). The live first-summer criterion (REV 3) is unchanged.

Parked, with revival trigger: **per-tick sum-form at 1.6** earns ~$0.70/week (~$12/summer) more, but only if B0 shows
the battery keeps covering house load after export stops at the limit and the stop latency is short. Revisit only with
that B0 result and a measured toggle count per window.

### As built (2026-12-02, continuation): margin 1.8, PROVISIONAL (superseded by REV 6 Decision: 2.0)

**Status: the margin and the stop rule are PROVISIONAL pending the economic-stop analysis
(`docs/planning/AUDIT_ec_export_stop_economics.md`).** The operator observed the as-built guard saved more than the
fixed stop despite its peak imports; that analysis decides between this fixed-allowance stop and an economic stop.
Summer Peak Export stays default OFF until it lands.

- Full-summer replay of the fixed-stop sum form: **margin 1.6 → 29.6 kWh peak import (fails the 18.15 kWh/summer
  allowance); 1.8 → 15.7 kWh (passes).** Default `PEAK_EXPORT_NEED_MARGIN` set to **1.8** (range 1.0-2.0 unchanged).
- The whole stop rule lives in ONE function, `BatteryStrategy.export_stop_level`
  (`energy_battery.py:5917`); `dtg_desired` only holds its first resolved value per day and applies no-re-arm. A
  different rule replaces that one function.
- Rung-1 B0 constants: `DTG_STOP_OVERSHOOT_PCT` (0, added to reserve + need) and `DTG_LIMIT_STEP_PCT_FALLBACK` (1; the
  limit is rounded UP to the limit entity's `step` attribute, this when none) in `energy_const.py`.
- Live-load term removed; `test_export_stops_on_live_load_spike` replaced by `test_stop_fixed_for_the_day_and_no_rearm`.

### REV 6 — Decision (operator, 2026-12-02)

Stop rule: REV 5 fixed daily stop (kept). **Margin default 2.0** (`PEAK_EXPORT_NEED_MARGIN`, one line; Advanced option
default and help text "Default 2.0"); no longer provisional. **The REV 6 rubric replaces C3's peak-import bound.**
Acceptance on the summer replay at the default margin:
- season cost not worse than today at 100 % AND at 75 % export credit;
- mean SOC at 20:00 ≥ 30 %;
- evenings ending ≤ 12 % at 20:00 on ≤ 10 % of summer peak days (the 7-day fixture cannot express 10 %: ≤ 1 of 7);
- worst-day peak import ≤ 3 kWh.
Peak import kWh is reported only.

On the committed 7-day fixture at 2.0 (end-of-peak SOC): cost gates pass; 0/7 evenings at reserve; worst day 0.00
kWh; mean SOC at 20:00 = 32.1 % → the 7-day week is a smoke only; the full summer is the authority (below)
(full-summer audit figure 34.9 %). Folded in: TCOS 0.020688 (tariff 2026-10-01) and the wear gate on the export rate.

**Full-summer authority (108 days, `fixtures/b2_full_summer.json`, margin 2.0; audit REV 6d):** saved $77.18 vs
current at 100 % export credit and $17.06 at 75 % (both pass); worst-day peak import 1.41 kWh (pass, ≤ 3); end-of-peak
SOC (20:00, start of the 20:00 tick) mean **34.8 %** (pass, ≥ 30) with **7** evenings ≤ 12 % (pass, ≤ 10 of 108);
total peak import 5.73 kWh (reported). The earlier 29.4 % / 17 reading was the 20:15 SOC (captured after the 20:00
tick's physics); it is kept as info in the gate's message. The 7-day week tests are a fast smoke (week: mean 32.1 %,
0 evenings at reserve, worst day 0.00 kWh).

### B0 (2026-12-03 13:00 CST) answers that matter

| B0 answer | Effect on this choice |
|---|---|
| Does the schedule limit or `reserve_soc` stop the export (`DTG_LIMIT_GOVERNS_STOP`)? Below the limit, does self-consumption continue? | Fixed stop: no effect (rows identical either way). Per-tick option: decides 0.7 vs 7.6 kWh. Only a "limit stops export, self-consumption continues" result reopens the parked option |
| Stop latency (limit reached → export ends; switch OFF → export ends) | Fixed stop: one event/day, overshoot ≈ 11.5 kW × latency (2 min ≈ 0.4 kWh, 1 % SOC) eats margin, not the allowance. If latency > ~5 min, add the overshoot to the stop. Per-tick: multiplied by the toggle count |
| Limit granularity (whole %, step size) | Fixed stop: round the stop up to the step. One write per day |
| Does DTG export beyond house load at ~11.5 kW, or less? | Changes $ and when the stop is reached, not the guard form. A lower rate means less export, fewer stop events, lower import |
| Does the vendor 16:00-19:00 schedule window govern export? | If so, export ends 19:00 and the 19:00-20:00 hour is self-consumption: the fixed stop is conservative there; add the time write (REV 4) |

### B0 v3 results (run 2026-12-05 17:03 CST, log `/home/okosisi/b0_dtg_test_v3_run.txt` on host): PASS

| Question | Result |
|---|---|
| Arm → export latency | armed 17:04:42, export seen 17:06:22 (**100 s**), peak net export about **9.8 kW** |
| Limit stops export | limit 49% reached 17:09:42; export stopped by the vendor schedule |
| **Mid-window OFF → self-consumption** | switch off 17:12:39 with the window open until 17:44; self-consumption resumed within **56 s** (one sample) |
| Clean exit | switch off, cloud schedule `enabled: false` verified 17:15:41; limit, days and times restored 17:15:56 |

**Turn-on (operator 12-03 "if everything passes, turn it on"), 2026-12-05 ~17:25:**
- The Enphase DTG window was set to 16:00–20:00 with the export switch off, saved, and confirmed after a cloud refresh.
- `switch.ura_energy_coordinator_summer_peak_export` was turned ON.
- Next decision cycle: `peak_export_reason=no_summer_peak_today`, `dtg_desired=False` and the DTG switch off. So the reconciler is hands-on but inert in winter, as designed.
- The zero-fire trip-wire (v5.108.50) watches for summer silence.

### B0 results (run 2026-12-04 17:05 CST, log `/home/okosisi/b0_dtg_test_v2_log.json` on host)

Measured from the recorder (Envoy local) and the HACS IQ battery entities:

| B0 question | Answer | Effect |
|---|---|---|
| Exports beyond house load, at what rate? | **Yes.** Net −9.3 to −13.3 kW, battery 11.7 to 16.0 kW, house ~0.4 kW | Rate above the 11.5 kW assumed: more $ per window, stop reached sooner |
| Limit or `reserve_soc` stops export? | **The schedule limit.** SOC 89 → 85 (limit 85) at 17:14:14 and export ended by that sample; `reserve_soc` was 10 | `DTG_LIMIT_GOVERNS_STOP` true; no reserve raise needed |
| Limit → export-end latency | ≤ 1 sample (~1 min) | `DTG_STOP_OVERSHOOT_PCT` stays 0 |
| Arm → export latency | ~3 min (ON request ~17:05:30, HA switch on 17:09:02, export at 17:09:28) | Under the 5-min line; `DTG_ARM_AHEAD_S` stays 0 (arming at 16:00 loses ≈ 3 min of export) |
| Below the limit, does self-consumption continue? | **No.** 17:14-17:36 the battery held (−0.05 kW) and the house imported 2.5-2.8 kW from the grid until the vendor window closed at 17:36; at 17:37 the battery resumed serving load | Parked per-tick option stays parked. The disarm at the stop (`dtg_desired` → `at_stop_level`, switch OFF) is load-bearing |
| Does the vendor window govern export? | **Yes**: nothing before the window, hold until its end | URA does not write start/end times, so the vendor DTG schedule must be set to 16:00-20:00 once (config step at turn-on) |
| Limit granularity | Whole %, step 1 | `DTG_LIMIT_STEP_PCT_FALLBACK` = 1 correct |

**Open link:** switch OFF *mid-window* → self-consumption resumes, and how fast. v2 never exercised it, because the
script's arm call returned HTTP 400 even though the arm landed, so no disarm ran. v3 (`b0_dtg_test_v3.py`) tests exactly
this on 12-05 17:03. Turn-on waits for it.

**Test-harness defects (not product):** day-switch ids were wrong (`_mon` vs `_monday`), so "today only" left all 7 days
on; the integration returns 400 on writes that still land; nothing verified OFF. The schedule stayed armed
(17:06-17:36, all days, limit 85) until it was found and disabled 12-05 01:20 CST, cloud `enabled: False` verified. It
fired only once (12-04). URA's reconciler is not affected: it is level-triggered, re-reads state every tick, and turns
the switch off when `observed` differs from the desire.

## REV 4 — Build 2 as built (2026-12-02); supersedes REV 3 where they differ

Operator directions received during Build 2 (via the coordinator, 2026-12-02):

| # | Direction | Effect |
|---|---|---|
| D-5' | **Overrides D-5.** RTE re-valued on measured evidence (`AUDIT_ec_battery_rte_remeasure.md`, 0.855 ex-standby). `ARBITRAGE_RTE` 0.90 → **0.85**, and RTE becomes a per-home rung-3 Number "Battery Round-Trip Efficiency" (0.70-0.98, default 0.85). Every consumer reads `BatteryStrategy.round_trip_efficiency` (AST lint) | R2 need, both window producers, R3b wear gate and stop level |
| D-6 | Monthly RTE measure-and-warn (recorder long-term statistics, registry-resolved Envoy counters, standby excluded); never auto-sets; one low NM/month when \|measured − setting\| > 0.03 | `energy_rte_measure.py` |
| D-7 | R2 margin default 1.2 → **1.4** (replay of the R2 producer over 174 days: actual/forecast p90 1.36, p95 1.40) | `DEFAULT_ENERGY_BUFFER_NEED_MARGIN` |
| D-8 | R2 shortfall trip-wire: SOC at the reserve floor with grid import inside an R2-sized window → `buffer_need_last_shortfall` + one low NM per window. No margin auto-tuning (parked: revisit if > ~2/month at 1.4) | `_buffer_need_shortfall_tick` |
| D-9 | Parsimony: only two new operator entities (R3b kill switch, RTE Number). §11a's `energy_peak_export_floor`, `energy_export_need_margin`, `energy_summer_buffer_target`, `energy_wear_cost_per_kwh` ship as **rung-1 constants** (`PEAK_EXPORT_FLOOR_PCT` 20, `PEAK_EXPORT_NEED_MARGIN` 1.35 (REV 5: 1.8, provisional), `SUMMER_EXPORT_FILL_TARGET_PCT` 100, `PEAK_EXPORT_WEAR_COST_CENTS` 0) | — |

| D-10 | **Reverses D-1.** R2 also sizes the winter 17:00-21:00 evening fill (same producer, seam, cap, fail-closed, dead-band, margin; inclement floors still dominate). `BUFFER_NEED_PREDAWN_LATEST_START_HOUR` 11 → 23 (no start-hour limit; 11 restores pre-dawn only). Shoulder/summer unchanged (`BUFFER_NEED_SEASONS` = winter). Shortfall trip-wire covers both windows | — |
| D-11 | R1 + R2 merged into ONE switch "Smart Battery Fill" (unique_id of the former R2 switch kept; migration: either old switch off → off; the R1 switch's saved state and registry entry removed) | `migrate_r1_r2_switch_merge` |
| D-12 | Off-peak drain "very poor" tier retired: very_poor nights use the Poor value; the Number's registry entry and options key are removed; the options-flow field is gone | `migrate_retire_very_poor_drain` |
| D-13 | Labels: "Smart Battery Fill", "Fill Safety Margin", "Max Pre-Peak Fill" (entity_id unchanged), "Summer Peak Export", "Battery Efficiency" | — |
| D-14 | Read-only sensor "Battery Efficiency Measured" (state = monthly measured RTE; attrs setting, drift, measured_days, measured_at, status ok / watch > 0.02 / drifted > 0.03; icon by status). EntityCategory.DIAGNOSTIC: HA rejects CONFIG on sensors (`homeassistant/components/sensor/__init__.py:284-287`, installed package) | — |

**Fix-up round (2026-12-02):**
- **Savings RTE:** `EnergyCoordinator._ARBITRAGE_RTE` now reads the same accessor (one number everywhere). Savings rows
  store their computed $ and the RTE at write time (`save_arbitrage_cycle`), so past rows are not re-valued.
- **§11b export savings BUILT:** the per-tick integrator splits `battery_exported_kwh` (discharge the house did not take,
  bounded by export); each displaced-window tick books a separate discharge row at the export rate
  (`basis_source "<source>:export"`). Test `test_savings_counts_peak_export`.
- **F4 load-shed trip-wire BUILT:** a load-shed activation on a day DTG ran → one low NM per ISO week. Reachable only with
  Summer Peak Export ON (default OFF); kept because it is the plan's discharge for the floor-20 choice.
- **Replay acceptance BUILT** (`test_ec_strategy_revision_b2_replay.py`): season cost not worse (all three seasons PASS
  with R3b in the summer arm; summer −$8.4/week), export happens in summer, inert in shoulder/winter.
  **`test_summer_peak_import_within_allowance` FAILS (marked strict xfail, BLOCKING):** revised summer peak import 21.3 kWh
  on the replay week vs 0 current; allowance 1.18 kWh/week. Probe (same harness): literal-max stop m1.35 21.3, m1.6 13.1,
  m2.0 6.0; sum-form stop (reserve + need) m1.35 12.3, m1.6 2.3, m2.0 6.8. The peak guard as specified does not meet its
  own acceptance on this fixture. Needs a planner/operator decision (stop-level form and margin) before R3b is enabled.
- **HVAC pre-heat gate (D-4) under REV 4 evening sizing:** the gate is `min(50, target − 5)`. A typical evening target
  (~60-64) leaves the gate at 50, identical to today (cap 90 → 50). A small evening need lowers it (4 kWh → target 26 →
  gate 21), so `pre_heat` is published at SOC levels where today read `normal`. Per the HVAC state-of-play (2026-12-01
  entry) the EC `pre_heat` mode drives no thermostat write; effects are an exit-timer reschedule, `_energy_offset`
  (diagnostic) and the comfort-violation-risk sensor. Pinned by `test_preheat_gate_evening_window`; HVAC doc updated.
- Retired `very_poor` keys removed from the options dispatch and the no-reload list; its options key is dropped in CM
  setup before the update listener registers (`_drop_retired_cm_option_keys`), so the cleanup cannot trigger a reload.

**Operator decisions 2026-12-02 (fix-up round 2):**
- **A — summer fill option A:** on an export day (`export_planned_today`) the off-peak fill target is the summer export
  target **100 regardless of Max Pre-Peak Fill** (supersedes the F12-L2 min(cap, 100) reading); every GRID buy that day
  stops at the cap (`_result` chokepoint, `_tick_export_grid_cap`, entry-reset per tick; None on every other tick =
  byte-identical). Cap 90: grid fills to 90, solar to 100. Tests `test_fill_target_is_min_cap_summer`,
  `test_export_day_sets_grid_cap`, `test_grid_buy_stops_at_cap_on_export_day` (cap 90 extreme), `test_grid_cap_inert_off_export_day`.
- **B — export floor (20) and export safety margin (1.35 then; 2.0 per REV 6)** are Energy options in the step's collapsed "Advanced (rarely
  change)" section (`energy_peak_export_floor` 10-60, `energy_export_need_margin` 1.0-2.0); no entity; live-dispatched
  via `_EC_SETTER_DISPATCH` and in the no-reload list.
- **C — attribute audit, `sensor.ura_energy_coordinator_battery_strategy`** (consumers grepped: repo code + tests;
  `/config/.storage/lovelace.ura_v8` via read-only ssh; `~/Code/ura-dashboard-pwa`; HA automations/templates — none
  reference these attrs; the HA config Samba mount was not mounted, ssh used):

| Attribute | Accurate after Build 1+2? | Consumers | Action |
|---|---|---|---|
| `peak_buffer_target` | yes: the effective target the last tick acted on (cap at boot) | ura_v8 (subtitle "peak buffer N%") | keep |
| `arbitrage_target` | duplicate of `peak_buffer_target` (legacy alias) | **ura_v8 card value** | keep (dashboard plan should move to `peak_buffer_target`, then cut) |
| `peak_buffer_target_operator` | yes (raw cap) | none | keep |
| `effective_peak_buffer_target` | duplicate of `peak_buffer_target` (None at boot) | tests only | **CUT** |
| `window_forecast_source`, `buffer_need_pct`, `window_net_load_forecast_kwh/_days` | yes (`buffer_need_pct` is None by design unless the window was need-sized) | none | keep |
| `buffer_need_enabled` | yes (now the ONE "Smart Battery Fill" switch) | none | keep |
| `prepeak_preserve_enabled` | duplicate of `buffer_need_enabled` since the merge | tests only | **CUT** |
| `prepeak_preserve_floor` | yes (R1 latch floor) | none | keep |
| `buffer_need_margin`, `buffer_need_sized_evaluations_tonight`, `buffer_need_last_night`, `buffer_need_last_shortfall` | yes | none | keep |
| `battery_rte_setting`, `battery_rte_measured`, `_measured_at`, `_measured_days` | duplicated by the Battery Efficiency Number / Battery Efficiency Measured sensor | tests only | **CUT** |
| `peak_export_planned`, `peak_export_reason`, `dtg_desired`, `dtg_stop_level`, `dtg_reason` | yes | none | keep |
| `drain_targets`, `drain_targets_effective` | listed `very_poor` as its own tier (retired; = Poor) | tests only | **very_poor key CUT** from both |

Dashboard items for the ura_v8 plan: card value reads `arbitrage_target` (move to `peak_buffer_target`); the tile for
`number.ura_energy_coordinator_off_peak_drain_very_poor` ("Night drain · very poor") points at the removed Number;
`number.ura_energy_coordinator_peak_buffer_target` tile name "Peak Buffer Target" overrides the new label "Max Pre-Peak
Fill". New: switch Summer Peak Export, Number Battery Efficiency, sensor Battery Efficiency Measured. The ura_v8 plan
(`PLANNING_ec_strategy_dashboard_ura_v8.md`) is not on this branch's base, so its appendix is handed to the
coordinator rather than written here.

As-built decisions on ambiguous REV 2/3 text (flagged for review):
- **F12-L2 — SUPERSEDED by operator option A (2026-12-02, above):** the export-day SOLAR fill goes to 100 regardless
  of Max Pre-Peak Fill; the cap bounds only GRID buys (stopped one decision tick of max-rate charge early, review fix-up
  D-LOW-2). The earlier `min(peak_buffer_target, 100)` reading is no longer built.
- **Stop level:** SUPERSEDED by REV 5 (sum form `reserve + need %`, fixed daily stop) and REV 6 (margin 2.0).
- **Remaining need** = per-hour 14-day means of the remaining peak hours (current hour pro-rated) × margin, vs live
  net load × remaining hours. Forecast missing / live load unknown → export OFF (fail closed).
- **"B0 passed (option stored)"** leg = the DTG entities are configured (options flow) + the leg is healthy.
- **Write-verify 4th surface NOT built:** the reconciler is level-triggered read-then-write every cycle (its own retry
  ladder), with a 3-mismatch per-day unhealthy latch + NM. `WriteVerifier`'s witness/oracle machinery is reserve-shaped.
- **Schedule start/end time not written:** the reconciler disarms at 20:00 (level-triggered). If B0 shows the vendor
  16:00-19:00 window governs export, add a time write.
- B0-dependent assumptions are isolated as rung-1 constants in `energy_const.py` (`DTG_*`).

## REV 3 — operator approval record + peak-guard (2026-12-01)

### Decisions (operator, 2026-12-01)

| # | Decision | Effect on the plan |
|---|---|---|
| D-1 | Winter R2 **pre-dawn window only** (05:00) | R2 sizes only the winter 05-09 window. 17:00 keeps the cap. R2 alone $38/yr (vs $41 both) |
| D-2 | Export floor **20%** | `energy_peak_export_floor` default 20 |
| D-3 | Accept more summer nights with min SOC ≤ 15% (61 → 112 of 117); **no seasonal reserve** | `reserve_soc` stays single (10). I-5(b) carries the summer allowance |
| D-4 | HVAC pre-heat gate becomes `soc > min(50, effective_target − 5)`. **The HVAC state-of-play doc is updated in the same commit** | F4 row becomes a D1 sub-deliverable |
| D-5 | Keep `ARBITRAGE_RTE` 0.90 for the need formula. Re-measuring it is a **separate card** | No constant change in this cycle |

### Peak-guard (NEW, added to R3b)

The operator's hourly re-run (Jun-Sep) showed R3b raising summer peak import. My re-run on the
same replay with a peak/mid import counter (`ec/guard.py`, η 0.81) agrees:

| Setting | Current | 1.2 (REV 2) | 1.35 | 1.5 |
|---|---|---|---|---|
| Peak import (kWh / hours) | 34 / 7 | 67 / 23 | 48 / 17 | 36 / 14 |
| Summer saved (actual-solar fill) | — | $104.2 | $103.7 | $103.2 |
| Summer saved (forecast-solar fill) | — | $94.6 | **$94.1** | $93.6 |
| Export kWh | 0 | 2,408 | 2,348 | 2,310 |

The operator's counts (38 kWh / 2 h → 125 kWh / 9 h) used a different counter; the direction
is the same.

- **Live-load check** (export stops for the tick when live net load × remaining peak hours >
  remaining-need): $0.0-0.1 and ≤ 1 kWh difference at hourly resolution. The replay cannot see
  intra-hour spikes, which is exactly what the check catches. **Kept** as a cheap tick-level
  guard: no $ cost measured, no knob, test-pinned.
- **Default `energy_export_need_margin` = 1.35** (rung 3 Number, range 1.0-2.0; NEW). It is the
  least-cost margin that keeps peak import ≤ ~50 kWh/summer (48 vs 34 today), costing $0.5/yr vs
  1.2. 1.5 gets to today's 36 kWh for another $0.5.
- **R3b remaining-need =** `max(14-day window mean × margin, live net load × remaining peak hours)`.
- **20-21 mid-peak import** rises by design: the battery is spent at 16.18¢, so the grid serves
  20-21 at 9.32¢. That is the source of most of R3b's value, already priced. Replay mid-peak
  import (14-16 + 20-21) 202 → ~770 kWh/summer. **Note:** this includes the 14-16 window, where
  fill-to-100 leaves no room to absorb.

**Fill projection used actual solar in REV 2. Corrected:** with the attain projection on 14-day
mean solar surplus (`fcsolar`), R3b summer value is **$94/yr** (was $104).

**Headline (REV 3, replaces REV 2 F1; one run of the approved configuration, `ec/replay.py`):**
- **$142.5/yr at η 0.81** (summer 94.1, shoulder 1.8, winter 46.5).
- **$158/yr at η 0.90** (summer 118.6, shoulder 0.9, winter 38.6).
- Cycles 289 → 283/yr.
- Without R3b: $55.5 (η 0.81) / $43.5 (η 0.90).
- REV 2's ±30% band shifts down by about $15.
- Shoulder is now near zero (R1 only, inside model error).

### Peak-guard acceptance (falsifiable)

- **Replay (pre-build gate, committed fixture):** revised summer peak import ≤ current + **20 kWh**
  per summer (34 → ≤ 54). Falsify by any margin/fixture run above 54.
  - Test `test_summer_peak_import_within_allowance` (replay over committed summer-week fixtures,
    scaled bound).
  - Test `test_export_stops_on_live_load_spike` (tick-level: live net 6 kW at 17:00 with
    rem = 4 kWh → export OFF this tick).
- **Live (first summer):** weekly peak-hour grid import ≤ the same week-of-year 2026 baseline
  + 1.5 kWh/week (≈ 20 kWh/summer ÷ 17 weeks). Two consecutive misses → regression card + raise
  the margin.

### Build order

1. **First build (no B0 needed):** R1 + R2 (winter pre-dawn) + property seam (F2) + HVAC pre-heat
   gate (D-4, with the HVAC doc update) + EV release anchor test (F9) + I-5 replay test.
2. **D0 (B0 supervised export test).** Gates **only** R3b.
3. **R3b build** after D0 = go: fill-to-100 gated on `export_planned_today`, DTG reconciler (F7),
   peak-guard (margin 1.35 + live-load check), floor 20.

Both builds are Tier 3 and use the same review protocol.

### Cards
- Separate card: re-measure the battery round-trip and re-value `ARBITRAGE_RTE` (D-5).

## REV 2 — plan-review fix-up (2026-12-01). SUPERSEDES any conflicting text in §4-§14 below

Reviews:
- `docs/reviews/code-review/plan_ec_energy_strategy_revision_R1_completeness.md` (C1, C2, H1-H6, M1-M6, L1-L2)
- `docs/reviews/code-review/plan_ec_energy_strategy_revision_R2_buildpredict.md` (H1-H4, M1-M7, S1-S4, L1-L4)

Both returned FIX-REQUIRED. Every CRITICAL, HIGH and listed MEDIUM is answered here. The HVAC
state-of-play doc (`docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md`) was read for this
revision because R3b and R2 reach HVAC through `SIGNAL_ENERGY_CONSTRAINT` and the arrester's
comfort SOC floor (R1-H3).

### F1. Final rule set and headline $ (one number everywhere) — R1-C1, R2-S1, R2-S4

**Every rule is now replayed with a forecast, not actual future load (`ec/finalv2.py`).**
- **Window net-load forecast:** the mean of the same window's true net load over the previous
  14 days. This is URA's period-mix horizon `FORECAST_PERIOD_MIX_DAYS` 14 (`energy_const.py:253`).
  Fewer than 3 days of history → fail closed to the cap (F6).
- **R3b's remaining-need forecast:** the same 14-day mean × 1.2.

| Rule | Seasons | Alone $/yr (η .81) | LOO $/yr (η .81 / .90) | Cycles (LOO) | Verdict |
|---|---|---|---|---|---|
| **R1** no off-peak drain of energy a grid refill will replace | all | 22.9 | **13.1 / 7.0** | −20 | Keep |
| **R2** need-sized grid fill | **winter only** (05:00 and 17:00 windows) | 41.2 | **33.9 / 32.4** | −2 | Keep, winter only |
| R2 in shoulder | shoulder | forecast-based **+0.6 to +12.5** across the 10 sensitivity runs, inside the replay's ±13% error | — | — | **DROPPED** (R1-C1, R2-S1) |
| **R3b** summer fill-to-100 (off-peak hours only, gated on `export_planned_today`) + battery-to-grid 16-20, **floor 20%** | summer | 103.7 | **101.2 / 131.0** | +21 | Keep (B0-gated) |
| **Final set** | | | **$158/yr (η .81) / $175 (η .90)**; summer 104, shoulder 7, winter 47 | 289 → 275 | |
| Final without R3b (B0 = no-go) | | | **≈ $57/yr** | | |

**Sensitivity of the final set (±30% load, ±30% solar, both η):** $138-214/yr. Every season is
non-negative in all 10 runs: shoulder minimum +$1.3, winter minimum +$18, summer minimum +$104.

**Single headline: $158/yr at η 0.81.** The $177 (perfect-foresight load) and $158 (REV 1 §14)
figures are retired. The §4 three-way table's "Revised rules" column is superseded by this one.

**Reconciliation with `PLANNING_ec_window_sized_attain_target.md` (Oct 2026 NO-GO, $4-9/yr).**
That plan measured window-forecast P90 errors (winter 05-09 5.0 kWh marginal NO-GO; winter 17-21
3.7 kWh GO; shoulder 10.1 NO-GO) and valued sizing at $4-9/yr. This replay prices the same
forecast miss in dollars: an under-fill means mid-peak import at 8.64¢ + delivery.

| Season | Result | Why it differs from October (or doesn't) |
|---|---|---|
| Shoulder | Agrees: **dropped** | The forecast-based gain is inside model noise |
| Winter | Disagrees: **$32-34/yr LOO** | (a) October's window was 7 days in early October, so no winter pre-dawn days, and its $ was an extrapolation. (b) This replay counts the round-trip loss on ~1,900 kWh/winter of grid energy bought to 90% and not used in the window: 0.086/η − 0.086 ≈ 2¢/kWh at η 0.81, the measured round trip. (c) It already includes the forecast miss |

The winter figure rests on assumed winter inputs (Nov-2026 template × SmartHub ratios). The
revival trigger the October plan set ("window estimator P90 ≤ 4 kWh") is met for winter 17-21
(3.7) but not winter 05-09 (5.0).

**Operator decision D-1 (below):** keep R2 for both winter windows, or only 17-21 where the
October P90 passed. 05-09-only (pre-dawn) is worth $38/yr alone vs $41 for both, so the pre-dawn
window carries most of the value.

### F2. One property seam; site table (R1-C2, R2-M2)

**REUSE** `PLANNING_ec_soc_ladder_full_wiring.md` §D2 (`:187-237`, parked):
- ONE read-only property `BatteryStrategy.effective_peak_buffer_target(window)`. It takes the
  target window (`_attain_target_boundary` result) so the season and the 05 vs 17 window identity
  come from the window, not "now" (R1-M5).
- The raw operator value stays in `self._peak_buffer_target` (the setter only).
- New status attr `peak_buffer_target_operator` = raw; `peak_buffer_target` attr = effective
  (that plan's P21 decision).
- Every read except the setter, the validators and logging goes through the property. An AST
  lint forbids new raw reads outside an allowlist (same pattern as the HVAC funnel lints).

Site classification. **CAP** = keep raw operator value. **EFF** = must use the effective
property. One test per EFF row; mutation drill = replace that read with the raw value → the named
test goes RED.

| Function | Lines | Role | Class | Test |
|---|---|---|---|---|
| `_classify_attain_rung` | `energy_battery.py:4191, 4202, 4252` | rung_0/1 solar-attain projection vs target | **EFF** | `test_rung_uses_effective_target_winter` |
| `_get_arbitrage_phase` | `:4598, 4613` | `soc >= target → HOLD` | **EFF** | `test_phase_hold_at_effective_target` |
| `_get_arbitrage_decision` | `:4789-4838` (8 reads) | CHARGE/HOLD reserve emits + reasons | **EFF** (emits), display reasons EFF | `test_arb_charge_stops_at_effective` |
| `_should_attain_peak_buffer` | `:5413-5505` (5) | attain entry predicate | **EFF** | `test_attain_entry_effective` |
| `_get_attainability_decision` | `:5529-5598` (4) | attain CHARGE reserve pin | **EFF** | `test_attain_pin_effective` |
| `_get_attainability_hold_decision` | `:5643-5652` (4) | attain HOLD pin | **EFF** | `test_attain_hold_effective` |
| `_adopt_attain_state_from_hardware` | `:5904-5915` (4) | **restart adoption**: `soc < target` → "charging" re-arms CFG | **EFF** (a raw 90 re-arms a winter grid charge after reboot) | `test_restart_adoption_effective_winter` |
| `_run_attain_branch` | `:6114-6120, 6408` | latch exit / log | **EFF** (exit), log EFF | `test_attain_latch_exit_effective` |
| `determine_mode` mid-peak continuation | `:7029, 7031` | summer 14-16 grid charge while soc < target | **special: continuation cap = non-export target (90), never 100** (R1-H1, F3) | `test_midpeak_continuation_never_charges_for_export` |
| `determine_mode` completed-chunk HOLD | `:7170, 7194, 7218, 7224` | HOLD reserve pin | **EFF** | `test_chunk_hold_effective` |
| `determine_mode` rung display | `:7297` | display suffix | EFF (display) | — |
| `_threshold_position` / `_next_action_estimate` | `:7998-8036` (7) | display | EFF (display) | snapshot test |
| `get_status` | `:8305, 8314, 8435, 8436` | attrs | EFF + new raw `peak_buffer_target_operator` | `test_status_exposes_raw_and_effective` |
| `current_park_floor` | `:2842` | docstring only | — | — |
| `energy.py` `_get_displaced_rate` log | `energy.py:4272-4273` | log | EFF | — |
| `energy.py` `_check_threshold_ladder` | `:12198, 12243` | ladder validator | **CAP** (R1-H5) | existing |
| `energy.py` `safely_ordered_ladder` invariant #2 | `:12280` | detect-only invariant | **CAP** | existing |
| `energy.py` `arbitrage_target` / `peak_buffer_target` props + setters | `:12365-12390` | Number round-trip | **CAP** (raw) | existing |
| `config_flow.py` ladder validator | `config_flow.py:6043, 6072` | options validation | **CAP** | existing |

Bug Class #63 (cap vs effective split) is closed by the CAP rows. The validators keep checking
the operator's cap against the drain ladder.

### F3. Summer fill only in off-peak, gated on export actually happening (R1-H1, R1-H2, R2-M3)

- **ONE predicate `export_planned_today(now)`**, captured once per tick and read by BOTH the
  fill and the DTG reconciler. True iff all of:
  - the target window is summer peak;
  - `energy_peak_export_enabled` is ON;
  - B0 passed (the option is stored);
  - no inclement hold/watch/pre-onset for today;
  - the wear gate passes (16.18 − refill/η > `energy_wear_cost_per_kwh`);
  - the DTG write leg is healthy (last reconcile confirmed);
  - SOC is trusted.

  False → the summer target is the non-export cap (90) and no grid charge happens for export.
  Test `test_no_fill100_when_wear_gate_blocks_export`, plus one test per false leg.
- **Fill happens in off-peak hours only.** The mid-peak continuation (`:7026-7046`) reads the
  non-export cap, never 100. Charging at 9.32 + 4.25 = 13.57¢ / η = 16.75¢ to export at 16.18¢
  is a loss.
- **The gate change is explicit (R1-H2).** On good summer days rung_0 closes the gate today. With
  `export_planned_today`, `_gate_is_open` / `_classify_attain_rung` / `_should_attain_peak_buffer`
  treat the summer target as 100 AND open the gate on every summer day. The replay's
  `fill_all_summer` is exactly this: grid fill on days solar projection falls short, nothing on
  days solar fills.
  - Tests `test_fill_gate_opens_on_good_summer_day_when_export_planned`,
    `test_fill_gate_unchanged_when_export_not_planned`.
  - Lead time unchanged (150 live). The 100% fill fits: measured CFG ~0.6 pp/min
    (`PLANNING_ec_window_sized_attain_target.md` D0.4).

### F4. HVAC and load-shed interactions (R1-H3, R1-H4) — guards and $

| Interaction | Site | Effect | Decision | $ |
|---|---|---|---|---|
| HVAC **shed** arm: `peak and soc < 20 and load_shedding_active` | `energy.py:9586-9593` | Export to a 10% floor made SOC < 20 reachable every summer peak (137 peak-hours/summer in the replay) | **Export floor default 20** (`energy_peak_export_floor`). Peak-hours with SOC < 20 drop 137 → 69. The remainder is house load discharging below 20 late in the window, which today's strategy also does. The arm still needs `load_shedding_active`, which needs sustained import, and export means ~0 import. Test `test_hvac_shed_not_triggered_by_export` | floor 20 vs 10: **−$3.8/yr** |
| **Load shed** on sustained import at summer 20-21 (mid_peak) | `energy.py:9725` `_update_load_shedding` | Floor 10 left 20-21 on the grid 115 h/summer | Floor 20 keeps ~8 kWh for 20-21: **115 → 20 h/summer**. The residual is accepted. Trip-wire: count load-shed activations on export days, NM if > 0 in a week (then raise the floor). Covering 20-21 fully (rem incl. 20-21) costs $40/yr, rejected. Test `test_load_shed_2030_after_export_tick` | included above |
| HVAC **pre-heat** gate `off_peak and forecast_low < thr and soc > 50` | `energy.py:9605-9613` | R2 winter fills to ~37-47%, so `soc > 50` rarely passes and energy pre-heat (S13 PREHEAT borrow) goes dormant | Change the gate to `soc > min(50, effective_target(next window) − 5)`. Pre-heat keeps its intent (the battery will cover the window) without demanding a fill R2 no longer buys. **HVAC-touching:** update the HVAC state-of-play doc in the same commit; reviewers apply §9e/§4.2 S13 rules (no borrow-code change). Test `test_preheat_gate_tracks_effective_target` | not modelled (HVAC load is inside true load); comfort-neutral by construction |
| Arrester **comfort SOC floor** (live 85%; `hvac_const.py:627-634`) | grants a comfort delay only when SOC ≥ floor | R3b lowers summer SOC after 16:00 (fewer grants); fill-to-100 raises it before 16:00 (more). R2 lowers winter night SOC | Accepted and disclosed. It is an operator knob already (rung 3); no code. Live check: comfort grants per summer week before/after | — |

### F5. R2 lower bound vs the drain ladder (R1-H5, R2-M1)

`effective = clamp(need, lower = drain_floor(target-day class), upper = cap)`, where
`need = reserve + margin × forecast_window_net_kWh / (√η × capacity) × 100`.
- The √η is the discharge efficiency (R2-S2: the sim's formula, now stated). η is **REUSED** from
  `ARBITRAGE_RTE` (`energy_const.py:315`, 0.90). The measured Envoy round trip is 0.81 (§1);
  whether to re-value the constant is operator decision D-5 (it also feeds existing arbitrage
  math).
- The lower bound keeps the WAIT/drain floor ≤ the CHARGE/HOLD target, so no inversion is
  possible: R2-M1's repro (need 17 < very_poor floor 30) yields 30. Replay: the bound changes
  nothing at η 0.81 (need ≥ floor on every winter night with a refill).
- The validators keep checking the CAP (F2). Tests `test_need_clamped_to_drain_floor_very_poor`,
  `test_need_clamped_to_cap`.

### F6. R2 producer named; fail closed (R2-H4, R1-C1)

- **Producer:** NEW helper `window_net_load_forecast(window) -> float | None` over URA's
  `energy_history` (true net = grid + solar + battery, per the §2 load correction). Mean of the
  same window over the previous `FORECAST_PERIOD_MIX_DAYS` (14) local days; fewer than
  `FORECAST_PERIOD_MIX_MIN_DAYS` (3, `energy_const.py:254`) → None.
- Reused existing knobs, no new ones. Not the tomorrow-total models (`NET_TOMORROW_MODEL`), which
  have no per-window output.
- **Fail closed:** None, stale, or boot → the effective target is the cap (today's behaviour).
  Test `test_buffer_need_forecast_missing_uses_cap`.
- Fire check: one INFO plus a status attr `window_forecast_source` per evaluation. Zero-fire
  trip-wire if the forecast returns None on > 20% of winter evaluations in a week.

### F7. DTG safety: one reconciler, every off path (R1-H6, R2-H1, R2-H2, R2-H3, R2-M5, R1-M3)

**A level-triggered reconciler** `_reconcile_dtg()` runs every EC tick. It is independent of
`determine_mode` and of observation-mode gating: OFF is a safety write.
- `desired_on = export_planned_today AND period == peak AND season == summer AND SOC trusted AND
  soc > stop_level + 1`.
- **Read-then-write:** it writes only when the observed switch state ≠ desired.
- Uses the write-verification retry ladder, as a fourth surface in `energy_write_verify.py`
  beside reserve / charge_from_grid / storage_mode (`:2942-2943`).
- Boot: retry until landed (2026-06-12 boot-incident pattern).

**Entities** resolved through the registry from a NEW config key `CONF_ENERGY_DTG_SWITCH_ENTITY`
(+ `_LIMIT_ENTITY`, `_DAY_SWITCH_ENTITIES`), never the literal id. Cloud-first redirect map: add
DTG as cloud-only, with no local witness.

**Stop level, owned by URA (R2-H1).**
- `stop_level = max(reserve_soc, energy_peak_export_floor, active inclement floor, rem_need%)`.
- URA writes `battery_schedule_limit = stop_level` before arming, and re-writes it (or disarms)
  when stop_level rises mid-window.
- B0 decides whether the limit or `reserve_soc` actually stops export. If it is `reserve_soc`,
  URA also raises reserve to stop_level for 16-20; both stop the battery independently.

**Arm / disarm edges (R2-H2).**
- I-3 is restated as "never **exporting** outside a summer peak hour".
- Arming before 16:00 is allowed only if B0 shows that a mid-window enable does NOT start export.
  Arm-ahead is bounded to `DTG_ARM_AHEAD_S` (rung 1, 120 s).
- If a mid-window enable does start export, the reconciler arms at 16:00:xx and re-arms after a
  restart inside 16-20 (level-triggered, not edge).
- End time is written as **20:00** (Enphase holds 19:00 today, R1-M3) or the reconciler disarms
  at 20:00, whichever B0 shows works.

**HA down / failed OFF (R2-H3).**
- (a) **Arm one weekday only:** today's `battery_schedule_{day}` switch ON, the other six OFF. An
  unattended schedule fires at most on that weekday (once per week), never daily.
- (b) The stop limit is always ≥ the inclement-safe floor whenever a watch or pre-onset is open.
- (c) Disarm writes go through the retry ladder. An NM fires if the switch reads ON outside summer
  16:00-20:00 (trip-wire reads the live switch, not the ledger).

**Every OFF path:**

| Path | Covered by |
|---|---|
| Envoy unavailable | Reconciler runs; `desired_on` = False on untrusted SOC |
| Observation mode | OFF write bypasses observation gating; ON is suppressed |
| Kill switch OFF mid-window | Next tick, desired False → disarm |
| Integration unload, EC disable, battery-control disable | `async_unload` hook writes OFF best-effort; weekday-only arming bounds the damage if it fails |
| Restart | Boot reconcile |
| Inclement hold | `export_planned_today` False |
| DTG write leg unhealthy | Disarm, NM |

Tests:
- one per path, e.g. `test_dtg_off_on_envoy_unavailable`, `test_dtg_off_in_observation_mode`,
  `test_dtg_off_on_unload`, `test_dtg_reconciler_no_write_when_state_matches`;
- `test_dtg_weekday_only_arming`;
- `test_dtg_limit_written_before_arm`.

**Savings-mode option (b):** the same reconciler, with the profile select as the actuator.
Desired Self-Consumption outside summer 16-20. Stuck in Savings → disarm, retry ladder, NM.
URA also writes the Enphase tariff `export_rate_*` to PEC values before first use, because they
are stale today (12.97¢ 17-21). §12 is corrected: switching into Savings for 16-20 is IN scope
for option (b) only.

### F8. R1 predicate, latch and hysteresis (R1-M2, R2-M4)

- **Source of truth:** `_attain_state` / gate outcome, captured once per tick before the first
  await.
- **Per-night latch:** R1 decides at the first off-peak tick after a high-rate window closes. It
  re-evaluates only on a target-window change (new boundary) or when attain actually starts.
  While latched, reserve = the SOC at latch time (not a per-tick ratchet), and the `_nudge_value`
  deadband applies to any re-emit.
- Morning solar can lift SOC but does not move the reserve (reserve is a floor). No ratchet
  writes.
- Tests:
  - `test_r1_latch_no_flap_across_projection_flip`;
  - `test_r1_write_count_per_night_le_2`.
- Live: reserve writes per night ≤ 2 with R1 active.

### F9. EV release (R1-M1, R2-M6)

There is no new plumbing. `compose_release_floor` (`energy_battery.py:414-451`, called at
`energy.py:7515`) reads `current_park_floor()` = the last commanded reserve. R1's reserve emit
through `_result` already flows to the release, so EVs start at once.
- D2 carries only the anchor test `test_ev_release_immediate_when_r1_preserving`, driving
  `compose_release_floor` plus `determine_battery_drain_actions`. Mutation: neuter R1's emit →
  RED.
- The display attr `effective_release_floor` (`:8541`) is not a consumer.
- R1-L2 (`solar_replenishing` true during grid charge, `energy.py:7500-7503`): longer summer fills
  widen that window. Test `test_ev_path_unchanged_during_fill100`.

### F10. I-1 path list (R1-M6, R2-L4)

Grid-charge producers in scope:

| Producer | Site | Treatment under I-1 |
|---|---|---|
| Arbitrage CHARGE | `:4841` | covered |
| Attain | `:5604` | covered |
| Mid-peak continuation | `:7029` | covered, cap 90 |
| Restart adoption | `:5904-5925` | **covered** (EFF) |
| Inclement grid-buy | `:6874/6894` | exempt (safety; inclement wins by max) |
| Pre-onset precharge | `:6957` | exempt |
| Storm full-hold grid buy | — | exempt |

Partial-hold 50 and full-hold 60 are discharge floors. They drive a grid charge only through the
inclement grid-buy path above, which is exempt.

### F11. I-5 restated, falsifiable (R2-M7)

**I-5:** for each season S, revised vs current on the same replay inputs.
- (a) Grid cost(S) revised ≤ current, at η 0.81 and 0.90, at the ±30% corners.
- (b) The number of nights with min SOC ≤ 15% is not higher than current by more than the
  disclosed summer allowance.
  - Measured nights ≤ 15% (replay): summer current 61 / revised 112 of 117, an **allowance the
    operator must accept (D-3)**; winter 37 → 21 of 90 (better); shoulder 37 → 37 of 91 (same).
    Winter and shoulder must not increase.
  - Falsify by any season over the count.
- (c) No EV session plugged at 21:00 starts after the configured Latest charge start (anchor test
  F9).

Shoulder: (a) holds in all 10 runs but within the model's ±13% error. Live acceptance is "shoulder
daily grid $ within the replay band at first shoulder occurrence"; a miss → regression card.

### F12. Smaller items

- **L1 (R2):** no season gate knob for R1. The appendix's mention is superseded.
- **L2 (R2):** summer uses `min(cap, energy_summer_buffer_target)` when export is planned, so the
  cap wins on an inversion.
- **L3 (R2):** add DST fixtures (Nov 1, Mar 8) to the seam tests.
- **R1-L1:** the HVAC citation is corrected: `coordinator.py:6694-6698` is occupancy pre-cool
  lead, not TOU. The real coupling is F4.
- **R1-M4:** §12 Non-goal is corrected (F7).
- **R2-S3:** B0 reads the real export cap. The DER breaker is ~11.5 kW (`energy_const.py:1513-1516`);
  $ is unaffected (36 kWh < 4 h × 11.5 kW). The reconciler needs no rate control.

### B0 (revised) — supervised test list

Run DTG first. Each item is one observation:
1. **Enable mid-window:** at 16:10, does an enable start export, and within what cloud latency?
2. **Limit vs reserve:**
   - (a) limit 40 > reserve 20: does export stop at 40?
   - (b) reserve 40 > limit 20: does it stop at 40 or 20?

   Record which governs.
3. **End time:** with end 20:00 written, does export stop at 20:00 on Enphase's clock?
4. **Weekday-only arming:** a schedule with only today's day switch ON runs today and not
   tomorrow.
5. **Disarm:** latency to stop after the switch OFF.
6. **Export cap:** kW beyond load.

**Go:** export ≥ 5 kW beyond load, the stop level is controllable by URA (1 or 2), and disarm
< 5 min. Option (b), Savings for 16-20, is tested only if DTG fails.

### Operator decisions needed

- **D-1:** R2 winter both windows ($41 alone) or pre-dawn only ($38)? The October measurement
  passed only 17-21.
- **D-2:** export floor 20 (default; −$3.8/yr vs 10; avoids HVAC-shed and most load-shed
  exposure) — confirm.
- **D-3:** accept summer nights with min SOC ≤ 15% rising from 61 to 112 of 117 (the battery is
  spent at peak by design). Buy-back = summer reserve 20 at ~$18/yr.
- **D-5:** keep `ARBITRAGE_RTE` 0.90 for the need formula, or re-value it to the measured 0.81
  (affects existing arbitrage math too).
- **D-4:** pre-heat gate change touches HVAC behaviour (F4) — approve, or keep `soc > 50` and
  accept dormant winter energy pre-heat.


## 2. Data: what exists (searched 2026-12-01, read-only)

| Source | Coverage | Used? |
|---|---|---|
| Envoy 482543015950 hourly net / solar / battery / SOC (`statistics` 5659/5647/5661/5662) | 2026-04-11 → now | **Primary**, May-Nov 2026 |
| Envoy `current_power_consumption` (5650) | 2026-04 → now | **No. It excludes load served by the battery.** (Nov 18:00 averages 0.0 kWh while the battery discharges 3.6 kWh; consumption ≈ net + solar.) This is the coverage-drift mechanism already carded. **True load = net + solar + battery** is used throughout. The appendix's first-pass numbers used 5650 and are **invalid**. |
| Enphase cloud site kWh (6056-6061) | 2026-05-07 → now | Cross-check only |
| Old Envoys 202428004328 / 202442014493 / 202504003374 | 2025-03 → 2026-03 | No: USD cost/compensation statistics only (no kWh, no battery) |
| SmartHub utility hourly import (4699) | 2025-11-09 → now | Winter load scaling only. Import-only before net metering went live 2026-05-26 (`AUDIT_smarthub_bill_actual_2026_10_18.md:31`). Monthly: Jan 1,884, Feb 1,318 vs Nov-2026 1,351 kWh; Dec 3,594 looks backfill-polluted |
| SPAN main meter (258/259/2753/3037) | 2025-03 → now | No: export always 0, hourly correlation with Envoy net 0.25 |
| Emporia Vue mains, forecast_solar, open_meteo | 2025 → now | Vue meters part of the house. `forecast_solar` is used as the **forecast** for the forecast-error runs |
| URA DB `energy_daily` / `energy_history` | 2026-03 / 2026-06 → now | No winter coverage |

The battery's lifetime-charged counter is ~0 at 2026-04-11, so the battery did not run last
winter. **Winter is assumption-driven (labelled):**
- **Load:** Nov-2026 true hourly load × SmartHub month ratio: Dec ×1.39 (assumed = Jan),
  Jan ×1.39, Feb ×0.98.
- **Solar:** Nov-2026 actual × P50 ratio from `SOLAR_MONTHLY_THRESHOLDS`
  (`energy_const.py:81-94`): Dec/Jan ×1.17, Feb ×1.27. The table's Dec/Jan P50 above Nov is
  physically doubtful; `:82` itself calls Jan extrapolated.
- **Sensitivity:** ±30% on load and on solar.
- **Shoulder:** May/Oct/Nov actuals × 5/3.

## 3. Models and validation

- **Rule replay (`ec/replay.py`)** models today's algorithm:
  - Drain to the solar-class floor of the next window (max with the following day).
  - Attain to 90 before the next window, on poor/very_poor days or the winter 05:00 window.
  - Summer 14-16 hold; otherwise discharge to load.
  - Live knobs as read 2026-12-01; η split √η.
- **Optimum (`ec/opt.py`):** dynamic programme over hourly stored energy (0.5 kWh grid), with:
  - 40 kWh capacity and 30.72 kW charge/discharge (`energy_const.py:2533-2535`).
  - Reserve 10% as a hard floor.
  - Grid charge allowed in any hour. Battery-to-grid only where the export rule allows.
  - Solar surplus always charges or exports.
  - Objective: import·(rate + $0.0425 delivery) − export·rate (+ optional wear $/kWh discharged).
  - Perfect foresight (upper bound).
  - Inclement floors are not in the historical inputs (no per-day inclement replay); they stay a
    hard max() in any build.
- **Forecast version (`ec/mpc.py`):** the same DP solved on `forecast_solar` instead of actual
  solar (load known). It is executed with real solar as a floor plan: it never forces a grid
  charge beyond the planned kWh. Re-solved every 24 h, 6 h or 1 h.

| Validation, rule replay vs actual May-Nov 2026 (Envoy inputs, matched hours) | Result |
|---|---|
| Grid $ | sim $1,163 vs actual $1,027: **+13.3%** (Aug-Nov within +1 to +7%; May +57% and Jun +22%, the commissioning months) |
| Hourly SOC MAE | **11.2 pp** |
| Monthly grid import | within ±3% Aug-Nov |

## 4. Three-way comparison per season (η 0.81; η 0.90 in brackets)

Costs are $ of grid energy per season (shoulder = 5 months, winter on the assumed inputs).
| Season | Current | Current + A + B | Revised rules (§6) | Optimum, forecast (24 h re-solve) | **Optimum, perfect foresight** | Gap closed by A+B / by revised rules |
|---|---|---|---|---|---|---|
| Summer | 773 (737) | 728 (680) | 669 | 662 (602) | **602 (548)** | 26% / **61%** |
| Shoulder | 649 (615) | 650 | 642 | 670 (645) | **631 (603)** | ~0% / **67%** |
| Winter | 487 (454) | 474 | 435 | 452 (429) | **421 (398)** | 20% / **79%** |
| **Year** | **1,908 (1,806)** | **~1,851** | **1,750 (REV 2: forecast-based)** | 1,784 (1,676) | **1,654 (1,549)** | 23% / **63%** |

- Current + A + B is the replay of A (pre-dawn) + B (peak export, 30% floor) alone, with no
  buffer change.
- The forecast-driven optimum is **worse than the current rules in shoulder and winter**, and
  beats them only in summer, where export dominates. A naïve forecast optimizer is not a free
  win.

**Cycles per year** (discharge kWh / 40):
- Current 289.
- Perfect-foresight optimum: 245 without export, 263 with summer export.
- With a 3¢/kWh wear term, the optimum drops to 213 and keeps all its export (see §5).

## 5. Shape of the optimum (what the revised strategy should approximate)

Average SOC by hour, perfect foresight. `g` = grid-charge kWh/h, `d` = discharge kWh/h,
`x` = battery export kWh/h.

- **Summer, with peak export:**
  - Grid-charges slowly through ALL off-peak hours (~1-2 kWh/h from 00:00, ~2-3 kWh/h late
    morning) on top of solar, reaching **100% by 13:00**.
  - Holds through mid-peak 14-16.
  - **Empties to 10% inside 16-20, exporting** (most in the first hour; the price is flat 16-20,
    so the timing inside the window is economically indifferent).
  - **Lets the grid serve 20-21 mid-peak and the whole night.** Battery energy is worth 16.18¢
    exported vs 9.32¢ self-used.
- **Summer, no export:**
  - Holds ~29% overnight (**does not drain**), fills from solar to ~82% by 13:00.
  - Discharges 18-21 to ~28%. Almost no grid charge.
- **Shoulder:**
  - **No grid charge** (211 kWh/season, noise).
  - Solar fills to ~82% by 16:00, discharges 17-21 to ~39%.
  - Spends the stored solar overnight down to ~24% by 08:00. Stored solar is worth 8.6¢ all-in
    import avoided vs 4.35¢ export forgone.
- **Winter:**
  - Grid-charges overnight only to the **05-09 need** (SOC 37% → 47% by 04:00), discharges
    05-09 to 20%.
  - Refills midday (solar + ~0.5 kWh/h grid) to **~84% by 16:00**, discharges 17-21 to ~37%.
  - **Never drains overnight.**

**Where today's code structure is a constraint, not a choice:**
1. The **solar-class drain ladder** drains every off-peak night. The optimum never discharges to
   load in off-peak unless the energy came from solar and no grid refill follows. Off-peak
   discharge of grid-bought energy is pure η loss.
2. The **single `peak_buffer_target` of 90** for every window. The optimum fills to 100 in summer
   (with export), ~45-50% for the winter pre-dawn window, ~84% for the winter evening window, and
   0 grid in shoulder.
3. **Self-consumption-only discharge.** The optimum's biggest single gain is battery-to-grid at
   summer peak.
4. **Summer 20-21 kept for the battery.** The optimum spends the battery at 16-20 instead.

## 6. Revised strategy — rules derived from the optimum (final, after R3 split)

Branched by the season of the **target window's hour** (§8). Marginal $ are per year from the rule
replay at η 0.81 (`ec/final.py`, `ec/rules.py`). LOO = the $ lost if this rule is removed from the
final set.

| Rule | Summer | Shoulder | Winter | Alone $/yr | LOO $/yr | Cycles | Keep? |
|---|---|---|---|---|---|---|---|
| **R1** No off-peak drain of energy a grid refill will replace (floor = max(drain floor, SOC) while a refill is scheduled before the next window) | yes | yes | yes | 22.9 | 7.2 | −10 | **Keep** |
| **R2** Need-sized grid fill per window (reserve + 1.2 × forecast window net load, cap 90) | no | yes | yes | 56.1 | 43.0 | −5 | **Keep** |
| **R3a** Summer: fill to 100 before 14:00 every day, then pin reserve at SOC 14-18 so surplus exports (no export test needed) | yes | — | — | **−5.3 (fill only) / −20.0 (fill + 16-18 pin)** | — | +8-9 | **Drop as standalone** (see below) |
| **R3b** Summer: battery-to-grid 16-20 down to reserve + remaining 16-20 need; grid covers 20-21 (gated on B0) | yes | — | — | 94.6 | 92.1 | ~0 | **Keep** |
| **R3a-fill as part of R3b** (fill to 100 every summer day, not just poor days, when R3b is on) | yes | — | — | — | **+19.2** | +18 | **Keep, only together with R3b** |
| **Final set** | see REV 2 F1 | | | | **$158/yr (REV 2, forecast-based)** | 289 → 275 | |
| Final set without R3b (if B0 = no-go) | 3 | 12 | 52 | | **66/yr** | −39 | |

**Why R3a loses on its own (the operator's measurement holds; the dollar estimate doesn't).** The
absorption numbers reproduce from `hourly.csv` on a true-load basis. Battery absorbed (kWh/day)
vs surplus:

| | 14-15 | 15-16 | 16-17 | 17-18 | 18-19 |
|---|---|---|---|---|---|
| Absorbed | 3.76 | 1.90 | 1.12 | 0.45 | 0.20 |
| Surplus | 4.87 | 3.66 | 3.81 | 2.03 | 0.21 |

Two things break the dollar estimate:
1. **Mechanism.** `reserve_soc` is a discharge FLOOR, not a charge ceiling (manual §2.2). Pinning
   reserve at SOC does not stop the battery absorbing surplus. Only a full battery does, so R3a
   is really "grid-fill to 100 before 14:00". RBD (restrict battery discharge) also restricts
   discharge only.
2. **Economics.** The displaced solar exports at 9.32¢ (mid, 5.66 of the 7.43 kWh/day) or
   16.18¢ (peak, 1.77 kWh/day). The replacement grid kWh costs (4.35 + 4.25)/η = 10.6¢. So mid
   hours lose about 1.3¢/kWh and peak hours gain 5.6¢/kWh. The best case is about +$11 − $8 ≈ +$3
   per summer before the pin's side cost. The pin also forces peak import on deficit afternoons
   (load > solar at 16-18), so the replay gives −$20.

The ~$55-60 estimate counted the export credit without the cost of re-buying that energy. Filling
to 100 pays only when the battery then exports at 16.18¢ (R3b): +$19 on top of R3b.

**Wear.** Battery replacement cost and warranty throughput are not verified for this hardware, so
the wear numbers are break-even, not estimates:
- With a wear term, the optimum keeps all summer export at 3¢/kWh (net +$83).
- At 6¢/kWh, export falls to 753 kWh (+$39).
- So R3b pays while wear < ~5-6¢/kWh. Knob `energy_wear_cost_per_kwh` (§11a).

## 6a. Export mechanisms actually exposed (registry + live states, 2026-12-01)

This replaces the "Enphase cannot export from the battery" claim (`energy_battery.py:6432-6434`
docstring, stale).

| Mechanism | Entities | State / notes |
|---|---|---|
| Discharge-To-Grid schedule (cloud, `enphase_ev`) | `switch.battery_wall_iq_battery_hacs_discharge_to_grid_schedule` | off; `start_time` 16:00, `end_time` 19:00, `schedule_enabled: false` (read by me) |
| Restrict-Battery-Discharge schedule (cloud) | `switch.iq_battery_hacs_restrict_battery_discharge_schedule` | off (registry, read by me). Pins discharge on Enphase's clock; does not stop solar charging |
| Schedule editing API (cloud) | `select.iq_battery_hacs_battery_schedule_type` {Charge From Grid, Discharge To Grid, Restrict Battery Discharge}; `number.iq_battery_hacs_battery_schedule_limit`; `switch.iq_battery_hacs_battery_schedule_{monday..sunday}` | In the registry and live. The 5-100 limit range and the save/delete buttons are from the coordinator's read, not re-verified by me |
| Enphase TOU mode = system profile (cloud) | `select.iq_gateway_hacs_system_profile` {Self-Consumption, Savings, Full Backup} | Self-Consumption (live) |
| Enphase-side tariff (cloud) | `number.main_panel_wall_iq_gateway_hacs_import_rate_*` / `export_rate_*` | Per the coordinator's read: `export_rate_peak` = 0.12967, 17:00-20:59. **Does not match PEC** (16.18¢, 16-20 summer). Stale tariff matters if Savings is ever used |
| Local Envoy (`enphase_envoy`) | `select.enpower_482348004678_storage_mode` {backup, self_consumption, savings}; `number.enpower_482348004678_reserve_battery_level`; `switch.enpower_482348004678_charge_from_grid` | Witness; local writes unreliable on 8.3.x (manual §2.6) |

**B0 test order:** (a) DTG schedule first; (b) only if (a) fails.

Option (b) is Savings mode for the 16-20 window only, with URA switching the profile in at 16:00
and back to Self-Consumption at 20:00. Operator: Savings is not used otherwise because it replaces
URA's algorithm. Its risks:
- Cloud write latency at both edges.
- The Enphase tariff mismatch: it would optimise against 12.97¢ 17-21, not PEC.
- **Mode stuck in Savings** after a failed switch-back. That needs a per-tick re-assert, an alert,
  and the existing write-verification ladder.

## 7. External prior art

Sources are as supplied in the operator brief. **I have not read these documents; claims are
attributed, not verified.**

| Prior art | Claim (attributed) | Tested here | Effect on the plan |
|---|---|---|---|
| Receding-horizon MPC (IEEE 8909733, Pecan Street + ToU) | Faster re-solve beats better forecasts | Re-solve every 24 h / 6 h / 1 h: summer 662 / 663 / 660, shoulder 670 / 667 / 666, winter 452 / 453 / 452. **≤ $4/yr.** Caveat: the only forecast in the recorder is `forecast_solar`'s per-hour estimate, so re-solving gains no new information here. A real rolling Solcast/intraday feed is not in history | Not adopted now. The rules plus R2's per-tick need re-evaluation are already a coarse receding horizon |
| Scenario/ensemble MPC (arXiv 2303.10393) | Handles solar uncertainty | Not simulated (no forecast ensembles stored) | Park: needs ensemble data first |
| EMHASS (HA add-on, LP/MILP via CVXPY + HiGHS) | 5-8% daily gain vs rule-based; inverter-stress cost against bang-bang | Our forecast-driven DP (an EMHASS-like optimizer without its tuning) **lost to the current rules in shoulder/winter** and won only in summer | See the adopt / embed / rules comparison below |
| Degradation cost in the objective (NREL REopt FY22; arXiv 2411.00159) | Per-kWh wear term | Implemented (§6 wear). Export survives to ~5-6¢/kWh | Knob `energy_wear_cost_per_kwh` |
| Enphase native "battery export" / TOU or AI-optimisation mode (enphase.com power-control; LPEA co-op guide uses an artificial peak window to force export) | Vendor-native export | Not testable read-only | **Added to B0 as alternative (b)** |

**Adopt EMHASS vs embed an LP vs derived rules:**

| | EMHASS as-is | Small LP/DP inside URA | Derived rules (this plan) |
|---|---|---|---|
| $ ceiling | Optimum, minus forecast error | Same | 63% of the optimum gap (replay) |
| Measured here | Forecast-driven optimizer beat the rules only in summer | Same | Beats current every season |
| Portability | Separate add-on, separate config of tariff and battery | One code base; needs a solver in HA's Python (HiGHS wheel) or a hand DP like `ec/opt.py` (~80 lines, numpy) | No new dependency |
| Testability | Black box to URA's invariants (reserve, inclement, Enphase cloud-write discipline) | Testable, but the invariant surface moves into an objective function (Tier 3 every tune) | Each rule mutation-testable per site (existing discipline) |
| Failure modes | Plans from bad forecasts; a second writer to the battery (conflicts with URA's single writer) | Solver failure → needs a rule fallback anyway | Known; same as today |

**Verdict: derived rules now.** Park an embedded DP as R-OPT. Revival trigger: a rolling
intraday solar forecast is stored for ≥ 1 summer, and an offline replay shows the forecast-driven
DP beating the rules in every season.

## 8. Season boundaries and the DTG schedule hazard

- **Switch nights in the replay:** within ±$0.40, no misbehavior (§X3 in the appendix used the
  bad load series; the boundary logic is unaffected).
- `get_next_high_rate_transition` evaluates each future hour under its own month
  (`energy_tou.py:728-774`). **Build rule: a rule's season branch = season of the target
  window's hour**, never `determine_mode`'s `season` argument (= now, `energy.py:7134`):
  - Nov 30 21:00 → Dec 1 05:00: winter R2 need-fill and R1 preserve.
  - Feb 28 21:00 → Mar 1 17:00: shoulder R2.
  - May 31 → Jun 1 14:00: summer R3b fill-to-100 starts.
  - Sep 30 → Oct 1 17:00: shoulder. R3b must not fill to 100 on Sep 30 night.
- **DTG hazard:** Enphase's cloud schedule (16:00-19:00, read live) runs on Enphase's clock and
  would fire on Oct 1 16:00 (shoulder off-peak) if left armed; it also doesn't cover 19-20.
  R3b turns it ON at summer-peak entry, OFF at exit, and re-asserts OFF on every other tick. An
  alert fires if it is found armed outside summer 16-20. The same hazard applies to an Enphase
  native TOU/export profile (B0 alternative b): **any vendor-side schedule must mirror the PEC
  season table, or URA must own the switching.**

## 9. Falsifiable invariants

- **I-1 (R2):** outside summer, grid charge never exceeds `reserve + margin × forecast window net
  load` for the target window (cap `peak_buffer_target`) on ANY path. Paths: attain, arbitrage
  CHARGE, mid-peak continuation. Exempt: inclement pre-onset precharge, which wins by max().
  Falsify: Dec 1, 05-09 forecast 8 kWh, SOC 20 → charge stops ≈ 37%, not 90.
- **I-2 (R1):** when a grid refill is scheduled before the next window, the off-peak reserve is
  never below `min(soc, target)`.
- **I-3 (R3b):** battery-to-grid is never enabled outside a summer `peak` hour or under an
  inclement hold. It never takes the battery below max(reserve, inclement floor, remaining
  16-20 need). The vendor schedule is never left armed across a non-peak hour. Fail-safe = OFF
  on restart and on cloud-write failure. Fill-to-100 only when the target window is summer.
- **I-4 (season seam):** every branch keys on the target window's season.
- **I-5 (non-regression):** see §11c. No season's grid cost, worst-case night SOC or EV-ready-by time is worse than current.

## 10. Producer / consumer and emission sites

- **Window net-load forecast (R2 producer).** REUSE the EC forecast machinery:
  `FORECAST_PERIOD_MIX_DAYS` 14 (`energy_const.py:253`) and `NET_TOMORROW_MODEL = "v1_solcast"`
  (`:247`; the manual's lines 526-537 say "historical": code wins, doc fix). The builder verifies
  it yields per-window kWh; if not, a NEW helper over `energy_history`, re-priced in plan review.
- **Effective buffer target consumers.** Today every site reads `_peak_buffer_target`:
  - Attain (`_run_attain_branch` `:6008`)
  - Mid-peak continuation (`:7030-7050`)
  - Arbitrage CHARGE/HOLD (`:4772`)
  - Display

  **One season-and-window-aware accessor**; a direct read left behind is Bug Class #53.
  Plan reviewers re-run the enumeration.
- **R1** sits only in the off-peak drain fallback (`:7119-7300`) and the WAIT floor
  (`_arbitrage_wait_floor` `:4752`).
- **R3b:** a new actuator with zero historical fires, plus trip-wires (§8). Every early return in
  `determine_mode` (storm, disconnect, full_hold, degraded) must emit DTG OFF.

## 11. Deliverables (one plan, one Tier 3 build)

### D0 (pre-build gate for D3 only): supervised export test — operator action
Two options; pick by result:
- **(a) DTG switch:** enable `switch.battery_wall_iq_battery_hacs_discharge_to_grid_schedule`
  for ~30 min in a test window.
- **(b) Enphase native:** the vendor's battery-export feature, or its TOU mode with our tariff
  (`number.main_panel_wall_iq_gateway_hacs_export_rate_*` entities exist).

Trade-off for (b): less URA control, and a vendor season table that must mirror PEC.

Record: export kW beyond load, stop-at-reserve, cloud latency, any export cap.
**Go:** ≥ 5 kW beyond load, stops at reserve. **No-go:** D3 dropped; ship D1 + D2 (≈ $50/yr).

### D1: R2 — season/window-aware effective buffer target
- **Verify:** winter Dec-1 fixture stops near the need-based %. July fixture stays 90 (100 with D3).
- **Verify (seam):** Nov 30 21:00 and Feb 28 21:00 fixtures pick the target window's season.
- **Test:** `test_buffer_need_winter_predawn`, `test_buffer_need_winter_evening`,
  `test_buffer_summer_unchanged`, `test_buffer_season_from_target_window_nov30/_feb28`, plus one
  routing test per consumer site.
- **Live:** winter night, attribute `effective_peak_buffer_target` ≈ need; Envoy SOC at 05:00 ≈
  it, not 90.
- **Knobs:**
  - `energy_buffer_need_margin` (rung 3 Number, 1.2, range 1.0-2.0).
  - `energy_buffer_need_enabled` (rung 3 Switch, ON). OFF = today, byte-identical.

### D2: R1 — no drain of energy a grid refill will replace
- **Test:** `test_no_drain_when_refill_scheduled`, `test_drains_when_no_refill`.
- **Live:** winter night, discharge ≈ 0 between 21:00 and attain start.
- **Knob:** `energy_prepeak_preserve_enabled` (rung 3 Switch, ON).

### D3: R3b — summer peak battery-to-grid 16-20, with fill-to-100 (after D0 = go)
- **Mechanism:** DTG schedule (B0 option a) or, only if (a) fails, Savings mode for 16-20 with
  URA switching in and out (option b, §6a). Fill to 100 by 14:00 every summer day only while
  export is enabled (LOO +$19).
- **Verify:** fixture SOC 100 at 16:00 exports to reserve + remaining-need by 20:00.
- **Verify (discriminating):** inclement → never exports. Any non-summer-peak tick → export OFF
  (and profile back to Self-Consumption) even if the last state was ON. Sep 30 night does not
  fill to 100.
- **Test:** `test_dtg_off_outside_summer_peak_every_tick`, `test_dtg_off_sep30_to_oct1`,
  `test_dtg_never_under_inclement_hold`, `test_no_fill100_when_target_window_shoulder`,
  `test_no_fill100_when_export_disabled`.
- **Live:** summer peak shows negative net with battery output > load; 20:00 SOC ≈ floor; the
  armed-schedule / stuck-profile trip-wire is silent.

### Parked
- R3a as a standalone rule: fill to 100 and pin 14-18 without export. Replay −$5 to −$20/summer.
  Revival trigger: a summer mid-peak export rate above the 10.6¢ refill cost.
- R-OPT embedded DP (trigger in §7). Scenario MPC (needs ensembles).
- Shoulder/winter export (optimum gains pennies).

## 11a. Knob adjustments (Numbers-Get-Knobs ladder)

| Knob | Today | Revision | Rung + why |
|---|---|---|---|
| `peak_buffer_target` (`CONF_ENERGY_PEAK_BUFFER_TARGET`, `energy_const.py:1503`; Number `number.py:1485-1547`; live 90) | One target for every window | **Becomes the CAP**, read only through the new season/window accessor. Summer: the cap (100 when export is ON, via `energy_summer_buffer_target`). Shoulder/winter: min(cap, need-based) | Rung 3 kept: the operator tunes it by observation. Per-window values come from the need formula, not new sliders (parsimony) |
| `energy_summer_buffer_target` | — | **NEW**, default 100, range 80-100. Used only while export is ON | Rung 3: export economics and wear posture are operator policy |
| `energy_buffer_need_margin` | — | **NEW**, 1.2, range 1.0-2.0 | Rung 3: forecast-error cushion, tuned from live misses |
| `energy_buffer_need_enabled` | — | **NEW** Switch, ON. OFF = today, byte-identical | Rung 3 kill switch |
| Drain ladder (`DEFAULT_OFFPEAK_DRAIN_*`, `energy_const.py:1459-1471`; live 10/15/20/30/30) | Drains every off-peak night | **Unchanged values.** R1 overrides with max(floor, SOC) only while a grid refill is scheduled | Rung 3 unchanged. Not retired: it still governs nights with no refill (solar refill) |
| `energy_prepeak_preserve_enabled` (R1) | — | **NEW** Switch, ON | Rung 3 kill switch |
| `arbitrage_soc_target` (`CONF_ENERGY_ARBITRAGE_SOC_TARGET`, `energy_const.py:1488`) | Legacy alias of the buffer default (`DEFAULT_PEAK_BUFFER_TARGET = DEFAULT_ARBITRAGE_SOC_TARGET`, `:1499`) | Unchanged; no new reader | — |
| Charge lead time (`DEFAULT_ARBITRAGE_CHARGE_LEAD_TIME_MIN` 360, min 120 / max 720, `:1500-1502`; live 150) | Window start before the boundary | Unchanged. With need-sized fills, charges are smaller and finish earlier inside the same window | Rung 3 unchanged |
| Park floor (`current_park_floor`, `energy_battery.py:2835`; WAIT floor `_arbitrage_wait_floor` `:4752`) | Drain floor while waiting | R1 raises it to SOC while a refill is scheduled. **It must flow to `effective_release_floor` (`:8541`) so EV drain-release fires immediately rather than waiting for a drain that no longer happens** (§11b) | Code, not a knob |
| Inclement floors: partial-hold 50 (`:865`), blind full-hold 60 (`:887`), pre-onset 80 (`:1076`) | Compose by max() | **Unchanged and still win.** Every new floor and target composes under max() with them; R3b is off under any hold | Rung 1/3 unchanged |
| `energy_peak_export_enabled` | — | **NEW** Switch, OFF until B0 | Rung 3 |
| `energy_peak_export_floor` | — | **NEW**, default 10 (= reserve), range 10-60. Replay: floor 20 costs $11/summer, floor 30 costs $21 | Rung 3: the operator's export-vs-readiness dial |
| `energy_wear_cost_per_kwh` | — | **NEW**, ¢, default 0, range 0-20. Export only while 16.18 − refill/η > wear; ~5-6¢ ≈ off | Rung 3: the hardware price is not verified; the operator owns the assumption |
| `reserve_soc` (live 10) | Single | **Keep single at 10** (decision below) | Rung 3 unchanged |

**Should `reserve_soc` float per season? No.** From the sim:
- Winter reserve 20 costs **$7.6/yr** (30: $15.5) and lifts the winter average night-minimum SOC
  23% → 31% (worst 10 → 15%).
- Summer reserve 20 costs **$17.6/yr**.
- Summer 5 *loses* $3 (less buffer for 20-21).

Outage readiness here is already event-driven: the inclement pre-onset floor (80%) and the
partial/full hold floors raise SOC when an outage is actually forecast. A static seasonal reserve
pays every day for an unforecast event. Recommendation: single 10%. If the operator wants more
standing readiness in a season, the cheapest dial is a winter reserve of 20 at ~$8/yr. Don't add a
per-season reserve knob unless asked (parsimony).

**`peak_buffer_target` per season/window?** Yes in effect, but derived, not separate sliders.
Cap 90 (100 in summer with export) plus the need formula per window. Separate per-window sliders
would add four knobs for no measured gain over the formula.

**Wear cost:** one knob, default 0 (operator: dollars first). It becomes the kill dial for
cycle-heavy export.

## 11b. Non-regression across the rest of energy

| Consumer of the battery strategy | Where | Effect of the revision | Check (test / live) |
|---|---|---|---|
| EV drain precedence / charge start (drain-pause release) | `effective_release_floor` (`energy_battery.py:8541`), `current_park_floor` (`:2835`, read `energy.py:6255`) | **Risk:** R1 stops the drain. If release waits for SOC ≤ drain floor, EVs never start. **Fix in D2:** release floor = the R1 floor (current SOC) | `test_ev_release_immediate_when_r1_preserving`. Live: EV plugged at 21:00 on a winter night starts by Latest charge start (default 03:00, manual §2.4a) |
| `evse_paused_by_arbitrage` / force-charge | `sensor.py:10084-10108` | Shorter grid-charge windows (need-sized) → fewer, shorter pauses. Summer peak unchanged (EVs already paused at peak) | Live: winter-night pause minutes ≤ today |
| Grid-import guard during CHARGE | `energy_const.py:1532-1545`; `inclement.py:1208` | Smaller charges → lower import. R3b raises the summer morning fill → same guard applies unchanged | `test_import_guard_still_aborts_fill100` |
| Inclement hold / pre-onset precharge / storm guard | `inclement.py`; storm guard `energy_const.py:1082`, `energy.py:7218` | Floors win by max(); R3b OFF under any hold | `test_dtg_never_under_inclement_hold`, `test_need_target_never_below_inclement_floor` |
| Load shedding | 10 files (`binary_sensor.py:3830`, `sensor.py:14027`, …) | Reads SOC/grid; summer evening SOC is lower after export, so shedding may trigger sooner on a 20-21 import | Read its trigger in build; test at SOC = reserve after 20:00 |
| HVAC pre-cool / pre-heat keyed on TOU | `hvac*.py`, `coordinator.py:6694-6698` | TOU table unchanged; the battery revision changes no TOU signal | Grep confirms no read of buffer/drain in hvac*. **HVAC state-of-play doc not read for this plan** (energy-only change); reviewers confirm |
| Cost/savings sensors, `arbitrage_savings_today` | `sensor.py:10105`, `:12171` | Export credit at peak is a new savings source; accounting must count battery-to-grid kWh at the peak rate | `test_savings_counts_peak_export`. Live: daily savings ≥ replay estimate ± 25% |
| Predicted bill / forecasts | `energy.py` forecast path | Export lowers net cost; forecasts read history, so they self-correct | No change needed; note in README |
| NM energy alerts | EC NM paths | New alerts: DTG/profile armed outside window, stuck Savings | Fire-test each new alert once |
| Write verification / hardware non-compliance | `energy_write_verify.py:1959-2624` | **More reserve writes.** Replay floor changes per day: summer 3.6 → 5.2, winter 2.8 → 4.0, shoulder 1.5 → 1.8, plus 2 DTG writes per summer day. Enphase cloud rate limits are **not verified** | Count `command_trail` writes per day live; alert if > 2× today |
| Outage readiness (night SOC) | — | Worst-case night SOC = reserve (10%) in every season, as today. **Average** night-minimum: summer 19% → 11% (export empties the battery; the grid serves the night), winter 20 → 23%, shoulder 21 → 21% | §9 I-5; summer average drop disclosed, buy-back = summer reserve 20 at $17.6/yr |

## 11c. Non-regression invariant and acceptance

**I-5:** no season's simulated grid cost, worst-case night SOC (outage-readiness floor), or
EV-ready-by time is worse than current.
- Falsify on cost by any season where the revised replay > current replay.
- Falsify on readiness by any night with min SOC < min(today's, reserve).
- Falsify on EV by a plugged-at-21:00 EV starting after Latest charge start.

**Acceptance:**
- **Pre-build (replay):** all three seasons revised ≤ current. Met: summer −114, shoulder −12,
  winter −52. Worst night = reserve in all seasons (same as today).
- **In-suite:**
  - `test_season_cost_not_worse` is a replay regression test over committed fixtures (one week
    per season).
  - `test_ev_release_immediate_when_r1_preserving`.
- **Live, per season at its first occurrence:**
  - (a) daily grid $ within the replay band;
  - (b) no night below reserve;
  - (c) EV session starts ≤ the configured Latest charge start.

A failure on any season is a regression card, not a soak.

## 12. Non-goals
Savings/Full-Backup profile switching by URA outside B0 option (b) (REV 2 F7); local Envoy writes; changing drain-ladder values
(R1 overrides drain only when a grid refill is scheduled); a verified wear $ model.

## 13. Tier
**Tier 3, one build** (`ura-super-builder`):
- A value threaded through many consumers.
- A new cloud actuator.
- Cost-and-safety.

Reviews:
- Before build: two plan reviews (completeness + adversarial build-prediction) + framing G.
- Code: four reviews (A / B / C-mutation / D-completeness) + operator checkpoint before deploy.

D0 gates D3 only.

## 14. Recommendation
Build **D1 + D2 + D3 as one revision**:
- About **$158/yr vs today** (REV 2 F1, forecast-based; η 0.90 $175; range $138-214), split
  summer 104, shoulder 7, winter 47. R2 is winter-only. That closes ~63% of the gap to the
  perfect-foresight optimum, vs 23% for A+B alone.
- **~14 fewer cycles/yr** in the replay (R1/R2 save ~22; summer fill + export adds ~21).
- Without D3 (D0 no-go): about $57/yr.
- R3a (fill and pin without export) is dropped: −$5 to −$20/summer in the replay (§6).

Do not adopt EMHASS or an embedded optimizer now. The measured forecast-driven optimizer lost to
today's rules in two of three seasons. Revisit when intraday forecasts are stored.

Fix in the same cycle:
- The stale docstring (`energy_battery.py:6432-6434`, "no battery-to-grid").
- Manual §2.1 (claims peak export already happens).
- Manual's `NET_TOMORROW_MODEL` line.
- The Envoy-consumption-excludes-battery finding, which feeds the existing coverage-drift card.

---

## Appendix — first-pass evidence (SUPERSEDED: used Envoy `consumption`, which excludes battery-served load; kept for the trail only)

### X1. First-pass simulation method

One-shot, read-only: hourly long-term statistics (`statistics` table, recorder) May 1 → Dec 1
2026 for `sensor.envoy_482543015950_{current_power_production, current_power_consumption,
current_net_power_consumption, current_battery_discharge, battery}`; America/Chicago. Script:
scratchpad `ec/sim.py`. Grid-sourced battery charge per hour = `min(charge_kW, max(net_kW,0))`.

**A:** per night 21:00 → next high-rate start (winter 05, shoulder 17, summer 14). Drain = battery
discharge before the first grid-charge hour; waste X = min(drain, grid charge). Loss =
X·(1/η−1)·rate (energy-only and all-in with delivery).
**B:** summer days 16:00-21:00. B-lite = export SOC still above floor at 21:00 during peak
instead (gain/kWh = $0.1618 − replacement cost). B-max = enter peak at 100%, cover 16-21 net load,
export the rest to a 20% floor; replacement charged at off-peak all-in /η (conservative: much of
the fill is solar that would otherwise export at $0.0435).

### X2. First-pass results

**A — drained-then-rebought (May-Nov history, plus Dec 1)**

| Season | Nights | Nights with grid charge | Waste kWh | $ loss η=.81 energy / all-in | $ loss η=.90 all-in |
|---|---|---|---|---|---|
| Summer | 93 | 50 | 369 | 3.77 / 7.45 | 3.53 |
| Shoulder | 82 | 30 | 202 | 2.06 / 4.07 | 1.93 |
| Winter (Dec 1 only) | 1 | 1 | 13.1 | 0.13 / 0.26 | 0.12 |

Winter projection (every night attains for 05:00; ~13 kWh/night × 90): ~1,170 kWh, **$12-24/winter**,
~29 full cycles avoided. Full-year A ≈ **$20-35**, ~45 cycles/yr. Mechanism (Dec 1): target day
`excellent` → drain to the class floor, but a 05:00 winter mid-peak precedes any solar, so attain
must grid-charge regardless of class. The drain ladder assumes solar refills before the next
high-rate window; in winter that is false. Downside check: shoulder events whose charge came
mid-morning (07-11 h) with solar present are counted only on the grid share, so the "made room
for solar" case is already netted out; preserving instead of draining costs at most a little
solar spill at $0.0435.

**B — summer (Jun-Sep, 110 complete days)**

| Variant | kWh/summer | $ gain η=.81 | $ gain η=.90 | Extra cycles |
|---|---|---|---|---|
| Today (self-consumption) | peak import 58 kWh total; battery export ≤ 86 kWh (upper bound) | — | — | — |
| B-lite, floor 20% | 770 | 43 (refill by grid) – 58 (replaces overnight import) | 51-58 | ~19 (shifted, not added) |
| B-lite, floor 30% | 508 | 28-39 | 34-39 | ~13 |
| B-max, fill to 100, floor 20% | 3,369 | **188** | **223** | ~84 added |

Export power is not binding: 30.72 kW battery, worst case ~32 kWh over 3-4 h. Grid export limit
(interconnect) **not verified** — B0 must read it. Shoulder/winter export at $0.0864 loses money on
grid-sourced energy ($0.0864 < $0.086/η) and is out of scope.

### X3. All-season verification (operator 2026-12-01: "make sure the recommended changes work for all seasons")

**Replay model** (scratchpad `ec/replay.py`, `ec/val.py`, `ec/scen.py`; read-only). Hourly
energy balance, 40 kWh, η split √η on charge and discharge, 15 kW grid-charge rate, reserve 10.
Policy = live knobs (read 2026-12-01): drain ladder 10/15/20/30/30, `peak_buffer_target` 90,
arbitrage ON. Off-peak drains to the class floor of the next high-rate day (max with the following
day, as `_drain_target_for` does). Attain charges to 90% just before the next high-rate start
(`get_next_high_rate_transition` semantics: winter 05:00 and 17:00, shoulder 17:00, summer 14:00).
It fires when the solar-surplus projection is short AND the target day is poor/very_poor, or the
target is the winter 05:00 window. Calibrated: allowing `moderate` too over-charged (914 vs
802 kWh summer). Summer 14-16 holds; every other high-rate hour discharges to reserve. Solar
surplus charges first, then exports.
- **A** = in off-peak, when attain will fire before the next window, floor = max(drain target, SOC).
- **B** = in summer `peak` only, export SOC above max(30%, remaining high-rate net load).
- **B-leak** = the same export ungated, in every high-rate hour of every season.

**Inputs.** May-Nov 2026: the Envoy (482543015950) actual load and solar. Oct 2025-Apr 2026: the
old Envoy (202428004328) has only two USD cost statistics (no kWh, no production), so it can't
drive a replay. Proxy used instead: Emporia `mains_vue_3_total_usage` ×2.2 for load (it meters
only part of the house; monthly Envoy/Vue ratio is 1.8-2.75) and `forecast_solar`
`power_production_now` ×0.8 for solar. That is a forecast, not a measurement: its daily
correlation with actual solar is 0.2-0.7.

**Validation (state the error):**
| Check | Result |
|---|---|
| Envoy inputs, May-Nov, grid $ vs actual (matched hours) | sim $929 vs actual $838: **+10.9%**; monthly −3% to +25% |
| Envoy inputs, hourly SOC MAE vs actual | **25 pp** (the model does not reproduce EV drain, inclement holds, rung ladder) |
| Grid-charge kWh, May-Nov | sim summer 531 / shoulder 509 vs actual 802 / 477 |
| Proxy inputs, Oct-Nov 2026 $ level vs actual | sim $419 vs actual $170: **proxy $ LEVELS UNUSABLE** |
| Proxy vs Envoy inputs, A's *saving*, same Oct-Nov window | $5.87 vs $3.90 (proxy overstates A by ~50%) |

Read the winter numbers below as order-of-magnitude, already biased high by about 1.5x.

**Per season (η 0.81 / 0.90).** Savings are $ per season vs the replay baseline; cycles = battery
discharge kWh / 40.
| Season (months, input) | A $ saved | B $ saved | B-leak $ (ungated) | A+B $ | Cycles: A avoids / B adds | Worst night for A (21→21) |
|---|---|---|---|---|---|---|
| Winter (Dec-Feb, proxy) | 15.6 / 8.0 (÷1.5 ≈ **5-10**) | 0 (gated off) | −2.9 / +6.0 | = A | **~21 avoided** / 0 | none: 0 of ~90 nights worse by >5c |
| Shoulder (Oct-Nov 25 + Mar-Apr 26 proxy; May, Oct-Nov 26 Envoy) | 7.5 / 3.1 | 0 (gated off) | +1.2 / n.a. | = A | ~12 avoided / 0 | 2026-10-01 night **+$0.90**; Apr 2026 month **−$0.92** at η 0.90 |
| Summer (Jun-Sep 26, Envoy) | 8.9 / 4.7 | **76.0 / 84.0** (1,091 kWh exported, $176 gross credit) | +21.7 / +24.6 (exporting at mid-peak as well is far worse than peak-only, because mid-peak exports eat the peak energy) | **77.1 / 84.7** | ~12 avoided / **~27 added** | 2026-08-26 **+$0.91** |
| **Year** | **~32 / 16** (winter deflated: ~22 / 12) | **76-84** | — | ~85-100 | ~45 avoided / ~27 added | — |

**Finding 1: A never loses money in winter.** At night granularity (21:00→21:00), 0 of the winter
nights cost more with A. In summer and shoulder, 9 of 207 nights cost more, summing to $5.1
(η 0.81) or $5.8 (η 0.90), worst $0.91. Those nights cluster on recorder data gaps: SOC
preserved by A carries across a gap and its value is booked outside the window, so most of that
$5 is an attribution artifact.

The one real downside is "less room for solar". It shows as the Apr 2026 proxy month at
η 0.90 (−$0.92): the battery was kept full overnight, then morning solar spilled at $0.0435.
Every season's net is positive. The design response is in D-A1: in non-winter seasons, preserve
only when the attain charge starts before sunrise, or narrow it to winter. The plan keeps a
season gate knob for this.

**Finding 2: B is net-positive only in summer peak, and the leak is wear, not cash.** Gated B
earns $76-84 per summer. Ungated across Oct-Apr it moves about 3,700 kWh (~93 cycles) for a net
of −$2.9 to +$6: worthless energy-wise and pure battery wear. Ungated summer (exporting at
mid-peak too) is *worse* than peak-only, because mid-peak exports eat energy that the peak would
pay more for. So the gate should be `period == peak`, not "any high-rate".

**Finding 3: A and B overlap in summer.** A alone $8.9 + B alone $76.0 = $84.9, but A+B together
= $77.1. Preserving overnight barely changes B's export room (1,095 vs 1,091 kWh). Most of A's
summer saving disappears under B, because B already empties the battery to the floor at peak.
With B on, summer A adds only about $1.

**Finding 4: season boundaries.** Replay deltas on the switch nights (with A minus without):
11-30 −$0.29, 12-01 +$0.05, 02-28 −$0.33, 03-01 $0, 05-31 −$0.07, 06-01 $0, 09-30 +$0.05,
10-01 +$0.37, 11-30 +$0.01. No misbehavior.

Code check: `get_next_high_rate_transition` (`energy_tou.py:732-774`) evaluates each future hour
under its own month's table via `_period_at` → `get_current_period(dt)` (`:728-730`). So:
- Nov 30 21:00 correctly targets Dec 1 05:00 (winter) and A preserves.
- Feb 28 21:00 correctly targets Mar 1 17:00 (shoulder), so there is no pre-dawn attain and A
  does not preserve.

**Real boundary hazard (B, not visible in the replay):** the DTG control is an Enphase **cloud
schedule** (`start_time 16:00`, `end_time 19:00`, read live). Enphase runs it on its own clock,
independent of URA ticks. If URA enables the schedule and leaves it enabled, it fires on Oct 1 at
16:00, which is shoulder **off-peak** ($0.0435): the battery exports at the bottom rate and is
refilled at bottom + delivery. Its window (16-19) also does not match summer peak (16-20). So B
must turn DTG ON at each summer peak entry and OFF at peak exit, and on every non-summer-peak
tick. It must never leave the schedule armed. I-B is tightened accordingly.

