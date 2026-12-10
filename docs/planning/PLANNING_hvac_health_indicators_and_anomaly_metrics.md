# PLANNING: HVAC health indicators and anomaly metrics

**Batch:** HVAC-HEALTH-ANOMALY-1212. **Cards:** HVAC-SHORT-CYCLE-HEAT-MODE-1, HVAC-ANOMALY-BLIND-1 (reopened), HVAC-EQUIPMENT-HEALTH-OBSERVABILITY-1 (revived, reframed).
**Author:** ura-planner, 2026-12-10. Plan review `docs/reviews/code-review/plan_review_hvac_health_indicators_and_anomaly_metrics.md` (FIX-PLAN, 4 HIGH / 8 MED / 8 LOW) is folded in; every finding is answered in §9. No version assigned.
**Read-first:** `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` read completely (§0-§12, §10 ledger C1-C39). Nothing below re-asserts a §10 claim. Code-vs-doc contradictions are recorded in §1.4 and in the state-of-play header.

## Operator words (2026-12-10, verbatim)

- On the equipment-health card: *"Maybe reframe 2 as just health indicators and disconnect it from 'wearing out' from resets. That data will tell us when something is wrong, regardless of update speed."*
- On the anomaly card: *"1 is fine except add to that to actually wire up all the right metrics."*
- *"Ok tackle all 3".*

## Decisions already taken (2026-12-10)

| Item | Decision | By |
|---|---|---|
| Carrier diagnostic sensors | ENABLED, all 27: 6 lockouts (all read `off`) + 21 refrigerant / line-voltage sensors (line voltage reads 252 V on all three systems; ODU values go unavailable while the AC is off) | operator, done |
| `zone_call_frequency`, `comfort_deviation_hours` | DROP from the detector; comfort moves to health check H7 | operator |
| Filter alert | YES, at 10 % | operator |
| Short-cycle baselines | KEEP, no reset | operator |
| Short-cycle anomaly sends an NM | NO (health checks page) | default, operator may veto |
| Wire new anomaly metrics from measured shapes (review H-1) | YES: candidate table §3.5, wire what passes | orchestrator default, operator may veto |
| Line-voltage health now, cited fixed limits (review M-6) | YES: H8 | orchestrator default, operator may veto |
| Real-time rapid-cycling and over-long-run checks (review M-7) | YES: H9 pages; H10 is DISPLAY-ONLY (sensor problem line, no NM) until ≥ 10 recorded days with HDH ≥ 600, then a measured limit (re-review R-H2) | orchestrator default, operator may veto |
| v9 Watch tile `normal` vs `nominal` | fixed separately (`461b17c0f`); not in this plan | orchestrator |

## 0. Shape

Everything here is observe-only: no thermostat write, and no decision reads any of it.
- **Short cycles (D1, built separately):** heating runs use a 300 s threshold, cooling keeps 600 s.
- **Anomaly metric set (D2, D3):** keep `short_cycle_rate` and `override_frequency`; drop `zone_call_frequency` and `comfort_deviation_hours`; add one measured, weather-normalised daily metric, `cooling_kwh_per_cdh` per zone, seeded from each install's own long-term statistics. A heating counterpart is parked until heating data exists (D1 already records daily runtime by mode, so it accrues).
- **Health checks (D4-D7):** a small evaluator reads the Carrier telemetry per system and raises "something is wrong now" checks with fixed limits: offline, unit lockout, furnace not firing, blower stopped, airflow restricted (reference captured per system at runtime and frozen), filter low, zone can't hold temperature, line voltage out of range, rapid cycling, run far too long. Each problem writes one `anomaly_log` row and one HIGH NM per episode, persisted across restarts, and shows on one new sensor.

---

## 1. Institutional context verified

### 1.1 Docs and cards read

| Source | Relevance |
|---|---|
| `HVAC_ARCHITECTURE_STATE_OF_PLAY.md` (full) | §2 tick, §4.1 adapter + INV-F lint, §8 knobs, §9.9, header entries 2026-11-06 / 2026-09-29 / 2026-10-20 (unrecorded attrs) |
| `PROPOSAL_hvac_equipment_health_observability.md` | P1 kept and reframed; P2 reset-vs-nudge and P3/P4 out |
| `PLANNING_hvac_w3_energy_aware.md` G0 + M0 | zone→system fixture; ODU false `off` 09-27 23:05-23:28 (zone_1); cadence gate (operator: not a gate) |
| `PLANNING_anomaly_detector_blind_metrics.md` | metric dispositions; `alert_trigger_frequency` variance-0 lesson (applies to comfort) |
| `PLANNING_hvac_short_cycle_producer.md` | 600 s fit to cooling medians |
| Plan review (above) | all findings |
| Cards | the three batch cards; HVAC-COMFORT-DEVIATION-PRODUCER-1 (superseded by H7), ANOMALY-METRIC-DISPOSITION-1 (done), ARRESTER-GATE4-LOW-STAGE-THRESHOLD-1 (parked), HVAC-BASELINE-MAXSAMPLES-1 (parked), DASH-ANOMALY-COVERAGE-BADGE-1 |
| Memory | measure-before-build, config-first, registry-not-names, fire-check, portability-imperative, thin-adapter, no-shadow-mode |

### 1.2 Code surveyed (file:line on develop)

- `hvac.py`: short-cycle producer `_on_zone_climate_state_change` 7900-8019, rollover `_emit_and_reset_short_cycles` 8021, `_record_anomaly_observations` 8216 (`record_observation` sites 8097 / 8266 / 8310), detector ctor 1829-1850, side-key snapshot 2554, `_check_carrier_freshness` 8776 + existing Carrier NMs `carrier_stale_age_only` ~8954 (LOW, once/day), `carrier_reload_ambiguous` ~9059, `carrier_stale_reload` ~9132 (LOW), `carrier_reload_ineffective` ~9179, `_s10_notify` 4488.
- `hvac_const.py` 1412-1493, 1582 (`DEFAULT_HVAC_CARRIER_STALE_MAX_AGE_S` 900), `CONF_HVAC_AC_LOAD_SENSOR` 776.
- `coordinator_diagnostics.py`: `AnomalyDetector` 981, std floor 0.1 (1257), `get_sensor_state` 1314, `record_observation` 1357, `store_event` 1613, orphan prune in `load_baselines` 1660-1753, `clear_active_anomalies_filtered` 1842.
- `anomaly_event.py`: `AnomalySeverity` 46 (`ALERT = 3`), `AnomalyType` 117 (`POINT_IN_TIME`, `REGIME_SHIFT`), payload contract (categorical only; values in `observed_value` / `expected_mean`).
- `room_entities.py` 118-123: persisted page latch in an HA `Store` (restart-storm precedent).
- `sensor.py` 17918 `URARecentAnomaliesSensor` (counts all `anomaly_log` rows); 13780 `sensor.ura_hvac_carrier_freshness`.
- `hvac_strategy.py` `freshness_row` 421 / 793.
- ha_carrier 3.3.2 (Samba): `sensor.py` 180-330, `binary_sensor.py` 232-296.
- Tests that pin today's metric membership (review M-1): `test_v465_observability_gap.py` 107-137, 156-185, 834; `test_anomaly_coverage_ctor_wiring.py` 94, 137; `test_hvac_short_cycle_producer.py` 395-396, 884.

### 1.3 REUSE-or-BUILD

Greps: `hvac_health|HVAC_HEALTH|COMFORT_DEVIATION|equipment_health|cdh|degree_hour` over `const.py sensor.py binary_sensor.py switch.py number.py button.py config_flow.py domain_coordinators/*.py` → only the `comfort_deviation_hours` declarations; `odu_status|idu_status|static_pressure|filter_remaining|line_voltage` → no URA reader.

