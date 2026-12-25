# AUDIT: Enphase cloud-write failure prior art (EC-ENPHASE-CONNECTIVITY-RESILIENCE-1)

Run Fri 2026-12-25 06:55 CST (`date`). Read-only prober. HVAC/presence state-of-play not read (not touched).
Sources: code on develop; kanban.data.yaml card (python-loaded); memory + .vibememo 472; URA DB `anomaly_log` / `notification_log` / `ura_activity_log` (ssh ha, sqlite -readonly); HA recorder `home-assistant_v2.db`; Loki 192.168.13.74:3100 (since 12-05 only).

## Answer first
- Detection and paging are extensive and live. Retry is a fixed 5-min re-send with no backoff, no episode collapse and no strategy change. Nothing reads the cloud-health sensors. The outcome-witness (R3), the R2 follow-up (repair-issue listener, retry rules) and the token alert (R5) were planned and never built.
- The 12-23 502/503 episode cost nothing measurable. The real, repeated problem is different: cloud-accepted switch writes rolled back 5-10 min later, 8 page episodes since 11-24, and a possible 9th at 12-25 03:28-03:33.
- Recommendation: config-only first (gateway/cloud checks), then one small Tier-2 build (episode collapse on the existing governor and verifier). No new write path.

## (A) What exists

| # | Mechanism | Where | Status | Evidence it fired |
|---|---|---|---|---|
| A1 | Write-failure capture: a raised service call becomes `STATUS_DISPATCH_FAILED`, anomaly `battery_write_failed` (every failure), and NM HIGH "Battery command failed" (one per surface per day) | `energy_write_verify.py:1665-1735`; tap `energy.py:11949-11972`, called from the CFG branch `energy.py:11890-11905` | live (shipped in EC p1 bundle B2) | 26 rows 10-12..12-24. Since 12-16 the exception is `ClientResponseError`, 22 rows, charge_from_grid, 12-16..12-23 (anomaly_log context_json). 2 `ClientConnectorDNSError` 12-08. |
| A2 | `control_change_pending` treated as DEFERRED: no page, one coalesced anomaly per episode | `energy_write_verify.py:76-80, 1690-1707`; `energy_battery.py:9194-9198`; `energy.py:11859-11866` | live | 25 `battery_write_deferred` rows 10-27..12-19 |
| A3 | Write churn trip-wire (more than 12 writes per surface per hour: anomaly plus HIGH NM, once per day) | `energy_write_verify.py:1742-1775`; knobs `energy_const.py:747-749` | live | 11 `battery_write_churn` rows 11-01..12-23; 12-23 10:07Z page |
| A4 | Write verifier (cloud oracle vs commanded; NOT-APPLIED / REVERTED / CLOUD_STALE; CRITICAL after 3600 s) | `energy_write_verify.py` (STATUS_* at :55-80; `WRITE_VERIFY_NM_CRITICAL_AFTER_S` `energy_const.py:614`; window 900 s `:481`) | live | `write_verification_failed` 21 rows, `write_reverted` 26 rows (10-27..12-23). notification_log 30 d: 119 CRITICAL "Envoy write ..." rows. |
| A5 | Pending-write ladder (retry at 900/1800/3600 s, 3 attempts, then STAND-DOWN with 3 h cool-off, plus `force_redispatch`) | `energy_const.py:715-726`; `energy_write_verify.py:2830-2900`; `energy_battery.py:9150-9200` | live, reserve surface only (no CFG surface) | `pending_write_stuck`: 4 rows in the last 60 d (10-29..11-19). Dormant since the witness fix. |
| A6 | `cloud_write_leg_unavailable`: 3 consecutive unavailable-oracle cycles, then a HIGH page and a 6-cycle backoff | `energy_write_verify.py:740-800` | live | 0 rows in 60 d. 12-23 did not trip it (the oracle entity stayed readable). |
| A7 | `hardware_noncompliance` detector (reserve only) | `energy_write_verify.py:2010, 2656-2675` | live | 0 rows in 60 d |
| A8 | Reserve-verifiable gate for the blind-window EVSE guard (`CONF_RESERVE_VERIFIABLE_MAX_AGE_S=600`, 0 = emergency backout) | `energy_const.py:2900`; `energy_write_verify.py:318-364`; memory `reference_ec_reserve_verifiable_backout_knob` | live | `DISPATCH_FAILED` is not OK, so it reads not verifiable. Cloud-write health is not wired to anything else. |
| A9 | Reserve write governor (dispatch history rows, WriteStatus FAILED/DEFERRED, restart ledger) | card EC-RESERVE-WRITE-GOVERNOR-1 done v5.103.66; `energy_battery.py:9200+` | live | D5 status mapping at `:9194-9198` |
| A10 | Reserve oracle phase 2: local witness, CLOUD_STALE downgrade, stale-cloud false-CRITICAL guards | v5.103.89, v5.103.95 (card INSTANCE_2026_10_22..11_14) | live | 4 false CRITICALs 10-24..10-31, none since 11-01 |
| A11 | CFG self-heal re-read guard (EC-CFG-SELFHEAL-FALSE-CRITICAL-1) | done v5.108.11 | live | 8 "self-heal loop: charge_from_grid" rows 12-16..12-23 (page counts, not false pages) |
| A12 | CFG self-heal re-dispatch (`current_cfg is not True` with intent ON re-sends turn_on every tick; suppressed while telemetry degraded) | `energy_battery.py:8715-8775` | live | the cause of the fixed 5-min cadence |
| A13 | SOC source failover (native, stream, LKG, cloud) and EVSE blind-window guard | `PLANNING_ec_source_failover_class.md`; card ENVOY-STREAM-SOC-TIER-1 done v5.103.93 | live, for telemetry, not for writes | n/a to write failures |
| A14 | Dormant local write failover (`_write_failover_by_surface`) | `energy_battery.py:752, 1135`; `energy_write_verify.py:2984-2989` | dormant and obsolete (local writes gone since fw 8.2.4225); planned for retirement in R6, not done | n/a |
| A15 | Paging model: CRITICAL repeats about every 5 min on 4 channels while unacked | NM (card NM-ALERTS-SIMPLICITY-1, NM-REPEAT-SCHEDULE-GENTLE-1 at pre_planning, approved 12-25) | live | 12-23: 4 reverted, 3 self-heal and 2 not-applied CRITICAL rows; repeats per episode 7-25 |

