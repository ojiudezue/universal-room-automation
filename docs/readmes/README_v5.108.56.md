# v5.108.56 — Short-cycle count uses a 5-minute cutoff for heating runs

**Card:** HVAC-SHORT-CYCLE-HEAT-MODE-1 (Tier 1), batch HVAC-HEALTH-ANOMALY-1212, plan
`docs/planning/PLANNING_hvac_health_indicators_and_anomaly_metrics.md` D0 + D1.

## What

`HVACCoordinator._on_zone_climate_state_change` (`hvac.py`) now judges a run by the `hvac_action` it
started with:

- a run that started `heating` counts as a short cycle under `SHORT_CYCLE_THRESHOLD_HEAT_S` = 300 s
  (new module constant, `hvac_const.py`);
- every other run keeps `SHORT_CYCLE_THRESHOLD_S` = 600 s, unchanged;
- a heating run that turns into cooling with no idle in between keeps its starting mode, and the reverse.

Still one metric, one daily count per zone; the stored `__short_cycles_today` shape and the existing
baselines are unchanged (operator: keep the baselines). `sensor.ura_hvac_coordinator_hvac_anomaly` gains a
display-only attribute `short_cycles_today_by_mode` (RAM-only, counts since boot after a mid-day restart).
D0 commits the read-only probe `scripts/probes/hvac_health_indicators_probe.py`.

## Why

Since the 12-07 cold front the three 2-stage gas furnaces run low stage in near-fixed 9.4–10.2 min bursts
to hold the heat setpoint (median 9.7–9.8 min on all zones). The 600 s cutoff was chosen from cooling
compressor runs (medians 20–22 min), so every normal furnace burst counted: zone_2 15–16 per day vs a
baseline of ~2, and the HVAC anomaly sensor read `critical` every morning (anomaly_log z 4.9–6.7,
12-08 → 12-10). Runs under 5 min (preset flips, real short runs) were 0–3 per day, the same range as the
cooling baseline. Display/diagnostic metric only: no decision reads it.

## Tests

`quality/tests/test_hvac_short_cycle_producer.py`: 9.8-min heating not counted, 4-min heating counted,
9-min cooling counted, 299/300/301 s heating and 599/600/601 s cooling boundaries, mode switch without
idle (both directions), unavailable gap drops the run, midnight straddle, by-mode reset at every rollover
reset point, constant value. `test_anomaly_coverage_blind_metrics.py`: the real sensor shows the by-mode
attribute. Per-site mutation drills (builder 8, reviewer 2): each turns named tests red.
One Tier-1 review: SHIP, no CRITICAL/HIGH/MEDIUM (`docs/reviews/code-review/hvac_short_cycle_heat_mode_D1_review.md`).

## Live validation — Validated 2026-12-10 (restart 06:50 CST)

| Criterion | Result | Evidence |
|---|---|---|
| New code installed | PASS | Marketplace installed_version v5.108.56; `/config/custom_components/.../hvac.py` contains `SHORT_CYCLE_THRESHOLD_HEAT_S` (3 hits) |
| Coordinator up after restart | PASS | `sensor.ura_hvac_coordinator_hvac_anomaly` = `partial` (in-memory anomalies cleared by the restart; `comfort_deviation_hours` still not_wired until the batch's Tier 2 release), metrics_active_ratio 3/4; house state home_day |
| By-mode attribute present | PASS | `short_cycles_today_by_mode` = `{}` right after boot (RAM-only, counts since boot) |
| No URA errors at boot | PASS | `/api/error_log` since 06:50: no universal_room_automation error/exception lines |
| Heating days count 0–3 per zone, not 10–18 | PASS (checked 2026-12-12) | The 12-11 rollover row (zone_2 = 11) counted pre-restart runs under the old cutoff, so it did not count. The 12-12 00:03 CST rollover, the first full day on the 5-min heating cutoff, wrote no `hvac.short_cycle_rate` row for any zone in `anomaly_log` (a row is written only when the count is anomalous). HA was up across the rollover: other `anomaly_log` rows at 23:31 and 01:03 CST. |
