# Identity, Fusion and Cameras — Operator Manual

**Audience:** the homeowner running URA, and any agent scoping work that
touches identity, camera fusion, the census, guest inference, or the
egress/perimeter pipeline.
**Scope:** the CANONICAL reference for how URA sees people. Camera
platform roles, identity sources and their real coverage, the
cross-modal fusion doctrine, the census + resolver architecture, the
egress-identity JOIN and the 6.0.0 gate that depends on it.
**Frigate MQTT (shipped v5.108.1):** URA reads Frigate events and
face names straight from MQTT on the runtime topic prefix (§1.3, §4.5).
**Current through:** URA v5.91.3 (`camera_census.py:3`); the egress-identity
PRODUCER is **BUILT and deployed (v5.91.4)**; see the per-ship paragraphs for v5.108.x
(crossing vision, interior vision and step 8 status: PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md per-ship paragraphs).
**Ground truth verified:** 2026-08-28 (code + memory bodies + post-ship
consumer-gap audit).

This is NOT a code walkthrough. Sibling of
`ENERGY_COORDINATOR_MANUAL.md`, `HVAC_COORDINATOR_MANUAL.md`,
`CM_MANUAL.md`, `PRESENCE_COORDINATOR.md`,
`PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`. For fusion research
context see `docs/planning/PLANNING_paper_and_oss_fusion_library.md`,
`PLANNING_room_camera_fusion.md`, `PLANNING_census_fusion_policy.md`,
`AUDIT_census_identity_supersession_and_consumers.md`.

**When in doubt, this manual is the oracle.** If some other doc or
memory contradicts what's here, verify against the live code cited
below and update this manual — do not open a new investigation.

---

## 1. Camera platforms and their roles

URA sees five camera-facing HA integrations. Roles are what the
INTEGRATION surfaces to HA, NOT what the camera hardware could do in
principle.

| Platform | Person detect | Face **name** in HA | Notes |
|---|---|---|---|
| **Frigate** (`frigate`) | `binary_sensor.<cam>_person_occupancy[_2]` | `sensor.<cam>_last_recognized_face[_2]` | **The named face-recognition source.** Also emits `sensor.<cam>_person_count[_2]`. Frigate-1 retired 2026-08-13; every survivor carries the `_2` suffix on at least SOME entities. |
| **UniFi Protect** (`unifiprotect`) | `binary_sensor.<cam>_person_detected` (+ vehicle/animal/face/license_plate smart-detect events) | **NOT exposed by the HA integration.** Protect's native face-name recognition is reachable only via the Protect Alarm Manager → HA webhook `ura_kp_face_probe`. That webhook is wired but currently **delivering empty payloads**. | NVR-style device: a single Protect `device_id` can host multiple physical cameras (see §5 F1 filter). |
| **Reolink** (`reolink`) | `binary_sensor.<cam>_person` (+ `_vehicle`, `_animal`) native AI | no | Verified live 2026-08-07. |
| **Amcrest** (custom) / **Dahua** (`amcrest` / `dahua`) | `binary_sensor.<cam>_smart_motion_human` (+ `_smart_motion_vehicle`) | no | Verified live. |

Suffix vocabularies live in
`camera_resolver.py:214-270` (`_PERSON_SUFFIXES`, `_VEHICLE_SUFFIXES`,
`_ANIMAL_SUFFIXES`, `_FACE_SUFFIXES`, `_PERSON_SWITCH_SUFFIXES`,
`_FACE_SWITCH_SUFFIXES`). Platform IDs at
`camera_resolver.py:122-127` (`PLATFORM_FRIGATE`, `PLATFORM_UNIFI`,
`PLATFORM_REOLINK`, `PLATFORM_AMCREST`, `PLATFORM_DAHUA`).

