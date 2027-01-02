# Universal Room Automation — VibeMemo

*Last updated: 2026-10-21 | Version 4 | Contributors: ojiudezue*

**Previously…** Version 3 ([vibememo_v3.md](vibememo_v3.md), to 2026-08-17) told the June → mid-August story: the Optimization Coordinator write-flood rollback, the cloud-first battery pivot, and the dead guest oracle. Versions 1–2 hold the earlier detail. Per-user trail: [current](users/ojiudezue/vibememo.md), [v2](users/ojiudezue/vibememo_v2.md) (09-26 → 10-21), [v1](users/ojiudezue/vibememo_v1.md) (to entry 147).

## What URA is

A Home Assistant custom integration running ~43 rooms across 5 house zones and 3 HVAC zones, with domain coordinators for Presence, Energy, HVAC, Safety, Security, Music Following, Notifications and Optimization. It drives rooms from fused occupancy, controls battery, EV and HVAC for cost, and is being generalized for more homes.

## Standing decisions and why

- **Single DB writer**, with a write-volume review per channel since the Optimization Coordinator flooded the queue. → [001](users/ojiudezue/entries/001_db_single_writer_architecture.json), [021](users/ojiudezue/entries/021_optimization_coordinator_v5_shipped_writeflood_incident_remediation.json)
- **Battery control is cloud-first; telemetry is local-first.** Local writes were silently ignored for ≥7 days. → [028](users/ojiudezue/entries/028_marathon_ev_deadband_cloud_first_writes_wave_dashboards.json)
- **Energy trust:** SmartHub > Emporia/SPAN > Envoy; SOC is Envoy; Emporia is the grid primary by operator ruling. A missing number beats a wrong one: rejected energy days write NULL and train nothing. → [003](users/ojiudezue/entries/003_energy_measurement_trust_hierarchy.json), [231](users/ojiudezue/entries/231_solar_counter_flap_corrupts_daily_energy.json)
- **One reserve governor** at the `_result` chokepoint before any storm hardening, because ~25 branches applied their own floors. Storm doctrine: alert → local applicability → local forecast → decide. → [213](users/ojiudezue/entries/213_reserve_governor_first_inclement_doctrine.json)
- **HVAC:** read the state-of-play doc first. S1's manual guard became four gates. URA's energy actions win over person protection, and that protection survives restarts. Thermostat brands are auto-detected code profiles. → [145](users/ojiudezue/entries/145_hvac_arc_four_workstreams_state_of_play_read_first.json), [152](users/ojiudezue/entries/152_s1_manual_guard_superseded_four_gates.json), [169](users/ojiudezue/entries/169_thermostat_profiles_in_code_autodetected_generic_net.json)
- **Predictions must beat a trivial baseline before anything actuates on them** (see below). → [230](users/ojiudezue/entries/230_predictions_not_trustworthy_dwell_model.json)
- **Change control is tiered by blast radius:** three framing-disjoint reviews for regression-prone work, with an adversarial-completeness pass at Tier 3. Measure before building, verify claims before working, trace both producer and consumer, and fix the implementation rather than overturn an operator decision. → [029](users/ojiudezue/entries/029_measure_before_build_failover_rescope.json)

## Sep → mid-Oct, compressed

The HVAC reset (09-25/26) traced Zone 1's strands to real Carrier manual holds created after URA's own return and consolidated ~25 cards into four workstreams → [148](users/ojiudezue/entries/148_zone1_strands_real_manual_holds_not_status_lag.json). URA went multi-home, which unparked the thermostat-brand abstraction → [166](users/ojiudezue/entries/166_multi_home_rollout_generalize_thermostat.json). Bulk room onboarding shipped → [178](users/ojiudezue/entries/178_onboarding_phase2_bulk_rooms_coordinators_addons.json). Z-Wave moved to Z-Wave JS UI on a PoE radio → [188](users/ojiudezue/entries/188_zwave_control_plane_zwave_js_ui_mrw10.json). Bills moved to meter counters → [191](users/ojiudezue/entries/191_ec_billing_meter_counters_option_b.json). Census work was held until its inputs are fixed → [184](users/ojiudezue/entries/184_census_hybrid_inputs_first.json).

