# AUDIT: CFG outcome fixture and witness coverage (D0 of PLANNING_ec_enphase_write_resilience.md)

Run 2026-12-25 18:31-19:10 CST by ura-prober, read-only. Madrone recorder (`/config/home-assistant_v2.db`, `mode=ro`) and URA DB
(`/config/universal_room_automation/data/universal_room_automation.db`, `mode=ro`). Window: recorder retention starts
2026-12-18 04:12 CST, last sample 12-25 18:33 CST. All times CST. Plan read: §D0, §D1, §2.
HVAC/presence state-of-play docs: not applicable (energy only).

## 0. Answer first

| Gate | Rule | Measured | Verdict |
|---|---|---|---|
| (a) | fewer than 3 of 9 "rollbacks" Enphase-side corrects the card framing | **2 of 9** Enphase-side (12-20 15:54:11, 12-22 02:41:49). **7 of 9** were URA's own `turn_off` | **TRIGGERED**: framing corrected, D2 still built |
| (b) | `net_power_w` stale > 20 % of samples blocks daytime leg | 0.16 % of 30 s ticks older than 180 s (0.30 % of row intervals); a further 2.8 % of ticks unavailable/unknown (nightly Envoy drop) | **NOT triggered**: daytime leg stays |
| (c) | undecided share in 16:00-20:00 > 25 % blocks Q2 | **1.4 %** of peak minutes (25 / 1833); worst day 9.6 % (12-20) | **NOT triggered** (winter data only, see caveats) |

Of the 8 episodes named in `AUDIT_enphase_cloud_prior_art.md` (CFG 11-24, 12-05, 12-08, 12-12, 12-16, 12-20, 12-22; reserve 12-17):
**7 Enphase/integration/network-side, 0 URA-side, 1 unknown.** Only 2 of the 7 (12-20, 12-22) are real rollbacks (switch flipped back
after the ON landed). The other 5 are writes that never landed or a cloud oracle that disagreed with the battery.

## 1. Entity resolution (registry, not names)

Resolved from `/config/.storage/core.entity_registry` and `core.config_entries` (URA coordinator-manager entry) and
`energy_const.py:2243-2275` (`derive_envoy_config`):

| Plan role | Entity (platform, unique_id / translation_key) | Note |
|---|---|---|
| battery power | `sensor.envoy_482543015950_current_battery_discharge` (enphase_envoy, `482543015950_battery_discharge`) | kW, + = discharging; URA negates, so B is + charging. Matches plan |
| net power | `sensor.envoy_482543015950_current_net_power_consumption` (enphase_envoy, `net_consumption`) | kW, + = importing |
| solar production | `sensor.envoy_482543015950_current_power_production` (enphase_envoy, `production`) | the EC key `solar_production` derives to this, NOT to `production_ct_power` (that is the room-entry `solar_production_sensor`) |
| SOC | `sensor.envoy_482543015950_battery` (enphase_envoy, `482543015950_battery_level`) | |
| cloud CFG switch | `switch.iq_battery_hacs_charge_battery_from_grid` (enphase_ev, `enphase_ev_site_5700967_charge_from_grid`) | the oracle and the write target (`write_route: cloud`) |
| local CFG switch | `switch.enpower_482348004678_charge_from_grid` (enphase_envoy) | only `off`/`unavailable` in the window; never mirrors the cloud switch |
| cloud reserve | `number.iq_battery_hacs_battery_reserve` (enphase_ev, `battery_reserve`) | |
| local reserve witness | `sensor.envoy_482543015950_reserve_battery_level` (enphase_envoy, `482543015950_reserve_soc`), per `energy_write_verify.py:443-470` | 100 changes in window. **`number.enpower_482348004678_reserve_battery_level` is NOT usable**: 36 rows, constant 10.0 |
| commanded reserve | `sensor.ura_energy_coordinator_battery_strategy` attr `current_commanded_reserve` | |

## 2. Method and source of "URA intent"

1. **Intent = URA's own `call_service` events.** The recorder keeps `call_service` events (`events`/`event_data`, event_type_id 16).
   Every URA `switch.turn_on/turn_off` on the cloud CFG switch is there with timestamp and entity. This is a stronger ledger than
   `decision_log` (`dp_eval` rows carry DP state only, no CFG value) or `ura_activity_log` (no CFG rows). Cited as "call 12-20 14:34:10".
