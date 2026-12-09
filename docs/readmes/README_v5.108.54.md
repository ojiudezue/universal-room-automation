# v5.108.54 — Weather provider staleness measured from last report, not last condition change

**Card:** URA-WEATHER-PROVIDERS-ALL-STALE-1 (Tier 1)

## What

`WeatherProviderManager._check_provider_health` (`domain_coordinators/weather_manager.py`) now measures
provider staleness as time since the provider last **reported**: the most recent of `state.last_reported`
(HA >= 2024.3, read with `getattr` fallback), `state.last_updated` and `state.last_changed`. Before, it used
`state.last_changed` only, which moves only when the condition string changes. The knob is unchanged
(`CONF_WEATHER_STALENESS_MAX_HOURS`, default `DEFAULT_WEATHER_STALENESS_MAX_HOURS = 6`), as are the
tz-naive handling (re-tag UTC), UNAVAILABLE/unknown handling, the apparent-temp soft check, the hourly
path and the election order.

## Why (measured live 2026-12-06)

- `sensor.ura_energy_coordinator_weather_active_provider` = `all_stale` from 22:00 UTC; every entry in
  `provider_health` = `stale`; `weather_apparent_forecast_high` unavailable.
- All three providers (`weather.phalanxmadrone`,
  `weather.madroneweather_tracker_dynamic_weather_madroneweather_tracker`, `weather.madronehaos`) had
  `last_changed` 16:00 UTC (condition `sunny` all day) but `last_updated`/`last_reported` 22:30 UTC (they
  report every 30 min), and `weather.get_forecasts` returned current daily rows (8 and 7 days).
- 16:00 + 6 h = 22:00, the exact flip time. The hourly path already documented this flaw
  (`_hourly_provider_reachable`); the daily path did not avoid it.

## Consumers affected

- `_refresh_all_providers_locked` skipped the daily forecast fetch for STALE providers, so `_cached_forecast`
  went None. As a result `current_apparent_forecast_high()` returned None (dynamic_preset.py, energy.py,
  sensor.py apparent-forecast-high sensors) and `get_today_forecast` returned None.
- `current_storm_condition` excludes STALE providers, so during a steady storm condition held for more
  than 6 h the inclement condition elector (energy_battery.py) saw zero healthy providers.

Not changed: `current_apparent_temp` still reports age from `last_changed` (display age only, outside
this card).

## Acceptance (tests, `quality/tests/test_v47x_weather_manager.py::TestStalenessFromLastReported`)

- `test_condition_unchanged_10h_but_reported_recently_is_healthy`: HEALTHY.
- `test_last_reported_7h_ago_with_6h_limit_is_stale`: STALE.
- `test_last_reported_drives_when_newer_than_last_updated`: HEALTHY.
- `test_missing_last_reported_falls_back_to_last_updated`: older-HA state without `last_reported`.
- `test_storm_condition_counts_steady_storm_provider`: `lightning-rainy` unchanged 10 h, reported recently,
  gives healthy=1, stormy=1.
- `test_daily_refresh_fetches_steady_condition_provider`: forecast fetched, `_cached_forecast` set,
  apparent high 73.0.
- Mutation drill: reverting to `last_changed`-only turns 5 of 6 red (the STALE case stays green, as
  intended).
- Fixture update: `test_ec_stage_c_hourly_outlook.py::_mgr` now ages `last_reported` along with
  `last_changed`/`last_updated` (its `lc_age` means "has not reported for").

## Live (after restart)

- `sensor.ura_energy_coordinator_weather_active_provider` state is a weather entity id, not `all_stale`.
- Its `healthy_count` >= 2.
- `sensor.ura_energy_coordinator_weather_apparent_forecast_high` is numeric.

## Validated 2026-12-06 (restart ~17:00 CST, house state arriving)

| Criterion | Result | Evidence |
|---|---|---|
| Active provider elected (not all_stale) | PASS | `sensor.ura_energy_coordinator_weather_active_provider` = `weather.phalanxmadrone`, failover_reason `previous=none` |
| Healthy providers >= 2 | PASS | healthy_count 3 of 3 (phalanxmadrone healthy; tracker + madronehaos apparent_unavailable = usable, no apparent-temp attribute) |
| Apparent forecast high numeric | PASS | `sensor.ura_energy_coordinator_weather_apparent_forecast_high` = 73.0 (was unavailable) |
| No URA errors | PASS | Core log since restart: 0 ERROR lines from `universal_room_automation`, no WeatherProviderManager warnings |
| Storm-condition elector sees providers in steady weather | In-suite | `test_v47x_weather_manager.py::TestStalenessFromLastReported` (steady `lightning-rainy` for 10 h counted healthy + stormy); not provable live without a storm |

Pre-fix live state for comparison: all_stale since 22:00 UTC (condition `sunny` unchanged since 16:00 UTC, 6 h limit), providers reporting every 30 min.