## 2026-10-20/21

- **v5.103.78 recorder churn:** diagnostic sensors stopped rewriting unchanged values every tick, cutting URA's recorder rows from ~20.1k to ~8.8k per hour. HA-side recorder excludes cut ~18k more.
- **v5.103.79 bill prediction:** SmartHub cost to date plus same-weekday pricing for the remainder, with tracked accuracy (15% error vs 32–43% for a straight line). → [228](users/ojiudezue/entries/228_v5_103_79_bill_prediction_uses_smarthub_cost_and.json)
- **v5.103.81 EC shutdown save:** HA never unloads integrations on stop, so EC now stops its timers and persists in a shutdown job, and nothing can actuate after the DB writer closes. → [229](users/ojiudezue/entries/229_v5_103_81_energy_state_is_saved_at_shutdown_and_.json)
- **v5.103.82 solar CT counter:** the Envoy lifetime counter flaps, which made daily solar 0.0 or NULL on 36 of 40 days. The monotonic CT counter replaces it. → [232](users/ojiudezue/entries/232_v5_103_82_daily_solar_uses_the_production_ct_cou.json)
- **v5.103.83 dwell-model anomaly sensor:** a predictions audit found nothing trustworthy, because the Bayesian model counts arrivals, not dwell, and is never scored against a baseline. The anomaly sensor was rebuilt on a per-room hour-of-week dwell model and replayed: median 0 fires/day. → [233](users/ojiudezue/entries/233_v5_103_83_occupancy_anomaly_sensor_on_a_room_dwe.json)
- **Halo wall panels:** a separate opt-in integration with a typed service API, live on 7 panels. Bridge 1.7.0 fixed colour reporting, because HA had been dropping the colour without the colour mode.
- **OC goes agent-first (critical):** static detectors were ~90% noise, while a manual reason-fix-verify loop found real faults. The OC becomes a nightly URA agent acting within risk tiers: R0 observe, R1 silent reversible fixes, R2 visible fixes only when promoted and never during sleep, R3 never alone. It uses each coordinator's existing paths; a unified request API was rejected on cost. → [234](users/ojiudezue/entries/234_oc_agent_first_risk_tiered.json)

## 2026-11-13/14: names are not identity; dead inputs under live plans

The identity arc made the registry rule standing: no inferring platform, device, person or room from an entity name. → [298](users/ojiudezue/entries/298_registry_not_name_guessing.json) Unused AI rules and music following get fixed and ship on, with no shadow ladder. → [300](users/ojiudezue/entries/300_fix_not_retire_no_shadow_mode.json) Overnight 11-14 found why every per-room Bluetooth distance died on 10-20: the wall-panel proxies trip an all-or-nothing early return in Bermuda. → [305](users/ojiudezue/entries/305_bermuda_per_scanner_dead_panel_proxies.json) That dead input sat under the music repair's planned confidence gate, which as written would have followed no one. → [306](users/ojiudezue/entries/306_music_gate_on_dead_ble_confidence.json)

## 2026-11-16: quieting keys must match what a duplicate is

Interior vision ship 2 (describe a room by text, Foyer fisheye unwarped in URA) shipped as v5.108.32 with the face fallback held to the 0.75 naming bar, which leaves it Bluetooth-only until interior face confidence rises. The paging cap proved itself live on a recovered 4 a.m. page. Validation also found NM boot-settle collapsing distinct stuck-sensor kinds under one hazard type while the stuck latch recorded the dropped page as sent: the same shape as the circling de-dup miss two days earlier. → [329](users/ojiudezue/entries/329_boot_settle_swallows_distinct_stuck_kinds.json)