2. **Why the strategy wanted it**: attribute `reason` of the strategy sensor 40 s after the edge (recorder `states` + `state_attributes`).
3. **An `off` edge with no URA `turn_off` call within 40 s = not URA** (cloud/Enphase or an app action). Edges with a call = URA's own.
4. Physics: 15 s grid over each edge using D1's rule (G_lo = max(0, B - S), G_hi = max(0, min(B, N)); 3000 / 1000 W). B/N/S read as the
   last recorded value at or before the instant. Reserve columns: commanded / local witness / cloud entity, 1 s before the edge.
5. Recorder staleness caveat (important for D1 tests): the recorder writes a row only when the value changes. Solar at night (0.0 W)
   and idle battery power repeat, so recorded `last_updated` ages of those two overstate staleness. Live HA ages use `last_reported`
   in memory (`_state_age_s`, `energy_battery.py:2644-2656`). All three Envoy sensors update on the same poll (same timestamps to the
   ms), so I used the net-power age as the bundle age. A fixture built from recorder rows must carry synthesized ages.

## 3. Fixture A: every CFG edge in the recorder window (12-18 04:12 to 12-25 18:33)

B/N/S in kW before the edge. Reserve = commanded / local / cloud entity. "ON landed" times are first 15 s sample with D1's
grid-charging verdict (G_lo >= 3000 W); OFF times are first sample with G_hi < 1000 W.
31 `unavailable` blips on the cloud switch (about 1 min each, `unavailable` then back to the prior value) are integration
availability flaps, not CFG edges; none changed the value.

