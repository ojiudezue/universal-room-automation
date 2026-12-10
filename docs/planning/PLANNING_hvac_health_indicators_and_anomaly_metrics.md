# PLANNING: HVAC health indicators and anomaly metrics

**Batch:** HVAC-HEALTH-ANOMALY-1212. **Cards:** HVAC-SHORT-CYCLE-HEAT-MODE-1, HVAC-ANOMALY-BLIND-1 (reopened), HVAC-EQUIPMENT-HEALTH-OBSERVABILITY-1 (revived, reframed).
**Author:** ura-planner, 2026-12-10. **Status:** REV 1, needs ONE adversarial plan review (Tier 2) before build. No version assigned.
**Read-first:** `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` read completely (§0-§12, including the §10 corrections ledger C1-C39). Nothing below re-asserts a §10 claim. One code-vs-doc contradiction found and recorded (§1.4); the state-of-play header gets a dated line in the same commit.

## Operator words (2026-12-10, verbatim)

- On the equipment-health card: *"Maybe reframe 2 as just health indicators and disconnect it from 'wearing out' from resets. That data will tell us when something is wrong, regardless of update speed."*
- On the anomaly card: *"1 is fine except add to that to actually wire up all the right metrics."*
- *"Ok tackle all 3".*

## 0. Shape in one paragraph

Three pieces, all observe-only (no thermostat write, no decision reads any of it). **A.** The short-cycle counter uses a heating threshold of 5 min and keeps 10 min for cooling, because the furnaces run fixed ~9.8-min low-stage bursts that the cooling-sized 10-min threshold counts as short cycles (daily false critical since 12-07). **B.** The HVAC anomaly detector keeps the two metrics whose shape fits a z-score (`short_cycle_rate`, `override_frequency`) and undeclares the two that do not (`zone_call_frequency`: degenerate, suppressed, never pages; `comfort_deviation_hours`: near-always zero, so the 0.1 std floor would make the first bad day CRITICAL). The comfort question moves to a fixed-limit health indicator instead. **C.** A small HVAC health evaluator reads the Carrier telemetry each decision tick and raises "something is wrong now" indicators with fixed limits from today's probe: telemetry offline, unit lockout, furnace not firing on a heat call, blower stopped while a stage runs, static pressure high for the running stage, filter low, zone cannot hold its setpoint. Each problem writes one `anomaly_log` row and one HIGH NM per episode, and shows on one new sensor. Refrigerant and line-voltage indicators are parked: ha_carrier 3.3.2 moved those values into separate entities that are disabled by default, so there is no history to set limits from.

---

## 1. Institutional context verified

### 1.1 Docs read

| Doc | How | Relevance |
|---|---|---|
| `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` | full | §2 tick, §4.1 adapter (INV-F: no `.platform` outside `hvac_strategy.py`), §8 knobs, header 2026-11-06 (egress_pause undeclared), 2026-09-29 (anomaly sensor delegates to shared detector) |
| `docs/planning/PROPOSAL_hvac_equipment_health_observability.md` | full | P1 health anomaly (kept, reframed); P2 reset-vs-nudge (DROPPED here per operator); P3/P4 out |
| `docs/planning/PLANNING_hvac_w3_energy_aware.md` | G0 + M0 + §8 | G0-Q5 cadence gate (operator now says cadence is not a gate); Q6 superheat buckets; filter alert DROPPED 09-29 (revisited, §6 Q3); zone→system fixture; ODU false-off 09-27 23:05-23:28 on zone_1 |
| `docs/planning/PLANNING_anomaly_detector_blind_metrics.md` | §2-§3 | per-metric dispositions; comfort_deviation spec; alert_trigger_frequency "variance 0 → first non-LOW is z ≥ 10" shape lesson (applies to comfort here) |
| `docs/planning/PLANNING_hvac_short_cycle_producer.md` | skim (Design Decision) | threshold 600 s chosen from COOLING medians 20-22 min; 14-day min samples |
| Kanban cards | full | the three batch cards; HVAC-COMFORT-DEVIATION-PRODUCER-1 (planned, superseded by D3 here), ANOMALY-METRIC-DISPOSITION-1 (done v5.108.6), ARRESTER-GATE4-LOW-STAGE-THRESHOLD-1 (parked: ODU short-cycle source "overlaps hvac_action almost entirely"), HVAC-D5-REGROUND-ON-ODU-VAR-1 (done/dropped), HVAC-BASELINE-MAXSAMPLES-1 (parked), DASH-ANOMALY-COVERAGE-BADGE-1 |
| Memory | `feedback_measure_before_build`, `feedback_config_first_before_code`, `feedback_registry_not_name_guessing`, `feedback_fire_check_and_forward_trace`, `feedback_alert_latency_over_precision`, `feedback_thermostat_brand_layer_is_thin_command_adapter` | rules applied below |

### 1.2 Code surveyed

