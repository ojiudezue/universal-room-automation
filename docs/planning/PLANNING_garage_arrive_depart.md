# PLANNING: Garage arrive / depart automation (GARAGE-ARRIVE-DEPART-AUTO-1)

**Card:** GARAGE-ARRIVE-DEPART-AUTO-1 (thread security). **Status:** plan rev 1, 2026-12-20, awaiting Tier-3 plan reviews (completeness + adversarial build-prediction + framing G goal fidelity). Not built.
**Sibling arc:** DECISION-TRAINING-MODE-1, planned in parallel in `PLANNING_decision_training_mode.md` (not yet on disk when this was written). Seam in §9.
**Base:** develop @ 7c02f1a25.

**Read-first disclosure (honest scope).** Read in full: the card (incl. `refinement`, `constraints`, `signals_2026_12_20`, `knobs`), SC-SWEEP-CLOSES-OPEN-GARAGE-1, `AUDIT_arrival_to_garage_open_gap.md`, the ura-arc skill. Read in the parts that bear on this plan (not cover to cover): `PLANNING_sc_garage_remote_lockout.md` (§1-2, §4.4, §5.1, §6.2-6.2a, §7, §8), `IDENTITY_FUSION_CAMERAS_MANUAL.md` (§5.5 and the access-doctrine block ~720-765, every F5 line), `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` §1 "Arrival sources" + arrival rows 115-127 and :316, `CATALOG_ura_integrations.md` (garage/BLE/camera/proximity rows), the two research reports (section structure + C1). Not read completely: SECURITY_COORDINATOR.md, SENSOR_FLEET_CLASSES.md, URA_ARCHITECTURE_MAP.md, the rest of the presence doc. **Plan reviewer: finish those reads before signing off;** nothing in this plan re-asserts a presence-ledger claim, and the one doc-vs-code contradiction found is in §1.4.

---

## 0. Shape in one paragraph