| # | Time | Edge | URA intent (cited) | B / N / S kW | SOC | Reserve cmd/local/cloud | Physics after the edge | Hand label |
|---|---|---|---|---|---|---|---|---|
| 1 | 12-19 02:49:20 | on | call turn_on 02:49:09; reason "Peak-buffer attainability, projected 39% < 49% at 05:00" | 0.06 / 2.57 / 0 | 48 | 49/49/49 | B <= 0.18 kW for 30 min | **undecided** (headroom 1 pt, no physics possible) |
| 2 | 12-19 02:54:21 | off | call turn_off 02:54:08; "HOLD holding at target 49%" | 0.08 / 2.43 / 0 | 49 | 49/49/49 | B 0.09 kW | **turned off by URA itself** |
| 3 | 12-20 14:34:10 | on | call turn_on 14:34:10; "Arbitrage CHARGE pulling grid to 63% (poor)" | 2.09 / 1.54 / 3.94 | 27 | 63/63/63 | 16.1 kW at +60 s | **landed** (60 s) |
| 4 | 12-20 14:44:11 | off | call turn_off 14:44:11; "Off-peak drain, rung_0 solar projected to attain 81.5%" | 16.1 / 10.1 / 9.7 | 32 | 30/63/30 | verdict at +30 s | **turned off by URA itself** |
| 5 | 12-20 15:15:10 | on | call turn_on 15:15:10; Arbitrage CHARGE to 63% | 0.52 / -3.48 / 9.49 | 39 | 63/63/63 | 16.1 kW at +60 s | **landed** (60 s) |
| 6 | 12-20 15:23:53 | off | call turn_off 15:23:53; Off-peak drain | 16.1 / 14.9 / 4.6 | 43 | 30/63/30 | +30 s | **turned off by URA itself** |
| 7 | 12-20 15:34:10 | on | call turn_on 15:34:10; Arbitrage CHARGE to 63% | -0.77 / 0.06 / 2.99 | 44 | 63/30/63 | 16.1 kW at +45 s | **landed** (45 s) |
| 8 | 12-20 15:39:08 | off | call turn_off 15:39:08; Off-peak drain | 16.1 / 15.3 / 3.9 | 47 | 30/63/30 | +30 s | **turned off by URA itself** |
| 9 | 12-20 15:44:11 | on | call turn_on 15:44:11; "Peak-buffer attainability projected 51% < 63% at 17:00" | 4.12 / 3.78 / 3.75 | 47 | 63/63/63 | 16.1 kW at +75 s | **landed** (75 s) |
| 10 | 12-20 15:54:11 | off | **no call** 15:44-16:00; intent still ON: "Charging the battery from the grid to 63% before 17:00 (now 53%)"; anomaly 357466 `write_verification_failed` 15:59:14 | 16.1 / 16.3 / 2.9 | 53 | 63/63/63 | charging continued 300 s after the cloud switch read off; local reserve 63 to 49 at 15:59:07, back to 63 at 16:04:58 (writer not determined) | **rolled back by Enphase** |
| 11 | 12-21 02:30:30 | on | call turn_on 02:30:30; Arbitrage CHARGE to 49% | 0.06 / 2.50 / 0 | 26 | 49/26/49 | 16.1 kW at +60 s (local reserve 49 at 02:31:25) | **landed** (60 s) |
| 12 | 12-21 03:10:16 | off | call turn_off 03:10:16; "Arbitrage HOLD buffer locked at 49%" | 0.18 / 2.31 / 0 | 49 | 49/49/49 | 0.07 kW | **turned off by URA itself** |
| 13 | 12-21 14:30:20 | on then off, same second | call turn_on 14:30:20; anomaly 357570 `battery_write_failed`, `battery_settings_update_debounced` | 0.59 / -0.02 / 4.36 | 27 | 26/26/26 | none (reserve 26 < SOC 27, nothing to charge) | **never landed** (write refused by integration debounce) |
| 14 | 12-21 14:35:17 | on | call turn_on 14:35:17; Arbitrage CHARGE to 62% | 5.95 / 3.61 / 5.83 | 28 | 26/62/26, local churn 62 to 26 (14:35:45) to 63 (14:41:27) | grid-charging verdict at +375 s (B 12.7 kW at +7 min) | **landed** (375 s, inside the 420 s window by 45 s; D1 would abstain_reserve_pending) |
| 15 | 12-21 14:50:33 | off | call turn_off 14:50:33; Off-peak drain | 16.0 / 15.5 / 3.5 | 33 | 30/63/30 | +75 s | **turned off by URA itself** |
| 16 | 12-21 15:00:34 | on | call turn_on 15:00:34; Arbitrage CHARGE to 62%. Re-sends after 4 unavailable blips: calls 15:13:25, 15:19:33, 15:25:43, 15:38:43 | -1.98 / 0.03 / 1.56 | 34 | 62/30/62 | 16.0 kW at +60 s; 56 of 60 sampled 30-min points grid-charging | **landed** (60 s) |
| 17 | 12-21 15:48:43 | off | call turn_off 15:48:43; "HOLD buffer locked at 62%" | 3.11 / -0.16 / 2.05 | 62 | 62/62/62 | G_hi = 0 at +0 s (solar charge only) | **turned off by URA itself** |
| 18 | 12-22 02:31:49 | on | call turn_on 02:31:49; "Peak-buffer attainability 30% < 48%" | 0.06 / 2.45 / 0 | 30 | 48/48/48 | 16.1 kW at +60 s | **landed** (60 s) |
| 19 | 12-22 02:41:49 | off | **no call** 02:41; intent still ON: "Charging the battery from the grid to 48% before 05:00 (now 36%)"; anomaly 357612 `write_verification_failed` 02:46:54 | 16.1 / 17.8 / 0 | 36 | 48/48/48 | charging continued 375 s after the cloud switch read off (SOC 36 to 40); local reserve 48 to 33 at 02:47:51, back to 48 at 02:52:22 | **rolled back by Enphase** |
| 20 | 12-22 14:34:33 | on | call turn_on 14:34:33; Arbitrage CHARGE to 62%. Re-send call 15:04:42 after blip 15:04:12 | 5.91 / -1.91 / 12.08 | 15 | 62/14/62 | 16.0 kW at +75 s, solar 12 kW at the edge | **landed** (75 s) |
| 21 | 12-22 15:49:41 | off | call turn_off 15:49:41; "HOLD buffer locked at 62%" | 0.23 / 2.56 / 1.24 | 62 | 62/62/62 | 0.07 kW | **turned off by URA itself** |
| 22 | 12-23 02:31:12 | on | call turn_on 02:31:12; "Peak-buffer attainability 31% < 48%" | 0.06 / 2.41 / 0 | 31 | 48/35/48 | 16.1 kW at +45 s; SOC 48 by about 02:58 | **landed** (45 s) |
| 23 | 12-23 03:02:55 to 04:48:05 | off (21 attempts) | 21 `turn_off` calls every 5 min (03:02:55 ... 04:48:05); anomalies 357672-357723 `battery_write_failed` x20 `ClientResponseError`; switch snapped back to `on` 2-4 s after each call (states 03:02:57, 03:07:59 ...) | 0.07-0.18 / 2.3-2.6 / 0 | 48 | 48/48/48 | no charge possible (SOC = reserve 48) | **never landed** for 105 min (cloud 502/503), then landed 04:48:05 and held. Physics moot |
| 24 | 12-25 03:28:11 | on | call turn_on 03:28:11; "Peak-buffer attainability projected 40% < 47% at 05:00" | 0.07 / 3.61 / 0 | 46 | 47/47/47 | B <= 0.15 kW, SOC 46 to 47 | **undecided** (headroom 1 pt) |
| 25 | 12-25 03:33:10 | off | call turn_off 03:33:10; "HOLD holding at target 47%" | 0.07 / 3.61 / 0 | 47 | 47/47/47 | 0.07 kW | **turned off by URA itself** |

