# PRESENCE — Architecture State of Play (READ FIRST)

**Transit path coverage (ANOMALY-FLOOD-ROWS-1 option A, built 2026-11-17, branch `fix/anomaly-flood-transit-coverage`, NOT deployed):** `TransitValidator.validate_transition` no longer calls a move `path_implausible` (-0.15 confidence, plus the `transit.path_implausible` anomaly row written by `transitions.py`) just because no shared-space camera saw it while some shared camera elsewhere fired in the last 10 min. In that no-sighting branch it now also requires the move's `from_room` or `to_room` to hold a shared-space camera (`_transition_covered_by_shared_camera`); otherwise the result is `no_camera_data` (delta 0, no row). Rooms resolve to areas through the room config `CONF_AREA_ID` (`camera_census.build_room_to_area_id_map`, extracted from `PersonCensus._build_room_to_area_id_map`, which now delegates); cameras through the entity registry `area_id`, else the device's `area_id`, cached per camera and cleared on every `_build_and_subscribe`. No name matching. A room string that does not resolve (unknown room, `away`) counts as not covered; counters `path_coverage_room_unresolved_count` and `path_coverage_not_covered_count` are in `build_diagnostic_attrs`. `path_confirmed`, the concurrent-correlation path and the delta values are unchanged. Measured before: 226-275 `path_implausible` rows/day (11-14..11-16), mostly adjacent rooms with no camera between them.

**CORRECTION 2026-11-10 (overnight pass, code wins):** this doc carried 34 stale "NOT deployed" markers (on 31 lines). All 18 branches they named (sc-garage-lockout-phase1, lock-face-arrival, sc-lock-exclude-away-lock, perimeter-fp-build, face-source-registry, frigate-mqtt-direct, guest-mode-split, paused-room-lights-fans, fan-noise-running-rejection, recorder-churn-diag-sensors, halo-s1b-nm-panels, census-ble-over-face, occupancy-dwell-anomaly, predict-dwell-migration, house-state-sleep-mask-ble-memory, house-state-attr-unrecorded, ble-grace-fleet-fraction, scanner-areas-own-area) are ancestors of tag v5.108.1 (`git merge-base --is-ancestor`), which HA runs (manifest v5.108.1, restart 2026-11-10 01:04 CST). Every marker now reads "deployed (in v5.108.1, live 2026-11-10)". Behaviour that is deployed but switched OFF by a knob (e.g. the garage lockout switch) is still OFF; deployed does not mean active.

**Geofence person pickup (built 2026-11-11, `feature/forms-release-1`, deployed (in v5.108.25, the live manifest 2026-11-15) — PRESENCE-GEOFENCE-FIELD-DEAD-1):** the Presence form's "Geofence Device Trackers" field (`geofence_entities`) is removed; it had no reader (a stored value is ignored; `const.CONF_GEOFENCE_ENTITIES` kept, the dead `__init__` import dropped). `PresenceCoordinator._subscribe_geofence` still tracks every `person.*` present at setup, and now also subscribes any `person.*` added later through `async_track_state_added_domain(hass, "person", ...)` (`_handle_person_added` → `_track_geofence_persons`; both unsubs in `_unsub_listeners`). The add itself is not a transition (no `handle_geofence_event`, no `SIGNAL_PERSON_ARRIVING(source=geofence)`); the next real home/not_home change is. This holds whatever the bus order: `_handle_geofence_change` returns on any event with `old_state is None` (an add or a restore). Without that guard, when HA's keyed added-domain bus listener sits before the keyed state-change one (HA's `zone` registers an added-domain tracker early in bootstrap), the state-change filter (`helpers/event.py` `_async_state_filter`, evaluated at bus time) already sees the callback registered during the add's dispatch and delivers the add event itself, so a person created already `home` dispatched an arrival (review B-L1; pinned by `test_person_added_home_with_prior_tracker_is_not_an_arrival`). Before this, a person created after URA started (or with no person at setup) never produced a geofence signal until a restart. Tests: `quality/tests/test_presence_geofence_late_person.py` (real hass).

**Person-awareness read API ship 1 (built 2026-11-13, `feature/person-awareness-read-api-ship1`, deployed (in v5.108.25, the live manifest 2026-11-15); plan `docs/planning/PLANNING_person_awareness_read_api.md` RA1-RA5):** byte-identical, no entity or log change. `PresenceCoordinator.get_house_census(view)` (F2, reads `census.last_result.house` into a frozen `HouseCensusView`; awareness = trust values with provenance `camera` until the census deconfliction plan), `view_for_class(cls)` (allow-list: `awareness` only for a class in `const.CROSSING_VISION_CONSUMER_CLASSES` ∩ the legal set with `switch.ura_crossing_vision_census_authority` on; that switch does not exist yet, so every class reads trust), `get_last_crossing(camera)` (F3, wraps the new `EgressDirectionTracker.get_last_crossing`, a `CrossingRecord` stored at the `ura_person_egress_event` fire) and `get_last_arrival_record()` (None until crossing-vision). One id rule: pure module `person_ids.py` (`tracked_person_entity_id` moved there and re-exported by `person_coordinator`, plus `slug_of` / `display_of`); the census tracked-slug list, WiFi-guest family list, face-name list and perimeter `_tracked_person_slugs` route through it, so a display-name `tracked_persons` config (`'Oji Udezue'`) now gives `oji_udezue` like the entity-id config (live slugs unchanged). `const.CONSUMER_CLASS_MIN_CONFIDENCE` (rung 1: security 0.9, notification 0.75, display 0) is now read by `_arrival_departure_notify` and the perimeter D10.5 floor; values unchanged. No caller in the presence inference path.

**Identity-veto person lookup (LAYER-LEAK-CLEANUP-1 L4, built 2026-11-19, `feature/layer-l4-veto-miss-path`):** `person_ids.person_entity_for_slug` is the one resolver the census / egress identity vetoes use when the exact `person.<slug>` misses (one HA `person` entity matching by id or `friendly_name` slug; none or several = fail open as before; counted + debug-logged). Byte-identical on this house (every person id equals its slug). See manual §2.1.

**Person-awareness read API ship 2 (built 2026-11-13, `feature/person-awareness-read-api-ship2`, deployed (in v5.108.25, the live manifest 2026-11-15); plan RA6-RA10, README `docs/readmes/README_person_awareness_read_api_ship2_DRAFT.md`):** byte-identical under the live config. RA6: the identity producers (egress tracker, sighting producer, perimeter, setup) reach the census through public `PersonCensus` delegates (`tracked_person_slugs`, `resolve_face_legs`, `resolve_ble_legs`, `egress_identity_enabled`, counter writers such as `note_ble_leg_abstained` ...); the privates stay the implementation; AST guard `test_no_private_census_reads_outside_module` (display-only census-sensor diagnostics allowlisted). RA7: the F2 display readers (unidentified persons, zone guest count, unexpected person, phone-left-behind census step) read `census_view.house_census_view` (`HouseCensusView` moved to the pure `census_view` module, re-exported by presence, gained `confidence`); the dead `get_room_identified_persons` hook and the `camera_integration_manager` seed branch are deleted. RA8: the six zone "any person home" loops call `person_coordinator.persons_home_for_trust` / `first_person_home_for_trust` (same `person_state_for_trust` rule, order and short-circuit kept); `get_residents_home(zone_persons=...)` is the per-zone form (no phone-left-behind cut; concept split with the no-arg residents read). RA9: id copies through `person_ids` (`entity_key_slug` = the frozen own-unique-id rule, distinct from `slug_of`); the person coordinator's three inline `person.{name...}` copies now keep a `person.*` entry (no `person.person.*`). RA10: `signals.PersonArrivingPayload.from_signal` is the one F5 payload read (security, lock regime, music following); producers still send dicts. The `_run_inference` phone-left-behind closure is untouched (INV-MACHINE).

**Person-awareness layer ship 3a, phase 1 (built 2026-11-14, `feature/layer-ship3a`, deployed (in v5.108.25, the live manifest 2026-11-15); plan `docs/planning/PLANNING_person_awareness_layer_ship3.md` rev 3.2 §5 D1, D3, D4 less the census view, D5, D7 scaffolding; contract `CONTRACT_person_awareness_layer.md` §4.3):** INV-3A-NOOP, byte-identical except the two named exceptions below. **F5 (G4):** the three `SIGNAL_PERSON_ARRIVING` producers (geofence `_handle_geofence_change`, camera_face `_derive_face_arrival`, BLE `PersonTrackingCoordinator._async_update_data`) send through `signals.dispatch_person_arriving(hass, PersonArrivingPayload)`, which raises `ValueError` on a missing / empty source and sends `payload.to_signal()` = today's dicts exactly (two keys; camera_face four keys, `sighting` the same object; `ts` only when set). Each producer keeps its own observation-mode suppression; on the geofence path the direct inference trigger still runs first and the send stays synchronous (INV-AWAY-LATENCY). Typed read `signals.subscribe_person_arriving(hass, cb)` (sync `cb(PersonArrivingPayload)`, inline `@callback`; no user yet). **F4 camera ingest:** the census face bridge's callback list is reached only through `signals.register_face_latch_callback` (returns its unsub; the sighting producer registers in `async_setup`, unregisters in teardown) and `signals.face_latch_callbacks` (a tuple snapshot, read per message); same list, same order. The sighting producer writes the zone's last-face display fields through `ZonePresenceTracker.note_face(slug, when)` (same two values). **F3 (G2 / G3 / G5 / A3 / A9):** `EgressDirectionTracker` keeps a crossing ring per egress camera entity (`EGRESS_CROSSING_RING_PER_CAMERA` 32, `EGRESS_CROSSING_RING_MAX_AGE_S` 1800, rung 1; appended by `_record_crossing`, pruned on append and read; bus-then-store order and the store `try` unchanged, a store failure is counted). Reads `get_crossings_since(t: datetime, camera=None)` (plain tuple, `ts >= t`, oldest first), `get_crossing(source_ref)`, `door_camera_device_ids()` (entity-registry `device_id` only), `door_entry_entities()` / `door_neighbours_for_stem(stem)`; each with a presence delegate that never raises. `arrival_edges.door_entry_areas` and perimeter `_near_areas` read the two door methods instead of the tracker privates (same sets). `CrossingRecord` gains defaulted `identity_role`, `nameable`, `pair_state`, `pair_partner`, `identity_synthetic_corroborated` (no writer in 3a). G3 `attach_crossing_attribute(source_ref, changes, provenance, *, camera, role, row_id=None, payload_extra=None)` is the only record writer after creation (forbidden / unknown keys raise; in-place replace; last-crossing pointers move only for the same record; not found counted `crossing_record_aged_out`); every call sends once through `transit_validator._send_record_amended` on the NEW `SIGNAL_EGRESS_RECORD_AMENDED` (payload `{role, source_ref, row_id, person_id, egress_camera, **payload_extra}`); `transit_validator.amend_crossing(hass, ...)` reaches it without a presence object. **Named exception 1:** the census exit backfill (`_backfill_exit_identity`) now sends `amend_crossing(hass, None, {}, provenance=None, camera=None, role="exit_backfilled", row_id=row_id, payload_extra={"person_id": slug})` (ring untouched; payload a superset of the old `{row_id, person_id}`); `SIGNAL_EGRESS_EXIT_BACKFILLED` is deleted; Persons Exited Today and Last Person Exit listen to the new signal and act on `role == "exit_backfilled"` only, ending in the same state. **F4 BLE move log (G6 pull):** at the one move site, same condition as the `ura_person_location_change` fire, a frozen `PersonMove(person_entity, from_room, to_room, ts, method="bermuda")` (person id from `_find_person_entity`, the BLE F5 rule; unresolved = not logged, counted). `location_moves_since(t: datetime)` (plain tuple, `ts >= t`, oldest first; `PERSON_LOCATION_MOVES_MAX` 256 / `_MAX_AGE_S` 1800, rung 1, sized before the D0 (a2) probe) and `location_moves_truncated_since(t)` (full and oldest newer than `t`, OR `t` before the log's creation: RAM, restart / reload; counted). **G9:** HVAC's pre-arrival setter calls `PersonTrackingCoordinator.set_pre_arrival_enabled` (same assignment). `PresenceCoordinator.min_confidence(cls)` returns the class bar or None. **Named exception 2 (D5):** a NEW config-entry diagnostics download (`diagnostics.py`, coordinator-manager entry, key `person_awareness_layer`) returns ONLY `get_layer_diagnostics()` counters (F5 sends by source, G3 calls by role, aged-out amends, store failures, ring sizes, move-log size, unresolved moves, truncation answers; `g1_subscribers` / `edges_truncated` live since phase 2); never config-entry data / options, entity states or person `.data`; writes nothing; no entity attribute carries them. **Phase 2 (built 2026-11-14 on the same branch after merging census-p2, develop bc4f462b; plan rev 3.4.1):** **F1 edges (G1, A1, A1b):** `residency.subscribe_person_edges(hass, cb, *, persons=None, kinds={arrival, departure})` (+ presence delegate) connects a `@callback` closure to `SIGNAL_RESIDENCY_EVENT`, so `cb` runs inline inside `_feed_residency`, before `handle_geofence_event` schedules inference (INV-AWAY-LATENCY; a raising subscriber is logged by HA and never blocks the trigger or the F5 send); a coroutine `cb` or an unknown kind raises `ValueError`; subscribers counted (`g1_subscribers`). `PresenceCoordinator.get_person_edges_since(t: float, *, persons, kinds)` (plain tuple, `edge_ts >= t`, oldest first, from `ResidencyTracker.recent`) and `person_edges_truncated_since(t)` (ring full and oldest newer than `t`, OR `t` before the tracker's creation; no tracker = True; counted `edges_truncated`). Crossing vision's raw residency connect is now `subscribe_person_edges(..., kinds=all)`: same records, same order, same time. **Census view (D4):** `census_view.view_for_class(hass, cls)` is the one class rule (presence's `view_for_class` delegates); `house_census_view(hass, view="trust", *, cls=None)` and `get_house_census(view, *, cls=None)` read by class when `cls` is given; the phone-left-behind sensor reads `cls="house_state"` (always trust), census-p2's awareness sensors read `cls="display"` (identical view), display callers keep `"trust"`. The guard allowlist is FINAL on this tree: 231 rows, `LAYER_ALLOWLIST_TOTAL` 259, 29 listed listeners. Tests `quality/tests/test_person_awareness_layer_ship3a.py` (each site call-neuter drilled RED), guard `quality/tests/test_person_awareness_layer_guard.py`.

