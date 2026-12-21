# PLANNING: Garage auto-open turn-on in one step (GARAGE-ONE-STEP-TURN-ON-1)

**STATUS: READY TO BUILD** (plan review FIX-REQUIRED, re-review FIX R1-R4 folded in, 2026-12-21).

**Card:** GARAGE-ONE-STEP-TURN-ON-1 (parent GARAGE-ARRIVE-DEPART-AUTO-1, related DECISION-TRAINING-MODE-1).
**Operator, 2026-12-21 (verbatim):** "It's horrendously complicated. No Bueno. We need smarter defaults that make it
simpler especially for the operator to turn on."
**Tier:** 2 (card). Recommended elevation: 3 review framings plus goal fidelity G (§9).
**Sits on top of:** `release-v5.109.3` (7187504be, includes `training-setup-calibration`: the first allowlist save is the
opt-in) and branch `garage-approach-designation` (any designated approach camera counts unless it is a room camera).
All `file:line` below are on 7187504be unless marked. No build in this task.
**Plan review:** `docs/reviews/code-review/PLAN_garage_one_step_turn_on_review.md` (FIX-REQUIRED, all HIGH/MEDIUM/LOW
applied in this text).

## 0. Shape and honest step count

The operator's one action: tick people in **Security → Auto-open people** and save. On that same screen URA shows, per
resident, what it found (door, phone, in-car sensor) and, only for a resident whose phone it cannot find through the
registry, one "which iPhone is theirs?" pick in the same save. Every explicit setting still wins.

Two deliverables:
- **D1: one derivation resolver** (producer side). Phones, in-car sensors, car Bluetooth candidates and the door come
  from one function used by the producer, the controller and the form. It also fixes two live defects: an iPad that
  reads `home` holds Oji's phone GPS at `home` today, and iPhone earbuds (A2DP) count as "in car".
- **D2: what the operator sees** (form, summary, published snapshot, one persisted health page per person, and a
  "install the HA app" path for iCloud3-only iPhones: the app's own Audio Output sensor reads CarPlay).

**Steps after this ships (operator steps / phone-side steps):**

| House | Person | Operator | On the phone (person, once) | Result |
|---|---|---|---|---|
| Madrone | Oji | 1 (tick, save) | none | auto after the door is learned (2 paired arrivals); asks before that |
| Madrone | Ezinne | 1 | turn on Audio Output in the HA app (paged) | asks until then, then auto |
| Madrone | Jaya | 1 (tick + pick her iPhone, same save) | install the HA app and log in (paged); location may stay off | asks until her Audio Output first reads CarPlay, then auto |
| Madrone | Ziri | 1 (same as Jaya) | same as Jaya | same |
| Wigton | Omonele | 1, once a door is configured | none | asks until car BT is confirmed (§4.2), Android Auto counts if it ever reads on |
| Wigton | Oji | 1 | turn on location in the HA app | `cannot` until then (paged) |
| Wigton | Chienye, Kelechi, GrandmaJ | 1 | none possible (no phone in HA) | `cannot: no phone` (shown, paged once) |

Today (develop) Madrone needs four operator steps per person (allowlist, turn-on tick, People → My garage door/phone/
in-car, and in-car-by-device), and Jaya/Ziri stay ask-first forever. After this the operator does one; the residual is
phone-side and URA says exactly what it is.

## 1. Institutional context verified

### 1.1 Reads (complete)
- Presence (this is presence work: it reads `person.*`, phone GPS and BLE edges): `docs/Coordinator/
  PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` (full; relevant: §3 GPS assistive / BLE leads, ledger #23 and #33 iPad blips,
  `arrival_edges.stale_source_arrival`, §11 ship checklist), `docs/architecture/SENSOR_FLEET_CLASSES.md` (full; no
  tracker content, nothing re-litigated), `docs/planning/PLANNING_person_gps_freshest_wins.md` (full).
- Garage: `README_v5.109.0.md`, `README_v5.109.2.md`, `README_v5.109.3.md`, `PLANNING_garage_arc_completion.md`
  (§1-§13), `AUDIT_garage_completion_b0.md` (full), `PLANNING_decision_training_mode.md` (via the branch diff and
  v5.109.3 README), `IDENTITY_FUSION_CAMERAS_MANUAL.md` §5.5, `PLANNING_onboarding_simplify.md` (auto-detect-and-confirm
  precedent), the plan review above.
- **Doc correction to record at build:** README v5.109.2 says the garage snapshot attributes are live. They are not:
  no entity reads `GarageAutoController.snapshot()` (`security_garage_auto.py:2938`). Grep `snapshot()` in
  `sensor.py`/`binary_sensor.py`/`switch.py`/`security.py`: the only security publisher is `regime.snapshot()` on
  `SecurityArmedStateSensor` (`sensor.py:7991-7995`). D2.4 publishes it; the build fixes the README line.

### 1.2 Code surveyed (7187504be)
- `arrival_approach.py`: `phone_gps_state` 148, `best_gps_state` 166 (`home` outranks all), `in_car_state` 218,
  `GARAGE_IN_CAR_ON_STATES` read at 199 (`in_car_state_of`, the single production reader; `in_car_state` is test-only),
  `persons()` 356, `resolve()` 390 (trackers, iCloud3 mirror drop, in-car by device), `signals()` 563,
  `arrival_in_car_entities` 696.
- `domain_coordinators/security_garage_auto.py`: `_page_once` 1083 (one page per key per local day, `_nm_sent` in
  memory, resets on restart), `_last_in_car` 1818 / 2323, `persons()` 1895, `_scored_persons()` 1903,
  `effective_doors()` 1914, `note_manual_open` 2853 (stores only a timestamp, returns on the first scored person found),
  `note_home_edge` 2861 (records no door), `tick` 2874 (readiness page 2924-2926), `snapshot` 2938.
- `config_flow.py`: Security step (allowlist, in-car by device, required evidence, turn-on tick), People profile "My
  garage" and `_people_validate_trackers` 10754, profile save path 10800-10847 (`merge_profile_save` + the stale-door
  check `people_garage_door_unknown`).
