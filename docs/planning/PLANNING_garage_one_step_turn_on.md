# PLANNING: Garage auto-open turn-on in one step (GARAGE-ONE-STEP-TURN-ON-1)

**Card:** GARAGE-ONE-STEP-TURN-ON-1 (parent GARAGE-ARRIVE-DEPART-AUTO-1, related DECISION-TRAINING-MODE-1).
**Operator, 2026-12-21 (verbatim):** "It's horrendously complicated. No Bueno. We need smarter defaults that make it
simpler especially for the operator to turn on."
**Tier:** 2 (card). This plan recommends operator elevation to Tier 2-DB review (3 framings), see §9.
**Sits on top of:** branch `training-setup-calibration` (v5.109.3: the first allowlist save is the opt-in) and branch
`garage-approach-designation` (INV-C1 relaxed: any designated approach camera counts unless it is a room camera). Both
read as diffs against develop 50237ea82. No build in this task.

## 0. Shape

The operator's one action: add a person to **Security → Auto-open people**. URA works out each person's phones, in-car
sensor, car Bluetooth name and door from the registries and from that person's arrivals, shows one line per person
saying what it found, and keeps every explicit setting as the winner. Two deliverables:

- **D1: one derivation resolver.** Every garage input for a person comes from one function, used by the producer, the
  consumer and the form. It also fixes a live defect: iPads and Macs on `person.*` count as phones today.
- **D2: what the operator sees and does.** A summary line per person, fewer fields on the form, a "fix this on the
  phone" status with one page, and a one-tap owner pick for iCloud3-only phones.

The probe (§3) is already done and is this plan's go/no-go input; no separate B0.

## 1. Institutional context verified

### 1.1 Reads (complete)
`docs/readmes/README_v5.109.0.md`, `README_v5.109.2.md`, `README_v5.109.3.md` (training branch);
`docs/planning/PLANNING_garage_arc_completion.md` (headers + §1-§13 skim, §13 build corrections read);
`docs/planning/AUDIT_garage_completion_b0.md` (full); `docs/Coordinator/IDENTITY_FUSION_CAMERAS_MANUAL.md` §5.5 (full);
`docs/planning/PLANNING_decision_training_mode.md` via the v5.109.3 README and the branch diff (guided fit, `SetupStep`,
`subjects_fn`); `docs/planning/PLANNING_onboarding_simplify.md` (header: auto-detect-and-confirm precedent).
Not read: PRESENCE state-of-play and SENSOR_FLEET_CLASSES. This plan reads `person.*`, BLE trackers and phone GPS as
inputs owned by the garage producer and changes no presence or occupancy logic. A reviewer who judges that to be
presence work should send it back.

### 1.2 Code surveyed (file:line on develop 50237ea82)
- `arrival_approach.py:356-460` `persons()` / `resolve()`: the person's evidence. `:390-460` reads `person.*`
  `device_trackers` plus profile `phone_trackers`. Any `mobile_app`/`icloud3` tracker with `source_type: gps` joins
  `gps`; an iCloud3 tracker whose `mobile_app` attribute names a tracker already in the set is dropped (`:432-440`).
  In-car comes from profile first, then `CONF_PERSON_IN_CAR_ENTITIES` matched by device (`:441-456`).
- `arrival_approach.py:166-174` `best_gps_state`: `home` outranks every other state.
- `arrival_approach.py:191-215` `in_car_state_of`; `const.py:4612-4618` `GARAGE_IN_CAR_ON_STATES` (includes
  `bluetooth a2dp`/`bluetooth hfp` since v5.109.2).
- `domain_coordinators/security_garage_auto.py:1886-1917` `persons()` (allowlist) and `effective_doors()` (profile
  `garage_doors`, unset = every door). `:2115-2138` evidence rules: a prompt needs phone GPS or house BLE, never a
  camera. `:2140-2212` `open_blockers` (`not_allowlisted`, `door_not_bound`, `multi_door_person`, `minimum_signal` ...).
  `:2801-2820` `note_manual_open` / `note_home_edge` already pair a person's home edge with a manual door open.
  `:2872-2884` readiness page (`GARAGE_READINESS_NAG_D`). `:2886-2898` `snapshot()`.
- `config_flow.py:8840-9075` Security step (allowlist, `CONF_PERSON_IN_CAR_ENTITIES`, required signals, turn-on tick,
  shut-by). `:9185-9216` Garage cameras sub-step. `:10600-10716` People profile, "My garage" section (collapsed).
  `:10717-10745` `_people_validate_trackers` (registry platform check).