**Camera input stream health S1 (built 2026-11-13, `feature/camera-input-stream-health-s1`, deployed (in v5.108.25, the live manifest 2026-11-15) — PANEL-KS-HEALTH-AS-INPUT-1; plan `docs/planning/PLANNING_camera_input_stream_health.md` S1):** a room input whose OWN camera entity has read `unavailable` for `CAMERA_INPUT_STREAM_DEAD_GRACE_S` (120 s, rung 1) stops counting in room fusion: fourth `SensorExclusionSet` client `camera_stream_dead`, promoted every tick by `coordinator._apply_camera_stream_health_tick` (called after the chatter tick, i.e. after `reset_tick`, before the motion / presence / occupancy legs). Agnostic: keyed on camera-entity availability, never on a camera name, a kiosk app or an NVR brand. "Own camera" = same device, exactly one ENABLED `camera.*` entity on it (`CameraResolver.own_camera_entity_for_input`, `camera_resolver.py`; zero or two-plus, e.g. a Protect NVR device, = unresolved = no opinion, fusion byte-identical). State vocabulary (`domain_coordinators/camera_stream_health.py`): `unavailable` stamps `since` on the first room tick that sees it; `unavailable` with attribute `restored: True` (HA's placeholder for a registry entity no integration has loaded, e.g. Frigate in setup retry) = no opinion; `unknown` / no state = no opinion (stamp neither set nor cleared, input not excluded that tick), but a no-opinion stretch longer than the grace between two `unavailable` readings restarts the stamp ("continuously", review A LOW-1); any other state clears. The grace is counted from the first observing tick (room poll 30 s), not from the camera's `last_changed`. **Camera override path (fix-up, review B-M1):** the v3.5.1 camera override in `_async_update_data` (a camera in the room's area whose person sensor reads `on` holds a vacant room, source `camera`, which also stamps HVAC evidence) now drops any of its person sensors promoted under the `camera_stream_dead` client (S1 client only, review D-M1; P22 / chatter / duty-cycle exclusions do not apply here, as on develop); the same lookup feeds the stream tick as `extra_inputs`, so a dead-stream override sensor is excluded (promoted under `camera_stream_dead`) even when it is not a room input. Such extras are never paged and are not counted on the sensor attributes. Kill switch `CAMERA_INPUT_STREAM_HEALTH_ENABLED` (rung 1, True; False = no exclusion, no NM). NM: one HIGH stuck-signal (`kind=camera_stream_dead`, key `(room, input)`, `exclusion_engaged`) once an exclusion has lasted `CAMERA_INPUT_STREAM_DEAD_NM_AFTER_S` (1800 s, 0 = no NM), once per episode and once per (room, input) per local day; LOW recovered on release (a kill-switch flip releases too). Resolution cache per room, marked stale on `entity_registry_updated` (listener in `async_config_entry_first_refresh`, subscribed after the re-setup clear block, unsub in `_unsub_state_listeners`) and rebuilt on the next tick or when the room's input list changes; until the rebuild the getter keeps the old answer (review A LOW-2). A paged input removed from the room mid-outage is dropped silently (no recovered NM). Silence check: a room whose camera-derived inputs (camera platform, or a camera on the device) resolve to zero cameras logs one WARNING per coordinator lifetime. Surface (display, unrecorded): `sensor.<room>_unavailable_entities` `camera_stream_dead_inputs` ({input: {camera, since}}) and `camera_stream_inputs_resolved`. ONE public getter for S2 and any later NVR-witness layer: `UniversalRoomCoordinator.camera_input_stream_dead(input_eid)` → None (unresolved / not this room's input) / True (excluded this tick) / False (resolved, counting; always False with the kill switch off). Consequence: a frozen panel `on` no longer holds the ROOM, so room `STATE_OCCUPIED` and everything downstream of it (lights, fans, HVAC `hvac_occupied` (HVAC doc §3.1, unchanged code), NM panel targeting) release within grace + one poll + the room timeout. Zone tier, fan recheck and census still do NOT honour room exclusions (STEP-EXCLUDE-4); that is S2 (CAMERA-STREAM-DEAD-ZONE-AND-CENSUS-1). Tests `quality/tests/test_camera_stream_health.py`.
**Census deconfliction + crossing ledger (built 2026-11-14, `feature/census-deconfliction-p2-ledger`, deployed (in v5.108.25, the live manifest 2026-11-15), ships DARK; plans `docs/planning/PLANNING_census_deconfliction.md` CD1-CD3 and `PLANNING_crossing_vision.md` P2-D1-D3):** AWAY and every house-state / security / lock / HVAC reader stay on the census TRUST view, byte-identical: the payload, `_handle_census_update`, the boot seed and the inference inputs are pinned against a develop golden (`quality/tests/fixtures/away_latency_golden_develop.json`, generated before any production change) under five vision variants incl. F-LEAD on and a ledger at 50 (`test_census_trust_golden.py`). New, display only: the house `CensusZoneResult` carries an AWARENESS view (`aware_guests`, `aware_total`, `aware_identified` = the trust union, `count_provenance`, `aware_agreement`, `aware_vision_status`, `aware_ledger_state`), written only by `_apply_enhanced_house_census` through the one dedup function `census_deconflict.deconflict_house`; with `CROSSING_VISION_AWARENESS_VISION_LEADS` False (shipped) `aware_guests == unidentified_count` always. Readers: `PresenceCoordinator.get_house_census("awareness")` and the two entities `sensor.ura_census_people_around` / `_guests_around` (via `view_for_class("display")`); `switch.ura_crossing_vision_census_authority` ("Vision Assisted Census"; default ON on an install with at least one enabled `camera.*` registry entity, else OFF; a stored on / off wins) OFF = every class reads trust. Census inputs to the ledger: `R = max(get_residents_home_count(), identified_count)` and the raw path's camera body total (`PersonCensus._last_house_camera_bodies`, None when every platform is unavailable). Presence change: `_feed_residency` now also dispatches each residency record on `SIGNAL_RESIDENCY_EVENT` (observational; the crossing ledger's departure reconcile is the only reader; fires in observation mode too). The crossing ledger (`crossing_ledger.py`, RAM, boot unknown) also listens to `SIGNAL_SUBSTRATE_KIND_CHANGED` rising edges and, per anchor sample, reads every substrate Tier-1 entity (`OccupancySubstrate.tier1_entity_ids()`, new read-only getter) as LEVELS: a radar holding a still guest, a stuck-on sensor, or a dead input (unavailable / unknown / missing) whose last good reading was `on` or which has none blocks the empty-house anchor (fix-up 2026-11-14, review D-M1; anchor inputs only, nothing in presence changes). **G7 (2026-11-14, after merging develop v5.108.22):** the stream-health read is the S2 view `camera_stream_health.entity_stream_view` per Tier-1 input (was a duck-typed `hass.data` scan for the S1 room getter); an input whose view is HELD or RELEASED blocks the anchor whatever its last good reading (contract INV-MISSING-NOT-ZERO: the anchor never uses the released view). The awareness read moved into `census_view.house_census_view` (one F2 read; `PresenceCoordinator.get_house_census` delegates). Final fix-up 2026-11-14: anchor window `CROSSING_VISION_LEDGER_EMPTY_RESET_S` = 900 s (operator; `AUDIT_ledger_checkpoint_window_sweep_2026_11_14.md`); no substrate / Tier-1 map = anchor BLOCKED (unknown is not empty); a Tier-1 entity with no registry entry and no state is ignored and flagged on the ledger diagnostics (`tier1_not_in_registry`), not held forever; an anchor clears the ledger's applied-exit store. Details: `IDENTITY_FUSION_CAMERAS_MANUAL.md` §4.2a / §4.3.

**Census comparison series + ledger visibility (CENSUS-AWARENESS-SERIES-1 / CROSSING-LEDGER-HOLDERS-VISIBLE-1, built 2026-11-29, `feature/census-awareness-series`, NOT deployed; plan `docs/planning/PLANNING_census_vision_comparison_and_ledger_availability.md` ship 1, D0 audit `docs/planning/AUDIT_ledger_night_anchor_probe_2026_11_29.md`):** display / analysis only; the census trust view, payload, `census_snapshots` rows and every house-state / AWAY input are byte-identical (differential `test_census_awareness_series.py::test_series_trust_identical_differential` + three new golden variants in `test_census_trust_golden.py`). The census writes `census_awareness_series` memory rows (vision vs camera guest count, ledger state and reason) from `_compute_awareness` after the awareness fields are built; the crossing ledger gains the never-raising `ledger_diagnostics()`. Details: `IDENTITY_FUSION_CAMERAS_MANUAL.md` ledger block. No night anchor and no restart restore yet (ship 2).

**Crossing vision Phase 3 first set (built 2026-11-15, `feature/crossing-p3-first`, deployed in v5.108.27 2026-11-15; plan `docs/planning/PLANNING_crossing_vision.md` P3-D1 / P3-D5 / P3-D8):** (P3-D8, operator yes 2026-11-15) the crossing ledger's empty-house anchor (`crossing_vision._held_inputs`) no longer counts a LIVE Tier-1 input reading `on` (no stream view) as held when its room's `SensorExclusionSet` excludes it under a STUCK client (`CROSSING_VISION_ANCHOR_STUCK_CLIENTS` = `p22_continuous`, `chatter` promoted in act mode, `stuck_dutycycle` promoted). Source = the exclusion set through the NEW room getter `UniversalRoomCoordinator.camera_input_room_stuck_excluded` and house wrapper `camera_stream_health.input_room_stuck_excluded` (`_ask` sweep), never the label map `get_stuck_sensor_kinds` (a sleeper's duty-cycle label and shadow chatter still hold) and never the camera-stream client. A dead input (non on/off state, or any stream view) still holds even when stuck-excluded (DEAD INPUT HOLDS); the ignored input's `on` stays its last known-good reading, so if it later dies it holds. Shown as `held_ignored_stuck` (+ `_count`) on `crossing_ledger` and named on the `crossing_ledger_anchor_zero` page. Kill switch `CROSSING_VISION_LEDGER_ANCHOR_IGNORES_STUCK` (rung 1, True). Review fix-ups: (D-M1, orchestrator conservative default, operator may override) a `p22_continuous` exclusion does not release while the house state (read as `_d2_house_state_allows` reads it; no presence = no gate) is in `CROSSING_VISION_ANCHOR_P22_HOLD_STATES` = sleep / waking / home_night; named residual: a still, phone-less guest awake > 4 h in another state is still dropped by the anchor. (D-L1) an input listed in several rooms releases only when every room that lists it stuck-excludes it. (D-L3) the stored error text is scrubbed of `key=` values, `sk-` keys and bearer tokens. Room fusion, zone tier and census are unchanged (STEP-EXCLUDE-4 still holds for them). (P3-D5) the daily call counter is rehydrated at setup from today's call rows (NEW DAO `Database.count_memory_episodes_by_type_ended_between`, by `ended_at`, read path, reports errors); until it lands the counter sits at the cap (crossings `skipped_cap`), two failed reads keep it there until local midnight and page LOW `crossing_vision_cap_rehydrate_failed`; status attribute `crossing_vision_cap_rehydrate` (unrecorded). (P3-D1) `error` rows carry llmvision's error text (`error`, ≤ `CROSSING_VISION_ERROR_TEXT_MAX_CHARS` 200). Display / shadow only; no house-state, census-trust or actuator reader changes.
**Camera input stream health S2 (built 2026-11-14, `feature/camera-input-stream-health-s2`, deployed (in v5.108.25, the live manifest 2026-11-15) — CAMERA-STREAM-DEAD-ZONE-AND-CENSUS-1; plan S2; fix-up 2026-11-14 after reviews A/B/C):** the zone tier, the night / nobody-home reads, the fan readers and the census honour the S1 getter for camera-stream death only (P22 / duty-cycle / chatter exclusions are still room-tier only, STEP-EXCLUDE-4 unchanged for them). ONE source: house-level functions in `camera_stream_health.py` fold the room coordinators' getters and never read a camera state themselves: `input_stream_dead(hass, input_eid)` (any True wins, else any False, else None), `camera_stream_dead(hass, camera_entity)` (camera-keyed; None = no room watches that camera or the key is not a `camera.*` entity id), `entity_stream_dead(hass, entity_id)` (`camera.*` → camera-keyed; else input route; else the entity's own camera through `own_camera_entity_for_input`), and the S2-hold views `input_stream_view` / `entity_stream_view` → None (live / no opinion) / `held` / `released`, backed by the room getters `camera_input_stream_hold_expired` / `camera_stream_hold_expired` (tracker `is_hold_expired` / `camera_hold_expired`).
**DEAD INPUT HOLDS (operator ruling 2026-11-14, review B-M2: "A dead input holds instead of releasing. A dead camera is not a presence or absence of signal. Its faulty equipment.").** Outside the room a dead-stream input is UNKNOWN: it neither creates occupancy nor ends it. In code: (1) **Substrate** `_kind_on_now(..., prior, release)`: a live input reading `on` makes the kind on; else, if any mapped input is `held` (dead, hold not over, whatever it reads), the kind keeps `prior` (its value before this read); else off. A `released` input counts as off. Seed (`prior` = the bucket before the reset), live events and the discharge `recheck_entities` all pass `prior`; an event FROM a dead input therefore never moves the kind (switch-off path: `_entity_alone_on`, held = prior). (2) **What ends a hold:** (a) a LIVE input of the same room going `on` -> `off` (`_is_live_end`: old `on`, new `off`, input not dead; `on -> unavailable` and attribute-only `off -> off` are not ends); it releases its own kind and, through `_release_room_holds(room, kind, cause)`, every other kind of the room that a held input keeps on (edge names the live input); (b) the camera streaming again (the room tick flip → recheck → the input's real reading); (c) the cap `CAMERA_INPUT_STREAM_DEAD_HOLD_MAX_S` (rung 1, 900 s from the camera's FIRST `unavailable` room tick; 0 = no hold, the pre-ruling S2 behaviour). **Caps measured (fix-up round 2, 2026-11-14; `docs/planning/AUDIT_camera_outage_durations_2026_11_14.md`):** every ordinary outage ended within 6.3 min, the long ones were hardware / host failures; operator "make both 15 mins", so the census has its own constant `CAMERA_INPUT_STREAM_DEAD_CENSUS_HOLD_MAX_S` (rung 1, 900 s, may diverge). The earlier 4 h had no basis. Past the first positive cap the camera's inputs are released and ONE HIGH stuck-signal page fires (`kind=camera_stream_hold_released`, key `(camera,)` shared by every room, "hardware or host failure, not a normal outage", minutes dead; LOW on recovery, which clears the latch so the next outage pages again; caps 0 = no page; `coordinator._fire_camera_hold_pages`, tracker `_evaluate_hold_pages`). **Unavailable together with its camera (review D-M1):** a resolved input reading `unavailable` (not a restored placeholder) is `held` from t0 (tracker `is_unavailable_held`, room getter `camera_input_stream_unavailable_held`, folded in `input_stream_view`) until a room tick sees its camera live in that same unavailable episode (keyed on the input state's `last_changed`); that tick puts it in `newly_plain_now`, part of the flip set, so the substrate re-reads it as off. A camera reading `unavailable` turns dead at the grace, so the caps bound this hold. Order-independent (Protect writes the person sensor and the camera in either order). Census: a held entity that reads unavailable counts its last available reading (`PersonCensus._stream_last_reading`, RAM). **Quarantined sensors (review D-L2):** `_is_live_end` also needs the sensor not quarantined by its room (any `SensorExclusionSet` client; `camera_stream_health.input_room_quarantined` → room getter `camera_input_room_quarantined`). The room tick's flip set is `(dead ^ prev_dead) | (hold_expired ^ prev_hold_expired) | newly_plain` (`_camera_stream_prev_expired`, RAM), so the cap end is discharged to the substrate on the next room tick (30 s poll) with no event. (3) **Zone camera tier** `ZonePresenceTracker._any_camera_occupied`: the getter is asked only for a camera that would hold (detecting or inside its timeout) or one whose updates were ignored (review B-L3); `released` = skipped, `held` / live = counts as before (zone cap). `update_camera_detection` IGNORES a change of detection from a dead camera (neither on nor off; `_camera_stream_ignored`), and the read resyncs it from its live state once it streams again. The camera tier has no live-input release: bound and recovery only. (4) **Night limb** `_zone_night_rooms` (switch-off live limb): a dead input reading `on` counts unless `released` (it was `on` when its stream froze); with the switch on night_raw reads the tracker, which follows the substrate. Switch-off residual: that limb does not see a live-input release, so a held dead input holds night_raw until recovery or the cap; it reads only `on`, so an unavailable-with-camera input does not count there. (5) **Census** (`_calculate_house_census` both cross-validation branches and `_get_unrecognized_camera_count`; views read with `census=True`, census cap): a dead camera keeps its frozen reading while held; once `released` it is a MISSING term (skipped as if unavailable, after the device dedup exactly like an unavailable entity, review A-L1), never a zero. So a camera dying cannot by itself drop `census_count` (nobody-home) or `unidentified_count` (path α). Census residual (named): a held camera counts its CURRENT reading, which is frozen by definition (its stream is dead); census has no live-input release, only the bound and recovery. **What stays fast:** a real departure goes AWAY through path α, which reads neither zone occupancy nor the substrate directly, so a zone held by a dead camera does not slow it (pinned `test_real_departure_away_not_slowed_by_hold`, census counts passed by hand). Two indirect ways remain: (i) a dead camera frozen on a body holds `unidentified_count` until the census cap (pinned `test_departure_with_frozen_census_body_bounded_by_census_cap`: AWAY at 900 s, not 899 s); (ii) review D-L1: census divergence corroboration (`camera_census._any_zone_occupied_snapshot`, tracker `mode == occupied`) counts a zone held by a dead camera as corroboration and keeps the higher of two divergent platform counts, so the zone hold can keep `unidentified_count >= 1` (needs a live camera on a second platform reading a non-zero count), bounded by the 900 s zone cap. Nobody-home and path β (indoor guard) are held by the zone hold up to its cap. That is the operator's chosen direction. Repro pinned: house SLEEP, a phone-less guest, the dead panel the zone's only `on` input → no AWAY; a live ZV `on -> off` → AWAY; no live end → AWAY only at 900 s, not 899 s (`test_repro_sleep_guest_*`). Review D-M1 repro pinned: house SLEEP, a phone-less guest seen only by a Protect camera whose person sensor is the room input, the device drops off Wi-Fi (both entities `unavailable`, either order) → no AWAY within the cap (`test_repro_protect_disconnect_sleep_guest_no_away`).
**Other S2 readers (unchanged semantics):** presence fan-interference gate `_room_radar_sole_capable` drops a dead input from its live on-set (that gate can only EXTEND occupancy, so dropping can never end it); comfort-fan AWAY veto `fan_veto._has_recent_motion` and the LEGACY camera-person leg of `_has_camera_person` skip a dead input (comfort only, fails toward the fan off in AWAY). Review A-L3: that legacy leg runs only when the fused `binary_sensor.<room>_camera_person_detected` has no state, and every room creates that entity, so in production the fan veto's camera leg is NOT stream-health aware (carded, not built). **HVAC (reviews A-M1 / B-M1, corrected):** the earlier line "HVAC needed no change: it reads room `occupied`" was WRONG for one path: `PresenceCoordinator.check_zone_occupancy_confidence` Source 3 (the HVAC D6 stale-occupancy failsafe's confirmation count) read each `zone.zone_cameras` entity raw, so a dead camera's frozen `on` kept resetting D6. It now skips a camera `_camera_entity_stream_dead` reports dead (held or released), so the 4 h D6 failsafe can release a zone a dead camera holds. HVAC room occupancy (`hvac_occupied`) still rides room `occupied`, which S1 filters. **Discharge / lifecycle:** `recheck_entities` returns at once after teardown (`_is_torn_down`, review B-L4), skips unmapped entities, dispatches only on a change and only after boot settle. The room's own substrate-edge handler skips the refresh it would spawn while its OWN tick runs the recheck (`_camera_stream_rechecking`, `_substrate_edge_wants_refresh`, review B-L1). The D4d `zone_hold_all_away` page names a dead-stream holder as `<entity> (camera stream dead, held)` (review A-L2). Restart AND room reload (review B-L5): the tracker is RAM, so the zone counts the frozen input until the new room tick has seen its camera `unavailable` for the grace, then holds it, and the cap restarts from the new first `unavailable` tick (each restart / reload can extend a hold by up to grace + the cap). Not covered (carded): the room-tier fused `binary_sensor.<room>_camera_person_detected` (CONF_ROOM_CAMERAS fusion, fan_veto's live camera leg); the census face / stuck-camera watchdog reads; `camera_stream_dead` answers None for a camera no room input watches (perimeter ring cameras), so NVR witness W6b must watch them before it can bridge. Tests `quality/tests/test_camera_stream_health_s2.py` (each site mutation-anchored).
**Camera stream health ship 3b, the device-level dead-camera rule (built 2026-11-14, `feature/layer-ship3b`, deployed (in v5.108.25, the live manifest 2026-11-15); plan `docs/planning/PLANNING_person_awareness_layer_ship3.md` §6, option A, Q12 yes; Tier 3):** closes §10 #41. (1) **Device liveness** (`CAMERA_STREAM_DEVICE_LEVEL_INPUTS`, rung 1, True): a watched input resolves to its registry camera DEVICE (`camera_stream_health.resolve_input_device`), live if ANY enabled `camera.*` entity on it reads live; dead on a tick only if no member is live and one reads `unavailable` (not restored) with the device-keyed stamp past the grace; the D-M1 held-from-t0 classifier reads the same device value; `dead[eid]` names the device's own canonical camera (first sorted enabled member), never a twin. One-camera devices answer exactly as before (pinned by a golden incl. `unknown` and restored ticks). Live effect: the 10 multi-channel Protect / Reolink person sensors that reach readers (all 10 in the room camera override, 6 in the zone camera tier, 7 Protect census entries) now get the hold / cap / release (named cost: a Protect device that drops off with a body in view holds the census up to 900 s, as Frigate does). False = per entity as before. (2) **House tracker for unwatched cameras** (`CAMERA_STREAM_UNWATCHED_STAMPS_ENABLED`): the owner `domain_coordinators/camera_twin_health.CameraTwinHealth` (`hass.data[DOMAIN]["camera_twin_health"]`, created on the CM entry, tick `CAMERA_TWIN_HEALTH_TICK_S` 30 s) computes Wr (devices of every room's `room_stream_input_entities`: config lists plus the camera manager's area lookup) and U (`PersonCensus.interior_camera_entities()` ∪ `PresenceCoordinator.zone_camera_entities()` minus watched devices; sticky one grace); one `CameraInputStreamHealth("<house>")` stamps U ∪ sticky; the house readers (`input_stream_dead`, `camera_stream_dead`, `entity_stream_*`, `input_stream_view`) ask it only when the room fold is None and only for an entity in U ∪ sticky; nothing before the camera manager exists. Live U = the foyer group, so D6 Source 3 stops confirming on a dead foyer camera. (3) **Pages** (operator rule 2): W1 pairs that pass the NVR-platform check form the owner's twin map (fresh resolver per build, debounced `CAMERA_TWIN_MAP_REBUILD_DEBOUNCE_S` 10 s rebuilds on device / entity registry events, a failed build keeps the old map); the owner pages groups with a reader (Wr ∪ U): HIGH S2 only when every member device is LOST (loss rule counts no-opinion after `CAMERA_TWIN_BOOT_SETTLE_S` 600 s, clock = the LATEST member's loss stamp + min cap), S1 only with both caps 0, one MEDIUM `camera_stream_nvr_down_twin_covering` per member episode, the LOW at the episode end; rooms send neither pages nor recoveries for an in-map device, defer while the owner is not map-ready (bounded by the settle), and latch a page only after `fire_stuck_signal_ex` returned SENT / ALREADY_SENT (unrecovered, any date). Every page uses the pure `page_camera_key`. The 9 reader-less admitted pairs page nothing. Residuals carded: census face reads (CENSUS-FACE-READS-STREAM-HEALTH-1), dual-lens package channel (DUAL-LENS-PACKAGE-CHANNEL-MEMBERSHIP-1), per-reader twin coverage (DEAD-CAMERA-TWIN-COVERAGE-1). Tests `quality/tests/test_camera_twin_health.py`. **Review fix-ups (7897f0aa + D2 round):** rooms SUPPRESS only when the owner pages the group (`CameraTwinHealth.pages_device`: sets ready, camera manager present, group in scope); while the owner cannot page yet they DEFER, bounded by `CAMERA_TWIN_BOOT_SETTLE_S` from the start of the not-ready stretch, then PAGE; the owner's loss stamps are dropped on re-ready only after a not-ready stretch longer than the grace (D2 LOW-1: a one-tick parent-reload blip keeps the clock). Room entries that are disabled or in `setup_error` / `migration_error` / `setup_retry` leave Wr (their cameras join U); `setup_retry` is set only when setup raises `ConfigEntryNotReady` (HA `config_entries.py`), never on a reload. **Known residuals (documented, not fixed):** (a) D-L1 latent: a NON-input census / zone entity on a device a room watches via another entity reads plain `unavailable` for 0-120 s after a device disconnect (held only once its camera is dead past the grace; the t0 classifier is per room input; comment at `camera_stream_health.entity_stream_view`); no live shape. (b) D2 LOW-2, develop parity (not a regression): with no camera manager (discovery raised) U is not computed, so U-only cameras (the foyer zone camera) get no hold and no page; the census is absent then too. (c) D2 LOW-4, pre-existing in `fire_stuck_signal` (latches after its NM await): a send cancelled inside `nm.async_notify` at owner teardown can deliver without a latch, so a room may page the same key in the owner-absent window (comment at `_stuck_signal_nm._SEND_INFLIGHT`). (d) D-L3 pre-existing: with `NM_AFTER` below the min cap a room-paged device gets S1 then S2.
**Interior vision ship 1: F4 unnamed room records + path time-lapse, no model (built 2026-11-15, `feature/interior-vision-d1`, deployed in v5.108.28, live 2026-11-15; plan `docs/planning/PLANNING_vision_interior_sightings.md` §8c ship 1, D1 + D5 no-model leg + D7 trip-wires; Tier 2-DB):** display only; nothing reaches inference, house state, security, access or comfort, and the census is not touched (golden variant `interior_records_on` in `test_census_trust_golden.py`). **Producer:** `PersonSightingProducer` (the one F4 producer) gains the one unnamed ingest `_emit_unnamed(kind, payload)` (`room` replaces the `_room_sightings` store, `path` appends to `_path_records`; it sends NO channel) and builds records on its OWN `async_track_time_interval` (`INTERIOR_ROOM_RECORD_INTERVAL_S` 10 s, registered in `async_setup`, removed in `async_teardown`; never from `_periodic_inference` or a census update). **Camera groups (registry only):** each `PersonCensus.interior_camera_entities()` entity -> its camera device (`camera_stream_health.camera_device_for_entity`) -> the ship 3b twin group (`twin_pair_for_device` over one `pure_twin_groups` per rebuild; rebuilt when the interior list or the camera manager's resolver changes) -> key = min device id (= `canonical_camera_key`, D0(a) 2026-11-15: 7 groups, keys equal, one group per area) -> area (entity, else device: `camera_resolver.resolve_area_id_for_entity`) -> room (`_room_for_area`); no room, or room type in `INTERIOR_VISION_EXCLUDED_ROOM_TYPES` (bedroom, bathroom) = no record (counted). **Record rule (operator "if even one nvr has the cam it doesn't count as dead"):** a member is LIVE when `entity_stream_view(hass, eid, census=True)` is None and its state is real; `bodies_nvr` = max over LIVE members of the census's own last reading of that member (`PersonCensus.area_evidence()["by_entity"]`, a copy of `_stream_last_reading`); a held / released member's frozen reading is never used; no LIVE member = `missing` (bodies None, never 0), liveness `lost` when `camera_twin_health.physical_camera_dead` (a new display reader) else held / released / no_reading. `named` = one placement per resident slug: BLE ACTIVE room through the NEW `PersonTrackingCoordinator.persons_in_room(room, *, active_only)` (contract §2.4a G6 read: phone-left-behind filter inside, returns a tuple of person names; no existing reader migrated) over every URA room, else the newest fresh (`INTERIOR_ROOM_FACE_FRESH_S` 300 s) named interior face sighting not vetoed by the census. Status `missing` > `unnamed_present` > `confirmed` > `ble_unconfirmed` (bodies 0, a BLE-named resident) > `empty`. **Path time-lapse (no model):** each record tick pulls `get_crossings_since(cursor)`; an ENTRY whose camera key is the root of a door's inward edges (`EgressDirectionTracker.inward_path_edges(door)`, approach edges never) opens cumulative chain windows (`interior_vision.chain_windows`, depth `INTERIOR_TIMELAPSE_MAX_HOPS` 4; a missed camera passes its window close on); first person-sensor on-edges (O(1) state listener on the group members) inside each window are hops; the record closes at the latest window close + `INTERIOR_TIMELAPSE_CLOSE_PAD_S` 15 s, `n` = crossing `people_count` attribute, else the matching arrival record, else the first hop's NVR bodies; hop rooms carry `entered_via` for `INTERIOR_TIMELAPSE_SEED_TTL_S` 600 s; one `interior_path` memory row per record. **Readers (guard `PINNED_READERS`, rule R15, never allowlistable):** `PresenceCoordinator.get_room_sightings()` / `get_last_path_records()` -> `sensor.ura_interior_awareness` (display, polled; state = unnamed in rooms with a LIVE member; attributes unrecorded). Diagnostics `get_layer_diagnostics()["interior_vision"]`. Trip-wires: `interior_room_records_zero` (HIGH) and `interior_path_zero` (LOW). `switch.ura_interior_vision` ("Interior Vision", ON, Camera Census option `interior_vision_enabled`, stored state wins) gates the model calls of later ships; nothing reads it in ship 1. Markers corrected in the same commit: the read API ships 1-2, layer ships 3a / 3b, stream health S1 / S2, census-p2, person sightings and crossing-vision shadow are ancestors of the v5.108.25 release commit 746e6751, which the live manifest reports. Tests `quality/tests/test_interior_vision_records.py`, `test_interior_vision_surfaces.py`. **Fix-up (reviews A/B/C/D, 2026-11-15):** the groups rebuild when a room entry's name / area / type, the path map or the resolver (registry marker) changes, and on every `rebind()` (room-entry lifecycle), so a room flipped to bedroom stops at the next tick; a census watchdog-discounted (stuck) member is class `stuck`, never LIVE (`area_evidence()["discounted"]`); a second group in one room is skipped (`groups_sharing_room`); on-edges are `off -> on` only and also come from every path-map node with a person leg (the live garage_a first node `staircase_2` is zone-only); the entry's door is the one whose `DoorMap.anchors` hold its key (`EgressDirectionTracker.path_door_anchors`); an unresolved entry key is never cached and counts toward `interior_path_zero`, while only a path WITH a hop discharges that wire (hop-less ones counted `paths_zero_hop`); the fallback `n` is the first hop's window max; the trip-wire numerator runs first and skips excluded and discounted cameras; the sensor reads unknown when no room has a LIVE reading; R15 also pins `interior_tick`, `_emit_unnamed` and `area_evidence`. With Face Recognition OFF the records still publish NVR counts (faces only add names). Tests also in `test_interior_vision_fixup.py`.
**Interior vision ship 2: describe on demand + per-still fisheye dewarp (built 2026-11-16, `feature/interior-vision-ship2`, deployed in v5.108.32, live 2026-11-16; plan `docs/planning/PLANNING_vision_interior_sightings.md` §9.D3, §8, ship order §8c item 2; gate D0-P3 passed 14/16 useful, `AUDIT_vision_interior_d0g_pilot_2026_11_16.md`; Tier 2-DB):** display / notification only; census, presence inference, house state and the crossing ledger are untouched (no new census reader; `test_describe_never_feeds_census`). **Trigger:** NM inbound text `describe <room>` or `describe <person>` on iMessage / WhatsApp (`NotificationManager._process_inbound_reply` branch after the echo rail and the messaging kill, before `RESPONSE_COMMANDS`; `_handle_describe_command`). **Who may ask (Q2):** `select.ura_interior_describe_access` (CM device, CM option `interior_describe_access`, default `operator` = `CONF_NM_SECURITY_ACK_PERSONS`, else the first NM person, through the factored `_operator_person_entities()` that security-ack now also uses); `residents` / `any_resolved` widen it; anyone else gets "Not available." with no call. Per-requester cooldown `INTERIOR_DESCRIBE_NM_COOLDOWN_S` (60 s) on accepted requests. **Read surface (guard R15 pins):** `PresenceCoordinator.request_room_description(target, *, requester, reason, include_affect, reply)` (pinned to the NM handler) and `get_room_description(room, max_age_s)` (a pure read). **Producer:** `PersonSightingProducer.request_room_description` resolves the target (URA room name; else a tracked resident placed by BLE at confidence >= `CONSUMER_CLASS_MIN_CONFIDENCE["notification"]`, else by the newest named interior face sighting within `INTERIOR_ROOM_FACE_FRESH_S`, reply "last seen in <room> <n> min ago"), finds the room's interior group (no group = "No camera in <room>"; bedrooms / bathrooms are never groups, INV-IV-SCOPE), and hands it to the NEW layer member `interior_vision.InteriorVisionSampler`. The sampler re-reads `switch.ura_interior_vision`, `LLMVISION_ENRICHMENT_KILL`, `number.ura_interior_vision_daily_calls` (60) and `number.ura_interior_vision_daily_cost_usd` (0.50; estimate `INTERIOR_VISION_EST_COST_PER_CALL` 0.0003) at call time (INV-IV-OFF; `INTERIOR_DESCRIBE_RESERVED_CALLS` 10 kept for describe from ship-3 sampling), refuses when the still-source (Frigate) member is not LIVE by §7 or its camera reads unavailable (closure N1), reserves the call before any await, and makes ONE llmvision `image_analyzer` call (`interior_vision.call_model` -> `perimeter_enrichment.analyze_crossing_images`, the P2-D8 adapter copied verbatim; `store_in_timeline` / `use_memory` / `expose_images` False) with the D0(g) pilot prompt (forbids names) and the §9.D3 schema. Every string is scrubbed of the tracked residents' slugs, display and first names (`description_name_scrubbed`). Result -> `_emit_unnamed("description", ...)` -> frozen `RoomDescription` in `_room_descriptions` (newest per room) + one `interior_description` memory row (no frame; in `MEMORY_EPISODE_TYPES`, NOT writer-backed: on demand). The reply goes to the requester only, through `_send_reply` when ready. **Affect:** recorded whenever `INTERIOR_DESCRIBE_AFFECT_ENABLED` (True); the reply carries it only for `operator_affect` with the operator asking (`interior_vision.format_description_reply`); NEW guard rule R16 `FORBIDDEN_ATTR_READS` flags any `.affect` / `["affect"]` / `.get("affect")` / `getattr(x, "affect")` / `asdict` or `vars` of a description outside `person_sighting.py` and `interior_vision.py` (drill `iv_affect_reader`). **Dewarp (card FOYER-FISHEYE-DEWARP-1):** a group is dewarped only when its registry lens sensor (platform `unifiprotect`, translation key `lens_type`, on a device of the group; never an entity name) reads `360` (last real reading kept through an unavailable spell); live: the Foyer AI Theta reads `360`, the Family Room Protect reads `wide`. The Frigate still (`camera.async_get_image`) is cut in the executor by the pure-numpy remap `interior_dewarp.py` into the views `INTERIOR_DEWARP_VIEWS` (yaw / pitch / roll, ffmpeg v360 convention; per-device override `INTERIOR_DEWARP_VIEWS_BY_DEVICE`), staged as files under `<config>/universal_room_automation/interior_stage/`, sent in ONE call (prompt: count each person once across views) and deleted in a `finally`; a failed dewarp sends the raw still (`dewarp_failed`). The remap matches ffmpeg v360 inside the fisheye circle within MAE 1.05-1.24 grey levels (`test_interior_dewarp.py`, synthetic fixtures, square and non-square). The HA core container's own ffmpeg could not be inspected (no docker socket in the SSH add-on, no CLI token), so no subprocess is used: numpy and Pillow are HA core pins (`package_constraints.txt`; `stream` and `image_upload` load live on 2026.11.1). **Trip-wires:** `interior_vision_zero_calls` (HIGH, >= `INTERIOR_VISION_ZERO_MIN_TRIGGERS` 5 accepted requests in 24 h and 0 calls), `interior_vision_errors` (MEDIUM, error rate > 0.25 over >= 4 calls), `interior_frames_left` (HIGH, a staged still that cannot be deleted; setup sweeps leftovers). Diagnostics `get_layer_diagnostics()["interior_vision"]` (`descriptions`, `describe_*`, `groups_dewarp_capable`, `vision` = calls / cost today, caps, skips by reason, latency p90; never affect). Tests `test_interior_vision_describe.py`, `test_interior_vision_describe_nm.py`, `test_interior_vision_ship2_surfaces.py`, `test_interior_dewarp.py`, guard drills in `test_person_awareness_layer_guard.py`. Not built here: the clip route trigger (`INTERIOR_DESCRIBE_USE_CLIP` / `INTERIOR_CLIP_MAX_AGE_S`; `call_model` routes `clip` already), personalization-triggered calls (`INTERIOR_DESCRIBE_ROOM_COOLDOWN_S`, reserved pin, no consumer), D7 grading of descriptions. **Fix pass (reviews A / B / C, 2026-11-16):** the person face fallback now skips `census_would_veto` sightings and needs confidence >= the notification bar (A-M1; interior face sightings are emitted at 0.6, so today only BLE places a person); every model call writes one `interior_description` row (any outcome, `ended_at` set, no affect: the DB copy is not R16-guarded, B-L3) and setup rehydrates the daily call / cost counters from today's rows (crossing-vision P3-D5 `_rehydrate_cap` pattern; describe refuses "starting up" until counted; two failed reads hold until local midnight and page LOW `interior_vision_cap_rehydrate_failed`); staged stills get a uuid prefix chosen before any await and the write is shielded, so a cancel during the write waits for it and deletes by prefix (A-L3 / B-L1 / A-L5); a torn-down sampler refuses with "Interior vision is not running." (B-L5); the NM reply re-checks the messaging kill (A-L4); describe counts go to the inbound `by_command` attribute (B-L4); name parts of >= `INTERIOR_DESCRIBE_SCRUB_MIN_NAME_LEN` (2) are scrubbed (A-L1). The dewarp matches ffmpeg v360 within MAE 1.05-1.24 (corrected from "< 1", A-L6), also on a non-square still.
**Arc step 8 arrival actions, D2-D4 (built 2026-11-15, `feature/step8-d2-engine`, deploying in v5.108.33; plan `docs/planning/PLANNING_identity_actions_v6.md` rev 3.6.1 §5.4-§5.9; Tier 3):** a residency-record CONSUMER (comfort class). The music engine (`music_following.MusicFollowing`) holds ONE `residency.subscribe_person_edges(..., kinds={arrival, departure})` subscription (made in `async_start_arrival_actions`, called from `async_init` and from the Music Following coordinator's setup, so a CM reload re-subscribes; dropped in `async_teardown`). Its callback `_on_person_edge` is sync and only schedules work (guard R14). **The Music Following coordinator no longer connects `SIGNAL_PERSON_ARRIVING`** (its no-op `_handle_person_arriving` is deleted); step 8 reads no F5. Intent gates: master / coordinator / observation; presence + resolved resident set + own rooms; the record's `counted` / `source_stale` / `in_boot_window` flags; an away-long-enough test of its own (`ARRIVAL_MIN_AWAY_S` 900: the tracker's `left_at` from `get_residency_snapshot()`, else the persisted `person_departure` / `person_arrival` rows through `Database.read_memory_episodes_by_type`; that DAO swallows errors and returns `[]`, so a real DB failure reads `departure_missing`, fail closed either way). `counted_return` is unchanged. Reads: `get_house_census(cls="comfort")` (guests = house `guest` OR unidentified >= `ARRIVAL_GUEST_UNIDENTIFIED_MIN` 2, D0b; None census fails open, counted), `get_person_location` via `tracked_persons` + `person_ids.tracked_person_entity_id`, `location_moves_since` / `_truncated_since` (one window-end read, aware datetime), `get_person_edges_since` / `person_edges_truncated_since` (departure return check), room `data[STATE_OCCUPIED]` / `occupied_since()` (480 s backstop, window-end keep), `PersonTrackingCoordinator.async_add_listener` (the reserved R10 key, now `MusicFollowing._arrival_sync_pc_listener`, registered only while an intent / wait / departure wait is open). Writes nothing to house state, inference or HVAC (INV-V6-AWAY). Welcome scene: `arrival_scene_for` decides; the room entry path retries the slot scene once when the welcome scene is unavailable / errors (review B2). **Fix pass 2026-11-15 (reviews A+G, B, D; orchestrator rulings):** the "neither" branch is GONE. Ownership = from a successful start until any write to the played entity whose HA context music following did not create (the recorded ids of every `MusicFollowing._call`; position-only writes ignored); the window-end stop and the departure pause act under it (pending operator confirmation; a device update >5 s after a call carries a fresh context, so a track change also ends ownership). The stop / pause claim the stamp (`acting`) before their await. Start, window end and departure check occupancy, tracked persons and co-owners over the owners' SUITE (`_suite_rooms`: every own room of every owner of the target room; for the master = master bedroom + master bath), plus a zone fallback player's own room (registry area). New start terminals `skipped_hazard` (music-following hazard block, re-checked after `play_media` and after the verify wait), `skipped_grouped`, `skipped_playing:inflight` (one start per room and per player), `skipped_sleep:room`; window-end `wait_kept_group`. Gate 3b fails closed (`departure_missing`) on a restore edge (`unknown`/`unavailable -> home`) with no departure seen since setup. The target is the first own room whose player is available. Writer health checks the arrival types only while the master is on and a profile opted in (switch-gated, `ARRIVAL_ACTIONS_OPTED_IN_HASS_KEY`). Tests `quality/tests/test_arrival_music.py`, `test_arrival_fixpass.py`, `test_welcome_scene.py`, `test_arrival_scene_entry_hook.py`, `test_mf_ma_twin_wiim_uuid.py` (real residency producer, real DB).
**Room rules person triggers (AI-ROOM-RULES-TRUST-REPAIR-1 D5, built 2026-11-20, `feature/unified-room-rules`, NOT deployed; `docs/Coordinator/ROOM_RULES.md`):** a NEW consumer of `ura_person_location_change` (comfort class). Each room coordinator holds one bus listener (`UniversalRoomCoordinator._update_signal_subscriptions` -> `_on_person_location_change`, in `_unsub_signal_listeners`, so an options save rebuilds it and unload drops it) only while the room has an enabled person-scoped `enter` / `exit` rule. `enter` = `current_location` is this room, `exit` = `previous_location` is; both compared casefolded against the entry's own `CONF_ROOM_NAME` (URA data on both sides, no entity-id guess); the person is the event's `person_id`, matched to the rule's `person.*` with `person_ids.slug_of`. Such rules no longer fire on the occupancy edge (they skipped there as person_absent when BLE lagged). The room's master Automation switch gates the listener path like the occupancy-edge path; the Room Rules switch / Manual Mode gate is inside `_run_room_rules` (`switch_off` / `manual_mode` decisions). Person-scoped rules on other triggers keep `get_persons_in_room` (slug match). Layer guard: listed R10 row added. Reads no F2/F3/F5.
**People screen (PEOPLE-SCREEN-1, deployed in v5.108.29, live 2026-11-15):** configuration only. The People screen stores per-person profile fields in the integration option `person_profiles`; the only readers are the options-flow form and a display profile sensor (`sensor.py:8436`), so nothing acts on them in this release (the step 8 arrival engine that will read them is a separate, unshipped branch). Same day, operator decision: the iPad tracker `device_tracker.okosisipadmini6_2` was removed from `person.oji_udezue` (it had been re-added after the 10-18 removal and produced phantom arrivals; see `README_v5.108.29.md`). That is an HA person-entity edit, not URA code.

**Status:** forensic snapshot 2026-10-11 for sections 1-9; per-ship paragraphs above are current through v5.108.29 (live 2026-11-15) plus the interior vision ship 2 build (2026-11-16, not deployed). Code at the cited file:line wins over this doc.
**Recorder churn, display only (built 2026-10-20, `fix/recorder-churn-diag-sensors`, deployed (in v5.108.1, live 2026-11-10)):** the room sensors `Time Since Motion` (floor 60 s), `Occupancy Timeout Remaining` (ceil 30 s) and `Census Validation Age` (floor 60 s) publish stepped values; `coordinator.data` keeps the raw seconds, so no decision changes. Automation Health publishes start/deadline timestamps instead of elapsed/remaining numbers. Quanta: `const.DIAG_*_QUANTUM_S` (rung 1).
**Census face inputs from `_N` Frigate cameras (built 2026-11-08, `feature/face-source-registry`, v5.107.1, deployed (in v5.108.1, live 2026-11-10) — FACE-SOURCE-REGISTRY-DISCOVERY-1):** the census face reads S5 / S6 / S7 (`camera_census._get_face_recognized_persons`, `_fresh`, `_get_unrecognized_camera_count`) used to skip every Frigate camera whose person sensor ends `_person_occupancy_2` (17 of 29, interior: playroom, upstairs_hall). They now read that camera's face sensor through the device (kill switch `FACE_SOURCE_INCLUDE_DISAMBIGUATED_PERSON_SENSORS`, rung 1, True). S7 (guest count) can only go DOWN (a fresh named face gives `count - 1`; no face sensor stays fail-closed). Presence face pre-arrival (`_get_face_for_camera`) is NOT widened (`FACE_SOURCE_PRESENCE_ARRIVAL_DISAMBIGUATED`, False) because its `SIGNAL_PERSON_ARRIVING(camera_face)` feeds the SC lock regime release / away-lock unlock (§1 table). Details: `IDENTITY_FUSION_CAMERAS_MANUAL.md` §1.1.
**Census face bridge on the live Frigate prefix (built 2026-11-09, `feature/frigate-mqtt-direct`, v5.108.1, deployed (in v5.108.1, live 2026-11-10); FRIGATE-FACE-BRIDGE-DEAD-PREFIX-1):** the fast MQTT face-name latch that feeds `_resolve_face_legs` had been subscribed to the retired `frigate/` prefix, so it received nothing. It now subscribes `<prefix>/tracked_object_update` for every running Frigate entry, through the shared `FrigateEventIngress`, and skips retained messages. More synthetic face legs can now appear between Frigate's sensor resets; the point-read path is unchanged. Details: `IDENTITY_FUSION_CAMERAS_MANUAL.md` §1.3 / §4.5.
**Paused rooms (built 2026-10-19, `fix/paused-room-lights-fans`, deployed (in v5.108.1, live 2026-11-10) — ROOM-OVERRIDE-SWITCH-FORGOTTEN-1):** the room Automation switch / Manual Mode now also stop HVAC-tier and fan-recheck occupancy lights/fans; see §4.5 and §6 item 3.
**Fan-noise running rejection Rev 2 (built 2026-10-11, `fix/fan-noise-running-rejection`, deployed (in v5.108.1, live 2026-11-10) — Tier 2-DB):** C1a recheck VACATED leaves the fan off; C2 fan-immune witness by capability + model safety net (name regex retired); C3 fan belief held through unavailable flaps + reconciler quarantine veto; C4 cooldown 900 + per-family window + rehydrate fixes; C5 transition gate retired (0.0). See §5, §6, §10 item 8, gold patterns. Code at the cited lines wins once merged
(`person_coordinator.py:3` header). Builders / planners / reviewers of ANY presence-adjacent
work (BLE, mmWave, PIR, fan interference, occupancy debounce, house-state inference, census,
room switches) read this FIRST, completely, before editing or diagnosing anything. For
identity / camera / census / fusion / egress, this doc summarises and POINTS to the canonical
`docs/Coordinator/IDENTITY_FUSION_CAMERAS_MANUAL.md` — do not duplicate that content here. For
sensor-class truth (ZV / ZK / ZX), summarises and points to
`docs/architecture/SENSOR_FLEET_CLASSES.md`.

**Owner rule (per the HVAC companion doc):** code at the cited `file:line` wins; if this doc
disagrees with the code, the code is right — fix the doc in the same turn. Every claim here is
cited to a verified `file:line` on `develop`, or marked **UNVERIFIED**.

---

## 0. How to use this doc

1. Read it completely before planning, building, reviewing or diagnosing anything in the
   presence arc. Planners cite it in "Institutional context verified"; reviewers check plans
   against §2–§7 and the §9 corrections ledger.
2. **Precedence.** For the areas it covers, this doc supersedes the older
   `PRESENCE_COORDINATOR.md`, planning docs and READMEs — *except* where current code says
   otherwise.
3. **Updates.** Any presence ship, correction or refuted claim updates this doc in the same
   commit. A refutation goes into §9 — never delete the wrong claim; record it with its
   refutation.
4. Paths: `presence.py` = `custom_components/universal_room_automation/domain_coordinators/presence.py`;
   `coordinator.py` = `custom_components/universal_room_automation/coordinator.py`; the rest live
   under `custom_components/universal_room_automation/`.

---

## 1. One-page summary — the pipeline

```
  Hardware sensors  ─┐                                     ┌─ Lights / covers
                     │                                     ├─ HVAC occupancy
   motion / mmwave   │  Room coordinator      Zone roll-up ├─ Fans
   occupancy / bed   │  (coordinator.py)   →  (aggregation)├─ Security / alerts
                     │  per-room occupancy     any_room    ├─ Census (identity)
   BLE (Bermuda +    │  (STATE_OCCUPIED)       occupied    └─ Room-tier reconciler
   private_ble_      │
   device + IRK)     │  → person_coordinator  → PresenceCoordinator
                     │    (room-per-person)    (StateInferenceEngine)
                     │                           path α / path β /
   Cameras ──────────┤                           guest / sleep
   (Frigate/Protect/ │
    Reolink/Amcrest  │  → camera_census ────────────→ unidentified_count,
    /Dahua)          │                                face_recognized_count
                     ┘                                → house_state
```

- **One room coordinator per room entry** (`coordinator.UniversalRoomCoordinator`). It owns
  this room's occupancy, debounce, chatter detection, duty-cycle stuck detection, room
  switches, and the fan-transition CREATION gate (`coordinator.py:3601-3745`).
- **One PresenceCoordinator per install** (`presence.PresenceCoordinator`,
  `presence.py:1`). It consumes room occupancy, zone rollups, camera_census, person_coordinator
  and infers house_state via `StateInferenceEngine` (`presence.py:1004`).
- **One PersonCoordinator per install** (`person_coordinator.PersonCoordinator`) — per-person
  room resolution from Bermuda + CONF_SCANNER_AREAS + private_ble_device + IRK + registry
  fallbacks.
- **Decision cadence** is HA state-change-driven for room occupancy; PresenceCoordinator ticks
  on `SIGNAL_CENSUS_UPDATED` / `SIGNAL_ZM_ZONES_UPDATED` / timers; HVAC runs its own 5-min
  cycle (see HVAC doc).

**Consumers of each signal (verified by grep on `develop`):**

| Signal | File:line produced | Consumed by |
|---|---|---|
| `binary_sensor.<room>_occupied` (room occupancy) | `coordinator.py:3613` (STATE_OCCUPIED set in `_async_update_data`) | lighting, fans, covers, zone roll-up, HVAC `RoomCondition.hvac_occupied` (HVAC doc §2), security, perimeter; **NM wall-panel targeting** (Halo S1b, branch `fix/halo-s1b-nm-panels`, deployed (in v5.108.1, live 2026-11-10)): `NotificationManager._panel_target_areas` reads each room coordinator's `data[STATE_OCCUPIED] is True` (display trust only: which panels blink), plus adjacency (`get_adjacent_rooms`, both directions) and house-zone membership through the new public getter `PresenceCoordinator.get_room_zone` (reads `_room_to_zone`; membership only, never the tracker's lossy occupancy view, §10 #19). Phantom holds light a panel needlessly (accepted). |
| Zone `any_room_occupied` / `any_indoor_zone_occupied` | `aggregation.py` + presence consumption `presence.py:6414` | path-β indoor-occupancy guard, HVAC zone rollup, lighting bias |
| `SIGNAL_HOUSE_STATE_CHANGED` | `presence.py` (dispatcher) | HVAC override arrester, fans, lighting, security, EVSE, battery, memory writers; **SC lock regime** (GARAGE-REMOTE-LOCKOUT-SCHEDULE-1, branch `feature/sc-garage-lockout-phase1`, deployed (in v5.108.1, live 2026-11-10)): SLEEP / VACATION / GUEST-in-sleep-window engage the garage remote lockouts; WAKING (sleep-like reason) and HOME_* (only while `reason != none`, corrected 2026-11-13: code `_edge_decision`) release (`security_lock_regime.on_house_state_changed`, fed before SC's auto-follow return). Trust: lock actuation. **LOCK-RELEASE-ON-ARRIVING (branch `feature/lock-release-arriving`, deployed (in v5.108.25, the live manifest 2026-11-15); plan `PLANNING_lock_release_on_arriving.md` rev 3):** ARRIVING no longer releases. It is body evidence (census > 0 or any zone occupied), not identity; in an engaged episode it records `arriving_hold` and sets a persisted taint, after which HOME_* edges and the boot recheck do not release or end the episode either. Real arrivals release through the resident person edge (S1, below); WAKING, the morning backstop, an operator `override_set` edge, hazard, kill switch and SC disable still release. The taint ends only at an episode boundary (engage, boot SLEEP/VACATION rebuild, any `reason = none`). Trip-wires: an unlock on a house-state trigger in a tainted episode pages `lock_release_uncorroborated`; a lockout still `locked` 90 s after a resident's person release pages `lockout_locked_after_arrival`; a resident `unknown/unavailable -> home` edge that the 15-min really-away rule rejects (departure never seen) in a tainted episode or while the house reads away/arriving pages `lockout_locked_resident_uncounted_return` (a page, not a release). **Code-review fix-up (2026-11-13, same branch):** the still-locked check skips only an OBSERVED re-lock (`unlocked/locking/open/opening -> locked`), never an `unavailable -> locked` return, and re-checks an unreadable lockout once before paging; one pending check per person, not postponed by phone flaps; the boot recheck reading `waking` releases without the D3 page (INV-ARR exception); a restart that restored the house `away` / `arriving` with a resident now home and a lockout still locked pages `lockout_locked_boot_gap_return` (no release); the engage reason is persisted (`garage_reason`), so a restart rebuilds `vacation` instead of `boot_unknown`. Residuals carded: LOCK-VACATION-PHANTOM-SLEEP-DAILY-UNLOCK-1 (D-L3), LOCK-BOOT-LOCKOUT-UNAVAILABLE-AT-SETUP-1 (D-L4). **HOUSE-STATE step 1a D4 (branch `feature/house-state-step1a`, deployed (in v5.108.25, the live manifest 2026-11-15); plan `PLANNING_house_state_axes_step1.md` rev 3, INV-LOCK) supersedes the taint:** with reason != none a HOME_* / ARRIVING edge (or the boot recheck reading one) releases ONLY with an operator trigger (`LOCK_HOUSE_RELEASE_OPERATOR_TRIGGERS` = `override_set`, `override_clear`), else `house_edge_ignored`; `_edge_decision` reads (new_state, reason, operator) alone. The taint is retired; `_episode_saw_empty` (any live edge with away / vacation / arriving on either side, or a boot read of away / arriving) is a page condition only (D4b, boot gap page). The uncorroborated trip-wire pages any non-operator, non-WAKING house-state / boot-recheck unlock. The boot recheck no longer releases a `boot_unknown` lock in an awake house (backstop does). |
| `person.*` state, `SIGNAL_PERSON_ARRIVING`, HA proximity `sensor.<prox>_<person>_distance` | HA `person` / `presence.py` + `person_coordinator.py` / HA core proximity | **Residency producer (HOUSE-STATE step 1a D2, branch `feature/house-state-step1a`, deployed (in v5.108.25, the live manifest 2026-11-15)):** `presence._handle_geofence_change` feeds every raw person event (first statement after the `new_state is None` return, before the restore / unavailable returns and whatever observation mode or boot settle) to `domain_coordinators/residency.ResidencyTracker`: one `person_arrival` record per raw `not_home | zone | unknown | unavailable -> home` edge and one `person_departure` per `home -> not_home | zone` edge of a resident (`PersonTrackingCoordinator.tracked_persons`, which live holds DISPLAY NAMES (`'Oji Udezue'`), each mapped by `person_coordinator.tracked_person_entity_id` = the coordinator's own `person.{name.lower().replace(' ', '_')}` rule, `person.*` entries kept (review fix-up A-H1); empty list = every `person.*`; no person coordinator yet = unresolved, records flagged `resident_set_resolved: False`). `counted` is the lock's own counted-return rule (`arrival_edges.counted_return`) over the tracker's own `_last_real` ledger (`arrival_edges.update_last_real` / `stamp_restored`, the lock delegates to the same functions, INV-RULE); arrivals carry `source_stale` (`arrival_edges.stale_source_arrival`) and `in_boot_window` (600 s). One `memory_episodes` row per record (`window_dedup=False` + `dedup_source_ref=True` on the per-edge `source_ref`, so the 60 s per-type window never drops a real edge; tracked task, gathered at the END of `async_teardown` after the residency flag is set first; kill switch `RESIDENCY_EVENT_LOG_PERSIST`; writer-health backed + absence-exempt). Edge-based on RAW state (concept split vs `residents_home`, which is level-based on trust state; Bug Class #63). Readers: exterior ARRIVING severity (recent counted non-stale non-boot arrival within 300 s, skipped once the same person has a later departure), the residents-home sensor (display). **SC lock regime** (same branch, deployed (in v5.108.1, live 2026-11-10)): any resident (every `person.*` minus `security_lockout_excluded_persons`) arriving releases the garage lockouts. Reads raw `person.state` edges by design (edge-triggered reader, like the identity vetoes): `→ home` from `not_home`/zone counts; from `unknown`/`unavailable` only if the last real state was not home ≥ 15 min, or inside 600 s of setup, or no real transition seen since a restore (HA `person` restore). `SIGNAL_PERSON_ARRIVING` is NOT a physical arrival: `source` is `ble` / `geofence` / `camera_face`. **FACE-ARRIVAL-REBUILD-1 D2/D5 (branch `feature/person-sightings-p1`, deployed (in v5.108.25, the live manifest 2026-11-15)):** the old `camera_face` producer (`presence._handle_face_arrival`, any zone camera, no was-away gate) is DELETED; the one producer is `PresenceCoordinator._derive_face_arrival`, called from each person sighting: interior pick only (`FACE_ARRIVAL_INTERIOR_ENABLED`, rung 1, False since D0-P3 failed), not in observation mode, outside the 600 s boot window, the raw `person.<slug>` reading `not_home` or a named zone (unknown / unavailable / missing fail closed, `home` skips), no live home edge (`_last_home_edge_ts`, written by `_handle_geofence_change`) later than `ts - FACE_ARRIVAL_PRIOR_HOME_GAP_S` (300), one per person per 600 s; payload adds `sighting` and `zone`. Skips counted in `face_arrival_skips_by_reason`. Egress sightings never arrive in Phase 1 (`not_arrival_role`). Historical text follows: `camera_face` fired for a recognised face on ANY zone camera, interior included (`presence.py` `_handle_face_arrival`, 60 s debounce, no was-away gate). The lock regime therefore counts it only when the person was really away (same ≥ 15 min rule + boot exceptions; review A M2). **Face corroboration (LOCK-REGIME-FACE-ARRIVAL-CORROBORATION-1, branch `feature/lock-face-arrival`, v5.107.4, deployed (in v5.108.1, live 2026-11-10)):** really-away is not enough for `source == "camera_face"`, because a mislabelled face can name a resident who IS away (10-24: Jaya labelled Oji while Oji was abroad). `on_person_arriving` now also requires an independent arrival edge for the SAME person within `PERIMETER_EGRESS_FACE_NONFACE_WINDOW_S` (120 s) and after `PERIMETER_EGRESS_ARRIVAL_BOOT_EXCLUDE_S` (600 s) from lock-regime setup. Both are REUSED rung-1 constants; window 0 means a face never releases. The edge is either a live `person.<slug>` `not_home → home` recorded in `_on_person_event`, or a Bermuda move (`previous_location ≠ location`, method `bermuda`) INTO an entry area: an egress camera's own HA area or a configured door-interior neighbour's area (`arrival_edges.door_entry_areas` over the transit validator). No egress config means no entry areas, so a face never releases. The rule is the D10.5 rule below, extracted into `arrival_edges.py` and shared by both consumers. In practice the Bermuda leg is the one that decides: a tracker edge already releases through P1 and leaves `_really_away` False, so a later face on the tracker leg is a no-op. The gate covers both the garage and the away-lock releases. `ble` / `geofence` / missing source are unchanged. Trust: lock RELEASE (unlock). **D3 of FACE-ARRIVAL-REBUILD-1 (branch `feature/person-sightings-p1`, deployed (in v5.108.25, the live manifest 2026-11-15)):** the face test is now membership through the shared classifier `arrival_edges.arrival_source_needs_corroboration` over `const.CAMERA_DERIVED_ARRIVAL_SOURCES` = {`camera_face`, `camera_egress`} (an unknown source fails closed; `geofence` / `ble` / a missing source are unchanged), and the Security Coordinator's expected-arrival add (alarm suppression, `security_on_arrival_add_expected`) applies the same rule through the lock regime's public `face_input_corroborated` (no lock regime = reject). See `IDENTITY_FUSION_CAMERAS_MANUAL.md` §4.5.
- **Review A fix-up, MED-1:** PersonCoordinator overwrites `previous_location` every tick (`person_coordinator.py:1083`), so a live-data move lasts one ~30 s update. The lock therefore listens to PersonCoordinator updates (`async_add_listener`, re-resolved after a reload, unsubscribed at teardown) and stamps every Bermuda move (`arrival_edges.record_bermuda_moves`, ≤ 8 per person). A stamped entry move within 120 s on either side of the face counts. A face with no edge yet is held and re-checked ONCE when that person next makes a Bermuda move; the check is judged at the face's time, and a held face is dropped after 120 s.
- **MED-2:** the lock's boot exclusion is `max(PERIMETER_EGRESS_ARRIVAL_BOOT_EXCLUDE_S, GARAGE_LOCKOUT_BOOT_ARRIVAL_WINDOW_S)`.
- **LOW-1:** lock entry areas are the UNION of all door groups (every egress camera area plus every configured door neighbour). The payload carries no camera, and most face cameras are interior and belong to no door group, so they were not narrowed.
- **CORRECTION (2026-11-09, code wins; card LOCK-ENTRY-AREAS-WRONG-OBJECT-1):** the entry areas are currently ALWAYS EMPTY, so the claim above that "the Bermuda leg is the one that decides" does not hold in code. `security_lock_regime._entry_areas` (:997) passes `hass.data[DOMAIN]["transit_validator"]` to `door_entry_areas`. That object is a `TransitValidator` (`__init__.py:3454`), which has no `_egress_entities` or `_interior_neighbours_by_group`. Those attributes live on `EgressDirectionTracker` (`hass.data["egress_tracker"]`; `transit_validator.py:943, :955`). Effect: a `camera_face` arrival never releases through the Bermuda leg (fail-safe). Perimeter `_near_areas` (`perimeter_alert.py:5062-5066`) has the same wrong-object read, so it reduces to the camera's own area. The unit test uses a `SimpleNamespace` that carries the attributes, which hides the defect. **SUPERSEDED (2026-11-12, code wins): fixed in commit b70e3a2f.** `security_lock_regime.py:1371` and `perimeter_alert._near_areas` (`:5112`) now read `hass.data[DOMAIN]["egress_tracker"]`, so entry areas are the egress camera areas plus the configured door-interior neighbours' areas, and the Bermuda leg can corroborate. **Verified live 2026-11-16 (overnight, registry over SSH):** on this house the set resolves to front_porch and garage_a (egress cameras) plus foyer, living_room, garage_hallway and stairs (door-interior neighbours), so it is never empty. The perimeter `_near_areas` / D10.5 half only runs for dual-role cameras and `dual_role_cameras` is `[]` here, so it is dormant.
- **Arrival sources (EGRESS-BLE-ARRIVAL-LATENCY-1 D1, 2026-11-16; `PLANNING_ble_seen_at_home_arrival.md`):** `SIGNAL_PERSON_ARRIVING(source=geofence)` (`presence.py:5700-5725`, on the `person.*` home edge, no poll) IS the BLE-seen arrival on any install where `person.*` carries a `bluetooth_le` tracker: HA person logic lets a non-GPS tracker reading home win, so the first scanner that hears the phone flips `person.*` home. `source=ble` (`person_coordinator.py:1195-1225`, PersonCoordinator 30 s poll, room-resolved, min-away gated) is a later duplicate, 8-41 s behind (D0, `AUDIT_ble_arrival_d0_probe.md`: 111/118 arrivals had the geofence edge first within 1 s). Locks and HVAC pre-cool already act at t0. `source=ble` stays (KEEP + DOCUMENT): it carries the min-away gate and is the only arrival for a person without a BLE tracker in `person.*`.
- **Perimeter D10.5** does not use the stamps. It still reads live data only, so its behaviour is unchanged. No setup-time "resident reads home" release: HA's restore stamps `last_changed` = boot time (review A H1). Proximity: crossing from > R to ≤ R metres (unit via `DistanceConverter`). Trust: release (fail-safe direction). **SC away lock** (SC-LOCK-REGIME-DOOR-LOCKS-1, branch `feature/sc-lock-exclude-away-lock`, deployed (in v5.108.1, live 2026-11-10)): also raw `person.state`, for the persons in `security_away_lock_persons` only. ENGAGE (lock actuation) needs every listed person to read exactly `not_home` (a named zone is not away) for ≥ 300 s, timed from a persisted per-person `not_home` stamp (HA's restore rewrites `last_changed`, so it is never read); boot replays never arm, the 120 s boot recheck arms the remainder. RELEASE whenever a listed person reads `home` (any reading, restored state included; also checked at the boot recheck) or on `SIGNAL_PERSON_ARRIVING` (same really-away gate as the garage), subject to the suspicious-arrival hold below (the old "short blips included, no blip gate" is superseded, §10 #33). The regime now keeps `_last_real` for every `person.*`, not only residents; the garage effects stay resident-gated.
- **Suspicious-arrival hold (GARAGE-REMOTE-LOCKOUT-SCHEDULE-1 residual, branch `feature/lock-suspicious-arrival-hold`, shipped v5.108.13 (marker corrected 2026-11-13; `_held_edges` / `_on_hold_confirm` are on develop); plan `docs/planning/PLANNING_lock_suspicious_arrival_hold.md` rev 2).** Covers the garage lockout AND the away lock. A person `-> home` / `-> zone` edge whose HA `source` tracker did not itself change at the edge (`arrival_edges.stale_source_arrival`: `person.last_changed - source.last_changed > LOCK_ARRIVAL_STALE_SOURCE_S` (10 s, rung 1), or source missing / no state; `last_changed`, never `last_updated`) is held `number.ura_garage_lockout_arrival_hold` seconds (CM option `garage_lockout_arrival_hold_s`, default 5, 0 = off = develop behaviour). Measured 11-05..11-12: real arrivals have source age ≤ 0.0003 s, the 78 iPad blips ≥ 4,119 s; 0 of 40 real arrivals held. Mechanics (`security_lock_regime.py`): the listener `_on_person_event` holds before the unchanged body `_process_person_edge` (S1 person release, S2 approach zone, S3 away lock, S4 face-corroboration stamp, S5 `_last_real`); a revert to the pre-edge value inside H cancels the pair with no state change, except that it re-arms the away-lock dwell (`_away_rearm`, outside the 120 s boot window; it moves no stamp), because another listed person's leave inside the hold may have dropped the dwell when its own re-arm saw the held `home` (review B-M1, 607f06b3); a same-state event (attribute-only `home -> home`) keeps the hold and is ignored; any other value cancels and is processed from the pre-edge value; at H a still-held state replays the ORIGINAL edge (stamps carry the edge ts, config re-read). Edges inside `_in_boot_arrival_window()` (600 s) are never held. P2: `_apply_arrival` drops the signal while the person's edge is held or the person reads home on a stale source (counter `arrival_signal_held`; not replayed on cancel). P5: a crossing while the person reads stale home attaches to the hold (`proximity_sids`) and is re-read at confirm; a crossing with the person `not_home` releases at once; an unresolved proximity sensor bypasses (develop). The away-lock dwell, if due while a listed person's edge is held, defers to the hold's expiry + `LOCK_ARRIVAL_DWELL_DEFER_PAD_S` (0.1 s). Holds are not persisted (a restart or reload drops them). Snapshot attributes `lock_regime_arrival_holds` / `_arrival_signal_held` / `_arrival_hold_confirms` / `_held_edges`. With today's tracker sets (one GPS tracker per person since 11-11) it fires 0 times; it guards a second GPS device being added. |
| `person.*` state edges + `PersonCoordinator.data[<name>]` (`method`, `location`, `bermuda_area`, `previous_location`, `last_changed`) | HA `person` / `person_coordinator.py:1080-1090` | **Perimeter D10.5 known-person gate** (PERIMETER-FP-STREET-NOISE-1, v5.107.0, branch `feature/perimeter-fp-build`, deployed (in v5.108.1, live 2026-11-10); `perimeter_alert._nonface_agrees`). Trust: DE-ESCALATE only (a dual-role door camera's alert → LOW), and only as corroboration of a below-0.9 face match naming the SAME person. Counts a real ARRIVAL only: a live `not_home → home` edge recorded by its own `person.*` listener (restore edges with `old_state=None`, `unavailable → home` flaps ignored), or a Bermuda move (`previous_location ≠ location`) INTO the egress camera's own HA area or its explicitly configured door-interior neighbours' areas. Both ignore transitions within `PERIMETER_EGRESS_ARRIVAL_BOOT_EXCLUDE_S` (600 s) of perimeter setup (HA restore stamps `last_changed` at boot, §8), within `PERIMETER_EGRESS_FACE_NONFACE_WINDOW_S` (120 s) of the edge. Interior room hops never count. Same arrival-edge shape as the SC lock regime above, but boot-biased the other way (boot = NOT an arrival). Since v5.107.4 (branch `feature/lock-face-arrival`, deployed (in v5.108.1, live 2026-11-10)) the edge rule lives in the shared `arrival_edges.py` (`live_arrival_slug`, `nonface_arrival_source`, `bermuda_arrival_into`, `area_slug_of_entity`). The perimeter keeps its own constants, listener, `_person_arrivals` and camera-specific `_near_areas`, and its behaviour is unchanged (same 153 tests pass on base and branch). The SC lock regime's camera_face gate uses the same helper. |
| `SIGNAL_CENSUS_UPDATED` | `camera_census.py` | PresenceCoordinator (`_handle_census_update`), inference denominator |
| `SIGNAL_PERSON_SIGHTING` (FACE-ARRIVAL-REBUILD-1 D1, branch `feature/person-sightings-p1`, deployed (in v5.108.25, the live manifest 2026-11-15)) | `person_sighting.PersonSightingProducer._emit` (one site; built by `PresenceCoordinator._setup_person_sightings`) | Display only: last-sighting store (`get_last_person_sighting`; read by the phone-left-behind attributes and the `*_likely_next_room` `camera_last_seen` / `camera_last_room` attributes since PHONE-LEFT-BEHIND-CAMERA-LEG-1, §3), zone-tracker `_last_face_recognized` (slug) / `_last_face_time`, house-state sensor diagnostics; the D2 arrival rule (gated off). NOT census, NOT inference, NOT the guest gate, NOT NM. Details `IDENTITY_FUSION_CAMERAS_MANUAL.md` §4.5a. The operator's Face Recognition switch (presence `_face_recognition_enabled`) gates the interior sources and the zone display fields (review A2 fix-up): OFF = no interior sighting, no `camera_face` arrival. The day-boundary reset prunes only expired debounce keys (A4). Review B fix-up: `_on_room_entry_lifecycle` (`SIGNAL_ROOM_ENTRY_LIFECYCLE`) now also runs a full producer `rebind()`, so a room's `CONF_ROOM_CAMERAS` edit re-resolves URA fused picks and the D4 denominator (B-M1); `_setup_person_sightings` has its own guard in the discovery block (B-L1); the face-recognition handler is the `@callback` method `_on_face_recog_changed` (B-L2). |
| `SIGNAL_RESIDENCY_EVENT` (crossing vision P2-D3, branch `feature/census-deconfliction-p2-ledger`, deployed (in v5.108.25, the live manifest 2026-11-15)) | `presence._feed_residency` (one dispatch per residency record, after the row write) | the crossing ledger's departure reconcile only (`crossing_vision._on_residency_event`); never house state, inference, locks or NM |
| `ura_person_egress_event` `peak_person_count` + `crossing_vision_shadow` rows (VISION-CROSSING-SHADOW-1, branch `feature/crossing-vision-shadow`, deployed (in v5.108.25, the live manifest 2026-11-15)) | `transit_validator._resolve_direction` (one sample, bus + DB) / `crossing_vision.CrossingVisionShadow` | **Display / offline only:** Outside: Open Tracks diagnostics, the weekly scorer, its own trip-wires. NOT census, NOT inference, NOT the guest gate, NOT sightings, NOT NM content. Details `IDENTITY_FUSION_CAMERAS_MANUAL.md` §4.3. |
| `binary_sensor.ura_presence_coordinator_visitors_present` (unique id `universal_room_automation_visitors_present`; GUEST-MODE-SPLIT-VISITORS-1 D1, branch `feature/guest-mode-split`, deployed (in v5.108.1, live 2026-11-10)) | `PresenceCoordinator._update_visitors_present` per tick; entity `binary_sensor.VisitorsPresentBinarySensor` (polled, Presence Coordinator device) | **Display only**; no reader in URA (not `infer()`, no NM). On = house GUEST OR `legs.room` (30-min guest-room gate) OR `legs.cam` (Path A, kill `VISITORS_CAM_LEG_ENABLED`) OR `legs.stay` (stay latch). Legs are evaluated only in HOME_* / GUEST (stay in any state). Guest Detection OFF → follows GUEST only. `legs` unrecorded; `since` = last off→on edge. D0 expects short `cam` flashes ~0.4-2.4/day with no visitors |
| `PresenceCoordinator._guest_stay_active` / `_guest_stay_since` / `_guest_stay_basis` / `_guest_stay_day_veto` (same branch; the last is v5.108.5, display only) | `_refresh_guest_stay` (DB walk, §2 step 3) | **Trust:** `_compose_guest_gate` (GUEST entry/hold). Display: house-state sensor attributes, `visitors_present` `legs.stay`. D4 trip-wire `_check_guest_stay_long`: one HIGH stuck-signal NM `kind=guest_stay_long` when the latch has been on > `GUEST_STAY_LONG_NM_DAYS` (28; 0 = off) from `since` and Guest Detection is on (RAM latch, re-armed when the latch drops or the switch is off; a restart during a > 28-day stay re-pages at most once per day via the `fire_stuck_signal` per-day dedup, accepted) |
| `person.*` entities + `sensor.<person>_room` | `person_coordinator.py` | guest gate, census identity fusion, egress, perimeter enrichment |
| `ura_person_location_change` (fired only from the Bermuda branch of `_async_update_data`) — additive keys `method` (`"bermuda"`), `bermuda_area`, `area_sensor` (MUSIC-FOLLOWING-TRANSFER-REPAIR-1, branch `feature/music-following-repair`, deployed (in v5.108.26, live 2026-11-15)) | `person_coordinator.py` event block | `TransitionDetector` (copies them to `RoomTransition.ble_area / ble_area_sensor / ble_method`) → Music Following (comfort): its BLE certainty gate reads only the person-awareness layer's public methods (`get_person_location`, `tracked_persons` on `hass.data[DOMAIN]["person_coordinator"]`, `music_following.py` `_person_layer` / `_layer_location` / `_ble_gate`), never a Bermuda sensor, person entity or the layer's `data` (INV-LAYER-READ, §10 #42); fails open on a missing location (`ble_input_missing`). The producer keys are anchored at the producer (`test_ble_person_registry_resolve.py::test_tick_room_change_event_carries_ble_facts`). Music following no longer gates on the transition's dwell "confidence" or on person BLE confidence (a constant since 10-20). See `MUSIC_FOLLOWING.md`. |
| `person_state_for_trust(hass, person_entity_id)` → `PersonTrackingCoordinator.effective_person_state` (GPS-assistive cycle, live since v5.103.90) | `person_coordinator.py` (module wrapper + method) | raw `person.state` TRUST readers: `aggregation.py` `_sleep_person_fallback_occupied` / `_nonsleep_person_fallback_occupied` (zone_persons_home veto), `hvac_zones.ZoneManager.zone_has_home_person` (no production caller: no-op today), `hvac.py` night-trust preset hold + `main_row_home_persons` (display, activity log), `hvac_fans.py` night vacancy hold, and (CENSUS-BLE-OVER-FACE-1, branch `fix/census-ble-over-face`, deployed (in v5.108.1, live 2026-11-10); plan `docs/planning/PLANNING_census_ble_over_face.md` rev 4) the `camera_census._get_face_recognized_person_names` stale-face latch guard. That guard reads raw state once; raw `not_home` drops as before, otherwise (rung-1 `CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS`, default True) it asks this helper and drops an overruled adult's face, counted per tick in `face_dropped_ble_overrule_count` on `sensor.universal_room_automation_persons_in_house` (unrecorded). The dropped body stays in the camera total, so it can raise `unidentified_count` (measured cost accepted by the operator, plan §4.3). `_get_face_recognized_persons_fresh` (confidence corroboration) stays raw: body evidence, not identity. The earlier "left RAW on purpose" choice is superseded (§10 #28). Returns the raw HA state except `not_home` for a person overruled on the last tick (and URA location `away`, switch on). No person coordinator / any error → raw. **Face-trust home rule (FRIGATE-FACE-MISLABEL-OJI-1, branch `feat/face-trust-home-rule`, plan `docs/planning/PLANNING_face_trust_home_rule_and_zone_edges.md`, operator 2027-01-01 "strict everywhere"):** every face-trust site now counts a face naming a TRACKED resident only while this helper reads exactly `home` for that resident (missing / unknown / unavailable / `not_home` / any named zone such as iCloud3 `StatZon*` / BLE-overruled home all fail CLOSED). One predicate, `PersonCensus.face_home_decision` / `face_home_veto_reason(slug)` (public, RA6), used by: the census latch (`_face_latch_veto_source`, drops counted per tick in `face_dropped_by_reason`), the sighting hint `face_person_would_be_vetoed` (where-is reply + interior placement), the interior body cancel in `_get_unrecognized_camera_count` (a label cancels one body only for a HOME tracked resident not already removed by the per-area BLE cancel, `_ble_home_persons_by_area`; refusals in `body_cancel_refused_by_reason`; known face guests cancel as before), the egress identity attach (`EgressDirectionTracker._face_home_veto`, outcome `vetoed` with the trust `person_state`; a failed census decision read vetoes a tracked resident, fail closed like the perimeter; the egress mute inherits it), the perimeter D10.5 known-person demote (all three branches) and the perimeter "Identified: X" text (`PerimeterAlertManager._resident_face_blocked`). Known face guests (no `person.*`) keep the old path. Rung-1 kill switch `FACE_TRUST_REQUIRES_HOME` (False = develop at every site). The unused `is_face_leg_person_vetoed` is deleted. Edge-triggered readers stay raw by design; since ICLOUD3-STATZONE-PRESENCE-AUDIT-1 D4 (same branch) they share `arrival_edges.is_away_reading` / `is_departure_edge` / `is_arrival_edge` (a named zone is away: garage depart hold + confirm + `stale_source_departure`, the garage auto-open home edge `note_home_edge` (real arrivals only, never `unknown` / `unavailable -> home`), the security expected arrival, the presence geofence leave, residency), and the security `not_home -> zone` approach sanction is gated by the person's own GPS fix within `SECURITY_APPROACH_ZONE_MAX_KM` (rung 1, 2.0 km, <= 0 off) of the HA home (a non-finite distance adds none). With the kill switch off the two per-tick census attributes are not published and the per-area BLE cancel counts persons as develop did. **HOUSE-STATE step 1a D2 (branch, deployed (in v5.108.25, the live manifest 2026-11-15)):** `PresenceCoordinator.get_residents_home()` = residents whose trust state reads `home` minus any whose phone-left-behind sensor reads `on` (fail-open; `_phone_left_behind_on`, extracted from the fan-gate closure, whose twin inside `_run_inference` is untouched and parity-tested). Readers: exterior-person severity (ARRIVING evidence; `persons_home` only with `EXTERIOR_SEVERITY_PERSONS_HOME_FROM_RESIDENCY` True, default False), `sensor.ura_presence_coordinator_residents_home` and the house-state sensor `residents_home` / `occupancy` attributes (display). |
| `environmental_data.occupied` (5-min sample of room `STATE_OCCUPIED`, keyed by entry_id) | `coordinator.py` data-logging block | **room dwell model** (`room_dwell_model.py`, branch `feat/occupancy-dwell-anomaly`, deployed (in v5.108.1, live 2026-11-10)): share of time occupied by local hour x weekday/weekend, nightly rebuild, read-only → `binary_sensor.<room>_occupancy_anomaly` (display only; no notification). Also `get_uncomfortable_minutes_today`. **PREDICT-MODEL-DWELL-MIGRATION-1 (branch `feature/predict-dwell-migration`, deployed (in v5.108.1, live 2026-11-10)):** the same model now also feeds (a) the room `Bayesian Occupancy Forecast` / `Bayesian Occupancy Pattern` sensors (display; kill switch `FORECAST_DWELL_SOURCE_ENABLED`), and (b) one WRITE: the hourly `dwell_share` producer on `RoomDwellModelRunner` (`room_dwell_model.py` `_dwell_tick`) writes one `prediction_results` row per room per UTC hour, `room_id = entry_id`, predicted = the share frozen at minute `DWELL_SHARE_TICK_MINUTE` of the hour from a model with `trained_until_utc <= start(H)`, actual = the hour's occupied fraction from this same signal; **`confidence` holds the cell's sample count, not a probability**; `error_value` signed (expected − actual). Kill switch `DWELL_SHARE_PRODUCER_ENABLED`. These predictions describe the room-occupancy SIGNAL, so phantom holds count as "usual" and "accurate" (accepted). |

---

## 2. Decision loop & inference paths

**House-state inference engine** (`presence.py:1004-1200+`): priority ladder
(`presence.py:1007-1013` docstring):

0. **Nobody-home** (`presence.py:1126-1131`, re-read 2026-10-18) — AWAY iff `census_count == 0 AND
   NOT any_zone_occupied`. Listed first in the code and missing from this ladder before 2026-10-18
   (§10 #14). `census_count` includes BLE-located residents, so a resident Bermuda places at home
   blocks it. **SLEEP-mask hazard:** `any_zone_occupied` is `mode == OCCUPIED`
   (`presence.py:5975-5978`), and house SLEEP pins every zone tracker to `SLEEP` via `set_sleep`
   (`presence.py:930`), so during SLEEP this branch reads every zone as empty and can fire AWAY on
   `census_count == 0` alone (e.g. a phoneless sleeper). Wigton replay: 216 of 251 stress-case false
   AWAYs (`AUDIT_wigton_away_replay_2026_10_18.md`).
   **FIXED on branch `feature/house-state-sleep-mask-ble-memory` (sleep-mask cycle, deployed (in v5.108.1, live 2026-11-10)):**
   - **D1.** `_run_inference` computes `any_zone_occupied_for_empty`, in which a SLEEP-mode tracker contributes its raw night occupancy. That is `PresenceCoordinator._zone_night_raw`: BLE, OR an occupied room, OR a camera in its timeout; there is no fan test.
     - The room limb is the tracker's room view OR the live `on` state of any Tier-1 sensor registered to the room (review D-H1). The tracker view is lossy in multi-sensor rooms, because one off-edge clears every kind.
     - The value is passed to `infer(any_zone_occupied_for_empty=...)` and read by nobody-home and D1b. The same signal also feeds the WAKING sustained gate, and path β's indoor guard while a SLEEP zone is night-occupied (review D-M3).
     - The input is keyed on tracker mode, not house state, so zones still SLEEP-pinned under a HOME_* override also read raw.
     - A zone under a manual AWAY override still reads empty (carve-out).
   - **D1b.** After the sleep window ends, raw night occupancy counts as `has_people`, so SLEEP discharges via WAKING.
   - **Trip-wire.** It fires one **HIGH** stuck-signal NM (`kind=sleep_raw_hold`) when INFERRED SLEEP (not an override) is still held only by raw occupancy with census 0 more than `SLEEP_RAW_HOLD_NM_BOUND_S` (5400 s; 0 = off) after max(sleep-window end, SLEEP entry). That means the D1b discharge failed. An overnight raw hold inside the window is normal and never fires.
   - **Kill switch:** `PRESENCE_NOBODY_HOME_READS_RAW_IN_SLEEP` (rung 1).
   - **Labels:** nobody-home now sets `_veto_path = "nobody_home"` on the FIRING return only; the already-AWAY return keeps `none`.
1. **AWAY path α** — "ACTIVE-only" tracker veto (v4.7.14 origin). AWAY iff `NOT camera_input_degraded
   AND all_tracked_persons_away AND unidentified_count == 0 AND face_recognized_count == 0`
   (`presence.py:1227-1232`, gate comments `:1206-1226`, re-read 2026-10-24). It does NOT check `census_count` or zone/room
   occupancy (corrected 2026-10-16, see §10 #12). Gated on
   `face_recognized_count` to close the forgotten-phone inflation,
   const `CENSUS_FACE_RECOGNITION_WINDOW_SECONDS = 1800 s`, cross-check
   `camera_census._get_face_recognized_person_names` stale-face latch guard (~`camera_census.py:5893-5940`).
2. **AWAY path β** (v5.7.0 WS-A) — admits `LOST`-but-away trackers into the AWAY denominator,
   gated by indoor-occupancy guard (A2/A4), configurable `CONF_LOST_AWAY_GRACE_MIN` (A3) + sleep
   exemption + the FIX-2b indoor-clear tick debounce (`presence.py:1053-1072`,
   `CONF_LOST_AWAY_GRACE_MIN`, `CONF_LOST_AWAY_INDOOR_CLEAR_TICKS`,
   `CONF_LOST_AWAY_SLEEP_EXEMPT`).
3. **GUEST** — `guest_gate_armed = True` while home. (The old wording here, "`_guest_gate_armed()`
   pre-evaluates threshold / confidence / persistence", is stale since GUEST-CENSUS D2, 2026-08-16:
   Path A arms nothing, see §10 #30.) **GUEST-MODE-SPLIT-VISITORS-1 (v5.108.0, branch
   `feature/guest-mode-split`, deployed (in v5.108.1, live 2026-11-10); plan `docs/planning/PLANNING_guest_mode_split_2026_11.md`
   rev 5):** `guest_armed` is composed in ONE helper, `PresenceCoordinator._compose_guest_gate`
   (called at the HOME_* and GUEST branches of `_run_inference`):
   - rule OFF (`const.GUEST_NIGHT_STAY_RULE_ENABLED` False, rung 1): the 30-min guest-room gate
     (`_guest_room_gate_armed`), byte-identical to before (golden
     `quality/tests/fixtures/guest_split_golden_base.json`);
   - rule ON (default): HOME_* → the **stay latch** `_guest_stay_active` (masked by the Guest
     Detection switch); GUEST → the latch except at a house sleep hour (**night yield**, §7).
     The 30-min room gate and Path A are still evaluated but only feed `visitors_present` and
     `guest_reason`. A 30-min (or 5-hour) daytime visit no longer enters GUEST.
   - **Stay latch producer** `_refresh_guest_stay` (one writer; deterministic walk over the URA
     DB, so a restart reproduces it): for each of the last `GUEST_STAY_REPLAY_NIGHTS` (35) completed
     nights, the house sleep window from the engine (`sleep_start_hour` / `sleep_end_hour`, CM
     options, live 22 → 6; NOT the per-room sleep-protection hours) and per designated guest room
     the share of that window occupied (`occupancy_events` by room entry_id, via
     `Database._occupied_episodes_between`) minus resident time (`person_visits` by room name,
     ± `GUEST_KNOWN_STICKY_S`; an open visit, `exit_time` NULL, runs to the latest window end), in
     `Database.get_guest_room_night_fractions`. `had_evidence` is computed AFTER the resident cut. A
     night qualifies at ≥ `GUEST_NIGHT_MIN_FRACTION` (0.25).
     **Rev 5 entry (operator 2026-11-09: "sustained occupancy during the day and an overnight should
     suffice"):** the latch turns on at an ENTRY-QUALIFIED night: the same guest room also had
     ≥ `GUEST_STAY_DAY_MIN_FRACTION` (0.10) non-resident occupancy of its day window
     (`guest_day_window`: local N `GUEST_STAY_DAY_START_HOUR` (10):00 → the night start, ≥ 1 h), with
     ≥ `GUEST_STAY_ENTRY_NIGHTS` (1; 2 = second-night guard) qualifying nights among the last
     `GUEST_STAY_LOOKBACK_NIGHTS` (3). **Rev 6 exit:** off after min(`GUEST_STAY_EXIT_MAX_NIGHTS` (2, operator
     ruling 2026-11-09), n) straight non-qualifying nights, n = qualifying nights in the stay so far
     (starting from the entry night's lookback count), so a one-night visit ends after one empty night
     and any longer stay after two (`GUEST_STAY_EXIT_SCALES_WITH_STAY`, rung 1, True; False = the fixed
     3-night exit of rev 5). **Re-entry grace** (`GUEST_STAY_REENTRY_GRACE_DAYS`, 7, 0 = off; only with
     the scaled exit): for 7 days after a stay ends by empty nights, ONE qualifying night in any guest
     room re-enters, no day test (a guest away overnight who sleeps in the room again).
     **Exit day veto (operator 2026-11-10, v5.108.5, `AUDIT_guest_onset_thresholds_and_hvac_evidence_states_2026_11_10.md`
     §1.3-§1.5):** the empty-night exit does NOT fire while any guest room's non-resident day fraction is
     ≥ `GUEST_STAY_EXIT_DAY_VETO_FRACTION` (0.10, `const.py:554`, rung 1; > 1 = veto off) on a day
     window paired with a night inside the exit window (`_veto_room`, `presence.py:6279`, exit test at
     `:6334-6350`). It reuses the day fractions of the same span read (no new DB read, no new state),
     applies only with the scaled exit (False = rev 5 exactly), and a "Guest left" press still beats it
     (a stay only starts on a post-press night and n counts only post-press nights, so an exit window
     never reaches a pre-press day). October replay with the veto: GUEST 09-28..10-14 and 10-16..10-18
     (the nights away 10-13/10-14 end it; the night back 10-15 re-enters; days 10-16 (0.46) and 10-17
     (0.22) hold it, so 10-17 is no longer dropped; 19 of 21 stay days); 0 days in 10-19..11-08. Cost on
     the unlabelled pre-stay period: the 08-25 stay is held through daytime-occupied empty nights into
     09-12 (pinned in `test_guest_stay_producer.py::test_replay_fixture_day_list_day_veto`). Residual: a
     phantom DAYTIME guest-room hold (fan + MS600 radar, no fan-immune witness in GB1/GB2, §6 item 3)
     now also holds a stay. Bounds (v5.108.5 review A LOW-1 / B LOW-1): the D4 28-day page only PAGES, it
     releases nothing; what ends a veto-only hold (no qualifying night) is the replay window, since the walk
     starts False `GUEST_STAY_REPLAY_NIGHTS` (35) nights back, so the stay drops once its entry night leaves
     the span, about 33 nights after entry. A phantom needs only 0.10 x 12 h = 72 min of a guest-room day
     (GB1/GB2: MS600 radar-derived motion only, no fan-immune witness; GB2 had no BLE scanner until the ESP32
     proxy added 2026-11-21 (area guest_bedroom_2; correction 2026-12-17), so before that a resident's daytime use there was not subtracted either). The same roll-off also drops the `ended_on`
     anchor, so a grace re-entered stay that follows a long veto-held stay can lose its grace (and the
     latch) about 6 nights later with no new evidence (fails toward no GUEST; deterministic on restart).
     The veto reads ANY guest room, while entry pairs night and day in the SAME room (deliberate, review
     A LOW-2). **Grace reach (review A MEDIUM-1):** a vetoed exit fires later, so `ended_on` (the night that
     ended the stay) moves later and the 7-day re-entry grace reaches later nights; effective reach = the
     daytime hold length + 7 days. Replay: with `GUEST_STAY_ENTRY_NIGHTS` 2 the 08-26 stay is held to
     09-12 and night 09-16 re-enters by grace (`test_replay_fixture_day_list_entry_nights_2`; chain pinned
     by `test_day_veto_hold_then_exit_then_grace_reentry`). **GUEST exposure (review B LOW-3):** every extra
     GUEST day also keeps exterior-person NM severity at the GUEST row (MEDIUM, delivered nowhere) where
     HOME_DAY with no resident home is HIGH (and, §10 #36, HOME_DAY was ALWAYS HIGH in production: `persons_home` read 0) (perimeter approach / first_sighting), re-arms security
     ARMED_HOME each morning when auto-follow is on (default off), and pauses Bayesian learning and the
     dwell-anomaly evaluation; all pre-existing GUEST semantics. **Observability (review B LOW-2):** the
     walk publishes the veto holding the latch on the last walked night as `_guest_stay_day_veto`
     (`{room, night, day_fraction}`, highest day fraction wins; None otherwise; cleared by the press and
     by a failed first walk), on the house-state sensor as `guest_stay_day_veto_active` /
     `_room` / `_night` / `_fraction`, plus one INFO `Guest stay exit held by the day veto` per new hold.
     Without the veto the list was 09-28..10-14 and 10-16. Grace re-entries bypass `GUEST_STAY_ENTRY_NIGHTS`. A stay entered by
     grace keeps the original stay's end as the anchor and opens no new grace (review D: no phantom
     chain), so the window never extends past 7 days from the last normally-entered stay's end.
     **"Guest left" button** (`button.ura_presence_coordinator_guest_left`, unique id
     `universal_room_automation_guest_left`, Presence Coordinator device, CM entry):
     `PresenceCoordinator.async_guest_left` clears the latch, records the press time (RAM + HA Store
     `universal_room_automation.guest_left`, loaded by the walk), and runs one inference with trigger
     `guest_left_button`; that tick skips the S9 exit hold once, so GUEST → HOME_* happens now (unless the
     300 s GUEST minimum dwell rejects it; the latch is off, so the next ticks exit). The walk only lets a
     night that STARTS after the last press enter, so the old nights cannot re-latch (also after a
     restart) and a button exit opens no re-entry grace; pre-press nights count toward neither entry
     (q) nor the exit length (n). A failed Store read is retried on the next walk; a failed save is
     retried once. Prior art: no guest-clear action existed;
     the house-state override select (`select.py:225-331`) pins a state and is not reused.
     n is a walk-loop local, so a restart reproduces it.
     `GUEST_STAY_DAY_BEFORE_NIGHT` (True) False also accepts night N−1 with day N. Night and day
     windows go through ONE span read per room. Scheduled (never awaited) by
     `_maybe_schedule_guest_stay_refresh` from each tick once the last completed night changes, and
     once at setup; cancelled at teardown, and no walk is scheduled after teardown starts
     (`_guest_stay_torn_down`). `_discover_guest_rooms` clears the evaluated night, so a flagged or
     un-flagged guest room is walked on the next tick. DB error → the night is NOT stamped evaluated,
     retry after `GUEST_STAY_ERROR_RETRY_S` (900 s); the previous latch / since / basis are KEPT if a
     walk succeeded since boot (`_guest_stay_walked_ok`), else latch off with basis `{"error"}`.
     Clocks: occupancy rows are naive UTC; `person_visits` rows are naive PROCESS-local (§10 #32).
   - GUEST from HOME_* is now reached only by the latch, the manual override, or restart restore.
     The arrival day never shows GUEST (no night yet; parked; `visitors_present` covers it); GUEST
     starts the morning after the first night (replay: stay day 2).
4. **SLEEP** — census people present AND sleep hours (default 23 → 06, overridable in ctor
   `presence.py:1017-1025`).
5. **HOME_DAY / HOME_EVENING / HOME_NIGHT** — census people + time-of-day variants
   (`evening_start_hour=18`, `night_start_hour=21`, `presence.py:1019-1020`).
6. **ARRIVING** — new arrivals from AWAY (`presence.py:1012`).

**FRIGATE-FLEET-DARK gate** (`presence.py:1073-1085`, kwarg
`camera_input_degraded`): when the camera input fleet is dark (Frigate configured AND
status bad), path α SKIPS because the "0 unidentified" denominator becomes unreliable;
control falls through to path β / GUEST / SLEEP.

**AWAY observability (sleep-mask cycle D3, branch, deployed (in v5.108.1, live 2026-11-10)).** These are attributes on the house-state sensor:
- `last_away_branch`: `_veto_path` at the inference edge, or `override` for `override_adapter` / `boot_settle_override`; there is no `restore` source.
- `last_away_at`.
- `away_entries_today`: counted in `_dispatch_house_state_change` after the boot-settle and observation gates, next to the `house_state_log` write. The getter reads 0 on a new local day. At setup it is hydrated with a naive-UTC `start_of_local_day` bound, via `count_house_state_changes_since(..., state="away", exclude_same_previous=True)`.
- `guest_reason`: `guest_room:<room>` > `unidentified_persistent` > `override` > `none`.
  Since GUEST-MODE-SPLIT-VISITORS-1 (branch, deployed (in v5.108.1, live 2026-11-10)), with the stay rule on,
  `night_stay:<rooms>` leads when the stay latch is on in HOME_* / GUEST, and `guest_room:<room>`
  means "a visitor in a guest room", not GUEST (§10 #31). The same sensor publishes
  `guest_stay_active`, `guest_stay_since` (UTC, window end of the night that turned the latch on)
  and `guest_stay_basis` (last 3 nights: `night`, `room`, `fraction`, `day_fraction`, `qualifies`,
  `entry_qualified`; or `{"error"}`). Note `day_fraction` there is the day of the room with the highest
  NIGHT fraction; the exit day veto reads any guest room, so read `guest_stay_day_veto_*` (v5.108.5)
  to see whether the veto holds the latch.

`stale_counted_home` and `nobody_home_zone_input` are in `_unrecorded_attributes`. Since
HOUSE-STATE-SENSOR-ATTR-CHURN-1 (branch `fix/house-state-attr-unrecorded`, deployed (in v5.108.1, live 2026-11-10)) so are
`dwell_seconds`, `zones`, `signal_consensus`, `signal_consensus_band` and `signal_consensus_inputs`
(`sensor.py` `PresenceHouseStateSensor`). Live attributes are unchanged. For recorder history, use
`state_since` for dwell, and use `sensor.ura_presence_coordinator_signal_consensus_confidence` (value, `consensus_band`,
`signal_consensus_inputs`) for consensus.

**Veto-path verdict** (corrected 2026-10-18, §10 #16): the house-state sensor attribute
`veto_path` (`sensor.py:5661`) mirrors the engine's `_veto_path` (`presence.py:6518`), values
`none` / `active` / `lost_admitted` / `lost_admitted_immediate` (`none` also covers a
nobody-home AWAY today). The labels `alpha_starved` / `alpha_denies` / `beta_only` exist only in
the D5 `away_transition_blocked` memory-episode payload (`presence.py:6548-6561`).

**HouseState enum** (`house_state.py:56-67`): `AWAY, ARRIVING, HOME_DAY, HOME_EVENING,
HOME_NIGHT, SLEEP, WAKING, GUEST, VACATION`. `VALID_TRANSITIONS` at `house_state.py:71+`.

**Persistence** (`house_state.py:26-54`): `HOUSE_STATE_STORE_KEY`,
`HOUSE_STATE_RESTORE_MAX_STALE_S = 1800`, `HOUSE_STATE_HEARTBEAT_S = 300`,
`HOUSE_STATE_SAVE_DEBOUNCE_S = 1.0`, override survives restart = True.

---

## 3. BLE presence

**Producers (upstream HA integrations URA relies on):** Bermuda (scanner-fleet area sensor),
`private_ble_device` (IRK → device_tracker), and HA's `person.*` composite. URA does NOT run
BLE radios — it reads what Bermuda / private_ble_device publish.

**Arrival timing (2026-11-16):** the BLE-seen arrival is the `person.*` home edge, dispatched as `SIGNAL_PERSON_ARRIVING(source=geofence)` with no poll; the PersonCoordinator `source=ble` arrival is a room-resolved duplicate on the 30 s poll. See §1 'Arrival sources' and ledger item 43.

**`person_coordinator.py`** (`v5.103.50`, header `person_coordinator.py:3`) resolves per-person
room via a **three-tier scanner ladder** (`person_coordinator.py:10-14`):

1. **Tier 1 — direct area match** (dense scanner homes, zero config).
2. **Tier 2 — `CONF_SCANNER_AREAS` override** (sparse homes, lookup
   `person_coordinator.py:979`, derived attribute `person_coordinator.py:1646-1700`). A room
   with `CONF_SCANNER_AREAS` configured is "Tier 2 / borrowing"; a room that OWNS a scanner
   via area_id is "Tier 1"; otherwise Tier 0 (`person_coordinator.py:1650-1700`).
3. **Tier 3 — occupancy disambiguation** when multiple rooms share a scanner.

**Bermuda-area-sensor resolution** (HISTORICAL, superseded by BLE-PERSON-SENSOR-REGISTRY-RESOLVE-1 below; the
citation was also stale, the code sat at `:1753-1816` on develop c317a6c7): config → `private_ble_device` →
name-pattern → entity-registry fallback → WARN "No Bermuda area sensor found for %s (tried: config, private_ble,
patterns, registry)" every tick.

**Person Bermuda sensors by registry (BLE-PERSON-SENSOR-REGISTRY-RESOLVE-1, branch
`fix/ble-person-registry-resolve`, deployed (in v5.108.25, the live manifest 2026-11-15); plan `docs/planning/PLANNING_ble_person_sensor_registry_resolve.md`
rev 2, INV-BLE-REG):** `_bermuda_device_for_person` (`person_coordinator.py:1764`) resolves the person's Bermuda
DEVICE: route (a) the one `bermuda`-platform tracker in `person.*` `device_trackers`; route (b), only when (a) finds
none, the one `private_ble_device` tracker → its device's `('private_ble_device', X)` identifier → the one OTHER
device carrying X that owns a `bermuda` entity, by a full device-registry scan (the private_ble and Bermuda devices
share X and the identifier index holds one device per identifier, so `async_get_device` can return the wrong one).
Zero / two-plus candidates = unresolved. No cache: `_async_update_data` resolves once per person per tick and passes
the result to both readers (review A-L3 fix-up). `_bermuda_person_sensors` (`:1898`) types the
device's sensors by registry unique_id: area `<uid>`; distance = ONE enabled sensor per scanner MAC, the filtered
`<uid>_<mac>_range`, else `<uid>_<mac>_range_raw` (review A-L1 fix-up: the build counted both); never the
nearest `<uid>_range`. `_find_bermuda_area_sensor` (`:1927`): config override → registry area sensor → None.
`_calculate_confidence` (`:1975`) uses the same distance set and NEVER enables a disabled entity (the old auto-enable
is deleted). Fire check: `get_bermuda_resolve_stats` (`:1879`) → unrecorded attribute `bermuda_resolve` on the
Person Tracking Status diagnostic; one WARN "No Bermuda area sensor for %s (route=%s, reason=%s)" per (person,
reason) on the second consecutive miss. `aggregation.PersonLocationSensor._find_bermuda_sensors` (0 matches since
v3.6, setup WARN only) is deleted. Effect: Ezinne / Ziri / Jaya lose 12 foreign-phone distance sensors each; Oji
0.5 → 0.3 (all per-scanner inputs are ghosts since 2026-10-20); area sensors unchanged; no decision reads it
(`< 0.3` filter only). Scanner-name matching inside the confidence loop and `_get_area_scanners` is unchanged (registry-not-names residual
A-L4, carded as a REGISTRY-NOT-NAMES-1 child: each scanner MAC is a connection on 2-3 devices with differing areas, so
a MAC rule needs design).

**Fleet liveness gate** — `BLE_FLEET_LIVENESS_WINDOW_S = 90` (`person_coordinator.py:67`,
rung-1 module constant). If any tracked person had a Bermuda update within 90 s the fleet is
"provably live" and a `BLE=silent` stamp is admitted as matrix row 14
(`away_ble_silent_only`); otherwise `BLE=silent` degrades to indeterminate (row 16
`no_signal`). This is the backstop that prevents a dead scanner fleet from voting everyone
away.

**GPS assistive, BLE leads (PERSON-BLE-WINS-OVER-STALE-GPS-1, live as v5.103.90; plan `docs/planning/PLANNING_presence_gps_assistive.md` rev 3).** In the two
`person.state == "home"` arms of `_async_update_data` (Bermuda-sensor-but-no-room, and no Bermuda
sensor), a GPS-led HA `home` is overruled when ALL hold (`_ble_overrules_gps_home`):
- switch **BLE Leads Home/Away** on (`PresenceBleLeadsEnabledSwitch`, `_PresenceKillSwitchBase`, backing
  `PresenceCoordinator._ble_leads_enabled`, default ON; OFF = pre-change behaviour, byte-identical);
- fleet armed: Bermuda's Active Proxy Count (resolved by registry unique_id
  `BERMUDA_GLOBAL_ACTIVE_PROXY_COUNT`, never by name) has read ≥ the fleet floor F
  continuously for ≥ `BLE_LEADS_ARM_S` (360 s), measured from the later of process start and the last
  below-floor / unknown / unavailable reading (`const.py`, rung 1).
  **Fleet floor = fraction of the remembered fleet (branch `fix/ble-grace-fleet-fraction`, deployed (in v5.108.1, live 2026-11-10);
  plan `docs/planning/PLANNING_ble_rearm_and_fleet_fraction.md` rev 2 D2):** F =
  max(`BLE_LEADS_ABS_MIN_PROXIES` 3, ceil(`BLE_LEADS_FLEET_FRACTION` 0.5 × R)), R = the max of a ring of
  (local date, max Bermuda Total Proxy Count that day) over the last `BLE_LEADS_FLEET_MEMORY_DAYS` (7)
  local days (`person_coordinator._update_fleet_floor`, total resolved by unique_id
  `BERMUDA_GLOBAL_PROXY_COUNT`; non-numeric totals never touch the ring; date-pruned per tick, so slots
  from before an outage age out). The total shrinks with an outage, which is why R is remembered. The
  ring persists in Store `universal_room_automation.ble_fleet_memory` (delayed save 60 s, only when a
  slot changes), restored by `async_load_fleet_memory` in `__init__._async_start_person_coordinator`
  between construction and the first refresh. **Cold memory → legacy 30** (`BLE_LEADS_MIN_ACTIVE_PROXIES`):
  until the ring holds a slot from a completed prior local day AND the total entity resolves (first
  deploy, store missing / corrupt, total entity missing, only today's slot), so a restart mid-outage
  cannot arm on a shrunken same-day total. F is cached per tick in `_effective_floor`; the tick and the
  edge listener both compare against it. This house: R = 62 → F = 31 (D2.0: no active reading in
  [30, 31) in 7 days, so identical to 30 here). INFO log `BLE leads: fleet floor %d (...)` on change. `_fleet_healthy_since` starts None
  (boot latch). An `async_track_state_change_event` listener on the proxy sensor catches a ~60 s dip
  between 30 s ticks; the tick also re-reads the state. The listener registers on the first tick the
  entity resolves (late Bermuda load) and is released by `entry.async_on_unload` and by
  `async_teardown()` called in `async_unload_entry` just before the `person_coordinator` pop. Proxy
  entity missing → rule off (non-Bermuda installs unchanged);
- WiFi axis `MISSING` / `unavailable` (WiFi `home` is a witness; row 4 `not_home` is unchanged);
- every `bluetooth_le` tracker in the person's `device_trackers` reads exactly `not_home`, with ≥ 1 such
  tracker (`_own_ble_trackers_all_not_home`; unavailable / unknown / home on any one → no overrule).
The overrule runs the shared S3 away arm (`_apply_s3_away_arm`: ACTIVE + `away`, LOST-since stamps)
but arms `_person_was_away` only after the overrule has held ≥ 15 min (`_min_away_minutes`, the LOST
path's pre-arrival guard), so a short BLE dropout at home fires no pre-arrival; a return after a real
absence does (consequence replay §3.7) and stamps the existing row-14 reason
`away_ble_silent_only` at `BLE_SILENT_ONLY_AWAY_CONFIDENCE` (0.82). No new status / reason /
confidence; `tracker_sources.gps == "home"` shows GPS was overruled. Overruled persons are collected
in a local and assigned once per tick to `_gps_home_overruled` (a frozenset; kept on UpdateFailed), the
only state `effective_person_state` consults (§1 table). GPS still hastens away (GPS `away` rows
unchanged) and still holds home when BLE has no opinion or the fleet is unproven. Residuals (plan §9):
non-Bermuda installs get no rule; a partial outage keeping ≥ F proxies but blinding every scanner near
one resident can mark them away; the first 6 min after a restart / proxy drop keep today's behaviour; an
app user whose BLE stays `not_home` > 360 s after a restart reads away until re-heard (0 of 14 measured).

**Phone-left-behind** — `PersonPhoneLeftBehindSensor`
(`binary_sensor.py:2107-2340`, citations re-read 2026-11-13 on `feature/phone-left-behind-camera`), unique_id
`{DOMAIN}_person_{slug}_phone_left_behind`, resolved by `presence._phone_left_behind_on`
(`presence.py:5369`) and the `_run_inference` twin closure `_phone_trustworthy` (`presence.py:7214`).
When on, the person is excluded from the AWAY-veto denominator; the exclusion reason is prefixed
`phone_left_behind=on` (`presence.py:7330`). D9 room-occupancy carve-out:
`const.PHONE_LEFT_BEHIND_ROOM_CORROBORATION_ENABLED`.
**Camera leg = DISPLAY ONLY (PHONE-LEFT-BEHIND-CAMERA-LEG-1, operator ruling A 2026-11-13; branch
`feature/phone-left-behind-camera`, deployed (in v5.108.25, the live manifest 2026-11-15); plan `PLANNING_phone_left_behind_camera_leg.md` rev 2).**
`is_on` step 4 no longer reads any camera store: transit validator missing → None, else True (identical to
develop on every live tick, because the old leg read `TransitValidator.get_last_camera_sighting(<display
name>)`, a store that never held a name, §10 #38). The person's newest sighting from
`PresenceCoordinator.get_last_person_sighting(person.<slug>)` (key from
`person_coordinator.tracked_person_entity_id`, passed in by `async_setup_entry`) is published as attributes:
`camera_leg: display_only`, `last_camera_sighting_at` (ISO, recorded, static between sightings),
`last_sighting_source` / `_camera` / `_room` / `_census_veto`. No age attribute: HA writes a state row on any
attribute change and the four sensors are enabled live, so a moving age cost ~384 rows/day (review A-M1, removed
in the fix-up). The NextRoom `camera_last_seen` 4 h window is applied at attribute-read time (review B2). Exit and census-vetoed sightings are shown as they are. A misread face is a display error
only. Any future use of sightings in the verdict needs its own plan (manual §5.5(a) floor, true-positive
delay). The class attr `PHONE_LEFT_BEHIND_HOURS` and the attribute `phone_left_behind_hours` are gone.

**Per-person tracker axes (re-read 2026-10-18)** — `person_coordinator.py:200-240` builds
`{gps, wifi, ble}` from the HA `person.*` entity's `device_trackers` list in order, and the LAST
tracker of a source type wins. A second GPS device that never reads home (2026-10-18: an iPad
~100 m from `zone.home` centre with a 53 m radius) therefore overwrote the phone's GPS axis with
`away`. Removed from `person.oji_udezue` 2026-10-18 (operator). Keep each person to phone app GPS +
BLE IRK (`private_ble_device_*`); the `*_bermuda_tracker` is Bermuda's own tracker derived from the
same IRK (operator), so it duplicates the BLE axis harmlessly.
**Freshest-GPS-wins (PERSON-GPS-ANY-HOME-WINS-1, branch `fix/person-gps-freshest-wins`, NOT
deployed; plan `docs/planning/PLANNING_person_gps_freshest_wins.md`):** the GPS axis is the real
reading (`home` / away) of the GPS tracker with the newest `last_updated`; unknown/unavailable never
beats a real reading; ties and undated trackers keep list order. Same rule as HA's own `person`
entity (`person/__init__.py` `_update_state`). Any-home-wins was rejected (a left-at-home device
would hold a person home). Kill switch `PERSON_GPS_FRESHEST_WINS_ENABLED` (rung 1). Scope: in the
no-room / no-Bermuda branches location comes from `person.<x>.state`, not this axis; the axis sets
`tracker_sources`, `tracking_reason` and `confidence` (diagnostic). WiFi axis is still last-wins.

**Garage arrival `phone_gps` (GARAGE-ONE-STEP-TURN-ON-1, branch `garage-one-step`, v5.109.4, not yet deployed;
plan `PLANNING_garage_one_step_turn_on.md`):** the garage arrival producer (`arrival_approach.py`, F5 input) now takes
its phone set from `garage_derive.derive_person_inputs`: only `mobile_app` trackers whose config entry `os_name` is in
`GARAGE_PHONE_OS_NAMES` (iOS / Android; iPadOS and macOS are dropped), from the HA person's trackers or from mobile_app
entries whose `user_id` is the person's HA user, each kept while it has had a fix within `GARAGE_PHONE_STALE_D` (3 d,
sticky in the garage Store). `phone_gps` is the freshest real reading among them (the same `_gps_newer_or_equal` rule
as above; kill switch `GARAGE_PHONE_GPS_FRESHEST_ENABLED`), replacing home-first. A profile `phone_trackers` list
replaces the derived set (was additive). Scope: the garage producer only; HA's `person.*` and the person_coordinator
axes are unchanged. Garage door votes read `person.*` home edges and skip a `stale_source_arrival` edge (§10 #33).

**All three AWAY branches already need residents' phones/BLE gone** (2026-10-18 verify): nobody-home
via `census_count` (includes BLE ids), α via `all_tracked_persons_away`, β via the trusted-or-lost
denominator plus `census_count == 0`. A resident Bermuda resolved within 300 s but not this tick is
stamped STALE and was EXCLUDED from the denominator instead of counting as home. **Sleep-mask cycle D2 (branch, deployed (in v5.108.1, live 2026-11-10)):**
- `_tracking_active` now also admits STALE while `PRESENCE_STALE_RESIDENT_COUNTS_HOME` is True (rung 1). The hold lasts at most last fix + `CONF_PERSON_DECAY_TIMEOUT` + 30 s + 60 s.
- `phone_left_behind` precedence is unchanged.
- STALE persons counted home are listed in the unrecorded attribute `stale_counted_home`.
- STALE is not restored across a restart.
- Readers that shift toward "home": NM `persons_home` (CORRECTED 2026-11-13, §10 #36: that reader never reached presence and read 0 in production; step 1a replaces it with the residency count behind a switch that defaults to 0), HVAC Wait-for-Presence consensus (−0.4 term), the compliance consensus defer gate (`coordinator_diagnostics.py:667`, not in plan §3.2 but the same direction), the arriving re-arm bypass, and the episode labels. Measured (P4, `AUDIT_census_arc_and_away_holistic.md`):
real resident someone-home AWAYs ≈ 0.27–0.31/day on ordinary days; most "someone-home AWAYs" in
earlier probes were residents actually leaving while a room's 300 s hold tail was still on.

**Tracked persons config** — `CONF_TRACKED_PERSONS`, confidence distances
`CONF_PERSON_HIGH_CONFIDENCE_DISTANCE` / `CONF_PERSON_MEDIUM_CONFIDENCE_DISTANCE`, decay
`CONF_PERSON_DECAY_TIMEOUT` (defaults in `const.py`, imports
`person_coordinator.py:33-58`). Staleness: `TRACKING_STATUS_ACTIVE / STALE / LOST`,
`STALE_THRESHOLD_SECONDS`, `MAX_RECENT_PATH_LENGTH`.

**Scanner-areas config field** — `CONF_SCANNER_AREAS = "scanner_areas"` (`const.py:564`),
area-selector in config flow (`config_flow.py:2576`) and options flow
(`config_flow.py:12576`). Introduced v3.2.4 (`config_flow.py:14`).
**Own area ignored (branch `fix/scanner-areas-own-area`, deployed (in v5.108.1, live 2026-11-10), 2026-10-26):** HA's
`AreaSelectorConfig` has no exclude option (entity/device/multiple only), so both room flows strip
the room's own `CONF_AREA_ID` from the submitted list (`config_flow.strip_own_area`; the options
form default excludes it too), and `_build_scanner_room_map` drops it before deciding Tier-1 direct
status and the Tier-2 map. Before this, listing the own area (12 live rooms, cleaned 2026-10-26)
silently demoted the room off `_direct_ble_rooms`.

**What BLE can prove**: coarse ROOM, with scanner-area granularity, when the fleet is live.
**What BLE cannot prove**: identity-at-a-door, sub-room location, or presence vs
phone-left-behind (that is why the carve-outs exist). Face / camera is the identity oracle —
see `IDENTITY_FUSION_CAMERAS_MANUAL.md`.

---

## 4. Room sensors & occupancy

**Four CONF roles** (declared on each room entry):

- `CONF_MOTION_SENSORS` — motion-class (PIR + Hobeian ZV mmWave-motion, see §5).
- `CONF_PRESENCE_SENSORS` — true presence radar that holds a still person (ZK / ZX).
- `CONF_OCCUPANCY_SENSORS` — HA `device_class="occupancy"` fleet.
- `CONF_MMWAVE_SENSORS` — **its VALUE is `"presence_sensors"`** (`const.py:480`): it IS the
  presence-radar list above, under its code name. There is no separate `CONF_PRESENCE_SENSORS`
  constant. `sensor_capability.derive_capability` maps it to kind `mmwave`. (Corrected
  2026-10-11 — see §10 item 8.)

**Capability layer** — `domain_coordinators/sensor_capability.py` lifts the CONF-list wiring
to a `SensorCapability` ("what IS this hardware"), with `CAPABILITY_KIND_*`
(`sensor_capability.py:34-40`) and trust classes (`TRUST_CLASS_STRONG_EVIDENCE` etc). Pure
module (no HA imports). Operator declares ambiguous cases via `CONF_SENSOR_CAPABILITIES`.
**Role layer** — `sensor_role.py` answers role per QUERY (CANDIDATE_FOR_STUCK,
CORROBORATOR_FOR_ROOM, CREATOR_VS_EXTENDER). Current wired consumer:
`coordinator._detect_duty_cycle_stuck` (`sensor_role.py:17-18`).

**Zone tier (presence `ZonePresenceTracker`) — per-sensor rule (sleep-mask cycle Rev 3, branch `feature/house-state-sleep-mask-ble-memory`, deployed (in v5.108.1, live 2026-11-10); switch `const.ZONE_OCCUPANCY_PER_ENTITY_ENABLED`, rung 1, default True):**
- A zone room is occupied iff ANY registered Tier-1 sensor reads `on`. Unavailable, unknown and missing all count as off.
- **Substrate (D4a).** `OccupancySubstrate._kind_on_now(room, kind, map, *, event_entity, event_state)` is the ONE per-kind rule for seed and live. It ORs every entity mapped to (room, kind); the event entity's state comes from the payload and only siblings are read from `hass.states`. Single-sensor kinds are therefore byte-identical.
- **Tracker (D4b).** An off-edge for kind k pops only k. A `kind=None` False is still a full clear.
- **Discharges:**
  - an entity deleted from HA (payload `None`) counts as off;
  - a removed ROOM entry releases its kinds through `async_remove_entry` → lifecycle `"removed"` → the refresh's snapshot-room walk;
  - a refresh seeds into a scratch copy and swaps only after the subscribe succeeds (one retry, then coherent-old);
  - boot-settle release reconciles every tracker room to the substrate, writing differing slots only.
- **Switch False:** byte-identical to `dad3bf6e7`, including the D-H1 night live-sensor limb and the WAKING forcing line, which run only while it is False.
- **Read rule:** the switch is read as the `const` module attribute only, in `presence.py`, `occupancy_substrate.py` and `__init__.py` (lint-enforced). Tests flip it with the `per_entity_off` fixture or `--per-entity-off`.
- The zone tier still ignores room-tier stuck exclusions and D2 demotion (STEP-EXCLUDE-4, PICK R3-2). A stuck or phantom sensor in any room holds its zone while it reads `on`. The camera input stream health client `camera_stream_dead` is the exception since S2 (branch `feature/camera-input-stream-health-s2`, deployed (in v5.108.25, the live manifest 2026-11-15)): the substrate's `_kind_on_now` and the switch-off live path read `camera_stream_health.input_stream_view`, and the room tick's discharge (`recheck_entities`) re-reads a flipped input. A dead-stream input is UNKNOWN at the zone tier (operator ruling 2026-11-14): it cannot create or end the zone's occupancy; the level holds until a live input of the room goes `on -> off`, the camera streams again, or `CAMERA_INPUT_STREAM_DEAD_HOLD_MAX_S` (900 s) passes; an input that goes `unavailable` together with its camera is held from t0 too (see the S2 header entry).

**Combination into `STATE_OCCUPIED`** — `coordinator._async_update_data` evaluates
`motion_detected`, `occupancy_detected`, `presence_detected`, applies mmwave-sole gate
(§4.1), debounce (§4.2), fan-transition CREATION gate (§4.3), chatter / stuck exclusions
(§4.4). Final write: `coordinator.py:3613+`.

### 4.1 mmwave-sole handling

A tick that is **presence-only** (mmwave fired, PIR did not, occupancy did not) sets
`mmwave_sole_here = True`; `any_sensor_active` is zeroed under that condition on CREATION
(`coordinator.py:3586-3594`). Backed by the fan-transition gate (§4.3) and D2 sustain
demotion.

### 4.2 Debounce

Per-room `_occupancy_debounce_seconds` (`coordinator.py:~2150`); `_occupancy_first_detected`
timestamp carries the pending edge. The fan-transition gate explicitly must NOT reset this
on suppression (HIGH-B1 fix, `coordinator.py:3628-3634`).

### 4.3 Chatter detection — physics-based quarantine

`domain_coordinators/chatter_detector.py:1-30`. Per-entity sub-T_floor burst detector:
`>= CHATTER_BURST_K` transitions below the sensor family's floor within
`CHATTER_OBSERVATION_WINDOW_S` → quarantined via `SensorExclusionSet`. Auto-release after
`CHATTER_RELEASE_QUIET_S` of zero transitions. Owned by
`coordinator._chatter_detector` (`coordinator.py:696`), listeners registered
`coordinator.py:1708-1709`.
**Mode owner (S3a, CHATTER-MODE-SELECT-NOT-WIRED-1, built 2026-11-15 on `feature/stuck-sensor-s1-s3`, NOT deployed;
plan `PLANNING_stuck_sensor_truth.md` rev 2):** `select.ura_chatter_mode` lives on the INTEGRATION entry and writes its
options. Until this build the room resolver `_chatter_mode` read `nm_cycle_a_knob`, i.e. the CM entry only, so the
select never reached the rooms: live the integration held `act`, the CM entry had no key, rooms ran the default
`shadow`, and chatter had never acted (every chatter NM read "WOULD quarantine (shadow)"). Now one resolver
`domain_coordinators/_nm_cycle_a.chatter_mode_option(hass)` returns the integration option, else the CM option (the
pre-D7 migrate target in `__init__.py`), else `DEFAULT_CHATTER_MODE`; an invalid value is skipped. The room resolver and
the select's `current_option` both read it (INV-S3a: rooms run what the select shows; the module kill const
`CHATTER_QUARANTINE_ENABLED` False still forces `off`). Cache flushed by the select write, at the top of the
integration branch of `_async_update_listener`, and by `invalidate_knob_cache()` (CM updates); a failed lookup is not
cached. `chatter_mode` joined `INTEGRATION_OPTIONS_RELOAD_SUPPRESS_KEYS`, so flipping the select no longer reloads the
parent entry. Operator decision: act (Q-A option A). Live effect at deploy: chattering inputs (Garage A/B ratgdo, the
Master Bathroom InvisOutlet, the media MS600 bit) are excluded from room fusion while they chatter.

### 4.3b P22 continuous-on stuck rule (Fix #9) — off-pulse tolerance (S1)

**Built 2026-11-15 on `feature/stuck-sensor-s1-s3`, NOT deployed; plan `PLANNING_stuck_sensor_truth.md` rev 2 S1 (operator
D-OP1 "a short off-pulse shouldn't restart the 4-hour stuck clock").** The room tick's run bookkeeping is
`coordinator._p22_stamp_tick` (called where the old inline Fix #9 loop was, before `reset_tick`); the exclusion set is
still `_p22_stuck_sensor_set` (run start + `_stuck_sensor_hours`, MED-1 boot guards unchanged), promoted under
`p22_continuous`.
- **Knobs (rung 1):** `const.STUCK_P22_HOURS` 4.0 (was the literal in `__init__`); `const.STUCK_P22_OFF_GAP_TOLERANCE_S`
  10 s (0 = the old rule for every input).
- **Class gate:** `_p22_off_gap_tolerance_s` = the tolerance iff `sensor_capability.is_p22_motion_class(cap, family)`:
  capability from the room config / `CONF_SENSOR_CAPABILITIES` override (`derive_capability`), device family from the
  registry (`fan_veto.resolve_sensor_family`), never the entity name. Motion class = NOT a still holder AND family in
  `P22_MOTION_CLASS_FAMILIES` (ZG-204ZV, PIR). NEW pure `sensor_capability.is_still_holder` (override decides both ways;
  else kind mmwave / bed / camera_presence / ble_presence, or a radar family incl. the MS600 bit after S3b). It is NOT
  `is_fan_immune_witness` (that is True for bed / camera / BLE, SENSOR_FLEET_CLASSES rule 3). Still holders and unknown
  families (ESPHome LD2410 boards, §10 #9) get tolerance 0.
- **Tolerance 0:** byte-identical to before (run stamped at the tick `now`, any observed not-on pops it).
- **Tolerance > 0 (motion class):** a new run starts at the `on` state's `last_changed`; a not-on stretch is ONE
  stretch whatever its mix of off / unavailable / unknown / missing, measured from the moment the input stopped reading
  `on` (fix pass 2026-11-15, reviews A-1 / B-2 and the step-0 replay's 14:20:04-14:20:17 unavailable 6.1 s + unknown
  6.6 s case, which the first build read as 6.6 s). `_p22_off_since` is set only when the previous observation was `on`
  (or none), or when an `off` is read again as `off` with a new `last_changed` (an unseen state, possibly an `on`, sat
  between: plan `two_polls`, so two ticks inside two different short offs never add up); a dead state read twice with a
  new `last_changed` stays one stretch. `_p22_off_state` holds the last not-on (state, `last_changed`). Known residual:
  off → unavailable that no tick saw → off reads exactly like `two_polls` and is measured from the second off (nothing
  observed the dead stretch; pinned by `test_p22_off_unseen_dead_off_is_the_two_polls_residual`). A missing state counts
  from the first tick that saw it missing. The stretch pops the run once it has lasted ≥ the tolerance; an `on` after an open off keeps the run iff `on.last_changed − off` < tolerance,
  else restarts it at `on.last_changed`; an `on` whose `last_changed` moved since the last on-tick had an off no tick saw,
  bounded by `on.last_changed − last on-tick` (same rule). RAM only (`_p22_off_since`, `_p22_off_state`,
  `_p22_last_on_tick`, `_p22_on_lc`); the knob must stay below the ZV still-person drop time (~30 s, review B-3);
  a restart with the input off pops on the first tick (as before); a restored run with the input on is kept.
- **Reach:** room `STATE_OCCUPIED` and its consumers (lights, `hvac_occupied` / HVAC zone rollup / retreat / D6 / sweep,
  trigger-source attribution, `_last_motion_bit_time` P24 freshness and the recheck mid-flight motion cancel, the
  radar-sole ring, the D2 witness, `_is_live_end`), the stuck NM (one per (room, sensor, day); `on_hours` counts across
  blips), `automation_health.stuck_sensors` and the stuck watchdog, and the crossing ledger anchor (P3-D8 reads the
  exclusion set). The zone tier, nobody-home, path β, census and house state still read the substrate raw
  (STEP-EXCLUDE-4). Step-0 7-day replay: GO (`docs/planning/AUDIT_stuck_s1_step0_replay_2026_11_15.md`; only the guest
  bedroom ZVs and patio right ever hold a run ≥ 4 h, no BLE-confirmed person overlap). The per-input capability lookup
  is not cached (review A-2, deferred: a registry miss at boot returns `unknown` uncached on purpose, so a cache would
  need the same miss rule plus an options-change flush; the lookup is cheap).
- **Bed exemption + 12 h cap (BED-SENSOR-P22-STILL-HOLDER-1, built 2026-12-19 on `fix/bed-sensor-p22-still-holder`, NOT
  deployed; plan `docs/planning/PLANNING_bed_sensor_p22_still_holder.md`, operator "Just the bed sensor. Narrow is good.
  Make it can't be stuck on forever though", cap "12 hours", grace "Yes").** P22 is no longer class-blind for bed-class
  inputs only. Bed-class = `sensor_capability.is_p22_bed_class`: a `kind: bed` override decides; else registry device
  family `bed_pressure` (`FAMILY_BY_MODEL_ID["BedPresenceMk1"]`, ElevatedSensors, model_id None) AND registry device class
  `occupancy` (`entry.device_class or original_device_class`; keeps the device's connectivity `_status` sensor out).
  Resolved in `coordinator._p22_bed_class` (override first, no entity-id test; a registry miss / error = unresolved =
  not bed-class this tick, its clock kept). Rules in `_p22_stuck_sensor_set` -> `_p22_apply_bed_rule`, per bed, run start =
  the earlier of the NEW cap clock `_p22_bed_cap_since` and the P22 run clock:
  - **Cap clock:** set on a tick reading exactly `on`, popped ONLY by a tick reading exactly `off`; unavailable /
    unknown / missing / restarts never reset it (`_p22_bed_cap_stamp`, called at the end of `_p22_stamp_tick`).
    Persisted in the per-room stuck Store (`bed_cap_since`: snapshot, payload, restore).
  - **Cap (`const.STUCK_P22_BED_MAX_HOURS` 12.0, rung 1):** start age >= 12 h, reading `on`, seen live-on since boot,
    boot settled -> IN the P22 set in every house state, HIGH stuck-signal page `kind=p22_bed_cap` (one per (room, bed)
    per day; anomaly row via `fire_stuck_signal`).
  - **Window (exempt, below the cap):** house state read once through `_house_state_value()` is in
    `CROSSING_VISION_ANCHOR_P22_HOLD_STATES` (sleep / waking / home_night), or the tick is within
    `_stuck_sensor_hours` (4 h) of `_p22_hold_last_seen` (D2b grace: the last P22 tick that read a hold state; written only
    on hold ticks, only in a room with a bed-class input; persisted as `hold_last_seen`, dirty gate floored to
    `STUCK_P22_HOLD_STAMP_PERSIST_QUANTUM_S` 300 s; missing / unparsable / future = no grace). None / `unknown` is NOT a
    hold state (trust path, fails closed; unlike the anchor's None-holds rule).
  - **Outside the window:** IN the set iff start age >= `_stuck_sensor_hours` with the same live / boot guards, so an
    unavailable / restart reset of the run clock cannot add another 4 h.
  - **Kill switch:** cap <= `self._stuck_sensor_hours` (incl. 0) -> the plain P22 answer, no grace, no cap additions.
  Every non-bed input (radars included: a still holder is not bed-class) is identical to develop. An exempt bed falls
  through to the duty-cycle loop; Master Bedroom has no corroborator, so it is labelled at most (`dutycycle`), never
  promoted. Display (review MED-2): `AutomationHealthSensor` state `stuck_sensor` and `stuck_sensors` /
  `stuck_sensor_count` now read the producer's stored per-tick set `_p22_last_tick_set` (assigned at the call site)
  instead of re-deriving from `_sensor_on_since` (the re-derivation used `>` and no boot guards); `on_since` is the
  earlier of the run clock and the cap clock; new unrecorded attribute `p22_bed_exempt` [{entity_id, on_since}]. Tests
  `quality/tests/test_bed_sensor_p22_still_holder.py` (each site mutation-drilled RED).

### 4.4 Duty-cycle stuck

`coordinator._detect_duty_cycle_stuck` uses the role resolver (
`sensor_role.CANDIDATE_FOR_STUCK`). Sleep-family rooms are exempt
(`coordinator.py:1812-1817`, referenced from the D2 veto doc at `coordinator.py:2191-2197`).

### 4.5 Override switches and room-switch resolver

- `switch.<room>_automation` — master automation enable.
- `switch.<room>_manual_mode` — v3.20.0 ManualMode: ON disables ALL room automation.
- **Paused rooms (ROOM-OVERRIDE-SWITCH-FORGOTTEN-1, built 2026-10-19 on `fix/paused-room-lights-fans`, deployed (in v5.108.1, live 2026-11-10)):** the Automation switch (and Manual Mode ON, which counts as paused — `coordinator._is_automation_enabled`) now also gate the HVAC zone vacancy sweep (lights, night lights, fans), HVAC comfort fans (`FanController.update`, level release of tracking, no write), HVAC sleep-onset fan ON, pre-arrival fans ON and OFF, and the fan-recheck arm (veto `room_paused` in `_evaluate_eligibility` + `_still_armed_eligible`). One predicate: `const.room_automation_paused(room_coord)` (no coordinator / no method / exception → not paused; missing switch → enabled; a switch reading `unavailable` / `unknown` → PAUSED, the room tier's pre-existing semantics, `coordinator.py:3179`). The room-tier `_delayed_exit_verify` retry re-reads the switch after its 3 s delay (`skipped_paused`). NOT gated: the recheck restore discharge, the smoke/CO safety stop, `turn_off_all_managed`; covers, AI / house-state rules and humidity venting are unchanged by ruling (operator 2026-10-18: "Blinds down, house state, venting are fine"). Fans URA lit before the pause stay on until unpause, and on unpause are adopted under a manual-ON hold (up to one hold, review B-L2); the zone sweep does not catch up after an unpause (plan §5). Occupancy consequences: see §6 item 3 (D2 backstop, and the lost recheck VACATED release).
- `switch.<room>_cover_automation`, `switch.<room>_ai_automation`,
  `switch.<room>_override_occupied`, `switch.<room>_override_vacant`,
  `switch.<room>_auto_recovery` (consumed by `actuator_reconciler.py:1199`).

**Room-switch resolver** — `coordinator._resolve_room_switch_entity_id`
(`coordinator.py:3028-3074`), the **ROOM-SWITCH-LOOKUP-BY-NAME-1 fix (2026-10-10)**: resolves
by entity-registry `unique_id = "{entry_id}_{suffix}"`, falls back to the name-built slug
only when registry misses; caches the resolution; WARNs once per `(entry, suffix)` on second
consecutive miss. This replaces the old built-name-only lookup that fell silently open on
HA's double-prefix slug for new rooms (see §9 corrections).
**2026-11-19 (`feature/room-occupied-registry`, NOT deployed — ROOM-OCCUPIED-ENTITY-REGISTRY-RESOLVE-1 rev 3):** the
name-built fallback of this resolver (and of `switch._room_switch_entity_id` and the fan_veto fused-camera read) is
KEPT but now counted and DEBUG-logged (`room_entities.room_entity_name_fallback_reads`); its deletion waits on that
counter reading 0 live (operator rule "only proven code should supersede correct code"). New shared resolver
`room_entities.py` (registry unique_id `{entry_id}_{key}`, no slug fallback, misses counted) now serves the HVAC fan
guard, the memory baseline writer, the memory live sample and NM humidity conditioning.

---

### 4.6 BLE chain hold and the absence grace

BLE extends a room's occupancy but never creates it (BLE-WARM-CREATE-1): the BLE block in
`coordinator._async_update_data` (`# === v3.8.8: BLE/Bermuda extends room occupancy ===`) admits a
BLE-reported person only while the chain is unbroken (`_last_occupied_state`, previous tick) and
`BLE_CHAIN_HOLD_ENABLED`. `_ble_only_hold_since` marks a hold sustained by BLE alone (seeded on the
first BLE-only admit, cleared on any body fire, camera admit, D2 demotion, true vacancy, Override
Vacant, skip-first vacant sync, fan-recheck release); the per-room hold cap
(`_ble_hold_cap_exceeded`, bathroom/closet default on, 2 h) measures from it and owns the cap NM.

**Absence grace (BLE-LOCATION-QUALITY-1 D1, branch `fix/ble-grace-fleet-fraction`, deployed (in v5.108.1, live 2026-11-10);
plan `docs/planning/PLANNING_ble_rearm_and_fleet_fraction.md` rev 2):** when no body signal fired, the
failsafe has not latched and `get_persons_in_room` is empty, `_ble_absence_grace_applies` keeps the room
occupied (source `"ble"`, `ble_persons` `[]`, diagnostic key `ble_absence_grace: True`, absent on every
other tick) iff the chain is unbroken, `_ble_only_hold_since` is set, the cap is not exceeded (no NM from
this branch), and either an open grace (`_ble_absent_since`) is younger than `BLE_ABSENCE_GRACE_S` (90 s,
rung 1, 0 = off) or no grace has been spent in this episode (`_ble_grace_used`). ONE grace per BLE-only
episode: a present read closes an open grace but does not reset `_ble_grace_used`; the second absent
stretch in the same episode exits. Both fields are cleared together with `_ble_only_hold_since` at all
seven episode-end sites. It never touches the anchor, `_became_occupied_time` or `_last_motion_time`, so
the exit row (written up to 90 s later on a real BLE-only exit) keeps its `duration` meaning; a blip
shorter than the window writes no exit/entry pair. Not persisted. Measured (D1.0, 7 days): 36 BLE-held
exits, 84 % of short returns ≤ 81 s; replay: 2 of 36 held ≥ 30 min (both person read in-room every
tick). The K-tick re-arm (rescues 10-29 06:34) is parked (plan §7).

## 5. Sensor fleet classes (summary — canonical doc is SENSOR_FLEET_CLASSES.md)

**Bed sensor family (BED-SENSOR-P22-STILL-HOLDER-1, 2026-12-19, not deployed):** the ElevatedSensors bed device
(registry `model` `BedPresenceMk1`, model_id None; the house's only bed sensor, Master Bedroom `occupancy_sensors`)
resolves family `bed_pressure` (`sensor_capability.BED_SENSOR_FAMILIES`), a still holder; not a radar family, so no
fan / recheck effect. See §4.3b for its P22 exemption and cap.

The three Hobeian families (`docs/architecture/SENSOR_FLEET_CLASSES.md`):

| Model | What it is | Holds still person? | URA role | Count |
|---|---|---|---|---|
| ZG-204ZV | mmWave motion-class (PIR-like) | **No** | `motion_sensors` | 22 |
| ZG-204ZK | 24 GHz presence radar | Yes | `presence_sensors` | 5 |
| ZG-204ZX | 24 GHz presence + T&H | Yes | `presence_sensors` | 3 |

**Rules in effect** (SENSOR_FLEET_CLASSES.md §Rules):

- ZV is motion, never presence; do not "fix" a ZV out of `motion_sensors` because its name
  says `presence`/`mmwave` — the name is Z2M's, not its class.
- Four ZV devices carry a dead bare `_presence` entity (Z2M rename leftover); URA uses the
  live `_presence_2`.
- Capability keyed by TRUE class (`sensor_capability.py`), not by entity name.
- **Retired by fan-noise Rev 2 C2 (branch, deployed (in v5.108.25, the live manifest 2026-11-15)):** `fan_veto.MMWAVE_NAME_PATTERN`
  (`fan_veto.py`) is kept but has no live reader. `coordinator._d2_motion_sensors_present`
  and `fan_veto._has_recent_motion` now keep a motion sensor iff
  `fan_veto.is_fan_immune_motion_witness` = `sensor_capability.is_fan_immune_witness`
  (capability kind ∈ motion/pir/pir_split/bed/camera_presence/ble_presence, override-aware)
  AND its device family (`fan_veto.resolve_sensor_family`: entity → device `model_id`, fallback
  `model` → `sensor_capability.FAMILY_BY_MODEL_ID`, cached per boot on `hass.data`) is not a
  radar family. ZV rooms now reach D2. HISTORICAL (before Rev 2): the regex excluded every
  ZV (`…_presence`) so D2 was unreachable in ZV-only rooms.

---

## 6. Fan-noise mechanisms (and their measured efficacy 2026-10-11)

Three complementary mechanisms exist; **each covers a different direction**:

1. **Fan-transition CREATION gate** — `coordinator.py:3601-3745`, const
   `FAN_TRANSITION_SUSPECT_WINDOW_S` — **RETIRED to 0.0 by Rev 2 C5** (was 5.0 s; code kept,
   `_fan_transition_suppressed_count` frozen). Suppresses NEW occupancy
   creation when a mmwave-sole rising edge coincides with a fan transition inside the
   window. Does not extend existing holds; sustain never interrupted (predicate (c)); kill
   switch = 0.0.
2. **D2 sustain demotion** — mmwave-fan demotion gate on sustain path, requires a REAL PIR
   motion sensor by `_d2_motion_sensors_present` (`coordinator.py:2159-2188`). Fail-closed
   when no fan-immune witness is present. (CORRECTED 2026-10-12: an earlier line here said
   "7/10 fan rooms, ZV-only means D2 is UNREACHABLE". That is WRONG on current code. A ZV
   resolves to family `zigbee_zv`, which is not in `RADAR_SENSOR_FAMILIES`
   (`sensor_capability.py:408`), so `is_fan_immune_motion_witness` keeps it, and ZV rooms
   reach D2. See the Rev 2 note above. Only rooms whose motion sensors are all radar
   (e.g. Media, MS600 only) fail closed.) Sleep/Waking/Home-Night exempt (`coordinator.py:2190-2210`).
   **D2-PIR-STAMP-FOLLOWS-FAN-IMMUNE-WITNESS-1 (2026-10-12):** the PIR staleness leg (e)
   stamp `self._last_pir_motion_time` and the flap-latch `pir_motion` clear reason are
   both now gated by `_fan_immune_motion_witness_on(motion_sensors)` (reuses
   `fan_veto.is_fan_immune_motion_witness`) — a radar-derived motion bit filed under
   `CONF_MOTION_SENSORS` (e.g. meross_lan MS600 `..._presence_motion` on GB1/GB2/Media)
   can be faked by a fan, so stamping on it kept `pir_stale` False forever and the latch
   oscillated. Classifier is capability + device-model; on exception -> no stamp / no clear.
   The helper iterates `_fusion_filter_active(motion_sensors)`, the same stuck/chatter-filtered
   list `motion_detected` uses (Review A HIGH fix-up), so an excluded-but-on PIR is not a witness.
   **Scope fence:** the P24 max-occupancy FAILSAFE freshness gate (~4705) does NOT read the
   witness-only stamp. It reads `_last_motion_bit_time`, which keeps the pre-change semantics
   (refreshed on any `motion_detected` tick). Moving the failsafe onto the witness stamp would
   force-vacate a sleeping guest in GB1/GB2 after the failsafe duration, held only by the MS600.
   That is a separate policy decision, not part of this card (Review B MEDIUM). Sites: `coordinator.py` PIR stamp branch (~3948) +
   `_evaluate_mmwave_demoted_latch` `pir_motion` reason (~2951). The pre-fix behaviour was
   the sole-reason the ZV-only fail-closed from `_d2_motion_sensors_present` was not the
   only D2 blocker in rooms with both a ZV AND a radar-derived motion bit.
3. **Fan pause-recheck** — `domain_coordinators/presence_fan_recheck.py:1-60+`. Pauses the
   fan, re-reads mmwave with airflow stopped, drops occupancy if empty. Routes ALL writes
   through `hvac_fans.FanController._set_fan_state`. Config: `CONF_FAN_RECHECK_*` family.
   **Rev 2:** a VACATED verdict calls `restore_after_recheck(..., leave_off=True)` — every
   restore discharge runs but no ON is written (a live manual-ON hold still restores ON);
   eligibility vetoes `manual_on_hold_live` and `fan_quarantined` (ActuatorReconciler flap
   quarantine); window = CM window × room-type factor × dominant presence-sensor family factor
   (`SENSOR_FAMILY_RECHECK_FACTOR`, kill switch `fan_recheck_family_scaling_enabled`);
   cooldown default 900 s; PAUSED/COOLDOWN rehydrate read the live effective window / knob.
   **Room-type scope (JAYA-FAN-STILL-PHANTOM-1, 2026-10-18):** bedroom + media_room
   (`HIGH_STILL_RISK_ROOM_TYPES`) are refused ONLY across `FAN_TRUST_STATES`
   {home_night, sleep, waking}, veto `sleep_state` (`_evaluate_eligibility` and the
   arm-delay twin `_still_armed_eligible`). The old all-day `high_still_risk` veto
   (Tier-1 L2 path + Tier-0/2 path) was deleted; by day these rooms run the same
   L1/L2/L3/sensors-only ladder as any room. Media is in the sleep scope for still-sleeper
   protection, not the v4.7.13 HVAC keep-on contract (bedroom-only in `hvac_fans`).
   The room-type window factor (bedroom/media x2) is unchanged.
   **L1 includes scanner-area rooms (same date):** the `ble_l1` veto and mid-flight L1 cancel
   use `_l1_persons`: persons in this room OR in any URA room whose area_id is in this
   room's `CONF_SCANNER_AREAS` (Jaya Bedroom borrows `jaya_bathroom`; her phone resolves
   to the Jaya Bathroom room and adjacency is one-directional, so L2 never saw it).
   This recheck L1 (scanner-area inclusive) DELIBERATELY differs from room-level
   `ble_persons` (exact resolved-location match) — do not "align" them. A bedroom/media
   room ARMED or PAUSED when the house enters home_night/sleep/waking is cancelled as
   OCCUPIED_CONFIRMED (fan restored ON, reason `sleep_state`; review B-1).
   **Paused rooms (branch `fix/paused-room-lights-fans`, deployed (in v5.108.1, live 2026-11-10)):** a room whose
   Automation switch is off (or Manual Mode on) is vetoed `room_paused` right after
   `fan_control_off`, and an ARMED room disarms in `_still_armed_eligible`. A recheck already
   PAUSED is not cut short — its restore is a discharge and still runs. **D2 backstop
   (operator-accepted 2026-10-19):** `is_recheck_eligible` reads the same ladder, so a paused
   room is recheck-ineligible and the D2 defer (`coordinator.py` FAN-RECHECK-D2-DEADLOCK-1
   block) no longer defers; a paused radar-sole room with a running fan can be demoted to vacant
   by D2 (same as Fan-Mode-Off rooms), which feeds `hvac_occupied`. Pinned by
   `test_mmwave_fan_demotion.py::test_paused_room_d2_backstop_not_deferred`.
   **Second consequence (review B-M1, operator-accepted by the same ruling):** a paused room loses the fan recheck's VACATED release (the `room_paused` veto means no probe), so in a paused room without a fan-immune witness (Media, Guest Bedroom 1, Guest Bedroom 2 today: MS600 radar-derived motion bits only, D2 fails closed) a running fan can hold the room, and so its zone, occupied until the 4 h stuck-sensor rule or the P24 max-occupancy failsafe fires. This is the opposite direction to the D2 backstop (it holds rather than retreats). Accepted consequence of the operator ruling that a probe must not turn a person's fan off (review B-M1, 2026-10-19).
4. **Comfort-fan house-AWAY veto** — `fan_veto.py:1-80+`. ONE predicate consumed by all
   three comfort-fan actuation sites (room-tier `automation.py::handle_temperature_based_fan_control`,
   HVAC `hvac_fans.HvacFanController.update`, reconciler `actuator_reconciler._resolve_fan`).
   Mmwave EXCLUDED from "trusted presence" in AWAY/VACATION. Kill switch
   `CONF_COMFORT_FAN_AWAY_VETO_ENABLED`.

**Measured efficacy 2026-10-11 (operator probe, scratchpad; use as "measured 2026-10-11"
with the caveat that these come from the ~7-day recorder window 2026-10-04→10-11 plus URA DB episodes since v5.84.1):**

- Fan recheck: **27 of 28 releases were undone by a fan restore loop** (restore-on-vacate
  re-arms the fan, mmwave re-asserts, occupancy reinstates). The recheck mechanism is
  essentially cancelling itself today.
- Fan-transition CREATION gate: **23 of 27 fires came from dead fan entities** (stale
  `_fan_last_transition` on fans that no longer exist / are unavailable). The gate is firing
  on noise.
- D2 sustain demotion: **unreachable in 7 of 10 fan rooms** because those rooms have no
  real PIR (ZV-only). `_d2_motion_sensors_present` fail-closes and refuses to demote.
  (SUPERSEDED, corrected 2026-10-12: since the Rev 2 capability/family classifier, a ZV counts
  as a fan-immune witness and ZV rooms reach D2. Only rooms whose motion sensors are all radar
  still fail closed.)
- Study A fan room: approximately **26 hours/week of false holds** attributable to fan
  interference while the room was empty.
- Jaya room (ESPHome LD2410): **68 % of the time, "presence" fires with the room empty and
  the fan on**; the ZV / ESPHome window carries 28-30 of those stamps per band.

These are the current numbers that argue the three mechanisms converge on blind spots and
need redesign at the SENSOR-CLASS level (operator roadmap: fuse by capability class, not by
entity-name regex).

---

## 7. House state transitions — guest / sleep / arriving

- **Guest latch** (v5.16.0 fix; corrected 2026-11-07, see §10 #29). There is NO GUEST → SLEEP
  edge: `VALID_TRANSITIONS[GUEST]` = {HOME_DAY, HOME_EVENING, HOME_NIGHT, AWAY}
  (`house_state.py:116-121`) and `can_transition` rejects targets outside the table
  (`house_state.py:219-221`). What v5.16.0 fixed is the EXIT: the GUEST-exit check runs before the
  sleep-hours branch (`presence.py:1399-1401`), so a guest whose gate has cleared goes
  GUEST → HOME_NIGHT, then SLEEP on a later tick (`README_v5.16.0.md:12-14`). While the guest
  gate stays armed, the sleep branch's SLEEP proposal (`presence.py:1404-1408`) is rejected every
  tick and the house holds GUEST all night. Consumers keyed on SLEEP do not fire on such nights.
  The garage lockout handles it itself (operator Q-G1 option (a), 2026-11-07; branch
  `feature/sc-garage-lockout-phase1`, deployed (in v5.108.1, live 2026-11-10)): it engages on GUEST inside the CM sleep
  window behind its own toggle, so it does NOT depend on a GUEST → SLEEP edge. See memory
  `project_presence_guest_latch_and_veto_gap`.
  **Night yield (GUEST-MODE-SPLIT-VISITORS-1, branch `feature/guest-mode-split`, deployed (in v5.108.1, live 2026-11-10)):**
  with the stay rule on, the GUEST hold is the stay latch AND NOT a house sleep hour
  (`_compose_guest_gate`, `sleep_hour` = `StateInferenceEngine._is_sleep_hour(local hour)`). At
  `sleep_start_hour` `infer()` proposes GUEST → HOME_NIGHT; the S9 guest-exit persistence holds it
  `_guest_persistence_seconds` (300 s), so the exit lands on the first tick ≥ sleep_start + 300 s,
  then SLEEP after the HOME_NIGHT dwell (120 s). Morning: SLEEP → WAKING → HOME_DAY, then the HOME_*
  entry branch returns GUEST while the latch is on (pinned in
  `test_guest_split_gate.py::test_night_yield_exits_to_home_night` / `::test_morning_reentry`). No
  state-machine edge was added; #29 stays true. The 30-min gate no longer holds GUEST overnight.
  **Garage lockout across the yield (INV-LOCK-1, rev 5, build review B-M1):** the guest-night clock
  locks at `sleep_start_hour` (house still GUEST for the S9 300 s). The yield's GUEST → HOME_NIGHT
  edge inside the sleep window while `reason == guest_night` no longer releases (HOUSE-STATE step 1a D4: no
  default-trigger HOME_* edge releases at all; with the stay rule OFF a morning GUEST -> HOME_* exit is released by the
  backstop):
  `security_lock_regime.on_house_state_changed` records `guest_yield_hold` and keeps the reason; the
  later SLEEP edge is a no-op write on locked entities. WAKING / HOME_DAY / HOME_EVENING /
  resident arrival / the backstop release as before. ARRIVING does not release, and once an episode has seen ARRIVING
  no HOME_* edge releases it either (LOCK-RELEASE-ON-ARRIVING, branch `feature/lock-release-arriving`, deployed (in v5.108.25, the live manifest 2026-11-15));
  the guest-yield hold still records `guest_yield_hold` first. A manual override GUEST → HOME_NIGHT in the
  window is held too (accepted, plan R26). Pinned by `test_sc_garage_lockout.py`
  `::test_lock_once_at_guest_clock_no_unlock_on_yield` / `::test_lock_held_if_home_night_until_morning`.
- **Guest-mode false-positive gap** (open): LOST-but-away excluded from the trusted
  denominator → phantom unidentified → spurious GUEST
  (`project_guest_mode_false_positive_backlog`).
- **Sleep bedroom D2 exemption** at `coordinator.py:2190-2210` — mmwave stillness in a
  sleeping bedroom is EXPECTED; D2 demotion is REFUSED there.
- Identity / census interplay belongs in `IDENTITY_FUSION_CAMERAS_MANUAL.md` — see §1
  (camera platforms), §3 (face-name availability), the egress-identity producer / JOIN. Do
  not re-litigate those here.

---

## 8. Restart / boot behaviour

- **`_skip_first_automation`** (`coordinator.py:555`): room coordinator skips the first
  automation pass after setup. Captured BEFORE the if-block in each tick
  (`coordinator.py:5061`) so downstream humidity-gate / reconciler see the same value
  (`_humidity_gate.py:31-51`, `actuator_reconciler.py:550`). Cleared on first tick
  (`coordinator.py:5069-5070`).
- **Boot settle gate** — `BOOT_SETTLE_MIN_INPUTS = 1` (`const.py:3789`),
  `BOOT_SETTLE_TIMEOUT_SECONDS` (also in `const.py`). Presence waits for at least
  `BOOT_SETTLE_MIN_INPUTS` census-count inputs before admitting the first inference
  (`presence.py:5620-5645`).
- **House-state restore** — `house_state.py:33-54`: version 1 store, 1800-s max staleness,
  300-s heartbeat; override survives restart.
- **Memory writers restart-discharge invariant** — `presence.py:6438-6440`: the coalescer
  cannot emit before `reconcile_open_away_block_on_boot` runs.

---

## 9. Known gaps / open cards (grep `docs/planning/kanban.data.yaml`)

Open-ish cards touching presence / BLE / fan / mmWave / census (most-recent first; one-line
each; verify current status in the board):

- **PREDICT-MODEL-DWELL-MIGRATION-1 + PREDICT-SCORER-BASELINE-SKILL-1** (built 2026-10-21, branch `feature/predict-dwell-migration`, deployed (in v5.108.1, live 2026-11-10); plan `docs/planning/PLANNING_predict_dwell_migration.md`). Room forecast / pattern sensors read the dwell model (state = usual share for this hour; `+1h` / `+4h` blend the last scored hour's occupied fraction at weights `FORECAST_PERSISTENCE_WEIGHT_1H` 0.5 / `_4H` 0.25; `last_hour_fraction` is null after a restart until the producer has scored an hour). Hourly `dwell_share` rows (§1 table). `sensor.<person>_likely_next_room` predicts from the person's current room (`person_coordinator` `location`) via `PatternLearner.predict_next_room` first (`NEXT_ROOM_CURRENT_ROOM_PRIMARY`); the next-room scorer (`transitions._score_prediction`) writes a row only when the cached prediction's `current_room` equals the transition's `from_room` (both are person_coordinator's resolved room string, so the compare is exact), and counts skips per person (`scored_since_start`, `skipped_room_mismatch_since_start`, `skip_ratio`, `skip_ratio_ok` on `*_next_room_accuracy`; evidence bound `NEXT_ROOM_MAX_SKIP_RATIO` 0.30). The accuracy sensors and the Optimization next-room finding now report skill over always guessing each person's usual room on the same rows (`prediction_skill.py`); the Optimization clause fires on skill ≤ `OPTIMIZER_PREDICTION_ACCURACY_MIN_SKILL_PCT` (0) instead of the old absolute 35% floor. `prediction_results` prune covers all types at `PREDICTION_RESULTS_RETENTION_DAYS` (45). `energy_forecast` still reads the Bayesian occupancy model (operator Q1; switch off).

- **BAYES-OCCUPANCY-ANOMALY-NEVER-EVALUATES-1** (built 2026-10-21, branch `feat/occupancy-dwell-anomaly`, deployed (in v5.108.1, live 2026-11-10), README_v5.103.83). `binary_sensor.<room>_occupancy_anomaly` never evaluated (logic in `async_update`, never called on a coordinator entity) and its Bayesian arrival model scored long-dwell rooms as rare (Study A 0.004). Now it evaluates in `_handle_coordinator_update` against the room dwell model (§1 table). On only when: occupied; cell share < `OCC_ANOMALY_SHARE_THRESHOLD` (0.02); cell samples span ≥ `OCC_ANOMALY_MIN_CELL_DAYS` (4) distinct days with ≥ `OCC_ANOMALY_MIN_CELL_SAMPLES` (24) samples; occupied ≥ `OCC_ANOMALY_DEBOUNCE_S` (1800 s; 900 failed the G1 replay); house not GUEST; model refreshed. Rising edge: `SIGNAL_OCCUPANCY_ANOMALY` + one `anomaly_log` row `occupancy.dwell_anomaly`, gated by startup grace, per-room cooldown and **presence** observation mode (the room coordinator has no `_observation_mode`; the old check was always False). No NM on any path. It learns phantom holds as "usual" (Study A ZK hold, Jaya LD2410 fan loop) and shows a phantom at a new hour as an anomaly: accepted, display only. The day-based gate replaced a 200-sample gate that weekend cells (≤ 192 samples in 56 days) could never pass. Knobs are tuned from the post-deploy D0 replay (`scripts/probes/occupancy_dwell_backtest.py`); HA's recorder keeps only 7 days, so the replay covers 7 days while training uses `environmental_data` (back to 2025-11-19). Side fixes in the same branch: `get_occupancy_time_today` / `get_occupancy_percentage` / `get_uncomfortable_minutes_today` (entry_id key, local-day window, entry/exit pairing), and the four room "today" sensors now refresh (throttled, quantized) instead of never. `bayesian_predictor.get_anomaly_score` has no production reader now (DELETE candidate after live validation).
- **GUEST-MODE-SPLIT-VISITORS-1** (built 2026-11-09, branch `feature/guest-mode-split`, v5.108.0, deployed (in v5.108.1, live 2026-11-10); plan `docs/planning/PLANNING_guest_mode_split_2026_11.md` rev 5 (one night + a same-room day; INV-LOCK-1); README `docs/readmes/README_v5.108.0.md`). D1 `visitors_present` (§1 table); D2 night-stay producer + D3 composition (§2 step 3, §7 night yield); D4 `guest_stay_long` trip-wire. WiFi is read nowhere (operator decision). Residuals: no GUEST on arrival day (parked); a resident who spends the day and one night in GB2 enters GUEST (GB2 had no scanner until 2026-11-21, so BLE could not subtract them; it has one now, correction 2026-12-17; knob `GUEST_STAY_ENTRY_NIGHTS` 2); a guest room un-flagged mid-stay drops out of the next walk (re-walked at once); a never-closed `person_visits` row subtracts to the span end; a phantom guest-room hold (fan, stuck radar; GB1/GB2 have no fan-immune witness, §6 item 3) counts as a guest night and is paged by D4 only after 28 days. Operator checkpoint before deploy (house state).
- **HOUSE-STATE-SENSOR-BOOT-AWAY-DISPLAY-1** (2026-10-11) — boot-time house-state sensor
  reads AWAY while inference still settling.
- **CENSUS-NAME-SPACE-DEDUP-1** (2026-10-11) — census name-space dedup gap.
- **CENSUS-INPUTS-FIRST-1** (2026-10-11, 2026-10-09, 2026-10-05) — census producer
  inputs-first measurement; plan rev-2 awaiting re-review.
- **CENSUS-SHUTDOWN-AWAY-FENCE-1** (2026-10-11, 2026-10-06, 2026-10-05) — shutdown-time
  census fence.
- **CENSUS-GROUND-TRUTH-CSV-FIX-1** (2026-10-05).
- **CENSUS-PATIO-THROUGH-GLASS-1** (2026-10-05).
- **CENSUS-ATHOME-RESIDENT-CORROBORATOR-1** (2026-10-08).
- **OC-STUCK-SENSOR-GENERALIZE-1** (recurring; stuck-sensor generalization).
- **STUCK-SENSOR-WARNING-PER-TICK-1** (2026-10-09).
- **FAN-ORACLE-BOOT-FALLBACK-NOISE-1** (recurring 2026-10-05 → 2026-10-09).
- **BLE-BLEED-EXTEND-SLEEP-1** (2026-10-08).
- **RESTORE-UNAVAILABLE-OFF-SWEEP-1** (recurring) — RestoreEntity unavailable → OFF sweep
  (same bug class as the Envoy incident, memory `project_envoy_boot_incident_2026_06_12`).
- **EGRESS-BLE-ENTRY-ATTACH-1** (2026-10-05) — egress identity producer attach rate — see
  `IDENTITY_FUSION_CAMERAS_MANUAL.md`.
- **ROOM-ENERGY-SENSOR-MISPICKS-1** (2026-10-11) — sensor-mispick class (adjacent).

- **Rev 3 D4d trip-wire `zone_hold_all_away` (branch, deployed (in v5.108.1, live 2026-11-10)).**
  - **When it fires:** one HIGH stuck-signal NM when the house is held out of AWAY by Tier-1 room sensors alone for more than `ZONE_HOLD_ALL_AWAY_NM_BOUND_S` (7200 s; 0 = off). "Alone" means all of: not AWAY/VACATION/SLEEP; no override; census 0; every trusted tracker away; a zone occupied; no BLE-occupied zone; a Tier-1 holder room.
  - **Coverage:** in practice it pages only while the Frigate fleet is dark, since otherwise α discharges an empty house. The Tier-1 holder must sit in a zone that reads OCCUPIED (build reviews A-L3 / B-L2).
  - **Silent cases (named, no code change):**
    - No trusted tracker. This covers Wigton S0 and also THIS house when every resident is LOST (build review D-L1). Card WIGTON-STUCK-ZX-NO-PAGE-1 covers both shapes.
    - The holding sensor also corroborates a camera-count divergence. `camera_census._any_zone_occupied_snapshot` keeps the higher count, so census ≥ 1, which blocks α and nobody-home and silences D4d (reviews B-L1 / D-L2): one piece of evidence counted twice.
    - The away-veto switch (`switch.ura_presence_away_veto_enabled`) is off. That coerces `all_tracked_persons_away` False.
  - **ZONE-ROOM-NAME-DRIFT-1 (PRIORITY follow-up, build review D-M2).** A room renamed through options keeps its old name in the zone tracker.
    - With the switch ON, the D4c.2 walk releases the old name's kinds, and the new name's edges find no tracker. A sleeper in a renamed room therefore loses night cover until presence re-discovers (a restart), and nobody-home can AWAY it.
    - This is a regression versus `dad3bf6e7`, whose D-H1 limb covered it by accident. It is NOT a regression versus develop, which has no D1.
    - By day the two are equivalent, except that switch-off keeps the old name stuck True.
  - **Accepted by name (build review D-L3):** an entity listed in two rooms belongs to the first claim only (config already WARNs). With the switch on, the second room loses its night cover, which the D-H1 limb also covered by accident.
- **HOUSE-STATE-AWAY-FLAP-UNTRACKED-OCCUPANT-1** (2026-10-18) — operator approved the SMALL cycle
  (SLEEP-mask fix + 5-min resident BLE memory + AWAY-branch/flip-count/guest-reason observability);
  Rev 4 camera guard + guest-room veto PARKED (revive when guest accuracy is a priority). Must
  help or be inert on Wigton-shaped installs (no interior cameras / BLE). Census estimator PARKED.
- **STUDYA-ZK-EMPTY-HOLD-1**, **EXERCISE-ROOM-ZK-NEVER-ON-1**, **MASTER-BATH-NO-TRUSTED-PRESENCE-1**
  (2026-10-18) — sensor-quality residuals from probe P3. Exercise Room's radar entity is
  `binary_sensor.mmwave_zigbee_gameroom_presence` (device `Mmwave_Zigbee_ExcerciseRoom`, area
  exercise_room — only the entity_id says gameroom); zero `on` in 7 days. **Update 2026-11-14 (operator):** that entity no longer exists in HA; the room was reconfigured to `binary_sensor.mmwave_zigbee_exerciseroom_presence` via the options flow.
- Jaya Bedroom LD2410 + fan forms a hold loop (fan-off only acts when house AWAY, fan keeps LD2410
  phantom on) — reason Jaya was dropped from any room veto (Rev 4 §15, R2 H2).

Memory-backed open threads: Jaya ESPHome LD2410 fan interference (operator probe
2026-10-11); fan recheck restore-loop defect; D2 unreachable in ZV-only fan rooms; ZV
fan-susceptibility measurement running 2026-10-11 (verdict to be recorded in
`SENSOR_FLEET_CLASSES.md` §Open item).

---

## 10. CORRECTIONS LEDGER — claims that were wrong, do not re-assert

1. **"Steady-state fans are innocent of phantom mmwave presence."**
   Source: `docs/articles/mmwave_fans_transition_gate.md` and
   `docs/articles/mmwave_fan_alignment_probe_results.md`. **CORRECTED (2026-10-11):** true
   for Zigbee ZK/ZX in that specific probe window; **false for ESPHome LD2410** (Jaya room
   measurement 2026-10-11: 68 % of time presence fires in empty room with fan ON, 28-30
   stamps per band). The articles' conclusion must not be used to justify disabling the
   fan-transition gate or de-prioritising fan noise work on ESPHome rooms.

2. **"Living Room mmWave is filed as motion — that's wrong."** **RETRACTED (2026-10-11).**
   The Living Room mmWave is a ZG-204ZX (presence class) — but ZG-204ZV units ARE and
   should remain in `motion_sensors`. The "wrong filing" claim conflated the two families.
   See `SENSOR_FLEET_CLASSES.md` Rule 1 and Rule 3.

3. **"Master Toilet night light not firing — URA bug."** **REFUTED (2026-10-10).** URA
   logs `occupancy_entry` / `occupancy_exit` events, not `light_*` events; absence of a
   `light_*` row is not evidence that the light did not fire. The actuation path was
   proven live by `switch.<room>` state transitions on the same timeline; the perceived
   bug was a log-reading error.

4. **"Room automation switches honour OFF."** **FALSE before v5.103.48 (2026-10-10 fix,
   `coordinator.py:3028-3074`).** The old built-name slug lookup fell silently open on HA's
   double-prefix slug for new rooms and any operator rename, so OFF switches read as "not
   found" and the gate defaulted to ENABLED. The registry `unique_id = "{entry_id}_{suffix}"`
   lookup is the durable identity. **Any claim that an older release honoured a room OFF
   switch for a newly-created room must be verified against this fix.**

5. **"`CONF_MMWAVE_SENSORS` is the way to declare mmWave sensors."** **MISLEADING.** The key
   exists (`const.py`, imported `presence.py:46`) but current occupancy logic routes
   capability through the per-entity `sensor_capability.py` fed from
   `CONF_MOTION_SENSORS` / `CONF_PRESENCE_SENSORS` / `CONF_OCCUPANCY_SENSORS` and operator
   overrides. New plans must not propose wiring through `CONF_MMWAVE_SENSORS` without
   verifying a consumer exists.

6. **"The AWAY-veto denominator is just census_count."** **SUPERSEDED (v5.7.0).** It is the
   path-α × path-β × FRIGATE-FLEET-DARK ladder with LOST-away admission, indoor-clear
   debounce, sleep exemption and camera-degraded fall-through
   (`presence.py:1033-1200`). Do not plan on the pre-v5.7.0 shape.

7. **"The fan-transition gate also protects sustain."** **FALSE** (per code comment
   `coordinator.py:3608-3626`). It covers CREATION only; sustain is covered by D2;
   actuation by `fan_veto`. Three mechanisms, three directions.

8. **"`CONF_MMWAVE_SENSORS` is a legacy key, unused in current flow"** (§4 of this doc,
   2026-10-11 morning). **WRONG (2026-10-11, fan-noise Rev 2 build):** `CONF_MMWAVE_SENSORS =
   "presence_sensors"` (`const.py:480`) — it is the live presence-radar list. There is no
   `CONF_PRESENCE_SENSORS` constant; plans that say "`CONF_PRESENCE_SENSORS`" mean this key.

9. **"Fan family can be resolved from `device.model_id`"** (fan-noise plan Rev 2 §C4).
   **INCOMPLETE (2026-10-11 audit):** ESPHome / Meross devices carry `model_id = None`; the
   resolver falls back to `model`. Custom ESPHome builds (Jaya, Kitchen, Study B, Ziri) report
   the board (`esp32-c3-devkitm-1`) and resolve `unknown`. `docs/planning/AUDIT_motion_sensors_live_models.md`.

10. **"`occupancy_source == "mmwave"` is sufficient to detect a radar-sourced tick."**
   **FALSE (OCCUPANCY-SOURCE-FOLLOWS-CAPABILITY-1, branch `fix/occupancy-source-follows-capability`,
   deployed (in v5.108.25, the live manifest 2026-11-15)).** The string names the CONF LIST that produced the tick (`presence_sensors`
   only), not the device capability; a radar filed in `occupancy_sensors` / `motion_sensors`
   never produced it, and a ZK + ZV co-fire produced it although the tick was not radar-sole.
   Trust decisions read `data[STATE_RADAR_SOLE_TICK]` (coordinator producer, ringed in
   `_recent_radar_sole_ring`) and `PresenceCoordinator._room_radar_sole_capable(room)` (presence
   fan-interference gate). The label itself is unchanged (dashboard attribute, DB
   `log_occupancy_event.trigger`, activity log). Kill switch:
   `sensor_capability.OCCUPANCY_SOURCE_CAPABILITY_ROUTING_ENABLED`.

---

11. **"House Sleep stops a zone from going Away."** WRONG (orchestrator, 2026-10-12). The zone
   presence select / `sensor.zone_<z>_presence_status` is pinned to `sleep` by
   `ZonePresenceTracker.set_sleep` (`presence.py:929`, since v3.6.0) — display only; its
   `derived_mode` attribute still says `away`. The thermostat follows the HVAC path:
   `hvac.py:3016` turns a `sleep` target into `away` once the zone is HVAC-vacant past grace
   (zone 3 did so at 00:00 and 00:42 on 2026-10-12). HVAC vacancy uses the per-room HVAC hold
   (v5.103.20 evidence/shadow machine; night tail `ROOM_TYPE_HVAC_HOLD_NIGHT`, bedroom 30 min),
   so the zone dashboard can read "empty" while `zone_N_status.any_room_hvac_occupied` is still
   true — read `hvac_release_at` / `away_due_at` there. Back Hallway stayed in Sleep because a
   guest was sleeping in Guest Bedroom 1 (ZV + MS600 fired together; operator-confirmed).

12. **"Path α requires `census_count == 0` AND all zones away."** WRONG (overnight pass 2026-10-16,
   orchestrator re-read `presence.py:1169-1180`; the predicate is at `:1227-1232` as of 2026-10-24). Path α is trackers-away + unidentified 0 + face 0 +
   camera fleet not degraded; a moment with no interior body on camera is enough even if a room
   sensor holds. This is why an untracked occupant flips the house AWAY (HOUSE-STATE-AWAY-FLAP-
   UNTRACKED-OCCUPANT-1; plan `docs/planning/PLANNING_house_away_flap_untracked_occupant.md`).

13. **"10-11 11:23 was a resident miss: phone GPS said away while Bermuda had Oji in Study A."**
   WRONG (2026-10-18, orchestrator recorder read). The app GPS fix at 11:06 was 27 km from home
   (north Austin); the AWAY was correct, the IRK re-saw the phone at 12:36 on return. Bermuda's
   tracker read `home` with `area: null` (stale), not a room fix. P4's resident-miss count is an
   upper bound for this reason.

14. **"The inference ladder starts with path α."** INCOMPLETE (2026-10-18). The first branch in
   `infer()` is nobody-home (`presence.py:1126-1131`); §2 now lists it as step 0 with its SLEEP-mask
   hazard.

15. **"An entity_id naming a room identifies the room."** Not for `binary_sensor.mmwave_zigbee_gameroom_presence`
   (2026-10-18): it is the Exercise Room's radar (device and area say so). Classify by device/area,
   never entity name — consistent with SENSOR_FLEET_CLASSES Rule 3.

16. **"The sensor's `veto_path` takes `alpha_starved` / `alpha_denies` / `beta_only` / `none`."**
   WRONG (2026-10-18, plan review R1 of the SLEEP-mask cycle). Those are D5 episode labels
   (`presence.py:6548-6561`); the sensor carries the engine values (`presence.py:1124-1277`, mirrored
   `:6518`). The v8 People "Decided by" row maps the D5 vocabulary, so it never matches a live value.

17. **"SLEEP stops nobody-home AWAY."** FALSE before the sleep-mask cycle (2026-10-18): SLEEP-pinned zones read `mode == SLEEP`, so nobody-home saw every zone empty and fired on `census_count == 0` alone. Fixed by D1 on `feature/house-state-sleep-mask-ble-memory`.

18. **"Drop fan-on radar-sole rooms from the night input (fan-loop breaker)."** REJECTED 2026-10-18 by stress test P5 (`AUDIT_census_arc_and_away_holistic.md` §P5): it blanks real sleepers (Jaya 76 % of occupied minutes) and had zero measured need in 220 days. It is parked; revive it only if the `sleep_raw_hold` trip-wire fires on a night a prober proves was empty and held by a fan-on radar-sole room.

19. **"A zone tracker's room view says whether the room is occupied."** FALSE for multi-sensor rooms (review D-H1, 2026-10-18): `update_room_occupancy(room, False, kind)` clears every kind, and the substrate is last-writer per (room, kind). A ZX still holding a sleeper reads empty after a ZV pulse clears. The night input works around it with live sensor state; daytime readers still have the gap (card ZONE-TRACKER-PER-SENSOR-WIPE-1).

20. **"The tracker's derived room view is 'stronger on True, equivalent on False'"** (provenance-split plan). WRONG for multi-sensor rooms (review D-H1; P6: Jaya 56 h, Master 22 h and Kitchen 11 h of wiped-while-on per 7 days). Fixed by Rev 3 D4b (per-kind clear).

21. **"The substrate's per-kind bool is the room's raw kind state."** WRONG before Rev 3 D4a. The live path was last-writer per (room, kind), so one of two same-kind sensors going off reported the kind False while the other was on. Only the seed ORed.

22. **"The HVAC 'Wait for Presence' consensus defer gate's hysteresis bounds its deferral"** (sleep-mask plan §R3.4.2 row 13, first draft). WRONG (plan reviews R2-5 / Rev 3.1 recheck M1):
   - The gate engages at < 0.5 within 30 s of a transition and releases only at ≥ 0.7.
   - A zone held by Tier-1 while all phones are away keeps consensus ≤ 0.6, so it pins an already-engaged gate for the length of the hold.
   - D4 cannot engage the gate alone (1 − 0.4 − 0.1 = 0.5).
   - Accepted by name (PICK R3-4); card HVAC-CONSENSUS-GATE-PIN-1 (probe first). No HVAC code change.

23. **"The iPad's stale GPS overwrote the phone and so drove URA's AWAY decisions."** OVERSTATED
   (2026-10-20, freshest-GPS plan producer check). URA's last-wins GPS axis feeds only
   `tracker_sources` / `tracking_reason` / `confidence`; location in the no-room / no-Bermuda branches
   comes from `person.<x>.state` (`person_coordinator.py` S2/S3/S5 wrapper). HA's person entity already
   picks the freshest GPS, so the iPad could move AWAY only when its fix was the freshest one HA saw.

24. **"BLE-only away at 0.82 cannot flip the house because path α needs 0.9"** (old comment at
   `person_coordinator.py` row 14, and `const.py` `BLE_SILENT_ONLY_AWAY_CONFIDENCE` comment). WRONG
   (GPS-assistive plan, 2026-10-24): path α reads `location` only, never confidence
   (`presence.py` `all_tracked_persons_away`, ~:6395). The row-14 comment is corrected; the 0.82 value is
   kept as an existing label, not a gate.

25. **"Fleet liveness gates BLE silence for everyone."** INCOMPLETE (2026-10-24): `_ble_fleet_live`
   (`person_coordinator.py`) proves liveness only through some person's Bermuda room fix on the previous
   tick, so it is False for the last person out. The GPS-assistive rule uses Bermuda's Active Proxy Count
   as its fleet guard instead (§3).

26. **§2 step 0 "census_count includes BLE-located residents."** INCOMPLETE (2026-10-24): the census
   BLE list (`camera_census._get_ble_persons`) counts any person_coordinator `location` not
   away/unknown, including a GPS-forced `home` (`camera_census.py` ~:2683-2685). A frozen GPS therefore
   blocked nobody-home as well as α.

27. **"A dead BLE fleet makes the trackers unavailable."** WRONG (GPS-assistive plan rev 1, refuted by
   plan review F1): private_ble and Bermuda trackers read `not_home` while still available when the
   scanners go deaf; they go unavailable only if the integration itself fails. The fleet signal is
   Bermuda's Active Proxy Count (§3).

28. **"The census stale-face latch should stay on raw `person.state`; routing it through the BLE
   overrule mostly adds false GUEST for a resident home without a phone."** SUPERSEDED (2026-10-24,
   CENSUS-BLE-OVER-FACE-1). The replay's "Oji home without BLE" premise rested on Frigate face labels
   the operator refuted (Jaya mislabelled as Oji; Oji abroad from ~08:42 10-24). D0
   (`PLANNING_census_ble_over_face.md` §4.3) found every face-only sample in the confirmed-away window
   wrong, and measured the real cost (4 GUEST-eligible runs, ~33 min, on 10-24, third body in one camera
   frame), which the operator accepted (option A). The latch now follows BLE Leads (§1 table).

29. **"GUEST → SLEEP transition had been missing; the latch now survives the night (v5.16.0)."**
   WRONG (2026-11-07, SC garage lockout plan review 1 M2, re-verified by the planner). The code has
   no GUEST → SLEEP edge (`house_state.py:116-121`; enforced at `:219-221`). v5.16.0 moved the
   GUEST exit above the sleep branch (`presence.py:1399-1401`), so a CLEARED guest reaches SLEEP via
   HOME_NIGHT; an ARMED guest gate holds GUEST overnight. §7 corrected.

30. **"`_guest_gate_armed()` pre-evaluates GUEST (threshold / confidence / persistence)"** (§2 step 3,
   from v4.6.2.2). STALE since GUEST-CENSUS D2 (2026-08-16): Path A (`_guest_gate_armed`) arms
   nothing; `guest_armed` was the 30-min room gate, and with GUEST-MODE-SPLIT-VISITORS-1 the stay
   latch (`_compose_guest_gate`). Path A now feeds only `guest_reason`, confidence 0.95 and
   `visitors_present` `legs.cam`.

31. **"`guest_reason` `guest_room:<room>` is a GUEST reason."** WRONG once the night-stay rule is on
   (GUEST-MODE-SPLIT-VISITORS-1): it means a visitor has been in a guest room ≥ 30 min. The GUEST
   reason during a stay is `night_stay:<rooms>`. With the rule off (kill switch) the old meaning
   holds.

32. **"`person_visits` times are naive LOCAL"** (docstring of `Database.get_closed_person_visits`).
   INCOMPLETE (2026-11-09, plan §10 item 1): the writer uses `datetime.now()`
   (`Database.log_person_entry`), i.e. naive PROCESS-local time: UTC on this HAOS host (live rows read
   07:16 while local was 02:38 CST), local only where the process TZ is local. The night-stay
   producer converts with `datetime.fromtimestamp(x.timestamp())` / `naive.timestamp()` (exact on any
   host; pinned by `test_guest_stay_producer.py::test_person_visits_clock_utc_host` /
   `::test_person_visits_clock_local_host`). The dwell model's `usual_people` (display) still trusts
   the docstring; card `PERSON-VISITS-CLOCK-PROCESS-LOCAL-1`.

33. **"The away lock releases on ANY `home` reading, short blips included; no blip gate is needed because
   releasing is fail-safe"** (§1 table, from `PLANNING_sc_lock_exclude_and_door_regime.md` A1) and **"hold
   only edges where a tracker dropped out (dropout-only rule)"** (operator decision 2026-11-12, card
   GARAGE-REMOTE-LOCKOUT-SCHEDULE-1). BOTH WRONG (2026-11-12, `PLANNING_lock_suspicious_arrival_hold.md`
   §2). Releasing an away lock is a door UNLOCK, not a fail-safe: 78 sub-second `not_home -> home` blips in
   7 days (a second GPS device, the iPad, became the person's `source` when the phone went unavailable),
   49 of them also proximity crossings to 0 ft. The dropout-only rule holds 1 of 40 real arrivals (Ezinne
   11-12 11:29:29, app tracker `unavailable -> home`); the stale-source rule holds 0 of 40 and catches 78
   of 78. Replaced by the suspicious-arrival hold (§1 table; branch `feature/lock-suspicious-arrival-hold`).

34. **"Camera face arrival (v3.19) has worked since v3.19: a face on a zone camera dispatches
   `SIGNAL_PERSON_ARRIVING(camera_face)`."** FALSE (2026-11-12, FACE-ARRIVAL-REBUILD-1 plan §0): it
   fired 0 times in every activity-log window read (~90 days). Zone trackers discover cameras by
   entity-level area and every camera's area is on the device, so `_handle_camera_change` never matched;
   the face was read only at the person edge and had to be < 30 s old; `_N` sensors were disabled by
   `FACE_SOURCE_PRESENCE_ARRIVAL_DISAMBIGUATED`; there was no was-away test. Retired in D5; replaced by
   person sightings + the D2 rule.

35. **"House-state ARRIVING releases the garage lockout"** (§1 row 83, §7, `GUEST_MODE.md` §6,
   `SECURITY_COORDINATOR.md` lock regime section; true in code until 2026-11-13). WRONG after
   LOCK-RELEASE-ON-ARRIVING (branch `feature/lock-release-arriving`, plan
   `PLANNING_lock_release_on_arriving.md` rev 3). ARRIVING fires on `census_count > 0 or any_zone_occupied` with no
   identity (2,642 edges since 03-12, 6.4 % real arrivals, 68.5 % zone-only; audit
   `AUDIT_arriving_on_body_evidence_2026_11_13.md`). The access consumer now holds on it (`arriving_hold`, persisted
   taint) and real arrivals release through the resident's own person edge, which led ARRIVING in 16 of 17 exact
   real arrivals. The producer is unchanged (HVAC, NM, lighting still read ARRIVING). Security auto-follow still maps
   ARRIVING -> DISARMED (off; parked sibling plan §13).

36. **"`persons_home` in exterior-person severity counts the trusted residents at home"** (CONSOL-1 plan;
   `perimeter_alert._get_persons_home` docstring; §3 reader line). WRONG before HOUSE-STATE step 1a (2026-11-13, plan
   §0.3 #1, C1): the lookup asked the coordinator manager for `presence` / `_presence_coordinator`, which
   `CoordinatorManager` does not have, so production always resolved 0 (HOME_DAY / HOME_EVENING exterior alerts always
   HIGH, GUEST egress always HIGH). Only a test fake set `manager.presence`. Step 1a reads presence through
   `coordinators["presence"]` and feeds `get_residents_home_count()` only with
   `EXTERIOR_SEVERITY_PERSONS_HOME_FROM_RESIDENCY` True (default False = 0, today's paging).

37. **"House-state ARRIVING drops exterior-person alerts to LOW"** (flat table
   `NM_HAZARD_EXTERIOR_PERSON_SEVERITY_BY_HOUSE_STATE`, planning docs citing it). WRONG: that table was imported and read
   nowhere; the live resolver returned MEDIUM for `arriving`. Deleted in step 1a; ARRIVING now resolves CRITICAL unless a
   resident is home or made a counted, non-stale, out-of-boot-window arrival within 300 s (then MEDIUM).

38. **"The phone-left-behind camera leg works: no camera sighting of the person in 1 h is part of the
   verdict"** (sensor docstring since v3.5.2; §3 of this doc). FALSE (2026-11-13,
   PHONE-LEFT-BEHIND-CAMERA-LEG-1 plan §3.1): it read `TransitValidator._camera_sightings` by DISPLAY name,
   and that store's writer only named a sighting from a `person_id` / `face_id` / `label` attribute that no
   camera sets (0 of 102 person entities in 7 days), so the leg was always None and the verdict never had a
   working camera leg. Since this cycle the leg is display only (§3) and the legacy store keeps unidentified
   sightings only (path validation, `transitions.py`).

39. **"Camera input stream health S2: HVAC needed no change; it reads room `occupied`, which S1 already
   filters"** (S2 build, 2026-11-14). WRONG for one path (reviews A-M1 / B-M1): the HVAC D6 stale-occupancy
   failsafe confirms through `PresenceCoordinator.check_zone_occupancy_confidence`, whose Source 3 read each
   `zone.zone_cameras` entity raw, so a dead camera's frozen `on` kept resetting D6. Fixed in the S2 fix-up
   (Source 3 asks `_camera_entity_stream_dead`). Same fix-up: S2's first build counted a dead input as OFF at the
   zone tier, which let a camera death alone empty a zone and fire nobody-home (SLEEP -> AWAY); replaced by the
   operator's "a dead input holds" rule (header S2 entry). Fix-up round 2 (2026-11-14): the first ruling build's 4 h
   cap had no basis; the caps are now measured (zone and census 900 s, two constants, audit
   `AUDIT_camera_outage_durations_2026_11_14.md`) with a hold-release page; and the invariant "a camera death alone
   cannot empty a zone or fire AWAY" was FALSE for an input that goes `unavailable` together with its camera (review
   D-M1, Protect device disconnect: the input read off before the grace) until the round-2 held-from-t0 rule.
40. **"Each person's Bermuda distance sensors are the ones whose entity_id contains the person's name; the
   area-sensor fallback WARN is the canonical exhaustion signal"** (§3, from v3.6.17 / v3.6.19). WRONG (2026-11-14,
   `AUDIT_ble_person_sensor_resolution_2026_11_14.md`): the substring also matched SCANNER names (`jaya_3`,
   `...ezinnemakeup`), giving Ezinne / Ziri / Jaya 12 sensors on other people's phones each and Oji none (fixed 0.5),
   and the match auto-enabled what it found. Replaced by device-membership resolution (§3,
   BLE-PERSON-SENSOR-REGISTRY-RESOLVE-1); the exhaustion signal is now the counted `bermuda_resolve` attribute plus a
   warn-once.
41. **"Camera input stream health covers the Protect case: a Protect device dropping off Wi-Fi holds the room input
   (review D-M1, `test_repro_protect_disconnect_sleep_guest_no_away`)"** (DEAD INPUT HOLDS header, S2 2026-11-14).
   NOT TRUE ON THIS HOUSE (2026-11-14, ship 3b plan review A, 44b962fb, read-only registry probe). Every live UniFi
   Protect device has 2-4 enabled camera entities (high, low, medium and package channels).
   `CameraResolver.own_camera_entity_for_input` (`camera_resolver.py:818-879`) requires exactly one enabled camera
   entity on the input's device, so all 19 Protect person sensors resolve `multi_camera`. S1 and S2 then give them
   no opinion: a dead Protect camera's frozen reading counts as before. The pinned test passes because its fixture
   gives the Protect device one camera entity. Only Frigate inputs (one `camera.*_2` per device) get the hold rule
   live. Fix planned in layer ship 3b rev 3.5: liveness judged per registry DEVICE (live if any enabled camera entity
   is live), with an operator question on extending the hold to Protect inputs. **Built 2026-11-14 (`feature/layer-ship3b`,
   deployed (in v5.108.25, the live manifest 2026-11-15); operator Q12 yes):** with `CAMERA_STREAM_DEVICE_LEVEL_INPUTS` every Protect / Reolink person sensor on
   a multi-channel device resolves to its device, so the hold applies (header ship 3b entry). The
   `test_repro_protect_disconnect...` fixture stays one-camera; the multi-channel shapes are pinned in
   `test_camera_twin_health.py` (2, 3 and 4 channels).

42. **"Music Following's BLE certainty gate re-reads the person's own Bermuda area / nearest-distance sensors resolved by registry"** (§1 `ura_person_location_change` row, MUSIC-FOLLOWING-TRANSFER-REPAIR-1 first build). WRONG after review A-H1 of that cycle (2026-11-14, code wins): `music_following.py` reads only the layer's public `get_person_location` / `tracked_persons`; the 8 ft distance gate was dropped by the operator the same day. Row corrected in the review C fix-up.

43. **"BLE arrival trails the first home signal by 8-41 s, so a BLE listener would release locks / pre-cool faster"** (EGRESS-BLE-ARRIVAL-LATENCY-1 card framing, 2026-11-11/12). MISLEADING (2026-11-12 plan, D0 2026-11-12, written back 2026-11-16): the BLE-seen arrival already fires at t0 as `source=geofence` via `person.*`; the 8-41 s is only the redundant `source=ble` copy on the 30 s poll. Do not build a listener for speed; any future build must keep PersonCoordinator cadence unchanged (INV-ARR-2, `PLANNING_ble_seen_at_home_arrival.md`).

44. **"P22 continuous-on is class-blind for room fusion"** (non-goal of `PLANNING_stuck_sensor_truth.md`:441-444; audit
   `AUDIT_bed_sensor_long_on_drop.md`). TRUE until BED-SENSOR-P22-STILL-HOLDER-1 (2026-12-19); now FALSE for bed-class
   inputs only (§4.3b bed exemption + 12 h cap). Still true for every other input, radars included (operator ruling:
   bed only).
45. **"Identity vetoes stay raw `== not_home` (fail-open on a missing / unknown person)"** (§1 row `person_state_for_trust`,
   CENSUS-BLE-OVER-FACE-1 era). SUPERSEDED 2027-01-01 (FRIGATE-FACE-MISLABEL-OJI-1, operator "strict everywhere"): every
   face-trust site requires the resident's trust state to read exactly `home`; a named zone (iCloud3 `StatZon*`),
   unknown, unavailable or a missing `person.*` now fail CLOSED. Live trigger: 12-23 a mislabelled face counted Oji home
   while his person read `StatZon2` abroad. Known face guests are unchanged.
46. **"A named zone is neither home nor away at the edge readers"** (garage depart / security arrival / presence geofence
   leave tested `== not_home`). WRONG for iCloud3 (85% of Oji's away time is a `StatZon*`): since
   ICLOUD3-STATZONE-PRESENCE-AUDIT-1 D4 (2027-01-01) `home -> zone` is a departure and `zone -> home` an arrival at every
   edge reader (`arrival_edges.is_away_reading`). The presence F5 arrival (`new == home and old != home`) was already
   zone-aware and is unchanged.

## 11. Read before you touch — agent checklist

Before planning, building, reviewing or diagnosing anything presence-adjacent:

1. Read this doc end-to-end. Verify the §1-§10 claims you intend to rely on against the
   cited `file:line`.
2. For sensor-class questions, read `docs/architecture/SENSOR_FLEET_CLASSES.md`.
3. For identity / camera / census / fusion / egress / perimeter, read
   `docs/Coordinator/IDENTITY_FUSION_CAMERAS_MANUAL.md`. **Do not duplicate** that content
   in presence plans; summarise and link.
4. For HVAC occupancy / tail holds, read `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md`.
5. Prior-art scan (Tier 2+ plans) — grep `const.py` + `config_flow.py` for any proposed
   CONF_* / field / selector before adding a new one; record REUSED (file:line) or NEW
   (why).
6. Producer AND consumer check — for every presence VALUE touched: who produces it (name
   the arithmetic + each dependency's current health), who reads it (file:line, trust vs
   display).
7. Config-first — check the knob ladder (room options flow, Number/Select/Switch entities,
   room config, HA integration) before writing code. Read LIVE values before asserting a
   knob is at a given setting.
8. Mutation-verify any load-bearing site under test by editing production source to
   neuter ONE site at a time and confirming a SPECIFIC test fails (Tier-3 framing C). Aggregate
   monkeypatches prove nothing per-site.
9. Any ship / correction / refuted claim updates this doc in the same commit; a refutation
   goes into §10, never deletes a wrong claim without recording its refutation.


## Addendum 2026-10-11 (orchestrator-verified)
- **D2 reachability root cause:** `_d2_motion_sensors_present()` (`coordinator.py:2159`) filters motion sensors through the same name pattern as `fan_veto.MMWAVE_NAME_PATTERN` (`fan_veto.py:61`, matches `mmwave|radar|presence|ld2410|ld2412`). Every Hobeian ZG-204ZV entity is named `…_presence`, so a room whose only motion sensors are ZVs counts as having **no** motion sensor → D2 can never fire there. Name-based classification contradicts `docs/architecture/SENSOR_FLEET_CLASSES.md` (ZV = motion-class). Fix = classify by device capability (model_id / sensor_capability), not entity name.
- **ZV fan susceptibility (measured):** Game Room fan-immune in steady state with a small power-on transient (3/11 within 5 min); Living Room confounded; Guest Bedroom 1 / Exercise no data. Working rule: ZV usable as a fan-immune witness during steady fan running, not within ~5 min of a fan switching on. Details in SENSOR_FLEET_CLASSES.md.
- **Operator ruling 2026-10-11 — Study A InvisOutlet:** do NOT use the InvisOutlet (`binary_sensor.invisoutlet_b7d0_motion` / its occupancy entity) as a URA motion/occupancy witness in Study A — "problematic for a while". (A 2026-10-11 analysis proposed it as the D2 witness; rejected.) Study A therefore has **no fan-immune witness today**: its only sensor is the ZG-204ZK presence radar. Options: add a ZG-204ZV or real PIR in Study A, or rely on BLE for corroboration.
- **CORRECTION (operator, 2026-10-11):** "with a fan in the sensor's field of view, no amount of tuning recovers it — re-aim first" (from RESEARCH_fan_resistant_mmwave.md, repeated in session) is **WRONG for the Study A ZG-204ZK**. Operator observation over months: with `anti_interference` ON it eventually vacates Study A — better than the away-facing InvisOutlet did. Treat on-device tuning (anti-interference, **detection distance**, sensitivities) as a first-class lever even when the fan is in view; re-aiming is an option, not a prerequisite. Study A tuned 2026-10-11: motion 8→5, static 8→6, distance 4.34→3.0 m (before-values in session scratchpad studya_zk_before_2026-10-11.json); judge by the before/after false-hold measurement.


## Gold patterns index (from PLANNING_fan_noise_running_rejection.md prior-art audit, 2026-10-11)
Reuse these before building anything new (order: reuse > extend > build only if nothing fits).


| Pattern | Where | When to reuse |
|---|---|---|
| **Capability layer + CONF overrides** | `sensor_capability.py:172 derive_capability()` + `CONF_SENSOR_CAPABILITIES` (`const.py:559`) | ANY classification question about a sensor ("is this a PIR?", "fan-immune?", "corroborator?"). NEVER regex entity names. |
| **Role query matrix (pure, HA-free)** | `sensor_role.py:17-18 role_for(entity, room_config, query)` | When the SAME sensor answers different questions under different queries (D2 stuck candidate vs corroborator). |
| **SensorExclusionSet multi-writer quarantine** | `sensor_exclusion.py` | Any new "untrust this sensor's vote this tick" rule; promote with a NEW client name; release per-client. |
| **Camera input stream health getter** | `UniversalRoomCoordinator.camera_input_stream_dead(input_eid)` / `.camera_stream_dead(camera_eid)` + the hold getters `.camera_input_stream_hold_expired` / `.camera_stream_hold_expired` (S1/S2; tracker `domain_coordinators/camera_stream_health.py`; resolver `CameraResolver.own_camera_entity_for_input`); outside a room: `camera_stream_health.input_stream_dead` / `camera_stream_dead` / `entity_stream_dead` and the views `input_stream_view` / `entity_stream_view` (fold the room answers) | "Is this camera-derived input (or this camera) dead because its stream is?" Read these; never re-derive camera availability elsewhere (INV-STREAM-ONE-GETTER). `None` = no opinion: count the input as before. A reader of OCCUPANCY (zone, night, nobody-home, census) treats a dead input as unknown (`held`: keep the prior level) until `released`; never as "off" at the moment the camera dies (operator ruling 2026-11-14). |
| **Recheck state machine (idle→armed→paused→restoring→cooldown)** | `presence_fan_recheck.py` | Any "stop → re-measure → decide" flow with a HVAC-handshake and restart matrix. |
| **Inert-sink eligibility probe** | `presence_fan_recheck._INERT_SINK` + `is_recheck_eligible` | Cross-mechanism "would this gate fire?" checks that must not perturb observability counters. |
| **CM-entry timing knobs via sweep** | `presence_fan_recheck._timing_config` | A family of knobs operator-tunable live, loaded from CM-entry options with DEFAULT_* fallback. |
| **Fan listener (stamp transitions) — last-known-good belief** | `presence.py _handle_fan_change` + `_fan_known_good` (seeded in `_discover_room_fans`) + `_fan_last_transition` / `_fan_on_rooms` / `_fan_on_since` / `_fan_off_at` + `get_fan_last_transition` | Any "did a fan just do something?" window query. Unavailable/unknown edges HOLD the last known-good belief; a return from unavailable in a different state is a real transition (wall-switch power-on). |
| **ActuatorReconciler availability-flap counter** | `actuator_reconciler.py` `_FAN_KEYS`, `_flap_*`, `check_quarantine_release`, `flapping_entities()` / `flapping_detail()`; surfaced on `sensor.<room>_unavailable_entities` | "Is this actuator flapping unavailable↔available?" Recheck reads it via `_fan_in_actuator_quarantine`. |
| **Fan-immune witness (capability + model safety net)** | `sensor_capability.is_fan_immune_witness`, `FAMILY_BY_MODEL_ID`; `fan_veto.resolve_sensor_family` / `is_fan_immune_motion_witness` | Any "can a running fan fake this sensor?" question. Never regex entity names. |
| **HVAC "leave off" discharge** | `hvac_fans.restore_after_recheck(leave_off=True)` → the AWAY-veto skip branch | End a recheck pause without re-arming the fan while keeping every discharge duty. |
| **Kill-switch constant + knob ladder** | `FAN_TRANSITION_SUSPECT_WINDOW_S` module constant; `CONF_FAN_RECHECK_*` CM-entry Numbers; `CONF_ROOM_FAN_RECHECK_ENABLED` per-room switch | Rung 1 for review-only (safety / fitted); rung 2 for per-deployment structure; rung 3 for live operator tuning. |
| **Memory-episode adjudication write** | `coordinator.py:3701-3729` log_memory_episode `fan_transition_suppressed` → adjudication `phantom` | Durable per-event observability for a gated suppression. |
| **Capability-radar-sole boolean** | `coordinator.py` producer (`_radar_sole_on_set` → `data[STATE_RADAR_SOLE_TICK]`) + `_recent_radar_sole_ring` + `any_radar_bearing_on_now`; `presence.PresenceCoordinator._room_radar_sole_capable`; classifier `fan_veto.is_radar_entity` / `sensor_capability.is_radar_capability` | Any trust decision that must distinguish "a radar is the sole tick driver" from "a radar-list entity fired" — never use the `occupancy_source` string for this. |
| **night_raw (sleep-mask D1)** | `PresenceCoordinator._zone_night_raw` / `_zone_night_rooms` | "Is a SLEEP-pinned zone really occupied?" = raw zone occupancy (BLE / room / camera) with NO fan test. Read by nobody-home + the D1b wake disjunct + the sleep_raw_hold trip-wire only. |
| **STALE concept split (deliberate, Bug Class #63)** | D2 `_tracking_active` (STALE = home) vs `fan_veto._ble_present_in_room`, `camera_census._ble_home_by_area`, `aggregation.py` per-zone status (STALE = not present) | Do NOT align them: a frozen tracker must not defeat the fan veto or cancel a real guest, but must not vote a resident away within the decay window. |
| **`_kind_on_now` — one per-kind rule (Rev 3 D4a)** | `occupancy_substrate.OccupancySubstrate._kind_on_now(room, kind, map, *, event_entity, event_state)` | Any per-(room, kind) occupancy bool, seed or live. Pass the map explicitly (a refresh seed uses the DESIRED map); take the event entity from the payload, siblings from `hass.states`. Never re-derive a second rule. |
| **FAN_TRUST_STATES scope** | `hvac_const.FAN_TRUST_STATES`, consulted in `presence_fan_recheck._evaluate_eligibility` (sleep_state veto) and `_still_armed_eligible` | Bedroom + media_room (`HIGH_STILL_RISK_ROOM_TYPES`) sleep veto since 2026-10-18 (was bedroom-only, plus an all-day `high_still_risk` veto now deleted); other rooms proceed through sleep. C1a inherits this scope automatically. |

---

