# Plan review: HVAC health indicators and anomaly metrics (REV 1)

**Plan:** `docs/planning/PLANNING_hvac_health_indicators_and_anomaly_metrics.md` @ `a1f847497` (develop).
**Review:** Tier 2 adversarial plan review + framing G (goal fidelity), 2026-12-10, ura-reviewer.
**Read first:** `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` read completely (header entries, §0-§12, §10 ledger C1-C39). No §10 claim is re-asserted here.

**Verdict: FIX-PLAN.** Three items need the operator: H-1, H-2 and M-6.

## What was verified (greps and reads, not trust)

| Plan claim | Result |
|---|---|
| Short-cycle producer `hvac.py:7899-8019`, single `on_since` per zone, start-action survives heat→cool without idle | HOLDS. `_on_zone_climate_state_change` `hvac.py:7900`; the idle→active branch at `:7955` and the active→idle branch at `:7963`, neither fires on active→active. Unavailable/unknown/missing `hvac_action` pops `on_since` (`:7929-7948`) |
| `record_observation` sites 8097 / 8266 / 8310 | HOLDS |
| Detector ctor passes `HVAC_UNWIRED_METRICS` | HOLDS, `hvac.py:1840` |
| `_check_carrier_freshness` per tick, snapshot with `stale` | HOLDS, `hvac.py:2371`, `:8776`, `:8859`; row built by `CarrierStrategy.freshness_row` `hvac_strategy.py:793` (unavailable → `stale False`, `:823`) |
| `_s10_notify` NM pattern | HOLDS, `hvac.py:4488` (tracked task, `coordinator_id="hvac"`) |
| `store_event` + orphan prune in `load_baselines` | HOLDS, `coordinator_diagnostics.py:1613`, `:1660-1753` |
| std floor 0.1 | HOLDS (docstring `coordinator_diagnostics.py:1257`) |
| `live_token_for(zone)` pure read | HOLDS, `hvac_excursion.py:624` |
| Zone → system by registry, suffixes exist | HOLDS on the live registry (`.storage/core.entity_registry` via Samba): each climate entity sits on the system device (`Office B`, `Up Hallway`, `Back Hallway`); siblings carry `<serial>_online`, `_odu_status`, `_idu_status`, `_static_pressure`, `_blower_speed`, `_filter_remaining`, `_all_data_last_updated`; the 6 lockouts read `disabled_by: integration`. Entity_id slugs differ per system (`office_b_*`, `study_b_..._blower_speed`, `thermostat_bryant_wifi_upstairs_*`), so a name-based resolver would fail; the plan's registry design is correct |
| Dropping `zone_call_frequency` / `comfort_deviation_hours` breaks no runtime reader | HOLDS for runtime. v9 (`scripts/ura_v9/pages.py:102,145`, `native/cards.py:319,498`, `model.py:129`, `views.py:287`) reads only the anomaly sensor STATE and `active_anomalies`; nothing reads `metrics_silent` / `metrics_active_ratio`. `manager.py:1193` and `coordinator_diagnostics.py:1018,1473` mention zone_call_frequency in comments only. Side effect: the sensor leaves `partial`, so the v9 Home "Needs you" row stops counting a permanent `partial` (good) |

## Findings

### HIGH

**H-1 (framing G, operator decision). The plan drops two anomaly metrics and wires none; the operator asked to "actually wire up all the right metrics".** D2 (`PLANNING...:180-197`) ends with 2 of the 4 metrics and adds no new one. Removing the degenerate `zone_call_frequency` is well argued, and moving comfort to a fixed limit (H7) is defensible on the measured shape (§3.3). But the result is a smaller metric set in answer to a request for a fuller one, and §6 never asks the operator about it. That is a silent scope change. The plan also never lists candidate metrics the data could support as daily z-score series. Two examples: daily runtime hours per zone (or per heating/cooling degree-day), and daily cycle count per zone (all runs, not only short ones). Both are well-shaped daily counts like `short_cycle_rate`, and both detect a change before a hard limit trips. Fix: add a §3 table of candidate metrics with the measured shape for each (mean/std from the D0 probe), give each a KEEP/ADD/DROP verdict, and add §6 Q6: "Drop zone_call_frequency and comfort_deviation_hours (comfort moves to H7) and add <X, Y>? Default: ...".