Close first, open last. D0 measures (read-only, 30 days, Madrone). D1 closes an empty open garage after a few minutes (and folds in SC-SWEEP-CLOSES-OPEN-GARAGE-1's per-door hold-off, so the hourly sweep stops being the only closer and stops fighting an intended open). D2 closes fast when the car is seen leaving. D3 is a per-person arrival-confidence producer in the person layer: log-likelihood-ratio fusion counted once per independent evidence group, emitting an evaluation record per arrival episode; it actuates nothing. D4 is the Security-owned auto-open consumer (the lockout plan's Phase 2 `AutoOpenController`, re-based on D3's confidence instead of a speed rule), live only after the training arc graduates its threshold. D5 is config-only phone setup. Wigton portability comes from the registry (cover device class, ratgdo provider) and is inert until a local controller exists.

---

## 1. Institutional context verified

### 1.1 Placement: where does this lie? (operator question, answered with evidence)

Verdict: **the orchestrator's hypothesis holds, with two refinements.**

| Piece | Owner | Evidence |
|---|---|---|
| "P's car is arriving" (graded confidence) | **Person layer** (PersonCoordinator), new pure module `arrival_approach.py` at the integration root beside `arrival_edges.py` | It is an F5 fact. The F5 producers all live in the person/presence layer: `presence.py:5719-5725` (`source=geofence`, "the one F5 ingest"), `person_coordinator.py:1218-1225` (`source=ble`), `presence.py:5980-5987` (`camera_face`), all through `signals.dispatch_person_arriving` (`domain_coordinators/signals.py:25-80`). PersonCoordinator already resolves each person's trackers and Bermuda area (`person_coordinator.py:1847-1884`). Shared edge rules already live in `arrival_edges.py` (`live_arrival_slug` :58, `stale_source_arrival` :73, `really_away` :123, `bermuda_arrival_into` :192). |
| Open / close the door, safety nets, target false-open rate | **Security Coordinator** | Both garage writers today are SC: lockdown close `security.py:1896`, sweep close `security.py:2040`. Garage ownership: `cover_ownership.py:31` (`garage`/`gate` device class) + configured list `CONF_SECURITY_GARAGE_ENTITIES` (`const.py:4299`). The lockout arrival release, the suspicious-arrival hold and the camera_face corroboration gate are SC (`security_lock_regime.py`). Manual §5.5 / ~:728: access is a consumer decision; "a face name alone never unlocks". Policy in the consumer. |
| Learned threshold, labels, graduation, priors | **Training arc** (DECISION-TRAINING-MODE-1, Coordinator Manager) | Operator split it 12-20. Not this plan. |

Refinement 1: **D3 must NOT emit on `SIGNAL_PERSON_ARRIVING`.** That signal is a binary home edge with live access and HVAC consumers (lock regime release P2, HVAC pre-arrival, SC expected-arrival). A probabilistic "maybe arriving" on it would release lockouts and pre-cool on guesses. D3 exposes a read API on the person layer plus its own record stream (§9). Refinement 2: **D1 and D2 need no person-layer producer at all.** Empty-garage close reads garage occupancy + door state; departure close reads door state + vehicle exit + the person's own departure edge. Both are SC-only. So the safe-direction value ships without touching identity.

Camera vehicle detections are body-class evidence (no identity, F4-adjacent, not F5). Per the identity model they may corroborate a person's arrival but never stand alone for access (§5.5(a) shape).

### 1.2 Contradiction found (code wins; card fix for the orchestrator)

Card `why` says the proximity distance/direction sensors are "read by no URA code". **Wrong.** `security_lock_regime.py:432` (`_distance_sensors`), `:669`, `:2456` read `CONF_SECURITY_LOCKOUT_DISTANCE_SENSORS` (`const.py:4347`) for the P5 lockout-release crossing, with `distance_to_metres` (:139) and radius `GARAGE_LOCKOUT_APPROACH_RADIUS_M` 1500 (`const.py:4357`). Direction-of-travel is indeed unread. Card text should be corrected.

### 1.3 Prior-art scan: REUSE or BUILD per piece

| Piece | Verdict | Existing symbol |
|---|---|---|
| Garage cover identification | REUSE | `cover_ownership.is_security_owned_cover` / `_by_registry` (`cover_ownership.py:66,83`), `CONF_SECURITY_GARAGE_ENTITIES` |
| Sweep hold-off stamp | REUSE design | lockout plan §8 step 3a: `garage_close_holdoff_until[D]` public setter on SC, read by the sweep before any garage close. Not built (grep `holdoff` in `security*.py` = 0). Built in D1. |
| Sweep close site | REUSE (edit) | `security.py:2026-2047` garage loop in `_evaluate_lock_check` |
| Retry cap on close | REUSE | `_lock_retry_allows` (`security.py:~1935`) |
| Garage occupancy for "nobody in garage" | REUSE | the garage room's URA occupancy + ratgdo/garage motion providers (`const.py:6993-7005`); camera person in the garage via census. No new sensor. |
| Vehicle evidence | REUSE | perimeter vehicle sensors (`perimeter_alert.py:1134-1140`), car bucket `exterior_track_linker.py:93`. Resolved through registry/config, never names. |
| Person approach inputs | REUSE | proximity distance (`security_lock_regime.py:432`, unit conversion :139), `device_tracker` lat/lon/speed/accuracy, Bermuda home edge (`presence.py:5719`), `arrival_edges.really_away` / `stale_source_arrival` |
| Arrival episode, once-per-episode, Store persistence, boot blackout, no-entry NM, shadow log | REUSE design | lockout plan §6.2 / §6.2a M5 (`AutoOpenController`, `security_auto_open.py`, never built) |
| Optimizer cannot move a garage | REUSE (shipped) | `coordinator.py:1793-1796` ownership veto |
| Fusion scorer (log-LR over independence groups) | **BUILD** | grep `likelihood\|log_odds\|llr` in the package: no fusion scorer for arrivals. New pure module `arrival_approach.py`. |
| Departure fast-close | **BUILD** (small) | no departure-close exists (card; grep `close_cover` = 2 sites, both SC) |
| Per-evaluation record schema | **BUILD**, shape agreed with training (§9) | none |
| Threshold / graduation | **NOT HERE** | training arc |

Constants/knobs grep (`const.py`): `AUTO_OPEN_*`, `GARAGE_EMPTY_CLOSE*`, `GARAGE_OPEN_*` = 0 hits; the lockout plan named `AUTO_OPEN_*` but none were built. All knobs in §7 are NEW except those marked REUSED.

### 1.4 Prior plans and memory consulted

- `PLANNING_sc_garage_remote_lockout.md`: Phase 1 shipped (`security_lock_regime.py` exists); Phase 2 auto-open never built; its INV-1/INV-1A/INV-1B, gates and knobs are reused, not redesigned. Its marginal verdict ("release-only wins on margins") is superseded by the operator's 12-20 explicit ask and the departure-close value.
- `AUDIT_arrival_to_garage_open_gap.md`: person→home edge precedes the Garage A open by median 19 s (min 1.9, 6 of 27 under 10 s); the edge is BLE-led at this house.
- `PLANNING_ble_seen_at_home_arrival.md` + presence §1 "Arrival sources": `source=geofence` IS the Bermuda-seen arrival on a BLE-tracked person; `source=ble` is a 8-41 s later duplicate.
- `PLANNING_prearrival_near_home_zone.md`: near-home zone idea for HVAC; not reused (proximity distance gives the same fact).
- Memory: identity model F1-F5, registry-not-names, no-shadow-mode, measure-before-build, fire-check, portability, marginal-benefit.

### 1.5 Config-first

- D1/D2: no setting closes an empty garage today except the sweep interval (`CONF_SECURITY_LOCK_CHECK_INTERVAL`, `const.py:4307`). Shortening it closes faster but blindly (no occupancy check, closes on an unloading car): not a fix.
- D5 is entirely config (phone settings). Some arrival value may come from D5 alone (5 s GPS in the home ring), which only changes D3's inputs, not the need for the consumer.

---

## 2. Marginal-benefit decomposition (pushback, read before approving)

1. **Close side carries most of the security value** (an open garage for up to 60 min, 14 sweep closes in 30 days per the card). D1 alone captures it. Ships first, no training dependency.
2. **The simplest open that works:** the Bermuda home edge for a BLE-tracked resident already arrives a median 19 s before the human presses the remote. Opening at that edge, when the same person has recent in-car evidence and was really away, is the "wait a second for house Bluetooth" version the operator described. Fusion's margin over it is (a) people without IRK/Bermuda coverage, (b) earlier lead from GPS. **Recommendation: D3 scores everything, but D0 must report what fraction of arrivals the BLE-edge-plus-in-car rule alone covers. If that fraction is high, D4 v1 gates on that rule plus the fused score, and early GPS-only opening stays parked** (revival: D0 or the training ledger shows BLE-edge lead under the driver's tolerance in >20 % of arrivals).
3. **Ingredient risk of D4:** a new barrier-OPEN writer, phone-stream dependence, rare-fire path, restart seams, and a second closer (the auto-close after no entry). The training gate and Tier 3 are the price; they are evidence of risk, not a discount.
4. **Cameras (plate/model/colour):** parked unless D0 shows vehicle detections land before the BLE edge. Live latency of Protect/Frigate car detections at the driveway is unmeasured.

