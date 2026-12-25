# AUDIT: Alerts and the Notification Manager, for people with limited attention (NM-ALERTS-SIMPLICITY-1)

Card: NM-ALERTS-SIMPLICITY-1 (`docs/planning/kanban.data.yaml:33235`). Read-only audit, no code changed.
Date: 2026-12-22. Code at `develop` HEAD `629c2e583`. Line numbers are on that commit.
Operator, verbatim: "Let's review NM and alerts for usability and simplicity. Let's do a deep prior art review that
covers all alerts. Mere mortals with limited attention spans will use this. The simplicity work you did in the garage is
a good example. We also need to make sure we understand what a good default looks like."
Model followed: `docs/planning/PLANNING_garage_one_step_turn_on.md` (one action, derived defaults, explicit wins, every
person shown as ready / asks / cannot).

Mandatory read: `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` read completely (the HVAC producers in §1 are in
scope). Nothing from its §10 ledger is re-asserted. One contradiction found, reported in §4.2.
Presence docs not read: this audit does not touch presence inputs (it reads alert producers only).
Live reads: none by me. The HA MCP server failed to connect and the Samba mount was not available, so every live number
below is quoted from a card or audit with its date, and the measured usage is left to the parallel probe (§8).

---

## Plain-language summary

1. URA can send about **80 distinct kinds of alert** from **~25 files**, through one front door
   (`NotificationManager.async_notify`, `domain_coordinators/notification_manager.py:1737`) plus four side doors
   (Repairs, HA persistent notifications, a legacy room notify path, and diagnostic buttons).
2. Only **7 of them are life safety** (smoke, fire, CO, water leak, flooding, freeze, intruder:
   `const.py:5254-5262`). Roughly 15 are security, ~20 are "something failed, please act", and **about 40 are
   diagnostics** (stuck signals, trip-wires, zero-fire watchers) that a normal person should never see as a page.
3. The settings that shape alerts number **about 95** before multipliers: 61 Notification Manager form fields
   (12 more per extra person), ~15 perimeter-alert fields, 9 legacy room/integration notify fields, and 10 entities.
   A normal person can choose maybe a dozen of them correctly.
4. **Out of the box, URA tells nobody anything.** Every channel defaults to off (`config_flow.py:9706-9780`,
   `default=False` for Pushover, phone push, WhatsApp, iMessage, speech, lights). A new house that skips the NM form
   gets alerts that go nowhere, smoke included.
5. **Measured (Madrone 30 days, §8): the problem is one noisy type, not the settings count.** 73% of alert events
   already go to the digest; perimeter Person Detected / Escalated are 86% of phone pushes, and repeat rounds are 65%
   of pushes (mostly before the v5.109.13 one-per-visit fix). All 300 CRITICAL events went to all 4 channels; only 11%
   were acked (median 15 min) and HIGH has no ack path. 17 Madrone / 21 Wigton alerts reached nobody (quiet hours, no
   digest row). A fresh house with default channel floors would drop MEDIUM/LOW alerts that the digest does not catch
   (`AUDIT_nm_no_channel_fired_2026_11_13.md`); Madrone escapes this only because its one person is on digest delivery.
6. **Setting simple things takes a long walk (§11).** Adding a second adult who should get alerts means walking the
   4-screen chain (channels 15 fields → person 12 → quiet 7 → cooldowns 7) for that one person; sending outdoor-person
   alerts to push + WhatsApp only took a JSON object field on a fifth screen (12-22); there is no "stop this alert
   type" switch at all. The same idea (where an alert goes) lives in five layers that override each other.
7. The settings ask the wrong question. They ask "what minimum severity per channel?" A person thinks "what is urgent,
   who should hear it, and should it wake me?" Severity should decide the channel; people should only pick people.
   The live deviations agree: Madrone's 15 off-default keys are mostly "turn the channel on" and "raise the floor to
   CRITICAL"; Wigton changed 3 keys and runs on defaults.
8. Good defaults can be derived from the house: residents from `person.*`, each person's phone from the mobile_app
   registry (the rule the garage plan already reuses, `notification_manager.py:4355-4378`), channels from what is
   installed (22 mobile_app, 1 Pushover, 1 BlueBubbles entry at Madrone), quiet hours from the house Sleep state
   (already the default, `notification_manager.py:5530-5536`), and "who acks security" = residents.
9. Proposed surface: **one Alerts screen with 6 choices** plus per-person and per-alert-type rows (§6, §11.3). The six
   jobs drop from 4-5 screens and 12-41 fields each to 1 screen and 1-3 fields. About 20 fields move under Advanced;
   about 60 become derived or fixed. Life-safety behaviour does not change.
10. Rough split into 4 cycles in §9, starting with the noise (repeats, CRITICAL fan-out, digest collapse by device),
    not the form; no tier assigned. Open questions the data did not settle are in §8.3.

---

## 1. Institutional context verified

### 1.1 Greps run (all on `custom_components/universal_room_automation/`)
- `grep -rn "async_notify("` → 49 call sites in 18 files (table §2).
- `grep -rn "NotificationAction("` → safety.py:2847 (1), security.py (10), security_lock_freshness.py (4); all reach
  NM through `CoordinatorManager` dispatch `domain_coordinators/manager.py:1164-1175`.
- `grep -rn "fire_stuck_signal("` → 36 call sites in 16 files; the shared helper is
  `domain_coordinators/_stuck_signal_nm.py:200-260` (one send per (kind, key) per local day, latch at `:200-205`).
- Wrapper senders found: `energy.py:11984 _send_nm_alert` (12 callers + `energy_battery.py:1607`, `:2396`,
  `energy_write_verify.py:1854`), `hvac.py:4613 _s10_notify`, `hvac.py:6093 _fast_path_nm`,
  `hvac.py:10088 _nm_carrier_reload_note`, `hvac_override.py:8278 _send_nm_alert`,
  `security_garage_auto.py:1236` (`_page_once` family), `decision_calibration.py:2056 _page`,
  `security_lock_freshness.py:484 _page`.
- `grep -rn "persistent_notification"` → button.py (4), hvac_override.py:7324/7702, notification_manager.py:7583/7804.
- `grep -rn "async_create_issue"` → 11 Repairs sites (§2.6).
- `grep -rn '"notify"'` → `aggregation.py:1651` (legacy safety notify), `button.py:508` (room data export).
- Settings: `grep -oE "^CONF_[A-Z0-9_]+" const.py` = 440 CONF keys; 51 `CONF_NM_*`; alert-shaping non-NM keys listed §3.
- Options-flow field extraction by a script over `config_flow.py` step bodies (`async_step_coordinator_notifications*`,
  `async_step_default_notifications`, both `async_step_notifications`), results in §3.1.
- Entities: `grep -n "class NM\|class .*Perimeter\|class .*Alert"` over sensor/binary_sensor/number/switch/select/button.

