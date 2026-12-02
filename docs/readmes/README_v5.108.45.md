# v5.108.45 — Energy strategy revision, Build 1 (R1 + R2)

Arc: energy strategy revision (charter `docs/planning/ARC_ec_energy_strategy_revision.md`).
Plan: `docs/planning/PLANNING_ec_energy_strategy_revision.md` (Tier 3, approved 2026-12-01).
Card: EC-WINTER-PREPEAK-DRAIN-WASTE-1.

## Why

On 2026-12-01 (first day of the winter TOU table), the battery drained 40% → 20% off-peak overnight, then
bought grid power 20% → 91% between 02:34 and 04:34 to hold for the 05:00–09:00 mid-peak, which used only part
of it. Draining energy a scheduled refill will replace loses round-trip efficiency, and a fixed 90% fill over-buys.

## What changed

- **R1, keep charge for a planned refill.** When a grid refill is scheduled before the next high-rate window,
  the overnight drain stops (per-night latch, persisted across restarts, never raises a floor).
  Switch: `Keep Charge for Planned Refill` (default ON; OFF = previous behaviour).
- **R2, size the winter pre-dawn fill.** For the winter 05:00–09:00 window only, the fill target is
  reserve + margin × forecast window kWh / (√RTE × capacity), bounded below by the drain floor and the
  inclement floor and **never above the operator `peak_buffer_target` cap**. Forecast = 14-day mean of the
  window's net load; fewer than 3 usable days, a stale forecast, or any error → the cap (today's behaviour).
  Switch: `Size Overnight Grid Fill` (default ON). Number: `Overnight Fill Margin` 1.0–2.0, default 1.2.
  3-point dead-band avoids reserve re-writes on hourly refresh.
- **Seam:** every decision read of the buffer target goes through `effective_peak_buffer_target`
  (AST lint `test_raw_peak_buffer_reads_only_in_allowlist`). Status attributes: `peak_buffer_target`
  (effective), `peak_buffer_target_operator`, `window_forecast_source`.
- HVAC pre-heat SOC gate follows the need-sized target only when R2 is sizing; otherwise the legacy 50.

Replay (real recorder data): winter week $29.42 → $24.86; summer and shoulder unchanged.

## Reviews

Tier 3: A SHIP, B SHIP (M1 fixed), C FIX-REQUIRED → test gaps F1–F15 closed, D FIX-REQUIRED (D-HIGH-1 target
above cap) → fixed. Records: `docs/reviews/code-review/v_ec_strategy_b1_{A,B,C,D}.md`. Orchestrator re-mutated
the cap clamp: `test_tick_floor_never_lifts_target_above_cap` RED, restored clean. Full-suite name-diff: one
new failure (test stub gap in `test_solar_follow_amps`), fixed in `dbe521393`.

## Validated 2026-12-02 (first night, 12-01 22:00 → 12-02 05:07 CST)

Sources: `sensor.ura_energy_coordinator_battery_strategy` attributes read 05:07; recorder history of
`sensor.envoy_482543015950_battery`, `_reserve_battery_level`, `_current_net_power_consumption`.

| Criterion | Result | Evidence |
|---|---|---|
| New attrs present | PASS | `peak_buffer_target`=90, `peak_buffer_target_operator`=90, `window_forecast_source`, `prepeak_preserve_floor`=39, `window_net_load_forecast_kwh`=9.02, `_days`=14 |
| Need sized, below cap | PASS | `prepeak_preserve_floor`=39; `last_verified_write_reserve_soc` commanded 39, oracle 39.0, verified 23:25 CST. 39 matches the expected ~38–39. At 05:07 `window_forecast_source`=`cap_window` (inside mid-peak, expected); the 02:00–05:00 attribute value was not recorded, the reserve write of 39 is the proof |
| Drain stops for planned refill (R1) | PASS | SOC 58 at 22:00 drained to 39 by 00:15, then flat to 05:00. It stopped at the need floor, not the 20 drain target |
| No over-buy to 91% | PASS | SOC never rose overnight, so no grid charge into the battery (12-01: 20 → 91 from grid 02:34–04:34). Off-peak load came from grid at ~2.4 kW |
| SOC at 05:00 ≈ effective target | PASS | 38% at 05:01; reserve released 39 → 10 at 05:01; net −0.09 kW in the 05h (battery carrying the peak) |
| No new errors | PASS (indirect) | Strategy sensor live, verified reserve writes `status: ok`. Envoy telemetry gap 23:06–23:37 is an Envoy dropout, not URA |

| Fill covers the 05:00–09:00 mid-peak | PASS (added 12-02 17:30) | SOC 38 → 14 by 09:00, net grid ≈ 0 kW the whole window (two ~1.3 kW 10-min blips at 07:10 and 09:00). Ended 4 points above the 10 reserve, so margin 1.2 sized it with little to spare |

If a colder morning hits reserve before 09:00 with mid-peak grid import, raise `Overnight Fill Margin`. Build 2 adds a
code trip-wire for nights R2 cannot size.

## Not in this release (arc remainder)

B0 supervised discharge-to-grid test (operator picks a sunny afternoon), Build 2 R3b summer peak export,
stale docstring/manual fixes, R2 zero-fire trip-wire, RTE re-measure.