---

## 3. Falsifiable invariants

- **INV-G1 (one opener):** in the whole integration the only reachable call that raises a garage cover (`cover.open_cover`, `cover.toggle`, `cover.set_cover_position`) is `AutoOpenController._fire_open()`. Falsify: any other reachable path (SC lockdown/sweep/hazard, `automation.py`, `hvac_covers.py`, optimizer, NM actions, D1/D2 closers).
- **INV-G2 (open is gated by a graduated threshold):** `_fire_open()` issues an open only if, re-checked after its last `await`: auto-open enabled; SC enabled and not in observation; training reports `graduated=True` for `garage_open` at this house; the person's D3 confidence for a FRESH episode ≥ the effective threshold; the minimum-signal rule holds (default: ≥1 in-car-evidence group fired); the episode has produced no open (persisted, survives restart/reload); door reads `closed`; no active security alert / recent lockdown; house-state gates of the lockout plan INV-1A. Falsify: any reachable state that opens with one false, or two opens in one episode.
- **INV-G3 (no close onto a person or car):** no URA-issued `cover.close_cover` on garage D (D1, D2, D4 auto-close, and the sweep after D1) is sent while D's garage has occupancy evidence (room occupied, garage motion/presence on within `GARAGE_CLOSE_CLEAR_S`, camera person in the garage) or while a vehicle-in-motion detection at D's camera is active; re-checked after the last `await`. Falsify: a legal config where a close is sent with any of those true. Lockdown close (`security.py:1896`) is outside INV-G3 by default (operator PICK Q3).
- **INV-G4 (sweep never fights an intended open):** no sweep close on D while `now < garage_close_holdoff_until[D]`. Falsify: a sweep tick inside the hold-off that closes D.
- **INV-G5 (fusion counts each independent source once):** the D3 score's per-person evidence is a sum over independence GROUPS, max one contribution per group per episode; Places and any other re-geocode of the same fix are in the phone-GPS group; iCloud3 on the same phone is its own group with a D0-measured correlation discount (or merged into phone-GPS if D0 cannot measure it). Falsify: a fixture where the same fix enters twice and the score rises.

