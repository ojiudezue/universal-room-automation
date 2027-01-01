# PLANNING: face trust follows "person is home", and person edges treat a named zone as away

Cards: FRIGATE-FACE-MISLABEL-OJI-1 (primary), ICLOUD3-STATZONE-PRESENCE-AUDIT-1 (folded in).
Tier: **2-DB** (it changes house-state inputs: census identified count, AWAY path alpha, guest gate). See §9.
Author: ura-planner, 2027-01-01. Status: draft, awaiting plan review. Not started.

## Charter (operator, verbatim, 2027-01-01)

- Picked A: "a face counts a person only while their person.* is home".
- "Don't we have a presence fusion primitive that check phone ble always? I want to make sure we're not duplicating code."
- On alert softening: "Keep the new rule on it".
- iCloud3: "make sure it's not messing up our presence work".
- Earlier ruling carried by the card (12-27): "Pool service; outdoor faces don't count inside".

Orchestrator amendment (01-01): evaluate the wider rule "count the face if trust state is `home` OR URA's fused
location puts the person in a house room", because `person_state_for_trust` only ever corrects home to away and never
promotes to home. Covered in §3.2 and §4; one operator question (Q1) decides between the two readings.

---

## 0. Institutional context verified

### 0.1 Read-first disclosure

- `docs/architecture/SENSOR_FLEET_CLASSES.md`: read completely. Nothing in this plan touches sensor classes.
- `docs/Coordinator/PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`: **read in part, not completely** (1278 lines, ~150k
  tokens). Read: §0, §1 (the whole consumer table, lines 53-130, including the `person_state_for_trust` row 127, the
  residency row 110, D10.5 row 118), §7, §8, and the §10 ledger entries matching face / raw / not_home / zone
  (#11, #12, #17-#19, #21, #27, #28, #33, #34). The plan reviewer should read the rest; I am stating the gap rather
  than claiming a full read.
- `docs/Coordinator/IDENTITY_FUSION_CAMERAS_MANUAL.md`: not re-read this session. F1-F5 and the consumer classes
  below are taken from CLAUDE.md and the 12-31 audit's table; the reviewer should check §5.5 against §2's table.
- Both audits read completely: `AUDIT_face_label_trust_consumers_2026_12_31.md`,
  `AUDIT_icloud3_stationary_zone_presence_2027_01_01.md`. Both kanban cards read (FRIGATE-FACE-MISLABEL-OJI-1 incl.
  `prior_art_2027_01_01`, `operator_2027_01_01_scope`, `statzone_fold_2027_01_01`).

### 0.2 Doc contradiction to fix in the ship commit

PRESENCE doc §1 row 127 says: "Identity vetoes (`camera_census` `is_face_leg_person_vetoed`, `transit_validator`
egress veto) and edge-triggered readers stay raw by design." This plan moves the identity vetoes to the trust reader
(operator pick A). The edge-triggered readers stay raw (§5). The ship commit updates row 127 and adds a §10 entry:
"identity vetoes stay raw `== not_home`: SUPERSEDED 2027-01-01, a named zone and unknown no longer pass".
§10 #28 (face latch follows BLE leads) stays true and is extended, not reversed.

### 0.3 Prior art, REUSE or BUILD per piece