### 1.2 Prior art read
| Doc | What it decided that this audit must keep |
|---|---|
| `docs/Coordinator/NOTIFICATION_MANAGER.md` (2026-01 design, §908-914 updated) | Principle "Non-Fatiguing: prevent alert overload"; life-safety repeat schedule (30 s until ack for intruder; options select for smoke/CO/flood/water/freeze, `nm_life_safety_repeat_schedule`) |
| `PLANNING_nm_overhaul_2026_07.md` | Operator 2026-07-20: "Quieting and SNR are higher priority than safe word"; "We need reasonable volume reduction knobs. This is meant to be opened to more people." Life-safety always repeats ≤ 30 s regardless of any setting (invariant B(ii)) |
| `PLANNING_nm_cycle_a2_knob_surface.md` | Volume thresholds (humidity/CO2/TVOC/breaker) became options fields: product surface for other households |
| `PLANNING_nm_cycle_c_routing_matrix.md` (Tier 3) | Routing layering mute → hazard override → matrix → legacy severity gate (`notification_manager.py:5967-5995`); life-safety hazards always bypass DND, hard-coded, not a knob |
| `PLANNING_nm_cycle_c2_routing_ui.md` | Life-safety list is ADDITIVE-ONLY (`CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS`, union, never demotion); per-person grid UX "deferred to a future cycle" (still deferred) |
| `PLANNING_safety_nm_refire.md` Rev 4 | Latch-until-ack is the correct life-safety semantics; stop-on-clear (D5) withdrawn after three review rounds |
| `PLANNING_nm_dead_channel_alert.md` | When a channel fails every send for N hours, NM tells the operator on a channel that still works |
| `PLANNING_nm_diag_text_menu.md` | Text `diag` over WhatsApp/iMessage returns a read-only menu; inbound parser shared with acks |
| `PLANNING_nm_image_delivery.md` | Image attachment per channel; kill switch is a life-safety operator control |
| `PLANNING_perimeter_alert_storm_and_routing.md` + card PERIMETER-ALERT-STORM-AWAY-1 (shipped v5.109.13) | Operator 2026-12-22 PICK A: "One visit becomes one alert, and outdoor-person alerts go only to push and WhatsApp." |
| `PLANNING_consol_1_alerting_llmvision.md` | Legacy perimeter notify leg retired (`perimeter_alert.py:6726-6729`); all perimeter alerts go through NM |
| `AUDIT_nm_no_channel_fired_2026_11_13.md` | 520 no_channel_fired rows; delivery-rate sensor reads 100 % while alerts drop (health signals do not count drops) |
| `AUDIT_ha_side_alerting_reconciliation.md`, `AUDIT_nm_rename_impact.md`, `PLANNING_zone_safety_alert_split.md`, `PLANNING_onboarding_simplify*.md` | Skimmed: HA-side automations overlap; NM entity names; zone chip bands; onboarding auto-detect-and-confirm precedent |
| `ONBOARDING_SIMPLIFY_D8_knob_inventory.md` | Room-create knobs only. **No NM content**; ONBOARDING-SIMPLIFY-1 is parked until the Wigton first-run |

### 1.3 Memory bodies read
| Memory | Decision to keep |
|---|---|
| `feedback_alert_latency_over_precision.md` | Time-sensitive alerts send now with what is known; late identity is a quiet follow-up; waits ship at 0 |
| `feedback_page_operator_whatsapp_imessage.md` | For prompt decisions, two channels, because either bridge can be down |
| `feedback_wall_panel_push_quiet_window.md` | Silent pushes need no quiet window; never light the Master panel at night |
| `feedback_quiet_on_non_events.md` | "Start quiet and earn attention"; send nothing on no-news ticks |
| `project_nm_bb_wa_audit_2026_05_30.md` | Dedup key `{event_type}:{location}` is deliberately not per-person; the speced rate limiter was later built as the token bucket |

### 1.4 Prior-art verdicts for what §6-§7 propose
| Piece | Verdict | Where |
|---|---|---|
| Recipients from residents | REUSE `is_resident` | `security_lock_regime.py:193` (cited by the garage plan §1.3) |
| Phone push service per person | REUSE the person ↔ HA user walk | `notification_manager.py:4355-4378`, `hvac_override.py:880-907` |
| Quiet = house Sleep | REUSE (already default) | `notification_manager.py:5530-5536` (`sleep`, `home_night`) |
| Severity → channel table | REUSE the routing matrix shape as the default | `notification_manager.py:5967-6110` (`_route_for_recipient`) |
| Life-safety set | REUSE, unchanged, rung 1 | `const.py:5254-5262`, extras `:5446-5457` |
| Digest | REUSE `_fire_digest` / `get_pending_digest` | `notification_manager.py:6400`, `database.py:4911` |
| No-route trip-wire | REUSE (already exists) | `notification_manager.py:2573` (`nm_no_route`, HIGH) |
| One-screen form | BUILD (the form), on top of existing keys | nothing equivalent; the routing step is ObjectSelector YAML |

---

## 2. Inventory of every alert

Legend for **Class**: **LS** life-safety, **SEC** security, **ACT** actionable (a person should do something),
**INFO** informational, **DIAG** diagnostic-only. **Recv** = who receives: NM recipients (`nm_persons`) through the
router unless noted; "house" = speakers/lights/wall panel (recipient-less). **Channels** = what it CAN reach given its
severity and default channel floors (`const.py:5212-5217`: Pushover MEDIUM, phone push HIGH, WhatsApp HIGH, iMessage
HIGH, speech CRITICAL, lights HIGH). Live Madrone floors are stricter (phone push HIGH, the rest CRITICAL, speech and
lights off; card HVAC-S10-NOTIFY-UNDELIVERED-1), so at Madrone a MEDIUM/LOW alert reaches **nobody**. **Ack** = ack /
undo / action button.

### 2.1 Life safety (Safety coordinator → `NotificationAction` → `manager.py:1170`)
| Producer | hazard_type | Severity rule | Channels | Trigger | Ack | Class |
|---|---|---|---|---|---|---|
| `safety.py:2847` `_hazard_notification_action` | smoke, fire, carbon_monoxide | hazard severity (CRITICAL for these) | all + speech + lights + panel; bypasses quiet and mutes (`notification_manager.py:5996-6000`) | sensor on | ack (safe word, Companion action, ack button `button.py:548`); repeats until ack | LS |
| same | water_leak, flooding, freeze_risk | hazard severity | as above when CRITICAL | leak sensor / temp | as above | LS |
| same | high_co2, high_tvoc, high/low_humidity, overheat, hvac_failure | banded by room type; volume thresholds in the volume step | HIGH → push; MEDIUM/LOW → void at Madrone | sensor bands | none | ACT (overheat, hvac_failure) / INFO (air quality, humidity) |