- `hvac.py` `_on_zone_climate_state_change` 7899-8019 (short-cycle producer), `_emit_and_reset_short_cycles` 8021-8170, `_record_anomaly_observations` 8216-8340, detector ctor 1829-1850, side-key snapshot `__short_cycles_today` 2543-2556 + restore 1372-1390, `_check_carrier_freshness` 8776-8990, `_s10_notify` 4488-4503 (the NM helper pattern).
- `hvac_const.py` 1412-1493 (`HVAC_METRICS`, `HVAC_SUPPRESSED_FROM_PERSISTENCE`, `HVAC_UNWIRED_METRICS`, `HVAC_SHORT_CYCLE_MIN_SAMPLES`, `SHORT_CYCLE_THRESHOLD_S`), 1582 (`DEFAULT_HVAC_CARRIER_STALE_MAX_AGE_S = 900`).
- `coordinator_diagnostics.py` `AnomalyDetector` 981+, std floor 0.1 (docstring 1257), `store_event` 1613, `clear_active_anomalies_filtered` 1842.
- `anomaly_event.py` `AnomalyEvent` fields (no `scope` field; zone goes in `payload`, entity in `entity_id`).
- `safety.py` `SAFETY_METRICS` 1009 (only `active_hazard_count`).
- `hvac_strategy.py` `freshness_row` 421 / 793 (adapter verb precedent for Carrier-only reads).
- `/config/custom_components/ha_carrier/` (Samba) v3.3.2: `sensor.py` 180-330 (refrigerant sensors, `entity_registry_enabled_default=False`), `binary_sensor.py` 76-296 (indoor/outdoor unit lockout).

### 1.3 REUSE-or-BUILD verdicts (greps re-runnable)

Greps run: `grep -rn -i "hvac_health\|HVAC_HEALTH\|COMFORT_DEVIATION\|equipment_health" const.py sensor.py binary_sensor.py switch.py number.py config_flow.py domain_coordinators/*.py` → only the `comfort_deviation_hours` declarations; `grep -rln "odu_status\|idu_status\|static_pressure\|filter_remaining"` over the integration → no URA reader of any Carrier telemetry entity; `grep -n "record_observation(" hvac*.py` → 3 sites (8097 short cycle, 8266 zone_call, 8310 override).

| Piece | Verdict | Where |
|---|---|---|
| Short-cycle producer, counter, rollover emit, persistence side-key | REUSE (edit the threshold choice only) | `hvac.py:7899-8170`, `:2554` |
| Cooling threshold | REUSE `SHORT_CYCLE_THRESHOLD_S = 600` | `hvac_const.py:1493` |
| Heating threshold `SHORT_CYCLE_THRESHOLD_HEAT_S` | NEW (no per-mode constant exists) | `hvac_const.py` |
| Anomaly metric declarations + orphan prune of undeclared rows | REUSE (the 2026-11-06 egress_pause pattern: `AnomalyDetector.load_baselines` prunes) | `hvac_const.py:1412`, `coordinator_diagnostics.py` load_baselines |
| `comfort_deviation_hours` z-score producer (card HVAC-COMFORT-DEVIATION-PRODUCER-1) | NOT BUILT: replaced by indicator H7 (measured shape, §3.3) | — |
| Anomaly row write | REUSE `AnomalyEvent` + `anomaly_detector.store_event` (DB write queue) | `anomaly_event.py`, `coordinator_diagnostics.py:1613` |
| NM send | REUSE `nm.async_notify(coordinator_id="hvac", severity, title, message, hazard_type, location)`; same fire-and-forget shape as `_s10_notify` | `hvac.py:4488` |
| Telemetry staleness of the climate entity | REUSE `_carrier_freshness_snapshot[zone]["stale"]` | `hvac.py:8776-8859` |
| Zone → Carrier system → sibling telemetry entities | NEW adapter read verb `health_entities(hass, climate_entity)` in `hvac_strategy.py` (Carrier: registry device siblings by unique_id suffix; Generic/ecobee: `{}`). Must live in the adapter (INV-F lint) and must not guess from entity_id strings (registry rule) | `hvac_strategy.py` |
| Health evaluator | NEW module `domain_coordinators/hvac_health.py` (pure functions + per-(system, indicator) episode state). No existing evaluator reads Carrier telemetry | — |
| Health sensor `sensor.ura_hvac_coordinator_hvac_health` | NEW (no HVAC health entity exists; `sensor.ura_hvac_carrier_freshness` is a freshness diagnostic, not a fault surface, kept as is) | `sensor.py` |
| Health NM kill switch | NEW Switch entity (rung 3) | `switch.py` |
| SafetyCoordinator `SAFETY_METRICS` as the home (2026-09-17 proposal) | REJECTED: Safety is life-safety hazards with a z-score metric; these are fixed-limit equipment checks that need the HVAC zone map and adapter | — |
| ODU-stage short-cycle source (W3 G2-SC) | NOT REUSED: parked by M0 (ODU short cycles overlap hvac_action almost entirely; ODU read false `off` for 23 min on zone_1 09-27) | card ARRESTER-GATE4-LOW-STAGE-THRESHOLD-1 |

### 1.4 Contradiction found (code wins; state-of-play updated in this commit)