- `person_profiles.py`: `merge_profile_save` 299, garage accessors 351-368, `validate_profile` door check 388.
- `person_coordinator.py:96` `_gps_newer_or_equal` and `:367-433` freshest-GPS-wins (`PERSON_GPS_FRESHEST_WINS_ENABLED`
  `:91`).
- `arrival_edges.py:73` `stale_source_arrival` (presence ledger #33 guard). `security_lock_regime.py:193` `is_resident`.
- `hvac_override.py:880-907` `_resolve_context_user_to_person` and `notification_manager.py:4355-4378` (person ↔ HA
  user by the `person.*` `user_id` attribute).
- HA companion app iOS Shortcuts actions (companion.home-assistant.io/docs/integrations/siri-shortcuts, fetched
  2026-12-21): "Control switch" and "Perform action". Used only by the parked in-car switch (§4.4).
- `const.py:4528` `GARAGE_INPUT_RESOLVE_TTL_S` (600 s), `:4612` `GARAGE_IN_CAR_ON_STATES`.
- HA: `mobile_app/webhook.py:512` registry `unique_id = f"{webhook_id}_{sensor_unique_id}"` and `:515`
  `_extract_sensor_unique_id` (the suffix rule we reuse).

### 1.3 Prior-art scan: REUSE or BUILD (per piece)
| Piece | Verdict | Where |
|---|---|---|
| Phone set per person | REUSE + EXTEND `resolve()` | `arrival_approach.py:390` |
| `phone_gps` across several phones | REUSE freshest-real-reading rule (`_gps_newer_or_equal`) | `person_coordinator.py:96`, replaces `best_gps_state` 166 |
| person ↔ HA user | REUSE the `user_id`-attribute walk | `hvac_override.py:880-907`, `notification_manager.py:4355-4378`; extracted to one helper, both callers keep behaviour |
| Phone vs tablet vs Mac | BUILD: mobile_app config entry `data["os_name"]` | grep `os_name` in package: 0 |
| App sensor key | REUSE HA's suffix rule | `mobile_app/webhook.py:515` |
| iCloud3 device ↔ tracker | BUILD (executor read of iCloud3's stored config, joined through the entity registry) | §7 D1.1 |
| iCloud3 mirror drop | REUSE `GARAGE_ICLOUD3_MIRROR_ATTR` | `arrival_approach.py` `resolve()` |
| Suspicious home edge (iPad blip) | REUSE `stale_source_arrival` | `arrival_edges.py:73` |
| Resident test | REUSE `is_resident` | `security_lock_regime.py:193` |
| Door learning | **BUILD**: today's hooks store no door and pick the first scored person | `security_garage_auto.py:2853/2861` |
| Car BT candidates (Android) | REUSE `bt_connected_names`; BUILD contrast counter | `arrival_approach.py` |
| Persisted per-person page throttle | BUILD a field in the controller Store (`_persist_payload`), not `_page_once` | `security_garage_auto.py:1083` is per day, in memory |
| Summary per person | BUILD on `snapshot()` 2938 + description placeholder | precedent `description_placeholders` in config_flow |
| Snapshot publisher | BUILD: `SecurityArmedStateSensor.extra_state_attributes` beside `regime.snapshot()` | `sensor.py:7991-7995` |
| In-car for iCloud3-only iPhones | REUSE the app's Audio Output sensor once the app is installed (D1.3 reads every phone device, fix or not); in-car switch PARKED | §4.4 |
| Opt-in / guided drive-in | REUSE training (`accept_default`, `SetupStep("drive_in")`) | 7187504be |
| Prompt when auto cannot act | REUSE `_PROMPTABLE_BLOCKERS` prompt path | `security_garage_auto.py` |
| Approach cameras | REUSE as-is (optional) | branch `garage-approach-designation` |

### 1.4 Identity model and consumer class
D1 produces inputs to **F5 (P is arriving)** and reads **F1 (P home)**. The consumer is **access class** (manual
§5.5(a)). No face or camera identity is read. Camera evidence still never opens or prompts.

### 1.5 Config-first
No setting delivers one-step turn-on: every field exists and is the complaint. Removing Oji's iPad from `person.*`
(done twice before, 2026-10-18 and v5.108.29, and it is back) is an operator action that does not stick; D1 makes the
garage immune to it. Attaching iCloud3 trackers to `person.*` is forbidden.

## 2. Falsifiable invariants

- **INV-O1 (explicit wins).** A non-empty stored value for any field (doors, phones, in-car, car BT, required signals)
  is used verbatim and no derivation runs for it. Break: profile `garage_doors=[A]`, learned votes for B, open goes to B.
- **INV-O2 (registry-bound acting inputs).** A derived input that can enable an AUTO open comes only from: the
  person's `person.*` trackers; a mobile_app entry whose `user_id` equals the person's HA user; an app sensor on such a
  phone's registry device (by app key); the person's own resident-only paired arrivals; or an explicit operator pick.
  Never from an entity-id or name string, never from co-movement statistics. Break: an iCloud3 tracker bound because
  its `fname` matches the person; a car BT name bound without contrast (§4.2).
- **INV-O3 (never widens).** Derivation only narrows doors to one configured door and never adds a person to the
  allowlist. Break: a derived door outside `CONF_SECURITY_GARAGE_ENTITIES`, or an open for a non-allowlisted person.
- **INV-O4 (no silent no-op).** Every allowlisted person shows `ready`, `asks first (reason)` or `cannot (reason)`;
  every non-`ready` reason with a phone-side fix pages at most once per `GARAGE_SETUP_PAGE_D`, persisted across
  restarts. Break: an allowlisted person never scored, prompted or paged; or a page repeated after a restart.
- **INV-O5 (phones only, freshest wins).** Only phones feed `phone_gps` (mobile_app `os_name` in
  `GARAGE_PHONE_OS_NAMES`, or an iCloud3 device of a phone type), and among them the freshest real reading wins. Break:
  an iPad reading `home` while the person drives in; or a phone left at home (`home`, older) beating the travelling
  phone (`not_home`, newer).

## 3. Measurement (2026-12-21, read-only)

`ssh ha` / `ssh wigton`, `sudo python3 -` reading `.storage/{person, core.entity_registry, core.device_registry,
core.config_entries, icloud3/configuration}`; live states through the supervisor API (token read in-process, never
printed); recorder `mode=ro`. Scripts: `/private/tmp/claude-501/s/453826036758/scratchpad/onestep/`
(`probe_onestep.py`, `corr.py`, `bt.py`, `a2dp.py`, `a2dp2.py`). Recorder depth: Madrone 7.75 d, Wigton ~11 d; the
card's 30 days are not available.

### 3.1 What each field derives to today

**Madrone** (doors: ratgdo `cover.ratgdov25i_dbfe2a_door`, 6 opens; konnected `cover.konnected_f0f5bd523b00_garage_door`,
50 opens; allowlist empty; profiles empty)

| Person | Phone (registry path) | iCloud3 | In-car | Door (resident-only paired arrivals) | Gap |
|---|---|---|---|---|---|
| Oji | `phalanxiphone15promaxcflare` on `person.*` (iOS, Always). Dropped by INV-O5: iPad `okosisipadmini6_2` (iPadOS, reads `home`) and Mac `m4promacmini_2`, **both in the GPS group today**. No fix: `samsung_a73`, `vulpo_e8418d` and 4 wall tablets (user link) | `phalanx_iphone` mirrors, dropped | `iphone-audio-output` enabled; `activity` unavailable | konnected 6/6 | none |
| Ezinne | none on `person.*`; user link → `zinny_s_iphone_15` (iOS, travels). **Note:** found via her own HA login | `zinny_iphone` mirrors, dropped | `iphone-audio-output` disabled by integration | konnected 10/10 | phone: enable Audio Output |
| Ziri | none (no mobile_app) | `ziri_iphone`, `mobile_app_device` None, no person link | none observable | konnected 13/14 | pick in the save; install HA app |
| Jaya | none | `jaya_iphone`, same | none observable | konnected 7/9 | same |

**Wigton** (no garage door configured, no iCloud3)

| Person | Phone | In-car | Gap |
|---|---|---|---|
| Omonele | `omonele_android` (Android, on `person.*`) | `android_auto` enabled, never on; `bluetooth_connection` enabled, 12 paired names; `detected_activity` disabled | car never in `connected_paired_devices` (25 rows): no BT candidate yet |
| Oji | `phalanxiphone15promax` (iOS), location `unknown` on 925/1267 rows, every app sensor disabled | none | phone: location on |
| Chienye, Kelechi, GrandmaJ | none | none | `cannot: no phone` |

### 3.2 Findings that shape the design
1. **iPad holds Oji at `home` (live).** `resolve()` admits every GPS mobile_app tracker on `person.*` and
   `best_gps_state` ranks `home` first. The OS filter alone is not enough: a phone left at home would still win under
   home-first. D1 adopts freshest-real-reading (the person_coordinator rule, already live and validated) and keeps the
   OS filter as a second guard.
2. **`person.user_id` ↔ mobile_app entry `user_id` is a registry link,** but a shared HA login maps every phone on that
   login to the login's person (Oji's login owns 4 wall tablets, a Samsung and Vulpo; all have no fix). A user-link
   phone is shown as "via <person>'s HA login" (D2) so a child's phone on a parent's login is visible.
3. **iCloud3 has no person field.** `.storage/icloud3/configuration` `data.tracking.devices[]` holds `ic3_devicename`,
   `fname`, `device_type`, `tracking_mode`, `mobile_app_device`. The HA side: entity registry `platform: icloud3`,
   `unique_id = icloud3_<ic3_devicename>`, device identifiers `[["icloud3", <ic3_devicename>]]` (verified for all 9
   devices). The join is the device identifier, never the entity id. Behavioural owner ranking was 4/4 top-1 with weak
   margins (Ezinne's BLE matched Oji's phone 14/17); it may not bind. **Identifier verified (2026-12-21, read-only,
   Madrone `core.device_registry` + `core.entity_registry`):** all 9 iCloud3 trackers (4 iPhones, 5 iPads) have
   `platform: icloud3`, `unique_id` `icloud3_<name>`, and a device whose identifiers are exactly `[["icloud3", "<name>"]]`,
   `<name>` = the iCloud3 config `ic3_devicename`.
4. **In-car sensors by app key.** `translation_key` is empty on mobile_app entities; `original_name` carries the device
   name. The `unique_id` suffix (HA `_extract_sensor_unique_id`) is the app's key: `iphone-audio-output`, `activity`,
   `location-permission`, `android_auto`, `bluetooth_connection`, `detected_activity`.
5. **A2DP split (H5).** Oji, 7.75 d: A2DP 50 rows, 39 with BLE `home`. The 11 not-home rows by max speed from GPS fixes
   within ±10 min: 189 m from home at 14 km/h (walking); 0 km/h twice (stationary away); 16.6 km/h twice (stop-and-go,
   ambiguous); 33.8, 72.5, 80.3 x2, 126.9 km/h (driving, 5); 101 km/h 2465 km away (travel). HFP 5/5 at home. CarPlay 9
   of 11 not home, all at driving speeds. So ungated A2DP is 5 driving of 50 (10%). A speed gate would need a speed
   derived from fix deltas, which shows iCloud artefacts (1887 km/h). Decision in §4.3.
6. **Doors.** 36 of 36 Madrone single-door pairings used konnected.
7. **Android car BT.** Omonele's car never appeared connected in 11 days. A name that is merely paired, or connected at
   home, proves nothing; §4.2 needs contrast.
8. **Jaya and Ziri have no observable car signal.** No HA app, so no audio output, activity or Bluetooth sensor; the
   iCloud3 attributes (`trigger`, `location_source`, `zone`) carry nothing car-related. A cheap route is needed
   (M6): §4.4.

## 4. Marginal-benefit decisions (settled)

1. **Door with 2+ doors: learn online from resident-only pairings; prompt until learned; no recorder seed.** A vote is
   recorded only when, within the pairing windows (`GARAGE_PAIR_EDGE_BEFORE_OPEN_S` / `GARAGE_PAIR_OPEN_BEFORE_EDGE_S`) of exactly one door's manual open, exactly one RESIDENT
   (`is_resident`) home edge occurs, and that edge is not a suspicious stale-source arrival
   (`stale_source_arrival`, presence ledger #33: iPad blips flip `person.*` not_home → home). Home edges come from
   `person.*` state, not the filtered phone set. A prompt door answer is also a vote. The candidate set is the
   allowlist's residents plus the other residents (so a second resident in the window kills the vote). The recorder
   seed (would be right on day 1, 36/36) is **parked**: revival trigger = the operator reports first-week door prompts
   as friction, or a house has 3+ doors.
2. **Android car BT: candidate list, contrast-gated binding.** At each arrival vote, record the phone's
   `connected_paired_devices` within `GARAGE_CAR_BT_ARRIVAL_WINDOW_S`. A name becomes a candidate after
   `GARAGE_CAR_BT_LEARN_MIN` arrivals. It auto-binds only with contrast: it was also seen absent in at least
   `GARAGE_CAR_BT_CONTRAST_MIN` samples taken while the person was home and not arriving (the sample is taken at each
   resident home-dwell tick, at most one per `GARAGE_CAR_BT_CONTRAST_SAMPLE_S`). A name connected at home (earbuds,
   watch, the fenix 7S) never binds. Otherwise the summary offers the candidates as a one-tap pick (explicit, INV-O2).
   The `detected_activity` variant is dropped: disabled on every Android probed.
3. **A2DP / HFP: drop from the on-set; keep CarPlay.** Ungated A2DP is 90% not-a-car (§3.2 #5); it would let earbuds on
   a walk home satisfy the `in_car` rule. A speed-gated A2DP needs a new speed derivation from noisy fixes; its margin
   is iPhone users whose car has Bluetooth but no CarPlay, and the parked in-car switch (§4.4) is their route. **Parked:
   speed-gated A2DP**, revival trigger = an iPhone user whose car has no CarPlay (same trigger as the parked switch). Test to
   change: `test_arrival_approach.py:419-421` `test_in_car_on_states_include_bluetooth_profiles` becomes
   `test_in_car_on_states_exclude_bluetooth_profiles`. Production reader: `in_car_state_of` (`arrival_approach.py:199`).
   **Training rows:** calibrator `garage_open` rows record the observed feature; rows with `in_car=on` from A2DP could
   exist only for scored persons since v5.109.2, and the allowlist is empty at both houses, so expected 0. The build
   counts them (AC) and, if any exist, drops those rows (they carry a feature value the new code can no longer produce).
4. **iCloud3-only iPhones (Jaya, Ziri): owner pick in the same save, then "install the HA app and log in".** No
   registry path names an owner, so the pick is unavoidable; it is placed on the Security step for residents, above the
   allowlist, so ticking a person and picking their phone is one save. Once the app is installed and logged in as
   their HA user, its `iphone-audio-output` sensor (enabled by default) reads `CarPlay` in the car, and D1.3 derives it
   from the person's phone device whether or not the app has location on. Their phone location still comes from the
   picked iCloud3 tracker. **Parked: a URA-owned per-person in-car switch** set by an iOS Shortcut running the app's
   "Control switch" action. Revival trigger: an allowlisted person whose car has no CarPlay (Audio Output never reads
   `CarPlay` on arrivals while the §5 trip-wire fires). Re-review R2 (who may flip the switch) and R3 (switch TTL on
   long drives) are moot while it is parked and must be designed in if it is revived.
5. **Phone health: status plus one persisted page per person.** URA never edits the entity registry.

## 5. Producer and consumer checks

| Value | Producer (after D1) | Dependency health today | Consumers (file:line, class) |
|---|---|---|---|
| phone set | `derive_person_inputs` via `resolve()` | `os_name`/`user_id` present on all 20 Madrone + 6 Wigton entries; iCloud3 config Madrone only | `persons()` 356 (who is scored), `signals()` 563 (score), prompt evidence in `security_garage_auto.py` (access), `_resubscribe` (listener set) |
| `phone_gps` | freshest real reading among the phone set | iPad defect today | `signals()` (score, prompt evidence) |
| in-car entities | same (app sensors from every phone device, fix or not) | Oji enabled, Ezinne disabled, Omonele enabled; Jaya/Ziri none | `in_car_state_of` 199 (gate), `arrival_in_car_entities` 696, `_last_in_car` 1818/2323, readiness 2924-2926 |
| car BT | profile, else contrast-bound learned | no positive yet | `in_car_state_of` |
| door | profile, else learned, else every door | pairings fire (36 in 7.75 d) | `effective_doors` 1914 → `open_blockers`, `async_consider`, `async_im_arriving`, `snapshot`; `person_profiles.py:388` and `config_flow.py:10839-10847` (stale-door validation, explicit only) |
| setup summary | `derive_person_inputs` + controller state | | form description (display), snapshot attribute (display), setup page (notify) |

**Fire check.** Pairings fire today (36). Readiness page fired 0 (allowlist empty). New producers (door vote, BT
candidate) each get a zero-fire trip-wire: an allowlisted person with ≥ `GARAGE_TRIPWIRE_MIN_ARRIVALS` arrivals
in `GARAGE_TRIPWIRE_WINDOW_D` and (no door vote while doors > 1) or (no in-car `on` while in-car is derived)
raises one page (`garage_auto:tripwire_<kind>:<person>`). This covers "learned BT stays empty while the person keeps
arriving with no in-car on".
**Forward trace.** Phones → `phone_gps` → score/prompt → open. In-car → minimum-signal rule → auto vs ask. Door →
`effective_doors` → clears `multi_door_person`. Summary and health → display and notify only.
**Policy stays in the consumer.** No gate, threshold or calibrator change.

## 6. Emission and decision sites (builder re-greps each)
- `resolve()` result: `persons()` 356, `signals()` 563, `_resubscribe` (derived trackers, in-car entities must be
  listened to). Re-grep `self._resolved`, `resolve(`.
- `best_gps_state` 166 / `phone_gps_state` 148: every caller. Re-grep.
- `effective_doors()` 1914: `open_blockers`, `async_consider`, `async_im_arriving`, `snapshot` 2938. Re-grep.
- In-car readers: `in_car_state_of` 199, `arrival_in_car_entities` 696, `_last_in_car` 1818 / 2323, readiness
  2924-2926, `CONF_PERSON_IN_CAR_ENTITIES` readers in `resolve()` and the Security step.
- Profile garage readers: `person_profiles.py:351-368`, `:388`, `config_flow.py:10839-10847`.
- Pages: `tick` 2874-2926, the new setup page.

## 7. Deliverables

### D1: One derivation resolver
New pure module `garage_derive.py`: `derive_person_inputs(hass, person, profile, cfg, learned, ic3_index) ->
DerivedInputs` (per field: value, source `explicit`/`person_tracker`/`user_link`/`app_sensor`/`icloud3_pick`/
`learned`/`none`, health items). Called by `resolve()`, `effective_doors()`, the form and `snapshot()`.
1. **Phones.** Explicit profile `phone_trackers` first (not filtered; the summary marks a non-phone). Then `person.*`
   trackers and trackers of mobile_app entries whose `user_id` equals the person's HA user (one helper extracted from
   `hvac_override.py:880-907`, used by both old callers). Keep a mobile_app tracker only if its entry `os_name` is in
   `GARAGE_PHONE_OS_NAMES`. **Sticky:** a kept phone seen with a location fix is remembered in the controller Store
   (`phones_seen: {person: {entity: last_fix_iso}}`) and stays in the set until it has had no fix for
   `GARAGE_PHONE_STALE_D`, so the 600 s re-resolve (`GARAGE_INPUT_RESOLVE_TTL_S`) does not drop a phone whose fix
   blinks. A phone never seen with a fix is not admitted. **iCloud3:** `ic3_index` is built off the event loop
   (`hass.async_add_executor_job` reading `.storage/icloud3/configuration`, refreshed at most every
   `GARAGE_INPUT_RESOLVE_TTL_S`; missing/unparseable file = empty index, logged once). Join: entity registry entry with
   `platform == "icloud3"` → its device → identifier `("icloud3", X)` → config device with `ic3_devicename == X`. An
   iCloud3 tracker joins only through an explicit pick, and the pick is offered only for devices with `device_type` in
   `GARAGE_ICLOUD3_PHONE_TYPES`, `tracking_mode == "track"`, `mobile_app_device` empty. The existing mirror drop stays.
2. **`phone_gps` = freshest real reading** (replaces `best_gps_state` 166): newest `last_updated` among phones with a
   real state; unknown never beats real; ties keep list order. Reuses `_gps_newer_or_equal`
   (`person_coordinator.py:96`). Kill switch `GARAGE_PHONE_GPS_FRESHEST_ENABLED` (False = today's home-first).
3. **In-car.** Explicit profile → explicit `CONF_PERSON_IN_CAR_ENTITIES` → app sensors on each kept phone's registry
   device whose app key (HA suffix rule) is in `GARAGE_IN_CAR_APP_SENSOR_KEYS` and `disabled_by is None` (a disabled
   one is a health item). **The device set here is every phone-OS mobile_app device of the person (person tracker or
   user link), with or without a location fix** (re-review R1): location gates `phone_gps`, not in-car. A `bluetooth_connection`
   sensor with no bound `car_bt` is not counted as in-car; the summary says "car BT not set".
4. **`GARAGE_IN_CAR_ON_STATES`:** remove `bluetooth a2dp` and `bluetooth hfp` (§4.3).
5. **Door learning (BUILD).** New `note_door_pairing` called from `note_manual_open` / `note_home_edge`, recording
   `(person, door, t)` per §4.1. Learned door = ≥ `GARAGE_DOOR_LEARN_MIN` votes and ≥ `GARAGE_DOOR_LEARN_SHARE` of the
   last `GARAGE_DOOR_LEARN_KEEP`. Additive Store fields (no version bump). A learned door no longer configured is
   dropped.
6. **Car BT candidates and binding** per §4.2, same Store.

**Acceptance criteria**
- **Verify:** iPhone `not_home` updated at t, iPad `home` updated at t-10 min, Mac `home` → `phone_gps` from the iPhone
  (fix). Today's code: `home`. Second case: two phones, the one left at home `home` at t-30 min, the travelling one
  `not_home` at t → not home (discriminates freshest from OS filter alone).
- **Verify:** user-link iOS phone with a fix is derived; `iPadOS` or never-fixed is not; a fixed phone whose fix lapses
  for 20 min stays; after `GARAGE_PHONE_STALE_D` it drops.
- **Verify:** an iCloud3 tracker whose `fname` equals the person's name is NOT derived; an iCloud3 device whose entity
  id was renamed still resolves through the device identifier; missing iCloud3 file → empty index, no exception.
- **Verify:** app key `iphone-audio-output` derived; same key `disabled_by: integration` → health item; an entity whose
  entity_id contains `audio_output` with a different key → not derived.
- **Verify:** `Bluetooth A2DP` → `off`, `CarPlay` → `on`.
- **Verify:** door: explicit `[A]` + 5 learned B → `[A]`; unset + 2 B → `[B]`; 1/1 → every door; learned door removed
  from config → every door; two residents' edges in the window → no vote; a non-allowlisted resident's edge in the
  window → no vote; an edge flagged by `stale_source_arrival` → no vote.
- **Verify:** BT name connected at 3 arrivals and also connected in home samples → candidate, not bound; connected at
  2 arrivals and absent in ≥ `GARAGE_CAR_BT_CONTRAST_MIN` home samples → bound; explicit `car_bluetooth` wins.
- **Verify:** `garage_open` calibrator rows with A2DP-sourced `in_car=on` counted (expected 0) and dropped if present.
- **Test:** `quality/tests/test_garage_one_step_derive.py`: `test_ipad_and_mac_never_phone_gps`,
  `test_phone_gps_freshest_beats_left_at_home`, `test_freshest_kill_switch`, `test_user_link_needs_phone_os_and_fix`,
  `test_phone_sticky_until_stale`, `test_icloud3_join_by_device_identifier`, `test_icloud3_never_by_name`,
  `test_icloud3_index_missing_file`, `test_in_car_by_app_key_only`, `test_disabled_app_sensor_is_health_item`,
  `test_bt_sensor_without_car_bt_not_in_car`, `test_explicit_wins_every_field`, `test_door_learn_thresholds_and_stale`,
  `test_door_vote_resident_only_and_unambiguous`, `test_door_vote_skips_stale_source_edge`,
  `test_car_bt_contrast_gate`, `test_store_additive_load`; `test_arrival_approach.py`
  `test_in_car_on_states_exclude_bluetooth_profiles`. Per-site mutation drills on every §6 site.
- **Live (Madrone):** after the allowlist save, Oji's resolved `gps` = `phalanxiphone15promaxcflare` only (iPad, Mac
  gone) and his `phone_gps` reads `far`/`approaching` on a drive while the iPad reads `home`; Ezinne's `gps` =
  `zinny_s_iphone_15`; Oji's in-car = his audio_output sensor; after 2 paired arrivals each resident's learned door is
  the konnected cover.
- **Live (Wigton):** Omonele's `gps` = `omonele_android`; derived in-car = `android_auto` (the `bluetooth_connection`
  sensor shows "car BT not set"); BT candidates empty.

### D2: What the operator sees and does
1. **Security step.** Order: (a) per resident with no derivable phone and an unlinked iCloud3 iPhone available, a
   "<name>'s iPhone" `SelectSelector` (options: those devices, labelled `fname (model)`, plus "none"; no default, no
   suggested value); (b) the allowlist; (c) the description with one summary line per resident, e.g.
   `Ezinne: door konnected (learned 10/10) · phone Zinny's iPhone 15 (via her HA login) · in-car: Audio Output off on the
   phone · asks first`. A user-link phone always shows "(via <login person>'s HA login)". Collapsed "Garage: advanced":
   required evidence, `CONF_PERSON_IN_CAR_ENTITIES`, confirm entities, the turn-on tick (renders only when `garage_open`
   is `off`; the first allowlist save is the opt-in). New placeholder `garage_people_summary` in `strings.json` and
   `translations/en.json` for the Security step description, plus labels for the pick fields.
2. **Writes go through the profile path.** A pick writes the person's `phone_trackers` via `merge_profile_save`
   (`person_profiles.py:299`) and the same validation the People step runs (`_people_validate_trackers`, the stale-door
   check at `config_flow.py:10839-10847`). No direct dict write.
3. **People → My garage**: fields unchanged, collapsed, retitled "Overrides (URA finds these)"; each description shows
   the derived value and source; a one-tap pick of car-BT candidates when any exist.
4. **Snapshot publisher.** `SecurityArmedStateSensor.extra_state_attributes` (`sensor.py:7991-7995`) adds
   `garage_auto_open_setup` = `{person: {line, status, doors, doors_source, phones, in_car, in_car_source, car_bt,
   health}}` from `GarageAutoController.snapshot()`, wrapped like `regime.snapshot()`. Added to
   `_unrecorded_attributes` (it changes with learning; display only). Budget: 8 persons, lists ≤ 5.
5. **Setup page, persisted.** Per person, a Store field `setup_paged: {person: {reason: iso}}`. A reason pages when the
   person is allowlisted and the reason is new or older than `GARAGE_SETUP_PAGE_D`; survives restarts. Reasons: no
   phone; location permission not "Authorized Always" (or disabled); a derived in-car sensor disabled; no fix for
   `GARAGE_PHONE_STALE_D`; no in-car signal (install the HA app and log in as the person); a trip-wire (§5). Text names the phone action.
6. **Never silent.** Status `ready` / `asks first: <reason>` / `cannot: <reason>`; `cannot` pages on the allowlist save.

**Acceptance criteria**
- **Verify (differential no-op, M7):** a Security save that changes only the allowlist leaves the options dict AND every
  `person_profiles` dict byte-identical to develop's, apart from the training opt-in stamp; a save with no pick writes
  nothing to any profile.
- **Verify:** a pick writes `phone_trackers=[tracker]` for that person only, through `merge_profile_save`; a pick for a
  person whose profile holds a stale door returns the existing `people_garage_door_unknown` error, not a silent write.
- **Verify:** a phone on Oji's login that is the only phone found for Jaya shows "(via Oji's HA login)".
- **Verify:** explicit door → `door X (set)`; learned → `(learned n/m)`.
- **Verify:** `cannot` → one page at save; a second save in the window → none; after a restart inside the window →
  none (persisted); after `GARAGE_SETUP_PAGE_D` → one.
