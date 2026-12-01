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

## Live validation (prospective)

- `sensor.ura_energy_coordinator_battery_strategy` attrs present: `peak_buffer_target`,
  `peak_buffer_target_operator`, `window_forecast_source`.
- During the 02:00–05:00 off-peak window: `window_forecast_source` = `need` (not `forecast_missing` /
  `forecast_insufficient_history`), effective target well below the 90 cap.
- Overnight 2026-12-01→02: no drain while a refill is scheduled; grid charge (if any) stops at the need-sized
  target, not 91%. Battery SOC at 05:00 ≈ effective target.
- No new ERROR/Traceback from energy modules after restart; reserve writes per night ≤ previous.

## Not in this release (arc remainder)

B0 supervised discharge-to-grid test (operator picks a sunny afternoon), Build 2 R3b summer peak export,
stale docstring/manual fixes, R2 zero-fire trip-wire, RTE re-measure.
