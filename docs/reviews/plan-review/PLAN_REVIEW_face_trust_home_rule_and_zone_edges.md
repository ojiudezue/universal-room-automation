# Plan review: PLANNING_face_trust_home_rule_and_zone_edges.md (Tier 2-DB, one adversarial pass + framing G)

Reviewer: ura-reviewer, 2027-01-01. Plan at commit b1e69ae19 (develop). Read-only; no code changed.

**Verdict: FIX-THE-PLAN** (3 HIGH, 7 MEDIUM, 3 LOW). None needs a redesign; all are plan edits.

## Read first

- The plan, completely.
- `docs/Coordinator/PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`: §1 row 127, §7, §8, and §10 ledger entries matching
  face / zone / not_home / census / cancel (#6, #11, #12, #17-#19, #26, #28, #34). **Not read completely** (same gap as
  the author); nothing found contradicts the findings below, and ledger #26 confirms HIGH-1.
- `docs/Coordinator/IDENTITY_FUSION_CAMERAS_MANUAL.md`: §5.5 consumer map (:1072-1130), :205 (L4 five-veto note),
  :660-672 (egress mute). Not read completely.
- Guard tests: `quality/tests/test_layer_l4_veto_miss_path.py` (whole file structure), `_layer_guard_engine.py:132`.
- Code cited per finding. Live: `ssh ha` read of `core.entity_registry` (zone.* entries).

## Findings

### HIGH-1: Reading B duplicates the BLE fusion primitive and buys nothing at sites #1 and #2 (framing G + #63)

Evidence:
- Census site #1: `_get_ble_persons` (`camera_census.py:2996-3013`) already puts every person whose
  PersonCoordinator `location` is a room OR `home` into `ble_persons`, which is unioned with the face names
  (`:6968-6973`). PRESENCE ledger #26 says the same. Reading B's "room fix at >= 0.75" is a subset of that set, so a
  face admitted by B adds nobody. Reading A's `home` is also covered (PC forces `location=home` when person is home,
  `person_coordinator.py:1363-1368`), except in the window where PC data lags or is empty (boot, first tick, 30 s poll).
- Body cancel site #2: `_get_unrecognized_camera_count` already subtracts BLE-ACTIVE residents per area
  (`_ble_home_by_area` `:3326-3366`, Step 3 `:6601-6613`). The plan's §3.2 "builder must confirm" is answered: yes it
  does, so B's gain at #2 is zero too.
- The bar B uses is `CONSUMER_CLASS_MIN_CONFIDENCE["notification"]`, an identity-confidence class (manual §5.5), applied
  to a Bermuda location confidence. Same number, different concept (Bug Class #63).
- Operator: "Don't we have a presence fusion primitive that check phone ble always? ... not duplicating code." Reading B
  is a second copy of that primitive.

Plan change: drop reading B, `FACE_TRUST_ROOM_FIX_COUNTS`, INV-FACE-B, `test_reading_b_*`, mutation anchor 2, and Q1.
Rewrite §3.2 to say: BLE already covers the "home but GPS in a zone" case at #1 (`ble_persons`) and #2 (per-area BLE
cancel), so reading A as the operator worded it is the plan. Also state plainly that after this change the face latch
adds identity at #1 only when PC data lags person.* (boot/first tick); its remaining effect is the face-count input
(path alpha) and drops. That is the operator's rule applied honestly, not a side effect to discover later.

### HIGH-2: Missed security-suppress consumer: perimeter egress mute (enumeration gap)

`perimeter_alert.py:6484-6500` `_crossing_fail_reason` lets a stored crossing with a resident `person_id`, conf >= 0.9,
not synthetic, MUTE perimeter edges on covering cameras (manual :660-672). It has no person-state check; it inherits
whatever site #3 attached. Under reading B at #3 (the plan's recommendation), a Bermuda room fix could suppress a
perimeter alert, which is exactly what §3.2 says security must not rest on. The plan's table lists D10.5 only.