## 2026-11-20: evidence of who acted, and of who arrived

Two attribution fixes on the same day. A face at the door proves who walked through it, not that they just came home, so entry notices say "arrived" only when that person's phone arrival edge is in the window and "came in" otherwise → [343](users/ojiudezue/entries/343_arrived_vs_came_in_and_room_rules_built.json). Room rules had the mirror problem: HA drops a call's context after 5 s, so a slow shade would read as undone by hand. Reversal is now judged by which way the target's state moves, and review C's mutations pinned 14 untested trust sites → [344](users/ojiudezue/entries/344_room_rules_reversal_judged_by_state_not_context.json). The overnight pass also found the board two cards behind shipped code → [343](users/ojiudezue/entries/343_overnight_board_drift_shipped_cards_left_planned.json).

## Open questions

- OC: which fix types earn R1 first, and the promotion evidence for R2.
- Moving the forecast sensors onto the dwell model, and whether each beats persistence.
- Halo NM delivery (S1b/S2).
- Reserve governor and inclement rebuild (freeze versus wind as the outage cause).
- Envoy stream A/B/A; HVAC still-sleeper corroborator; reducing zones 2/3's Bryant schedules.
- PWA: auth hardening before any non-operator user.

The arrival engine then shipped as v5.108.33 under option B. Start and welcome scene act now. Stop and pause are held to a conservative ownership rule until a live MA test, because stopping chosen music is the costly mistake; v6.0.0 is anchored to that test. → [330](users/ojiudezue/entries/330_arrival_engine_ships_option_b.json)

One correction: the merge meant to bring in the boot-settle fix had merged master instead, so v5.108.33 went out without it while its README said otherwise. A grep of the release tag for the new constant caught it before install, and the fix ships as v5.108.34. Ancestry has to be checked against the fix commit's own hash, not the merge's. → [331](users/ojiudezue/entries/331_merge_took_master_not_the_fix.json)


The 11-17 overnight pass took the default it had offered on the false 'impossible room move' flood (about 230 a day since 11-14): flag a move only when a camera covers that room, built to review and held for an attended deploy. → [333](users/ojiudezue/entries/333_overnight_takes_default_a_on_transit_flood.json)

One counseling note from the same pass: feed and card times were typed from a felt sense of elapsed work and ran up to 48 minutes ahead of the real clock. They were rewritten; edit scripts now read the clock themselves. → [334](users/ojiudezue/entries/334_overnight_timestamps_must_come_from_date.json)


**2026-11-17, door direction scored.** On the operator's 27 grades no direction instrument passes: the tracker is 10/19 and biased (every miss reads an entry as an exit), and the one strong variant was tuned on the same clips. So the count path ships (P3-D2) and vision direction is recorded, not trusted (P3-D3), until per-door reps clear the P3-D6 bar; the front door needs exits graded. Same day, music following stopped following TV audio after all 7 handoffs failed on a Sonos TV stream → [336](users/ojiudezue/entries/336_door_direction_scoring_no_instrument_passes.json).


**2026-11-17, only proven code supersedes correct code.** The operator ruled that hardened Tier-3 code is not rebuilt and other rewrites need a measured defect and a proven replacement. Re-measured, the layer cleanup's leaks were correct code (the 'HIGH' security leak never fired while armed), so 4 builds became 1 (fail-open identity vetoes, a portability bug). The layer's value was already banked: every feature since 11-14 builds on it → [337](users/ojiudezue/entries/337_only_proven_code_supersedes_correct_code.json).


**2026-11-17, the ledger never got to be known.** The crossing ledger keeps its state in RAM and needs a 15-minute empty house to become known; our two-restarts-a-day ship cadence reset it so often that it was known ~34 minutes in 3.5 days, which also made the interior floor plan moot until the ledger survives restarts → [338](users/ojiudezue/entries/338_restart_cadence_keeps_ledger_unknown.json).