The state-of-play §0 says `ha_carrier` v2.28.4, and the W3 G0 work read refrigerant values as **attributes** of `*_odu_status`. Live today: `manifest.json` says **3.3.2**; `*_odu_status` / `*_idu_status` carry **no attributes** (REST and all 7 days of recorder rows). The values moved to separate sensors (`discharge_temperature`, `suction_temperature`, `suction_pressure`, `suction_superheat`, `line_voltage`, `outdoor_coil_temperature`, `outdoor_fan_speed`, `ha_carrier/sensor.py` 180-330) created with `entity_registry_enabled_default=False`, and new binary sensors `indoor_unit_lockout` / `outdoor_unit_lockout` (`binary_sensor.py` 232-296), also disabled. In the entity registry all 21 sensors + 6 lockouts read `disabled_by: integration`. No URA code read the old attributes (grep above), so nothing in URA broke.

---

## 2. Measurements (one-shot, read-only, 2026-12-10)

Method: `ssh ha "python3 -"` against `home-assistant_v2.db?mode=ro` (recorder window **2026-12-03 10:12 → 2026-12-10**, 7 days, it holds no older states) and the URA DB `?mode=ro`; live states via REST GET. No writes. Mode per sample = IDU `low`/`high` → heat, else ODU `Stage N` → cool, else off. Pressure is reported in psi (1 psi = 27.68 in WC). The builder commits the probe as `scripts/probes/hvac_health_indicators_probe.py` (D0) so the numbers can be re-derived.

Zone → system (registry, one device per system; unique_id `<serial>_<suffix>`): zone_1 → device "Office B" (`climate.thermostat_bryant_wifi_studyb_zone_1`, `sensor.office_b_*`, `sensor.study_b_..._blower_speed`); zone_2 → upstairs; zone_3 → backhallway. Matches the W3 G0 fixture.

### 2.1 Run lengths by mode (climate `hvac_action` runs)

| zone | cooling runs n / p50 / <10 min | heating runs n / p10 / p50 / p90 | heating <5 / <7 / <10 min |
|---|---|---|---|
| zone_1 | 37 / 26.8 min / 6 | 18 / 8.0 / 9.8 / 10.2 | 2 / 2 / 15 |
| zone_2 | 35 / 26.0 min / 4 | 59 / 6.4 / 9.8 / 10.1 | 5 / 8 / 51 |
| zone_3 | 7 / 44.9 min / 0 | 30 / 9.6 / 9.8 / 10.5 | 0 / 1 / 25 |

Daily heating counts under 300 s, 12-07..12-10: 0-3 per zone per day (zone_2 max 3 on 12-09). Under 600 s: up to 18. IDU-derived heating runs agree (p50 10.0-10.1 min). The furnaces ran `low` stage except 1 `high` sample on zone_1.

### 2.2 Fire check: what fired

| Producer | Fires | Window |
|---|---|---|
| `hvac.short_cycle_rate` anomaly_log rows | 18 (09-30 → 12-10); 7 since 11-25, of which 12-08/09/10 are the furnace pattern. Mode of the Oct/Nov fires cannot be classified (recorder keeps 7 days) | URA DB |
| `hvac.override_frequency` rows | 4 (11-04 → 12-07) | URA DB |
| `zone_call_frequency` rows | 0 (suppressed by design; baseline n 26,580, mean 0.69, std 0.93) | URA DB |
| `comfort_deviation_hours` | never (no producer) | — |
| `short_cycle_rate` baselines | n 87 per zone; means 1.60 / 2.13 / 1.98, variances 4.6 / 8.8 / 8.8 (the 12-07..12-09 heating counts are already folded in) | `metric_baselines` |
| Any Carrier-telemetry consumer in URA | none exists | grep |

Anomaly sensor live: `critical`, `metrics_active_ratio 3/4`, `metrics_silent [comfort_deviation_hours]`. HVAC anomalies write `anomaly_log` but never page NM.

### 2.3 Health signals: normal ranges per system per stage (7 days)

**Static pressure (psi; p50 / p95 / max while that stage runs):**

| stage | zone_1 (Office B) | zone_2 (upstairs) | zone_3 (backhallway) |
|---|---|---|---|
| heat low | 0.0246 / 0.0257 / 0.0260 (n 151) | 0.0170 / 0.0173 / 0.0195 (n 262) | 0.0213 / 0.0217 / 0.0220 (n 323) |
| heat high | 0.0300 / 0.0336 / 0.0340 (n 2) | — | — |
| cool 1 | 0.0098 / 0.0101 / 0.0170 (n 463) | 0.0090 / 0.0098 / 0.0195 (n 201) | 0.0065 / 0.0069 / 0.0105 (n 105) |
| cool 2 | 0.0163 / 0.0166 / 0.0307 (n 41) | 0.0112 / 0.0137 / 0.0159 (n 47) | 0.0101 / 0.0105 / 0.0105 (n 10) |
| cool 3/4/5 | — | 0.017/0.0235, 0.018/0.0232, 0.0242/0.0278 (n 11/16/52) | — |

Update gap p50 0.8-1.3 min, p95 26-44 min.

**Blower rpm (p5 / p50 while running; gap p50 0.4 min):** heat low 923/934, 836/848, 910/929; cool 1 459/534, 555/581, 475/499; higher stages rise to ~1030. Minimum single samples while "running" (0-23 rpm) sit at stage edges.

**Airflow CFM:** reports the commanded target (heat low a flat 825 or 1142), refreshes sparsely (gap p95 181-406 min) and reads 0 for many `cool 1` samples. **Not used as a fault signal** (it does not measure restriction).