### Not built (searched, zero hits)
- `ClientResponseError` is not matched anywhere in `custom_components` (only the type name is recorded in the anomaly). There is no HTTP-status-aware or Retry-After handling in URA. `control_change_pending` is the only translation key treated specially.
- Cloud-health entities `sensor.enphase_cloud_hacs_service_status`, `binary_sensor.enphase_cloud_hacs_cloud_reachable`, `..._cloud_error_code` and `..._cloud_backoff_ends`: no reader in `custom_components` (grep `cloud_reachable|service_status|cloud_backoff|cloud_error_code` returned nothing). They exist and change state: service_status flapped ok/degraded/outage through 12-22..12-24 (recorder).
- R3 outcome witness (stream/battery-power confirmation that CFG landed), R2 follow-up (repair-issue listener, plain-text mapping, debounce retry), R4 production.json-free reads, R5 token/auth alert, R6 retire obsolete paths: all in `PLANNING_ec_enphase_resilience_and_p1_adjust.md` §6; no `outcome_witness` symbol exists in code.
- Strategy never changes on failure. After a failed `turn_off` of CFG, the intent ledger stays at OFF and the same write is re-sent every 5 min (anomalies at 09:02, 09:07 ... 10:43Z on 12-23: no backoff, no widening). The EVSE hold is fail-closed on a failed `turn_on` (`energy.py:11893-11896`).

## (B) History timeline

| Date | Event | Source |
|---|---|---|
| 2026-06-12 | Envoy boot incident; EC boot decoupling | memory project_envoy_boot_incident_2026_06_12; PLANNING_ec_envoy_boot_decoupling |
| 2026-07-13 | Write-verify plan and tripwire (W-6: never actuates) | PLANNING_envoy_write_verification_and_redundancy |
| 2026-07-16 | Cloud-reliance hardening plan | PLANNING_enphase_cloud_reliance |
| 2026-07-21 | Local Envoy outage frequency probe: 7-29 unavailable events per day | PROBE_envoy_outage_frequency |
| 2026-10-03/04 | Research: local battery control removed at fw 8.2.4225, so writes are cloud-only. Card EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 opened. Operator: "respect prior art, extend, never replace" | card `operator_guidance_2026_10_04`; PLANNING_ec_enphase_resilience_and_p1_adjust |
| 2026-10-04 | EC p1 bundle B1-B5 (write-failure capture, churn trip-wire): A1/A3 above | card `groomed_2026_10_05` |
| 2026-10-11..14 | Reserve write pending at Enphase about 2 days (`control_change_pending`); lesson: the local reserve number is not a compliance witness | card INSTANCE_2026_10_14; AUDIT_ec_selfheal_resends_root_cause_2026_10_18 |
| 2026-10-16 | Governor shipped v5.103.66; item (2) "back off writes while pending, collapse to one page per episode" still open | ARC_energy_coordinator_resilience step 1 |
| 2026-10-17..19 | Recount: dropouts fell but two outages of 586 and 714 min; scope does not shrink | card `recount_2026_10_19` |
| 2026-10-22..31 | Four false CRITICAL pages from a stale cloud oracle; fixed by v5.103.89/.95 (local witness) | card INSTANCE_* |
| 2026-11-02 | v5.103.95 active; card parked with a revival trigger "any CRITICAL not applied/reverted after 11-02" | card `soak_exit_2026_11_05` |
| 2026-11-14 | Real revert at 16:00 peak start (reserve 90 to 30 by something outside URA) | card INSTANCE_2026_11_14 |
| 2026-11-24..12-22 | Trigger fired 8 times and was not noticed: CFG 11-24, 12-05, 12-08, 12-12, 12-16, 12-20, 12-22; reserve 12-17 | card `trigger_fired_2026_12_23_overnight`; notification_log (my counts agree) |
| 2026-12-23 | Operator-visible: 502/503 on batteryConfig 03:02-04:43 CST (see below) | card INSTANCE_2026_12_23_cloud_502; Loki |
| 2026-12-23 02:45 | vibememo 472: reframed as cloud rollbacks; carded PARKED-TRIGGER-WATCH-1 (built, awaiting merge, 12-24 feed) | `.vibememo/users/ojiudezue/entries/472_*.json` |
| 2026-12-24 | One reserve write failed 21:00 while the integration was unavailable (~85 s), landed 21:03, self-healed; anomaly 12-24 03:00Z `battery_reserve_unavailable` | card recheck_2026_12_24 |
| 2026-12-25 | Envoy offline about 20 min (05:18Z), stream entities unavailable since 12-23 10:27Z | card INSTANCE_2026_12_25 |