### 2.2 Security
| Producer | hazard_type | Severity rule | Channels | Trigger | Ack | Class |
|---|---|---|---|---|---|---|
| `security.py:1340`, `:1357` `_handle_census_intent` | intruder | HIGH | push+ | unknown person in census | ack (security-ack persons, `const.py:5396-5411`) | SEC |
| `security.py:1885`, `:1902` `_verdict_to_actions` | intruder / per verdict | verdict severity | per severity | entry verdict | ack for intruder | SEC |
| `security.py:1792`, `:1805`, `:1822` | (none) / investigate | LOW / MEDIUM | void at Madrone | entry notify / investigate | none | INFO / SEC |
| `security.py:1671` | security_state_change | per state | per severity | auto-follow arm/disarm | ack | INFO |
| `security.py:2142`, `:2168`, `:2188` | (none) | MEDIUM | void at Madrone | lock check unavailable / retry cap / periodic | none | ACT |
| `security_lock_freshness.py:348`, `:427`, `:528` | lock_unverified | HIGH | push+ | lock state not verified | none | ACT |
| `security_lock_freshness.py:408` | (none) | MEDIUM | void | lock signal cleared | none | INFO |
| `security_lock_regime.py:1663` | still_locked hazards | HIGH | push+ | garage lockout still locked | none | ACT |
| `security_lock_regime.py:2133` | lock_release_uncorroborated | HIGH | push+ | lockout released with no resident arrival | none | SEC |
| `security_lock_regime.py:2343`, `:2373` | away_lock_release_failed, lockout_release_failed | HIGH | push+ | lock write failed | none | ACT |
| `security_lock_regime.py:2895` | away_lock_not_taken | LOW | void | away lock skipped | none | INFO |
| `perimeter_alert.py:2141`, `:3983` | exterior_person, exterior_vehicle | by house state (`perimeter_alert.py:2280-2345`, fail-safe CRITICAL); per visit, visit minimum HIGH (`const.py:2532`) | push + WhatsApp only for exterior_person since v5.109.13 | camera person/vehicle | Companion actions; quiet identity follow-up `:6696` | SEC |
| `perimeter_alert.py:3307`, `:6198` | (none) | MEDIUM | void at Madrone | alert storm / summary | none | DIAG |
| `notification_manager.py:5273`, `:5298` | (none) | LOW | void | perimeter silenced / resumed | none | INFO |
| `security_garage_auto.py:1236` (`_page_once`, one per key per local day, in memory) | garage_auto_readiness, garage_auto_config, garage_input_dead, garage_door_unhealthy, garage_close_failed, garage_auto_tripwire | per call | per severity | garage auto states | `URA_GARAGE_CLOSE` Companion action | ACT / DIAG |
| `transit_validator.py:3488` | (none) | LOW | void | transit notice | none | DIAG |
| `zone_monitoring_tripwire.py:115` | zone monitoring leak | MEDIUM | void | pager leak trip-wire | none | DIAG |

### 2.3 HVAC
| Producer | hazard_type | Severity | Trigger | Class |
|---|---|---|---|---|
| `hvac_override.py:8278` `_send_nm_alert` | hvac_override | HIGH default map | arrester revert / compromise / startup audit / AC reset / **AC reset FAILED** | INFO (reverts) / ACT (reset failed) |
| `hvac.py:2147` | s1_reclaim_rate_high | MEDIUM | > 3 reclaims / 30 min | DIAG |
| `hvac.py:2227`, `:5546`, `:5575`, `:5606` | hvac_temp_arrester_override | LOW | override started / ending / ended | INFO |
| `hvac.py:4613` `_s10_notify` | s10_restore_not_taking, s10_preset_range_call_failed, s10_preset_range_not_sticking, s10_settle_held, thermostat_not_holding (HIGH); s10_restore_pending, s10_switch_unresolved_backstop, s10_restart_default_off_restore_pending (LOW) | per call | Custom Preset Ranges latches | ACT (HIGH ones) / DIAG (LOW) |
| `hvac.py:5508` | hvac_degraded_room | MEDIUM | room degraded | DIAG |
| `hvac.py:6093` `_fast_path_nm` | hvac_fast_path_runaway, hvac_fast_path_write_ceiling | per call | fast-path write caps | DIAG |
| `hvac.py:10088` | carrier_reload_ineffective, carrier_reload_ambiguous, carrier_stale_* | per call | Carrier stale reload | ACT |
| HVAC health monitor (STATE_OF_PLAY header 2026-12-10) | hvac.health.h1-h9 | HIGH, cap 6/day, switch `HVAC Health Alerts` (`switch.py:4982`) | equipment health | ACT |
| `hvac_egress.py:963` | hvac_egress | LOW | door open pause | INFO |
| `hvac_excursion.py:347`, `:485` (stuck signal) | stale_excursion_row, borrow_restore_failed | default MEDIUM | borrow bookkeeping | DIAG / ACT |
| `hvac.py:3262` (stuck signal) | zone_stale_occupancy | default | D6 failsafe | DIAG |
| Repairs `hvac.py:7856`, `hvac_strategy.py:1821` | thermostat Repairs | WARNING | ecobee hold / heat_cool | ACT |
| Persistent `hvac_override.py:7324` / `:7702` | "AC Ramp Lockout" create / dismiss | n/a | ramp lockout | DIAG |

### 2.4 Energy / EVSE
| Producer (`energy.py` via `_send_nm_alert` `:11984`) | hazard / title | Severity | Class |
|---|---|---|---|
| `:3923` | envoy_offline | high | ACT |
| `:7277` | ev_must_start_by_held ("Car charging start held") | medium | ACT (void at Madrone) |
| `:8296` | evse_sensor_offline | high | ACT |
| `:8471` | circuit_anomaly (tripped breaker, NM-suppressed by default, `CONF_TRIPPED_BREAKER_ROUTE_NM`) | — | ACT |
| `:8490` | generator | high | INFO |
| `:11332` | Storm Guard switched on | — | ACT |
| `:11444`, `:11482` | overnight fill not sized / fell short | — | INFO |
| `:11555` | grid charging for storm | low | INFO |
| `:13586` | summer peak export not run N days | medium | ACT |
| `:13711` | load shedding on export days | low | INFO |
| `:14184` | evse_fill_priority (EVSE paused for battery fill) | — | INFO |
| `energy_battery.py:1607`, `:2396`; `energy_write_verify.py:1854` | soc_stream_divergence, soc_source_divergence_d2, cloud_settings_lag_d2, envoy_write_verification (security-ack hazard, `const.py:5406-5411`) | per call | DIAG / ACT |
| Repairs `__init__.py:992`, `:1577`, `:1613`, `:3979` | ec_role_entity_broken, energy_envoy_invalid | WARNING / ERROR | ACT |
| stuck signal `__init__.py:4195` | tou_rate_file_rejected | default | ACT |