**Heat call while the furnace is off** (`hvac_action = heating` and IDU `off`): **0.0 min** on all 3 zones. Cool call while ODU `off`: 16.2 / 16.3 / 1.1 min (edge order + the known ODU false-off), so no cooling counterpart is built.

**Telemetry offline:** `binary_sensor.<sys>_online` not `on` episodes are integration-wide (same timestamps on all three): 12-04 10:41 (2-32 min), 12-08 14:15-22:02 (offline 21-136 min, then `unavailable` 298 min, then offline 21-59 min). `updated_all_data_at` change gap p50 66 min, p95 120 min.

**Filter remaining:** zone_1 100→90→80 (filter changed since the 09-29 reading of 40 %), zone_2 90→80, zone_3 80→70.

**Zone cannot hold setpoint** (minutes T outside [low − M, high + M] while mode heat/cool/heat_cool and preset not away/vacation): daily totals max 0.39 h (zone_2, M = 2 °F), max 0.22 h at M = 3 °F, zero days at M = 3 on zones 1 and 3. Mostly-zero shape (drives the §3.3 decision).

**Refrigerant / line voltage:** no data (entities disabled, §1.4).

---

## 3. Producer and consumer checks

### 3.1 `short_cycle_rate`
- **Producer:** `_on_zone_climate_state_change` counts an `hvac_action` run in `heating`/`cooling` shorter than `SHORT_CYCLE_THRESHOLD_S`. Dependency health: `hvac_action` agrees with the IDU heating runs (p50 9.8 vs 10.0 min). The threshold is the defect: 600 s was fit to cooling medians 20-22 min; the furnace's normal run is 9.4-10.2 min. A heat→cool switch without an idle between keeps the first `on_since` (neither branch fires), so the run is classified by its starting action.
- **Consumers:** `AnomalyDetector` (display + `anomaly_log` row), the HVAC anomaly sensor. Trust decisions: none (state-of-play 2026-09-29: no decision reads the anomaly sensor). Forward trace: reaches no action and no NM today; that is accepted for this metric (it is a slow trend signal; the health indicators below carry the paging).

### 3.2 `override_frequency`, `zone_call_frequency`
- `override_frequency`: per-tick delta of `override_count_today`, house scope; 4 fires in 90 days, well-shaped. Keep.
- `zone_call_frequency`: count of zones calling, house scope; degenerate shape, suppressed from persistence, so it never writes a row and never moves sensor severity; its only effect is inflating the coverage ratio. No consumer uses it. Drop.

### 3.3 `comfort_deviation_hours` → indicator H7
- Probe: per-zone daily hours outside the band are 0 on most days (max 0.39 h). In `AnomalyDetector` the std floor is 0.1 (`coordinator_diagnostics.py` 1257 docstring), so after 14 near-zero days a single 0.5-h day scores z ≈ 4-5 = CRITICAL. That is the same failure as `security.alert_trigger_frequency`. A fixed limit ("outside the band by more than 3 °F for 60 min in a row") is the right model and is what an owner wants to hear about now. Undeclare the metric; build H7.

### 3.4 Health indicators (new values)
- **Producers:** Carrier telemetry entities resolved per system through the adapter verb (registry). Dependency health measured in §2.3; the online sensor and the climate freshness snapshot gate every other indicator (INV-4).
- **Consumers:** (1) `sensor.ura_hvac_coordinator_hvac_health` (display), (2) `anomaly_log` rows type `hvac.health.<id>` (record), (3) NM HIGH (the operator). No decision site reads them; forward trace ends at the operator by design (observe-only, operator ruling: "tell us when something is wrong").
- **Fire check / trip-wire for the new producer:** the sensor attribute `coverage` lists each (system, indicator) as `ok` / `entity_disabled` / `no_reference` / `stale`; an indicator whose inputs have been unresolvable for 7 days is shown, not paged (a missing optional entity is an operator choice, not a fault). A replay test over the committed probe fixture proves each indicator CAN fire (D4 acceptance).

---

## 4. Falsifiable invariants

- **INV-OBS:** Under no input does this cycle change a thermostat write, an S1..S13 decision, or any value an existing decision reads. Falsify: any new `climate`/`select`/`button`/`number` service call in `hvac*.py` (the existing funnel-completeness lint), or any new reader of the health/short-cycle/anomaly values outside `sensor.py`, the NM call and `store_event`.
- **INV-SC:** A heating run of 300 s or longer never increments `_short_cycles_today`; a cooling run under 600 s still does; a heating run under 300 s still does. Falsify with a 9.8-min heat run (must not count), a 4-min heat run (counts), a 9-min cool run (counts).
- **INV-QUIET:** Replaying the 7-day probe window (12-03 → 12-10) through the evaluator yields exactly one problem episode, H1 telemetry offline on 12-08 (all three systems, grouped into one NM), and zero for every other indicator. Falsify: any other episode on that fixture.
- **INV-GATE:** An indicator other than H1 is never raised from an input that is `unavailable`/`unknown`, or while H1's condition holds for that system. Falsify: a blower-rpm `0` sample while `online` is `off` raises H4.

---

## 5. Deliverables

### D0: Commit the probe
`scripts/probes/hvac_health_indicators_probe.py` (read-only, `mode=ro`, stdout only) reproducing §2.1-§2.3, plus a JSON fixture `quality/tests/fixtures/hvac_health_probe_2026_12.json` of the per-system series the replay test uses (D4).