The nine ON-to-OFF "rollbacks" in the prior-art audit table map to rows 2 (12-19), 4, 6, 8, 10 (12-20), 12 (12-21 03:10),
15 (12-21 14:50), 19 (12-22), 25 (12-25). Attribution: **URA's own off = rows 2, 4, 6, 8, 12, 15, 25 (7)**; **Enphase-side = rows 10, 19 (2)**;
unknown = 0. (Gate (a).)

### Findings from fixture A
- ON edges with headroom (10 of them: rows 3, 5, 7, 9, 11, 14, 16, 18, 20, 22): verdict at 45-75 s for 9, 375 s for row 14.
  The two no-headroom ON edges (rows 1, 24) produce no physics, as the plan says.
- A cloud-initiated off (rows 10, 19) shows in the cloud switch 300-375 s BEFORE the battery stops charging. URA-sent offs stop the
  battery within 30-75 s. The rolled_back rule ("two consecutive valid samples with the opposite verdict") will fire about 7-8 min
  after the cloud flip at a 67 s sample cadence.
- Rows 3-9 and 14-17: URA flipped CFG on and off 7 times in 70 min on 12-20 (14:34-15:44) and 4 times on 12-21 (14:30-15:00), alternating
  "Arbitrage CHARGE" and "Off-peak drain, rung_0 solar projected to attain". This is URA-side ladder churn, outside INV-W2 by §8, and
  `battery_write_churn` did not fire on either day (anomaly_log: churn rows only 12-18 reserve, 12-23).
- Row 23 confirms the plan's 12-23 replay data: 21 calls, 20 failed, 105 min.

## 4. Fixture B: the 8 named episodes (11-24 to 12-17), before the recorder window

Recorder switch history and `call_service` rows do not exist before 12-18 04:12. URA intent = `anomaly_log.context_json.extra.commanded`
and `notification_log`; physics = hourly long-term statistics (`statistics`, mean/min/max) for the same entities, so labels carry
hourly resolution and are weaker than fixture A. Times converted from UTC to CST.

| Episode | URA intent and failure (anomaly_log / notification_log) | Hourly physics (kW; B + = discharging in the raw statistic, so charging is negative) | Hand label | Side |
|---|---|---|---|---|
| CFG 11-24 | ON commanded; 14:38:26 `battery_write_deferred` `control_change_pending`; 14:48:58 `write_verification_failed` (oracle off); 14:53:53 `write_reverted` | 14:00 hr min -16.11, SOC 30 to 41; 15:00 hr min -16.14, SOC 41 to 72; 16:00 hr SOC to 90; solar 2-3 kW. Grid charging occurred while the cloud oracle read off | **undecided**: ON landed by physics, cloud oracle disagreed (false CRITICAL) | Enphase/oracle |
| CFG 12-05 | OFF commanded; 14:55:57 `control_change_pending`; 15:01:31 `write_verification_failed` (oracle on); notification 32883 | 15:00 hr B -2.8 (min -3.3), solar 2.8: charge about equal to solar | **undecided**: OFF probably landed physically, cloud switch read on | Enphase/integration |
| CFG 12-08 | OFF commanded; 15:04:23 and 15:14:23 `battery_write_failed` `ClientConnectorDNSError`; 15:19:25 verification failed | 14:00-16:00 hrs B -1.4 to -0.5, N 0-4.9: no grid charging | **never landed** (DNS failure); physics moot | network/Enphase cloud |
| CFG 12-12 | ON deferred 02:38:12, OFF deferred 03:13:12 (both `control_change_pending`); 03:23:27 verification failed (cmd OFF, oracle on) | 02:00 and 03:00 hrs min -16.2, SOC 31 to 48, flat after | **never landed** (OFF refused as pending); SOC = reserve, no cost | Enphase/integration |
| CFG 12-16 | ON deferred 02:41:44; 02:52:06 and 02:56:53 `battery_write_failed` `ClientResponseError`; self-heal starvation; `write_reverted` 02:56:53 | SOC 45 to 46, one hour with min -11.97 | **never landed** (cloud 502/503) | Enphase cloud |
| CFG 12-20 | this is fixture A row 10 | | rolled back by Enphase | Enphase |
| CFG 12-22 | this is fixture A row 19 | | rolled back by Enphase | Enphase |
| reserve 12-17 (12-16 23:32:45) | reserve_soc 48 commanded, cloud oracle 10.0 after 900 s; notification 36087 | SOC 49 flat, B about 0 | **undecided**; reserve surface, no edge data | unknown |