### 2.5 Presence, census, rooms, music, rules, identity (mostly `fire_stuck_signal`)
| Producer | kind | Severity | Class |
|---|---|---|---|
| `presence.py:7465` (direct) | wake-backstop fired | MEDIUM | DIAG |
| `presence.py:4459`, `:4568`, `:7215` | sleep_raw_hold, zone_hold_all_away, guest_stay_long | default | DIAG / INFO (guest_stay_long) |
| `coordinator.py:219`, `:237`, `:256`, `:303`, `:3968`, `:4089`, `:4917`, `:7394` | p22_bed_cap (HIGH), max_active_failsafe, ble_hold_cap, chatter, dutycycle_excluded, exit_lights_still_on (HIGH) | default MEDIUM unless noted | DIAG (exit_lights_still_on ACT) |
| `actuator_reconciler.py:1174` | actuator_flap_quarantine | default | DIAG |
| `camera_census.py:151` | camera_stuck | default | DIAG |
| `crossing_vision.py:1660-2453` (9 sites) | crossing_vision_* , crossing_ledger_* | LOW/MEDIUM/default | DIAG |
| `transit_validator.py:3361` | egress_edge_anchor_zero | HIGH | DIAG |
| `room_entities.py:148` | room_entity_unresolved | HIGH | DIAG |
| `person_sighting.py:918` | sighting trip-wires | default | DIAG |
| `room_rules_health.py:140` | room_rule_silent | default | DIAG |
| `music_following.py:2178`, `:3441` | music_follow_silent (HIGH) | per call | DIAG |
| `__init__.py:2007` | room_name_desync | default | DIAG |
| `_loop_stall_watchdog.py:213` | event_loop_stall | default | DIAG |
| `notification_manager.py:7818` + persistent `:7804` | NM channel dead | HIGH | ACT |
| `notification_manager.py:2620` | nm_no_route | HIGH | DIAG (integrity) |
| `notification_manager.py:7998`, `:8106` | Routine Pattern Shift, Weekly Routine Digest | LOW | INFO |
| `manager.py:620` | decision_training | MEDIUM | ACT (asks a question) |
| `decision_calibration.py:2056` `_page` | calibration pages | per call | DIAG |
| `cm_rebind.py:419` | cm_rebind_missed | MEDIUM | DIAG |
| `switch.py:5377` | NM suppression not restored across restart | HIGH | DIAG |
| `optimization.py:5383`, `:6055` | write-volume trip-wire (CRITICAL), optimizer findings (mapped) | CRITICAL / per finding | DIAG |

### 2.6 Side doors (do not go through NM)
| Door | Sites | Who sees it | Class |
|---|---|---|---|
| Repairs | `__init__.py:992/1577/1613/1662/3979`, `coordinator_gate.py:85`, `external_url_check.py:75`, `hvac.py:7856`, `version_check.py:78`, `hvac_strategy.py:1821`, `switch.py:1043` | HA admin in Settings | ACT (setup problems) |
| Persistent notifications | `button.py:287` (config dump), `:1339` (AC ramp dump), `:1682` (DB vacuum), `hvac_override.py:7324`, `notification_manager.py:7804` | HA sidebar bell | DIAG |
| Legacy room safety notify | `aggregation.py:1643-1656` (`CONF_NOTIFY_SERVICE`) | any notify service | dead whenever the coordinator manager exists (`aggregation.py:1627-1628`) |
| Room data export | `button.py:508` | room notify service | DIAG |
| Test buttons | `button.py:675` (nm_test HIGH), `button.py:2718` (perimeter test), `notification_manager.py:6942` | NM recipients | test |

**Count:** ~80 distinct hazard_type / kind / title families. By class (approximate, a family can sit in two classes):
LS 6-7, SEC ~12, ACT ~22, INFO ~14, DIAG ~38. Diagnostics are the largest class and, by their own design, they
should reach an owner's digest, not a phone.

---

## 3. Inventory of every setting that shapes alerts

"Mortal?" = could a normal person choose it correctly without reading code. Y / N / ? (only with a good default).

### 3.1 Notification Manager options flow (61 fields; +12 for each person after the first)
| Step (config_flow.py) | Fields | Default | One sentence | Mortal? |
|---|---|---|---|---|
| Channels `:9676` (15) | Pushover on / min severity / service; phone push on / min severity; WhatsApp on / min; iMessage on / min; speech on / min / speakers; lights on / min / lights | all OFF; severities `const.py:5212-5217` | which channel is on and the lowest severity it carries | on/off ?, severity N, service N |
| People `:9790` (12 per person) | person, Pushover key, Pushover device, phone push service, WhatsApp number, iMessage handle, delivery pref, morning digest time, evening digest on, evening time, digest channels, personal safe word | empty | how to reach each person and when they get a summary | person Y, contacts Y, service N (derivable), delivery pref ?, digest channels N |
| Quiet `:9914` (7) | quiet follows house state, manual start/end, life-safety repeat schedule, safe word, silence duration, security ack persons | True / 22:00 / 07:00 / standard / "" / 30 min / [] | when alerts are held, how alarms repeat, how to stop them | quiet Y, schedule ?, safe word ?, silence N, ack persons N (derivable) |
| Cooldowns `:10004` (7) | cooldown for smoke 2, CO 2, flooding 5, water 10, freeze 15, intrusion 3, other 10 (min) | `const.py:5220-5226` | minimum time between repeats of one hazard | N |
| Volume `:10054` (15) | breaker zero window + route to NM, lock-unavailable dedup, humidity log/medium/high, humidity swing delta/min, CO2 log ceiling, TVOC high/sustained, safety discovery blocklist, optimizer HIGH allowlist, stuck-signal NM on, stuck-sensor exclusion | per const | noise thresholds for sensors and producers | N |
| Routing `:10425` (5) | per-person matrix (YAML), per-person hazard overrides (YAML), DND-bypass severities, mute default minutes, extra life-safety hazards | {} / {} / CRITICAL / 60 / () | per-person routing exceptions | N (raw YAML) |