---

## 4. Producer and consumer checks

### 4.1 Values and their producers

| Value | Producer | Dependencies, health today |
|---|---|---|
| Garage occupied / clear | garage room occupancy + motion providers + census | Garage A contact `openclose_zigbee_garageadoor1_contact` looks stuck `on` (gap audit caveat); Garage B contact suspect. D0 must report live health of every occupancy input per garage. Dead sensor = faulty (memory): treated as NOT clear (hold, never close). |
| Door state | `cover.konnected_f0f5bd523b00_garage_door` (A), `cover.ratgdov25i_dbfe2a_door` (B) | both `device_class: garage` (lockout plan, verified 11-07; D0 re-reads) |
| Departure fact | person `home → not_home` edge (`arrival_edges` shape) + vehicle exit detection + door open→ (no close) | departure edge latency unmeasured; D0 measures |
| Arrival confidence (D3) | `arrival_approach.score(person, episode)` | inputs in §4.2; each with D0-measured LR |
| Threshold, graduated | training arc | not built |

### 4.2 D3 evidence groups (independence is the design)

| Group | Signals in it | Notes |
|---|---|---|
| Phone GPS | HA app lat/lon/speed/course, proximity distance + direction (derived from the same fix), Places | one group: proximity and Places re-read the same fix |
| iCloud3 | Find My location, Waze ETA, towards/away | separate pipeline, same phone: D0 measures correlation; default merged into Phone GPS until measured |
| In-car | Android BT-connected-to-car, `android_auto`, Activity in_vehicle/Automotive, iOS Shortcut CarPlay `input_boolean` | the "it's the CAR" evidence; the minimum-signal default requires this group |
| House BLE | Bermuda/IRK home edge (`presence.py:5719` path) | the "wait a second" confirm; independent radio, identity-bearing |
| Camera vehicle | driveway/garage camera car detection | no identity; corroborator only |
| Network | Wi-Fi join | slow; corroborator only |
| Car telematics | `lock.2025_cx_90_phev_*` / car tracker | latency unknown; D0 checks |

### 4.3 Fire check (every producer in scope)

D0 counts, per input, events in 30 days around real arrivals and near-home non-arrivals; any input at 0 is a finding (e.g. iPhone Activity sensors are believed disabled; the card says enable them). Each new producer (D3 records, D1/D2 closes) ships a zero-fire trip-wire: anomaly → NM when ≥3 garage arrivals (door-open events with a resident edge) occur in 7 days and D3 emitted 0 records, or D1 issued 0 closes while the sweep closed ≥2.

### 4.4 Consumers and forward trace

| Value | Consumer | Class |
|---|---|---|
| D3 record stream | training arc ledger (trust, offline calibration); D4 (trust: access); a display sensor attribute | access consumer is D4 only |
| D3 confidence | D4 `_fire_open()` | access (policy in D4) |
| Hold-off stamp | sweep (`security.py:2026`) | trust |
| Garage clear | D1, D2, D4 auto-close, sweep (after D1) | safety |

