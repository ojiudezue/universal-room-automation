# v5.108.46 — EC strategy revision Build 2: summer peak export (DTG), peak guard, per-home battery RTE

Plan: `docs/planning/PLANNING_ec_energy_strategy_revision.md` (REV 4 = as built). Arc:
`docs/planning/ARC_ec_energy_strategy_revision.md` (G2, G3, C2, C3, C4). Tier 3.
Cards: EC-WINTER-PREPEAK-DRAIN-WASTE-1 (arc parent: winter evening sizing, margin 1.4, trip-wire, switch merge, RTE),
EC-SUMMER-PEAK-EXPORT-ARBITRAGE-1 (R3b summer peak export).

## What changed

1. **R3b summer peak battery-to-grid export (ships OFF).** One `export_planned_today` predicate per decision tick
   (switch ON, DTG entities configured and healthy, a summer peak hour left today, no inclement hold/watch/pre-onset,
   trusted SOC, wear gate). When it holds, the summer off-peak fill opens on every summer day toward
   `min(peak_buffer_target, 100)` (mid-peak continuation never reads it), and inside 16:00-20:00 the ONE DTG reconciler
   arms the Enphase cloud Discharge-To-Grid schedule down to the peak-guard stop level:
   `max(export floor 20, inclement floor, reserve, reserve + remaining need %)`, remaining need % = the remaining
   window's 14-day hourly forecast × margin over the usable battery (√RTE × capacity). The stop is computed once per
   day and held (floors raised in-window still raise it; the limit is rounded up to its step and re-read live); no
   re-arm after SOC reaches it; a restart recomputes from the remaining window. **Margin default 2.0 (operator
   2026-12-02, decided).** Full-summer replay (`AUDIT_ec_export_stop_economics.md`): 2.0 saves $77.18/summer at 5.73 kWh
   peak import, mean 20:00 SOC 34.8 %, 7 of 108 evenings ending ≤ 12 %. Every other tick, every early return, a cycle
   exception, observation mode, HA stop and unload drive it OFF; with Summer Peak Export OFF, URA leaves an operator's
   own DTG arming alone unless URA armed it today. Only today's weekday switch is armed. Trip-wires: schedule found ON outside a summer peak hour (high
   NM, once/day; not on the expected post-window OFF); 3 unconfirmed reconciles incl. timeouts (NM, leg unhealthy for
   the day).
2. **Battery Round-Trip Efficiency** becomes a per-home Number (default 0.85, was a 0.90 constant) read by every
   consumer through one accessor; a monthly measure-and-warn compares it with the Envoy counters (no auto-set).
3. **Overnight Fill Margin default 1.2 → 1.4.** Replay of the R2 producer over energy_history since 2026-06-08 (174 days):
   actual/forecast window load Nov+ p80 1.27, p90 1.36, p95 1.40; at 1.2 a winter morning falls short on ~20-25% of
   days, at 1.4 on ~6%. Short costs 8.64¢ mid-peak vs ~5.1¢ off-peak; leftover ≈ 0-0.8¢/kWh. (Live knob already 1.4.)
4. **R2 shortfall trip-wire:** an R2-sized pre-dawn window where SOC sat at the reserve floor with grid import
   > 0.5 kW → `buffer_need_last_shortfall` attribute + one low NM.

5. **Winter evening fill sized too** (REV 4, reverses D-1): the 17:00-21:00 fill uses the same need formula instead of
   the fixed Max Pre-Peak Fill (e.g. 14 kWh → 64%).
6. **One switch for R1 + R2** ("Smart Battery Fill"), and the "very poor" drain tier retired (very poor nights use the
   Poor value). Both migrate on upgrade and leave no saved state behind.

7. **Savings use the same Battery Efficiency number** (was a fixed 0.90). Savings rows store their dollars and the RTE
   at write time, so past rows do not change. Battery-to-grid export at peak books its own savings row
   (`basis_source` ending `:export`).
9. **Summer fill (operator option A):** on export days the battery fills to 100 from solar regardless of Max Pre-Peak
   Fill; grid charging still stops at Max Pre-Peak Fill.
10. **Export floor and Export safety margin** (default from `PEAK_EXPORT_NEED_MARGIN`, 2.0) are Energy options (collapsed "Advanced (rarely change)" section), no
    entities. Strategy-sensor attributes cut as stale/duplicate: `effective_peak_buffer_target`,
    `prepeak_preserve_enabled`, `battery_rte_*`, and the `very_poor` key in `drain_targets` / `drain_targets_effective`.