| Piece | Verdict | Where |
|---|---|---|
| Short-cycle producer + side-key | REUSE (D1) | `hvac.py:7900`, `:2554` |
| Metric undeclare + orphan prune | REUSE (2026-11-06 pattern) | `load_baselines` |
| Per-zone AC load sensor for kWh | REUSE `CONF_HVAC_AC_LOAD_SENSOR` (already configured per zone) | `hvac_const.py:776` |
| Daily energy and outdoor temperature | REUSE recorder long-term statistics read in the executor, pattern `energy_rte_measure.py:242-250`; HVAC-side executor precedent `hvac_override.py:1889` | HA recorder |
| Anomaly row | REUSE `AnomalyEvent` + `store_event` | `anomaly_event.py`, `coordinator_diagnostics.py:1613` |
| NM | REUSE `nm.async_notify` in the `_s10_notify` shape | `hvac.py:4488` |
| Persisted latch / episodes / references | REUSE the `room_entities` HA `Store` pattern | `room_entities.py:118-123` |
| Carrier entity resolution | NEW adapter read verb `health_entities` (INV-F: must live in `hvac_strategy.py`) | — |
| Health evaluator | NEW `domain_coordinators/hvac_health.py` | — |
| Health sensor, NM kill switch, re-baseline button | NEW entities | `sensor.py`, `switch.py`, `button.py` |
| Climate staleness | REUSE `_carrier_freshness_snapshot` as an input gate only; its NMs stay as they are (M-8) | `hvac.py:8776` |
| SafetyCoordinator as home | REJECTED: life-safety hazards, z-score metric | — |
| ODU-stage short-cycle source | NOT REUSED (parked: overlaps hvac_action) | ARRESTER-GATE4-LOW-STAGE-THRESHOLD-1 |

### 1.4 Code-vs-doc contradictions (state-of-play updated)

1. `ha_carrier` is **3.3.2**, not v2.28.4. `*_odu_status` / `*_idu_status` have no attributes; refrigerant and line-voltage values are separate sensors (created disabled; the operator enabled them 2026-12-10), plus indoor/outdoor unit lockout binary sensors. No URA code read the old attributes. (Header line added in `a1f847497`.)
2. State-of-play §9.9 says zone_1 `hvac_action` is useless ("cooling on every row", 2026-09-26). On 3.3.2 it is not: zone_1 heating runs agree with the IDU (p50 9.8 vs 10.0 min), and zone_1 cooling runs p50 26.8 min. §9.9's claim is scoped to 09-26 in this commit. D1, H3, H9 and H10 rely on `hvac_action`.
3. The Carrier `*_gas_energy_*` statistics jump on 2026-12-05 (one-day deltas of 1538-2685 units, then 4-57), matching the ha_carrier upgrade. Gas history is not usable for baselines.

---

## 2. Measurements (read-only, 2026-12-10)

Method: `ssh ha "python3 -"` against `home-assistant_v2.db?mode=ro` (states 2026-12-03 10:12 → 12-10; long-term statistics from 2025-03 for the Carrier and SPAN sensors) and the URA DB `?mode=ro`; live states by REST GET. No writes. D0 commits the probe so the numbers can be re-derived.

**Zone → system (registry, one device per system, unique_id `<serial>_<suffix>`):** zone_1 → "Office B"; zone_2 → upstairs; zone_3 → backhallway. Entity_id slugs differ per system, so only a registry resolver works.

### 2.1 Run lengths (climate `hvac_action`, 7 days)

| zone | cooling n / p50 / under 10 min | heating n / p10 / p50 / p90 | heating under 5 / 7 / 10 min |
|---|---|---|---|
| zone_1 | 37 / 26.8 / 6 | 18 / 8.0 / 9.8 / 10.2 | 2 / 2 / 15 |
| zone_2 | 35 / 26.0 / 4 | 59 / 6.4 / 9.8 / 10.1 | 5 / 8 / 51 |
| zone_3 | 7 / 44.9 / 0 | 30 / 9.6 / 9.8 / 10.5 | 0 / 1 / 25 |

Daily runs and hours by mode, with heating and cooling degree-hours (base 65 °F, Carrier outdoor temperature):

| zone | day: heat runs / h, cool runs / h, HDH, CDH |
|---|---|
| zone_1 | 12-03 0/0, 9/2.5, 12, 80 · 12-05 0/0, 20/13.6, 0, 224 · 12-08 10/1.8, 0/0, 354, 0 · 12-09 6/1.0, 0/0, 296, 0 |
| zone_2 | 12-04 0/0, 10/4.5, 58, 82 · 12-05 0/0, 16/9.4, 0, 224 · 12-07 12/1.8, 345 · 12-08 20/3.6, 354 · 12-09 16/2.3, 296 · 12-10 11/1.7, 111 |
| zone_3 | 12-05 cool 7/4.9, CDH 224 · 12-08 heat 18/2.9, HDH 354 · 12-09 heat 10/2.0, HDH 296 |

### 2.2 Fire check

| Producer | Fires |
|---|---|
| `hvac.short_cycle_rate` rows | 18 since 09-30 (12-08/09/10 are the furnace pattern; Oct/Nov rows cannot be split by mode: states keep 7 days) |
| `hvac.override_frequency` rows | 4 in 90 days |
| `zone_call_frequency` | 0 rows (suppressed); baseline n 26,580, mean 0.69, std 0.93 |
| `comfort_deviation_hours` | never (no producer) |
| `short_cycle_rate` baselines | n 87/zone, mean 1.60 / 2.13 / 1.98, variance 4.6 / 8.8 / 8.8 |
| Carrier telemetry consumers in URA | none |
| HVAC anomaly → NM | never (no path) |

### 2.3 Health signals, 7 days (per system per stage)

**Static pressure, psi (p50 / p95 / max; 1 psi = 27.68 in WC):**

| stage | zone_1 | zone_2 | zone_3 |
|---|---|---|---|
| heat low | .0246 / .0257 / .0260 (n 151) | .0170 / .0173 / .0195 (n 262) | .0213 / .0217 / .0220 (n 323) |
| heat high | .0300 / .0336 / .0340 (n 2) | — | — |
| cool 1 | .0098 / .0101 / .0170 (n 463) | .0090 / .0098 / .0195 (n 201) | .0065 / .0069 / .0105 (n 105) |
| cool 2 | .0163 / .0166 / .0307 (n 41) | .0112 / .0137 / .0159 (n 47) | .0101 / .0105 / .0105 (n 10) |
| cool 3/4/5 | — | p50 .017 / .018 / .0242 (n 11/16/52) | — |

Single-sample maxima on cool 1 reach 1.7-2.0 × p95 (stage-transition spikes). Static update gap p50 1.0 min, p95 37 min, p99 226 min.

**Blower rpm** (gap p50 0.44, p95 2.6, p99 54 min): running p5 heat low 923 / 836 / 910, cool 1 459 / 555 / 475; higher stages up to ~1030. 0-23 rpm samples sit at stage edges.

**IDU status** changes only on stage edges (gap p50 10 min, p95 423 min); recorder rows carry `last_reported_ts` (2,896 of 2,904 blower rows; 134 of 136 IDU rows), so freshness is judged from `last_reported`, not from state changes.

**Airflow CFM** is the commanded target (flat 825 / 1142 on heat low) and reads 0 on many cool-1 samples: not a fault signal.

**Heat call while IDU `off`:** 0.0 min on all zones. Cool call while ODU `off`: 16.2 / 16.3 / 1.1 min (edge order + known ODU false-off), so no cooling counterpart.

**Online:** not-`on` episodes hit all three systems at the same instants: 12-04 10:41 (2-32 min); 12-08 14:15-22:02 (offline 21-136 min, `unavailable` 298 min, offline 21-59 min). `updated_all_data_at` change gap p50 66, p95 120 min.

**Filter:** zone_1 100→80 (changed since 09-29), zone_2 90→80, zone_3 80→70.

**Line voltage (live 12-10, freshly enabled):** 252 V on all three systems.