| Piece | Verdict | Where |
|---|---|---|
| "Is this person home" trust read (GPS + own-BLE overrule) | **REUSED** `person_state_for_trust` | `person_coordinator.py:144-165` |
| "trust state reads exactly home" rule | **REUSED** `persons_home_for_trust` / `first_person_home_for_trust` rule (`== "home"`) | `person_coordinator.py:168-191` |
| BLE overrule engine behind it | REUSED `PersonTrackingCoordinator.effective_person_state` | `person_coordinator.py:858-886` |
| Fused per-person room (location half of reading B) | **REUSED** `get_person_location` + `get_person_confidence` | `person_coordinator.py:2252-2262` |
| Room-match + confidence bar pattern for reading B | **REUSED** pattern from `person_sighting.py:1060-1076` (room name match, `conf >= CONSUMER_CLASS_MIN_CONFIDENCE["notification"]`) | `person_sighting.py:1066-1075` |
| Census face-latch veto predicate | REUSED and changed in place: `_face_latch_veto_source` | `camera_census.py:6152-6177` |
| Sighting display hint | REUSED, inherits the change: `face_person_would_be_vetoed` | `camera_census.py:6125-6135`, read `person_sighting.py:754` |
| Slug -> `person.*` id (registry/friendly-name, no name guessing) | **REUSED** `person_ids.person_entity_for_slug` (census wrapper `_person_entity_for_slug`) | `person_ids.py:67-110` |
| Face label -> person slug for the interior body cancel | **REUSED** the census's canonical slug resolver `canonical_person_slug` (already used by perimeter `perimeter_alert.py:6931`). Builder must confirm it resolves a Frigate first-name label to the URA slug through the face-library map, not by string. If it cannot, the body cancel treats the label as unresolved (see D2). | `camera_census.py` (grep `def canonical_person_slug`) |
| Departure edge "home -> not_home or named zone" | Rule exists inline only: `residency.py:125-128` (`old == home and new not None and new not in _UNREAL`). **NEW tiny pure helper** `is_away_reading(v)` + `is_departure_edge(old, new)` in `arrival_edges.py`; `residency.py:127` is changed to call it (byte-identical, parity test). No callable equivalent in `arrival_edges.py`, `person_ids.py`, `person_coordinator.py` (grep below). |
| Arrival edge "away reading -> home" | REUSED vocabulary: `arrival_edges._UNREAL` (`:154`), `counted_return` (`:175-190`) already treats `not_home | zone -> home` as real. New `is_arrival_edge(old, new)` = `new == home and is_away_reading(old)` lives next to it (same NEW helper block). |
| Garage stale-departure judge | REUSED and widened: `arrival_edges.stale_source_departure` (`:110-140`) currently returns False for any state other than `not_home`, so a zone departure is never judged stale. Change its gate to `is_away_reading`. Sole caller `security_garage_auto.py:1342`. |
| Kill switch for the face rule | **REUSED** rung-1 `CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS` stays as is. **NEW** rung-1 `FACE_TRUST_REQUIRES_HOME` (see §7). |

Greps run (develop, 01-01):

```
grep -rn "def .*away.*(\|def is_real_away\|def .*departure.*(" --include=*.py custom_components/...   # no person-state away predicate
grep -n "^def \|^_UNREAL\|_NOT_ARRIVED" arrival_edges.py      # really_away, counted_return, stale_source_*, live_arrival_slug; no is_away
grep -n "home\b\|_UNREAL" domain_coordinators/residency.py   # inline rule at :125-128
grep -rn '== "not_home"\|!= "not_home"' --include=*.py        # 21 sites, triaged in §2.3
grep -rn "is_face_leg_person_vetoed\|face_person_would_be_vetoed\|_face_latch_veto_source"
   # is_face_leg_person_vetoed: no production caller (transit_validator.py:2081 comment only); test_layer_l4_veto_miss_path.py:87,120
grep -rn "get_person_location(" --include=*.py    # aggregation.py:5755,6282,6377; house_status.py:238; person_sighting.py:1070
grep -n "CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS" const.py   # :5905 True
```

Prior plans consulted: `PLANNING_census_ble_over_face.md` (rev 4, the BLE-leads face latch; its §4.3 accepted cost),
`PLANNING_presence_gps_assistive.md` (§4.5 S1/STALE rows, per the orchestrator), `PLANNING_house_state_axes_step1.md`
(residency producer, raw edges by design), `PLANNING_lock_suspicious_arrival_hold.md` (stale-source rule).
Memory bodies: identity model F1-F5, registry-not-names, fire-check + forward trace, Wigton not fully configured.
Code read end to end for the ranges cited: `person_coordinator.py:130-195, 858-886, 1280-1372, 2252-2425`,
`camera_census.py:4970-5005, 6110-6180, 6490-6565, 6840-6918`, `transit_validator.py:2410-2450`,
`perimeter_alert.py:6905-6991`, `arrival_edges.py:110-220`, `security_garage_auto.py:1310-1350`,
`security.py:2500-2525`, `presence.py:5690-5730, 10110-10125`, `residency.py:118-130`, `house_status.py:228-250`.

---

## 1. Falsifiable invariants