**H-2 (framing G + measure-before-build). H7 "zone can't hold temperature" is fitted on 7 December days and will page after summer recoveries.** H7 (`:219`) fires on T outside [low − 3, high + 3] for 60 min, excluding only away/vacation, borrows, stale data and the wrong modes. The probe window (`:72`) has no cooling recovery. Live Away is 68-80 and Home is 70-76 (state-of-play 2026-11-12 entry; §9.9 "Holding Away 68-80"). Take a summer away→home flip at T = 80: T sits 4 °F above the new high + 0, which is 1 °F past the margin, while a 3-ton unit pulls the house down. Any recovery slower than 1 °F in 60 min then pages. That is plausible on a Texas afternoon, and the same applies to sleep→home. "0 fires in 7 days" (`:270`) does not test this. The "212-min +8 °F zone_2 case" cited in the knob table (`:270`) is not in §2, so it cannot be checked. Fix: start the H7 clock at the later of "left the band" and the last band change (preset or setpoint change), and/or require T not to be moving toward the band. Pull a summer window from the URA DB or recorder statistics (long-term statistics keep hourly mean temperature) before setting M and the 60 min. If no summer data exists, say so and ship H7 with the band-change rule.

**H-3 (restart). Episode state, the "one alert per crossing" latch and the daily NM cap are RAM-only, so every restart re-pages every standing condition.** D4 (`:209`, `:224-227`) keeps `{first_seen, raised, cleared_since}` in RAM. A filter at ≤ 10 % (H6), an enabled lockout (H2), a standing static-pressure fault (H5) or H7 raises again 15 min after each boot. The cap also resets, so a restart storm (memory: 8 restarts = 8 setups) gives up to 8 × N pages. The boot grace (`:227`) only delays this. The repo already solved the same problem: `room_entities.py:118-123` keeps a persisted page latch "so a restart storm on one day would page again each boot" (review B-LOW). HVAC already persists side-keys in `_zone_state_store` (`__short_cycles_today` `hvac.py:2554`, `__interrupt_latch`). Fix: persist raised episodes per (system, indicator) and the per-day NM count in a side-key, restore at boot, and add tests `test_restart_does_not_repage_standing_condition` and `test_cap_survives_restart`.

**H-4 (portability). The H5 reference table is keyed by this install's registry `device_id` and committed as a rung-1 constant.** `:223`, `:266`. A `device_id` is a random per-install UUID, so on any other home (Wigton is already planned) every H5 cell reads `no_reference` and H5 never works. The plan offers no way for that install to get references besides a code change. Memory rule: portability is imperative, never park a portability fix. Fix: capture the reference per system at runtime once, from the first N qualifying runs per stage, freeze it (persisted, never re-learned, so it cannot absorb a slowly clogging filter, the plan's stated reason for fixed values), and give the operator a re-baseline button after a filter change. Or key by serial plus model, with the probe output committed only as the acceptance fixture for this house. Either way the evaluator code must not hold this house's ids.

### MEDIUM