- `person_profiles.py:351-368` profile accessors. `person_ids.py` (one person-id rule; nothing garage-specific).
- HA `mobile_app/webhook.py:512`: a sensor's registry `unique_id` is `f"{webhook_id}_{sensor_unique_id}"`, where
  `sensor_unique_id` is declared by the companion app (verified in `.venv-ha` source).

### 1.3 Prior-art scan: REUSE or BUILD (per piece)
| Piece | Verdict | Where |
|---|---|---|
| Phone set per person | REUSE + EXTEND `ArrivalApproachProducer.resolve()` | `arrival_approach.py:390` |
| Registry platform check for trackers | REUSE `GARAGE_PROFILE_TRACKER_PLATFORMS` | `const.py` (near 5888) |
| iCloud3 mirror drop | REUSE `GARAGE_ICLOUD3_MIRROR_ATTR` | `arrival_approach.py:432-440` |
| Phone vs tablet vs Mac | BUILD: read `os_name` from the mobile_app config entry | no equivalent; grep `os_name` in package: 0 hits |
| person → phone via HA user | BUILD: `person.user_id` == mobile_app entry `user_id` | no equivalent (grep `user_id` + `mobile_app`: none in garage/presence) |
| In-car sensor by app key | BUILD: suffix of `unique_id` after `webhook_id_` | replaces the device-match of `CONF_PERSON_IN_CAR_ENTITIES` (`:441-456`), which stays as explicit |
| Door per person | REUSE pairing in `note_manual_open`/`note_home_edge` (`security_garage_auto.py:2801-2820`) + prompt door answers (`_send_door_choice` `:2413`); BUILD a per-person vote counter in the existing controller Store (`_persist_payload` `:2457`) | |
| Car Bluetooth name (Android) | REUSE `bt_connected_names` (`arrival_approach.py:177`); BUILD learn-at-arrival counter in the same Store | |
| Phone health page | REUSE + EXTEND readiness page (`security_garage_auto.py:2872`, `_page_once`) | |
| Summary per person | BUILD one dict on `snapshot()` (`:2886`) + the Security step description placeholder (precedent `description_placeholders`, `config_flow.py:2015`) | |
| Opt-in | REUSE training branch: first allowlist save calls `accept_default` | branch `training-setup-calibration`, `config_flow.py` +8898-8976 |
| Guided drive-in | REUSE training `SetupStep("drive_in")`, `subjects_fn=persons` | same branch, `security_garage_auto.py` +2082-2090 |
| Prompt when auto cannot act | REUSE G-HIGH-1 prompt path (`_PROMPTABLE_BLOCKERS`, `:2138`) | |
| Approach cameras | REUSE as-is (optional, never needed to turn on) | branch `garage-approach-designation` |

Greps run: `const.py`, `config_flow.py`, `sensor.py`/`binary_sensor.py`/`switch.py`/`button.py`/`number.py`,
`domain_coordinators/*` for `os_name`, `user_id`, `location_permission`/`location-permission`, `unique_id` suffix
reads, `car_bluetooth`, `garage_doors`, `suggest`. No existing location-permission reader (0 hits) and no
`os_name` reader. One existing suggestion helper, `person_profiles.suggest_rooms` (rooms, not garage).
**Snapshot publisher not found.** `GarageAutoController.snapshot()` (`security_garage_auto.py:1728-1756`) is not read
by sensor/switch/binary_sensor/security.py (grep `garage_auto` + `snapshot`). The v5.109.2 README cites "snapshot"
attributes as live. The D2 builder must find the publisher. If none exists, that is a finding, and D2 publishes it on
`SecurityArmedStateSensor.extra_state_attributes` (`sensor.py:7980-7995`, beside `regime.snapshot()`).

### 1.4 Identity model and consumer class
D1 produces the inputs to **F5 (P is arriving)** and reads **F1 (P home)**. The consumer is the **access class**
(garage open, IDENTITY manual §5.5(a): never actuate from identity alone). Nothing here reads face or camera identity.
Camera evidence still never opens or prompts.