Caveat: sides for 11-24 to 12-16 rest on anomaly_log rows plus the enphase_ev translation text for `control_change_pending`
("A control change is awaiting confirmation", `/config/custom_components/enphase_ev/translations/en.json:562`). No `call_service` rows
survive to show whether URA also sent something else. Falsifier I could not run: any URA `turn_off` call in those windows.

## 5. Net power cadence and staleness (gate b)

Entity `sensor.envoy_482543015950_current_net_power_consumption`, 12-18 05:01 to 12-25 18:33.

| Measure | Net power | Battery power | Solar |
|---|---|---|---|
| recorded rows | 8,996 | 8,533 | 4,101 (zero at night, not re-recorded) |
| median interval between rows | 67.3 s | 67.5 s | 67.6 s |
| p90 / p99 / max | 78.3 / 136.3 / 2,841 s | 81.9 / 201.6 / 2,841 s | 79.0 / 148.1 s / 8 h (night constant) |
| row intervals > 180 s (`DEFAULT_BATTERY_POWER_MAX_AGE_S` = 180, `energy_const.py:586`) | 27 (0.30 %) | 115 (mostly idle repeats of an unchanged value) | 32 |
| 30 s ticks with age > 180 s | 34 of 21,762 (0.16 %) | 34 (0.16 %) | 2,108, all night zeros, a recorder artifact |
| ticks `unavailable`/`unknown` | 612 (2.8 %) | 829 (3.8 %; includes 101 single `unknown` polls of about 65 s) | 884 |

The >180 s net gaps are the nightly Envoy drop (about 23:05-23:40, 25-47 min, daily 12-18..12-24), one 12-20 12:03-12:50 outage,
and about 10 gaps of 189-348 s. Median 67 s means a fresh sample is almost always under 90 s old. `DEFAULT_NET_POWER_MAX_AGE_S`
is also 180 (`energy_const.py:585`) and is NOT applied to `net_power_w` (`energy_battery.py:2729-2739`, comment `:81`).
Contrary to the plan wording in §1.2, `solar_production_w` IS freshness-gated today (`energy_battery.py:2709-2722`,
`DEFAULT_SOLAR_PRODUCTION_MAX_AGE_S` = 180, `energy_const.py:587`); only `net_power_w` is ungated.

## 6. D1 OFF verdict undecided, 16:00-20:00 (gate c)

Per-minute, all three inputs valid (bundle age <= 180 s and values numeric). Verdict mix regardless of CFG state:

| Day | Minutes | not grid-charging (OFF landed) | undecided | missing | undecided % | Battery charging > 1 kW minutes |
|---|---|---|---|---|---|---|
| 12-18 | 240 | 237 | 0 | 3 | 0.0 | 0 |
| 12-19 | 240 | 238 | 0 | 2 | 0.0 | 0 |
| 12-20 | 240 | 212 | 23 | 5 | **9.6** | 23 |
| 12-21 | 240 | 233 | 2 | 5 | 0.8 | 6 |
| 12-22 | 240 | 236 | 0 | 4 | 0.0 | 13 |
| 12-23 | 240 | 237 | 0 | 3 | 0.0 | 0 |
| 12-24 | 240 | 236 | 0 | 4 | 0.0 | 0 |
| 12-25 | 153 (to 18:33) | 151 | 0 | 2 | 0.0 | 0 |
| total | 1,833 | 1,780 | **25 (1.4 %)** | 28 (1.5 %) | | 42 |

Zero minutes read "grid-charging" in peak. When the battery was charging above 1 kW in peak (42 min), 25 of them (60 %) were undecided.
Same stats for 12:00-17:00 (solar present, up to 14 kW): 2,400 min, 39 undecided (1.6 %), 76 missing (3.2 %, 52 on 12-20 for the
12:03-12:50 Envoy outage), 160 grid-charging.