Plan change: add site #4b (egress mute, security suppress class, F3 consumer) to §2.2 and to INV-FACE as clause (e)
"a crossing never mutes a perimeter edge unless person.* trust is home at crossing time". With HIGH-1 applied (A
everywhere) it inherits #3; add `test_egress_mute_zone_person_not_qualifying` as a mutation anchor on #3's veto.

### HIGH-3: security.py:2521 zone-entry branch sanctions ANY door entry for 30 min while armed; belongs in this cycle

`security.py:2520-2528` adds `add_expected_arrival(entity_id, 30)` on `not_home -> <any zone>`.
`SanctionChecker.check_entry` (`security.py:306-308`) returns SANCTIONED if ANY expected arrival exists, regardless of
person or door, before the `ARMED_AWAY` escalation (`:381-385`) can turn INVESTIGATE into ALERT; SANCTIONED maps to a
LOW log action (`:1781`). Repro (legal config): house armed_away for a trip, Oji's GPS goes `not_home -> StatZon2`
(Lagos; routine per audit Q3, 85% of his away time) -> for 30 min a door entry at Madrone is SANCTIONED, no alert.
The plan's non-goal note ("alarm sanction only while armed") understates it: armed-away travel is exactly when
stationary zones fire. This is the operator's "make sure it's not messing up our presence work", so parking it as Q4
changes what is delivered.

Plan change: add D4b. Zone entities are NOT in the entity registry (live: no `zone.*` rows in
`core.entity_registry`), so no platform test exists; do not use the name. Options, pick one in the plan:
(1) delete the branch (simplest; the 10-min `-> home` arrival remains); or (2) keep it only for zones whose state
`latitude`/`longitude` lie within a rung-1 radius of `zone.home` (`SECURITY_APPROACH_ZONE_MAX_KM`, 0 = branch off).
Tests: `test_statzone_abroad_no_expected_arrival`, `test_armed_away_entry_alerts_after_statzone_entry`. Tier stays 2-DB.

### MEDIUM-1: Site #1b is not display-only

`census_would_veto` gates the notification-class "where is X" reply (`person_sighting.py:1084-1087`) and the interior
named placement `_named_by_room` (`:1527-1532`). It is also stamped at emit (`:754`) and read later for
`INTERIOR_ROOM_FACE_FRESH_S`. Plan change: reclassify #1b as notification + placement, list both readers, add one test
each (zone-state person is not named / not placed).

### MEDIUM-2: `canonical_person_slug` is not a registry or face-library map

`camera_census.py:4393-4425`: exact tracked-slug match, else unique first-token match, else PASS-THROUGH of the input.
An unknown label "Bob" returns "bob", not "". Plan change: D2 defines "resolved" as `slug in
census.tracked_person_slugs()` after `canonical_person_slug`; anything else is unresolved (no cancel). Replace the
"registry / face-library map" wording in §0.3 and D2 with the actual rule; note that a face-library label is not an
entity id, so this is the sanctioned resolver, not a name guess.

### MEDIUM-3: Pre-existing double subtraction on the line D2 edits

Face `-1` (`camera_census.py:6547-6550`) and BLE per-area cancel (`:6601-6613`) can both remove the same resident.
Repro: Oji home, BLE ACTIVE kitchen; one guest in the kitchen; kitchen camera count 2, fresh label "Oji" -> raw 1,
ble_here 1 -> contribution 0; the guest is hidden. Reading A keeps this. Plan change: either make D2 skip the face
cancel when the resolved slug is already counted in `ble_by_area[camera.area_id]` (one line, add
`test_body_cancel_not_double_with_ble`), or list it as a non-goal with a card. Do not leave it unmentioned.

### MEDIUM-4: INV-EDGE is already false at presence.py:5699

The presence arrival branch is `new == "home" and old != "home"` (`presence.py:5699`); only `new` is guarded against
unknown/unavailable (`:5696`). So `unknown -> home` dispatches `handle_geofence_event(home)` and an F5 geofence arrival
today. INV-EDGE says unknown never creates an arrival "in these three listeners", and D4 lists only `:5726`. Plan
change: either add `:5699` to D4 as a deliberate behaviour change (name the loss: an arrival after a tracker
unknown-flap is no longer dispatched) or restrict INV-EDGE's arrival clause to garage + security. Say which.

