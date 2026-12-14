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

## Live validation — Validated 2026-12-10 (restart 08:27 CST, house home_day)

| Criterion | Result | Evidence |
|---|---|---|
| New code installed | PASS | Marketplace installed v5.108.57; `domain_coordinators/hvac_health.py` present on `/config` |
| Health sensor up, all systems live | PASS | `sensor.ura_hvac_coordinator_hvac_health` = `ok`, `problems` [] ; 3 systems (Entertainment + Master Suite / Upstairs / Back Hallway), 11 entities each, none disabled, `live: yes`, line voltage Range A `inside` |
| H3 furnace check active (not equipment_unknown) | PASS (after first tick) | First read 2 min after boot: H3 `equipment_unknown` on all 3 (heat_source select state not loaded yet at setup); next decision tick 14:30Z re-resolved: H3 `ok` x3. Live selects offer 2 options (`gas heat only`, `system in control`) = furnace + AC |
| Coverage | PASS | H1 H2 H4 H5 H6 H7 H8 H9 `ok`, H10 `display_only`, H5 stages capturing (empty refs, heating season); `cooling_wh_per_cdh` ok on zone_1/2/3 |
| Anomaly sensor no longer partial | PASS | `sensor.ura_hvac_coordinator_hvac_anomaly` partial at boot (metric declared, seed pending) -> `nominal` at 14:30Z once seeded; metrics short_cycle_rate, override_frequency, cooling_wh_per_cdh |
| Orphan baselines pruned | PASS | `metric_baselines` hvac: no `zone_call_frequency` / `comfort_deviation_hours` rows (pre-deploy snapshot had both at house scope) |
| D3 seed | PASS | `cooling_wh_per_cdh` zone_1/2/3: 138 / 143 / 153 samples, mean 67.8 / 47.9 / 27.9 Wh/CDH (180-day window includes shoulder months, so means sit below the summer-only plan figures 68 / 54 / 37 and spread is wider: zone_3 CV ~0.63) |
| No spurious episodes | PASS | 0 `anomaly_log` hvac rows since 14:00Z; no health NM |
| No errors at boot | PASS | `/api/error_log` 08:27-08:31 local: no universal_room_automation / hvac_health error, exception or warning lines |
| Short-cycle by mode (v5.108.56 carry-over) | PENDING | due 2026-12-11 on HVAC-SHORT-CYCLE-HEAT-MODE-1 |

Boot-only transient: H3 `equipment_unknown` and anomaly `partial` for the first ~3 minutes, both cleared on the first tick; documented, not a defect.
