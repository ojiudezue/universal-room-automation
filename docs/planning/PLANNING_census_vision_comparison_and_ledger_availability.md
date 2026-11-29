# PLANNING: census vision-vs-camera comparison series, and crossing-ledger availability (restart restore + night anchor + visible holders)

Status: plan, amended after two Tier-3 plan reviews (`docs/reviews/code-review/PLANREVIEW_census_vision_ledger_1.md`,
`_2.md`, both FIX-PLAN; all findings resolved, §13) and the prior-art sweep
(`docs/planning/AUDIT_night_anchor_prior_art_sweep_2026_11_29.md`, §5 D2b prior art, §14). Written 2026-11-29. No code changed.
Ship 1 build-ready; Ship 2 needs a re-check of the amended D2a / D2b text before build.
Arc: identity / vision / census (ambitious). Charter `docs/planning/ARC_DRIFT_ANALYSIS_identity_vision_census_2026_11_13.md`
(goals section); arc map `docs/planning/ARC_identity_vision_census_map.md`; ura-arc skill loaded.
Evidence base: `docs/planning/AUDIT_census_vision_count_unknown_ledger_2026_11_29.md` (today).
Cards: CROSSING-LEDGER-RESTART-RESTORE-1 (D2a, Tier 3, `kanban.data.yaml:36908`); CENSUS-DECONFLICTION-LEDGER-1
(anchor doctrine PICK, `kanban.data.yaml:35243`). New cards to mint at plan approval: CENSUS-AWARENESS-SERIES-1 (D1),
CROSSING-LEDGER-NIGHT-ANCHOR-1 (D2b), CROSSING-LEDGER-HOLDERS-VISIBLE-1 (D2c). Adjacency sweep for those three ids:
`grep -n "AWARENESS-SERIES\|NIGHT-ANCHOR\|HOLDERS-VISIBLE" docs/planning/kanban.data.yaml` = 0 hits.

## Operator decisions this plan implements (2026-11-29, verbatim)

> "We'll leave it off the lead but the comparisons are useful. Do 1 and 2. The gates are fine for now. But find another
> reset option other than empty house e.g at night since empty house can be low probability depending."

- `CROSSING_VISION_AWARENESS_VISION_LEADS` stays False (`const.py:7566`). F-LEAD bars a-e and the per-door direction
  bar (`PLANNING_census_deconfliction.md` §3.2, §3.4) are unchanged.
- "1" = the durable comparison series (audit §3.4 Option A) -> D1. "2" = ledger availability (audit §5 items 1-2) -> D2a
  restore, D2b night anchor, D2c visible holders.
- Charter goals served: "Vision is to assist census accuracy" and "guests should be both vision and frigate/protect
  person counts with deconfliction. Until we trust vision". D1 produces the evidence that trust is earned on; D2 makes the
  ledger available often enough to produce that evidence at all (bar e needs known >= 90 %; measured 0 % since 11-20).
- Hard constraint "I need away to be fast acting": nothing here reaches a house-state reader (INV-TRUST-IDENTICAL, §2).

## 0. Institutional context verified

### 0.1 Docs read

| Doc | Read | Relevance |
|---|---|---|
| `AUDIT_census_vision_count_unknown_ledger_2026_11_29.md` | full | evidence base: ledger unknown since 11-20 20:27, 0 anchors in 9 days, F-LEAD off explains `camera` provenance, Option A/B/C history |
| `PLANNING_census_deconfliction.md` | full | two-view contract, F-LEAD ladder, bars a-e, INV-P2-AWAY-LATENCY / INV-P2-AWARE-NO-TRUST / INV-P2-AWARE-DECONFLICT, reader table §3.5 |
| `PLANNING_crossing_vision.md` | P2-D2 / P2-D3 sections via grep + the ledger docstring it specifies | ledger producer owner (P2), INV-P2-DISCHARGE / INV-P2-ONCE |
| `AUDIT_crossing_ledger_restart_known_time_2026_11_17.md` | full | restore safety numbers: blind gap 380-491 s, door activity in 4/26 gaps, N >= 600 s, known-time 11 % -> 28 % calibrated |
| `AUDIT_crossing_ledger_reason_unknown_2026_11_17.md` | full | `reason=unknown` is by design; the RAM-only state |
| `PLANNING_vision_interior_sightings.md` §1b.0 (lines 76-111) | section | the parked option (a) restore design D2a reuses; its marginal-benefit note |
| `docs/Coordinator/IDENTITY_FUSION_CAMERAS_MANUAL.md` | §4.2a (lines 376-400) and the ledger block (481-515), corrections via grep | awareness view, ledger anchor rules, diagnostics location; not read cover to cover |
| `docs/Coordinator/PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` | §7 (house state, guest latch, night yield), §8 (restart), §9, §10 corrections ledger grep for census/sleep/guest | the night-yield fact that makes a sleep-only night anchor unsafe (below); not read cover to cover |
| `docs/architecture/SENSOR_FLEET_CLASSES.md` | full | ZV = motion-class (drops a still person): a guest in a ZV-only room reads empty at night (D2b residual R2) |
| `.claude/skills/ura-arc/SKILL.md` | full | charter-first, framing G, no silent deferral, seam check |

Honesty note on the mandatory reads: the two STATE_OF_PLAY docs were read for the sections above plus a grep of their
corrections ledgers for census / ledger / anchor / sleep / guest; no ledger entry contradicts this plan. Reviewers should
confirm the full read before approval (CLAUDE.md 5a/5c).

Contradiction found and reported (code wins): the presence doc §7 says the GUEST hold yields at sleep start and the house
goes HOME_NIGHT -> SLEEP while the stay latch stays on. The recorder confirms it, and it matters here:
`binary_sensor.ura_presence_coordinator_guest_mode` turns `off` at ~22:05 every guest night (11-25, 11-26, 11-27, 11-28)
while `binary_sensor.ura_presence_coordinator_visitors_present` stays `on`. So "house in SLEEP" and "guest_mode off" do
NOT mean "no guest". Not a doc error, a trap for D2b; recorded in §5 D2b.

### 0.2 Prior art: REUSE or BUILD per piece

| Piece | Verdict | Where |
|---|---|---|
| Comparison series storage | REUSE table `memory_episodes` (`database.py:2001-2016`) via `log_memory_episode` (`database.py:10700`), which goes through the single serialized writer (`_db`, `database.py:581`; queue put `:700`). No schema change | |
| New episode type `census_awareness_series` | NEW constant (grep `census_awareness` / `CENSUS_AWARENESS` in `const.py` = 0 hits); registered in `MEMORY_EPISODE_TYPES` (`const.py:7075`) and `MEMORY_WRITER_BACKED_EPISODE_TYPES` | |
| Zero-fire trip-wire for D1 | REUSE the memory writer-health check (`database.py:~11600-11660`) by registering the type in `MEMORY_WRITER_BACKED_EPISODE_TYPES` (`const.py:7168`); NOT switch-gated (D1 writes whatever the crossing switch; review R1-L2) | |
| Values to persist | REUSE `_compute_awareness` (`camera_census.py:6955-7002`): `guest_cam`, `guest_vis`, `healthy`, `status`, `ledger_state`, `aw.aware_agreement`, `aw.count_provenance`, `identified_count`, `total` are all locals there | |
| Camera side of the comparison | REUSE `census_snapshots` (`database.py:1065`; ~1,100 rows/day) for joins | |
| Per-crossing vision counts | REUSE `crossing_vision_shadow` episodes (`const.py:3712`) | |
| Ledger persistence (D2a) | NEW writer, but REUSE the house-state restore pattern: HA `Store`, version 1, max staleness + heartbeat with the `HEARTBEAT <= MAX_STALE / 3` rule (`domain_coordinators/house_state.py:35-43`, `:372`) | |
| Ledger snapshot shape | REUSE `CrossingLedger.snapshot()` fields (`crossing_ledger.py:298-314`) plus `L_raw`, `_R_prev` | |
| Restore door guard entities | REUSE `EgressDirectionTracker.door_entry_entities()` (`transit_validator.py:1431`, class `:1202`, owner `hass.data[DOMAIN]["egress_tracker"]` `__init__.py:3475`) for cameras; contacts `CONF_SECURITY_ENTRY_SENSORS` (`const.py:4267`) + egress-room `CONF_DOOR_SENSORS` (`const.py:1113`); garage `CONF_SECURITY_GARAGE_ENTITIES` (`const.py:4266`, covers included). See D2a step 4 | |
| Restore recorder read | REUSE the HA recorder history API (`recorder.history.state_changes_during_period` through `get_instance(hass).async_add_executor_job`). Builder verifies the signature against the installed HA version before use (no fabrication) | |
| Boot rehydrate pattern (bounded, cancelled by teardown, paged on failure) | REUSE `_rehydrate_cap` (`crossing_vision.py:1616-1662`) | |
| Night anchor: held/edge attribution to rooms | REUSE the substrate map `_entity_to_room_kind` behind `tier1_entity_ids()` (`domain_coordinators/occupancy_substrate.py:1025-1029`, built from config entries in `_discover_entity_map` `:189`). Needs one NEW read-only getter `room_for_entity(eid)` on the substrate (no equivalent: grep `def room_for_entity` = 0 hits) | |
| Night anchor: where residents are | REUSE `PersonCoordinator.persons_in_room(room, active_only=True)` (`person_coordinator.py:2508`) and own rooms `person_profiles.room_owners` (`person_profiles.py:114`). See D2b inputs table | |
| Night anchor: residents home | REUSE `PresenceCoordinator.get_residents_home` (`presence.py:5518`) and the resident roster it counts against; `R` is already `max(residents_home_count, identified_count)` (`camera_census.py` `_resident_term`) | |
| Night anchor: guest signals | REUSE `visitors_present` (`presence.py:7140-7157`, `_visitors_present`) and the stay latch `_guest_stay_active` (`presence.py:7042`); NOT `guest_mode` (it yields at night, §0.1) | |
| Night anchor: house state | REUSE `PresenceCoordinator.house_state` (`presence.py:2165`) | |
| Night anchor: the anchor itself | REUSE `_anchor()` (`crossing_ledger.py:515-539`); only the predicate is new. Add `anchor_kind` to `LedgerEvent` | |
| Visible holders (D2c) | REUSE `held_last()` (`crossing_ledger.py:295`), `_holders_text()` (`crossing_vision.py:~1975`), `snapshot()`; surface on the existing `sensor.ura_census_people_around` (`_CensusAwarenessSensor`, `sensor.py:~4275-4350`) as unrecorded attributes. The full `crossing_ledger` attribute already exists on `sensor.ura_security_coordinator_outside_open_tracks_diagnostic` (`sensor.py:4651`, unrecorded `:4736`) but that entity is disabled by default and the audit could not read it | |
| Bedroom set for the guest estimate | REUSE `CONF_ROOM_TYPE` (`const.py:457`) with `ROOM_TYPE_BEDROOM` (`const.py:583`); per-room occupancy = the room coordinator's URA occupancy (`binary_sensor.<room>_occupied`, resolved through the registry, not by slug). Not the guest-room flag | |
| Guest-room flag (not used by the estimate) | REUSE `CONF_ROOM_IS_GUEST_ROOM` (`const.py:463`, read by `_discover_guest_rooms` `presence.py:6398`). Live: only Guest Bedroom 1 and Guest Bedroom 2 are flagged (`.storage/core.config_entries`, read 2026-11-29) | |