Forward trace: D3 → D4 → `cover.open_cover` → door opening → no-entry timer → auto-close or NM. D3 must also reach the training ledger or the threshold never graduates (D4 never acts) — that silent-starvation path is covered by the D3 zero-fire trip-wire.

### 4.5 Emission-site enumeration (re-run by the reviewer, do not trust)

`git grep -n "close_cover\|open_cover\|set_cover_position\|cover.toggle" custom_components/` today: garage-capable writers are `security.py:1896` (lockdown close), `security.py:2040` (sweep close); `automation.py:2877/2974/3022/3106` and `hvac_covers.py:665/693` are filtered from garages by `cover_ownership`; `coordinator.py:1793` vetoes optimizer intents. After this arc: + D1 close, D2 close, D4 open, D4 no-entry auto-close. All four new sites live in one module (`security_garage_auto.py`) through one helper `_issue_garage_command(door, service, reason, record_id)` that applies INV-G3 (close) or INV-G2 (open).

---

## 5. Deliverables

### D0: Measurement probe (read-only; go/no-go) — no code
One script over the Madrone recorder (30 days) + URA DB, run by ura-prober. Outputs a report `docs/planning/AUDIT_garage_arrive_depart_d0.md`.
- Arrivals: each Garage A/B open by a resident (remote, wall, app) with a resident home edge in [-600 s, +60 s] = labelled arrival. Non-arrivals: resident within 1.5 km, moving, no garage open in 10 min (drive-pasts, walks, neighbour visits).
- Per input in §4.2: fired rate on arrivals (TPR) and non-arrivals (FPR), lead time vs door open, update cadence inside 2 km, staleness; per-group LRs; pairwise correlation of phone GPS vs iCloud3.
- Departures: door open→close vs resident departure edge vs camera vehicle exit; how often the door stays open after the car leaves, and for how long.
- Garage occupancy inputs: live health per garage (stuck/dead).
- Coverage: fraction of arrivals covered by "BLE home edge + in-car evidence" alone (§2 item 2).
- Computed false-open rate per minimum-signal rule at a sweep of thresholds; proposed day-1 prior for the training arc.
- **Go/no-go:** D1/D2 go if garage occupancy has ≥1 healthy input per door (else operator fixes hardware first). D3/D4 go if some rule reaches ≤1 false open per month at ≥70 % arrival coverage on Madrone data; otherwise D3 ships as display/ledger only and D4 parks with a revival trigger.
- **Discriminates:** a per-input table with nonzero arrivals AND non-arrivals; an input with 0 non-arrival rows means the non-arrival definition failed, not a perfect signal.

### D1: Empty-garage close + sweep hold-off (absorbs SC-SWEEP-CLOSES-OPEN-GARAGE-1) — Tier 2-DB (3 reviews)
New `domain_coordinators/security_garage_auto.py`, `GarageAutoController` owned by SC. When door D reads `open` and D's garage is clear for `GARAGE_EMPTY_CLOSE_MIN` (timer restarts on any occupancy/motion/vehicle), issue `cover.close_cover` via `_issue_garage_command`. Adds `garage_close_holdoff_until[D]` (public setter on SC) and the sweep reads it and INV-G3. Read-back after `GARAGE_CLOSE_READBACK_S`; failure → retry cap reuse → NM.
- **Verify:** open + clear for N min → one close; open + garage motion at N-1 min → no close, timer restarts; dead occupancy input → never closes, NM once; sweep inside hold-off → no close; sweep with garage occupied → no close.
- **Discriminates:** `test_sweep_respects_holdoff` fails if the stamp is set but the sweep loop at `security.py:2026` is not edited; `test_no_close_when_occupancy_input_unavailable` fails on a fail-open build.
- **Test:** `test_empty_garage_closes_after_dwell`, `test_motion_restarts_dwell`, `test_no_close_when_occupancy_input_unavailable`, `test_sweep_respects_holdoff`, `test_sweep_skips_occupied_garage`, `test_close_rechecks_clear_after_await`, `test_kill_switch_off_no_close`, `test_observation_mode_logs_would_close`.
- **Live:** next real departure that leaves a door open: a `close` row with reason `empty_garage` within `GARAGE_EMPTY_CLOSE_MIN + 1` min; sweep close count over the following week falls (DB row count, not prose).