### 1.5 Config-first
No setting delivers this. Every field already exists and is the complaint. Two operator actions would remove some
fields without code (attach Ezinne's app tracker to `person.ezinne`; set `in_car_entities` by hand). The card's
point is that the operator should not have to do them. The constraint forbids attaching iCloud3 trackers to `person.*`.

## 2. Falsifiable invariants

- **INV-O1 (explicit wins).** For every field (doors, phones, in-car, car Bluetooth, required signals), a non-empty
  stored value is used verbatim and no derivation runs for that field. Break it with: a person with
  `garage_doors=[A]` whose history votes B, where the open goes to B.
- **INV-O2 (registry-bound acting inputs).** A derived input that can enable an AUTO open (phone tracker, in-car
  entity, door binding, car Bluetooth name) comes only from: the person's `person.*` trackers; a mobile_app entry whose
  `user_id` equals the person's `user_id`; an app sensor on such a phone's registry device; or that person's own paired
  arrival/door events. It never comes from an entity-id or name string, and never from co-movement statistics. Break it
  with: a derived phone, in-car entity or door that no such path produces (e.g. an iCloud3 tracker bound because its
  `fname` matches the person's name).
- **INV-O3 (never widens).** Derivation can only narrow doors (from "every configured door" to one) and never adds a
  person to the allowlist. A derived door is a configured door. Break it with: a derived door outside
  `CONF_SECURITY_GARAGE_ENTITIES`, or an open for a non-allowlisted person.
- **INV-O4 (no silent no-op).** For every allowlisted person, the summary says one of `ready`, `asks first (reason)`,
  or `cannot (reason)`. Every `cannot` raises at most one page per `GARAGE_READINESS_NAG_D` window. Break it with: an
  allowlisted person who is never scored, never prompted and never paged.
- **INV-O5 (phones only).** Only a tracker on a phone feeds `phone_gps`: mobile_app `os_name` in
  `GARAGE_PHONE_OS_NAMES`, or an iCloud3 device whose iCloud3 config `device_type` is in `GARAGE_ICLOUD3_PHONE_TYPES`.
  Break it with: an iPad or Mac that reads `home` while the person drives in.

## 3. Measurement (done 2026-12-21 03:20-03:45 CST, read-only)

Method: `ssh ha` / `ssh wigton`, `sudo python3 -` reading `.storage/{person, core.entity_registry,
core.device_registry, core.config_entries, icloud3/configuration}`; live states through the supervisor API (token
read in-process, never printed); recorder opened `mode=ro`. Scripts are in the scratchpad
`/private/tmp/claude-501/s/453826036758/scratchpad/onestep/` (`probe_onestep.py`, `corr.py`, `bt.py`, `a2dp.py`).
Recorder depth: Madrone 7.75 d (purge 7), Wigton since ~12-10. The card asked for 30 days, but neither house holds
that much.

### 3.1 What each field would derive to today

**Madrone** (doors `cover.ratgdov25i_dbfe2a_door`, `cover.konnected_f0f5bd523b00_garage_door`; manual opens in window
6 and 50; allowlist empty; every person's profile garage fields empty)

| Person | Phone (registry) | iCloud3 | In-car found | Door vote (arrival edge paired to a single-door open) | Gap |
|---|---|---|---|---|---|
| Oji | `phalanxiphone15promaxcflare` (on `person.*`, iOS, location "Authorized Always", travels). Excluded by INV-O5: iPad `okosisipadmini6_2`, Mac `m4promacmini_2` (both on `person.*`, **in the GPS group today**). Excluded because they have no location: `samsung_a73` (on `person.*`), `vulpo_e8418d` (user link). | `phalanx_iphone` mirrors the app tracker, dropped | `..._audio_output` enabled (CarPlay rows exist); `..._activity` unavailable | konnected 6/6 (9 arrivals had no open: walk-ins) | none |
| Ezinne | none on `person.*` (BLE only). **user_id link** → `zinny_s_iphone_15` (iOS, Always, travels: 108 not_home rows) | `zinny_iphone` mirrors, dropped | `..._audio_output` **disabled by integration**; `..._activity` unavailable | konnected 10/10 | phone health: enable Audio Output |
| Ziri | none; no mobile_app | `ziri_iphone` (device_type iphone, `mobile_app_device` None): **no registry link to the person** | none | konnected 13/14 | owner pick (one tap); no in-car → asks first |
| Jaya | none; no mobile_app | `jaya_iphone`, same as Ziri | none | konnected 7/9 | same as Ziri |
| wall_kiosk | lockout-excluded, not a resident | | | | |

**Wigton** (no `security_garage_entities`; opener not installed; no iCloud3)

| Person | Phone | In-car found | Door vote | Gap |
|---|---|---|---|---|
| Omonele | `omonele_android` (on `person.*`, Android, travels: 5 not_home rows) | `binary_sensor..._android_auto` enabled (never on, 5 rows); `sensor..._bluetooth_connection` enabled, 12 paired names; `..._detected_activity` disabled by integration | n/a (no door) | car never in `connected_paired_devices` in 25 rows: car BT cannot be learned yet |
| Oji (Wigton) | `phalanxiphone15promax` on `person.*`, iOS, but location `unknown` on 925/1267 rows; every app sensor including location permission is disabled | none enabled | n/a | phone health: location and sensors off |
| Chienye, Kelechi, GrandmaJ | BLE only, no phone anywhere in the registry | none | n/a | cannot: no phone location |

### 3.2 Findings that shape the design
1. **iPad in the phone group (live defect).** `resolve()` admits every GPS `mobile_app` tracker on `person.*`. Oji's
   iPad Mini reads `home`. `best_gps_state` ranks `home` first, so Oji's `phone_gps` reads `home` while he is away. The
   prompt evidence rule (`security_garage_auto.py:2130`) is then satisfied by an iPad on a desk, and the score's
   phone-GPS input is wrong. `os_name` (mobile_app config entry) separates them: iOS / iPadOS / macOS / Android.
2. **`person.user_id` ↔ mobile_app `user_id` is a real registry link.** It finds Ezinne's iPhone, which is on no
   `person.*`. Oji's user also owns 4 Android wall tablets, the Samsung and the Vulpo app. All of these have state
   `unknown` (no location) in every row, so a "tracker has a location" check removes them with no recorder read.
3. **iCloud3-only phones have no registry path to a person.** iCloud3's own config holds `fname`, `device_type`,
   `tracking_mode`, `mobile_app_device` and no HA person. Behaviour can rank owners: the iCloud3 tracker's home edges
   within 10 min of the person's BLE edges put the right phone first 4/4 at Madrone. The margins are thin (Jaya 6/11
   vs a runner-up of 5/17), and family members travel together (Ezinne's BLE matched Oji's phone 14/17). Ranking is
   not good enough to bind an access input, so it falls under INV-O2.
4. **In-car sensors are identified by the app-declared key.** `translation_key` is empty for mobile_app entities and
   `original_name` carries the device name. The `unique_id` suffix after `<webhook_id>_` is the app's own key:
   `iphone-audio-output`, `activity`, `location-permission`, `android_auto`, `bluetooth_connection`,
   `detected_activity`.
5. **`bluetooth a2dp` is not a car on iPhone.** Oji's audio output read `Bluetooth A2DP` on 50 rows, 39 of them with
   his BLE tracker `home`; `Bluetooth HFP` 5/5 home; `CarPlay` 9/11 not home. v5.109.2 added A2DP/HFP to
   `GARAGE_IN_CAR_ON_STATES` (B0 finding 3) from counts that were not split by location. Once in-car is derived, earbuds
   on a walk home would satisfy the `in_car` rule. This plan removes them (D1).
6. **Door vote is unanimous where it can be measured.** At Madrone 36 of 36 paired arrivals used the konnected door,
   with no arrival matching both doors. Wigton has no door.
7. **Android car Bluetooth has no positive example yet.** In 11 days Omonele's car never appeared as connected, and
   Android Auto never read `on`. Learning will start empty there. Its pick list must come from names seen connected
   at arrivals, not from all 12 paired names: picking "the car" out of a name list would be name guessing.

## 4. Marginal-benefit decisions (settled here)

- **Door with 2+ doors: learn from paired arrivals, no recorder seed, no question.** The simplest version reuses the
  existing pairing (`note_manual_open`/`note_home_edge`) and counts prompt door answers. Until a door is learned, the
  existing multi-door prompt runs; one tap from the arriving person is also a vote. A one-shot recorder seed would be
  right on day 1 at Madrone (36/36) but adds a runtime recorder read from the flow or the controller (new ingredient,
  21 GB DB). Its margin is the first 1-2 arrivals being prompts. During setup those count toward the training drive-in
  step anyway. **Parked: recorder seed.** Revival trigger: the operator reports the first-week door prompts as friction,
  or a house has 3+ doors. The training guided drive-in does not pick a door. It labels a person, not a door, so it is
  not reused for this.
- **Android car Bluetooth: learn plus a one-tap pick.** Learn the name that is connected within
  `GARAGE_CAR_BT_ARRIVAL_WINDOW_S` of the person's paired arrivals in ≥ `GARAGE_CAR_BT_LEARN_MIN` arrivals. The summary
  offers the names seen connected at arrivals as a one-tap pick. The "activity in_vehicle" variant is dropped because
  `detected_activity` is disabled by integration on every Android phone probed.
- **iCloud3-only owner: one explicit pick, no behavioural pre-binding.** Show the unlinked iCloud3 iPhones (iCloud3
  config `device_type` in the phone types, `tracking_mode: track`, no `mobile_app_device`) as choices for persons with
  no derived phone. **Parked: behavioural ranking to pre-select** (measured top-1 4/4, weak margins). Revival
  trigger: a house with 3+ unlinked iCloud3 phones.
- **Phone health: status plus one page, not fields.** The page goes to the operator through the existing readiness
  page. URA never edits the entity registry: enabling a disabled sensor stays an operator or person action.

## 5. Producer and consumer checks

| Value | Producer (after D1) | Dependencies, health today | Consumers (file:line, class) |
|---|---|---|---|
| `gps` trackers | `resolve()` via `derive_person_inputs` | person.* (healthy), mobile_app entries (`os_name`/`user_id` present on all 20 Madrone + 6 Wigton entries), iCloud3 config (Madrone only) | `signals()` `arrival_approach.py:563` (score, access); `persons()` `:356` (who is scored); prompt evidence `security_garage_auto.py:2124` (access) |
| `in_car` entities | same | app sensors: Oji enabled, Ezinne disabled, Omonele enabled; never `on` in the window for anyone except Oji's CarPlay | `signals()` (score, gate `in_car`); readiness `:2872`; `_last_in_car` |
| `car_bt` names | profile, else learned | Omonele only; no positive yet | `in_car_state_of` `arrival_approach.py:191` |
| door binding | `effective_doors()` = profile, else learned, else every door | pairing hook fires (Madrone 36 paired in 7.75 d) | `open_blockers` `:2165-2169` (access), `async_consider` `:2298`, `async_im_arriving` `:2387`, snapshot bindings `:2893` |
| setup summary | `derive_person_inputs` + controller state | | Security step description (display), snapshot attribute (display), readiness page (notify) |

**Fire check.** The pairing hook fires today: 36 Madrone arrivals paired to a door in 7.75 d (measured from the same
inputs). The readiness page has fired 0 times because the allowlist is empty. The learned-door and learned-BT counters
are new producers. Each gets a zero-fire trip-wire: an allowlisted person with ≥ `GARAGE_TRIPWIRE_MIN_ARRIVALS`
paired arrivals in `GARAGE_TRIPWIRE_WINDOW_D` and no recorded door vote raises one page
(`garage_auto:tripwire_door_learn`).

**Forward trace.** Derived phones feed `phone_gps`, then the score and prompt, then the open. Derived in-car feeds
`in_car`, then the minimum-signal rule, then auto versus ask. The learned door feeds `effective_doors`, which clears
`multi_door_person` and lets auto run. Summary and health feed only display and notify.

**Policy stays in the consumer.** D1 changes no gate. The allowlist, minimum-signal rule, calibrator point and
house-state blocks stay in `open_blockers`.

## 6. Emission and decision sites (every reader of the derived values)

`resolve()` result: `arrival_approach.py:371` (persons), `:564` (signals), and `_resubscribe` (tracked entities;
derived trackers and in-car entities must be subscribed, or a derived input never triggers `update`). Builder:
re-grep `self._resolved` and `resolve(`.
`effective_doors()`: `security_garage_auto.py:2165`, `:2298`, `:2387`, `:2893`, plus the training `subjects_fn`
(persons, unaffected). Builder: re-grep `effective_doors(`.
`CONF_PERSON_IN_CAR_ENTITIES`: `arrival_approach.py:443`, `config_flow.py:8852/9035`. Builder: re-grep.
`GARAGE_IN_CAR_ON_STATES`: `arrival_approach.py:215`, `:229`. Builder: re-grep.
Readiness/health pages: `security_garage_auto.py:2872`.

## 7. Deliverables

### D1: One derivation resolver (producer side)
Add a pure module `garage_derive.py` with `derive_person_inputs(hass, person, profile, cfg) -> DerivedInputs`.
`DerivedInputs` holds, per field: the value, its source (`explicit` / `person_tracker` / `user_link` / `app_sensor` /
`learned` / `none`), and the health items. `ArrivalApproachProducer.resolve()` calls it. `effective_doors()` reads
the learned door from the controller Store when the profile has none. The form and snapshot call the same function
(one path).
1. **Phones.** Explicit profile `phone_trackers` are added as today. Then: `person.*` trackers, plus trackers of
   mobile_app entries whose `user_id` equals the person's `user_id`. Keep a tracker only if its entry's `os_name` is in
   `GARAGE_PHONE_OS_NAMES` **and** its state carries `latitude`/`longitude` now. The iCloud3 mirror drop stays as is.
   iCloud3 trackers join only through explicit `phone_trackers` (the D2 pick). For an explicit iCloud3 pick, its
   iCloud3 config `device_type` must be in `GARAGE_ICLOUD3_PHONE_TYPES`. Explicit `phone_trackers` entries are not
   filtered by INV-O5 (operator wins), but the summary marks a non-phone.
2. **In-car.** Explicit profile → explicit global `CONF_PERSON_IN_CAR_ENTITIES` (unchanged semantics) → derived: on
   each kept phone's registry device, entities whose `unique_id` minus the entry's `f"{webhook_id}_"` prefix is in
   `GARAGE_IN_CAR_APP_SENSOR_KEYS` and whose `disabled_by` is None. A disabled one becomes a health item.
3. **`GARAGE_IN_CAR_ON_STATES`**: remove `bluetooth a2dp` and `bluetooth hfp` (§3.2 #5). A car without CarPlay uses
   the existing Shortcut `input_boolean` runbook.
4. **Door learning.** In `note_manual_open`/`note_home_edge`, when exactly one allowlisted person's home edge pairs
   with exactly one door's manual open, record `(person, door, t)`. A prompt door answer also records one. The learned
   door is the door with ≥ `GARAGE_DOOR_LEARN_MIN` votes and ≥ `GARAGE_DOOR_LEARN_SHARE` of the person's last
   `GARAGE_DOOR_LEARN_KEEP` votes. Stored additively in the controller Store (`_persist_payload`, a `raw.get` default,
   no version bump). The existing A7 stale-door rule also applies to a learned door: one that is no longer configured
   is dropped.
5. **Car Bluetooth learning (Android).** At each recorded arrival vote, record the person's phone
   `connected_paired_devices` names (via `bt_connected_names`) read within `GARAGE_CAR_BT_ARRIVAL_WINDOW_S`. A name
   present in ≥ `GARAGE_CAR_BT_LEARN_MIN` arrivals becomes the derived `car_bt`. Explicit profile `car_bluetooth` wins.

**Acceptance criteria**
- **Verify:** with Oji's `person.*` holding an iPhone, an iPad reading `home` and a Mac, and the iPhone 3 km out, the
  producer's `phone_gps` is `far` (fix) and not `home` (today's behaviour). Discriminates INV-O5 from a broken ranking.
- **Verify:** a person with no `person.*` phone but a matching `user_id` mobile_app iOS entry with a location gets that
  tracker. With `os_name: iPadOS`, or with no `latitude`, they get none.
- **Verify:** an iCloud3 tracker whose iCloud3 `fname` equals the person's name is NOT derived (INV-O2 falsifier); it
  joins only through `phone_trackers`.
- **Verify:** an app sensor with key `iphone-audio-output` on the phone's device is derived. The same sensor with
  `disabled_by: integration` is not derived and yields a health item. An entity whose entity_id contains
  `audio_output` but whose app key differs is not derived.
- **Verify:** `Bluetooth A2DP` reads `off`; `CarPlay` reads `on`.
- **Verify:** profile `garage_doors=[A]` with 5 learned votes for B → effective `[A]` (INV-O1). Unset with 2 votes B
  and 0 A → `[B]`, and `multi_door_person` is gone. 1 vote B, 1 vote A → every door (prompt). A learned door no longer
  configured → every door, never a stale door (INV-O3).
- **Verify:** a paired arrival with two persons' home edges in the window, or two doors' opens, records no vote.
- **Verify:** Android BT: `"MAC (Palisade)"` connected at 2 arrivals → derived `car_bt=["palisade"]`; explicit
  `car_bluetooth` wins.
- **Test:** `quality/tests/test_garage_one_step_derive.py`: `test_ipad_and_mac_never_phone_gps`,
  `test_user_link_phone_needs_location_and_phone_os`, `test_icloud3_never_by_name`, `test_in_car_by_app_key_only`,
  `test_disabled_app_sensor_is_health_item`, `test_a2dp_not_in_car`, `test_explicit_wins_every_field`,
  `test_door_learn_thresholds_and_stale`, `test_ambiguous_pairing_no_vote`, `test_car_bt_learn`,
  `test_door_learn_zero_fire_tripwire`, `test_store_additive_load` (an old payload loads). Per-site mutation drills on
  every §6 site.
- **Live (Madrone):** after the allowlist save, Oji's `gps` holds only `phalanxiphone15promaxcflare` (iPad and Mac
  gone); Ezinne's `gps` = `zinny_s_iphone_15`; Oji's `in_car` = his audio_output sensor; after 2 paired arrivals each
  resident's learned door is the konnected cover.
- **Live (Wigton):** Omonele's `gps` = `omonele_android`; derived in-car = `android_auto` + `bluetooth_connection`;
  learned `car_bt` empty. Wigton Oji has no phone (location unknown).

### D2: What the operator sees and does
1. **Security step.** The allowlist stays first. Below it, the description renders one line per allowlisted person
   (and per resident when the allowlist is empty, so the operator sees it before deciding), e.g.
   `Ezinne: door konnected (learned 10/10) · phone Zinny's iPhone 15 · in-car: off on the phone (turn on Audio Output) · asks first`.
   Move into a collapsed **"Garage: advanced"** section: required evidence, `CONF_PERSON_IN_CAR_ENTITIES`,
   confirm entities, and the "turn on now" tick. The tick renders only when `garage_open` health is `off` (training
   branch); the first allowlist save is the opt-in. Approach cameras stay on their own optional sub-step.
2. **iCloud3 owner pick.** For each allowlisted person with no derived phone, when unlinked iCloud3 iPhones exist, show
   one `SelectSelector` (options: those trackers, labelled with the iCloud3 `fname` for the human; plus "none"). It
   has no default and no suggested value, so a save that ignores it changes nothing. A pick writes the person's profile
   `phone_trackers` in the same save (an explicit value, so INV-O2 holds).
3. **People → My garage**: fields unchanged and still collapsed, retitled "Overrides (URA finds these)". Each field's
   description shows the derived value and its source. Add a one-tap pick of learned car-BT candidates (names seen
   connected at arrivals) when any exist.
4. **Snapshot attribute** `garage_auto_open_setup` = `{person: {line, status, doors, doors_source, phones,
   in_car, in_car_source, car_bt, health: [...]}}` on the publisher anchored in §1.3. Within the recorder attribute
   budget: max 8 persons, lists truncated at 5.
5. **Health page.** Extend the readiness page (`:2872`) to cover allowlisted persons. It pages when: no phone; iOS
   `location-permission` app sensor not `Authorized Always` (or disabled); a derived in-car app sensor is disabled by
   integration; no phone location fix for `GARAGE_PHONE_STALE_D`. Same `_page_once` key per person, at most once per
   `GARAGE_READINESS_NAG_D`. Text names the phone action ("On Ezinne's iPhone: HA app → Settings → Companion app →
   Sensors → Audio Output on").
6. **Failure is the prompt path, never silence.** `status` is `ready` (auto can act), `asks first: <reason>` (a
   promptable blocker: no in-car, several doors), or `cannot: <reason>` (no phone location, so never scored). A
   `cannot` gets the health page at allowlist save time, not after 7 days.

**Acceptance criteria**
- **Verify:** a Security save that changes only the allowlist writes no other key except the training opt-in stamp
  (differential no-op: the effective options dict is identical to develop's for an untouched form).
- **Verify:** the owner pick with no selection writes nothing; a pick writes `phone_trackers=[the tracker]` for that
  person only.
- **Verify:** the summary line for a person with explicit `garage_doors` says `door X (set)`, not `(learned)`.
- **Verify:** an allowlisted person with no phone gets status `cannot: no phone location` and exactly one page on save.
  A second save in the window sends no page.
- **Verify:** the turn-on tick is absent when `garage_open` is acting or not opted in, and present when `off`.
- **Test:** `quality/tests/test_garage_one_step_form.py`: `test_security_summary_lines`, `test_advanced_section_roundtrip`,
  `test_owner_pick_no_default_no_write`, `test_owner_pick_writes_profile`, `test_tick_only_when_off`,
  `test_health_page_once_per_window`, `test_cannot_pages_on_save`, `test_snapshot_setup_budget`.
- **Live (Madrone):** Security step shows 4 lines: Oji `ready` (after the door is learned; `asks first: several doors`
  before), Ezinne `asks first: no in-car (Audio Output off on phone)`, Jaya/Ziri `asks first: pick phone`. After the
  operator picks their iCloud3 iPhones, `asks first: no in-car`. One health page for Ezinne. `garage_auto_open_setup`
  is present on the publishing entity.
- **Live (Wigton):** the Security step says no garage door is configured. The summary for Omonele shows phone and in-car
  found and `car BT: not learned yet`. No page is sent while no door exists.

## 8. Knobs

| Knob | Default | Rung | Why / kill switch |
|---|---|---|---|
| `GARAGE_PHONE_OS_NAMES` | `{"iOS", "Android"}` | 1 | which mobile_app OS counts as a phone; review-only because it gates an access input |
| `GARAGE_ICLOUD3_PHONE_TYPES` | `{"iphone"}` | 1 | iCloud3 `device_type` values that are phones |
| `GARAGE_IN_CAR_APP_SENSOR_KEYS` | `{"iphone-audio-output", "activity", "android_auto", "bluetooth_connection", "detected_activity"}` | 1 | app-declared keys; empty set = no derived in-car (explicit still works) |
| `GARAGE_IN_CAR_ON_STATES` | drop `bluetooth a2dp`, `bluetooth hfp` | 1 | §3.2 #5 measured |
| `GARAGE_LOCATION_PERMISSION_KEY` / `_OK` | `"location-permission"` / `{"authorized always"}` | 1 | health only |
| `GARAGE_DOOR_LEARN_MIN` | 2 | 1 | votes before binding; **0 = learning off** (unset = every door, today's behaviour) |
| `GARAGE_DOOR_LEARN_SHARE` | 0.8 | 1 | share of the kept votes |
| `GARAGE_DOOR_LEARN_KEEP` | 10 | 1 | votes kept per person (recency) |
| `GARAGE_CAR_BT_LEARN_MIN` | 2 | 1 | arrivals with the same connected name; **0 = off** |
| `GARAGE_CAR_BT_ARRIVAL_WINDOW_S` | 300 | 1 | read window around a paired arrival |
| `GARAGE_PHONE_STALE_D` | 3 | 1 | no location fix this long = health item |
| reused | `GARAGE_READINESS_NAG_D` 7, `GARAGE_TRIPWIRE_MIN_ARRIVALS` 3, `GARAGE_TRIPWIRE_WINDOW_D` 7 | 1 | |

These are all rung 1 because each one moves an access input or a paging cadence. The operator turns nothing; the
explicit profile fields are the operator's override (rung 2, existing).

## 9. Tier

**Tier 2 (card).** Trigger: new derivation feeding an access-class decision across two files plus the form; no DB
schema (Store additive only). **Recommend operator elevation to Tier 2-DB reviews (3 framings + G)** under the
standing regression-prone policy. D1 changes the live phone set of an access decision (the iPad removal) and the
in-car on-set, and derived in-car can move a person from "asks" to "auto-opens". Framings: A correctness/edge cases on
the resolver and form; B lifecycle (Store load, resubscribe of derived entities, reload, learned-state restart);
D adversarial completeness against INV-O1..O5 with legal-config repros; G goal fidelity (is turn-on one action?).
Plan review: one adversarial plan review before build (Tier 2 rule).

## 10. Non-goals
- Attaching any tracker to `person.*`, or editing the entity registry (enable a sensor) from URA.
- Behavioural owner ranking for iCloud3 (parked, §4), and the recorder door seed (parked, §4).
- Changing gates, thresholds, calibrator, training, prompt wording or the camera rule.
- Approach-camera auto-selection (stays optional and operator-designated).
- Dashboards beyond the snapshot attribute. The training D5 dashboard can render `garage_auto_open_setup` later.
- Wigton opener installation or Wigton enablement.
- Persons with no phone (Chienye, Kelechi, GrandmaJ): reported as `cannot`, nothing built for them.

## 11. What the builder will get wrong
- Reading the app key from `original_name` or the entity_id. It is the `unique_id` suffix after the entry's
  `webhook_id + "_"`. Get `webhook_id` from the device's mobile_app config entry `data`.
- Using `suggested_value` or a default for the owner pick. Either would bind a phone on any unrelated save.
- Forgetting `_resubscribe`: derived trackers and in-car entities must be in the state listener set.
- Counting a vote when two persons or two doors are in the pairing window.
- Letting a learned door survive a door removal (INV-O3).
- Bumping the Store version. Fields must be additive.
- Treating `iPadOS` as iOS.

## 12. Plan completion accounting (at build close)
List each §7 item built, deferred or dropped, with the reason and where it is tracked.