Greps run (2026-11-29, develop @ 416ea0d9d): `census_awareness|CENSUS_AWARENESS` in const.py (0); `def room_for_entity|def tier1_map`
(0); `CROSSING_VISION_LEDGER_[A-Z_]+ *[:=]` in const.py (9 knobs at 3877-3927, none for restore / night / persist);
`NIGHT_ANCHOR|LEDGER_RESTORE|LEDGER_PERSIST` across the package (0); `Store(` in crossing_vision.py (0: the ledger has no
persistence today); `memory_episodes` delete/prune in database.py (none found: rows kept since 2026-08-02, 24,320 rows).

### 0.3 Seam / merge check (ura-arc rule 6)

- CENSUS-DECONFLICTION-LEDGER-1 PICK (A: empty anchor ignores held inputs; B: keep). D2b leaves the empty anchor's held
  rule unchanged and adds a second anchor kind. This is the operator's "another reset option"; the PICK closes as B plus
  D2b (operator default, §10 Q3).
- VISION-INTERIOR-SIGHTINGS-1 ship F is gated on F-K (known share >= 25 %). D2a/D2b are its levers; ship F is not changed.
- `PLANNING_vision_interior_sightings.md` §1b.0 option (a) is the D2a design; that plan's "(a) parked" row is updated to
  point here when this plan is approved (one clean doc per scope: the design lives here, not in both).
- Bar a (drift) counts independent EMPTY anchors only; night anchors are reported beside it, not inside it (§5 D2b). Bars
  unchanged per the operator.

### 0.4 Config-first

No setting fixes this. `CROSSING_VISION_LEDGER_ANCHOR_NEEDS_NO_HOLD` is a rung-1 module constant, and turning it False
would anchor away still guests (rejected by the operator's dead-sensor rule). Restart discipline (option (c)) is a process
lever, not a fix: the current run has been up since 11-27 11:46 and still produced no anchor (audit §5 item 5). One
config action does help D2b and is an operator decision (Q2): flag the downstairs and upstairs guest rooms with
`room_is_guest_room` if they are guest rooms.

## 1. F1-F5 per deliverable

| Deliverable | Produces | Consumes | Consumer class of every reader |
|---|---|---|---|
| D1 series | a record of F2-A vs F2-T (no new fact) | F2 (both views), F3 via `guest_vis` | display / analysis only (offline queries, the bar scorer) |
| D2a restore | nothing new: restores the ledger's F3-derived `L` | F3 terms (prior), F1 (`R`) | ledger -> F2-A only (display class today) |
| D2b night anchor | a ledger reset (F2-A input) | F1 (residents home + room location), house state, guest signals, Tier-1 room inputs | F2-A only (display class today) |
| D2c holders | diagnostics | ledger internals | display |

Names: none of these name a person or write any identity value (INV-P2-IDENTITY holds; the night anchor reads resident
locations, it writes none).

## 2. Falsifiable invariants

Three invariants, one name each (reviewer D falsifies exactly these): INV-TRUST-IDENTICAL, INV-RESTORE-NO-INVENT,
INV-NIGHT-ANCHOR-VALUE. Plus INV-EMPTY-ANCHOR-UNCHANGED, which protects the existing bar-a path from the new kind.

**INV-TRUST-IDENTICAL.** For any ledger state, any restore outcome, any night-anchor firing, any D1 write outcome
(success, failure, throttled) and any D2c accessor read: the trust view (`identified_count`, `identified_persons`,
`unidentified_count`, `total_persons`), the `SIGNAL_CENSUS_UPDATED` payload, every `census_snapshots` row, every
house-state / AWAY input (`presence.py` `_handle_census_update` and the boot seed) and `aware_guests` / `aware_total`
equal develop. `aware_guests == guest_cam` stays true because `CROSSING_VISION_AWARENESS_VISION_LEADS` is False
(`census_deconflict.py`, `const.py:7566`; consumer classes `{display}` `const.py:7522`). Only `aware_agreement`,
`count_provenance`, `vision_status`, `ledger_state` may change. Break it by: a restored or night-anchored `L` reaching a
trust field or `aware_guests`; a D1 exception reaching the census evaluation; any await added inside
`_apply_enhanced_house_census`. Tests: REUSE `test_census_existing_fields_golden_all_classes`,
`test_away_tick_identical_with_vision_payload`, `test_awareness_equals_trust_until_lead`, each re-run with a known
ledger produced by a restore and by a night anchor; NEW `test_series_write_failure_does_not_touch_census`.

**INV-EMPTY-ANCHOR-UNCHANGED.** For any sequence that contains night anchors, the empty anchor's decisions (fire times,
`L = R`, `independent`, `residue`), its window `_t_start`, the bar-a residue list (`_anchor_residues`,
`crossing_vision.py:2064`), the anchor-zero trip-wire (`crossing_ledger.py:605-618`, page "no empty-house anchor") and
the holder tally behind that page (`crossing_vision.py:2061-2063`) equal a replay of the same sequence with night
anchors removed. Break it by any night anchor that resets `_t_start`, clears `_changed_since_anchor`, appends a residue,
re-arms the anchor-zero latch, or clears `_holder_counts`. Test: `test_empty_anchor_unchanged_with_night_anchors`
(differential replay), plus one mutation per site.

**INV-RESTORE-NO-INVENT (D2a).** After a restart the ledger is `known` before its next live anchor only if ALL hold at
the restore decision (`decision_ts`, defined in D2a step 3):
1. the snapshot parsed, schema version current, `state == known`, `0 <= L <= RESTORE_L_MAX`,
   `last_anchor_ts <= saved_at <= decision_ts`, `decision_ts - last_anchor_ts <= RESTORE_MAX_ANCHOR_AGE_S`;
2. the snapshot was quiescent (no open arrival credit, no pending departure reconcile, no open vision request);
3. `decision_ts - saved_at <= RESTORE_MAX_GAP_S`;
4. the door-guard set is non-empty, every guard entity is recorded by the recorder's entity filter, and the recorder
   (after `async_block_till_done`) shows no state change on any guard entity in
   `[saved_at - RESTORE_DOOR_PAD_S, decision_ts + RESTORE_DOOR_PAD_S]`;
5. no residency arrival or departure edge in `[saved_at, decision_ts]` (recorder `person.*` history);
6. no ledger term of either direction, no residency event, and no switch-off / kill / cap-0 seen by the wiring since
   boot, and the ledger is still `restore_pending` after the recorder await;
7. the recorder read completed inside `RESTORE_TIMEOUT_S`.
Otherwise `unknown` with `unknown_reason = "restore_rejected:<first failing check>"` and one row. Break it with: a
restore that reads `known` after a door or garage change in the gap, with an empty or unrecorded guard set, after a
resident left during the gap, after an open credit, after a recorder timeout, after a term or switch-off during the
restore window, or decided before the egress tracker and census were running.

**INV-NIGHT-ANCHOR-VALUE (D2b).** The night anchor resets WITH guests present. Value `L = R + G`, with
`G = sum over guest-candidate bedrooms of min(CROSSING_VISION_LEDGER_NIGHT_GUESTS_PER_ROOM, CROSSING_VISION_LEDGER_NIGHT_GUESTS_ROOM_CAP)`.
A guest-candidate bedroom is a room with `room_type = bedroom` (room config) that is no resident's own room
(`person_profiles.room_owners`, `person_profiles.py:114`) AND has no ACTIVE, phone-trusted resident in it
(`persons_in_room(room, active_only=True)`, `person_coordinator.py:2508`), AND is guest-occupied tonight: its room
`STATE_OCCUPIED` (`OccupiedBinarySensor`, `binary_sensor.py:264`/`:424`) is on at the sample, OR it had an occupied
rising edge since the current night-set episode began in this process (the motion latch, D2b). The single signal is room
occupancy; raw Tier-1 levels are not read for the estimate. The anchor fires only when, continuously for `NIGHT_ANCHOR_SUSTAIN_S`:
house state in `NIGHT_ANCHOR_HOUSE_STATES`; the latch has observed the whole current episode in this process; every
rostered resident home AND has a non-empty own-room profile; fresh camera bodies == 0; fleet not dark; no entry or exit
term AND no open vision request AND no egress crossing within `reconcile_delay_s`; no dead or stream-dead Tier-1 input
in any bedroom; no held or edging Tier-1 input outside bedrooms in a room with no ACTIVE located resident. Falsify it
with any reachable state where a `kind=anchor, anchor_kind=night` row is written and a conjunct is false, or
`l_after != R + G` from the same sample.

