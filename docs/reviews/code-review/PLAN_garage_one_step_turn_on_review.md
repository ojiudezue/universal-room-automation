# Plan review: PLANNING_garage_one_step_turn_on.md (GARAGE-ONE-STEP-TURN-ON-1)

Reviewer: ura-reviewer, 2026-12-21. Elevated Tier 2, one pass, two framings: **(1) completeness / build-prediction**
and **(G) goal fidelity**. Read-only, no pytest. Code checked on `release-v5.109.3` (7187504be, both base branches
merged) with greps; HA source checked in `.venv-ha`.

Docs read: the plan in full; PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md **in part only** (section index, §3 per-person
tracker axes at 420-440, corrections ledger #23 and the suspicious-arrival entry at 1118-1126). I did not read it
completely, and I did not read SENSOR_FLEET_CLASSES.md. The plan also skipped both (§1.1) and asked to be sent back
if a reviewer judged this presence work. I judge that it is (see H1), so the plan must read them.

## Verdict: FIX-REQUIRED (in the plan, before build)

## HIGH

**H1 (1, institutional + correctness). The plan misses prior art on "a home-reading second device wins" and fixes
the wrong layer.** The presence doc (420-436) records the same defect class: the iPad was removed from
`person.oji_udezue` on 2026-10-18, and PERSON-GPS-ANY-HOME-WINS-1 / `PLANNING_person_gps_freshest_wins.md` rejected
any-home-wins because "a left-at-home device would hold a person home". The ledger entry at 1118-1126 has the iPad
causing 78 sub-second `not_home -> home` blips. The garage `best_gps_state` (`arrival_approach.py:166-174`) is that
rejected any-home-wins rule. The plan filters by `os_name` (INV-O5) but leaves the ranking alone. A legal-config
repro still breaks INV-O5's purpose:
- One of the 4 Android wall tablets on Oji's HA user (§3.1, `os_name` "Android") gets location turned on. It joins
  `gps` through the user link and reads `home` forever, so Oji's `phone_gps` is `home` while he is 3 km out.
- The `samsung_a73` on `person.oji_udezue` (Android) gains a fix while it sits in a drawer, with the same effect.

"Has latitude now" does not separate a tablet or spare phone from a phone. **Fix:** cite and reuse the freshest-GPS
rule for `phone_gps` (or show why it does not apply), keep the OS filter as a second guard, and add an AC: "Android
tablet with a location fix reading `home`, phone 3 km out → `far`".

**H2 (1, INV-O2 + correctness). Car-Bluetooth auto-learn binds always-connected devices.** D1.5 makes any name seen
connected at 2 or more arrivals the derived `car_bt`. A watch or earbuds connected around the clock passes. Repro:
Omonele's Galaxy Watch is connected at every arrival. After 2 votes `car_bt=["galaxy watch"]`, so
`in_car_state_of` (`arrival_approach.py:204-208`) reads `on` whenever he is near the house, and walk-ins satisfy
the `in_car` minimum signal. This is also the co-occurrence statistics that INV-O2 forbids. §4 says "learn plus a
one-tap pick" while D1.5 auto-binds. That contradiction will be built wrong. **Fix:** make learning a candidate list
only, so the D2.3 pick is the binding (explicit wins, INV-O2 holds), or require contrast: connected at arrivals AND
absent when the phone has been home and still for N minutes. Add the watch case as an AC.

**H3 (1, registry-not-names). The iCloud3 join key is unspecified.** D1.1 and D2.2 read iCloud3's own config file
(`.storage/icloud3/configuration`: `device_type`, `fname`, `mobile_app_device`) and must map each device to a
`device_tracker` entity. The plan does not say how. The obvious builder move, `device_tracker.<ic3_devicename>`, is
name guessing. Reading another integration's private `.storage` file at runtime is also fragile and does file IO
(it must not run on the event loop). **Fix:** name the registry join (icloud3 registry entry `unique_id` → config
device) and the executor read, or source `device_type` from tracker state attributes if iCloud3 publishes it.
Verify which before build.

**H4 (1, INV-O4 not implementable as written).** INV-O4 and the D2 AC ("at most one page per
`GARAGE_READINESS_NAG_D` window", "a second save in the window sends no page") assume a 7-day memory. The only
primitive, `_page_once` (`security_garage_auto.py:1083-1096`), is **once per local day**, and `_nm_sent` (`:233`) is
in-memory, so it resets on restart. A builder who reuses it as §1.3 says will page daily and re-page after every
restart. **Fix:** either restate the invariant as "once per day" or specify a persisted per-person last-paged
stamp in the controller Store (additive).

**H5 (1 + G). Removing A2DP/HFP is under-evidenced in the direction that matters.** §3.2 #5 counts A2DP rows by
home/not-home. A2DP while already home cannot cause an open. The risk is A2DP while approaching, and the rows that
matter are the 11 not-home rows, which the plan does not classify (driving or walking). For an iPhone driver in a
car without CarPlay, A2DP is the only in-car signal, so the removal turns that driver from possibly-auto into
asks-forever plus a Shortcut runbook. That works against the goal. Other readers of the set:
`arrival_approach.py:215` (`in_car_state_of`, the production path) and `:229` (`in_car_state`, which no production
code calls; only tests do). `quality/tests/test_arrival_approach.py:420-421` asserts that A2DP/HFP read `on` and will
go red. The plan does not list it. The calibrator's recorded `in_car=on` training rows from A2DP also change meaning;
the plan should say whether they are kept. **Fix:** split the 11 not-home rows by `activity`/speed. If walking
dominates, keep the removal. Otherwise count A2DP only when the same phone's `activity` reads automotive, which can
now be derived. List the test update and the training-row decision.

## MEDIUM

**M1 (1, institutional).** `person.user_id` ↔ HA user already has resolvers: `hvac_override.py:885-905`
(`_resolve_context_user_to_person`) and `notification_manager.py:4364-4373`. §1.3 says "no equivalent". REUSE or
extract one. HA also exposes `_extract_sensor_unique_id` (`mobile_app/webhook.py:515`). It is private, but it is the
exact suffix rule the plan needs, so cite it so the builder does not invent another.

**M2 (1, INV-O2).** A shared HA account (a child logged into a parent's account on their phone) derives the child's
phone to the parent through the user link. Reachable with a legal config. Show user-link phones in the summary as
`phone X (via your HA login)` so the operator can see it, and add an AC.

**M3 (1).** The resolver re-runs every 600 s (`GARAGE_INPUT_RESOLVE_TTL_S`, `const.py:4528`) and `persons()` drops a
person with an empty `gps` (`arrival_approach.py:371-373`). Under "keep only if it has lat/lon **now**", a phone
whose state is `unknown` at boot, or briefly without a fix, drops out of scoring and of the subscription set for up
to 10 minutes and flaps. Make it sticky: once seen with a fix, keep it until it has been absent for
`GARAGE_PHONE_STALE_D`.

**M4 (1, build-prediction).** The pairing hooks do not do what §1.3 "REUSE" implies. `note_manual_open`
(`security_garage_auto.py:2853-2859`) appends only a timestamp and returns on the first person found.
`note_home_edge` (`:2861-2872`) records no door. Both filter by `_scored_persons()` (every resident with GPS), not
by the allowlist. Door learning is a new rewrite of these hooks and should be called BUILD. Also settle:
- "Exactly one **allowlisted** person" lets an unlisted resident's arrival (for example a kid driving door B with a
  listed parent as passenger) vote for the parent. Use exactly one **resident** home edge.
- Home edges come from `person.*` state (`:1170-1171`), which includes the iPad blips (ledger 1122). D1 must not
  assume edges come from its filtered phone set.

**M5 (1).** The snapshot publisher was unresolved in the plan and is confirmed absent: nothing outside
`security_garage_auto.py:1764` reads `GarageAutoController.snapshot()` or `auto_open.snapshot()` (grep of
sensor/switch/binary_sensor/button/security.py). The v5.109.2 README's "live snapshot attributes" claim is false.
The plan offers a conditional. Decide the publisher in the plan and record the README correction.

**M6 (G).** Count of operator actions, from the plan's own data:
- **Madrone:** (1) add 4 people and save. (2) Reopen Security and pick Ziri's and Jaya's iCloud3 phones; D2.2 shows
  the pick only for already-allowlisted persons, so it cannot happen in the first save. (3) Ezinne turns on Audio
  Output on her phone. End state: Oji auto after 2 learned arrivals, Ezinne auto after (3), and Ziri and Jaya
  **ask first on every arrival with no path to auto** short of the Shortcut runbook per phone. So 2-3 actions plus a
  phone action, and 2 of 4 people never reach auto.
- **Wigton:** install the opener and configure the door (out of scope), add Omonele, then wait. In-car can only
  become `on` through a learned car BT, which has never been observed connected, so Omonele asks first indefinitely.
  Chienye, Kelechi and GrandmaJ: `cannot`.

The plan is honest about this, but §0 says "one action". **Fix:** (a) show the iCloud3 pick for residents in the
first save (pick before list), which collapses Madrone to one form visit; (b) state the per-person end state in §0
so the operator approves "asks first" for the kids knowingly, or un-park a kid in-car path (see P1).

**M7 (1).** D2.2 writes `phone_trackers` into the People profile (`person_profiles` option) from the Security step.
The differential-no-op AC must cover the profile dict as well as Security keys, and `merge_profile_save` /
stale-door validation (`config_flow.py:10800-10847`) must not be bypassed. Spell that out.

## LOW

- **L1.** All file:line citations are develop 50237ea82. The build base is the release branch, where lines have
  moved (e.g. `effective_doors` at 1914, the readiness page at 2924, `snapshot` at 2938). Re-anchor them.
- **L2.** The §6 enumeration is complete for `phone_trackers`, `in_car_entities`, `garage_doors`, `car_bluetooth`
  and `CONF_PERSON_IN_CAR_ENTITIES`, but omits these readers: `person_profiles.py:388` (doors validation),
  `config_flow.py:10839-10847` (stale doors), `arrival_approach.py:696` (`arrival_in_car_entities` attribute) and
  `security_garage_auto.py:2322-2323` / `:2924-2926` (`_last_in_car`, readiness). Add them.
- **L3.** The new Security description placeholder needs matching `strings.json` / `translations/en.json` entries.
  Builders forget this.
- **L4.** `GARAGE_IN_CAR_APP_SENSOR_KEYS` includes `bluetooth_connection`. With no `car_bt` it always reads `off`
  (`arrival_approach.py:205-207`), which is fine, but the summary should say "car BT not set" rather than
  "in-car found".

## Invariant checklist
| Inv | Falsifiable | Holds as planned |
|---|---|---|
| INV-O1 explicit wins | yes | yes (watch D2.2 cross-save, M7) |
| INV-O2 registry-bound | yes | LEAK: H2 (learned BT), H3 (iCloud3 join), M2 (shared login) |
| INV-O3 never widens | yes | yes (stale learned door dropped; AC present) |
| INV-O4 no silent no-op | yes | LEAK: H4 (paging window not implementable); Wigton without a door is silent by design (accepted) |
| INV-O5 phones only | yes | LEAK: H1 (Android tablet, spare phone) |

## Silent no-op fallbacks
- The iCloud3 pick defaults to nothing, which is intentional and visible as `asks first: pick phone`. OK.
- Derived in-car disabled → health item. OK.
- Learned BT empty → `in_car` off and asks first forever, with no page. Add it to the health page once the person
  has N arrivals and no in-car `on`. The existing readiness nag (`:2924`) covers it only after 7 days, and only
  when `in_car` is required.

## Parking
- **P1.** The iOS Shortcut `input_boolean` in-car path is left as a runbook. For Ziri, Jaya and any non-CarPlay
  driver it is the only route to auto. The operator likely wants a one-tap "make a Shortcut helper for X" now, or
  at least an explicit decision.
- The recorder door seed and the behavioural iCloud3 ranking are parked reasonably, with triggers.

## Summary statistics
| Sev | Count |
|---|---|
| CRITICAL | 0 |
| HIGH | 5 |
| MEDIUM | 7 |
| LOW | 4 |

Classes: missed prior art (H1, M1), co-occurrence binding (H2), name guessing (H3), primitive-semantics mismatch
(H4), under-split measurement (H5), one-missed-site enumeration #53 (L2), goal drift (M6).

## Re-review (2026-12-21, revised plan, 430 lines)

Re-verified with greps on 7187504be. **Clean document:** yes. One version, no leftover v1 text (no webhook, no
"this plan removes them" carry-over); it cites this review at the top.

| Item | Status | Evidence |
|---|---|---|
| H1 freshest GPS | FIXED | plan §7 D1.2 reuses `_gps_newer_or_equal` (exists, `person_coordinator.py:96`); kill switch rung 1; left-at-home AC |
| H2 car BT | FIXED | §4.2 candidates; auto-bind only with home-absent contrast, else explicit pick |
| H3 iCloud3 join | FIXED (verify at build) | registry `platform: icloud3` → device identifier → `ic3_devicename`; executor read. That icloud3 devices carry an `("icloud3", X)` identifier is asserted, not probed: check it on Madrone before the build |
| H4 paging | FIXED | persisted `setup_paged`, `_page_once` explicitly banned (§11) |
| H5 A2DP | FIXED | not-home rows split by speed (5/50 driving), test 419-421 update listed, training rows counted |
| M1 reuse | FIXED | one helper extracted from `hvac_override.py:880-907`; HA suffix rule cited |
| M2 shared login | FIXED | "via <person>'s HA login" shown |
| M3 flap | FIXED | sticky phones until `GARAGE_PHONE_STALE_D` |
| M4 door pairing | FIXED | BUILD; resident-only (`is_resident`, `security_lock_regime.py:193`); `stale_source_arrival` (exists, `arrival_edges.py:73`) |
| M5 publisher | FIXED | `SecurityArmedStateSensor`, unrecorded attribute, README correction |
| M6 goal | MOSTLY | §0 table: one operator step for every person; the residual is phone-side. See R1 |
| M7 profile writes | FIXED | `merge_profile_save` + AC |

### New: per-person in-car switch (access input)

- **Never sufficient alone:** stated, with an AC (switch on + GPS `far` → no open). It enters only through `in_car`
  under the existing gates. Holds.
- **R1 HIGH (G + build-prediction). The switch is probably unnecessary, and its removal rule breaks it.** Jaya and
  Ziri must install the HA app for "Control switch" to work. Once installed, the app registers
  `iphone-audio-output` (enabled by default; it reads `CarPlay`), which is the in-car signal the plan already
  derives. D1.3 derives app sensors only on **kept** phones, and keeping a phone needs a location fix. With location
  off (allowed in the §0 table), the sensor is ignored and the switch plus two Shortcut automations are needed. With
  location on, the sensor is derived and D2.5 **deletes the switch**, so her CarPlay automations start failing.
  **Fix:** derive in-car sensors from every phone-OS mobile_app device of the person (person tracker or user link),
  regardless of location fix. Then the iCloud3-only kids need only "install the app and log in", and the switch
  becomes an override for users without CarPlay, or is dropped. At minimum, never delete a switch that has been
  turned on.
- **R2 MEDIUM (who can flip).** Any HA user, dashboard, automation, the wall kiosk login, or a voice/HomeKit
  exposure can toggle `switch.<person>_in_car`. There is no check that the person flipped it. Fix: when the
  context `user_id` is set and is not the person's HA user (the extracted helper), ignore an `on` and log it. Set
  `should_expose` off for assistants. Add an AC.
- **R3 MEDIUM (TTL).** `GARAGE_IN_CAR_SWITCH_TTL_S` = 7200 counts from the CarPlay connect. On drives longer than
  2 h the `on` ages to `unknown` before arrival, and the person is asked instead of auto. Either refresh the switch
  (a Shortcut can't do that cheaply) or justify 2 h from drive-length data. Also say what the switch reads as when
  it is off but stale (`off` forever is fine).
- **R4 LOW.** `GARAGE_DOOR_PAIR_WINDOW_S` says "reuse the existing pairing window constant", but none exists: the
  hooks use the inline literals 120 and 30 (`security_garage_auto.py:2857/2870`). Name them (rung 1).

**Verdict: FIX** (plan-only). R1 is required. R2 and R3 are small, so fold them in. Then BUILD.