**2026-11-18, the harness learns from always-on agents.** One day showed five harness gaps (shared worktree with a mutator, noisy no-news pings, follow-ups only in-session so a release slipped 8 hours, stale memory index, decisions as chat lists); the operator approved all five fixes: one writer per tree, report once / stay quiet, due: on cards surfaced at session start, a Decisions queue on the board, and a memory archive. Same day the garage lock showed the cost of trusting stale state: it stopped reporting on 11-15 and the sweep kept believing 'locked' → [340](users/ojiudezue/entries/340_harness_adopts_always_on_patterns.json).


**2026-11-19, closing out the arc.** On 'finish the arc... for things unblocked', a sweep closed 13 arc cards, parked 6 low-probability ones with triggers, and shipped the 4 ready fixes plus the lock-freshness fix in v5.108.38; open siblings fell from 21 to 7, all blocked on operator input or data. An HA core update restarted HA mid-sleep, so unplanned updates now count against the one-restart-a-day budget → [342](users/ojiudezue/entries/342_arc_close_sweep_and_restart_budget.json).


**2026-11-20, the board drifts behind the code.** The overnight pass checked ground truth before work and found two cards that shipped in v5.108.8 still marked planned; both were closed on the README evidence. The lock-page wording residual was built display-only and sent to review, with no deploy → [343](users/ojiudezue/entries/343_overnight_board_drift_shipped_cards_left_planned.json).


**2026-11-20, 'arrived' means the phone arrived.** The first live named arrival from the old face path was wrong (a resident already home walked in from the garage), so entry notices now say 'arrived' only with that person's own arrival edge and 'came in' otherwise; S1 non-anchors now record why. Unified room rules was built the same day and waits on review → [343](users/ojiudezue/entries/343_arrived_vs_came_in_and_room_rules_built.json).


**2026-11-22, met in letter, failing in practice.** The overnight soak-exit sweep found two features whose checks looked passed: music following picked the right speakers but all 13 moves failed, because AirPlay music isn't in a Music Assistant queue (fix: use the MA path only for real MA queues), and Garage A door-camera entries could never get an indoor path, because the path map has no route from that camera (fix: one map line, waiting on approval). It also rejected the previous night's 'clean' suite runs, whose baseline was broken, and re-proved the three review fixes on a green develop (23,846 pass, 0 fail) → [345](users/ojiudezue/entries/345_overnight_findings_airplay_ma_path_and_doorbell_lite_path_gap.json).


**2026-11-22: what 'house average' means.** Oji approved the filtered house-average sensors and defined the scope by use: the average is the temperature of conditioned living space. Equipment closets are infrastructure (Study A Closet reclassified by setting), and garages are out because they are unconditioned. URA keys this on configured room type, not names, and leaves the unfiltered average alone for the HVAC consumers that already depend on it.
Oji then pointed out the garages are also equipment rooms (EV chargers, shop tools). The answer was the per-room infrastructure switch, not a room-type change: it takes their loads out of waste and cost figures while they keep behaving as garages. Room type governs behaviour; the switch governs energy accounting.
With two release windows already missed, Oji cleared a restart that evening, and the release went out without the room-rules screen picks rather than slip a third time. The picks change how rules are written, not whether the shipped executor works, so they lead the next release.


**2026-11-23 overnight, the perimeter fixes did not cut the alert count.** Pushes ran 60/day over the last week against 69/day before the 11-08 gate work, almost all still high/critical, and the 'Lower Road Alerts' check has never fired because its zone sensors were never set. The arc now waits behind the one perimeter settings ask already on the operator's queue, and that ask now carries the numbers. No new page was sent. Three shipped cards closed on live evidence. The Claude AI Task is locked until 12-01 → [350](users/ojiudezue/entries/350_overnight_perimeter_fp_volume_not_met_park_behind_ask.json).