### MEDIUM-5: L4 guard-test oracles flip; plan says "extend"

`test_layer_l4_veto_miss_path.py:155` `test_veto_ambiguous_person_keeps_fail_open` and manual :205 ("zero or several
matches keep today's fail-open answer") become fail-closed for the face sites under INV-FACE (missing fails). Plan
change: list the inverted oracle by name, keep fail-open for `_derive_ble_crossing_trackers` (not a face site), update
manual :205 (five vetoes become four after deleting `is_face_leg_person_vetoed`).

### MEDIUM-6: §2.3 triage incomplete

Re-run grep finds untriaged: `person_profiles.py:147`, `person_coordinator.py:448,456`, `aggregation.py:6496,6578`,
`presence.py:5727`. All look unaffected (room-name maps and URA location-sensor restore skip lists, not person.*
edges), but the plan must list them so reviewers can check the claim.

### MEDIUM-7: F5 face arrival must be named as excluded

`presence.py:5924-5960` `_derive_face_arrival` requires person NOT home (`:5955-5957`) by design (face before phone),
currently off (`FACE_ARRIVAL_INTERIOR_ENABLED` False). A builder applying "face counts only while home" everywhere
would break it. Plan change: add to §8 non-goals with the reason (F5 arrival is the inverse fact), plus
`security_lock_regime._face_arrival_corroborated` (needs a non-face edge; unaffected).

### LOW-1: Boot

`person_state_for_trust` falls back to raw state when PC is absent (`person_coordinator.py:144-165`); person.* is
`unknown` for seconds, so faces drop and `ble_persons` is empty. Bodies count as unidentified briefly; the guest gate
needs minutes plus boot settle (PRESENCE §8). Acceptable. Add `test_boot_unknown_person_no_guest_gate` so the claim is
pinned rather than asserted.

### LOW-2: Wigton

Statement is fine. Add one line to `RUNBOOK_wigton_ura_reenable.md`: check `tracked_persons` slugs resolve to person.*
before re-enable, since a miss now drops faces instead of counting them.

### LOW-3: "decision time" for the egress union

Registration is entry-only (`transit_validator.py:2725-2745`) and lives for the union TTL. State in INV-FACE that the
check is at crossing time and that a later zone state does not evict (or add the eviction; the plan's choice).

## Specific checks requested

- (a) Confirmed: BLE already counts these persons (HIGH-1) and the BLE cancel already subtracts them; reading B would
  not add a double subtraction beyond the existing one (MEDIUM-3), which reading A also keeps.
- (b) It weakens security (HIGH-3) and belongs in the cycle. Zones must be told apart by geometry from state
  attributes or config, not name; the registry has no zone entries.
- (c) Deleting `is_face_leg_person_vetoed` is safe: only refs are `test_layer_l4_veto_miss_path.py:87,120`, the
  comment at `transit_validator.py:2081-2082` (reword), PRESENCE row 127, manual :205. Removing the SITES key drops its
  parametrized cases only.
- (d) Safe for census during boot (LOW-1).
- (e) Wigton statement holds (LOW-2).

## Goal fidelity (framing G)

- Rule A as worded: delivered once reading B is dropped (HIGH-1). As planned, the recommendation (B) changes what is
  delivered and duplicates BLE.
- No duplicate helpers: the A half reuses `person_state_for_trust` / `first_person_home_for_trust`; D4's
  `is_away_reading` sits beside `_UNREAL`/`counted_return` and replaces an inline rule. OK.
- "Keep the new rule on it" (alert softening): D10.5 covered; egress mute missing (HIGH-2).
- iCloud3 "not messing up our presence work": D4 covers the edges; the security zone-entry sanction is the live
  harm and is parked (HIGH-3).

## Must-fix before build

HIGH-1, HIGH-2, HIGH-3, and MEDIUM-1..7 (plan text only). LOWs can be folded in the same edit.