- **Verify:** a person whose only mobile_app phone has no location fix but an enabled `iphone-audio-output` reading
  `CarPlay` → in-car `on`; that phone does not join `phone_gps`.
- **Verify:** tick absent unless `garage_open` is `off`.
- **Test:** `quality/tests/test_garage_one_step_form.py`: `test_security_summary_lines`, `test_user_link_label`,
  `test_advanced_section_roundtrip`, `test_pick_no_default_no_write`, `test_pick_writes_via_merge_profile_save`,
  `test_pick_respects_stale_door_validation`, `test_profiles_byte_identical_on_allowlist_only_save`,
  `test_tick_only_when_off`, `test_setup_page_persisted_across_restart`, `test_cannot_pages_on_save`,
  `test_snapshot_published_and_unrecorded`, `test_in_car_from_unfixed_phone`, `test_translations_have_placeholder`.
- **Live (Madrone):** Security step shows picks for Jaya and Ziri above the allowlist and 4 summary lines: Oji `asks
  first: several doors` then `ready` after 2 arrivals; Ezinne `asks first: Audio Output off on phone` (one page); Jaya
  and Ziri after the pick `asks first: no in-car (install the HA app)` (one page each); after install, their Audio Output sensor is in the derived in-car list. `sensor` security armed-state
  entity carries `garage_auto_open_setup`. A restart sends no repeat pages.