8. **Load-shed trip-wire:** one low NM per rolling 7 days if load shedding starts on a day the battery exported.

**Acceptance (REV 6 rubric, operator 2026-12-02; replaces C3's peak-import bound):** at the default margin 2.0 on the
summer replay: season cost not worse than today at 100 % AND at 75 % export credit
(`test_season_cost_not_worse`, `test_summer_cost_not_worse_at_75pct_credit`); evenings ending ≤ 12 % at 20:00 on
≤ 10 % of peak days and worst-day peak import ≤ 3 kWh (`test_summer_evening_reserve_rubric`; the 7-day fixture cannot
express 10 %, so it asserts ≤ 1 of 7: observed 0/7, worst day 0.00 kWh); mean SOC at 20:00 ≥ 30 % is judged on the full summer (below). Peak import kWh is reported only (`test_summer_peak_import_reported`, 0.00 kWh on the week).

**Full-summer authority (108 days, `fixtures/b2_full_summer.json`, margin 2.0; audit REV 6d):** saved $77.18 vs
current at 100 % export credit and $17.06 at 75 % (both pass); worst-day peak import 1.41 kWh (pass, ≤ 3); end-of-peak
SOC (20:00, start of the 20:00 tick) mean **34.8 %** (pass, ≥ 30) with **7** evenings ≤ 12 % (pass, ≤ 10 of 108);
total peak import 5.73 kWh (reported). The earlier 29.4 % / 17 reading was the 20:15 SOC (captured after the 20:00
tick's physics); it is kept as info in the gate's message. The 7-day week tests are a fast smoke (week: mean 32.1 %,
0 evenings at reserve, worst day 0.00 kWh).

11. **Transmission (TCOS) 0.019930 → 0.020688 $/kWh** per the PEC tariff effective 2026-10-01
    (https://mypec.com/wp-content/uploads/tariff/Tariff_and_Business_Rules.pdf), in `PEC_FIXED_CHARGES` and the rate-file
    fallback. A loaded rate file that sets `transmission_per_kwh` still wins (update the live file too).
12. **The export wear gate reads the export rate**, not the import rate, so a credit cut reaches it.

## Reviews (Tier 3)

A local correctness, B integration/state machine, D adversarial completeness, G goal fidelity, C per-site source
mutation: `docs/reviews/code-review/v5.108.46_ec_strategy_b2_{A,B,C,D,G}.md`. A/B/D CRIT/HIGH (DTG flap on its own
write, teardown re-arm race, limit/arm-order leaks) fixed with multi-tick mutation-anchored tests. C: 100 drills, 28
untested sites; 21 closed with drilled tests (43e25d361), 7 LOW deferred (no reachable effect on the PEC default).
Orchestrator re-grep: one DTG writer (`energy_dtg.py:129`); own drills on the stop reserve term, `closed` and the
feature-off hands-off all RED. Full suite 24379 passed, 0 new vs `pre-review-v5.108.46`.

Operator 2026-12-03: "deploy and validate / run the test / if everything passes, turn it on". Summer Peak Export
ships OFF; it is switched ON only after the B0 live DTG test passes (B0 results below, after the run).

## Entities: added / removed / renamed (net vs before the arc)

| Change | Entity | Why |
|---|---|---|
| Added | Switch "Summer Peak Export" (default OFF) | The go/no-go after B0, and the kill switch |
| Added | Number "Battery Efficiency" (0.70-0.98, default 0.85) | Per-home hardware fact the strategy prices with |
| Added | Sensor "Battery Efficiency Measured" (diagnostic) | Monthly measured value + status ok/watch/drifted next to the setting |
| Removed | Switch "Keep Charge for Planned Refill" | Merged into Smart Battery Fill |
| Removed | Number "Off-Peak Drain Very Poor" | Tier retired |
| Renamed | "Size Overnight Grid Fill" → "Smart Battery Fill"; "Overnight Fill Margin" → "Fill Safety Margin"; "Peak Buffer Target" → "Max Pre-Peak Fill" | Labels per style guide; entity_ids unchanged |

Net: +3 −2 = **+1 entity** vs before Build 2. Over the whole arc: Build 1 added 3 (two switches, the margin Number),
Build 2 adds 3 and removes 2 → **+4** vs pre-arc.

Migration checks (live): `switch.*keep_charge_for_planned_refill` and `number.*offpeak_drain_very_poor` absent from the
entity registry; `energy_offpeak_drain_very_poor` absent from the CM entry options; Smart Battery Fill OFF if either old
switch was OFF.

Options flow (Cloud verification section): the DTG schedule entities (switch, limit, schedule type, save button, seven
weekday switches). Unset = R3b inert.

## Live validation (prospective)

| Criterion | Season | How |
|---|---|---|
| **Winter: R3b inert, no DTG writes.** `peak_export_planned` false (`no_summer_peak_today` / `disabled`), `dtg_desired` false; no `switch`/`number`/`button` call to any DTG entity in the log | now | strategy sensor attrs + log grep `DTG` |
| DTG switch stays `off` | now | `switch.battery_wall_iq_battery_hacs_discharge_to_grid_schedule` |
| Number "Battery Efficiency" = 0.85 (or the knob value); after the 15-min startup delay sensor **"Battery Efficiency Measured"** reads a number near 0.80-0.86 with `measured_days` ≥ 20 and a status attr, or unknown if the counters cannot be resolved | now | Battery Efficiency Measured sensor |
| R2 need uses margin 1.4 and RTE 0.85: winter `buffer_need_pct` ≈ 10 + 1.4 × kWh / (0.922 × 40) × 100 | first winter night | attrs |
| Shortfall attr `buffer_need_last_shortfall` null unless a morning ran short; NM only then | each winter morning | attrs / NM |
| Summer (after B0 = go, switch ON): peak shows negative net with battery output > load; 20:00 SOC ≈ stop level; trip-wires silent | first summer | recorder |
| Peak guard (REV 6 rubric, not a kWh cap): summer cost not worse than the prior strategy; evenings at reserve ≤ 10 % of peak days; worst-day peak import ≤ 3 kWh | first summer | recorder / DB |

RTE measurer replay: no offline fixture of the live counters is committed; the method is pinned on a hand-derived
synthetic fixture (`test_measure_rte_hand_derived`, 0.811). The live value is a live-validation criterion above
(audit expectation 0.84-0.87 ex-standby).

## Validated 2026-12-03 (restart 14:45 CST, HA 2026.11.3)

Install: Marketplace refresh + install `v5.108.46` (installed_version read back), config check valid (pre-existing
`fan` warnings only), restart at 14:44 with the house away.

| Criterion | Result | Evidence |
|---|---|---|
| Winter: R3b inert, no DTG writes | PASS | strategy attrs `peak_export_planned`=False, `peak_export_reason`=`disabled`, `dtg_desired`=False; `switch.battery_wall_iq_battery_hacs_discharge_to_grid_schedule` off |
| New entities | PASS | `switch.ura_energy_coordinator_summer_peak_export` off; `number.ura_energy_coordinator_battery_efficiency` 0.85; `switch.ura_energy_coordinator_size_overnight_grid_fill` named "Smart Battery Fill", on; margin Number "Fill Safety Margin" 1.4 |
| Battery Efficiency Measured | PASS | `sensor.ura_energy_coordinator_battery_efficiency_measured` 0.855, status ok, measured_days 29.9 (audit expectation 0.84-0.87) |
| Attribute cull | PASS | `effective_peak_buffer_target`, `prepeak_preserve_enabled`, `battery_rte_*` absent; `drain_targets` has no `very_poor` |
| very_poor Number migration | PASS | no `number.*offpeak_drain_very_poor` in the entity registry |
| R1/R2 switch merge migration | **FAIL** | `switch.ura_energy_coordinator_keep_charge_for_planned_refill` still in the registry (unavailable). Root cause: HA 2026.11 removed `RestoreStateData.last_states`; the migration raised AttributeError (caught) before `async_remove`. Test venv is HA 2026.2, so tests passed. Live outcome otherwise correct (R1 was ON, merged switch ON). Same root breaks the HVAC zone-kWh seed (`__init__.py` ~7339) and the v5.7.1 migration (~1825). Card RESTORE-STATE-HA2026-11-COMPAT-1, hotfix v5.108.47 |
| Margin 1.4 morning (pre-deploy, live knob) | PASS | 12-03: need floor 44, SOC 43 at 05:00, ~20 at 09:00, 05-09 grid import 0.32 kWh |
| B0 live DTG test | PASS on the core questions; one link pending | 12-04 17:05: export beyond load at 13 kW net (battery 16 kW), stopped by the schedule limit (85) with ≤ 1 min latency, arm latency ~3 min, vendor window governs. Self-consumption does NOT continue below the limit while the window is open, so URA's disarm at the stop is load-bearing. Mid-window OFF → resume is tested by v3 on 12-05 17:03. Full table: plan § "B0 results". The harness left the schedule armed (wrong day-switch ids); disabled 12-05 01:20, verified in the cloud |