**W1 consumer: the dead-camera twin rule (person-awareness ship 3b, built 2026-11-14, `feature/layer-ship3b`, NOT
deployed; plan `PLANNING_person_awareness_layer_ship3.md` §6).** Camera stream health reads the NVR-WITNESS W1 pairing
(`CameraResolver.frigate_object_name_pairs`, §4.1) to build a device twin map: a Frigate device and its W1 sibling are
twins only when every enabled camera entity on the Frigate device has registry platform `frigate` and every one on the
sibling is `unifiprotect` / `reolink` / `amcrest` / `dahua`, at least one on each side (live: 17 admitted Frigate ↔
Protect, 3 Frigate ↔ ESPHome kiosk panel rejected). A camera is reported dead (HIGH page) only when EVERY twin device
has lost it; one NVR down with the other covering sends a MEDIUM notice. No reader takes a twin's reading (option A).
Liveness is per registry DEVICE: a Protect device with 2-4 channels (high / medium / low / package) is live when any
channel is live; the dual-lens package channel is a member (no registry field marks it; card
DUAL-LENS-PACKAGE-CHANNEL-MEMBERSHIP-1). Non-W1 pairs (pool-overhead's four integrations) stay per device until NVR
witness W2. Details: `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` header (ship 3b entry).

### 1.1 The `_2` suffix — permanent and camera-group-dependent

Frigate-1 was decommissioned 2026-08-13. Its entities are **fully
removed** from the registry (not "frozen unavailable" — an absent name
resolves to `None`/404). The `_2` suffix HA minted at Frigate-2's
registration is now permanent for at least SOME entity families on
every camera.

**The live-vs-dead naming is NOT uniform across cameras** — verified
2026-08-18 in the retirement audits:

| Camera group | Live F2 person leg | Live F2 non-binary (image/count) |
|---|---|---|
| Interior (family_room, master_hallway, foyer_fisheye, stairs_top, living_room…) | **bare** `_person_occupancy` (renamed at retirement) | still `_2` per-entity |
| Perimeter / PTZ (front_side_ptz, hot_tub, back_yard, g5_bullet…) | `_person_occupancy_2` | `_2` |

**Never assume `_2` = live or bare = live.** String-building a Frigate
entity id from a slug (`f"sensor.{base}_last_recognized_face"`) fails
silently against the wrong group. Every read MUST resolve via the
entity registry OR try both variants and gate on state
(`camera_census._resolve_face_entity_id`, `camera_census.py:3149`; the
state gate + `_face_lookup_missing_count` increment live in
`_first_usable_face_entity`, `:3181-3202`). The resolver's
suffix-tolerant match helper is
`camera_resolver._has_any_suffix_stripped` (`:317-327`).

**Face-NAME sources are registry-first (v5.107.1, FACE-SOURCE-REGISTRY-DISCOVERY-1).**
- Frigate face-name sensors are found by the integration-defined unique_id type token
  `<entry_id>:sensor_recognized_face:<cam>` on platform `frigate`, domain `sensor`
  (`camera_resolver._is_frigate_face_name_entry`, `:278`), indexed per device in the
  CameraResolver registry pass (`_frigate_face_entities_by_device`). `sensor_global_face`
  (per-person last_camera, server device) never matches. Order per device: bare before `_N`.
- Stem callers (`_resolve_face_entity_id`, `_resolve_face_legs`, egress, perimeter naming,
  perimeter D10.5) get `face_name_entities_for_stem` (`:698`): raw stem only, and a suffixed
  face sensor is returned only when its base equals the stem (so discovery never widens a
  stem; measured 2026-11-08: raw keys such as `garage_a_2` / `foyer` reach a device whose
  face base differs). A RENAMED face sensor (no `_last_recognized_face` suffix) is returned
  through the device. The built ids are the fallback only when the registry yields nothing.
- Person-sensor callers (census S5 `_get_face_recognized_persons`, S6
  `_get_face_recognized_persons_fresh`, S7 `_get_unrecognized_camera_count`) used to skip any
  Frigate camera whose person sensor did not end in `_person_occupancy`: **17 of 29 cameras**
  on the reference install (every `*_person_occupancy_2`; interior: playroom, upstairs_hall).
  They now join the face sensor through the person sensor's device
  (`_device_derived_face_entity_id`, `camera_census.py:3265`) after the legacy suffix test
  fails. S7 stays fail-closed (no face sensor -> whole count unrecognized) and can only go
  down (INV-4). Kill switch `FACE_SOURCE_INCLUDE_DISAMBIGUATED_PERSON_SENSORS` (rung 1, True).
- **Presence face pre-arrival (S8) is RETIRED (FACE-ARRIVAL-REBUILD-1 D5, branch
  `feature/person-sightings-p1`, deployed (in v5.108.25, the live manifest 2026-11-15)).** `presence._get_face_for_camera`,
  `_handle_face_arrival` and `_find_person_entity_from_face` are deleted: the path fired 0 times in
  ~90 days (zone trackers had no cameras; edge race; `_N` producer disabled; no was-away test).
  `FACE_SOURCE_PRESENCE_ARRIVAL_DISAMBIGUATED` is KEEP + DOCUMENT with no reader. Faces now become
  person sightings (§4.5a) over the operator's `zone_cameras` picks, `_N` picks included; a
  `camera_face` arrival comes only from the D2 rule (interior class (i) "face before phone",
  `FACE_ARRIVAL_INTERIOR_ENABLED` False: D0-P3 failed) and access consumers still need an
  independent edge (§4.5).
- `FaceLeg.engine` is the device family (`CameraResolver.face_engine_tag`, `:737`):
  `frigate` / `protect` / ..., the hint on any miss, never `frigate2` / `unknown`. The entity
  leg and the synthetic latch leg use the same helper, so they still dedup (INV-2). Live
  `contributor_engines` read `frigate`, not `frigate2` (display only).
- Kill switch for all discovery: `FACE_SOURCE_REGISTRY_DISCOVERY_ENABLED` (rung 1, True).
  False = the pre-cycle name-pattern path, byte-identical, incl. the suffix engine tag.
- Diagnostics on `sensor.universal_room_automation_persons_in_house` (unrecorded, per tick):
  `face_source_registry_hits` / `face_source_pattern_fallbacks` (+ `_stems`) count LOOKUPS,
  not producer health (a dead Frigate shows in `face_lookup_missing_count`);
  `face_source_device_derived_reads` / `_cameras`; `face_source_skipped_person_sensors` /
  `_cameras` (only when the skip-fix switch is off).
- Protect: the HA integration exposes no face-NAME entity. `sensor.<stem>_face_recognized[_2]`
  and the `_face_recognized` / `_face_detected` / `_smart_detect_face` / `_ai_face` suffixes
  are KEEP + DOCUMENT (dead until the parked `D1-PROTECT-FACE-BRIDGE-ADDON-1`; generic names
  for other installs).

### 1.2 One physical camera can be seen by many integrations

The pool-overhead Amcrest is watched by **four** integrations
simultaneously — UniFi Protect, Frigate-2, Dahua, custom Amcrest
(operator-accepted, coverage artifact not a role split). One
integration failing while siblings work is expected here, not a
camera fault. Do not "clean up" the redundancy.

**Area attribution trap:** the pool-overhead is assigned to the
Balcony area (its physical mount) but WATCHES the pool. Today no URA
room maps to Balcony, so it's inert. Trip-wire: if a Balcony room is
ever created, Tier-1 area discovery would adopt this camera and
attribute pool swimmers as Balcony occupancy. Exclude explicitly at
that point.

### 1.3 Frigate ghost history — cross-corroboration doctrine

Frigate-1 was retired partly because of a documented 7-night ghost
epidemic (100% of 80 night alert-hour person edges were
Frigate-1-single-witness sub-2s IR blips, zero Protect corroboration).
Operator ruling: **FP mitigation preference is cross-corroboration
(Protect agreement), NOT duration/latency gates.** Evidence chain:
`docs/planning/AUDIT_perimeter_fp_correlation.md`,
`AUDIT_frigate1_retirement_inventory.md`,
`AUDIT_frigate1_sunset.md`, `AUDIT_frigate_dead_leg_correctness.md`
(2026-08-18: zero dead-leg reads in URA). MQTT topic-collision
hypothesis ruled out live (Frigate-1 `topic_prefix: frigate`,
Frigate-2 `topic_prefix: frigate2`, client ids `frigate-f1` /
`frigate-f2`).

**Where URA gets the MQTT prefix (v5.108.1, branch
`feature/frigate-mqtt-direct`, shipped v5.108.1).** Never from a literal and never
from the Frigate config ENTRY. The entry holds no prefix key: the live
"Frigate 2" entry has only url, username, password and validate_ssl. The
prefix comes from the running integration,
`hass.data["frigate"][entry_id]["config"]["mqtt"]["topic_prefix"]`, read for
every Frigate entry. Frigate stores it at setup (frigate `__init__.py:378-381`,
v5.15.6). One helper reads it, `frigate_ingress.discover_frigate_topic_prefixes`,
and both the events ingress and the census face bridge use it. Live today:
`{frigate2}`. `frigate/` (retired Frigate-1) carries only stale retained
`state` / `snapshot` / `available` messages (D0, 2026-11-09).
**Corrected:** before this build the census face bridge subscribed to
`frigate/tracked_object_update`. Its resolver read keys that do not exist and
fell back to the literal `frigate`, so the fast face path had heard nothing
since Frigate-1 retired. The point-read path (§1.1) kept faces working
(FRIGATE-FACE-BRIDGE-DEAD-PREFIX-1).

---

## 2. Identity sources — what's reliable and what isn't

URA has three candidate identity sources. Their coverage and failure
modes are asymmetric and the plans that ignore this die.

### 2.1 Interior BLE-phone person slugs (`PersonCoordinator`)

The workhorse for interior identity. `PersonCoordinator`
(`person_coordinator.py`) fuses per-person GPS + WiFi + BLE
(`bermuda` / private-BLE trackers, source_type=`bluetooth_le`) into a
per-person state and stamps `person_visits` on room transitions
(`_log_person_room_change`).

- **Coverage:** ~100% NAMED when a tracked phone is present.
- **Failure mode:** structurally BLIND to phoneless occupants
  (children, guests without a tracked handset). No BLE = no identity
  by this path.
- **BLE fleet-liveness gate** (`BLE_FLEET_LIVENESS_WINDOW_S = 90`,
  `person_coordinator.py:67`) prevents a boot-tick with an empty
  scanner fleet from wrongly attributing BLE-silent-away to a person.

**Person entity on a miss (LAYER-LEAK-CLEANUP-1 L4, 2026-11-19, branch `feature/layer-l4-veto-miss-path`):** the four identity vetoes (`face_person_would_be_vetoed`, `_get_face_recognized_person_names`, `_derive_ble_crossing_trackers`, egress `_resolve_egress_face_identity_ex`; the fifth, `is_face_leg_person_vetoed`, had no production caller and was deleted by FRIGATE-FACE-MISLABEL-OJI-1) read the person through `person_ids.person_entity_for_slug`: exact `person.<slug>` first (unchanged); only when that state is missing, the ONE HA `person` entity whose id or `friendly_name` has the same `slug_of`. Zero or several matches: the three FACE sites now fail CLOSED (no resolvable person = not home, FRIGATE-FACE-MISLABEL-OJI-1 §4.5 below); `_derive_ble_crossing_trackers` keeps its no-guess answer (no trackers). Hits/misses are counted in `get_layer_diagnostics()` (`person_entity_fallback_hits` / `_misses`) and each hit is debug-logged. Code wins over this note.

### 2.2 Frigate exterior faces (`sensor.<cam>_last_recognized_face[_2]`)

The only NAMED-face source URA can currently join to a crossing.

- **Coverage on door / garage cameras:** sparse — historical peak
  when the subsystem was healthy was ~3/day per egress camera
  (garage_a 10, doorbell_lite 3, front_door_aerial 3 over eight days
  in August). Overhead angles + people-in-motion + back-of-head views
  are the geometry.
- **Coverage on interior cameras:** structurally richer (family_room,
  master_hallway) — but every pre-2026-08-23 rate figure was
  **inflated by a probe defect** (`frigate_health_probe.py` filtered
  junk face states case-sensitively; excluded `"unknown"` but the
  live state is `"Unknown"`). Post-fix rates 08-17..08-19 were
  53/16/26 house-wide daily, not the 131/118 that circulated.
- **RECOVERED as of 2026-08-28** (operator Frigate-2 hardware re-tune
  ~08-26/27). Measured 71 named-face events / 24h across 11 cameras:
  family_room 29, master_hallway 20, staircase 7, garage_a 5,
  doorbell_lite 3, others 1–2. The 08-21..08-24 house-wide face-DOWN
  fault (daily counts 3/0/4/2 while person-detection stayed healthy)
  is resolved. **Keep the diagnostic lesson:** person-detections-normal
  + face-recognitions-zero is the signature of a face-subsystem fault
  (upstream in Frigate, not URA, and not fixed by a storage change) —
  use it next time face rate collapses while person counts hold.

### 2.3 UniFi Protect Alarm Manager webhook (`ura_kp_face_probe`)

The **second-source-in-waiting** for named face recognition. Protect's
NVR knows residents by name (`recognized_person_name`, `confidence`),
but the HA `unifiprotect` integration does NOT surface the name — only
the smart-detect `face` event. The reachable path is the Alarm Manager
rule → local HA webhook `ura_kp_face_probe`, listener
`automation.ura_kp_face_webhook_probe` which fires
`ura_kp_face_probe_received` events + logs the payload.

- **Status (verified 2026-08-28):** the Alarm Manager WEBHOOK is a dead
  end — it fires on a real crossing but POSTs an empty/unparseable body
  (live crossing 07:27:28 → `{}`). **Use the Protect API instead** (the
  `unifi-protect` MCP: `protect_list_smart_detections` /
  `protect_list_events` / `protect_get_event`), which returns
  `recognized_person_id` + `recognized_person_name` +
  `recognized_person_confidence` for enrolled Known Faces — proven live
  (Oji named 82% at 21:32). No HA-integration limit; reachable now.
- **The bottleneck is ENROLLMENT, not access** (`protect_list_known_faces`):
  only 4 named (Oji 46-det + Ziri 40-det strong; Ade/Shola marginal),
  **Jaya + Ezinne NOT enrolled**, ~90+ unnamed auto-clusters. Many real
  crossings match an unnamed cluster (the 07:27 crossing → `face_265`,
  90% conf, no name). Protect and Frigate have COMPLEMENTARY coverage
  (Frigate names Jaya/Ezinne/Oji; Protect names Oji/Ziri + stronger at
  door angles) — so the egress producer should FUSE Protect-API + Frigate
  (keyed camera+time, higher-confidence named hit), not pick one.
- **Operator-side unlock:** enroll Jaya + Ezinne; merge recurring
  unnamed clusters into the right person in the Protect app.
- **Scope (durable):** Protect face recognition is enabled on exactly
  **two cameras** — `living_room_family_room` and
  `front_porch_madrone_g6_entry` (the only two producing Protect
  `event_type: face` smart-detections; verified 2026-08-28, 38 + 2
  over 48h). Any Protect-face fusion is bounded to those two.
- **Would unblock:** consuming Protect-named faces from those two
  cameras into the census/identity union.

---

## 3. The fusion doctrine

Cross-modal arbitration across BLE / PIR / mmWave / cam-person /
cam-face. Details in
`docs/planning/PLANNING_census_fusion_policy.md`,
`PLANNING_room_camera_fusion.md`,
`PLANNING_paper_and_oss_fusion_library.md`. Standing invariants:

1. **Face is NEVER auto-enabled** (`camera_resolver.py` module
   invariant; face-switch inventory `_FACE_SWITCH_SUFFIXES` exists so
   tests can prove no auto-enable path touches them).
2. **Face capability is tri-state:** `absent` / `usable` / `ambiguous`
   (`FACE_ABSENT` / `FACE_USABLE` / `FACE_AMBIGUOUS`,
   `camera_resolver.py:118-120`). Disabled ≠ negative evidence.
3. **Face USABLE is sticky** — once any enabled face entity is seen
   for a device, capability stays USABLE even if a later disabled
   face entity is scanned (`_scan_device_entities`, A-M4 rule at
   `camera_resolver.py:1395-1421`).
4. **Cardinality of the UNION, not sum** — the census fuses face_ids
   / ble_ids / egress-identified persons as a SET, not a total.
5. **Cross-corroboration beats latency** for FP mitigation
   (Frigate-ghost doctrine, §1.3).
6. **Graceful-anonymous downstream** — every identity consumer must
   accept "known name" OR "anonymous" and not gate its whole
   behavior on identity being present.
7. **Fresh-read the kill switch** — `switch.ura_name_people_at_doors`
   is read at every call and takes effect on the next crossing
   without an integration reload (`camera_census.py:2969`,
   `switch.py:190`).

Census / observability sensors exposed for validation include
census confidence (`HIGH` / `MEDIUM` / `LOW` / `NONE`,
`CENSUS_CONFIDENCE_*` in `const.py`) and agreement
(`CENSUS_AGREEMENT_BOTH` / `CLOSE` / `DISAGREE` / `SINGLE`),
`CONF_CENSUS_CROSS_VALIDATION`, `CONF_CENSUS_DIVERGENCE_DOWNGRADE`.

---

## 4. Architecture — the census, resolver, transit and person layers

Four modules, one line of responsibility each.

### 4.1 `CameraResolver` (`camera_resolver.py`) — platform resolution

The shared primitive that any consumer uses to go from an entity_id or
device_id to a fused per-integration capability map. Correlation
ladder (rungs, `camera_resolver.py:11-36`):

1. **same-device** (entity → device_id, F1 stem filter inside
   Protect NVR devices to prevent staircase + garagehallway bleed).
2. **device-MAC** join across integrations (Frigate carries no MAC on
   this deployment; measured zero live cross-integration MAC matches).
3. **identifiers** — full `(integration, key)` tuple overlap.
4. **network-inventory** — stub interface only, no live UniFi Network
   lookup wired.
5. **name-stem** (workhorse), with F2 Frigate-cross-host collapse
   gated by `FRIGATE_CROSS_HOST_CORROBORATION_ENABLED`
   (`camera_resolver.py:79`, gate PASSED 2026-08-04), and F3
   `_package_*` exclusion so Frigate's package-person object doesn't
   contaminate person fusion.
6. **operator-declared** — `CONF_ROOM_CAMERAS` multi-select is
   ground truth.

**Frigate object-name rung (NVR-WITNESS W1, branch `feature/nvr-witness-w1-pairing`, deployed (in v5.108.21, live 2026-11-15)).**
In rung 5, a Frigate input device also pairs with the one non-Frigate camera device whose registry name
(`name_by_user`, else `name`, through HA `slugify`) equals the Frigate object name from the Frigate device
identifier. All of: input is Frigate; exactly one non-Frigate device owning an enabled `camera.*` has that slug; no
other Frigate device has that object name; the candidate has no Frigate identifier. Basis `frigate_object_name`.
Pairing fails closed: the object name is compared as-is against slugified device names, so a Frigate object name
that is not already a slug (or an unavailable HA `slugify`) pairs nothing. Each accepted pairing logs one INFO line.
Knob `RESOLVER_FRIGATE_OBJECT_NAME_EVIDENCE` (rung 1, True). It closes the Frigate → Protect direction for cameras
whose Frigate entity is `X_2` (garage_a, garage_b, rear_ptz, stairs_top, upstairs_hall, utilities_ptz) or whose
Protect stem differs (foyer_fisheye). `resolve_detection_legs` already reached those Protect legs through its own
`_N`-stripped stem bridge, so perimeter legs do not change. Details: `docs/readmes/README_nvr_witness_w1_DRAFT.md`.

Key APIs: `resolve_operator_declaration`, `resolve_capabilities`,
`resolve_detection_legs` (returns `DetectionLeg` with engine tag —
`frigate`/`frigate2`/`protect`/`protect2`/`reolink`/`amcrest`/`dahua`,
`camera_resolver._engine_tag`), `enumerate_platform_cameras`. `FaceLeg.engine` no longer
uses `_engine_tag` (v5.107.1: device family via `face_engine_tag`, §1.1); `DetectionLeg`
still does.

### 4.2 `CameraIntegrationManager` + `PersonCensus` (`camera_census.py`)

The census authority. Dual-zone (interior + property), publishes
identified / unidentified / on-property counts, holds+decays after
peaks, cross-validates across BLE + face + camera-person, downgrades
on divergence. Face-name reader is
`_resolve_face_entity_id` (`camera_census.py:3149`, registry-first since v5.107.1, §1.1),
canonical-slug helper `_canonical_person_slug` (URA-slug namespace so
face / ble / DB / `person.<slug>` all agree). **Face-name aliases (v5.107.1):** the optional
`face_name_aliases` option (Camera Census, Advanced; entries `FaceName=target`, target = a
tracked slug with or without `person.`, or a `known_face_guests` name) is consulted after the
direct slug match and before first-token inference (`_face_alias_target`, `:4013`). Empty by
default (no change). Aliases are applied ONLY inside `_canonical_person_slug` (the one mapper; the presence-side
`face_alias_person_slug` / `_find_person_entity_from_face` pair was DELETED by
FACE-ARRIVAL-REBUILD-1 D5), and widen the perimeter D10.5 `known` set. Fresh-read; saving it does not reload the integration.

Cutover flag `CENSUS_USE_NEW_RESOLVER = True`
(`camera_resolver.py:102`) — the census's
`resolve_cross_platform_sensors` runs through `CameraResolver`.
Fire-axe scope note is on the constant itself: flipping it back
reverts ONLY the census merge path; the D3 per-room fused sensor,
D5 fan_veto camera leg, and D4 dry-run scan remain on the new
resolver.

### 4.2a Census awareness view and the one dedup function (census deconfliction CD1-CD3, branch `feature/census-deconfliction-p2-ledger`, deployed (in v5.108.25, the live manifest 2026-11-15), ships dark)

Plan `docs/planning/PLANNING_census_deconfliction.md`. F2 has two views, one writer (`PersonCensus`), one site
(`_apply_enhanced_house_census`, which calls `census_deconflict.deconflict_house` once per evaluation, sync).
- **Trust view (F2-T):** the existing fields, payload and entities, byte-identical (develop golden, every vision
  variant). Every AWAY / house-state / security / lock / HVAC reader keeps reading it.
- **Awareness view (F2-A):** new house fields `aware_guests`, `aware_total = identified_count + aware_guests`,
  `aware_identified` (= `identified_persons`, no second identity path), `count_provenance` (`camera` / `vision` /
  `agree`), `aware_agreement` (`CENSUS_AGREEMENT_*`), plus display `aware_vision_status` (`switch_off` /
  `unknown_ledger` / `dark` / `ok`) and `aware_ledger_state`. Not on `SIGNAL_CENSUS_UPDATED`, not in the DB snapshot.
- **Terms:** `guest_cam` = the trust post-hold `unidentified_count`; `guest_vis` = the crossing ledger's
  `max(0, L - R)` from `census_tick` (§4.3), None when unknown or unhealthy (an unhealthy source is missing, never 0).
  Cases A (|diff| < `CROSSING_VISION_DISAGREE_FLAG_MIN`), B (vision higher), C (camera higher), D (vision missing).
  Guest-side terms combine by max (`guest_terms_max`); residents are subtracted once (`R`).
- **F-LEAD** `CROSSING_VISION_AWARENESS_VISION_LEADS` (rung 1, False): while False `aware_guests == guest_cam`.
- **Readers:** `PresenceCoordinator.get_house_census("awareness")` (read API) and, through
  `view_for_class("display")`, `sensor.ura_census_people_around` / `sensor.ura_census_guests_around` (Universal Room
  Automation device; recorded states, unrecorded attributes; never unknown). Promotion ladder §3.2 of the plan:
  `CROSSING_VISION_CONSUMER_CLASSES` = {display}, legal {display, notification}; the downgrade switch
  `switch.ura_crossing_vision_census_authority` ("Vision Assisted Census", CM device; default ON on an install
  with a camera entity, else OFF, a stored state wins; OFF = every class reads trust).
- **Trip-wires (display / NM):** `crossing_vision_disagree` (per door group, case B or C on `ok` rows ≥
  `CROSSING_VISION_DISAGREE_PERSIST_N` (5) in 24 h, MEDIUM, 0 = off) and, only after F-LEAD, one HIGH "revert F-LEAD"
  page when ledger bar a (drift on independent anchors) or bar e (known share) regresses over 14 days (RAM; bars b, d
  and the graded numbers need the scorer / grading, P2-D6 / P2-D10).

### 4.3 `TransitValidator` (`transit_validator.py`) — egress crossings

Consumes egress-camera person events, dedups by camera stem (5s
window across Frigate/Protect for the same physical camera), resolves
direction (entry/exit/ambiguous) via near-door interior camera events
within `ENTRY_WINDOW_SECONDS`/`EXIT_WINDOW_SECONDS`, and stamps a
`person_id` via `_resolve_egress_face_identity`
(`transit_validator.py:1120-1226`) — the freshest recognized-face
NAME on the SAME camera stem within `FACE_MATCH_WINDOW_S` (currently
60s, `const.py:2162`), gated by:

- The kill switch (`census._is_egress_identity_enabled()` →
  `switch.ura_name_people_at_doors`, fresh-read).
- Freshness `0 <= age <= FACE_MATCH_WINDOW_S` (sign-symmetric: a
  face timestamped AFTER the crossing is treated as stale, not
  "future-fresh").
- Canonicalization to URA person-slug via `_canonical_person_slug`.
- Person-tracker veto (FRIGATE-FACE-MISLABEL-OJI-1, 2027-01-01, replaces the fail-open
  raw `not_home` test): a TRACKED resident's face attaches only while the census face home
  rule reads HOME (`EgressDirectionTracker._face_home_veto` -> `PersonCensus.face_home_decision`:
  trust state exactly `home`); `not_home`, a named zone, unknown / unavailable, a missing
  `person.*` or a BLE-overruled home -> outcome `vetoed`, `person_state` = the trust value.
  Non-resident slugs (known face guests) keep the raw `not_home` test. Kill switch
  `FACE_TRUST_REQUIRES_HOME` (rung 1) False = the old raw test.

Emits `ura_person_egress_event` bus event with fields `direction`,
`egress_camera`, `timestamp`, `person_id`, `confidence`. Persists to
`person_entry_exit_events` (schema below).

**Return channel, provenance key and outcome log (FACE-ARRIVAL-REBUILD-1 D8a, branch
`feature/person-sightings-p1`, deployed (in v5.108.25, the live manifest 2026-11-15); plan `PLANNING_person_sighting_layer.md` rev 11).**
- `_resolve_direction` (the one production caller) now calls `_resolve_egress_face_identity_ex`,
  which returns the old 3-tuple plus a frozen `EgressResolution` built fresh on EVERY return path:
  outcome label (the census deque label, plus `census_unavailable` / `resolver_error` for the two
  paths that record none), the slug considered (the vetoed slug on a veto), the tier and `synthetic`
  from the module-level PURE `egress_identity_tier` helper, the raw person state, and `provenance`
  (`face` / `ble` / `ble+face`, None when nothing attached). `_resolve_egress_face_identity` stays as a
  thin 3-tuple wrapper. The veto path calls only the pure helper, so a vetoed crossing never appends to
  the BOOST ledger or sets the synthetic stash (develop behaviour, pinned by a golden replay).
- The bus event gains one additive key, `identity_provenance`, read from that resolution (never from
  the `_egress_identity_last_attach` stash); None when `person_id` is None. The face-only attach now
  also writes `provenance: face` into the stash explicitly (the value every reader already defaulted to).
  The provenance strings are named constants `const.IDENTITY_PROVENANCE_*` (pure rename, same values).
- **Outcome log:** one `memory_episodes` row (`episode_type = egress_identity_outcome`, `node_id` /
  `source_ref` per crossing) per resolution, slug included on vetoed rows, written as a tracked task
  (`_outcome_log_tasks`, gathered with a 5 s bound in `async_teardown`; a `_torn_down` latch set first
  stops a late `_delayed_resolve` from writing after teardown). No decision reads it. Kill switch
  `EGRESS_OUTCOME_LOG_PERSIST` (rung 1, True); the type is in `MEMORY_WRITER_BACKED_EPISODE_TYPES`, so
  the weekly memory-writer health check pages on 0 rows in 7 days (about 15 a day expected). Weekly
  labeller `scripts/probes/egress_outcome_label_weekly.py` (read-only; snapshots raw path edges and GPS
  fixes) feeds `quality/tests/fixtures/egress_arrival_d0_labelled.json`; card
  EGRESS-OUTCOME-WEEKLY-LABEL-1. The face-only `not_home` veto itself is UNCHANGED in Phase 1.

**Crossing vision, shadow (VISION-CROSSING-SHADOW-1, branch `feature/crossing-vision-shadow`, NOT
deployed; plan `PLANNING_crossing_vision.md` rev 2, Phase 1).**
- **D2:** `ura_person_egress_event` gains one additive key, `peak_person_count`. `_resolve_direction`
  samples `_sample_peak_person_count` ONCE before the bus fire and hands the same local to the DB row
  (INV-ADDITIVE); ambiguous crossings sample nothing and carry None. All listeners read named keys.
- **D1:** `crossing_vision.CrossingVisionShadow` (integration entry, after the linker; torn down before
  the Frigate ingress) listens to that event and to the Frigate ingress (consumer `crossing_vision`).
  For each entry/exit crossing it matches a person event on a camera in the crossing's configured
  door group (start within `CROSSING_VISION_EVENT_MATCH_S` of E; a stem with no group is a group of
  one), waits for the event end (or `CROSSING_VISION_EVENT_END_WAIT_S`), and calls llmvision
  `video_analyzer` once with the instance-scoped clip
  `/api/frigate/<client_id>/notifications/<id>/clip.mp4` (instance from the MQTT source prefix via
  `frigate_ingress.discover_frigate_instance_ids`; `event_id` only with exactly one Frigate entry;
  otherwise `no_clip_url`, no call). `use_memory` / `store_in_timeline` are always False. One
  `memory_episodes` row (`crossing_vision_shadow`, `node_id = vision:<crossing_key>`) per crossing:
  `ok` / `blank` (all frame counts 0: never a count of 0) / `no_frigate_event` / `clustered` /
  `skipped_cap` / `skipped_busy` / `no_clip_url` / `error` / `timeout` / `refused` / `unparseable`.
- **Response shape (code wins over the plan, D0 2026-11-13):** with `response_format: json` llmvision
  returns `structured_response` (+ `key_frame`) and NO `response_text`; the parser reads
  `structured_response` (a `service_response` envelope is unwrapped), treats an empty one as
  `refused`, and still accepts JSON text. Vision direction carries no signal (D0) and is not asked
  for or recorded.
- **Shadow:** nothing decides on the row (INV-SHADOW). Gates (`switch.ura_crossing_vision_shadow`,
  `LLMVISION_ENRICHMENT_KILL`, Number `crossing_vision_daily_calls` > 0) are read at schedule AND at
  call time. Trip-wires: `crossing_vision_zero` (HIGH) and `crossing_vision_errors` (MEDIUM).
  Diagnostics `crossing_vision_today` / `_last` on Outside: Open Tracks (unrecorded).
- **Model (fix-up 2026-11-13):** `provider` = `CROSSING_VISION_PROVIDER_ID` (the "OpenAI Madrone
  Vision" llmvision entry, `gpt-6-luna`, temperature / top_p 1.0 set on that entry) when that entry
  exists on the install, else the perimeter provider; own `CROSSING_VISION_MAX_TOKENS` (1500). The
  llmvision call is a background task (HA stop does not wait on it).
- **Provider (P2-D1, branch `feature/census-deconfliction-p2-ledger`, deployed (in v5.108.25, the live manifest 2026-11-15)):** the integration option
  `crossing_vision_provider_id` (Perimeter Alerting -> Advanced, rung 2, read fresh per call, reload-suppressed); when
  it is empty, the rung-1 install default `CROSSING_VISION_PROVIDER_ID` (the Luna entry, kept: review A-HIGH-3). Either
  id is used only when it is an llmvision config entry on this install, else the perimeter provider (another house
  never has the default id).
- **Crossing ledger (P2-D2 / P2-D3, same branch, deployed (in v5.108.23, live 2026-11-15)):** `crossing_ledger.CrossingLedger` (pure; RAM; boot
  `unknown`, a restart never restores `known`) owned by the shadow producer. Terms from every outcome: vision
  `people_count` on `ok` (`term_source = vision`), else `camera_peak_count`, else 1 (`camera`; policy
  `CROSSING_VISION_LEDGER_FALLBACK`); a cluster gets one term (primary count) or per-member camera terms when
  directions are mixed; a `finally` backstop gives a crashed call its camera term; ambiguous = no term. Switch off /
  kill / cap 0 = ledger `unknown`. A camera term is `max(1, camera_peak_count)` (a resolved direction is at least
  one person). Anchor every `CROSSING_VISION_LEDGER_EVAL_S` (60 s; 0 = 1 s): camera bodies 0 (fresh within
  2 x max(eval, 1)), fleet not dark, no HELD Tier-1 input, no Tier-1 rising edge (`SIGNAL_SUBSTRATE_KIND_CHANGED`),
  no entry term (applied, late or while unknown), for `CROSSING_VISION_LEDGER_EMPTY_RESET_S` (900 s, operator
  2026-11-14 on the window sweep) -> `L = R`, credits and applied exits cleared; no Tier-1 map = blocked; a Tier-1
  entity in no registry entry with no state is ignored and flagged (INV-P2-DISCHARGE; reads no house state or resident
  set). Held (`crossing_ledger.classify_held`, built per eval by `CrossingVisionShadow._held_inputs` from the
  substrate's Tier-1 map `OccupancySubstrate.tier1_entity_ids()`, `hass.states`, a RAM last-known-good map and, per
  input, the S2 view `camera_stream_health.entity_stream_view` (contract G7, built 2026-11-14 after the batch-2 merge;
  its input route is `input_stream_view`, its fallback the input's own camera)): reads `on`; or its stream view is
  HELD or RELEASED, whatever its last good reading (RELEASED is never "off" for the anchor, INV-MISSING-NOT-ZERO); or
  dead by state (missing / unavailable / unknown) with last good `on` or no good reading since setup. A dead input
  holds, never releases (operator 2026-11-14: "A dead camera is not a presence or absence of signal. Its faulty
  equipment."). Kill switch `CROSSING_VISION_LEDGER_ANCHOR_NEEDS_NO_HOLD` (True). Resident floor = arrival credit
  (INV-P2-ONCE): only when `R` rises above its previous tick value and `L < R`, lift `k = R − L` and open a credit
  `(t, k)`; an entry term with E in [t − 300, t + 60] consumes it oldest first (`L += n − m`); a credit expires at
  t + 60 + 210 s and its lift stays. Resident departures (`SIGNAL_RESIDENCY_EVENT`) are judged at `t_e + LAG +
  timeout + end wait`: one person is consumed from the earliest APPLIED exit with E in [t_e − 900, t_e + 60] and
  persons left (cancel), else `L − 1`; late / unknown exits are not stored. F2 hand-off ONLY via `census_tick`
  (§4.2a). Rows: `crossing_vision_ledger` (one per term / anchor / reconcile / lift; terms carry `credit_consumed`),
  one batched write per tick, writer-health backed but not checked while the shadow switch is off
  (`MEMORY_WRITER_HEALTH_SWITCH_GATED_TYPES`). Pages: `crossing_ledger_stuck` (HIGH, 7200 s; held inputs block it)
  and `crossing_ledger_anchor_zero` (LOW, 48 h; names the holders seen since the last anchor, dead ones first; silent
  while no `census_tick` has ever arrived; clock restarts when the switch turns on). Diagnostics: `crossing_ledger` on
  Outside: Open Tracks (unrecorded; adds `open_credits`, `held` (first 5), `anchor_zero_suppressed`).
- **Ledger visibility + comparison series (ship 1 of `PLANNING_census_vision_comparison_and_ledger_availability.md`,
  branch `feature/census-awareness-series`, NOT deployed):** ONE never-raising read
  `CrossingVisionShadow.ledger_diagnostics()` (copy; `{}` on error) returns `state`, `L`, `L_raw`, `R`,
  `unknown_reason`, `last_anchor` (ISO), `last_anchor_kind` (`empty`, the only kind on this build), `known_kind`
  (None while unknown) and `holders` (top `CROSSING_VISION_LEDGER_HOLDERS_SHOWN` = 5 by the anchor-zero ranking,
  published SORTED). Live read path for the volatile fields: `ha_get_state` on
  `sensor.ura_security_coordinator_outside_open_tracks_diagnostic`, attribute `crossing_ledger` (now also `holders`,
  `last_anchor_kind`, `known_kind`). `sensor.ura_census_people_around` gains two quantized unrecorded keys
  `ledger_unknown_reason` and `ledger_last_anchor_kind`. The census writes one `memory_episodes` row of type
  `census_awareness_series` (`node_id census:house`) per awareness evaluation that changed the tuple (`guest_cam`,
  `guest_vis_raw` = the ledger value BEFORE the healthy gate, `healthy`, `ledger_state`, `vision_status`,
  `aware_agreement`, `count_provenance`, `identified_count`, `total`, `L`, `R`, `unknown_reason`), throttled to one
  per `CENSUS_AWARENESS_SERIES_MIN_INTERVAL_S` (60 s; the latest tuple is written at the first evaluation after the
  interval), plus ledger-state transitions (bypass the throttle, carry `holders`) and an hourly heartbeat
  (`CENSUS_AWARENESS_SERIES_HEARTBEAT_S`); `in_boot_window` tags rows before the presence boot settle. Written from
  `PersonCensus._compute_awareness` AFTER the awareness dict is built, in its own try (sync, one write in flight,
  tasks owned by `_series_tasks`, cancelled at entry unload by `async_cancel_pending_backfill_tasks`). Writer-backed
  (not switch-gated); nightly prune `prune_census_awareness_series` at `CENSUS_AWARENESS_SERIES_RETENTION_DAYS` (400).
  Kill switch `CENSUS_AWARENESS_SERIES_ENABLED`. Display / analysis only (F2-A vs F2-T record; no reader decides
  anything). Query: `scripts/probes/census_vision_vs_camera.py`.
- **Known upstream leak (review B1):** cancelling a call (timeout or unload) during llmvision 1.7.1's
  clip fetch / ffmpeg (`media_handlers.py:662-845`) leaves one temp `.mp4` and the ffmpeg process
  running until its pipe closes (cleanup not in a `finally`, no `process.kill()`). Rare; fix belongs
  upstream in llmvision.

Direction gating on the census union feed
(`transit_validator.py:1298-1310`):
- `entry` → register the identity into the census union.
- `exit` → EVICT any prior registration for this identity within
  `EGRESS_FACE_UNION_TTL_S`.
- `ambiguous` → neither register nor evict (matches DB-write gate).

### 4.3a Exit backfill (late-binding identity, v5.96.1 / v5.97.1; R1 2026-10-16)

Exit rows have a second `person_id` writer. When a resident's own
`bluetooth_le` tracker goes home→away, `camera_census._on_crossing_tracker_state_change`
schedules `_backfill_exit_identity`. After a 300 s settle and a flap re-read it
names the nearest NULL exit row in the 600 s before the edge
(`database.backfill_entry_exit_person_id`, `WHERE id=? AND person_id IS NULL`;
`confidence` column untouched). So exit identity can arrive ~5-11 min late.

- **Kill switch (R1):** `switch.ura_name_people_at_doors` is fresh-read at the edge
  handler AND right before the UPDATE. OFF means no backfill write; counted in
  `ble_exit_identity_disabled_skip_count` on the census sensor.
- **Displays:** `PersonsExitedTodaySensor` re-reads today's exits and
  `LastPersonExitSensor` (R1) re-reads the newest exit row on
  `SIGNAL_EGRESS_RECORD_AMENDED` with `role == "exit_backfilled"` (person-awareness
  layer ship 3a D3, branch `feature/layer-ship3a`, deployed (in v5.108.25, the live manifest 2026-11-15): the backfill sends
  through G3 `transit_validator.amend_crossing`, crossing ring untouched; the retired
  `SIGNAL_EGRESS_EXIT_BACKFILLED` carried `{row_id, person_id}`, the new payload is a
  superset). The last-exit display only takes the name if the newest row is the one named.
- **Never:** re-notify (backfill confidence 0.72 is below the 0.75 naming bar
  anyway), census recount/evict, or any actuation.
- Any future trust consumer of exit `person_id` must read after the backfill
  window or treat exit identity as late-binding. Validation: `AUDIT_exit_backfill_d0.md`.

### 4.4 `PersonCoordinator` (`person_coordinator.py`) — interior identity

Per-person GPS/WiFi/BLE fusion, `_log_person_room_change` writes to
`person_visits`. BLE fleet-liveness gate at
`person_coordinator.py:67` (`BLE_FLEET_LIVENESS_WINDOW_S = 90`).
Presence details in `PRESENCE_COORDINATOR.md` and
`PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`.

### 4.5 Perimeter surfaces

> Arrival timing cross-link (2026-11-16): F5 'P is arriving' from BLE fires at t0 as `SIGNAL_PERSON_ARRIVING(source=geofence)` through `person.*`; `source=ble` is a later poll duplicate. See PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md §1 'Arrival sources' and ledger item 43.

`perimeter_enrichment.py` / `perimeter_alert.py` — alert routing off
the DetectionLeg output of `CameraResolver.resolve_detection_legs`
(replaced three generations of hand-rolled slug helpers per the
Cycle-3 resolver-legs work, 2026-08-07). Alerts today say "person
detected" — the identity-consuming version is the card
`PERIMETER-ALERT-NAME-PERSON-1` (see §6).

**v5.109.13 (PERIMETER-ALERT-STORM-AWAY-1) — one alert per visit.** Notification consumer class; consumes the F4-ish
"person seen by an exterior camera at T" fact, produces nothing, never feeds the census, never acts on identity. A
house-wide visit opens on the first exterior_person dispatch at >= HIGH (`PERIMETER_VISIT_MIN_SEVERITY`); later
sightings at <= the visit's highest dispatched severity fold (gate row `gate: visit, suppressed: true`) until 900 s
pass with no accepted sighting or the visit is 3600 s old; a strictly higher severity breaks through as "Person
Escalated". The in-flight key is now reserved before the first await (the two NVR legs of one camera can no longer
both dispatch). NM gives an exterior_person CRITICAL the ack slot but no repeat chain. Counters `visits_opened`,
`sightings_folded`, `visit_breakthroughs`, `storm_tripwire_last` ride the exterior open-tracks diagnostic sensor.
Intruder / life-safety paths are untouched (they never pass through `PerimeterAlertManager`).

**PERIMETER-VISIT-SWALLOWS-NEW-ARRIVAL-1 — one follow-up for a new arrival inside a visit.** Same consumer class, same
F4-ish input, still no identity and no actuation. Inside an open visit a person on a FAR camera, or a car arriving on
one, sends ONE follow-up ("Perimeter Alert — Person, now also at X" / "Perimeter Alert — Car arrived at X"). FAR =
the camera is not in the visit's PERSON set and none of its exterior-ring neighbours is
(`_visit_far_status`; `PERIMETER_VISIT_FOLLOWUP_PERSON_REACH` / `_VEHICLE_REACH`, rung 1). The person set grows only
from person sightings (opener, folds, follow-ups, and the opener's linker track hops at open); cars never grow it. At
most `PERIMETER_VISIT_FOLLOWUP_PER_CAMERA` (1) per camera and `PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT` (2) per visit;
`MAX = 0` is byte-identical to v5.109.13. A car follow-up is considered only where the deep-night `exterior_vehicle`
path would not dispatch, and rides `hazard_type = exterior_person` (so the visit's no-repeat, routing and safe-word ack
apply), telling itself apart via the [audit] row `route_reason = visit_followup_vehicle` (persons:
`visit_followup_person`). A house whose cameras are not in the graph (Wigton today) gets no follow-ups (gate rows
`followup_off_no_map`). A far sighting that is NOT alerted for a loss reason (`followup_visit_cap`,
`followup_lookup_failed`, `followup_pending_window`, `followup_reserved_elsewhere`) increments
`visit_far_unalerted` and pages one NM MEDIUM per day. The Sonoff window camera (`sonoffwindow`) joined the ring
between front_door_aerial and utilities_ptz (14 cameras, 23 seams). Plan: `PLANNING_perimeter_visit_new_arrival.md`.

**v5.107.0 (PERIMETER-FP-STREET-NOISE-1) additions** — all demote-only (floor
LOW, never silence), decisions on the exterior open-tracks diagnostic sensor
under `gate_decisions_by_camera`:
- **Zone legs (D1).** `perimeter_zone_sensors` (camera-census step, Advanced)
  maps Frigate zone person sensors (`<frigate_camera>_property`) onto a
  perimeter camera; that camera's camera-level Frigate person legs are then
  not subscribed (setup AND `_rescan_siblings`). Zone sensors collapse to the
  camera key via a runtime overlay in `_camera_key_for_sensor`.
- **NVR family, not engine string.** `perimeter_fp_gates.nvr_family`
  (frigate*/protect*) is what the burst sibling check compares; two Frigate
  legs never corroborate each other.
- **Demote reasons:** D3 `outside_property_zone` (Frigate `entered_zones`
  missed the property zone), D5 `single_source` (only one NVR family on a
  camera where both usually agree), D6 `vlm_no_person` (VLM `PERSON: NO` on a
  `frigate_event`-tier frame). D3/D5/D6 ship off/shadow.
- **Egress cameras raise perimeter alerts (D10)** when they are in BOTH camera
  lists ("dual-role"). A dual-role camera ignores egress stamps from every
  dual-role camera (INV-EGRESS-SELF); it gets no vehicle legs. Its own alerts
  pass the D10.5 gate (`switch.ura_perimeter_egress_known_xcorr_gate`, ON):
  LOW for a KNOWN person (§5.5(a): ≥ 0.9 — egress event or scored face leg
  freshness-matched to the edge; OR, operator 2026-11-08, a below-floor
  Frigate face match corroborated by an existing non-face signal for the SAME
  person showing a real ARRIVAL within `PERIMETER_EGRESS_FACE_NONFACE_WINDOW_S`
  (120 s): a live `person.<slug>` not_home → home edge, or a Bermuda move into
  the camera's own area or its configured door-interior neighbours' areas;
  transitions within 600 s of setup are ignored; interior room hops never count
  — review B-MED-2); LOW when unknown and not
  corroborated by the other NVR family while it is live; contextual severity
  otherwise. A face alone, or a latched name, never demotes. **Home rule
  (FRIGATE-FACE-MISLABEL-OJI-1, 2027-01-01):** in every branch (egress event,
  synthetic + arrival, face leg, face + arrival) a TRACKED resident's slug
  demotes only while that resident's trust state reads exactly `home`
  (`_resident_face_blocked` -> `PersonCensus.face_home_veto_reason`); known face
  guests are unchanged. The same function feeds the follow-up below. The
  perimeter "Identified: X" text skips a resident who is not HOME (operator:
  "drop the name when away"); text only, severity untouched. The scoped egress
  mute below needs no change: a crossing for a non-HOME resident is vetoed at
  transit, carries no `person_id`, and refuses with the veto reason.
- **"That was <name>" follow-up (v5.107.5,
  `switch.ura_perimeter_identity_followup`, ON).** When a dual-role alert was
  dispatched above LOW with D10.5 reason `egress_unknown_corroborated` or
  `xcorr_waived_single_nvr` (not demoted, no `Identified:` annotation), the
  manager re-checks `_known_identity_for` (the SAME ≥ 0.9 / face+arrival rule)
  every `PERIMETER_IDENTITY_FOLLOWUP_POLL_S` (5 s) for
  `PERIMETER_IDENTITY_FOLLOWUP_WINDOW_S` (90 s) and sends at most one
  `async_notify(..., quiet=True)` at the original severity. Annotate-only per
  §5.5(a): it never changes the original alert's severity. Discharged on
  window expiry, teardown, and any later dispatched alert on the same camera
  key (`perimeter_alert.py` `_arm_identity_followup` / `_followup_check`).

**Scoped egress mute (PERIMETER-GLOBAL-EGRESS-MUTE-1, branch
`feature/perimeter-egress-mute-scoped`, deployed (in v5.108.22, live 2026-11-15); plan
`PLANNING_perimeter_egress_mute_scoped.md`).** Consumes F3 only, security consumer
class. Replaces the old rule "any egress on-edge mutes EVERY perimeter-only camera
for 120 s" (which dropped ~40% of perimeter edges with no row). Now a perimeter-only
edge on camera P is dropped only when a door listing P in `egress_mute_covers`
(`exterior_seams.json`, linker attr `egress_mute_covers`, never part of the seam
graph) has a stored crossing within `EGRESS_MUTE_WINDOW_S` (120) that is entry/exit,
a tracked resident (guests never), identity ≥ `EGRESS_MUTE_MIN_IDENTITY_CONF` (0.9,
clamped up) and not synthetic, and no non-qualifying crossing at a covering door in
the window; one camera's episode is capped at `EGRESS_MUTE_MAX_EPISODE_S` (300).
No hold: crossings land at +45 s (`EGRESS_ENTRY_WINDOW_SECONDS`), so most walk-outs
alert and are named by the follow-up (operator decision A). Every mute and every
decline near door activity writes a `perimeter_gate_decision` row with
`gate: egress_mute` and `suppressed: true|false`. Dual-role cameras keep
INV-EGRESS-SELF. Trip-wires (NM): mute ratio > `EGRESS_MUTE_RATIO_ALARM` over 24 h,
and zero mute rows in 24 h while crossings occurred at covering doors with a loaded map.
Late re-alert (operator "(a) Re-alert late"): a non-qualifying crossing that lands
after a covered camera's edge was muted inside its window sends that edge then, once
(`egress_mute_realert`, one handler run per camera, cooldown applies). With the
integration option `door_groups` set, every door in a group counts as one door for the
mute (transit emits a group's deduped crossing under whichever leg camera resolved
first): a `doorbell_lite` crossing counts for the `garage_a` cover, `front_door_aerial`
for `madrone_g6_entry`. The entity -> door map is
built from the egress producer's own legs (`census.get_transit_egress_entities_by_camera`);
name-key fallbacks are counted on the diagnostic. Covered cameras must be perimeter-only;
a rejected seam file clears the map (no mute) while the graph keeps its last good spec.

**Gate evidence (PERIMETER-GATE-EVIDENCE Part A, branch `feature/perimeter-gate-evidence`,
deployed (in v5.108.20, live 2026-11-15); plan `PLANNING_perimeter_gate_evidence_and_input_health.md`).**
- **Daylight-only single-source demotes (D1/D1b).** D5 `single_source` and the D10.5
  `egress_uncorroborated` branch demote only while `sun.sun` elevation ≥
  `PERIMETER_SS_DAYLIGHT_MIN_ELEVATION_DEG` (0.0). Missing / unavailable / non-numeric sun
  = night = no demote. D5 reasons `night` (no hold) and `night_after_settle` (sun set during
  the 8 s settle); D10.5 reason `egress_uncorroborated_night` (read after both holds), which
  also arms the "that was <name>" follow-up. `egress_known_person` is unchanged. Kill
  switches `PERIMETER_SS_DAYLIGHT_ONLY` / `PERIMETER_EGRESS_UNCORROBORATED_DAYLIGHT_ONLY`.
- **Persisted decisions (D2).** Every `_record_gate` call writes one `memory_episodes` row
  (`perimeter_gate_decision`, node `perimeter_gate:<cam_key>`, `window_dedup=False`) with
  sun state on every row. Writer-health checked. Reader: `scripts/probes/perimeter_gate_scorer_weekly.py`.
- **VLM location (D3) ships DARK.** `PERIMETER_VLM_LOCATION_ASK` = False after the D0-B
  replay no-go (street recall 8/26; `AUDIT_perimeter_d0_location_2026_11_13.md`). When on,
  shadow asks LOCATION and records it only; enforce keeps `_VERDICT_PROMPT` unless
  `PERIMETER_VLM_LOCATION_ASK_IN_ENFORCE`.

**Frigate event ingress (v5.108.1, PERIMETER-FRIGATE-MQTT-DIRECT-1, branch
`feature/frigate-mqtt-direct`, shipped v5.108.1; plan
`PLANNING_frigate_mqtt_direct_2026_11.md` rev 2).** Before this build, perimeter
alerts (snapshot event ids, the D2 event cache, D3 zone gating) and the exterior
track linker heard Frigate events only through the `frigate_events` bus event.
A house automation fires that event from `frigate2/events`, so an install
without that automation got nothing. Both now register on one
`FrigateEventIngress` (`frigate_ingress.py`, at `hass.data[DOMAIN]["frigate_ingress"]`):
- **Sources.** The `frigate_events` bus, plus a direct subscription to
  `<prefix>/events` for each discovered prefix (§1.3). mqtt stays a soft
  dependency: no manifest change, the subscription is set up again when mqtt
  loads, when Frigate loads, when HA has started, and every 300 s (add-only).
- **Exactly once.** A latch per event id: the first source family to deliver
  an id owns it, the other family's copies are dropped while the owner was
  heard within 30 s (`FRIGATE_INGRESS_SOURCE_LATCH_TTL_S`, floor 10). Updates
  from the owning family are never deduped. MQTT normally wins (D0: the bus
  lags by ≤ 44 ms) and the bus is the fallback. A message with no id goes
  through MQTT only while an events subscription is live.
- **Same payload.** MQTT payloads are normalised to the bus shape
  (`before`, `after`, `type`); D0 found 1881/1881 equal. `sub_label` arrives
  as null or `[name, score]` on both paths, unchanged.
- **Retained messages are skipped** (stale on subscribe).
- **Census face bridge.** It registers a `tracked_object_update` handler on
  the same ingress, so it uses the runtime prefix (§1.3) and the same
  late-load handling.
- **Synthetic face legs do not count toward D10.5's 0.9 (review B-M1).** The
  latch leg is marked `FaceLeg.synthetic`. When the egress producer's 0.9
  (two cameras) holds only with a synthetic leg in the pair, it still reports
  0.9, so display and DB rows are unchanged, but it adds
  `identity_synthetic_corroborated: true` to `ura_person_egress_event`.
  Perimeter D10.5 then treats that identity like a below-floor face: it
  demotes only with the same-person non-face arrival edge within 120 s
  (reason `egress_synthetic+<source>`).
- **Kill switch.** `FRIGATE_INGRESS_MQTT_ENABLED` (rung 1, True). False means
  bus-only events; the face topic stays subscribed.
- **Diagnostics** (display only, on the exterior open-tracks sensor next to
  `frigate_bus_by_camera`): `frigate_ingress_prefixes`, `_mqtt_24h`,
  `_bus_24h` (received per source, before dedup), `_dedup_dropped`,
  `_mqtt_bad_payload`, `_mqtt_retained_skipped`, `_idless`. The D2 "bus
  silent" WARN now fires only when BOTH sources are silent.

**SC lock regime face arrivals (v5.107.4, LOCK-REGIME-FACE-ARRIVAL-CORROBORATION-1,
branch `feature/lock-face-arrival`, shipped v5.107.6).** (FACE-ARRIVAL-REBUILD-1 D5: the only
`camera_face` producer is now the D2 rule, interior class (i) only and off by default; egress
identity feeds no arrival.) A `SIGNAL_PERSON_ARRIVING` with
`source: camera_face` (formerly presence `_handle_face_arrival`, any zone camera) used to
release the garage lockouts and the away lock whenever the person was really away.
It now also needs the same independent same-person arrival edge as D10.5: a live
tracker `not_home → home`, or a Bermuda move into an entry area (egress camera areas
plus configured door-interior neighbours). The edge must be within 120 s and outside
the 600 s post-setup exclusion. The rule is shared code (`arrival_edges.py`). This
is the §5.5(a) doctrine applied to actuation: a face name alone never unlocks.
**One camera-derived source set, two gates (FACE-ARRIVAL-REBUILD-1 D3, branch
`feature/person-sightings-p1`, deployed (in v5.108.25, the live manifest 2026-11-15)).** The lock regime no longer tests the literal
`source == "camera_face"`: both access gates call `arrival_edges.arrival_source_needs_corroboration`,
which returns True for any source in `const.CAMERA_DERIVED_ARRIVAL_SOURCES`
(`{"camera_face", "camera_egress"}`; `camera_egress` has no producer in Phase 1) and for any unknown
string (fail closed), and False for `NON_CAMERA_ARRIVAL_SOURCES` (`geofence`, `ble`) and for a missing
source (develop behaviour). The second gate is NEW: with `security_on_arrival_add_expected` on, the
Security Coordinator adds an expected arrival (which suppresses the entry alarm person-agnostically)
for such a source only when `SecurityLockRegime.face_input_corroborated(person, at_ts)` (public wrapper
over `_face_arrival_corroborated`, same stamps / window / boot floor) finds the independent edge;
`at_ts` is the sighting's recognition time when the payload carries one, else the regime's own now. No
lock regime (or a torn-down one) rejects; there is no held re-check. Before this, a face-only
`camera_face` arrival with the toggle on sanctioned every door for 5 minutes (latent: the toggle is
off live and the face producer never fired).
**Held edges do not corroborate (suspicious-arrival hold, branch
`feature/lock-suspicious-arrival-hold`, shipped v5.108.13; plan
`PLANNING_lock_suspicious_arrival_hold.md` rev 2).** A tracker edge whose person
`source` did not change at the edge (the 2-GPS stale-device blip) is held 5 s
(`number.ura_garage_lockout_arrival_hold`); the `_arrival_edges` stamp is written
only when the edge is processed (directly, or at confirm with the edge's own
time), so a blip cancelled inside the hold never stamps and cannot corroborate a
later face. Any `SIGNAL_PERSON_ARRIVING` (face included, and the held-face
re-check) for a person whose edge is held, or who reads home on a stale source,
is dropped in `_apply_arrival`. Details: `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`
§1 table.

**House state is not identity (LOCK-RELEASE-ON-ARRIVING, branch `feature/lock-release-arriving`, NOT
deployed; plan `PLANNING_lock_release_on_arriving.md` rev 3).** House-state ARRIVING is inferred from
`census_count > 0 or any_zone_occupied` with no name attached (68.5 % of ARRIVING edges are room-sensor occupancy
alone), so it is body evidence, the same class as an unnamed camera body. The garage lockout therefore no longer
releases on it, nor on a HOME_* edge in an episode that saw it: access needs a resident's own arrival edge (a
`person.*` -> home edge counted by `_arrival_counts`, an approach-zone / proximity crossing, or a corroborated
`SIGNAL_PERSON_ARRIVING`). Same doctrine as §5.5(a) and the face rule above: an inference with no identity never
unlocks. HOUSE-STATE step 1a D4 (branch `feature/house-state-step1a`, deployed (in v5.108.19, live 2026-11-15)) completes it: no HOME_* / ARRIVING
house edge releases an open episode unless its trigger is an operator override (`override_set` / `override_clear`).
**Residency records use no identity (step 1a D2):** the presence residency producer's `person_arrival` /
`person_departure` records and `residents_home` read only `person.*` state (raw edges; trust level via
`person_state_for_trust`) and the phone-left-behind sensor; no face, camera or egress input.

**Exterior seam file (EXTERIOR-SEAM-LOADER, branch `feature/exterior-seam-loader`,
shipped v5.108.15; plan `PLANNING_exterior_seam_file_injection.md` D4/D5/D6).** The
exterior track linker's camera adjacency ("seams") and the egress-adjacent set
that drives `approach` classification now come from
`/config/universal_room_automation/exterior_seams.json` when it is present and
valid. `EXTERIOR_ADJACENCY_GRAPH` / `EXTERIOR_TRACK_EGRESS_ADJACENT_CAMERAS` in
`const.py` are the fallback. Before this build nothing imported
`exterior_seams.py`; the linker ran on the const only.
- **Load.** `ExteriorTrackLinker.async_setup` calls `async_load_seam_file`
  (executor read). The file is validated by `exterior_seams.validate_seam_spec`
  against the configured exterior camera keys (the linker allowlist, or the
  allowlist the PerimeterAlertManager staged before the READY signal). Valid:
  `set_adjacency(graph_from_spec)`, and the egress-adjacent set is derived from
  the file's EXTERIOR egress cameras (`derive_egress_adjacent`; if the file lists
  none, the const set is kept). Absent: the const graph. Invalid or unreadable:
  rejected whole, the previously installed graph stays (the const at boot, never
  an empty graph), one WARNING naming the first error.
- **Reload.** `button.ura_reload_exterior_seams` (Security Coordinator device)
  runs the same load with no restart. A rejected reload keeps the previous good
  graph; deleting the file and reloading reverts to the const.
- **Provenance** (on the exterior open-tracks diagnostic sensor): `seam_source`
  (`exterior_seams.json (schema 1, N seams)` or `built-in const`), `seam_count`,
  `seam_validation` (`ok`, `ok (N warning(s): ...)`, `file absent`, or
  `rejected: <first error>`), `seam_file_sha256`, `seam_egress_adjacent`.
- **Live file vs const (2026-11-12).** The ratified rev-2 file and the const are
  identical: same 21 undirected seams, same 13 cameras, same egress-adjacent set
  (armcrest, front_side_ptz, g5_bullet, rear_ptz, utilities_ptz). The takeover
  changes no behaviour. Expect one validator warning: `sonoffwindow` is a
  configured perimeter camera that is not in the ring.
- **Rejection risk.** Validator rule 1 rejects the WHOLE file if the ring names a
  camera key missing from the allowlist (e.g. a camera whose person legs did not
  resolve at setup). The fallback is the identical const graph, so the house
  behaves the same; `seam_validation` names the camera.
- No upload UI yet (plan D3 is spiked only). Edit the file over Samba/SSH, then
  press the reload button.

**Interior path map (FACE-ARRIVAL-REBUILD-1 D7 / INTERIOR-PATH-MAP-1, branch
`feature/person-sightings-p1`, deployed (in v5.108.25, the live manifest 2026-11-15)).** `/config/universal_room_automation/interior_paths.json`
(primary) or `const.INTERIOR_PATH_MAP_FALLBACK` (shipped `None`: no house entity id in code, so with no
valid file there is no map, `path_map_source: none`) is
loaded by `EgressDirectionTracker.async_load_path_map` through the shared
`json_file_loader.load_validated_json` (read, sha, parse, validate; never installs; the seam loader
now calls it too, behaviour pinned by `test_seam_sha_on_rejected_file_unchanged`). Validated by the
HA-free `interior_paths.validate` (rules 1-10; nodes = physical cameras via
`canonical_camera_key`; whole-file rejection; rule 10: a detached door, `INTERIOR_PATH_DETACHED_DOORS`
= {garage_b}, may not point inward into a house camera). Outcomes: valid file -> file; absent ->
validated const or none (none with the shipped `None`); invalid at first load -> validated const or
none; invalid later -> previous kept. **This house's map** (operator fixture
`FIXTURE_camera_paths_interior.md` answers 2026-11-12, `lag_p90_s` from D0-P4; 19 edges, doors
`garage_a` + `front`) is the committed example `docs/examples/interior_paths.example.json`. Install
it: copy it to `/config/universal_room_automation/interior_paths.json` (Samba/SSH), then press
`button.ura_reload_interior_paths` (or restart); `path_map_source` should read
`interior_paths.json (schema 1, 19 edges)` (pinned by
`test_interior_paths.py::test_example_file_installs_on_this_house`). Until it is installed the house
has no path map (no runtime reader in Phase 1, so no behaviour change). First load at `EVENT_HOMEASSISTANT_STARTED` (or at once on an entry reload); re-validated on
`entity_registry_updated` (debounced `INTERIOR_PATH_MAP_REVALIDATE_DEBOUNCE_S`, 30 s) while the file
is not installed; `button.ura_reload_interior_paths` reloads. Provenance on the Outside: Open Tracks
sensor: `path_map_source`, `path_map_validation`, `path_map_sha256` (installed file only),
`path_map_doors`. Phase 1 has NO runtime reader; `door_interior_neighbours` and its readers are
untouched. The pure scorer `interior_paths.score_path` is shared with offline scripts. Learned
co-detections are a report only: `AUDIT_interior_path_map_learned_vs_operator.md`.

### 4.5a Person sightings (FACE-ARRIVAL-REBUILD-1 D1 + D4, branch `feature/person-sightings-p1`, deployed (in v5.108.25, the live manifest 2026-11-15))

**CORRECTION 2026-11-13: the rule "the census and sightings never feed each other" (person-sighting plan §2A) is
RETIRED** (operator, CLAUDE.md d1d7b387: "past its usefulness"). Replacement: sightings, interior vision included, MAY
feed F2 (`PersonCensus`), but only through ONE deconfliction function that dedups by evidence source, so no face or
body is counted twice. The function and the plans that feed it: `docs/planning/ARC_identity_vision_census_map.md` §3.
Code wins: no sighting-to-census path exists in code today; the census face legs dedup synthetic legs by
`(canonical_slug, engine, base_stem)` (`camera_census.py:3576-3588`) and the identified union canonicalises names
(`camera_census.py:2533-2540`). Unchanged: a crossing is not a sighting; access never acts on F4 alone.

`person_sighting.PersonSightingProducer` (built by `PresenceCoordinator._setup_person_sightings` in
`async_setup`, ticked from `_periodic_inference`, torn down in `async_teardown`) emits
`SIGNAL_PERSON_SIGHTING` with a frozen `PersonSighting`: "P was seen at camera/room/house zones at
`ts` (recognition time), provenance, confidence". ONE emit function, three sources:
- **(a)** the census MQTT face bridge: `_on_frigate_face_msg` calls `_after_face_latch` once per message
  after the latch loop, which appends the D4 ring entry and calls every callback in
  `hass.data[DOMAIN]["face_latch_callbacks"]` (read per message, so a census rebuild keeps the
  registration). `synthetic = True`.
- **(b)** face-name sensor state changes on the operator's `zone_cameras` picks, resolved with
  `CameraResolver.resolve_pick_to_fusions` (camera-integration pick -> device ladder; URA fused room
  pick -> that room's `CONF_ROOM_CAMERAS` -> ladder) and `face_name_entities_for_device` per fusion
  source. A restore edge (`old_state` None or HA `unavailable`/`unknown`) is not a recognition;
  Frigate's own `Unknown` -> name is. `_N` picks resolve (no flag).
- **(c)** `ura_person_egress_event` with `person_id` and `identity_provenance` in face / ble+face
  (projected, never re-decided; `ble` / missing provenance / ambiguous never; exit backfill never).
**Face Recognition switch (review A2 fix-up):** with the operator's Face Recognition switch OFF
(presence `_face_recognition_enabled`, kept current by its `SIGNAL_URA_FACE_RECOGNITION_CHANGED`
handler) sources (a) and (b) emit nothing (counted `face_recognition_off`), so no `camera_face`
arrival, and no sighting writes the zone last-face display fields (develop gated the v3.19 path the
same way). Source (c) egress sightings still emit (the transit validator's identity, not this
switch's). A same-state face-sensor update (attributes only) is ignored (A3).
Filters are evidence-only: `_face_suppressed_now()`, sentinel names, the boot drop
(`ts < presence setup + PERIMETER_EGRESS_ARRIVAL_BOOT_EXCLUDE_S`, all sources), the ONE mapper
`_canonical_person_slug` with an explicit tracked-slug membership test (`guest:*` and passthrough
names are counted, never emitted). Dedup key `(slug, canonical_camera_key)`; fixed 60 s window
(`FACE_SIGHTING_DEBOUNCE_S`) across sources; a later non-synthetic copy only upgrades the
last-sighting store. `camera_resolver.canonical_camera_key(fusion)` = min device_id over the
fusion's full source set, so a Protect pick and its Frigate egress twin are ONE camera. Interior
confidence `CONFIDENCE_MEDIUM` (0.6); egress copies the producer's tier. Each sighting carries
`person_state_at_emit` and `census_would_veto` (the census's own predicate,
`face_person_would_be_vetoed` -> `_face_latch_veto_source`, extracted from
`_get_face_recognized_person_names` unchanged): a face of an away resident IS a sighting but not a
census identity (named concept split). Readers: `PresenceCoordinator.get_last_person_sighting(s)`
(RAM; display consumers since PHONE-LEFT-BEHIND-CAMERA-LEG-1, branch `feature/phone-left-behind-camera`,
deployed (in v5.108.21, live 2026-11-15): the `*_phone_left_behind` attributes `last_camera_sighting_at` / `last_sighting_*` and the
`*_likely_next_room` `camera_last_seen` / `camera_last_room` attributes; neither verdict nor prediction
reads them), the tracker display fields `_last_face_recognized` (now the slug) / `_last_face_time`, and the
D4 diagnostics on `sensor.ura_presence_house_state` (all unrecorded): `face_sightings_today`,
`face_sightings_by_source`, `face_sighting_last`, `face_sighting_unmapped_names`,
`egress_non_face_skipped`, `multi_pick_messages`, `face_sighting_picks_resolved` /
`_unresolved` (with reason). Sightings feed NO census, inference, guest gate or NM, and no access
consumer may act on one alone. Re-resolution: a rebuilt resolver or a changed pick set (next tick),
`EVENT_HOMEASSISTANT_STARTED`, and an add-only retry of unresolved picks every
`FACE_SIGHTING_PICK_RERESOLVE_S` (300 s).
**D4 trip-wire `face_sighting_zero` (HIGH):** denominator = the census ring
`_frigate_face_named_ring` (post-sentinel, created only while `FACE_SIGHTING_ENABLED`) entries in the
last `FACE_SIGHTING_ZERO_WINDOW_H` (24) AND at or after this producer's setup +
`PERIMETER_EGRESS_ARRIVAL_BOOT_EXCLUDE_S` (600 s; the ring survives a restart's boot drop and a presence
re-setup, review A1) whose name maps to a tracked resident, whose stems join a
resolved pick, and that were not appended under face suppression; numerator = interior sightings.
Denominator >= `FACE_SIGHTING_ZERO_MIN_FACES` (10) with 0 sightings pages once (RAM latch, re-armed
when sightings resume; silent while the Face Recognition switch is OFF). `face_arrival_zero` (LOW) is armed only with interior arrivals on. Kill
switch for the whole producer: `FACE_SIGHTING_ENABLED` (rung 1). Live (D0, 2026-11-12): 7 of 8 picks
resolve; Garage A's fused pick is `room_cameras_empty` until the operator sets its room cameras.

**Unnamed interior records (VISION-INTERIOR-SIGHTINGS-1 ship 1, branch `feature/interior-vision-d1`, deployed (in v5.108.28, live 2026-11-15)):**
beside the named sightings, the same producer writes F4 UNNAMED room records through its one unnamed ingest
`_emit_unnamed` (no channel send): per covered shared room, the NVR bodies of the room's camera (Frigate and Protect
legs of one physical camera are one twin group, max over LIVE members; a held or released leg's frozen reading is never
used; no LIVE leg = `missing`, never 0), who is named there (BLE ACTIVE residents, else a fresh named interior face
sighting that the census would not veto; one placement per slug) and how many are unnamed; plus a no-model path
time-lapse after a door entry. Display class only (`sensor.ura_interior_awareness`); never a name from vision, never a
census input (the census term is ship 5), never a trust reader (layer guard `PINNED_READERS`). Details: presence state
of play, interior vision ship 1 entry.
**Descriptions on demand (ship 2, branch `feature/interior-vision-ship2`, not deployed):** the same producer writes a
`RoomDescription` per covered room when an allowed NM requester sends `describe <room|person>` (Q2 Select, default the
operator): one llmvision still call, names scrubbed, affect recorded but replied only under `operator_affect`, a 360-lens
camera (registry Protect `lens_type` = `360`) dewarped into flat views first. Notification class for the reply (names
only the person asked about, placed by BLE at >= the notification bar or by a fresh named face); never a census input.
Details: presence state of play, interior vision ship 2 entry.

### 4.6 DB tables (from `database.py`)

`person_entry_exit_events` (`database.py:793-808`) — the egress
crossing record:

```
id INTEGER PRIMARY KEY AUTOINCREMENT
timestamp DATETIME NOT NULL
person_id TEXT              -- NULL when no fresh face joined
event_type TEXT NOT NULL
direction TEXT NOT NULL     -- entry / exit / ambiguous
egress_camera TEXT NOT NULL
confidence REAL NOT NULL
-- indexes: idx_entry_exit_timestamp, idx_entry_exit_person(person_id, timestamp)
```

`person_visits` (`database.py:703-719`) — interior room-visit ledger,
written by `PersonCoordinator._log_person_room_change`:

```
id, person_id NOT NULL, room_id NOT NULL,
entry_time NOT NULL, exit_time, duration_seconds,
confidence REAL, detection_method TEXT, transition_from TEXT
-- indexes: person+time, room+time
```

The `confidence REAL` column already exists on
`person_entry_exit_events` — reused as the ADVISORY score for the
egress-identity JOIN work (§5), no schema change required.

---

## 5. The egress-identity JOIN and the 6.0.0 gate

`v6.0.0 IDENTITY-DRIVEN AUTONOMY` (the census/identity arc reaching
real actuation — guest gate consuming door-identity, arrival/departure
keyed to `person_id`, egress identity) is anchored on this JOIN
working. The PRODUCER is BUILT and deployed (§5.2, v5.91.4; see the per-ship paragraphs for v5.108.x);
consumer wiring stays coverage-gated on the measured post-deploy yield
(§5.5).

### 5.1 The measured reality (as of 2026-08-28)

- `person_entry_exit_events`: **7,010 rows all-time, 0 with a
  populated `person_id`** (was 6,883 on 08-24; grew, still 0/all).
  Never once populated since 2026-03-04. The signed-lag measure-first
  probe (2026-08-28) put the achievable attach rate at **~63%** under
  an interior-fusion + asymmetric window (exit `[-30,+180s]`, entry
  `[-300,+60s]`) with abstain-on-ambiguity (~28% of attaches have ≥2
  in-window names) — vs today's ~0. `person_id` stays ADVISORY.
- Post-arm (2026-08-18+): **112 crossings, zero with a face inside
  the 60s match window** — no opportunity to stamp even once.
- **This is not a wiring bug.** `egress_identity_enabled = True` on
  the integration entry; `switch.ura_name_people_at_doors` has been
  ON since 08-18; registry resolution of all five egress cameras is
  correct (including garage_b's unsuffixed person entity). There are
  simply no faces to match at the crossing site inside the window.

Two producer facts explain it:
1. **Geometry:** door/garage cameras produce named faces
   infrequently (~3/day per camera when healthy) — sparse, but NOT
   a structural zero (the "bad on door cameras" story was refuted
   2026-08-24; see the second amendment to
   `reference_egress_face_coverage_7pct_not_a_ceiling`).
2. **Current fault:** Frigate face recognition is down house-wide
   since ~2026-08-21 (see §2.2). Person detections stayed healthy —
   this is a face-subsystem fault, not storage/ingest.

### 5.2 The producer redesign — BUILT and deployed (v5.91.4; see the per-ship paragraphs for v5.108.x)

Same-stem + 60s was too tight. The producer is now built on
`feature/egress-identity-producer` (shipped in v5.91.4, `README_v5.91.4.md`). It stamps `person_id`
(canonical URA slug via `_canonical_person_slug`) **plus an advisory
identity confidence** on both `person_entry_exit_events` (the DB row,
reusing the existing `confidence REAL` column — no migration) and the
`ura_person_egress_event` bus event. The capability:

- **Interior-fusion:** consults the freshest interior recognized-face
  across cameras near the crossing (family_room has the strongest
  Frigate named-face signal), not just the egress-camera stem.
- **Direction-keyed asymmetric window:** a wider positive lag (interior
  face BEFORE egress) than negative — "person walked past family_room,
  then out the door" is far more common than the inverse (probe:
  exits face-lead median +53s, entries face-trail median −14s).
  Measured window exit `[-30,+180s]`, entry `[-300,+60s]`.
- **`base_stem` independence predicate:** two legs count as
  independent corroboration only when they resolve to DIFFERENT
  physical cameras (distinct base stem), so two engines on ONE camera
  do not masquerade as two witnesses.
- **Abstain on conflicting names:** when ≥2 distinct resident names sit
  in-window (~28% of attaches), the producer emits NO identity rather
  than guess (nearest-in-time + confidence-margin tie-break, else
  abstain). This ABSTAIN is load-bearing.
- **Measured ceiling of the fix:** ~63% attach when face recognition is
  healthy (7d floor ~27–31%, 48h re-tuned ceiling ~63%).

`person_id` remains **ADVISORY** — not a hard trust input. Downstream
identity consumers MUST accept NULL and use the graceful-anonymous rule
(§3), and MUST honor the confidence thresholds in §5.5.

### 5.3 The confidence model (v5.91.4)

The advisory confidence stamped alongside `person_id` encodes HOW the
identity was corroborated:

| Constant | Value | Meaning |
|---|---|---|
| `CONFIDENCE_HIGH` | **0.9** | ≥2 legs resolving to the SAME canonical slug on DIFFERENT physical cameras (distinct `base_stem`) — genuine multi-camera corroboration. |
| `FACE_MATCH_CORRELATED_BOOST` | **0.75** | Same physical camera, two engines agree (e.g. Frigate + Protect leg on one camera). Correlated evidence, not independent. |
| `CONFIDENCE_MEDIUM` | **0.6** | A single leg — one recognizer, no corroboration. |

`person_id` is ADVISORY at every level; even 0.9 is not authoritative
(consumers still accept NULL and degrade gracefully).

### 5.4 Observability + control surface

- **Kill switch:** `switch.ura_name_people_at_doors` (fresh-read at
  every call; `switch.py:190`, `camera_census.py:2969`).
- **Options-flow toggle:** `egress_identity_enabled` on the
  integration entry (default ON; `const.py:2175`,
  `config_flow.py:2970`).
- **Reuse the existing `confidence REAL` column** on
  `person_entry_exit_events` as the advisory score — no migration.
- **Face lookup miss counter:** `_face_lookup_missing_count`
  (`camera_census.py:3201`) increments on every fail-CLOSED lookup so
  operators can distinguish "no face" from "face resolver broken".
- **`person.<slug>` = `not_home` veto** (see §4.3) — mirrored in
  `camera_census._get_face_recognized_person_names` (~`camera_census.py:5893-5940`).
  Since CENSUS-BLE-OVER-FACE-1 (branch `fix/census-ble-over-face`, shipped v5.103.91) that interior
  latch also drops a face for a GPS+BLE adult the BLE-leads rule overruled
  (`person_coordinator.person_state_for_trust` → `not_home`), while switch BLE Leads Home/Away is on
  and rung-1 `CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS` is True. BLE decides presence; face confirms.
  SUPERSEDED 2027-01-01 (FRIGATE-FACE-MISLABEL-OJI-1): the latch, the sighting hint, the interior
  body cancel, the egress veto (`transit_validator`), the perimeter D10.5 demote and the perimeter
  "Identified:" text all require the resident's trust state to read exactly `home` (one predicate,
  `PersonCensus.face_home_veto_reason`); per-tick `face_dropped_by_reason` and
  `body_cancel_refused_by_reason` on `sensor.universal_room_automation_persons_in_house`
  (unrecorded). A mislabelled entry crossing for an away resident no longer registers a slug.

### 5.5 Consumer map + doctrine

Post-ship consumer-gap audit 2026-08-28 (`AUDIT_census_identity_supersession_and_consumers.md`).

**The REAL consumers today (v5.91.4):** exactly four DISPLAY sensors read
`person_id` off the `ura_person_egress_event` bus event, each falling
back to `"unidentified"` when it is NULL:

| Sensor | file:line | Reads |
|---|---|---|
| `PersonsEnteredTodaySensor` | `sensor.py:4268` | `person_id` → entries list / count |
| `PersonsExitedTodaySensor` | `sensor.py:4386` | `person_id` → exits list / count |
| `LastPersonEntrySensor` | `sensor.py:4464` | `person_id` → last-entry name |
| `LastPersonExitSensor` | `sensor.py:4512` | `person_id` → last-exit name |

**CORRECTED (FACE-ARRIVAL-REBUILD-1 D5, code wins): `identity_confidence` HAS a live reader.**
`EgressDirectionTracker._arrival_departure_notify` (`transit_validator.py:2603`; the class is `EgressDirectionTracker` at `:1007`, not `TransitValidator`, corrected 2026-11-13; called from
`_resolve_direction`) names the person in "X arrived / left" only at `identity_confidence >=
ARRIVAL_NAME_CONFIDENCE_THRESHOLD` (0.75; since read API ship 1 the compare reads `const.CONSUMER_CLASS_MIN_CONFIDENCE["notification"]` directly and the class attribute is removed), else "Someone" (notification-naming class, (b) below).
It is the ONE arrival/departure notification site. Since D1 the person-sighting producer (§4.5a)
also reads the bus `identity_confidence` / `identity_provenance` (display-class: it copies them
into an egress sighting). `agreement_class` still has no decision reader. Egress identity feeds no
arrival, and the security expected-arrival suppression is done by an independent non-face edge
(`face_input_corroborated`), never by the face (F7 resolved without a doctrine change).

**(a) SAFETY DOCTRINE — the invariant for any identity consumer.**
Egress identity may only **DE-ESCALATE or ANNOTATE** a security
decision, and only at confidence **≥0.9**. It may NEVER **escalate or
actuate** from identity, and NEVER **suppress** a security action at
0.6/0.75. Rationale: `person_id` is advisory and coverage-sparse; a
wrong-but-confident name that could arm, lock, or unlock is a footgun
(the arc's own double-count history). Naming a KNOWN resident to soften
an alert is safe; acting because a name appeared is not.

**(b) Confidence-threshold-by-consumer-class:**

| Consumer class | Min confidence to act | Direction of effect |
|---|---|---|
| **Security suppress / de-escalate** | **≥0.9** | de-escalate/annotate only — never escalate, never suppress below 0.9 |
| **Notification naming** | **≥0.75** | name the person in the message; anonymous below |
| **Display** | **none** | show name-or-"unidentified"; never a trust decision |

In code (PERSON-AWARENESS-READ-API-1 ship 1, branch `feature/person-awareness-read-api-ship1`, deployed (in v5.108.25, the live manifest 2026-11-15)) the
table is one rung-1 constant, `const.CONSUMER_CLASS_MIN_CONFIDENCE` (security 0.9, notification 0.75, display 0),
read by `EgressDirectionTracker._arrival_departure_notify` (notification) and `PerimeterAlertManager._known_identity_for`
(security floor; `PERIMETER_EGRESS_KNOWN_MIN_CONF` is still clamped up to it). Values unchanged.

**(b2) Step 7 S1 door-arrival edge anchor (EGRESS-DIRECTION-AWARE-IDENTITY-1, plan rev 3.2).** The tracker's
direction is biased toward `exit` on true entries (10/19 graded right, all 9 misses a true `in` called `out`;
`AUDIT_door_direction_scoring_2026_11_17.md`). Owner `EgressDirectionTracker`: in `_resolve_direction` a single face slug
S (provenance `face` / `ble+face`, BLE-only never) plus S's OWN counted F1 arrival edge within
`[t_E − 300 s, t_E + 45 s]` (`EGRESS_ARRIVAL_EDGE_LEAD_S`, `EGRESS_ENTRY_WINDOW_SECONDS`) anchors S at
`EGRESS_ARRIVAL_EDGE_CONFIDENCE` 0.75, notification class only: `_arrival_departure_notify(..., anchor=)` sends
"<S> arrived" whatever the tracker said. Guards: truncated edge ring, vetoed (`not_home`) crossings and ambiguous
crossings never anchor; a partner listed in the Coordinator Manager Presence option "Faces often confused"
(`CONF_EGRESS_CONFUSABLE_PAIRS`, e.g. `jaya|ezinne, jaya|oji`) with its own edge in the window blocks it. Security
(0.9) and every bus / DB / census value are unchanged. Counters `edge_anchor_*` in layer diagnostics; D8a rows carry
`edge_anchor`; the nightly op `egress_edge_anchor_tripwire` pages when no anchor fired in 7 days while ≥ 3 counted
arrivals happened.

**(c) MEASURE-BEFORE-BUILD gate.** Before building ANY new consumer,
re-measure the REAL production rate of `person_id` on the live
producer (garage / family-room entry path, per the signed-lag probe),
NOT the old front-door figure. A sparse producer caps every consumer's
value and may argue for a better producer, not more consumers. Every
consumer card carries this gate.

---

## 6. Known gaps — where the truth lives now

This manual is now the canonical reference for the domain. Open work
lives on cards:

| Card | What |
|---|---|
| **`EGRESS-IDENTITY-JOIN-GAP-1`** | Face recognition works but egress crossings carry no identity — `person_entry_exit_events.person_id` is 0 of ~7,010 rows all-time. Root cause: same-stem 60s face-join never matches (door cams rarely recognize). Fix = interior-fusion + asymmetric signed-lag window (~63% ceiling, measured). Blocks all identity consumers. |
| **`EGRESS-IDENTITY-PRODUCER-EMITS-NOTHING-1`** | Blocking parent for the eight identity-consumer cards below — the producer emits nothing to consume today. |
| **`PERIMETER-ALERT-NAME-PERSON-1`** | Perimeter alerts still say "person detected" when identity is known. |
| **`GUEST-GATE-DOOR-IDENTITY-1`** | Guest gate ignores door-identity. Stays parked. Since GUEST-MODE-SPLIT-VISITORS-1 (shipped v5.108.0, branch `feature/guest-mode-split`) GUEST no longer reads instantaneous evidence at all: it follows a night-stay latch over the URA DB: one night with ≥ 0.25 non-resident occupancy of a guest room plus ≥ 0.10 of that room's day before (residents subtracted by BLE), exit after min(2, n) straight empty nights, a 7-day one-night re-entry grace after a stay ends by empty nights, and a "Guest left" button that ends the stay (see `docs/Coordinator/GUEST_MODE.md`). Faces, Path A and WiFi never enter GUEST; Path A feeds only `visitors_present` (display). Door identity could later shorten the arrival-day gap (same revival trigger as plan §2.4). |
| **`ARRIVAL-DEPARTURE-NOTIFY-1`** | No arrival/departure notification consumes `person_id`. |
| **`EXTERIOR-GUEST-FACE-FASTFOLLOW-1` D2** | Protect Alarm Manager webhook `ura_kp_face_probe` receiving side verified; Protect-side rule delivering empty payloads. |
| **`EXTERIOR-GUEST-EGRESS-1`** | Face-independent approach-track FALLBACK — DEFERRED, gated on the identity path proving insufficient. Do NOT re-recommend this off the sparse-face number. |
| **`PERIMETER-PHANTOM-XCORR-1`**, **`FRIGATE-LEG-NAMING-1`** | Dead-leg / cross-corroboration hygiene. |
| **`PERIMETER-FRIGATE-MQTT-DIRECT-1`** + **`FRIGATE-FACE-BRIDGE-DEAD-PREFIX-1`** | Shipped v5.108.1: Frigate events and the face bridge read MQTT directly on the runtime prefix (§1.3, §4.5). Live check: L1-L5 in `README_v5.108.1.md`. |

Audit / research trail:
`docs/planning/AUDIT_census_identity_supersession_and_consumers.md`,
`AUDIT_census_accuracy_regression.md`,
`AUDIT_frigate_face_resolution.md`,
`AUDIT_frigate1_sunset.md`,
`AUDIT_frigate1_retirement_inventory.md`,
`AUDIT_frigate_dead_leg_correctness.md`,
`AUDIT_perimeter_fp_correlation.md`,
`AUDIT_exterior_census_supersession.md`,
`PLANNING_room_camera_fusion.md`,
`PLANNING_census_fusion_policy.md`,
`PLANNING_paper_and_oss_fusion_library.md`,
`PLANNING_v4.7.18_census_service_shared_refactor.md`,
`PLANNING_census_overcount_dedup_decay.md`,
`PLANNING_census_accuracy.md`,
`RESEARCH_guest_actuation_and_census.md`,
`RESEARCH_census_vs_guest_separation.md`.

Memory bodies (verify before quoting — memories are point-in-time):
`reference_frigate1_retired_2suffix_permanent`,
`reference_frigate_ghost_evidence_chain`,
`project_frigate_mqtt_topic_collision`,
`reference_pooloverhead_four_integrations`,
`reference_egress_face_coverage_7pct_not_a_ceiling`
(READ THE AMENDMENTS — the original conclusion was refuted twice),
`feedback_read_consumers_before_asserting_function`.

---

## 7. Sibling: Presence state of play

For the non-identity side of how URA sees people — room-level occupancy, BLE / Bermuda /
`private_ble_device` / IRK, the person_coordinator and `CONF_SCANNER_AREAS` scanner
ladder, the room coordinator's chatter / duty-cycle / fan-transition CREATION gate, D2
sustain demotion, fan pause-recheck, comfort-fan house-AWAY veto, `StateInferenceEngine`
(path α / path β / guest / sleep / arriving), the `_skip_first_automation` + boot-settle
gates, the room-switch resolver (v5.103.48 registry lookup) and the fan-noise mechanism
efficacy numbers measured 2026-10-11 — the canonical doc is
**`docs/Coordinator/PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`**. It is the sibling of this
manual: identity / camera / census / fusion / egress stays HERE; everything else about how
presence is produced and consumed lives THERE. Agents touching presence-adjacent code read
it first, completely, before planning or building — and if the two docs ever disagree,
verify against the cited code and fix the stale one in the same turn.