**Accepted wrong-anchor cases (named; reachable and legal).**
- R1 shared room: a guest sleeping in a resident's own room or a room with an active resident is not counted (operator
  2026-11-29: accepted, awareness-only).
- R2 unsensed: a guest in a bedroom with no Tier-1 input, or sleeping outside any bedroom (sofa), is not counted.
- R3 2+ guests in one room: counted as 1 (the default); the cap (2) bounds any later raise.
- R4 phantom occupancy in an empty non-resident bedroom: fan / MS600 phantom (presence doc §6 item 3), BLE chain hold or
  absence grace from a resident's bleed (§4.6), camera override, or `switch.<room>_override_occupied`. Mitigation built:
  a room whose occupancy this tick comes only from BLE or an override does not count (reads the room's existing
  occupancy-source attribute; builder anchors file:line). Fan / radar phantom remains.
- R6 a motion-class-only guest who lay still from before the night episode began (no pulse after entry) is not counted.
- R7 with `GUEST_NIGHT_STAY_RULE_ENABLED` False, GUEST holds all night (presence doc §7), the house never enters SLEEP on
  guest nights and the night anchor never fires there.
- R8 wall-clock step at boot (NTP) can make `saved_at > decision_ts` and reject a valid snapshot: fails safe.
Effect of all: awareness view only; the trust view is untouched (INV-TRUST-IDENTICAL).

## 3. Producer and consumer checks

| Value | Producer (how made, health) | Consumers (file:line, class) |
|---|---|---|
| `L` / ledger state | `CrossingLedger` (`crossing_ledger.py`), RAM, anchor-only path to `known`. Health: dead since 11-20 (0 anchors, 262 `applied=false` terms) | `census_tick` -> `guest_vis` -> `deconflict_house` (`camera_census.py:6984-6992`) -> awareness entities (display); `vision_status` / `ledger_state` attrs (display); trip-wires `crossing_ledger_stuck` / `_anchor_zero` (`crossing_vision.py:~2110-2157`) |
| `guest_vis` | `max(0, L - R)` (`crossing_ledger.py:283-286`); None while unknown | same tick only; never persisted (audit §3.2) -> D1 persists it |
| `guest_cam` | trust post-hold `unidentified_count` | trust readers (house_state class) unchanged; D1 records it |
| `R` | `max(get_residents_home_count(), identified_count)`; health: residency producer live (person_arrival/departure rows) | ledger floor/anchor; D2b reads residents-home separately (all rostered home) |
| `visitors_present` | `_update_visitors_present` (`presence.py:7140`) | Path A guest gate (house_state class); D2b gate (read-only) |
| holders | `_held_inputs` (`crossing_vision.py:1889-1973`) | anchor predicate; anchor-zero page text; D2c display |

Fire checks (measured 2026-11-29): ledger anchors 0 since 2026-11-20T00:10Z; `crossing_vision_shadow` 235 `ok` in 8 days
(the vision producer works); census on-change rate of `(identified_count, unidentified_count)` in `census_snapshots`
11-17..11-29: 4-94 changes/day, peaks 187 (11-26) and 307 (11-27). Forward trace: `L` reaches only display today; the
first action it will reach is F-LEAD (operator checkpoint), then notification. Policy stays in the consumer: D2b does
not relax the empty anchor (its consumer, bar a, keeps the strict truth-0 anchor).

## 4. Measurement: candidate night anchors against the recorder (measure-before-build)

Probe: `/private/tmp/claude-501/-Users-okosisi-Code-universal-room-automation/b0f1b104-7b3f-48a2-939a-2880b7315b1b/scratchpad/na.py`
(read-only, `ssh ha "python3 -" < na.py`). Window: the recorder only holds 2026-11-22 04:12 -> 11-29 (7-day purge), so
11-17..11-21 cannot be measured (house state / person / held inputs are recorder-only). 7 nights. Bodies from
`census_snapshots` (house, frigate + unifi, ~80 s), sustained >= 900 s, gap > 300 s resets. Held / edge attribution is NOT
modelled (D0 does that); the guest-room column groups the probe's Tier-1 list by room for a coarse signal only (probe
use; the build uses registry/config, never names).

| Candidate | Nights with >= 1 fire (of 7) | Runs | Fired with a guest signal on | Verdict |
|---|---|---|---|---|
| N0 house SLEEP + bodies 0 | 7 (incl. a partial 11-21) | 13 | 4 nights `visitors_present` on (11-25, -26, -27, -28) | unsafe |
| N1 N0 + all 4 residents `home` | 5 (11-23..11-27) | 11 | 3 of 5 nights (11-25, -26, -27): `visitors_present` on all night, downstairs guest room and GB2 sensors held; Thanksgiving-week overnight guests would have been anchored away | unsafe: ~60 % of firing nights wrong by every guest signal |
| N2 N1 + `visitors_present` off (+ stay latch off) | 2 (11-23, 11-24) | 5 | 0 | first recommendation; SUPERSEDED by the operator 2026-11-29 (reset must work with guests present): see §4.1 |
| N2 + every guest-room sensor quiet | 1 (11-23) | 2 | 0 | too strict as a hard gate on name-grouped rooms; replaced by the attribution rule |

On the N2 nights the identified count was 4 (all residents) and `guest_mode` / `visitors_present` were off; on 11-24 one
GB2 Matter occupancy input was held (history of stuck holds; unverified). Correctness cannot be graded beyond "agrees with
every guest signal" (no labelled overnight-guest truth): 2 of 2 nights agree, 0 contradict. With attribution modelled,
D0 must confirm N2 still fires on most guest-free nights (resident bedroom radars and bed sensors are attributed to the
resident sleeping there; bathroom PIR edges are attributed when a resident is located there; unattributed edges block).

### 4.1 Re-measure under the amended rule (`L = R + G`, 2026-11-29)

Probe: `.../scratchpad/nc.py` (same directory as `na.py`). Rule as §2 INV-NIGHT-ANCHOR-VALUE, approximated: house SLEEP,
all 4 residents `home`, camera bodies 0, sustained 900 s and 1800 s; first fire per night; guest-candidate bedrooms =
the `room_type = bedroom` rooms from live config (Master, Jaya, Ziri, Guest Bedroom 1, Guest Bedroom 2) minus the three
residents' own bedrooms (residents assumed in their own rooms: the recorder has no per-resident room for every
resident, so attribution is approximated; D0 does it properly); a candidate is guest-occupied if its URA occupancy
(`binary_sensor.guest_bedroom_1_occupied`; GB2 via `binary_sensor.upstairs_guest_bedroom_occupied`, which the entity registry assigns to the "Guest Bedroom 2"
room entry as its `_occupied` entity: the same room-occupancy producer as GB1; re-measured after plan review: GB2 0-1 %
occupied 22:00-07:00 every night, `G_GB2 = 0` at every fire) is `on` at the fire or had an `on` since sleep start. Night = the evening's date.

Labelled fixture (operator + recorder, 2026-11-29): Ojini, a guest, in Guest Bedroom 1 since before Thanksgiving. GB1
occupancy held 100/100/82/95/97 % of 22:00-07:00 on nights 11-24..11-28, 0 % on 11-22 and 11-23; its mmWave
(`binary_sensor.guest_bedroom_1_sensor_presence`) 93/71/61/86/85 %. Expected G: 0 on 11-22, 11-23; 1 on 11-24..11-28.

| Night | Fires (900 s / 1800 s) | G (GB1, GB2) | Anchor value | Camera guest count at fire | Fixture G | Match |
|---|---|---|---|---|---|---|
| 11-22 | no (window starts 11-22 04:12; no qualifying night) | | | | 0 | n/a |
| 11-23 | 23:48 / 00:48 | 0, 0 | 4 | 0 | 0 | yes |
| 11-24 | 00:58 / 01:13 | 1, 0 | 5 | 0 | 1 | yes |
| 11-25 | 01:15 / 01:52 | 1, 0 | 5 | 0 | 1 | yes |
| 11-26 | 02:25 / 02:40 | 1, 0 | 5 | 0 | 1 | yes |
| 11-27 | 23:31 / 00:42 | 1, 0 | 5 | 0 | 1 | yes |
| 11-28 | no: identified 2, not all residents home | | | | 1 | n/a (correctly not fired) |

Result: fires on 5 of 7 nights at either sustain; anchor value matches the fixture on 5 of 5 fired nights. The camera
guest count was 0 at every fire (cameras do not see bedrooms), so on 4 nights the camera side under-reads by the one
guest the anchor counts: exactly the disagreement D1 is meant to record. `visitors_present` was on for 3 of the 4
guest nights and off on 11-24 while GB1 was occupied, which shows why it is an input, not a gate. GB2 contributed 0 on
every night (no false guest from its stuck-hold history in this window). Limits: n = 7 nights, one guest, one room;
resident attribution assumed; nights with 2+ guests in a room or a guest in an unsensed room are not in the data.

Comparison: the empty anchor fired 0 times in the same 7 nights and 9 days. N2 at ~2 fires / guest-heavy week is the
first reset that does not need an empty house. Every night anchor also heals the restarts of the previous day, which
shrinks D2a's margin (§8).

## 5. Deliverables

Sequence: Ship 1 = D0 + D1 + D2c (Tier 2, additive, observational). Ship 2 = D2b then D2a (Tier 3). D1 ships first so
D2's effect on known share is measured by D1 rows, not by a new probe.

### D0: read-only probe (gate for D2b and D2a defaults)