### 2.4 Summer temperatures (long-term statistics, hourly mean, 2026-06-01 → 09-15, 2,565 h per zone)

| zone | hours ≥ 79 °F | hours ≥ 80 °F | episodes ≥ 79 (n; longest) | hourly fall when ≥ 78 °F, p10 / p50 / p90 |
|---|---|---|---|---|
| zone_1 | 331 | 209 | 40; 157 h | 0.03 / 0.62 / 2.0 °F |
| zone_2 | 526 | 313 | 57; 130 h | 0.03 / 0.44 / 1.35 °F |
| zone_3 | 715 | 243 | 151; 132 h | 0.04 / 0.39 / 1.08 °F |

Most of those hours are Away (live Away 68-80) holding legitimately. A Home recovery from 80 to 79 (Home high 76 + 3) takes 2-3 h at the median fall rate: a fixed "60 min outside the band" rule pages on ordinary summer recoveries (review H-2 confirmed). Setpoints are not in long-term statistics, so a summer replay of H7 with real presets is impossible; H7 ships with the band-change and recovery rules below.

### 2.6 Live `last_reported` refresh (re-review R-L1; REST reads 12:32:20 and 12:47:47 UTC, 2026-12-10)

All 6 lockouts, all 3 IDU status, 3 blower and 3 static-pressure entities: `last_reported` equals `last_changed` in both reads. Twelve of fifteen still read 12:20:12 (the integration reload after the operator enabled the sensors) 27 min later. The three upstairs entities that moved (IDU 12:44:07, blower and static 12:45:40) moved because their value changed. **ha_carrier 3.3.2 writes these entities only when the value changes, so `last_reported` is NOT a liveness signal.** A per-entity "reported within 900 s" rule would make every idle lockout and IDU read stale, and H2/H3 would never raise (a silent producer).

Freshness is therefore judged per SYSTEM, not per entity: the system is live when `online` = `on` AND its `updated_websocket_at` timestamp sensor (D4 suffix `websocket_last_updated`, resolved like the others; recorder change gap p50 0.05 min, p95 0.15 min, §2.3) is no older than `HVAC_HEALTH_SYSTEM_FRESH_S` 300. While the system is live, an unchanged entity value is current. H2, H3 and H5 use that rule. H4 additionally requires the blower reading to be newer than the stage start (a value change after the stage began), because a pre-start `0` is unchanged by definition.

### 2.4b Summer temperature change while the unit RUNS (re-review R-H1)

Same window; an hour counts as "running" when its SPAN AC load hourly mean is ≥ 1.0 kW. Fall = T(h) − T(h+1), so negative means warming.

| zone | T ≥ 79 °F running hours: n / fall p10 / p50 / share ≤ 0.1 °F | T ≥ 80 °F: n / p10 / share ≤ 0.1 | T ≥ 81 °F: n / min fall |
|---|---|---|---|
| zone_1 | 102 / −0.21 / 0.10 / 51 % | 60 / −0.16 / 65 % | 5 / 0.62 |
| zone_2 | 150 / −0.09 / 0.21 / 45 % | 64 / 0.00 / 67 % | 0 / — |
| zone_3 | 153 / −0.41 / 0.33 / 38 % | 34 / 0.00 / 44 % | 1 / 1.82 |

Reading: at 79-80 °F a running unit is flat about half the time. Most of those hours are Away holds at the 80 °F Away high (inside the Away band; H7 skips Away), but presets are not in long-term statistics, so some may be Home hours at capacity. Above 81 °F every running hour (n 6) fell by ≥ 0.62 °F. H7 therefore uses margin 4 °F (Home high 76 → fires only above 80) and the flat-or-worsening signature (≤ 0.1 °F/h with the unit running the whole hour). The quiet test uses the measured 0.62 °F/h.

### 2.5 Candidate daily metrics: weather dependence (summer, SPAN AC load long-term statistics, 96 days with ≥ 22 h of data)

| zone | daily AC kWh mean / std / CV | corr(kWh, CDH) | kWh per CDH (days CDH ≥ 40) mean / std / CV | per-CDH days with abs z > 3 / > 2 |
|---|---|---|---|---|
| zone_1 | 35.5 / 9.7 / 0.27 | 0.61 | 0.068 / 0.015 / 0.22 | 1 / 6 |
| zone_2 | 28.3 / 9.5 / 0.34 | 0.57 | 0.054 / 0.016 / 0.29 | 1 / 4 |
| zone_3 | 19.6 / 9.7 / 0.49 | 0.60 | 0.037 / 0.016 / 0.42 | 0 / 4 |

Normalising by CDH lowers the spread (CV 0.27→0.22, 0.34→0.29, 0.49→0.42) and keeps abs z > 3 at 0-1 day in 96, so it does not false-fire on hot days.

---

## 3. Producer and consumer checks

### 3.1 `short_cycle_rate`
Producer: D1. Dependency `hvac_action` healthy on 3.3.2 (§1.4.2). Consumers: detector (row + sensor). No decision, no NM (operator default). An AC nudge (S5) can end a cooling run and is counted (pre-existing, §8).

### 3.2 `override_frequency`
Per-tick delta of `override_count_today`, house scope; 4 fires / 90 days. Keep.

### 3.3 `zone_call_frequency`, `comfort_deviation_hours`
Dropped (operator). `zone_call_frequency` is degenerate, never persisted, no consumer. `comfort_deviation_hours` is near-always 0 (daily max 0.39 h at 2 °F); with the 0.1 std floor the first bad day scores CRITICAL. Replaced by H7.

### 3.4 Health values
Producer: Carrier entities resolved per system through the adapter (registry), recorded on state events into per-entity rings with `last_reported`. Consumers: `sensor.ura_hvac_coordinator_hvac_health` (display), `anomaly_log` rows `hvac.health.<id>` (record; also counted by `URARecentAnomaliesSensor`, `sensor.py:17918`, which will now include health rows; intended), HIGH NM (the operator). No decision reads them.

### 3.5 Candidate anomaly metrics (review H-1)

| Candidate | Data | Shape | Verdict |
|---|---|---|---|
| `cooling_kwh_per_cdh`, per zone, daily, only on days CDH ≥ 40 | AC load sensor + system outdoor temperature, long-term statistics, 96 summer days | CV 0.22-0.42; abs z > 3 on 0-1 day in 96 | **ADD (D3).** Catches a unit working harder than the weather explains (low charge, dirty coil, duct leak) |
| `heating_runtime_per_hdh`, per zone, daily | `hvac_action` runtime; only 3 heating days exist; gas unusable (§1.4.3) | unmeasurable (zone_2: 1.8 / 3.6 / 2.3 h at 345 / 354 / 296 HDH) | **PARK.** D1 records daily runtime by mode on the zone status, so recorder history accrues. Trigger: ≥ 21 days with HDH ≥ 100; re-run D0 and wire if CV ≤ 0.4 and abs z > 3 on ≤ 1 day in 21 |
| Daily runtime hours, raw | same | weather-dominated (corr 0.6 with CDH) | DROP (the normalised form covers it) |
| Daily cycle count, all runs | 7 days | tracks HDH (zone_2 12-20 runs at 296-354 HDH); overlaps runtime and short cycles | DROP |
| Gas per HDH | Carrier gas statistics | unit jump 12-05, 1-day lag | DROP |
| `zone_call_frequency` | — | degenerate | DROP (operator) |
| `comfort_deviation_hours` | — | mostly zero | DROP → H7 (operator) |
| `short_cycle_rate`, `override_frequency` | — | well-shaped | KEEP |

---

## 4. Falsifiable invariants

