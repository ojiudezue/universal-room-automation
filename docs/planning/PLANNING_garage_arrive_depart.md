# PLANNING: Garage arrive / depart automation (GARAGE-ARRIVE-DEPART-AUTO-1)

**Card:** GARAGE-ARRIVE-DEPART-AUTO-1 (thread security). **Status:** plan **rev 2**, 2026-12-20. Rewritten (not layered)
to fix every CRITICAL and HIGH finding, and the plan-text MEDIUMs, from three Tier-3 plan reviews:
`docs/planning/reviews/PLAN_REVIEW_garage_training_completeness_2026_12_20.md` (ids prefixed **K-**),
`..._buildprediction_2026_12_20.md` (**B-**), `..._goal_fidelity_2026_12_20.md` (**G-**). Disposition table at the end.
Rev 1 is in git history (commit before this one); it is not a build spec. Not built.
**Sibling arc:** DECISION-TRAINING-MODE-1, `PLANNING_decision_training_mode.md`. The seam (§9) is word-for-word identical
in both plans.
**Base:** develop @ 2e5fd6dce (reviews) merged.

**Charter (operator, 2026-12-20, verbatim from the card).** "How easy to build approach-driven garage opener/closer: car
speed vs walking, close promptly after leaving home zone with redundant signals (BLE, GPS, vision, network)." "The phone
will be all we have in some cases... cannot rule that out or we will never build this... each weak but all together
gives high confidence... calculate the probabilities of false positive if we layer these... specify the minimum signal
necessary (with a default) so operators can calibrate." "We have to set a reasonable default. Maybe measured per house
during training mode. We don't want operators to have to guess." "We could even use exterior approach cams (model,
color, lpr) if we process fast." Omonele (Wigton): recognise her car, open and close as it leaves and comes back, closed
by a set time daily. Standing: no shadow modes; registry, never names; portability.

**Reads.** Card, SC-SWEEP-CLOSES-OPEN-GARAGE-1, `AUDIT_arrival_to_garage_open_gap.md`, the ura-arc skill,
`PLANNING_sc_garage_remote_lockout.md` (§1-2, 4.4, 5.1, 6.2-6.2a, 7, 8), `SENSOR_FLEET_CLASSES.md` (in full, by the
planner), `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`, `IDENTITY_FUSION_CAMERAS_MANUAL.md` and `SECURITY_COORDINATOR.md`
(each read in full for rev 2 by a read-only prober, findings in §1.5; the planner grep-verified the facts it relies on).
Code read: `coordinator.py:1284-1440` (rule reversal watch), `:1755-1800` (room-rule executor, climate honesty note,
garage block), `const.py:5228-5265`, `ura_context.py:54-95`, `arrival_edges.py:73-135`, `cover_ownership.py` function
list, `rule_compiler.py:70,312`, `optimization.py:4597-4600`, `security.py:2287-2290`,
`camera_stream_health.py:1551`, HA `helpers/entity.py:82,1237`. HA MCP and the Samba mount were down: nothing live was
re-verified for rev 2; every live fact below is either cited from an earlier dated read or assigned to D0.

---

## 0. Shape

Close first, open last. **D0** measures (read-only probe). **D1** closes an empty open garage and owns every URA garage
command through one helper (the sweep and lockdown route through it too). **D2** closes fast when the person who left
through that door has really departed. **D3** is a per-person arrival-confidence producer in the person layer; it
actuates nothing. **D4** is the Security-owned auto-open consumer, live once the calibrator graduates `garage_open`.
**D5** is phone setup (config only). Phone-only arrivals can open: the minimum signal is in-car evidence carried by the
phone; house Bluetooth is a strong input, not a requirement (Q1).

---

## 1. Institutional context verified

### 1.1 Placement
| Piece | Owner | Evidence |
|---|---|---|
| "P's car is arriving" (graded) | Person layer, new pure module `arrival_approach.py` beside `arrival_edges.py`; wiring in `person_coordinator.py` | F5 fact. F5 producers: `presence.py:5719-5725` (geofence), `person_coordinator.py:1218-1225` (ble), all via `signals.dispatch_person_arriving`. Camera arrival is now one interior-only producer, gated off (presence doc line 110). |
| Open / close, safety nets, target rate, allowlist | Security Coordinator (`GarageAutoController`, new `domain_coordinators/security_garage_auto.py`) | Today's garage writers are SC: lockdown close `security.py:1896`, sweep close `security.py:2040`. Policy in the consumer (manual §5.5). |
| Episodes, labels, threshold, graduation, LR table, storage | Calibrator (training arc, CM-owned) | Seam §9. |

D3 does **not** emit `SIGNAL_PERSON_ARRIVING` (binary edge with lockout P2 and HVAC consumers). Subscribers today:
`security.py:949`, `hvac.py:1558`. Guard test in D3.

**Identity model.** This plan consumes F1 (person home / away edges, departure) and produces an F5-class graded value
("P is arriving") for one access consumer (D4). Consumer classes: D4 is an access actuator; its policy (score ≥ learned
threshold, minimum signal, gates) lives in D4. D3's display attribute is display class. Camera vehicle detections carry no
identity (body evidence); they corroborate and never stand alone (manual §5.5; F4 never feeds an access consumer alone).

### 1.2 Contradiction found (code wins)
The card said the proximity sensors are read by no URA code. Wrong: `security_lock_regime.py:432/669/2456` read
`CONF_SECURITY_LOCKOUT_DISTANCE_SENSORS` for the P5 release. Direction of travel is unread. (Card already carries the
correction, `proximity_correction_2026_12_20`.)