## Measurements (read-only)

**Cloud 502/503 (HTTP errors from enlighten batteryConfig).**
- Loki, `ClientResponseError` since 12-05: 22 tracebacks. 12-16 02:xx CST, 2 (503). 12-23 03:xx 12 (7x502, 5x503), 12-23 04:xx 8 (4x502, 4x503). Zero on any other day. Loki starts 12-05, so earlier history is unmeasured. The recorder keeps about 10 days.
- URA `battery_write_failed` exception `ClientResponseError`: 22 rows, 12-16 (2) and 12-23 09:02-10:43Z (20), all charge_from_grid `switch.turn_off`. No retry backoff (5-min cadence, 21 attempts).
- Other failure types in 60 d: `ClientConnectorDNSError` x2 (12-08 21:04, 21:14Z), `battery_settings_update_debounced` x1 (12-21), `battery_reserve_unavailable` x1 (12-24), `control_change_pending` x9 and `out_of_range` x3 (10-12..17).
- Episode duration: 12-23 switch history 03:02:55 to 04:48:05 CST = 105 min. During it the switch flipped off to on within about 2-3 s after each failed `turn_off` (recorder), so HA showed ON the whole time. The last failed write was 04:43:08, and OFF landed at 04:48:05 and held. Timeouts: none measured (the log filter was `ClientResponseError`; timeouts were not queried).

**Cost of the 12-23 episode.** Battery state: SOC reached the 48% target at 02:58 and stayed 48 through 04:40 (`sensor.envoy_482543015950_battery`); reserve 48 from 02:31:04 to 05:00:09, then 10. CFG ON with SOC at reserve means no grid draw. The switch was OFF at 04:48, before the 05:00 mid-peak. Mid-peak net import was 0.01-0.04 kW (card recheck_2026_12_24). Measured cost: about zero. Falsifier: grid import during 03:00-04:48 above a few hundred W. I did not pull it, so this rests on the card's recheck plus SOC flat at 48.

**"Accepted then reverted" (switch ON then OFF without a URA write), recorder 12-18..12-25:**

| Window (CST) | ON to OFF | Held |
|---|---|---|
| 12-19 02:49:20 | 02:54:21 | 5 min |
| 12-20 14:34:10 | 14:44:11 | 10 min |
| 12-20 15:15:10 | 15:23:53 | 9 min |
| 12-20 15:34:10 | 15:39:08 | 5 min |
| 12-20 15:44:11 | 15:54:11 | 10 min |
| 12-21 02:30:30 | 03:10:16 | 40 min |
| 12-21 14:35:17 | 14:50:33 | 15 min |
| 12-22 02:31:49 | 02:41:49 | 10 min |
| **12-25 03:28:11** | **03:33:10** | **5 min (new, not yet in the card)** |

Held fully: 12-21 15:00:34 to 15:48:43, 12-22 14:34:33 to 15:49:41, 12-23 02:31:12 to 04:48 (with the 502 failures in between).
- 12-25: no URA energy-coordinator activity row at 09:33Z (only EVSE `charger_on` at 09:38Z), no energy notification, and SOC 46 to 47 at 03:29. The 12-25 03:28-03:33 revert is unverified: I did not prove no URA write, and the card's next check (12-27) covers it. The on-then-off recurs with the gateway reporting again since 12-24 00:11, which is the card's own "rollback with a healthy gateway" test. Treat it as a likely hit and read it before the 12-27 due date.
- CRITICAL "Envoy write ..." page rows, 30 d: 119. Episodes with the dates in the card are confirmed by notification_log (charge_from_grid not-applied 80 rows 12-05..12-23; reverted 20; self-heal loop 8; reserve_soc not-applied 17 on 12-17).