- **INV-OBS:** no thermostat write, S1..S13 decision, or value an existing decision reads changes. Falsify: a new `climate`/`select`/`button`/`number` service call in `hvac*.py` (funnel-completeness lint), or a reader of any new value outside `sensor.py`, the NM call and `store_event`.
- **INV-SC:** a heating run ≥ 300 s never counts as a short cycle; cooling < 600 s and heating < 300 s still count.
- **INV-QUIET:** replaying the D0 fixture (12-03 → 12-10, `online` + `updated_websocket_at` + stage + static + blower + climate) yields exactly one episode, H1 on 12-08 (all three systems, one NM), and nothing else. H5 runs against references captured from the first qualifying runs of that same fixture.
- **INV-GATE:** H2-H10 never raise from an `unavailable`/`unknown` input, from a reading older than its freshness limit, or while H1 holds for that system.
- **INV-RESTART:** a condition that raised before a restart and still holds after it produces no second NM and no second row; the daily NM count survives a restart.
- **INV-PORT:** the evaluator, the reference table and the tests contain no registry id, serial or entity_id of this house except inside the D0 acceptance fixture.

---

## 5. Deliverables

### D0: Commit the probe and the acceptance fixture
`scripts/probes/hvac_health_indicators_probe.py` (read-only, `mode=ro`, stdout only) reproducing §2.1-§2.5, and `quality/tests/fixtures/hvac_health_probe_2026_12.json`: per-system series with `last_updated_ts` and `last_reported_ts` for `online`, ODU/IDU status, static pressure, blower rpm, filter, climate (`hvac_action`, `current_temperature`, setpoints, preset, mode). This is this house's acceptance fixture only; no runtime code reads it.

**Acceptance criteria**
- **Verify:** the probe reprints the §2.3 static p95 table within ±0.0005 psi and the §2.5 table within ±0.005 kWh/CDH for the same windows.
- **Verify:** the script contains no `INSERT`/`UPDATE`/`DELETE`/`mode=rw`.
- **Live:** n/a.

### D1: Short-cycle threshold by mode (Tier 1; being built separately, unchanged)
In `_on_zone_climate_state_change`, stamp the starting action with `on_since` (`_short_cycle_on_since[zone] = (ts, action)`) and compare with `SHORT_CYCLE_THRESHOLD_HEAT_S` (300) for `heating`, `SHORT_CYCLE_THRESHOLD_S` (600) for `cooling`. One metric, one count per zone per day. The INFO line gains `mode=`. Display attribute `short_cycles_today_by_mode`. Update the state-of-play header in the same commit.

One metric, not per-mode baselines: at 300 s a heating day gives 0-3 counts (§2.1), the cooling baseline's range. Per-mode metrics `short_cycle_rate_heat` / `_cool` are parked; trigger: after one heating season, ≥ 3 ADVISORY+ rows on days with no URA preset flip or nudge in the zone.

Builder notes from the plan review (no scope change): `test_hvac_short_cycle_producer.py:884` seeds a bare datetime and needs the tuple form (L-1). `short_cycles_today_by_mode` is RAM-only while the total is persisted; persist it in the same `__short_cycles_today` side-key, or document the gap in the README (L-1). The same zone status attribute also carries `runtime_today_by_mode` (hours), which §3.5 needs to accrue heating history.

**Acceptance criteria**
- **Verify:** 9.8-min heating run not counted; 4-min heating run counted; 9-min cooling run counted; heat→cool without idle judged by the start action.
- **Test:** `test_hvac_short_cycle_producer.py::test_heating_run_under_10min_not_counted_above_5min`, `::test_heating_run_under_5min_counted`, `::test_cooling_threshold_unchanged`, `::test_mode_switch_without_idle_uses_start_action`; mutation: heat constant → cool constant turns the first test red.
- **Live:** the day after deploy, no `hvac.short_cycle_rate` row for a zone whose IDU runs were all ≥ 300 s. Under the old threshold the same days write rows at z > 4.

### D2: Drop two metrics
`HVAC_METRICS = ["short_cycle_rate", "override_frequency", "cooling_kwh_per_cdh"]` (the third from D3). Remove the `zone_call_frequency` block (`hvac.py:8255-8274`). `HVAC_SUPPRESSED_FROM_PERSISTENCE` and `HVAC_UNWIRED_METRICS` become empty frozensets (security precedent). The orphan prune removes the two `metric_baselines` rows at the next boot. Comments record each disposition.

**Tests that change (review M-1). Each is re-anchored on the new disposition; none is weakened:**

| Test | Today | Change |
|---|---|---|
| `test_v465_observability_gap.py:107-137` | asserts `zone_call_frequency` is suppressed | rewrite: asserts it is NOT in `HVAC_METRICS` and has no `record_observation` site (AST) |
| `test_v465_observability_gap.py:156-185` | asserts `comfort_deviation_hours` is suppressed | same rewrite for `comfort_deviation_hours` |
| `test_v465_observability_gap.py:834` `test_every_metric_is_wired_or_suppressed` | parametric | unchanged logic; must pass with empty sets and must FAIL if a declared metric has no producer (add a negative case) |
| `test_anomaly_coverage_ctor_wiring.py:94`, `:137` | `HVAC_UNWIRED_METRICS == frozenset({"comfort_deviation_hours"})` | `== frozenset()`, plus a test that the ctor still passes the (empty) set |
| `test_hvac_short_cycle_producer.py:395-396` | regex parses `frozenset\(\{...\}\)` | parse the constant by import, not regex; assert `short_cycle_rate` not suppressed |

**Acceptance criteria**
- **Verify:** detector coverage 3/3 once D3 is seeded; the sensor never reads `partial` because of a declared-unwired metric.
- **Test:** the table above, plus `test_anomaly_undeclare_dead_metrics.py::test_hvac_zone_call_and_comfort_rows_pruned` (real `load_baselines`, real DB).
- **Live:** `sensor.ura_hvac_coordinator_hvac_anomaly` `metrics_silent` = `[]`; no hvac `zone_call_frequency` / `comfort_deviation_hours` row in `metric_baselines` after restart. A failed prune leaves the rows.

### D3: New metric `cooling_kwh_per_cdh`
- **Where it runs (re-review R-M1):** NOT inside the decision tick. The statistics read and the seed run as ONE tracked background task (`self._track_task`), started only after `EVENT_HOMEASSISTANT_STARTED` (or at once if HA is already running), cancelled at teardown. REUSE the read pattern of `energy_rte_measure.py:242-250` (`get_instance(hass).async_add_executor_job(statistics_during_period, hass, start, end, ids, "hour", units, types)`); `hvac_override.py:1889` is the HVAC-side executor-read precedent. The decision-tick hinge (`_emit_and_reset_short_cycles`, generalised to `_emit_daily_hvac_metrics`) only schedules the task for the day it is rolling; the task records the result under a per-scope `last_recorded_day` (persisted in the same `__short_cycles_today` side-key), so a day is recorded at most once whatever the timing.
- **Producer:** for each zone with a configured `CONF_HVAC_AC_LOAD_SENSOR` and a resolved system outdoor-temperature entity (D4 `health_entities`), read the day's hourly statistics with `units={"temperature": "°F", "power": "kW", "energy": "kWh"}` (re-review R-M2a; no hand conversion, so a °C install works). Branch on the load sensor's statistic metadata (R-M2b; the selector accepts power and energy, `config_flow.py:11563-11568`): power → kWh = Σ hourly `mean` (kW × 1 h); energy → kWh = the day's change in hourly `sum`; anything else → the zone's coverage reason `load_sensor_unsupported`. CDH = Σ max(0, hourly mean °F − `HVAC_CDH_BASE_F` 65). Record `kwh / cdh` at scope = zone only when CDH ≥ `HVAC_CDH_MIN_DAY` 40 and both series have ≥ `HVAC_DAILY_STATS_MIN_HOURS` 22 hours.
- **Seed (portable, re-review R-M4):** when a zone scope has n = 0, the same task reads up to `HVAC_CDH_SEED_DAYS` 180 days ending at the last day already emitted by the hinge (tracker date − 1, so the pending day is never in both the seed and the hinge) and feeds qualifying days through a BASELINE-ONLY path: a new `AnomalyDetector.seed_observation(metric, scope, value)` that updates the Welford baseline and `last_updated` and does NOT z-score, append an active anomaly, increment `_anomalies_today`, or write a row. `last_recorded_day` is set to the seed's last day. This house gets n ≈ 96; a new install starts from its own history.
- **Declared only when it can be fed (re-review R-M5):** `HVAC_METRICS` stays the module constant of always-declared metrics (`short_cycle_rate`, `override_frequency`); the detector constructor list is `HVAC_METRICS + ["cooling_kwh_per_cdh"]` only when at least one zone has both a supported load sensor and a resolved outdoor temperature at setup (re-evaluated on reload; an ecobee or no-load-sensor install never declares it, so it never reads `partial` for it). Per-zone gaps (`no_load_sensor`, `no_outdoor_temperature`, `load_sensor_unsupported`) show on the health sensor `coverage`; a non-qualifying zone beside a qualifying one is fine (best scope `ok`).
- Minimum samples `HVAC_CDH_MIN_SAMPLES` 14 (per-metric override).