**Acceptance criteria**
- **Verify:** re-running the probe prints the §2.3 static-pressure p95 table within ±0.0005 psi for a window ending 2026-12-10.
- **Verify:** `grep -n "INSERT\|UPDATE\|DELETE\|mode=rw" scripts/probes/hvac_health_indicators_probe.py` is empty.
- **Test:** none (script).
- **Live:** n/a.

### D1: Short-cycle threshold by mode (Tier 1 slice, may ship first)
In `_on_zone_climate_state_change`, stamp the starting action with `on_since` (`_short_cycle_on_since[zone] = (ts, action)`) and compare the run with `SHORT_CYCLE_THRESHOLD_HEAT_S` (300) for `heating`, `SHORT_CYCLE_THRESHOLD_S` (600) for `cooling`. One metric, one count per zone per day (no per-mode baselines, §6 Q1). The INFO line gains `mode=`. The zone status / anomaly sensor gains a display attribute `short_cycles_today_by_mode` (counts per mode today). Update the state-of-play header in the same commit.

**Why one metric, not per-mode baselines:** with the heating threshold at 300 s a heating day produces 0-3 counts (§2.1), the same range as the cooling baseline (mean ~1.6-2.1). Per-mode metrics would need a second learning period every season change and a new metric name (orphan prune, 14-day relearn) for no detection gain. Parked design: per-mode metrics `short_cycle_rate_heat` / `_cool`; revival trigger: after one full heating season, the heating-day counts under 300 s differ from the cooling distribution enough that a combined baseline fires on normal heating days (≥ 3 ADVISORY+ rows on days with no URA preset flip in the zone).

**Acceptance criteria**
- **Verify:** a 9.8-min heating run does not increment; a 4-min heating run does; a 9-min cooling run does; a heat run that switches to cooling without idle is judged as heating.
- **Verify:** the `__short_cycles_today` side-key shape is unchanged (restore after restart still works; the tuple `on_since` is RAM-only like today).
- **Test:** `test_hvac_short_cycle_producer.py::test_heating_run_under_10min_not_counted_above_5min`, `::test_heating_run_under_5min_counted`, `::test_cooling_threshold_unchanged`, `::test_mode_switch_without_idle_uses_start_action`; mutation drill: swap the heat constant for the cool one → the first test fails.
- **Live:** the day after deploy, `anomaly_log` has no `hvac.short_cycle_rate` row for a zone whose IDU shows only `low` runs ≥ 9 min that day; HVAC log shows `HVAC short-cycle: ... mode=heating` lines only for runs under 300 s. Discriminator: under the old threshold the 12-08/09/10 pattern writes ≥ 1 row per day at z > 4; under the fix it writes none on days where the IDU runs are all ≥ 300 s.