**Cloud health sensors (recorder 12-22..12-24).** `service_status` sat in degraded/outage/recovering from 12-22 02:06 until ok at 12-24 01:27, then flapped ok/degraded about every 15 min. Nothing consumes it. `cloud_error_code` stayed `none`, `cloud_reachable` stayed `on` while writes returned 502/503. So `cloud_reachable` and `cloud_error_code` would NOT have detected the 12-23 episode (falsifies using them as the trigger). `service_status` would have (it read degraded/outage most of that period).

## (C) Gaps a recovery plan would still need (smallest REUSE-first option)

| # | Gap | Smallest option |
|---|---|---|
| G1 | One episode pages many times: 7-25 CRITICAL rows per episode on 4 channels. The card named this in 10-14, still open | REUSE the verifier's per-surface latch and the `_deferred_episode_open` pattern (`energy_write_verify.py:1690-1707`): coalesce the CFG/reserve write-failure episode to one page and one recovery notice. NM-REPEAT-SCHEDULE-GENTLE-1 (pre_planning) already reduces repeats; check overlap before building. |
| G2 | Fixed 5-min re-send into a failing cloud (21 failed writes on 12-23) | REUSE the `cloud_write_leg_unavailable` backoff idiom (`energy_write_verify.py:740-800`, 6-cycle backoff) for `DISPATCH_FAILED` with an HTTP status. The self-heal at `energy_battery.py:8715` is the re-sender. Config-first: none exists; the only knob is the churn alert. |
| G3 | No HTTP-status-aware failure kind (502/503 vs 4xx vs debounce vs DNS) | Plain-text mapping in `record_dispatch_failed` (R2 follow-up already specified, `PLANNING_ec_enphase_resilience_and_p1_adjust.md` §6 R2). The exception carries `exc_type` only. |
| G4 | Cloud health is unread (`service_status` degraded/outage) | Read-only input to the churn/backoff decision (G2) or an advisory attribute. Not a gate: it flapped ok/degraded every 15 min on 12-24. |
| G5 | No independent outcome witness for CFG (does the battery actually charge?) | R3 `_outcome_witness_cfg`, Tier 3, gated on the P1/P2 probes. The stream feed has been unavailable since 12-23 10:27Z, and the card marked stream path NO-GO, so this is parked. Battery power from native `enphase_envoy` is the available witness. |
| G6 | Rollback with a healthy gateway: nothing treats an Enphase rollback as an episode; the verifier re-sends and pages | Same as G1/G2: no re-sends into a rollback within N minutes; one page. This is the card's own `next` ("Tier-3 plan"). |
| G7 | Recurring-trigger blindness: the card trigger fired 8 times unseen | PARKED-TRIGGER-WATCH-1 (built, awaiting merge per feed 12-24). Nothing more needed here. |
| G8 | R5 token/auth alert, R6 retire dormant local failover | Not built, no incident has called for it. |

## (D) Recommendation

1. Config-only first (card's `next` and vibememo 472 agree): confirm gateway-to-cloud sync health and check the Enphase app schedule/TOU for a 5-10 min revert source. The 11-14 incident hypothesis was a profile reasserting the stored reserve, unproven. No URA knob exists for any of the 502 handling.
2. If the 12-27 re-read confirms rollbacks with a healthy gateway (the 12-25 03:33 row is a likely hit), build one small piece: G1 + G2 + G3 together, as an episode-collapse and backoff on the existing verifier and governor. This is a shared verifier primitive, so Tier 2-DB per standing policy, and the card says Tier 3 for battery commanding. Marginal-benefit check: the 12-23 episode cost about zero because the strategy was HOLD at SOC equals reserve. Page noise (119 CRITICAL rows in 30 d) is the measured harm, so build G1 first; G2 is the marginal piece.
3. Do not build R3 (outcome witness) or R5 until a measured cost appears: the nightly top-up that misses (12-22 SOC stayed 39 vs 48 target) is the only measured cost, and is intermittent. Park R3 with the trigger "a missed top-up that costs a peak import".

## Not verified / unknown
- Whether 12-25 03:33 OFF was URA or Enphase (no URA energy row found; one query window only).
- 502/503 history before 12-05 (Loki starts there; recorder about 10 days).
- Timeout counts and 429/Retry-After counts: not queried.
- Why Enphase rolls back: unproven (card hypothesis only).