**Acceptance criteria**
- **Verify:** seeding from the D0 fixture's statistics gives per-zone mean/std within ±5 % of §2.5.
- **Verify:** a day with CDH 30 records nothing; a day with 20 h of statistics records nothing; a W and a kW load sensor give the same value (via `units=`).
- **Test:** `test_hvac_cooling_kwh_per_cdh.py::test_seed_does_not_count_anomalies_today`, `::test_seed_window_excludes_pending_day`, `::test_energy_class_load_sensor`, `::test_celsius_install_same_value`, `::test_not_declared_without_qualifying_zone`, `::test_stats_read_not_under_decision_lock`, `::test_task_cancelled_at_teardown`, `::test_seed_matches_fixture`, `::test_low_cdh_day_skipped`, `::test_partial_day_skipped`, `::test_restart_mid_day_no_double_emit`, `::test_zone_without_load_sensor_reports_reason`; mutation: drop the CDH division → `test_seed_matches_fixture` fails.
- **Live:** after restart, `metrics.cooling_kwh_per_cdh.scopes` shows zone_1/2/3 with n ≈ 96 and means near 0.068 / 0.054 / 0.037; no `hvac.cooling_kwh_per_cdh` row is written during the seed. In December no new observation lands (CDH < 40), and the metric stays `ok` (not blind).

### D4: Adapter read verb `health_entities`
`Strategy.health_entities(hass, climate_entity) -> HealthEntities` in `hvac_strategy.py`. Carrier: take the climate entity's registry entry; serial = its unique_id up to the first `_`; restrict to the same `device_id`; match `unique_id == f"{serial}_{suffix}"` exactly (L-6) for: `online`, `websocket_last_updated`, `odu_status`, `idu_status`, `static_pressure`, `blower_speed`, `filter_remaining`, `indoor_unit_lockout`, `outdoor_unit_lockout`, `line_voltage`, `outdoor_temperature`. Disabled entries are reported `entity_disabled`, not returned. Generic / ecobee return empty. Systems are deduped by `device_id`.

**Refresh (review M-5):** re-resolve on `er.EVENT_ENTITY_REGISTRY_UPDATED` for any entity on a cached device, on the Zone Manager zones-updated signal, and once per tick if any entry is `entity_disabled` (an in-memory registry lookup). State listeners (D5) are re-subscribed to the new set.

**Acceptance criteria**
- **Verify:** the three live zones resolve to the §2 entities; a renamed entity_id still resolves.
- **Test:** `test_hvac_health_entities.py::test_carrier_resolves_by_device_and_exact_suffix`, `::test_suffix_collision_not_matched` (`<serial>_outdoor_unit_online` does not match `online`), `::test_disabled_reported`, `::test_enable_entity_picked_up_without_restart`, `::test_generic_returns_empty`, `::test_renamed_entity_id_still_resolves`. INV-F lint stays green.
- **Live:** `sensor.ura_hvac_coordinator_hvac_health` attribute `systems` lists 3 systems, lockouts and line voltage `ok` (now enabled).

### D5: Health evaluator `hvac_health.py`
**Inputs (review M-3/M-4):** `async_track_state_change_event` on the resolved entities feeds a per-entity ring of distinct readings `(value, last_changed, last_reported)` (bounded, `HVAC_HEALTH_RING_MAX` 64). Freshness is per system (§2.6), not per entity `last_reported`. Durations ("continuously ≥ N s") are measured from `last_changed` of the condition's inputs, not from tick samples. Stage is derived per sample: IDU `low`/`high` → `heat_low`/`heat_high`, else ODU `Stage N` → `cool_N`. The evaluator runs once per full decision tick after `_check_carrier_freshness`.

| id | Check (operator wording) | Condition | Limits |
|---|---|---|---|
| H1 | "HVAC data offline" | `online` ≠ `on` continuously ≥ `HVAC_HEALTH_OFFLINE_S` 3600. Freshness of the climate entity is NOT a leg (M-8): the existing Carrier stale/reload path keeps that job and its NMs | fixed |
| H2 | "Unit lockout" | indoor or outdoor unit lockout = `on` while the system is live (§2.6) | the board's flag |
| H3 | "Furnace not firing" | `hvac_action = heating` AND IDU `off`, the system live (§2.6), continuously ≥ `HVAC_HEALTH_HEAT_NO_FIRE_S` 600 from the later of the two `last_changed` | fixed; 0.0 min observed |
| H4 | "Blower stopped while running" | a stage runs AND blower < `HVAC_HEALTH_BLOWER_MIN_RPM` 100, with the blower reading changed after the stage start and the system live (§2.6), continuously ≥ `HVAC_HEALTH_BLOWER_STOP_S` 300 | fixed |
| H5 | "Airflow restricted" | median of ≥ `HVAC_HEALTH_STATIC_MIN_READINGS` 3 distinct static readings during the same stage in the last `HVAC_HEALTH_STATIC_WINDOW_S` 1200 > reference(system, stage) × `HVAC_HEALTH_STATIC_MARGIN` 1.25 | frozen per-system reference (D6) |
| H6 | "Filter low" | `filter_remaining` ≤ `HVAC_HEALTH_FILTER_LOW_PCT` 10; one alert per downward crossing (latch persisted) | fixed |
| H7 | "Zone can't hold temperature" | eligible: mode heat/cool/heat_cool, preset not away/vacation, no live borrow (`live_token_for(zone)` None), climate fresh. Band: heat_cool → [low, high]; heat → [temperature, ∞); cool → (−∞, temperature]. Raised only on a FAULT SIGNATURE (re-review R-H1): T outside band ± `HVAC_HEALTH_COMFORT_MARGIN_F` 4 for ≥ `HVAC_HEALTH_COMFORT_S` 3600 counted from the later of leaving the band and the last band change, AND `hvac_action` was heating/cooling (toward the band) for that whole hour, AND T moved toward the band by ≤ `HVAC_HEALTH_COMFORT_MAX_PROGRESS_F_PER_H` 0.1 over the hour (flat or worsening while running). Inputs: a per-zone ring of `current_temperature` and `hvac_action` from the climate entity (R-L6) | fixed; §2.4b |
| H8 | "Line voltage out of range" | `line_voltage` fresh AND outside ANSI C84.1 Range B for a 120/240 V service, < `HVAC_HEALTH_VOLTAGE_MIN_V` 220 or > `HVAC_HEALTH_VOLTAGE_MAX_V` 254, continuously ≥ `HVAC_HEALTH_VOLTAGE_S` 600. Range A (228-252) is an attribute only (`line_voltage_range_a`: inside/outside per system); it never changes the sensor state, so 252 → 253 V does not flap it (R-L3) | ANSI C84.1 (Range A 228-252 V, Range B 220-254 V; cited from utility reproductions of the table, Pacific Power power-quality standard 1C.2.1 and CUC, see §10; verify the edition at build) |
| H9 | "Rapid cycling" | ≥ `HVAC_HEALTH_RAPID_CYCLES` 4 runs shorter than the D1 mode threshold within `HVAC_HEALTH_RAPID_WINDOW_S` 3600 in one zone (fed by a ring of short-run end times appended in the D1 producer branch) | fixed; measured base rate 0-3 per zone per DAY |
| H10 | "Running far too long" (DISPLAY-ONLY) | one heating run > `HVAC_HEALTH_LONG_HEAT_RUN_S` 5400 puts a problem line on the sensor; no row, no NM (re-review R-H2, orchestrator default). Staged furnaces run low stage long in real cold and the only heating data is 7 mild days (HDH 296-354). Revival: ≥ 10 recorded days with HDH ≥ 600 in `runtime_today_by_mode`/run history → measure the run-length p99.9 on those days → set the limit and enable the NM. Cooling long runs are not checked (variable-speed units run long by design) | display only |

