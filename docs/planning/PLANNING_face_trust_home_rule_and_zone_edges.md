# PLANNING: a face counts a person only while their person.* is home; person edges treat a named zone as away

Cards: FRIGATE-FACE-MISLABEL-OJI-1 (primary), ICLOUD3-STATZONE-PRESENCE-AUDIT-1 (folded in).
Tier: **2-DB** (census inputs to house state; alert de-escalation; alarm sanction). See §9.
Author: ura-planner, 2027-01-01. Plan review: `docs/reviews/plan-review/PLAN_REVIEW_face_trust_home_rule_and_zone_edges.md`
(FIX-THE-PLAN, 3 HIGH / 7 MEDIUM / 3 LOW); every finding is folded into this document. Status: ready for build
dispatch once the orchestrator confirms the review findings are closed.

## Charter (operator, verbatim, 2027-01-01)

- Face rule: "a face counts a person only while their person.* is home". Follow-up pick: **"Strict everywhere"**.
- "Don't we have a presence fusion primitive that check phone ble always? I want to make sure we're not duplicating code."
- Alert softening: "Keep the new rule on it".
- Face guests without a `person.*`: **"Keep today's behaviour"**.
- "Identified: X" name on perimeter alerts: **"Drop the name when away"**.
- `security.py` not_home -> any zone expected arrival: **"Yes, fix in this cycle"**.
- iCloud3: "make sure it's not messing up our presence work".
- Carried from the card (12-27): "Pool service; outdoor faces don't count inside".

---

## 0. Institutional context verified

### 0.1 Reading

Read completely this cycle: `docs/Coordinator/PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` (all of §0-§11, the header
ship paragraphs, the §10 ledger #1-#44, gold patterns), `docs/Coordinator/IDENTITY_FUSION_CAMERAS_MANUAL.md` (all of
§1-§7), `docs/architecture/SENSOR_FLEET_CLASSES.md`, `AUDIT_face_label_trust_consumers_2026_12_31.md`,
`AUDIT_icloud3_stationary_zone_presence_2027_01_01.md`, the plan review, and the two cards. Nothing here touches sensor
classes.

What the full read changed in this plan:
- GUEST no longer reads instantaneous evidence. It follows the night-stay latch over the DB (PRESENCE §2 step 3,
  manual §6 GUEST-GATE row). The body cancel (site 2) therefore reaches path α, `visitors_present` (display) and the
  census `unidentified_count`, and the 30-min guest-room gate only with the stay rule off. The 12-31 audit's "guest
  gate" wording is stale on this point.
- PRESENCE §1 row 127 and manual §5.4 both say the egress face veto and `transit_validator` stay on raw state. This
  plan moves them to the trust reader; both docs change in the ship commit (D6).
- Manual §2.1 ("the five identity vetoes ... zero or several matches keep today's fail-open answer") becomes four
  vetoes, and fail-closed for the face sites (D6).
- The gold-pattern "STALE concept split" (PRESENCE, gold patterns) is respected: `_ble_home_by_area` counts ACTIVE only;
  this plan does not align it with anything.

### 0.2 Prior art, REUSE or BUILD per piece

| Piece | Verdict | Where |
|---|---|---|
| "Is this person home" (GPS + own-BLE overrule) | **REUSED** `person_state_for_trust` | `person_coordinator.py:144-165` |
| Rule "trust state reads exactly home" | **REUSED** `first_person_home_for_trust(hass, [pid])` (same rule as `persons_home_for_trust`) | `person_coordinator.py:168-191` |
| BLE overrule engine | REUSED `effective_person_state` | `person_coordinator.py:858-886` |
| BLE fusion already counting a home person in the census | REUSED, unchanged: `_get_ble_persons` (any PC location other than away/unknown, incl. forced `home`) unioned with face names | `camera_census.py:2996-3013`, union `:6968-6973`; PRESENCE §10 #26 |
| BLE per-area body cancel | REUSED and split: `_ble_home_by_area` (ACTIVE residents in a real room, per area) | `camera_census.py:3326-3366`, Step 3 `:6587-6613` |
| Census face-latch predicate | REUSED, changed in place: `_face_latch_veto_source` | `camera_census.py:6152-6177` (call `:6899`) |
| Sighting veto hint | REUSED, inherits: `face_person_would_be_vetoed` | `camera_census.py:6125-6135` |
| Slug -> `person.*` id | **REUSED** `person_ids.person_entity_for_slug` (exact id, else the one `person` whose id or `friendly_name` slugs match) | `person_ids.py:67-110` |
| Face label -> resident slug | **REUSED** `PersonCensus._canonical_person_slug` + membership in `tracked_person_slugs()` (the manual §4.2 "one mapper"; §4.5a uses the same membership test). It is exact tracked-slug match, else a unique first-token match, else pass-through (`camera_census.py:4393-4425`), so "resolved" = result in `tracked_person_slugs()`. A Frigate face-library label is not an entity id; this is the sanctioned mapper, not an entity-name guess. | |
| Departure/arrival "real away reading" | Rule exists only inline at `residency.py:125-128`. **NEW** pure helpers `is_away_reading(v)`, `is_departure_edge(old, new)`, `is_arrival_edge(old, new)` in `arrival_edges.py` beside `_UNREAL` (`:154`) and `counted_return` (`:175-190`). `residency.py:127` calls `is_departure_edge` (byte-identical, parity test). | greps below |
| Stale-departure judge | REUSED, widened: `arrival_edges.stale_source_departure` judges only `not_home` (`:129`); gate becomes `is_away_reading`. Sole caller `security_garage_auto.py:1342`. | |
| Distance from home for the zone-approach branch | **REUSED** HA `homeassistant.util.location.distance` and `hass.config.latitude/longitude` (HA base config; portability rule). Builder confirms the util's signature in the installed HA before use. | |
| Kill switch for the face rule | **NEW** rung-1 `FACE_TRUST_REQUIRES_HOME`. Nothing equivalent: `CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS` (`const.py:5905`) only decides whether to consult the overrule. | |
| Zone-approach radius | **NEW** rung-1 `SECURITY_APPROACH_ZONE_MAX_KM` (no equivalent after grep of `const.py` for `APPROACH`, `ZONE_.*KM`, `RADIUS`). | |