**2026-11-24 overnight, restarts are what keep the indoor head count unknown.** The crossing ledger was trustworthy about 15% of the last week, under the 25% bar the interior-vision floor needs. Seven restarts in seven days, four at night and one crash on 11-20, each wiped it, and it only re-learns when the house is seen empty. That fires the parked restore-after-restart option by its own rule, but it is Tier 3, so it went to Oji as a pick rather than a build. The same pass closed the false room-move flood (0 rows in 889 moves) and found the diagnostics sensor meant to prove it had not updated since boot → [351](users/ojiudezue/entries/351_overnight_ledger_restart_trigger_fires.json).


**2026-11-25 overnight, the repeat cap works and leaves one loose end.** The perimeter page cap held live (first hour at home, then stop), but it closes only the camera it was repeating, so a sibling page from the same burst came back after a restart. That goes to Oji as a pick because it reverses a deliberate design choice. AirPlay music moves (34 failures) are being built as a named skip, and the arrival engine waits on someone opting in → [355](users/ojiudezue/entries/355_overnight_1125_cap_residual_airplay_skip_optin.json).

**2026-11-27, the dead-channel alert ships.** iMessage was silently dead for 4.5 days because a Cloudflare redirect stripped every send, and nothing noticed because other channels delivered. v5.108.41 adds the missing alarm: 6 h of total failure on one channel opens one alert per outage, persisted across restarts. The plan review caught that the reused helper latched per day, and review B caught that separate Store objects could save out of order. It was validated live at 11:48 and closed without a soak, because the feature is its own trip-wire.

**2026-11-28 overnight, perimeter gates disposed at their date.** Of the two false-alarm gates, the single-camera demote proved small and clean (15 demotes, all g5_bullet) and stays on. The zone-agreement gate never ran because its sensors were never configured, so it parks with that setting as its revival trigger instead of soaking forever. Memory reset after the 11-27 restarts; slope check 12-01.

**2026-11-28/29, measure the noise, not the household.** Wigton's flicker gate was re-specified: raw on/off transitions rose to 70.9/day with no tuning change because they follow occupancy, so G5 now counts sub-30 s re-triggers per unit against a baseline week taken after the holiday guests leave (12-07). Overnight, the digest-race fix closed on a live case, two alerts 4 ms apart split correctly across digests → [368](users/ojiudezue/entries/368_wigton_g5_retriggers_and_overnight_1129.json).

**2026-12-02 overnight, one rule instead of one prefix per agent.** HomeLab's iMessage alerts echoed back and drew ~56 "Unknown command" replies a day; the build adds HomeLab's prefix and ships Oji's 11-12 rule (no reply to long or multi-line unknowns). A camera restart-latch fix went back for a fix-up because its saved state could mute a later HIGH alert. URA never pages on a dead smoke, gas or leak sensor; real outages ran 7.6 h to ~44 days, so paging thresholds (1 h / 6 h) wait on Oji's approval → [375](users/ojiudezue/entries/375_overnight_1202_homelab_echo_safety_dead_sensors.json).

**2026-12-02, a summer export stop chosen by a rubric rather than a number.** Build 1 held live on its first night: the battery stopped at the sized 39% and never refilled to 91. Build 2's summer export first failed its own peak-import bound, because the stop counted the 10% reserve as usable. Fixing that showed the bound itself was a false anchor. Under PEC's symmetric credit, re-buying a peak kWh costs only about 4.3c, so Oji set a rubric instead: no loss at 75% credit, 30% left at 20:00, few floor evenings, small worst days. That picked margin 2.0 over the higher-earning economic stop → [377](users/ojiudezue/entries/377_ec_export_stop_rubric_margin_2_0.json).

- 2026-12-05: energy-strategy arc closed (export test passed, summer export armed); ura-v9 dashboard live on HA with all main pages, fed by v5.108.51 display attributes. Rule kept: the dashboard shows what URA publishes and never re-derives it.