### 3.2 Other alert-shaping settings
| Setting | Where | Default | Mortal? | Note |
|---|---|---|---|---|
| Integration notify service / target / level | `async_step_default_notifications` `config_flow.py:11555` (3) | — | N | feeds only the legacy room path, dead under the coordinator manager |
| Room notifications (6 per room) | `async_step_notifications` `:3451` / `:15869` | — | N | override, service, target, level, alert lights, colour; the service/level are read only by `aggregation.py:1643-1668` (dead path) and `button.py:485` (export); alert lights read by `automation.py` |
| Perimeter alert hours start/end | `const.py:2515-2516` 23-5 | Y | |
| Perimeter vehicle hours start/end | CONF_PERIMETER_VEHICLE_HOURS_* | ? | |
| Perimeter identity follow-up, single-source demote, zone-agreement demote, VLM gate, egress known x-corr gate | CONF_PERIMETER_* | N | precision knobs |
| Perimeter enrichment (enabled, provider, provider id, model, max tokens, person sensors) | CONF_PERIMETER_ENRICHMENT_* (6) | N | AI description |
| Perimeter notify service / target | CONF_PERIMETER_ALERT_NOTIFY_* | retired (`perimeter_alert.py:6726-6729`) | — | still imported by `config_flow.py:819` |
| Routine change notification mode | CONF_ROUTINE_CHANGE_NOTIFICATION_MODE + `select.py:428` | ? | |
| Daily energy notify | CONF_NOTIFY_DAILY_ENERGY | Y | |
| Optimizer quiet-hours source | CONF_OPTIMIZER_QUIET_HOURS_SOURCE | N | |

### 3.3 Entities
| Entity | Site | Mortal? |
|---|---|---|
| Number: NM bucket capacity, refill/min | `number.py:4352`, `:4409` | N (module-const material) |
| Number: mute default minutes | `number.py:4477` | ? — **duplicates** the options field `CONF_NM_MUTE_DEFAULT_DURATION_MINUTES` |
| Number: perimeter enrichment timeout | `number.py:4536` | N |
| Switch: messaging kill switch | `switch.py:5220` | Y (the "stop everything" button) |
| Switch: dry run | `switch.py:5478` | N (testing) |
| Switch: HVAC Health Alerts | `switch.py:4982` | Y |
| Switch: path-aware notifications | `switch.py:7361` | N |
| Select: routine notification mode | `select.py:428` | ? |
| Select: perimeter VLM gate | `select.py:1196` | N |
| Buttons: ack, test, mute primary, perimeter test | `button.py:548`, `:610`, `:694`, `:2590` | Y (actions, not settings) |