Caveats for gate (c): December. Solar in 16:00-20:00 peaked at 5.9 kW because the sun sets about 17:20; summer peak-window solar will
be higher and the undecided share is unmeasured there. The gate passes on this evidence; it does not clear summer.

## 7. Contradictions with the plan

1. §0 item 3 / §2 P2b say two of nine audit "rollbacks" (12-19, 12-25) fit URA's own off. Measured: **seven** do (rows 2, 4, 6, 8, 12, 15, 25),
   each with a `call_service` row 0-13 s earlier. The card's "rollback with a healthy gateway" count is inflated by URA's own offs.
2. §2 P2b says "URA does not log CFG writes". The recorder does hold them as `call_service` events (7-day retention). D1's fixture can use
   them as the intent ledger for the 12-18..12-25 rows, and the live ledger is `_stamp_cfg_ledger` (`energy.py:11935`).
3. §2 says 9 of 9 landed ON edges are within 1.2 min. With D1's G_lo rule there are 10 headroom ON edges: 9 land in 45-75 s, one (row 14,
   12-21 14:35:17) in 375 s under reserve churn. Row 13 (12-21 14:30:20) never landed (debounce).
4. D1 headroom rule: at the edge, local reserve differs from commanded for 6 of the 10 headroom ON edges (rows 7, 11, 16, 20, 22, plus
   14), because URA writes the reserve in the same tick as CFG. The local sensor catches up in 1-55 s (rows 7, 11, 16, 20, 22) but 14
   churned for 6 min. If `abstain_reserve_pending` is evaluated at send time it will abstain on most ON edges, even though physics
   landed within 75 s. D1 must say whether pending is checked at the send or at the verdict time.
5. Local reserve entity: `number.enpower_..._reserve_battery_level` (the configured `energy_reserve_soc_entity`) is a constant 10.0 and
   cannot be the "local reserve witness" for D1. The witness is the registry-resolved Envoy sensor (`energy_write_verify.py:443-470`).
6. Plan §2 P2 "CFG off at night 0.1 / 0.2 / 6.0 min": cloud-initiated offs (rows 10, 19) lag the hardware 300-375 s both day and night;
   URA-sent offs stop in 30-75 s. The 6-min case in the plan is the cloud-initiated case.
7. Pre-12-18 evidence is hourly only. The physics column for those 6 episodes cannot discriminate to the minute.
8. 12-20 and 12-21 CFG churn (11 URA calls in 3 days, 5-10 min apart) did not trip `battery_write_churn`; relevant to D3 non-goal (§8).
9. Time note: the brief said Madrone was restarted about 19:45 CST on 12-25; `date` read 18:31 CST when this run started and the last
   recorder sample is 18:33 CST. No restart is visible inside the window I read.

## 8. Falsification checks run

- "7 of 9 URA-side" would be false if the `call_service` rows came from something other than URA. I did not trace the caller by name: the switch state changes carry no user id and no parent context, and each call is followed 0-13 s later by the state change. The strategy `reason` text matches the call direction on rows 2-9, 12, 15, 17, 21 and 25, which makes a non-URA caller unlikely but not proven.
- "Rows 10 and 19 Enphase-side" would be false if a URA call existed. No `call_service` for the switch between 15:44:11 and 16:00 on 12-20, nor on
  12-22 between 02:31:49 and 03:00. The local reserve moving by itself at the same time (15:59:07, 02:47:51) corroborates a cloud-side event.
- Recorder age artifact: tested by comparing per-entity ages (solar read 2,108 stale ticks) against the shared-poll bundle age (net 34 ticks).

## 9. Queries (reproducible)

```
ssh ha python3 - <<'PY'   # recorder, mode=ro
events join event_data  where event_type_id=16 and shared_data like '%switch.iq_battery_hacs_charge_battery_from_grid%'
states / states_meta    for the 8 entities in §1, last_updated_ts >= 2026-12-18 04:12 CST
state_attributes        for sensor.ura_energy_coordinator_battery_strategy (reason, current_commanded_reserve)
statistics              ids for B,N,S,SOC (hourly) for the 11-24..12-17 episodes
PY
ssh ha python3 - <<'PY'   # URA DB, mode=ro
anomaly_log  where metric_name like 'write_%' or 'battery_write%'  and timestamp >= '2026-11-20'   (timestamps are UTC)
notification_log where title like 'Envoy write%'
PY
```