- 2026-12-05: ura-v9 is responsive; phone and wall share one generated config, so fixes land once.

- 2026-12-05: v9 UI work is verified on emulated iPhone and iPad with scroll capture before it is called done.

- 2026-12-06: weather provider freshness now from last report (v5.108.54; steady weather had marked all providers stale and could hide a steady storm); ura-v9 energy charts drawn as SVG without a chart library, ECharts Raw Card evaluated and held back (global 1.56 MB load, cannot map attribute arrays).

- 2026-12-09: when the HA MCP is down, overnight passes read HA logs through HA's own API rather than recording a gap. The first such read caught both Z-Wave door locks offline.

- 2026-12-15: a live-validation criterion keyed on a log line must use a line at or above HA's logger level (warning here), or it can never fire. The humidity-fan check had silently been one of these. Overnight passes escalate app restarts (the Z-Wave stick hung for 12 h) rather than doing them.
- 2026-12-17: a gate written to stop an action (main lights ON at night) must not also swallow its opposite (lights OFF on vacancy). Provenance checks use `last_changed` against a recorded write time, never `state.context` (HA keeps it 5 s). Area lookups fall back to the device area. v5.108.60 → [422](users/ojiudezue/entries/422_v5_108_60_sleep_gated_vacancy_turns_main_lights_.json), [423](users/ojiudezue/entries/423_context_lifetime_and_area_fallback.json).
- 2026-12-18: a guard matching inbound reflections against outbound state must record before any await the reflection can race. A logging gate that skips no-op rows can hide that the dispatch still runs (1 reserve_write row vs 24 calls). → [424](users/ojiudezue/entries/424_echo_guard_seed_before_send.json)
- 2026-12-18: an unattended agent's results must survive its own death: a background run inside a headless pass is not durable, so overnight work now hands off through a file written early, and the attended session reads it each morning → [425](users/ojiudezue/entries/425_overnight_handoff_file.json).
- 2026-12-18: a component layered on another's decision must act only on what it adds; re-deciding the untouched part silently replaces the owner's rules (EVSE-hold reserve gate) → [426](users/ojiudezue/entries/426_overlay_acts_on_delta_and_sensor_class_gap.json).
- 2026-12-20: bringing a dormant install back starts with every automation off, because enabling an entry turns its room switches on by default; a staged plan must be diffed against live config after each stage (Presence was in the plan and never applied) → [430](users/ojiudezue/entries/430_wigton_lightup_conservative_stages_and_miss.json).
- 2026-12-20: charger-only energy profile: "no rate plan" = no automatic charger control at all and is refused on battery houses; fail-closed must release URA's own earlier pause (suppression needs a discharge) → [440](users/ojiudezue/entries/440_ec_none_means_no_charger_control.json).
- 2026-12-20: false-home camera ghost: existing D1 guard is slow (3 h) but sufficient until measured otherwise; no new house-state rule without numbers → [441](users/ojiudezue/entries/441_camera_phantom_measure_first_no_mask.json).

The garage build moved to Fable once the operator confirmed it had tokens for hard work (each use still needs his OK). The stopped Opus run's probe was kept: iCloud3 only adds independent evidence for Jaya and Ziri, and the in-car check, not false opens, is what limits early opens today. → [443](users/ojiudezue/entries/443_garage_build_fable_b0_findings.json) iCloud3 phones get linked to people inside URA's own profile, not by adding them to HA's person entities, so a garage feature cannot move house presence. → [444](users/ojiudezue/entries/444_icloud3_link_in_profile_not_person.json) Training was rewritten as setup calibration: a decision with a sensible default acts from day one and the house keeps re-tuning it, raising the bar on a burst of false opens and lowering it carefully after confirmed arrivals; training now exists only for hard per-house questions, garage first. → [445](users/ojiudezue/entries/445_training_as_setup_calibration.json) Reviews of that rewrite caught a storage-version bump that would have switched the garage decision off at Madrone for good, and a re-tune that would have crept to its ceiling within a day; Wigton now gets its own number from one drive-in per person. → [446](users/ojiudezue/entries/446_training_rev4_store_and_per_house_fit.json)