- **Live (Wigton):** Security step says no garage door is configured; Omonele's line shows phone and in-car found and
  `car BT not set`; Oji `cannot: phone location off`; no page while no door exists.

## 8. Knobs
| Knob | Default | Rung | Why / kill switch |
|---|---|---|---|
| `GARAGE_PHONE_OS_NAMES` | `{"iOS", "Android"}` | 1 | gates an access input |
| `GARAGE_PHONE_GPS_FRESHEST_ENABLED` | True | 1 | False = today's home-first |
| `GARAGE_ICLOUD3_PHONE_TYPES` | `{"iphone"}` | 1 | iCloud3 `device_type` that is a phone |
| `GARAGE_IN_CAR_APP_SENSOR_KEYS` | `{"iphone-audio-output", "activity", "android_auto", "bluetooth_connection", "detected_activity"}` | 1 | empty = no derived in-car |
| `GARAGE_IN_CAR_ON_STATES` | minus `bluetooth a2dp`, `bluetooth hfp` | 1 | measured §3.2 #5 |
| `GARAGE_LOCATION_PERMISSION_KEY` / `_OK` | `"location-permission"` / `{"authorized always"}` | 1 | health only |
| `GARAGE_PHONE_STALE_D` | 3 | 1 | sticky window and health item |
| `GARAGE_PAIR_EDGE_BEFORE_OPEN_S` | 120 | 1 | names today's literal in `note_manual_open` (`security_garage_auto.py:2857`); byte-identical; door votes use it |
| `GARAGE_PAIR_OPEN_BEFORE_EDGE_S` | 30 | 1 | names today's literal in `note_home_edge` (`:2870`); byte-identical; door votes use it |
| `GARAGE_DOOR_LEARN_MIN` / `_SHARE` / `_KEEP` | 2 / 0.8 / 10 | 1 | MIN 0 = learning off |
| `GARAGE_CAR_BT_LEARN_MIN` | 2 | 1 | 0 = off |
| `GARAGE_CAR_BT_CONTRAST_MIN` | 3 | 1 | home samples where the name was absent |
| `GARAGE_CAR_BT_CONTRAST_SAMPLE_S` | 3600 | 1 | at most one home sample per hour |
| `GARAGE_CAR_BT_ARRIVAL_WINDOW_S` | 300 | 1 | read window at an arrival |
| `GARAGE_SETUP_PAGE_D` | 7 | 1 | per person per reason, persisted |
| reused | `GARAGE_INPUT_RESOLVE_TTL_S` 600, `GARAGE_TRIPWIRE_MIN_ARRIVALS` 3, `GARAGE_TRIPWIRE_WINDOW_D` 7 | 1 | |