Greps run (develop, 01-01):
```
grep -rn "def .*away.*(\|def .*departure.*(" --include=*.py custom_components/...   # no person-state away predicate
grep -n "^def \|^_UNREAL\|_NOT_ARRIVED" arrival_edges.py   # no is_away; live_arrival_slug, counted_return, stale_source_*
grep -rn '== "not_home"\|!= "not_home"' --include=*.py      # triaged in §2.4
grep -rn "is_face_leg_person_vetoed\|face_person_would_be_vetoed\|_face_latch_veto_source" custom_components quality
grep -rn "get_person_location(" --include=*.py              # aggregation, house_status, person_sighting
grep -n "CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS\|APPROACH\|RADIUS" const.py
```
Prior plans: `PLANNING_census_ble_over_face.md` (rev 4), `PLANNING_census_ble_cancel_unrecognized` (per-area cancel
invariants I1-I3, quoted in the `_ble_home_by_area` docstring), `PLANNING_presence_gps_assistive.md`,
`PLANNING_house_state_axes_step1.md`, `PLANNING_lock_suspicious_arrival_hold.md`, `PLANNING_perimeter_egress_mute_scoped.md`.
Memory: identity model F1-F5, registry-not-names, fire-check + forward trace, portability, Wigton not fully configured.
Code read for the ranges cited in this plan.

---

## 1. Falsifiable invariants

Let `HOME(p)` mean `person_state_for_trust(hass, person_entity_for_slug(p)) == "home"` at decision time. Missing entity,
`unknown`, `unavailable`, `not_home`, any named zone, and a BLE-overruled GPS home are all not `HOME`.

**INV-FACE.** For every tracked resident p, in every reachable state and config with `FACE_TRUST_REQUIRES_HOME` True,
a face label naming p never:
- (a) adds p to the house census `identified_persons` or `face_recognized_count` unless `HOME(p)`;
- (b) removes a body from the interior unrecognised count unless the label resolves to a tracked resident p with
  `HOME(p)`, and p is not already removed from that camera's area by the BLE per-area cancel;
- (c) attaches p to an egress crossing unless `HOME(p)` at crossing time (the check is at crossing time only; a later
  change of p's state does not evict a registration inside its 300 s union TTL);
- (d) de-escalates a perimeter alert as a known person unless `HOME(p)` (every D10.5 branch);
- (e) mutes a perimeter edge through a stored crossing unless that crossing passed (c);
- (f) puts p's name in an "Identified: X" perimeter alert line unless `HOME(p)`.

Known face guests (non-resident slugs with no `person.*`) keep today's behaviour at every site (operator).

**INV-EDGE.** In the garage depart hold (`security_garage_auto.py`), the security expected-arrival add
(`security.py`) and the presence geofence LEAVE (`presence.py:5726`): a departure is `home -> X` with X `not_home` or
a named zone; an arrival (garage, security only) is `X -> home` with X `not_home` or a named zone. `unknown`,
`unavailable` and `None` never create a departure there, and never create an arrival in the garage or security
listeners. The presence geofence ARRIVAL (`presence.py:5699`, `new == home and old != home`) is deliberately out of
this clause: an `unknown -> home` F5 arrival there is today's behaviour and stays (the lock and residency consumers
apply their own counted-return rule).