- 2026-12-20: v5.109.1 charger-only energy shipped; Wigton EC on for the Eviqo with No rate plan. Garage goal review caught phone-only arrivals losing the ask prompt; fix makes the prompt fire when the in-car rule is the only blocker. → [448](users/ojiudezue/entries/448_charger_only_ship_and_phone_only_prompt.json)

- 2026-12-21: overnight: 21 order-dependent test failures were tests patching a module copy production does not read (a stubbed dt, and an orphaned energy_pool reached via the package attribute); fixed by binding the module the code under test reads, full suite 0 failures on the branch. A bed-sensor soak check that read zero before the fix too was replaced. → [449](users/ojiudezue/entries/449_overnight_order_leak_and_nondiscriminating_check.json)

- 2026-12-21: v5.109.2 garage shipped (in-car default kept; phone-only gets the ask prompt; restart held to morning). Training build started on Opus after 'finish the work arc'. → [451](users/ojiudezue/entries/451_garage_ship_checkpoint_and_training_go.json)

**2026-12-21 night.** Three threads converged on one theme: URA should not misread the house. A settings save had been flipping operator switches back to defaults (fixed in v5.109.8 with a snapshot-and-reassert at the reload seam). An ecobee URA had never held would have read as a person's manual change at first enable; it now reads as "no claim", and URA's first write establishes the hold. Training now fades out as a Setup tab organized by URA's own geometry. Process lesson: plan rewrites must carry operator rulings forward verbatim; one was lost and only a goal-fidelity review caught it.

**2026-12-22 early.** v5.109.9 shipped both pieces under a Tier-3 go. The release kept to the rule that the thermostat brand layer is a thin command adapter. The coordinator gained hooks, not brand branches, and the only leak is a field name, to be renamed if a second range-holding brand appears. House timing still governs restarts: Madrone restarted while empty, and Wigton waits until it is out of Sleep.


**2026-12-22 (late).** Two corrections the same afternoon. Wigton's narrow ranges: the gap was already a setting, and its floor was the device's own 5° minimum, so v5.109.12 lowered the floor to 3. URA only applies it once Omonele lowers each ecobee's minimum, because setting it first would make the arrester read every hold as manual → [467](users/ojiudezue/entries/467_thermostat_gap_floor_3.json). The Sonoff 'mask worked' claim was refuted by reading event boxes: the detector never loaded the edit. Frigate restarted. The real alert volume is URA's own 5-minute CRITICAL repeats, so the plan delivers one alert per visit → [468](users/ojiudezue/entries/468_sonoff_mask_not_live_and_repeat_storm.json).

Shipped v5.109.13 the same evening: one outdoor alert per visit with no repeats, and the routing form is finally read by the router, so 'push + WhatsApp only' is now a saved setting. The mutation review earned its keep by finding a stranded-reservation path that would have silently muted sightings → [469](users/ojiudezue/entries/469_v5_109_13_one_alert_per_visit.json).

**12-23 synthesis.** Alerts simplicity moved from audit to a Tier-3 plan: owner-only default with life safety for all, page-once outside life safety, energy alerts graded by whether they self-converge. Wigton comfort now follows resident behavior (override rows read as a ranges signal).


**12-23 (overnight).** The missed battery top-ups are Enphase reverting accepted changes, not URA failing to send them (8 episodes since 11-24). A parked card's trigger had caught each one, unnoticed, so parked triggers get a machine check. First step is the gateway, not code → [472](users/ojiudezue/entries/472_enphase_rollback_and_unwatched_triggers.json).