### D2: Departure fast-close — Tier 2-DB (same release as D1 if D0 allows)
Same controller. Resident departure edge (`home → not_home`, `stale_source_arrival` guard reused for symmetry) OR camera vehicle exit at D's camera, AND door D open, AND D's garage clear → close after `GARAGE_DEPART_CLOSE_S` (shorter than the empty dwell). Does not need D3.
- **Verify:** car leaves, phone departs → close within `GARAGE_DEPART_CLOSE_S`; departure of a walker with the garage open and occupied → no close; second car still in the garage with a person → no close.
- **Test:** `test_departure_edge_fast_close`, `test_vehicle_exit_fast_close`, `test_departure_with_occupied_garage_no_close`, `test_stale_source_departure_ignored`.
- **Live:** one controlled departure: close row reason `departure` with the triggering inputs logged.

### D3: Arrival-confidence producer — Tier 2 (no actuation), plus D0 gate
`arrival_approach.py` (pure scorer: groups, LRs, episode logic, no hass imports beyond types) + wiring in `person_coordinator.py` (subscribe to the person's resolved trackers, in-car entities from per-person config, Bermuda edge, vehicle sensors). Per person, per episode (opens on approach within `AUTO_OPEN_APPROACH_RADIUS_M` after `really_away`, closes at home edge + `AUTO_OPEN_EPISODE_CLOSE_S` or turn-away), recompute score on every input change; emit one evaluation record per change of the max score bucket and one final record at episode close (§9). Read API `PersonTrackingCoordinator.get_arrival_confidence(person) -> (score, episode_id, groups_fired)`. Per-person in-car entities: options flow field `CONF_PERSON_IN_CAR_ENTITIES` (multi-entity selector; registry-resolved, never name-guessed).
- **Verify:** a hand-built fixture from a real D0 arrival yields a monotonically rising score crossing the D0 threshold before the door-open time; drive-by and walk-up fixtures stay below; duplicating the phone fix through Places changes nothing (INV-G5).
- **Test:** `test_score_real_arrival_fixture`, `test_driveby_fixture_below_threshold`, `test_walkup_fixture_below_threshold`, `test_places_adds_zero`, `test_icloud_merged_until_measured`, `test_one_contribution_per_group`, `test_no_emit_on_signal_person_arriving`, `test_episode_requires_really_away`.
- **Live:** the next real resident arrival writes a record stream ending in a final record whose `door_opened_by` = manual and whose per-signal vector is non-empty (sentinels-only = broken).

### D4: Auto-open consumer + safety nets — **Tier 3** (4 reviews + framing G + operator checkpoint)
The lockout plan's `AutoOpenController` (§6.2/6.2a there) re-based on D3, in `security_garage_auto.py`, opener path through `_issue_garage_command`. Gates: INV-G2. After open: stamp hold-off (INV-G4); no-entry timer `AUTO_OPEN_NO_ENTRY_S` → if the garage is clear, auto-close (INV-G3) and NM HIGH; if occupied, NM only. Release the lockout first when engaged (existing regime release path, no new lock writer). Per-house target false-open rate is the consumer's policy, handed to training as the target (§9).
- **Verify:** graduated=False → never opens, still logs "would_open"; graduated=True, score ≥ threshold, in-car fired → one open; restart mid-episode → no second open; active alert → no open; no entry → auto-close with garage clear.
- **Discriminates:** `test_not_graduated_never_opens` fails if the build reads the threshold but not the flag; `test_only_one_module_raises_garage` drives every SC path and the optimizer with a recording `async_call` (behavioural, not a grep).
- **Test:** above + lockout plan D6 list (`test_no_second_open_across_reload_mid_episode`, `test_store_load_failure_blocks_open`, `test_no_open_during_active_alert`) + config-extreme tests (threshold 0, threshold 1, required-signals empty).
- **Live:** with graduated=True on one person, next arrival: open row with record id, signals fired, score, threshold, and the door's `opening` state within 3 s of the decision; no-entry path proven in-suite (README says so).

### D5: Phone setup (config only, no code)
Android: High Accuracy Mode limited to the home ring AND car Bluetooth; Bluetooth Connection sensor enabled, car name visible; `android_auto` enabled. iOS: Activity sensor enabled; Shortcuts personal automation on CarPlay/car-BT connect → `input_boolean.<person>_in_car` on/off. Operator runbook section in the README; D0 re-run after D5 refreshes the in-car LRs.
- **Live:** each enrolled phone shows its in-car entity flip on during one drive.

### Portability (all deliverables)
Garage doors from `CONF_SECURITY_GARAGE_ENTITIES` or `cover_ownership` device class; occupancy from the garage room's config; cameras from the camera resolver/registry. Wigton: no garage cover → controller inert, one INFO at setup, no NM. No entity-id string tests.

---

## 6. Sequencing and tiers

D0 → D1+D2 (one Tier 2-DB release) → D3 (Tier 2) → training arc graduates → D4 (Tier 3, operator checkpoint before deploy). D5 any time; best before D0's re-run. D1/D2 do not depend on training. Whole arc: **Tier 3** because D4 is an access decision on a barrier; D1/D2 are elevated Tier 2-DB (new closer + sweep change, safety direction but a close-onto-a-person failure mode).

---

## 7. Knobs (every number)

| Knob | Default | Rung | Why / kill |
|---|---|---|---|
| `CONF_GARAGE_AUTO_CLOSE_ENABLED` | off until D1 live check, then on | 3 Switch, options-backed | OFF = no D1/D2 closes |
| `GARAGE_EMPTY_CLOSE_MIN` | 5 (D0 may move) | 3 Number | household tunes by feel; 0 = D1 off |
| `GARAGE_DEPART_CLOSE_S` | 60 | 3 Number | 0 = D2 off |
| `GARAGE_CLOSE_CLEAR_S` | 120 | 1 | how long motion must be quiet; safety bound |
| `GARAGE_CLOSE_READBACK_S` | 30 | 1 | protocol window |
| `CONF_SECURITY_AUTO_OPEN_ENABLED` | off | 3 Switch, options-backed (REUSED name from lockout plan §7) | kill |
| `CONF_SECURITY_AUTO_OPEN_PERSONS` | `[person.oji_udezue]` | 2 (REUSED name) | allowlist; empty = inert |
| `GARAGE_OPEN_REQUIRED_SIGNALS` | `in_car` | 2 | minimum-signal rule; empty list = score only (config-extreme tested) |
| `GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH` | 1 | 2 | the one number the operator sets; handed to training |
| `GARAGE_OPEN_MIN_CONFIDENCE` | unset = learned | 3 Number | override only; shows the learned value |
| `AUTO_OPEN_APPROACH_RADIUS_M` | 1500 (= `GARAGE_LOCKOUT_APPROACH_RADIUS_M`, REUSED value) | 3 Number | episode start ring |
| `AUTO_OPEN_EPISODE_MAX_S`, `AUTO_OPEN_EPISODE_CLOSE_S`, `AUTO_OPEN_SWEEP_HOLDOFF_S`, `AUTO_OPEN_POST_LOCKDOWN_BLOCK_MIN`, `AUTO_OPEN_MIN_AWAY_MIN` | 900, 120, 900, 30, 15 | 1 (REUSED names/values from lockout plan §7) | safety bounds |
| `AUTO_OPEN_NO_ENTRY_S` | 180 | 3 Number (REUSED) | 0 = no no-entry action (not recommended) |
| `AUTO_OPEN_MIN_SPEED_KMH` | 20 | 1 | now one LR input, not the trigger |
| `ARRIVAL_APPROACH_LR_TABLE` | D0 values | 1 | fitted coefficients; changing them needs review (overridden per house by training priors) |

`GARAGE_TRAINING_MIN_ARRIVALS` / `_MAX_DAYS` from the card move to the training arc (`TRAINING_MIN_LABELLED_EVENTS` / `TRAINING_MAX_DAYS`).

---

## 8. Non-goals

- Any garage outside Madrone until a local controller exists (Wigton ratgdo/gdoblaq is an operator hardware task).
- Plate / model / colour recognition (parked; revival: D0 shows camera vehicle detection ahead of the BLE edge in ≥30 % of arrivals with ≤2 s latency).
- "Closed by a set time daily" (Omonele's ask): that is the sweep / a schedule, not arrival logic; separate card if wanted.
- Front door, side doors, locks other than the existing lockout release.
- Threshold learning, labelling, graduation, cross-house priors (training arc).
- Any change to `SIGNAL_PERSON_ARRIVING` or its consumers.
- A close actuator on NM buttons.

---

## 9. Seam with training mode (DECISION-TRAINING-MODE-1)

**This arc emits** one record per evaluation, on dispatcher signal `SIGNAL_DECISION_EVALUATED` (NEW, `domain_coordinators/signals.py`), payload a frozen dataclass `DecisionEvaluation` with `to_signal()/from_signal()` (same pattern as `PersonArrivingPayload`):

| Field | Meaning |
|---|---|
| `decision` | `"garage_open"` (D3/D4) or `"garage_close"` (D1/D2) |
| `decision_id` | episode id (uuid), stable across the episode's records |
| `seq`, `final` | record order; `final=True` once at episode close |
| `ts` | UTC epoch |
| `house` | config entry id of the house |
| `subject` | `person.*` (open) or garage cover entity (close) |
| `target` | garage cover entity |
| `signals` | `{signal_key: {"group", "value", "fired", "age_s"}}` |
| `confidence` | fused score in [0,1] (open) / `null` (close) |
| `threshold_used`, `threshold_source` | value and `learned` / `prior` / `override` / `none` |
| `action` | `none` / `would_open` / `opened` / `closed` / `blocked:<gate>` |
| `action_context_id` | HA `Context.id` of URA's own cover call, so training can tell a URA open from a manual open |

This arc does NOT persist records (training owns the ledger and writes through the DB `_write_queue`, batched). It keeps an in-memory ring (last 50) for a diagnostic sensor attribute (unrecorded).

**This arc consumes** `get_decision_threshold("garage_open", house) -> ThresholdInfo(threshold: float | None, graduated: bool, source: str)` from the training arc. D4 treats `None`, a missing provider, or any exception as `graduated=False` (fail closed). It passes `GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH` to training as the target via the same API (`register_decision("garage_open", target_false_actions_per_month=...)`).

**Training owns** labels (manual opens via door-state + non-URA context, missed predictions), the per-signal reliability ledger, threshold derivation, graduation, priors from D0. If the training plan names the signal or API differently, the training plan's names win and this section is rewritten (one clean doc rule).

---

## 10. Open operator questions (PICK)

- **Q1 — D4 v1 trigger.** A: open at the house-BLE home edge when in-car evidence fired and the fused score passes (driver waits a few seconds, smallest risk). B: open earlier on GPS fusion alone when the score passes. **Recommend A**; B revives if the training ledger shows the BLE edge is too late in >20 % of arrivals.
- **Q2 — D1 default on or off at ship.** A: ON after the D1 live check (one real departure closes correctly). B: OFF, operator turns it on. **Recommend A** (no shadow mode; safe direction).
- **Q3 — Lockdown close (`security.py:1896`) and garage occupancy.** A: leave lockdown blind (security priority, photo eyes remain). B: apply INV-G3 to lockdown too. **Recommend B**: a lockdown closing on a person is the worse failure, and the photo eye does not see a person standing beside the track.
- **Q4 — iCloud3.** A: install for iPhones as a second location group (90-day re-auth burden). B: skip; rely on HA app + D5. **Recommend B** until D0 shows HA-app iPhone cadence inside 2 km is the binding limit.