Script committed under `scripts/probes/ledger_night_anchor_probe.py`, run over the latest 7 recorder days:
(i) the §2 night anchor (`L = R + G`) with real attribution: substrate room map and `room_type` from
`core.config_entries`, per-resident room location from the recorder (person coordinator location entities, resolved
through the registry): fire nights, `G` per bedroom, anchor value, camera guest count, and the blocker per rejected
night; (ii) dead / stream-dead bedroom inputs during the windows (they block by rule); (iii) for every restart in the
window, gap `first post-boot census snapshot - last snapshot` and door-guard changes in it (re-run of the 11-17 method).
**Acceptance fixture (labelled, operator 2026-11-29):** Guest Bedroom 1 holds a guest (Ojini) on nights 11-24..11-28 and
is empty on 11-22 and 11-23; the probe's `G` for GB1 must be 1 and 0 respectively on every night the anchor fires, and GB2
must be 0 (no labelled guest). Committed as `quality/tests/fixtures/night_anchor_gb1_2026_11_22_29.json` (recorder
extract of the bedroom occupancy, motion, residents and census rows) and replayed by
`test_night_anchor_value_matches_gb1_fixture`. Go/no-go: fires on >= 3 of 7 nights AND matches the fixture on every
fired night; otherwise report and stop D2b (park with trigger "a 7-night window where the rule matches labelled truth").
Pre-build result (approximate attribution, §4.1): 5 of 7 nights, 5 of 5 match.
- **Verify:** audit `docs/planning/AUDIT_ledger_night_anchor_probe_<date>.md` with the three tables.
- **Live:** none.

### D1: durable vision-vs-camera comparison series (CENSUS-AWARENESS-SERIES-1)

Values: `guest_cam`, `guest_vis_raw` (the `_ledger_tick` return BEFORE the `healthy` gate, `camera_census.py:6976`),
`healthy`, `ledger_state`, `aware_agreement`, `count_provenance`, `identified_count`, `total` are locals in
`_compute_awareness` (`camera_census.py:6956-7002`). `L`, the ledger's stored `R`, `unknown_reason`, `last_anchor`,
`anchor_kind`, and the bar-e known-share kind are NOT locals; they come from ONE new never-raising accessor
`CrossingVisionShadow.ledger_diagnostics()` (returns a dict copy, `{}` on any error), which ships in Ship 1 and is
shared with D2c.

Placement (isolated from the census tick): `_compute_awareness` builds its return dict exactly as today. AFTER that,
in a separate `try/except Exception` that logs at DEBUG and returns, the census calls `_series_note(tuple)`: a sync
method that compares against the last written tuple and the throttle, and when a write is due, captures the tuple into
locals and spawns the write. Owner: `PersonCensus` keeps a task set `_series_tasks` (add on spawn,
`add_done_callback(discard)`), cancelled and gathered in PersonCensus teardown; at most one in flight (a due write while
one is in flight replaces the pending tuple, written next). No await in the census path; a D1 failure cannot change
the awareness fields because it runs after they are built.