**12-23 (early) synthesis.** Alerts change 1 is live at Madrone (Wigton restarts after the household wakes). Its two-alarm follow-up stops smoke, CO and flooding repeats on a verified clear by operator choice, with every lesson from the withdrawn refire attempt written in as a constraint. Thermostat control is now framed by capability, not brand: write the preset's numbers where the device allows it, otherwise match and fall back → [474](users/ojiudezue/entries/474_preset_driven_by_capability_and_stop_on_clear.json)

**12-24 synthesis.** Short windows misled twice: Wigton's narrow ranges looked accepted until a full day showed 9 of 40 rewritten to 5 F, and parked problems looked quiet because nobody ran the check. Parked triggers become stored queries (built, awaiting merge), and the Wigton fix goes back to the thermostats' own setting → [476](users/ojiudezue/entries/476_stored_trigger_checks_and_wigton_reversal.json).

**12-25 synthesis.** v5.109.15 shipped (multi-alarm repeat, stop on clear). Repeats are being cut to push-only and a short schedule. Wigton's narrow-range experiment hit the thermostats' own 5-degree floor; interim gap 4 until the household lowers it → [477](users/ojiudezue/entries/477_gentle_repeats_and_wigton_gap4.json)

**2026-12-25.** Gentle life-safety repeats: the "stay quiet after acknowledge" rule takes its episode boundary from Safety (a per-key clear counter), not from NM timing, after reviews showed timing-based rules could silence a new hazard. Restart re-pages once by design. Wigton restarted onto the alerts and ecobee updates; Room Rules on in all rooms. → [479](users/ojiudezue/entries/479_gentle_repeat_q3_fail_toward_paging.json)

**12-28 synthesis.** 12-27 shipped v5.109.18-20: Enphase writes judged by the battery's own reading with one page per episode, WhatsApp alerts from a second line with a per-chat gap and hourly caps, and Wigton back to a 5-degree gap, which held overnight. The three test failures those releases shipped with were test-order pollution, not load, and are fixed at the cause → [490](users/ojiudezue/entries/490_mutation_tests_never_replace_live_module.json)

**12-29 synthesis.** The overnight pass built a fix for zones going to Away at wake-up: hours asleep no longer count toward the stuck-sensor limit. It is reviewed but unshipped, pending the operator's yes on a later release for sensors truly stuck overnight. Another cached-state clash between test files, the same family as 490, was fixed at the shared test harness → [492](users/ojiudezue/entries/492_stuck_sensor_clock_pinned_while_asleep.json)

**12-30 synthesis.** The overnight pass fixed a false battery-export alert without touching battery strategy, and recorded the related summer export loss for a separate decision. It waits with the wake-up fix (492) for one daytime deploy. Twelve more tests that failed on file order, the same family as 490, were fixed in the affected test files; the files that leak were not traced → [493](users/ojiudezue/entries/493_hold_only_the_false_export_alert.json)


**01-01 synthesis.** v5.109.21 lets one new arrival break through an open outdoor visit, which needs a map of neighbouring cameras. Wigton's is now drafted from its own history for the operator to confirm, because the method is accurate but misses quiet cameras. Separately, false face matches score too high for a threshold to stop, so the advice is to require the person's phone at home as a second signal; that pick is open → [495](users/ojiudezue/entries/495_v5_109_21_outdoor_alerts_one_follow_up_for_a_new.json), [496](users/ojiudezue/entries/496_face_label_trust_counsel.json), [497](users/ojiudezue/entries/497_camera_map_from_history_operator_confirms.json)


**01-02 synthesis.** The pending face-trust pick (496) was settled: v5.109.22 requires the person's phone at home, and it shipped with the wake-up and battery-export fixes (492, 493). Wigton's install is approved but still to do. Overnight, the small EV charger's status was moved from a guess to measured circuit power; it is reviewed and waits for a daytime release → [499](users/ojiudezue/entries/499_v5_109_22_bundle_wigton_exception.json), [501](users/ojiudezue/entries/501_small_ev_charger_judged_by_circuit_power.json)