**INV-FACE (reading A, the operator's pick as worded).** Under any config and any reachable state, a face label never
(a) adds a person to the house census `identified_persons`, (b) cancels a body in the interior unrecognised count,
(c) attaches an egress identity, or (d) de-escalates a perimeter alert naming that person, unless
`person_state_for_trust(hass, person.<that person>)` returns exactly `"home"` at decision time. Missing entity,
`unknown`, `unavailable`, `not_home`, any named zone, and a BLE-overruled GPS home all fail.

**INV-FACE-B (reading B, the amendment).** Same, with the condition widened to: trust state is exactly `"home"`, OR
`PersonTrackingCoordinator.get_person_location(name)` is a configured house room (not `home`, `away`, `unknown`, empty)
AND `get_person_confidence(name) >= CONSUMER_CLASS_MIN_CONFIDENCE["notification"]` (0.75). Site (d), perimeter
de-escalation, uses reading A only under both readings (security class; see §4).

**INV-EDGE.** For the three edge listeners in D4, a transition `home -> X` is a departure iff X is `not_home` or a
named zone; `X -> home` is an arrival iff X is `not_home` or a named zone. `unknown`, `unavailable` and `None` on
either side never create a departure, and never create an arrival in these three listeners (the residency and lock
counted-return rules for `unknown -> home` are untouched).

How to break them (what reviewer D should try): a face label for a person whose `person.*` reads `StatZon2`; a face for
a slug with no `person.*` (known guest, mis-keyed slug); the BLE-overrule tick; boot before `person.*` restores; a
face on an interior camera whose label does not resolve to a slug; an egress event at 0.9 reaching D10.5 by the
`face_leg` or `egress_synthetic` branch without passing through the transit veto.

---

## 2. Producer and consumer checks

### 2.1 Producer: the "is home" value

- `person.*` state is HA's person aggregation: for Oji, the mobile_app GPS tracker wins and reads the iCloud3 zone name
  (`StatZon1/2/3`) 85% of his away time (audit Q3). For the other three, only BLE trackers, so `home`/`not_home`.
- `person_state_for_trust` returns the raw state except `not_home` for a GPS-home overruled by the person's own BLE on
  the last person tick (`person_coordinator.py:871-886`). **It never promotes to home.** A person physically home whose
  GPS reads a zone (stale, or a StatZone overlapping the house edge: possible per the iCloud3 code, audit Q3, never
  observed) reads "not home" under reading A.
- Health: healthy today. 717/717 Oji snapshots away since 12-24 (audit row 7). The dependency that can be wrong is
  GPS; iCloud3 zones are created only while the device is outside `zone.home` (`stationary_zone.py:85-91`) but can
  overlap its edge by up to 25 m.
- Fused location (reading B): `get_person_location` returns a room name, `home`, `away` or `unknown`
  (`person_coordinator.py:1105, 1291, 1366, 2290`). A STALE Bermuda fix keeps the old room for up to `decay_timeout`
  with confidence `max(0.1, old*0.5)` (`:1284-1293`), so an ACTIVE 0.95 room decays to 0.475, below the 0.75 bar:
  the bar excludes stale rooms. `home` is forced whenever `person.state == home` (`:1366`), so it adds nothing over
  reading A and is excluded from the room test.

### 2.2 Consumers: the face-trust sites (the change)

| # | Site (file:line) | Current test | New rule | Consumer class | F-fact consumed |
|---|---|---|---|---|---|
| 1 | Census face latch `_face_latch_veto_source` `camera_census.py:6152-6177`, called `:6899` from `_get_face_recognized_person_names` | drop iff raw `== not_home` or trust `== not_home` (fail-open) | count iff home-rule passes (A or B); else drop with source `not_home` / `zone` / `unknown` / `missing` / `ble_overrule` | Trust (house census, AWAY path alpha `presence.py:1293-1294`, guest gate) | consumes F4 (face seen at camera) + F1 (home); produces F2 input |
| 1b | `face_person_would_be_vetoed` `camera_census.py:6125-6135`, read `person_sighting.py:754` | same predicate as #1 | same predicate as #1 (no code change beyond #1) | Display (`census_would_veto`) | F4 + F1 |
| 2 | Interior body cancel `_get_unrecognized_camera_count` `camera_census.py:6539-6546` | `max(0, count-1)` on any fresh non-sentinel label, no person check | cancel one body only if the label resolves (registry / `canonical_person_slug`, never string) to a tracked person who passes the home rule; unresolved label or failing person = no cancel | Trust (unidentified count -> guest gate `presence.py:7292`, path alpha, visitors_present) | F4 + F1; produces F2 input |
| 3 | Egress identity veto `transit_validator.py:2413-2444` | veto iff raw `== not_home` | attach iff home rule passes (reading A or B, same as #1) at crossing time; else outcome `vetoed` with `person_state` = the trust value | Trust (census union `register_egress_face`), notification naming (`_arrival_departure_notify` 0.75) | F3 identity attach + F1 |
| 4 | Perimeter D10.5 `_known_identity_for` `perimeter_alert.py:6905-6991` (all three branches: `egress_event`, `egress_synthetic+src`, `face_leg` / `face+src`) | no person-state check; the `egress_event` branch inherits #3's raw veto only | a resident slug must pass reading **A** (strict) on every branch before it can be `best`; guest slugs see Q2 | Security de-escalate (>= 0.9) | F3/F4 + F1 |
| 5 | `is_face_leg_person_vetoed` `camera_census.py:4979-5001` | raw `== not_home`, no production caller | **DELETE** (three-bucket: dead, duplicate fail-open predicate = footgun if re-wired). Remove its row in `test_layer_l4_veto_miss_path.py:87,120`. If the reviewer objects, the fallback is KEEP + route through #1's predicate. | none | none |

Fire check (from the audits, 12-22..01-01): #1 changed one decision (12-23, 3 house-state transitions). #2: one interior
label in window, no hiding evidenced. #3: 0 attached (40 ambiguous, 5 no_leg). #4: 0 `egress_known_person` rows.
So today only #1 has ever fired harmfully. #2-#4 are latent; the change is still cheap because it is one predicate.

Forward trace: #1 and #2 reach house state (away -> arriving -> home), then HVAC presets and lock regime only through
house state (lock regime does not release on a house edge without an operator trigger, PRESENCE §1 row 109). #3
reaches the census union (300 s) and named NM. #4 reaches the perimeter alert severity.

### 2.3 Other `== "not_home"` sites (triage, unchanged)

`person_coordinator.py:509, 803, 961, 967, 1026` (tracker-level BLE/WiFi inputs, not person state),
`arrival_edges.py:64` `live_arrival_slug` (security, fail-closed, audit row 12), `security_lock_regime.py:1717, 2625,
2683-2684, 2729` (lock; the away-lock zone handling is the operator's 2026-11-07 ruling), `presence.py:10122`
(`handle_geofence_event` dispatch by the string it is given; D4 passes `"not_home"` for a zone departure, so no change
here). Changed: `camera_census.py:5001, 6163, 6175`, `transit_validator.py:2434`, `arrival_edges.py:129`,
`security.py:2512`, `presence.py:5726`, `security_garage_auto.py:1316, 1324, 1340`.

---

## 3. Design

### 3.1 One predicate, two call shapes

Add one method on `PersonCensus` (camera_census, next to `_face_latch_veto_source`), e.g.
`_face_home_veto_source(person_entity_id, tracked_name) -> str | None`, returning None (count) or a reason string.
It calls `person_state_for_trust` (REUSED) and, under reading B, `get_person_location` / `get_person_confidence`
(REUSED) on `hass.data[DOMAIN]["person_coordinator"]`. No new module-level home helper: the rule "trust == home" is
the same one `_iter_persons_home_for_trust` applies, and the builder may call `first_person_home_for_trust(hass,
[pid])` directly for the reading-A half to make the reuse literal.

`_face_latch_veto_source` becomes a thin wrapper over it (keeps its name and the `face_dropped_ble_overrule_count`
counter semantics). `transit_validator` calls the same census method (it already holds the census object) instead of
its own `_person_raw` test. Perimeter calls it too, with reading A forced.

### 3.2 Reading A vs reading B (marginal-benefit check)

Who gains from B: a person whose phone's BLE puts them in a house room at >= 0.75 while GPS reads a zone or stale
non-home.

- Site #1 (census): **almost nothing.** A person with an ACTIVE Bermuda room fix is already in the census through the
  BLE path (`ble_persons`, `camera_census.py:401`), and face names are deduplicated against it. The face adds no count.
- Site #2 (body cancel): **real.** Without B, that person's body on an interior camera stays in `unidentified_count`
  and can arm the guest gate. This is the same cost class accepted for the BLE overrule in `PLANNING_census_ble_over_face.md`
  §4.3, but it would now also hit a physically-home GPS user whose phone reads a zone. Builder must confirm whether the
  enhanced census already subtracts BLE-confirmed persons from camera bodies elsewhere; if it does, B's gain here is
  also near zero.
- Site #3 (egress): small; an arriving person at the door usually has GPS `home` (150 m circle) before the camera fires.

Cost of B: one more read per face per tick, a dependency on PersonCoordinator tick freshness (30 s poll), and a
second way to pass the gate (a stale Bermuda room for a person who just left: excluded by the 0.75 bar, since STALE
halves confidence). No new writer, no shared-primitive change.

**Recommendation: reading B for sites #1-#3, reading A for #4** (security de-escalation should not rest on a room fix
that a second phone in the house could produce). It matches the amendment, costs little, and covers the one realistic
false drop (a home GPS user whose phone reads a zone). If the operator wants the rule exactly as worded, A everywhere
is a one-flag difference (§7 knob). **Q1 asks the operator.**

### 3.3 Edges (D4)

NEW pure helpers in `arrival_edges.py` (no HA import, same style as `counted_return`):

- `is_away_reading(v)`: `v` is a str, not `home`, not in `_UNREAL`, not empty. (`not_home` and any zone name pass.)
- `is_departure_edge(old, new)`: `old == "home" and is_away_reading(new)`.
- `is_arrival_edge(old, new)`: `new == "home" and is_away_reading(old)`.

`residency.py:127` switches to `is_departure_edge` (byte-identical; parity test). The three listeners read RAW state,
not trust state, on purpose: they are `state_changed` edge listeners and the BLE overrule is a tick-level value with
no event of its own, so a trust read cannot create an edge. This matches PRESENCE §1 row 110/127 ("edge-triggered
readers stay raw by design").

---

## 4. Config-boundary and state cases (must be tested)

| Case | Reading A | Reading B | Notes |
|---|---|---|---|
| `person.*` missing for the slug (mis-keyed, second install) | drop | drop unless room fix | resolved through `person_entity_for_slug` first (L4 miss path); still missing = drop. Was counted before (fail-open). |
| `unknown` at boot (HA restore not done) | drop | drop (PersonCoordinator data empty -> location `unknown`) | fail-closed during boot; census has the boot settle gate (PRESENCE §8). |
| `unavailable` | drop | drop unless room fix | |
| BLE overrule tick (GPS home, own BLE away) | drop (`ble_overrule`) | drop (location `away`) | unchanged from today. |
| `StatZon*` / any named zone | drop (`zone`) | drop unless room fix | the fix. |
| Zone overlapping `zone.home` edge, person physically on the driveway | drop | count if Bermuda places them in a room at >= 0.75 | Q3 in the iCloud3 audit; not observed. |
| Known face guest (`known_face_guests`, no `person.*`) | see Q2 | see Q2 | live list is `[]`. |
| `CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS = False` | still requires home; the overrule branch is skipped (raw read) | same | flag keeps its meaning: whether to consult the overrule. |
| `FACE_TRUST_REQUIRES_HOME = False` (kill) | byte-identical to develop | same | |
| Egress **exit** crossing, BLE-only person whose tracker already flipped `not_home` | vetoed (as today) | vetoed unless still in a room | unchanged behaviour for BLE-only persons. |
| Egress **entry**, person's `person.*` still `not_home`/zone when the door camera fires | vetoed (as today for not_home; new for zone) | same | a name lost on arrival; the crossing still counts as a body. Accepted. |

Edge cases (D4): `home -> StatZon2` = departure; `StatZon2 -> home` = arrival; `home -> unknown` nothing;
`unknown -> home` nothing in these three listeners; `StatZon1 -> StatZon2` nothing; `not_home -> StatZon` inside the
garage hold keeps the hold (today it cancels it, `security_garage_auto.py:1316`).

Restart: no new persisted state. Garage depart holds are already not persisted. After a restart, faces for a person
whose `person.*` has not restored are dropped until it does (seconds). PersonCoordinator's first tick makes reading B
available after ~30 s.

Wigton: no iCloud3, only `zone.home`, no user zones. For `home`/`not_home` states every site is byte-identical. The
only change there is `unknown`/`unavailable`/missing now fail closed. URA is disabled at Wigton (re-enable runbook)
and the code freeze ("No new code until [phones come online]") applies to Wigton-specific work; this is shared code
and ships to Madrone. Installing it at Wigton does not need to wait, because it is inert until URA is re-enabled and
behaves identically on a two-state person set.

---

## 5. Deliverables

### D0: Replay probe (measure first, read-only, ura-prober)

One-shot script over the HA recorder (retained from 12-24 05:49; 12-22/12-23 are purged, say so) and the URA DB
(`census_snapshots`, `house_state_log`, `person_presence_snapshots`, `memory_episodes` `egress_identity_outcome`,
`perimeter_gate_decision`), 12-22..01-01. For every fresh face label (`sensor.frigate_*_last_camera_2` and the
interior `*_last_recognized_face*` legs) compute: old decision (develop predicate), reading-A decision, reading-B
decision (using the `person_presence_snapshots` location + confidence nearest in time). Also count person edges that
D4 would newly classify (home <-> zone) per person.

Acceptance:
- **Verify:** a table of (label, camera, person, person state, old, A, B) with counts of decisions that differ.
- **Verify:** expected outcome: 0 differences in 12-24..01-01 (audit: no label landed during a zone run). A non-zero
  A-vs-B difference is the evidence for Q1. If old-vs-A differs on a label where the person was genuinely home, stop
  and report before build.
- **Test:** none (probe). Script kept in `.claude/scratch/`.
- **Live:** n/a.

### D1: Census face latch requires home (sites #1, #1b)

Acceptance:
- **Verify:** with `person.oji_udezue = "StatZon2"` and a fresh Oji label, `_get_face_recognized_person_names` returns
  `[]`; with `home`, returns `["oji_udezue"]`. Under a plausible different failure (the face sensor unresolved) the
  result is also `[]`, so the test also asserts the per-reason drop counter (`face_dropped_by_reason["zone"] == 1`),
  which stays 0 in the unresolved case.
- **Verify:** `face_person_would_be_vetoed("oji_udezue")` is True for `StatZon2`, `unknown`, missing; False for `home`.
- **Sensor:** `sensor.universal_room_automation_persons_in_house` gains attribute `face_dropped_by_reason`
  (dict, unrecorded like the existing `face_dropped_ble_overrule_count`).
- **Test:** `test_face_trust_home_rule.py::test_census_face_zone_state_dropped`, `::test_census_face_unknown_dropped`,
  `::test_census_face_missing_person_dropped`, `::test_census_face_home_counted`,
  `::test_census_face_ble_overrule_dropped` (regression of §10 #28), `::test_reading_b_room_fix_counts`,
  `::test_reading_b_stale_room_below_bar_dropped`, `::test_kill_switch_byte_identical`; extend
  `test_layer_l4_veto_miss_path.py` oracles (a `StatZon2` person is vetoed).
- **Live:** `face_dropped_by_reason` present on the sensor; with Oji in a zone and no label, it stays `{}`;
  `identified_persons` empty while every resident is away.

### D2: Interior body cancel requires a resolved, home person (site #2)

Resolve the fresh label to a slug through the census's canonical resolver (registry / face-library map; no entity-id
or name parsing). Cancel one body only if that slug is a tracked person passing the home rule.

Acceptance:
- **Verify:** camera count 1, fresh label "Ziri", `person.ziri = not_home` -> unrecognised contribution 1 (today 0).
  Same with `home` -> 0. Label that does not resolve to a tracked person -> 1 (today 0). Discriminates against "face
  sensor not fresh" because the test holds freshness constant and varies only person state.
- **Sensor:** new counter `body_cancel_refused_by_reason` on the same sensor.
- **Test:** `test_face_trust_home_rule.py::test_body_cancel_person_away_no_cancel`, `::test_body_cancel_home_cancels`,
  `::test_body_cancel_unresolved_label_no_cancel`, `::test_body_cancel_zone_no_cancel`.
- **Live:** with the family away, an interior label produces `body_cancel_refused_by_reason` > 0 and no drop in
  `unidentified_count`.

### D3: Egress identity and perimeter de-escalation require home (sites #3, #4) and delete #5

Acceptance:
- **Verify:** two legs agreeing on "oji_udezue" at 0.9 with `person.oji_udezue = StatZon1` -> outcome `vetoed`,
  `person_state = "StatZon1"`; with `home` -> attached.
- **Verify:** `_known_identity_for` returns None for an `egress_event` 0.9 entry, a `face_leg` >= 0.9 leg, and a
  synthetic hit, each for a resident reading `StatZon1`; returns the slug when `home`. Each branch has its own test
  (three branches = three mutation anchors).
- **Verify:** `is_face_leg_person_vetoed` no longer exists; `grep` finds no reference.
- **Test:** `test_face_trust_home_rule.py::test_egress_veto_zone`, `::test_egress_attach_home`,
  `::test_d105_egress_event_branch_requires_home`, `::test_d105_face_leg_branch_requires_home`,
  `::test_d105_synthetic_branch_requires_home`, `::test_d105_uses_reading_a_even_if_b_enabled`.
- **Live:** `egress_identity_outcome` rows keep flowing with non-null `outcome`; any `vetoed` row carries a
  `person_state` string (not null). No perimeter `egress_known_person` row while residents are away.

### D4: Departure / arrival edges treat a named zone as away

Sites: `security_garage_auto.py:1316, 1324, 1340` (+ `arrival_edges.stale_source_departure:129`),
`security.py:2512` (arrival), `presence.py:5726` (geofence leave), `residency.py:127` (refactor, no behaviour change).

Acceptance:
- **Verify:** `home -> StatZon2` starts the garage depart hold; `StatZon2 -> home` adds a 10-min expected arrival;
  `home -> StatZon2` kicks `geofence_leave`; `home -> unknown` does none of these; `unknown -> home` adds no expected
  arrival; `not_home -> StatZon1` inside a depart hold keeps the hold.
- **Verify:** residency records are identical before/after on a fixed edge list (parity).
- **Test:** `test_person_zone_edges.py::test_is_away_reading_table`, `::test_garage_hold_on_zone_departure`,
  `::test_garage_hold_survives_not_home_to_zone`, `::test_garage_confirm_zone_state`,
  `::test_stale_source_departure_zone`, `::test_security_expected_arrival_from_zone`,
  `::test_geofence_leave_on_zone`, `::test_unknown_edges_ignored`, `::test_residency_parity`.
- **Live:** next Oji `StatZon -> home` (on return) shows an expected-arrival log line; not observable while he is
  abroad, so in-suite only until then (state this in the README).

### D5: Docs

PRESENCE doc §1 row 127 + §10 new entry (§0.2), IDENTITY manual §5.5 note that the face-trust sites now require F1
home, and the ledger line that the 24-33 ms flashes remain (§8).

---

## 6. Mutation anchors (framing C)

Each must turn a named test red when neutered alone:

1. `_face_home_veto_source` reading-A comparison (`== "home"` -> `!= "not_home"`) -> `test_census_face_zone_state_dropped`.
2. Reading-B bar (`>= bar` -> `>= 0`) -> `test_reading_b_stale_room_below_bar_dropped`.
3. Body-cancel person gate (skip the check) -> `test_body_cancel_person_away_no_cancel`.
4. Body-cancel unresolved-label branch (treat unresolved as pass) -> `test_body_cancel_unresolved_label_no_cancel`.
5. Transit veto call (revert to `_person_raw == "not_home"`) -> `test_egress_veto_zone`.
6-8. D10.5 per branch (egress_event / synthetic / face_leg) -> the three `test_d105_*` tests.
9. `is_away_reading` (drop the zone case) -> `test_is_away_reading_table` and `test_garage_hold_on_zone_departure`.
10. Each of the three edge call sites individually -> its own D4 test.
11. Kill switch path -> `test_kill_switch_byte_identical`.

---

## 7. Knobs

| Name | Rung | Default | Why | Kill semantics |
|---|---|---|---|---|
| `FACE_TRUST_REQUIRES_HOME` | 1 (module const, `const.py`) | True | A safety rule on identity; changing it should need review | False = exact develop behaviour (raw `not_home` veto, no body-cancel check, no D10.5 check) |
| `FACE_TRUST_ROOM_FIX_COUNTS` | 1 | True if Q1 = B, else False | Reading B on/off; one flag so the operator's literal A is one edit | False = reading A everywhere |
| Reading-B confidence bar | REUSED `CONSUMER_CLASS_MIN_CONFIDENCE["notification"]` (0.75) | 0.75 | same bar the sighting room-answer uses | n/a |
| `CENSUS_FACE_RECOGNITION_WINDOW_SECONDS` | REUSED, unchanged | 1800 | | |
| `CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS` | REUSED, unchanged | True | | |

D4 adds no number.

---

## 8. Non-goals

- House-state AWAY veto and PersonCoordinator zone classification (correct, 717/717).
- The away lock's named-zone handling (operator ruling 2026-11-07) and the lock's `live_arrival_slug`.
- Home-positive readers already on `== "home"` (HVAC, aggregation, residents_home).
- `_get_face_recognized_persons_fresh` (body corroboration, stays raw per PRESENCE row 127).
- Exterior-camera faces feeding the census at all (the 12-27 "outdoor faces don't count inside" ruling). Reading A
  fixes the observed incident, but a face on an exterior camera for a person who IS home still counts. Card it
  separately if wanted; it is a different rule (camera role), not a person-state rule.
- Perimeter alert naming "Identified: X" (`perimeter_alert.py:1972-2014`, display): see Q3.
- Frigate retraining (operator-side).
- Frigate score plumbing (URA reads no score; audit).
- The 24-33 ms `X -> home -> X` flashes recorded as counted arrivals (audit Q3; known residual, own card).
- `security.py:2521` "not_home -> zone = approaching, 30-min expected arrival": with stationary zones this fires for a
  person entering a zone 10,000 km away. Alarm sanction only while armed (disarmed, auto-follow off). Finding, not
  fixed here (Q4).
- **Out-of-scope finding (separate measured card):** every home-positive trust reader shares the same one-way limit,
  because `person_state_for_trust` only demotes home to away: `sensor.py:6643`, `presence.py:5519-5548`
  (`get_residents_home`), `house_status.py:244`, `aggregation.py:4866,5000`, `hvac.py:3574,4175`,
  `hvac_zones.py:3016`, `hvac_fans.py:1554`. A person physically home with a zone or stale non-home GPS reads "not
  home" in all of them. Whether that ever happens needs a recorder probe (home reading absent from the current window);
  do not widen them in this cycle.

---

## 9. Tier

Tier 2-DB (three framing-disjoint reviews + live validation), per the house-state rule: D1/D2 change census inputs to
house state and the guest gate. Not Tier 3: no reserve/state-machine threading; the surface is four call sites of one
predicate plus three edge listeners, all enumerated above. Suggested framings: A = predicate correctness + config
boundaries (§4); B = cross-coordinator effects (census -> presence -> lock/HVAC, egress -> perimeter, residency
parity, restart); C = mutation per §6. Plan review: one adversarial pass, which must re-run the §2.3 grep and read
the PRESENCE doc fully.

---

## Open questions for the operator

- **Q1.** Reading A exactly as you said ("only while person.* is home"), or reading B (also count when URA's BLE puts
  the person in a house room at 0.75+)? B protects a person who is home but whose phone GPS is stuck in a zone. The
  planner recommends B for census/egress and A for alert softening.
- **Q2.** Known face guests have no `person.*`. Should their faces keep today's behaviour (no person check), or count
  never? Live list is empty, so this is about future guests.
- **Q3.** Apply the same rule to the "Identified: X" name on perimeter alerts (display only)? Default here: no.
- **Q4.** The security "approaching a zone" branch adds a 30-min expected arrival when someone enters any zone,
  including a stationary zone abroad. Leave it, or restrict it to zones near home (separate card)?
