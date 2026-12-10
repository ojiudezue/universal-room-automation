# v5.108.57 — HVAC health checks and a weather-normalised cooling metric

**Cards:** HVAC-EQUIPMENT-HEALTH-OBSERVABILITY-1, HVAC-ANOMALY-BLIND-1 (Tier 2), batch HVAC-HEALTH-ANOMALY-1212,
plan `docs/planning/PLANNING_hvac_health_indicators_and_anomaly_metrics.md` D0, D2-D8 (deviations: plan §11).

## What

Observe only: no thermostat write, and no decision reads any of it.

- **Anomaly metrics.** `zone_call_frequency` and `comfort_deviation_hours` are no longer declared (their
  `metric_baselines` rows are pruned at boot). New daily per-zone `cooling_wh_per_cdh`: cooling energy (the
  zone's AC load sensor) per cooling degree-hour (base 65 °F, the Carrier outdoor sensor, else the house
  outdoor-temperature sensor), recorded only on days with CDH ≥ 40 and ≥ 22 h of both series, seeded from
  up to 180 days of each install's own long-term statistics. Wh, not kWh, because the detector floors the
  std at 0.1.
- **Health checks H1-H10** (`hvac_health.py`): data offline, unit lockout, furnace not firing, blower stopped,
  airflow restricted (per-system reference captured from the first 5 runs per stage, then frozen), filter
  low (10 %), zone cannot hold temperature, line voltage outside ANSI C84.1 Range B, rapid cycling; H10
  (heating run > 90 min) is a sensor line only. Each problem writes one `anomaly_log` row and one HIGH
  notification per episode (H1 grouped per integration; 6/day cap), persisted across restarts.
- **Entities:** `sensor.ura_hvac_coordinator_hvac_health` (ok/problem; `problems` = stable one-liners,
  `last_raised`; unrecorded `problem_details` (full sentences), `systems`, `coverage`, `references`), switch "HVAC Health Alerts" (default on; off mutes pages only),
  button "Re-baseline HVAC Airflow".
- **D0:** probe gains `section_summer_stats` and `section_fixture`; acceptance fixture
  `quality/tests/fixtures/hvac_health_probe_2026_12.json` (pseudonymised; house ids only as sha256).

## Review fix-up (reviews A/B)

The two event listeners are now callbacks (they ran in the executor). "Continuously ≥ N s" restarts on a
sub-tick flap. H3 is off on heat pumps or unknown equipment (from the ha_carrier heat-source select). The
cooling metric waits one hour past midnight and retries a recent partial day; a fallback outdoor sensor
without statistics reads `no_statistics`. Once-listeners are no longer unsubscribed twice; the D3 task
skips a boot whose baselines failed to load. Details: plan §11 items 9-18.

## Tests

`test_hvac_health.py`, `test_hvac_health_entities.py`, `test_hvac_cooling_kwh_per_cdh.py`,
`test_hvac_health_db_rows.py`, plus re-anchored `test_v465_observability_gap.py`,
`test_anomaly_coverage_ctor_wiring.py`, `test_anomaly_undeclare_dead_metrics.py`,
`test_hvac_short_cycle_producer.py`, `test_runtime_smoke.py`. Fixture replay (INV-QUIET): H1 for all three
systems on 12-08, one notification, nothing else. 82 per-site source mutations plus 21 in the review fix-up, all red.

## Live validation (prospective)

- After restart + 15 min: `sensor.ura_hvac_coordinator_hvac_health` = `ok`; `coverage` shows every check ok
  on 3 systems (H3 `ok` = furnace detected; `equipment_unknown` would mean the heat-source select was not
  read), H5 stages `capturing` until captured; no `hvac.health.*` row in the first hour.
- `sensor.ura_hvac_coordinator_hvac_anomaly` `metrics_silent` = `[]`; no hvac `zone_call_frequency` /
  `comfort_deviation_hours` row in `metric_baselines`.
- `metrics.cooling_wh_per_cdh.scopes`: zone_1/2/3 with n ≈ 95 and means near 69 / 52 / 35; no
  `hvac.cooling_wh_per_cdh` row written by the seed; it stays `ok` in December (CDH < 40).
- Within a day of heating: `references` heat_low near 0.0257 / 0.0173 / 0.0217 psi.
- The switch reads `on`; the button exists.
- Discriminator: a gate failure during a real Carrier outage would show H3/H4/H7 rows in the same minute
  as an H1 row.