**INV-APPROACH.** A `not_home -> <named zone>` edge adds the 30-min expected arrival only when the person's own GPS fix
on that edge is within `SECURITY_APPROACH_ZONE_MAX_KM` of the HA home location. No fix, a radius of 0, or a fix farther
away = no expected arrival.

How reviewer D breaks them: a label for a person reading `StatZon2`; a slug with no `person.*` that is a tracked
resident (mis-keyed); a known guest slug; the BLE-overrule tick; boot before `person.*` restores; a resident home with a
BLE room fix in the same area as a fresh label of him and a guest beside him; a 0.9 reaching D10.5 by the `face_leg` or
synthetic branch; a crossing stored while the resident was home then muting 100 s later; a StatZone created 10,000 km
away while the house is armed_away.

---

## 2. Producer and consumer checks

### 2.1 Producer: `HOME(p)`

- `person.*` is HA's aggregation. Oji's GPS (mobile_app) reads `StatZon1/2/3` for 85% of his away time (audit Q3); the
  others carry only BLE trackers (`home` / `not_home`). iCloud3 creates a StatZone only outside `zone.home`
  (`stationary_zone.py:85-91`) but one can overlap the home edge by up to 25 m.
- `person_state_for_trust` returns raw state except `not_home` for a GPS-home overruled by the person's own BLE. **It
  never promotes to home.** The BLE side is already covered elsewhere: a person BLE places in a room, or whose
  `person.*` reads home, is in the census through `_get_ble_persons` (PC forces `location = home` when `person.*` is
  home, `person_coordinator.py:1363-1368`), and is removed from camera bodies per area by the BLE cancel. That is the
  fusion primitive the operator asked about; this plan adds no second copy of it.
- **Consequence of strict A, stated plainly:** after this change a face adds an identity to the census (site 1) only
  in the window where the person coordinator lags `person.*` (boot, first tick, the 30 s poll after a home edge). At
  all other times a HOME person is already counted by BLE, and a non-HOME person's face is dropped. What remains of
  the face path at site 1 is (i) the drop itself, and (ii) `face_recognized_count` for the path α clause, which is
  redundant while a HOME person also makes `all_tracked_persons_away` false. This is the operator's rule applied
  honestly, not a side effect to discover later.
- Health: good. 717/717 Oji snapshots `away` since 12-24 (audit row 7).

### 2.2 Consumers: the face-trust sites