Write rule: write one `memory_episodes` row of type `census_awareness_series` (`node_id="census:house"`,
`window_dedup=False`) when the tuple differs from the last written one AND `CENSUS_AWARENESS_SERIES_MIN_INTERVAL_S`
passed, or when `CENSUS_AWARENESS_SERIES_HEARTBEAT_S` passed with no write. A change suppressed by the throttle is
written at the next evaluation after the interval (the latest tuple: the suppression's discharge). Ledger-state
transitions always write (bypass the throttle) and carry the holder set. Rows during the presence boot settle carry
`in_boot_window: true` (the transient `guest_vis = L - R` while BLE settles is tagged, not mixed in).

Gating: written while `CENSUS_AWARENESS_SERIES_ENABLED` and the enhanced census are on, whatever the crossing switch
(rows with `vision_status=switch_off` are valid series rows). Writer health: register the type in
`MEMORY_EPISODE_TYPES` (`const.py:7075`) and `MEMORY_WRITER_BACKED_EPISODE_TYPES` (`const.py:7168`); NOT in
`MEMORY_WRITER_HEALTH_SWITCH_GATED_TYPES` (keyed to the crossing switch, wrong gate). The hourly heartbeat guarantees
rows in any window, so the zero-fire check is meaningful.

Retention: NEW `CENSUS_AWARENESS_SERIES_RETENTION_DAYS` (rung 1, 400 days: one year of "vision vs sensors" plus margin),
pruned in the existing nightly DB maintenance path by one batched `DELETE ... WHERE episode_type = ? AND started_at <
?` through the write queue (builder anchors the nightly hook, e.g. the incremental-vacuum maintenance of v5.5.7).
Expected rate 30-350 rows/day (measured census pair changes 4-307/day), ceiling 1,464/day.

Queryable: commit `scripts/probes/census_vision_vs_camera.py` (read-only): share of time per `aware_agreement` case
while `ledger_state = known`, split by `anchor_kind`; distribution of `guest_vis_raw - guest_cam`; join to
`census_snapshots` and `crossing_vision_shadow` by time.

- **Verify:** a row on a tuple change; none on an unchanged tuple inside the heartbeat; a burst of 10 changes in 60 s
  writes 1 row now and 1 at the next eval after the interval holding the last tuple; a ledger-state transition writes
  inside the throttle.
- **Verify (discriminating):** while the ledger is unknown rows read `ledger_state=unknown`, `guest_vis_raw=null` and a
  reason. A broken accessor reads `L=null` while `ledger_state=known` (the sentinel); a dead writer shows no rows and the
  writer-health page fires.
- **Test:** `test_series_writes_on_change_only`, `test_series_throttle_discharges_latest_tuple`,
  `test_series_state_transition_bypasses_throttle`, `test_series_write_failure_does_not_touch_census`,
  `test_series_accessor_exception_does_not_touch_census`, `test_series_task_cancelled_on_teardown`,
  `test_series_type_registered_writer_backed`, `test_series_retention_prunes_only_its_type`, plus the
  INV-TRUST-IDENTICAL goldens.
- **Live:** within 1 h of restart, >= 1 `census_awareness_series` row with non-null `guest_cam`, `identified_count`,
  `total` and the current `ledger_state`; 24-1,464 rows over the first 24 h.

### D2a: ledger survives restart (CROSSING-LEDGER-RESTART-RESTORE-1)

Design = `PLANNING_vision_interior_sightings.md` §1b.0 option (a), simplified, and the revival of
`PLANNING_crossing_vision.md:299` "No replay (parked; revival: median anchor gap > 24 h)": that trigger has fired (0
anchors in 9 days); this deliverable is its revival.

1. **Persist** (NEW `Store`, key `universal_room_automation.crossing_ledger`, version 1). HA stop does NOT unload config
   entries (`ConfigEntries._async_shutdown` only cancels setup retries), so `async_teardown` does not run on a restart.
   The snapshot reaches disk through `Store.async_delay_save(self._snapshot_payload, PERSIST_DELAY_S)`, where
   `_snapshot_payload` is a CALLABLE that builds the snapshot when called (Store flushes any pending delay-save at
   `EVENT_HOMEASSISTANT_FINAL_WRITE` and calls it then). While the ledger is known there is ALWAYS one outstanding
   delay-save (re-armed after each write), so FINAL_WRITE writes a snapshot taken at shutdown. A heartbeat re-arm every
   `PERSIST_HEARTBEAT_S` covers an unclean stop. Pattern REUSE: `person_coordinator.py:612`. Declared under `RESTART-SAFETY-DOCTRINE-1` (`kanban.data.yaml:14146`), the house-wide persistence standard (owner, fields, max staleness, heartbeat stated on the card). Fields: `L`, `L_raw`,
   `state`, `last_anchor_ts`, `anchor_kind`, `_R_prev`, `residue_last`, `_changed_since_anchor` (so a restore does not
   mint an extra independent anchor), `quiescent`, `saved_at` (stamped inside the callable). Credits, exits, pending
   reconciles are NOT persisted; a non-quiescent snapshot is never restored.
2. **Reload**: on entry reload the old instance cancels its pending delay-save and `await store.async_save(...)` in
   `async_teardown` BEFORE the new instance loads (`async_setup_crossing_vision` tears down then constructs,
   `crossing_vision.py:2436-2455`). Test `test_reload_saves_before_new_instance_loads`.
3. **Decision point (`decision_ts`)**: the ledger boots `unknown` with reason `restore_pending`. The restore is decided
   only after BOTH (a) the first `census_tick` arrived (so `_R` and bodies exist) and (b) the egress tracker
   (`hass.data[DOMAIN]["egress_tracker"]`, set at `__init__.py:3475`) exists and reports its door entities subscribed.
   Crossing vision is set up before them (`__init__.py:3602`), so the decision waits on these two events, bounded by
   `RESTORE_MAX_WAIT_S`; timeout = reject (`restore_rejected:boot_not_ready`). `RESTORE_TIMEOUT_S` bounds only the
   recorder read. The gap is `decision_ts - saved_at`.
4. **Door guard** (load-bearing): the union of (i) the egress tracker's egress and neighbour camera entities
   (`EgressDirectionTracker.door_entry_entities()`, `transit_validator.py:1431`, class `:1202`); a camera person-state
   change counts as door activity; (ii) the exterior door contacts from `CONF_SECURITY_ENTRY_SENSORS` (`const.py:4267`)
   and every `door_type = egress` room's `CONF_DOOR_SENSORS` (`const.py:1113-1114`); (iii) the garage entities from
   `CONF_SECURITY_GARAGE_ENTITIES` (`const.py:4266`), covers included (any state change counts). Builder anchors each
   getter file:line. An empty union, or any member the recorder's entity filter excludes
   (`RUNBOOK_recorder_excludes.md`), rejects (`no_guard` / `guard_not_recorded`). Before the read,
   `recorder.get_instance(hass).async_block_till_done()` (commit lag). The read uses the recorder history API in the
   recorder executor; builder verifies the call against the installed HA version.
5. **Residency guard**: no `person.*` home/not_home change in `[saved_at, decision_ts]` (same recorder read), because
   `note_departure` returns None while unknown and a departure in the gap would leave `L` one high.
6. **Wiring capture during `restore_pending`**: `_ledger_terms`, `_on_residency_event` and `_ledger_disabled` set a
   `restore_void` flag (the core keeps no trace of an exit while unknown). After the recorder await, the restore
   re-checks `_ledger_enabled_now()`, `restore_void` and that the state is still `restore_pending`.
7. **Restore**: ONE new ledger method `restore(snapshot, now)` writes a `kind=restore` row; rejects write one row with
   the reason. A restored state is age-bounded twice (gap, anchor age). Bar e counts restored known-time under kind
   `restore` (§5 D2b bar e note).

- **Verify:** restart with a known quiescent ledger, no door / garage / residency change -> known at `decision_ts` with
  the same `L`, one `restore` row. The same with a door contact change in the gap -> `restore_rejected:door_activity`.
- **Verify (discriminating):** never-attempted reads `boot`; pending reads `restore_pending`; rejected reads
  `restore_rejected:<check>`; restored has a `restore` row and `last_anchor` before boot.
- **Test:** `test_restore_known_when_quiet_and_short_gap` (driven through a simulated FINAL_WRITE flush, not
  `async_teardown`), `test_restore_snapshot_built_at_flush_time`, `test_restore_rejected_door_activity`,
  `test_restore_rejected_garage_cover_change`, `test_restore_rejected_empty_guard`, `test_restore_rejected_guard_not_recorded`,
  `test_restore_rejected_residency_edge_in_gap`, `test_restore_rejected_gap_too_long`, `test_restore_rejected_open_credit`,
  `test_restore_rejected_pending_reconcile`, `test_restore_rejected_term_during_restore`,
  `test_restore_rejected_switch_off_during_restore`, `test_restore_rejected_boot_not_ready`,
  `test_restore_rejected_recorder_timeout`, `test_restore_rejected_corrupt_or_out_of_range`,
  `test_restore_rejected_anchor_too_old`, `test_reload_saves_before_new_instance_loads`,
  `test_restore_equals_unbroken_run`, `test_restore_off_switch_byte_identical`. Mutation: remove each conjunct one at a
  time; its named test goes red.
- **Live:** after the next planned restart (taken while the house is awake, memory `feedback_no_restart_during_sleep`;
  the Ship 2 deploy restart itself follows the same rule) while known: a `restore` or `restore_rejected:*` row within 15
  min of boot, and D1 shows `ledger_state` continuity across the restart.

### D2b: night anchor (CROSSING-LEDGER-NIGHT-ANCHOR-1)

**Prior art and decided doctrines this ledger night anchor touches** (sweep
`docs/planning/AUDIT_night_anchor_prior_art_sweep_2026_11_29.md`; "ledger night anchor" is not the HVAC "night anchor" of
`PLANNING_hvac_fast_occupancy_response.md:1162,1177`). No night / sleep / known-count anchor was ever proposed or
rejected (sweep §1).

1. **Origin of the held-input rule it relaxes for bedrooms: review D-M1** (`docs/reviews/code-review/v_census_p2_ledger_D.md:35`):
   "the anchor clears guests who are still and off camera ... A guest asleep in a bedroom without a camera, held by a
   ZK/ZX radar ... At 00:00 the anchor sets L=R=2, and `guest_vis` reads 0". The fix was to make held inputs block the
   anchor (`CROSSING_VISION_LEDGER_ANCHOR_NEEDS_NO_HOLD`, `PLANNING_crossing_vision.md:309-319`). Why the reversal is safe:
   D-M1's harm was ERASING the held sleeper. The ledger night anchor does not ignore a held bedroom; it COUNTS it as a
   guest (`G`), which is what D-M1 asked the anchor not to lose. Held inputs still block the empty anchor (unchanged), and
   still block the night anchor outside bedrooms with no located resident; dead inputs still block. D-M1's repro is the
   named acceptance test: `test_night_anchor_dm1_repro` (R = 2, guest enters (L = 3), sleeps in GB1 held by its radar,
   cameras 0, no edges, SLEEP: the night anchor writes `L = 3`, `guest_vis = 1`; the empty anchor does not fire).
2. **Existing guest-room non-resident machinery (operator: reuse).**
   - `_discover_guest_rooms` (`presence.py:6398`) + `_guest_room_state` transitions (`:6600-6644`) + `_is_known_person_in_room`
     (`:6645`): "unknown occupant in a flagged guest room", 30-min dwell, feeds the Path D5 guest gate (`:7233`). **REUSE
     its input, DIFFER on the rest:** it consumes the same room-occupancy entity D2b reads, so the occupancy signal is
     shared. It is NOT reused as the candidate set or resident test because (a) it is scoped to `room_is_guest_room` rooms,
     which is not portable (another install's guest bedroom may be unflagged); (b) its state resets `first_seen` on the
     first unoccupied tick, so a motion-class-only sleeper who reads off is dropped (the case the motion latch exists for);
     (c) `_is_known_person_in_room` is a house-state consumer's test (raw location + sticky latch) without the
     phone-left-behind / STALE cuts review R1-H3 requires, and changing it would change the GUEST gate (out of scope,
     house-state class). On this house the candidate sets coincide (5 bedrooms minus 3 resident-owned = GB1, GB2 = the
     flagged rooms): `test_night_candidates_equal_flagged_guest_rooms_live_config` pins that on the committed config fixture,
     and a divergence on a future config is reported on the D2c accessor (`candidate_rooms`, `flagged_guest_rooms`).
   - `_refresh_guest_stay` (`presence.py:6813`): per guest room, the non-resident occupied fraction of COMPLETED nights
     (DB walk) -> a boolean latch. **DENY as the estimate source:** it judges finished nights and yields no count, so it
     cannot say who is here tonight. It is recorded on the anchor row (`guest_stay_active`) as a cross-check.
   - Archived estimator term `U_gr` ("guest-room presence with no resident phone", `archive/HISTORY_census_occupancy_estimator_round6.md:20`,
     parked on `CENSUS-DOOR-TALLY-ATTRIBUTION-PARKED-1`): `G` is the first `U_gr`-shaped term built. It enters the LEDGER,
     not `aware_guests`; the census plan's "measured gate before it moves `aware_guests`"
     (`PLANNING_census_deconfliction.md:124`) still holds because F-LEAD stays off; its gate is the F-LEAD ladder.
   - The AWAY-flap plan's guest-room radar veto helper (`AUDIT_census_arc_and_away_holistic.md:102`) was planned, not
     built (`grep guest_room_hold|body_quiet_hold presence.py` = 0). Not shared with D2b: that would put a display-class
     estimate and a house-state veto on one new producer (INV-TRUST-IDENTICAL argues for separation).
3. **Oct replay finding 5** (`AUDIT_census_estimator_replay_2026_10_03_hybrid.md:89`): "FLOOR is 3 against truth 4,
   because the sleeping long-stay guest is invisible (U_gr is mostly 0)". The replay does not record why `U_gr` read 0.
   The same night's footage audit (`AUDIT_census_footage_ground_truth_2026_10_03.md:59`) shows "bedding on playroom sofas
   ... guests were sleeping in an area with no camera", i.e. outside any bedroom. Does the new rule avoid it? **Only when
   the sleeper is in a sensed bedroom.** Evidence: GB1 room occupancy held 82-100 % of 22:00-07:00 on the five labelled
   nights 11-24..11-28 (its mmWave alone 61-93 %), and the motion latch keeps a room counted after a still sleeper's
   sensor drops (the Oct `U_gr` had no latch and was occupancy-at-the-tick). A guest on a sofa is R2 and is NOT avoided.
   Room fusion and the latch fix the in-bedroom case; n = 1 guest, 1 room, so D0 must re-check it on the next
   multi-guest night.
4. **Dropped checkpoint anchor** (`PLANNING_vision_interior_sightings.md:139,411`; card `VISION-INTERIOR-SIGHTINGS-1`
   `operator_2026_11_15_ledger_floor_only`; operator: "At quiet moments, when everyone is visible, an interior count could
   reset the ledger. How? This didn't make sense", then "Yes [drop it]. I don't want to worry and derail from low
   probability concerns"). It reset `L` from INTERIOR CAMERA counts and "needs every camera-less room provably empty,
   which is rare here and fragile". Why the rejection does not apply: the ledger night anchor needs no room proven empty;
   it reads each bedroom's own occupancy and counts non-resident ones, and it uses no interior camera count. The failure
   shape that remains (an unsensed room, R2) is accepted on the operator's own precedent quoted above.
5. **VISION-P3-FIRST-SET-1** (`kanban.data.yaml:35747`, parked; P3-D8 shipped v5.108.27): `discriminator_2026_11_15` "no
   anchor release while a sleeper's radar is the only on input" and the matching `revisit_trigger`. Reconciled: that
   discriminator governs the EMPTY anchor (P3-D8's stuck release), and stays true (INV-EMPTY-ANCHOR-UNCHANGED). A ledger
   night anchor with a sleeper's radar on is by design and is not a "release": the radar's room is either a resident's
   own room (not counted, resident already in `R`) or a non-resident bedroom (counted in `G`). At plan approval the card
   gets one line: "the discriminator applies to `anchor_kind=empty` rows only". The P3-D8 discriminator query filters on
   `anchor_kind`.
6. **Other decided doctrines kept:** dead input holds (operator 2026-11-14); bar a needs independent truth, so night
   anchors never feed it (`PLANNING_census_deconfliction.md:134`); the 11-17 option table's "only proven code supersedes
   correct code" (`PLANNING_vision_interior_sightings.md:78-117`) applies to D2b too: D2b adds a writer to the hardened
   ledger, hence Tier 3, four reviews and a per-site mutation drill.

A separate path, NOT `_anchor()` (INV-EMPTY-ANCHOR-UNCHANGED). NEW ledger method `_night_anchor(now, value, rooms)`:
sets `L = L_raw = value`, `_R_prev = R`, clears credits and the exit store (same reasons as the empty anchor, planner
ruling Q1), voids pending reconciles at or before `now`, sets `state = known`, `last_anchor_ts = now`,
`last_anchor_kind = "night"`, and returns `LedgerEvent(kind=anchor, anchor_kind="night", residue=before - value,
independent=None, g=G, rooms=...)`. It does NOT touch `_t_start`, `_changed_since_anchor`, `_anchor_zero_latched` or
`residue_last`. Site decisions:

| Site | Decision |
|---|---|
| `_t_start` (`crossing_ledger.py:528`) | untouched by night anchors |
| `_changed_since_anchor` / `independent` (`:534-535`) | untouched; the next empty anchor's independence is unchanged |
| residue (`:517`) | night residue = `before - (R + G)`, reported on its own row only |
| `_anchor_residues.append` (`crossing_vision.py:2064`) | filtered to `anchor_kind == "empty"` (bar a = empty anchors only) |
| `_holder_counts.clear()` (`crossing_vision.py:2061-2063`) | only on empty anchors (the anchor-zero page names empty-anchor holders) |
| `anchor_zero_due` (`crossing_ledger.py:605-618`) | keeps meaning "no EMPTY anchor in 48 h": reads a new `last_empty_anchor_ts`; night anchors do not re-arm it |
| `_known_samples` (`crossing_vision.py:2066`) | tagged with the kind of the last anchor (`empty` / `night` / `restore`); bar e is reported split by kind; bar value unchanged |
| `apply_term` late rule (`:447`) | unchanged (reads `last_anchor_ts`, any kind) |

Inputs (operator: "Reuse our machineries needed"; no new detector, classifier or room map):

| Input | Verdict | Existing producer |
|---|---|---|
| Room occupied (fusion, timeouts, stuck handling) | REUSE | room `STATE_OCCUPIED` (`const.py:2063`) as `OccupiedBinarySensor` (`binary_sensor.py:264`, `is_on` `:424`); entity resolved via `room_entities.resolve_room_entity_id` (`room_entities.py:186`); read the room coordinator directly where available |
| Occupancy source (R4 exclusion) | REUSE | the room's existing occupancy-source attribute (builder anchors file:line); BLE-only or override ticks do not count |
| Bedroom classification | REUSE | `CONF_ROOM_TYPE` (`const.py:457`) == `ROOM_TYPE_BEDROOM` (`const.py:583`) from the room entry |
| Residents' own rooms | REUSE | `person_profiles.room_owners` / `own_rooms` (`person_profiles.py:106-117`, keyed by room entry_id; reader precedent `music_following.py:961`) |
| Resident in room now | REUSE | `PersonCoordinator.persons_in_room(room, active_only=True)` (`person_coordinator.py:2508`: cuts phone-left-behind, drops STALE); NOT the alias `get_persons_in_room` (`:2504`) |
| Residents home | REUSE | `PresenceCoordinator.get_residents_home` (`presence.py:5518`) |
| Night state | REUSE | `PresenceCoordinator.house_state` (`presence.py:2165`) |
| Visitors / stay latch (recorded, not gates) | REUSE | `_update_visitors_present` (`presence.py:7140-7157`), `_guest_stay_active` (`:7042`) |
| In-flight crossings | REUSE | `CrossingVisionShadow._pending()` (`crossing_vision.py:556`) and the last egress crossing time from the shadow's crossing feed |
| Room occupied edges since episode start | REUSE edges, BUILD the latch | the room occupancy entity's own `off -> on` edges (state-change listener on the resolved entities) feed a RAM set; substrate kind edges (`_on_substrate_edge`, `crossing_vision.py:1990`) are NOT used because the estimate's single signal is room occupancy |
| Held input -> room (non-bedroom activity rule, dead bedroom inputs) | REUSE map, BUILD one getter | substrate `_entity_to_room_kind` (`occupancy_substrate.py:189`, `:1025-1029`); new read-only `room_for_entity(eid)`; liveness from `classify_held` (`crossing_ledger.py:107`) |

Motion latch semantics: keyed to the knob set `NIGHT_ANCHOR_HOUSE_STATES`, not literal SLEEP. An episode starts when
the house enters the set and ends when it has been outside the set for `NIGHT_LATCH_EXIT_GRACE_S` (a SLEEP -> WAKING ->
SLEEP bathroom flap inside the grace keeps the latch). Seeding at episode start: every candidate bedroom whose room
occupancy `last_changed` to `on` falls inside `[episode_start - NIGHT_LATCH_SEED_S, episode_start]` is latched (covers
R6 partly). Eligibility: the night anchor fires only if this process observed the episode start; after a restart
mid-episode it reports `night_blocked:latch_incomplete` until the next episode (no guess about what happened while
down).

Block reasons (each a `night_blocked:<reason>` on D2c's accessor): `not_night`, `latch_incomplete`, `resident_away`,
`no_own_room_profile`, `bodies`, `dark`, `term`, `vision_pending`, `recent_crossing`, `dead_bedroom_input:<eid>`,
`unattributed_activity:<eid>`, `spacing`.

- **Verify:** a SLEEP night, residents home and in own rooms, GB1 occupied, bodies 0 for the sustain -> one
  `anchor_kind=night` row, `G = 1` (GB1), `L = R + 1`, known; the next empty anchor fires on its own schedule and its
  `independent` flag equals the night-free replay.
- **Verify (discriminating):** GB1 empty -> `G = 0`. Jaya's phone in the Living Room, Jaya Bedroom occupied ->
  Jaya Bedroom NOT counted (own room). A ZV-only bedroom that pulsed once after episode start -> counted. An anchor that
  ignored the estimate writes `L = R` in all; one reusing `_anchor()` changes the empty-anchor replay.
- **Test:** `test_night_anchor_value_matches_gb1_fixture`, `test_night_anchor_dm1_repro`, `test_night_candidates_equal_flagged_guest_rooms_live_config`, `test_night_anchor_resident_own_room_not_counted_when_phone_elsewhere`,
  `test_night_anchor_uses_persons_in_room_active_only`, `test_night_anchor_blocked_no_own_room_profile`,
  `test_night_anchor_counts_occupied_nonresident_bedroom`, `test_night_anchor_ble_only_or_override_not_counted`,
  `test_night_anchor_motion_latch_counts_room`, `test_night_anchor_latch_survives_sleep_flap_within_grace`,
  `test_night_anchor_latch_seeded_at_episode_start`, `test_night_anchor_blocked_after_restart_mid_sleep`,
  `test_night_anchor_cap` (assumption 3, cap 2 -> 2), `test_night_anchor_fires_with_visitors_present`,
  `test_night_anchor_blocked_not_all_residents_home`, `test_night_anchor_blocked_dead_bedroom_input`,
  `test_night_anchor_blocked_unattributed_nonbedroom_activity`, `test_night_anchor_blocked_term`,
  `test_night_anchor_blocked_vision_pending`, `test_night_anchor_blocked_recent_crossing`,
  `test_exit_flag_does_not_change_empty_predicate`, `test_night_anchor_not_in_home_day`, `test_night_anchor_spacing`,
  `test_empty_anchor_unchanged_with_night_anchors`, `test_night_anchor_does_not_rearm_anchor_zero`,
  `test_bar_a_residues_empty_only`, `test_holder_tally_kept_on_night_anchor`, `test_known_samples_tagged_by_kind`,
  `test_night_anchor_kill_switch_byte_identical`; config extremes: sustain 0, spacing 0, house-state set empty = off,
  per-room 0 = `G = 0`, cap 0, cap below assumption. Mutation: drop each conjunct, the latch, the own-room cut, the
  active-only cut and each site filter one at a time; its test goes red.
- **Live:** within 3 nights, >= 1 `anchor_kind=night` row; on a night GB1 is occupied it shows `G >= 1` with GB1 listed
  and D1 shows `guest_vis_raw >= 1` against `guest_cam = 0`; `crossing_ledger_anchor_zero` still pages on an empty-anchor
  drought.

Parked-trigger effect: interior-vision ship F (`PLANNING_vision_interior_sightings.md:317`, F-K known share >= 0.25) will
see known share rise mostly from night / restore time. F-K is re-evaluated on known share BY KIND; whether night or
restore time counts toward F-K is ship F's own decision at its re-plan, not this plan's (recorded on its card at
approval).

### D2c: ledger holders visible live (CROSSING-LEDGER-HOLDERS-VISIBLE-1)

`state_changed` writes a recorder `states` row on any attribute change, even for unrecorded keys, so volatile fields on
`sensor.ura_census_people_around` would raise its row rate (RECORDER-WRITE-RATE-ATTENUATION-1). Resolution:
- On `sensor.ura_census_people_around` add only two QUANTIZED unrecorded attributes: `ledger_unknown_reason` (changes
  on state transitions only) and `ledger_last_anchor_kind`.
- The volatile fields (`holders` as a sorted set of the top `CROSSING_VISION_LEDGER_HOLDERS_SHOWN` (5, the existing
  `snapshot()` slice made a named const), `night_blocked`, `restore`, `last_anchor`) live on the existing
  `crossing_ledger` attribute of the existing `sensor.ura_security_coordinator_outside_open_tracks_diagnostic`
  (`sensor.py:4651`, already unrecorded at `:4736`, already enabled live per the 11-29 audit and recording state rows),
  through `ledger_diagnostics()`. That entity already changes on every exterior event, so adding keys adds no new rows.
- Live read path documented in the identity manual: `ha_get_state` on that entity.
- **Test:** `test_awareness_sensor_quantized_ledger_attrs`, `test_ledger_attrs_unrecorded`,
  `test_ledger_diagnostics_never_raises`, `test_holders_sorted_set_not_ranking`.
- **Live:** both entities show the new keys; recorder `states` rows/day for `sensor.ura_census_people_around` before vs
  after within +10 %.

## 6. Knobs

| Knob | Default | Rung | Why / kill |
|---|---|---|---|
| `CENSUS_AWARENESS_SERIES_ENABLED` | True | 1 | Kill for D1 writer |
| `CENSUS_AWARENESS_SERIES_MIN_INTERVAL_S` | 60 | 1 | Write-rate ceiling 1,440/day; DB-flood guard, a reviewed change |
| `CENSUS_AWARENESS_SERIES_HEARTBEAT_S` | 3600 | 1 | Liveness row (makes the zero-fire check meaningful); 0 = no heartbeat |
| `CENSUS_AWARENESS_SERIES_RETENTION_DAYS` | 400 | 1 | Bounds table growth; 0 = keep forever |
| `CROSSING_VISION_LEDGER_HOLDERS_SHOWN` | 5 | 1 | Names the existing `snapshot()` slice |
| `CROSSING_VISION_LEDGER_RESTORE_ENABLED` | True | 1 | Kill: False = boot unknown (develop) |
| `CROSSING_VISION_LEDGER_RESTORE_MAX_GAP_S` | 900 | 1 | Bound on unseen time `decision_ts - saved_at`; D0 (iii) recomputes the margin against the new decision point; 0 = never restore |
| `CROSSING_VISION_LEDGER_RESTORE_MAX_WAIT_S` | 900 | 1 | Wait for first census tick + egress tracker; timeout = reject |
| `CROSSING_VISION_LEDGER_RESTORE_MAX_ANCHOR_AGE_S` | 172800 | 1 | Drift bound; matches `ANCHOR_ZERO_S` |
| `CROSSING_VISION_LEDGER_RESTORE_DOOR_PAD_S` | 60 | 1 | Guard window pad both sides |
| `CROSSING_VISION_LEDGER_RESTORE_TIMEOUT_S` | 60 | 1 | Recorder read bound only; timeout = reject |
| `CROSSING_VISION_LEDGER_RESTORE_L_MAX` | 50 | 1 | Range check |
| `CROSSING_VISION_LEDGER_PERSIST_HEARTBEAT_S` | 120 | 1 | Re-arms the delay-save for an unclean stop |
| `CROSSING_VISION_LEDGER_PERSIST_DELAY_S` | 5 | 1 | Coalesces bursts of saves |
| `CROSSING_VISION_LEDGER_NIGHT_ANCHOR_ENABLED` | True | 1 | Kill: False = empty anchor only. Ships on (no shadow mode); reaches display only |
| `CROSSING_VISION_LEDGER_NIGHT_ANCHOR_HOUSE_STATES` | `frozenset({"sleep"})` | 1 | The night set; empty = off |
| `CROSSING_VISION_LEDGER_NIGHT_ANCHOR_SUSTAIN_S` | 1800 | 1 | Quiet time before asserting a count |
| `CROSSING_VISION_LEDGER_NIGHT_ANCHOR_MIN_SPACING_S` | 21600 | 1 | One night anchor per night |
| `CROSSING_VISION_LEDGER_NIGHT_LATCH_EXIT_GRACE_S` | 900 | 1 | A short exit from the night set (bathroom trip -> WAKING) keeps the latch |
| `CROSSING_VISION_LEDGER_NIGHT_LATCH_SEED_S` | 1800 | 1 | Bedrooms occupied in the half hour before the episode start are latched |
| `CROSSING_VISION_LEDGER_NIGHT_GUESTS_PER_ROOM` | 1 | 1 | Operator: "usually 1 guest in a guest room"; 0 = estimate off (`G = 0`) |
| `CROSSING_VISION_LEDGER_NIGHT_GUESTS_ROOM_CAP` | 2 | 1 | Operator: "occasionally max is 2"; safety bound on a raised assumption or a phantom |

Parked (not built): a per-room options-flow override of the guests-per-room assumption. Revival trigger: a room
observed holding 2 guests on >= 3 nights (D1 rows + labelled truth). Reason: no room needs it today and config_flow is
a large state machine.

All rung 1: they decide when the ledger asserts a count, which F-LEAD will later trust. None is a live Number entity.

## 7. Tier classification

**Overall Tier 3** (one plan, two ships).
- Ship 1 (D0, D1, D2c): Tier 2 by content (additive writer to a shared table, unrecorded attrs), reviewed at **Tier
  2-DB** because it adds a new writer to `memory_episodes` (trigger: new persisted record shape) and sits in the census
  evaluation path: three reviews (A data integrity + write rate, B census-path async / no await / exception isolation, C
  surfaces + test authority) + live validation.
- Ship 2 (D2b, D2a): **Tier 3**. Triggers: a value threaded through the ledger state machine (anchor, restore) consumed by
  census_tick, trip-wires, bar scorer and later F-LEAD; a new boot path that can inject synthetic state; the restart card
  is already Tier 3; and the ledger feeds the census, which the house-state guest gate reads (CLAUDE.md: house-state
  adjacency is Tier 2-DB minimum). Four reviews A / B / C (per-site mutation) / D (falsify INV-TRUST-IDENTICAL,
  INV-RESTORE-NO-INVENT, INV-NIGHT-ANCHOR-VALUE, INV-EMPTY-ANCHOR-UNCHANGED across pre-existing code) plus framing G (goal fidelity), orchestrator
  re-grep + mutation, operator checkpoint before deploy.
- Plan reviews before build: two (completeness; adversarial build-prediction) plus framing G.

## 8. Marginal-benefit note (pushback, recorded)

D2b attacks the cause (no anchor opportunity in an occupied house) and, firing most guest-free nights, re-anchors after
every restart within a day. D2a only saves known-time between a restart and the next night anchor. Once D2b lands, D2a's
measured margin (11 % -> 28 % in the 11-17 simulation, which assumed empty anchors only) will be smaller, while its
ingredients (synthetic boot state, recorder read at boot, a rare-fire path) stay fixed. The operator asked for both, so
both are planned; the build order is D2b first, then D2a, and D2a's build gate re-reads D1's known share after one week
of D2b. If known share is already >= 90 % with D2b, D2a is reported as low-margin and the operator is asked once before
building it (not parked silently: ura-arc rule 4).

## 9. Non-goals

- Vision leading or replacing the count; any change to `CROSSING_VISION_AWARENESS_VISION_LEADS`, the consumer-class set,
  the bars or their thresholds.
- Relaxing the empty anchor's held-input rule (CENSUS-DECONFLICTION-LEDGER-1 option A).
- Releasing dead or stream-dead inputs for any anchor.
- Any change to trust-view fields, the census payload, `census_snapshots` schema, house state or guest-gate logic.
- A new recorded entity for `guest_vis` (audit Option B) or recording the awareness attributes (Option C).
- Reconstructing Thanksgiving's house-level vision count (impossible: no baseline, audit §3.3).
- Persisting arrival credits, exit store or pending reconciles.
- Interior-vision ship F; the P2-D6 scorer and the Row-6 direction score (overdue; the scorer has NO card today: the
  string `P2-D6` appears once on the board, a revival trigger at `kanban.data.yaml:35274`. It is minted as
  `CROSSING-VISION-SCORER-1` at approval, §14; the direction score lives on `VISION-CROSSING-ANALYSIS-1`).

## 10. Open questions for the operator (true decisions only)

- **Q1 RESOLVED (operator 2026-11-29):** the night anchor resets with guests present (`L = R + G`); the shared-room
  blind spot (R1) is accepted, awareness-only impact. R2-R4 (§2) are recorded and bounded by the per-room cap.
- **Q2 DROPPED (2026-11-29).** The estimate counts every non-resident `room_type = bedroom` room, not flagged guest rooms.
  Live config has exactly five bedrooms (Master, Jaya, Ziri, Guest Bedroom 1, Guest Bedroom 2); the "downstairs / upstairs
  guest room" sensors the first probe grouped by name belong to Guest Bedroom 1 / 2 and their closets / hallway (room
  titles in `core.config_entries`, read 2026-11-29), so there is no unflagged guest bedroom to add.
- **Q3 RESOLVED (operator default 2026-11-29):** the empty anchor stays as is (held inputs keep blocking it) and the night
  anchor is added; the PICK on CENSUS-DECONFLICTION-LEDGER-1 closes as B + night anchor.

No open operator questions remain.

## 11. Plan completion tracking (fill at each ship)

| Item | Ship | Status | If deferred: why, where tracked |
|---|---|---|---|
| D0 probe | 1 | planned | |
| D1 series + query script | 1 | planned | |
| D2c holders | 1 | planned | |
| D2b night anchor | 2 | planned, gated on D0 | park trigger in D0 |
| D2a restore | 2 | planned, build gate after one week of D2b (§8) | operator asked once if low-margin |
| Doc updates: identity manual ledger block, presence STATE_OF_PLAY §8 (restore), interior plan §1b.0 row (a) pointer, arc map | each ship | planned | |
| README live-validation write-back | each ship | planned | |

## 12. Drift check (ura-arc rule 7)

| Operator said | Where it could drift | Correction | Status |
|---|---|---|---|
| "leave it off the lead" | a restored / night-anchored `L` leaking into `aware_guests` or trust | INV-TRUST-IDENTICAL, goldens re-run with a known ledger | in plan |
| "the comparisons are useful" | a series that records only "unknown" forever | D1 ships with D2; D1 rows carry the reason, so even unknown periods explain themselves | in plan |
| "find another reset option other than empty house e.g at night" | relaxing the empty anchor instead, or a sleep-only anchor that erases guests | separate night anchor that counts guests (`L = R + G`, 1 per guest-occupied non-resident bedroom, cap 2, motion check for motion-class rooms; operator amendment 2026-11-29); measured 5 of 7 nights, 5 of 5 match the GB1 fixture | in plan |
| "The gates are fine for now" | re-scoring bar a with night anchors | bar a stays empty-anchor only (`crossing_vision.py:2064` filtered); bar e reported split by anchor kind, so it still certifies empty-anchor known time and shows night / restore time separately; thresholds unchanged | in plan |
| "Do 1 and 2" | silently dropping D2a as low-margin | D2a planned; low-margin case goes to the operator once (§8) | in plan |

## 13. Plan review resolution (2026-11-29)

Reviews: `docs/reviews/code-review/PLANREVIEW_census_vision_ledger_1.md` (completeness + G) and `_2.md` (adversarial
build-prediction). Each claim re-checked against develop before acceptance.

| Finding | Severity | Verified | Resolution |
|---|---|---|---|
| R1-H1 / R2-M1 `_anchor()` side effects (window, independence, residue, `:2064`, anchor-zero, holder tally) | HIGH | yes (`crossing_ledger.py:515-539`, `:605-618`; `crossing_vision.py:2058-2066`) | separate `_night_anchor`; per-site decision table in D2b; INV-EMPTY-ANCHOR-UNCHANGED + tests |
| R1-H2 / R2-H1 door guard wrong object, cameras not contacts, empty set vacuous, covers | HIGH | yes (`transit_validator.py:1202`, `:1431`; `__init__.py:3475`) | owner `egress_tracker`; contacts `CONF_SECURITY_ENTRY_SENSORS` + egress-room `door_sensor`; garage `CONF_SECURITY_GARAGE_ENTITIES` incl. covers; empty / unrecorded guard rejects |
| R1-H3 resident room via the alias | HIGH | yes (`person_coordinator.py:2504` alias, `:2508` contract) | `persons_in_room(active_only=True)` |
| R2-H2 teardown not run on HA stop | HIGH | accepted on the reviewer's read of installed HA core (`config_entries.py` shutdown, `storage.py` FINAL_WRITE); builder re-verifies | callable `async_delay_save`, always one pending while known; reload saves before the new instance loads |
| R2-H3 restore decided before egress tracker / census | HIGH | yes (`__init__.py:3602` vs `:3475`) | `decision_ts` after first census tick AND egress tracker ready; guard window to `decision_ts + pad`; gap redefined |
| R2-H4 resident's own bedroom counted as guest | HIGH | yes (`person_profiles.py:106-117`) | exclude `room_owners` rooms; no own-room profile blocks; D0 models per-resident location |
| R2-H5 D2c attrs add states rows | HIGH | accepted (recorder writes a row per `state_changed`) | volatile fields moved to the existing diagnostic entity's unrecorded `crossing_ledger` attribute; awareness sensor gets two quantized keys; row-rate Live check |
| R1-M1 bar e meaning | MED | yes (`_known_samples` `:2066`) | samples tagged by anchor kind; bar e reported by kind; value unchanged (§12) |
| R1-M2 parked triggers (ship F, crossing-plan replay park) | MED | yes | D2a cites `PLANNING_crossing_vision.md:299` as revived; ship F F-K by kind, decision left to ship F |
| R1-M3 / R2-M2 GB2 fixture on HVAC hold; two rules for occupancy | MED | yes; GB2 room occupancy is `binary_sensor.upstairs_guest_bedroom_occupied` (registry: config entry "Guest Bedroom 2", unique_id `..._occupied`) | re-measured (§4.1): GB2 0-1 % occupied all 7 nights, `G_GB2 = 0` on every fire; single rule = room occupancy + latch |
| R1-M4 inherited hold sources | MED | partly (sources named in presence doc §4.6, §6) | R4 lists them; BLE-only / override ticks excluded |
| R1-M5 / R2-M7 retention | MED | yes (no prune found) | `CENSUS_AWARENESS_SERIES_RETENTION_DAYS` 400, batched prune |
| R1-M6 / R2-L6 per-room options knob | MED | accepted (marginal benefit) | parked with trigger; default 1 + cap 2 constants |
| R2-M3 latch restart / flap | MED | yes (RAM only) | episode keyed to the knob set, exit grace, seed window, `latch_incomplete` after restart; R6 named |
| R2-M4 in-flight crossings | MED | yes (`_pending` `:556`; timeouts 90 + 120 s) | block on `vision_pending` and `recent_crossing`; exit flag kept out of the empty predicate |
| R2-M5 restore vs switch / departures | MED | yes (`note_departure` None while unknown `:549`) | `restore_void` capture in the wiring, post-await re-check, residency guard |
| R2-M6 D1 placement / owner | MED | yes (`camera_census.py:6956-7005`) | separate try after the dict; `_series_tasks` owned by PersonCensus; accessor never raises |
| R1-L1 not all locals | LOW | yes | `ledger_diagnostics()` in Ship 1 |
| R1-L2 spawn owner, writer-health gate | LOW | yes | named owner; not switch-gated |
| R1-L3 / R2-L1 invariant names | LOW | yes | one name each (§2), §7 updated |
| R1-L4 stay rule off | LOW | yes (presence doc §7) | residual R7 |
| R1-L5 no restart while asleep | LOW | yes | D2a Live + Ship 2 deploy |
| R2-L2 D1 sentinel | LOW | yes | sentinel `L=null` while known |
| R2-L3 independence after restore | LOW | yes | `_changed_since_anchor` persisted |
| R2-L4 boot transient | LOW | yes | `in_boot_window` tag on D1 rows |
| R2-L5 top-5 magic number | LOW | yes | `CROSSING_VISION_LEDGER_HOLDERS_SHOWN` |
| R2-L7 NTP step | LOW | yes | residual R8 (fails safe) |
| R2-L8 recorder commit lag | LOW | yes | `async_block_till_done` before the read; pad both sides |

Rejected: none.

## 14. Linked cards (from the prior-art sweep §6)

| Card (kanban line) | Status | Relation | Action at approval |
|---|---|---|---|
| `CROSSING-LEDGER-RESTART-RESTORE-1` (36908) | waiting_operator | FOLD: D2a is this card | disposition A ("Do 1 and 2"); point at this plan |
| `CENSUS-DECONFLICTION-LEDGER-1` (35243) | waiting_operator | RESOLVE: PICK closes as B + ledger night anchor (Q3 default) | record; check whether its promised ledger-unknown-while-AWAY trip-wire exists (sweep §8 unknown); if not, card it |
| `VISION-CROSSING-ANALYSIS-1` (35190) | in_progress | PARENT | add D1 / D2b / D2c children |
| `VISION-INTERIOR-SIGHTINGS-1` (36613) | planned | SIBLING consumer (ship F on F-K) | F-K read by anchor kind; §1b.0 row (a) pointer to this plan |
| `RESTART-SAFETY-DOCTRINE-1` (14146) | planned | LINK: persistence standard | D2a declares its Store under that convention (owner, fields, max staleness, heartbeat) |
| `VISION-P3-FIRST-SET-1` (35747) | parked | LINK | discriminator scoped to `anchor_kind=empty` (D2b prior art item 5) |
| `CENSUS-DOOR-TALLY-ATTRIBUTION-PARKED-1` (35265) | parked | LINK | record `G` as the first `U_gr`-shaped term built |
| `CENSUS-OCCUPANCY-ESTIMATOR-1` (33462) | pre_planning | LINK | source of `U_gr`, ruling 14 |
| `GUEST-MODE-SPLIT-VISITORS-1` (631) | done | LINK | owner of `visitors_present` and the stay latch D2b records |
| `GUEST-STAY-EXIT-DAY-VETO-1` (34691) | parked | LINK | same night guest-room evidence |
| `HVAC-GUEST-AS-ZONE-PERSON-1` (23043), `GUEST-ROOM-FAN-HOLD-1` (23030) | done / parked | LINK | guest-room occupancy as a person; GB fan phantom (R4) |
| `CENSUS-GUEST-FLOOR-1` (18575) | pre_planning | LINK | other guest-count source |
| `PERSON-AWARENESS-READ-API-1` (36788) | done | LINK / REUSE contract | `persons_in_room` |
| `CAMERA-STREAM-DEAD-ZONE-AND-CENSUS-1` (36580), `DEAD-CAMERA-TWIN-COVERAGE-1` (35485), `NVR-WITNESS-CONSOLIDATION-1` (35949) | done / parked / parked | LINK | same stream-health reader for "dead bedroom input blocks" |
| `ROOM-OCCUPIED-ENTITY-REGISTRY-RESOLVE-1` (35302), `REGISTRY-NOT-NAMES-1` (35276) | done / planned | LINK: constraint | registry resolution only |
| `RECORDER-WRITE-RATE-ATTENUATION-1` (1121) | waiting_me | LINK | D2c row-rate check |
| `GUEST-IDENTITY-PHONE-LEFT-BEHIND-1` (11555) | parked | LINK | phone-left-behind cut |
| `PRESENCE-DIAG-SENSOR-FROZEN-1`, `ARRESTER-LEDGER-INVISIBLE-1`, `HVAC-AWAY-ATTRIBUTION-LEGIBILITY-1` | waiting_operator / done / done | LINK | live-legibility pattern for D2c |
| P2-D6 scorer: **no card exists** | n/a | MINT `CROSSING-VISION-SCORER-1` (parent `VISION-CROSSING-ANALYSIS-1`) | D1's query script is its data source for the live series; the scorer stays a dark term replay (different question), so the two scripts share the D1 row reader rather than diverge |
| To mint: `CENSUS-AWARENESS-SERIES-1` (D1), `CROSSING-LEDGER-NIGHT-ANCHOR-1` (D2b), `CROSSING-LEDGER-HOLDERS-VISIBLE-1` (D2c) | n/a | MINT, parent `VISION-CROSSING-ANALYSIS-1` | names unused (0 hits) |