All rung 1: each moves an access input or a paging cadence. The operator's override is the explicit profile (rung 2).

## 9. Tier
**Tier 2 (card); recommend elevation to 3 framings + G** (standing regression-prone policy): D1 changes the live phone
set and `phone_gps` rule of an access decision, the in-car on-set, and widens in-car derivation to unfixed phones. Framings:
A correctness/edge (resolver, form writes); B lifecycle (Store load, sticky phones, resubscribe,
executor read, restart paging); D adversarial against INV-O1..O5 with legal repros; G goal
fidelity (is it one operator step, §0 table). Presence state-of-play: the build updates its §3 per-person tracker axes
note (garage `phone_gps` now freshest-wins over phones only) in the same commit.

## 10. Non-goals
- Attaching trackers to `person.*`, or editing the entity registry from URA.
- Behavioural iCloud3 owner ranking, the recorder door seed, speed-gated A2DP, the URA in-car switch (parked, §4 with triggers).
- Gate, threshold, calibrator, prompt-wording or camera-rule changes.
- Dashboards beyond the published attribute (training D5 can render it later).
- Wigton opener installation; anything for people with no phone (shown as `cannot`).

## 11. What the builder will get wrong
- Reading the app key from `original_name` or entity_id instead of the `unique_id` suffix (HA `_extract_sensor_unique_id`).
- Joining iCloud3 by entity id or `fname` instead of the device identifier; reading the iCloud3 file on the event loop.
- A default or `suggested_value` on the pick (binds a phone on any unrelated save).
- Writing `phone_trackers` straight into options instead of `merge_profile_save`.
- Using `_page_once` for the setup page (per day, in memory).
- Counting a door vote from `_scored_persons()` (the first scored person) instead of resident-only unambiguous pairing.
- Forgetting `_resubscribe` for derived trackers, in-car entities and sticky phones.
- Binding a BT name with no home contrast.
- Reading in-car only from phones with a location fix (R1): in-car reads every phone-OS device.
- Bumping the Store version; fields must be additive.
- Treating `iPadOS` as iOS.

## 12. Plan completion accounting (at build close)
List each §7 item built, deferred or dropped, with reason and tracking location; record the README v5.109.2 snapshot
correction and the presence state-of-play update.