**Rules**
- **Gate (INV-GATE, re-review R-M3):** H2-H10 are PAUSED for a system while H1 holds or one of their inputs is `unavailable`/`unknown`/stale. Paused means both clocks freeze: a not-yet-raised check neither advances nor resets its raise clock, and a RAISED episode stays raised with its clear clock frozen (a paused period never counts as "condition false"). After the pause, evaluation resumes from the frozen clocks. So a Carrier outage never clears and re-pages a standing problem.
- **Episode:** raise → one `AnomalyEvent` (review M-2): `coordinator="hvac"`, `type="hvac.health.<id>"`, `severity=AnomalySeverity.ALERT`, `anomaly_type=AnomalyType.REGIME_SHIFT` (H6, H9: `POINT_IN_TIME`), `detected_at` = raise time ISO, `observed_value` = the measured value, `expected_mean` = the limit, `expected_std` 0, `z_score` 0, `sample_size` = readings used, `entity_id` = the input entity, `payload` = categorical only `{system_serial, zone_ids, stage, unit, check}`; via `store_event`. `recovery_at` stays NULL (no update DAO exists; the clear is on the sensor; §8). Plus one HIGH NM.
- **Clear:** condition false continuously for `HVAC_HEALTH_CLEAR_S` 1800. No NM on clear.
- **Grouping (L-4):** H1 episodes raised within one tick of another H1 on the same integration entry join one NM.
- **Cap:** `HVAC_HEALTH_MAX_NM_PER_DAY` 6 per local day (rows still written).
- **Boot grace:** no raise for `HVAC_HEALTH_BOOT_GRACE_S` 900 after setup.
- **Persistence (review H-3):** an HA `Store` `universal_room_automation.hvac_health` (the `room_entities.py:118-123` pattern), saved with `async_delay_save` on change: raised episodes per (system serial, check) with raise time and value, the H6 crossing latch, the day and count for the NM cap, and the D6 references. Restored before the first evaluation. A restored episode whose condition still holds stays raised with no new row or NM; one that no longer holds clears on the normal rule.
- **H1 vs existing Carrier NMs (M-8):** the stale/reload path owns climate staleness and reloads; H1 owns the `online` flag. If `carrier_reload_ineffective` paged the same local day, H1 writes its row and skips the NM.

**What the operator sees (NM, HIGH):**
- H1 "HVAC data offline": "No data from the Upstairs, Back Hallway and Office B systems for 1 h 12 min (the Carrier integration reports them offline). Health checks are paused until it returns."
- H2 "Upstairs system locked out": "The Upstairs outdoor unit reports a lockout. It will not heat or cool until the lockout clears. Check the thermostat's service screen."
- H3 "Upstairs furnace not firing": "Upstairs has called for heat for 12 min but the furnace has not started. Zone 66 °F, set to 70 °F."
- H4 "Upstairs blower stopped": "Upstairs is running (heat, low stage) but the blower has read 0 rpm for 6 min."
- H5 "Upstairs airflow restricted": "Static pressure on heat low is 0.58 in WC; this system's normal is up to 0.48. Usually a clogged filter or a closed register or damper. After changing the filter, press Re-baseline HVAC Airflow."
- H6 "Upstairs filter low": "Filter life is at 10 %. Replace the filter."
- H7 "Upstairs can't hold temperature": "Upstairs has been 5 °F below its heat setting (70 °F) for 1 h 5 min with the furnace running the whole time, and the temperature is not rising."
- H8 "Upstairs line voltage out of range": "The outdoor unit reads 214 V for 10 min (normal 220-254 V). Low voltage strains the compressor."
- H9 "Upstairs rapid cycling": "Upstairs started and stopped heating 5 times in the last hour, each run under 5 min."
- H10 (sensor line only, no NM): "Upstairs has been heating for 1 h 40 min without stopping; normal runs are about 10 min."

**Acceptance criteria**
- **Verify:** INV-QUIET on the D0 fixture: exactly H1 × 1 on 12-08 (one NM), nothing else.
- **Verify:** each H1-H10 fires on a synthetic series one step past its limit and stays quiet one step inside (a pair per check).
- **Verify:** INV-GATE: blower 0 rpm while `online` = `off` raises only H1; a blower reading older than the stage start does not raise H4; an IDU `off` while `updated_websocket_at` is older than 300 s does not raise H3; an IDU `off` unchanged for an hour on a live system can.
- **Verify:** H7 does not raise during a live borrow, in Away, within 60 min of a band change, on a summer recovery at the measured running fall of 0.62 °F/h (`::test_h7_quiet_at_measured_running_fall`), or when the unit was idle for part of the hour; it raises for a heat-mode zone 5 °F under setpoint, furnace running the whole hour, temperature flat, for 61 min.
- **Verify:** INV-RESTART: raise H6, persist, rebuild the evaluator, condition still true → no second row/NM; cap count survives.
- **Test:** `test_hvac_health.py::test_replay_fixture_only_h1_dec08`, `::test_h{1..10}_fires_past_limit`, `::test_h{1..10}_quiet_inside_limit`, `::test_gate_stands_down_when_offline`, `::test_h3_requires_live_system`, `::test_unchanged_value_is_current_while_system_live`, `::test_h4_requires_reading_after_stage_start`, `::test_h7_band_change_restarts_clock`, `::test_h7_quiet_at_measured_running_fall`, `::test_h7_requires_unit_running_whole_hour`, `::test_outage_does_not_clear_or_repage_raised_episode`, `::test_teardown_unsubscribes_all`, `::test_corrupt_store_starts_empty_with_warning`, `::test_store_prunes_unresolved_serials`, `::test_h10_display_only_no_row_no_nm`, `::test_h8_range_a_attribute_only`, `::test_h7_single_setpoint_band`, `::test_h9_counts_only_short_runs`, `::test_restart_does_not_repage_standing_condition`, `::test_cap_survives_restart`, `::test_h1_grouped_one_nm`, `::test_h1_nm_skipped_after_reload_ineffective`, `::test_event_fields_match_contract` (payload holds no numeric value), `::test_boot_grace`. Rows go through the real `store_event` over a schema extracted from `database.py`.
- **Mutation drills:** remove the H1 gate → `test_gate_stands_down_when_offline` red; remove the band-change clock → `test_h7_band_change_restarts_clock` red; skip the Store restore → `test_restart_does_not_repage_standing_condition` red.
- **Live:** after restart + 15 min, the health sensor reads `ok`; `coverage` shows every check `ok` on all 3 systems except H5 stages still `capturing`; no `hvac.health.*` row in the first hour. Discriminator: a gate failure during a real Carrier outage would show H3/H4/H7 rows in the same minute as H1.

