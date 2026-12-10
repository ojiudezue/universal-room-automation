# Plan re-review: HVAC health indicators and anomaly metrics (REV 2)

**Plan:** `docs/planning/PLANNING_hvac_health_indicators_and_anomaly_metrics.md` @ `8ef68d4f7` (develop).
**First review:** `plan_review_hvac_health_indicators_and_anomaly_metrics.md` (FIX-PLAN, 4 HIGH / 8 MED / 8 LOW).
**Review:** Tier 2 adversarial plan re-review + framing G, 2026-12-10, ura-reviewer. Read-only.
**Read first:** `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` read completely (header entries, §0-§12, §10 ledger C1-C39). No §10 claim is re-asserted.

**Verdict: FIX-PLAN.** 2 HIGH (H7 recovery threshold, H10 cold-weather limit), 5 MEDIUM, 7 LOW. Everything else from REV 1 is fixed.

## Job 1: were the REV 1 HIGH/MEDIUM findings actually fixed?

| REV 1 | Status | Evidence |
|---|---|---|
| H-1 wire the right metrics | FIXED | §3.5 candidate table with measured shapes; D3 adds `cooling_kwh_per_cdh`; drops operator-confirmed (top table) |
| H-2 H7 summer recoveries | **PARTIAL, see R-H1** | §2.4 measured, band-change clock added, but the recovery rate (0.5 °F/h) sits above the measured median fall |
| H-3 restart re-paging | FIXED (residual R-M3) | D5 Persistence: HA `Store`, `room_entities.py:118-130` pattern verified (`Store(hass, 1, PAGE_LATCH_STORE_KEY)`); INV-RESTART tests named |
| H-4 portability of H5 | FIXED | D6 runtime capture, freeze, re-baseline button; INV-PORT test |
| M-1 broken tests | FIXED | D2 table names each test and its re-anchor; none weakened |
| M-2 event contract | FIXED | every field named exists on `AnomalyEvent` (`anomaly_event.py:178-245`: `coordinator`, `type`, `severity`, `anomaly_type`, `detected_at`, `payload`, `observed_value`, `expected_mean`, `expected_std`, `z_score`, `sample_size`, `entity_id`, `recovery_at`); payload categorical; `URARecentAnomaliesSensor` added to consumers (§3.4) |
| M-3 H5 sampling | FIXED | per-entity rings of distinct readings; run-based capture |
| M-4 freshness / continuity | FIXED (caveat R-L1) | durations from `last_changed`; H3/H4 require fresh, post-stage-start readings |
| M-5 cache on enable | FIXED | D4 refresh on `EVENT_ENTITY_REGISTRY_UPDATED` + test `::test_enable_entity_picked_up_without_restart` |
| M-6 line voltage | FIXED | H8. Limits match ANSI C84.1 Table 1 (Range A service 114-126 V, Range B 110-127 V on a 120 V base, doubled for 240 V = 228-252 / 220-254). Checked against the standard's table values as I know them and the plan's cited utility reproductions; not re-fetched in this pass |
| M-7 rapid cycling, long runs | FIXED for H9; **H10 see R-H2** | |
| M-8 H1 vs Carrier NMs | FIXED | H1 = `online` only; reload-ineffective day skips the H1 NM |

Also verified for the new D4: ha_carrier 3.3.2 builds every system entity unique_id as `slugify(f"{system_serial}_{suffix or entity_name}")` (`ha_carrier/entity.py:108-109`); `OutdoorTemperatureSensor` has no suffix, so its unique_id is `<serial>_outdoor_temperature` (`sensor.py:811-832`), state_class MEASUREMENT, native °F. Lockout binary sensors use suffixes `outdoor_unit_lockout` / `indoor_unit_lockout` and read `None` (unknown) when the unit block is missing (`binary_sensor.py:256-262`), which INV-GATE covers. The exact-suffix design works.

## Job 2: findings on the new surfaces

### HIGH

**R-H1. H7's recovery rule still pages on ordinary summer recoveries (REV 1 H-2 not closed).** D5 H7 (`PLANNING...:288`) raises when T has not moved toward the band by ≥ 0.5 °F over the last hour. The plan's own §2.4 (`:155-159`) measures the hourly fall when ≥ 78 °F at p50 **0.62 / 0.44 / 0.39 °F** for zones 1/2/3. So on zones 2 and 3 the median summer hour is "not recovering" by this rule. The D8 rationale (`:357`) says as much: "0.5 calls a slower zone 'not recovering' only after an hour past the band change". That hour is exactly the case H-2 described (Home flip at 82 °F, band high 76 + 3 = 79). Repro: summer, zone_3, house away→home at 15:00, T 82, band [70,76]. The band-change clock starts 15:00. At 16:00 T = 81.6 (fall 0.4, the zone_3 median). Outside 79 for 60 min, progress 0.4 < 0.5, so it raises and sends a HIGH NM. The §2.4 rate is also the wrong number: it pools idle Away hours (unit off at an 80 setpoint) with active cooling, so it says nothing about the fall while the unit runs. Fix: make "not recovering" a fault signature, not a speed: (a) require the unit to be running (`hvac_action` cooling/heating) for the whole hour, and (b) progress ≤ `HVAC_HEALTH_COMFORT_MIN_RECOVERY_F_PER_H` ≈ 0.1 (flat or moving away), or set the threshold from the cooling-run temperature slope in the 7-day states window (37 zone_1 / 35 zone_2 cooling runs exist) and state its percentile. Add the test case "summer recovery at the measured p10 fall while cooling stays quiet".