### D2: Anomaly metric set: keep two, drop two
- `HVAC_METRICS = ["short_cycle_rate", "override_frequency"]`.
- Undeclare `zone_call_frequency` (remove the record_observation at `hvac.py:8266` and its block) and `comfort_deviation_hours`. `HVAC_SUPPRESSED_FROM_PERSISTENCE` and `HVAC_UNWIRED_METRICS` become empty frozensets (the security coordinator's empty-set precedent). The `load_baselines` orphan prune removes the two `metric_baselines` rows at the next boot.
- Comments in `hvac_const.py` and the `_record_anomaly_observations` docstring record each disposition and why.

| Metric | Disposition | Producer | Reason |
|---|---|---|---|
| short_cycle_rate | KEEP + D1 | `_on_zone_climate_state_change` → rollover emit | well-shaped daily count, 18 fires since 09-30 |
| override_frequency | KEEP | `_record_anomaly_observations` per tick | 4 fires / 90 d, well-shaped |
| zone_call_frequency | DROP | (removed) | degenerate, suppressed, never paged, no consumer |
| comfort_deviation_hours | DROP from detector, REPLACE by H7 | `hvac_health` | mostly-zero shape; z-score hair trigger (§3.3) |
| egress_pause_frequency | stays removed (11-06) | — | rare input |

**Acceptance criteria**
- **Verify:** detector coverage reads 2/2 metrics; sensor state is `nominal` / `learning` / a severity, never `partial` because of a declared-unwired metric.
- **Verify:** `test_v465_observability_gap.py::test_every_metric_is_wired_or_suppressed` passes with empty SUPPRESSED/UNWIRED sets (adjust the meta-test only if it assumes non-empty).
- **Test:** `test_anomaly_undeclare_dead_metrics.py` gains `test_hvac_zone_call_and_comfort_rows_pruned` (real `load_baselines` over a real DB, the 11-06 pattern).
- **Live:** `sensor.ura_hvac_coordinator_hvac_anomaly` attribute `metrics_active_ratio` = `2/2`, `metrics_silent` = `[]`; `metric_baselines` has no hvac `zone_call_frequency` or `comfort_deviation_hours` row after the restart. Discriminator: under a failed prune the rows remain and the ratio reads 2/4.

### D3: Adapter read verb `health_entities`
`Strategy.health_entities(hass, climate_entity) -> dict[str, str]` in `hvac_strategy.py`. Carrier: climate entity → its registry `device_id` → `er.async_entries_for_device` → map unique_id suffixes (`online`, `odu_status`, `idu_status`, `static_pressure`, `blower_speed`, `filter_remaining`, `indoor_unit_lockout`, `outdoor_unit_lockout`, `all_data_last_updated`) to entity ids, skipping disabled entries (reported as `entity_disabled`). Generic and ecobee return `{}`. The HVAC coordinator dedupes systems by `device_id` so two zones on one system share one evaluation. Cached per entity; refreshed on the Zone Manager zones-updated signal.

**Acceptance criteria**
- **Verify:** for the three live zones the map equals the §2 fixture (zone_1 → `sensor.office_b_*` + `sensor.study_b_..._blower_speed`).
- **Verify:** no `.platform` / brand string appears outside `hvac_strategy.py` (existing INV-F lint stays green).
- **Test:** `test_hvac_health_entities.py::test_carrier_resolves_by_device_and_suffix`, `::test_disabled_entity_reported_not_returned`, `::test_generic_returns_empty`, `::test_renamed_entity_id_still_resolves` (an entity_id with no system slug resolves by unique_id: proves no name guessing).
- **Live:** `sensor.ura_hvac_coordinator_hvac_health` attribute `systems` lists 3 systems with the entity ids above.

### D4: Health evaluator + indicators
New `domain_coordinators/hvac_health.py`: `evaluate(system_inputs, now, state) -> list[Episode]`, pure; per-(system, indicator) state `{first_seen, raised, cleared_since}` in RAM. Called once per full decision tick from `_run_decision_cycle` after `_check_carrier_freshness` (reuses its snapshot). Readings come from `hass.states` at the tick.

| id | Indicator (operator wording) | Condition (all knobs §5 D6) | Limit source | 7-day replay |
|---|---|---|---|---|
| H1 | "Carrier telemetry offline" | `online` ≠ `on` OR climate freshness `stale`, continuously ≥ `HVAC_HEALTH_OFFLINE_S` 3600 | fixed | 1 episode (12-08), grouped across systems |
| H2 | "Unit lockout" | `indoor_unit_lockout` or `outdoor_unit_lockout` = `on` (any duration) | fixed (the board's own flag) | entities disabled: `entity_disabled` |
| H3 | "Furnace not firing" | `hvac_action = heating` AND IDU `off` continuously ≥ `HVAC_HEALTH_HEAT_NO_FIRE_S` 600 | fixed | 0 (measured 0.0 min) |
| H4 | "Blower stopped while running" | IDU `low`/`high` or ODU `Stage N`, AND blower rpm < `HVAC_HEALTH_BLOWER_MIN_RPM` 100, continuously ≥ `HVAC_HEALTH_BLOWER_STOP_S` 300 | fixed | must be 0 |
| H5 | "Airflow restricted" (static pressure high) | median of static samples while the same stage ran over the last `HVAC_HEALTH_STATIC_WINDOW_S` 1200 (≥ 3 samples) > `HVAC_HEALTH_STATIC_REF_PSI[system][stage]` × `HVAC_HEALTH_STATIC_MARGIN` 1.25 | fixed reference table = §2.3 p95, committed | must be 0 |
| H6 | "Filter low" | `filter_remaining` ≤ `HVAC_HEALTH_FILTER_LOW_PCT` 10 (one alert per downward crossing) | fixed | 0 (lowest 70 %) |
| H7 | "Zone can't hold temperature" | mode heat/cool/heat_cool, preset not away/vacation, no live borrow (`hvac_excursion.live_token_for(zone)` is None), climate fresh, AND T < low − M or T > high + M (M = `HVAC_HEALTH_COMFORT_MARGIN_F` 3) continuously ≥ `HVAC_HEALTH_COMFORT_S` 3600 | fixed | 0 (max daily total 0.22 h at M 3) |

Rules:
- **Gating (INV-GATE):** H2-H7 stand down for a system while H1's condition holds or an input reads `unavailable`/`unknown`; a stood-down indicator's clock resets.
- **H5 reference table:** keyed by system `device_id` → stage label (`heat_low`, `heat_high`, `cool_1`..`cool_5`). A (system, stage) with no reference (or n < 10 in the probe: zone_1 `heat_high`, zone_3 `cool_2`) is skipped and shown `no_reference`. Fixed, not learned: a learned band would absorb a slowly clogging filter, the very fault H5 is for. Reference fixture is re-measured (D0 probe) at the next cooling season; that refresh is a reviewed constant change.
- **Episode:** raise → one `AnomalyEvent(coordinator="hvac", type="hvac.health.<id>", severity=ALERT-equivalent via the existing mapper, entity_id=<input entity>, payload={system, zone_ids, value, limit, stage})` through `store_event`, and one NM. Clear when the condition is false continuously for `HVAC_HEALTH_CLEAR_S` 1800; a cleared indicator may raise again. No NM on clear (the sensor shows it).
- **Grouping:** H1 on several systems in the same tick → one NM listing them.
- **Cap:** at most `HVAC_HEALTH_MAX_NM_PER_DAY` 6 health NMs per local day (rows still written). The cap reaching its limit is itself logged once.
- **Boot:** no indicator raises in the first `HVAC_HEALTH_BOOT_GRACE_S` 900 after setup (integration reload and restart storms put Carrier entities `unavailable`, §2.3 12-08).

**What the operator sees (NM, HIGH, title / message):**
- H1 "HVAC data offline": "URA has had no fresh data from the Upstairs, Back Hallway and Office B systems for 1 h 12 min. Health checks are paused until it returns. Check the Carrier app or the ha_carrier integration."
- H2 "Upstairs system locked out": "The Upstairs outdoor unit reports a lockout. Heating or cooling from it is stopped until the lockout clears. Check the thermostat's service screen."
- H3 "Upstairs furnace not firing": "Upstairs has called for heat for 12 min but the furnace has not started. Zone is 66 °F, set to 70 °F."
- H4 "Upstairs blower stopped": "The Upstairs system is running (heat, low stage) but the blower reads 0 rpm for 6 min."
- H5 "Upstairs airflow restricted": "Static pressure on heat low stage is 0.58 in WC, normal is up to 0.48. Usually a clogged filter or a closed register or damper."
- H6 "Upstairs filter low": "Filter life is at 10 %. Replace the filter."
- H7 "Upstairs can't hold temperature": "Upstairs has been 4 °F below its heat setting (70 °F) for 1 h 5 min while heating."
- Sensor `sensor.ura_hvac_coordinator_hvac_health`: state `ok` or `problem`; attributes `problems` (list of plain sentences as above), `systems` (resolved entities), `coverage` per system × indicator (`ok` / `entity_disabled` / `no_reference` / `stale`), `last_raised`.

**Acceptance criteria**
- **Verify:** INV-QUIET: replaying the D0 fixture yields exactly H1 × 1 (12-08, one grouped NM) and nothing else.
- **Verify:** each of H1-H7 fires on a synthetic series that crosses its limit and does not fire when the series stays one step inside (one pair per indicator; discriminating).
- **Verify:** INV-GATE: blower rpm 0 while `online` = `off` raises nothing but H1.
- **Verify:** H7 does not raise during a live borrow (pre-heat raising the low setpoint) or in `away`.
- **Test:** `test_hvac_health.py::test_replay_fixture_only_h1_dec08`, `::test_h{1..7}_fires_above_limit`, `::test_h{1..7}_quiet_inside_limit`, `::test_gate_stands_down_when_offline`, `::test_h5_skips_stage_without_reference`, `::test_clear_requires_1800s`, `::test_daily_nm_cap`, `::test_boot_grace`; drives the real `evaluate` and the real `store_event` path over a schema extracted from `database.py` (no hand-copied DDL).
- **Mutation drills (framing C style, builder runs them):** neuter the H1 gate in `evaluate` → `test_gate_stands_down_when_offline` fails; set `HVAC_HEALTH_STATIC_MARGIN` to 0.5 → `test_replay_fixture_only_h1_dec08` fails.
- **Live:** after restart + 15 min boot grace, `sensor.ura_hvac_coordinator_hvac_health` = `ok`, `coverage` shows H2 `entity_disabled` on all 3 systems (until the operator enables the lockout sensors), H5 `ok` for every stage with a reference; the HVAC log has no `hvac.health` raise; `anomaly_log` has no `hvac.health.*` row in the first hour. If a real Carrier outage occurs before the cycle closes, one H1 row + one NM appear after 60 min (discriminator: a gate failure would also show H3/H4/H7 rows in the same minute).

### D5: Health NM kill switch and sensor wiring
- Switch "HVAC Health Alerts" (`switch.ura_hvac_coordinator_hvac_health_alerts`, RestoreEntity, default ON). OFF = no health NMs; the evaluator, sensor and `anomaly_log` rows continue (so turning it back on shows what happened). Follows the HVAC switch label style (next free number prefix).
- Sensor registered with the other HVAC coordinator sensors, push-updated on `SIGNAL_HVAC_ENTITIES_UPDATE`.

**Acceptance criteria**
- **Verify:** switch OFF → a raise writes the row and sets the sensor, sends no NM; ON → next raise sends.
- **Test:** `test_hvac_health.py::test_kill_switch_blocks_nm_only`, `::test_switch_restores_state`.
- **Live:** both entities exist with the expected ids; switch reads `on`.

### D6: Numbers get knobs

| Knob | Value | Rung | Why / kill semantics |
|---|---|---|---|
| `SHORT_CYCLE_THRESHOLD_HEAT_S` | 300 | 1 (`hvac_const`) | measured: normal furnace runs ≥ 6.4 min p10, 0-3 runs/day under 5 min; equipment-protection semantics, change needs review. 0 = never count heating runs |
| `SHORT_CYCLE_THRESHOLD_S` (cool) | 600 | 1 (unchanged) | — |
| `HVAC_HEALTH_OFFLINE_S` | 3600 | 1 | longer than the 12-04 blips (≤ 32 min); ha_carrier full poll p95 120 min is not an outage while `online` is on |
| `HVAC_HEALTH_HEAT_NO_FIRE_S` | 600 | 1 | furnace ignition takes well under a minute; 0.0 min observed |
| `HVAC_HEALTH_BLOWER_MIN_RPM` / `_STOP_S` | 100 / 300 | 1 | running p5 ≥ 459 rpm; edges last < 1 sample |
| `HVAC_HEALTH_STATIC_REF_PSI` | §2.3 p95 table | 1 | measured fixture; refreshed by a reviewed change |
| `HVAC_HEALTH_STATIC_MARGIN` | 1.25 | 1 | 25 % over the observed p95 for that stage. Single samples do exceed it (cool 1 maxima reach 1.7-2.0 × p95, stage-transition spikes), which is why H5 uses a 20-min median; the D4 replay must show 0 H5 fires or the margin is re-set before ship |
| `HVAC_HEALTH_STATIC_WINDOW_S` | 1200 | 1 | ≥ 3 samples at p50 gap ~1 min, p95 26-44 min |
| `HVAC_HEALTH_FILTER_LOW_PCT` | 10 | 1 | operator-tunable later if asked; 0 = H6 off |
| `HVAC_HEALTH_COMFORT_MARGIN_F` / `_COMFORT_S` | 3 / 3600 | 1 | 0 fires in 7 days at 3 °F; catches the 212-min +8 °F zone_2 case |
| `HVAC_HEALTH_CLEAR_S` | 1800 | 1 | stops flap re-raises |
| `HVAC_HEALTH_MAX_NM_PER_DAY` | 6 | 1 | volume backstop |
| `HVAC_HEALTH_BOOT_GRACE_S` | 900 | 1 | restart storms |
| "HVAC Health Alerts" switch | ON | 3 (Switch) | operator mutes pages without losing the record |

No options-flow field is added (parsimonious config).

---

## 6. Open questions for the operator (each with the default I recommend)

1. **Short-cycle baselines already absorbed the 12-07..12-09 furnace counts** (variance ~8.8 on zones 2/3 vs ~4.6 before). Reset the three `short_cycle_rate` baselines so they relearn for 14 days? **Default: no reset.** The inflated spread only makes the metric less sensitive (z ≥ 4 needs ~14 short cycles instead of ~9); a reset blinds it for two weeks and is a DB delete. Revisit with HVAC-BASELINE-MAXSAMPLES-1.
2. **Enable the 6 lockout sensors** (`binary_sensor.*_indoor_unit_lockout` / `*_outdoor_unit_lockout`) in HA? This is the strongest "broken now" signal and needs no history. **Default: yes, enable them** (operator action in HA, no code; H2 shows `entity_disabled` until then).
3. **Filter alert** was dropped on 09-29 ("the Bryant app already reminds"); your 12-10 list includes filter. **Default: include H6 at ≤ 10 %**, one NM per crossing.
4. **Refrigerant and line voltage** (superheat, suction pressure/temperature, discharge, coil, line voltage): enable those 21 sensors so history starts accumulating? **Default: yes, enable them now; build their indicators after one probe once ≥ 20 running hours per stage exist** (cooling stages need summer). Parked as H8 with that trigger (§7).
5. **Should the short-cycle anomaly page you** (today it only writes a row)? **Default: no.** With D1 it becomes a slow trend signal; the health indicators carry paging.

---

## 7. Non-goals and parked items

- No wear-out trending, no drift detection on learned baselines, no reset-vs-nudge measurement (operator reframe). The 09-17 proposal's P2/P3/P4 stay out.
- No change to any HVAC decision, borrow, nudge, arrester gate or write site (INV-OBS). No change to `sensor.ura_hvac_carrier_freshness` or the Carrier reload logic.
- No cooling counterpart to H3 (cool call with ODU off): measured false sources (edge order, the 09-27 zone_1 23-min ODU false-off).
- No airflow-CFM indicator (CFM is the commanded target, not a measurement).
- No options-flow fields; no per-zone knobs.
- **H8 refrigerant / electrical PARKED.** Revival trigger: the operator enables the ha_carrier diagnostic sensors AND ≥ 20 running hours per (system, stage) are in the recorder; then re-run D0 for those signals and set fixed limits (line voltage may use a cited utility service-voltage range once the reporting cadence is known).
- **Per-mode short-cycle metrics PARKED** (trigger in D1).
- `anomaly_log.scope` is empty on HVAC rows (the `AnomalyEvent` has no scope field; zone lives in `payload`). Not changed here; adjacent card candidate for the orchestrator.
- ODU-stage running predicate (ARRESTER-GATE4-LOW-STAGE-THRESHOLD-1) stays parked.

---

## 8. Tier classification

- **D1 alone:** Tier 1 (one producer constant + its branch, display-only metric, 1-2 files). May ship first to stop the daily false critical.
- **D2-D5:** **Tier 2** (new module, new entities, new `anomaly_log` row types, NM). Not Tier 3: observe-only, no shared-primitive change, no value threaded through a decision state machine (INV-OBS). Not Tier 2-DB: no DAO or schema change; rows go through the existing `store_event`. Two framing-disjoint reviews: **A** correctness and edge cases (limits, gating, H7 borrow/away exclusions, adapter resolution by registry); **B** async/lifecycle/restart plus folded data-integrity (`anomaly_log` row shape and rate, orphan prune of the two dropped baselines, no write per tick, NM cap, boot grace, cache refresh on zone updates). Plus one adversarial plan review before build, and live validation written back into the README.
- HVAC state-of-play is updated in each shipping commit (D1: §2 short-cycle note; D2-D5: new section for health indicators + metric set).