**M-1. D2 understates the tests it breaks.** The plan names only `test_every_metric_is_wired_or_suppressed` (`:195`, at `test_v465_observability_gap.py:834`). These also hard-assert the current membership: `test_v465_observability_gap.py:107` (zone_call_frequency must be suppressed, `:137`), `:156` (comfort_deviation_hours must be suppressed, `:185`), `test_anomaly_coverage_ctor_wiring.py:94` and `:137` (`HVAC_UNWIRED_METRICS == frozenset({"comfort_deviation_hours"})`), and `test_hvac_short_cycle_producer.py:395-396`. The last one regex-parses `frozenset\(\{...\}\)`; an empty `frozenset()` makes the match None, so the test fails at `assert m is not None`, not at the membership line. The plan must list each test and say how it changes (retire, invert, or re-anchor on the new disposition) so the builder does not "fix" them by weakening them (Bug Class #62).

**M-2. The `anomaly_log` row shape contradicts the `AnomalyEvent` contract.** `:224` puts `value, limit` in `payload`. `anomaly_event.py` says payload is "categorical/relational context only ... Do NOT put metric values here"; values go in `observed_value` / `expected_mean`. The plan also omits the required `anomaly_type` (`AnomalyType`, e.g. `POINT_IN_TIME` or `REGIME_SHIFT`) and `detected_at`, writes no `recovery_at` on clear, and "ALERT-equivalent via the existing mapper" is vague (`map_diag_severity` maps z-score classifier buckets; a fixed limit should name `AnomalySeverity.ALERT` directly). Fix: specify every field. The plan's consumer list (`:144`) also omits `URARecentAnomaliesSensor` (`sensor.py:17918`, counts all `anomaly_log` rows), which will now count health rows. Add it to the consumer list.

**M-3. H5's "median of samples over 1200 s, ≥ 3 samples" cannot be computed from "readings from `hass.states` at the tick".** `:209` vs `:217`. With a 5-min tick and static-pressure update gaps up to p95 26-44 min (`:111`), tick sampling counts one stale value several times. Fix: keep samples only when `last_reported`/`last_updated` advances (a per-entity ring), or subscribe to the entity. Set the minimum sample count on distinct readings. Also, `n < 10` samples (`:223`) from 1-2 runs in December is too thin for `cool_3/4/5` (n 11/16/52, zone_2 only). Count runs, not samples.

**M-4. H3 and H4 do not require a fresh reading, and continuity is sampled at 5-min ticks.** H4 (`:216`) fires on rpm < 100 for 300 s. If the blower sensor stalls on its pre-start `0` (the plan gives the rpm gap p50 0.4 min but no p95), H4 pages falsely. H3 has the same exposure through the IDU sensor. "Continuously ≥ N s" judged from two tick samples misses a recovery between ticks. Fix: judge continuity from the entity's `last_changed`, and require the reading to be newer than the stage start (or newer than X s). Report blower and IDU gap p95 in §2.3.

**M-5. The D3 cache misses entity enable/disable, the exact path §6 Q2 and Q4 ask the operator to take.** `:200` refreshes "on the Zone Manager zones-updated signal". Enabling the lockout or refrigerant sensors changes the entity registry and reloads ha_carrier, with no zones-updated signal. H2 would read `entity_disabled` until restart, which fails the D4 Live criterion once the operator says yes to Q2. Fix: re-resolve on `er.EVENT_ENTITY_REGISTRY_UPDATED` for the cached devices, or per tick (`async_entries_for_device` is a cheap in-memory index). Add a test that enables an entity and expects the map to pick it up.

**M-6 (framing G, operator decision). H8 parks line voltage on reporting cadence, against "regardless of update speed".** `:297`: "line voltage may use a cited utility service-voltage range once the reporting cadence is known". The operator said the data tells us when something is wrong regardless of update speed. Line voltage has a standard fixed limit (ANSI C84.1 service range) that needs no history. Parking refrigerant is defensible: the compressor does not run on furnace heat, so no cooling-stage refrigerant data can exist until spring. Fix: split H8. H8a line voltage gets a fixed cited range, gated on the entity being enabled, built now. H8b refrigerant stays parked with its trigger. Ask the operator.

**M-7 (framing G). A "something is wrong now" indicator the data supports is missing: rapid cycling.** D1 keeps short cycling as a next-day z-score with no paging (§6 Q5). Real-time rapid cycling (e.g. ≥ 4 runs under the mode threshold within 60 min) is the classic health indicator, and §2.1 already measures its base rate (0-3 per zone per DAY under 300 s). Also consider "call running far too long" (a single heating or cooling run above a measured p99.9, e.g. > 3 h), which the run-length data in §2.1 supports. Offer both as H9/H10, or justify leaving them out.

**M-8. INV-QUIET's replay cannot reproduce H1's second leg.** H1 is `online ≠ on OR climate freshness stale`. Freshness comes from `last_reported` age (`hvac_strategy.py` ~831, `DEFAULT_HVAC_CARRIER_STALE_MAX_AGE_S` 900). The D0 fixture is built from recorder states, so the replay proves only the `online` leg. H1 also overlaps the existing once-per-day LOW `carrier_stale_age_only` NM and the reload NMs (`hvac.py:8936-8955`, `:9185-9196`). Fix: include `last_reported_ts` in the fixture (the recorder `states` table carries it) or drop the freshness leg from H1, and state how H1 and the existing Carrier stale NMs divide the work.

### LOW

- **L-1.** D1 changes `_short_cycle_on_since` values from datetime to `(ts, action)`. `test_hvac_short_cycle_producer.py:884` seeds a bare datetime, so name that test as needing an update. `short_cycles_today_by_mode` (`:170`) is RAM-only, while the total is persisted (`__short_cycles_today`), so after a restart the two disagree. Persist by-mode counts in the same side-key or document the gap.
- **L-2.** Pre-existing, not this cycle: an AC nudge (S5 raises the cool setpoint for 2 min) can end a cooling run, and D1 counts that as a short cycle. Note it in §7 so the per-mode revival trigger ("no URA preset flip") also excludes nudges.
- **L-3.** State-of-play §9.9 says zone_1 `hvac_action` "is useless (cooling on every row)". The plan's probe shows zone_1 heating runs agreeing with the IDU (p50 9.8 vs 10.0 min). Record in the state-of-play that §9.9's claim no longer holds on ha_carrier 3.3.2 (or scope it to 09-26), since H3, H7 and D1 rely on `hvac_action`.
- **L-4.** H1 grouping (`:225`) only joins systems that raise in the same tick. Per-system clocks that start one tick apart give two NMs. Group on "raised within one tick of each other", or aggregate H1 per integration entry.
- **L-5.** H7 under a single-setpoint mode (`heat`/`cool`) has no `target_temp_low/high`. Define the band (use `temperature`). B1 normally holds `heat_cool`, but the plan lists heat and cool as eligible modes.
- **L-6.** The suffix match in D3 should be exact (`unique_id == f"{serial}_{suffix}"`, serial taken from the climate entity's own unique_id, restricted to the same `device_id`), not "ends with". Otherwise a future suffix such as `outdoor_unit_online` could collide.
- **L-7.** Mark `systems` / `coverage` as unrecorded attributes (recorder churn precedent, state-of-play 2026-10-20 entry).
- **L-8.** The new health sensor is not on v9. The NM covers paging, but the operator's dashboards will not show "problem". Card a v9 "Needs you" row for it. Separately, pre-existing: `pages.py:102` tests `an!=='normal'`, but the sensor emits `nominal`, so the Watch tile always renders orange. Worth a card.

## Checks requested by the orchestrator

| Check | Result |
|---|---|
| Institutional-context section complete | Mostly. Missing: the persisted page-latch precedent (`room_entities.py:118`) and `URARecentAnomaliesSensor` as an `anomaly_log` consumer |
| Prior-art REUSE claims real | Yes, all cited symbols exist and do what is claimed (table above) |
| Invariants falsifiable | INV-OBS, INV-SC and INV-GATE yes. INV-QUIET only partly (M-8) |
| Short-cycle producer sites | One producer (`hvac.py:7900`), one rollover emit (`:8021`, sole path), one persisted side-key (`:2554`). Plan's list complete |
| Consumers of the metric set / sensor state | Runtime: the detector, `hvac.get_anomaly_status` `:8370`, v9 (state + `active_anomalies` only). Tests: M-1 list. Nothing breaks at runtime |
| Knob ladder | Every number is named with a rung. The H5 table rung is wrong for portability (H-4) |
| Acceptance criteria discriminate | D1/D2 yes. D4's Live criterion is blocked by M-5 once the operator enables the lockouts |
| Registry-not-names | Design correct (D3, `test_renamed_entity_id_still_resolves`). See L-6 |
| Restart behaviour | Boot grace present. Episode state and NM cap not persisted (H-3) |
| D1 edge cases | heat→cool without idle → judged by the start action over the whole run (correct per spec). Preset flips do not touch the producer. Unavailable gaps drop the run (`:7929-7948`). Nudge-ended runs counted (L-2, pre-existing) |

## Operator decisions needed

1. **H-1:** the anomaly metric set. Confirm dropping `zone_call_frequency` and `comfort_deviation_hours` (comfort → H7), and choose which new daily metrics to wire (candidates: runtime hours per zone, cycles per zone per day).
2. **M-6:** build line-voltage health now with a fixed cited range (H8a), keeping refrigerant parked.
3. **M-7 (optional):** add rapid-cycling and long-run indicators.

## Summary

| Severity | Count |
|---|---|
| CRITICAL | 0 |
| HIGH | 4 (H-1 goal fidelity, H-2 H7 season blindness, H-3 restart re-paging, H-4 portability) |
| MEDIUM | 8 |
| LOW | 8 |

Bug classes: restart-unsafe RAM latch (H-3); hollow test anchor risk on weakened meta-tests (#62, M-1); payload shape contract (M-2); stale data source (#7, M-3/M-4); silent scope change (framing G, H-1/M-6); measured-window seasonality (H-2).