**R-H2. H10 (heating run > 90 min) is unmeasured for cold weather and will page on legitimate cold days.** `:291`, D8 `:360` ("9 × the heating p90"). The only heating data is 7 mild December days (HDH 296-354 per day, i.e. a daily mean around 50-53 °F). The units have low and high heat stages (§2.3), and a staged Infinity system runs low stage long in cold weather by design. The plan left out cooling long runs for this same reason ("run long by design", `:291`). On a 25 °F Texas freeze (HDH ~960 per day, about 3× the probe days) or a morning recovery from a sleep setback, a 90-min run is plausible behaviour, not a fault. No data in the plan rules it out, and states keep 7 days, so it cannot be measured until a cold spell. This is the H-2 failure class again: a fixed limit fitted to one week of one season. It is also outside the operator's ask (a reviewer suggestion that became an orchestrator default). Fix, one of: (a) gate H10 on outdoor temperature (only above a cited balance point, e.g. outdoor ≥ 40 °F, where a 90-min furnace run is abnormal); (b) make H10 display-only (sensor problem line, no NM) with a revival trigger of ≥ 10 days with HDH ≥ 600 in recorded `runtime_today_by_mode`; or (c) drop H10. Recommend (b).

### MEDIUM

**R-M1. D3's statistics reads run in the wrong place.** D3 (`:256-257`) reads hourly statistics "at the local-day rollover (... `_emit_and_reset_short_cycles`, generalised)". That hinge is awaited inside the decision tick (`hvac.py:2337`) under the decision-cycle lock. A recorder-executor read there holds every thermostat decision until the recorder queue answers, and the 180-day seed "at boot" can run before the recorder is ready. Fix: run the rollover read and the seed as one tracked background task (cancelled at teardown), started after HA has started. Record only the result under the hinge's date guard. Cite the in-repo precedent as REUSE: `energy_rte_measure.py:242-250` (`get_instance(hass).async_add_executor_job(statistics_during_period, ..., "hour", units, types)`), plus `hvac_override.py:1889` for an HVAC-side executor read. Neither is listed in §1.3.

**R-M2. D3 breaks on two legal configurations (portability).** (a) **Units:** D3 converts W by hand and compares the mean with 65 °F. Long-term statistics are stored in the sensor's display unit, and a metric HA install shows the Carrier outdoor sensor in °C. CDH then comes out near 0 every day and the metric is never fed. Fix: pass `units={"temperature": "°F", "power": "kW"}` to `statistics_during_period` (the precedent passes `{"energy": "kWh"}`) and drop the hand conversion. (b) **Energy-class load sensor:** the AC load sensor selector accepts `device_class=["power", "energy"]` (`config_flow.py:11563-11568`). An energy sensor has `sum`, not `mean`, so D3 returns nothing for that zone with no reason given. Fix: branch on the statistic metadata (`mean` for power, the hourly `sum` change for energy) and add `::test_energy_class_load_sensor`.

**R-M3. A gated input can clear a raised episode, which re-pages after every Carrier outage.** The Gate rule (`:294`) says H2-H10 "stand down ... their clocks restart". The Clear rule (`:296`) clears after the condition is false for 1800 s. The plan does not say whether "stood down" counts as false. The fixture has `unavailable` for 298 min on 12-08 (§2.3). If gating reads as false, a standing H2/H5/H7 episode clears during the outage, re-raises after it, and writes a second row and NM. That is the restart re-page H-3 fixed, coming back through outages. H6 is covered by its crossing latch; the others are not. Fix: while gated, freeze both the raise and the clear clocks and keep a raised episode raised. Add `::test_outage_does_not_clear_or_repage_raised_episode`.

**R-M4. The seed has side effects and a double-count edge.** (a) `record_observation` z-scores each observation and calls `self._anomalies_today.increment()` before updating the baseline (`coordinator_diagnostics.py:1357-1396`). Once n ≥ 14 during the seed, every historical day with z ≥ advisory bumps today's anomaly counter. `clear_active_anomalies_filtered` (`:1842-1880`) clears the active list but not that counter (§2.5: 4-6 days per zone at abs z > 2). Fix: seed through a baseline-only path (a `seed=True` flag that skips the check, or the baseline's own `update`). Test `::test_seed_does_not_count_anomalies_today`. (b) If the boot that seeds falls after midnight with the rollover still pending (persisted tracker date = D-2, so D-1 is not yet emitted), the seed includes D-1 and the hinge then records D-1 again. Fix: end the seed window at the last day the hinge has already emitted (tracker date − 1), or keep a per-scope last-recorded date.