### D6: H5 reference capture and re-baseline button (review H-4)
- Per (system serial, stage), the reference is captured at runtime from the first `HVAC_HEALTH_STATIC_REF_RUNS` 5 qualifying runs (a run of that stage ≥ 10 min with ≥ 3 distinct static readings): reference = p95 of those readings. Then frozen in the Store; never re-learned, so a slowly clogging filter cannot become normal. Until captured, the stage shows `capturing` and H5 is off for it.
- Button "Re-baseline HVAC Airflow" (`button.ura_hvac_coordinator_rebaseline_airflow`): clears all references; capture restarts. Its help text says to press it after a filter change or duct work.
- §2.3's p95 table is this house's acceptance fixture only.

**Acceptance criteria**
- **Verify:** capture from the D0 fixture's first runs gives references within ±10 % of the §2.3 p95 for stages with n ≥ 40 samples.
- **Verify:** a reference never changes after freeze, whatever later readings show, until the button is pressed.
- **Test:** `test_hvac_health.py::test_reference_capture_matches_fixture`, `::test_reference_frozen`, `::test_rebaseline_button_clears_and_recaptures`, `::test_no_house_ids_in_runtime_code` (INV-PORT: AST/grep over `hvac_health.py` for the three serials and entity ids).
- **Live:** within a day of heating, `coverage` shows `heat_low` `ok` on all three systems with references near 0.0257 / 0.0173 / 0.0217 psi.

### D7: Entities
- Sensor `sensor.ura_hvac_coordinator_hvac_health`: state `ok` / `problem`; attributes `problems` (plain sentences), `last_raised`, and the unrecorded `systems`, `coverage`, `references` (L-7, `_unrecorded_attributes`).
- Switch "HVAC Health Alerts" (`switch.ura_hvac_coordinator_hvac_health_alerts`, RestoreEntity, default ON): OFF stops health NMs only; rows and the sensor continue.
- Button from D6.

**Acceptance criteria**
- **Test:** `::test_kill_switch_blocks_nm_only`, `::test_switch_restores_state`, `::test_unrecorded_attrs`.
- **Live:** the three entities exist; the switch reads `on`.

### D8: Numbers get knobs

| Knob | Value | Rung | Why / kill |
|---|---|---|---|
| `SHORT_CYCLE_THRESHOLD_HEAT_S` | 300 | 1 | §2.1; 0 = never count heating |
| `HVAC_CDH_BASE_F` / `HVAC_CDH_MIN_DAY` / `HVAC_DAILY_STATS_MIN_HOURS` / `HVAC_CDH_SEED_DAYS` / `HVAC_CDH_MIN_SAMPLES` | 65 / 40 / 22 / 180 / 14 | 1 | §2.5 fit |
| `HVAC_HEALTH_OFFLINE_S` | 3600 | 1 | above the 12-04 blips (≤ 32 min) |
| `HVAC_HEALTH_SYSTEM_FRESH_S` | 300 | 1 | §2.6: entities write only on change, so liveness = `online` + `updated_websocket_at` age (p95 0.15 min); 300 s is 2000× that p95 and below the 900 s Carrier stale age |
| `HVAC_HEALTH_HEAT_NO_FIRE_S` | 600 | 1 | 0.0 min observed |
| `HVAC_HEALTH_BLOWER_MIN_RPM` / `_STOP_S` | 100 / 300 | 1 | running p5 ≥ 459 rpm |
| `HVAC_HEALTH_STATIC_MARGIN` / `_WINDOW_S` / `_MIN_READINGS` / `_REF_RUNS` | 1.25 / 1200 / 3 / 5 | 1 | spikes handled by the median; replay must show 0 H5 |
| `HVAC_HEALTH_FILTER_LOW_PCT` | 10 | 1 | operator; 0 = off |
| `HVAC_HEALTH_COMFORT_MARGIN_F` / `_S` / `_MAX_PROGRESS_F_PER_H` | 4 / 3600 / 0.1 | 1 | §2.4b: running summer hours ≥ 81 °F always fell ≥ 0.62 °F/h (n 6); 79-80 °F running hours are flat about half the time but are mostly Away holds at 80, so the margin is 4 (Home high 76 → fires above 80) |
| `HVAC_HEALTH_VOLTAGE_MIN_V` / `_MAX_V` / `_S` | 220 / 254 / 600 | 1 | ANSI C84.1 Range B |
| `HVAC_HEALTH_RAPID_CYCLES` / `_RAPID_WINDOW_S` | 4 / 3600 | 1 | base rate 0-3 per day |
| `HVAC_HEALTH_LONG_HEAT_RUN_S` | 5400 | 1 | display-only until the R-H2 revival measurement |
| `HVAC_HEALTH_CLEAR_S` / `_MAX_NM_PER_DAY` / `_BOOT_GRACE_S` / `_RING_MAX` | 1800 / 6 / 900 / 64 | 1 | flap, volume, restart storms, memory |
| "HVAC Health Alerts" switch | ON | 3 | mute pages, keep record |
| "Re-baseline HVAC Airflow" button | — | 3 | after a filter change |

No options-flow field.

---

### Builder notes (re-review LOWs)

- **D1 is already built (`f355639ef`).** H9's short-run end-time ring is added by the D5 build, as a one-line append in the D1 producer's short-run branch of `hvac.py` (owned by the D5 builder, R-L7). D1 is not re-opened.
- **Teardown (R-L2):** keep one unsub list in the health evaluator: per-entity state listeners, the `EVENT_ENTITY_REGISTRY_UPDATED` listener, the D3 background task, and a final `Store.async_save` flush of pending changes on unload. Re-subscription on a registry change first calls the old unsubs.
- **Range A (R-L3):** attribute only (see H8).
- **Store load failure (R-L5):** a corrupt or unreadable Store starts empty with one WARNING (accepting one possible re-page). At load, prune episodes, latches and references whose system serial no longer resolves.
- **Status-feed false source (R-L4):** H7's band comes from the climate entity setpoints, which follow the Carrier STATUS feed (§5). State-of-play §9.9 records the status feed reading `home 70-76` for hours while the unit held Away 68-80. A flapping feed restarts the band-change clock (quiet). A feed stuck on `home` while the unit holds Away could page H7 (the unit would be idle at Away, so the "running the whole hour" leg normally keeps it quiet). Listed in §8.
- **H7 inputs (R-L6):** the climate entity's `current_temperature` and `hvac_action` join the ring set (per zone).

## 6. Open items for the operator

All earlier questions are answered (top table). Remaining:
1. **H7 summer behaviour cannot be replayed with real presets** (setpoints are not in long-term statistics). It ships with the fault signature of §2.4b (unit running the whole hour, temperature flat or worse, 4 °F past the band). Default: ship ON; the daily cap bounds a bad summer, and a false page becomes a card.
2. **Line voltage reads 252 V everywhere**, the top of Range A. H8 pages only outside Range B (220-254); the sensor shows Range A excursions. Default: as written.

---

## 7. Tier

- **D1:** Tier 1 (separate, in build).
- **D0, D2-D8:** **Tier 2**: observe-only, no shared-primitive or decision change (INV-OBS); no DAO or schema change. One more adversarial plan review of this revision, then two framing-disjoint build reviews: **A** correctness and edge cases (limits, gates, freshness, H7 band/recovery, registry resolution, payload contract, seed arithmetic); **B** async, lifecycle and restart with data integrity folded in (state listeners and re-subscription, Store restore ordering, rollover/seed executor reads, `anomaly_log` row rate, orphan prune, NM cap, boot grace). Live validation written back into the README. The state-of-play doc gets a health-checks section in the shipping commit.

---

## 8. Non-goals and parked items