### 3.4 Count
| Group | Fields |
|---|---|
| NM options flow | 61 (+12 per extra person) |
| Legacy integration + room notify | 3 + 6 per room |
| Perimeter alert-shaping | ~15 |
| Misc CONF | 3 |
| Entities (non-button) | 10 (one duplicate) |
| **Total** | **~95 before multipliers** (Madrone with ~40 rooms: ~330 if every room's notify step is counted) |

About 12 are choosable by a normal person without help: the people, their contacts, quiet at night, the kill switch,
HVAC health alerts, perimeter hours, daily energy, and the on/off of each channel.

---

## 4. Known defects folded in (not re-carded)

### 4.1 Each defect and what it says about the design
| Card | State | What it shows | Where it lands in this audit |
|---|---|---|---|
| NM-WHATSAPP-SECOND-LINE-SENDER-1 | planned | WhatsApp alerts go from the main line to itself, so the phone never rings (`notification_manager.py:2903-2918` has no entry_id) | A channel that "works" but is silent. The default per channel must include "does it make a sound"; §6 derives the sender from the second line when present |
| HVAC-S10-NOTIFY-UNDELIVERED-1 | parked | LOW/MEDIUM HVAC notices reach nobody under the live floors; digest skips them | The general void (§5 rule D): anything that reaches no channel must reach the digest |
| NM-TTS-ENGINE-TARGET-1 | parked | `tts.speak` names no engine, so speech fails if switched on (`_send_tts` ~:2407, `_announce_ack` ~:3916) | The speakers choice in §7 must derive or ask the engine at the same time |
| TRUST-APPROVE-UNDO-DIGEST-1 | parked | approve/undo buttons + weekly digest for rules/music | Same action-handler + digest machinery as §7 Advanced; do not build a second digest |
| NM-ROUTING-FORM-UNREAD-1 | done v5.109.13 | form saved where the router never read; nobody noticed because nobody can use a YAML form | The routing form should become two plain toggles per person (§7) |
| PERIMETER-ALERT-STORM-AWAY-1 | shipped_organic v5.109.13 | ~50 alerts x 4 channels in one hour for one visitor | Rule B (one alert per event) is the right shape; extend it beyond perimeter |

### 4.2 Contradiction found (code vs docs)
- HVAC STATE_OF_PLAY line 140 says the three `_s10_latch` NMs were raised to HIGH in v5.103.69, and the card
  HVAC-S10-NOTIFY-UNDELIVERED-1 `why` still lists `s10_restore_not_taking`, `s10_preset_range_call_failed`,
  `s10_preset_range_not_sticking` as undelivered LOW/MEDIUM. Code: the `_s10_notify` callers carry
  `severity="HIGH"` for the latches (`hvac.py` near `:4613` caller grep, §2.3). **The card text is stale on those
  three**; the LOW ones (`s10_restore_pending`, the switch backstop, restart default-off) remain undelivered at Madrone.
  The card should be updated by whoever next touches it; this audit changes no card.
- `CONF_NM_MUTE_DEFAULT_DURATION_MINUTES` is both an options field (`config_flow.py:10425` step) and a Number entity
  (`number.py:4477`). Two homes for one value.

---

## 5. What a good default is

### 5.1 Principle (proposed, for operator review)
**A. Life safety is always loud, everywhere, and stays open until someone acks.** The first alert goes everywhere
(`NM_LIFE_SAFETY_HAZARDS` rung 1; additive extras only; bypasses quiet hours and mutes). Repeats are gentle
(NM-REPEAT-SCHEDULE-GENTLE-1, v5.109.17, operator 2026-12-25): smoke/CO/flood/leak/freeze/fire and extras repeat on the
phone at +5 and +15 min, on phone + WhatsApp + iMessage at +30 min, then every 6 h until ack; intruder at +2 and
+10 min, then a line in every summary (6 h phone pages if nobody routed has a summary). Speech only on the first
alert. An acknowledged alarm stays quiet until it clears and comes back. No setting can stop paging early.
**B. Security pages once per event, loudly only when it matters.** Away or asleep: one loud alert per visit with an
image, then quiet "still there / now at X" follow-ups (v5.109.13 shape). Home and awake: one quiet push, no repeat.
Ack/"it's me" action on the alert.
**C. "Please act" pages once, at a sensible hour.** Phone push, normal sound, no repeat; during quiet hours it waits
for the morning summary unless it is getting worse (a failed lock, a garage that would not close).
**D. Information and diagnostics never page; they go to the summary.** Every alert that reaches no channel lands in
the next summary; nothing is dropped silently. Diagnostics go only to the house owner (HA admin), in a separate
"house health" block.
**E. Severity decides the channel; people choose only people.** The per-channel severity floors become a fixed table,
not settings.
**F. Nothing pages at night except A, and B while away or asleep.**
**G. Every message must make a sound when it is meant to.** A channel that delivers silently (WhatsApp self-chat) is
not counted as a loud channel.

These are consistent with every decision in §1.2-§1.3: latency over precision (B sends at once), non-fatiguing (D),
two channels for prompt decisions (A/B use push + one messaging channel), latch-until-ack (A).

### 5.2 Default per alert class
| Class | Who | Channels (default) | Sound | Quiet hours | Repeat | Action |
|---|---|---|---|---|---|---|
| LS | every resident + house (operator decision 12-22: the only class others get by default) | push (critical sound), WhatsApp/iMessage if set, speakers + lights if set | loud | ignored | until ack (today's schedule) | Ack |
| SEC, away/asleep | house owner (others only if opted in) | push with image + one messaging channel | loud | ignored | none; quiet follow-ups per visit | "It's me / ack" |
| SEC, home/awake | house owner (others only if opted in) | push | quiet, no siren (operator 12-22) | held | none | open camera |
| ACT | house owner (others only if opted in) | push | normal | held to the morning summary unless escalating | none (daily latch) | the fixing action where one exists |
| INFO | house owner; others if opted in | summary | — | — | — | — |
| DIAG | owner only | summary "house health" block | — | — | — | — |

### 5.3 Derived from the house instead of asked
| Value | Derivation | Prior art |
|---|---|---|
| Recipients | life safety: residents (`person.*` with an HA user); everything else: the house owner (HA owner user's person). Operator 12-22: "1 operator gets alerts by default. Only life safety goes to others by default" | `is_resident` `security_lock_regime.py:193` |
| Owner (diagnostics) | HA owner / admin user's person | person ↔ user walk `notification_manager.py:4355-4378` |
| Phone push service per person | the person's mobile_app device (phone, not tablet: garage plan INV-O5) | garage plan D1; `notification_manager.py:4355-4378` |
| Quiet hours | house Sleep / home_night | already default `notification_manager.py:5530-5536` |
| Who can ack security | the house owner plus anyone opted in to security | replaces `CONF_NM_SECURITY_ACK_PERSONS` |
| DND bypass | from class (A, and B while away/asleep) | replaces `CONF_NM_PERSON_DND_BYPASS_SEVERITIES` |
| WhatsApp sender | the second-line entry when present | NM-WHATSAPP-SECOND-LINE-SENDER-1 |
| Speech engine | HA Cloud voice if installed, else the first `tts.*` | NM-TTS-ENGINE-TARGET-1 option B |
| Channel severity floors | fixed by §5.2 | replaces 6 severity selects |

Explicit wins, as in the garage plan (INV-O1): any stored value is used verbatim and no derivation runs for it.

---

## 6. Proposed minimal surface

### 6.1 What a normal person sees (one "Alerts" screen)
1. **Who gets alerts** — residents, pre-ticked. Per person URA shows what it found: "Oji: iPhone app (push), WhatsApp
   +1…, iMessage", or "Jaya: no phone app — install the HA app" (the garage plan's ready / cannot pattern).
2. **Extra ways to reach them** — WhatsApp number and iMessage handle per person (optional, only shown when the bridge
   integration is installed).
3. **Quiet at night** — on (follows the house Sleep state). Off = page any time.
4. **Daily summary** — 08:00 (time picker; off allowed).
5. **Speak alarms on these speakers** — optional; for life safety only.
6. **Flash these lights for alarms** — optional; for life safety only.

Plus the existing actions, unchanged: Test alert button, Stop all messages switch (kill switch).

### 6.2 Advanced (collapsed section, about 20 fields)
Life-safety repeat schedule; safe word (house + personal); silence duration; mute default (one home, the Number entity
or the field, not both); extra life-safety hazards; per person "only urgent alerts" (replaces the YAML matrix) and
"also send house health" (owner override); evening summary; perimeter hours and vehicle hours; Pushover (key, device,
service) for those who use it; the volume group (humidity/CO2/TVOC bands, breaker window) under one "Sensor
sensitivity: normal / fewer alerts" select with the raw numbers behind it.

### 6.3 Derived or fixed (removed from forms)
Six channel severity selects; six channel on/off toggles (on when a contact exists); phone push service; digest
channels; delivery pref (replaced by rule D); security ack persons; DND-bypass severities; the seven cooldowns (module
constants, rung 1); token bucket capacity/refill (module constants); the YAML routing matrix and hazard overrides
(kept readable for existing installs, not shown); the legacy room notify service/target/level and the integration
default notify (verify zero readers first, then the three-bucket triage, not a blind delete); the retired perimeter
notify keys; dry run (developer).

### 6.4 Before / after
| | Before | After |
|---|---|---|
| Main screen choices | 61 NM fields over 6 steps (+12 per person) | **6** on one screen |
| Advanced | — | ~20 |
| Derived / fixed | — | ~60 |
| Room-level notify fields | 6 per room | 0 (alert lights stay with the room's lights) |
| Out-of-box result | nobody alerted | the house owner gets every class; every other resident with the HA app gets life safety |

---

## 7. Invariants a simplification must keep (candidate falsifiable forms, for the plan)

- **INV-LS:** under any setting value, a CRITICAL `NM_LIFE_SAFETY_HAZARDS` alert reaches at least one loud channel of
  every recipient and repeats until acked. Break: a derived recipient list that is empty, or a "quiet at night" that
  holds smoke.
- **INV-NO-VOID:** every alert that reaches no channel for a recipient is in that recipient's (or the owner's) next
  summary. Break: a MEDIUM `s10_restore_pending` with no audit-to-digest path.
- **INV-EXPLICIT:** a stored per-person or per-channel value is used verbatim. Break: Madrone's current floors silently
  replaced by the table.
- **INV-ONE-PER-EVENT:** one security event produces one loud page per recipient. Break: two NVR sensors of one camera.

---

## 8. Measure before build

### 8.1 Measured usage (from `AUDIT_nm_alerts_usage_2026_12_22.md`; Madrone 30 days, Wigton 3 days)
| Finding | Number | What it means for defaults |
|---|---|---|
| Alert events to the digest vs immediate | 2,568 of 3,524 (73%) vs 939 (27%) | rule D already carries most of the load; keep it the default |
| Pushes from perimeter Person Detected / Escalated | 4,458 of 5,191 (86%) | the phone-buzz problem is one type; fix the type (v5.109.13) before the form |
| Pushes that were repeat rounds | 3,352 of 5,191 (65%) | security and "please act" default to no repeat (§5.2) |
| CRITICAL events fanned to all 4 channels | 300 of 300 | CRITICAL default = push + one messaging channel, not all four |
| CRITICAL acked | 32 of 300 (11%), median 15 min; HIGH (639) has no ack path | ack-until-repeat is for life safety only; security needs a one-tap "it's me", not a repeat |
| Digest items | 2,616 in 30 days (~87/day): stuck_signal 861, circuit anomaly 520, presence 356, low humidity 242; Garage A chatter 269 | the digest needs collapse-by-device and a separate owner "house health" block (rule D) |
| Reached nobody | 17 Madrone, 21 Wigton (all deep-night vehicle alerts there, 7% of Wigton alerts) | INV-NO-VOID: quiet-hours holds must land in the morning summary |
| Off-default `nm_*` keys | Madrone 15 of 31 set; Wigton 3 | Madrone's changes = channels turned on (Pushover, WhatsApp, iMessage, companion), floors raised to CRITICAL, speakers, a light, safe word, ack person, one hazard override, blocklist. Default should be: channels on when a contact exists; messaging channels only for CRITICAL / away security |
| Keys never set at either house | dry run, buckets, mute default, routing matrix, DND bypass, extra life-safety, `nm_a*` (except blocklist), stuck-signal switch | candidates for constants or Advanced (§6.2-6.3) |
| Cooldowns | 7 keys stored, all at default, both houses | constants |
| Recipients | one `nm_persons` entry at each house; presence names 4 residents at Madrone | nobody else in the family receives alerts today; derived residents would change that (needs the operator's yes) |
| HA-side automations that notify outside NM | 3 enabled and fired at Madrone (outside lights, office leave, wall-panel CPU), 15 more off | they bypass quiet hours and the digest; list them on the Alerts screen as "other things that message you" (read-only) |
| Channel failures recorded | 0, but `NM_DELIVERED_FAILED` is written at only one site (`notification_manager.py:2356`) | "delivered" is not proof; dead-channel alert stays |

### 8.2 Questions the data had to settle (Q1, Q2, Q4, Q6, Q7 answered by §8.1; Q3 partly; Q5, Q8, Q9 open)
| # | Question | Source | Decision it gates |
|---|---|---|---|
| Q1 | Fire count per hazard_type / kind, 30 days, both houses | `notification_log` / `notification_audit` rows | whether the DIAG share really is ~half (§2 count) and which producers are noisy |
| Q2 | Delivered vs `no_channel_fired`, per severity | NM audit outcome column | size of the void (rule D) |
| Q3 | Ack rate and time to ack, by hazard | ack registry | whether security needs an ack at all when home |
| Q4 | Repeats sent per episode | NM repeat rows | whether the LS schedule default is tolerable |
| Q5 | Pages during quiet hours, by class | audit rows x house state | rule F, which classes must wait for morning |
| Q6 | Which channels actually delivered (and WhatsApp silent ones) | per-channel outcome | default channel set per class |
| Q7 | Safe word, mute, silence, routing matrix, dry run: ever used? | inbound counters, options | which Advanced items can go to constants |
| Q8 | Wigton: who is configured, what fired | Wigton NM config + log | whether derived recipients work at a second house |
| Q9 | Digest contents size per day | `get_pending_digest` | whether one summary stays readable once rule D adds the void |

### 8.3 Parked decisions waiting on the data
- Exact class for each ACT vs INFO family (Q1, Q3).
- Whether security-at-home pages at all, or goes to the summary (Q3, Q5).
- Whether the cooldown and bucket knobs can become constants without a volume regression (Q1, Q4).
- Whether to remove or hide the legacy room notify fields (needs a zero-reader check plus Q7).
- Size of the "house health" block, and whether it needs its own cadence (Q9).

---

## 9. Rough split into cycles (no tier assigned)

0. **Noise first** (driven by §8.1) — confirm the v5.109.13 per-visit fix removed the perimeter repeats; CRITICAL
   fan-out to push + one messaging channel by default; digest collapse by device.
1. **No void** — every undelivered alert lands in the summary (rule D, INV-NO-VOID); re-grade producer severities
   against §5.2 after Q1. Folds HVAC-S10-NOTIFY-UNDELIVERED-1.
2. **Derived recipients and channels** — residents, phone service from the registry, owner for diagnostics, WhatsApp
   second-line sender, speech engine. Folds NM-WHATSAPP-SECOND-LINE-SENDER-1 and NM-TTS-ENGINE-TARGET-1.
3. **One Alerts screen** — the 6-choice form, Advanced section, routing YAML replaced by per-person toggles, legacy
   notify triage, duplicate mute knob resolved.
4. **Actions on alerts** — ack / "it's me" / fixing actions and the approve-undo digest. Folds
   TRUST-APPROVE-UNDO-DIGEST-1.

## 11. The configuration journey (operator scope addition, 2026-12-22)

Operator, verbatim: "Let's add the configuration layer to the simplification and how sprawling it is to set simple
notifications for a house or person."

### 11.0 Where the settings live
- **Coordinator Manager entry → Configure → coordinator menu → Notification Manager.** Its menu has three items
  (`config_flow.py:1279-1286` `_COORDINATOR_MENU_STEPS["notification_manager"]`):
  - "Notifications" = a **4-screen chain**: channels (15 fields, `:9676`) → one person (12, `:9790`) → quiet (7,
    `:9914`) → cooldowns (7, `:10004`). Each screen's submit calls the next.
  - "Volume" (15, `:10054`).
  - "Routing" (5, of which matrix and hazard overrides are free-form object fields, `:10425-10700`).
- **Integration entry** → `default_notifications` (3, `:11555`, legacy notify service/target/level, reached from the
  menu at `:4187`).
- **Each room entry** → Notifications (6, `:3451` create / `:15869` options): legacy notify + alert lights.
- **Integration entry, perimeter fields** (~15; hours, demotes, enrichment).
- **Entities on the NM device**: kill switch, dry run, mute default, buckets, ack / test / mute buttons (§3.3).
- **Outside URA**: the HA companion app on each phone (login, notifications allowed, critical alerts on iOS), the
  Pushover integration + app, the WhatsApp bridge (`wa_bridge`, a second line needed for sound, card
  NM-WHATSAPP-SECOND-LINE-SENDER-1), BlueBubbles server + integration for iMessage, a TTS engine for speech.

### 11.1 Jobs, walked
| Job | Path today | Screens | Fields touched | Free-form object fields | Depends on another screen | Silent no-op risk |
|---|---|---|---|---|---|---|
| a. First set-up for a house | add NM coordinator → channels → person → quiet → cooldowns; plus each app/bridge outside URA | 4 (+1 menu) + HA-side setups | ~10 of 41 shown (turn on 1-4 channels, pick a person, type phone service / number / handle) | 0 | channel floors on screen 1 decide what the person on screen 2 ever receives | **yes**: all channels default OFF (`:9706-9780`); saving without ticking one sends nothing. The phone service is a typed string; a typo fails only at send |
| b. Add a second adult | re-enter "Notifications" → channels (unchanged) → persons (pick the new person, fill contacts) → quiet → cooldowns | 4 | 3-6 (person + contacts) of 41 shown | 0 | the person gets only channels enabled globally on screen 1 | the step stores ONE person per pass and replaces an entry with the same person (`:9810-9830`); nothing lists who is already configured |
| c. Only urgent things for one person / mute for a while | urgent: Routing → per-person matrix (object field). Mute: the "mute primary channel" button (`button.py:694`, primary channel only, duration from the Number `number.py:4477` or the options field of the same name) or the `nm_mute_person_channel` service | 1 (+menus) | 1 object field, or 1 button | **1** (matrix: person × severity × 6 channels) | matrix replaces the global floors for that person (`notification_manager.py:5967-5995`); life safety ignores both mutes and DND (`:5996-6000`) | before v5.109.13 the form's matrix was never read (NM-ROUTING-FORM-UNREAD-1) |
| d. Change where one alert type goes (12-22: outdoor person → push + WhatsApp) | Routing → per-person hazard overrides: `{exterior_person: {CRITICAL: {companion: true, whatsapp: true}, HIGH: {companion: true}}}` for one person | 1 (+menus) | 1 object field | **1** (person × hazard × severity × 6 channels) | the override bypasses the channel floors (layer B returns its own set, `:6043-6064`); whether a globally DISABLED channel named in an override still sends was not verified here | silently ignored until v5.109.13; per person, so a second recipient needs its own copy |
| e. Quiet at night | already on by default (follows house `sleep` / `home_night`, `notification_manager.py:5530-5536`); manual window on the quiet screen | 0 (or 3: chain to screen 3) | 0-3 | 0 | which severities break through lives on a different screen (Routing → DND-bypass) and life safety always breaks through; perimeter alert hours (integration entry) are a separate night window; Wigton's deep-night vehicle alerts were held with no digest row | quiet-held alerts reach nobody (§8.1: 17 / 21) |
| f. Stop a noisy alert type | no per-type off switch. Options: kill all messaging (`switch.py:5220`), raise a sensor band on Volume, turn off all stuck-signal NMs (`CONF_STUCK_SIGNAL_NM_ENABLED`), the breaker route toggle, the optimizer allowlist, the HVAC Health switch (`switch.py:4982`), or a hazard override mapping every channel to false per person | 1-2 | 1-15 | 0-1 | each is in a different place; most are coordinator-specific | the operator has to know which producer owns the alert. HA-side automations (3 live) cannot be silenced from NM at all |

### 11.2 Same concept, several places
| Concept | Places | Which wins (code) |
|---|---|---|
| Where an alert goes | (1) channel on/off + severity floor (`:9676`, `_channel_qualifies` `:6317-6320`); (2) per-person matrix; (3) per-person hazard override; (4) per-person mute; (5) per-person delivery pref (immediate/digest) | mute removes first, then override, then matrix, else floors (`notification_manager.py:5967-5995`); life safety overrides mute and DND (`:5996-6000`); delivery pref decides immediate vs digest afterwards |
| Per-person routing storage | `nm_persons[i]` inner keys vs the form's top-level per-person keys | since v5.109.13 an overlay in `_get_person_cfg` merges them (card NM-ROUTING-FORM-UNREAD-1) — two stores, one read |
| Night / quiet | NM quiet (house state or manual window), DND-bypass severities (Routing), perimeter alert hours, perimeter vehicle hours, optimizer quiet-hours source, room night-light quiet | NM quiet holds sends; DND bypass lets listed severities through; perimeter hours change the perimeter severity, not NM's hold; the optimizer reads NM's or its own source |
| Mute duration | options field `CONF_NM_MUTE_DEFAULT_DURATION_MINUTES` and Number `number.py:4477` | the Number persists back into options (one value, two editors) |
| Safe word | house safe word (quiet screen) and per-person safe word (persons screen) | per-person, empty falls back to house (`config_flow.py` persons step comment, FIX 5(a)) |
| Who may ack security | `CONF_NM_SECURITY_ACK_PERSONS` vs residents vs `nm_persons` | the ack list; empty falls back (const comment `const.py:5390-5396`) |
| Per-coordinator "send or not" | `CONF_TRIPPED_BREAKER_ROUTE_NM`, `CONF_STUCK_SIGNAL_NM_ENABLED`, `CONF_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS`, HVAC Health Alerts switch, routine-change notification mode select | each gates only its own producer before NM |
| Per-coordinator severity | humidity / CO2 / TVOC bands, perimeter house-state table, visit minimum `PERIMETER_VISIT_MIN_SEVERITY` (`const.py:2532`) | producer sets severity; NM routes it |
| Notify target | NM channels vs legacy room/integration notify service (dead under the coordinator manager, `aggregation.py:1627-1628`) vs retired perimeter notify keys vs HA-side automations | NM, except HA automations which run beside it |

### 11.3 Proposed configuration shape
One **Alerts** screen (Coordinator Manager → Notifications), built from the house:
1. **People** — one row per resident (derived from `person.*` with an HA user), ticked by default. Each row shows what
   was found: phone app (from the person's mobile_app device), Pushover, WhatsApp, iMessage (shown only when that
   integration is installed). Per row: **"Urgent only"** toggle.
2. **Quiet at night** — on (house Sleep).
3. **Daily summary** — time.
4. **Alarm speakers** / **alarm lights** — optional pickers.
5. **Alert types** — one row per class (Life safety: locked on; Security; Please act; Information; House health)
   with a destination select (Loud / Normal / Summary only / Off; Off not offered for life safety). Clicking a row
   opens the types in that class, each with the same select. This is where "outdoor person → push + WhatsApp" and
   "stop this noisy type" live, house-wide, without JSON.
Everything else under **Advanced** (§6.2), with the raw matrix and overrides kept readable for installs that have them
(explicit wins).

| Job | Before: screens / fields / object fields | After |
|---|---|---|
| a. First set-up | 4 + HA-side / ~10 of 41 / 0; default result: nobody alerted | 1 / 0-2 (confirm people) / 0; default: owner gets all alerts, other residents with the app get life safety |
| b. Add a second adult | 4 / 3-6 of 41 / 0 | 1 / 1 tick (and a contact if not derivable) / 0 |
| c. Urgent only / mute | 1 + menus / 1 / 1 | 1 / 1 toggle / 0; mute stays the button |
| d. Route one type | 1 + menus / 1 / 1, per person | 1 / 1 select / 0, house-wide (per-person override under Advanced) |
| e. Quiet at night | 0-3 / 0-3 / 0 | 0-1 / 0-1 / 0; held alerts land in the morning summary |
| f. Stop a noisy type | 1-2 in varying places / 1-15 / 0-1 | 1 / 1 select / 0 |

Open design point for the plan: the per-class destination select is a new store; it must map onto the existing
router layers (a house-wide hazard override) rather than a sixth layer.

## 10. Non-goals of this audit
No code, no card changes, no build tier, no change to the life-safety set or its repeat semantics, no new channel.