| # | Site (file:line) | Today | New rule | Consumer class (manual §5.5) | F-fact |
|---|---|---|---|---|---|
| 1 | Census face latch `_face_latch_veto_source` `camera_census.py:6152-6177`, called `:6899` | drop iff raw `not_home` or trust `not_home` (fail-open) | count iff `HOME(p)`; drop reason `not_home` / `zone` / `unknown` / `missing` / `ble_overrule` | Trust (census -> path α, nobody-home via `census_count`, ARRIVING) | consumes F4 + F1, feeds F2 |
| 1b | `face_person_would_be_vetoed` `:6125-6135` -> `census_would_veto` stamped at emit `person_sighting.py:754`; read by the "where is X" reply `:1084-1087` and interior named placement `_named_by_room` `:1527-1532` | same predicate as #1 | inherits #1 | **Notification** (where-is reply, bar 0.75) + **display placement** (`sensor.ura_interior_awareness`) | F4 + F1 |
| 2 | Interior body cancel `_get_unrecognized_camera_count` `:6539-6550` | `max(0, count-1)` on any fresh non-sentinel label | cancel one body only if the label resolves to a tracked resident p with `HOME(p)` AND p is not in the BLE-ACTIVE set of that camera's area | Trust (`unidentified_count` -> path α, `visitors_present` display, 30-min room gate only with stay rule off) | F4 + F1, feeds F2 |
| 3 | Egress identity veto `transit_validator.py:2413-2444` | veto iff raw `not_home` | attach iff `HOME(p)` at crossing time; else outcome `vetoed`, `person_state` = the trust value | Trust (census union `register_egress_face`, entry only, 300 s), notification ("X arrived/left" at 0.75) | F3 attach + F1 |
| 4 | Perimeter D10.5 `_known_identity_for` `perimeter_alert.py:6905-6991`, branches `egress_event`, `egress_synthetic+src`, `face_leg` / `face+src` | no person check (egress_event inherits #3 raw) | a resident slug must pass `HOME(p)` in every branch; guests unchanged. Also feeds the "that was X" follow-up (same function) | Security de-escalate (>= 0.9) | F3/F4 + F1 |
| 4b | Perimeter egress mute `_crossing_fail_reason` `perimeter_alert.py:6484-6500` | any stored resident crossing >= 0.9 non-synthetic mutes covered cameras | inherits #3 (a crossing for a non-HOME resident never carries `person_id`, so reason `EGRESS_MUTE_REASON_VETO`); no code change at the site, test only | Security suppress (>= 0.9) | F3 |
| 5 | Perimeter naming "Identified: X" `perimeter_alert.py:2004-2050` | any fresh leg >= 0.60 names the slug | skip a leg whose slug is a tracked resident failing `HOME(p)`; guests unchanged. Text only; severity untouched | Notification naming (display text) | F4 + F1 |
| 6 | `is_face_leg_person_vetoed` `camera_census.py:4979-5001` | raw `not_home`, no production caller | **DELETE** (dead, duplicate open-by-default predicate, footgun if re-wired). Refs: `test_layer_l4_veto_miss_path.py:87,120`, comment `transit_validator.py:2081-2082` (reword), PRESENCE row 127, manual :205 | none | none |

Fire check (audits, 12-22..01-01): #1 changed one decision (12-23, house states 9405-9407). #2: one interior label, no
hiding evidenced. #3: 0 attached. #4/#4b/#5: 0 rows (`egress_known_person` 0, "Identified:" 0). Only #1 has fired
harmfully; the rest are latent.

Forward trace: #1/#2 -> house state (away / arriving / home) -> HVAC presets; locks release only on an operator
trigger from a house edge (PRESENCE §1 row 109), so no unlock path. #3 -> census union (300 s) + named NM. #4/#4b ->
alert severity / mute. #5 -> message text. #1b -> NM "where is X" reply + interior awareness sensor.

### 2.3 Consumers: the edge and approach sites

| Site | Today | New | Class |
|---|---|---|---|
| Garage depart hold start `security_garage_auto.py:1324` | `old == home and new == not_home` | `is_departure_edge(old, new)` | Security/comfort (garage close) |
| Garage hold cancel `:1316` | any `new != not_home` cancels | cancel only if `not is_away_reading(new)` (so `not_home -> StatZon` keeps the hold; `unknown` cancels, as today) | same |
| Garage confirm `:1340` + `stale_source_departure:129` | `== not_home` | `is_away_reading` | same |
| Garage home edge `security_garage_auto.py:1312` (`auto_open.note_home_edge`: lead-watch `_note_arrival` + door-pairing learning; added in the review fix-up, A-1) | `new == home and old not in (home, None)` (so `unknown` / `unavailable -> home` counted) | `is_arrival_edge(old, new)` | Comfort/security (garage auto-open arrival evidence) |
| Security expected arrival `security.py:2512` | `not_home -> home` | `is_arrival_edge(old, new)` | Security (alarm sanction) |
| Security approach `security.py:2520-2528` | `not_home -> any zone` adds 30 min | INV-APPROACH (distance gate) | Security (alarm sanction) |
| Presence geofence leave `presence.py:5726` | `home -> not_home` | `is_departure_edge(old, new)` then `handle_geofence_event(entity_id, "not_home")` (the string `handle_geofence_event` dispatches on, `presence.py:10118-10124`) | Trust trigger (inference latency) |
| Residency `residency.py:127` | inline rule | `is_departure_edge` (parity) | unchanged |

Why `security.py:2520` is in scope (review HIGH-3): `SanctionChecker.check_entry` returns SANCTIONED when ANY expected
arrival exists, for any person or door (`security.py:306-308`), before the ARMED_AWAY escalation (`:381-385`);
SANCTIONED maps to a LOW log (`:1781`). Repro: house armed_away for a trip, Oji's GPS goes `not_home -> StatZon2` in
Lagos -> for 30 min a door entry at home is not alarmed. Stationary zones fire exactly when the house is armed away.

Raw vs trust for edges: these are `state_changed` listeners. The BLE overrule is a per-tick value with no event, so a
trust read cannot create an edge. They stay on raw state (PRESENCE §1 rows 110/127: edge-triggered readers stay raw).

### 2.4 Other `not_home` sites (triage, unchanged)

`person_coordinator.py:448, 456, 509, 803, 961, 967, 1026` (tracker-level BLE / WiFi axes, not person state);
`person_profiles.py:147`, `aggregation.py:6496, 6578` (room-name maps and URA location-sensor restore skip lists);
`arrival_edges.py:64` `live_arrival_slug` (security, fail-closed direction, audit row 12);
`security_lock_regime.py:1717, 2625, 2683-2684, 2729` (lock; away-lock zone handling is the operator's 2026-11-07
ruling); `presence.py:5727` (the `handle_geofence_event` call itself), `presence.py:10122` (dispatch by string).
Reviewers should re-run the grep and check these.

---

## 3. Design

### 3.1 One predicate

Add `PersonCensus.face_home_veto_reason(slug) -> str | None` next to `_face_latch_veto_source` (public, because
transit and perimeter reach the census only through public delegates, PRESENCE header RA6). It resolves the entity with
`person_entity_for_slug`, reads the raw state once (for the reason label), and calls `first_person_home_for_trust(hass,
[entity])`. Returns None when `HOME`, else the reason. With `FACE_TRUST_REQUIRES_HOME` False it returns exactly what
`_face_latch_veto_source` returns today (raw `not_home` / `ble_overrule` / None).

- `_face_latch_veto_source` becomes a wrapper over it (keeps `face_dropped_ble_overrule_count`).
  `CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS` False skips the overrule (raw read) but still requires `home`.
- `transit_validator` replaces its `_person_raw == "not_home"` test with the census call (it already holds the census).
- Perimeter #4 and #5 call it for a slug in `tracked_person_slugs()` only; any other slug (a known guest) takes today's
  path.

### 3.2 Body cancel (site 2) and the double subtraction (review MEDIUM-3)

Today a resident can be removed twice: the face `-1` at `:6547` and the per-area BLE cancel at `:6601-6613`. Repro: Oji
home, BLE ACTIVE in the kitchen, a guest beside him; kitchen camera count 2 with a fresh "Oji" label -> raw 1, then
`ble_here` 1 -> contribution 0; the guest is hidden. Strict A keeps this, because Oji is HOME.

**Recommendation: fix it in D2.** It is contained: it is the same line D2 already edits, it moves only in the safe
direction (fewer hidden bodies), and it needs one extra view of data the census already computes. Split
`_ble_home_by_area` into `_ble_home_persons_by_area() -> {area_id: frozenset(slug)}` (same exclusions: ACTIVE, real
room, mapped area; slugs via `person_ids.slug_of`) and keep `_ble_home_by_area()` as `{a: len(s)}` over it
(byte-identical counts, parity test). Step 1 computes the per-area set once before the camera loop; the face branch
skips the `-1` when the resolved slug is in the set for `camera_info.area_id`. Null-area cameras have no set, so their
face cancel behaves as the HOME rule alone says. The BLE-cancel kill switch off -> no skip (no BLE subtraction will
follow).

### 3.3 Edges (D4)

`arrival_edges.py`, pure, no HA import:
- `is_away_reading(v)`: `v` is a non-empty str, not `home`, not in `_UNREAL`.
- `is_departure_edge(old, new)`: `old == "home" and is_away_reading(new)`.
- `is_arrival_edge(old, new)`: `new == "home" and is_away_reading(old)`.

### 3.4 Approach branch (D4b)

At `security.py:2520-2528`, before `add_expected_arrival(entity_id, 30)`: read `latitude` / `longitude` from the new
person state's attributes (HA copies them from the GPS source), compute the distance to `hass.config.latitude /
longitude` in km, and add only if `distance <= SECURITY_APPROACH_ZONE_MAX_KM`. No coordinates, or a radius <= 0, skips.

Why the person's own fix and not the zone entity's coordinates: `person.*` stores the zone's NAME ("StatZon2"), so
finding the `zone.*` entity means matching that name against zone friendly names, which is name guessing; zones have no
entity-registry rows (review, live read). The person fix is the same geometry (the person is inside that zone) with no
lookup. HA home location comes from base config, which is portable to any install.

**Default 2 km.** The branch exists to pre-sanction someone about to walk in. The home edge itself already adds a 10-min
expected arrival when `person.*` flips home at the 150 m circle, so the zone branch only matters for a person entering a
zone close by (a neighbour, the end of the street) shortly before arriving. 2 km covers that, is under five minutes'
drive, and excludes every stationary zone seen in the audit (all >= 10,700 km). 0 turns the branch off; the operator
can set that if the branch is judged worthless (the marginal gain over the home edge is small, as above).

---

## 4. Config-boundary and state cases (all tested)

| Case | Sites 1-5 | Notes |
|---|---|---|
| Tracked resident, `person.*` missing (mis-keyed, second install) | not HOME: dropped / no cancel / vetoed / no demote / no name | was fail-open. L4 oracle `test_veto_ambiguous_person_keeps_fail_open` inverts for the face sites (D1). |
| `unknown` at boot | not HOME | PC absent -> `person_state_for_trust` falls back to raw (`:144-165`); `ble_persons` empty too, so bodies count as unidentified for seconds; path α needs `unidentified_count == 0`, so it cannot fire AWAY on them. Pinned (LOW-1 test). |
| `unavailable` | not HOME | |
| BLE overrule tick | not HOME (`ble_overrule`) | unchanged from today. |
| `StatZon*` / any named zone | not HOME (`zone`) | the fix. |
| Zone overlapping home edge, person on the driveway | not HOME | bounded cost: a body becomes unidentified, the same cost already accepted for the overrule (`PLANNING_census_ble_over_face.md` §4.3). If his BLE places him in a room, `_get_ble_persons` and the BLE cancel still count and remove him. |
| Known face guest (no `person.*`) | today's behaviour | operator. Live `known_face_guests = []`. |
| `CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS` False | raw read, still requires `home` | |
| `FACE_TRUST_REQUIRES_HOME` False | byte-identical to develop at every site (incl. no double-subtraction skip, no naming skip) | kill switch. |
| BLE-cancel switch off | no double-subtraction skip | |
| Egress exit, BLE-only person already `not_home` | vetoed (as today) | |
| Egress entry, `person.*` still `not_home` / zone when the camera fires | vetoed (zone is new) | name lost, body still counted. |
| Approach: fix 1.5 km away / 10,700 km / no lat / radius 0 | add / no / no / no | D4b. |

Edges: `home -> StatZon2` departure; `StatZon2 -> home` arrival (garage, security); `home -> unknown` nothing;
`unknown -> home` nothing in garage / security, unchanged F5 arrival in presence; `StatZon1 -> StatZon2` nothing;
`not_home -> StatZon` inside a depart hold keeps the hold.

Restart: no new persisted state; garage holds are already RAM. Faces for a person whose `person.*` has not restored
drop until it has (seconds).

Wigton: no iCloud3, only `zone.home`, no user zones. For `home` / `not_home` states every site is byte-identical; only
`unknown` / `unavailable` / missing now block. URA is disabled there and its code freeze covers Wigton-specific work;
this is shared code shipped to Madrone, and installing it at Wigton does not need to wait. D6 adds one line to
`RUNBOOK_wigton_ura_reenable.md`: before re-enable, check each `tracked_persons` slug resolves to a `person.*`, because a
miss now drops faces instead of counting them.

---

## 5. Deliverables

### D0: Replay probe (read-only, ura-prober; go/no-go)

Recorder (from 12-24 05:49; 12-22/23 purged) + URA DB (`census_snapshots`, `house_state_log`,
`memory_episodes` `egress_identity_outcome` / `perimeter_gate_decision`, `notification_log`) for 12-22..01-01. For every
fresh face label: person, trust state, old decision, new decision at sites 1, 2 (incl. the double-subtraction skip),
3, 4, 5. For every person edge: old vs new classification at the four edge sites. For every `not_home -> zone` edge:
distance from home and whether D4b would add.
- **Verify:** table of differences. Expected: 0 face decisions change in 12-24..01-01 (no label landed in a zone run),
  ~53 Oji zone edges newly classified, every zone-approach add removed (all > 10,700 km). A changed decision where the
  person was genuinely home stops the build and is reported.
- **Live:** n/a. Script in `.claude/scratch/`.

### D1: Census face latch requires HOME (#1, #1b)
- **Verify:** `person.oji_udezue = StatZon2`, fresh Oji label -> `_get_face_recognized_person_names` returns `[]` and
  `face_dropped_by_reason["zone"] == 1`; `home` -> `["oji_udezue"]`. An unresolved face sensor also gives `[]` but leaves
  the counter at 0, which is what discriminates.
- **Verify:** a sighting of a `StatZon2` resident is not named in the "where is X" reply and not placed by
  `_named_by_room`; a `home` resident is.
- **Sensor:** `sensor.universal_room_automation_persons_in_house` attribute `face_dropped_by_reason` (unrecorded).
- **Test:** `test_face_trust_home_rule.py::test_census_face_zone_dropped`, `::test_census_face_unknown_dropped`,
  `::test_census_face_missing_person_dropped`, `::test_census_face_home_counted`,
  `::test_census_face_ble_overrule_dropped`, `::test_latch_flag_off_still_requires_home`,
  `::test_sighting_reply_not_named_when_zone`, `::test_interior_placement_skips_zone_person`,
  `::test_boot_unknown_person_no_path_alpha_away`, `::test_kill_switch_byte_identical`.
  `test_layer_l4_veto_miss_path.py`: remove the `is_face_leg_person_vetoed` SITES key; in
  `test_veto_ambiguous_person_keeps_fail_open` the face sites (`face_person_would_be_vetoed`,
  `_get_face_recognized_person_names`, `_resolve_egress_face_identity_ex`) now expect vetoed (fail closed);
  `_derive_ble_crossing_trackers` keeps fail-open (not a face site). Rename the test to say so.
- **Live:** attribute present; `identified_persons` empty while every resident is away.

### D2: Body cancel requires a resolved HOME resident, no double subtraction (#2)
- **Verify:** count 1, fresh "Ziri", `person.ziri = not_home` -> contribution 1 (today 0); `home` -> 0; label "Bob"
  (pass-through, not tracked) -> 1; Oji HOME + BLE ACTIVE in the kitchen + count 2 + fresh "Oji" -> final kitchen
  contribution 1 (today 0). Freshness is held constant, so only person state / BLE set varies.
- **Verify:** `_ble_home_by_area()` counts equal `len()` of the new per-area sets on a fixture (parity).
- **Sensor:** counter `body_cancel_refused_by_reason` (`not_home`, `zone`, `unknown`, `missing`, `unresolved`,
  `ble_already_cancelled`).
- **Test:** `::test_body_cancel_person_away_no_cancel`, `::test_body_cancel_home_cancels`,
  `::test_body_cancel_unresolved_label_no_cancel`, `::test_body_cancel_zone_no_cancel`,
  `::test_body_cancel_not_double_with_ble`, `::test_ble_home_by_area_parity`,
  `::test_body_cancel_ble_switch_off_no_skip`.
- **Live:** with the family away, an interior label raises `body_cancel_refused_by_reason` and `unidentified_count` does
  not drop.

### D3: Egress, perimeter de-escalation, mute, naming (#3, #4, #4b, #5) and delete #6
- **Verify:** two legs agreeing on oji_udezue at 0.9 with `StatZon1` -> `vetoed`, `person_state = "StatZon1"`; `home`
  -> attached.
- **Verify:** `_known_identity_for` returns None for a `StatZon1` resident on each of the three branches; returns the
  slug when `home`; a known-guest slug behaves as today.
- **Verify:** a crossing for a `StatZon1` resident never mutes (reason veto); one for a `home` resident does.
- **Verify:** "Identified: Oji" is absent from an alert while Oji reads `StatZon1` and present when `home`; severity is
  identical in both; a guest name still appears.
- **Verify:** `is_face_leg_person_vetoed` has no reference left.
- **Test:** `::test_egress_veto_zone`, `::test_egress_attach_home`, `::test_d105_egress_event_branch_requires_home`,
  `::test_d105_synthetic_branch_requires_home`, `::test_d105_face_leg_branch_requires_home`,
  `::test_d105_guest_unchanged`, `::test_egress_mute_zone_person_not_qualifying`, `::test_egress_mute_home_person_mutes`,
  `::test_perimeter_name_dropped_when_away`, `::test_perimeter_name_kept_when_home`, `::test_perimeter_name_guest_kept`,
  `::test_perimeter_name_severity_unchanged`.
- **Live:** `egress_identity_outcome` rows keep flowing; a `vetoed` row carries a non-null `person_state`; no
  `egress_known_person` / `egress_mute` suppression row and no "Identified:" line naming a resident who is away.

### D4: Departure / arrival edges treat a named zone as away
- **Verify:** `home -> StatZon2` starts the garage hold and kicks `geofence_leave`; `StatZon2 -> home` adds a 10-min
  expected arrival; `home -> unknown` does none; `unknown -> home` adds no expected arrival (and the presence F5 geofence
  arrival still fires, unchanged); `not_home -> StatZon1` inside a hold keeps it; residency records are identical
  before/after on a fixed edge list.
- **Test:** `test_person_zone_edges.py::test_is_away_reading_table`, `::test_garage_hold_on_zone_departure`,
  `::test_garage_hold_survives_not_home_to_zone`, `::test_garage_confirm_zone_state`,
  `::test_stale_source_departure_zone`, `::test_security_expected_arrival_from_zone`,
  `::test_geofence_leave_on_zone`, `::test_unknown_edges_ignored_garage_security`,
  `::test_presence_unknown_to_home_arrival_unchanged`, `::test_residency_parity`.
- **Live:** in-suite only until Oji returns (no home reading while he is abroad); README says so.

### D4b: Zone-approach expected arrival gated by distance from home
- **Verify:** `not_home -> StatZon2` with a fix 10,700 km away adds nothing; with a fix 1.5 km away adds 30 min; no
  lat/lon adds nothing; radius 0 adds nothing.
- **Verify (the harm):** house armed_away, the Lagos zone edge, then a door entry -> the entry is not SANCTIONED.
- **Test:** `test_person_zone_edges.py::test_statzone_abroad_no_expected_arrival`,
  `::test_nearby_zone_adds_expected_arrival`, `::test_approach_no_coordinates_skips`, `::test_approach_radius_zero_off`,
  `::test_armed_away_entry_alerts_after_statzone_entry`.
- **Live:** the next Oji zone edge abroad writes no "Geofence proximity ... adding to expected arrivals" INFO line;
  `security.py` logs the skip with the distance.

### D5: Known residual card
Card the 24-33 ms `X -> home -> X` flashes recorded as counted arrivals (audit Q3). Not fixed here.

### D6: Docs (same commit as the code)
PRESENCE §1 row 127 (identity vetoes now require trust `home`; edge readers stay raw) and a §10 entry
("identity vetoes stay raw `== not_home`": SUPERSEDED 2027-01-01); manual §2.1 (four vetoes, face sites fail closed),
§4.3 and §5.4 (egress veto now HOME), §4.5 D10.5 / mute / naming paragraphs; `RUNBOOK_wigton_ura_reenable.md` line;
reword `transit_validator.py:2081-2082`.

---

## 6. Mutation anchors (framing C)

Each, neutered alone, must turn the named test red:
1. `face_home_veto_reason` `== "home"` -> `!= "not_home"`: `test_census_face_zone_dropped`.
2. Missing-entity branch -> count: `test_census_face_missing_person_dropped`.
3. Body-cancel HOME gate skipped: `test_body_cancel_person_away_no_cancel`.
4. Body-cancel "resolved = in tracked slugs" -> any non-empty: `test_body_cancel_unresolved_label_no_cancel`.
5. Double-subtraction skip removed: `test_body_cancel_not_double_with_ble`.
6. Transit call reverted to raw `not_home`: `test_egress_veto_zone` and `test_egress_mute_zone_person_not_qualifying`.
7-9. D10.5 per branch: the three `test_d105_*_requires_home`.
10. Naming skip removed: `test_perimeter_name_dropped_when_away`.
11. `is_away_reading` zone case removed: `test_is_away_reading_table`, `test_garage_hold_on_zone_departure`.
12-15. Each edge site reverted alone (garage start, garage cancel, security arrival, geofence leave): its own D4 test.
16. D4b distance gate removed: `test_statzone_abroad_no_expected_arrival`.
17. Kill switch path: `test_kill_switch_byte_identical`.

---

## 7. Knobs

| Name | Rung | Default | Why | Kill semantics |
|---|---|---|---|---|
| `FACE_TRUST_REQUIRES_HOME` | 1 (`const.py`) | True | identity safety rule; changing it should need review | False = develop behaviour at sites 1-5 |
| `SECURITY_APPROACH_ZONE_MAX_KM` | 1 (`const.py`) | 2.0 | alarm-sanction geometry; a security number, review to change (§3.4 for the value) | <= 0 = approach branch off |
| `CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS`, `CENSUS_FACE_RECOGNITION_WINDOW_SECONDS`, `EGRESS_MUTE_MIN_IDENTITY_CONF`, `CONSUMER_CLASS_MIN_CONFIDENCE` | REUSED, unchanged | | | |

D4 adds no number.

---

## 8. Non-goals

- House-state AWAY veto and PersonCoordinator zone classification (correct, 717/717).
- The away lock's named-zone handling (operator ruling 2026-11-07) and `live_arrival_slug`.
- Home-positive readers already on `== "home"`.
- **F5 face arrival** `presence._derive_face_arrival` (`presence.py:5924-5960`): it requires the person NOT home by
  design (face before phone) and is off (`FACE_ARRIVAL_INTERIOR_ENABLED` False). It is the inverse fact; the home rule
  must not be applied to it. Likewise `security_lock_regime._face_arrival_corroborated` (needs a non-face edge;
  unaffected).
- `_get_face_recognized_persons_fresh` (body corroboration, stays raw per PRESENCE row 127).
- Exterior-camera faces feeding the census at all (the 12-27 ruling). Strict A fixes the observed incident; a face on
  an exterior camera for a person who IS home still counts (and adds nothing, §2.1). A camera-role rule is a separate
  card if wanted.
- The presence geofence ARRIVAL `unknown -> home` (INV-EDGE note).
- Frigate retraining (operator) and Frigate score plumbing.
- The 24-33 ms home flashes (D5 card only).
- **Out-of-scope finding, separate measured card:** every home-positive trust reader shares the one-way limit of
  `person_state_for_trust` (it demotes home, never promotes): `sensor.py:6643`, `presence.py:5519-5548`
  (`get_residents_home`), `house_status.py:244`, `aggregation.py:4866, 5000`, `hvac.py:3574, 4175`,
  `hvac_zones.py:3016`, `hvac_fans.py:1554`. A person physically home with a zone or stale non-home GPS reads not home
  in all of them. Needs a recorder probe (no home reading in the current window); do not widen them here.

---

## 9. Tier

Tier 2-DB: three framing-disjoint reviews + live validation (house state rule; census inputs, alert de-escalation and
an alarm sanction change). Not Tier 3: no state-machine threading; the surface is one predicate at six call sites plus
four edge listeners and one approach gate, all enumerated. Framings: A = predicate correctness and the §4 cases;
B = cross-coordinator effects (census -> presence -> HVAC/locks, egress -> perimeter mute/D10.5, security sanction,
residency parity, restart); C = per-site mutation (§6). Framing G (goal fidelity) rides with A.

## Operator questions

None open. One value to confirm at the operator checkpoint: `SECURITY_APPROACH_ZONE_MAX_KM` default 2 km (0 = branch off).