**R-M5. On an install with no qualifying zone, the anomaly sensor reads `partial` forever.** D3 "Missing inputs" (`:258`) keeps the metric declared with coverage `never_fed`. `never_fed` is a blind reason, and `get_sensor_state` returns `partial` whenever any declared metric is blind (`coordinator_diagnostics.py:1314-1340`, step 3). An ecobee install (Wigton) or a Carrier install with no load sensor therefore reads `partial` permanently. That brings back the D2 problem this plan is fixing (`:251`: "the sensor never reads `partial` because of a declared-unwired metric"). Fix: declare `cooling_kwh_per_cdh` at the detector constructor only when at least one zone has both inputs, and keep the per-zone reason on the health sensor's `coverage`. Note that `HVAC_METRICS` is a module constant today, so say how the constructor list is built. Note also that a single-zone `no_load_sensor` beside qualifying zones is fine, because the best scope is `ok`.

### LOW

- **R-L1.** H2/H3 freshness depends on how often ha_carrier refreshes `last_reported` live. The recorder does not write a row on a `last_reported`-only update, so §2.3's "recorder rows carry `last_reported_ts`" does not show the live refresh rate. Lockouts arrive only in diagnostic websocket messages (`ha_carrier/binary_sensor.py:235-238`). If `last_reported` on the lockout or IDU entity refreshes less often than every 900 s, H2/H3 never raise (a silent producer). Before build, read `last_reported` twice by REST about 15 min apart on all six lockouts and the three IDU entities. Also give H2 a named freshness limit (it says "reading fresh" with no knob).
- **R-L2.** D4/D5 say listeners are "re-subscribed" but not torn down. Name the unsub list: per-entity state listeners, the `EVENT_ENTITY_REGISTRY_UPDATED` listener, the D3 task, and the Store flush on unload. Add `::test_teardown_unsubscribes_all`.
- **R-L3.** H8 "outside Range A only shows on the sensor". The live value is 252 V, the edge of Range A, so make Range A an attribute and keep the sensor state `ok`. Otherwise the state flaps to `problem` at 253 V.
- **R-L4.** H7's band comes from the climate entity's setpoints, which follow the STATUS feed (§5). §9.9 records the status feed reading `home 70-76` for hours while the unit held Away 68-80. A flapping feed keeps restarting the band-change clock (quiet). A status feed stuck on `home` would page. Note this in §8 as a known false source.
- **R-L5.** Store load failure (corrupt JSON) is unspecified. Start empty with one WARNING (accepting one re-page), and prune episodes and references for serials no longer resolved.
- **R-L6.** The H7 recovery rule needs an hour of `current_temperature` per zone, but D5's ring inputs list only Carrier entities. Add the climate entity's temperature to the ring set.
- **R-L7.** H9 needs a short-run end-time ring "appended in the D1 producer branch", but D1 is a separate Tier 1 build (`91534d6ca`). State whether D1's branch adds the ring or the D5 builder edits `hvac.py`'s producer, so the two builds do not collide.

## Framing G (goal fidelity)

Operator: health indicators that "tell us when something is wrong, regardless of update speed"; anomaly: "actually wire up all the right metrics"; "tackle all 3".

- The anomaly side is faithful: a candidate table, one measured metric added, operator-confirmed drops, and the heating counterpart parked with a trigger. D3 is the costliest new ingredient, and it gives no observation until CDH ≥ 40 days return (about April). It is still the one metric the data supports, so it is in scope.
- The health side is faithful to "something is wrong now": fixed limits, no wear trending, no reset-vs-nudge.
- One drift point: **H10** came from a reviewer suggestion and became an orchestrator default. It is the only check whose limit has no measured basis for the season where it matters (R-H2). Demote or gate it. H9 has a measured base rate and stays.
- Not bloated otherwise. The plan adds 3 entities, 1 module, 1 adapter verb and 1 Store, and no options-flow field.

## Verdict

**FIX-PLAN.** Must fix before build: R-H1, R-H2, R-M1 to R-M5. The LOWs can go into builder notes.

| Severity | Count |
|---|---|
| CRITICAL | 0 |
| HIGH | 2 |
| MEDIUM | 5 |
| LOW | 7 |

Bug classes: measured-window seasonality (R-H1, R-H2); blocking I/O under the decision lock (R-M1); portability / unit handling (R-M2, R-M5); restart/outage-unsafe latch (R-M3); computed side effect not consumed (seed counter, #53-adjacent, R-M4); stale data source #7 (R-L1); untracked listeners (R-L2).