### 1.3 Prior-art scan: REUSE or BUILD
| Piece | Verdict | Existing symbol |
|---|---|---|
| Garage cover identification | REUSE, and **switch callers to the configured-first variant** | `is_security_owned_or_configured_cover` (`cover_ownership.py:127`). Today the room-rule block (`coordinator.py:1793-1796`) and `automation.py:2794` use the device-class-only `is_security_owned_cover` (fails open, `cover_ownership.py:82`), and `automation.py:1268` the registry-only variant (`:66`). D1 moves all three to `is_security_owned_or_configured_cover`. |
| Optimizer cannot move a garage | REUSE (shipped) | `optimization.py:4597-4600` (`_check_safety_denylist`) and the SC veto `security.py:2287-2290` (`honor_optimizer_intent`), both `is_security_owned_or_configured_cover`. |
| Room-rule executor garage block | REUSE + EXTEND | `coordinator.py:1790-1800` blocks `cover.*` on a garage. D1 extends it to `button`/`switch`/`cover` entities on the **same registry device** as an SC-owned cover. |
| Room-rule chained routes (automation / scene / script) | Documented residual | `rule_compiler.py:70` `_ANY_ENTITY_DOMAINS`; same hole as the climate honesty note `coordinator.py:1758-1768`. |
| Sweep hold-off stamp | REUSE design, BUILD | lockout plan §8 step 3a (`garage_close_holdoff_until[D]`); grep `holdoff` in `security*.py` = 0. |
| Sweep / lockdown close sites | REUSE (edit: route through D1's helper) | `security.py:2026-2047`, `security.py:1890-1900` |
| Retry cap | REUSE | `_lock_retry_allows` (`security.py:~1935`); SECURITY-LOCK-SWEEP-RETRY-CAP-1 shipped v5.108.6, so lockout-plan step 3a's sequencing condition is met. |
| Quarantine status of an input | REUSE | `camera_stream_health.input_room_quarantined(hass, eid)` (`camera_stream_health.py:1551`): true while any room quarantines the input (chatter, stuck, duty-cycle, P22). Its error path returns False; D1 wraps it fail-closed (error = not clear). |
| Garage occupancy inputs | REUSE (config) | the garage room's configured `motion_sensors`, `presence_sensors`, `occupancy_sensors`, room cameras, and `binary_sensor.<garage>_occupied`. (Rev 1 cited `const.py:6993-7005`; that is the chatter allowlist, not an occupancy source.) |
| Still-person capability | REUSE | `sensor_capability.py` (trust class / family); `SENSOR_FLEET_CLASSES.md` rules 1, 3 |
| Departure stale-source guard | **BUILD** (small) | `arrival_edges.stale_source_arrival` (`:73`) returns True only for a person reading `home` or a zone; it guards arrivals only. New mirror `stale_source_departure`. |
| Held-edge pattern | REUSE pattern | `number.ura_garage_lockout_arrival_hold` (5 s default) and the 10 s stale threshold (presence doc line 117) |
| Vehicle evidence | REUSE | perimeter vehicle sensors (`perimeter_alert.py:1134-1140`), `exterior_track_linker.py:93`, `camera_resolver.py` `_VEHICLE_SUFFIXES` (manual line 46); registry-resolved |
| Person approach inputs | REUSE | proximity distance (`security_lock_regime.py:432`, `distance_to_metres` :139), `device_tracker` attrs, `arrival_edges.really_away` (`:123`) |
| URA-command attribution | REUSE pattern, BUILD ledger in the calibrator | room-rule reversal watch `coordinator.py:1297-1400` judges by state because HA drops context after 5 s; `RULE_REVERSAL_IGNORED_STATES` / `RULE_REVERSAL_TARGET_STATE` (`const.py:5237,5243`, already includes `("cover","open_cover"): "open"`). Seam C4/C5. |
| Arrival episode, once-per-episode, write-ahead Store, boot blackout | REUSE design | lockout plan §6.2/6.2a (`AutoOpenController`, never built) |
| Fusion scorer | **BUILD** | grep `likelihood|log_odds|llr` = none for arrivals |
| Threshold / graduation / LR table | NOT HERE | calibrator (seam) |

Knob grep (`const.py`): `AUTO_OPEN_*`, `GARAGE_EMPTY_CLOSE*`, `GARAGE_OPEN_*`, `GARAGE_DEPART_*` = 0 hits. All §7 knobs are
NEW except those marked REUSED.

### 1.4 Prior plans: supersession (one clean doc per scope)
- **`PLANNING_sc_garage_remote_lockout.md`** stays the design of record for the lockout (Phase 1, shipped). This plan
  **supersedes** three of its items, on the operator's 12-20 ask: (1) **INV-1B** ("no code added by this cycle calls
  `cover.close_cover` on a garage", `:178`) is replaced by INV-G3/G6 here; (2) its parked **no-entry auto-close** (`:442`)
  is un-parked as D4's no-entry close; (3) its Phase 2 **shadow-with-exit-bar** (D7, `:85`, `:410-419`) is replaced by the
  calibrator's graduation. Its INV-1 (one garage-raising writer) and INV-1A (house-state gates, as amended by
  LOCK-RELEASE-ON-ARRIVING: ARRIVING no longer releases, presence ledger #35) carry over. Build commit adds a one-line
  pointer in the lockout plan header to this plan.
- **SC-SWEEP-CLOSES-OPEN-GARAGE-1** (card PICK A/B unresolved, `kanban.data.yaml:543-555`) is absorbed by D1. D1 implements
  option A (keep sweep-close, add hold-off + occupancy); posed as Q5.
- Lockout M6 residual ("whoever holds the operator's phone in a moving car opens the garage") restated in §3 as an
  accepted residual for reviewer D.
- `AUDIT_arrival_to_garage_open_gap.md`: person edge precedes Garage A open by median 19 s (min 1.9 s; 6 of 27 under 10 s).

### 1.5 Mandatory docs — what changed the plan
- **Presence state of play.** (a) Departure edges have **no** stale-source guard anywhere; the iPad blips (§10 #33: 78
  sub-second `not_home -> home` blips in 7 days, 49 with proximity at 0 ft) were measured on the arrival side only. The
  iPad was removed from `person.oji_udezue` on 11-15, so blips fire 0 today, but the guard must exist (another household,
  another tablet): BUILD `stale_source_departure` + a held-edge rule. (b) Chatter quarantine excludes an input from room
  fusion while it chatters, including the Garage A/B ratgdo inputs (doc line 550); whether S3a is live is unverified, so
  D1 reads quarantine per input regardless. (c) ARRIVING does not release the lockout (#35); any resident arrival (P2)
  does; P5 releases on a proximity crossing of the lockout radius. (d) Dead sensor = faulty equipment: holds, never
  releases (doc line 24). (e) Must not re-assert: #23, #33, #34, #35, #43 (no new BLE listener for speed).
- **Identity manual.** (a) Egress direction is biased to `exit` (10 of 19 graded right, all 9 misses were entries called
  exits, lines 1093-1095): **not** usable as the "entered the house from the garage" confirm. (b) Garage A's fused room
  camera pick is `room_cameras_empty` until the operator sets room cameras (line 893): config-first action. (c) Camera
  arrival sources fail closed and need an independent non-camera edge (lines 729-742): a camera vehicle can never open
  alone. (d) Plate / model / colour latency is undocumented (only that Protect exposes `license_plate`, line 41): D0
  measures it.
- **Security coordinator doc.** §7b and §7c still say "NOT deployed" (`:552`, `:577`, `:636`) though Phase 1 shipped in
  v5.108.1: doc drift, fixed in the D1 build commit. Optimizer garage veto text at `:628-629` matches code. Lockout
  release is direct with a 20 s read-back and is never suppressed by observation mode (`:568-575`).

### 1.6 Config-first
- D1/D2: the only setting that closes a garage today is the sweep interval (`CONF_SECURITY_LOCK_CHECK_INTERVAL`,
  `const.py:4307`); shortening it closes blindly. Not a fix.
- **Operator actions that improve this plan with zero code:** set Garage A's room cameras (still-person holder for D1);
  D5 phone setup.

---

## 2. Marginal-benefit decomposition
1. The close side carries most of the security value (14 sweep closes in 30 days, doors open up to 60 min). D1 alone
   captures it. Ships first, no training dependency.
2. The simplest open: score passes and in-car evidence fired. Fusion's margin is people without house Bluetooth
   (phone-only, Wigton) and earlier lead from GPS. D0 reports what fraction of arrivals each rule covers.
3. D4's ingredient risk: a new barrier-OPEN writer, phone-stream dependence, a rare-fire path, restart seams, a second
   closer. The calibrator, write-ahead persistence and Tier 3 are the price.
4. Cameras (plate/model/colour): parked behind a D0 measurement with a numeric revival trigger (§8); D0 now actually
   pulls those events, so the trigger can fire.

---

## 3. Falsifiable invariants

- **INV-G1 (one opener).** No URA-originated call can raise a garage door except `AutoOpenController._fire_open()`
  through `_issue_garage_command(door, "open_cover", ...)`. "Raise" covers `cover.open_cover`, `cover.toggle`,
  `cover.set_cover_position`, `cover.stop_cover` mid-close, and **any** `button.press` / `switch.*` / `cover.*` call on an
  entity whose registry `device_id` is the device of an SC-owned garage cover, and any `close_cover` that could move a
  door upward (INV-G6). Falsify list: SC lockdown / sweep / hazard, `automation.py:2877/2974/3022/3106`,
  `hvac_covers.py:665/693`, the room-rule executor `_execute_rule_action` (`coordinator.py:1717-1870`), the optimizer
  (`optimization.py:4597`, `security.py:2287`), NM actions, D1/D2/D4-close. **Documented residual:** a room rule that
  calls `automation.trigger` / `scene.turn_on` / `script.turn_on` on an HA automation that itself opens the garage
  (`rule_compiler.py:70`), same as the climate honesty note `coordinator.py:1758-1768`. Parked upgrade with trigger: block
  rule actions whose target automation/scene references an SC-owned garage device; revive on the first such rule seen in
  any house's rule set (D0 and the rule-save path count them). v1 supports **cover-class openers with discrete commands
  only** (INV-G6); a relay `switch`/`button` opener with no cover is inert, one INFO at setup.
- **INV-G2 (open is gated).** `_fire_open()` opens only if, re-checked after its last `await`: SC enabled, not in
  observation; `CONF_SECURITY_AUTO_OPEN_ENABLED` on; subject on the allowlist and bound to door D; calibrator
  `result("garage_open").state in {graduated, operator_accepted}` with a non-None threshold and matching `table_version`
  (seam C8); D3 score for a fresh episode ≥ threshold (or the operator override); `gate_fn` (minimum signal) holds; the
  episode has no open, **written ahead** (the Store save of `episode.opened = pending` is awaited before the service
  call; a `pending` entry on boot counts as opened); door D is healthy and reads `closed` (INV-G6); no engaged lockout on D
  (D4 calls no lock writer; P2/P5 release first); no active security alert and not within
  `AUTO_OPEN_POST_LOCKDOWN_BLOCK_MIN` of a lockdown; INV-1A house-state gates. Falsify: an open with any one false, or two
  opens in one episode across restart/reload.
- **INV-G3 (no close onto a person or car).** No URA `close_cover` on door D (D1, D2, D4 no-entry close, sweep, and
  lockdown unless its trigger is a security alert — Q3) is sent while: (a) any of D's garage occupancy inputs is on, or was
  on within `GARAGE_CLOSE_CLEAR_S`; (b) any of them is `unavailable`/`unknown` or quarantined
  (`input_room_quarantined`, error = quarantined); (c) D's garage has no still-capable input and the motion-only dwell
  `GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY` has not elapsed; (d) a vehicle detection at D's camera is active or cleared less than
  `GARAGE_VEHICLE_CLEAR_S` ago; (e) `now < garage_close_holdoff_until[D]` (stamped by a D4 open and by a manual open).
  Re-checked after the last `await`. Falsify: a legal config where a close is sent with any of (a)-(e) true.
- **INV-G4 (one closer at a time, nothing fights an intended open).** Every URA garage command goes through
  `_issue_garage_command`, which holds a per-door in-flight lock: no second command on D while D reads
  `opening`/`closing` or within `GARAGE_CLOSE_READBACK_S` of the last command. Sweep, lockdown, D1, D2, D4 all route
  through it. Falsify: two `close_cover` calls on D inside the read-back window, or any garage command not passing the
  helper.
- **INV-G5 (independent evidence counted once).** The D3 score sums at most one contribution per independence group per
  episode; groups are keyed per **physical device** (the tracker's registry `device_id`), so a second tracker becoming
  `person.source` cannot add a second phone-GPS contribution; Places and proximity re-read the same fix (same group).
  Falsify: a fixture where the same fix enters twice, or a source swap mid-episode, raises the score.
- **INV-G6 (a close never raises a door).** `_issue_garage_command` refuses any command on a door whose (a) cover entity's
  registry `platform` is not in `GARAGE_DISCRETE_COMMAND_PLATFORMS` (platforms verified from integration source to send
  discrete open and close, not a toggle pulse), or (b) state is not `open`/`closed` (unknown, unavailable, stuck in
  `opening`/`closing` past `GARAGE_TRAVEL_MAX_S`), or (c) configured position contact disagrees with the cover state.
  Refusal → NM once per door per day, the door is marked unhealthy, D1/D2/D4 inert on it. Falsify: a `close_cover` sent
  to a door reading `unknown`, or to a door whose platform is unverified.

Accepted residual for reviewer D (lockout M6): whoever holds an allowlisted person's phone in a moving, Bluetooth-
connected car can open that person's door. Mitigation is the gate set, not elimination.

---

## 4. Producer and consumer checks

### 4.1 Values and producers
| Value | Producer | Health today |
|---|---|---|
| Garage occupied / clear (per door) | D's garage room inputs + quarantine + still-capability | Garage A contact `openclose_zigbee_garageadoor1_contact` looked stuck `on` (gap audit); Garage B contact suspect; Garage A has no room cameras (manual line 893). ratgdo motion is motion-class. D0 reports per input health, quarantine time, still-capability. |
| Door state + health | the door's cover entity (A `cover.konnected_f0f5bd523b00_garage_door`, B `cover.ratgdov25i_dbfe2a_door`, read 11-07 as `device_class: garage`) + optional position contact | D0 re-reads device class, platform, command semantics (from integration source), and the state set each door emits (`opening` or a jump). |
| Departure fact | `person.*` `home -> not_home` edge, held `GARAGE_DEPART_EDGE_HOLD_S`, `stale_source_departure` false, bound to door D | latency unmeasured; D0 |
| Arrival confidence | `arrival_approach.score(signals, lr_table)` | inputs §4.2 |
| House entry from the garage (confirm) | per door `CONF_GARAGE_CONFIRM_ENTITIES` (garage→house door contact or the adjoining room's occupancy), registry-resolved | **unidentified today**; D0 names a candidate per door and fire-checks it on real arrivals (bar ≥ 90 %). Egress direction is not used (biased, §1.5). Fallback if none qualifies: seam C6 `unconfirmed` path; with no confirm entity there is NO no-entry close and no FALSE label (review A-H1: "no entry" is unknowable, so the walk-in-and-leave-it-open arrival must not page "nobody came in"); the unconfirmed-share page asks for a confirm entity. |
| Threshold, LR table, state | calibrator | not built |

### 4.2 D3 evidence groups (per physical device, INV-G5)
| Group | Signals | Notes |
|---|---|---|
| Phone GPS (per tracker device) | HA app lat/lon/speed/course, proximity distance + direction, Places | one group per device; the proximity sensor belongs to whichever device is `person.source` at that instant, re-keyed on a source change |
| iCloud3 | Find My location, Waze ETA, towards/away | merged into the phone's GPS group unless D0 measures low correlation; not installed (Q4) |
| In-car | Android Bluetooth-connected-to-car, `android_auto`, Activity in_vehicle / Automotive, iOS Shortcut `input_boolean` | the minimum-signal default (`gate_fn`) |
| House BLE | Bermuda/IRK home edge | strong input, not required (Q1) |
| Camera vehicle | driveway/garage car detection; plate/model/colour if D0 qualifies them | no identity, corroborator only |
| Network | Wi-Fi join | corroborator |
| Car telematics | car tracker / lock entities | latency unknown; D0 |

### 4.3 Fire check and trip-wires
D0 counts each input on arrivals and non-arrivals; 0 = finding. New producers each ship a zero-fire trip-wire
(AnomalyDetector → NM), thresholds named in §7: D3 emitted 0 evaluations while `GARAGE_TRIPWIRE_MIN_ARRIVALS` manual
garage opens with a resident edge occurred in `GARAGE_TRIPWIRE_WINDOW_D`; D1 issued 0 closes while the sweep closed ≥
`GARAGE_TRIPWIRE_SWEEP_CLOSES`; an allowlisted person with 0 in-car evidence fires in `GARAGE_READINESS_NAG_D` (per-person
readiness attribute "in-car evidence: not configured / silent"). Dead-input NM only after `GARAGE_INPUT_DEAD_GRACE_S`
past boot, max once per input per day.

### 4.4 Consumers and forward trace
| Value | Consumer | Class |
|---|---|---|
| D3 evaluations | calibrator (`evaluate`), D4 | trust (access, policy in D4) |
| D3 confidence | D4 `_fire_open()`; display attribute | access / display |
| Hold-off | D1, D2, sweep, lockdown (non-alert), D4 no-entry close | safety |
| Garage clear | D1, D2, D4 no-entry close, sweep, lockdown (Q3) | safety |
| Every URA garage command | calibrator `note_ura_command` (attribution) | trust (labels) |
| Confirm | D4 → `note_outcome(confirm)`; D4 no-entry timer | trust |

Forward trace: D3 → calibrator → `result()` → D4 → `_issue_garage_command(open)` → door → confirm or no-entry close →
`note_outcome`. D3 → calibrator is covered by the D3 zero-fire trip-wire and the calibrator's own zero-evaluation
trip-wire.

### 4.5 Emission-site enumeration (reviewer re-runs)
`git grep -n "close_cover\|open_cover\|set_cover_position\|stop_cover\|cover.toggle\|button.press" custom_components/`
plus every `hass.services.async_call` mentioning cover, plus `is_security_owned_cover*` callers. Garage-capable today:
`security.py:1896` (lockdown), `security.py:2040` (sweep), the room-rule executor generic dispatch (`coordinator.py:1861`,
blocked for `cover` at `:1790-1800`). Filtered: `automation.py:2877/2974/3022/3106` (filters `:1268`, `:2794`),
`hvac_covers.py:665/693` (filters `:234/:258`). Optimizer: `optimization.py:5027` dispatch, blocked `:4597`, vetoed
`security.py:2287`. After this arc: every one of sweep, lockdown, D1, D2, D4 open, D4 no-entry close calls
`_issue_garage_command`, which (1) applies INV-G6, INV-G4, then INV-G3 (close) or INV-G2 (open), (2) calls
`note_ura_command`, (3) calls the service with `context=ura_write_context()` (confirming mark only).

---

## 5. Deliverables

### D0: Measurement probe (read-only; go/no-go) — no code
One script over the Madrone recorder (30 days) + URA DB, run by `ura-prober`; report
`docs/planning/AUDIT_garage_arrive_depart_d0.md`. Windows are D0 parameters reported in the audit
(`D0_ARRIVAL_WINDOW_S` = [-120, +30] around the manual door open, `D0_NONARRIVAL_RADIUS_M` 1500,
`D0_NONARRIVAL_QUIET_MIN` 10, `D0_CADENCE_RADIUS_M` 2000).
- **Arrival labels without the scored signal (leave-one-group-out).** An arrival event = a manual garage open (no URA
  command, seam C5) with corroboration. For the TPR/LR of group g, the event's person and its truth come only from groups
  other than g (e.g. BLE's TPR is measured on events attributed by door + camera vehicle + phone GPS). No group is scored
  against a set it defined.
- Non-arrivals: a resident within `D0_NONARRIVAL_RADIUS_M`, moving, no garage open in `D0_NONARRIVAL_QUIET_MIN`.
- Per input: TPR, FPR, lead time vs the door open, cadence inside `D0_CADENCE_RADIUS_M`, staleness; per-group LRs;
  phone GPS vs iCloud3 correlation (if any data); per-person blip count on both edges.
- **Vision:** per driveway/garage camera, vehicle detection and any plate (`license_plate`), sub-label, model or colour
  events: count, latency vs the BLE edge and vs the door open. Feeds the §8 revival trigger.
- Departures: door open→close vs resident departure edge vs camera vehicle exit; whether vehicle detections carry
  direction; how long doors stay open after the car leaves.
- Per door: device class, registry platform, **command semantics** (discrete vs pulse, from the integration source),
  emitted state set (`opening` or a jump), contact agreement, URA command→state latency (sets `GARAGE_URA_ATTRIBUTION_S`
  ≥ p99).
- Per garage: each occupancy input's health, quarantine time, still-capability; still-capable input present yes/no.
- Confirm candidate per door and its fire rate on real arrivals.
- Coverage and false-open curve per rule (score alone; score + in-car; score + in-car + BLE) at a threshold sweep; the
  seed prior for the calibrator (`DECISION_PRIOR_GARAGE_OPEN_V1`).
- Room-rule audit: rules whose action chains to an automation/scene/script that moves a garage (INV-G1 residual count).
- **Go/no-go:** D1/D2 go per door if INV-G6 passes for that door and the garage has ≥1 healthy occupancy input (else the
  operator fixes hardware/config first). D3/D4: **the measured curve (false opens/month vs coverage) goes to the
  operator, who picks the operating point or parks** (no silent park).
- **Discriminates:** nonzero arrivals AND non-arrivals per input; a group with 0 non-arrival rows = the non-arrival
  definition failed.

### D1: Command helper + empty-garage close + sweep/lockdown routing — Tier 2-DB (3 reviews)
New `security_garage_auto.py`, `GarageAutoController` owned by SC. Builds `_issue_garage_command` (INV-G4, G6, G3, G2,
ledger call). Moves the sweep (`security.py:2026-2047`) and lockdown (`security.py:1890-1900`) garage closes off the CM
`ServiceCallAction` batch onto `GarageAutoController.request_close(door, reason)` (SC observation mode keeps its current
meaning: `would_close` logged). Lockdown honours INV-G3 except on a security-alert trigger (Q3) and always honours
INV-G6. Empty-garage close: door D `open` and INV-G3 clear for `GARAGE_EMPTY_CLOSE_MIN` (or
`GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY` when D's garage has no still-capable input) → `request_close(D, "empty_garage")`.
Read-back after `GARAGE_CLOSE_READBACK_S`; failure → retry cap → NM. Stamps `garage_close_holdoff_until[D]` on a manual
open (`GARAGE_MANUAL_OPEN_HOLDOFF_MIN`). Switches the three garage guards to `is_security_owned_or_configured_cover`;
extends the room-rule block to same-device `button`/`switch`/`cover`. Fixes SECURITY_COORDINATOR.md §7b/§7c markers and
adds the supersession pointer to the lockout plan.
- **Verify:** open + clear for N min → one close; motion at N-1 → none, dwell restarts; quarantined input → no close;
  unavailable input → no close, NM once after grace; motion-only garage → waits the longer dwell; sweep inside hold-off
  → none; sweep + D1 same minute → one command; door `unknown` → refused; unverified platform → inert.
- **Discriminates:** `test_sweep_routes_through_helper` fails if the sweep still emits a CM `ServiceCallAction` for a
  garage (would pass a stamp-only build); `test_quarantined_input_blocks_close` fails on a build that reads room
  occupancy only.
- **Tests (behavioural, real `SecurityCoordinator` through the real `CoordinatorManager._execute`, `manager.py:1036`; no
  source greps):** `test_empty_garage_closes_after_dwell`, `test_motion_restarts_dwell`,
  `test_no_close_when_occupancy_input_unavailable`, `test_quarantined_input_blocks_close`,
  `test_motion_only_garage_uses_long_dwell`, `test_sweep_routes_through_helper`, `test_sweep_respects_holdoff`,
  `test_sweep_and_d1_same_tick_one_command`, `test_lockdown_respects_occupancy_unless_alert`,
  `test_close_refused_on_unknown_door_state`, `test_close_refused_on_unverified_platform`,
  `test_close_rechecks_clear_after_await`, `test_manual_open_stamps_holdoff`, `test_room_rule_cannot_move_garage_device_entity`,
  `test_configured_garage_without_garage_device_class_still_guarded`, `test_every_garage_command_notes_ledger`,
  `test_kill_switch_off_no_close`, `test_observation_mode_logs_would_close`, `test_boot_no_dead_input_nm_inside_grace`.
- **Live:** next real departure that leaves a door open: a close row reason `empty_garage` within
  `GARAGE_EMPTY_CLOSE_MIN + 1` min; sweep-close row count over the next week below the prior week (DB rows).

### D2: Departure fast-close — Tier 2-DB (same release as D1)
Same controller. Trigger: person P's `home -> not_home` edge, held `GARAGE_DEPART_EDGE_HOLD_S` (a blip back to home
inside the hold cancels), `stale_source_departure` false (new helper in `arrival_edges.py`, mirror of the arrival one),
AND door D opened within `GARAGE_DEPART_BIND_S` before the edge (D is the door P left by) AND D still `open`. Then
`request_close(D, "departure")` after `GARAGE_DEPART_CLOSE_S`, subject to INV-G3: the departing car's own detection must
clear `GARAGE_VEHICLE_CLEAR_S` first (the vehicle is a wait, not a trigger). Vehicle-exit as a standalone trigger is not in
v1 (revival: D0 shows a direction-bearing exit signal).
- **Tests:** `test_departure_edge_fast_close`, `test_departure_waits_for_vehicle_clear`,
  `test_departure_with_occupied_garage_no_close`, `test_departure_only_closes_bound_door`,
  `test_ipad_blip_departure_no_close` (recorded blip shape: sub-second `home -> not_home -> home`, stale source),
  `test_stale_source_departure_ignored`.
- **Live:** one controlled departure: close row reason `departure`, bound door, inputs logged; no close on the other door.

### D3: Arrival-confidence producer — Tier 2 (no actuation)
`arrival_approach.py` (pure: groups, `score(signals, lr_table)`, `gate(signals)`, episode ring logic) + wiring in
`person_coordinator.py`. Approach ring per allowlisted person: opens on approach within `AUTO_OPEN_APPROACH_RADIUS_M`
after `really_away`, ends at home edge + `AUTO_OPEN_EPISODE_CLOSE_S` or turn-away or `AUTO_OPEN_EPISODE_MAX_S`. On every
input change calls `calibrator.evaluate(...)` for each of the person's bound doors with `table_version` and
`episode_hint`; scores with `result().lr_table` when present, else the seed prior's table. Trackers resolved to devices
through the registry. In-car entities per person: `CONF_PERSON_IN_CAR_ENTITIES` (options flow, entity selector).
Read API `get_arrival_confidence(person, door) -> (score, episode_hint, groups_fired, table_version)`.
- **Tests:** `test_score_real_arrival_fixture` (hand-built from a D0 arrival), `test_driveby_fixture_below_threshold`,
  `test_walkup_out_of_scope_without_in_car`, `test_places_adds_zero`, `test_source_swap_does_not_double_count`,
  `test_one_contribution_per_group`, `test_no_emit_on_signal_person_arriving`, `test_episode_requires_really_away`,
  `test_scores_with_calibrator_table_version`.
- **Live:** next real resident arrival: the calibrator shows one episode for (person, door) with a non-empty signal
  snapshot (sentinels only = broken) and, after the manual open, `hits` +1.

### D4: Auto-open consumer + no-entry close — Tier 3 (4 reviews + framing G + operator checkpoint)
`AutoOpenController` in `security_garage_auto.py`, `_fire_open()` → `_issue_garage_command(open)`. Registers
`garage_open` with the calibrator at setup (seam C2; `gate_fn` = `GARAGE_OPEN_REQUIRED_SIGNALS`). Gates INV-G2. After an
open: stamp hold-off `AUTO_OPEN_SWEEP_HOLDOFF_S`; confirm watch on `CONF_GARAGE_CONFIRM_ENTITIES[D]` within
`AUTO_OPEN_CONFIRM_S` → `note_outcome(confirm)`; else at `AUTO_OPEN_NO_ENTRY_S` → if INV-G3 clear, no-entry close +
`note_outcome(reversal)` + NM HIGH; if occupied, NM only. Graduation effect per seam C9 (acts for allowlisted persons,
page + Undo).
- **Tests:** `test_not_graduated_never_opens`, `test_declined_never_opens`, `test_table_version_mismatch_no_open`,
  `test_operator_accepted_opens`, `test_open_write_ahead_then_restart_no_second_open`,
  `test_no_second_open_across_reload_mid_episode`, `test_store_load_failure_blocks_open`,
  `test_no_open_during_active_alert`, `test_no_open_when_lockout_engaged`, `test_no_open_on_unhealthy_door`,
  `test_phone_only_in_car_arrival_opens` (no BLE edge), `test_no_entry_close_reports_reversal`,
  `test_d1_does_not_close_inside_auto_open_holdoff` (with `GARAGE_EMPTY_CLOSE_MIN`=1),
  `test_only_one_module_raises_garage` (drives every SC path, D1/D2, the optimizer, and a room rule with button/switch/cover
  on the garage device through the real CM; records every `hass.services.async_call`), config extremes (threshold
  override 0 and 1, required-signals empty, target ≤ 0).
- **Live:** with one person graduated, next arrival: open row with episode id, signals, score, threshold,
  `table_version`; the door leaves `closed` within `AUTO_OPEN_LIVE_CHECK_S`; confirm noted. No-entry path proven in-suite.

### D5: Phone setup (config only)
Android: High Accuracy Mode limited to the home ring AND car Bluetooth; Bluetooth Connection sensor with the car name;
`android_auto`. iOS: Activity sensor; Shortcuts personal automation on CarPlay/car-BT → `input_boolean.<person>_in_car`.
Runbook in the README; D0 re-run refreshes the seed.
- **Live:** each enrolled phone's in-car entity flips during one drive.

### Portability
Doors from `CONF_SECURITY_GARAGE_ENTITIES` or registry device class; occupancy from the garage room config; cameras from
the camera resolver/registry; trackers and in-car entities registry-resolved per person. **No shipped person default:**
`CONF_SECURITY_AUTO_OPEN_PERSONS` defaults empty, picked in the options flow (Wigton enrolment goes in the Wigton
re-enable runbook). No garage cover → inert, one INFO. No entity-id string tests.

---

## 6. Sequencing and tiers
D0 → D1+D2 (one Tier 2-DB release) → D3 (Tier 2) → calibrator T1/T2 (training arc) → D4 (Tier 3, operator checkpoint).
D5 any time. Whole arc Tier 3.

---

## 7. Knobs (every number)
| Knob | Default | Rung | Why / kill |
|---|---|---|---|
| `CONF_GARAGE_AUTO_CLOSE_ENABLED` | on after the D1 live check (Q2) | 3 Switch | the one kill for D1/D2 (rev 1's "0 = off" on the Number is dropped) |
| `GARAGE_EMPTY_CLOSE_MIN` | 5 (min 1) | 3 Number | household tunes by feel |
| `GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY` | 20 | 3 Number | garages with no still-capable input wait longer |
| `GARAGE_DEPART_CLOSE_S` | 60 | 3 Number | 0 = D2 off |
| `GARAGE_DEPART_EDGE_HOLD_S` | 10 | 1 | blips are sub-second; safety bound |
| `GARAGE_DEPART_BIND_S` | 600 | 1 | binds a departure to the door just opened |
| `GARAGE_VEHICLE_CLEAR_S` | 20 | 1 | car out of the door path |
| `GARAGE_CLOSE_CLEAR_S` | 120 | 1 | motion quiet before clear |
| `GARAGE_MANUAL_OPEN_HOLDOFF_MIN` | 10 | 3 Number | 0 = off |
| `GARAGE_CLOSE_READBACK_S` | 30 | 1 | protocol window |
| `GARAGE_TRAVEL_MAX_S` | 45 | 1 | longer in `opening`/`closing` = stuck |
| `GARAGE_DISCRETE_COMMAND_PLATFORMS` | set by D0 from integration source | 1 | INV-G6 allowlist |
| `GARAGE_INPUT_DEAD_GRACE_S` | 600 | 1 | no boot NM spam |
| `GARAGE_URA_ATTRIBUTION_S` | 30 (D0 sets ≥ p99 latency) | 1 | seam `ura_attribution_s` |
| `GARAGE_OPEN_EPISODE_GAP_S`, `_LABEL_WINDOW_S`, `_REVERSAL_WINDOW_S`, `_CONFIRM_WINDOW_S`, `_CO_SUBJECT_S` | 180, 600, 300, 300, 120 | 1 | seam windows (part of the ledger hash) |
| `CONF_SECURITY_AUTO_OPEN_ENABLED` | on | 3 Switch (REUSED name) | kill; allowlist is the opt-in |
| `CONF_SECURITY_AUTO_OPEN_PERSONS` | empty | 2 (REUSED name) | allowlist + per-person door binding |
| `CONF_PERSON_IN_CAR_ENTITIES` | empty | 2 | per person |
| `CONF_GARAGE_CONFIRM_ENTITIES` | empty (D0 proposes) | 2 | per door |
| `GARAGE_OPEN_REQUIRED_SIGNALS` | `in_car` | 2 | `gate_fn`; empty = score only (config-extreme tested) |
| `GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH` | 1 | 2 | the one number the operator sets |
| `GARAGE_OPEN_MIN_CONFIDENCE` | unset = learned | 3 Number | override, shows learned value |
| `AUTO_OPEN_APPROACH_RADIUS_M` | 1500 (REUSED value) | 3 Number | ring |
| `AUTO_OPEN_EPISODE_MAX_S`, `_EPISODE_CLOSE_S`, `_SWEEP_HOLDOFF_S`, `_POST_LOCKDOWN_BLOCK_MIN`, `_MIN_AWAY_MIN` | 900, 120, 900, 30, 15 | 1 (REUSED) | safety bounds |
| `AUTO_OPEN_NO_ENTRY_S` | 180 | 3 Number (REUSED) | 0 = no no-entry action |
| `AUTO_OPEN_CONFIRM_S` | 180 | 1 | confirm window |
| `AUTO_OPEN_MIN_SPEED_KMH` | 20 | 1 | LR input |
| `AUTO_OPEN_LIVE_CHECK_S` | 5 | 1 | live criterion only |
| `GARAGE_TRIPWIRE_MIN_ARRIVALS` / `_WINDOW_D` / `_SWEEP_CLOSES` / `GARAGE_READINESS_NAG_D` | 3 / 7 / 2 / 7 | 1 | trip-wires |
| `GARAGE_DIAG_RING_MAX` | 50 | 1 | diagnostic ring |
| D0 windows | §5 D0 | probe constants | named in the audit |

The LR table has one owner, the calibrator; the only rung-1 table is its seed `DECISION_PRIOR_GARAGE_OPEN_V1` (training
T3). Rev 1's `ARRIVAL_APPROACH_LR_TABLE` is deleted.

---

## 8. Non-goals
- A garage with no local controller (Wigton until ratgdo/gdoblaq is fitted; operator hardware task).
- Relay `switch`/`button` openers (INV-G6, v1 is cover-class discrete only).
- Plate / model / colour recognition: parked. **Revival trigger:** D0 shows plate, model or colour events at the
  driveway ahead of the BLE edge in ≥ 30 % of arrivals with ≤ 2 s latency. Needs the operator's yes and a card at that
  point.
- **Omonele's "closed by a set time daily"**: not arrival logic. Proposed new card **GARAGE-CLOSE-BY-TIME-1** (not created
  by this plan; the orchestrator mints it, linked to WIGTON-URA-REENABLE-1): a scheduled close routed through
  `request_close(D, "schedule")`, so it inherits INV-G3/G4/G6 for free.
- Room-rule chained routes to a garage (INV-G1 documented residual).
- Front door, side doors, locks beyond reading the lockout state.
- Threshold learning, labels, graduation, priors (training arc).
- Any change to `SIGNAL_PERSON_ARRIVING` or its consumers. A close actuator on NM buttons.

---

## 9. Seam with training mode

### SEAM CONTRACT (seam-v2) — identical text in `PLANNING_garage_arrive_depart.md` and `PLANNING_decision_training_mode.md`

This block is copied byte-for-byte into both plans. A change to one is a change to both in the same commit; a reviewer
diffs the two blocks. Base: completeness review §4, training plan's names.

**C0. Owners.** The **calibrator** (`domain_coordinators/decision_calibration.py`, built and held by the Coordinator
Manager at `hass.data[DOMAIN]["decision_calibrator"]`) owns: episodes, labels, the URA-command ledger and its matching,
the likelihood-ratio (LR) table, the threshold, graduation / decline / operator acceptance, the training clock, and
persistence (one HA Store, `f"{DOMAIN}.decision_calibration"`; no DB table, no `_write_queue`). The **consumer** (garage:
`GarageAutoController`, Security Coordinator) owns: the signals and their independence groups, `score_fn`, `gate_fn`
(the minimum-signal rule), the action, the target false-action rate, who is allowed (allowlist), the operator override,
the safety floors, and reporting every URA command it issues. Transport is direct method calls; there is no dispatcher
signal (`SIGNAL_DECISION_EVALUATED` is not built). A missing calibrator, an exception, or a Store load failure = the
consumer does not act.

**C1. Names.** `decision_id` is the decision's name and only that (`"garage_open"`). `episode_id` is the calibrator's
uuid for one episode. `subject` is a `person.*` entity id. `target` is the label entity the action moves (garage: the
door's cover entity id). `episode_hint` is the consumer's own id (D3's approach-ring id), stored for traceability only.

**C2. `register(spec: DecisionSpec) -> None`.** Fields: `decision_id`; `safety_class` (`access` | `comfort`);
`signals` (name → allowed discrete states, independence `group`); `score_fn(signals, lr_table) -> float` and
`score_fn_version`; `gate_fn(signals) -> bool` and `gate_fn_version` (the minimum-signal rule); `targets`: per target,
`label_entity`, `manual_open_transitions` (garage: `closed -> opening` or `closed -> open`; T0 reports which each door
emits), `confirm_entities` (may be empty, see C6); windows `episode_gap_s`, `label_window_s`, `reversal_window_s`,
`confirm_window_s`, `co_subject_s`, `ura_attribution_s`; `record_floor` (garage: 0.0, every episode stored);
`target_false_per_month`; `seed_prior` (name of a rung-1 constant or None). The consumer supplies every number from its
own named rung-1 constants. **Idempotent:** the **ledger hash** covers `score_fn_version`, the signal schema, label and
confirm entities and the windows. Same hash = no-op (the clock and ledger are untouched, so restarts and re-registers
never reset training). A changed ledger hash resets the ledger and the clock and pages NM once. `gate_fn_version`,
`target_false_per_month` and `seed_prior` are outside the hash: a change re-derives from the stored episodes (the gate is
re-applied to stored peak snapshots), nothing resets. `registered_at` and accrued exposure persist in the Store.

**C3. `evaluate(decision_id, subject, target, now, signals, *, table_version, acted=False, episode_hint=None)`.** The
consumer calls it on every input change for every `(subject, target)` pair inside its approach ring; the consumer decides
WHICH evaluations exist, the calibrator decides episode boundaries. Episode key = `(decision_id, subject, target)`. An
episode opens at the first evaluation for its key and closes after `episode_gap_s` with no evaluation for that key, or
on `end_episode(decision_id, subject, target, now)`. The calibrator keeps the peak-score snapshot (signals, score,
`gate_fn` result, whether the target read `closed`, `table_version`) for every episode at or above `record_floor`, and
per-signal state counters for every episode regardless of `record_floor` (the floor gates snapshot storage only, never
the counts the LRs are estimated from). `acted=True` marks the evaluation the consumer acted on.

**C4. `note_ura_command(target, service, now, source)`.** Called by the consumer for **every** URA command on a label
entity, from every URA path (garage: D1 empty close, D2 departure close, D4 open, D4 no-entry close, SC sweep close,
SC lockdown close), **before** the service call. `source` is a short reason string. This is the attribution ledger. It
does not depend on HA context (HA keeps a call's context on the entity only ~5 s, `homeassistant/helpers/entity.py`
`CONTEXT_RECENT_TIME_SECONDS`; URA's room rules hit the same wall and judge by state, `coordinator.py:1297-1400`,
`RULE_REVERSAL_*` at `const.py:5230-5260`).

**C5. Attribution rule (calibrator).** A state change on a target is **URA's** if (a) a `note_ura_command` on that target
in the same direction (open: → `opening`/`open`; close: → `closing`/`closed`) was issued within `ura_attribution_s`
before it, or (b) its context passes `is_ura_context` (`ura_context.py:87`), a confirming signal only. Otherwise it is
**manual**. Transitional and unknown states (`RULE_REVERSAL_IGNORED_STATES`, `const.py:5237`) are never a manual action;
reaching the commanded state (`RULE_REVERSAL_TARGET_STATE`, `const.py:5243`) is never a reversal. A manual change in the
direction **opposite** to a URA command on that target within `reversal_window_s` is a **reversal** only if no entry
evidence was seen since that command (garage occupancy, a vehicle, a confirm entity, or the subject's house BLE turning
home, reported by the consumer as `note_outcome(kind="entry")`); with entry evidence it is the driver closing the door
behind them: no label, and a later confirm still labels HIT (Tier-3 review A-H2). For a **close** command the
attribution window is `ura_attribution_s` plus the target's own pre-close delay (`DecisionTarget.close_extra_s`, the
opener's Closing Delay; review A-M1), so a delayed URA close is never booked as human.

**C6. Labels (calibrator).**
- *In scope:* an episode counts only if `gate_fn` held at its peak. Otherwise it is `out_of_scope` (walk-ups with no
  in-car evidence are neither hits nor falses nor misses).
- *Labelable:* the target read `closed` at the episode peak. Otherwise `unlabelable` (a door already open for another
  car or for someone working is no evidence either way).
- *Passive HIT:* a manual open of the target within `label_window_s` after the peak. One manual open labels at most one
  **co-arrival group**: in-scope labelable episodes on the same target whose peaks are within `co_subject_s` of each
  other (people in one car). The group counts as ONE hit for the threshold and false-rate math; each subject in it gets
  recall credit. The same subject's episodes on other targets in that window become `unlabelable`.
- *Passive FALSE:* an in-scope labelable group with no manual open of the target within `label_window_s`. Counted once
  per group.
- *MISS:* a manual open with no in-scope episode on that target in the preceding `label_window_s`; stored with the best
  recent below-floor snapshot (if any).
- *Acted* (after graduation): HIT on `note_outcome(kind="confirm")` within `confirm_window_s` with no reversal; FALSE on
  a reversal (C5) or on `note_outcome(kind="reversal")` (garage: the no-entry auto-close, which runs ONLY when a confirm
  entity is configured: without one "no entry" is unknowable, so a person who walked in and left the door open would
  become a FALSE + page; review A-H1). If `confirm_entities` is empty
  or the confirm producer is unhealthy, an acted episode with neither confirm nor reversal is `unconfirmed`: excluded
  from both counts, and if `unconfirmed` exceeds `TRAINING_UNCONFIRMED_PAGE_SHARE` of acted episodes over 14 days, NM
  pages "set a confirm entity for <target>". Misses keep flowing through the passive path after graduation.

**C7. Threshold, graduation, decline (calibrator).** Over a fixed grid `THRESHOLD_GRID`, per candidate `t`: `k` = local
FALSE groups with peak score ≥ `t`; `E` = local exposure in months (accrued only while the calibrator was loaded and the
consumer registered; persisted). Prior: Gamma(`0.5 + k_prior(t)`, `PRIOR_EXPOSURE_MONTHS`), where `k_prior(t)` is the
seed's false count at `t` scaled to `PRIOR_EXPOSURE_MONTHS`. Posterior Gamma(`0.5 + k_prior(t) + k`,
`PRIOR_EXPOSURE_MONTHS + E`); `p_meets(t)` = P(rate ≤ `target_false_per_month`). `p_local(t)` = the same with no prior
(Jeffreys Gamma(`0.5 + k`, `E`)). `t` passes when ALL hold: `p_meets ≥ GRAD_CONFIDENCE[safety_class]`;
`p_local ≥ TRAINING_LOCAL_MIN_P` (a prior can never graduate a house on its own); recall at `t` ≥ `TRAINING_MIN_RECALL`
overall AND for every subject with ≥ `TRAINING_MIN_SUBJECT_POSITIVES` positives; hits ≥ `TRAINING_MIN_POSITIVES`;
days ≥ `TRAINING_MIN_DAYS`. The threshold is the lowest passing grid `t`. Scores are recomputed with the current
`lr_table` (one `table_version`, re-derived only on the hourly clock tick). At `registered_at + TRAINING_MAX_DAYS`
with no pass: state `declined`, and NM pages once with the best measured operating point ("at t=0.83: 1.4 false
opens/month measured, 95% bound 4.1, recall 82%, 34 arrivals") and three actions: **Accept** (state
`operator_accepted` at that `t`, frozen until re-derived by a new accept), **Keep training** (clock extended by
`TRAINING_MAX_DAYS`, repeatable), **Turn off** (state `off`). The same three are buttons on the CM device. No answer =
stays `declined`, one reminder after 7 days, then quiet.

**C8. `result(decision_id) -> CalibrationResult`.** `state` (`training` | `graduated` | `operator_accepted` |
`declined` | `off` | `unavailable`), `threshold`, `lr_table`, `table_version`, `p_meets_target`, `p_local`,
`false_per_month_ucb95` (display), `recall_at_threshold`, `recall_by_subject`, counts (`hits`, `falses`, `misses`,
`out_of_scope`, `unlabelable`, `unconfirmed`), `days`, `exposure_months`, `blocked_by[]`, `declined_offer` (the C7
operating point). The consumer acts only when `state in {graduated, operator_accepted}`, `threshold is not None`, and its
live score was computed with `lr_table` at the same `table_version`; anything else = no act, logged `would_act`.

**C9. Graduation effect.** Graduation turns acting on for subjects already on the consumer's allowlist, and NM pages the
operator with the numbers and a one-tap **Undo** (= Turn off, C7). The allowlist is the opt-in; graduation is not a second
switch. `operator_accepted` behaves the same.

**C10. Not in v1.** No close decisions are registered (the garage's D1/D2 closes are logged by the consumer only; they
are reported through `note_ura_command` purely for attribution). No per-subject thresholds (recall is reported and gated
per subject; the threshold is one per decision).

**Garage specifics under the contract.** `decision_id="garage_open"`, `safety_class="access"`, one target per door,
`label_entity` = the door's cover, `manual_open_transitions` from D0, `confirm_entities` = `CONF_GARAGE_CONFIRM_ENTITIES`,
windows and `ura_attribution_s` from §7, `record_floor=0.0`, `target_false_per_month` =
`GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH`, `seed_prior="DECISION_PRIOR_GARAGE_OPEN_V1"`. The consumer's own diagnostic
ring (`GARAGE_DIAG_RING_MAX`, in memory, unrecorded attribute) carries `episode_hint`, `door_opened_by`
(`manual`/`ura`/`none`), score, threshold, `table_version`, action; `house` = the CM (integration) config entry id.

---

## 10. Operator picks

- **Q1 — what may open.** **A' (recommended):** open when the fused score ≥ the learned threshold AND in-car evidence
  fired (phone-borne; phone-only arrivals count). House Bluetooth is a strong score input, usually what pushes the score
  over as the car pulls in, but not required. **B:** additionally require the house-Bluetooth home edge (smaller risk,
  excludes residents without house Bluetooth coverage and every Wigton arrival today). At night with the lockout engaged
  the open waits for P2/P5 to release it either way.
- **Q2 — D1 at ship.** A (rec): on after the D1 live check. B: off.
- **Q3 — lockdown and occupancy.** B (rec): lockdown honours INV-G3 and the hold-off unless its trigger is a security
  alert; INV-G6 always. A: lockdown stays blind.
- **Q4 — iCloud3.** B (rec): skip; revisit if D0 shows iPhone HA-app cadence inside 2 km is the binding limit.
- **Q5 — SC-SWEEP-CLOSES-OPEN-GARAGE-1 pick.** A (rec): keep the sweep close, behind hold-off + occupancy + the helper.
  B: sweep close opt-in.
- **Q6 — garages with motion-class inputs only (Garage A today, no room cameras).** A (rec): set Garage A's room cameras
  (config, zero code) and run D1 there at `GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY` = 20 until it has a still-capable input.
  B: D1 inert on that door until a radar or camera is configured.

---

## Review disposition

| Finding | Disposition |
|---|---|
| K-H1 INV-G1 via room-rule chained routes, button/switch | Fixed §3 INV-G1 (device-scoped, falsify list, residual + parked trigger), D1 block extension, test `test_room_rule_cannot_move_garage_device_entity` |
| K-H2 optimizer veto mis-cited | Fixed §1.3, §4.5 (`optimization.py:4597`, `security.py:2287`) |
| K-H3 iPad blips, wrong REUSE, per-device groups | Fixed §1.3 (BUILD `stale_source_departure`), D2 hold + test, INV-G5 per device, D0 blip count |
| K-H4 supersede lockout INV-1B, no-entry close, SC-SWEEP pick | Fixed §1.4, Q5, D1 pointer edit |
| K-H5 URA cover writes unmarked | Fixed seam C4/C5 (ledger, not context), §4.5 every site incl. sweep/lockdown |
| K-H6 chatter quarantine reads clear | Fixed INV-G3(b), D1 test `test_quarantined_input_blocks_close`, D0 quarantine time |
| K-H7 RULE_REVERSAL prior art | Fixed §1.3, seam C4/C5 |
| K-M1 fail-open guards | Fixed §1.3, D1 (switch three callers), test |
| K-M2 lockdown after auto-open | Fixed INV-G3(e), Q3 |
| K-M3 lock release method | Fixed INV-G2: D4 calls no release; requires lockout not engaged (P2/P5 release), test |
| K-M4 / B-H9 confirm producer | Fixed §4.1, D0, D4, seam C6 fallback |
| K-M5 chatter allowlist mis-cited | Fixed §1.3 |
| K-M6 Garage A no room cameras | Fixed §1.5, INV-G3(c), Q6 |
| K-M7 unnamed numbers, two kill switches | Fixed §7 |
| K-M8 `opening` assumption | Fixed seam C2, D0 |
| K-L1 SC doc stale | Fixed D1 (doc edit in build commit) |
| K-L2 ARRIVING retirement | Fixed §1.4 |
| K-S1..S14 seam | Fixed §9 (single contract) |
| B-C1 context-only labels | Fixed seam C4/C5 |
| B-C2 seam API, table mismatch | Fixed seam C3/C8, D3 scores with `table_version` |
| B-C3 close can raise | Fixed INV-G6, INV-G4, D0 command semantics |
| B-H1/H2/H3/H4/H8 (training math) | Fixed in seam C3, C6, C7, C2 (owned by the training plan) |
| B-H5 D0 label leakage | Fixed D0 leave-one-group-out, window [-120, +30] |
| B-H6 D2 vehicle trigger vs INV-G3, unbound door | Fixed D2 (bound door, vehicle is a wait), test |
| B-H7 D1 fights intended opens | Fixed INV-G3(c)(e), manual-open hold-off, test with `GARAGE_EMPTY_CLOSE_MIN`=1 |
| B-M1 write-ahead | Fixed INV-G2 |
| B-M2 boot NM | Fixed §4.3, test |
| B-M3 walk-ups | Fixed seam C6 `out_of_scope` |
| B-M4 pooled recall | Fixed seam C7 per-subject recall gate |
| B-M5 shutdown flush | Training plan T2 |
| B-M6 missing fields | Fixed §9 garage specifics |
| B-M7 lockdown routing | Fixed D1 |
| Hollow tests | Fixed D1/D4 test lists (real CM, real coordinator, no greps) |
| G-1 math cannot graduate | Fixed seam C7 + training plan §3 worked numbers |
| G-2 declined dead end | Fixed seam C7 (Accept / Keep training / Off) |
| G-3 BLE mandatory | Fixed Q1 A' recommended |
| G-4 seam | Fixed §9 |
| G-5 D0 silent park | Fixed D0 go/no-go to operator |
| G-6 vision unmeasured | Fixed D0 vision row, §8 trigger |
| G-7 Madrone person default | Fixed §7 (empty), portability |
| G-8 Omonele close-by-time | Fixed §8 (proposed GARAGE-CLOSE-BY-TIME-1, not created) |
| G-9 stacked switches | Fixed seam C9, `CONF_SECURITY_AUTO_OPEN_ENABLED` default on, readiness nag §4.3 |
| G-10 door already open | Fixed seam C6 `unlabelable` |

No finding was rejected. One was narrowed: K-H1's suggested block of chained automation/scene routes is a documented
residual with a parked trigger, not built in v1 (resolving what an HA automation does requires parsing foreign config;
the climate path made the same call).

## Operator amendment 2026-12-20 (binding; supersedes conflicting text above)

Operator, verbatim: "we solve this through detecting false opens and closing quickly. False negatives we deal with by having a fail safe ie a button that says, I'm arriving. We could even send a text equivalent of 'I think you're arriving. True?'" Then: "I want to get building."

1. **False opens are contained, not prevented by statistics alone.** The no-entry close (D4) is the primary false-open control: a URA open with no garage-to-house entry or car-in-garage within the window closes the door and pages. Every such close is a labelled false open. Graduation bar stays 0.80 (pick A) because the cost of a false open is bounded by this fast close.
2. **False negatives get a fail-safe.** An "I'm arriving" action (phone app actionable notification / dashboard button, per person) that opens through the same `_fire_open()` gates minus the confidence threshold (person on the allowlist, in-car or near-home evidence present, door state known). Its use is a labelled MISS (the model should have opened).
3. **"I think you're arriving. True?" prompt.** When the score crosses a lower ASK threshold but not the OPEN threshold, send an actionable notification to that person: Yes (open now) / No. Yes = labelled HIT + open; No = labelled false alarm; no answer = unlabelled. This is a label source the calibrator consumes (seam-v2 label kinds: add `prompt_yes`, `prompt_no`, `fail_safe_open`), and it ends label starvation once auto-open is live. Knob: `GARAGE_ASK_MIN_CONFIDENCE` (entity knob, rung 3; default learned as a fraction of the open threshold; 0 disables prompts). Prompt latency over precision: send at once, never wait.
4. **Picks taken (operator "get building", recommended defaults):** garage Q1 A (in-car evidence + score; house Bluetooth not required), Q2 A (empty-garage close on at ship), Q3 A, Q4 skip iCloud3, Q5 keep sweep behind new checks; training Q2 A (0.80), Q3 A (auto-enable for allowlisted people with page + one-tap Undo). Q6 (Garage A room cameras) is an operator action, still open.
5. **Sequencing unchanged:** D0+T0 probes → D1+D2 (Tier 2-DB) → D3 + T1/T2 → D4 with fast close, ask prompt and fail-safe (Tier 3). The ask prompt and fail-safe ship with D4, not before.
6. **Notification channel at Wigton:** Oji's own phone (companion app) for now; WhatsApp on a consumer-side second number later (see WIGTON card). Channel choice lives in NM config, not in this arc.

## Amendment 2 (2026-12-20 12:53): empty-garage prerequisites, fewest moving parts (operator)

Operator: "What is needed to detect this reliably? not everyone has a camera in the garage or even guaranteed dense
BLE... make sure the pre-reqs and assumptions are understood... the fewer moving parts the better."

**Prerequisites for an automatic close on door D (complete list):**
1. Door state from the opener entity itself (ratgdo / GDO blaQ cover), discrete close command (INV-G6). Add-on contact
   sensors are not a door-state source (Garage A contact saw 10 of 178 open minutes, D0 §4).
2. At least one healthy occupancy input in D's garage (not unavailable/unknown, not quarantined, not chattering). The
   opener's own motion sensor is sufficient (motion-class → `GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY` dwell). A still-capable
   input (presence radar or room camera) only shortens the dwell. Cameras and BLE are NOT prerequisites; BLE is not an
   occupancy input for this at all.
3. The opener's photo-eye (hardware last line; it reversed the 12-20 04:43 sweep close).
Garage-to-house confirm entities are not a D1/D2 prerequisite (D4 only).

**Assumption surfaced:** routing the hourly sweep through INV-G3 means a garage with NO healthy input (Garage A today)
stops being closed by URA at all, silently, where today the sweep closes it blind.

**Change (D1 scope):** when D has been open `GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY` and INV-G3 blocks ONLY because D has no
healthy occupancy input (clause b, or no inputs configured), send one NM notification per open episode with a Close
action ("Garage A open 20 min; I can't confirm it's empty") instead of closing or staying silent. Same notification,
without the button, announces every URA automatic close. Opener-side pre-close warning (light/beep) if the opener exposes
one; verify per integration in D0, do not assume. Re-arm per open episode; no repeat inside the episode.

## Known limits (Tier-3 fix-up, 2026-12-20)

- **B-L2: the no-entry timer is not persisted.** A restart inside `AUTO_OPEN_NO_ENTRY_S` after a URA open drops the
  pending no-entry close; the episode then ends `unconfirmed` (or labelled by a later confirm / reversal). The SC sweep
  still closes a door left open once the auto-open hold-off ends. Accepted: a restart in a 180 s window is rare and the
  sweep is the backstop.
- **B-L3: the allowlist (persons) is captured at setup** for the arrival producer's subscriptions. Adding a person
  takes effect on the next config-manager reload (an options save reloads it).