- No wear-out trending, learned drift bands, or reset-vs-nudge work (operator reframe).
- No decision, borrow, nudge, arrester or write-site change. No change to `sensor.ura_hvac_carrier_freshness` or the Carrier reload path.
- No cooling H3 counterpart (measured false sources); no CFM check; no cooling long-run check (variable-speed units; revisit with summer runs).
- **Refrigerant checks (superheat, suction P/T, discharge, coil) PARKED.** Trigger: ≥ 20 running hours per (system, cool stage) recorded since the 2026-12-10 enable; then re-run D0 and set fixed limits.
- **`heating_runtime_per_hdh` PARKED** (§3.5 trigger).
- **Per-mode short-cycle metrics PARKED** (D1 trigger). An AC nudge (S5) can end a cooling run and is counted as a short cycle (pre-existing); the per-mode trigger excludes nudge days (L-2).
- `anomaly_log.recovery_at` is not written on clear (no update DAO); `anomaly_log.scope` stays empty on HVAC rows (`AnomalyEvent` has no scope field). Adjacent cards for the orchestrator.
- H7 known false source: a Carrier status feed stuck on `home` while the unit holds Away (R-L4).
- The health sensor is not on the v9 dashboard (L-8); card a v9 "Needs you" row. The v9 `normal`/`nominal` Watch-tile bug was fixed separately (`461b17c0f`).

---

## 9. Plan-review findings and where each is answered

| Finding | Answer |
|---|---|
| H-1 wire the right metrics | §3.5 table; D3 adds `cooling_kwh_per_cdh`; heating counterpart parked with trigger; drops operator-confirmed |
| H-2 H7 summer recoveries | §2.4 measured; D5 H7 band-change clock + recovery rule; §6 item 1 |
| H-3 restart re-paging | D5 Store persistence (room_entities pattern); INV-RESTART tests |
| H-4 portability | D6 runtime capture + freeze + button; INV-PORT test |
| M-1 broken tests | D2 table |
| M-2 event contract + consumer | D5 field list; §3.4 `URARecentAnomaliesSensor` |
| M-3 H5 sampling | D5 rings of distinct readings; run-based capture (D6) |
| M-4 freshness | per-system liveness (§2.6) + stage-start rule |
| M-5 cache on enable | D4 registry-updated refresh + test |
| M-6 line voltage | H8 with ANSI C84.1 Range B |
| M-7 rapid cycling, long runs | H9, H10 (cooling long-run parked with reason) |
| M-8 H1 vs Carrier NMs | H1 = `online` only; reload-ineffective day skips the H1 NM |
| L-1 | D1 builder notes |
| L-2 | §8 |
| L-3 | §1.4.2 + state-of-play §9.9 scoped |
| L-4 | D5 grouping |
| L-5 | H7 single-setpoint band |
| L-6 | D4 exact match |
| L-7 | D7 unrecorded attrs |
| L-8 | §8 |

**Re-review (`plan_rereview_...md`, FIX-PLAN 2 HIGH / 5 MED / 7 LOW):** R-H1 → H7 fault signature + §2.4b; R-H2 → H10 display-only (orchestrator default); R-M1 → D3 background task; R-M2 → `units=` + energy-class branch; R-M3 → paused clocks; R-M4 → `seed_observation` + seed window; R-M5 → conditional declaration; R-L1 → §2.6; R-L2..R-L7 → builder notes.

## 10. Sources (line-voltage limits)

- [Pacific Power, power quality standard 1C.2.1 (ANSI C84.1 table reproduction)](https://www.pacificpower.net/content/dam/pcorp/documents/en/pp-rmp/power-quality-standards/1C_2_1_PF.pdf)
- [CUC, ANSI C84.1 voltage ranges](https://onlineservices.cuc-cayman.com/hc/en-us/article_attachments/4818453024402)
- [ANSI C84.1-2016 preview](https://webstore.ansi.org/preview-pages/NEMA/preview_ANSI+C84.1-2016.pdf)

## 11. Build deviations (builder, 2026-12-10, branch `feature/hvac-health-indicators`)

1. **D3 unit:** the metric is `cooling_wh_per_cdh` (Wh per CDH), not `cooling_kwh_per_cdh`. `MetricBaseline` floors the std at 0.1; the measured kWh/CDH std is 0.015, so in kWh a day would need ~4x the mean to reach ADVISORY. Live means are ~69 / 52 / 35 Wh/CDH.
2. **D3 outdoor temperature fallback (orchestrator scope addition):** when the adapter gives no system `outdoor_temperature` (ecobee, generic), the zone uses the house `CONF_OUTSIDE_TEMP_SENSOR` (temperature-class sensor, so it has long-term statistics when it has a state_class), read through `hvac_covers.configured_outdoor_temp_entity` (the cover controller's existing lookup, factored out). Neither → `no_outdoor_temperature`.
3. **D3 hinge:** not renamed to `_emit_daily_hvac_metrics`; the hinge keeps `_emit_and_reset_short_cycles` and adds one `_schedule_cooling_wh_per_cdh(today)` line (additive; existing tests key on the old name). Load-sensor class comes from the registry device class (state attribute fallback), not statistics metadata.
4. **H1 grouping:** besides the one-tick rule, a new H1 on an integration entry whose another system's H1 is already raised joins that page. The fixture needs it: on 12-08 two systems crossed the hour 55 min after the first (an on-blip restarted their clocks).
5. **H6 crossing latch not built:** a raised episode is persisted and clears only after the filter reads above 10 % for 1800 s, which is exactly one alert per downward crossing; a separate latch could never change an outcome (mutation-proved dead).
6. **INV-GATE:** the gate is `system live`; the plan's "or H1 holds" is implied (H1's condition `online` ≠ on makes the system not live).
7. **New rung-1 numbers:** `HVAC_HEALTH_STATIC_REF_MIN_RUN_S` 600 (the plan's "run ≥ 10 min"), `HVAC_HEALTH_VOLTAGE_RANGE_A_MIN_V/MAX_V` 228/252, `HVAC_HEALTH_STORE_KEY_SUFFIX`.
8. **H5 with < 3 readings or idle:** HOLD (no verdict), so a raised H5 does not clear between runs.

### §11 fix-up round (build reviews A and B, 2026-12-10)

9. **Listeners are `@callback`** (`_on_state_event`, `_on_registry_event`; review B-HIGH); a test checks `HassJobType.Callback` for every new handler.
10. **Raise clock restarts with the data** (A-H1): a not-yet-raised episode whose TRUE verdict has a later `since` re-anchors (paused time dropped), so a sub-tick flap restarts "continuously ≥ N". The clear clock also restarts at the data time when H1/H6/H8 show a sub-tick return of the condition.
11. **Heat pumps** (A-M1): ha_carrier 3.3.2 exposes no unit type on the ODU/IDU status sensors, but `select.py` `HeatSourceSelect` offers an outdoor-only option only for heat-pump outdoor units. The adapter reads the `<serial>_heat_source` select's option count (3 = heat pump, 2 = furnace + AC, else unknown). H3 runs only on a known furnace system (coverage `not_applicable_heat_pump` / `equipment_unknown`). A staged ODU while the zone heats maps to `heat_odu_N`, never `cool_N`.
12. Only zones with a resolved health system are watched (A-L1).
13. **Wh/CDH timing** (A-L2): the task starts `HVAC_CDH_RECORD_DELAY_S` (3600, rung 1) after local midnight. A `partial_day` younger than `HVAC_CDH_PARTIAL_RETRY_DAYS` (2, rung 1) stops the zone's advance and is retried at the next hinge.
14. The fallback outdoor sensor must declare a `state_class`; otherwise the coverage reason is `no_statistics` (A-L3).
15. NM wording (A-L4): H3 ends "Zone X °F, set to Y °F."; H9 says "each run under N min" (N from the D1 threshold of the run's mode).
16. **Once-listeners** (B-L1): the HA-started once-listeners (D3 and the pre-existing boot-settle one) are kept off `_unsub_listeners`, nulled when they fire, and called at teardown only while still pending. The D3 delay timer is cancelled at teardown.
17. The D3 task does nothing when `load_baselines` failed this boot (B-L2).
18. **Recorder churn** (B-L3): `problems` holds stable one-liners ("Upstairs: filter low"). The full sentences with live numbers moved to the unrecorded `problem_details`.
